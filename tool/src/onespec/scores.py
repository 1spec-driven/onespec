"""Compare fields across distinct archived review and complexity reports."""

import json
from collections import defaultdict
from pathlib import Path

from onespec.archive import iter_records, warn
from onespec.build_usage import stamp
from onespec.report_blocks import ReportProjects, parse_blocks

_MAX_REPORTS = 10_000
HEADER = ('build', 'label', 'field', 'values', 'agreement')


def score_rows(path: Path) -> tuple[list[tuple[str, ...]], list[str]]:
    if not path.exists():
        raise ValueError('No report archive exists; run onespec tele collect first.')
    archive_warnings: list[str] = []
    warnings: list[str] = []
    groups: dict[tuple[str, str], dict[str, list[tuple[float, dict]]]] = defaultdict(lambda: defaultdict(list))
    distinct: dict[tuple[str, str, float, str], tuple[float, str, dict]] = {}
    entries = []
    for count, entry in enumerate(iter_records(path, archive_warnings), 1):
        if count > _MAX_REPORTS:
            raise ValueError(f'Report archive is too large to process: {path}')
        entries.append(entry)
    if archive_warnings:
        raise ValueError('; '.join(archive_warnings))
    projects = ReportProjects(project for entry in entries for project in
                              (entry.get('project'), entry.get('session_project')) if isinstance(project, str))
    for entry in entries:
        if entry.get('kind') not in ('onespec-score', 'onespec-plan'):
            continue
        try:
            project, raw = entry['project'], entry['raw']
            if not isinstance(project, str) or not project or not isinstance(raw, str):
                raise ValueError('missing project or report text')
            timestamp = stamp(entry['timestamp'])
            parsed = parse_blocks(raw)
            if len(parsed) != 1:
                raise ValueError('expected one archived report')
            block = parsed[0]
            if block['warning']:
                warn(warnings, f'{path}: {block["warning"]}')
                continue
            build, label = block['build'], block['kind']
            if not entry.get('build_log'):
                project = projects.resolve(project, entry.get('session_project', project), build, warnings)
            # A copied message keeps its timestamp; a separate review printing the same line does not.
            identity = project, build, timestamp, raw
            if identity not in distinct:
                fields = dict(block['fields'])
                if label == 'onespec-score':
                    fields['model'] = entry['model']
                distinct[identity] = timestamp, label, fields
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f'Unreadable report entry in {path}: {error}') from error
    if archive_warnings:
        raise ValueError('; '.join(archive_warnings))
    for (project, build, _, _), (timestamp, label, fields) in distinct.items():
        groups[project, build][label].append((timestamp, fields))
    result = []
    for (_, build), labels in sorted(groups.items()):
        if len(labels['onespec-score']) < 2:
            continue
        for label, reports in sorted(labels.items()):
            assessments = [fields for _, fields in sorted(reports, key=lambda report: report[0])]
            for name in sorted(set().union(*(assessment.keys() for assessment in assessments)) - {'build'}):
                values = [assessment.get(name) for assessment in assessments]
                agreement = 'agree' if all(value == values[0] for value in values) else 'differ'
                result.append((build, label, name, json.dumps(values, ensure_ascii=False), agreement))
    return result, warnings
