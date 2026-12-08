"""Read OneSpec Builder log records."""

import shlex
from pathlib import Path


def started_terminals(path: Path) -> list[str]:
    with path.open(encoding='utf-8') as log:
        return list(dict.fromkeys(
            field.removeprefix('terminal=')
            for line in log if line.startswith('event=start ')
            for field in shlex.split(line) if field.startswith('terminal=') and field != 'terminal='
        ))
