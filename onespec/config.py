"""Locate and read the cross-host OneSpec configuration."""

import math
import os
import shlex
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

if __package__:
    from .agents import AGENTS, Agent, get_agent
else:
    from agents import AGENTS, Agent, get_agent

_MAX_CONFIG_BYTES = 1024 * 1024
_LAUNCHER_DEFAULTS = {
    'command': 'onespec launch hc --name {name} --cwd {cwd} {builder_command} {task}',
    'wait': 'hc wait {name}',
    'close': 'hc kill {name}',
    'which': 'hc exec which {program}',
}


@dataclass(frozen=True)
class Builder:
    agent: Agent
    words: tuple[str, ...]
    env: dict[str, str]
    source: str


@dataclass(frozen=True)
class BuilderProgram:
    source: str
    executable: str | None
    environment: str
    error: str = ''

    def require_installed(self) -> None:
        if self.error:
            raise ValueError(self.error)


_BUILTIN_AGENTS = {name: agent for name, agent in AGENTS.items() if agent.program is not None}


def config_path(home: Path | None = None) -> Path:
    if os.environ.get('ONESPEC_CONFIG'):
        return Path(os.environ['ONESPEC_CONFIG']).expanduser()
    home = Path.home() if home is None else home
    if sys.platform == 'darwin':
        base = home / 'Library/Application Support'
    elif sys.platform == 'win32':
        base = Path(os.environ.get('APPDATA', str(home / 'AppData/Roaming')))
    else:
        base = Path(os.environ.get('XDG_CONFIG_HOME', str(home / '.config')))
    return base / 'onespec/config.toml'


def archive_directory(home_dir: Path | None = None) -> Path:
    """Return the platform log location shared by all telemetry archives."""
    home = Path.home() if home_dir is None else home_dir
    if sys.platform == 'darwin':
        base = home / 'Library' / 'Logs'
    elif sys.platform == 'win32':
        base = Path(os.environ.get('LOCALAPPDATA', str(home / 'AppData' / 'Local')))
    else:
        base = Path(os.environ.get('XDG_STATE_HOME', str(home / '.local' / 'state')))
    return base / 'onespec'


def read_config(path: Path | None = None) -> tuple[Path, dict]:
    explicit = path is not None or bool(os.environ.get('ONESPEC_CONFIG'))
    location = config_path() if path is None else path
    try:
        with location.open('rb') as source:
            data = source.read(_MAX_CONFIG_BYTES + 1)
        if len(data) > _MAX_CONFIG_BYTES:
            raise ValueError('configuration exceeds 1 MiB')
        parsed = tomllib.loads(data.decode('utf-8'))
        validate_launcher_config(parsed, location)
        subscription_fees(parsed, location)
        return location, parsed
    except FileNotFoundError as error:
        if not explicit:
            return location, {}
        raise ValueError(f'Cannot read OneSpec config {location}: {error}') from error
    except (OSError, ValueError, UnicodeError) as error:
        raise ValueError(f'Cannot read OneSpec config {location}: {error}') from error



def subscription_fees(data: dict, location: Path) -> dict[str, float]:
    subscriptions = data.get('subscriptions', {})
    if not isinstance(subscriptions, dict):
        raise ValueError(f'subscriptions must be a table in {location}.')
    result = {}
    for host, entry in subscriptions.items():
        fee = entry.get('monthly_usd') if isinstance(entry, dict) else None
        if type(fee) not in (int, float) or not math.isfinite(fee) or fee <= 0:
            raise ValueError(f'subscriptions.{host}.monthly_usd must be a positive number in {location}.')
        result[host] = fee
    return result


def project_aliases(explicit: tuple[str, ...] = ()) -> dict[Path, Path]:
    location, config = read_config()
    try:
        configured = config.get('projects', {}).get('aliases', {})
        if not isinstance(configured, dict):
            raise ValueError('projects.aliases must be a table of old and current checkout paths')
        aliases = dict(configured)
        for value in explicit:
            source, separator, target = value.partition('=')
            if not separator or not source.strip() or not target.strip():
                raise ValueError('Project alias must be OLD=NEW, naming the old and current checkout paths.')
            aliases[source] = target
        return {Path(source).expanduser().absolute(): Path(target).expanduser().absolute()
                for source, target in aliases.items()}
    except (TypeError, ValueError, AttributeError) as error:
        raise ValueError(f'Invalid project alias in {location}: {error}') from error


def command_words(value: str, *, windows: bool | None = None) -> list[str]:
    windows = os.name == 'nt' if windows is None else windows
    words = shlex.split(value, posix=not windows)
    if windows:
        words = [word[1:-1] if len(word) > 1 and word[0] == word[-1] and word[0] in '\"\'' else word for word in words]
    if not words:
        raise ValueError('Configured command must not be empty.')
    return words


def validate_settings(settings: dict, location: Path) -> None:
    if not isinstance(settings, dict):
        raise ValueError(f'settings must be a table in {location}')
    if settings.get('review', 'on-demand') not in ('always', 'on-demand', 'never'):
        raise ValueError(f'Unsupported review setting in {location}: {settings["review"]}')
    builder_settings(settings, location)


def builder_settings(settings: dict, location: Path) -> dict:
    """Validate the Builder setting within one precedence level."""
    if 'executor' in settings:
        raise ValueError(f'Retired executor setting in {location}; use builder.')
    if 'build_logs' in settings:
        raise ValueError(f'Retired build_logs setting in {location}; remove it. Builder logs now go in the OneSpec log directory ({archive_directory()}).')
    selected = settings.get('builder', 'self')
    if not isinstance(selected, str) or not selected.strip():
        raise ValueError(f'Invalid builder setting in {location}')
    return dict(settings)


def builder_tables(data: dict, location: Path) -> dict:
    """Read Builder tables, rejecting retired table names."""
    if 'executors' in data:
        raise ValueError(f'Retired [executors] tables in {location}; use [builders].')
    builders = data.get('builders', {})
    if not isinstance(builders, dict):
        raise ValueError(f'builders must be a table in {location}')
    return builders


def _optional_string(entry: dict, key: str) -> str | None:
    if key not in entry:
        return None
    value = entry[key]
    if not isinstance(value, str) or not value.strip() or '\0' in value:
        raise ValueError(f'{key} must be a non-empty string')
    return value


def read_builder(name: str, entry: object, location: Path) -> Builder:
    try:
        if not isinstance(entry, dict):
            raise ValueError('expected a table')
        if 'command' in entry:
            raise ValueError('command is retired; use agent and optional model, effort, args and env')
        agent_name = _optional_string(entry, 'agent')
        if agent_name is None:
            raise ValueError('agent is required')
        agent = get_agent(agent_name)
        if agent.program is None:
            raise ValueError(f'agent {agent_name!r} cannot launch a Builder')
        args = entry.get('args', [])
        if not isinstance(args, list) or any(not isinstance(arg, str) or '\0' in arg for arg in args):
            raise ValueError('args must be an array of strings')
        for arg in args:
            if arg.partition('=')[0] in agent.permission_flags:
                raise ValueError(f'args contains {arg!r}; dispatch sets approval and sandbox flags itself')
        env = entry.get('env', {})
        if not isinstance(env, dict) or any(
            not key or key.startswith('-') or '=' in key or '\0' in key or not isinstance(value, str) or '\0' in value
            for key, value in env.items()
        ):
            raise ValueError('env must be a table of variable names and string values')
        permissions = entry.get('permissions')
        if permissions is not None and (permissions != 'codex' or agent_name != 'codex'):
            raise ValueError('permissions = "codex" requires agent = "codex"; otherwise omit permissions')
        words = agent.build_command(_optional_string(entry, 'model'), _optional_string(entry, 'effort'))
        return Builder(agent, (*words, *args), env, str(location))
    except ValueError as error:
        raise ValueError(f'Invalid builders.{name} in {location}: {error}') from error


def unknown_builder(name: str, names: Iterable[str], location: Path) -> ValueError:
    available = ', '.join(sorted({*names, 'self'}))
    return ValueError(f'Unknown builder {name!r} in {location}; available Builders: {available}.')


def select_builder(name: str, configured: dict, location: Path) -> Builder:
    if name in configured:
        return read_builder(name, configured[name], location)
    if name in _BUILTIN_AGENTS:
        agent = _BUILTIN_AGENTS[name]
        return Builder(agent, agent.build_command(None, None), {}, 'built-in')
    raise unknown_builder(name, _BUILTIN_AGENTS.keys() | configured.keys(), location)


def launcher_words(template: str) -> list[str]:
    if '{executor_command}' in template:
        raise ValueError('Retired {executor_command} in launcher.command; use {builder_command}.')
    words = command_words(template)
    required = ('{name}', '{cwd}', '{builder_command}', '{task}')
    if any(words.count(placeholder) != 1 for placeholder in required):
        raise ValueError('launcher.command must include {name}, {cwd}, {builder_command} and {task} once as separate arguments.')
    if any(('{' in word or '}' in word) and word not in required for word in words):
        raise ValueError('Launcher placeholders must be separate arguments; put shell logic in a wrapper script.')
    return words


def launcher_templates(data: dict) -> dict[str, str]:
    return _LAUNCHER_DEFAULTS | data.get('launcher', {})


def resolve_builder_program(data: dict, name: str, builder: Builder) -> BuilderProgram:
    program = builder.words[0]
    template = data.get('launcher', {}).get('which')
    if template is None and shutil.which('hc') is not None:
        template = _LAUNCHER_DEFAULTS['which']
    if template is None:
        path = builder.env.get('PATH')
        executable = shutil.which(program) if path is None else shutil.which(program, path=path)
        error = f'Builder {name}: program {program!r} is not executable on current PATH.' if executable is None else ''
        return BuilderProgram(builder.source, executable, 'current PATH', error)
    argv = [program if word == '{program}' else word for word in which_words(template)]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired) as error:
        detail = f'cannot check program {program!r} through launcher.which: {error}'
        return BuilderProgram(builder.source, None, 'launcher.which', f'Builder {name}: {detail}')
    if result.returncode:
        detail = f'launcher.which failed for program {program!r} with status {result.returncode}: {result.stderr.strip()}'
        return BuilderProgram(builder.source, None, 'launcher.which', f'Builder {name}: {detail}')
    executable = result.stdout.strip()
    if not executable:
        return BuilderProgram(builder.source, None, 'launcher.which',
                              f'Builder {name}: launcher.which returned no executable for program {program!r}.')
    return BuilderProgram(builder.source, executable, 'launcher.which')


def list_builder_programs() -> tuple[Path, str, dict[str, BuilderProgram]]:
    """Read and check all Builder definitions before writing settings or starting jobs."""
    location, data = read_config()
    try:
        settings = data.get('settings', {})
        validate_settings(settings, location)
        configured = builder_tables(data, location)
        builders = {name: select_builder(name, configured, location)
                    for name in sorted(_BUILTIN_AGENTS.keys() | configured.keys())}
        selected = builder_settings(settings, location).get('builder', 'self')
        return location, selected, {name: resolve_builder_program(data, name, builder) for name, builder in builders.items()}
    except ValueError as error:
        raise ValueError(f'Invalid OneSpec config {location}: {error}') from error


def _single_placeholder(template: str, placeholder: str, label: str) -> list[str]:
    if not isinstance(template, str):
        raise ValueError(f'{label} must be a command template.')
    words = command_words(template)
    if words.count(placeholder) != 1 or any(('{' in word or '}' in word) and word != placeholder for word in words):
        raise ValueError(f'{label} must include {placeholder} once as a separate argument.')
    if words[0] == placeholder:
        raise ValueError(f'{label} must name a program before {placeholder}.')
    return words


def wait_words(template: str) -> list[str]:
    return _single_placeholder(template, '{name}', 'launcher.wait')


def close_words(template: str) -> list[str]:
    return _single_placeholder(template, '{name}', 'launcher.close')


def which_words(template: str) -> list[str]:
    return _single_placeholder(template, '{program}', 'launcher.which')


def review_words(template: str) -> list[str]:
    try:
        return _single_placeholder(template, '{prompt}', 'review.command')
    except ValueError as error:
        raise ValueError(f'Invalid review.command: {error}') from error


def validate_launcher_config(data: dict, location: Path) -> None:
    settings = data.get('settings', {})
    if not isinstance(settings, dict):
        raise ValueError('settings must be a table')
    builder_settings(settings, location)
    builder_tables(data, location)
    review = data.get('review', {})
    if not isinstance(review, dict):
        raise ValueError('review must be a table')
    if 'model' in review:
        raise ValueError('Retired review.model; set review.command to the reviewer agent\'s command with {prompt}, '
                         'for example "claude -p --model claude-sonnet-5-5 {prompt}".')
    if 'review' in data:
        review_words(review.get('command'))
    launcher = data.get('launcher', {})
    if not isinstance(launcher, dict):
        raise ValueError('launcher must be a table')
    if 'command' in launcher:
        if not isinstance(launcher['command'], str) or not launcher['command'].strip():
            raise ValueError('launcher.command must be a command template.')
        launcher_words(launcher['command'])
    if 'wait' in launcher:
        wait_words(launcher['wait'])
    if 'close' in launcher:
        close_words(launcher['close'])
    if 'which' in launcher:
        which_words(launcher['which'])
