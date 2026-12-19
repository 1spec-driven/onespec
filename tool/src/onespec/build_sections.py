"""Read build records with one Markdown heading and fence rule."""

import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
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
class BuildSection:
    build: str
    body: str
    status: str | None
    heading: str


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
    position = 0
    for _, line, outside in markdown_lines(text.splitlines(keepends=True), source):
        if outside:
            if found := heading(line):
                level, build = found
                if current is not None and (level <= current[1] or build is not None):
                    result.append(BuildSection(current[0], text[current[2]:position], status, current[3]))
                    current = None
                    status = None
                if build is not None:
                    current = (build, level, position + len(line), line)
            elif current is not None and status is None and line.startswith('Status:'):
                status = line.removeprefix('Status:').strip()
        position += len(line)
    if current is not None:
        result.append(BuildSection(current[0], text[current[2]:], status, current[3]))
    return result


def find_build_section(text: str, build: str, source: Path) -> BuildSection:
    matches = [section for section in build_sections(text, source) if section.build == build]
    if not matches:
        raise ValueError(f'Cannot find a heading for build {build} in {source}.')
    return matches[0]


def is_redo(redo: int) -> bool:
    """Treat redo zero as the original build."""
    return redo != 0
