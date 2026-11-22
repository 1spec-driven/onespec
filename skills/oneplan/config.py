"""Locate and read the cross-host OneSpec configuration."""

import math
import os
import shlex
import shutil
import subprocess
import sys
import tomllib
from dataclasses import dataclass
from pathlib import Path

_MAX_CONFIG_BYTES = 1024 * 1024


@dataclass(frozen=True)
class BuilderProgram:
    executable: str
    environment: str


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


def build_logs_setting(settings: dict, location: Path) -> str:
    value = settings.get('build_logs', 'logs')
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f'Invalid build_logs setting in {location}; supply a non-empty path.')
    return value.strip()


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
    selected = settings.get('builder', 'self')
    if not isinstance(selected, str) or not selected.strip():
        raise ValueError(f'Invalid builder setting in {location}')
    return dict(settings)


def builder_commands(data: dict, location: Path) -> dict:
    """Read Builder commands, rejecting retired table names."""
    if 'executors' in data:
        raise ValueError(f'Retired [executors] tables in {location}; use [builders].')
    builders = data.get('builders', {})
    if not isinstance(builders, dict):
        raise ValueError(f'builders must be a table in {location}')
    return builders


def command_for_builder(name: str, entry: object, location: Path) -> str:
    command = entry.get('command') if isinstance(entry, dict) else None
    if not isinstance(command, str) or not command.strip():
        raise ValueError(f'Missing builders.{name}.command in {location}')
    if entry.get('permissions') not in (None, 'codex'):
        raise ValueError(f'Unsupported builders.{name}.permissions in {location}; use codex or omit permissions.')
    return command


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


def resolve_builder_program(data: dict, name: str, command: str) -> BuilderProgram:
    program = command_words(command)[0]
    template = data.get('launcher', {}).get('which')
    if template is None:
        executable = shutil.which(program)
        if executable is None:
            raise ValueError(f'Builder {name}: program {program!r} is not executable on current PATH.')
        return BuilderProgram(executable, 'current PATH')
    argv = [program if word == '{program}' else word for word in which_words(template)]
    try:
        result = subprocess.run(argv, capture_output=True, text=True, timeout=30)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise ValueError(f'Builder {name}: cannot check program {program!r} through launcher.which: {error}') from error
    if result.returncode:
        raise ValueError(f'Builder {name}: launcher.which failed for program {program!r} with status {result.returncode}: {result.stderr.strip()}')
    executable = result.stdout.strip()
    if not executable:
        raise ValueError(f'Builder {name}: launcher.which returned no executable for program {program!r}.')
    return BuilderProgram(executable, 'launcher.which')


def validate_system_config() -> tuple[Path, dict[str, BuilderProgram]]:
    """Validate setup inputs before writing settings or registering jobs."""
    location, data = read_config()
    try:
        settings = data.get('settings', {})
        validate_settings(settings, location)
        build_logs_setting(settings, location)
        table = builder_commands(data, location)
        resolved = {}
        for name, entry in table.items():
            command = command_for_builder(name, entry, location)
            resolved[name] = resolve_builder_program(data, name, command)
        selected = builder_settings(settings, location).get('builder', 'self')
        if selected != 'self' and selected not in table:
            raise ValueError(f'Unknown builder {selected!r}')
        if 'launcher' in data or table:
            launcher = data.get('launcher', {})
            template = launcher.get('command') if isinstance(launcher, dict) else None
            if not isinstance(template, str) or not template.strip():
                raise ValueError('Missing launcher.command')
            launcher_words(template)
        return location, resolved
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


def review_words(model: str) -> list[str]:
    if not isinstance(model, str) or not model.strip():
        raise ValueError('review.model must name a non-empty Claude model.')
    return ['claude', '-p', '--model', model, '--restricted', '--permission-mode', 'dontAsk',
            '--tools', 'Read,Grep,Glob,Bash', '--allowedTools', 'Read', 'Grep', 'Glob',
            'Bash(git log *)', 'Bash(git show *)', 'Bash(git diff *)', 'Bash(git rev-parse *)',
            'Bash(git status *)', '--strict-mcp-config', '--mcp-config', '{"mcpServers":{}}',
            '--output-format', 'json', '--', '{prompt}']


def validate_launcher_config(data: dict, location: Path) -> None:
    settings = data.get('settings', {})
    if not isinstance(settings, dict):
        raise ValueError('settings must be a table')
    builder_settings(settings, location)
    builder_commands(data, location)
    review = data.get('review', {})
    if not isinstance(review, dict):
        raise ValueError('review must be a table')
    if 'command' in review:
        raise ValueError('Retired review.command; configure review.model instead.')
    if 'review' in data:
        review_words(review.get('model'))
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
