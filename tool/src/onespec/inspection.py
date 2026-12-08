"""Compare a build's plan and acceptance evidence with its git history."""

import re
from collections import defaultdict
from collections.abc import Iterator
from pathlib import Path

from onespec.build_log import log_events, started_terminals
from onespec.build_sections import find_build_section
from onespec.dispatch import build_log_path
from onespec.metrics import git, is_ancestor, patch_line_pattern


def _commits(root: Path, revision: str) -> Iterator[tuple[str, str]]:
    history = git(root, 'log', '--reverse', '--topo-order', '--format=%H%x09%s', revision, '--')
    for line in history.splitlines():
        commit, subject = line.split('\t', 1)
        yield commit, subject


def _patch_report(root: Path, ref: str, plan: str, build: str) -> Iterator[str]:
    tagged = re.compile(rf'^({re.escape(build)}\.\d+)\b')
    commits: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for commit, subject in _commits(root, ref):
        if match := tagged.match(subject):
            commits[match[1]].append((commit, subject))

    patch = re.compile(r'^\s*[-*+]\s+(?:\[[ xX]\]\s+)?(' + patch_line_pattern(build) + r')(.*)$')
    for line in plan.splitlines():
        if not (match := patch.match(line)):
            continue
        prefix, patch_id, title = match.groups()
        planned = (prefix.replace('**', '').replace('`', '') + title).rstrip()
        if not commits[patch_id]:
            yield f'missing {planned}'
            continue
        candidates = commits[patch_id]
        index = next((i for i, (_, subject) in enumerate(candidates) if subject == planned), 0)
        commit, subject = candidates.pop(index)
        if subject == planned:
            yield f'patch {commit[:8]} {planned}'
        else:
            yield f'drift {commit[:8]} {planned}'
            yield f'  actual {subject}'
    for extra in commits.values():
        for commit, subject in extra:
            yield f'extra {commit[:8]} {subject}'


def _evidence_report(root: Path, ref: str, log: Path) -> Iterator[str]:
    acceptance = next(reversed(list(log_events(log, 'accept'))), None)
    if acceptance is None:
        yield 'acceptance: missing'
        return
    head, tree = acceptance.get('head'), acceptance.get('tree')
    yield f'acceptance head={head or "missing"} tree={tree or "missing"}'
    if head is None:
        return
    if not re.fullmatch(r'[0-9a-fA-F]{8,64}', head):
        raise ValueError(f'Invalid acceptance head {head!r} in {log}.')
    if not is_ancestor(root, head, ref):
        raise ValueError(f'Acceptance head {head} in {log} is outside the history of {ref}.')
    for commit, subject in _commits(root, f'{head}..{ref}'):
        yield f'later {commit[:8]} {subject}'
        paths = git(root, 'show', '--format=', '--name-only', '--diff-merges=first-parent', '--no-renames', commit, '--')
        yield from (f'  {path}' for path in paths.splitlines())


def inspect_build(spec: Path, build: str, redo: int) -> list[str]:
    plan = find_build_section(spec.read_text(encoding='utf-8'), build, spec).body
    root = Path(git(spec.resolve().parent, 'rev-parse', '--show-toplevel').rstrip('\n'))
    log = build_log_path(root, build, redo)
    if not redo:
        declared = re.search(r'(?m)^\*\*Builder log\.\*\*[ \t]*(?:\n[ \t]*)?`([^`]+)`', plan)
        if declared:
            log = root / Path(declared[1]).expanduser()
    terminals = started_terminals(log)
    ref = f'refs/heads/onespec-redo/{build}-{redo}' if redo else 'HEAD'
    return [
        f'log {log}',
        *_patch_report(root, ref, plan, build),
        *_evidence_report(root, ref, log),
        *(f'terminal {terminal}' for terminal in terminals),
    ]
