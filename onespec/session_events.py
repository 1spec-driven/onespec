"""Decode agent storage into the events used by the telemetry projections."""

from __future__ import annotations

import html
import json
import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from functools import cached_property
from pathlib import Path
from typing import BinaryIO

from onespec.agents import get_sessions, text_content
from onespec.archive import warn

_CLAUDE_SKILL = 'Base directory for this skill:'
_CODEX_SKILL = re.compile(r'<name>(.*?)</name>')
_GROK_SKILL = re.compile(r'<skill name="([^"]+)" args=".*?">\n(.*?)</skill>', re.DOTALL)
_GROK_REFERENCE = re.compile(r'<skill name="([^"]+)" path="([^"]+)"\s*/>')
_MUSE_SKILL = re.compile(r'<skill-body\s+id="([^"]+)"[^>]*>\n?(.*?)</skill-body>', re.DOTALL)
_OPENCODE_SKILL = re.compile(r'<skill_content\b[^>]*>(.*)</skill_content>', re.DOTALL)


@dataclass(frozen=True, slots=True)
class SkillLoad:
    name: str
    body: str | None


@dataclass(frozen=True, slots=True)
class SessionEvent:
    kind: str
    timestamp: str | None = None
    project: str | None = None
    model: str | None = None
    effort: str | None = None
    version: str | None = None
    session: str | None = None
    commit: str | None = None
    run_id: str | None = None
    turn: int | None = None
    assistant: str | None = None
    text: str = ''
    skills: tuple[SkillLoad, ...] = ()


def _read_compressed(source: BinaryIO, limit: int) -> bytes:
    import zstandard  # noqa: PLC0415 - telemetry is optional

    try:
        with zstandard.ZstdDecompressor().stream_reader(source) as stream:
            return stream.read(limit)
    except zstandard.ZstdError as error:
        raise ValueError(str(error)) from error


def log_records(path: Path, warnings: list[str], *, limits: tuple[int, int] | None = None) -> Iterator[dict]:
    """Read JSONL once, retaining each reader's handling of damaged inputs."""
    try:
        if limits is None:
            text = path.read_text(encoding='utf-8')
        else:
            max_bytes, _ = limits
            with path.open('rb') as source:
                data = (_read_compressed(source, max_bytes + 1) if path.suffix == '.zst'
                        else source.read(max_bytes + 1))
            if len(data) > max_bytes:
                raise ValueError(f'Session log exceeds the supported {max_bytes // (1024 * 1024)} MiB size: {path}')
            text = data.decode('utf-8')
    except (OSError, UnicodeError, ValueError) as error:
        if limits is not None:
            raise RuntimeError(f'Cannot read agent session {path}: {error}') from error
        if isinstance(error, UnicodeError):
            warnings.append(f'onespec tele runs: unreadable text in {path}; expected UTF-8')
        else:
            warnings.append(f'onespec tele runs: cannot read {path}: {error}')
        return
    count = 0
    for number, line in enumerate(text.splitlines(), 1):
        if limits is None and not line.strip():
            continue
        try:
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError('expected an object')
        except ValueError:
            if limits is None:
                label = path.name if path.name.startswith('rollout-') else path
                warnings.append(f'onespec tele runs: unreadable line {number} in {label}')
            else:
                warn(warnings, f'Unreadable agent record in {path}; readable records retained.')
            continue
        if limits is not None and count == limits[1]:
            raise RuntimeError(f'Session log has too many records to process: {path}')
        count += 1
        yield record


def _first_text(content: object, *fields: str) -> str:
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict):
                for field in fields:
                    if isinstance(value := part.get(field), str):
                        return value
    return ''


def _claude_event(record: dict) -> SessionEvent:
    role, message = record.get('type', ''), record.get('message', {})
    content = message.get('content', []) if isinstance(message, dict) else []
    load = ()
    if role == 'user' and record.get('isMeta'):
        first = _first_text(content, 'text')
        message_text = first or text_content(content)
        if message_text.startswith(_CLAUDE_SKILL):
            heading, _, rest = message_text.partition('\n')
            body = rest.split('\nARGUMENTS:', 1)[0]
            if body.endswith('\n\n'):
                body = body[:-1]
            name = heading.removeprefix(_CLAUDE_SKILL).strip().rsplit('/', 1)[-1]
            load = (SkillLoad(name, body.lstrip('\n') if first and record.get('isMeta') is True else None),)
    return SessionEvent(role, record.get('timestamp'), record.get('cwd'),
                        message.get('model') if isinstance(message, dict) else None,
                        record.get('effort') or 'unknown' if role == 'assistant' else None,
                        record.get('version'), assistant=get_sessions('claude').read_assistant(record), skills=load)


def _codex_load(message: str, *, has_body: bool) -> tuple[SkillLoad, ...]:
    if not message.startswith('<skill>') or not (name := _CODEX_SKILL.search(message)):
        return ()
    if not has_body:
        return (SkillLoad(name[1], None),)
    lines = message.split('</name>', 1)[1].split('\n')
    if lines and lines[0] == '':
        lines = lines[1:]
    if lines and lines[0].startswith('<path>'):
        lines = lines[1:]
    if lines and lines[-1] == '</skill>':
        lines = lines[:-1]
    return (SkillLoad(name[1], '\n'.join(lines)),)


def _codex_event(record: dict) -> SessionEvent:
    payload = record.get('payload', {})
    kind, timestamp = record.get('type', ''), record.get('timestamp')
    if not isinstance(payload, dict):
        return SessionEvent('', timestamp)
    if kind == 'session_meta':
        return SessionEvent('metadata', timestamp, payload.get('cwd'), version=payload.get('cli_version'),
                            session=f"codex:{payload['id']}" if 'id' in payload else None,
                            commit=(payload.get('git') or {}).get('commit_hash'))
    if kind == 'turn_context':
        return SessionEvent('context', timestamp, payload.get('cwd'), payload.get('model'), payload.get('effort'))
    if kind == 'response_item' and payload.get('type') == 'message':
        role = payload.get('role', '')
        load = ()
        if role == 'user':
            content = payload.get('content', [])
            first = _first_text(content, 'input_text', 'text')
            load = _codex_load(first or text_content(content), has_body=bool(first))
        return SessionEvent(role, timestamp, assistant=get_sessions('codex').read_assistant(record), skills=load)
    return SessionEvent('', timestamp)


def muse_records(record: dict, path: Path, warnings: list[str]) -> Iterator[dict]:
    if 'children' not in record:
        yield record
        return
    for child in record['children']:
        try:
            nested = json.loads(child['record_json'])
            if not isinstance(nested, dict):
                raise ValueError('expected a record')
            yield from muse_records(nested, path, warnings)
        except (ValueError, KeyError, TypeError):
            warnings.append(f'onespec tele runs: unreadable Muse transaction in {path}')


def _muse_event(record: dict) -> SessionEvent:
    payload = record.get('payload', {})
    kind, detail = payload.get('kind'), payload.get('record', {})
    recorded_at = record.get('recorded_at')
    try:
        timestamp = datetime.fromtimestamp(recorded_at / 1_000_000, UTC).isoformat() if recorded_at is not None else None
    except (TypeError, ValueError, OverflowError):
        timestamp = None
    if kind == 'route_facts':
        return SessionEvent('metadata', timestamp, detail.get('cwd'))
    if kind == 'run_model':
        return SessionEvent('model', timestamp, model=detail.get('model_id'), run_id=detail.get('command_id'))
    if record.get('payload_type') == 'runtime.user_intent.accepted':
        text = '\n'.join(text_content(message.get('content')) for message in payload.get('model_messages', [])
                         if isinstance(message, dict))
        return SessionEvent('user', timestamp, text=text)
    event = payload.get('event', {})
    if event.get('kind') == 'model_user_messages':
        messages = [message for message in event.get('messages', []) if isinstance(message, str)]
        loads = tuple(SkillLoad(skill, html.unescape(body)) for message in messages
                      for skill, body in _MUSE_SKILL.findall(message))
        return SessionEvent('user', timestamp, run_id=payload.get('run_id'), text='\n'.join(messages), skills=loads)
    return SessionEvent('assistant' if event.get('kind') == 'assistant_message_committed' else '',
                        timestamp, run_id=payload.get('run_id'), assistant=get_sessions('muse').read_assistant(record))


def _grok_event(record: dict) -> SessionEvent:
    role = record.get('type', '')
    loads = []
    if role == 'user':
        text = _first_text(record.get('content', []), 'text')
        references = dict(reversed(_GROK_REFERENCE.findall(text)))
        for skill, body in _GROK_SKILL.findall(text):
            if skill in references:
                source = Path(references[skill]).parent.as_posix()
                body = body.replace(f']({source}/', '](')
            loads.append(SkillLoad(skill, body.partition('\n**ARGUMENTS:**')[0]))
    return SessionEvent(role, model=record.get('model_id'), effort=record.get('reasoning_effort'),
                        turn=record.get('prompt_index'), assistant=get_sessions('grok').read_assistant(record),
                        skills=tuple(loads))


def session_events(agent: str, path: Path, warnings: list[str], *,
                   limits: tuple[int, int] | None = None) -> Iterator[SessionEvent]:
    decode = {'claude': _claude_event, 'codex': _codex_event, 'muse': _muse_event, 'grok': _grok_event}[agent]
    for record in log_records(path, warnings, limits=limits):
        for frame in (muse_records(record, path, warnings) if agent == 'muse' else (record,)):
            yield decode(frame)


def grok_turns(directory: Path, warnings: list[str], *, limits: tuple[int, int] | None = None
               ) -> tuple[dict[int, str], list[str]]:
    records = list(log_records(directory / 'events.jsonl', warnings, limits=limits))
    return ({event['turn_number']: event['ts'] for event in records if event.get('type') == 'turn_started'
             and (limits is not None or isinstance(event.get('turn_number'), int) and 'ts' in event)},
            [event['ts'] for event in records if event.get('ts')])


def grok_project(directory: Path, warnings: list[str] | None = None) -> str | None:
    path = directory / 'summary.json'
    try:
        summary = json.loads(path.read_text(encoding='utf-8'))
        project = summary['info']['cwd']
        if not project:
            raise KeyError('cwd')
        return project
    except (OSError, ValueError, UnicodeError, KeyError, TypeError) as error:
        if warnings is None:
            raise
        if isinstance(error, OSError):
            warnings.append(f'onespec tele runs: cannot read {path}: {error}')
        elif isinstance(error, (ValueError, UnicodeError)):
            warnings.append(f'onespec tele runs: unreadable JSON in {path}')
        else:
            warnings.append(f'onespec tele runs: no project directory in {path}')
        return None


@dataclass(frozen=True, slots=True)
class TokenEvent:
    session: str
    timestamp: str
    model: str
    input_tokens: int
    output_tokens: int
    cache_write: int
    cache_read: int
    cost: float
    session_total: bool


@dataclass
class GrokSession:
    directory: Path
    limits: tuple[int, int]

    @cached_property
    def project(self) -> str:
        return grok_project(self.directory) or 'unknown'

    @cached_property
    def _usage(self) -> dict:
        return json.loads((self.directory / 'usage.json').read_text(encoding='utf-8'))

    @property
    def updated_at(self) -> str | None:
        path = self.directory / 'usage.json'
        return self._usage['updatedAt'] if path.exists() else None

    def token_events(self) -> Iterator[TokenEvent]:
        data = self._usage
        turns = data.get('turns')
        for turn in turns or [{**data['session'], 'endedAt': data['updatedAt']}]:
            for model, counts in turn['modelUsage'].items():
                # Grok reports costs in ticks of one ten-billionth of a dollar.
                yield TokenEvent('grok:' + data['sessionId'], turn['endedAt'], model, counts['inputTokens'],
                                 counts['outputTokens'], counts['cacheCreationTokens'], counts['cachedReadTokens'],
                                 counts['costUsdTicks'] / 10_000_000_000, not turns)

    @cached_property
    def _turns(self) -> tuple[dict[int, str], list[str], list[str]]:
        warnings: list[str] = []
        turns, activity = grok_turns(self.directory, warnings, limits=self.limits)
        return turns, activity, warnings

    def turns(self, warnings: list[str]) -> tuple[dict[int, str], list[str]]:
        turns, activity, observed_warnings = self._turns
        warnings.extend(observed_warnings)
        return turns, activity


class SessionArchive:
    """Reuse a session's normalized events and metadata within a build report."""

    def __init__(self, limits: tuple[int, int]) -> None:
        self.limits = limits
        self._events: dict[tuple[str, Path], tuple[list[SessionEvent], list[str]]] = {}
        self._grok: dict[Path, GrokSession] = {}

    def events(self, agent: str, path: Path, warnings: list[str]) -> list[SessionEvent]:
        identity = (agent, path)
        if identity not in self._events:
            observed: list[str] = []
            events = list(session_events(agent, path, observed, limits=self.limits))
            self._events[identity] = events, observed
        events, observed = self._events[identity]
        warnings.extend(observed)
        return events

    def grok(self, directory: Path) -> GrokSession:
        if directory not in self._grok:
            self._grok[directory] = GrokSession(directory, self.limits)
        return self._grok[directory]


def _opencode_body(output: object) -> str:
    if not isinstance(output, str):
        return ''
    match = _OPENCODE_SKILL.search(output)
    lines = (match[1] if match else output).lstrip('\n').split('\n')
    if lines and lines[0].startswith('# Skill:'):
        lines = lines[2:] if len(lines) > 1 and lines[1] == '' else lines[1:]
    return '\n'.join(lines).partition('\n\nBase directory for this skill:')[0]


def opencode_events(path: Path, warnings: list[str]) -> Iterator[SessionEvent]:
    if not path.exists():
        warnings.append(f'onespec tele runs: no such log database: {path}')
        return
    try:
        db = sqlite3.connect(f'file:{path}?mode=ro', uri=True)
        try:
            sessions = {row[0]: row[1:] for row in db.execute('select id, directory, version, model from session')}
            for session_id, created, data in db.execute('select session_id, time_created, data from part'):
                try:
                    part = json.loads(data)
                except (json.JSONDecodeError, TypeError):
                    warnings.append(f'onespec tele runs: unreadable part in {path.name}')
                    continue
                if not isinstance(part, dict) or part.get('type') != 'tool' or part.get('tool') != 'skill':
                    continue
                state = part.get('state', {})
                skill = state.get('input', {}).get('name', '') if isinstance(state, dict) else ''
                if not skill:
                    continue
                directory, version, model_json = sessions.get(session_id, (None, None, None))
                try:
                    model = str(json.loads(model_json).get('id', 'unknown')) if model_json else None
                except (json.JSONDecodeError, AttributeError):
                    model = None
                timestamp = datetime.fromtimestamp((created or 0) / 1000, UTC).isoformat()
                yield SessionEvent('user', timestamp, directory, model, version=version,
                                   skills=(SkillLoad(skill, _opencode_body(state.get('output'))),))
        finally:
            db.close()
    except sqlite3.Error as error:
        warnings.append(f'onespec tele runs: cannot read {path}: {error}')
