---
name: oneact
description: Read and act on the project's status log now, or open it for author edits with oneact edit.
---

# Act on the status log

Use `/oneact` when no wait is running, to read changes and act on author answers now.
Use `/oneact edit` to open the log in the author's editor. This skill works without a spec graph.

## OneSpec settings

Resolve each key independently: invocation > project agent instructions > system config > default.
Read a `## OneSpec settings` section in the project's `AGENTS.md` or `CLAUDE.md`, one key per
line, for example `- review: always` and `- executor: muse`. Conflicting project declarations
are a visible configuration error; do not silently choose one.

- `review: always | on-demand | never`, default `on-demand`: run the maintainability checklist
  on every review, only when requested, or never by default. An explicit `/oneplan review`
  forces it once regardless of the other settings.
- `executor: self | <executor-table name>`, default `self`: select who executes `onebuild`.
  OnePlan reads settings but does not dispatch an executor.

Read TOML from `$ONESPEC_CONFIG` when set. Otherwise read `onespec/config.toml` under the
platform's standard user config directory: macOS `~/Library/Application Support`, Linux
`$XDG_CONFIG_HOME` or `~/.config`, Windows `%APPDATA%`. Settings live in `[settings]`;
`[executors.<name>]` supplies a `command`; `[launcher]` supplies its `command` template.
Optional `[settings] editor` opens the status log using `{path}` once as a separate argument;
optional `[launcher] wait` observes a dispatched terminal using `{name}` once as a separate
argument. Both templates name a program first and run without a shell. Invalid templates
fail before any command starts.
A missing default file supplies defaults. An explicitly selected missing file, unreadable or
invalid TOML, an unsupported review value or a malformed selected executor is a visible error.
Read and validate the needed configuration before starting any executor. The skills run on
hosts without the `onespec` command, so do not require that command to read these settings.


## Status log

### Choose the checkpoint channel

Read the project's agent instructions first. If it declares an authorize or review checkpoint command,
keep using those commands for author answers until the project explicitly migrates to the log. Do not
create a competing log for those questions. The accept command is unchanged and asks nothing. Every
other project uses the status log, including projects with only an accept command. The instructions
below apply to projects using the log.

### Log and writers

Use one committed file, `docs/todo/status.log.yaml`, for the project. Commit its changes only with a
patch or build record that would be committed anyway; a status change alone must not move the head
whose acceptance evidence is being checked. Keep detailed descriptions in the change spec or chat.

Use the bundled [status log helper](statuslog.py) with Python 3.13 or later, without requiring an
installed `onespec` command. Resolve its absolute path beside this skill's `SKILL.md`. Run it from
the project directory, or pass `--root <project-directory>` before the operation. Set `--reader` to
`<build>-planner` for the planner or `<build>-executor` for the executor; keep that name across resumed
turns. Readers have separate last-read copies in `docs/todo/.status-log/`, so reading never
consumes another agent's changes. The helper creates that directory with a `.gitignore` of `*`;
metadata stays in the worktree and needs no write to the git directory. Missing copies migrate
from the old git-directory location on first use; `forget` removes both reader copies.

Each item has `time`, exactly one owner (`agent` or `author`) whose value is a one-sentence action,
`status`, and optional `note`. The owner and sentence identify the item; no ids. Name the build in
the sentence wherever that distinguishes actions. Statuses are empty (pending), `in progress`,
`done`, `approved`, `blocked`, and `declined`. `approved` is valid only on author items
starting with `approve `; it means the same as `done`. Keep the author's word in the file.
Every rule that reads `done` also reads `approved` this way, including waits and plan approval.
A note records conditions on an approval or what a check observed.
A time is the last status change in local `YY-MM-DD HH:MM`; author changes use the log's modification
time when detected. The helper re-reads before writing, replaces atomically, quotes values only
where needed, and rejects unsupported YAML with a line-named error. Every helper write puts pending,
blocked and in-progress author items last, preserving their relative order. A read with nothing to
save leaves the visible file's bytes and modification time unchanged. The strict subset allows only
flat item fields, plain text or double quotes with escaped quotes and backslashes, and blank lines
between items; no comments, nesting, anchors or other YAML. Each file is capped at 1 MiB.

Only agents add sentences or update agent items. The author changes only author statuses and notes;
never answer an author item yourself except through the invocation approval below.
Use `read` before acting and before adding or changing items:

```text
python3 <absolute-statuslog.py> --reader <build>-planner read
python3 <absolute-statuslog.py> --reader <build>-planner add author "approve <action, scope and attempt cap>"
python3 <absolute-statuslog.py> --reader <build>-executor add agent "execute build <build>" --status "in progress"
python3 <absolute-statuslog.py> --reader <build>-executor set "execute build <build>" blocked --note "<reason>"
```

Inspect the JSON `changes` as well as `items`. Report a `sentence the agent did not write`; a
reworded action is a new item, never an approval for the original. Do not act on unrecognized
sentences. Agent items lost or altered by a stale editor save are restored and reported; report the
restore in chat. If `read`, `add` or `set` reports a concurrent edit, re-read and retry against the
fresh contents. `wait` retries that race within its deadline instead of ending the watch.
Other errors are visible failures, never an empty log or proof that nothing changed.
If metadata fails after the visible log changed, correct the reported permissions and read again;
for an unregistered item left by a failed add, remove that exact item and repeat the add.

### Items and checks

At planning, add every authorization with its action, scope and attempt cap, every author action,
and the agent's execution and acceptance steps. Each author item states the action itself,
understandable alone: what to do, where (command and directory or file), and what `done` or `declined`
means. Never ask the author to mark another item. An author operation is marked `done` after it
succeeds. A plan change adds new sentences for changed actions; do not silently reword an approved sentence. Honor grants
already recorded by the author in the invocation, change spec or log, preserving their scope and
cap; the log does not require the author to approve an existing grant again.

An authorization is an author item: `done` approves it as written, and `note` may narrow it. A live
step added later is a new author item. A capped attempt is an agent item, preceded by a separate
agent dependency-check item; check outside dependencies first and record the observed result.
Record each attempted operation at most once and account for it against its cap before a retry.

Treat author `done` as a request for an effect check wherever the agent can check it: a preview with
no changes, a DNS answer, an installed or deployed version. Check before acting on the answer.
If the check fails, record what was observed with the helper's `block-author "<sentence>" "<evidence>"`
operation, report it in chat, and wait for correction. That operation may only set an author item
to `blocked` with evidence; it cannot approve one. The author's word stands for what only the
author can do or see. Carry conditions in notes into the action; an unclear condition stops that
action rather than expanding its grant.

### Plan approval

At planning, add the author item `approve build <ID>'s plan in <spec path> and start it with <executor>`
using the resolved executor. For `self`, replace `with <executor>` with `in the planner's session`.
The sentence names the reviewable plan and execution action; `done` or `approved` authorizes that
plan and starts it, while `declined` returns it for revision. Preserve the exact sentence on reads.
A changed plan needs a new approval item rather than rewording an approved action.

On `done` or `approved`, the watching planner runs `onebuild` for the named build and spec. Pass the
executor named in the note when supplied, otherwise the one in the sentence; an unclear note stops
that action for clarification. Run self execution in the planner's session. Honor all separate
live-step scope and attempt caps. With nobody watching, nothing starts until `/oneact` or `/onebuild`
runs; `/oneact` follows this rule when it owns the planner role.

Running `/onebuild` on a build whose record still awaits the checkpoint is the author's approval.
Before dispatching or executing, read the log, add the matching approval item if missing, then run
`approve-plan "<sentence>"`. This is the only way an agent marks an author item `done`: the helper
accepts only an agent-written author sentence starting with `approve build `, and writes only the
fixed note `approved by running /onebuild`. It cannot approve other author actions or accept a
custom note. A helper failure stops the invocation before dispatch or implementation. An invocation
on an already-approved build preserves its existing authorization and note conditions.

### Blocking and resuming

Keep agent execution and acceptance items current. An executor that needs an author action adds
its author item, sets its execution item `blocked` with the reason, reports the block in its own
chat, then waits on the log in bounded chunks:

```text
python3 <absolute-statuslog.py> --reader <build>-executor wait --seconds 60
```

Read every returned change, report it in chat and check whether it concerns the blocked action.
On `done` or `approved`, perform the effect check, mark the execution item `in progress`, and
continue only when the check passes. On `declined`, stop the build and record the reason in the execution item's note.
Unrelated edits and wait limits are not answers: re-read and wait again. A helper or host failure
is reported in chat; never claim a wait is running when it is not. The planner does not relay
answers between terminals. Agents report through their existing chat and this log; no desktop
notifications or new channel. Nobody watching is acceptable, but say so: the author then learns
of a block or completion from the executor's chat. `/oneact` reads and acts on the log on demand;
`/oneact edit` opens it for the author.

When a reader is retired after its work and verification hand-off ends, use `forget` to remove its
last-read copy. Keep the bounded project-wide agent-written record needed to detect stale saves.


## Choose the reader

Identify the current build and the role this agent owns from the change spec and hand-off record.
Use the same reader as the existing planner or executor, including across resumed turns. If neither
role is established, read the build record before acting; ask which build or role only if it remains
ambiguous. Do not claim executor work from another agent. Check whether this agent already has a
wait running: do not start a duplicate watch or consume its reader changes from a second process.
`edit` does not read or update reader copies, so it may open the log while a watch is running.
Let the existing wait return and handle its output, or explicitly end that wait before reading now.

For projects declaring authorize or review commands, point to those commands for author answers
instead of creating a competing log. Keep any accept command unchanged.

## Edit

For `/oneact edit`, run the bundled helper with the chosen reader:

```text
python3 <absolute-statuslog.py> --reader <build>-planner edit
```

`settings.editor` in system config is a command template with `{path}` exactly once as a separate
argument. Without it, the helper uses `open -t` on macOS, `xdg-open` on Linux or the Windows `start`
behavior through `os.startfile`, behind one platform function. Arguments stay literal, without a
shell. Invalid configuration starts nothing. The helper creates a missing log as an empty file;
if launching the editor fails, that file may remain. Report the error, correct the configured
command or platform association, and retry. A launch is not proof that the author saved an answer.
Tell the author to change only author statuses and notes, save, and leave the sentences untouched.

## Act now

Run `read` and inspect both the returned items and changes. Report changes in this chat, including
unknown or reworded sentences and any restored agent item. For a planner-owned plan approval,
start `onebuild` on `done` or `approved` as described in Plan approval, carrying the executor note
into the invocation; an unclear note stops the action. Check every relevant author `done` or `approved` effect
that this agent can observe before acting, carrying note conditions into its grant. On a failed
check, use `block-author` with the evidence and report it. Pending or blocked items remain open;
`declined` stops the affected work with its reason recorded. Unrelated answers do not resume a block.

Continue only the work this agent owns and that the author has authorized. Keep agent items current,
respect attempt caps, and follow `onebuild` for an executing build or `oneplan` for a planner's
checkpoint. Do not invent an approval, silently transfer another executor's task, or start an
unrequested live step. Commit log changes only with a patch or build record already being committed.
If nothing actionable changed, report that fact; a failed read is a visible error, never no changes.
