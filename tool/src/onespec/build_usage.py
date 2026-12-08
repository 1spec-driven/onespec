"""Join agent skill segments and timestamped usage to git build identifiers."""

import json
import math
import re
import subprocess
from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import BinaryIO

from onespec.agents import AGENTS, LAUNCH_RECORDS, get_sessions
from onespec.agents import text_content as _text
from onespec.archive import iter_records, warn
from onespec.build_sections import BUILD_ID, GOAL_TAG
from onespec.projects import origin_remote, recorded_remotes, remote_key
from onespec.runs import _CODEX_NAME, _GROK_SKILL, _MUSE_SKILL, _muse_records
from onespec.telemetry import archive_directory
from onespec.usage import Usage

_BUILD = re.compile(rf'(?m)^OneSpec build: ({BUILD_ID})(?: redo=([1-9][0-9]*))?[ \t]*$')
_TERMINAL = re.compile(r'terminal:\s*([A-Za-z0-9._-]+)')
_COMMIT = re.compile(rf'^({BUILD_ID})\.\d+(?: ' + GOAL_TAG + ')?:')
_MAX_LOG_BYTES = 64 * 1024 * 1024
_MAX_LOG_RECORDS = 100_000
_MAX_SEGMENTS = 100_000
_MAX_AGENT_FILES = 10_000


@dataclass
class Segment:
    session: str
    agent: str
    project: str
    start: float
    end: float
    skill: str
    build: str | None = None
    model: str = 'unknown'
    effort: str = 'unknown'
    attribution: str = 'observed'
    contexts: tuple[tuple[float, str, str], ...] = ()
    repository_commit: str | None = None
    execution_started_at: float | None = None
    redo: int = 0
    terminal: str | None = None


@dataclass
class BuildUsage:
    project: str
    build: str
    executors: list[dict[str, str]] = field(default_factory=list)
    usage: list[Usage] = field(default_factory=list)
    attributions: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)
    remote: str | None = None
    execution_started_at: float | None = None
    redo: int = 0

    def record(self) -> dict:
        models: dict[str, dict[str, int | None]] = {}
        for row in self.usage:
            totals = models.setdefault(row.model, dict.fromkeys(
                ('input_tokens', 'output_tokens', 'cache_write_tokens', 'cache_read_tokens'), 0))
            for key in totals:
                value = getattr(row, key)
                totals[key] = None if value is None or totals[key] is None else totals[key] + value
        return {'project': self.project, 'remote': self.remote, 'build': self.build, 'executors': self.executors,
                'redo': self.redo, 'tokens': models, 'warnings': self.warnings, 'execution_started_at': self.execution_started_at}


def stamp(value: str) -> float:
    """Parse an ISO timestamp to epoch seconds."""
    return datetime.fromisoformat(value).timestamp()


def _read_compressed(source: BinaryIO, limit: int) -> bytes:
    import zstandard  # noqa: PLC0415 - telemetry is optional

    try:
        with zstandard.ZstdDecompressor().stream_reader(source) as stream:
            return stream.read(limit)
    except zstandard.ZstdError as error:
        raise ValueError(str(error)) from error


def _records(path: Path, warnings: list[str]) -> list[dict]:
    try:
        with path.open('rb') as source:
            if path.suffix == '.zst':
                data = _read_compressed(source, _MAX_LOG_BYTES + 1)
            else:
                data = source.read(_MAX_LOG_BYTES + 1)
        if len(data) > _MAX_LOG_BYTES:
            raise ValueError(f'Session log exceeds the supported {_MAX_LOG_BYTES // (1024 * 1024)} MiB size: {path}')
        text = data.decode('utf-8')
    except (OSError, UnicodeError, ValueError) as error:
        raise RuntimeError(f'Cannot read agent session {path}: {error}') from error
    records = []
    for line in text.splitlines():
        try:
            record = json.loads(line)
            if not isinstance(record, dict):
                raise ValueError('expected an object')
            if len(records) == _MAX_LOG_RECORDS:
                raise RuntimeError(f'Session log has too many records to process: {path}')
            records.append(record)
        except ValueError:
            warn(warnings, f'Unreadable agent record in {path}; readable records retained.')
    return records


def _segments(path: Path, agent: str, warnings: list[str]) -> list[Segment]:
    sessions = get_sessions(agent)
    records = _records(path, warnings)
    session, project, model, effort = '', 'unknown', 'unknown', 'unknown'
    terminal: str | None = None
    repository_commit = None
    if agent == 'claude':
        session = path.stem
    elif agent == 'muse':
        session = 'muse:' + path.parent.name
    pending: list[Segment] = []
    start_line_segment = False
    last_activity = 0.0
    contexts: list[tuple[float, str, str]] = []
    for outer in records:
        for record in (_muse_records(outer, path, warnings) if agent == 'muse' else [outer]):
            payload = record.get('payload', {})
            kind = record.get('type')
            text = ''
            skill = None
            observed_at = record.get('timestamp')
            role = ''
            if agent == 'codex':
                if kind == 'session_meta':
                    session = 'codex:' + payload['id']
                    project = payload.get('cwd', project)
                    repository_commit = payload.get('git', {}).get('commit_hash')
                if kind == 'turn_context':
                    project, model, effort = payload.get('cwd', project), payload.get('model', model), payload.get('effort', effort)
                if kind == 'response_item' and payload.get('type') == 'message':
                    role = payload.get('role')
                    text = (sessions.read_assistant(record) or '') if role == 'assistant' else _text(payload.get('content'))
                    match = _CODEX_NAME.search(text) if text.startswith('<skill>') and role == 'user' else None
                    if match:
                        skill = match[1]
            elif agent == 'claude':
                project = record.get('cwd', project)
                message = record.get('message', {})
                role = kind
                model = message.get('model', model)
                if kind == 'assistant':
                    effort = record.get('effort') or 'unknown'
                text = (sessions.read_assistant(record) or '') if kind == 'assistant' else _text(message.get('content'))
                if kind == 'user' and record.get('isMeta') and text.startswith('Base directory for this skill:'):
                    skill = text.splitlines()[0].rsplit('/', 1)[-1]
            else:
                observed_at = datetime.fromtimestamp(record.get('recorded_at', 0) / 1_000_000, UTC).isoformat()
                if payload.get('kind') == 'route_facts':
                    project = payload.get('record', {}).get('cwd', project)
                if payload.get('kind') == 'run_model':
                    model = payload.get('record', {}).get('model_id', model)
                if record.get('payload_type') == 'runtime.user_intent.accepted':
                    # A dispatched task arrives as an accepted user intent before any run event.
                    accepted = '\n'.join(part.get('text', '') for message in payload.get('model_messages', [])
                                         if isinstance(message, dict) for part in message.get('content', [])
                                         if isinstance(part, dict) and isinstance(part.get('text'), str))
                    if found := _TERMINAL.search(accepted):
                        terminal = found[1]
                event = payload.get('event', {})
                if event.get('kind') == 'model_user_messages':
                    text = '\n'.join(m for m in event.get('messages', []) if isinstance(m, str))
                    if found := _TERMINAL.search(text):
                        terminal = found[1]
                    match = _MUSE_SKILL.search(text)
                    if match:
                        skill = match[1]
                # Muse assistant text is carried in model message events too.
                if event.get('kind') == 'assistant_message_committed':
                    role = 'assistant'
                    text = sessions.read_assistant(record) or ''
            if not observed_at:
                continue
            try:
                timestamp = stamp(observed_at)
            except (ValueError, TypeError):
                warn(warnings, f'Unreadable agent timestamp in {path}; record retained in source.')
                continue
            last_activity = max(last_activity, timestamp)
            if (agent == 'codex' and kind == 'turn_context') or (agent == 'claude' and kind == 'assistant'):
                contexts.append((timestamp, model, effort))
            if skill:
                if pending:
                    pending[-1].end = timestamp
                pending.append(Segment(session, agent, project, timestamp, float('inf'), skill,
                                       model=model, effort=effort, terminal=terminal))
                start_line_segment = False
            match = _BUILD.search(text) if role == 'assistant' else None
            if match and (not pending or (start_line_segment and (pending[-1].build, pending[-1].redo) != (match[1], int(match[2] or 0)))):
                if pending:
                    pending[-1].end = timestamp
                pending.append(Segment(session, agent, project, timestamp, float('inf'), 'onebuild',
                                       model=model, effort=effort, terminal=terminal))
                start_line_segment = True
            if pending:
                current = pending[-1]
                if current.terminal is None and terminal is not None:
                    current.terminal = terminal
                if current.model == 'unknown':
                    current.model = model
                if current.project == 'unknown':
                    current.project = project
                if match:
                    if current.build != match[1] or current.execution_started_at is None:
                        current.execution_started_at = timestamp
                    current.build = match[1]
                    current.redo = int(match[2] or 0)
    if not pending and contexts:
        pending.append(Segment(session, agent, project, contexts[0][0], float('inf'), '',
                               model=model, effort=effort))
    for segment in pending:
        segment.contexts = tuple(contexts)
        segment.repository_commit = repository_commit
    if pending:
        pending[-1].end = math.nextafter(last_activity, math.inf)
    return pending


def _git_builds(segment: Segment) -> list[tuple[float, str]]:
    if segment.project == 'unknown' or not segment.skill:
        return []
    args = ['git', '-C', segment.project, 'log', '--all', '--format=%ct%x09%s']
    result = subprocess.run(args, capture_output=True, text=True, timeout=30, check=False)
    if result.returncode:
        raise RuntimeError(f'Cannot inspect build commits in {segment.project}: {result.stderr.strip()}')
    found = []
    for line in result.stdout.splitlines():
        stamp, subject = line.split('\t', 1)
        if segment.start <= int(stamp) < segment.end:
            match = _COMMIT.match(subject)
            if match:
                found.append((float(stamp), match[1]))
    return sorted(found)


def agent_log_paths(home: Path) -> Iterator[tuple[str, Path]]:
    count = 0
    for agent in AGENTS.values():
        sessions = agent.sessions
        if sessions is None or sessions.assistant_text is None:
            continue
        for root, pattern in sessions.sources(home):
            paths = []
            for path in root.rglob(pattern):
                count += 1
                if count > _MAX_AGENT_FILES:
                    raise RuntimeError('Agent log archive has too many log files to process in one report.')
                paths.append(path)
            for path in sorted(paths):
                yield agent.name, path


def _muse_launches(home: Path, warnings: list[str]) -> dict[str, dict]:
    path = archive_directory(home) / LAUNCH_RECORDS
    launches: dict[str, dict] = {}
    for record in iter_records(path, warnings):
        terminal = record.get('terminal')
        if isinstance(terminal, str) and terminal:
            launches[terminal] = record
    return launches


def collect_segments(home: Path | None = None, *, project_aliases: Mapping[Path, Path] | None = None) -> tuple[list[Segment], list[str]]:
    home = Path.home() if home is None else home
    warnings: list[str] = []
    result: list[Segment] = []
    for agent, path in agent_log_paths(home):
        result.extend(_grok_segments(path.parent, warnings) if agent == 'grok' else _segments(path, agent, warnings))
        if len(result) > _MAX_SEGMENTS:
            raise RuntimeError('Agent log archive has too many skill segments to process in one report.')
    launches = _muse_launches(home, warnings)
    for segment in result:
        if segment.agent == 'muse' and segment.terminal and segment.terminal in launches:
            effort = launches[segment.terminal].get('effort')
            if isinstance(effort, str) and effort:
                segment.effort = effort
    remotes = recorded_remotes(home, warnings)
    recovery_roots = sorted({project for project in remotes if Path(project).is_dir()} |
                            {s.project for s in result if s.skill and Path(s.project).is_dir()} |
                            {str(target) for target in (project_aliases or {}).values()})
    roots: dict[str, str] = {}
    identified: list[Segment] = []
    for segment in result:
        if segment.skill and segment.project != 'unknown':
            if segment.project not in roots:
                project = Path(segment.project)
                aliases = project_aliases or {}
                for source in sorted(aliases, key=lambda p: len(p.parts), reverse=True):
                    if project.is_relative_to(source):
                        project = aliases[source]
                        if not project.is_dir():
                            raise RuntimeError(f'Project alias for {segment.project} names an unavailable checkout: {project}; correct the alias.')
                        break
                roots[segment.project] = _project_root(str(project), segment.repository_commit, recovery_roots=recovery_roots,
                                                       remotes=remotes.get(segment.project, ()))
                if not Path(roots[segment.project]).is_dir():
                    warn(warnings, f'Cannot recover project {segment.project}: no known checkout matches its recorded origin or commit; recorded path retained.')
            segment.project = roots[segment.project]
            if segment.redo and Path(segment.project).is_dir():
                common = subprocess.run(['git', '-C', segment.project, 'rev-parse', '--path-format=absolute', '--git-common-dir'],
                                        capture_output=True, text=True, timeout=30, check=False)
                if common.returncode:
                    raise RuntimeError(f'Cannot identify the original checkout for redo in {segment.project}: {common.stderr.strip()}')
                original = Path(common.stdout.strip()).parent
                if original.is_dir():
                    segment.project = str(original)
                else:
                    warn(warnings, f'Original checkout for redo is unavailable: {original}; retain {segment.project}.')
        if segment.build is not None:
            identified.append(segment)
            continue
        commits = _git_builds(segment) if Path(segment.project).is_dir() else []
        if not commits:
            identified.append(segment)
            continue
        start = segment.start
        for i, (timestamp, build) in enumerate(commits):
            if i + 1 < len(commits) and commits[i + 1][1] == build:
                continue
            end = math.nextafter(timestamp, math.inf) if i + 1 < len(commits) else segment.end
            identified.append(replace(segment, start=start, end=end, build=build,
                                      attribution='estimated' if len({b for _, b in commits}) > 1 else 'commit'))
            start = end
    return identified, warnings


def group_usage(rows: list[Usage], segments: list[Segment]) -> list[BuildUsage]:
    groups: dict[tuple[str, str, int], BuildUsage] = {}
    remotes: dict[str, str | None] = {}
    by_session: dict[str, list[Segment]] = defaultdict(list)
    for segment in segments:
        by_session[segment.session].append(segment)
    for row in rows:
        candidates = [s for s in by_session[row.session] if s.build and
                      (not row.usage_available or s.start <= stamp(row.timestamp) < s.end)]
        if not candidates and row.parent_session:
            candidates = [s for s in by_session[row.parent_session] if s.build and
                          s.start <= stamp(row.timestamp) < s.end]
        if not candidates:
            continue
        keys = {(s.project, s.build, s.redo) for s in candidates}
        if len(keys) != 1:
            raise RuntimeError(f'Cannot assign unavailable usage in {row.session} to several builds.')
        segment = candidates[-1]
        key = segment.project, segment.build, segment.redo
        if key not in groups:
            if segment.project not in remotes:
                remotes[segment.project] = origin_remote(Path(segment.project))
            groups[key] = BuildUsage(segment.project, segment.build, redo=segment.redo, remote=remotes[segment.project])
        group = groups[key]
        if segment.execution_started_at is not None:
            group.execution_started_at = min(group.execution_started_at, segment.execution_started_at) if group.execution_started_at is not None else segment.execution_started_at
        group.usage.append(row)
        if row.agent == 'grok-session':
            warn(group.warnings, 'Grok usage has session totals only; attribution uses the session timestamp.')
        effort = segment.effort if row.model == segment.model else 'unknown'
        settings = [context for s in by_session[row.session] for context in s.contexts
                    if context[0] <= stamp(row.timestamp) and context[1] == row.model] if row.usage_available else []
        if settings:
            effort = max(settings)[2]
        identity = {'agent': segment.agent, 'model': row.model, 'effort': effort,
                    'attribution': segment.attribution}
        group.attributions.append(identity)
        if identity not in group.executors:
            group.executors.append(identity)
    return sorted(groups.values(), key=lambda g: (g.project, g.build, g.redo))


def _grok_segments(directory: Path, warnings: list[str]) -> list[Segment]:
    sessions = get_sessions('grok')
    messages = _records(directory / sessions.pattern, warnings)
    has_skill = any(_GROK_SKILL.search(_text(message.get('content'))) for message in messages
                    if message.get('type') == 'user')
    if not has_skill and not any(_BUILD.search(sessions.read_assistant(message) or '') for message in messages):
        return []
    summary = json.loads((directory / 'summary.json').read_text())
    project = summary['info']['cwd']
    events = _records(directory / 'events.jsonl', warnings)
    turns = {event['turn_number']: stamp(event['ts']) for event in events
             if event.get('type') == 'turn_started'}
    result: list[Segment] = []
    contexts: dict[tuple[float, str], str] = {}
    turn_start: float | None = None
    for message in messages:
        if message.get('type') == 'user':
            if 'prompt_index' in message:
                turn_start = turns.get(message['prompt_index'])
            if match := _GROK_SKILL.search(_text(message.get('content'))):
                start = turns.get(message.get('prompt_index'))
                if start is None:
                    raise RuntimeError(f'Cannot date Grok skill load in {directory}.')
                if result:
                    result[-1].end = start
                result.append(Segment('grok:' + directory.name, 'grok', project, start, float('inf'), match[1]))
            continue
        text = sessions.read_assistant(message)
        if text is None:
            continue
        timestamp = turns.get(message.get('prompt_index'), turn_start)
        marker = _BUILD.search(text)
        if marker:
            build, redo = marker[1], int(marker[2] or 0)
            if not has_skill and (not result or (result[-1].build, result[-1].redo) != (build, redo)):
                if timestamp is None:
                    raise RuntimeError(f'Cannot date Grok build start in {directory}.')
                if result:
                    result[-1].end = timestamp
                result.append(Segment('grok:' + directory.name, 'grok', project, timestamp, float('inf'), 'onebuild'))
            if result:
                current = result[-1]
                if (current.build, current.redo) != (build, redo) or current.execution_started_at is None:
                    current.execution_started_at = current.start if timestamp is None else timestamp
                current.build, current.redo = build, redo
        if result:
            current = result[-1]
            current.model = message.get('model_id') or 'unknown'
            current.effort = message.get('reasoning_effort') or 'unknown'
            if timestamp is not None:
                # Usage is reported per turn, so keep the last setting recorded for that model in the turn.
                contexts[timestamp, current.model] = current.effort
    if result:
        settings = tuple((timestamp, model, effort) for (timestamp, model), effort in contexts.items())
        for segment in result:
            segment.contexts = settings
        activity = [stamp(event['ts']) for event in events if event.get('ts')]
        usage = directory / 'usage.json'
        if usage.exists():
            activity.append(stamp(json.loads(usage.read_text())['updatedAt']))
        result[-1].end = math.nextafter(max(activity), math.inf)
    return result


def grok_usage(directory: Path) -> list[Usage]:
    """Read Grok's reported turn totals; retain its reported cost provenance."""
    try:
        data = json.loads((directory / 'usage.json').read_text())
        project = json.loads((directory / 'summary.json').read_text())['info']['cwd']
        turns = data.get('turns')
        session_only = not turns
        if not turns:
            turns = [{**data['session'], 'endedAt': data['updatedAt']}]
        result: list[Usage] = []
        for turn in turns:
            for model, counts in turn['modelUsage'].items():
                # Grok uses 10^10 USD ticks per dollar; verified against agentsview's report.
                result.append(Usage('grok-session' if session_only else 'grok', 'grok:' + data['sessionId'], project, turn['endedAt'], model,
                                    counts['inputTokens'], counts['outputTokens'], counts['cacheCreationTokens'],
                                    counts['cachedReadTokens'], counts['costUsdTicks'] / 10_000_000_000,
                                    'reported', 'reported-by-grok'))
        return result
    except (OSError, ValueError, KeyError, TypeError) as error:
        raise RuntimeError(f'Cannot read Grok usage in {directory}: {error}') from error


def _project_root(project: str, repository_commit: str | None = None, *,
                  recovery_roots: Sequence[str] = (), remotes: Sequence[str] = ()) -> str:
    candidate = Path(project)
    if candidate.exists():
        return _canonical_git_root(project)
    while not candidate.exists() and candidate != candidate.parent:
        candidate = candidate.parent
    directories = {str(candidate), *recovery_roots}
    commits: set[str] = set()
    remote_matches: set[str] = set()
    anchors = {remote_key(remote) for remote in remotes}
    for directory in sorted(directories):
        if anchors:
            remote = origin_remote(Path(directory))
            if remote and remote_key(remote) in anchors:
                remote_matches.add(_canonical_git_root(directory))
        if repository_commit:
            verified = subprocess.run(['git', '-C', directory, 'cat-file', '-e', repository_commit + '^{commit}'],
                                      capture_output=True, text=True, timeout=30, check=False)
            if verified.returncode == 0:
                commits.add(_canonical_git_root(directory))
    if len(remote_matches) > 1:
        raise RuntimeError(f'Cannot recover project {project}: several checkouts match its recorded origin; specify a project alias.')
    if remote_matches:
        recovered = next(iter(remote_matches))
        if commits and recovered not in commits:
            raise RuntimeError(f'Cannot recover project {project}: recorded origin and commit disagree; specify a project alias.')
        return recovered
    if len(commits) > 1:
        raise RuntimeError(f'Cannot recover project {project}: several checkouts contain its recorded commit; specify a project alias.')
    if commits:
        return commits.pop()
    return project


def _canonical_git_root(project: str) -> str:
    probe = subprocess.run(['git', '-C', project, 'rev-parse', '--show-toplevel',
                            '--path-format=absolute', '--git-common-dir'],
                           capture_output=True, text=True, timeout=30, check=False)
    if probe.returncode:
        raise RuntimeError(f'Cannot identify project {project}: {probe.stderr.strip()}')
    checkout, common = probe.stdout.splitlines()
    return str(Path(common).parent) if Path(common).name == '.git' else checkout
