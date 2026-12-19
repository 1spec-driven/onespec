"""Retain assistant reports, validate their formats and join build assessments."""

import hashlib
import json
import re
from collections.abc import Iterable, Iterator
from datetime import UTC, datetime
from pathlib import Path

from filelock import Timeout

from onespec.agents import get_sessions
from onespec.archive import append_record, locked_records, warn
from onespec.build_log import append_log_line, log_timestamp
from onespec.build_sections import BUILD_ID
from onespec.build_usage import Segment, _records, agent_log_paths, stamp
from onespec.dispatch import build_log_path, main_checkout, project_log_folder
from onespec.metrics import approved_goal_points, defined_builds, patch_points, planned
from onespec.runs import _muse_records
from onespec.telemetry import archive_directory

_OPEN = re.compile(r'(?m)^```onespec-(plan|score)[ \t]*\n')
_CLOSE = re.compile(r'(?m)^```[ \t]*(?:\n|$)')
_LINE = re.compile(r'(?m)^(onespec-(?:plan|score|finding|checkpoint|goal|delivery|fix)(?:/[^\s]+)?)(?=\s|$)[^\r\n]*')
_PAIR = re.compile(r'([a-z_]+)=(?:"((?:[^"\\]|\\["\\])*)"|([^\s"=]+))(?= |$)')
_BUILD = re.compile(BUILD_ID)
_BUILD_LOG = re.compile(rf'({BUILD_ID})(?:\.redo([1-9][0-9]*))?\.build\.log')
_GOAL = re.compile(r'G[0-9]+')
_PATCH_ID = re.compile(BUILD_ID + r'\.[0-9]+')
_RESULTS = ('verified', 'partial', 'failed', 'unverified')
_MAX_BLOCK_BYTES = 64 * 1024
_MAX_BLOCKS = 10_000
_DIMENSIONS = ('volume', 'algorithmic', 'architectural', 'external_systems')
_CHECKLIST_KEYS = frozenset(group + '_' + severity for group in ('core', 'project') for severity in ('high', 'medium', 'low'))
_REQUIRED = {
    'onespec-plan': frozenset(('build', *_DIMENSIONS)),
    'onespec-score': frozenset(('build', 'skill', 'skill_version', 'model', 'acceptance', 'blocked_live_steps', 'planned_patches', 'checklist')),
    'onespec-finding': frozenset(('build', 'check', 'severity', 'location', 'note')),
    'onespec-checkpoint': frozenset(('build', 'failed_review_answers')),
    'onespec-goal': frozenset(('build', 'goal', 'points')),
    'onespec-delivery': frozenset(('build', 'goal', 'earned', 'result', 'note')),
    'onespec-fix': frozenset(('build', 'points', 'note')),
}
_COUNTS = _CHECKLIST_KEYS | {'external_systems', 'blocked_live_steps', 'planned_patches', 'failed_review_answers', 'points', 'earned'}
_CORE_CHECKS = frozenset(('F1', 'F2', 'F3', 'F4', 'F5', 'S1', 'S2', 'S3', 'D1', 'D2', 'D3', 'E1', 'E2', 'T1', 'T2', 'P1'))
_CONDITIONAL_KEYS = {
    'onespec-score': {'acceptance=fail': {'failed_clause'}, 'checklist=ran': _CHECKLIST_KEYS},
    'onespec-finding': {'check=project': {'rule'}},
    'onespec-fix': {'a known patch': {'patch'}, 'a planning defect': {'cause'}},
}


type _ReportSource = tuple[int, str, str, str | None, bool]


class ReportProjects:
    """Resolve build reports against the known checkouts for one read operation."""

    def __init__(self, projects: Iterable[str]) -> None:
        self._roots: dict[str, str | None] = {}
        self._definitions: dict[str, set[str]] = {}
        for project in sorted(set(projects)):
            directory = Path(project)
            root = next((parent for parent in (directory, *directory.parents)
                         if directory.is_dir() and (parent / '.git').exists()), None)
            self._roots[project] = str(root) if root else None
            if root and str(root) not in self._definitions:
                self._definitions[str(root)] = defined_builds(root)

    def resolve(self, project: str, starting: str, build: str, warnings: list[str]) -> str:
        for candidate in (project, starting):
            root = self._roots.get(candidate)
            if root and build in self._definitions[root]:
                return root
        matches = sorted(root for root, builds in self._definitions.items() if build in builds)
        if len(matches) == 1:
            return matches[0]
        if matches:
            raise ValueError(f'Cannot attribute report for {build} from {project}: several known projects define it: '
                             + ', '.join(matches) + '; retain the archive and resolve the project attribution.')
        warn(warnings, f'Cannot attribute report for {build} from {project}: no known project defines it; session project retained.')
        return project


def _add_report(reports: list[_ReportSource], report: _ReportSource) -> None:
    if len(reports) >= _MAX_BLOCKS:
        raise ValueError('Too many assistant reports to process in one message; source logs are preserved.')
    reports.append(report)


def _count(value: str, key: str) -> int:
    if not re.fullmatch(r'[0-9]+', value):
        raise ValueError(f'{key} must be a non-negative integer')
    return int(value)


def _validate(kind: str, fields: dict) -> dict[str, int] | None:
    for key, value in fields.items():
        if not value or '<' in value or '>' in value:
            raise ValueError(f'{key} has an empty or placeholder value')
    if not _BUILD.fullmatch(fields.get('build', '')):
        raise ValueError('missing or invalid build ID')
    expected = _REQUIRED[kind]
    if kind == 'onespec-score':
        if fields.get('acceptance') not in ('pass', 'fail'):
            raise ValueError('acceptance must be pass or fail')
        if fields.get('checklist') not in ('ran', 'skipped'):
            raise ValueError('checklist must be ran or skipped')
        if fields['acceptance'] == 'fail':
            expected |= _CONDITIONAL_KEYS[kind]['acceptance=fail']
        if fields['checklist'] == 'ran':
            expected |= _CONDITIONAL_KEYS[kind]['checklist=ran']
        if not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', fields.get('skill_version', '')):
            raise ValueError('skill_version must be x.y.z')
    if kind in ('onespec-goal', 'onespec-delivery') and not _GOAL.fullmatch(fields.get('goal', '')):
        raise ValueError('missing or invalid goal ID')
    if kind == 'onespec-delivery' and fields.get('result') not in _RESULTS:
        raise ValueError('invalid delivery result')
    if kind == 'onespec-fix' and 'patch' in fields:
        if not _PATCH_ID.fullmatch(fields['patch']):
            raise ValueError('invalid fix patch ID')
        expected |= _CONDITIONAL_KEYS[kind]['a known patch']
    if kind == 'onespec-fix' and 'cause' in fields:
        if fields['cause'] != 'planning':
            raise ValueError('a fix cause can only be planning')
        expected |= _CONDITIONAL_KEYS[kind]['a planning defect']
    if kind == 'onespec-finding':
        if fields.get('check') == 'project':
            expected |= _CONDITIONAL_KEYS[kind]['check=project']
        elif fields.get('check') == 'planning':
            pass
        elif fields.get('check') not in _CORE_CHECKS:
            raise ValueError('unknown core check')
        if fields.get('severity') not in ('high', 'medium', 'low'):
            raise ValueError('invalid finding severity')
        if not re.fullmatch(r'.+:[1-9][0-9]*', fields.get('location', '')):
            raise ValueError('location must name a file and positive line number')
    mismatches = [f'{label} report keys: {", ".join(sorted(keys))}'
                  for label, keys in (('missing', expected - fields.keys()), ('extra', fields.keys() - expected)) if keys]
    if mismatches:
        raise ValueError('; '.join(mismatches))
    for key in fields.keys() & _COUNTS:
        if key != 'planned_patches' or fields[key] != 'unknown':
            fields[key] = _count(fields[key], key)
    if kind in ('onespec-goal', 'onespec-fix') and fields['points'] < 1:
        raise ValueError('points must be a positive integer')
    if kind == 'onespec-plan':
        for key in _DIMENSIONS[:3]:
            fields[key] = _count(fields[key], key)
            if not 1 <= fields[key] <= 10:
                raise ValueError(f'{key} must be between 1 and 10')
        return {key: fields[key] for key in _DIMENSIONS}
    return None


def _pairs(body: str) -> dict[str, str]:
    fields = {}
    position = 0
    while position < len(body):
        match = _PAIR.match(body, position)
        if match is None:
            key = re.match(r'[a-z_]+(?==)', body[position:])
            raise ValueError(f'invalid report field near {key[0] if key else body[position:position + 32]!r}')
        if match[1] in fields:
            raise ValueError(f'repeated report key: {match[1]}')
        fields[match[1]] = re.sub(r'\\(["\\])', lambda escape: escape[1], match[2]) if match[2] is not None else match[3]
        position = match.end()
        if position < len(body):
            position += 1
            if position == len(body):
                raise ValueError('trailing report separator')
    return fields


def report_help() -> str:
    lines = ['Report labels and keys:']
    for kind, required in _REQUIRED.items():
        lines.append(f'{kind}: {", ".join(sorted(required))}')
        lines.extend(f'  {condition}: {", ".join(sorted(keys))}'
                     for condition, keys in _CONDITIONAL_KEYS.get(kind, {}).items())
    lines.extend((
        '',
        ('Supply one label and space-separated key=value pairs. Use double quotes around values '
         'with spaces, equals signs or quotes. Escape double quotes and backslashes inside quotes.'),
        (f'Use actual values without angle-bracket placeholders. Build IDs match {BUILD_ID}. '
         'Goals use G followed by digits, patches use BUILD.NUMBER, '
         'and skill versions use x.y.z.'),
        ('Use counts of zero or more. Points are positive. planned_patches may be unknown. '
         'Complexity values volume, algorithmic and architectural range from 1 to 10.'),
        (f'Checks: {", ".join(sorted(_CORE_CHECKS))}, project or planning. '
         'Use high, medium or low for severity and a file:line location.'),
        f'Delivery results: {", ".join(_RESULTS)}. The only cause is planning.',
    ))
    return '\n'.join(lines)


def write_report(cwd: Path, archive: Path, line: str, redo: int) -> None:
    if any(char in line for char in '\r\n\0'):
        raise ValueError('supply exactly one report line')
    blocks = parse_blocks(line)
    if not blocks or blocks[0]['raw'] != line:
        raise ValueError(f'unknown or malformed report label: {line.partition(" ")[0]!r}')
    block = blocks[0]
    if block['warning']:
        raise ValueError(block['warning'].removesuffix('; raw report retained.'))
    checkout = main_checkout(cwd)
    log = build_log_path(checkout, block['build'], redo, archive=archive)
    log.parent.mkdir(parents=True, exist_ok=True)
    project = log.parent / 'project.json'
    try:
        with project.open('x', encoding='utf-8') as file:
            file.write(json.dumps(str(checkout)) + '\n')
    except FileExistsError:
        if _log_project(project, archive) != checkout:
            raise ValueError(f'project in {project} does not match the checkout {checkout}')
    append_log_line(log, f'{line} time={log_timestamp()}')


def _legacy(kind: str, body: str, closed: bool) -> tuple[dict, list[str], dict | None]:
    if not closed:
        raise ValueError('missing closing fence')
    fields = {}
    findings = []
    for line in body.splitlines():
        if not line.strip():
            continue
        if line.startswith('- '):
            findings.append(line[2:])
        elif ':' in line:
            key, value = line.split(':', 1)
            if key.strip() in fields:
                raise ValueError('repeated report field')
            fields[key.strip()] = value.strip()
        else:
            raise ValueError('unreadable legacy report field')
    if any('<' in value or '>' in value for value in [*fields.values(), *findings]):
        raise ValueError('placeholder report value')
    if not _BUILD.fullmatch(fields.get('build', '')):
        raise ValueError('missing or invalid build ID')
    complexity = None
    if kind == 'onespec-plan':
        if set(fields) != {'build', 'complexity'} or findings:
            raise ValueError('missing or extra legacy plan keys')
        match = re.fullmatch(r'volume ([0-9]+); algorithmic ([0-9]+); architectural ([0-9]+); external systems ([0-9]+)', fields['complexity'])
        if match is None:
            raise ValueError('missing complexity dimensions')
        complexity = dict(zip(_DIMENSIONS, map(int, match.groups())))
        if any(not 1 <= complexity[key] <= 10 for key in _DIMENSIONS[:3]):
            raise ValueError('complexity values outside their defined scales')
    elif 'failed_review_answers' in fields:
        if set(fields) != {'build', 'failed_review_answers'} or findings:
            raise ValueError('extra legacy checkpoint keys')
        fields['failed_review_answers'] = _count(fields['failed_review_answers'], 'failed_review_answers')
    elif (not {'build', 'reviewer', 'correctness'} <= fields.keys()
          or not fields.keys() <= {'build', 'reviewer', 'correctness', 'maintainability'}
          or not fields['reviewer'] or not fields['correctness']):
        raise ValueError('missing reviewer or correctness assessment')
    return fields, findings, complexity


def parse_blocks(text: str) -> list[dict]:
    reports = []
    spans = []
    for opening in _OPEN.finditer(text):
        closing = _CLOSE.search(text, opening.end())
        end = closing.end() if closing else len(text)
        spans.append((opening.start(), end))
        _add_report(reports, (opening.start(), 'onespec-' + opening[1], text[opening.start():end],
                              text[opening.end():closing.start() if closing else len(text)], closing is not None))
    for line in _LINE.finditer(text):
        if not any(start <= line.start() < end for start, end in spans):
            _add_report(reports, (line.start(), line[1], line[0], None, True))
    result = []
    for _, label, raw, body, closed in sorted(reports):
        if len(raw.encode()) > _MAX_BLOCK_BYTES:
            raise ValueError('Assistant report exceeds the supported 64 KiB size; its source log is preserved.')
        kind = label.split('/', 1)[0]
        fields, findings, complexity = {}, [], None
        warning = None
        try:
            if body is not None:
                fields, findings, complexity = _legacy(kind, body, closed)
            else:
                if '/' in label:
                    raise ValueError('unsupported report version')
                if not raw.startswith(label + ' '):
                    raise ValueError('missing report fields')
                fields = _pairs(raw[len(label) + 1:])
                complexity = _validate(kind, fields)
        except ValueError as error:
            warning = f'Malformed {label} report: {error}; raw report retained.'
        result.append({'kind':kind, 'build':fields.get('build'), 'fields':fields, 'findings':findings,
                       'complexity':complexity, 'raw':raw, 'warning':warning})
    return result


def _validated(block: dict) -> dict:
    parsed = parse_blocks(block['raw'])
    if len(parsed) != 1:
        return {**block, 'warning':f'Malformed {block["kind"]} report: expected one report; raw report retained.'}
    return {**block, **parsed[0]}


def _has_report(text: str) -> bool:
    return _OPEN.search(text) is not None or _LINE.search(text) is not None


def _messages(agent: str, path: Path, warnings: list[str]) -> Iterator[tuple[dict, str]]:
    sessions = get_sessions(agent)
    records = _records(path, warnings)
    session = path.stem if agent == 'claude' else agent + ':' + path.parent.name
    project, model = 'unknown', 'unknown'
    session_project = None
    turns = {}
    current_turn = None
    models = {}
    if agent == 'grok' and any(_has_report(sessions.read_assistant(record) or '') for record in records):
        project = json.loads((path.parent / 'summary.json').read_text())['info']['cwd']
        turns = {record['turn_number']: record['ts'] for record in _records(path.parent / 'events.jsonl', warnings)
                 if record.get('type') == 'turn_started'}
    for outer in records:
        for record in (_muse_records(outer, path, warnings) if agent == 'muse' else [outer]):
            payload = record.get('payload', {})
            if agent == 'codex':
                if record.get('type') == 'session_meta':
                    session, project = 'codex:' + payload['id'], payload.get('cwd', 'unknown')
                if record.get('type') == 'turn_context':
                    project = payload.get('cwd', project)
                    model = payload.get('model', 'unknown')
            elif agent == 'grok' and record.get('type') == 'user':
                current_turn = record.get('prompt_index')
            elif agent == 'claude':
                project = record.get('cwd', project)
                model = record.get('message', {}).get('model', model)
            elif agent == 'muse':
                if payload.get('kind') == 'route_facts':
                    project = payload.get('record', {}).get('cwd', project)
                if payload.get('kind') == 'run_model':
                    model = payload.get('record', {}).get('model_id', model)
                    models[payload.get('record', {}).get('command_id')] = model
            if session_project is None and project != 'unknown':
                session_project = project
            text = sessions.read_assistant(record)
            if not text or not _has_report(text):
                continue
            timestamp = (datetime.fromtimestamp(record['recorded_at'] / 1_000_000, UTC).isoformat()
                         if agent == 'muse' else turns.get(current_turn) if agent == 'grok' else record.get('timestamp'))
            if not timestamp:
                raise ValueError(f'Cannot date assistant report in {path}; its source log is preserved.')
            yield {'agent': agent, 'session': session, 'project': project, 'model': record.get('model_id') or models.get(payload.get('run_id'), model),
                   'timestamp': timestamp, 'source': str(path), 'session_project': session_project or project}, text


def _log_project(path: Path, archive: Path) -> Path:
    try:
        checkout = json.loads(path.read_text(encoding='utf-8'))
    except ValueError as error:
        raise ValueError(f'Cannot read checkout path in {path}: {error}') from error
    if not isinstance(checkout, str) or not Path(checkout).is_absolute():
        raise ValueError(f'Invalid checkout path in {path}')
    project = Path(checkout)
    if project_log_folder(archive, project) != path.parent:
        raise ValueError(f'Checkout {project} does not match the log folder in {path}')
    return project


def _log_blocks(archive: Path, known: Iterable[str], warnings: list[str]) -> Iterator[dict]:
    anchored: dict[Path, Path | None] = {}
    by_folder: dict[Path, Path] | None = None
    for path in sorted(archive.absolute().glob('*/*.build.log')):
        filename = _BUILD_LOG.fullmatch(path.name)
        if filename is None:
            continue
        review_id = None
        with path.open(encoding='utf-8') as log:
            for number, text in enumerate(log, 1):
                if not _LINE.match(text):
                    continue
                if path.parent not in anchored:
                    project_file = path.parent / 'project.json'
                    if project_file.is_file():
                        anchored[path.parent] = _log_project(project_file, archive)
                    else:
                        if by_folder is None:
                            roots = {main_checkout(name) for name in map(Path, set(known))
                                     if name.is_absolute() and name.is_dir()}
                            by_folder = {project_log_folder(archive, root): root for root in roots}
                        anchored[path.parent] = by_folder.get(path.parent)
                project = anchored[path.parent]
                if project is None:
                    warn(warnings, f'Cannot identify the checkout for report lines in {path}.')
                    break
                raw, _, time = text.rstrip('\n').rpartition(' time=')
                try:
                    timestamp = datetime.strptime(time, '%Y-%m-%dT%H:%M').replace(tzinfo=UTC).isoformat()
                except ValueError:
                    warn(warnings, f'{path}:{number}: report line has no valid time.')
                    continue
                block, = parse_blocks(raw)
                if block['build'] and block['build'] != filename[1]:
                    warn(warnings, f'{path}:{number}: report build does not match the filename.')
                    continue
                identity = json.dumps([str(path), number, timestamp, raw])
                key = hashlib.sha256(identity.encode()).hexdigest()
                if block['kind'] == 'onespec-score':
                    review_id = None if block['warning'] else key
                yield {**block, 'id': key, 'agent': 'unknown', 'session': str(path), 'project': str(project),
                       'model': block['fields'].get('model', 'unknown'), 'timestamp': timestamp,
                       'source': str(path), 'build_log': True, 'redo': int(filename[2] or 0), 'review_id': review_id}


def collect_blocks(segments: list[Segment], *, home: Path | None = None, record: Path | None = None,
                   write: bool = True) -> tuple[list[dict], list[str]]:
    home = Path.home() if home is None else home
    archive = archive_directory(home)
    record = archive / 'blocks.jsonl' if record is None else record
    warnings: list[str] = []
    found = {}
    for agent, path in agent_log_paths(home):
        for context, text in _messages(agent, path, warnings):
            for position, block in enumerate(parse_blocks(text)):
                identity = json.dumps([agent, context['session'], context['timestamp'], position, block['raw']])
                key = hashlib.sha256(identity.encode()).hexdigest()
                found[key] = {'id': key, **context, **block}
                if block['warning']:
                    warn(warnings, f'{path}: {block["warning"]}')
                if len(found) > _MAX_BLOCKS:
                    raise ValueError('Too many assistant reports to archive in one run; source logs are preserved.')
    known_projects = [segment.project for segment in segments]
    known_projects.extend(block['project'] for block in found.values())
    for block in _log_blocks(archive, known_projects, warnings):
        found[block['id']] = block
        if len(found) > _MAX_BLOCKS:
            raise ValueError('Too many reports to archive in one run; source logs are preserved.')
    archive_warnings: list[str] = []
    try:
        with locked_records(record, archive_warnings, write=write) as records:
            archived = {}
            for entry in records:
                if (any(not isinstance(entry.get(key), str) for key in ['id', 'timestamp', 'project', 'model', 'kind', 'raw'])
                        or entry.get('kind') not in _REQUIRED
                        or not isinstance(entry.get('fields'), dict) or not isinstance(entry.get('findings'), list)
                        or entry.get('warning') is not None and not isinstance(entry.get('warning'), str)):
                    raise ValueError(f'Unreadable report archive entry in {record}; preserve the archive and repair it.')
                archived[entry['id']] = entry
                if len(archived) > _MAX_BLOCKS:
                    raise ValueError(f'Report archive is too large to process: {record}')
            if archive_warnings:
                raise ValueError('; '.join(archive_warnings))
            if len(archived) > _MAX_BLOCKS or len(set(found) | set(archived)) > _MAX_BLOCKS:
                raise ValueError(f'Report archive is too large to process: {record}')
            for key, block in found.items():
                if key not in archived:
                    if write:
                        try:
                            append_record(record, block)
                        except (RuntimeError, OSError) as error:
                            raise RuntimeError(f'{error}. Earlier report blocks remain; retry collection.') from error
                    archived[key] = block
    except Timeout as error:
        raise ValueError(f'Report archive is busy: {record}; retry the command.') from error
    validated = [_validated({**block, **({'session_project': found[key]['session_project']}
                  if key in found and 'session_project' in found[key] else {})}) for key, block in archived.items()]
    try:
        projects = ReportProjects([segment.project for segment in segments if segment.skill] +
                                  [project for block in validated for project in
                                   (block['project'], block.get('session_project', block['project']))])
        attributed = []
        for block in validated:
            if block.get('warning'):
                warn(warnings, f'{block["source"]}: {block["warning"]}')
            elif block.get('build') and not block.get('build_log'):
                block = {**block, 'project': projects.resolve(block['project'],
                         block.get('session_project', block['project']), block['build'], warnings)}
            attributed.append(block)
    except (RuntimeError, ValueError, OSError) as error:
        raise ValueError(f'{error}. Archived report blocks remain in {record}; correct the project attribution and retry.') from error
    return sorted(attributed, key=lambda entry: entry['timestamp']), list(dict.fromkeys(warnings))



def _project_defines(project: str, build: str) -> tuple[str, bool]:
    directory = Path(project)
    if not directory.is_dir():
        return project, False
    root = next((parent for parent in (directory, *directory.parents) if (parent / '.git').exists()), None)
    if root is None:
        return project, False
    _, spec, _ = planned(root, build)
    return str(root), spec is not None


_SEVERITY_WEIGHTS = {'high': 1.0, 'medium': 0.3, 'low': 0.1}


def _approved_promise(report: dict, goal_lines: dict[str, int], warnings: list[str]) -> dict[str, int]:
    """The promise per goal: the approved patch tags, or the goal lines for a build with no tagged patches."""
    root = Path(report['project'])
    if not root.is_dir():
        return goal_lines
    try:
        tagged = approved_goal_points(root, report['build'])
    except (RuntimeError, ValueError, OSError) as error:
        warn(warnings, f'Patch tags unknown for {report["build"]}: {error}; the goal lines stay the promise.')
        return goal_lines
    if not tagged:
        return goal_lines
    if goal_lines and goal_lines != tagged:
        def show(points: dict[str, int]) -> str:
            return ', '.join(f'{goal} {value}' for goal, value in points.items())
        warn(warnings, f'{report["build"]} goal lines promise {show(goal_lines)} but its approved patch tags sum to '
                       f'{show(tagged)}; the report keeps the patch tags.')
    return tagged


def _goal_join(report: dict, matching: list[dict], start: float, warnings: list[str]) -> tuple[dict, dict, int]:
    ordered = sorted(matching, key=lambda block: stamp(block['timestamp']))
    promised: dict[str, int] = {}
    for block in ordered:
        if block['kind'] == 'onespec-goal' and stamp(block['timestamp']) < start:
            promised[block['fields']['goal']] = block['fields']['points']
    promised = _approved_promise(report, dict(sorted(promised.items(), key=lambda item: int(item[0][1:]))), warnings)
    delivered: dict[str, dict] = {}
    for block in ordered:
        if block['kind'] == 'onespec-delivery':
            delivered[block['fields']['goal']] = block['fields']
    per_goal: list[dict] = []
    unjudged: list[str] = []
    earned_total = 0
    for goal in sorted(promised):
        line = delivered.get(goal)
        if line is None:
            per_goal.append({'goal': goal, 'promised': promised[goal], 'earned': None, 'result': None})
            unjudged.append(goal)
            continue
        earned = line['earned']
        if earned > promised[goal]:
            warn(warnings, f'Delivery for {goal} in {report["build"]} earns {earned} over {promised[goal]} '
                           'promised; counted as the promise.')
            earned = promised[goal]
        earned_total += earned
        per_goal.append({'goal': goal, 'promised': promised[goal], 'earned': earned, 'result': line['result']})
    judged = [goal for goal in promised if goal in delivered]
    total_promised = sum(promised.values())
    delivery = 100 * earned_total / total_promised if judged and total_promised else None
    added = [{'goal': goal, 'earned': delivered[goal]['earned'], 'result': delivered[goal]['result']}
             for goal in sorted(delivered) if goal not in promised]
    return {'per_goal': per_goal, 'delivery_percent': delivery, 'added_scope': added,
            'unjudged': unjudged}, promised, earned_total


def _fix_join(report: dict, matching: list[dict], promised: dict[str, int], warnings: list[str]) -> dict:
    metrics = report.get('metrics') or {}
    planned_patches = metrics.get('planned_patches') or []
    ref = f'onespec-redo/{report["build"]}-{report["redo"]}' if report.get('redo') else None
    try:
        by_patch = patch_points(Path(report['project']), report['build'], ref=ref)
    except (RuntimeError, ValueError, OSError) as error:
        warn(warnings, f'Fix floors unknown for {report["build"]}: cannot read patch tags: {error}')
        by_patch = {}
    base_total = sum(promised.values()) or sum(by_patch.values())
    # A later line with the same patch and note corrects the earlier one instead of adding to it.
    latest: dict[tuple[str | None, str], dict] = {}
    for block in sorted((entry for entry in matching if entry['kind'] == 'onespec-fix'),
                        key=lambda entry: stamp(entry['timestamp'])):
        latest[block['fields'].get('patch'), block['fields']['note']] = block['fields']
    fixes: list[dict] = []
    totals = {'builder': 0.0, 'planning': 0.0}
    for fields in latest.values():
        charged = fields['points']
        patch = fields.get('patch')
        floor = by_patch.get(patch) if patch else None
        if floor is None and planned_patches and base_total:
            floor = base_total / len(planned_patches)
        counted = max(float(charged), float(floor)) if floor is not None else float(charged)
        if floor is not None and charged < floor:
            warn(warnings, f'Fix charge {charged} for {report["build"]} is below the floor {floor:g}; '
                           'counted as the floor.')
        cause = fields.get('cause', 'builder')
        fixes.append({'patch': patch, 'cause': cause, 'charged': charged, 'floor': floor, 'points': counted})
        totals[cause] += counted
    return {'fixes': fixes, 'points': totals['builder'], 'planning_points': totals['planning']}


def _impact_join(reviews: list[dict]) -> dict:
    """Weigh the findings of the latest review that ran the checklist, the scope compare uses."""
    ran = sorted((review for review in reviews if review.get('checklist') == 'ran'),
                 key=lambda review: stamp(review['timestamp']))
    if not ran:
        return {'rubric': 1, 'builder': None, 'planning': None, 'builder_counts': None, 'planning_counts': None}
    seen: dict[tuple[str, str], dict] = {}
    for fields in ran[-1]['findings']:
        seen.setdefault((fields['check'], fields['location']), fields)
    builder_counts = dict.fromkeys(_SEVERITY_WEIGHTS, 0)
    planning_counts = dict.fromkeys(_SEVERITY_WEIGHTS, 0)
    for fields in seen.values():
        counts = planning_counts if fields['check'] == 'planning' else builder_counts
        counts[fields['severity']] += 1
    score = lambda counts: sum(_SEVERITY_WEIGHTS[severity] * count for severity, count in counts.items())
    return {'rubric': 1, 'builder': score(builder_counts), 'planning': score(planning_counts),
            'builder_counts': builder_counts, 'planning_counts': planning_counts}


def join_blocks(report: dict, blocks: list[dict]) -> dict:
    warnings = list(report.get('warnings', []))
    matching = []
    projects: dict[tuple[str, str], tuple[str, bool]] = {}
    redo = report.get('redo', 0)
    for block in blocks:
        project = block['project']
        build = block.get('build')
        block_redo = block.get('redo', 0)
        if block_redo != redo and not (redo and not block_redo and block['kind'] in ('onespec-plan', 'onespec-goal')):
            continue
        if build == report['build'] and not block.get('build_log'):
            for candidate in (project, block.get('session_project', project)):
                key = candidate, build
                if key not in projects:
                    projects[key] = _project_defines(*key)
                root, defines = projects[key]
                if defines:
                    project = root
                    break
        if project != report['project']:
            continue
        validated = _validated(block)
        if validated['warning']:
            warn(warnings, f'{block["source"]}: {validated["warning"]}')
        elif validated['build'] == report['build']:
            matching.append(validated)
    plans = sorted((block for block in matching if block['kind'] == 'onespec-plan'), key=lambda block: stamp(block['timestamp']))
    starts = [value for value in [report.get('execution_started_at'), report.get('metrics', {}).get('first_patch_at')] if value is not None]
    start = min(starts, default=float('inf'))
    before = [block for block in plans if stamp(block['timestamp']) < start]
    complexity = before[-1]['complexity'] if before else None
    after = [block for block in plans if stamp(block['timestamp']) >= start]
    if any(block['complexity'] != complexity for block in after):
        complexity = None
        warn(warnings, 'Conflicting or late complexity reports after execution started; complexity is unknown.')
    reviews = []
    for block in matching:
        if block['kind'] not in ('onespec-score', 'onespec-checkpoint'):
            continue
        findings = [entry['fields'] for entry in matching if entry['kind'] == 'onespec-finding'
                    and _same_review(block, entry)]
        fields = block['fields']
        assessment = {'timestamp':block['timestamp'], 'host_model':block['model'], **fields,
                      'findings':[*block['findings'], *findings]}
        if 'blocked_live_steps' in fields:
            denominator = fields['planned_patches']
            assessment['blocked_live_steps_percent'] = (100 * fields['blocked_live_steps'] / denominator
                                                       if isinstance(denominator, int) and denominator > 0 else None)
        reviews.append(assessment)
    goals, promised, earned_total = _goal_join(report, matching, start, warnings)
    fix_cost = _fix_join(report, matching, promised, warnings)
    net_delivery = earned_total - fix_cost['points'] if goals['delivery_percent'] is not None else None
    return {**report, 'complexity': complexity, 'review': reviews or None,
            'goals': goals, 'fix_cost': {**fix_cost, 'net_delivery': net_delivery},
            'defect_impact': _impact_join(reviews), 'warnings': warnings}


def _same_review(score: dict, finding: dict) -> bool:
    if score.get('build_log'):
        return score['kind'] == 'onespec-score' and score['id'] == finding.get('review_id')
    return (finding.get('session'), finding['timestamp']) == (score.get('session'), score['timestamp'])
