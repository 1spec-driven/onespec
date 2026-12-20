"""Archive quota readings only after agent logs demonstrate new model usage."""

import json
import math
import re
from datetime import UTC, datetime
from pathlib import Path

from onespec.agents import get_sessions
from onespec.archive import append_record, iter_records
from onespec.build_usage import _records, stamp
from onespec.meter_commands import codex_quota, command, grok_quota
from onespec.session_events import muse_records
from onespec.telemetry import archive_directory

_AGENTS = ('codex', 'muse', 'grok')


def _window(name: str, percent: float, resets: float, minutes: int | None = None) -> dict:
    if type(percent) not in (int, float) or not math.isfinite(percent) or percent < 0:
        raise ValueError('quota usage must be a non-negative percentage')
    return {'name': name, 'used_percent': percent, 'resets_at': datetime.fromtimestamp(resets, UTC).isoformat(),
            'duration_minutes': minutes}


def parse_quota(agent: str, raw: dict | str, *, now: datetime | None = None) -> dict:
    try:
        if agent == 'codex':
            data = raw['rateLimits']
            windows = [_window(name, data[key]['usedPercent'], data[key]['resetsAt'], data[key]['windowDurationMins'])
                       for key, name in [('primary', 'window'), ('secondary', 'weekly')] if data.get(key)]
            plan = data['planType']
            raw = {'rateLimits': data}
        elif agent == 'muse':
            data = raw.get('allowance')
            if not data:
                raise ValueError(raw.get('reason') or 'Muse returned no allowance')
            windows = [_window(name, data[name]['usedPercent'], data[name]['resetsAtMs'] / 1000)
                       for name in ['window', 'weekly'] if data.get(name)]
            plan = data['tier']
        else:
            match = re.search(r'Weekly limit \(([^)]+)\).*?(\d+(?:\.\d+)?)%.*?Resets:\s*([A-Za-z]+ \d+, \d+:\d+)', raw, re.DOTALL)
            if not match:
                raise ValueError('Grok did not show a readable weekly quota')
            now = datetime.now() if now is None else now
            reset = datetime.strptime(f'{now.year} {match[3]}', '%Y %B %d, %H:%M')
            if reset < now.replace(tzinfo=None):
                reset = reset.replace(year=reset.year + 1)
            windows = [_window('weekly', float(match[2]), reset.timestamp())]
            plan = match[1]
        if not plan or not windows:
            raise ValueError('quota response has no plan or windows')
        return {'plan': plan, 'windows': windows, 'raw': raw}
    except (KeyError, TypeError, ValueError, OverflowError) as error:
        raise RuntimeError(f'Cannot read {agent.title()} quota: {error}') from error


def last_readings(path: Path) -> tuple[dict[str, dict], list[str]]:
    latest: dict[str, dict] = {}
    warnings: list[str] = []
    for entry in iter_records(path, warnings):
        if not isinstance(entry.get('agent'), str):
            warnings.append(f'Unreadable quota archive record in {path}; preserved as is.')
            continue
        if entry.get('agent') in {*_AGENTS, 'claude'} and entry.get('status') == 'reading':
            latest[entry['agent']] = entry
    return latest, warnings


def _activity(agent: str, since: float, home: Path) -> tuple[bool, list[str]]:
    warnings: list[str] = []
    paths = get_sessions(agent).activity_paths(home)
    for path in sorted(paths, key=lambda p: p.stat().st_mtime, reverse=True):
        if path.stat().st_mtime <= since:
            continue
        if agent == 'grok':
            data = json.loads(path.read_text())
            summary = json.loads((path.parent / 'summary.json').read_text())
            if summary.get('info', {}).get('cwd') == str(archive_directory(home) / 'grok-meter'):
                continue
            if data['session'].get('modelCalls', 0) and stamp(data['updatedAt']) > since:
                return True, warnings
            continue
        for outer in reversed(_records(path, warnings)):
            for record in (muse_records(outer, path, warnings) if agent == 'muse' else [outer]):
                if agent == 'codex':
                    if (record.get('type') == 'event_msg' and record.get('payload', {}).get('type') == 'token_count'
                            and record.get('payload', {}).get('info') and stamp(record['timestamp']) > since):
                        return True, warnings
                else:
                    payload = record.get('payload', {})
                    event = payload.get('event', {})
                    if (payload.get('kind') == 'run' and event.get('kind') == 'goal_usage_attribution'
                            and event.get('record', {}).get('usage_family') == 'provider'
                            and record.get('recorded_at', 0) / 1_000_000 > since):
                        return True, warnings
    if warnings:
        raise RuntimeError('; '.join(warnings))
    return False, warnings


def collect_meters(*, home: Path | None = None, record: Path | None = None) -> tuple[list[dict], list[str]]:
    home = Path.home() if home is None else home
    record = archive_directory(home) / 'meters.jsonl' if record is None else record
    latest, warnings = last_readings(record)
    entries: list[dict] = []
    for agent in _AGENTS:
        observed = datetime.now(UTC).isoformat()
        raw = None
        try:
            since = stamp(latest[agent]['observed_at']) if agent in latest else 0
            active, notes = _activity(agent, since, home)
            warnings.extend(notes)
            if not active:
                continue
            raw = codex_quota() if agent == 'codex' else json.loads(command(['muse', 'usage', '--json'])) if agent == 'muse' else grok_quota(archive_directory(home) / 'grok-meter')
            entry = {'agent': agent, 'observed_at': observed, 'status': 'reading', **parse_quota(agent, raw)}
        except (RuntimeError, OSError, ValueError, KeyError) as error:
            entry = {'agent': agent, 'observed_at': observed, 'status': 'error', 'error': str(error)}
            if raw is not None:
                entry['raw'] = raw
        append_record(record, entry)
        entries.append(entry)
    return entries, warnings
