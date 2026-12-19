"""Report each goal's progress and the overall completeness of a change spec."""

import re
from dataclasses import dataclass, field
from pathlib import Path

from onespec.build_sections import GOAL_TAG, build_sections, section_lines
from onespec.dispatch import build_log_path
from onespec.report_blocks import parse_blocks

_GOAL = re.compile(r'^\s*[-*+]\s+\(G([0-9]+)=([0-9]+)\)')
_ITEM = re.compile(r'^\s*[-*+]\s+(' + GOAL_TAG + ')')
_LOG = re.compile(r'(?m)^\*\*Builder log\.\*\*[ \t]*(?:\n[ \t]*)?`([^`]+)`')
_ADJUSTMENT = 'adjustment points: counted as none until the specs define their written form'


@dataclass
class Progress:
    declared: list[int]
    items: dict[int, int]
    earned: dict[int, int]
    warnings: list[str] = field(default_factory=list)


def _points(tag: str) -> dict[int, int]:
    return {int(goal): int(points) for goal, points in re.findall(r'G([0-9]+)\+([0-9]+)', tag)}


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
    return result


def _line(label: str, earned: int, items: int) -> str:
    return f'{label} {earned}/{items} ({round(100 * earned / items)}%)'


def format_progress(progress: Progress) -> list[str]:
    goals = sorted({*progress.declared, *progress.items})
    lines = [_line(f'G{goal}', progress.earned.get(goal, 0), progress.items[goal]) if progress.items.get(goal)
             else f'G{goal} no items' for goal in goals]
    items = sum(progress.items.values())
    lines.append(_line('overall', sum(progress.earned.values()), items) if items else 'overall no items')
    return [*lines, _ADJUSTMENT, *(f'warning: {warning}' for warning in progress.warnings)]
