"""Publish the factory's built subtree and its release tag as one update."""

import re
import subprocess
import tomllib
from pathlib import Path

_PREFIX = 'onespec/impl'
_MAIN = 'refs/heads/main'


def _git(directory: Path, *args: str, allowed: tuple[int, ...] = (0,)) -> subprocess.CompletedProcess[str]:
    try:
        result = subprocess.run(['git', '-C', str(directory), *args], capture_output=True, text=True,
                                timeout=120, check=False)
    except subprocess.TimeoutExpired as error:
        raise ValueError(f'git {args[0]} timed out') from error
    if result.returncode not in allowed:
        detail = result.stderr.strip() or result.stdout.strip() or f'exit status {result.returncode}'
        raise ValueError(f'git {args[0]}: {detail}')
    return result


def _ensure_commit(root: Path, target: str, commit: str) -> None:
    if _git(root, 'cat-file', '-e', f'{commit}^{{commit}}', allowed=(0, 1, 128)).returncode:
        _git(root, 'fetch', '--no-tags', '--no-write-fetch-head', '--', target, commit)


def _release_tag(root: Path, head: str, tag: str | None) -> str:
    manifest = f'{_PREFIX}/pyproject.toml'
    package = tomllib.loads(_git(root, 'show', f'{head}:{manifest}').stdout).get('project')
    version = package.get('version') if isinstance(package, dict) else None
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise ValueError(f'{manifest} must declare an x.y.z project version')
    if tag is not None and tag != f'v{version}':
        raise ValueError(f'tag {tag} differs from package version {version}')
    return f'v{version}'


def _tag_target(refs: dict[str, str], ref: str) -> str | None:
    return refs.get(f'{ref}^{{}}', refs.get(ref))


def publish_release(directory: Path, tag: str | None, *, remote: str) -> tuple[str, str]:
    root = Path(_git(directory, 'rev-parse', '--show-toplevel').stdout.strip())
    head = _git(root, 'rev-parse', 'HEAD').stdout.strip()
    tag = _release_tag(root, head, tag)
    tag_ref = f'refs/tags/{tag}'
    targets = _git(root, 'remote', 'get-url', '--push', '--all', '--', remote).stdout.splitlines()
    if len(targets) != 1:
        raise ValueError(f'remote {remote} must have exactly one push URL')
    target = targets[0]
    split = _git(root, 'subtree', 'split', '--prefix', _PREFIX, head).stdout.strip()
    names = [_MAIN, tag_ref, f'{tag_ref}^{{}}']
    refs = {ref: oid for oid, ref in (line.split('\t', 1) for line in
                                    _git(root, 'ls-remote', '--', target, *names).stdout.splitlines())}
    published = _tag_target(refs, tag_ref)
    if published is not None and published != split:
        raise ValueError(f'tag {tag} already names another commit ({published})')

    tip = refs.get(_MAIN)
    refspecs = [f'{split}:{_MAIN}']
    if published is None:
        refspecs.append(f'{split}:{tag_ref}')
    if tip is not None and tip != split:
        _ensure_commit(root, target, tip)
        if _git(root, 'merge-base', '--is-ancestor', tip, split, allowed=(0, 1)).returncode:
            raise ValueError(f'public main does not fast-forward from {tip} to {split}')

    _git(root, 'push', '--atomic', '--no-follow-tags', '--', target, *refspecs)
    return tag, split
