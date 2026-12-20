"""Compute build metrics from patch subjects and tracked change specifications."""

import re
import subprocess
from collections.abc import Iterator, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path

from onespec.build_sections import PATCH_TAG, build_sections, is_redo

_EXCLUDED_PARTS = frozenset({'vendor', 'vendors', 'node_modules', '.venv', 'dist', 'build', 'target', '__pycache__'})
_LOCK_NAMES = frozenset({'package-lock.json', 'pnpm-lock.yaml', 'yarn.lock', 'npm-shrinkwrap.json', 'poetry.lock', 'uv.lock'})


@dataclass
class Stats:
    added: int = 0
    removed: int = 0
    files: int = 0


class GitCommandError(RuntimeError):
    def __init__(self, root: Path, detail: str) -> None:
        self.detail = detail
        super().__init__(f'Cannot read build history in {root}: {detail}')


def git(root: Path, *args: str, input: str | None = None) -> str:
    """Run git in a checkout and return stdout, failing visibly on error."""
    result = subprocess.run(['git', '-C', str(root), *args], input=input, text=True,
                            capture_output=True, timeout=30, check=False)
    if result.returncode:
        raise GitCommandError(root, result.stderr.strip())
    return result.stdout


def _excluded(root: Path, names: set[str]) -> set[str]:
    if not names:
        return set()
    attributes = git(root, 'check-attr', '-z', '--stdin', 'linguist-generated', 'linguist-vendored',
                      input='\0'.join(sorted(names)) + '\0').split('\0')
    marked: dict[str, list[str]] = {}
    for i in range(0, len(attributes) - 1, 3):
        name, _, value = attributes[i:i + 3]
        marked.setdefault(name, []).append(value)
    excluded: set[str] = set()
    for name in names:
        attributes_for_path = marked.get(name, [])
        if any(value in {'set', 'true'} for value in attributes_for_path):
            excluded.add(name)
            continue
        if any(value in {'unset', 'false'} for value in attributes_for_path):
            continue
        path = Path(name)
        generated = any(path.parts[i:i + 2] in {('impl', 'skills'), ('impl', '.claude-plugin')}
                        for i in range(len(path.parts) - 1))
        if generated or _EXCLUDED_PARTS.intersection(path.parts) or path.name in _LOCK_NAMES or path.suffix == '.lock':
            excluded.add(name)
    return excluded


def _stats(root: Path, commits: list[str]) -> dict[str, int]:
    changes: list[tuple[str, int, int]] = []
    for commit in commits:
        fields = git(root, 'show', '--format=', '--numstat', '-z', commit).split('\0')
        position = 0
        while position < len(fields):
            record = fields[position]
            position += 1
            if not record:
                continue
            added, removed, name = record.split('\t', 2)
            if not name:  # Renames have old and new paths as the next NUL-delimited fields.
                name = fields[position + 1]
                position += 2
            changes.append((name, 0 if added == '-' else int(added), 0 if removed == '-' else int(removed)))
    excluded = _excluded(root, {name for name, _, _ in changes})
    included = [(name, added, removed) for name, added, removed in changes if name not in excluded]
    return asdict(Stats(sum(a for _, a, _ in included), sum(r for _, _, r in included),
                        len({name for name, _, _ in included})))


def _specifications(root: Path, *, ref: str | None = None) -> Iterator[tuple[str, str]]:
    names = (git(root, 'ls-tree', '-r', '--name-only', '-z', ref) if ref else git(root, 'ls-files', '-z', '*.md'))
    for name in names.split('\0'):
        if not name or not name.endswith('.md'):
            continue
        path = root / name
        if ref is None and not path.exists():
            continue
        text = git(root, 'show', f'{ref}:{name}') if ref else path.read_text(encoding='utf-8')
        yield name, text


def defined_builds(root: Path) -> set[str]:
    return {section.build for name, text in _specifications(root)
            for section in build_sections(text, root / name)}


def planned(root: Path, build: str, *, ref: str | None = None) -> tuple[list[str] | None, str | None, str | None]:
    """Read the planned patch IDs, spec path and status for a build from its change spec."""
    for name, text in _specifications(root, ref=ref):
        path = root / name
        matches = [section for section in build_sections(text, path) if section.build == build]
        if matches:
            section = matches[0]
            return (sorted({patch.id for patch in section.patches}, key=lambda p: int(p.rsplit('.', 1)[1])),
                    name, section.status or None)
    return None, None, None


def approved_goal_points(root: Path, build: str) -> dict[str, int]:
    """Sum each goal's tag points over the patches of the build record at the build's base.

    The base is the commit before the first patch, so only the plan committed at approval counts.
    A build with no patch commit yet or no tagged patch has no approved tags.
    """
    if not root.exists():
        return {}
    try:
        base = build_base(root, build)
    except ValueError:
        return {}
    for name, text in _specifications(root, ref=base):
        matches = [section for section in build_sections(text, root / name) if section.build == build]
        if matches:
            totals: dict[str, int] = {}
            for patch in matches[0].patches:
                for goal, points in patch.goals.items():
                    totals[f'G{goal}'] = totals.get(f'G{goal}', 0) + points
            return dict(sorted(totals.items(), key=lambda item: int(item[0][1:])))
    return {}


def _spec_paths(root: Path, spec: str | None, ref: str) -> frozenset[str]:
    """Return every path the change spec has had, since a retired spec moves after its builds."""
    if spec is None:
        return frozenset()
    names = git(root, 'log', '--follow', '--format=', '--name-only', '-z', ref, '--', spec).split('\0')
    return frozenset({spec, *(name.strip('\n') for name in names if name.strip('\n'))})


def _changes_code(root: Path, commit: str, spec_paths: frozenset[str]) -> bool:
    """Whether a commit changes a file other than the build's change spec, at any of its paths."""
    names = git(root, 'show', '--format=', '--name-only', '-z', commit).split('\0')
    return any(name and name not in spec_paths for name in names)


def patch_points(root: Path, build: str, *, ref: str | None = None) -> dict[str, int]:
    """Sum each planned patch's goal-tag points from the build record."""
    if not root.exists():
        return {}
    for name, text in _specifications(root, ref=ref):
        matches = [section for section in build_sections(text, root / name) if section.build == build]
        if matches:
            return {patch.id: sum(patch.goals.values()) for patch in matches[0].patches if patch.goals}
    return {}


def _patch_changes(root: Path, commits: list[str]) -> tuple[dict[str, int], set[str]]:
    """Map each file a patch commit touched to its added line count (pre-exclusion)."""
    per_file: dict[str, int] = {}
    names: set[str] = set()
    for commit in commits:
        fields = git(root, 'show', '--format=', '--numstat', '-z', commit).split('\0')
        position = 0
        while position < len(fields):
            record = fields[position]
            position += 1
            if not record:
                continue
            added, _removed, name = record.split('\t', 2)
            if not name:
                name = fields[position + 1]
                position += 2
            names.add(name)
            per_file[name] = per_file.get(name, 0) + (0 if added == '-' else int(added))
    return per_file, names


def _path_at_head(root: Path, head: str, name: str) -> bool:
    """Check for a Git object and use the tree to distinguish deletion from read failure."""
    try:
        git(root, 'cat-file', '-e', f'{head}:{name}')
        return True
    except RuntimeError as probe_error:
        detail = str(probe_error)
        try:
            entry = git(root, '--literal-pathspecs', 'ls-tree', '-z', '--full-tree', head, '--', name)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            raise RuntimeError(f'{detail}. Could not confirm whether the path was deleted. {error}') from error
        if not entry:
            return False
        raise RuntimeError(detail) from probe_error


def _rewrite(root: Path, commits: list[str], head_ref: str) -> tuple[dict, list[str]]:
    if not commits:
        return {'added': 0, 'surviving': None, 'percent': None, 'head': None}, []
    try:
        head = git(root, 'rev-parse', head_ref).strip()
    except RuntimeError:
        return {'added': 0, 'surviving': None, 'percent': None, 'head': None}, [f'Rewrite rate unknown for build; cannot read head {head_ref} in {root}.']
    per_file, names = _patch_changes(root, commits)
    excluded = _excluded(root, names)
    included = {name: count for name, count in per_file.items() if name not in excluded}
    added = sum(included.values())
    if added == 0:
        return {'added': 0, 'surviving': None, 'percent': None, 'head': head}, []
    patch_set = set(commits)
    surviving = 0
    warnings: list[str] = []
    for name in sorted(name for name, count in included.items() if count > 0):
        try:
            if not _path_at_head(root, head, name):
                continue
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as error:
            warnings.append(f'Rewrite rate unknown: git cat-file failed for {name} in {root}: {error}')
            return {'added': added, 'surviving': None, 'percent': None, 'head': head}, warnings
        blame = subprocess.run(['git', '-C', str(root), 'blame', '-w', '-M', '--line-porcelain', head, '--', name],
                               capture_output=True, encoding='utf-8', errors='replace', timeout=30, check=False)
        if blame.returncode:
            warnings.append(f'Rewrite rate unknown: git blame failed for {name} in {root}: {blame.stderr.strip()}')
            return {'added': added, 'surviving': None, 'percent': None, 'head': head}, warnings
        for line in blame.stdout.splitlines():
            parts = line.split(' ', 1)
            if (len(parts[0]) == 40 and all(c in '0123456789abcdef' for c in parts[0].lower())
                    and parts[0] in patch_set):
                surviving += 1
    percent = 100 * (added - surviving) / added
    return {'added': added, 'surviving': surviving, 'percent': percent, 'head': head}, warnings


def is_ancestor(root: Path, ancestor: str, descendant: str) -> bool:
    """Report whether a commit is reachable from another, failing visibly on any git error."""
    result = subprocess.run(['git', '-C', str(root), 'merge-base', '--is-ancestor', ancestor, descendant],
                            text=True, capture_output=True, timeout=30, check=False)
    if result.returncode > 1:
        raise RuntimeError(f'Cannot read build history in {root}: {result.stderr.strip()}')
    return result.returncode == 0


def first_patch_commit(root: Path, build: str) -> str:
    history = git(root, 'log', '--single-worktree', '--exclude=refs/heads/onespec-redo/*', '--all', '--format=%H%x09%s')
    records = [line.split('\t', 1) for line in history.splitlines()]
    if any(len(record) != 2 for record in records):
        raise ValueError(f'Cannot read build history in {root}: git log returned a record without a commit subject.')
    first_patch = re.compile(re.escape(build) + r'\.1' + PATCH_TAG + ':')
    first = [commit for commit, subject in records if first_patch.match(subject)]
    if len(first) != 1:
        raise ValueError(f'Cannot redo {build}: identify exactly one original {build}.1 commit.')
    return first[0]


def build_base(root: Path, build: str) -> str:
    return git(root, 'rev-parse', first_patch_commit(root, build) + '^').strip()


def build_metrics(root: Path, build: str, *, redo: int = 0) -> dict:
    if not root.exists():
        return {**dict.fromkeys(('planned_patches', 'committed_patches', 'spec', 'status', 'last_commit_at',
                                'first_patch_at', 'last_patch_at', 'drift_percent', 'stats', 'review_fixes', 'duplicate_patch_commits')),
                'rewrite': {'added': 0, 'surviving': None, 'percent': None, 'head': None},
                'warnings': [f'Project directory is unavailable: {root}; build history metrics are unknown.']}
    ref = f'onespec-redo/{build}-{redo}' if is_redo(redo) else None
    if ref:
        base = build_base(root, build)
        revisions = [f'{base}..{ref}']
    else:
        revisions = ['--single-worktree', '--exclude=refs/heads/onespec-redo/*', '--all']
    history = git(root, 'log', *revisions, '--format=%H%x09%ct%x09%s')
    patch_subject = re.compile('^(' + re.escape(build) + r'\.\d+)' + PATCH_TAG + ': ')
    patches: dict[str, list[str]] = {}
    fixes: list[str] = []
    activity: list[float] = []
    patch_activity: list[float] = []
    for line in history.splitlines():
        fields = line.split('\t', 2)
        if len(fields) != 3:
            raise ValueError(f'Cannot read build history in {root}: git log returned an incomplete commit record.')
        commit, stamp, subject = fields
        match = patch_subject.match(subject)
        if match:
            patches.setdefault(match[1], []).append(commit)
            activity.append(float(stamp))
            patch_activity.append(float(stamp))
        elif subject.startswith(build + ': '):
            fixes.append(commit)
            activity.append(float(stamp))
    planned_patches, spec, status = planned(root, build, ref=ref)
    spec_paths = _spec_paths(root, spec, ref if ref else 'HEAD')
    fixes = [commit for commit in fixes if _changes_code(root, commit, spec_paths)]
    committed = sorted(patches, key=lambda p: int(p.rsplit('.', 1)[1]))
    patch_commits = [commit for commits in patches.values() for commit in commits]
    head_ref = ref if ref else 'HEAD'
    rewrite, rewrite_warnings = _rewrite(root, patch_commits, head_ref)
    warnings = ([] if planned_patches is not None else [f'No tracked change spec record for {build} in {root}; plan metrics are unknown.']) + rewrite_warnings
    return {'planned_patches': planned_patches, 'committed_patches': committed, 'spec': spec, 'status': status, 'last_commit_at': max(activity, default=None),
            'first_patch_at': min(patch_activity, default=None),
            'last_patch_at': max(patch_activity, default=None),
            'drift_percent': patch_drift(planned_patches, committed),
            'stats': _stats(root, patch_commits),
            'rewrite': rewrite,
            'review_fixes': {'commits': len(fixes), **_stats(root, fixes)},
            'duplicate_patch_commits': {patch: len(commits) for patch, commits in patches.items() if len(commits) > 1},
            'warnings': warnings}



def patch_drift(planned: Sequence[str] | None, committed: Sequence[str]) -> float | None:
    """Count missing and extra IDs as a percentage of the planned patch set."""
    if not planned:
        return None
    plan = set(planned)
    return 100 * len(plan.symmetric_difference(committed)) / len(plan)
