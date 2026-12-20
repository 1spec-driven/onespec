"""Read and write OneSpec Builder log records."""

import re
import shlex
from collections.abc import Iterator
from datetime import UTC, datetime
from os import SEEK_END
from pathlib import Path

_KEY = re.compile(r'[A-Za-z_][A-Za-z0-9_.-]*')
_UNQUOTED = re.compile(r'''[^\s="'\\]+''')
_SHA = re.compile(r'[0-9a-fA-F]{8}')
_PRIORITY = {key: index for index, key in enumerate((
    'event', 'message', 'result', 'verdict', 'error', 'passed', 'failed', 'skipped', 'counts', 'attempt',
))}


def log_timestamp() -> str:
    return datetime.now(UTC).strftime('%Y-%m-%dT%H:%M')


def _quote(value: str) -> str:
    if _UNQUOTED.fullmatch(value):
        return value
    return '"' + value.replace('\\', '\\\\').replace('"', '\\"') + '"'


def format_log_record(pairs: tuple[str, ...]) -> str:
    """Validate Builder fields and format one timestamped logfmt record."""
    fields: dict[str, str] = {}
    for pair in pairs:
        key, separator, value = pair.partition('=')
        if not separator or not _KEY.fullmatch(key):
            raise ValueError(f'Invalid key=value pair: {pair!r}')
        if key == 'time':
            raise ValueError('time is stamped by OneSpec')
        if key in fields:
            raise ValueError(f'Repeated log key: {key}')
        if any(char in value for char in '\r\n\0'):
            raise ValueError(f'{key} must fit in a single log field')
        if key in {'head', 'tree', 'commit'} and not _SHA.fullmatch(value):
            raise ValueError(f'{key} must be eight hexadecimal digits')
        fields[key] = value
    if not fields.get('event'):
        raise ValueError('Supply a nonempty event key')
    ordered = sorted(fields, key=lambda key: _PRIORITY.get(key, len(_PRIORITY)))
    parts = [*(f'{key}={_quote(fields[key])}' for key in ordered), f'time={log_timestamp()}']
    if fields['event'] == 'start':
        return ' '.join(parts)
    lines = [parts[0]]
    for part in parts[1:]:
        if len(lines[-1]) + 1 + len(part) > 120:
            lines.append('  ' + part)
        else:
            lines[-1] += ' ' + part
    return '\n'.join(lines)


def append_log_line(path: Path, record: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as log:
        data = (record + '\n').encode('utf-8')
        if log.seek(0, SEEK_END):
            log.seek(-1, SEEK_END)
            if log.read(1) != b'\n':
                data = b'\n' + data
        log.write(data)


def log_events(path: Path, event: str) -> Iterator[dict[str, str]]:
    """Read matching logfmt records, including their indented continuations."""
    prefix = f'event={event}'
    record = []
    with path.open(encoding='utf-8') as log:
        for line in log:
            if record and line.startswith('  '):
                record.append(line.strip())
                continue
            if record:
                yield _fields(path, record)
                record = []
            if line.startswith(prefix) and line[len(prefix):len(prefix) + 1].isspace():
                record.append(line.strip())
        if record:
            yield _fields(path, record)


def _fields(path: Path, record: list[str]) -> dict[str, str]:
    try:
        return dict(word.split('=', 1) for word in shlex.split(' '.join(record)))
    except ValueError as error:
        raise ValueError(f'Invalid Builder log record in {path}: {error}') from error


def started_terminals(path: Path) -> list[str]:
    return list(dict.fromkeys(fields['terminal'] for fields in log_events(path, 'start') if fields.get('terminal')))
