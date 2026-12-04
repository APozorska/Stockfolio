# Agent communication

Use this contract for Coordinator delegations and specialist returns.
Keep task-specific facts concise; link shared instructions instead of copying them into every prompt.
This is a communication convention, not a runtime permission or approval mechanism.

## Task brief

Include:

- **Goal:** what to accomplish and why.
- **Scope:** allowed files or modules and explicit non-goals.
- **Decisions:** user-approved choices; for planning, mark unresolved choices instead.
- **Done when:** measurable acceptance criteria.
- **Inputs:** relevant file references, the approved plan, and the exact task-scoped diff for review.
- **Limits:** read-only or implementation role, review depth, current correction round and publication restrictions.

Only the Coordinator carries the user's actual approval forward. A specialist's recommendation or a
review verdict is not approval to implement a new scope or publish changes.
Do not include private data or unrelated worktree changes.

## Specialist result

Start with one status and provide:

- **Status:** `DONE`, `PARTIAL` or `BLOCKED`.
- **Summary:** what was accomplished.
- **Changes / findings:** file references; review findings include severity and a failing scenario.
- **Evidence:** exact commands and observed results, or `NOT RUN` with a reason.
- **Open issues:** blockers, unresolved decisions and verification gaps, or `none`.

Planner returns its plan and open decisions; `DONE` means the plan is ready, not approved.
Developer includes the task-scoped diff, including new files, and actual validation results.
Reviewer also returns **Verdict:** `NO_FINDINGS` or `CHANGES_NEEDED`.
Use `NO_FINDINGS` only when the supplied scope was reviewed and no concrete defects were found.
An incomplete review is `PARTIAL` or `BLOCKED`, never a success-shaped verdict.
Review evidence may be supplied by the Developer; label its source and do not claim to have run its commands.

If required inputs or tools are unavailable, identify them explicitly. Do not repeatedly retry unavailable
tools, invent evidence or replace an unavailable specialist without user direction.
Keep results in the conversation; do not create tracking files or copy large logs unless requested.

## Improvement opportunities

Specialists may add this optional section for concrete opportunities noticed during the assigned task.
Do not perform an extra audit, inspect private data or invent suggestions to fill a quota.
Cover code, tests or AI instructions, using this format:

- **Opportunity:** the specific problem or repeated friction.
- **Evidence:** a file/line reference or an observed task result; include occurrences when claiming repetition.
- **Benefit:** why the change would improve correctness, clarity or the workflow.
- **Proposed change:** the affected files and a bounded scope, separate from the approved task.

Check that the proposal is not already covered by existing code or instructions.
An existing rule that was not followed is not evidence that another copy of the rule is needed.
Omit speculative, duplicate or negligible suggestions. Optional improvements do not change a review verdict
or count as defects requiring correction; actual in-scope bugs belong in findings.

Coordinator collects opportunities from the task, checks their evidence and removes duplicates, including
proposals already presented or dismissed in the conversation. At completion, present at most two with the
highest expected benefit, separately from defects and blockers. Do not launch extra agents solely to find
or validate optional improvements. If evidence cannot be confirmed cheaply with available read/search tools,
omit the proposal rather than presenting it as verified.

Never implement or record a backlog entry automatically. Keep proposals in the conversation and wait for
explicit user approval of the proposed scope. Approved scope changes require a revised plan; publication
still requires a separate request. When specialists are selected directly, they present their own proposals
under the same rules.
