"""Report each goal's progress and the overall completeness of a change spec."""

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from onespec.build_sections import GOAL_TAG, build_sections, section_lines
from onespec.dispatch import build_log_path
from onespec.report_blocks import parse_blocks

_GOAL = re.compile(r'^\s*[-*+]\s+\(G([0-9]+)=([0-9]+)\)')
_ITEM = re.compile(r'^\s*[-*+]\s+(' + GOAL_TAG + ')')
_LOG = re.compile(r'(?m)^\*\*Builder log\.\*\*[ \t]*(?:\n[ \t]*)?`([^`]+)`')
_ADJUSTMENT = re.compile(GOAL_TAG + r' ([0-9]{4}-[0-9]{2}-[0-9]{2}): \S')


@dataclass
class Progress:
    declared: list[int]
    items: dict[int, int]
    earned: dict[int, int]
    adjustments: dict[int, int] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)


def _points(tag: str) -> dict[int, int]:
    return {int(goal): int(points) for goal, points in re.findall(r'G([0-9]+)\+([0-9]+)', tag)}


def _is_dated_adjustment(text: str) -> bool:
    match = _ADJUSTMENT.match(text)
    if match is None:
        return False
    try:
        date.fromisoformat(match[1])
    except ValueError:
        return False
    return True


def _deliveries(log: Path, build: str, warnings: list[str]) -> dict[int, int] | None:
    """The latest earned points per goal from the build's delivery lines, or None when it has none."""
    try:
        text = log.read_text(encoding='utf-8')
    except FileNotFoundError:
        return None
    earned: dict[int, int] = {}
    found = False
    for line in text.splitlines():
        if not line.startswith('onespec-delivery '):
            continue
        # The report command appends ` time=<minute>` to each line it writes to the log.
        raw, separator, _ = line.rpartition(' time=')
        for block in parse_blocks(raw if separator else line):
            if block['build'] != build:
                continue
            if block['warning']:
                warnings.append(block['warning'])
                continue
            found = True
            earned[int(block['fields']['goal'][1:])] = block['fields']['earned']
    return earned if found else None


def spec_progress(spec: Path) -> Progress:
    text = spec.read_text(encoding='utf-8')
    result = Progress([], {}, {})
    for line in section_lines(text, spec, 'Goals'):
        if match := _GOAL.match(line):
            result.declared.append(int(match[1]))
        elif match := _ITEM.match(line):
            text_after_marker = line[match.start(1):].rstrip()
            if not _is_dated_adjustment(text_after_marker):
                result.warnings.append(f'Adjustment "{text_after_marker}" is not counted: '
                                       'write it as (G<n>+<points>) <YYYY-MM-DD>: <reason>.')
                continue
            for goal, points in _points(match[1]).items():
                result.adjustments[goal] = result.adjustments.get(goal, 0) + points
    for section in build_sections(text, spec):
        tags: dict[int, int] = {}
        for patch in section.patches:
            for goal, points in patch.goals.items():
                tags[goal] = tags.get(goal, 0) + points
        declared = _LOG.search(section.body)
        log = Path(declared[1]).expanduser() if declared else build_log_path(spec.resolve().parent, section.build)
        delivered = _deliveries(log, section.build, result.warnings)
        if delivered is None:
            if (section.status or '').startswith('implemented'):
                result.warnings.append(f'{section.build} is implemented but its log has no onespec-delivery line; '
                                       'its patch tags count as unearned.')
            counted = tags
        else:
            # A reviewed build counts what it earned, never above its patch tags for that goal.
            counted = {goal: min(points, tags[goal]) if goal in tags else points for goal, points in delivered.items()}
            for goal, points in counted.items():
                result.earned[goal] = result.earned.get(goal, 0) + points
        for goal, points in counted.items():
            result.items[goal] = result.items.get(goal, 0) + points
    for line in section_lines(text, spec, 'Backlog'):
        if match := _ITEM.match(line):
            for goal, points in _points(match[1]).items():
                result.items[goal] = result.items.get(goal, 0) + points
    for goal in sorted(set(result.items) - set(result.declared)):
        result.warnings.append(f'G{goal} has items but the Goals section declares no G{goal}.')
    for goal in sorted(goal for goal in result.adjustments if not result.items.get(goal)):
        result.warnings.append(f'G{goal} has adjustment points but no items, so they do not weigh in the overall progress.')
    return result


def _overall(progress: Progress) -> str:
    """Weigh each goal's progress by its item points plus its adjustment points."""
    items = sum(progress.items.values())
    if not items:
        return 'overall no items'
    earned = sum(progress.earned.values())
    adjusted = {goal: points for goal, points in sorted(progress.adjustments.items()) if progress.items.get(goal)}
    if not adjusted:
        return _line('overall', earned, items)
    weights = {goal: points + adjusted.get(goal, 0) for goal, points in progress.items.items() if points}
    weighted = sum(weight * progress.earned.get(goal, 0) / progress.items[goal] for goal, weight in weights.items())
    tags = ','.join(f'G{goal}+{points}' for goal, points in adjusted.items())
    return f'overall {earned}/{items} ({round(100 * weighted / sum(weights.values()))}% with adjustment points {tags})'


def _line(label: str, earned: int, items: int) -> str:
    return f'{label} {earned}/{items} ({round(100 * earned / items)}%)'


def format_progress(progress: Progress) -> list[str]:
    goals = sorted({*progress.declared, *progress.items})
    lines = [_line(f'G{goal}', progress.earned.get(goal, 0), progress.items[goal]) if progress.items.get(goal)
             else f'G{goal} no items' for goal in goals]
    return [*lines, _overall(progress), *(f'warning: {warning}' for warning in progress.warnings)]
