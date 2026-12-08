"""Identify repositories from credential-free remote anchors."""

import re
import subprocess
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

from onespec.archive import iter_records
from onespec.telemetry import archive_directory

_MAX_ANCHORS = 100_000
_SCP = re.compile(r'(?:(?P<user>[^/@:]+)@)?(?P<host>[^/:]+):(?P<path>.+)')


def safe_remote(value: str) -> str:
    if '://' in value:
        parsed = urlsplit(value)
        host = parsed.hostname or ''
        if ':' in host:
            host = '[' + host + ']'
        if parsed.port is not None:
            host += ':' + str(parsed.port)
        return urlunsplit((parsed.scheme, host, parsed.path, '', ''))
    match = _SCP.fullmatch(value)
    if match and len(match['host']) > 1:
        # Keep git's conventional SCP form; arbitrary account names are user info.
        prefix = 'git@' if match['user'] == 'git' else ''
        return prefix + match['host'].lower() + ':' + match['path']
    return value


def remote_key(value: str) -> tuple[str, str]:
    safe = safe_remote(value)
    if '://' in safe:
        parsed = urlsplit(safe)
        host, path = parsed.hostname or '', parsed.path
    elif (match := _SCP.fullmatch(safe)) and len(match['host']) > 1:
        host, path = match['host'], match['path']
    else:
        host, path = '', safe
    return host.lower(), path.strip('/').removesuffix('.git')


def origin_remote(project: Path) -> str | None:
    if not project.is_dir():
        return None
    result = subprocess.run(['git', '-C', str(project), 'config', '--local', '--get', 'remote.origin.url'],
                            capture_output=True, text=True, timeout=30, check=False)
    if result.returncode == 1 or 'not in a git directory' in result.stderr or 'not a git repository' in result.stderr or '--local can only be used inside a git repository' in result.stderr:
        return None
    if result.returncode:
        raise RuntimeError(f'Cannot read origin remote for {project}: {result.stderr.strip()}')
    return safe_remote(result.stdout.strip()) or None


def recorded_remotes(home: Path, warnings: list[str]) -> dict[str, set[str]]:
    result: dict[str, set[str]] = {}
    count = 0
    for name in ('runs.jsonl', 'ledger.jsonl'):
        for entry in iter_records(archive_directory(home) / name, warnings):
            report = entry.get('report', entry) if name == 'ledger.jsonl' else entry
            if not isinstance(report, dict):
                continue
            project, remote = report.get('project'), report.get('remote')
            if not isinstance(project, str) or not isinstance(remote, str) or not remote:
                continue
            remotes = result.setdefault(project, set())
            remote = safe_remote(remote)
            if remote not in remotes:
                if count >= _MAX_ANCHORS:
                    raise RuntimeError('Too many project remote anchors to process; archives remain preserved.')
                remotes.add(remote)
                count += 1
    return result
