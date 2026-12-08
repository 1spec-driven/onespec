"""Read legacy frozen build reports as a fallback for unavailable usage."""

from pathlib import Path

from onespec.archive import iter_records, with_agent_key

_MAX_BUILDS = 100_000


def normalize_build_report(report: dict) -> dict:
    """Read legacy build identities and costs using the current report keys."""
    current = dict(with_agent_key(report))
    if 'host_costs' in current:
        current.setdefault('agent_costs', current.pop('host_costs'))
    executors = current.get('executors')
    if isinstance(executors, list):
        current['executors'] = [with_agent_key(entry) if isinstance(entry, dict) else entry for entry in executors]
    return current


def is_completed_report(report: dict) -> bool:
    """Treat legacy frozen ledger reports and builds with a completion status as comparable."""
    if report.get('source') == 'ledger':
        return True
    status = report.get('metrics', {}).get('status') or ''
    return status.startswith(('executed', 'implemented'))


def _key(report: dict) -> tuple[str, str, int]:
    redo = report.get('redo', 0)
    if type(redo) is not int or redo < 0:
        raise ValueError('redo must be a non-negative integer')
    return report['project'], report['build'], redo


def _read_ledger(path: Path) -> dict[tuple[str, str, int], dict]:
    warnings: list[str] = []
    result: dict[tuple[str, str, int], dict] = {}
    for record in iter_records(path, warnings):
        try:
            if record.get('schema_version') != 1:
                raise ValueError('unsupported frozen archive format')
            key = _key(record['report'])
            if any(not isinstance(value, str) or not value for value in key[:2]):
                raise ValueError('missing project or build')
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f'Unreadable frozen build in {path}; preserve the archive and repair the record.') from error
        result[key] = {**record, 'report': normalize_build_report(record['report'])}
        if len(result) > _MAX_BUILDS:
            raise ValueError(f'Frozen build archive is too large to process: {path}')
    if warnings:
        raise ValueError('; '.join(warnings))
    return result


def read_ledger(path: Path) -> dict[tuple[str, str, int], dict]:
    try:
        return _read_ledger(path)
    except OSError as error:
        raise OSError(f'Cannot read frozen build archive {path}: {error}') from error
