"""Summarize completed build costs by Builder combination."""

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field

from onespec.costs import unpriced_free_models
from onespec.ledger import normalize_build_report
from onespec.quota import effective_agent_cost

_FINDINGS = tuple(f'{kind}_{severity}' for kind in ('core', 'project') for severity in ('high', 'medium', 'low'))

HEADER = ('builder', 'builds', 'accepted_patches', 'known_usd', 'known_usd_per_accepted_patch',
          'unpriced_builds', 'committed_patch_builds', 'cost_sources', 'first_run_passes', 'scored_builds',
          'unscored_builds', 'mean_blocked_live_steps_percent', 'failed_review_answers', 'mean_drift_percent',
          'review_fix_lines_added', 'review_fix_lines_removed', 'checklist_builds', *_FINDINGS,
          'mean_rewrite_percent', 'effective_usd_per_accepted_patch',
          'mean_delivery_percent', 'delivery_builds', 'mean_fix_share_percent', 'fix_builds',
          'mean_builder_defect_impact', 'defect_builds')

DIFFICULTY_HEADER = ('difficulty', 'builds', 'mean_delivery_percent', 'delivery_builds',
                     'mean_fix_share_percent', 'fix_builds', 'mean_builder_defect_impact', 'defect_builds')


@dataclass
class Comparison:
    builder: str
    builds: int = 0
    accepted_patches: int = 0
    unpriced_builds: int = 0
    committed_patch_builds: int = 0
    known_usd: float = 0

    sources: set[str] = field(default_factory=set)
    first_run_passes: int = 0
    scored_builds: int = 0
    blocked: list[float] = field(default_factory=list)
    answers: list[int] = field(default_factory=list)
    drift: list[float] = field(default_factory=list)
    fix_added: list[int] = field(default_factory=list)
    fix_removed: list[int] = field(default_factory=list)
    checklist_builds: int = 0
    findings: dict[str, int] = field(default_factory=lambda: dict.fromkeys(_FINDINGS, 0))
    rewrite_percents: list[float] = field(default_factory=list)
    effective_usd: float = 0
    unknown_effective: bool = False
    deliveries: list[float] = field(default_factory=list)
    fix_shares: list[float] = field(default_factory=list)
    defect_impacts: list[float] = field(default_factory=list)

    def row(self) -> tuple[str, ...]:
        known = self.known_usd
        per_patch = f'{known / self.accepted_patches:.6f}' if self.accepted_patches else 'unknown'
        return (self.builder, str(self.builds), str(self.accepted_patches), f'{known:.6f}', per_patch,
                str(self.unpriced_builds), str(self.committed_patch_builds), ','.join(sorted(self.sources)) or 'unknown',
                str(self.first_run_passes), str(self.scored_builds), str(self.builds - self.scored_builds),
                _mean(self.blocked), str(sum(self.answers)) if self.answers else 'unknown', _mean(self.drift),
                str(sum(self.fix_added)) if self.fix_added else 'unknown',
                str(sum(self.fix_removed)) if self.fix_removed else 'unknown', str(self.checklist_builds),
                *(str(self.findings[key]) if self.checklist_builds else 'unknown' for key in _FINDINGS),
                _mean(self.rewrite_percents),
                f'{self.effective_usd / self.accepted_patches:.6f}'
                if self.accepted_patches and not self.unknown_effective else 'unknown',
                _mean(self.deliveries), str(len(self.deliveries)),
                _mean(self.fix_shares), str(len(self.fix_shares)),
                _mean(self.defect_impacts), str(len(self.defect_impacts)))


def _mean(values: list[float]) -> str:
    return f'{math.fsum(values) / len(values):.6f}' if values else 'unknown'


def _effective_cost(report: dict, subscriptions: Mapping[str, float], values: Mapping[str, dict]) -> float | None:
    review = (report.get('review_cost') or {}).get('usd')
    if review is None:
        return None
    costs = report.get('execution_agent_costs')
    if costs is None:
        # Frozen reports only know the combined review amount. A common rate lets us remove it exactly.
        costs = report.get('agent_costs')
        if not costs:
            return None
        if review:
            weights = {effective_agent_cost(agent, 1, subscriptions, values) for agent in costs}
            amounts = [cost['usd'] for cost in costs.values()]
            if len(weights) != 1 or None in weights or None in amounts:
                return None
            weight = next(iter(weights))
            return (math.fsum(amounts) - review) * weight + review
    total = review
    for agent, cost in costs.items():
        effective = effective_agent_cost(agent, cost['usd'], subscriptions, values)
        if effective is None:
            return None
        total += effective
    return total


def _quality(group: Comparison, report: dict) -> None:
    assessments = report.get('review') or []
    scores = [score for score in assessments if score.get('acceptance') in ('pass', 'fail')]
    if scores:
        group.scored_builds += 1
        group.first_run_passes += scores[0]['acceptance'] == 'pass'
        blocked = scores[0].get('blocked_live_steps_percent')
        if blocked is not None:
            group.blocked.append(blocked)
    checkpoints = [score['failed_review_answers'] for score in assessments if 'failed_review_answers' in score]
    if checkpoints:
        group.answers.append(checkpoints[-1])
    checklists = [score for score in scores if score.get('checklist') == 'ran']
    if checklists:
        group.checklist_builds += 1
        for key in _FINDINGS:
            group.findings[key] += checklists[-1][key]
    metrics = report['metrics']
    if metrics.get('drift_percent') is not None:
        group.drift.append(metrics['drift_percent'])
    fixes = metrics.get('review_fixes') or {}
    if 'added' in fixes and 'removed' in fixes:
        group.fix_added.append(fixes['added'])
        group.fix_removed.append(fixes['removed'])
    rewrite = metrics.get('rewrite') or {}
    percent = rewrite.get('percent') if isinstance(rewrite, dict) else None
    if percent is not None and type(percent) in (int, float) and math.isfinite(percent):
        group.rewrite_percents.append(float(percent))


def _accumulate_goal_metrics(lists: tuple[list[float], list[float], list[float]], report: dict) -> None:
    deliveries, fix_shares, defect_impacts = lists
    goals = report.get('goals') or {}
    delivery = goals.get('delivery_percent')
    if delivery is not None:
        deliveries.append(float(delivery))
    promised = sum(entry.get('promised') or 0 for entry in goals.get('per_goal') or [])
    fix = report.get('fix_cost') or {}
    if delivery is not None and promised and isinstance(fix.get('points'), (int, float)):
        fix_shares.append(100 * float(fix['points']) / promised)
    assessments = report.get('review') or []
    checklists = [score for score in assessments if score.get('checklist') == 'ran']
    impact = report.get('defect_impact') or {}
    if checklists and isinstance(impact.get('builder'), (int, float)):
        defect_impacts.append(float(impact['builder']))


@dataclass
class DifficultyComparison:
    difficulty: str
    builds: int = 0
    deliveries: list[float] = field(default_factory=list)
    fix_shares: list[float] = field(default_factory=list)
    defect_impacts: list[float] = field(default_factory=list)

    def row(self) -> tuple[str, ...]:
        return (self.difficulty, str(self.builds),
                _mean(self.deliveries), str(len(self.deliveries)),
                _mean(self.fix_shares), str(len(self.fix_shares)),
                _mean(self.defect_impacts), str(len(self.defect_impacts)))


def _band(score: int) -> str:
    return '1-3' if score <= 3 else '4-6' if score <= 6 else '7-10'


def compare_difficulty(reports: Iterable[dict]) -> list[DifficultyComparison]:
    """Group builds by difficulty band and average their goal metrics."""
    groups: dict[str, DifficultyComparison] = {}
    for report in reports:
        complexity = report.get('complexity')
        if not isinstance(complexity, dict):
            continue
        try:
            volume, algorithmic, architectural, external = (complexity[key] for key in
                ('volume', 'algorithmic', 'architectural', 'external_systems'))
        except KeyError:
            continue
        if (any(type(value) is not int or not 1 <= value <= 10 for value in (volume, algorithmic, architectural))
                or type(external) is not int or external < 0):
            continue
        name = f'{_band(volume)}/{_band(algorithmic)}/{_band(architectural)} external={external}'
        group = groups.setdefault(name, DifficultyComparison(name))
        group.builds += 1
        _accumulate_goal_metrics((group.deliveries, group.fix_shares, group.defect_impacts), report)
    return sorted(groups.values(), key=lambda group: (-group.builds, group.difficulty))


def compare_builders(reports: Iterable[dict], *, subscriptions: Mapping[str, float] | None = None,
                     values: Mapping[str, dict] | None = None) -> list[Comparison]:
    groups: dict[str, Comparison] = {}
    for report in reports:
        try:
            report = normalize_build_report(report)
            cost, metrics, executors = report['cost'], report['metrics'], report['executors']
            known, unknown = cost['known_usd'], cost['unknown_models']
            if type(known) not in (int, float) or not math.isfinite(known) or known < 0:
                raise ValueError('known USD must be a finite non-negative number')
            if not isinstance(unknown, list) or any(not isinstance(model, str) for model in unknown):
                raise ValueError('unpriced models must be a list of model names')
            planned = metrics['planned_patches']
            patches = planned or metrics['committed_patches']
            if not isinstance(patches, list) or any(not isinstance(patch, str) for patch in patches):
                raise ValueError('accepted patches require planned or committed patch records')
            if not isinstance(executors, list) or not executors:
                raise ValueError('Builder identities are missing')
            legacy_unpriced = unpriced_free_models(unknown)
            identities = set()
            for executor in executors:
                agent, model, effort = (executor[key] for key in ('agent', 'model', 'effort'))
                if any(not isinstance(value, str) or not value or any(c in value for c in '\t\r\n')
                       for value in (agent, model, effort)):
                    raise ValueError('Builder agent, model and effort must be names')
                if model not in legacy_unpriced:
                    identities.add(f'{agent}:{model}/{effort}')
            builder = ' + '.join(sorted(identities))
            if not builder:
                raise ValueError('no Builder identity remains after excluding unpriced review helpers')
        except (KeyError, TypeError, ValueError) as error:
            raise ValueError(f'Cannot compare build {report.get("build", "unknown")} '
                             f'in {report.get("project", "unknown")}: {error}') from error
        group = groups.setdefault(builder, Comparison(builder))
        group.builds += 1
        group.accepted_patches += len(patches)
        group.known_usd += known
        group.unpriced_builds += bool(unknown)
        group.committed_patch_builds += not planned
        group.sources.update(source for model in cost.get('models', {}).values() for source in model['sources'])
        _quality(group, report)
        _accumulate_goal_metrics((group.deliveries, group.fix_shares, group.defect_impacts), report)
        effective = _effective_cost(report, subscriptions or {}, values or {})
        if effective is None:
            group.unknown_effective = True
        else:
            group.effective_usd += effective
    return sorted(groups.values(), key=lambda group: (-group.builds, group.builder))
