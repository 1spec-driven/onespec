"""Capture changed Claude Code quota values from its documented status-line input."""

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO, TextIO

from filelock import FileLock, Timeout

from onespec.meters import _window, append_record, last_readings
from onespec.telemetry import archive_directory

_MAX_INPUT_BYTES = 1024 * 1024


def read_input(source: BinaryIO | TextIO) -> dict:
    raw = source.read(_MAX_INPUT_BYTES + 1)
    data = raw.encode('utf-8') if isinstance(raw, str) else raw
    if len(data) > _MAX_INPUT_BYTES:
        raise ValueError('Claude status-line input exceeds 1 MiB.')
    parsed = json.loads(data)
    if not isinstance(parsed, dict):
        raise ValueError('Claude status-line input must be a JSON object.')
    return parsed


def capture_statusline(data: dict, record: Path | None = None) -> str:
    try:
        model = data['model']['id']
        session = data['session_id']
        if not isinstance(model, str) or not model or not isinstance(session, str) or not session:
            raise ValueError('Claude status-line input must identify its model and session.')
        effort_data = data.get('effort')
        rates = data.get('rate_limits')
        if effort_data is not None and not isinstance(effort_data, dict):
            raise ValueError('effort must be an object')
        if rates is not None and not isinstance(rates, dict):
            raise ValueError('rate_limits must be an object')
        effort = (effort_data or {}).get('level') or 'unknown'
        if not isinstance(effort, str):
            raise ValueError('effort level must be text')
        rates = {} if rates is None else rates
        windows = [_window(name, rates[key]['used_percentage'], rates[key]['resets_at'], minutes)
                   for key, name, minutes in [('five_hour', 'window', 300), ('seven_day', 'weekly', 10080)] if rates.get(key) is not None]
    except (KeyError, TypeError, AttributeError, ValueError, OverflowError) as error:
        raise ValueError(f'Claude sent unreadable quota data: {error}') from error
    if not windows:
        return f'{model} | quota pending'
    entry = {'agent': 'claude', 'status': 'reading', 'observed_at': datetime.now(UTC).isoformat(),
             'plan': 'unknown', 'model': model, 'effort': effort, 'session': session, 'windows': windows}
    record = archive_directory() / 'meters.jsonl' if record is None else record
    record.parent.mkdir(parents=True, exist_ok=True)
    try:
        with FileLock(str(record) + '.lock', timeout=1):
            latest, warnings = last_readings(record)
            if warnings:
                raise ValueError(f'Quota archive has unreadable records: {record}; preserve the archive and repair those records.')
            previous = latest.get('claude', {})
            if any(previous.get(key) != entry[key] for key in ('model', 'effort', 'session', 'windows')):
                append_record(record, entry)
    except Timeout as error:
        raise ValueError(f'Quota archive is busy: {record}; retry the status line.') from error
    names = {'window': '5h', 'weekly': '7d'}
    return model + ' | ' + ' | '.join(f'{names[window["name"]]} {window["used_percent"]:g}%' for window in windows)
