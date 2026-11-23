"""Launch onebuild through a configured terminal without shell interpolation."""

import argparse
import json
import math
import re
import subprocess
import sys
import threading
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

if __package__:
    from .authoritems import open_items
    from .build_sections import build_sections, find_build_section, is_redo
    from .config import (
        archive_directory, builder_commands, builder_settings, build_logs_setting, close_words,
        command_for_builder, command_words as _words, launcher_words, read_config,
        resolve_builder_program, review_words, validate_settings, wait_words,
    )
else:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from authoritems import open_items
    from build_sections import build_sections, find_build_section, is_redo
    from config import (
        archive_directory, builder_commands, builder_settings, build_logs_setting, close_words,
        command_for_builder, command_words as _words, launcher_words, read_config,
        resolve_builder_program, review_words, validate_settings, wait_words,
    )

_MAX_INPUT_BYTES = 1024 * 1024
_KEYS = ('review', 'builder', 'build_logs')
_REVIEW_TIMEOUT = 30 * 60
_MAX_REVIEW_BYTES = 1024 * 1024
_COUNTS = re.compile(r'(?:[A-Za-z]+ )?core=(?P<core>[0-9]+/[0-9]+/[0-9]+) '
                     r'project=(?P<project>[0-9]+/[0-9]+/[0-9]+)')
_FINDING = re.compile(r'^onespec-finding build=\S+ check=(\S+) severity=(high|medium|low)(?=\s|$)')
_LOCATION = re.compile(r'location=(?:"((?:[^"\\]|\\.)*)"|([^\s]+))')
_SEVERITIES = ('high', 'medium', 'low')


@dataclass(frozen=True)
class _Allowances:
    write_paths: tuple[Path, ...]
    network: bool = False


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
            for key, value in re.findall(r'(?m)^\s*(?:-\s*)?(review|builder|build_logs):\s*([^\n]+)', section):
                value = value.strip().strip('`')
                if key in local and local[key] != value:
                    raise ValueError(f'Conflicting OneSpec {key} settings in {directory}; reconcile AGENTS.md and CLAUDE.md.')
                local[key] = value
        if 'build_logs' in local:
            local['build_logs'] = build_logs_setting(local, directory)
        resolved.update(builder_settings(local, directory))
    return resolved


def _checkout_root(cwd: Path) -> Path:
    for directory in (cwd.resolve(), *cwd.resolve().parents):
        if (directory / '.git').exists():
            return directory
    return cwd.resolve()


def _build_log(cwd: Path, configured: str, build: str, redo: int) -> tuple[Path, Path]:
    configured_path = Path(configured).expanduser()
    if configured_path.is_absolute():
        directory = configured_path
    else:
        directory = _checkout_root(cwd) / configured_path
    filename = f'{build}.redo{redo}.build.log' if is_redo(redo) else f'{build}.build.log'
    return directory, directory / filename


def _build_id(spec: Path) -> str:
    planned = [section.build for section in build_sections(_text(spec), spec)
               if re.search(r'(?m)^Status:\s*planned,\s*(?:approved|awaiting author checkpoint)', section.body)]
    if len(planned) != 1:
        raise ValueError(f'Change spec must identify exactly one planned build: {spec}')
    return planned[0]


def _allowances(spec: Path, build: str) -> _Allowances:
    section = find_build_section(_text(spec), build, spec).body
    paths = []
    network = False
    fence = ''
    for line in section.splitlines():
        marker = re.match(r'^\s*(`{3,}|~{3,})(.*)$', line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = ''
        elif marker:
            fence = marker[1]
        elif match := re.match(r'^\s*ALLOW:\s*(.*?)\s*$', line):
            directive = match[1]
            if directive == 'network':
                network = True
            elif write := re.fullmatch(r'write (.+)', directive):
                path = Path(write[1]).expanduser()
                if not path.is_absolute():
                    raise ValueError(f'ALLOW: write requires an absolute path in {spec}: {write[1]}')
                paths.append(path)
            else:
                raise ValueError(f'Unsupported ALLOW: {directive} in {spec}; use ALLOW: write <absolute path> or ALLOW: network.')
    if fence:
        raise ValueError(f'Unterminated code fence in {spec}.')
    return _Allowances(tuple(dict.fromkeys(paths)), network)


def _flag_value(words: list[str], *flags: str) -> str | None:
    for index, word in enumerate(words):
        for flag in flags:
            if word == flag and index + 1 < len(words):
                return words[index + 1]
            if word.startswith(flag + '='):
                return word[len(flag) + 1:]
    return None


def _muse_settings_path() -> Path:
    return Path.home() / '.config' / 'muse' / 'settings.json'


def resolve_muse_effort(builder_command: str, settings_path: Path | None = None) -> tuple[str, str]:
    """Resolve a Muse Builder's model and effort from its command, then Muse settings."""
    words = _words(builder_command)
    path = _muse_settings_path() if settings_path is None else settings_path
    data: dict = {}
    if path.exists():
        try:
            parsed = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(parsed, dict):
                raise ValueError('expected a JSON object')
            data = parsed
        except (OSError, ValueError, UnicodeError) as error:
            raise ValueError(f'Cannot read Muse settings {path}: {error}') from error
    effort_flag = _flag_value(words, '--reasoning-effort', '--effort')
    model_flag = _flag_value(words, '--model')
    model_value = data.get('model')
    model = model_flag or (model_value if isinstance(model_value, str) and model_value else 'unknown')
    if effort_flag:
        return model, effort_flag
    efforts = data.get('model_reasoning_efforts')
    if isinstance(efforts, dict) and model in efforts and isinstance(efforts[model], str) and efforts[model]:
        return model, efforts[model]
    return model, 'unknown'


def _record_muse_launch(archive: Path, terminal: str, model: str, effort: str) -> None:
    record = {'terminal': terminal, 'host': 'muse', 'model': model, 'effort': effort,
              'started_at': datetime.now(timezone.utc).isoformat()}
    line = json.dumps(record)
    path = archive / 'launches.jsonl'
    try:
        archive.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as target:
            target.write(line + '\n')
    except OSError as error:
        raise RuntimeError(f'The launcher started terminal {terminal}, but recording its Muse launch in {path} failed. '
                           f'{error}\nClose it with the bundled dispatch.py --close {terminal}, or restore write '
                           f'access and append this JSON line to {path} on a new line.\n{line}') from error


def _codex_permissions(cwd: Path, allowances: _Allowances, log_dir: Path | None = None) -> list[str]:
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
    extra = [log_dir] if log_dir is not None else []
    filesystem = ', '.join(f'{json.dumps(str(path))}="write"' for path in dict.fromkeys([common, *allowances.write_paths, *extra]))
    network = ', network={enabled=true}' if allowances.network else ''
    profile = 'permissions.onespec-build={extends=":workspace", filesystem={' + filesystem + '}' + network + '}'
    return ['-c', 'approval_policy="never"', '-c', profile, '-c', 'default_permissions="onespec-build"']


def launch(spec: Path, *, skill: Path, builder: str | None = None, executor: str | None = None, config: Path | None = None,
           cwd: Path | None = None, name: str | None = None, redo: int = 0,
           archive: Path | None = None, muse_settings: Path | None = None) -> dict[str, str]:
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
    project_settings = _project_settings(cwd)
    settings.update(project_settings)
    override = {}
    if builder is not None:
        override['builder'] = builder
    settings.update(builder_settings(override, Path('invocation')))
    validate_settings(settings, location)
    selected = settings['builder']
    build_logs = project_settings.get('build_logs') or build_logs_setting(configured, location)
    log_directory, log_path = _build_log(cwd, build_logs, build, redo)
    table = builder_commands(data, location)
    allowances = _Allowances(()) if is_redo(redo) else _allowances(spec, build)
    if selected == 'self':
        return {'build': build, 'builder': 'self', 'build_log': str(log_path)}
    if selected not in table:
        raise ValueError(f'Unknown builder {selected!r} in {location}; configure builders.{selected}.command.')
    entry = table[selected]
    builder_command = command_for_builder(selected, entry, location)
    try:
        builder_words = _words(builder_command)
    except ValueError as error:
        raise ValueError(f'Invalid builders.{selected}.command in {location}: {error}') from error
    if not builder_words or not builder_words[0]:
        raise ValueError(f'Empty command for Builder {selected} in {location}; configure builders.{selected}.command with a program.')
    muse_identity: tuple[str, str] | None = None
    if selected == 'muse' or Path(builder_words[0]).name == 'muse':
        muse_identity = resolve_muse_effort(builder_command, muse_settings)
    permission_args = _codex_permissions(cwd, allowances, log_directory) if entry.get('permissions') == 'codex' else []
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
    if is_redo(redo):
        task += (f'\nredo: {redo}\nPrint the start line exactly: OneSpec build: {build} redo={redo}'
                 '\nSkip every live step in the original plan. A redo repeats code work only; '
                 'write nothing outside its worktree and temporary directories. '
                 'Log each skipped live step in the Builder log as event=skip message="live step skipped in redo".')
    values = {'{name}': [name], '{cwd}': [str(cwd.resolve())], '{builder_command}': [*builder_words, *permission_args], '{task}': [task]}
    argv = [argument for word in words for argument in values.get(word, [word])]
    try:
        result = subprocess.run(argv, cwd=cwd, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f'Builder launcher failed for {name}: {error}. A terminal may remain; inspect it before retrying.') from error
    if result.returncode:
        raise RuntimeError(f'Builder launcher exited with status {result.returncode} for {name}. Inspect its output and any remaining terminal before retrying.')
    if muse_identity is not None:
        _record_muse_launch(archive_directory() if archive is None else archive, name, muse_identity[0], muse_identity[1])
    return {'build': build, 'builder': selected, 'terminal': name,
            'program': program.executable, 'environment': program.environment,
            'build_log': str(log_path),
            **({'model': muse_identity[0], 'effort': muse_identity[1]} if muse_identity is not None else {}),
            'permissions': 'codex allowlist; approval never' if permission_args else 'Builder runs with its own permissions',
            **({'network': 'on' if allowances.network else 'off'} if permission_args else {})}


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


def _review_range(cwd: Path, build: str) -> str:
    if not re.fullmatch(r'[A-Z]{2,}[0-9]+', build):
        raise ValueError(f'Invalid build ID: {build}')
    result = subprocess.run(['git', '-C', str(cwd), 'log', '--reverse', '--topo-order', '--format=%H%x00%P%x00%s'],
                            capture_output=True, text=True, timeout=30)
    if result.returncode:
        raise ValueError(f'Cannot read build commits in {cwd}: {result.stderr.strip()}')
    first = last = None
    for line in result.stdout.splitlines():
        commit, parents, subject = line.split('\0', 2)
        if re.match(re.escape(build) + r'\.[0-9]+:', subject):
            if first is None and subject.startswith(build + '.1:'):
                first = parents.split()[0] if parents else None
            last = commit
    if first is None or last is None:
        raise ValueError(f'Cannot find commits for build {build} with a parent before its first patch in {cwd}.')
    return f'{first}..{last}'


def _review_output(command: list[str], cwd: Path) -> str:
    expired = threading.Event()
    with subprocess.Popen(command, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT) as process:
        def expire() -> None:
            if process.poll() is None:
                expired.set()
                try:
                    process.kill()
                except ProcessLookupError:
                    pass  # The process exited between the status check and termination.
        timer = threading.Timer(_REVIEW_TIMEOUT, expire)
        timer.start()
        try:
            output = process.stdout.read(_MAX_REVIEW_BYTES + 1)
            if len(output) > _MAX_REVIEW_BYTES:
                raise ValueError('review output is too large; reduce the report and retry')
            code = process.wait()
            if expired.is_set():
                raise ValueError('review timed out after 30 minutes')
            text = output.decode('utf-8')
            if code:
                raise ValueError(f'review exited with status {code}: {text.strip()}')
            return text
        finally:
            timer.cancel()
            timer.join()
            if process.poll() is None:
                process.kill()
            process.wait()


def _validate_review_counts(output: str) -> None:
    lines = output.rstrip().splitlines()
    reported = _COUNTS.fullmatch(lines[-1]) if lines else None
    if reported is None:
        tail = '\n'.join(lines[-20:])
        raise ValueError(f'missing final counts line. Expected core=h/m/l project=h/m/l. '
                         f'Last {min(20, len(lines))} lines of reviewer output:\n{tail}')

    counts = {kind: dict.fromkeys(_SEVERITIES, 0) for kind in ('core', 'project')}
    for line in lines[:-1]:
        if not line.startswith('onespec-finding '):
            continue
        finding = _FINDING.match(line)
        if finding is None:
            raise ValueError(f'invalid onespec-finding line. Expected a check and severity in {line!r}')
        check, severity = finding.groups()
        counts['project' if check == 'project' else 'core'][severity] += 1

    observed = {kind: tuple(by_severity.values()) for kind, by_severity in counts.items()}
    declared = {kind: tuple(map(int, reported[kind].split('/'))) for kind in counts}
    if declared != observed:
        actual = ' '.join(f'{kind}=' + '/'.join(map(str, values)) for kind, values in observed.items())
        raise ValueError(f'reviewer reported core={reported["core"]} project={reported["project"]}, '
                         f'but findings count to {actual}')


def _finding_location(line: str) -> tuple[str, str, int]:
    match = _LOCATION.search(line)
    if match is None:
        raise ValueError(f'reviewer finding has no location: {line}')
    raw = match[1] if match[1] is not None else match[2]
    if match[1] is not None:
        raw = re.sub(r'\\(["\\])', lambda escape: escape[1], raw)
    path, separator, number = raw.rpartition(':')
    if not separator or not path or not number.isdigit() or int(number) < 1:
        raise ValueError(f'reviewer finding location {raw} is not a file and positive line number: {line}')
    return raw, path, int(number)


def _validate_review_locations(output: str, cwd: Path, head: str) -> None:
    for line in output.rstrip().splitlines():
        if not line.startswith('onespec-finding '):
            continue
        raw, path, number = _finding_location(line)
        if Path(path).is_absolute() or '..' in Path(path).parts:
            raise ValueError(f'reviewer finding location {raw} is outside the repository: {line}')
        # A project inside a larger repository may cite paths relative to its directory or to the root.
        for spelling in (f'{head}:./{path}', f'{head}:{path}'):
            try:
                result = subprocess.run(['git', '-C', str(cwd), 'show', spelling], capture_output=True, timeout=30)
            except (OSError, subprocess.TimeoutExpired) as error:
                raise ValueError(f'Cannot check reviewer finding location {raw} at {head}: {error}: {line}') from error
            if not result.returncode:
                break
        else:
            detail = result.stderr.decode('utf-8', errors='replace').strip()
            raise ValueError(f'reviewer finding location {raw} does not exist at {head}: {line}: {detail}')
        lines = result.stdout.decode('utf-8', errors='replace').splitlines()
        if number > len(lines):
            raise ValueError(f'reviewer finding location {raw} is past the end of {path} at {head} '
                             f'({len(lines)} lines): {line}')


def review(spec: Path, build: str, *, config: Path | None = None, cwd: Path | None = None,
           checklist: Path | None = None) -> str:
    cwd = Path.cwd() if cwd is None else cwd
    location, data = read_config(config)
    model = data.get('review', {}).get('model')
    if model is None:
        raise ValueError(f'No review.model in {location}; the planning model reviews the checklist.')
    words = review_words(model)
    _text(spec)
    checklist = Path(__file__).with_name('maintainability.md') if checklist is None else checklist
    if not checklist.is_file():
        raise ValueError(f'Cannot find the maintainability checklist {checklist}; use oneplan\'s bundled dispatch.py.')
    commit_range = _review_range(cwd, build)
    prompt = (f'Review build {build} in change spec {spec.resolve()}. Inspect the entire git diff {commit_range}. '
              'Apply the maintainability checklist and the project agent instructions. '
              'Change no files. Inspect code using read-only git commands. Do not run tests. '
              'Run one git command per call from the current directory, without git -C, pipes or semicolons. '
              'Exclude generated, vendored and lock files.\n\n'
              f'{_text(checklist)}\n\n'
              f'Print one canonical logfmt line per finding, starting exactly with: onespec-finding build={build} check=<core ID or project> '
              'severity=<high, medium or low> location=<file:line> note=<explanation>. '
              "Give each location as a repository-relative path:line in the file at the build's last commit, never a diff line number. "
              'Append rule=<exact project rule> for project findings. Quote values containing spaces with double quotes. '
              'Use actual values, never placeholders. After drafting the final answer, tally the findings you print. '
              'For each line with check=project, add one to the matching project severity. '
              'For each other finding line, add one to the matching core severity. '
              'Verify all six totals against the lines in your final answer, then print exactly one counts line: '
              'core=<high>/<medium>/<low> project=<high>/<medium>/<low>, using non-negative integers. '
              'Print findings and counts as plain text with no Markdown fences, headings or prose. '
              'The very last output line must be the counts line, with nothing after it. '
              'Print these lines in your final answer so they are retained in the host log.')
    command = [prompt if word == '{prompt}' else word for word in words]
    try:
        response = json.loads(_review_output(command, cwd))
        if isinstance(response, dict) and response.get('is_error'):
            raise ValueError(f'reviewer failed: {response.get("result", "no error details")}')
        if not isinstance(response, dict) or not isinstance(response.get('result'), str):
            raise ValueError('reviewer returned no successful text result')
        output = response['result']
        _validate_review_counts(output)
        _validate_review_locations(output, cwd, commit_range.rsplit('..', 1)[-1])
    except (OSError, ValueError) as error:
        raise RuntimeError(f'Claude reviewer model {model!r} failed: {error}') from error
    return output


def main() -> None:
    parser = argparse.ArgumentParser(description='Dispatch a planned onebuild through its configured launcher.')
    parser.add_argument('spec', type=Path, nargs='?')
    terminal = parser.add_mutually_exclusive_group()
    terminal.add_argument('--wait', metavar='TERMINAL')
    terminal.add_argument('--close', metavar='TERMINAL')
    terminal.add_argument('--review', nargs=2, metavar=('SPEC', 'BUILD'))
    parser.add_argument('--seconds', type=float, default=60)
    parser.add_argument('--builder')
    parser.add_argument('--executor', help=argparse.SUPPRESS)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--name')
    args = parser.parse_args()
    try:
        if args.review is not None:
            if args.spec is not None:
                parser.error('Do not pass a positional change spec with --review.')
            print(review(Path(args.review[0]), args.review[1], config=args.config), end='')
            return
        elif args.close is not None:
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
