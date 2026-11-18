"""Launch onebuild through a configured terminal without shell interpolation."""

import argparse
import json
import re
import subprocess
import sys
import uuid
from pathlib import Path

if __package__:
    from .config import command_words as _words, launcher_words, read_config, validate_settings
else:
    sys.dont_write_bytecode = True
    from config import command_words as _words, launcher_words, read_config, validate_settings

_MAX_INPUT_BYTES = 1024 * 1024
_KEYS = ('review', 'executor')


def _text(path: Path) -> str:
    with path.open('rb') as source:
        data = source.read(_MAX_INPUT_BYTES + 1)
    if len(data) > _MAX_INPUT_BYTES:
        raise ValueError(f'OneSpec input exceeds 1 MiB: {path}')
    return data.decode('utf-8')


def _project_settings(cwd: Path) -> dict[str, str]:
    directories = []
    for directory in (cwd, *cwd.parents):
        directories.append(directory)
        if (directory / '.git').exists():
            break
    resolved = {}
    for directory in reversed(directories):
        local = {}
        for name in ('AGENTS.md', 'CLAUDE.md'):
            path = directory / name
            if not path.is_file():
                continue
            text = _text(path)
            heading = re.search(r'(?m)^## OneSpec settings\s*$', text)
            if not heading:
                continue
            section = re.split(r'(?m)^#{1,2} ', text[heading.end():], maxsplit=1)[0]
            for key, value in re.findall(r'(?m)^\s*(?:-\s*)?(review|executor):\s*([^\n]+)', section):
                value = value.strip().strip('`')
                if key in local and local[key] != value:
                    raise ValueError(f'Conflicting OneSpec {key} settings in {directory}; reconcile AGENTS.md and CLAUDE.md.')
                local[key] = value
        resolved.update(local)
    return resolved


def _build_id(spec: Path) -> str:
    text = _text(spec)
    headings = list(re.finditer(r'(?m)^#{2,4}\s+([A-Z]+\d+)\b[^\n]*\n', text))
    planned = []
    for position, heading in enumerate(headings):
        section = text[heading.end():headings[position + 1].start() if position + 1 < len(headings) else len(text)]
        if re.search(r'(?m)^Status:\s*planned,\s*(?:approved|awaiting author checkpoint)', section):
            planned.append(heading[1])
    if len(planned) != 1:
        raise ValueError(f'Change spec must identify exactly one planned build: {spec}')
    return planned[0]


def launch(spec: Path, *, skill: Path, executor: str | None = None, config: Path | None = None,
           cwd: Path | None = None, name: str | None = None) -> dict[str, str]:
    cwd = Path.cwd() if cwd is None else cwd
    location, data = read_config(config)
    settings = {'review': 'on-demand', 'executor': 'self'}
    configured = data.get('settings', {})
    if not isinstance(configured, dict):
        raise ValueError(f'settings must be a table in {location}')
    settings.update({key: configured[key] for key in _KEYS if key in configured})
    settings.update(_project_settings(cwd))
    if executor is not None:
        settings['executor'] = executor
    validate_settings(settings, location)
    selected = settings['executor']
    build = _build_id(spec)
    if selected == 'self':
        return {'build': build, 'executor': 'self'}
    table = data.get('executors', {})
    if not isinstance(table, dict) or selected not in table:
        raise ValueError(f'Unknown executor {selected!r} in {location}; configure executors.{selected}.command.')
    entry = table[selected]
    executor_command = entry.get('command') if isinstance(entry, dict) else None
    launcher = data.get('launcher', {})
    template = launcher.get('command') if isinstance(launcher, dict) else None
    if not isinstance(executor_command, str) or not executor_command.strip():
        raise ValueError(f'Missing executors.{selected}.command in {location}')
    if not isinstance(template, str) or not template.strip():
        raise ValueError(f'Missing launcher.command in {location}; no executor was started.')
    words = launcher_words(template)
    if not skill.is_file():
        raise ValueError(f'Cannot find the onebuild skill: {skill}')
    name = name or 'onebuild-' + uuid.uuid4().hex[:12]
    task = f'Execute build {build}: apply the onebuild skill at {json.dumps(str(skill.resolve()))} to the change spec {json.dumps(str(spec.resolve()))}.\nexecutor: self'
    values = {'{name}': [name], '{cwd}': [str(cwd.resolve())], '{executor_command}': _words(executor_command), '{task}': [task]}
    argv = [argument for word in words for argument in values.get(word, [word])]
    try:
        result = subprocess.run(argv, cwd=cwd, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f'Executor launcher failed for {name}: {error}. A terminal may remain; inspect it before retrying.') from error
    if result.returncode:
        raise RuntimeError(f'Executor launcher exited with status {result.returncode} for {name}. Inspect its output and any remaining terminal before retrying.')
    return {'build': build, 'executor': selected, 'terminal': name}


def main() -> None:
    parser = argparse.ArgumentParser(description='Dispatch a planned onebuild through its configured launcher.')
    parser.add_argument('spec', type=Path)
    parser.add_argument('--executor')
    parser.add_argument('--config', type=Path)
    parser.add_argument('--name')
    args = parser.parse_args()
    try:
        result = launch(args.spec, executor=args.executor, config=args.config, name=args.name,
                        skill=Path(__file__).with_name('SKILL.md'))
    except (ValueError, RuntimeError, OSError) as error:
        print(f'onebuild: {error}', file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
