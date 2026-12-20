"""Describe each coding agent's command and session logs."""

import json
from collections.abc import Iterator, Sequence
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


class Agent:
    name: str
    program: str | None = None
    model_flag = '--model'
    effort_flag = '--reasoning-effort'
    effort_prefix = ''
    unattended_args: tuple[str, ...] = ()
    permission_flags: tuple[str, ...] = ()
    directory: str | None = None
    pattern: str
    archived_directory: str | None = None
    compressed_pattern: str | None = None
    activity_pattern: str | None = None

    def build_command(self, model: str | None, effort: str | None) -> tuple[str, ...]:
        if self.program is None:
            raise ValueError(f'agent {self.name!r} cannot launch a Builder')
        words = [self.program]
        if model is not None:
            words.extend((self.model_flag, model))
        if effort is not None:
            words.extend((self.effort_flag, self.effort_prefix + effort))
        return tuple(words)

    def identify_launch(self, words: Sequence[str], settings_path: Path | None = None) -> LaunchIdentity | None:
        return None

    def read_assistant(self, record: dict) -> str | None:
        return None

    def assistant_sources(self, home: Path) -> Iterator[tuple[Path, str]]:
        if self.directory is None:
            return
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


def text_content(content: object) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return '\n'.join(value for part in content if isinstance(part, dict)
                         for value in [part.get('text', part.get('input_text', ''))] if isinstance(value, str))
    return ''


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


class Claude(Agent):
    name = 'claude'
    program = 'claude'
    effort_flag = '--effort'
    unattended_args = ('--dangerously-skip-permissions',)
    permission_flags = ('--dangerously-skip-permissions', '--permission-mode')
    directory = '.claude/projects'
    pattern = '*.jsonl'

    def read_assistant(self, record: dict) -> str | None:
        if record.get('type') == 'assistant':
            return text_content(record.get('message', {}).get('content'))
        return None


class Codex(Agent):
    name = 'codex'
    program = 'codex'
    model_flag = '-m'
    effort_flag = '-c'
    effort_prefix = 'model_reasoning_effort='
    unattended_args = ('--dangerously-bypass-approvals-and-sandbox',)
    permission_flags = ('-a', '--ask-for-approval', '-s', '--sandbox', '--dangerously-bypass-approvals-and-sandbox')
    directory = '.codex/sessions'
    pattern = 'rollout-*.jsonl'
    archived_directory = '.codex/archived_sessions'
    compressed_pattern = 'rollout-*.jsonl.zst'
    activity_pattern = 'rollout-*.jsonl*'

    def read_assistant(self, record: dict) -> str | None:
        payload = record.get('payload', {})
        if (record.get('type') == 'response_item' and payload.get('type') == 'message'
                and payload.get('role') == 'assistant' and payload.get('channel') != 'analysis'):
            return text_content(payload.get('content'))
        return None


class Muse(Agent):
    name = 'muse'
    program = 'muse'
    unattended_args = ('--yolo',)
    permission_flags = ('--approval-mode', '--yolo', '--disable-approval', '--disable-sandbox')
    directory = '.local/share/muse/sessions'
    pattern = 'session.jsonl'

    def identify_launch(self, words: Sequence[str], settings_path: Path | None = None) -> LaunchIdentity:
        model, effort = resolve_muse_effort(words, settings_path)
        return LaunchIdentity(self.name, model, effort)

    def read_assistant(self, record: dict) -> str | None:
        payload = record.get('payload', {})
        event = payload.get('event', {})
        if payload.get('kind') == 'run' and event.get('kind') == 'assistant_message_committed':
            return event.get('text')
        return None


class Grok(Agent):
    name = 'grok'
    program = 'grok'
    model_flag = '-m'
    unattended_args = ('--sandbox', 'off', '--always-approve')
    permission_flags = ('--sandbox', '--always-approve', '--permission-mode')
    directory = '.grok/sessions'
    pattern = 'chat_history.jsonl'
    activity_pattern = 'usage.json'

    def read_assistant(self, record: dict) -> str | None:
        if record.get('type') == 'assistant':
            return text_content(record.get('content'))
        return None


class Cursor(Agent):
    name = 'cursor'
    program = 'cursor-agent'

    def build_command(self, model: str | None, effort: str | None) -> tuple[str, ...]:
        if effort is not None:
            if model is None:
                raise ValueError('effort requires a model for this agent')
            model = f'{model}[effort={effort}]'
        return super().build_command(model, None)


class OpenCode(Agent):
    name = 'opencode'
    program = None
    directory = '.local/share/opencode'
    pattern = 'opencode.db'

    def assistant_sources(self, home: Path) -> Iterator[tuple[Path, str]]:
        return iter(())


AGENTS = {agent.name: agent for agent in (Claude(), Codex(), Muse(), Grok(), Cursor(), OpenCode())}


def get_agent(name: str) -> Agent:
    try:
        return AGENTS[name]
    except KeyError:
        raise ValueError(f'Unknown agent {name!r}; known agents: {", ".join(sorted(AGENTS))}.') from None


def get_sessions(name: str) -> Agent:
    agent = get_agent(name)
    if agent.directory is None:
        raise ValueError(f'Agent {name!r} has no session logs.')
    return agent
