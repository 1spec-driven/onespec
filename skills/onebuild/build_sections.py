"""Read build records with one Markdown heading and fence rule."""

import re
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


def build_sections(text: str, source: Path) -> list[BuildSection]:
    result = []
    current: tuple[str, int, int] | None = None
    fence = ''
    position = 0
    for line in text.splitlines(keepends=True):
        marker = _FENCE.match(line)
        if fence:
            if marker and marker[1][0] == fence[0] and len(marker[1]) >= len(fence) and not marker[2].strip():
                fence = ''
        elif marker:
            fence = marker[1]
        elif heading := _HEADING.match(line.rstrip('\r\n')):
            level = len(heading[1])
            match = _BUILD.match(heading[2]) if 2 <= level <= 4 else None
            if current is not None and (level <= current[1] or match is not None):
                build, _, start = current
                result.append(BuildSection(build, text[start:position]))
                current = None
            if match is not None:
                current = (match[1], level, position + len(line))
        position += len(line)
    if fence:
        raise ValueError(f'Unterminated code fence in {source}.')
    if current is not None:
        build, _, start = current
        result.append(BuildSection(build, text[start:]))
    return result


def find_build_section(text: str, build: str, source: Path) -> BuildSection:
    matches = [section for section in build_sections(text, source) if section.build == build]
    if not matches:
        raise ValueError(f'Cannot find a heading for build {build} in {source}.')
    return matches[0]


def is_redo(redo: int) -> bool:
    """Treat redo zero as the original build."""
    return redo != 0
