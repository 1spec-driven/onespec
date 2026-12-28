## Checkpoint commands

A project may declare checkpoint commands in its agent instructions (`AGENTS.md`, `CLAUDE.md`), one per role, with
`<tag>` standing for the build tag. They replace author items for grants and verification questions:

- **authorize**: asks the author to grant the build's costly or outward actions (pushes, paid runs, workflow
  dispatches) and records the answers.
- **accept**: gathers the build's evidence (gates on the committed head, observed live effects) and asks nothing.
  The Builder runs it at the end of execution, and OnePlan runs it when Step 1 re-runs acceptance. A step that
  needs an answer the author has not recorded stops it.
- **review**: runs accept, then asks the author's verification questions about the recorded evidence.

**In Step 2**, define the build's authorize, accept and review in the harness. Each authorization is a grant that
names the action, its scope and its attempt cap, for example "dispatch `release.yml` from the PR branch on any
head, at most 3 times"; a new head of the same branch is not a new action. Each review question takes the evidence
it is about. List both in the build's "Author actions at completion" section.

**In Step 4**, once the author approves the plan, start one terminal tab where the author can answer. Run the
previous build's review and then the new build's authorize there, back to back. If a review answer fails, end the
sitting and rework the plan before asking for authorization. Never answer on the author's behalf. The author's own
operations that follow a build, such as the merge and the release, happen before the planning turn starts.
