"""Describe each coding agent's command and session logs."""

import json
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

LAUNCH_RECORDS = 'launches.jsonl'


@dataclass(frozen=True)
class LaunchIdentity:
    agent: str
    model: str
    effort: str

    def log_line(self, launch_id: str) -> str:
        return json.dumps({'terminal': launch_id, 'agent': self.agent, 'model': self.model,
                           'effort': self.effort, 'started_at': datetime.now(UTC).isoformat()})


@dataclass(frozen=True)
class Command:
    program: str
    model_flag: str
    effort_flag: str | None = None
    effort_prefix: str = ''
    identify: Callable[[Sequence[str], Path | None], LaunchIdentity] | None = None
    unattended_args: tuple[str, ...] = ()
    permission_flags: tuple[str, ...] = ()

    def build(self, model: str | None, effort: str | None) -> tuple[str, ...]:
        if effort is not None and self.effort_flag is None:
            if model is None:
                raise ValueError('effort requires a model for this agent')
            model = f'{model}[effort={effort}]'
        words = [self.program]
        if model is not None:
            words.extend((self.model_flag, model))
        if effort is not None and self.effort_flag is not None:
            words.extend((self.effort_flag, self.effort_prefix + effort))
        return tuple(words)


@dataclass(frozen=True)
class Sessions:
    directory: str
    pattern: str
    assistant_text: Callable[[dict], str | None] | None = None
    archived_directory: str | None = None
    compressed_pattern: str | None = None
    activity_pattern: str | None = None

    def read_assistant(self, record: dict) -> str | None:
        if self.assistant_text is None:
            return None
        return self.assistant_text(record)

    def sources(self, home: Path) -> Iterator[tuple[Path, str]]:
        directories = (self.directory, self.archived_directory)
        patterns = (self.pattern, self.compressed_pattern)
        for directory in directories:
            if directory is not None:
                for pattern in patterns:
                    if pattern is not None:
                        yield home / directory, pattern

    def primary_paths(self, root: Path) -> Iterator[Path]:
        return root.rglob(self.pattern)

    def activity_paths(self, home: Path) -> Iterator[Path]:
        return (home / self.directory).rglob(self.activity_pattern or self.pattern)


@dataclass(frozen=True)
class Agent:
    name: str
    command: Command | None = None
    sessions: Sessions | None = None


def text_content(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(value for part in content if isinstance(part, dict)
                         for value in [part.get('text', part.get('input_text', ''))] if isinstance(value, str))
    return ''


def _claude_text(record: dict) -> str | None:
    if record.get('type') == 'assistant':
        return text_content(record.get('message', {}).get('content'))
    return None


def _codex_text(record: dict) -> str | None:
    payload = record.get('payload', {})
    if (record.get('type') == 'response_item' and payload.get('type') == 'message'
            and payload.get('role') == 'assistant' and payload.get('channel') != 'analysis'):
        return text_content(payload.get('content'))
    return None


def _muse_text(record: dict) -> str | None:
    payload = record.get('payload', {})
    event = payload.get('event', {})
    if payload.get('kind') == 'run' and event.get('kind') == 'assistant_message_committed':
        return event.get('text')
    return None


def _grok_text(record: dict) -> str | None:
    if record.get('type') == 'assistant':
        return text_content(record.get('content'))
    return None


def _flag_value(words: Sequence[str], *flags: str) -> str | None:
    for index, word in enumerate(words):
        for flag in flags:
            if word == flag and index + 1 < len(words):
                return words[index + 1]
            if word.startswith(flag + '='):
                return word[len(flag) + 1:]
    return None


def _muse_settings_path() -> Path:
    return Path.home() / '.config' / 'muse' / 'settings.json'


def resolve_muse_effort(words: Sequence[str], settings_path: Path | None = None) -> tuple[str, str]:
    """Resolve a Muse Builder's model and effort from its command, then Muse settings."""
    path = _muse_settings_path() if settings_path is None else settings_path
    data: dict = {}
    if path.exists():
        try:
            parsed = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(parsed, dict):
                raise ValueError('expected a JSON object')
            data = parsed
        except (OSError, ValueError, UnicodeError) as error:
            raise ValueError(f'Cannot read Muse settings {path}: {error}') from error
    effort_flag = _flag_value(words, '--reasoning-effort', '--effort')
    model_flag = _flag_value(words, '--model')
    model_value = data.get('model')
    model = model_flag or (model_value if isinstance(model_value, str) and model_value else 'unknown')
    if effort_flag:
        return model, effort_flag
    efforts = data.get('model_reasoning_efforts')
    if isinstance(efforts, dict) and model in efforts and isinstance(efforts[model], str) and efforts[model]:
        return model, efforts[model]
    return model, 'unknown'


def _identify_muse(words: Sequence[str], settings_path: Path | None) -> LaunchIdentity:
    model, effort = resolve_muse_effort(words, settings_path)
    return LaunchIdentity('muse', model, effort)


AGENTS = {agent.name: agent for agent in (
    Agent('claude', Command('claude', '--model', '--effort', unattended_args=('--dangerously-skip-permissions',),
                            permission_flags=('--dangerously-skip-permissions', '--permission-mode')),
          sessions=Sessions('.claude/projects', '*.jsonl', _claude_text)),
    Agent('codex', Command('codex', '-m', '-c', 'model_reasoning_effort=',
                           unattended_args=('--dangerously-bypass-approvals-and-sandbox',),
                           permission_flags=('-a', '--ask-for-approval', '-s', '--sandbox',
                                             '--dangerously-bypass-approvals-and-sandbox')),
          sessions=Sessions('.codex/sessions', 'rollout-*.jsonl', _codex_text,
                            archived_directory='.codex/archived_sessions', compressed_pattern='rollout-*.jsonl.zst',
                            activity_pattern='rollout-*.jsonl*')),
    Agent('muse', Command('muse', '--model', '--reasoning-effort', identify=_identify_muse, unattended_args=('--yolo',),
                          permission_flags=('--approval-mode', '--yolo', '--disable-approval', '--disable-sandbox')),
          sessions=Sessions('.local/share/muse/sessions', 'session.jsonl', _muse_text)),
    Agent('grok', Command('grok', '-m', '--reasoning-effort', unattended_args=('--sandbox', 'off', '--always-approve'),
                          permission_flags=('--sandbox', '--always-approve', '--permission-mode')),
          sessions=Sessions('.grok/sessions', 'chat_history.jsonl', _grok_text, activity_pattern='usage.json')),
    Agent('cursor', Command('cursor-agent', '--model')),
    Agent('opencode', sessions=Sessions('.local/share/opencode', 'opencode.db')),
)}


def get_agent(name: str) -> Agent:
    try:
        return AGENTS[name]
    except KeyError:
        raise ValueError(f'Unknown agent {name!r}; known agents: {", ".join(sorted(AGENTS))}.') from None


def get_sessions(name: str) -> Sessions:
    sessions = get_agent(name).sessions
    if sessions is None:
        raise ValueError(f'Agent {name!r} has no session logs.')
    return sessions
