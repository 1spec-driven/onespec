"""Start an independently measured build from its committed, unstarted plan."""

import re
import uuid
from datetime import UTC, datetime
from pathlib import Path
from subprocess import TimeoutExpired

from onespec.archive import append_record, iter_records
from onespec.build_sections import BUILD_ID, find_build_section
from onespec.dispatch import close_terminal, launch
from onespec.metrics import (
    GitCommandError,
    build_base,
    first_patch_commit,
    git,
    is_ancestor,
    patch_line_pattern,
    planned,
)

_MAX_REDOS = 100_000


def redo_annotations(archive: Path, project: str, build: str, redo: int) -> list[dict]:
    warnings: list[str] = []
    matches = []
    for count, entry in enumerate(iter_records(archive / 'redos.jsonl', warnings), 1):
        if count > _MAX_REDOS:
            raise ValueError(f'Redo archive is too large to process: {archive / "redos.jsonl"}')
        if (entry.get('project'), entry.get('build'), entry.get('redo')) == (project, build, redo):
            matches.append(entry)
    if warnings:
        raise ValueError('; '.join(warnings))
    return matches


def _redo_base(root: Path, build: str, original: str, requested: str | None) -> str:
    """Return the commit the redo starts from: the original base, or a requested one that still precedes the original work."""
    if requested is None:
        return original
    try:
        base = git(root, 'rev-parse', '--verify', '--quiet', f'{requested}^{{commit}}').strip()
    except RuntimeError as error:
        raise ValueError(f'Cannot redo {build}: --base {requested} is not a commit in {root}.') from error
    if not is_ancestor(root, original, base) or is_ancestor(root, first_patch_commit(root, build), base):
        raise ValueError(f'Cannot redo {build}: --base {requested} must follow the original base and come before {build}.1.')
    return base


def _remove_worktree(root: Path, worktree: Path, cleanup: list[str]) -> None:
    git_failure = None
    try:
        git(root, 'worktree', 'remove', '--force', str(worktree))
    except (OSError, RuntimeError, TimeoutExpired) as failure:
        git_failure = failure
    try:
        worktree.rmdir()
    except FileNotFoundError:
        return
    except OSError as failure:
        if git_failure is not None:
            cleanup.append(f'worktree {worktree} remains: {git_failure}')
        cleanup.append(f'directory {worktree} remains: {failure}')


def start_redo(cwd: Path, build: str, *, builder: str, reason: str, archive: Path, skill: Path,
               base: str | None = None) -> dict:
    if not re.fullmatch(BUILD_ID, build):
        raise ValueError('Supply a build ID such as VT5.')
    if not reason.strip():
        raise ValueError('A redo requires a non-empty --reason.')
    root = Path(git(cwd, 'rev-parse', '--show-toplevel').strip())
    requested_base = base is not None
    base = _redo_base(root, build, build_base(root, build), base)
    patches, spec_name, status = planned(root, build, ref=base)
    plan = git(root, 'show', f'{base}:{spec_name}') if spec_name else ''
    section = find_build_section(plan, build, root / spec_name).body if spec_name else ''
    checks = [box for box, _patch in re.findall(r'(?m)^\s*-\s+\[([ xX])\]\s+' + patch_line_pattern(build), section)]
    if not patches or len(checks) != len(patches) or any(check != ' ' for check in checks) or not (status or '').startswith('planned, approved'):
        where = f'at --base {base[:8]}' if requested_base else 'before its first patch'
        raise ValueError(f'Cannot redo {build}: the approved, unstarted plan was not committed {where}.')
    branches = git(root, 'for-each-ref', '--format=%(refname:short)', 'refs/heads/onespec-redo/').splitlines()
    numbers = [int(match[1]) for branch in branches if (match := re.fullmatch(re.escape(f'onespec-redo/{build}-') + r'([1-9][0-9]*)', branch))]
    number = max(numbers, default=0) + 1
    branch = f'onespec-redo/{build}-{number}'
    worktree = root.with_name(f'{root.name}-redo-{build}-{number}')
    if worktree.exists():
        raise ValueError(f'Redo worktree already exists: {worktree}; preserve it and choose another branch number.')
    name = 'onebuild-' + uuid.uuid4().hex[:12]
    record = {'project': str(root), 'build': build, 'redo': number, 'builder': builder, 'base': base,
              'branch': branch, 'worktree': str(worktree), 'reason': reason, 'time': datetime.now(UTC).isoformat()}
    branch_created = False
    directory_created = False
    dispatch_started = False
    try:
        try:
            # Claim the branch and directory separately so cleanup owns each it removes.
            git(root, 'branch', '--no-track', branch, base)
            branch_created = True
            worktree.mkdir()
            directory_created = True
            git(root, 'worktree', 'add', str(worktree), branch)
        except (OSError, RuntimeError, TimeoutExpired) as error:
            detail = error.detail if isinstance(error, GitCommandError) else str(error)
            raise RuntimeError(f'Cannot create the redo worktree {worktree}: {detail}') from error
        append_record(archive / 'redos.jsonl', record)
        dispatch_started = True
        result = launch(worktree / spec_name, skill=skill, builder=builder, cwd=worktree / cwd.resolve().relative_to(root),
                        name=name, redo=number, archive=archive)
    except (OSError, RuntimeError, ValueError) as error:
        cleanup = []
        if dispatch_started and isinstance(error, RuntimeError):
            try:
                closed = close_terminal(name)
                if closed['reason'] != 'terminal closed':
                    raise RuntimeError(closed['reason'])
            except (OSError, RuntimeError, ValueError) as failure:
                raise RuntimeError(f'{error}. Cannot stop terminal {name}: {failure}; worktree and branch remain at {worktree}.') from error
        if directory_created:
            _remove_worktree(root, worktree, cleanup)
        if branch_created:
            try:
                git(root, 'branch', '-D', branch)
            except (OSError, RuntimeError, TimeoutExpired) as failure:
                cleanup.append(f'branch {branch} remains: {failure}')
        detail = '; '.join(cleanup)
        if not detail:
            detail = 'removed resources created for this redo' if branch_created else 'existing branches and worktrees preserved'
        raise RuntimeError(f'{error}. Redo cleanup: {detail}. Any appended redo record remains as an attempt record; retry the command after correcting the error.') from error
    return {**record, **result, 'redo': number}
