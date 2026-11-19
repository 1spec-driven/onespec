"""List unanswered author items in a Markdown change spec using only the standard library."""

import argparse
import re
import sys
from collections.abc import Iterable, Iterator
from pathlib import Path

_MARKER = re.compile(r'^\s*(?:(?:[-+*]|\d+[.)])\s+)?AUTHOR:(.*)$')
_FENCE = re.compile(r'^\s*(`{3,}|~{3,})(.*)$')


def _open_items(lines: Iterable[str], path: Path) -> Iterator[tuple[int, str]]:
    previous = ''
    fence = ''
    fence_line = 0
    for number, line in enumerate(lines, 1):
        match = _FENCE.match(line)
        if fence:
            if match and match[1][0] == fence[0] and len(match[1]) >= len(fence) and not match[2].strip():
                fence = ''
        elif match:
            fence, fence_line = match[1], number
        elif (marker := _MARKER.match(line)) and not marker[1].strip():
            yield number, previous
        if line.strip():
            previous = line.strip()
    if fence:
        raise ValueError(f'{path}:{fence_line}: Unterminated code fence.')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('spec', type=Path)
    args = parser.parse_args()
    found = False
    try:
        with args.spec.open(encoding='utf-8') as source:
            # Validate before emitting results, without retaining the file or its items.
            for _ in _open_items(source, args.spec):
                pass
            source.seek(0)
            for number, action in _open_items(source, args.spec):
                print(f'{args.spec}:{number}: {action}')
                found = True
    except UnicodeError as error:
        print(f'{args.spec}: Cannot read change spec as UTF-8.', file=sys.stderr)
        raise SystemExit(2) from error
    except (OSError, ValueError) as error:
        message = str(error).replace('\n', ' ')
        print(f'{args.spec}: {message}' if not message.startswith(f'{args.spec}:') else message, file=sys.stderr)
        raise SystemExit(2) from error
    raise SystemExit(1 if found else 0)


if __name__ == '__main__':
    main()
