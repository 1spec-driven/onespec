"""Install the packaged skills into the agents' user directories."""

import os
import shutil
import subprocess
from pathlib import Path
from tempfile import mkdtemp

from onespec.build import _FRONTMATTER, _frontmatter_value, skill_names


def _owned(path: Path) -> bool:
    if not path.is_dir() or not (path / "VERSION").is_file():
        return False
    try:
        frontmatter = _FRONTMATTER.match((path / "SKILL.md").read_text(encoding="utf-8"))
    except (OSError, UnicodeError):
        return False
    return frontmatter is not None and _frontmatter_value(frontmatter[1], "name") == path.name


def _check_destination(path: Path) -> None:
    if (path.exists() or path.is_symlink()) and not _owned(path):
        raise ValueError(f"Refusing to replace {path}. Expected a OneSpec skill named {path.name} with a VERSION file.")


def _links_to(path: Path, target: Path) -> bool:
    if not path.is_symlink():
        return False
    pointed = path.parent / path.readlink()
    return pointed.parent.resolve() / pointed.name == target.parent.resolve() / target.name


def _install_path(path: Path, source: Path, *, link: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = Path(mkdtemp(dir=path.parent, prefix=".onespec-install-"))
    replacement = temporary / "replacement"
    backup = temporary / "previous"
    keep_backup = False
    try:
        if link:
            replacement.symlink_to(source, target_is_directory=True)
        else:
            shutil.copytree(source, replacement)
        _check_destination(path)
        try:
            if path.exists() or path.is_symlink():
                path.rename(backup)
            replacement.rename(path)
        except BaseException as failure:
            if backup.exists() or backup.is_symlink():
                try:
                    if path.exists() or path.is_symlink():
                        raise FileExistsError(f"{path} now exists")
                    backup.rename(path)
                except OSError as error:
                    keep_backup = True
                    raise RuntimeError(f"{failure}. Could not restore {path}: {error}. "
                                       f"The previous skill is at {backup}.") from failure
            raise
    finally:
        if not keep_backup:
            shutil.rmtree(temporary, ignore_errors=True)
    print(f"wrote: {path}")


def install_skills(source: Path) -> None:
    """Check every destination before installing copies and Claude's links."""
    names = skill_names(source)
    if not names:
        raise ValueError(f"No packaged OneSpec skills in {source}.")
    home = Path.home()
    agents = home / ".agents/skills"
    config = os.environ.get("CLAUDE_CONFIG_DIR")
    claude = Path(config).expanduser().absolute() if config else home / ".claude"
    claude_skills = claude / "skills"
    link_for_claude = claude.is_dir() and claude_skills.resolve() != agents.resolve()
    copies = []
    links = []
    for name in names:
        packaged = source / name
        if not _owned(packaged):
            raise ValueError(f"Invalid packaged OneSpec skill: {packaged}")
        target = agents / name
        _check_destination(target)
        copies.append((target, packaged))
        link = claude_skills / name
        if link_for_claude and not _links_to(link, target):
            _check_destination(link)
            links.append((link, target))

    for target, packaged in copies:
        _install_path(target, packaged, link=False)
    for link, target in links:
        _install_path(link, target, link=True)


def install_with_npx(source: Path) -> None:
    result = subprocess.run(["npx", "--yes", "skills", "add", str(source), "--global", "--yes"], check=False)
    if result.returncode:
        raise RuntimeError(f"npx skills add exited with status {result.returncode}.")
