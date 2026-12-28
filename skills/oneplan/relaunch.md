## Relaunching a Builder

When a Builder gets stuck and only the author can act, the Planner writes the author item for the
unplanned checkpoint.
Read the Builder log and compare the committed patches with the last launch. Relaunch when a patch
was committed or new verification evidence moves an unfinished step forward. Raise the issue with
the author if the Builder stopped at the same point with no new evidence. Dispatch closes the
previous terminals named in the build's log and warns if it cannot. Relaunch as often as progress needs, with no
limit; an operation's attempt cap still applies across relaunches.

The Planner records plan and review reports around the build, the Builder commits and records execution,
and the author writes answers at the checkpoint.
