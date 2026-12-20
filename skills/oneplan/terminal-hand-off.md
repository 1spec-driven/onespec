## Terminal hand-off

For a dispatched build, use `onespec dispatch --wait <terminal> --seconds <n>`.
The helper accepts 0–3600 seconds and uses optional `launcher.wait`, with `{name}` exactly once as a separate
argument. It waits for actual terminal completion with a timeout; timeout is not completion. A nonzero wait
exit or startup failure is a visible error. It terminates and reaps only its own wait process on timeout or
failure, leaving the Builder alone. Use a wait-only command, never one that launches work.

First check that the host can run a background command and resume this agent on completion. When supported,
start a bounded wait and report its duration; on a limit, re-arm while the Builder is active. Without that host
facility or without `launcher.wait`, say "I am not watching" and report the terminal name. Do not claim a
watch started when it did not. Do not watch the author's answers. When you observe a watched Builder finish,
continue directly into OnePlan's review and next-build planning in the same turn. End that turn at the author
checkpoint. For an unwatched build, review the delivery at the next OnePlan invocation.

## Closing Builder terminals after review

After the review, run `onespec dispatch --close <terminal>`
for each terminal listed by `onespec inspect`. With no `launcher.close`, name the terminals as
left open. Report a missing log path from the inspect error. If inspect lists no terminal, say so; never guess a
terminal name. A failed close is a visible error; report its output and the terminal to
inspect before retrying.
