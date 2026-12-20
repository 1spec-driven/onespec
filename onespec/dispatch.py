"""Launch onebuild through a configured terminal without shell interpolation."""

import argparse
import json
import math
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import uuid
from hashlib import sha256
from pathlib import Path

if __package__:
    from .agents import LAUNCH_RECORDS, LaunchIdentity
    from .authoritems import open_items
    from .build_log import started_terminals
    from .build_sections import (
        BUILD_ID,
        PATCH_TAG,
        BuildSection,
        build_sections,
        is_redo,
        patch_pattern,
    )
    from .config import (
        archive_directory,
        builder_settings,
        builder_tables,
        close_words,
        launcher_templates,
        launcher_words,
        read_config,
        resolve_builder_program,
        review_words,
        select_builder,
        validate_settings,
        wait_words,
    )
else:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from agents import LAUNCH_RECORDS, LaunchIdentity
    from authoritems import open_items
    from build_log import started_terminals
    from build_sections import (
        BUILD_ID,
        PATCH_TAG,
        BuildSection,
        build_sections,
        is_redo,
        patch_pattern,
    )
    from config import (
        archive_directory,
        builder_settings,
        builder_tables,
        close_words,
        launcher_templates,
        launcher_words,
        read_config,
        resolve_builder_program,
        review_words,
        select_builder,
        validate_settings,
        wait_words,
    )

_MAX_INPUT_BYTES = 1024 * 1024
_KEYS = ('review', 'builder')
_TEST_POLICY_KEYS = ('unit tests', 'integration tests', 'integration tests run')
_PROJECT_KEYS = '|'.join((*_KEYS, *_TEST_POLICY_KEYS, 'build_logs'))
_PROJECT_SETTING = re.compile(rf'(?m)^[ \t]*(?:-[ \t]*)?({_PROJECT_KEYS}):[ \t]*([^\n]*)')
_INTEGRATION_TIMINGS = ('end of build', 'every patch', 'never')
_REVIEW_TIMEOUT = 30 * 60
_MAX_REVIEW_BYTES = 1024 * 1024
_MAX_REVIEW_LOCATIONS = 100
_COMPLETION = re.compile(r'^onespec-review result=(complete|incomplete)(?=\s|$)')
_FINDING = re.compile(r'^onespec-finding build=\S+ check=(\S+) severity=(high|medium|low)(?=\s|$)')
_LOCATION = re.compile(r'location=(?:"((?:[^"\\]|\\.)*)"|([^\s]+))')
_SEVERITIES = ('high', 'medium', 'low')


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
            for key, value in _PROJECT_SETTING.findall(section):
                if key == 'build_logs':
                    builder_settings({key: value}, path)
                value = value.strip()
                if key in _TEST_POLICY_KEYS:
                    if len(value) >= 2 and value.startswith('`') and value.endswith('`'):
                        value = value[1:-1]
                    if key == 'integration tests run' and value not in _INTEGRATION_TIMINGS:
                        raise ValueError(f'Unsupported {key} setting in {path}: {value!r}. '
                                         f'Use {", ".join(_INTEGRATION_TIMINGS)}.')
                else:
                    value = value.strip('`')
                if key in local and local[key] != value:
                    raise ValueError(f'Conflicting OneSpec {key} settings in {directory}; reconcile AGENTS.md and CLAUDE.md.')
                local[key] = value
        resolved.update(builder_settings(local, directory))
    return resolved


def main_checkout(cwd: Path) -> Path:
    cwd = cwd.resolve()
    for directory in (cwd, *cwd.parents):
        marker = directory / '.git'
        if (marker / 'HEAD').is_file():
            return directory
        if marker.is_file():
            # Git reads the common directory and reports the main worktree first.
            command = ['git', '-C', str(directory), 'worktree', 'list', '--porcelain', '-z']
            try:
                result = subprocess.run(command, capture_output=True, timeout=30, check=False)
            except (OSError, subprocess.TimeoutExpired) as error:
                raise ValueError(f'Cannot find the main checkout for {cwd}: {error}') from error
            line = os.fsdecode(result.stdout.split(b'\0', 1)[0])
            prefix = 'worktree '
            if result.returncode or not line.startswith(prefix):
                raise ValueError(f'Cannot find the main checkout for {cwd}: {os.fsdecode(result.stderr).strip()}')
            return Path(line[len(prefix):]).resolve()
    return cwd


def project_log_folder(archive: Path, checkout: Path) -> Path:
    digest = sha256(os.fsencode(checkout)).hexdigest()[:8]
    return archive.absolute() / f'{checkout.name}-{digest}'


def build_log_path(cwd: Path, build: str, redo: int = 0, *, archive: Path | None = None) -> Path:
    if not re.fullmatch(BUILD_ID, build):
        raise ValueError('Supply a build ID such as VT5.')
    if type(redo) is not int or redo < 0:
        raise ValueError('redo must be a non-negative integer.')
    directory = archive_directory() if archive is None else archive
    filename = f'{build}.redo{redo}.build.log' if is_redo(redo) else f'{build}.build.log'
    return project_log_folder(directory, main_checkout(cwd)) / filename


def _approved_build(text: str, spec: Path) -> BuildSection:
    approved = [section for section in build_sections(text, spec)
                if re.match(r'planned,[ \t]*approved(?:[ \t]|$)', section.status or '')]
    if len(approved) != 1:
        raise ValueError(f'{spec} must identify exactly one planned, approved build. '
                         'Approve and commit the plan before dispatch.')
    return approved[0]


def _committed_spec(spec: Path) -> str:
    spec = spec.resolve()
    result = subprocess.run(['git', '-C', str(spec.parent), 'cat-file', 'blob', f'HEAD:./{spec.name}'],
                            capture_output=True, timeout=30, check=False)
    if result.returncode:
        raise ValueError(result.stderr.decode('utf-8', errors='replace').strip())
    if len(result.stdout) > _MAX_INPUT_BYTES:
        raise ValueError(f'Committed OneSpec input exceeds 1 MiB: {spec}')
    return result.stdout.decode('utf-8')


def _record_launch(archive: Path, terminal: str, identity: LaunchIdentity) -> None:
    line = identity.log_line(terminal)
    path = archive / LAUNCH_RECORDS
    try:
        archive.mkdir(parents=True, exist_ok=True)
        with path.open('a', encoding='utf-8') as target:
            target.write(line + '\n')
    except OSError as error:
        raise RuntimeError(f'The launcher started terminal {terminal}, but recording its {identity.agent.title()} launch in {path} failed. '
                           f'{error}\nClose it with onespec dispatch --close {terminal}, or restore write '
                           f'access and append this JSON line to {path} on a new line.\n{line}') from error


def _check_default_launcher() -> None:
    remedy = 'Install hc, configure [launcher], or use builder: self. No Builder was started.'
    hc = shutil.which('hc')
    if hc is None:
        raise ValueError(f'hc is not executable on PATH. {remedy}')
    try:
        result = subprocess.run([hc, 'ls'], capture_output=True, text=True, timeout=10, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f'hc ls failed: {error}. {remedy}') from error
    if result.returncode:
        detail = result.stderr.strip() or result.stdout.strip() or f'exit status {result.returncode}'
        raise ValueError(f'hc ls failed: {detail}. {remedy}')


def launch(spec: Path, *, skill: Path, builder: str | None = None, executor: str | None = None, config: Path | None = None,
           cwd: Path | None = None, name: str | None = None, redo: int = 0,
           archive: Path | None = None, muse_settings: Path | None = None) -> dict[str, str | dict[str, str]]:
    if executor is not None:
        raise ValueError('Retired executor: invocation override; use builder: (or --builder instead of --executor).')
    cwd = Path.cwd() if cwd is None else cwd
    plan = _approved_build(_text(spec).replace('\r\n', '\n'), spec)
    build = plan.build
    items = [f'{spec}:{line}: {action}' for line, action in open_items(spec, dispatch=build)]
    if items:
        raise ValueError('Open author items block dispatch:\n' + '\n'.join(items))
    try:
        committed = _approved_build(_committed_spec(spec).replace('\r\n', '\n'), spec)
    except (OSError, subprocess.TimeoutExpired, ValueError) as error:
        raise ValueError(f'Cannot verify {build} at HEAD in {spec}; commit the approval before dispatch. {error}') from error
    if plan != committed:
        raise ValueError(f'{build} differs from HEAD in {spec}; commit the approval and any plan changes before dispatch.')
    location, data = read_config(config)
    settings = {'review': 'on-demand', 'builder': 'self'}
    configured = data.get('settings', {})
    if not isinstance(configured, dict):
        raise ValueError(f'settings must be a table in {location}')
    configured = builder_settings(configured, location)
    settings.update({key: configured[key] for key in _KEYS if key in configured})
    project_settings = _project_settings(cwd)
    settings.update({key: project_settings[key] for key in _KEYS if key in project_settings})
    test_policy = {key: project_settings[key] for key in _TEST_POLICY_KEYS if project_settings.get(key)}
    test_policy.setdefault('integration tests run', _INTEGRATION_TIMINGS[0])
    override = {}
    if builder is not None:
        override['builder'] = builder
    settings.update(builder_settings(override, Path('invocation')))
    validate_settings(settings, location)
    selected = settings['builder']
    log_path = build_log_path(cwd, build, redo, archive=archive)
    table = builder_tables(data, location)
    delivery = {'build': build, 'builder': selected, 'build_log': str(log_path), 'test_policy': test_policy}
    if selected == 'self':
        return delivery
    definition = select_builder(selected, table, location)
    identity = definition.agent.identify_launch(definition.words, muse_settings)
    unattended = definition.agent.unattended_args
    permissions = 'unrestricted (no prompts, no sandbox)' if unattended else 'Builder runs with its own permissions'
    launcher = launcher_templates(data)
    words = launcher_words(launcher['command'])
    if not skill.is_file():
        raise ValueError(f'Cannot find the onebuild skill: {skill}')
    if 'command' not in data.get('launcher', {}):
        _check_default_launcher()
    program = resolve_builder_program(data, selected, definition)
    program.require_installed()
    name = name or 'onebuild-' + uuid.uuid4().hex[:12]
    task = (f'Execute build {build}: apply the onebuild skill at {json.dumps(str(skill.resolve()))} to the change spec '
            f'{json.dumps(str(spec.resolve()))}.\nbuilder: self\nterminal: {name}\nlog: {log_path}')
    task += '\nOneSpec test policy:\n' + '\n'.join(f'{key}: {value}' for key, value in test_policy.items())
    if is_redo(redo):
        task += (f'\nredo: {redo}\nPrint the start line exactly: OneSpec build: {build} redo={redo}'
                 '\nSkip every live step in the original plan. A redo repeats code work only; '
                 'write only to its worktree, temporary directories and its Builder log. '
                 'Log each skipped live step in the Builder log as event=skip message="live step skipped in redo".')
    builder_words = [*definition.words, *unattended]
    env = definition.env
    # Pass settings to the Builder even when the launcher starts it in a separate service.
    launch_words = ['env', *(f'{key}={value}' for key, value in env.items()), *builder_words] if env else builder_words
    values = {'{name}': [name], '{cwd}': [str(cwd.resolve())], '{builder_command}': launch_words, '{task}': [task]}
    argv = [argument for word in words for argument in values.get(word, [word])]
    display = subprocess.list2cmdline(builder_words) if os.name == 'nt' else shlex.join(builder_words)
    print(f'Builder {selected}: {display}', file=sys.stderr, flush=True)
    print(f'permissions: {permissions}', file=sys.stderr, flush=True)
    _close_previous_terminals(log_path, launcher['close'])
    try:
        result = subprocess.run(argv, cwd=cwd, timeout=30, check=False)
    except subprocess.TimeoutExpired as error:
        raise RuntimeError(f'Builder launcher timed out after {error.timeout} seconds for {name}. '
                           'A terminal may remain; inspect it before retrying.') from error
    except OSError as error:
        raise RuntimeError(f'Builder launcher failed for {name}: {error}. A terminal may remain; inspect it before retrying.') from error
    if result.returncode:
        raise RuntimeError(f'Builder launcher exited with status {result.returncode} for {name}. Inspect its output and any remaining terminal before retrying.')
    if identity is not None:
        _record_launch(archive_directory() if archive is None else archive, name, identity)
    return {**delivery, 'terminal': name,
            'program': program.executable, 'environment': program.environment,
            **({'model': identity.model, 'effort': identity.effort} if identity is not None else {}),
            'permissions': permissions}


def wait_terminal(name: str, seconds: float, *, config: Path | None = None) -> dict[str, str]:
    if not math.isfinite(seconds) or not 0 <= seconds <= 3600:
        raise ValueError('Wait limit must be between 0 and 3600 seconds.')
    _, data = read_config(config)
    template = launcher_templates(data)['wait']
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
    template = launcher_templates(data)['close']
    return {'terminal': name, 'reason': 'terminal closed', 'exit_code': _run_close(name, template)}


def _run_close(name: str, template: str, *, capture_output: bool = False) -> int:
    command = [name if word == '{name}' else word for word in close_words(template)]
    try:
        result = subprocess.run(command, timeout=30, check=False, capture_output=capture_output, text=True)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f'Cannot close terminal {name}: {error}; inspect the terminal before retrying.') from error
    if result.returncode:
        detail = ' '.join((result.stderr or result.stdout or '').split())
        error = f'Launcher close exited with status {result.returncode} for {name}'
        raise RuntimeError(f'{error}: {detail}' if detail else f'{error}; inspect the terminal before retrying.')
    return result.returncode


def _close_previous_terminals(log: Path, template: str) -> None:
    try:
        terminals = started_terminals(log)
    except (FileNotFoundError, NotADirectoryError):
        return
    for name in terminals:
        try:
            _run_close(name, template, capture_output=True)
        except RuntimeError as error:
            print(f'WARN cannot close {name}: {error}', file=sys.stderr, flush=True)
        else:
            print(f'closed {name}', file=sys.stderr, flush=True)


def _review_range(cwd: Path, build: str) -> str:
    if not re.fullmatch(BUILD_ID, build):
        raise ValueError(f'Invalid build ID: {build}')
    result = subprocess.run(['git', '-C', str(cwd), 'log', '--reverse', '--topo-order', '--format=%H%x00%P%x00%s'],
                            capture_output=True, text=True, timeout=30, check=False)
    if result.returncode:
        raise ValueError(f'Cannot read build commits in {cwd}: {result.stderr.strip()}')
    first = last = None
    for line in result.stdout.splitlines():
        commit, parents, subject = line.split('\0', 2)
        if re.match(patch_pattern(build) + ':', subject):
            if first is None and re.match(re.escape(build) + r'\.1' + PATCH_TAG + ':', subject):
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


def _review_counts(output: str) -> tuple[str, list[str]]:
    counts = {kind: dict.fromkeys(_SEVERITIES, 0) for kind in ('core', 'project')}
    warnings = []
    for line in output.splitlines():
        if not line.startswith('onespec-finding '):
            continue
        finding = _FINDING.match(line)
        if finding is None:
            warnings.append(f'warning: uncounted finding without a check and severity: {line}')
            continue
        check, severity = finding.groups()
        counts['project' if check == 'project' else 'core'][severity] += 1
    return ' '.join(f'{kind}=' + '/'.join(map(str, by_severity.values())) for kind, by_severity in counts.items()), warnings


def _review_state(output: str) -> tuple[str, list[str]]:
    """The reviewer's own statement of whether it finished, from its last completion line."""
    lines = [line for line in output.splitlines() if line.startswith('onespec-review ')]
    state = _COMPLETION.match(lines[-1]) if lines else None
    if state is None:
        detail = f'malformed completion line: {lines[-1]}' if lines else 'no completion line'
        return 'unknown', [f'warning: reviewer printed {detail}; the review is unknown, so do not score its counts.']
    return state[1], []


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


def _location_warnings(output: str, cwd: Path, head: str) -> list[str]:
    warnings = []
    findings = (line for line in output.splitlines() if line.startswith('onespec-finding '))
    for number, line in enumerate(findings, 1):
        if number > _MAX_REVIEW_LOCATIONS:
            warnings.append(f'warning: checked the first {_MAX_REVIEW_LOCATIONS} reviewer locations; check the remaining locations manually.')
            break
        try:
            _check_location(line, cwd, head)
        except ValueError as error:
            warnings.append(f'warning: {error}')
    return warnings


def _check_location(line: str, cwd: Path, head: str) -> None:
    raw, path, number = _finding_location(line)
    if Path(path).is_absolute() or '..' in Path(path).parts:
        raise ValueError(f'reviewer finding location {raw} is outside the repository: {line}')
    # A project inside a larger repository may cite paths relative to its directory or to the root.
    for spelling in (f'{head}:./{path}', f'{head}:{path}'):
        try:
            result = subprocess.run(['git', '-C', str(cwd), 'show', spelling], capture_output=True, timeout=30, check=False)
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
    template = data.get('review', {}).get('command')
    if template is None:
        raise ValueError(f'No review.command in {location}; the planning model reviews the checklist.')
    words = review_words(template)
    _text(spec)
    checklist = Path(__file__).with_name('maintainability.md') if checklist is None else checklist
    if not checklist.is_file():
        raise ValueError(f'Cannot find the maintainability checklist {checklist}; pass oneplan\'s directory with --skill-dir.')
    commit_range = _review_range(cwd, build)
    prompt = (f'Review build {build} in change spec {spec.resolve()}. Inspect the entire git diff {commit_range}. '
              'Apply the maintainability checklist below and the rules in your instructions. '
              'Change no files and do not run tests. Inspect code with read-only git commands. '
              'Exclude generated, vendored and lock files.\n\n'
              f'{_text(checklist)}\n\n'
              f'Print one canonical logfmt line per finding, starting exactly with: onespec-finding build={build} check=<core ID or project> '
              'severity=<high, medium or low> location=<file:line> note=<explanation>. '
              "Give each location as a repository-relative path:line in the file at the build's last commit, never a diff line number. "
              'Report a broken rule from your instructions as check=project and append rule=<exact rule>. '
              'Quote values containing spaces with double quotes. Use actual values, never placeholders. '
              f'The review is stopped after {_REVIEW_TIMEOUT // 60} minutes or {_MAX_REVIEW_BYTES // 1024 // 1024} MiB of output, '
              'so keep it within both and report the most serious findings first. '
              'Print the finding lines as plain text with no Markdown fences, headings or prose. '
              'Then end with one final line: onespec-review result=complete when you checked the whole diff, '
              'or onespec-review result=incomplete note=<what was not checked> when you did not. '
              'Never print result=complete for a partial review; keep the findings you have either way.')
    command = [prompt if word == '{prompt}' else word for word in words]
    try:
        output = _review_output(command, cwd)
    except (OSError, ValueError) as error:
        raise RuntimeError(f'Reviewer command {words[0]!r} failed: {error}') from error
    # The review is always returned; problems the helper finds are printed beside the findings.
    counts, warnings = _review_counts(output)
    state, state_warnings = _review_state(output)
    warnings = [*state_warnings, *warnings, *_location_warnings(output, cwd, commit_range.rsplit('..', 1)[-1])]
    return '\n'.join([output.rstrip('\n'), *warnings, f'review={state} {counts}']).lstrip('\n') + '\n'


def skill_file(directory: Path | None, roots: tuple[Path, ...], skill: str, filename: str) -> Path:
    if directory is not None:
        return directory / filename
    candidates = [root / skill / filename for root in roots]
    return next((path for path in candidates if path.is_file()),
                candidates[0] if candidates else Path(__file__).with_name(filename))


def main(argv: tuple[str, ...] | None = None, *, prog: str | None = None, skill_roots: tuple[Path, ...] = ()) -> None:
    parser = argparse.ArgumentParser(prog=prog, description='Dispatch a planned onebuild through its configured launcher.')
    parser.add_argument('spec', type=Path, nargs='?')
    terminal = parser.add_mutually_exclusive_group()
    terminal.add_argument('--wait', metavar='TERMINAL')
    terminal.add_argument('--close', metavar='TERMINAL')
    terminal.add_argument('--review', nargs=2, metavar=('SPEC', 'BUILD'))
    terminal.add_argument('--log-path', metavar='BUILD')
    parser.add_argument('--redo', type=int, default=0)
    parser.add_argument('--seconds', type=float, default=60)
    parser.add_argument('--builder')
    parser.add_argument('--executor', help=argparse.SUPPRESS)
    parser.add_argument('--config', type=Path)
    parser.add_argument('--name')
    parser.add_argument('--skill-dir', type=Path, help='Directory containing the calling onebuild or oneplan skill.')
    args = parser.parse_args(argv)
    try:
        if args.log_path is not None:
            if args.spec is not None:
                parser.error('Do not pass a change spec with --log-path.')
            print(build_log_path(Path.cwd(), args.log_path, args.redo))
            return
        if args.review is not None:
            if args.spec is not None:
                parser.error('Do not pass a positional change spec with --review.')
            checklist = skill_file(args.skill_dir, skill_roots, 'oneplan', 'maintainability.md')
            print(review(Path(args.review[0]), args.review[1], config=args.config, checklist=checklist), end='')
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
            result = launch(args.spec, builder=args.builder, executor=args.executor, config=args.config, name=args.name, redo=args.redo,
                            skill=skill_file(args.skill_dir, skill_roots, 'onebuild', 'SKILL.md'))
    except (ValueError, RuntimeError, OSError) as error:
        print(f'onebuild: {error}', file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(result))


if __name__ == '__main__':
    main()
