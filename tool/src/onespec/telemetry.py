"""Manage local telemetry scheduling and Claude settings."""

from __future__ import annotations

import json
import os
import plistlib
import re
import shlex
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from filelock import FileLock

from onespec.archive import iter_records
from onespec.config import archive_directory

LABEL = 'io.onespec.runs'
METER_LABEL = 'io.onespec.meters'
_MAX_SETTINGS_BYTES = 1024 * 1024
_UNIT_OWNER = b'# Managed by onespec tele setup\n'


def collect_health(path: Path, *, now: datetime) -> list[str]:
    warnings: list[str] = []
    last_attempt = None
    last_result = None
    last_error = None
    last_success = None
    for record in iter_records(path, warnings):
        try:
            started = datetime.fromisoformat(record['started_at'])
            if started.tzinfo is None or record['result'] not in ('success', 'error'):
                raise ValueError('invalid collect record')
        except (KeyError, TypeError, ValueError):
            message = f'Unreadable collect record in {path}; preserved as is.'
            if message not in warnings:
                warnings.append(message)
            continue
        if last_attempt is None or started >= last_attempt:
            last_attempt = started
            last_result = record['result']
            last_error = record.get('error')
        if record['result'] == 'success' and (last_success is None or started > last_success):
            last_success = started
    if last_success is None:
        warning = 'No successful telemetry collect is recorded.'
    elif now - last_success > timedelta(hours=26):
        warning = f'Last successful telemetry collect started over 26 hours ago ({last_success.isoformat()}).'
    else:
        return warnings
    if last_result == 'error':
        warning += f' Last attempt failed: {last_error}.'
    return [*warnings, warning]


@dataclass(frozen=True)
class LaunchAgentInstallation:
    plist_path: Path
    record_path: Path
    stderr_path: Path


def _launchctl(*args: str) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(['launchctl', *args], capture_output=True, text=True, timeout=30, check=False)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f'Timed out running launchctl {args[0]} for telemetry.') from error


def _require_success(result: subprocess.CompletedProcess[str], action: str) -> None:
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or f'launchctl exited with status {result.returncode}'
        raise RuntimeError(f'Could not {action} the telemetry agent: {detail}')


def _plist_path(home: Path, label: str = LABEL) -> Path:
    return home / 'Library' / 'LaunchAgents' / f'{label}.plist'


def _require_idle(current: subprocess.CompletedProcess[str], action: str) -> None:
    # The first count describes the job; nested resource coalitions can stay active while it is idle.
    active_count = re.search(r'^\s*active count = (\d+)\s*$', current.stdout, re.MULTILINE)
    if current.returncode == 0 and (
        'state = running' in current.stdout
        or (active_count is not None and int(active_count[1]) > 0)
    ):
        raise RuntimeError(f'Telemetry collection is running. Retry {action} after it finishes.')


def _is_registered(service: str, label: str = LABEL) -> tuple[bool, subprocess.CompletedProcess[str]]:
    current = _launchctl('print', service)
    if current.returncode == 0:
        return True, current
    if current.returncode == 113 and f'Could not find service "{label}"' in current.stderr:
        return False, current
    _require_success(current, 'inspect')
    return False, current


def remove_launch_agent(*, home_dir: Path | None = None, label: str = LABEL) -> Path:
    """(spec) Local telemetry / Removal

    Unload the agent and remove its plist while preserving telemetry files.
    """
    if sys.platform != 'darwin':
        raise RuntimeError('Daily telemetry removal requires macOS.')
    home = Path.home() if home_dir is None else home_dir
    plist = _plist_path(home, label)
    service = f'gui/{os.getuid()}/{label}'
    registered, current = _is_registered(service, label)
    if registered:
        _require_idle(current, 'removal')
        _require_success(_launchctl('bootout', service), 'unload')
        registered, _ = _is_registered(service, label)
        if registered:
            raise RuntimeError('Daily telemetry agent is still registered. Retry removal.')
    plist.unlink(missing_ok=True)
    return plist


def setup_launch_agent(
    product_root: Path, *, home_dir: Path | None = None, executable: Path | None = None, label: str = LABEL
) -> LaunchAgentInstallation:
    """(spec) Local telemetry / Daily collection

    Register daily collection without replacing the existing run archive.
    """
    if sys.platform != 'darwin':
        raise RuntimeError('Daily telemetry setup requires macOS.')
    home = Path.home() if home_dir is None else home_dir
    command = Path(sys.executable).parent / 'onespec' if executable is None else executable
    # Keep the virtual-environment entry point rather than resolving its Python symlink.
    command = command.absolute()
    if not command.is_file() or not os.access(command, os.X_OK):
        raise RuntimeError(f'No executable onespec command at {command}; sync the project environment and retry.')
    root = product_root.resolve()
    directory = archive_directory(home)
    paths = LaunchAgentInstallation(
        _plist_path(home, label),
        directory / ('meters.jsonl' if label == METER_LABEL else 'runs.jsonl'),
        directory / 'stderr.log',
    )
    config = {
        'Label': label,
        'ProgramArguments': [str(command), 'tele', 'collect'],
        'WorkingDirectory': str(root),
        'EnvironmentVariables': {'PATH': os.environ.get('PATH', os.defpath)},
        'StartCalendarInterval': {'Hour': 9, 'Minute': 0},
        'RunAtLoad': True,
        'StandardOutPath': os.devnull,
        'StandardErrorPath': str(paths.stderr_path),
    }
    if label == METER_LABEL:
        config['ProgramArguments'] = [str(command), 'tele', 'meters']
        config.pop('StartCalendarInterval')
        config['StartInterval'] = 1800
    contents = plistlib.dumps(config)
    service = f'gui/{os.getuid()}/{label}'
    current = _launchctl('print', service)
    previous = paths.plist_path.read_bytes() if paths.plist_path.exists() else None
    if current.returncode == 0 and previous == contents:
        return paths
    _require_idle(current, 'setup')
    migrate_archives(root / 'telemetry', directory)
    directory.mkdir(parents=True, exist_ok=True)
    paths.plist_path.parent.mkdir(parents=True, exist_ok=True)
    if current.returncode == 0:
        _require_success(_launchctl('bootout', service), 'unload')
    paths.plist_path.write_bytes(contents)
    _require_success(_launchctl('bootstrap', f'gui/{os.getuid()}', str(paths.plist_path)), 'load')
    _require_success(_launchctl('print', service), 'verify')
    return paths


def _systemctl(*args: str) -> None:
    command = ['systemctl', '--user', *args]
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=30, check=False)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f'Timed out running {shlex.join(command)}.') from error
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or f'exited with status {result.returncode}'
        raise RuntimeError(f'{shlex.join(command)}: {detail}')


def _systemd_directory() -> Path:
    return Path(os.environ.get('XDG_CONFIG_HOME') or Path.home() / '.config') / 'systemd' / 'user'


def _owned_units(paths: list[Path]) -> dict[Path, bytes]:
    units = {}
    for path in paths:
        if not path.is_symlink() and not path.exists():
            continue
        if not path.is_symlink() and path.is_file():
            with path.open('rb') as source:
                if source.read(len(_UNIT_OWNER)) == _UNIT_OWNER:
                    units[path] = _UNIT_OWNER + source.read()
                    continue
        raise RuntimeError(f'Telemetry unit was not written by OneSpec: {path}')
    return units


def _write_unit(path: Path, contents: bytes) -> None:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as target:
        temporary = Path(target.name)
        try:
            target.write(contents)
            target.close()
            temporary.chmod(0o644)
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _unit_value(value: str) -> str:
    return json.dumps(value.replace('%', '%%'), ensure_ascii=False)


def setup_systemd() -> tuple[Path, Path]:
    executable = (Path(sys.executable).parent / 'onespec').absolute()
    if not executable.is_file() or not os.access(executable, os.X_OK):
        raise RuntimeError(f'No executable onespec command at {executable}; sync the project environment and retry.')
    directory = _systemd_directory()
    directory.mkdir(parents=True, exist_ok=True)
    path = _unit_value(f'PATH={os.environ.get("PATH", os.defpath)}')
    state = _unit_value(f'XDG_STATE_HOME={archive_directory().parent.absolute()}')
    units = {}
    timers = (directory / f'{LABEL}.timer', directory / f'{METER_LABEL}.timer')
    for timer, command, calendar in (
        (timers[0], 'collect', 'OnCalendar=*-*-* 09:00:00\nPersistent=true\n'),
        (timers[1], 'meters', 'OnCalendar=*:00,30\n'),
    ):
        units[timer.with_suffix('.service')] = (
            f'[Unit]\nDescription=OneSpec telemetry {command}\n\n[Service]\nType=oneshot\n'
            f'ExecStart=:{_unit_value(str(executable))} tele {command}\n'
            f'Environment={path}\nEnvironment={state}\nStandardOutput=null\n'
        )
        units[timer] = (
            f'[Unit]\nDescription=Schedule OneSpec telemetry {command}\n\n[Timer]\n'
            f'{calendar}\n[Install]\nWantedBy=timers.target\n'
        )
    with FileLock(str(directory / '.onespec-telemetry.lock'), timeout=10):
        _owned_units(list(units))
        for unit, contents in units.items():
            _write_unit(unit, _UNIT_OWNER + contents.encode())
        _systemctl('daemon-reload')
        _systemctl('enable', '--now', *(timer.name for timer in timers))
    return timers


def remove_systemd() -> Path:
    directory = _systemd_directory()
    if not directory.exists():
        return directory
    paths = [directory / f'{label}.{suffix}' for label in (LABEL, METER_LABEL) for suffix in ('service', 'timer')]
    with FileLock(str(directory / '.onespec-telemetry.lock'), timeout=10):
        units = _owned_units(paths)
        timers = [unit.name for unit in units if unit.suffix == '.timer']
        if timers:
            _systemctl('disable', '--now', *timers)
        if units:
            try:
                for unit in units:
                    unit.unlink()
                _systemctl('daemon-reload')
            except (RuntimeError, OSError):
                for unit, contents in units.items():
                    if not unit.exists():
                        _write_unit(unit, contents)
                raise
    return directory


def migrate_archives(source: Path, target: Path) -> None:
    """Merge legacy archives before deleting sources; keep sources on copy failure."""
    if not source.exists():
        return
    sources = [p for p in source.iterdir() if p.is_file()]
    try:
        target.mkdir(parents=True, exist_ok=True)
        for path in sources:
            destination = target / ('runs.jsonl' if path.name == 'log.jsonl' else path.name)
            previous = destination.read_bytes() if destination.exists() else b''
            available = Counter(previous.splitlines(keepends=False))
            additions: list[bytes] = []
            for line in path.read_bytes().splitlines():
                if available[line]:
                    available[line] -= 1
                else:
                    additions.append(line + b'\n')
            merged = previous
            if additions:
                if merged and not merged.endswith(b'\n'):
                    merged += b'\n'
                merged += b''.join(additions)
            temporary = destination.with_suffix(destination.suffix + '.migrating')
            temporary.write_bytes(merged)
            temporary.replace(destination)
    except OSError as error:
        raise RuntimeError(f'Could not move telemetry from {source} to {target}: {error}. '
                           'The original archives remain; retry setup after correcting the error.') from error
    for path in sources:
        try:
            path.unlink()
        except OSError as error:
            raise RuntimeError(f'Telemetry was copied to {target}, but could not remove {path}: {error}. '
                               'Retry setup to finish cleanup.') from error


def _settings_path() -> Path:
    return Path(os.environ.get('CLAUDE_CONFIG_DIR', str(Path.home() / '.claude'))) / 'settings.json'


def _read_settings(path: Path) -> dict:
    try:
        with path.open('rb') as source:
            raw = source.read(_MAX_SETTINGS_BYTES + 1)
        if len(raw) > _MAX_SETTINGS_BYTES:
            raise ValueError('settings exceed 1 MiB')
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError('settings must be a JSON object')
        return data
    except FileNotFoundError:
        return {}
    except (OSError, ValueError) as error:
        raise ValueError(f'Cannot read Claude settings {path}: {error}') from error


def _our_statusline(entry: object) -> bool:
    if not isinstance(entry, dict) or entry.get('type') != 'command' or not isinstance(entry.get('command'), str):
        return False
    try:
        words = shlex.split(entry['command'], posix=os.name != 'nt')
    except ValueError:
        return False
    runner = Path(words[0].strip('"')).name if words else ''
    if runner not in ('onespec', 'onespec.exe') and not (runner in ('uv', 'uv.exe') and words[1:2] == ['run']):
        return False
    return any(Path(word.strip('"')).name in ('onespec', 'onespec.exe')
               and words[index + 1:index + 3] == ['tele', 'statusline']
               for index, word in enumerate(words))


def _write_settings(path: Path, data: dict) -> None:
    temporary = None
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, delete=False) as target:
            temporary = Path(target.name)
            json.dump(data, target, indent=2)
            target.write('\n')
        if path.exists():
            temporary.chmod(path.stat().st_mode & 0o777)
        temporary.replace(path)
    except OSError as error:
        cleanup = ''
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as cleanup_error:
                cleanup = f'; could not remove temporary settings {temporary}: {cleanup_error}'
        raise OSError(f'Cannot write Claude settings {path}: {error}{cleanup}. Original settings remain; correct the error and retry.') from error


def configure_statusline(*, executable: Path | None = None) -> Path:
    """Keep an existing telemetry command or atomically add it to Claude settings."""
    path = _settings_path()
    data = _read_settings(path)
    if 'statusLine' in data:
        if not _our_statusline(data['statusLine']):
            raise ValueError(f'Claude settings {path} already contain a different statusLine; keep it or remove it before retrying setup.')
        return path
    command = (Path(sys.executable).parent / 'onespec' if executable is None else executable).absolute()
    argv = [str(command), 'tele', 'statusline']
    text = subprocess.list2cmdline(argv) if os.name == 'nt' else shlex.join(argv)
    data['statusLine'] = {'type': 'command', 'command': text}
    _write_settings(path, data)
    return path


def remove_statusline() -> Path:
    """Remove only a recognized telemetry entry, preserving all other settings."""
    path = _settings_path()
    data = _read_settings(path)
    if _our_statusline(data.get('statusLine')):
        del data['statusLine']
        _write_settings(path, data)
    return path
