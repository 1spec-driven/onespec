"""Read, reconcile and watch the bounded OneSpec status log without packages."""

import argparse
import json
import math
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict, dataclass, replace
from datetime import datetime
from pathlib import Path

if __package__:
    from .config import editor_words, read_config, validate_settings, wait_words
else:
    sys.dont_write_bytecode = True
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from config import editor_words, read_config, validate_settings, wait_words

_MAX_BYTES = 1024 * 1024
_STATUSES = ('', 'in progress', 'done', 'approved', 'blocked', 'declined')
_KEYS = ('time', 'agent', 'author', 'status', 'note')
_INDICATORS = '-?:,[]{}#&*!|>\'"%@`'


class _ConcurrentEditError(ValueError):
    pass


@dataclass(frozen=True)
class Item:
    time: str
    owner: str
    action: str
    status: str = ''
    note: str | None = None

    @property
    def key(self) -> tuple[str, str]:
        return self.owner, self.action


@dataclass
class Report:
    items: list[Item]
    changes: list[str]
    reason: str = 'read'


def timestamp(seconds: float | None = None) -> str:
    return datetime.fromtimestamp(time.time() if seconds is None else seconds).strftime('%y-%m-%d %H:%M')


def _error(line: int, detail: str) -> ValueError:
    return ValueError(f'Status log line {line}: {detail}')


def _plain(value: str) -> bool:
    return bool(value) and value == value.strip() and value[0] not in _INDICATORS and ': ' not in value and ' #' not in value and not any(ord(c) < 32 or ord(c) == 127 for c in value)


def _value(value: str, line: int) -> str:
    if not value:
        return ''
    if value.startswith('"'):
        if not re.fullmatch(r'"(?:[^"\\\x00-\x1f]|\\["\\])*"', value):
            raise _error(line, 'use double quotes with only escaped quotes and backslashes')
        return json.loads(value)
    if not _plain(value):
        raise _error(line, 'unsupported YAML; quote this value')
    return value


def parse(text: str) -> list[Item]:
    if len(text.encode('utf-8')) > _MAX_BYTES:
        raise _error(1, 'file exceeds 1 MiB')
    items: list[Item] = []
    fields: dict[str, str] = {}
    first = 1
    status_line = 1
    seen: set[tuple[str, str]] = set()

    def finish() -> None:
        if not fields:
            return
        if not {'time', 'status'} <= fields.keys() or not ('agent' in fields or 'author' in fields):
            raise _error(first, 'each item needs time, one owner and status')
        owner = 'agent' if 'agent' in fields else 'author'
        if not fields[owner]:
            raise _error(first, 'action sentence must not be empty')
        try:
            if not re.fullmatch(r'\d{2}-\d{2}-\d{2} \d{2}:\d{2}', fields['time']):
                raise ValueError('time format')
            datetime.strptime(fields['time'], '%y-%m-%d %H:%M')
        except ValueError as error:
            raise _error(first, 'time must be YY-MM-DD HH:MM') from error
        item = Item(fields['time'], owner, fields[owner], fields['status'], fields.get('note'))
        if item.status == 'approved' and not (item.owner == 'author' and item.action.startswith('approve ')):
            raise _error(status_line, 'approved is only valid on author items starting with approve ')
        if item.key in seen:
            raise _error(first, 'duplicate owner and action sentence')
        seen.add(item.key)
        items.append(item)

    for number, line in enumerate(text.splitlines(), 1):
        if not line:
            continue
        if line.startswith('- '):
            finish()
            fields = {}
            first = number
        elif not line.startswith('  ') or not fields:
            raise _error(number, 'expected an item or a two-space field')
        match = re.fullmatch(r'(?:- |  )([a-z]+):(?: (.*))?', line)
        if not match:
            raise _error(number, 'expected key: value with two-space indentation')
        key, raw = match.groups()
        if key not in _KEYS or key in fields:
            raise _error(number, 'unknown or repeated key')
        if key in ('agent', 'author') and ('agent' in fields or 'author' in fields):
            raise _error(number, 'each item has exactly one owner')
        value = _value(raw or '', number)
        if key == 'status':
            status_line = number
            if value not in _STATUSES:
                raise _error(number, 'unknown status')
        fields[key] = value
    finish()
    return items


def render(items: list[Item]) -> str:
    lines = []
    for item in items:
        for prefix, key, value in [('- ', 'time', item.time), ('  ', item.owner, item.action), ('  ', 'status', item.status), *([('  ', 'note', item.note)] if item.note is not None else [])]:
            encoded = value if _plain(value) else json.dumps(value, ensure_ascii=False)
            lines.append(f'{prefix}{key}:' + ('' if value == '' and key == 'status' else f' {encoded}'))
    text = '\n'.join(lines) + ('\n' if lines else '')
    parse(text)
    return text


def _load(path: Path) -> tuple[list[Item], float | None]:
    try:
        with path.open('rb') as source:
            data = source.read(_MAX_BYTES + 1)
            modified = os.fstat(source.fileno()).st_mtime
    except FileNotFoundError:
        return [], None
    if len(data) > _MAX_BYTES:
        raise _error(1, f'file exceeds 1 MiB: {path}')
    try:
        return parse(data.decode('utf-8')), modified
    except UnicodeError as error:
        raise _error(1, f'use UTF-8 in {path}') from error


def _atomic(path: Path, items: list[Item]) -> None:
    text = render(items)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent, suffix='.tmp', delete=False) as target:
            temporary = Path(target.name)
            target.write(text)
            target.flush()
            os.fsync(target.fileno())
        os.replace(temporary, path)
    except BaseException as error:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError as cleanup:
                error.add_note(f'Cannot remove temporary status log {temporary}: {cleanup}')
        raise


class StatusLog:
    def __init__(self, root: Path, reader: str) -> None:
        if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_-]{0,99}', reader) or reader == 'written':
            raise ValueError('Reader must be a build and role, for example SL1-executor.')
        self.root = root.resolve()
        self.path = self.root / 'docs/todo/status.log.yaml'
        result = subprocess.run(['git', 'rev-parse', '--git-path', f'onespec/status-log/{reader}.yaml'], cwd=self.root, capture_output=True, text=True, check=True)
        self._legacy_snapshot = self.root / result.stdout.strip()
        self.snapshot = self.path.parent / '.status-log' / f'{reader}.yaml'
        self.written = self.snapshot.with_name('written.yaml')

    def _load_metadata(self, path: Path) -> list[Item]:
        items, modified = _load(path)
        if modified is None:
            items, _ = _load(self._legacy_snapshot.with_name(path.name))
        return items

    def _read(self) -> tuple[Report, list[Item], list[Item]]:
        current, modified = _load(self.path)
        previous = self._load_metadata(self.snapshot)
        written = self._load_metadata(self.written)
        known = {item.key: item for item in written}
        before = {item.key: item for item in previous}
        found = {item.key: item for item in current}
        changes = []
        reconciled = []
        for item in current:
            saved = known.get(item.key)
            if saved is None:
                if before.get(item.key) != item:
                    changes.append(f'{item.owner}: {item.action}: sentence the agent did not write')
            elif item.owner == 'agent' and item != saved:
                changes.append(f'agent: {item.action}: altered item restored')
                item = saved
            elif item.owner == 'author':
                if (item.status, item.note) != (saved.status, saved.note):
                    item = replace(item, time=timestamp(modified))
                elif item.time != saved.time:
                    item = replace(item, time=saved.time)
                known[item.key] = item
            if before.get(item.key) != item:
                changes.append(f'{item.owner}: {item.action}: {item.status or "pending"}' + (f' ({item.note})' if item.note else ''))
            reconciled.append(item)
        for item in written:
            if item.owner == 'agent' and item.key not in found:
                reconciled.append(item)
                changes.append(f'agent: {item.action}: lost item restored')
        for item in previous:
            if item.key not in found and item.owner == 'author':
                changes.append(f'author: {item.action}: item removed or sentence changed')
        return Report(reconciled, changes), list(known.values()), current

    def _save(self, report: Report, written: list[Item], expected: list[Item]) -> Report:
        # Write the visible file first. If metadata fails, report the original error;
        # the next read can reconcile it rather than hiding a partial operation.
        report.items.sort(key=lambda item: item.owner == 'author' and item.status in ('', 'blocked', 'in progress'))
        render(report.items)
        render(written)
        current, _ = _load(self.path)
        if current != expected:
            raise _ConcurrentEditError('Status log changed while reading; retry the operation to preserve the new edit.')
        if current != report.items:
            _atomic(self.path, report.items)
        self.snapshot.parent.mkdir(parents=True, exist_ok=True)
        try:
            with (self.snapshot.parent / '.gitignore').open('x', encoding='utf-8') as ignored:
                ignored.write('*\n')
        except FileExistsError:
            pass
        saved, modified = _load(self.written)
        if modified is None or saved != written:
            _atomic(self.written, written)
        _atomic(self.snapshot, report.items)
        return report

    def forget(self) -> None:
        self.snapshot.unlink(missing_ok=True)
        self._legacy_snapshot.unlink(missing_ok=True)

    def read(self) -> Report:
        report, written, expected = self._read()
        return self._save(report, written, expected)

    def add(self, item: Item) -> Report:
        render([item])
        report, written, expected = self._read()
        if any(existing.key == item.key for existing in written + report.items):
            raise ValueError(f'Status log already contains {item.owner}: {item.action}')
        report.items.append(item)
        written.append(item)
        report.changes.append(f'{item.owner}: {item.action}: added')
        return self._save(report, written, expected)

    def set(self, owner: str, action: str, status: str, note: str | None = None) -> Report:
        if owner != 'agent' and not (owner == 'author' and status == 'blocked' and note):
            raise ValueError('Only the author may answer author items; an agent may block a failed check with a note.')
        return self._set(owner, action, status, note)

    def approve_plan(self, action: str) -> Report:
        if not action.startswith('approve build '):
            raise ValueError('Plan approval needs an author action starting with approve build .')
        return self._set('author', action, 'done', 'approved by running /onebuild')

    def _set(self, owner: str, action: str, status: str, note: str | None) -> Report:
        report, written, expected = self._read()
        matches = [item for item in written if item.key == (owner, action)]
        if not matches or not any(item.key == (owner, action) for item in report.items):
            raise ValueError(f'Cannot find agent-written item: {action}')
        item = replace(matches[0], status=status, note=note)
        if item.status != matches[0].status:
            item = replace(item, time=timestamp())
        render([item])
        report.items = [item if old.key == item.key else old for old in report.items]
        written = [item if old.key == item.key else old for old in written]
        report.changes.append(f'{owner}: {action}: {status or "pending"}')
        return self._save(report, written, expected)

    def wait(self, seconds: float, *, command: list[str] | None = None, ready: threading.Event | None = None) -> Report:
        if not math.isfinite(seconds) or not 0 <= seconds <= 3600:
            raise ValueError('Wait limit must be between 0 and 3600 seconds.')
        deadline = time.monotonic() + seconds
        initial = self._poll(deadline)
        if initial.changes:
            initial.reason = 'change'
            return initial
        process = None
        wake = threading.Event()
        try:
            if command:
                process = subprocess.Popen(command, cwd=self.root, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            if ready is not None:
                ready.set()
            while True:
                report = self._poll(deadline)
                if report.changes:
                    report.reason = 'change'
                    return report
                if process is not None and (code := process.poll()) is not None:
                    if code:
                        raise RuntimeError(f'Launcher wait exited with status {code}; inspect the executor terminal.')
                    report.reason = 'terminal stopped'
                    return report
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    report.reason = 'limit'
                    return report
                # Re-check file and process status until the deadline. No delay is
                # assumed sufficient for a change, and tests signal readiness.
                wake.wait(min(.25, remaining))
        finally:
            if process is not None and process.poll() is None:
                original = sys.exception()
                try:
                    process.terminate()
                    try:
                        process.wait(timeout=3)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait(timeout=3)
                except (OSError, subprocess.SubprocessError) as cleanup:
                    if original is None:
                        raise
                    original.add_note(f'Cannot stop launcher wait: {cleanup}')

    def _poll(self, deadline: float) -> Report:
        while True:
            try:
                return self.read()
            except _ConcurrentEditError:
                if time.monotonic() >= deadline:
                    raise


def open_editor(path: Path, *, template: str | None = None, platform: str | None = None) -> None:
    path = path.resolve()
    platform = sys.platform if platform is None else platform
    if template is not None:
        command = [str(path) if word == '{path}' else word for word in editor_words(template)]
    elif platform == 'win32':
        # ShellExecute supplies the Windows `start` behavior without cmd parsing.
        os.startfile(str(path))
        return
    else:
        command = ['open', '-t', str(path)] if platform == 'darwin' else ['xdg-open', str(path)]
    result = subprocess.run(command, timeout=30)
    if result.returncode:
        raise RuntimeError(f'Cannot open status log {path}: editor exited with status {result.returncode}.')


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path.cwd())
    parser.add_argument('--reader', required=True)
    commands = parser.add_subparsers(dest='operation', required=True)
    commands.add_parser('read')
    commands.add_parser('forget')
    commands.add_parser('edit')
    approve = commands.add_parser('approve-plan')
    approve.add_argument('action')
    add = commands.add_parser('add')
    add.add_argument('owner', choices=['agent', 'author'])
    add.add_argument('action')
    add.add_argument('--status', default='')
    add.add_argument('--note')
    update = commands.add_parser('set')
    update.add_argument('action')
    update.add_argument('status', choices=_STATUSES)
    update.add_argument('--note')
    block = commands.add_parser('block-author')
    block.add_argument('action')
    block.add_argument('note')
    wait = commands.add_parser('wait')
    wait.add_argument('--seconds', type=float, default=60)
    wait.add_argument('--terminal')
    args = parser.parse_args()
    try:
        location, config = read_config()
        validate_settings(config.get('settings', {}), location)
        launcher = config.get('launcher', {})
        wait_template = launcher.get('wait') if isinstance(launcher, dict) else None
        words = wait_words(wait_template) if wait_template is not None else None
        log = StatusLog(args.root, args.reader)
        if args.operation == 'edit':
            log.path.parent.mkdir(parents=True, exist_ok=True)
            try:
                log.path.open('x', encoding='utf-8').close()
            except FileExistsError:
                pass
            open_editor(log.path, template=config.get('settings', {}).get('editor'))
            print(json.dumps({'reason': 'editor launched'}))
            return
        elif args.operation == 'forget':
            log.forget()
            print(json.dumps({'reason': 'reader copy removed'}))
            return
        elif args.operation == 'add':
            report = log.add(Item(timestamp(), args.owner, args.action, args.status, args.note))
        elif args.operation == 'approve-plan':
            report = log.approve_plan(args.action)
        elif args.operation == 'set':
            report = log.set('agent', args.action, args.status, args.note)
        elif args.operation == 'block-author':
            report = log.set('author', args.action, 'blocked', args.note)
        elif args.operation == 'wait':
            command = [args.terminal if word == '{name}' else word for word in words] if words and args.terminal else None
            report = log.wait(args.seconds, command=command)
        else:
            report = log.read()
        print(json.dumps(asdict(report), ensure_ascii=False))
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        print(f'oneact: {error}', file=sys.stderr)
        for note in getattr(error, '__notes__', ()):
            print(note, file=sys.stderr)
        raise SystemExit(1)


if __name__ == '__main__':
    main()
