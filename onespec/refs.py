"""Check repository-local spec links and heading annotations."""

import re
from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from difflib import get_close_matches
from pathlib import Path
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt
from markdown_it.token import Token

from onespec.metrics import git

_FRONTMATTER = re.compile(r'\A---[ \t]*\n(.*?)^---[ \t]*(?:\n|$)', re.MULTILINE | re.DOTALL)
_REFINES = re.compile(r'^refines:[ \t]*(.*)$', re.MULTILINE)
_ANNOTATION = re.compile(r"""^\s*(?:(?:\#|//|/\*+|\*|<!--|--|;|["']{3}|[-+])\s*)?\(spec\)[ \t]+(.+)$""")
_COMMENT_END = re.compile(r"""\s*(?:"{3}|'{3}|\*/|-->)\s*$""")


@dataclass(frozen=True, order=True)
class Problem:
    path: Path
    line: int
    detail: str

    def __str__(self) -> str:
        return f'{self.path.as_posix()}:{self.line}: {self.detail}'


@dataclass(frozen=True)
class Heading:
    title: str
    line: int
    anchor: str
    parents: tuple[str, ...]


def _normalized(text: str) -> str:
    return re.sub(r'[\W_]+', '', text.casefold())


def _headings(tokens: list[Token]) -> Iterator[Heading]:
    parents: list[tuple[int, str]] = []
    anchors: set[str] = set()
    for index, token in enumerate(tokens):
        if token.type != 'heading_open' or token.map is None:
            continue
        level = int(token.tag[1])
        title = ''.join(child.content for child in tokens[index + 1].children or ()
                        if child.type in {'text', 'code_inline', 'image'}).strip()
        slug = re.sub(r'[^\w -]', '', title.lower()).replace(' ', '-')
        anchor = slug
        suffix = 1
        while anchor in anchors:
            anchor = f'{slug}-{suffix}'
            suffix += 1
        anchors.add(anchor)
        while parents and parents[-1][0] >= level:
            parents.pop()
        yield Heading(title, token.map[0] + 1, anchor, tuple(parent for _, parent in parents))
        parents.append((level, title))


def _local_path(root: Path, parent: Path, target: str) -> Path | None:
    path = (root / target.lstrip('/') if target.startswith('/') else parent / target).resolve()
    return path if path.is_relative_to(root) else None


def _links(tokens: list[Token]) -> Iterator[tuple[int, str]]:
    for token in tokens:
        if token.type != 'inline' or token.map is None:
            continue
        line = token.map[0] + 1
        for child in token.children or ():
            if child.type == 'link_open' and (href := child.attrGet('href')):
                yield line, href
            elif child.type in {'softbreak', 'hardbreak'}:
                line += 1


def _annotations(text: str, tokens: list[Token]) -> Iterator[tuple[int, str]]:
    examples = {number for token in tokens if token.type in {'fence', 'code_block'} and token.map
                for number in range(token.map[0] + 1, token.map[1] + 1)}
    for number, line in enumerate(text.splitlines(), 1):
        if number not in examples and (match := _ANNOTATION.match(line)):
            reference = _COMMENT_END.sub('', match[1]).strip()
            if reference and not reference.startswith('<'):
                yield number, reference


def _read_text(path: Path) -> str:
    if path.is_symlink() or not path.is_file():
        return ''
    content = path.read_bytes()
    if b'\0' in content:
        return ''
    try:
        return content.decode('utf-8-sig').replace('\r\n', '\n').replace('\r', '\n')
    except UnicodeDecodeError:
        return ''


def check_references(root: Path) -> list[Problem]:
    root = root.resolve()
    tracked = {root / name for name in git(root, 'ls-files', '-z').split('\0') if name}
    new_markdown = {root / name for name in
                    git(root, 'ls-files', '-z', '--others', '--exclude-standard', '--', '*.md').split('\0') if name}
    markdown = MarkdownIt('commonmark')
    documents: dict[Path, str] = {}
    parsed: dict[Path, list[Token]] = {}
    specs: set[Path] = set()
    problems: list[Problem] = []

    for path in sorted(tracked | new_markdown):
        if path.suffix.lower() != '.md' or not path.is_file():
            continue
        text = documents[path] = _read_text(path)
        if path.name.lower() == 'spec.md':
            specs.add(path)
        if not (frontmatter := _FRONTMATTER.match(text)):
            continue
        if edge := _REFINES.search(frontmatter[1]):
            specs.add(path)
            target = edge[1].strip().strip('"\'')
            locations = (_local_path(root, path.parent, target), _local_path(root, root, target))
            resolved = next((location for location in locations if location and location.is_file()), None)
            if resolved is None:
                line = text.count('\n', 0, frontmatter.start(1) + edge.start()) + 1
                problems.append(Problem(path.relative_to(root), line, f'broken refines target: {target}'))
            elif resolved.suffix.lower() == '.md':
                specs.add(resolved)
        documents[path] = '\n' * frontmatter[0].count('\n') + text[frontmatter.end():]

    def tokens_for(path: Path) -> list[Token]:
        if path not in parsed:
            parsed[path] = markdown.parse(documents[path] if path in documents else _read_text(path))
        return parsed[path]

    headings: dict[str, list[tuple[Path, Heading]]] = defaultdict(list)
    candidates: dict[str, str] = {}
    spec_headings = {path: list(_headings(tokens_for(path))) for path in specs}
    anchors = {path: {heading.anchor for heading in entries} for path, entries in spec_headings.items()}
    for path in sorted(specs):
        relative = path.relative_to(root)
        if 'history' not in relative.parts[:-1]:
            for heading in spec_headings[path]:
                key = _normalized(heading.title)
                headings[key].append((relative, heading))
                candidates.setdefault(key, heading.title)
                for parent in heading.parents:
                    qualified = f'{_normalized(parent)}/{key}'
                    if (relative, heading) not in headings[qualified]:
                        headings[qualified].append((relative, heading))
                    candidates.setdefault(qualified, f'{parent} / {heading.title}')
        for line, href in _links(tokens_for(path)):
            url = urlsplit(href)
            if url.scheme or url.netloc:
                continue
            target_path = _local_path(root, path.parent, unquote(url.path)) if url.path else path
            if target_path is None or not target_path.exists():
                problems.append(Problem(relative, line, f'broken Markdown link: {href}'))
            elif url.fragment and target_path.suffix.lower() == '.md':
                if target_path not in anchors:
                    anchors[target_path] = {heading.anchor for heading in _headings(tokens_for(target_path))}
                if unquote(url.fragment) not in anchors[target_path]:
                    problems.append(Problem(relative, line, f'unresolved Markdown heading: {href}'))

    for path in sorted(tracked):
        relative = path.relative_to(root)
        if 'history' in relative.parts[:-1]:
            continue
        text = documents[path] if path in documents else _read_text(path)
        if '(spec)' not in text:
            continue
        for line, reference in _annotations(text, tokens_for(path) if path in documents else []):
            key = '/'.join(map(_normalized, re.split(r'\s+/\s+', reference, maxsplit=1)))
            matches = headings.get(key, [])
            if len(matches) == 1:
                continue
            if matches:
                locations = ', '.join(f'{name.as_posix()}:{heading.line}' for name, heading in matches)
                detail = f'ambiguous annotation: {reference} ({locations})'
            else:
                possible = (candidate for candidate in candidates if ('/' in candidate) == ('/' in key))
                near = get_close_matches(key, possible, n=3)
                suggestions = ', '.join(candidates[candidate] for candidate in near)
                detail = f'unresolved annotation: {reference}' + (f'; near matches: {suggestions}' if near else '')
            problems.append(Problem(relative, line, detail))

    return sorted(problems)
