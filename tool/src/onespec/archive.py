"""Append bounded telemetry records without dropping damaged archive content."""

import json
import os
from collections.abc import Generator, Iterator
from contextlib import closing, contextmanager
from pathlib import Path

from filelock import FileLock

_MAX_RECORD_BYTES = 1024 * 1024
_MAX_WARNINGS = 1000


def with_agent_key(record: dict) -> dict:
    """Expose the current agent field while leaving the stored record intact."""
    if 'host' not in record:
        return record
    current = dict(record)
    current.setdefault('agent', current.pop('host'))
    return current


def append_record(path: Path, record: dict) -> None:
    data = (json.dumps(record) + '\n').encode('utf-8')
    if len(data) > _MAX_RECORD_BYTES:
        raise RuntimeError(f'Telemetry record is too large to append to {path}.')
    path.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        if os.fstat(descriptor).st_size:
            os.lseek(descriptor, -1, os.SEEK_END)
            if os.read(descriptor, 1) != b'\n':
                data = b'\n' + data
        if os.write(descriptor, data) != len(data):
            raise RuntimeError(f'Could not append a complete telemetry record to {path}; preserve the archive and retry.')
    finally:
        os.close(descriptor)



@contextmanager
def locked_records(path: Path, warnings: list[str], *, write: bool) -> Iterator[Iterator[dict]]:
    """Hold a lock while using an existing archive or preparing to write one."""
    if write:
        path.parent.mkdir(parents=True, exist_ok=True)
    elif not path.exists():
        yield iter(())
        return
    with FileLock(str(path) + '.lock', timeout=10), closing(iter_records(path, warnings)) as records:
        yield records


def iter_records(path: Path, warnings: list[str]) -> Generator[dict]:
    if not path.exists():
        return
    with path.open('rb') as source:
        while line := source.readline(_MAX_RECORD_BYTES + 1):
            if len(line) > _MAX_RECORD_BYTES:
                raise RuntimeError(f'Telemetry archive has an oversized record: {path}')
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                if not isinstance(entry, dict):
                    raise ValueError('expected an object')
                yield with_agent_key(entry)
            except (ValueError, TypeError):
                warn(warnings, f'Unreadable telemetry archive record in {path}; preserved as is.')



def warn(warnings: list[str], message: str) -> None:
    if message in warnings:
        return
    if len(warnings) >= _MAX_WARNINGS:
        raise RuntimeError('Too many unreadable telemetry records to report safely; source files are preserved.')
    warnings.append(message)
