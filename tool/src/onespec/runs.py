"""List OneSpec skill runs read from agent session logs.

Maintainer tooling: it reads the logs Claude Code, Codex, opencode and Grok Build
already keep on this machine, which already hold the model. Nothing is
added to the skills and nothing is logged for users.
"""

from __future__ import annotations

import html
import json
import os
import re
import sqlite3
import subprocess
import tempfile
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from onespec.agents import get_sessions
from onespec.archive import with_agent_key
from onespec.projects import origin_remote

RETIRED_SKILL_NAMES = (
    "build-cycle",
    "build-execute",
    "onespec-onboard",
    "onespec-review",
    "oneturn",
)

_SKILL_LOAD_PREFIX = "Base directory for this skill:"
_GROK_SKILL = re.compile(r'<skill name="([^"]+)" args=".*?">\n(.*?)</skill>', re.DOTALL)
_GROK_REFERENCE = re.compile(r'<skill name="([^"]+)" path="([^"]+)"\s*/>')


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


_CODEX_NAME = re.compile(r"<name>(.*?)</name>")
_SKILL_CONTENT = re.compile(r"<skill_content\b[^>]*>(.*)</skill_content>", re.DOTALL)
_MUSE_SKILL = re.compile(r'<skill-body\s+id="([^"]+)"[^>]*>\n?(.*?)</skill-body>', re.DOTALL)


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


def _claude_runs(
    claude_dir: Path, index: VersionIndex, known: set[str], warnings: list[str]
) -> list[Run]:
    if not claude_dir.is_dir():
        warnings.append(f"onespec tele runs: no such log directory: {claude_dir}")
        return []
    runs: list[Run] = []
    for path in sorted(get_sessions('claude').primary_paths(claude_dir)):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            warnings.append(f"onespec tele runs: cannot read {path}: {e}")
            continue
        lines: list[dict] = []
        for number, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                lines.append(json.loads(line))
            except json.JSONDecodeError:
                warnings.append(f"onespec tele runs: unreadable line {number} in {path.name}")
        models = [
            line["message"]["model"]
            for line in lines
            if line.get("type") == "assistant" and isinstance(line.get("message"), dict)
            and line["message"].get("model")
        ]
        model = models[0] if models else "unknown"
        for line in lines:
            if line.get("type") != "user" or line.get("isMeta") is not True:
                continue
            content = _first_text(line.get("message", {}).get("content", []))
            if not content.startswith(_SKILL_LOAD_PREFIX):
                continue
            skill = content.split("\n", 1)[0].split(_SKILL_LOAD_PREFIX, 1)[1].strip().rsplit("/", 1)[-1]
            if skill not in known:
                continue
            rest = content.split("\n", 1)[1] if "\n" in content else ""
            head = rest.split("\nARGUMENTS:", 1)[0]
            if head.endswith("\n\n"):
                head = head[:-1]
            body = head.lstrip("\n")
            timestamp, date = _date_of(line.get("timestamp", "1970-01-01T00:00:00Z"))
            agent = f"Claude Code {line.get('version', 'unknown')}"
            runs.append(Run(timestamp, date, agent, model, skill, index.version_for(skill, body),
                            str(line.get("cwd", "unknown"))))
    return runs


def _first_text(content: object) -> str:
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict) and isinstance(part.get("text"), str):
                return part["text"]
    return ""


def _codex_runs(
    codex_dir: Path, index: VersionIndex, known: set[str], warnings: list[str]
) -> list[Run]:
    if not codex_dir.is_dir():
        warnings.append(f"onespec tele runs: no such log directory: {codex_dir}")
        return []
    runs: list[Run] = []
    for path in sorted(get_sessions('codex').primary_paths(codex_dir)):
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            warnings.append(f"onespec tele runs: cannot read {path}: {e}")
            continue
        meta: dict = {}
        context: dict = {}
        parsed: list[tuple[int, dict]] = []
        for number, line in enumerate(text.splitlines(), start=1):
            if not line.strip():
                continue
            try:
                parsed.append((number, json.loads(line)))
            except json.JSONDecodeError:
                warnings.append(f"onespec tele runs: unreadable line {number} in {path.name}")
        for _, line in parsed:
            kind = line.get("type")
            payload = line.get("payload", {})
            if kind == "session_meta" and isinstance(payload, dict):
                meta = payload
            elif kind == "turn_context" and isinstance(payload, dict):
                context = payload
            elif kind == "response_item" and isinstance(payload, dict) and payload.get("type") == "message":
                if payload.get("role") != "user":
                    continue
                message = _input_text(payload.get("content", []))
                if not message.startswith("<skill>"):
                    continue
                name = _CODEX_NAME.search(message)
                if not name:
                    continue
                skill = name.group(1)
                if skill not in known:
                    continue
                body = _strip_frontmatter(_codex_body(message))
                timestamp, date = _date_of(line.get("timestamp", "1970-01-01T00:00:00Z"))
                agent = f"Codex {meta.get('cli_version', 'unknown')}"
                model = str(context.get("model", "unknown"))
                project = str(context.get("cwd", meta.get("cwd", "unknown")))
                runs.append(Run(timestamp, date, agent, model, skill, index.version_for(skill, body), project))
    return runs


def _input_text(content: object) -> str:
    if isinstance(content, list):
        for part in content:
            if isinstance(part, dict):
                for key in ("input_text", "text"):
                    if isinstance(part.get(key), str):
                        return part[key]
    return ""


def _codex_body(message: str) -> str:
    tail = message.split("</name>", 1)[1]
    lines = tail.split("\n")
    if lines and lines[0] == "":
        lines = lines[1:]
    if lines and lines[0].startswith("<path>"):
        lines = lines[1:]
    if lines and lines[-1] == "</skill>":
        lines = lines[:-1]
    return "\n".join(lines)


def _opencode_runs(
    db_path: Path, index: VersionIndex, known: set[str], warnings: list[str]
) -> list[Run]:
    if not db_path.exists():
        warnings.append(f"onespec tele runs: no such log database: {db_path}")
        return []
    try:
        db = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    except sqlite3.Error as e:
        warnings.append(f"onespec tele runs: cannot read {db_path}: {e}")
        return []
    runs: list[Run] = []
    try:
        try:
            sessions = {
                row[0]: row[1:]
                for row in db.execute("select id, directory, version, model, time_created from session")
            }
            parts = db.execute("select session_id, time_created, data from part").fetchall()
        except sqlite3.Error as e:
            warnings.append(f"onespec tele runs: cannot read {db_path}: {e}")
            return []
        for session_id, created, data in parts:
            try:
                part = json.loads(data)
            except (json.JSONDecodeError, TypeError):
                warnings.append(f"onespec tele runs: unreadable part in {db_path.name}")
                continue
            if not isinstance(part, dict) or part.get("type") != "tool" or part.get("tool") != "skill":
                continue
            state = part.get("state", {})
            skill = state.get("input", {}).get("name", "") if isinstance(state, dict) else ""
            if skill not in known:
                continue
            body = _opencode_body(state.get("output", "") if isinstance(state, dict) else "")
            directory, cli_version, model_json, _ = sessions.get(session_id, (None, None, None, None))
            try:
                model = str(json.loads(model_json).get("id", "unknown")) if model_json else "unknown"
            except (json.JSONDecodeError, AttributeError):
                model = "unknown"
            moment = datetime.fromtimestamp((created or 0) / 1000, tz=UTC)
            timestamp, date = moment.timestamp(), moment.strftime("%Y-%m-%d")
            runs.append(Run(timestamp, date, f"opencode {cli_version or 'unknown'}", model,
                            skill, index.version_for(skill, body), str(directory or "unknown")))
    finally:
        db.close()
    return runs


def _opencode_body(output: object) -> str:
    if not isinstance(output, str):
        return ""
    match = _SKILL_CONTENT.search(output)
    inner = match.group(1) if match else output
    lines = inner.split("\n")
    while lines and lines[0] == "":
        lines = lines[1:]
    if lines and lines[0].startswith("# Skill:"):
        lines = lines[1:]
        if lines and lines[0] == "":
            lines = lines[1:]
    # opencode appends the skill's base directory and a sampled file list after a blank line.
    return "\n".join(lines).partition("\n\nBase directory for this skill:")[0]


def _grok_records(path: Path, warnings: list[str]) -> list[dict]:
    """Read session records, reporting unreadable data and preserving readable lines."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as e:
        warnings.append(f"onespec tele runs: cannot read {path}: {e}")
        return []
    except UnicodeError:
        warnings.append(f"onespec tele runs: unreadable text in {path}; expected UTF-8")
        return []
    records: list[dict] = []
    for number, line in enumerate(text.splitlines(), start=1):
        if not line.strip():
            continue
        try:
            record = json.loads(line)
        except json.JSONDecodeError:
            record = None
        if isinstance(record, dict):
            records.append(record)
        else:
            warnings.append(f"onespec tele runs: unreadable line {number} in {path}")
    return records


def _grok_runs(
    grok_dir: Path, index: VersionIndex, known: set[str], warnings: list[str]
) -> list[Run]:
    if not grok_dir.is_dir():
        warnings.append(f"onespec tele runs: no such log directory: {grok_dir}")
        return []
    runs: list[Run] = []
    for history in sorted(get_sessions('grok').primary_paths(grok_dir)):
        messages = _grok_records(history, warnings)
        loads = [
            (position, message, match)
            for position, message in enumerate(messages)
            if message.get("type") == "user"
            for match in _GROK_SKILL.finditer(_first_text(message.get("content", [])))
            if match.group(1) in known
        ]
        if not loads:
            continue
        summary_path = history.parent / "summary.json"
        try:
            summary = json.loads(summary_path.read_text(encoding="utf-8"))
        except OSError as e:
            warnings.append(f"onespec tele runs: cannot read {summary_path}: {e}")
            continue
        except (UnicodeError, json.JSONDecodeError):
            warnings.append(f"onespec tele runs: unreadable JSON in {summary_path}")
            continue
        if not isinstance(summary, dict) or not isinstance(summary.get("info"), dict) or not summary["info"].get("cwd"):
            warnings.append(f"onespec tele runs: no project directory in {summary_path}")
            continue
        events_path = history.parent / "events.jsonl"
        turns = {
            event.get("turn_number"): event.get("ts")
            for event in _grok_records(events_path, warnings)
            if event.get("type") == "turn_started" and isinstance(event.get("turn_number"), int)
        }
        for position, message, match in loads:
            skill, body = match.groups()
            stamp = turns.get(message.get("prompt_index"))
            try:
                if not isinstance(stamp, str):
                    raise ValueError("missing turn timestamp")
                timestamp, date = _date_of(stamp)
            except ValueError:
                warnings.append(f"onespec tele runs: no readable turn date for {skill} in {events_path}")
                continue
            model = "unknown"
            for reply in messages[position + 1:]:
                if reply.get("type") == "user":
                    break
                if reply.get("type") == "assistant":
                    model = str(reply.get("model_id") or "unknown")
                    break
            if model == "unknown":
                warnings.append(f"onespec tele runs: no assistant model for {skill} in {history}")
            text = _first_text(message.get("content", []))
            for name, source in _GROK_REFERENCE.findall(text):
                if name == skill:
                    install = Path(source).parent.as_posix()
                    body = body.replace(f"]({install}/", "](")
                    break
            body = body.partition("\n**ARGUMENTS:**")[0]
            runs.append(Run(timestamp, date, "Grok Build", model, skill,
                            index.version_for(skill, _strip_frontmatter(body)), str(summary["info"]["cwd"])))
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


def _muse_records(record: dict, path: Path, warnings: list[str]) -> list[dict]:
    """Unwrap Muse's retained transaction frames in their original order."""
    if 'children' not in record:
        return [record]
    result: list[dict] = []
    for child in record['children']:
        try:
            nested = json.loads(child['record_json'])
            if not isinstance(nested, dict):
                raise ValueError('expected a record')
            result.extend(_muse_records(nested, path, warnings))
        except (ValueError, KeyError, TypeError):
            warnings.append(f'onespec tele runs: unreadable Muse transaction in {path}')
    return result


def _muse_runs(muse_dir: Path, index: VersionIndex, known: set[str], warnings: list[str]) -> list[Run]:
    if not muse_dir.is_dir():
        warnings.append(f'onespec tele runs: no such log directory: {muse_dir}')
        return []
    runs: list[Run] = []
    for path in sorted(get_sessions('muse').primary_paths(muse_dir)):
        project = 'unknown'
        models: dict[str, str] = {}
        loads: list[tuple[dict, str, str, str]] = []
        for outer in _grok_records(path, warnings):
            for record in _muse_records(outer, path, warnings):
                payload = record.get('payload', {})
                kind = payload.get('kind')
                if kind == 'route_facts':
                    project = str(payload.get('record', {}).get('cwd') or 'unknown')
                elif kind == 'run_model':
                    model = payload.get('record', {})
                    models[str(model.get('command_id'))] = str(model.get('model_id') or 'unknown')
                elif kind == 'run':
                    event = payload.get('event', {})
                    if event.get('kind') != 'model_user_messages':
                        continue
                    for message in event.get('messages', []):
                        if not isinstance(message, str):
                            continue
                        for skill, body in _MUSE_SKILL.findall(message):
                            if skill in known:
                                loads.append((record, str(payload.get('run_id')), skill, html.unescape(body)))
        for record, run_id, skill, body in loads:
            try:
                moment = datetime.fromtimestamp(record['recorded_at'] / 1_000_000, tz=UTC)
            except (KeyError, TypeError, ValueError, OverflowError):
                warnings.append(f'onespec tele runs: no readable skill date in {path}')
                continue
            if project == 'unknown':
                warnings.append(f'onespec tele runs: no project directory in {path}; using unknown')
            model = models.get(run_id, 'unknown')
            if model == 'unknown':
                warnings.append(f'onespec tele runs: no model for {skill} in {path}; using unknown')
            runs.append(Run(moment.timestamp(), moment.strftime('%Y-%m-%d'), 'Muse Code', model,
                            skill, index.version_for(skill, _strip_frontmatter(body)), project))
    return runs
