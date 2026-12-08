# onespec

Maintainer tooling for the OneSpec skills: it builds the published product from the skill sources. Users install the published skills from `1spec-driven/onespec` with `npx skills add` or as a Claude Code plugin marketplace; see `impl/README.md`.

## Prerequisites

[uv](https://docs.astral.sh/uv/getting-started/installation/), [Graphviz](https://graphviz.org/download/) (`dot`) to render the user-guide diagrams, plus `npx` and the `claude` CLI for the live install tests.

## Build

Skills are authored under `skills/` in the product root, where shared sections are pulled in with
`<!-- include: -->` directives. `impl/` is the published product: its `skills/` and `.claude-plugin/`
trees are the assembled, self-contained output that `npx skills add` and the Claude plugin marketplace
install. After changing a skill source, regenerate it from this directory:

```sh
uv run onespec build --output-dir ../../impl
```

```
onespec build [--output-dir PATH] [--dry-run] [--check] [--no-version-bump] [--no-diagrams]
```

- `--output-dir`: directory to build into. Default: `build`.
- `--dry-run`: print what would be written without writing anything.
- `--check`: report missing, extra or stale files and exit 1 on differences, changing nothing.
- `--no-version-bump`: keep the workspace version even when the built skills changed.
- `--no-diagrams`: skip rendering the user-guide diagrams. The build fails, naming the install command, when `dot` is missing.

A test compares `impl/` with a fresh build, including the Python package in `tool/` and the versioned install
instructions in `README.md` and `docs/user.md`. The license and rendered diagrams are outside the comparison.

The command is implemented in `src/onespec/build.py`. [The build specification](../../docs/onespec-tool.md#build)
covers the skill layout, includes, versioning and diagrams.

## Test

```sh
uv run pytest -v -rs
```

The suite installs `impl/` into Claude Code as a plugin marketplace and runs `skills add` against it in a temporary home directory. Read the `-rs` summary: a skipped install test means that claim was not observed. Set `ONESPEC_REMOTE=1spec-driven/onespec` to run the same two install tests against the published GitHub repository; without it, those two cases skip.

## Local install

A local-path install does not update. After `onespec build`, re-run `skills add` on `impl/`:

```sh
npx -y skills@1.7.1 add ../../impl -g -a claude-code codex --skill '*' -y
```

## Checkpoint helpers

The build bundles standard-library `authoritems.py` and `config.py` into `oneplan` and `onebuild`;
`onebuild` also carries `dispatch.py`. `_SKILL_HELPERS` in `build.py` is the single manifest.
`python3 -I -S <installed-skill>/authoritems.py <spec>` lists open `AUTHOR:` actions and exits 1,
prints nothing and exits 0 when none remain, and exits 2 on a source error. Author answers live in
the change spec at the checkpoint. OnePlan reviews and plans even with open items, presenting them with
the new plan's grants. `authoritems.py <spec> --dispatch <ID>` exempts only that build's completion section;
dispatch runs it before resolving a Builder, including `self`. Errors stop both workflows.
The Planner commits a new plan; OneBuild commits approval and answers before dispatch or execution.
Projects with checkpoint commands keep them unchanged.
`dispatch.py --wait <terminal> --seconds <n>` uses optional `[launcher] wait` with `{name}` once
as a separate argument and a maximum of 3600 seconds. Without it the Planner is not watching.

## Local telemetry

Install `onespec[telemetry]` for the telemetry commands. The workspace's `uv sync` installs this
extra automatically.

List locally recorded skill runs with `uv run onespec tele runs`.
`uv run onespec tele setup` validates the system config and Builder programs, then
configures Claude Code's telemetry status line in `$CLAUDE_CONFIG_DIR/settings.json`
or `~/.claude/settings.json`, preserving other settings and refusing a different status line.
On macOS it also registers daily collection at 09:00 and on login, and quotas every 30 minutes.
Use `uv run onespec tele remove` to remove the telemetry entry and jobs, keeping archives.
Archives and warnings live in the platform log directory under `onespec/`.
See [the telemetry specification](../../docs/onespec-tool.md#local-telemetry)
for status checks, failure recovery, and removal.
