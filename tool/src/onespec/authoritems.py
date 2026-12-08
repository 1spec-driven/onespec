"""List unanswered author items in a Markdown change spec using only the standard library."""

import argparse
import re
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

if __package__:
    from .build_sections import BUILD_ID
else:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from build_sections import BUILD_ID

_MARKER = re.compile(r'^\s*(?:(?:[-+*]|\d+[.)])\s+)?AUTHOR:(.*)$')
_FENCE = re.compile(r'^\s*(`{3,}|~{3,})(.*)$')
_HEADING = re.compile(r'^(#{1,6})\s+(.+?)\s*#*\s*$')
_BUILD = re.compile(rf'({BUILD_ID})\b')
_SECTION = re.compile(r'^\s*\*\*(.+?)\*\*\s*$')


def _open_items(lines: Iterable[str], path: Path, *, dispatch: str | None = None) -> Iterator[tuple[int, str]]:
    previous = ''
    build = ''
    build_level = 0
    completion = False
    fence = ''
    fence_line = 0
    for number, line in enumerate(lines, 1):
        match = _FENCE.match(line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = ''
        elif match:
            fence, fence_line = match[1], number
        else:
            if heading := _HEADING.match(line):
                if 2 <= len(heading[1]) <= 4 and (identity := _BUILD.match(heading[2])):
                    build, build_level = identity[1], len(heading[1])
                    completion = False
                elif len(heading[1]) <= build_level:
                    build, build_level, completion = '', 0, False
            elif section := _SECTION.match(line):
                completion = section[1].rstrip('.') == 'Author actions at completion'
            elif ((marker := _MARKER.match(line)) and not marker[1].strip()
                  and not (dispatch is not None and build == dispatch and completion)):
                yield number, previous
        if line.strip():
            previous = line.strip()
    if fence:
        raise ValueError(f'{path}:{fence_line}: Unterminated code fence.')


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
