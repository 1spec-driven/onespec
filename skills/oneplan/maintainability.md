# Maintainability checklist

Review the build's diff (commits `<ID>.*`), excluding generated, vendored and lock files. Scoring reports; it
does not widen the review's fixes: a finding is fixed in the review only when it blocks acceptance, otherwise it
is presented for the author to decide. Each finding names its check, `file:line`, a severity and one line of
explanation. Count findings in code the executor wrote, including code the review then fixed.

Severity:
- **high**: likely defect, or costly to undo once other code depends on it.
- **medium**: the next change in this area will have to work around it.
- **low**: local cleanup.

Core checks (the same in every project, so scores compare across projects):

| Id | Check |
|----|-------|
| F1 | Failures surface as visible errors; no swallowed exceptions or no-op paths. |
| F2 | Failure paths are tested alongside success paths. |
| F3 | A check that could not run is treated as a failure, not a result. |
| F4 | A multi-step operation states what remains after a later step fails, and how to recover. |
| F5 | No fixed delays used to fix asynchronous issues, including in tests. |
| S1 | An object reused across operations keeps no per-operation state. |
| S2 | Accumulating data (buffers, queues, caches) has a limit, and the limit is tested. |
| S3 | State scoped to a lifetime is released when the lifetime ends. |
| D1 | Each rule, format or policy is defined in one place. |
| D2 | Domain rules live in the domain layer, not only at edges. |
| D3 | A reused saved result declares every input that affects it. |
| E1 | Error messages use user-visible terms, not internal state. |
| E2 | Exceptions are caught only to recover, clean up or add context. |
| T1 | New behavior has tests that would fail without the change. |
| T2 | Inputs, modes and operations that share state are tested in combination. |
| P1 | Platform-dependent code sits behind a common interface; no hardcoded paths. |

Project checks: each rule in the project's agent instructions (`AGENTS.md`, `CLAUDE.md`) the diff violates,
cited by the rule's text. Count them apart from the core checks.

