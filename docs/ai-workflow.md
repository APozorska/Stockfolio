# AI-assisted development

Stockfolio includes repository-scoped Copilot instructions, custom agents and a reusable validation skill.
They help contributors work on the code; they do not add an LLM chatbot to the application.
Reports remain offline. No API key, model subscription integration, broker connection or MCP server is added.

## Setup

1. Open the repository root in VS Code with GitHub Copilot available and select the **Copilot** harness.
2. Run **Chat: Open Customizations** from the Command Palette.
3. Check that the workspace instructions, four agents and validation skill listed below are discovered.
4. Choose a model using your own Copilot configuration. The repository does not pin a model or change permissions.
5. Start a new conversation after adding or changing customizations so the runtime can load the updated files.

These configurations target the Copilot harness. Other clients may support different formats or tool aliases.
If discovery fails, check the selected harness, workspace root, client support and organization policies.
Do not disable policy or grant broader permissions to make a configuration load.

See the official references for [agents](https://code.visualstudio.com/docs/agents/reference/custom-agent-file-reference),
[skills](https://code.visualstudio.com/docs/agents/reference/agent-skills-reference) and
[instructions](https://code.visualstudio.com/docs/agents/reference/custom-instructions-reference).

## Configuration

| Component | Repository location | Purpose |
|---|---|---|
| Shared instructions | `.github/copilot-instructions.md` | Architecture, financial contracts, privacy and validation. |
| Standards | `.github/STANDARDS.md` | Branch names, title-only commit messages and Google-style Python docstrings. |
| Communication contract | `.github/protocols/agent-communication.md` | Task briefs, result status, evidence and review verdicts. |
| Coordinator | `.github/agents/coordinator.agent.md` | User-approved orchestration with bounded correction rounds. |
| Planner | `.github/agents/planner.agent.md` | Read-only implementation planning. |
| Developer | `.github/agents/developer.agent.md` | Approved implementation, tests and documentation. |
| Reviewer | `.github/agents/reviewer.agent.md` | Read-only review of a supplied diff. |
| Validation skill | `.github/skills/validate-change/SKILL.md` | Focused checks, synthetic report verification and relevant UI checks. |

The standards are available in the [repository](https://github.com/APozorska/Stockfolio/blob/main/.github/STANDARDS.md).

## Workflow and example prompts

### Coordinated workflow

Select **Coordinator** and describe the change:

> Coordinate a plan for an importer using a synthetic broker XLSX export. Identify missing format details.
> Wait for my approval before implementation, then coordinate validation and review.

The Coordinator delegates to the configured specialists in this order:

```text
Planner -> user approval -> Developer -> Reviewer
                               ^           |
                               +-- fixes --+
```

Only after you approve the specific plan does implementation start. The Coordinator allows at most two
correction rounds after initial implementation, each followed by review. Specialists run sequentially;
the Developer supplies the task-scoped diff and validation results to the read-only Reviewer.
New behavioral decisions or scope changes require your approval again.

Each delegation carries a goal, scope, approved decisions, acceptance criteria, inputs and limits.
Specialists return a status (`DONE`, `PARTIAL` or `BLOCKED`), summary, changes/findings, evidence and open issues.
The Reviewer adds `NO_FINDINGS` or `CHANGES_NEEDED`; incomplete reviews cannot be treated as successful.
This common format reduces lost context without adding another agent or skill.

Review depth follows the diff: **Light** for documentation/configuration-only changes, **Full** for behavior,
tests or mixed changes. Full review includes dependent call sites and financial boundary cases.
Neither depth requires numerical scores or a minimum number of findings.

Delegation requires the runtime to expose all three specialist profiles through its agent tool.
The specialists permit model invocation so they can be delegated to, but never delegate further themselves.
The Coordinator has read/search/delegation tools, not edit or execution tools.
Its instruction to use only these specialists is a workflow rule, not a runtime-enforced agent allowlist.

If profiles or delegation are unavailable, the Coordinator reports the blocker rather than substituting agents.
Use the manual workflow below instead. There are no Local-only `handoffs` fields or guaranteed UI handoff buttons.
The configuration describes an agent-driven workflow, not a durable workflow engine:
approval and round counts live in the conversation, and must be supplied again if context is lost.

### Improvement proposals

Planner, Developer and Reviewer may report concrete improvements noticed during their assigned work.
Each proposal includes evidence, expected benefit and a bounded change to specific files.
They do not run extra audits or invent suggestions to satisfy a quota.

At completion, the Coordinator checks evidence, removes duplicate or previously dismissed proposals,
and presents at most two opportunities separately from defects and blockers. Optional suggestions do not
make a review fail. There is no automatic implementation, backlog file or new branch category:
you choose whether to pursue a proposal, and a scope change requires a revised approved plan.
Directly selected specialists can present proposals under the same rules.

### Manual workflow

You can still select specialists yourself. When moving to a separate conversation, copy the approved plan
or review findings into it.

1. **Planner**

   > Plan an importer for a synthetic broker XLSX export. Do not implement it. Identify the source-format information
   > we still need, unsupported operations, duplicate handling and acceptance criteria for one PR.

2. Review the plan and resolve its open decisions. Select **Developer**.

   > Implement the approved plan below. Keep financial calculations in the domain modules, update the
   > relevant tests and documentation, and validate the change. [Paste the approved plan.]

3. Ask the Developer to use `validate-change`, or invoke `/validate-change` when the client supports it.
   It selects targeted checks and includes synthetic demo and UI verification for report workflow changes.

   The skill is a procedure, not a separate agent or a grant of tool access. A read-only agent cannot run
   validation commands. Availability of slash commands depends on the client and runtime.
   The reusable workflow lives in a skill rather than duplicate prompt files.

4. Select **Reviewer** and supply the diff through the client or as text.

   > Review the supplied diff for accounting, historical-date, privacy and CLI regressions.
   > Report concrete problems with file references. Do not edit files or run tests.

   Without access to the diff, the Reviewer asks for it rather than guessing changed lines.

5. Return confirmed findings to the **Developer** for fixes and relevant validation.
   Review the final diff yourself. Commits, pushes and PR creation require an explicit request.

## Privacy and limitations

Use only synthetic demo data and test fixtures. Do not attach private configuration, broker exports,
portfolio data or personal reports to AI conversations. Development instructions direct agents away from those
files, but they are not filesystem access controls.

Developer shell access is needed for tests and task-scoped diff inspection; it is not a sandbox and can modify files.
Read-only roles omit edit and execution tools, but effective tool restrictions must be checked in the runtime.
Keep normal permission prompts and human review enabled. Instructions and passing tests do not guarantee
correctness or replace review.

## Verify the setup

Run the repository configuration checks from the root using the project's Python environment:

```powershell
python -m pytest tests/test_ai_configuration.py
```

These tests check the intentionally flat frontmatter format used here, role tool restrictions,
delegation flags, discoverable names, protocol references and local Markdown links.
They do not implement a general YAML validator. If richer frontmatter is introduced, update the checks
to support its syntax explicitly. The existing GitHub Actions pytest workflow runs these tests too.

Static frontmatter and link checks do not prove that a client discovers or follows these configurations.
After loading them, verify in your own Copilot session:

- All four agents and the validation skill appear in workspace customizations.
- Coordinator exposes read/search/delegation tools, not editing or execution tools.
- Coordinator can invoke each named specialist profile, without substituting a built-in agent.
- Coordinator presents the plan and stops before implementation until you explicitly approve it.
- Developer provides an exact task-scoped diff, including new files, to the Reviewer.
- Correction rounds are sequential, stop after at most two rounds and report unresolved issues.
- Planner and Reviewer expose read/search tools, not editing or execution tools.
- Planner returns a plan without modifying files or issuing commands.
- Developer follows an approved synthetic task and reports actual test results.
- Reviewer uses a supplied diff and does not claim to have run tests.
- The validation skill can be loaded and uses the project's Python environment.
- Demo validation writes to a temporary path and does not access private inputs.

Record which checks were actually completed in the PR description, including unavailable client features.
