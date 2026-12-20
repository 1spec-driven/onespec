"""Read usage through the pinned agentsview command, without reading its database."""

import json
import os
import subprocess
import tempfile
from dataclasses import asdict, dataclass
from importlib.metadata import PackageNotFoundError, version
from importlib.resources import files
from pathlib import Path

_VERSION = '0.47.0'
_SCHEMA = 6
_AGENTS = ('claude', 'codex', 'muse', 'opencode')
_MAX_USAGE_ROWS = 1_000_000
# Warp keeps its sessions in its macOS group container; a background job that reads it raises a privacy prompt
# nobody answers, so the daemon never becomes ready. Collect reads no Warp sessions, so point Warp at no folder.
_NO_WARP_SESSIONS = Path(tempfile.gettempdir()) / 'onespec-no-warp-sessions'


@dataclass(frozen=True)
class Usage:
    agent: str
    session: str
    project: str
    timestamp: str
    model: str
    input_tokens: int | None
    output_tokens: int | None
    cache_write_tokens: int | None
    cache_read_tokens: int | None
    cost: float | None
    cost_source: str
    price_digest: str
    source_call: str = ""
    parent_session: str | None = None
    usage_available: bool = True
    agentsview_version: str = _VERSION

    def record(self) -> dict:
        return asdict(self)


def usage_identity(row: Usage) -> tuple[str, ...]:
    if row.source_call:
        return row.agent, row.session, row.source_call
    return row.agent, row.session, row.timestamp, row.model


def _binary() -> Path:
    try:
        installed = version('agentsview')
        if installed != _VERSION:
            raise RuntimeError(f'agentsview {installed} is unsupported; install agentsview=={_VERSION}.')
        return Path(str(files('agentsview').joinpath('bin', 'agentsview.exe' if os.name == 'nt' else 'agentsview')))
    except (PackageNotFoundError, ModuleNotFoundError) as error:
        raise RuntimeError('agentsview is missing; install onespec[telemetry].') from error


def _run(binary: Path, *args: str) -> str:
    env = {**os.environ, 'AGENTSVIEW_TELEMETRY_ENABLED': '0', 'AGENTSVIEW_DISABLE_UPDATE_CHECK': '1',
           'WARP_DIR': str(_NO_WARP_SESSIONS)}
    try:
        result = subprocess.run([str(binary), *args], capture_output=True, text=True, env=env, timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f'agentsview {" ".join(args)} failed: {error}') from error
    if result.returncode and args[:2] == ('session', 'usage') and not result.stderr.strip():
        try:
            report = json.loads(result.stdout)
        except ValueError:
            report = None
        if (isinstance(report, dict) and report.get('session_id') == args[2]
                and report.get('has_token_data') is False and report.get('has_cost') is False
                and report.get('breakdown_count') == 0 and report.get('breakdown') == []):
            return result.stdout
    if result.returncode:
        raise RuntimeError(f'agentsview {" ".join(args)} failed: {result.stderr.strip() or result.stdout.strip()}')
    return result.stdout


def _json(binary: Path, *args: str) -> dict:
    try:
        result = json.loads(_run(binary, *args))
        if not isinstance(result, dict):
            raise ValueError('expected a JSON object')
        return result
    except ValueError as error:
        raise RuntimeError(f'agentsview {" ".join(args)} returned unreadable JSON: {error}') from error


def parse_usage(session: dict, report: dict, daily: dict) -> list[Usage]:
    """Validate the captured report contract and preserve unknown prices."""
    try:
        if daily['schema_version'] != _SCHEMA:
            raise ValueError(f'unsupported report schema {daily["schema_version"]}; expected {_SCHEMA}')
        pricing = daily['pricing']
        fallback = set(pricing['fallback']['models'])
        rows = report['breakdown']
        if len(rows) != report['breakdown_count']:
            raise ValueError('incomplete session usage breakdown')
        if report.get('has_token_data') is False and not rows:
            if 'message_count' not in session or 'user_message_count' not in session:
                raise ValueError('missing message counts for session without token data')
            message_count = session['message_count']
            user_message_count = session['user_message_count']
            if type(message_count) is not int or message_count < 0:
                raise ValueError('invalid message_count for session without token data')
            if type(user_message_count) is not int or user_message_count < 0:
                raise ValueError('invalid user_message_count for session without token data')
            if message_count == user_message_count:
                return []
            return [Usage(session['agent'], session['id'], session.get('cwd') or 'unknown',
                          session.get('started_at') or 'unknown', 'unknown', None, None, None, None,
                          None, 'unknown', pricing['digest'], usage_available=False)]
        result: list[Usage] = []
        for row in rows:
            counts = [row[k] for k in ('input_tokens', 'output_tokens', 'cache_creation_input_tokens', 'cache_read_input_tokens')]
            if any(type(n) is not int or n < 0 for n in counts):
                raise ValueError('invalid token counts')
            model = row['model']
            cost = row['cost']['microdollars'] / 1_000_000 if row['has_cost'] else None
            source = report.get('cost_source', 'unknown') if cost is not None else 'unknown'
            if cost is not None and model in fallback:
                source = 'estimated'
            result.append(Usage(session['agent'], row.get('subagent_session_id') or session['id'],
                                session.get('cwd') or 'unknown', row['timestamp'], model, *counts,
                                cost, source, pricing['digest'], source_call=str(row.get('message_ordinal', row['ordinal'])),
                                parent_session=session['id'] if row.get('subagent_session_id') else None))
        return result
    except (KeyError, TypeError, ValueError) as error:
        raise RuntimeError(f'agentsview usage for {session.get("id", "unknown session")} has an unsupported format: {error}') from error


def collect_usage() -> list[Usage]:
    """Sync the local archive, read paginated sessions and stop a daemon started here."""
    binary = _binary()
    reported = _run(binary, '--version')
    if f'v{_VERSION}' not in reported:
        raise RuntimeError(f'Unsupported agentsview version: {reported.strip()}; expected {_VERSION}.')
    status = _run(binary, 'daemon', 'status')
    owned = 'No agentsview daemon is running.' in status
    original: BaseException | None = None
    try:
        _run(binary, 'source', 'sync')
        daily = _json(binary, 'report', 'usage', 'daily', '--all', '--no-sync', '--json')
        if daily.get('schema_version') != _SCHEMA:
            raise RuntimeError(f'Unsupported agentsview report schema: {daily.get("schema_version")}; expected {_SCHEMA}.')
        result: list[Usage] = []
        for agent in _AGENTS:
            cursor = ''
            seen: set[str] = set()
            while True:
                args = ['session', 'list', '--agent', agent, '--include-children', '--include-automated',
                        '--include-one-shot', '--limit', '500', '--json']
                if cursor:
                    args += ['--cursor', cursor]
                page = _json(binary, *args)
                if not isinstance(page.get('sessions'), list):
                    raise RuntimeError('agentsview session list has an unsupported format: missing sessions.')
                for session in page['sessions']:
                    report = _json(binary, 'session', 'usage', session['id'], '--no-sync', '--format', 'json')
                    result.extend(parse_usage(session, report, daily))
                    if len(result) > _MAX_USAGE_ROWS:
                        raise RuntimeError('Usage archive has too many calls to process in one report.')
                cursor = page.get('next_cursor')
                if not cursor:
                    break
                if cursor in seen:
                    raise RuntimeError('agentsview session pagination repeated a cursor; usage is incomplete.')
                seen.add(cursor)
        # Parent reports include child calls; child session reports repeat those same calls.
        distinct: dict[tuple[str, str, str], Usage] = {}
        for row in result:
            key = row.session, row.source_call, row.timestamp
            previous = distinct.get(key)
            if previous is None or row.parent_session is not None:
                distinct[key] = row
        return list(distinct.values())
    except BaseException as error:
        original = error
        raise
    finally:
        if owned:
            try:
                _run(binary, 'daemon', 'stop')
            except RuntimeError as cleanup:
                if original is None:
                    raise
                raise RuntimeError(f'{original}; also failed to stop agentsview: {cleanup}') from original
