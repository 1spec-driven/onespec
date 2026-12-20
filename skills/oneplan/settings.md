## OneSpec settings

Resolve each key independently: invocation > project agent instructions > system config > default.
Read a `## OneSpec settings` section in the project's `AGENTS.md` or `CLAUDE.md`, one key per
line, for example `- review: always` and `- builder: muse`. Conflicting project declarations
are a visible configuration error; do not silently choose one.

- `review: always | on-demand | never`, default `on-demand`: run the maintainability checklist
  on every review, only when requested, or never by default. An explicit `/oneplan review`
  forces it once regardless of the other settings.
- `builder: self | <Builder name>`, default `self`: select who executes `onebuild`.
  OnePlan reads settings but does not dispatch a Builder.

A project can also declare `unit tests: <command>`, `integration tests: <command>`, and
`integration tests run: end of build | every patch | never` in its agent instructions. Each key is
optional. Dispatch reports the resolved test policy for self execution and passes it to a delegated
Builder. Integration tests default to `end of build`.

The retired `build_logs` setting is an error. Builder logs live in the OneSpec log directory.

Use `builder: <name>` as the invocation override. OneBuild passes it as `onespec dispatch --builder <name>`.

Configuration is optional. Read overrides from `$ONESPEC_CONFIG` when set. Otherwise read `onespec/config.toml` under the
platform's standard user config directory: macOS `~/Library/Application Support`, Linux
`$XDG_CONFIG_HOME` or `~/.config`, Windows `%APPDATA%`. Settings live in `[settings]`.
The built-in Builders are `claude`, `codex`, `muse`, `grok` and `cursor`. Use `onespec builders`
to see every Builder's source and installation status, including the executable path when found.
A same-named `[builders.<name>]` table replaces the whole built-in Builder. Each table names its
`agent`. Omit `model` or `effort` to use the agent's defaults. Cursor requires a model when setting effort.
Use an `args` array for additional arguments and an `env` table for Builder environment variables.
The Builder's `command` field is retired.
Dispatch starts Claude, Codex, Grok and Muse without approval prompts or an agent sandbox.
It reports `permissions: unrestricted (no prompts, no sandbox)` for those Builders. Cursor
runs with its own permissions. Existing Codex Builder tables may keep `permissions = "codex"`
for compatibility. Dispatch uses the same arguments for Codex with or without that setting.
Optional `[review] command` selects one fixed reviewer agent for maintainability checks, as a
template with `{prompt}` once as a separate argument, for example
`claude -p --model claude-sonnet-5-5 {prompt}`. It runs as that agent normally runs, with its own
instructions, skills and permissions. The retired `model` setting is a visible error naming
`command`. Setup and dispatch validate the template before starting work. The reviewer has a
30-minute timeout and a 1 MiB output limit, which its prompt states; a failed command is a visible
error. The reviewer ends with `onespec-review result=complete` or
`onespec-review result=incomplete note=<what was not checked>`. Record `checklist=ran` with counts
only for a review the helper reports as `review=complete`; otherwise record `checklist=skipped`.
Each `[launcher]` entry replaces its own template. The defaults use programs on `PATH`.

- `command` uses `onespec launch hc --name {name} --cwd {cwd} {builder_command} {task}`.
- `wait` uses `hc wait {name}`.
- `close` uses `hc kill {name}`.
- `which` uses `hc exec which {program}`. With no `hc` program and no `which` override, check the current `PATH`.

The default launch requires `hc ls` to succeed within ten seconds. If it fails, install `hc`,
configure `[launcher]`, or use `builder: self`. Dispatch requires the selected Builder to be installed.
Templates name a program first and run without a shell. Invalid templates fail before any command starts.
A missing default file supplies defaults. An explicitly selected missing file, unreadable or
invalid TOML, an unsupported review value or a malformed selected Builder is a visible error.
Read and validate the needed configuration before starting any Builder.

The package ships model prices with a source and date for each entry. A `[prices."<model>"]`
table replaces that model's entire entry.
