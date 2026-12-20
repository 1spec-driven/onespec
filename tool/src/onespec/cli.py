from __future__ import annotations

import json
import sys
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from importlib.metadata import version
from importlib.util import find_spec
from pathlib import Path
from typing import Annotated

import cyclopts

from onespec import build as _build
from onespec.agents import get_sessions
from onespec.archive import append_record
from onespec.authoritems import main as author_gate_main
from onespec.build import (
    assemble_claude_plugin,
    built_skills_differ,
    bump_patch_version,
    load_all_skills,
    read_source_version,
    render_guide_diagrams,
    write_guide_diagrams,
)
from onespec.build_log import append_log_line, format_log_record
from onespec.build_usage import (
    BuildUsage,
    collect_segments,
    grok_usage,
    group_usage,
    open_sessions,
    stamp,
)
from onespec.compare import (
    DIFFICULTY_HEADER,
    HEADER,
    compare_builders,
    compare_difficulty,
)
from onespec.config import list_builder_programs, project_aliases, unknown_builder
from onespec.costs import (
    build_cost,
    costs_by_agent,
    load_prices,
    prices_digest,
    stale_price_notices,
)
from onespec.dispatch import build_log_path, skill_file
from onespec.dispatch import main as dispatch_main
from onespec.inspection import inspect_build
from onespec.launch import launch_hc
from onespec.ledger import build_completion, read_ledger
from onespec.meters import collect_meters
from onespec.metrics import GitCommandError, build_metrics, is_redo
from onespec.progress import format_progress, spec_progress
from onespec.publish import publish_release
from onespec.quota import (
    load_subscriptions,
    quota_reports,
    read_readings,
    subscription_values,
)
from onespec.redo import redo_annotations, start_redo
from onespec.refs import check_references
from onespec.report_blocks import collect_blocks, join_blocks, report_help, write_report
from onespec.runs import RETIRED_SKILL_NAMES, collect_runs, merge_record
from onespec.scores import HEADER as SCORE_HEADER
from onespec.scores import score_rows
from onespec.skill_install import install_skills, install_with_npx
from onespec.statusline import capture_statusline, read_input
from onespec.telemetry import (
    METER_LABEL,
    archive_directory,
    collect_health,
    configure_statusline,
    remove_launch_agent,
    remove_statusline,
    remove_systemd,
    setup_launch_agent,
    setup_systemd,
)
from onespec.telemetry_query import export_builds, schema_text, write_query
from onespec.usage import Usage, collect_usage, usage_identity
from onespec.usage_archive import archive_usage, read_usage


@dataclass(frozen=True)
class _BuildReports:
    reports: list[dict]
    warnings: list[str]
    usage_groups: list[BuildUsage]
    usage_rows: list[Usage]


app = cyclopts.App(name="onespec", help="OneSpec toolkit.")

gate = cyclopts.App(name="gate", help="List unanswered author items in a change spec.",
                    help_flags=[], version_flags=[], end_of_options_delimiter="")
app.command(gate)


@gate.default
def gate_command(*argv: Annotated[str, cyclopts.Parameter(allow_leading_hyphen=True)]) -> None:
    author_gate_main(argv, prog="onespec gate")


dispatch = cyclopts.App(name="dispatch", help="Dispatch a Builder or run a launcher or reviewer command.",
                        help_flags=[], version_flags=[], end_of_options_delimiter="")
app.command(dispatch)


@dispatch.default
def dispatch_command(*argv: Annotated[str, cyclopts.Parameter(allow_leading_hyphen=True)]) -> None:
    dispatch_main(argv, prog="onespec dispatch", skill_roots=_skill_roots())


def _skill_roots() -> tuple[Path, ...]:
    return Path.cwd() / ".agents/skills", Path.home() / ".agents/skills", _build.packaged_skills_dir()


skills = cyclopts.App(name="skills", help="Install the skills packaged with OneSpec.")
app.command(skills)


@skills.command(name="install")
def install_skill_command(*, npx: bool = False) -> None:
    """Install the packaged OneSpec skills for your user account."""
    try:
        source = _build.packaged_skills_dir()
        if npx:
            install_with_npx(source)
        else:
            install_skills(source)
    except (OSError, RuntimeError, ValueError) as error:
        print(f"onespec skills install: {error}", file=sys.stderr)
        raise SystemExit(1) from error


def _require_telemetry(**_arguments: object) -> None:
    if any(find_spec(package) is None for package in ("agentsview", "duckdb", "zstandard")):
        print("onespec tele: install onespec[telemetry] to use telemetry commands.", file=sys.stderr)
        raise SystemExit(1)
    try:
        warnings = collect_health(archive_directory() / 'collects.jsonl', now=datetime.now(UTC))
    except (RuntimeError, OSError) as error:
        warnings = [f'Cannot check telemetry collect history: {error}']
    for warning in warnings:
        print(f'onespec tele: warning: {warning}', file=sys.stderr)


tele = cyclopts.App(
    name="tele",
    help="Collect local OneSpec skill-run telemetry. Requires the onespec[telemetry] extra.",
    group_commands=cyclopts.Group("Commands", validator=_require_telemetry),
)
app.command(tele)

launcher = cyclopts.App(name="launch", help="Launch a Builder and confirm task delivery.")
app.command(launcher)

log = cyclopts.App(name="log", help="Locate and write Builder logs.")
app.command(log)


@log.command(name="path")
def log_path(build: str, *, redo: int = 0) -> None:
    """Print the Builder log path for this checkout."""
    try:
        print(build_log_path(Path.cwd(), build, redo, archive=archive_directory()))
    except (OSError, ValueError) as error:
        print(f'onespec log path: {error}', file=sys.stderr)
        raise SystemExit(1)


@log.command(name="write")
def log_write(build: str, *pairs: str, redo: int = 0) -> None:
    """Append one timestamped Builder log record from key=value arguments."""
    try:
        record = format_log_record(pairs)
        append_log_line(build_log_path(Path.cwd(), build, redo, archive=archive_directory()), record)
    except (OSError, ValueError) as error:
        print(f'onespec log write: {error}', file=sys.stderr)
        raise SystemExit(1)


@app.command(name="inspect")
def inspect_command(spec: Path, build: str, *, redo: int = 0) -> None:
    """Show a build's patch commits, acceptance head and tree, later diffs and terminals."""
    try:
        report = inspect_build(spec, build, redo)
    except (OSError, RuntimeError, ValueError) as error:
        print(f'onespec inspect: {error}', file=sys.stderr)
        raise SystemExit(1)
    print('\n'.join(report))


@app.command(name="progress")
def progress_command(spec: Path) -> None:
    """Show each goal's progress and the overall completeness of a change spec."""
    try:
        lines = format_progress(spec_progress(spec))
    except (OSError, RuntimeError, ValueError) as error:
        print(f'onespec progress: {error}', file=sys.stderr)
        raise SystemExit(1)
    print('\n'.join(lines))


@app.command(name='report', help_format='plaintext', help_epilogue=report_help())
def report_command(line: str, *, redo: int = 0) -> None:
    """Validate one Planner report line and append it to the build log."""
    try:
        write_report(Path.cwd(), archive_directory(), line, redo)
    except (OSError, ValueError) as error:
        print(f'onespec report: {error}', file=sys.stderr)
        raise SystemExit(1)


_HOME = Path.home()
_OPENCODE_SESSIONS = get_sessions("opencode")
_CLAUDE_DIR = _HOME / get_sessions("claude").directory
_CODEX_DIR = _HOME / get_sessions("codex").directory
_OPENCODE_DB = _HOME / _OPENCODE_SESSIONS.directory / _OPENCODE_SESSIONS.pattern
_GROK_DIR = _HOME / get_sessions("grok").directory
_MUSE_DIR = _HOME / get_sessions("muse").directory


@launcher.command(name="hc")
def launch_hc_command(
    *argv: Annotated[str, cyclopts.Parameter(allow_leading_hyphen=True)], name: str, cwd: Path,
) -> None:
    """Launch through hc with the Builder arguments followed by one literal task."""
    try:
        if len(argv) < 2:
            raise ValueError('Supply a Builder command followed by its task.')
        launch_hc(name, cwd, argv[:-1], argv[-1])
    except (OSError, RuntimeError, ValueError) as error:
        print(f'onespec launch hc: {error}', file=sys.stderr)
        raise SystemExit(1)
    print(f'Task delivery confirmed in terminal {name}.')


@app.command
def refs(root: Path = Path('.')) -> None:
    """Check local spec references in a Git project."""
    try:
        problems = check_references(root)
    except (GitCommandError, OSError, ValueError) as error:
        print(f'onespec refs: {error}', file=sys.stderr)
        raise SystemExit(1) from error
    if problems:
        print('\n'.join(map(str, problems)))
        raise SystemExit(1)


@app.command(default_parameter=cyclopts.Parameter(negative=()))
def build(
    *,
    output_dir: Annotated[
        Path,
        cyclopts.Parameter(name="--output-dir", help="Directory to build the plugin tree into."),
    ] = Path("build"),
    dry_run: Annotated[
        bool,
        cyclopts.Parameter(name="--dry-run", help="Print what would be written without writing."),
    ] = False,
    check: Annotated[
        bool,
        cyclopts.Parameter(name="--check", help="Report missing, extra or stale files without changing the output."),
    ] = False,
    no_version_bump: Annotated[
        bool,
        cyclopts.Parameter(name="--no-version-bump", help="Keep the workspace version even when the built skills changed."),
    ] = False,
    no_diagrams: Annotated[
        bool,
        cyclopts.Parameter(name="--no-diagrams", help="Skip rendering the user-guide diagrams."),
    ] = False,
) -> None:
    """Build OneSpec skills into a self-contained Claude Code plugin tree,
    installable with `/plugin marketplace add <output-dir>`.
    """
    try:
        _build.check_sources()
        skills = load_all_skills()
        version = read_source_version()
        _build.validate_skill_package(skills)
        if check:
            differences = _build.check_build(output_dir, skills=skills, version=version,
                                             package_versions=_build.plan_package_versions(version))
            if differences:
                print("\n".join(differences), file=sys.stderr)
                raise SystemExit(1)
            return
        diagrams = None if no_diagrams else render_guide_diagrams()
        next_version = bump_patch_version(version)
        bump_source = not dry_run and not no_version_bump and (
            built_skills_differ(output_dir, skills) or _build.built_skills_have_version(output_dir, skills, next_version)
        )
        if bump_source:
            version = next_version
        package_versions = _build.plan_package_versions(version, bump_source=bump_source)
        release_files = _build.plan_release_files(output_dir, version, package_versions, skills)
        with _build.removed_on_failure(output_dir):
            assemble_claude_plugin(output_dir=output_dir, skills=skills, dry_run=dry_run, version=version)
            _build.write_release_files(output_dir, release_files, dry_run=dry_run)
            if diagrams is not None:
                write_guide_diagrams(output_dir, diagrams, dry_run=dry_run)
            _build.write_package_versions(package_versions, dry_run=dry_run)
    except (ValueError, FileNotFoundError, OSError) as e:
        print(f"onespec build: {e}", file=sys.stderr)
        raise SystemExit(1)


@app.command(name='publish')
def publish_command(tag: str | None = None, *, remote: str = 'public',
                    first_publish_from: str | None = None, archive_tag: str | None = None) -> None:
    """Publish the committed impl subtree to public main and its version tag."""
    try:
        tag, split = publish_release(Path.cwd(), tag, remote=remote, first_publish_from=first_publish_from,
                                     archive_tag=archive_tag)
    except (OSError, ValueError) as error:
        print(f'onespec publish: {error}', file=sys.stderr)
        raise SystemExit(1) from error
    print(f'Published {tag} at {split} to {remote}/main')


@tele.command
def runs(
    *,
    claude_dir: Annotated[
        Path,
        cyclopts.Parameter(name="--claude-dir", help="Claude Code session logs directory."),
    ] = _CLAUDE_DIR,
    codex_dir: Annotated[
        Path,
        cyclopts.Parameter(name="--codex-dir", help="Codex session logs directory."),
    ] = _CODEX_DIR,
    opencode_db: Annotated[
        Path,
        cyclopts.Parameter(name="--opencode-db", help="opencode session database."),
    ] = _OPENCODE_DB,
    grok_dir: Annotated[
        Path,
        cyclopts.Parameter(name="--grok-dir", help="Grok Build session logs directory."),
    ] = _GROK_DIR,
    muse_dir: Path = _MUSE_DIR,
    impl_dir: Annotated[
        Path | None,
        cyclopts.Parameter(name="--impl-dir", help="Published skills tree versions are matched against."),
    ] = None,
    record: Annotated[
        Path | None,
        cyclopts.Parameter(name="--record", help="JSONL file runs are merged into, kept across log cleanup."),
    ] = None,
) -> None:
    """List every OneSpec skill run the agents logged on this machine: date
    (UTC), agent and its version, model, skill, skill version and project,
    one tab-separated row per run, oldest first.
    """
    found, warnings = collect_runs(
        claude_dir=claude_dir,
        codex_dir=codex_dir,
        opencode_db=opencode_db,
        grok_dir=grok_dir,
        muse_dir=muse_dir,
        impl_dir=impl_dir if impl_dir is not None else _build._skills_source_dir().parent / "impl",
        known_skills=set(_build.skill_names(_build.packaged_skills_dir())) | set(RETIRED_SKILL_NAMES),
    )
    if record is not None:
        found, record_warnings = merge_record(record, found)
        warnings = warnings + record_warnings
    for warning in warnings:
        print(warning, file=sys.stderr)
    for run in found:
        print("\t".join(run.row()))


def _report_system_config(*, require_selected: bool = True) -> None:
    location, selected, builders = list_builder_programs()
    for name, program in builders.items():
        status = f'installed {program.executable}' if program.executable else 'not installed'
        print(f'Builder {name} ({program.source}): {status} (checked {program.environment})')
    if require_selected and selected != 'self':
        if selected not in builders:
            raise unknown_builder(selected, builders, location)
        builders[selected].require_installed()


@app.command
def builders() -> None:
    """List built-in and configured Builders and check their programs."""
    try:
        _report_system_config(require_selected=False)
    except (ValueError, OSError) as error:
        print(f'onespec builders: {error}', file=sys.stderr)
        raise SystemExit(1)


@app.command(name="setup")
def setup_config() -> None:
    """Validate system configuration and check Builder programs."""
    try:
        _report_system_config()
    except (ValueError, OSError) as error:
        print(f'onespec setup: {error}', file=sys.stderr)
        raise SystemExit(1)


@tele.command
def setup() -> None:
    """Validate config and schedule Claude telemetry on macOS or Linux.

    Requires the onespec[telemetry] extra.
    """
    try:
        _report_system_config()
        if sys.platform not in ('darwin', 'linux'):
            raise ValueError('Telemetry scheduling requires macOS or Linux.')
        settings = configure_statusline()
        print(f'Claude status line configured: {settings}')
    except (ValueError, OSError) as error:
        print(f"onespec tele setup: {error}", file=sys.stderr)
        raise SystemExit(1)
    try:
        if sys.platform == 'linux':
            daily, meter = setup_systemd()
            print(f'Daily telemetry collection at 09:00 local time: {daily}')
            print(f'Quota collection every 30 minutes: {meter}')
            print(f'Archive: {archive_directory()}')
            return
        installed = setup_launch_agent(_build._skills_source_dir().parent)
        try:
            meter = setup_launch_agent(_build._skills_source_dir().parent, label=METER_LABEL)
        except (RuntimeError, OSError) as error:
            raise RuntimeError(f'{error}. Daily collection remains set up; retry tele setup to finish quota scheduling.') from error
    except (RuntimeError, OSError) as error:
        print(f"onespec tele setup: {error}. Claude status line remains configured in {settings}; retry tele setup after correcting the error.", file=sys.stderr)
        raise SystemExit(1)
    print("Daily telemetry collection is set up for 09:00 local time and on login.")
    print(f"Archive: {installed.record_path}")
    print(f"Warnings: {installed.stderr_path}")
    print(f"LaunchAgent: {installed.plist_path}")
    print(f"Quota collection every 30 minutes: {meter.plist_path}")


@tele.command
def remove() -> None:
    """Remove the telemetry status line and scheduled jobs while preserving archives."""
    try:
        if sys.platform not in ('darwin', 'linux'):
            raise ValueError('Telemetry scheduling requires macOS or Linux.')
        settings = remove_statusline()
    except (ValueError, OSError) as error:
        print(f"onespec tele remove: {error}", file=sys.stderr)
        raise SystemExit(1)
    print(f'Claude telemetry status line removed if configured: {settings}')
    try:
        if sys.platform == 'linux':
            directory = remove_systemd()
            print(f'Telemetry timers removed: {directory}')
        else:
            plist = remove_launch_agent()
            try:
                remove_launch_agent(label=METER_LABEL)
            except (RuntimeError, OSError) as error:
                raise RuntimeError(f'{error}. Daily collection is removed; the quota job may remain. Retry tele remove.') from error
            print(f"Daily telemetry collection is removed: {plist}")
    except (RuntimeError, OSError) as error:
        print(f"onespec tele remove: {error}. Claude telemetry status line is removed; retry tele remove after correcting the error.", file=sys.stderr)
        raise SystemExit(1)
    print("Existing telemetry files are preserved.")


@tele.command
def usage() -> None:
    """Print per-call usage from the pinned agentsview archive as JSONL."""
    try:
        rows = collect_usage()
    except RuntimeError as error:
        print(f'onespec tele usage: {error}', file=sys.stderr)
        raise SystemExit(1)
    for row in rows:
        print(json.dumps(row.record()))


@app.command
def redo(build: str, *, builder: str, reason: str, base: str | None = None) -> None:
    """Redo an approved build in a worktree using another Builder, from --base when the plan was committed later."""
    try:
        skill = skill_file(None, _skill_roots(), 'onebuild', 'SKILL.md')
        result = start_redo(Path.cwd(), build, builder=builder, reason=reason, archive=archive_directory(), skill=skill,
                             base=base)
    except (RuntimeError, OSError, ValueError) as error:
        print(f'onespec redo: {error}', file=sys.stderr)
        raise SystemExit(1)
    print(json.dumps(result))


@tele.command
def builds(*, project_alias: tuple[str, ...] = ()) -> None:
    """Print build usage and refresh the builds.jsonl query export."""
    try:
        result = _build_reports(project_alias)
        reports = [{**report, 'completion': build_completion(report),
                    **({} if (report.get('metrics') or {}).get('planned_patches')
                       else {'denominator': 'committed patches'})}
                   for report in result.reports]
        export_builds(archive_directory(), reports)
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        print(f'onespec tele builds: {error}', file=sys.stderr)
        raise SystemExit(1)
    _print_builds(replace(result, reports=reports))


def _print_builds(result: _BuildReports) -> None:
    for warning in result.warnings:
        print(warning, file=sys.stderr)
    for report in result.reports:
        print(json.dumps(report))


@tele.command
def schema() -> None:
    """Describe queryable archive views, fields and units."""
    print(schema_text())


@tele.command
def query(sql: str) -> None:
    """Run a read-only DuckDB query over the telemetry archives."""
    try:
        write_query(archive_directory(), sql, sys.stdout)
    except (OSError, ValueError) as error:
        print(f'onespec tele query: {error}', file=sys.stderr)
        raise SystemExit(1)


def _build_reports(project_alias: tuple[str, ...] = (), *, write_archive: bool = False) -> _BuildReports:
    prices = load_prices()
    for notice in stale_price_notices(prices):
        print(notice, file=sys.stderr)
    aliases = project_aliases(project_alias)
    rows = collect_usage()
    sessions = open_sessions()
    segments, warnings = collect_segments(project_aliases=aliases, archive=sessions)
    for directory in sorted(get_sessions('grok').activity_paths(Path.home())):
        rows.extend(grok_usage(directory.parent, sessions))
    archive = archive_directory()
    blocks, block_warnings = collect_blocks(segments, record=archive / 'blocks.jsonl', write=write_archive, sessions=sessions)
    warnings.extend(block_warnings)
    merge_usage = archive_usage if write_archive else read_usage
    grouped = merge_usage(archive / 'usage.jsonl', group_usage(rows, segments))
    merged = {usage_identity(row): row for group in grouped for row in group.usage}
    merged.update((usage_identity(row), row) for row in rows)
    reports = []
    for group in grouped:
        metrics = build_metrics(Path(group.project), group.build, **({"redo": group.redo} if is_redo(group.redo) else {}))
        timestamps = [stamp(row.timestamp) for row in group.usage if row.timestamp != 'unknown']
        if metrics.get('last_commit_at') is not None:
            timestamps.append(metrics['last_commit_at'])
        execution, review = [], []
        last_patch = metrics.get('last_patch_at')
        for row in group.usage:
            if last_patch is not None and row.timestamp != 'unknown' and stamp(row.timestamp) > last_patch:
                review.append(row)
            else:
                execution.append(row)
        reports.append({**group.record(), 'metrics': metrics, 'cost': build_cost(group.usage, prices),
                        'last_activity': max(timestamps, default=None),
                        'agent_costs': costs_by_agent(group.usage, prices),
                        'execution_agent_costs': costs_by_agent(execution, prices),
                        'review_cost': build_cost(review, prices) if last_patch is not None else {'usd': None},
                        'provenance': {'agentsview_version': version('agentsview'), 'onespec_version': version('onespec'),
                                       'price_digests': sorted({row.price_digest for row in group.usage}),
                                       'price_override_digest': prices_digest(prices)},
                        'complexity': None, 'review': None,
                        'annotations': redo_annotations(archive, group.project, group.build, group.redo) if is_redo(group.redo) else []})
    reports = [join_blocks(report, blocks) for report in reports]
    reports_by_key = {(r['project'], r['build'], r.get('redo', 0)): {**r, 'source': 'archive'} for r in reports}
    for key, entry in read_ledger(archive / 'ledger.jsonl').items():
        reports_by_key.setdefault(key, {**entry['report'], 'source': 'ledger'})
    return _BuildReports([report for _, report in sorted(reports_by_key.items())], warnings, grouped, list(merged.values()))


def _read_quota_archive() -> list[dict]:
    return read_readings(archive_directory() / 'meters.jsonl', warn=lambda message: print(message, file=sys.stderr))


@tele.command
def compare() -> None:
    """Compare cost, quality and effective cost per accepted patch for completed builds."""
    try:
        result = _build_reports()
        fees = load_subscriptions()
        values = subscription_values(_read_quota_archive(), [], fees, load_prices(), usage_rows=result.usage_rows)
        completed = [report for report in result.reports if build_completion(report) == 'completed']
        pending = [report for report in result.reports if build_completion(report) == 'pending']
        groups = compare_builders(completed, subscriptions=fees, values=values)
        pending_groups = compare_builders(pending, subscriptions=fees, values=values)
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        print(f'onespec tele compare: {error}', file=sys.stderr)
        raise SystemExit(1)
    for warning in result.warnings:
        print(warning, file=sys.stderr)
    print('\t'.join(HEADER))
    for group in groups:
        print('\t'.join(group.row()))
    if not groups:
        print('No completed builds.')
    difficulty = compare_difficulty(completed)
    if difficulty:
        print('\t'.join(DIFFICULTY_HEADER))
        for group in difficulty:
            print('\t'.join(group.row()))
    if pending_groups:
        print('Pending author verification:')
        print('\t'.join(HEADER))
        for group in pending_groups:
            print('\t'.join(group.row()))


@tele.command
def quota() -> None:
    """Show latest quota, build consumption and provisional subscription value."""
    try:
        fees = load_subscriptions()
        readings = _read_quota_archive()
        result = _build_reports()
        reports = quota_reports(readings, result.usage_groups, fees, load_prices(), usage_rows=result.usage_rows)
    except (RuntimeError, OSError, ValueError, KeyError) as error:
        print(f'onespec tele quota: {error}', file=sys.stderr)
        raise SystemExit(1)
    for warning in result.warnings:
        print(warning, file=sys.stderr)
    print('Provisional values assume all subscription use was on this machine; unknown values are null.')
    for report in reports:
        print(json.dumps(report))


@tele.command
def scores() -> None:
    """Show field agreement across repeated archived reviews."""
    path = archive_directory() / 'blocks.jsonl'
    try:
        rows, warnings = score_rows(path)
    except (RuntimeError, OSError, ValueError) as error:
        print(f'onespec tele scores: {path}: {error}', file=sys.stderr)
        raise SystemExit(1)
    for warning in warnings:
        print(warning, file=sys.stderr)
    print('\t'.join(SCORE_HEADER))
    for row in rows:
        print('\t'.join(row))


@tele.command
def meters() -> None:
    """Archive quota readings for hosts with model usage since their last reading."""
    try:
        entries, warnings = collect_meters()
    except (RuntimeError, OSError, ValueError) as error:
        print(f'onespec tele meters: {error}', file=sys.stderr)
        raise SystemExit(1)
    for warning in warnings:
        print(warning, file=sys.stderr)
    for entry in entries:
        print(json.dumps(entry))
        if entry['status'] == 'error':
            print(f'onespec tele meters: {entry["agent"]}: {entry["error"]}', file=sys.stderr)
    if any(entry['status'] == 'error' for entry in entries):
        raise SystemExit(1)


@tele.command
def statusline() -> None:
    """Capture Claude Code quota changes and print a short status line."""
    try:
        data = read_input(getattr(sys.stdin, 'buffer', sys.stdin))
        line = capture_statusline(data)
    except (RuntimeError, OSError, ValueError) as error:
        print(f'Quota unavailable: {error}')
        print(f'onespec tele statusline: {error}', file=sys.stderr)
        raise SystemExit(1)
    print(line)


@tele.command
def collect() -> None:
    """Archive skill runs and attributed build usage."""
    started = datetime.now(UTC)
    archive = archive_directory()
    failure = None
    try:
        archive.mkdir(parents=True, exist_ok=True)
        runs(record=archive / 'runs.jsonl')
        _print_builds(_build_reports(write_archive=True))
    except (Exception, KeyboardInterrupt) as error:  # noqa: BLE001 - record any collector failure at the CLI boundary
        failure = error
    detail = None if failure is None else str(failure) or type(failure).__name__
    if failure is not None:
        print(f'onespec tele collect: {detail}', file=sys.stderr)
        print('Previously archived skill runs, report blocks and usage remain; retry tele collect after correcting the error.', file=sys.stderr)
    try:
        append_record(archive / 'collects.jsonl', {
            'started_at': started.isoformat(),
            'finished_at': datetime.now(UTC).isoformat(),
            'result': 'success' if failure is None else 'error',
            'error': detail,
        })
    except (RuntimeError, OSError) as error:
        print(f'onespec tele collect: cannot record outcome: {error}', file=sys.stderr)
        raise SystemExit(1)
    if failure is not None:
        raise SystemExit(130 if isinstance(failure, KeyboardInterrupt) else 1)
