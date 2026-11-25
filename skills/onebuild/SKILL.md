---
name: onebuild
description: Execute a planned build's patches in order — implement, verify, run pre-commit checks, commit each patch as exactly one atomic commit.
---

# Build Execute

Input: a planned build with ordered atomic patches (see `oneplan`). For each patch, in sequence:

Read the planned build ID from the change spec and print `OneSpec build: <ID>` as a visible
assistant line at the start of this invocation. Do not invent an ID. When the task supplies `redo: <n>`, print
`OneSpec build: <ID> redo=<n>` instead; keep this identity across restarts.
A redo repeats code work only. Skip every live step in the original plan, write nothing
outside its worktree and temporary directories, and log each skipped live step in the
Builder log as `event=skip message="live step skipped in redo"`.

When the task supplies `terminal: <name>`, make the first Builder log line
`event=start terminal=<name>` so the reviewing OnePlan can close this terminal.

## OneSpec settings

Resolve each key independently: invocation > project agent instructions > system config > default.
Read a `## OneSpec settings` section in the project's `AGENTS.md` or `CLAUDE.md`, one key per
line, for example `- review: always` and `- builder: muse`. Conflicting project declarations
are a visible configuration error; do not silently choose one.

- `review: always | on-demand | never`, default `on-demand`: run the maintainability checklist
  on every review, only when requested, or never by default. An explicit `/oneplan review`
  forces it once regardless of the other settings.
- `builder: self | <builder-table name>`, default `self`: select who executes `onebuild`.
  OnePlan reads settings but does not dispatch a Builder.
- `build_logs: <path>`, default `logs`: directory the Builder writes its log file to, relative to
  the root of the checkout the Builder runs in when not absolute. The Builder log file for a build
  is `<build_logs>/<ID>.build.log`, or `<build_logs>/<ID>.redo<n>.build.log` for a redo. A project
  can relocate it by setting `build_logs` in its agent instructions or system config.

Use `builder: <name>` as the invocation override; OneBuild passes it as `dispatch.py --builder <name>`.

Read TOML from `$ONESPEC_CONFIG` when set. Otherwise read `onespec/config.toml` under the
platform's standard user config directory: macOS `~/Library/Application Support`, Linux
`$XDG_CONFIG_HOME` or `~/.config`, Windows `%APPDATA%`. Settings live in `[settings]`;
`[builders.<name>]` names an `agent` (`claude`, `codex`, `muse`, `grok` or `cursor`). Omit
`model` or `effort` to use the agent's defaults. Cursor requires a model when setting effort.
Use an `args` array for additional arguments and an `env` table for Builder environment variables.
The Builder's `command` field is retired. `[launcher]` still supplies its `command` template.
A Codex Builder may set `permissions = "codex"`. Dispatch then sets approval
`never` and selects a profile extending `:workspace`, with the repository's git common
directory and the current build's `ALLOW: write <path>` entries writable. Paths must be
absolute after home expansion; spaces and quotes remain literal. A relative path or an
unknown permissions adapter stops dispatch before starting a Builder. Without `permissions`,
dispatch reports that the Builder runs with its own permissions.
The build's `ALLOW: network` line adds `network={enabled=true}` to the Codex profile, allowing
all hosts. Without that line, the profile inherits `:workspace`'s network denial and dispatch
reports network is off. Other `ALLOW:` directives are errors and start no Builder.
Optional `[review] command` selects one fixed reviewer agent for maintainability checks, as a
template with `{prompt}` once as a separate argument, for example
`claude -p --model claude-sonnet-5-5 {prompt}`. It runs as that agent normally runs, with its own
instructions, skills and permissions. The retired `model` setting is a visible error naming
`command`. Setup and dispatch validate the template before starting work. The reviewer has a
30-minute timeout and a 1 MiB output limit; a failed command is a visible error.
Optional `[launcher] wait` observes a dispatched terminal using `{name}` once as a separate argument.
Optional `[launcher] close` closes it after review, also using `{name}` once as a separate argument.
Optional `[launcher] which` checks Builder programs in the launcher's environment, with `{program}`
once as a separate argument (for example `hc exec which {program}`). Setup and dispatch report
that environment; a failed or empty lookup stops before starting a Builder. Without it, they
check the current `PATH` and report that fallback.
Templates name a program first and run without a shell. Invalid templates fail before any command starts.
A missing default file supplies defaults. An explicitly selected missing file, unreadable or
invalid TOML, an unsupported review value or a malformed selected Builder is a visible error.
Read and validate the needed configuration before starting any Builder. The skills run on
hosts without the `onespec` command, so do not require that command to read these settings.


## Author checkpoint

Projects whose agent instructions declare an authorize or review checkpoint command keep using those commands
unchanged until explicitly migrated. The accept command asks nothing. Every other project uses author items
in the change spec; there is no separate status log.

Only the Planner writes author items. Each action is followed by a line starting `AUTHOR:` after indentation
and an optional list marker. Nothing after the colon means open; any text means answered. Accept synonyms
and misspellings in free-text answers; ask when the intent is unclear. The Planner writes `AUTHOR:observed <evidence>` when it has observed an item's effect (an installed version,
a tag or a file); approvals and grants stay the author's. Preserve
existing grants, their scope, attempt caps and answer conditions. Author actions are batched at the checkpoint
between builds; plans contain no mid-build author actions. Each item asks one action answerable in
one word; give a second step its own item. Write an open item as `AUTHOR: ` with a trailing space;
whitespace-only answers remain open.

Use the bundled [open-item gate](authoritems.py) with Python 3.13 or later:
`python3 <absolute-skill-directory>/authoritems.py <change-spec>`. It lists open actions with source lines and
exits 1; no open items prints nothing and exits 0. An unreadable file or unterminated code fence exits 2 and
names the source. A failed gate is a visible error, never proof that no items remain. Fenced examples do not count.
OnePlan runs it before anything else, then reviews and plans even with open items. Present the
previous build's open completion items and the new plan's grants together at the checkpoint.
A gate error still stops.

Dispatch uses `python3 <absolute-skill-directory>/authoritems.py <change-spec> --dispatch <ID>`.
It excludes only build `<ID>`'s `**Author actions at completion.**` section, from that heading to
its next bold section heading or build heading; every other open item blocks dispatch. `dispatch.py`
runs this gate before resolving a Builder. OneBuild runs the same gate before its first patch
when it builds as `self`; an error or open item stops execution.

### Plan approval

The Planner leaves the new build record uncommitted with `Status: planned, awaiting author checkpoint`.
Revise an early replan in place. The author approves the plan at the checkpoint or by invoking
`/onebuild` on the named plan. At approval, the Planner or the agent running OneBuild sets
`Status: planned, approved <date>` and commits the build record and the author's answers together as
`<TAG><n>: Approve the plan` before dispatch or the first patch.
When that approval is already committed, preserve it without an empty commit. Preserve an already-approved build's grants and answer conditions.

### Builder log file and relaunching

The Builder writes its log to `<build_logs>/<ID>.build.log`, or `<build_logs>/<ID>.redo<n>.build.log`
for a redo, where `build_logs` is a OneSpec setting (default `logs` relative to the root of the checkout
the Builder runs in). On its first write the Builder creates that directory with a `.gitignore` holding
`*`, so the logs stay out of git without editing the project's ignore file. The build record's
`**Builder log.**` section holds only that path, which the Planner writes when it plans the build.
The Builder writes one logfmt line per outcome — a patch's verification, a dependency check, an attempt,
being stuck, resuming, the final acceptance or the hand-off. Quoted command output goes to the evidence
file the line names. Order a line's keys by importance to the author: `event` first,
then `message` with free text saying what was checked, attempted or blocked, then the outcome (`result` or
`verdict`, then `error`, counts or the attempt), then the remaining details, and end with `time`. Leave out keys
the section already implies, such as `build`; put context the author rarely needs after the details.
A line over 120 characters wraps between pairs, with continuation lines indented two spaces.
The initial `event=start terminal=<name>` stays on one line. Commit and tree SHAs use 8 hex digits.
Keep the acceptance command, head, tree, verdict, counts and evidence path in the log; put
`python`, `uv`, `host`, `platform` and the script hash in the evidence file it names. For example:

```logfmt
event=verify message="farewell.txt reads goodbye" result=pass time=2026-11-18T15:10
event=attempt message="live provider check" attempt=1/2 time=2026-11-18T15:11
event=stuck message="needs the token file in the temporary directory" time=2026-11-18T15:12
event=accept message="final acceptance" verdict=pass passed=42 failed=0 skipped=0
  command="uv run pytest -q -rs" evidence="/tmp/onespec-sc2/accept.txt" head=1234abcd tree=5678abcd
  time=2026-11-18T15:13
```

A stuck Builder reports to the Planner in chat when watched or with an `event=stuck` line, then stops.
This makes an unplanned checkpoint: if the author must act, only the Planner writes the author item.
The Planner reads the Builder log file and new commits when it stops, relaunches when it made progress,
and raises the issue with the author when it did not. Relaunch as often as progress needs, with no limit;
an operation's attempt cap still applies across relaunches.

Before performing a capped operation, record its attempt in the Builder log so an early failure still
counts. Check outside dependencies first as described in Build evidence and capped attempts.

One writer at a time: the Planner writes the plan and review, the Builder commits and writes its log file,
and the author writes answers at the checkpoint. No locks or restore logic are needed.

### Terminal hand-off

For a dispatched build, use `python3 <absolute-skill-directory>/dispatch.py --wait <terminal> --seconds <n>`.
The helper accepts 0–3600 seconds and uses optional `launcher.wait`, with `{name}` exactly once as a separate
argument. It waits for actual terminal completion with a timeout; timeout is not completion. A nonzero wait
exit or startup failure is a visible error. It terminates and reaps only its own wait process on timeout or
failure, leaving the Builder alone. Use a wait-only command, never one that launches work.

First check that the host can run a background command and resume this agent on completion. When supported,
start a bounded wait and report its duration; on a limit, re-arm while the Builder is active. Without that host
facility or without `launcher.wait`, say "I am not watching" and report the terminal name. Do not claim a
watch started when it did not. Do not watch the author's answers. Review the delivered build at the next OnePlan.


## Build evidence and capped attempts

Plan a clause that observes the reviewing OnePlan's own report lines as the next review's
evidence, outside this build's acceptance. Observe it after the checkpoint that emits those
lines.

Acceptance evidence remains valid when every later commit changes only files the acceptance command does not read:
the build record, other change specs and docs, or a release's version. Pin the original evidence head and tree,
and inspect every later diff before reusing that evidence; record which commits qualify and the files they change.
Any other change requires re-verification.

A live check records the output line of the command its acceptance clause names, not a count made beside it.
Quote the checked output in the evidence so the result can be compared to the clause.

Before a capped operation, check its outside dependencies and record the observed result.
If a dependency check fails, stop before starting the operation; spend no attempt.
Count an attempt when the operation starts, including an operation that fails, and account
for it before a retry. Apply this rule with both author-item and checkpoint-command grants.



0. **Resolve and dispatch** before implementing any patch. Resolve the selected Builder using
   OneSpec settings without starting it. Before dispatching or executing, this invocation approves
   a build still awaiting its checkpoint: set `Status: planned, approved <date>` before the first
   patch. Commit the approved record and the author's answers as `<TAG><n>: Approve the plan`
   before dispatching or before the first patch; keep an existing committed approval. Preserve existing grants and answer conditions.

   Run the bundled
   [dispatch helper](dispatch.py) with Python 3.13 or later, passing the change spec path.
   Resolve its path beside this `SKILL.md`; do not require an installed `onespec` command.
   Pass an invocation's `builder: <name>` as `--builder <name>` (including `self`), and
   otherwise let the helper resolve project and system settings. For example:
   `python3 "<absolute skill directory>/dispatch.py" "<spec path>" --builder muse`.
   Unknown builder or missing launcher is a visible error and starts nothing. Report any
   helper error and stop; never fall back to self after a failed dispatch.

   If the result says `builder: self`, continue below. Otherwise the helper starts the
   selected Builder through the configured launcher with a task naming this `onebuild`
   by absolute path, the change spec and build ID, and `builder: self` to prevent a loop.
   After reporting the terminal name, follow Terminal hand-off. **Stop this invocation** if
   background resumption is unavailable, after saying you are not watching. Do not implement the
   delegated build; the Planner reads its log file and commits, then relaunches on progress or
   raises the issue with the author. Projects with checkpoint commands keep their existing channel.

   The launcher is an argument template, not a shell expression. Each of `{name}`, `{cwd}`,
   `{builder_command}` and `{task}` must occur once as a separate argument. The Builder
   command expands to program arguments; the task stays one literal argument. Use a wrapper
   script for shell logic. Launcher output is visible. A failed or timed-out launcher can
   leave a terminal behind: inspect its reported name and output before retrying; a cleanup
   error must not replace the original error.

1. **Implement** the patch. Stay within its planned scope.
2. **Verify** the patch demonstrates its planned change: where test-coverable, its test fails before the patch and passes after. The full test suite must be green — the project must be clean for a patch to commit. Green is necessary but not sufficient: if the patch claims a live or external effect (a provider calls us, a platform capability enabled, a credential provisioned), verify by observing that real effect — a synthetic stand-in proves the handler, not the claim. This holds equally when the patch depends on anything the repository does not control, for example another tool's logs or an API's responses: verify against the real thing in this patch. Build each fixture from a sample captured on the path the claim covers, such as a dispatched session or a project in a repository subdirectory. Judge against the planned claim, not a narrowed post-hoc claim. If the real effect cannot be observed as true (never attempted, inconclusive, or denied), stop before commit — missing proof is a block, not a skip.
3. **Pre-commit checks**:
   - Confirm the worktree contains only the intended patch scope.
   - Every changed line traces to the patch's stated invariant or to machinery that invariant requires (imports, type plumbing, test setup). A line that traces to neither belongs to another patch: move it out, or report it to the author before committing.
   - Stop for blocking problems or unspecified UI/interaction surfaced by a dependency.
   - A live/external step that comes back denied, unavailable, or not-authorized — or whose claimed effect cannot be observed — is a blocker even with a green suite. Report it to the author verbatim and stop: do not commit this patch, do not start later patches — that report is the deliverable. Don't route around it: no silent continue, no "pending"/"skipped" status, no marking the patch done, no synthetic proof. Blocked ≠ done; the author decides next.
   - For user-facing work: check against mature desktop software quality, treat library defaults as implementation details, verify new limits at the limit, map tests across affected workflows and failure paths, and document non-default product choices in the change spec.

4. **Update status**  mark the current patch checkbox `[x]` in the build plan. Leave it unchecked if blocked.
5. **Commit** in one atomic step. Copy the current patch's `<TAG><n>.<k>: <title>`
   verbatim from the change spec's build record as the commit subject, including its goal
   tag when the patch line carries one (`<TAG><n>.<k> (G1+10): <title>`); do not invent or
   paraphrase its title. Put any implementation details and the patch's verification in its commit body.
   Commit messages are the implementation record; do not duplicate them in the spec. The spec gets
   no per-patch verification paragraph.

Never batch multiple patches into one commit, and never let a patch span commits.

## Change spec record

A change spec is arranged in this order, and a new section goes where it belongs, not at the end:

1. Goal and design — what the change is and how it works.
2. Facts — what was verified, with dates.
3. `Builds` — one record per build, in order: executed builds, then the one planned build.
4. `Backlog` — always last.

An implementation line (for example, `--- Implemented / Next ---`) splits current state from planned deltas:

1. Text above the line is historical and may be inconsistent with later changes. This doesn't need fixing: the later version, and ultimately, code, wins.
2. Below the line, milestones are delta-only; they do not restate full behavior.

When reviewing a change spec:

1. Keep one canonical statement per behavior/default; later sections should reference it.
2. If duplicated rules disagree, flag drift; for current-state checks, code wins.

### Builds and numbers

The spec grows one build at a time. A build is numbered `<TAG><n>` when it is planned, never earlier, so only executed builds and the one planned build carry numbers. The backlog is a flat, unordered list of one-line items. Backlog items carry no build numbers. They have no acceptance checks, patches or ordering; anything beyond a one-line item is planned only when it becomes the next build. Outside a planning turn, add open questions and backlog items, never draft future builds.

Each build record begins with a `Status:` line:

- `Status: planned, awaiting author checkpoint` — keep the proposed record uncommitted and revise it in place
- `Status: planned, approved <date>` — the Planner or OneBuild commits the record with the author's answers at approval, before dispatch or execution
- `Status: executed, pending author verification` — every patch is committed, but acceptance has a clause only the author can discharge
- `Status: implemented <date> (commits <TAG><n>.*)`

Each build record contains these parts in order:

1. `Status:`
2. Improvement
3. Acceptance
4. Author actions at completion
5. Patches
6. Builder log — only the path to the gitignored Builder log file
   (`<build_logs>/<ID>.build.log`); the file itself holds the logfmt lines
7. Review

Goal tracking applies only to a change spec whose goals carry points. A spec without goals, or
whose goals have no points, is planned and reviewed as before: no goal tags, no goal, delivery or
fix lines, and no report of work tied to no goal. A goal without points is not tracked.

At the start of a spec the author gives each goal points for its importance relative to the other
goals, generously, around 100 each, written `(G<n>=<points>)` after the goal ID. Each backlog item
adds points to the goal it serves, written `(G<n>+<points>)`; an item serving two goals carries
both in one tag, `(G1+3,G2+2)`. The author assigns item points; the Planner may propose them,
flagged as proposed. When a goal falls behind its intended balance, the author gives it dated
adjustment points with a reason; a goal's progress is its delivered item points over its item
points, and overall progress weights each goal's progress by its item points plus its adjustment
points, so adjustment points need no delivery of their own. An item or patch without a tag is
work tied to no goal. A backlog item an agent proposed is marked `(agent-proposed)`.

A patch is one coherent, verified change; inside a build it lands as exactly one commit named `<TAG><n>.<k>`, the same string as its commit subject. A plan breaks an item's points onto the patches that deliver them: each patch line carries its tag after its ID, `GT1.3 (G1+20,G2+30): <title>`, the tag stays in its commit subject, and the build's promise is the sum of its patch tags. Patch numbers restart at 1 for each build.

A finished change spec is a record of what was built, not a plan: plan from this layout, never from a finished spec. Retiring a change spec keeps its `Status:` lines.


## Closing the build

These steps complete the build. Patches committed with this section unfinished
is a build not delivered.

6. **Run acceptance once on the final committed tree.** Pin command, head, tree, script sha,
   environment and host in the evidence file. When the project's agent instructions declare checkpoint commands, use
   its accept command unchanged: it asks nothing. An unanswered required action stops the run;
   report it without answering or routing around it. Build-level verification beyond the patches'
   runs only when the plan names it. No step re-runs a check that already ran on the same code.
7. **Record final acceptance in the Builder log file.** Write logfmt lines in
   `<build_logs>/<ID>.build.log` (or `<ID>.redo<n>.build.log`): command, head, tree, verdict, counts
   and evidence path, together with the per-check outcomes. Use the shared Builder log format;
   quoted command output belongs in the evidence file the line names, not in the log itself. Keep
   environment details and the script hash in the evidence file it names. Raw evidence stays
   outside the repository, and the final acceptance does not repeat a live check a patch already
   recorded on code unchanged since.
   Acceptance inherits the live/external rule: green alone does not pass a live claim.
8. **Name every live clause still open**, and what remains to observe it. A
   build whose live clause is unobserved is reported open, not complete.
9. **Hand off author-only clauses.** An acceptance clause only the author can
   discharge is handed back, never skipped or marked passed: list the build's
   "Author actions at completion" items, set the build's status to
   `executed, pending author verification`, and end with that stated hand-off.
   With checkpoint commands, these clauses are the build's review questions,
   answered at the next `oneplan` checkpoint.
   This is distinct from blocked, where a patch could not be completed. Report outstanding author
   actions to the Planner for the checkpoint; only the Planner writes author items.

Fix acceptance failures inside the build's scope and re-verify until it
passes.

- When the failing evidence runs against the committed head (a CI job, a
  workflow dispatch), the fix must be committed to be tested: commit each as
  `<TAG>: Fix <details>` on the build's branch, push it within the build's
  authorizations, and retry the clause while its authorization's attempt cap
  allows. Reproduce the failure locally first, and batch fixes into one push.
- Otherwise keep the fixes **uncommitted** and report the fix diff with its
  verification; they are committed at the `oneplan` checkpoint on author
  approval.
- Add a regression test for each fix, with a negative control that fails
  without it.
- Stop and report only when the next step is not authorized, the attempt cap
  is spent, the fix would change the build's scope, or a live clause cannot be
  observed at all (denied access, a missing credential). Never ask the author
  to approve a fix list, a push, or a retry the authorizations already cover.

