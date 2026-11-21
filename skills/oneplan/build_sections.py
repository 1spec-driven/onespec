"""Read build records with one Markdown heading and fence rule."""

import re
from dataclasses import dataclass
from pathlib import Path

_HEADING = re.compile(r'^(#{1,6})[ \t]+(.+?)[ \t]*#*[ \t]*$')
_BUILD = re.compile(r'(?:Build[ \t]+)?([A-Z]{2,}[0-9]+)\b')
_FENCE = re.compile(r'^\s*(`{3,}|~{3,})(.*)$')


@dataclass(frozen=True)
class BuildSection:
    build: str
    body: str


def build_sections(text: str, source: Path) -> list[BuildSection]:
    headings: list[tuple[int, int, int, str | None]] = []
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
            headings.append((position, position + len(line), level, match[1] if match else None))
        position += len(line)
    if fence:
        raise ValueError(f'Unterminated code fence in {source}.')
    result = []
    for index, (_, start, level, build) in enumerate(headings):
        if build is None:
            continue
        end = next((offset for offset, _, next_level, next_build in headings[index + 1:]
                    if next_level <= level or next_build is not None), len(text))
        result.append(BuildSection(build, text[start:end]))
    return result


def find_build_section(text: str, build: str, source: Path) -> BuildSection:
    matches = [section for section in build_sections(text, source) if section.build == build]
    if len(matches) != 1:
        raise ValueError(f'Expected exactly one heading for build {build} in {source}; found {len(matches)}.')
    return matches[0]
