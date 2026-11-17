"""Locate and read the cross-host OneSpec configuration."""

import os
import sys
import tomllib
from pathlib import Path

_MAX_CONFIG_BYTES = 1024 * 1024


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
        return location, tomllib.loads(data.decode('utf-8'))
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
