"""Confirm builder startup and answer known trust dialogs in the chosen checkout."""

import json
import re
import shutil
import subprocess
import time
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

_START_TIMEOUT = 20.0
_TASK_PREFIX_CHARS = 64
_ASSIGNMENT = re.compile(r'[A-Za-z_][A-Za-z0-9_]*=')


@dataclass(frozen=True)
class _TrustDialog:
    program: str
    markers: tuple[str, ...]
    keys: tuple[str, ...]


_TRUST_DIALOGS = (
    _TrustDialog('claude', ('Claude Code running in Bypass Permissions mode', 'Yes, I accept'), ('down', 'enter')),
    _TrustDialog('muse', ('Do you trust this workspace?',), ('enter',)),
    _TrustDialog('codex', ('Trust this folder?',), ('enter',)),
    _TrustDialog('grok', ('Do you trust the contents of this directory?', 'Grok Build'), ('y',)),
    _TrustDialog('cursor-agent', ('Workspace Trust Required',), ('a',)),
)


def _call(binary: str, args: list[str], name: str, deadline: float) -> str:
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise RuntimeError(f'Task startup deadline reached for terminal {name}; inspect it with hc read {name}. The terminal is left running; the task was not resent.')
    try:
        result = subprocess.run([binary, *args], capture_output=True, text=True, timeout=min(10, remaining), check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f'hc {args[0]} failed for terminal {name}: {error}. A terminal may remain; inspect it before retrying. The task was not resent.') from error
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or f'exit status {result.returncode}'
        raise RuntimeError(f'hc {args[0]} failed for terminal {name}: {detail}. A terminal may remain; inspect it before retrying. The task was not resent.')
    return result.stdout


def _object(raw: str, name: str) -> dict:
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError('expected an object')
        return data
    except ValueError as error:
        raise RuntimeError(f'Cannot read hc response for terminal {name}; inspect it with hc read {name}. The terminal is left running; the task was not resent.') from error


def _program_index(command: Sequence[str]) -> int:
    """Index of the agent program, after a leading `env` and its KEY=value words."""
    if not command or Path(command[0]).name != 'env':
        return 0
    at = 1
    while at < len(command) and _ASSIGNMENT.match(command[at]):
        at += 1
    return at


def launch_hc(name: str, cwd: Path, builder: Sequence[str], task: str, *, timeout: float = _START_TIMEOUT) -> None:
    """Start once, answer a matching trust dialog once, and observe task delivery."""
    if not builder or not task.strip():
        raise ValueError('Supply a Builder command and a non-empty task.')
    binary = shutil.which('hc')
    if binary is None:
        raise RuntimeError(f'hc is not executable on PATH; terminal {name} was not started.')
    command = list(builder)
    at = _program_index(command)
    program = Path(command[at]).name.removesuffix('.exe') if at < len(command) else ''
    if program == 'codex' and '--no-daemon' not in command:
        command.insert(at + 1, '--no-daemon')
    prefix = ' '.join(task.split())[:_TASK_PREFIX_CHARS]
    deadline = time.monotonic() + timeout
    _call(binary, ['run', '--bg', '--name', name, '--cwd', str(cwd), *command, task], name, deadline)
    answered = False
    while True:
        terminal = _object(_call(binary, ['get', '--json', name], name, deadline), name)
        screen = _object(_call(binary, ['read', '--json', name], name, deadline), name).get('text')
        if not isinstance(screen, str):
            raise RuntimeError(f'Cannot read screen for terminal {name}; the terminal is left running. Inspect it with hc read {name}; the task was not resent.')
        if terminal.get('state') == 'finished':
            raise RuntimeError(f'Terminal {name} exited before task delivery was confirmed; inspect it with hc read {name}. The task was not resent.')
        dialog = next((entry for entry in _TRUST_DIALOGS
                       if entry.program == program and all(marker in screen for marker in entry.markers)), None)
        if dialog is not None and not answered:
            for key in dialog.keys:
                _call(binary, ['keys', name, key], name, deadline)
            answered = True
        else:
            status = terminal.get('status')
            status = status.get('state') if isinstance(status, dict) else status
            if status in ('blocked', 'error') and dialog is None:
                raise RuntimeError(f'Unrecognized blocking screen in terminal {name}; inspect it with hc read {name}. The terminal is left running; the task was not resent.')
            if prefix in ' '.join(screen.split()) or status == 'working':
                return
        # Wait on hc's output/status events, then read again; never delay blindly.
        _call(binary, ['wait', '--json', name, '--output', prefix, '--timeout', '1'], name, deadline)
