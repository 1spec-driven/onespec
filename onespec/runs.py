"""List OneSpec skill runs read from agent session logs.

Maintainer tooling: it reads the logs Claude Code, Codex, opencode and Grok Build
already keep on this machine, which already hold the model. Nothing is
added to the skills and nothing is logged for users.
"""

from __future__ import annotations

import json
import os
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from onespec.agents import get_sessions
from onespec.archive import with_agent_key
from onespec.projects import origin_remote
from onespec.session_events import (
    grok_project,
    grok_turns,
    opencode_events,
    session_events,
)

RETIRED_SKILL_NAMES = (
    "build-cycle",
    "build-execute",
    "onespec-onboard",
    "onespec-review",
    "oneturn",
)


@dataclass
class Run:
    timestamp: float
    date: str
    agent: str
    model: str
    skill: str
    version: str
    project: str
    remote: str | None = None

    def row(self) -> list[str]:
        return [self.date, self.agent, self.model, self.skill, self.version, self.project]

    def key(self) -> tuple[float | str, ...]:
        return (self.timestamp, *self.row())

    def record(self) -> dict[str, str | None]:
        entry = dict(zip(("date", "agent", "model", "skill", "version", "project"), self.row()))
        entry["timestamp"] = datetime.fromtimestamp(self.timestamp, tz=UTC).isoformat()
        entry["remote"] = self.remote
        return entry


class VersionIndex:
    """Match a loaded skill body against the history of impl/skills/<name>/.

    The version is the VERSION file at the newest matching commit, that
    commit's short sha when version files did not exist yet, or
    `unmatched` when no published text matches.
    """

    def __init__(self, impl_dir: Path) -> None:
        self.impl_dir = impl_dir.resolve()
        self._root: Path | None = None
        self._probed = False

    def version_for(self, skill: str, body: str) -> str:
        if self._root is None and not self._probed:
            self._probed = True
            self._root = _git_root(self.impl_dir)
        if self._root is None:
            return _match_worktree(self.impl_dir, skill, body)
        rel = (self.impl_dir / "skills" / skill / "SKILL.md").relative_to(self._root).as_posix()
        # Every change but deletion: the commit that deleted the file has no text to match.
        # Spelled as inclusions because Apple Git 2.50 returns nothing for the exclusion `d`.
        commits = _git(self._root, "log", "--diff-filter=ACMRT", "--format=%H", "--", rel).splitlines()
        for sha in commits:
            committed = _git_file(self._root, "show", f"{sha}:{rel}")
            if _same_text(_strip_frontmatter(committed), body):
                for path in _version_paths(self.impl_dir, skill):
                    version_rel = path.relative_to(self._root).as_posix()
                    try:
                        return _git_file(self._root, "show", f"{sha}:{version_rel}").strip()
                    except subprocess.CalledProcessError:
                        continue
                return _git(self._root, "rev-parse", "--short=7", sha)
        return "unmatched"


def _date_of(ts: str) -> tuple[float, str]:
    moment = datetime.fromisoformat(ts)
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=UTC)
    moment = moment.astimezone(UTC)
    return moment.timestamp(), moment.strftime("%Y-%m-%d")


def _strip_frontmatter(text: str) -> str:
    if not text.startswith("---\n"):
        return text
    lines = text.split("\n")
    for i in range(1, len(lines)):
        if lines[i] == "---":
            rest = lines[i + 1 :]
            if rest and rest[0] == "":
                rest = rest[1:]
            return "\n".join(rest)
    return text


def _same_text(published: str, loaded: str) -> bool:
    """Agents add or drop blank lines at the end of a skill; nothing else may differ."""
    return published.rstrip() == loaded.rstrip()


def _git_root(path: Path) -> Path | None:
    try:
        top = _git(path, "rev-parse", "--show-toplevel")
    except (subprocess.CalledProcessError, FileNotFoundError):
        return None
    return Path(top)


def _git(cwd: Path, *args: str) -> str:
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout.strip()


def _git_file(cwd: Path, *args: str) -> str:
    """Git file content, byte-exact: no stripping, so bodies compare equal."""
    return subprocess.run(
        ["git", "-C", str(cwd), *args], check=True, capture_output=True, text=True
    ).stdout


def _match_worktree(impl_dir: Path, skill: str, body: str) -> str:
    published = impl_dir / "skills" / skill / "SKILL.md"
    try:
        current = published.read_text(encoding="utf-8")
    except OSError:
        return "unmatched"
    if not _same_text(_strip_frontmatter(current), body):
        return "unmatched"
    for path in _version_paths(impl_dir, skill):
        try:
            return path.read_text(encoding="utf-8").strip()
        except OSError:
            continue
    return "unmatched"


def _version_paths(impl_dir: Path, skill: str) -> list[Path]:
    return [impl_dir / 'skills' / name / 'VERSION' for name in dict.fromkeys((skill, 'onespec'))]


def collect_runs(
    *,
    claude_dir: Path,
    codex_dir: Path,
    opencode_db: Path,
    grok_dir: Path,
    impl_dir: Path,
    known_skills: set[str],
    muse_dir: Path | None = None,
) -> tuple[list[Run], list[str]]:
    """Read skill runs from the agents. Return runs and stderr warnings."""
    warnings: list[str] = []
    index = VersionIndex(impl_dir)
    runs: list[Run] = []
    runs.extend(_claude_runs(claude_dir, index, known_skills, warnings))
    runs.extend(_codex_runs(codex_dir, index, known_skills, warnings))
    runs.extend(_opencode_runs(opencode_db, index, known_skills, warnings))
    runs.extend(_grok_runs(grok_dir, index, known_skills, warnings))
    if muse_dir is not None:
        runs.extend(_muse_runs(muse_dir, index, known_skills, warnings))
    remotes: dict[str, str | None] = {}
    for run in runs:
        if run.project not in remotes:
            remotes[run.project] = origin_remote(Path(run.project))
        run.remote = remotes[run.project]
    runs.sort(key=lambda r: r.timestamp)
    return runs, warnings


def _paths(agent: str, directory: Path, warnings: list[str]) -> list[Path]:
    if not directory.is_dir():
        warnings.append(f"onespec tele runs: no such log directory: {directory}")
        return []
    return sorted(get_sessions(agent).primary_paths(directory))


def _claude_runs(
    directory: Path, index: VersionIndex, known: set[str], warnings: list[str],
) -> list[Run]:
    runs = []
    for path in _paths('claude', directory, warnings):
        events = list(session_events('claude', path, warnings))
        model = next((event.model for event in events if event.kind == 'assistant' and event.model), 'unknown')
        for event in events:
            for load in event.skills:
                if load.name in known and load.body is not None:
                    timestamp, date = _date_of(event.timestamp or '1970-01-01T00:00:00Z')
                    runs.append(Run(timestamp, date, f"Claude Code {event.version or 'unknown'}", model,
                                    load.name, index.version_for(load.name, load.body), event.project or 'unknown'))
    return runs


def _codex_runs(
    directory: Path, index: VersionIndex, known: set[str], warnings: list[str],
) -> list[Run]:
    runs = []
    for path in _paths('codex', directory, warnings):
        version, project, context_project, model = 'unknown', 'unknown', None, 'unknown'
        for event in session_events('codex', path, warnings):
            if event.kind == 'metadata':
                version, project = event.version or 'unknown', event.project or 'unknown'
            elif event.kind == 'context':
                context_project, model = event.project, event.model or 'unknown'
            for load in event.skills:
                if load.name in known and load.body is not None:
                    timestamp, date = _date_of(event.timestamp or '1970-01-01T00:00:00Z')
                    runs.append(Run(timestamp, date, f'Codex {version}', model, load.name,
                                    index.version_for(load.name, _strip_frontmatter(load.body)), context_project or project))
    return runs


def _opencode_runs(db_path: Path, index: VersionIndex, known: set[str], warnings: list[str]) -> list[Run]:
    runs = []
    for event in opencode_events(db_path, warnings):
        for load in event.skills:
            if load.name in known and load.body is not None:
                timestamp, date = _date_of(event.timestamp or '1970-01-01T00:00:00Z')
                runs.append(Run(timestamp, date, f"opencode {event.version or 'unknown'}", event.model or 'unknown',
                                load.name, index.version_for(load.name, load.body), event.project or 'unknown'))
    return runs


def _grok_runs(directory: Path, index: VersionIndex, known: set[str], warnings: list[str]) -> list[Run]:
    runs = []
    for path in _paths('grok', directory, warnings):
        events = list(session_events('grok', path, warnings))
        loads = [(position, event, load) for position, event in enumerate(events)
                 for load in event.skills if load.name in known and load.body is not None]
        if not loads:
            continue
        project = grok_project(path.parent, warnings)
        if project is None:
            continue
        turns, _ = grok_turns(path.parent, warnings)
        for position, event, load in loads:
            stamp = turns.get(event.turn)
            try:
                if not isinstance(stamp, str):
                    raise ValueError('missing turn timestamp')
                timestamp, date = _date_of(stamp)
            except ValueError:
                warnings.append(f'onespec tele runs: no readable turn date for {load.name} in {path.parent / "events.jsonl"}')
                continue
            model = 'unknown'
            for reply in events[position + 1:]:
                if reply.kind == 'user':
                    break
                if reply.kind == 'assistant':
                    model = reply.model or 'unknown'
                    break
            if model == 'unknown':
                warnings.append(f'onespec tele runs: no assistant model for {load.name} in {path}')
            runs.append(Run(timestamp, date, 'Grok Build', model, load.name,
                            index.version_for(load.name, _strip_frontmatter(load.body)), str(project)))
    return runs


def merge_record(path: Path, runs: list[Run]) -> tuple[list[Run], list[str]]:
    """Merge runs into the JSONL record file, adding each run once, and
    return everything the record holds (oldest first) plus stderr warnings.

    A line that cannot be parsed into a run is kept verbatim rather than
    dropped: the record is the only copy once a agent's own logs are cleaned
    up, so a damaged line is a warning, never a silent loss. The file is
    replaced atomically so an interruption mid-write cannot truncate it.
    """
    entries: list[Run] = []
    try:
        original = path.read_bytes()
    except FileNotFoundError:
        original = None
    warnings: list[str] = []
    if original is not None:
        for number, line in enumerate(original.decode("utf-8").splitlines(), start=1):
            if not line.strip():
                continue
            try:
                entry = json.loads(line)
                if not isinstance(entry, dict):
                    raise TypeError('expected a run record')
                entry = with_agent_key(entry)
                stamp, _ = _date_of(entry.get("timestamp", f"{entry.get('date', '1970-01-01')}T00:00:00Z"))
                entries.append(Run(stamp, entry["date"], entry["agent"], entry["model"],
                                   entry["skill"], entry["version"], entry["project"], entry.get("remote")))
            except (json.JSONDecodeError, KeyError, TypeError):
                warnings.append(f"onespec tele runs: unreadable line {number} in {path}; kept as is")
    seen = {r.key() for r in entries}
    additions = []
    for run in runs:
        if run.key() not in seen:
            additions.append(run)
            seen.add(run.key())
    entries.extend(additions)
    entries.sort(key=lambda r: r.timestamp)
    if not additions and original is not None:
        return entries, warnings
    content = original or b''
    if additions:
        if content and not content.endswith(b'\n'):
            content += b'\n'
        content += ''.join(json.dumps(run.record()) + '\n' for run in additions).encode('utf-8')
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.", suffix=".tmp")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(content)
        os.replace(temp_name, path)
    except BaseException:
        Path(temp_name).unlink(missing_ok=True)
        raise
    return entries, warnings


def _muse_runs(directory: Path, index: VersionIndex, known: set[str], warnings: list[str]) -> list[Run]:
    runs = []
    for path in _paths('muse', directory, warnings):
        project = 'unknown'
        models = {}
        loads = []
        for event in session_events('muse', path, warnings):
            if event.kind == 'metadata':
                project = event.project or 'unknown'
            elif event.kind == 'model':
                models[event.run_id] = event.model or 'unknown'
            loads.extend((event, load) for load in event.skills if load.name in known and load.body is not None)
        for event, load in loads:
            if event.timestamp is None:
                warnings.append(f'onespec tele runs: no readable skill date in {path}')
                continue
            if project == 'unknown':
                warnings.append(f'onespec tele runs: no project directory in {path}; using unknown')
            model = models.get(event.run_id, 'unknown')
            if model == 'unknown':
                warnings.append(f'onespec tele runs: no model for {load.name} in {path}; using unknown')
            timestamp, date = _date_of(event.timestamp)
            runs.append(Run(timestamp, date, 'Muse Code', model, load.name,
                            index.version_for(load.name, _strip_frontmatter(load.body)), project))
    return runs
