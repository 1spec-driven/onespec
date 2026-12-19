"""List unanswered author items in a Markdown change spec using only the standard library."""

import argparse
import re
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

if __package__:
    from .build_sections import heading, markdown_lines
else:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from build_sections import heading, markdown_lines

_MARKER = re.compile(r'^\s*(?:(?:[-+*]|\d+[.)])\s+)?AUTHOR:(.*)$')
_SECTION = re.compile(r'^\s*\*\*(.+?)\*\*\s*$')


def _open_items(lines: Iterable[str], path: Path, *, dispatch: str | None = None) -> Iterator[tuple[int, str]]:
    previous = ''
    build = ''
    build_level = 0
    completion = False
    for number, line, outside in markdown_lines(lines, path):
        if outside:
            if found := heading(line):
                level, identity = found
                if identity is not None:
                    build, build_level, completion = identity, level, False
                elif level <= build_level:
                    build, build_level, completion = '', 0, False
            elif section := _SECTION.match(line):
                completion = section[1].rstrip('.') == 'Author actions at completion'
            elif ((marker := _MARKER.match(line)) and not marker[1].strip()
                  and not (dispatch is not None and build == dispatch and completion)):
                yield number, previous
        if line.strip():
            previous = line.strip()


def open_items(path: Path, *, dispatch: str | None = None) -> Iterator[tuple[int, str]]:
    """Validate the source before yielding open actions and their source lines."""
    try:
        with path.open(encoding='utf-8') as source:
            for _ in _open_items(source, path, dispatch=dispatch):
                pass
            source.seek(0)
            yield from _open_items(source, path, dispatch=dispatch)
    except UnicodeError as error:
        raise ValueError(f'{path}: Cannot read change spec as UTF-8.') from error
    except (OSError, ValueError) as error:
        message = str(error).replace('\n', ' ')
        raise ValueError(f'{path}: {message}' if not message.startswith(f'{path}:') else message) from error


def main(argv: tuple[str, ...] | None = None, *, prog: str | None = None) -> None:
    parser = argparse.ArgumentParser(prog=prog, description=__doc__)
    parser.add_argument('spec', type=Path)
    parser.add_argument('--dispatch', metavar='ID', help='Exclude this build’s completion actions.')
    args = parser.parse_args(argv)
    found = False
    try:
        for number, action in open_items(args.spec, dispatch=args.dispatch):
            print(f'{args.spec}:{number}: {action}')
            found = True
    except ValueError as error:
        print(error, file=sys.stderr)
        raise SystemExit(2) from error
    raise SystemExit(1 if found else 0)


if __name__ == '__main__':
    main()
