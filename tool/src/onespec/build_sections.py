"""Read build records with one Markdown heading and fence rule."""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from functools import cache
from pathlib import Path

BUILD_ID = r'[A-Z]{1,4}[0-9]+'

_HEADING = re.compile(r'^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$')
_BUILD = re.compile(rf'(?:Build[ \t]+)?({BUILD_ID})\b')
_FENCE = re.compile(r'^\s*(`{3,}|~{3,})(.*)$')

GOAL_TAG = r'\(G[0-9]+\+[0-9]+(?:,G[0-9]+\+[0-9]+)*\)'
PATCH_TAG = rf'(?: {GOAL_TAG})?'


def patch_pattern(build: str) -> str:
    """Match a patch ID for `build`, with its goal tag when it carries one."""
    return re.escape(build) + r'\.[0-9]+' + PATCH_TAG


@dataclass(frozen=True)
class PatchLine:
    """One planned patch as its build record lists it."""

    id: str
    subject: str  # The commit subject the line plans: ID, goal tag, separator and title, bold and code marks removed.
    title: str
    goals: dict[int, int]  # Points per goal number from the goal tag; empty when the line has none.
    checked: bool | None  # None when the line has no checkbox.


@dataclass(frozen=True)
class BuildSection:
    build: str
    body: str
    status: str | None
    heading: str
    patches: tuple[PatchLine, ...] = ()


@cache
def _patch_line(build: str) -> re.Pattern[str]:
    """Match a planned patch as a plan lists it: a `-`, `*` or `+` bullet, an optional checkbox, the ID
    in bold or code, an optional goal tag, then a colon or dash."""
    return re.compile(r'^\s*[-*+]\s+(?:\[([ xX])\]\s+)?((?:\*\*|`)?(' + re.escape(build) + r'\.[0-9]+)(?:\*\*|`)?'
                      r'(?: (' + GOAL_TAG + r'))?(?:\*\*|`)?\s*(?::|[—–-]\s))(.*)$')


def _patch(line: str, build: str) -> PatchLine | None:
    match = _patch_line(build).match(line.rstrip('\r\n'))
    if match is None:
        return None
    box, head, patch, tag, rest = match.groups()
    goals = {int(goal): int(points) for goal, points in re.findall(r'G([0-9]+)\+([0-9]+)', tag or '')}
    return PatchLine(patch, (head.replace('**', '').replace('`', '') + rest).rstrip(), rest.strip(), goals,
                     None if box is None else box != ' ')


def heading(line: str) -> tuple[int, str | None] | None:
    match = _HEADING.match(line.rstrip('\r\n'))
    if match is None:
        return None
    level = len(match[1])
    build = _BUILD.match(match[2]) if 2 <= level <= 4 else None
    return level, build[1] if build else None


def markdown_lines(lines: Iterable[str], source: Path) -> Iterator[tuple[int, str, bool]]:
    """Yield source lines with a flag for lines outside fenced examples."""
    fence = ''
    fence_line = 0
    for number, line in enumerate(lines, 1):
        marker = _FENCE.match(line)
        outside = not fence and marker is None
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = ''
        elif marker:
            fence, fence_line = marker[1], number
        yield number, line, outside
    if fence:
        raise ValueError(f'{source}:{fence_line}: Unterminated code fence.')


def build_sections(text: str, source: Path) -> list[BuildSection]:
    result = []
    current: tuple[str, int, int, str] | None = None
    status = None
    patches: list[PatchLine] = []
    position = 0

    def close(end: int) -> None:
        result.append(BuildSection(current[0], text[current[2]:end], status, current[3], tuple(patches)))

    for _, line, outside in markdown_lines(text.splitlines(keepends=True), source):
        if outside:
            if found := heading(line):
                level, build = found
                if current is not None and (level <= current[1] or build is not None):
                    close(position)
                    current = None
                    status = None
                    patches = []
                if build is not None:
                    current = (build, level, position + len(line), line)
            elif current is not None:
                if status is None and line.startswith('Status:'):
                    status = line.removeprefix('Status:').strip()
                elif patch := _patch(line, current[0]):
                    patches.append(patch)
        position += len(line)
    if current is not None:
        close(len(text))
    return result


def section_lines(text: str, source: Path, name: str) -> list[str]:
    """Lines under the heading called `name`, outside fenced examples, up to the next heading of its level or above."""
    result: list[str] = []
    level = 0
    for _, line, outside in markdown_lines(text.splitlines(), source):
        if not outside:
            continue
        match = _HEADING.match(line)
        if match:
            if level and len(match[1]) <= level:
                level = 0
            if not level and match[2].strip().lower() == name.lower():
                level = len(match[1])
                continue
        if level:
            result.append(line)
    return result


def find_build_section(text: str, build: str, source: Path) -> BuildSection:
    matches = [section for section in build_sections(text, source) if section.build == build]
    if not matches:
        raise ValueError(f'Cannot find a heading for build {build} in {source}.')
    return matches[0]


def is_redo(redo: int) -> bool:
    """Treat redo zero as the original build."""
    return redo != 0
