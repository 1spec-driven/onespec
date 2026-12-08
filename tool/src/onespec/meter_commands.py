"""Read provider quota endpoints while bounding output and releasing child processes."""

import json
import subprocess
import time
import uuid
from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from importlib.metadata import version
from pathlib import Path

_MAX_OUTPUT = 1024 * 1024


def _stop(process: subprocess.Popen) -> None:
    if process.poll() is None:
        process.terminate()
        try:
            process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait(timeout=5)


def _release(process: subprocess.Popen, original: BaseException | None) -> None:
    try:
        _stop(process)
    except (RuntimeError, OSError, subprocess.SubprocessError) as cleanup:
        if original is None:
            raise RuntimeError(f'Could not stop the quota process: {cleanup}') from cleanup
        cause = 'Quota request timed out' if isinstance(original, (TimeoutError, subprocess.TimeoutExpired)) else str(original)
        raise RuntimeError(f'{cause}; also failed to stop the quota process: {cleanup}') from original


def command(args: Sequence[str], *, timeout: float = 30) -> str:
    try:
        with (
            subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as process,
            ThreadPoolExecutor(max_workers=2, thread_name_prefix='onespec-meter') as reader,
        ):
            original: BaseException | None = None
            try:
                output = reader.submit(process.stdout.read, _MAX_OUTPUT + 1)
                errors = reader.submit(process.stderr.read, _MAX_OUTPUT + 1)
                raw = output.result(timeout=timeout)
                if len(raw) > _MAX_OUTPUT:
                    raise RuntimeError(f'Quota response from {args[0]} is too large.')
                stderr = errors.result(timeout=timeout)
                if len(stderr) > _MAX_OUTPUT:
                    raise RuntimeError(f'Quota error response from {args[0]} is too large.')
                code = process.wait(timeout=timeout)
                if code:
                    raise RuntimeError(f'{args[0]} quota command failed: {stderr.decode(errors="replace").strip() or raw.decode(errors="replace").strip() or f'exit status {code}'}')
                return raw.decode('utf-8')
            except BaseException as error:
                original = error
                raise
            finally:
                _release(process, original)
    except (TimeoutError, subprocess.TimeoutExpired) as error:
        raise RuntimeError(f'{args[0]} quota command timed out.') from error
    except (OSError, UnicodeError) as error:
        raise RuntimeError(f'{args[0]} quota command failed: {error}') from error


def codex_quota() -> dict:
    try:
        with (
            subprocess.Popen(['codex', 'app-server', '--stdio'], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True) as process,
            ThreadPoolExecutor(max_workers=1, thread_name_prefix='onespec-codex-quota') as reader,
        ):
            original: BaseException | None = None
            try:
                def request(identity: int, method: str, params: dict) -> dict:
                    process.stdin.write(json.dumps({'id': identity, 'method': method, 'params': params}) + '\n')
                    process.stdin.flush()
                    deadline = time.monotonic() + 30
                    for _ in range(1000):
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise TimeoutError('Codex did not answer its quota request.')
                        line = reader.submit(process.stdout.readline, _MAX_OUTPUT + 1).result(timeout=remaining)
                        if not line:
                            raise RuntimeError('Codex closed its quota connection before responding.')
                        if len(line.encode()) > _MAX_OUTPUT:
                            raise RuntimeError('Codex quota response is too large.')
                        message = json.loads(line)
                        if message.get('id') == identity:
                            if 'error' in message:
                                raise RuntimeError(f'Codex quota request failed: {message["error"]}')
                            return message['result']
                    raise RuntimeError('Codex did not supply a quota response.')
                request(1, 'initialize', {'clientInfo': {'name': 'onespec-telemetry', 'version': version('onespec')}})
                process.stdin.write('{"method":"initialized","params":{}}\n')
                process.stdin.flush()
                return request(2, 'account/rateLimits/read', {})
            except BaseException as error:
                original = error
                raise
            finally:
                _release(process, original)
    except (TimeoutError, subprocess.TimeoutExpired) as error:
        raise RuntimeError('Codex quota request timed out.') from error
    except (OSError, ValueError, KeyError, subprocess.SubprocessError) as error:
        raise RuntimeError(f'Cannot read Codex quota: {error}') from error


def grok_quota(directory: Path) -> str:
    directory.mkdir(parents=True, exist_ok=True)
    name = 'onespec-meter-' + uuid.uuid4().hex[:8]
    original: BaseException | None = None
    started = False
    try:
        command(['hc', 'run', '--json', '--bg', '--name', name, '--cwd', str(directory), 'grok'])
        started = True
        trusted = sent = False
        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            screen = json.loads(command(['hc', 'read', name, '--json']))['text']
            if 'Do you trust the contents of this directory?' in screen:
                if str(directory) not in screen:
                    raise RuntimeError('Grok asked to trust a different quota directory.')
                if not trusted:
                    command(['hc', 'keys', name, 'y'])
                    trusted = True
                continue
            if not sent and '❯' in screen:
                response = json.loads(command(['hc', 'send', name, '/usage', '--force']))
                if response.get('started') is not False:
                    raise RuntimeError('Grok /usage unexpectedly started a model turn.')
                sent = True
                continue
            if sent and 'Weekly limit (' in screen and 'Resets:' in screen:
                return screen
        raise RuntimeError('Grok did not display its quota before the timeout.')
    except BaseException as error:
        original = error
        raise
    finally:
        if started:
            try:
                command(['hc', 'kill', name])
            except RuntimeError as cleanup:
                if original is None:
                    raise
                raise RuntimeError(f'{original}; also failed to close the Grok quota terminal: {cleanup}') from original
