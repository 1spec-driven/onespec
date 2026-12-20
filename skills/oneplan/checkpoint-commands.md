## Checkpoint commands

Only for projects using checkpoint commands: a project may declare checkpoint commands in its agent instructions (`AGENTS.md`, `CLAUDE.md`), one per role, with `<tag>` standing for the build tag:

- **authorize**: asks the author to authorize the build's costly or outward actions (pushes, paid runs, workflow dispatches) and records the answers. Run at Step 4, once the author approves the plan, in the same sitting as the previous build's review.
- **accept**: gathers the build's evidence (gates on the committed head, observed live effects) and asks nothing. The Builder runs it at the end of execution; a step that needs an answer the author has not recorded stops it.
- **review**: runs accept, then asks the author's verification questions about the recorded evidence. Run at Step 4 of the next cycle, before authorize, in the same sitting.

Run the previous build's review and the new build's authorize back to back in the Step 4 sitting. The author's own operations that follow a build, such as the merge and the release, happen before the cycle turn starts. Start authorize and review where the author can answer them, such as a terminal tab the author types in; never answer them on the author's behalf. For all other projects, use the shared Author checkpoint protocol.

An authorization names the action, its scope, and a cap on attempts, for example "dispatch `release.yml` from the PR branch on any head, at most 3 times". A failed attempt is fixed and retried inside that grant without asking again; a new head of the same branch is not a new action. Changing the action, widening its scope, or spending the cap asks the author again.

Start one terminal tab for the author to run the previous build's review and then the new build's
authorize. If a review answer fails, end the sitting and rework the plan before asking for authorization.
