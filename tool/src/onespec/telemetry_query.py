"""Stable DuckDB views over OneSpec's local telemetry files."""

import csv
import json
import os
import tempfile
from collections.abc import Sequence
from pathlib import Path
from typing import TextIO

_BUILD_EXPORT = 'builds.jsonl'
_ARCHIVES = {
    'runs': {
        'timestamp': ('TIMESTAMPTZ', 'UTC skill load time'),
        'date': ('DATE', 'UTC day'),
        'agent': ('VARCHAR', 'Agent, with its version when recorded'),
        'model': ('VARCHAR', 'Model name'),
        'skill': ('VARCHAR', 'Skill name'),
        'version': ('VARCHAR', 'Matched skill version or commit'),
        'project': ('VARCHAR', 'Local project path'),
        'remote': ('VARCHAR', 'Credential-free Git origin'),
    },
    'collects': {
        'started_at': ('TIMESTAMPTZ', 'UTC collect start'),
        'finished_at': ('TIMESTAMPTZ', 'UTC collect end'),
        'result': ('VARCHAR', 'success or error'),
        'error': ('VARCHAR', 'Failure detail, NULL on success'),
    },
    'usage': {
        'schema_version': ('BIGINT', 'Archive format version'),
        'project': ('VARCHAR', 'Local project path'),
        'remote': ('VARCHAR', 'Credential-free Git origin'),
        'build': ('VARCHAR', 'Build ID'),
        'redo': ('BIGINT', 'Redo number, zero for the original'),
        'execution_started_at': ('DOUBLE', 'Build start in Unix seconds'),
        'executor': ('JSON', 'Attribution and executor identity'),
        'usage': ('JSON', 'Model call with ISO timestamp, token counts and cost in USD'),
    },
    'blocks': {
        'id': ('VARCHAR', 'Record identity'),
        'kind': ('VARCHAR', 'Report label'),
        'timestamp': ('TIMESTAMPTZ', 'UTC report time'),
        'agent': ('VARCHAR', 'Reporting agent'),
        'model': ('VARCHAR', 'Reporting model'),
        'project': ('VARCHAR', 'Local project path'),
        'session_project': ('VARCHAR', 'Local path recorded by the session'),
        'build': ('VARCHAR', 'Build ID'),
        'redo': ('BIGINT', 'Redo number, zero for the original'),
        'session': ('VARCHAR', 'Session ID'),
        'source': ('VARCHAR', 'Source file'),
        'build_log': ('BOOLEAN', 'Whether the source is a Builder log'),
        'review_id': ('VARCHAR', 'Linked review ID'),
        'raw': ('VARCHAR', 'Original report text'),
        'fields': ('JSON', 'Report fields keyed by label'),
        'complexity': ('JSON', 'Complexity scores'),
        'findings': ('JSON', 'Review findings'),
        'warning': ('VARCHAR', 'Validation warning'),
    },
    'meters': {
        'agent': ('VARCHAR', 'Metered agent'),
        'observed_at': ('TIMESTAMPTZ', 'UTC observation time'),
        'status': ('VARCHAR', 'reading or error'),
        'plan': ('VARCHAR', 'Subscription plan'),
        'model': ('VARCHAR', 'Model name, when recorded'),
        'effort': ('VARCHAR', 'Model effort, when recorded'),
        'session': ('VARCHAR', 'Session ID, when recorded'),
        'windows': ('JSON', 'Quota windows with used_percent, duration_minutes and ISO resets_at'),
        'raw': ('JSON', 'Provider response'),
        'error': ('VARCHAR', 'Failure detail'),
    },
    'launches': {
        'terminal': ('VARCHAR', 'Launch terminal name'),
        'agent': ('VARCHAR', 'Builder agent'),
        'model': ('VARCHAR', 'Builder model'),
        'effort': ('VARCHAR', 'Builder effort'),
        'started_at': ('TIMESTAMPTZ', 'UTC launch time'),
    },
    'redos': {
        'project': ('VARCHAR', 'Original project path'),
        'build': ('VARCHAR', 'Build ID'),
        'redo': ('BIGINT', 'Redo number'),
        'builder': ('VARCHAR', 'Builder name'),
        'base': ('VARCHAR', 'Base Git commit'),
        'branch': ('VARCHAR', 'Redo branch'),
        'worktree': ('VARCHAR', 'Local redo worktree path'),
        'reason': ('VARCHAR', 'Reason for the redo'),
        'time': ('TIMESTAMPTZ', 'UTC redo creation time'),
    },
    'ledger': {
        'schema_version': ('BIGINT', 'Archive format version'),
        'report': ('JSON', 'Frozen build report, including USD costs if recorded'),
    },
    'builds': {
        'project': ('VARCHAR', 'Local project path'),
        'remote': ('VARCHAR', 'Credential-free Git origin'),
        'build': ('VARCHAR', 'Build ID'),
        'redo': ('BIGINT', 'Redo number, zero for the original'),
        'executors': ('JSON', 'Agent, model and effort identities'),
        'tokens': ('JSON', 'Token counts keyed by model'),
        'warnings': ('JSON', 'Report warnings'),
        'execution_started_at': ('DOUBLE', 'Build start in Unix seconds'),
        'last_activity': ('DOUBLE', 'Latest usage or commit time in Unix seconds'),
        'metrics': ('JSON', 'Patch ID lists, commit times in Unix seconds and git statistics'),
        'cost': ('JSON', 'Total and model-specific costs in USD'),
        'agent_costs': ('JSON', 'USD costs grouped by agent'),
        'execution_agent_costs': ('JSON', 'USD costs through the last patch commit by agent'),
        'review_cost': ('JSON', 'USD costs after the last patch commit'),
        'provenance': ('JSON', 'Tool versions and price digests'),
        'complexity': ('JSON', 'Plan complexity scores'),
        'review': ('JSON', 'Review records and findings'),
        'goals': ('JSON', 'Promised and delivered points and delivery percent'),
        'fix_cost': ('JSON', 'Fix and net delivery points'),
        'defect_impact': ('JSON', 'Scores and counts by finding severity'),
        'annotations': ('JSON', 'Redo annotations'),
        'source': ('VARCHAR', 'archive or ledger'),
        'completion': ('VARCHAR', 'completed, pending or open'),
        'denominator': ('VARCHAR', 'committed patches when a plan is unavailable'),
    },
}

_ARCHIVES['usage_revisions'] = _ARCHIVES['usage']

# Partition the archive the same way as usage_identity in usage.py. The reader's
# ordinality is the file position, so an enrichment wins even with the same timestamp.
_LATEST_USAGE_SQL = """WITH calls AS (
    SELECT *, NULLIF(usage->>'source_call', '') AS call
    FROM read_json(?, format='newline_delimited', columns=?) WITH ORDINALITY
)
SELECT * EXCLUDE (ordinality, call)
FROM calls
QUALIFY row_number() OVER (
    PARTITION BY coalesce(usage->>'agent', usage->>'host'), usage->>'session', call,
        CASE WHEN call IS NULL THEN usage->>'timestamp' END,
        CASE WHEN call IS NULL THEN usage->>'model' END
    ORDER BY ordinality DESC
) = 1
"""

_PATCH_COST_SQL = """WITH per_build_model AS (
    SELECT model.key AS model,
           TRY_CAST(model.value->>'usd' AS DOUBLE) AS usd,
           json_array_length(json_extract(b.metrics, '$.planned_patches')) AS patches
    FROM builds AS b
    CROSS JOIN LATERAL json_each(b.cost, '$.models') AS model
    WHERE to_timestamp(b.last_activity) BETWEEN current_timestamp - INTERVAL '30 days' AND current_timestamp
)
SELECT model, SUM(usd) / SUM(patches) AS average_patch_cost_usd
FROM per_build_model
WHERE usd IS NOT NULL AND patches > 0
GROUP BY model
ORDER BY model;
"""


def schema_text() -> str:
    lines = []
    for view, fields in _ARCHIVES.items():
        file = 'usage' if view == 'usage_revisions' else view
        lines.append(f'{view} ({file}.jsonl)')
        lines.extend(f'  {field} {data_type}  {description}' for field, (data_type, description) in fields.items())
        lines.append('')
    lines.extend((
        'usage keeps the latest row per model call; usage_revisions exposes every appended row.',
        'Call identity is agent, session and call, or agent, session, timestamp and model without a call.',
        'Run onespec tele builds to refresh builds.jsonl. Missing files are empty views.',
        'Use SELECT, SHOW or DESCRIBE to query the archives.',
        'cost.usd is NULL when any part of the build cost is unknown. cost.known_usd is only the known subtotal.',
        'For builds with several models, use each entry in cost.models and its own usd value.',
        'The example divides known USD by the planned patch count for each model and uses last activity for the time window.',
        'It excludes model costs that are NULL and builds without a positive planned patch count.',
        '',
        'SQL example',
        _PATCH_COST_SQL.rstrip(),
    ))
    return '\n'.join(lines)


def export_builds(archive: Path, reports: Sequence[dict]) -> None:
    """Replace the builds snapshot atomically, including an empty snapshot."""
    archive.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(dir=archive, prefix='.builds.', suffix='.tmp')
    temporary = Path(name)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8', newline='\n') as target:
            for report in reports:
                target.write(json.dumps(report) + '\n')
        temporary.replace(archive / _BUILD_EXPORT)
    finally:
        temporary.unlink(missing_ok=True)


def write_query(archive: Path, sql: str, output: TextIO) -> None:
    import duckdb  # noqa: PLC0415 - telemetry is optional

    try:
        with duckdb.connect() as connection:
            archive = archive.resolve()
            paths = {name: archive / f'{name}.jsonl' for name in _ARCHIVES if name != 'usage_revisions'}
            files = {name: str(path) for name, path in paths.items() if path.exists()}
            if 'usage' in files:
                files['usage_revisions'] = files['usage']
            connection.execute('SET allowed_paths = ?', [list(dict.fromkeys(files.values()))])
            connection.execute('SET enable_external_access = false')
            statements = connection.extract_statements(sql)
            if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
                raise ValueError('Enter one read-only SQL query.')
            for name, fields in _ARCHIVES.items():
                types = {field: field_type for field, (field_type, _) in fields.items()}
                if name not in files:
                    projection = ', '.join(f'CAST(NULL AS {kind}) AS "{field}"' for field, kind in types.items())
                    rows = connection.sql(f'SELECT {projection} WHERE FALSE')
                elif name == 'usage':
                    rows = connection.sql(_LATEST_USAGE_SQL, params=[files[name], types])
                elif 'agent' in fields:
                    rows = connection.read_json(files[name], format='newline_delimited', columns={**types, 'host': 'VARCHAR'})
                    rows = rows.project(', '.join(
                        'coalesce(agent, host) AS agent' if field == 'agent' else f'"{field}"' for field in fields
                    ))
                else:
                    rows = connection.read_json(files[name], format='newline_delimited', columns=types)
                rows.create_view(name)
            result = connection.execute(sql)
            table = csv.writer(output, delimiter='\t', lineterminator='\n')
            table.writerow(column[0] for column in result.description)
            while rows := result.fetchmany(1000):
                table.writerows([value if value is not None else 'NULL' for value in row] for row in rows)
    except duckdb.Error as error:
        raise ValueError(str(error)) from error
