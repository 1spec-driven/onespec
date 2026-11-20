"""Launch onebuild through a configured terminal without shell interpolation."""

import argparse
import json
import math
import re
import subprocess
import sys
import uuid
from pathlib import Path

if __package__:
    from .authoritems import open_items
    from .config import builder_commands, builder_settings, close_words, command_for_builder, command_words as _words, launcher_words, read_config, resolve_builder_program, validate_settings, wait_words
else:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from authoritems import open_items
    from config import builder_commands, builder_settings, close_words, command_for_builder, command_words as _words, launcher_words, read_config, resolve_builder_program, validate_settings, wait_words

_MAX_INPUT_BYTES = 1024 * 1024
_KEYS = ('review', 'builder')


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
            if re.search(r'(?m)^\s*(?:-\s*)?executor:', section):
                raise ValueError(f'Retired executor: setting in {path}; use builder:.')
            for key, value in re.findall(r'(?m)^\s*(?:-\s*)?(review|builder):\s*([^\n]+)', section):
                value = value.strip().strip('`')
                if key in local and local[key] != value:
                    raise ValueError(f'Conflicting OneSpec {key} settings in {directory}; reconcile AGENTS.md and CLAUDE.md.')
                local[key] = value
        resolved.update(builder_settings(local, directory))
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


def _allow_paths(spec: Path, build: str) -> list[Path]:
    text = _text(spec)
    heading = re.search(r'(?m)^#{2,4}\s+' + re.escape(build) + r'\b[^\n]*\n', text)
    section = re.split(r'(?m)^#{1,3}\s+', text[heading.end():], maxsplit=1)[0]
    paths = []
    fence = ''
    for line in section.splitlines():
        marker = re.match(r'^\s*(`{3,}|~{3,})(.*)$', line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = ''
        elif marker:
            fence = marker[1]
        elif match := re.match(r'^\s*ALLOW: write (.+?)\s*$', line):
            path = Path(match[1]).expanduser()
            if not path.is_absolute():
                raise ValueError(f'ALLOW: write requires an absolute path in {spec}: {match[1]}')
            paths.append(path)
    if fence:
        raise ValueError(f'Unterminated code fence in {spec}.')
    return list(dict.fromkeys(paths))


def _codex_permissions(cwd: Path, paths: list[Path]) -> list[str]:
    try:
        result = subprocess.run(['git', '-C', str(cwd), 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f'Cannot read the repository git directory in {cwd}: {error}') from error
    if result.returncode:
        raise ValueError(f'Cannot identify the repository git directory in {cwd}: {result.stderr.strip()}')
    common = Path(result.stdout.strip())
    if not result.stdout.strip() or not common.is_absolute():
        raise ValueError(f'Cannot identify an absolute repository git directory in {cwd}.')
    filesystem = ', '.join(f'{json.dumps(str(path))}="write"' for path in dict.fromkeys([common, *paths]))
    profile = 'permissions.onespec-build={extends=":workspace", filesystem={' + filesystem + '}}'
    return ['-c', 'approval_policy="never"', '-c', profile, '-c', 'default_permissions="onespec-build"']


def launch(spec: Path, *, skill: Path, builder: str | None = None, executor: str | None = None, config: Path | None = None,
           cwd: Path | None = None, name: str | None = None, redo: int = 0) -> dict[str, str]:
    if executor is not None:
        raise ValueError('Retired executor: invocation override; use builder: (or --builder instead of --executor).')
    if type(redo) is not int or redo < 0:
        raise ValueError('redo must be a non-negative integer.')
    cwd = Path.cwd() if cwd is None else cwd
    build = _build_id(spec)
    items = [f'{spec}:{line}: {action}' for line, action in open_items(spec, dispatch=build)]
    if items:
        raise ValueError('Open author items block dispatch:\n' + '\n'.join(items))
    location, data = read_config(config)
    settings = {'review': 'on-demand', 'builder': 'self'}
    configured = data.get('settings', {})
    if not isinstance(configured, dict):
        raise ValueError(f'settings must be a table in {location}')
    configured = builder_settings(configured, location)
    settings.update({key: configured[key] for key in _KEYS if key in configured})
    settings.update(_project_settings(cwd))
    override = {}
    if builder is not None:
        override['builder'] = builder
    settings.update(builder_settings(override, Path('invocation')))
    validate_settings(settings, location)
    selected = settings['builder']
    table = builder_commands(data, location)
    if selected == 'self':
        return {'build': build, 'builder': 'self'}
    if selected not in table:
        raise ValueError(f'Unknown builder {selected!r} in {location}; configure builders.{selected}.command.')
    entry = table[selected]
    builder_command = command_for_builder(selected, entry, location)
    paths = _allow_paths(spec, build)
    permission_args = _codex_permissions(cwd, paths) if entry.get('permissions') == 'codex' else []
    launcher = data.get('launcher', {})
    template = launcher.get('command') if isinstance(launcher, dict) else None
    if not isinstance(template, str) or not template.strip():
        raise ValueError(f'Missing launcher.command in {location}; no Builder was started.')
    words = launcher_words(template)
    if not skill.is_file():
        raise ValueError(f'Cannot find the onebuild skill: {skill}')
    program = resolve_builder_program(data, selected, builder_command)
    name = name or 'onebuild-' + uuid.uuid4().hex[:12]
    task = f'Execute build {build}: apply the onebuild skill at {json.dumps(str(skill.resolve()))} to the change spec {json.dumps(str(spec.resolve()))}.\nbuilder: self\nterminal: {name}'
    if redo:
        task += (f'\nredo: {redo}\nPrint the start line exactly: OneSpec build: {build} redo={redo}'
                 '\nSkip every live step in the original plan. A redo repeats code work only; '
                 'write nothing outside its worktree and temporary directories. '
                 'Log each skipped live step in the Builder log as event=skip reason=redo.')
    values = {'{name}': [name], '{cwd}': [str(cwd.resolve())], '{builder_command}': [*_words(builder_command), *permission_args], '{task}': [task]}
    argv = [argument for word in words for argument in values.get(word, [word])]
    try:
        result = subprocess.run(argv, cwd=cwd, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f'Builder launcher failed for {name}: {error}. A terminal may remain; inspect it before retrying.') from error
    if result.returncode:
        raise RuntimeError(f'Builder launcher exited with status {result.returncode} for {name}. Inspect its output and any remaining terminal before retrying.')
    return {'build': build, 'builder': selected, 'terminal': name,
            'program': program.executable, 'environment': program.environment,
            'permissions': 'codex allowlist; approval never' if permission_args else 'Builder runs with its own permissions'}


def wait_terminal(name: str, seconds: float, *, config: Path | None = None) -> dict[str, str]:
    if not math.isfinite(seconds) or not 0 <= seconds <= 3600:
        raise ValueError('Wait limit must be between 0 and 3600 seconds.')
    _, data = read_config(config)
    template = data.get('launcher', {}).get('wait')
    if template is None:
        return {'terminal': name, 'reason': 'Planner is not watching; configure launcher.wait.'}
    command = [name if word == '{name}' else word for word in wait_words(template)]
    try:
        with subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL) as process:
            try:
                code = process.wait(timeout=seconds)
            except subprocess.TimeoutExpired:
                process.terminate()
                try:
                    process.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                return {'terminal': name, 'reason': 'limit'}
            finally:
                if process.poll() is None:
                    original = sys.exception()
                    try:
                        process.kill()
                        process.wait()
                    except (OSError, subprocess.SubprocessError) as cleanup:
                        if original is None:
                            raise
                        original.add_note(f'Cannot stop launcher wait: {cleanup}')
    except OSError as error:
        raise RuntimeError(f'Cannot run launcher wait for {name}: {error}') from error
    if code:
        raise RuntimeError(f'Launcher wait exited with status {code}; inspect terminal {name}.')
    return {'terminal': name, 'reason': 'terminal stopped'}


def close_terminal(name: str, *, config: Path | None = None) -> dict[str, str | int]:
    _, data = read_config(config)
    template = data.get('launcher', {}).get('close')
    if template is None:
        return {'terminal': name, 'reason': 'Terminal stays open; configure launcher.close.'}
    command = [name if word == '{name}' else word for word in close_words(template)]
    try:
        result = subprocess.run(command, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f'Cannot close terminal {name}: {error}; inspect the terminal before retrying.') from error
    if result.returncode:
        raise RuntimeError(f'Launcher close exited with status {result.returncode} for {name}; inspect the terminal before retrying.')
    return {'terminal': name, 'reason': 'terminal closed', 'exit_code': result.returncode}


def main() -> None:
    parser = argparse.ArgumentParser(description='Dispatch a planned onebuild through its configured launcher.')
    parser.add_argument('spec', type=Path, nargs='?')
    terminal = parser.add_mutually_exclusive_group()
    terminal.add_argument('--wait', metavar='TERMINAL')
    terminal.add_argument('--close', metavar='TERMINAL')
    parser.add_argument('--seconds', type=float, default=60)
    parser.add_argument('--builder')
    parser.add_argument('--executor', help=argparse.SUPPRESS)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--name')
    args = parser.parse_args()
    try:
        if args.close is not None:
            if args.spec is not None:
                parser.error('Do not pass a change spec with --close.')
            result = close_terminal(args.close, config=args.config)
        elif args.wait is not None:
            if args.spec is not None:
                parser.error('Do not pass a change spec with --wait.')
            result = wait_terminal(args.wait, args.seconds, config=args.config)
        else:
            if args.spec is None:
                parser.error('Pass a change spec, --wait TERMINAL or --close TERMINAL.')
            result = launch(args.spec, builder=args.builder, executor=args.executor, config=args.config, name=args.name,
                            skill=Path(__file__).with_name('SKILL.md'))
    except (ValueError, RuntimeError, OSError) as error:
        print(f'onebuild: {error}', file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
