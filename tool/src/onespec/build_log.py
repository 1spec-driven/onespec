"""Read OneSpec Builder log records."""

import shlex
from collections.abc import Iterator
from pathlib import Path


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
