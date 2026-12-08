"""Report observed subscription quota and provisional API-price value."""

import itertools
import math
from collections import defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

from onespec.archive import iter_records
from onespec.build_usage import BuildUsage, stamp
from onespec.config import read_config, subscription_fees
from onespec.costs import PriceOverride, build_cost
from onespec.usage import Usage

_AGENTS = ('claude', 'codex', 'muse', 'grok')
_MAX_READINGS = 100_000
_MONTHLY_WEEKS = 30 / 7


@dataclass(frozen=True)
class _Point:
    timestamp: float
    percent: float
    reset: str


def load_subscriptions(path: Path | None = None) -> dict[str, float]:
    location, data = read_config(path)
    return subscription_fees(data, location)


def read_readings(path: Path, *, warn: Callable[[str], None]) -> list[dict]:
    readings = []
    warnings: list[str] = []
    try:
        for record in iter_records(path, warnings):
            agent, observed_at = record.get('agent'), record.get('observed_at')
            if not isinstance(agent, str) or not agent or not isinstance(observed_at, str):
                raise ValueError('quota record must name an agent and observation time')
            stamp(observed_at)
            if record.get('status') == 'error':
                detail = record.get('error')
                if not isinstance(detail, str) or not detail:
                    raise ValueError('failed quota sample must describe the error')
                warn(f'Warning: quota sample failed for {agent} at {observed_at}: {detail}')
                continue
            if record.get('status') != 'reading':
                raise ValueError('quota record must contain a reading or a failed sample')
            if not isinstance(record['plan'], str) or not isinstance(record['windows'], list) or not record['windows']:
                raise ValueError('quota reading must name a plan and windows')
            names = set()
            for window in record['windows']:
                percent = window['used_percent']
                if (not isinstance(window['name'], str) or window['name'] in names
                        or type(percent) not in (int, float) or not math.isfinite(percent) or percent < 0):
                    raise ValueError('quota window must have a unique name and non-negative percentage')
                stamp(window['resets_at'])
                names.add(window['name'])
            if len(readings) == _MAX_READINGS:
                raise ValueError('too many quota readings to process')
            readings.append(record)
        if warnings:
            raise ValueError('; '.join(warnings))
    except (OSError, KeyError, TypeError, ValueError) as error:
        raise ValueError(f'Cannot read quota archive {path}: {error}; preserve the archive and repair the record.') from error
    return sorted(readings, key=lambda r: stamp(r['observed_at']))


def _points(readings: Sequence[dict]) -> dict[tuple[str, str], list[_Point]]:
    points: dict[tuple[str, str], list[_Point]] = defaultdict(list)
    for reading in sorted(readings, key=lambda r: stamp(r['observed_at'])):
        for window in reading['windows']:
            points[reading['agent'], window['name']].append(
                _Point(stamp(reading['observed_at']), window['used_percent'], window['resets_at']))
    return points


def _reset(before: _Point, after: _Point) -> bool:
    return stamp(before.reset) != stamp(after.reset) or after.percent < before.percent


def subscription_values(readings: Sequence[dict], groups: Sequence[BuildUsage], fees: Mapping[str, float],
                        prices: Mapping[str, PriceOverride], *, usage_rows: Sequence[Usage] | None = None) -> dict[str, dict]:
    points = _points(readings)
    rows = defaultdict(list)
    context = list(usage_rows) if usage_rows is not None else [row for group in groups for row in group.usage]
    for row in context:
        rows[row.agent].append(row)
    values = {}
    for agent in sorted(set(_AGENTS) | set(fees) | {r['agent'] for r in readings}):
        cost = percent = 0.0
        intervals = 0
        unknown = False
        sources = set()
        for before, after in zip(points.get((agent, 'weekly'), []), points.get((agent, 'weekly'), [])[1:]):
            if _reset(before, after) or after.percent - before.percent < 1:
                continue
            interval_rows = [row for row in rows[agent] if row.timestamp != 'unknown'
                             and before.timestamp < stamp(row.timestamp) <= after.timestamp]
            interval_cost = build_cost(interval_rows, prices)
            unknown |= bool(interval_cost['unknown_models'])
            sources.update(source for model in interval_cost['models'].values() for source in model['sources'])
            cost += interval_cost['known_usd']
            percent += after.percent - before.percent
            intervals += 1
        value = cost / percent * 100 * _MONTHLY_WEEKS / fees[agent] if agent in fees and intervals and not unknown and cost > 0 else None
        values[agent] = {'provisional': value, 'intervals': intervals, 'cost_sources': sorted(sources)}
    return values


def effective_agent_cost(agent: str, api_cost: float | None, subscriptions: Mapping[str, float],
                        values: Mapping[str, dict]) -> float | None:
    value = values.get(agent, {}).get('provisional') if agent in subscriptions else 1
    if value is None or value <= 0 or api_cost is None:
        return None
    return api_cost / value


def quota_reports(readings: Sequence[dict], groups: Sequence[BuildUsage], fees: Mapping[str, float],
                  prices: Mapping[str, PriceOverride], *, usage_rows: Sequence[Usage] | None = None) -> list[dict]:
    points = _points(readings)
    values = subscription_values(readings, groups, fees, prices, usage_rows=usage_rows)
    latest = {r['agent']: r for r in sorted(readings, key=lambda r: stamp(r['observed_at']))}
    reports = [{'kind': 'subscription', 'agent': agent, 'plan': latest.get(agent, {}).get('plan', 'unknown'),
                'observed_at': latest.get(agent, {}).get('observed_at'),
                'windows': latest.get(agent, {}).get('windows', []), 'value': values[agent]}
               for agent in values]
    for group in groups:
        agents = sorted({identity['agent'] for identity in group.executors})
        for agent in agents:
            stamps = [stamp(row.timestamp) for row in group.usage if row.agent == agent and row.timestamp != 'unknown']
            windows = []
            for name in sorted({name for owner, name in points if owner == agent} or {'weekly'}):
                samples = points.get((agent, name), [])
                before = [p for p in samples if stamps and p.timestamp <= min(stamps)]
                after = [p for p in samples if stamps and p.timestamp >= max(stamps)]
                status, used = 'unknown', None
                if before and after:
                    left, right = before[-1], after[0]
                    bracket = [left, *[p for p in samples if left.timestamp < p.timestamp < right.timestamp], right]
                    if any(_reset(a, b) for a, b in itertools.pairwise(bracket)):
                        status = 'reset'
                    else:
                        status, used = 'known', right.percent - left.percent
                windows.append({'name': name, 'used_percent': used, 'status': status})
            reports.append({'kind': 'build', 'project': group.project, 'build': group.build,
                            'redo': group.redo, 'agent': agent, 'windows': windows})
    return reports
