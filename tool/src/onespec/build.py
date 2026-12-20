from __future__ import annotations

import json
import posixpath
import re
import shutil
import subprocess
import sys
import tomllib
from collections.abc import Iterator
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import unquote, urlsplit

from markdown_it import MarkdownIt

_SHARED_LINK = re.compile(r"\]\(\.\./_shared/([^)\s]+)\)")
_RELATIVE_LINK = re.compile(r"\]\((?![a-z]+:|#)([^)\s]+)\)")
_VERSION = re.compile(r"\d+\.\d+\.\d+\n")
_FRONTMATTER = re.compile(r"\A---[ \t]*\n(.*?)^---[ \t]*(?:\n|$)", re.MULTILINE | re.DOTALL)
_INSTALL_DOCS = {"README.md", "docs/user.md"}
_GIT_INSTALL_TAG = re.compile(r"(git\+https://github\.com/1spec-driven/onespec@v)(?:\d+\.\d+\.\d+|<version>)(#subdirectory=tool)")
_PYPI_INSTALL_VERSION = re.compile(r"(uv tool install 'onespec\[telemetry\]==)(?:\d+\.\d+\.\d+|<version>)(')")


@dataclass
class Skill:
    name: str
    content: str
    files: dict[str, str] | None = None


@dataclass
class BuiltFile:
    path: Path
    content: str


@dataclass(frozen=True)
class _DiagramTheme:
    filename: str
    graph: tuple[tuple[str, str], ...]
    node: tuple[tuple[str, str], ...]
    edge: tuple[tuple[str, str], ...]


# Graphviz -G/-N/-E defaults. -Gcolor colors the cluster outlines. These two
# themes reproduce the hand-themed SVGs byte for byte.
_GUIDE_DIAGRAMS = (
    _DiagramTheme(
        "levels.svg",
        (("bgcolor", "transparent"), ("fontcolor", "#7b8794"), ("color", "#7b8794")),
        (("fontcolor", "#1f2933"), ("fillcolor", "#eef3fb"), ("color", "#5b7db1")),
        (("fontcolor", "#7b8794"), ("color", "#52606d")),
    ),
    _DiagramTheme(
        "levels-dark.svg",
        (("bgcolor", "transparent"), ("fontcolor", "#9aa5b1"), ("color", "#9aa5b1")),
        (("fontcolor", "#e4e7eb"), ("fillcolor", "#1f2d3d"), ("color", "#6f9bd6")),
        (("fontcolor", "#9aa5b1"), ("color", "#9aa5b1")),
    ),
)


def _include_section(path: Path, text: str, section: str) -> str:
    headings = []
    tokens = MarkdownIt('commonmark').parse(text)
    for index, token in enumerate(tokens):
        if token.type == 'heading_open' and token.level == 0 and token.map is not None:
            title = ''.join(child.content for child in tokens[index + 1].children or ()
                            if child.type in ('text', 'code_inline', 'image'))
            slug = '-'.join(re.sub(r'[^\w\s-]', '', title.casefold()).split())
            headings.append((token.map[0], token.tag, slug))
    matches = [index for index, (_, _, name) in enumerate(headings) if name == section]
    if not matches:
        raise ValueError(f'Unknown section {section!r} in {path}')
    if len(matches) > 1:
        raise ValueError(f'Ambiguous section {section!r} in {path}')
    index = matches[0]
    start, level, _ = headings[index]
    end = next((line for line, tag, _ in headings[index + 1:] if tag <= level), None)
    return ''.join(text.splitlines(keepends=True)[start:end]).rstrip('\n')


def resolve_includes(text: str, base_dir: Path) -> str:
    """Expand include directives for a Markdown file or one of its heading sections."""
    pattern = re.compile(r"<!-- include: ([^\s>]+) -->")

    def replacer(match: re.Match) -> str:
        relative, marker, section = match.group(1).partition('#')
        include_path = base_dir / relative
        try:
            content = include_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            raise FileNotFoundError(f"Include file not found: {include_path}")
        return _include_section(include_path, content, section) if marker else content

    return pattern.sub(replacer, text)


def _skills_source_dir() -> Path:
    """onespec/skills/, in the product root above tools/onespec/src/onespec/."""
    return Path(__file__).resolve().parents[4] / "skills"


def load_skill(name: str, skills_dir: Path | None = None) -> Skill:
    """Load a skill's SKILL.md by its directory name and resolve its includes.

    Every file beside SKILL.md travels with the skill as well; includes
    resolve in SKILL.md only. Afterwards each Markdown link to
    `../_shared/<path>` copies that shared file to `<path>` in the skill
    and relinks to it, so the built skill never mentions `_shared/`.
    """
    base = skills_dir if skills_dir is not None else _skills_source_dir()
    skill_dir = base / name
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8")
    content = resolve_includes(text, skill_dir)
    extra: dict[str, str] = {}
    for path in sorted(skill_dir.rglob("*")):
        if not path.is_file() or path.name == ".DS_Store":
            continue
        rel = path.relative_to(skill_dir).as_posix()
        if rel == "SKILL.md":
            continue
        extra[rel] = path.read_text(encoding="utf-8")
    content = _resolve_shared_links(name, base, content, extra)
    return Skill(name=name, content=content, files=extra)


def load_all_skills(skills_dir: Path | None = None) -> list[Skill]:
    """Load every skill source. Called when a build runs, so it reads the
    skill sources then, not when this module is imported."""
    base = skills_dir if skills_dir is not None else _skills_source_dir()
    return [load_skill(name, base) for name in skill_names(base)]


def packaged_skills_dir() -> Path:
    """Use the wheel payload, or the published package tree in an editable install."""
    packaged = Path(__file__).resolve().with_name("skills")
    if packaged.is_dir():
        return packaged
    return _skills_source_dir().parent / "impl/tool/src/onespec/skills"


def skill_names(skills_dir: Path | None = None) -> list[str]:
    base = skills_dir if skills_dir is not None else _skills_source_dir()
    return sorted(
        p.name
        for p in base.iterdir()
        if p.is_dir() and p.name != "_shared" and (p / "SKILL.md").is_file()
    )


def _resolve_shared_links(name: str, base: Path, content: str, extra: dict[str, str]) -> str:
    targets = sorted(set(_SHARED_LINK.findall(content)))
    for target in targets:
        rel = posixpath.normpath(target)
        if rel.startswith("..") or Path(rel).is_absolute():
            raise ValueError(f"{name}/SKILL.md links outside the shared tree: ../_shared/{target}")
        try:
            shared_text = (base / "_shared" / rel).read_text(encoding="utf-8")
        except FileNotFoundError:
            raise ValueError(f"{name}/SKILL.md links a missing shared file: ../_shared/{target}") from None
        if _RELATIVE_LINK.search(shared_text):
            raise ValueError(f"{name}/{rel} links on to another file")
        if rel in extra and extra[rel] != shared_text:
            raise ValueError(f"{name}/{rel} differs from the shared file linked to it")
        extra.setdefault(rel, shared_text)
    return _SHARED_LINK.sub(lambda m: f"]({posixpath.normpath(m.group(1))})", content)


def _write_files(files: list[BuiltFile], *, dry_run: bool, quiet: bool = False) -> None:
    for f in files:
        if dry_run:
            print(f"[dry-run] would write: {f.path}")
        else:
            f.path.parent.mkdir(parents=True, exist_ok=True)
            f.path.write_text(f.content, encoding="utf-8", newline="")
            if not quiet:
                print(f"wrote: {f.path}")


def write_package_versions(files: list[BuiltFile], *, dry_run: bool) -> None:
    """Put every replacement and rollback copy on its destination filesystem before changing a manifest."""
    if dry_run:
        _write_files(files, dry_run=True)
        return

    with ExitStack() as stack:
        staged = []
        for file in files:
            path = file.path.resolve()
            directory = Path(stack.enter_context(TemporaryDirectory(
                dir=path.parent, prefix=".onespec-version-", ignore_cleanup_errors=True,
            )))
            original = directory / "original"
            replacement = directory / "replacement"
            shutil.copy2(path, original)
            replacement.write_text(file.content, encoding="utf-8", newline="")
            shutil.copymode(original, replacement)
            staged.append((path, original, replacement))

        replaced = []
        try:
            for path, original, replacement in staged:
                replacement.replace(path)
                replaced.append((path, original))
        except BaseException:
            for path, original in reversed(replaced):
                try:
                    original.replace(path)
                except OSError as error:
                    print(f"onespec build: could not restore {path}: {error.strerror or error}", file=sys.stderr)
            raise
    for file in files:
        print(f"wrote: {file.path}")


@contextmanager
def removed_on_failure(output_dir: Path) -> Iterator[None]:
    """Remove the output directory, with any parents this build creates, when the build fails.

    An output directory that already existed stays, partly written; rerunning the build replaces it.
    A failed removal is reported on stderr and the build's own error propagates.
    """
    created = None
    path = Path(output_dir).absolute()
    while not path.exists():
        created, path = path, path.parent
    try:
        yield
    except BaseException:
        if created is not None and created.exists():
            try:
                shutil.rmtree(created)
            except OSError as error:
                print(f"onespec build: could not remove {created}: {error.strerror or error}", file=sys.stderr)
        raise


def assemble(
    *,
    output_dir: Path,
    skills: list[Skill],
    dry_run: bool = False,
    version: str | None = None,
    quiet: bool = False,
) -> list[BuiltFile]:
    """Write runtime-neutral skills/<name>/ directories to output_dir/skills/.

    Each built skill directory is replaced whole, so a file the source
    dropped disappears. A dry run prints and changes nothing. When `version`
    is given each built skill carries its own VERSION.

    This applies no per-runtime transformation, so the result is a shared
    payload a packaged distribution (e.g. a plugin marketplace) can point
    multiple runtime manifests at.
    """
    skills_dir = Path(output_dir) / "skills"
    files = _plan_skill_files(skills_dir, skills, version=version)
    if dry_run:
        for f in files:
            print(f"[dry-run] would write: {f.path}")
        for skill in skills:
            target = skills_dir / skill.name
            print(f"[dry-run] would replace: {target}")
        return files
    for skill in skills:
        target = skills_dir / skill.name
        if target.exists():
            shutil.rmtree(target)
    _write_files(files, dry_run=False, quiet=quiet)
    return files


def _plan_skill_files(
    skills_dir: Path, skills: list[Skill], *, version: str | None = None
) -> list[BuiltFile]:
    """Validate every skill and list the files a build would write.

    Pure: no removal, no writes, so a failed build leaves the output as it
    was. Every check runs here, before anything is removed or written.
    """
    files: list[BuiltFile] = []
    for skill in skills:
        if "_shared/" in skill.content:
            raise ValueError(f"{skill.name}/SKILL.md still mentions _shared/")
        extra = skill.files or {}
        for rel, text in sorted(extra.items()):
            if "<!-- include:" in text or "_shared/" in text:
                raise ValueError(f"{skill.name}/{rel} holds an include directive or a _shared/ path")
        files.append(BuiltFile(path=skills_dir / skill.name / "SKILL.md", content=skill.content))
        for rel, text in sorted(extra.items()):
            files.append(BuiltFile(path=skills_dir / skill.name / rel, content=text))
        if version is not None:
            files.append(BuiltFile(path=skills_dir / skill.name / "VERSION", content=version))
    return files


def _frontmatter_value(frontmatter: str, field: str) -> str:
    values = re.findall(rf"(?m)^{field}:[ \t]*(.*)$", frontmatter)
    return values[0].strip().strip("\"'").strip() if len(values) == 1 else ""


def validate_skill_package(skills: list[Skill]) -> None:
    """Validate the README and each skill's published Markdown before writing."""
    readme = _skills_source_dir().parent / "impl" / "README.md"
    readme_text = readme.read_text(encoding="utf-8")
    markdown = MarkdownIt("commonmark")
    for skill in skills:
        skill_md = f"{skill.name}/SKILL.md"
        frontmatter = _FRONTMATTER.match(skill.content)
        if frontmatter is None:
            raise ValueError(f"{skill_md} needs name and description frontmatter")
        for field in ("name", "description"):
            value = _frontmatter_value(frontmatter[1], field)
            if not value or value.startswith("#"):
                raise ValueError(f"{skill_md} needs a {field} in frontmatter")
            if field == "name" and value != skill.name:
                raise ValueError(f"{skill_md} declares name {value!r}, expected {skill.name!r}")
        if f"`{skill.name}`" not in readme_text:
            raise ValueError(f"{readme} does not list skill `{skill.name}`")
        documents = {**(skill.files or {}), "SKILL.md": skill.content[frontmatter.end():]}
        targets = documents.keys() | {"VERSION"}
        for relative, content in documents.items():
            if Path(relative).suffix.lower() != ".md":
                continue
            for token in markdown.parse(content):
                for child in token.children or ():
                    if child.type == "link_open":
                        _validate_link(skill.name, relative, child.attrGet("href"), targets)
                    elif child.type == "image":
                        _validate_link(skill.name, relative, child.attrGet("src"), targets)


def _validate_link(skill: str, relative: str, target: object, targets: set[str]) -> None:
    if not isinstance(target, str):
        return
    link = urlsplit(target)
    if link.scheme or link.netloc or not link.path:
        return
    resolved = posixpath.normpath(posixpath.join(posixpath.dirname(relative), unquote(link.path)))
    if resolved == ".." or resolved.startswith(("../", "/")):
        raise ValueError(f"{skill}/{relative} links outside its skill: {target}")
    if resolved not in targets:
        raise ValueError(f"{skill}/{relative} links to a missing file: {target}")


def _published_files(root: Path) -> dict[str, bytes]:
    """Read the generated payload, excluding the license, diagrams and Finder metadata."""
    if not root.exists():
        return {}
    if not root.is_dir():
        raise ValueError(f"Output directory is not a directory: {root}")

    def report_error(error: OSError) -> None:
        raise error

    files: dict[str, bytes] = {}
    for directory, subdirs, names in root.walk(on_error=report_error):
        for name in names:
            path = directory / name
            relative = path.relative_to(root).as_posix()
            if relative.startswith("docs/") and relative not in _INSTALL_DOCS:
                continue
            if name != ".DS_Store" and relative != "LICENSE" and path.is_file():
                files[relative] = path.read_bytes()
    return files


def plan_release_files(output_dir: Path, version: str, package_versions: list[BuiltFile],
                       skills: list[Skill]) -> list[BuiltFile]:
    """Stage the installable Python package and the documentation for its tag."""
    product = _skills_source_dir().parent
    tool = product / "tools/onespec"
    source_dir = tool / "src"
    if not source_dir.is_dir():
        raise FileNotFoundError(f"missing tool source directory: {source_dir}")
    manifest = next(file.content for file in package_versions if file.path == tool / "pyproject.toml")
    files = [
        BuiltFile(output_dir / "tool/pyproject.toml", manifest),
        BuiltFile(output_dir / ".github/workflows/release.yml", (tool / "release.yml").read_text(encoding="utf-8")),
    ]
    for source in [tool / "README.md", tool / "LICENSE", *sorted(source_dir.rglob("*"))]:
        if "__pycache__" in source.parts or source.suffix in {".pyc", ".pyo"} or source.name == ".DS_Store":
            continue
        if source.is_dir():
            continue
        relative = source.relative_to(tool)
        files.append(BuiltFile(output_dir / "tool" / relative, source.read_text(encoding="utf-8", newline="")))
    files.extend(_plan_skill_files(output_dir / "tool/src/onespec/skills", skills, version=version))
    for relative in sorted(_INSTALL_DOCS):
        source = product / "impl" / relative
        text = source.read_text(encoding="utf-8")
        for pattern in (_PYPI_INSTALL_VERSION, _GIT_INSTALL_TAG):
            text, count = pattern.subn(rf"\g<1>{version.strip()}\g<2>", text)
            if count != 1:
                raise ValueError(f"{source} needs one PyPI install command and one Git install URL")
        files.append(BuiltFile(output_dir / relative, text))
    return files


def write_release_files(output_dir: Path, files: list[BuiltFile], *, dry_run: bool, quiet: bool = False) -> None:
    tool = output_dir / "tool"
    if not dry_run and tool.exists():
        shutil.rmtree(tool)
    _write_files(files, dry_run=dry_run, quiet=quiet)


def check_build(output_dir: Path, *, skills: list[Skill], version: str, package_versions: list[BuiltFile]) -> list[str]:
    """Build a fresh payload and report every difference from the selected tree."""
    with TemporaryDirectory(prefix="onespec-build-") as temp:
        fresh = Path(temp)
        assemble_claude_plugin(output_dir=fresh, skills=skills, version=version, quiet=True)
        write_release_files(fresh, plan_release_files(fresh, version, package_versions, skills), dry_run=False, quiet=True)
        expected = _published_files(fresh)
    actual = _published_files(output_dir)
    return [
        *(f"missing: {path}" for path in sorted(expected.keys() - actual.keys())),
        *(f"extra: {path}" for path in sorted(actual.keys() - expected.keys())),
        *(f"stale: {path}" for path in sorted(expected.keys() & actual.keys()) if actual[path] != expected[path]),
    ]


def read_source_version() -> str:
    """Read the version declared in the workspace's pyproject.toml."""
    path = _skills_source_dir().parent / "pyproject.toml"
    try:
        return _checked_version(tomllib.loads(path.read_text(encoding="utf-8"))["project"]["version"])
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise ValueError(f"Cannot read project version in {path}: {error}") from error


def _checked_version(declared: object) -> str:
    if not isinstance(declared, str) or not _VERSION.fullmatch(declared + "\n"):
        raise ValueError("invalid version, expected x.y.z")
    return declared + "\n"


def bump_patch_version(declared: str) -> str:
    """Bump the last component: 0.3.0 becomes 0.3.1. Minor and major bumps
    are edits to the workspace's pyproject.toml."""
    major, minor, patch = (int(n) for n in declared.strip().split("."))
    return f"{major}.{minor}.{patch + 1}\n"


def built_skills_have_version(output_dir: Path, skills: list[Skill], version: str) -> bool:
    """Recognize the output of a previous build that reached manifest replacement."""
    try:
        return bool(skills) and all(
            (output_dir / "skills" / skill.name / "VERSION").read_text(encoding="utf-8") == version
            for skill in skills
        )
    except FileNotFoundError:
        return False


def built_skills_differ(output_dir: Path, skills: list[Skill]) -> bool:
    """Whether the new skills differ from the tree already built into
    output_dir, ignoring VERSION itself. No built tree counts as no
    difference: a first build keeps the version."""
    previous = {
        p.relative_to(output_dir / "skills").as_posix(): p.read_bytes()
        for p in sorted((Path(output_dir) / "skills").rglob("*"))
        if p.is_file() and p.name != "VERSION"
    }
    if not previous:
        return False
    planned = _plan_skill_files(Path(output_dir) / "skills", skills)
    current = {
        f.path.relative_to(output_dir / "skills").as_posix(): f.content.encode("utf-8")
        for f in planned
    }
    return current != previous


def check_sources(root: Path | None = None) -> None:
    """Fail when ruff reports findings in the onespec tool's sources, or cannot run."""
    root = Path(__file__).resolve().parents[2] if root is None else root
    try:
        result = subprocess.run([sys.executable, "-m", "ruff", "check", "--no-cache", "--quiet", "."], cwd=root,
                                capture_output=True, text=True, check=False)
    except OSError as error:
        raise ValueError(f"Cannot run ruff check in {root}: {error}") from error
    if result.returncode:
        raise ValueError(f"ruff check failed in {root}:\n{(result.stdout + result.stderr).strip()}")


def guide_diagram_source() -> Path:
    """Colorless user-guide diagram, docs/diagrams/levels.dot in the product root."""
    return Path(__file__).resolve().parents[4] / "docs" / "diagrams" / "levels.dot"


def graphviz_install_command() -> str:
    """Command that installs Graphviz so `dot` is on PATH."""
    if sys.platform == "darwin":
        return "brew install graphviz"
    if sys.platform == "win32":
        return "scoop install graphviz"
    return "apt install graphviz"


def render_guide_diagrams() -> dict[str, bytes]:
    """Render the user-guide diagram in the light and dark themes.

    Fails naming the source when it is missing, and fails with the Graphviz
    install command when `dot` is not on PATH. Nothing is written here.
    """
    source = guide_diagram_source()
    if not source.is_file():
        raise FileNotFoundError(f"missing diagram: docs/diagrams/levels.dot ({source})")
    if shutil.which("dot") is None:
        raise ValueError(f"dot is not installed. Install Graphviz with `{graphviz_install_command()}`")
    return {theme.filename: _render_dot(source, theme) for theme in _GUIDE_DIAGRAMS}


def _render_dot(source: Path, theme: _DiagramTheme) -> bytes:
    command = ["dot", "-Tsvg"]
    command += [f"-G{key}={value}" for key, value in theme.graph]
    command += [f"-N{key}={value}" for key, value in theme.node]
    command += [f"-E{key}={value}" for key, value in theme.edge]
    command.append(str(source))
    result = subprocess.run(command, check=False, capture_output=True)
    if result.returncode != 0:
        detail = result.stderr.decode(errors="replace").strip() or f"exit {result.returncode}"
        raise ValueError(f"dot failed rendering {theme.filename}: {detail}")
    return result.stdout


def write_guide_diagrams(output_dir: Path, diagrams: dict[str, bytes], *, dry_run: bool) -> None:
    """Write rendered diagrams under output_dir/docs/. A dry run prints and writes nothing."""
    for name, content in diagrams.items():
        path = Path(output_dir) / "docs" / name
        if dry_run:
            print(f"[dry-run] would write: {path}")
            continue
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        print(f"wrote: {path}")


def assemble_claude_plugin(
    *,
    output_dir: Path,
    skills: list[Skill],
    dry_run: bool = False,
    version: str | None = None,
    quiet: bool = False,
) -> None:
    """Assemble a self-contained Claude Code plugin: the skills tree plus its
    local marketplace manifest, ready for `/plugin marketplace add <output_dir>`.
    """
    # Deferred: formats.claude imports this module, so top-level would cycle.
    from onespec.formats import claude  # noqa: PLC0415

    assemble(output_dir=output_dir, skills=skills, dry_run=dry_run, version=version, quiet=quiet)
    manifest_files = claude.marketplace_files(output_dir)
    _write_files(manifest_files, dry_run=dry_run, quiet=quiet)

    if not dry_run and not quiet:
        manifest = json.loads(manifest_files[0].content)
        marketplace_name = manifest["name"]
        plugin_name = manifest["plugins"][0]["name"]
        print()
        print("Install with:")
        print(f"  claude plugin marketplace add {Path(output_dir).resolve()}")
        print(f"  claude plugin install {plugin_name}@{marketplace_name}")


def plan_package_versions(version: str, *, bump_source: bool = False) -> list[BuiltFile]:
    """Validate package manifests and plan their shared version before any writes."""
    root = _skills_source_dir().parent
    manifests = ["tools/onespec/pyproject.toml", "tools/usersim/package.json"]
    if bump_source:
        manifests.insert(0, "pyproject.toml")
    files: list[BuiltFile] = []
    for relative in manifests:
        path = root / relative
        try:
            text = path.read_text(encoding="utf-8")
            if path.suffix == ".toml":
                declared = tomllib.loads(text)["project"]["version"]
                # Restrict replacement to [project]; preserve comments and formatting elsewhere.
                section = re.search(r"(?ms)^\[project\]\s*\n(.*?)(?=^\[|\Z)", text)
                if section is None:
                    raise ValueError("missing [project] section")
                body, count = re.subn(r'(?m)^(version\s*=\s*)[\"\'][^\"\']*[\"\']',
                                      lambda m: m[1] + '"' + version.strip() + '"', section[1])
                if count != 1:
                    raise ValueError("missing or ambiguous project version line")
                updated = text[:section.start(1)] + body + text[section.end(1):]
            else:
                manifest = json.loads(text)
                declared = manifest["version"]
                manifest["version"] = version.strip()
                updated = json.dumps(manifest, indent=2) + "\n"
            _checked_version(declared)
        except (OSError, ValueError, KeyError, TypeError) as error:
            raise ValueError(f"Cannot read package version in {path}: {error}") from error
        files.append(BuiltFile(path, updated))
    return files
