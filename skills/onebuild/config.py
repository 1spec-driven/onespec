"""Locate and read the cross-host OneSpec configuration."""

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


def read_config(path: Path | None = None) -> tuple[Path, dict]:
    explicit = path is not None or bool(os.environ.get('ONESPEC_CONFIG'))
    location = config_path() if path is None else path
    try:
        with location.open('rb') as source:
            data = source.read(_MAX_CONFIG_BYTES + 1)
        if len(data) > _MAX_CONFIG_BYTES:
            raise ValueError('configuration exceeds 1 MiB')
        parsed = tomllib.loads(data.decode('utf-8'))
        validate_launcher_config(parsed)
        return location, parsed
    except FileNotFoundError as error:
        if not explicit:
            return location, {}
        raise ValueError(f'Cannot read OneSpec config {location}: {error}') from error
    except (OSError, ValueError, UnicodeError) as error:
        raise ValueError(f'Cannot read OneSpec config {location}: {error}') from error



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
    """Normalize the role setting within one precedence level."""
    if 'builder' in settings and 'executor' in settings and settings['builder'] != settings['executor']:
        raise ValueError(f'Conflicting OneSpec builder and executor settings in {location}')
    selected = settings.get('builder', settings.get('executor', 'self'))
    if not isinstance(selected, str) or not selected.strip():
        raise ValueError(f'Invalid builder setting in {location}')
    result = {key: value for key, value in settings.items() if key != 'executor'}
    if 'builder' in settings or 'executor' in settings:
        result['builder'] = selected
    return result


def builder_commands(data: dict, location: Path) -> dict:
    """Combine current and legacy builder tables, rejecting ambiguous names."""
    builders = data.get('builders', {})
    executors = data.get('executors', {})
    if not isinstance(builders, dict) or not isinstance(executors, dict):
        raise ValueError(f'builders and executors must be tables in {location}')
    duplicates = builders.keys() & executors.keys()
    if duplicates:
        names = ', '.join(sorted(duplicates))
        raise ValueError(f'Names defined in both builders and executors in {location}: {names}')
    return {**executors, **builders}


def command_for_builder(data: dict, name: str, entry: object, location: Path) -> str:
    section = 'builders' if name in data.get('builders', {}) else 'executors'
    command = entry.get('command') if isinstance(entry, dict) else None
    if not isinstance(command, str) or not command.strip():
        raise ValueError(f'Missing {section}.{name}.command in {location}')
    if entry.get('permissions') not in (None, 'codex'):
        raise ValueError(f'Unsupported {section}.{name}.permissions in {location}; use codex or omit permissions.')
    return command


def launcher_words(template: str) -> list[str]:
    words = command_words(template)
    required = ('{name}', '{cwd}', '{executor_command}', '{task}')
    if any(words.count(placeholder) != 1 for placeholder in required):
        raise ValueError('launcher.command must include {name}, {cwd}, {executor_command} and {task} once as separate arguments.')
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
        table = builder_commands(data, location)
        resolved = {}
        for name, entry in table.items():
            command = command_for_builder(data, name, entry, location)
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


def validate_launcher_config(data: dict) -> None:
    settings = data.get('settings', {})
    if not isinstance(settings, dict):
        raise ValueError('settings must be a table')
    launcher = data.get('launcher', {})
    if not isinstance(launcher, dict):
        raise ValueError('launcher must be a table')
    if 'wait' in launcher:
        wait_words(launcher['wait'])
    if 'close' in launcher:
        close_words(launcher['close'])
    if 'which' in launcher:
        which_words(launcher['which'])
