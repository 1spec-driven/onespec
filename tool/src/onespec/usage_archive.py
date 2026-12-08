"""Retain attributed usage rows independently of agent session logs."""

import math
from pathlib import Path

from filelock import Timeout

from onespec.archive import append_record, locked_records, with_agent_key
from onespec.build_usage import BuildUsage
from onespec.usage import Usage, usage_identity

_MAX_USAGE_ROWS = 1_000_000


def _validate(record: dict) -> Usage:
    if record['schema_version'] != 1:
        raise ValueError('unsupported usage archive format')
    for key in ('project', 'build'):
        if not isinstance(record[key], str) or not record[key]:
            raise ValueError(f'missing {key}')
    if type(record['redo']) is not int or record['redo'] < 0:
        raise ValueError('invalid redo')
    if record['remote'] is not None and not isinstance(record['remote'], str):
        raise ValueError('invalid remote')
    started = record['execution_started_at']
    if started is not None and (type(started) not in (int, float) or not math.isfinite(started)):
        raise ValueError('invalid execution start')
    executor = record['executor']
    for key in ('agent', 'model', 'effort', 'attribution'):
        if not isinstance(executor[key], str) or not executor[key]:
            raise ValueError('invalid executor identity')
    row = Usage(**record['usage'])
    for key in ('agent', 'session', 'project', 'timestamp', 'model', 'cost_source', 'price_digest'):
        if not isinstance(getattr(row, key), str) or not getattr(row, key):
            raise ValueError('invalid usage identity')
    if not isinstance(row.source_call, str) or type(row.usage_available) is not bool:
        raise ValueError('invalid usage source')
    for key in ('input_tokens', 'output_tokens', 'cache_write_tokens', 'cache_read_tokens'):
        value = getattr(row, key)
        if value is not None and (type(value) is not int or value < 0):
            raise ValueError('invalid token count')
    if row.cost is not None and (type(row.cost) not in (int, float) or not math.isfinite(row.cost) or row.cost < 0):
        raise ValueError('invalid usage cost')
    return row


def _merge_usage(path: Path, live: list[BuildUsage], *, write: bool) -> list[BuildUsage]:
    warnings: list[str] = []
    entries: dict[tuple[str, ...], dict] = {}
    with locked_records(path, warnings, write=write) as records:
        for record in records:
            try:
                record = {**record, 'executor': with_agent_key(record['executor']),
                          'usage': with_agent_key(record['usage'])}
                row = _validate(record)
            except (KeyError, TypeError, ValueError) as error:
                raise ValueError(f'Unreadable usage in {path}; preserve the archive and repair the record.') from error
            entries[usage_identity(row)] = record
            if len(entries) > _MAX_USAGE_ROWS:
                raise ValueError(f'Usage archive is too large to process: {path}')
        if warnings:
            raise ValueError('; '.join(warnings))
        for group in live:
            for row, executor in zip(group.usage, group.attributions, strict=True):
                identity = usage_identity(row)
                if identity in entries:
                    previous = entries[identity]
                    if (previous['executor']['effort'] == 'unknown' and executor['effort'] != 'unknown'
                            and (previous['project'], previous['build'], previous['redo']) == (group.project, group.build, group.redo)
                            and all(previous['executor'][key] == executor[key] for key in ('agent', 'model'))):
                        enriched = {**previous, 'executor': executor}
                        if write:
                            append_record(path, enriched)
                        entries[identity] = enriched
                    continue
                if len(entries) == _MAX_USAGE_ROWS:
                    raise ValueError(f'Usage archive is too large to process: {path}')
                record = {'schema_version': 1, 'project': group.project, 'build': group.build, 'redo': group.redo,
                          'remote': group.remote, 'execution_started_at': group.execution_started_at,
                          'executor': executor, 'usage': row.record()}
                _validate(record)
                if write:
                    append_record(path, record)
                entries[identity] = record
    groups: dict[tuple[str, str, int], BuildUsage] = {}
    for entry in entries.values():
        key = entry['project'], entry['build'], entry['redo']
        group = groups.setdefault(key, BuildUsage(*key[:2], redo=key[2], remote=entry['remote']))
        started = entry['execution_started_at']
        if started is not None:
            group.execution_started_at = min(group.execution_started_at, started) if group.execution_started_at is not None else started
        row = Usage(**entry['usage'])
        group.usage.append(row)
        group.attributions.append(entry['executor'])
        if entry['executor'] not in group.executors:
            group.executors.append(entry['executor'])
        if row.agent == 'grok-session' and not group.warnings:
            group.warnings.append('Grok usage has session totals only; attribution uses the session timestamp.')
    return [group for _, group in sorted(groups.items())]


def read_usage(path: Path, live: list[BuildUsage]) -> list[BuildUsage]:
    """Combine archived and live usage without changing the archive."""
    try:
        return _merge_usage(path, live, write=False)
    except Timeout as error:
        raise ValueError(f'Usage archive is busy: {path}; retry the command.') from error


def archive_usage(path: Path, live: list[BuildUsage]) -> list[BuildUsage]:
    """Append new rows once; retain earlier appends if a later write fails."""
    try:
        return _merge_usage(path, live, write=True)
    except Timeout as error:
        raise ValueError(f'Usage archive is busy: {path}; retry the command.') from error
    except (OSError, RuntimeError) as error:
        raise RuntimeError(f'Cannot archive usage in {path}: {error}. Earlier usage remains; retry after correcting the error.') from error
