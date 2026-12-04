---
name: validate-change
description: Validate Stockfolio changes with focused tests and, for report workflow changes, an isolated synthetic demo and relevant UI checks.
---

# Validate a change

Follow [project instructions](../../copilot-instructions.md) and [standards](../../STANDARDS.md).
This procedure needs command execution. In a read-only agent, propose commands without running them.

1. Identify changed behavior and inspect nearby tests. Use the existing Python environment from the repository root.
2. Choose the smallest check covering the change:
   - Accounting: affected files under `tests/portfolio/`.
   - Prices: `tests/prices/test_price_book.py` and the CSV tests affected by the change.
   - Tracked inputs: affected files under `tests/updates/`.
   - Comparisons: affected files under `tests/analysis/`.
   - Reports: affected files under `tests/report/`; add `tests/test_run.py` for CLI orchestration changes.
   - Workspace behavior: `tests/test_workspace.py` and dependent CLI cases.
   Inspect the exact cases; these are starting points, not mandatory full-directory runs.
3. Run related selectors in one command, for example:
   `python -m pytest tests/portfolio/test_ledger.py tests/portfolio/test_valuation.py`.
   Do not run multiple pytest processes concurrently: the shared `--basetemp` is cleared on each run.
4. For documentation-only changes, check links and commands; do not run Python tests unless relevant.
   For agent/skill changes, also check frontmatter, directory names and intended tool restrictions.
   Run `python -m pytest tests/test_ai_configuration.py` for repository AI configuration changes.
   Static checks do not prove runtime discovery or agent compliance.
5. Surface failures. Fix regressions caused by the change; identify unrelated failures without expanding scope.
   Escalate to broader tests only when targeted results or shared behavior justify it.
6. For report, CLI or export workflow changes, follow the synthetic demo procedure below.
   Run `git diff --check` for whitespace errors.

Do not add test dependencies just to validate configuration. Never use private inputs.
Report exact commands, pass/fail results and checks not performed, including reasons.

## Verify the synthetic demo

Consult the [report documentation](../../../docs/report.md). Run these checks only when the change affects
the report workflow; do not generate a report for unrelated or documentation-only changes.

1. Select a unique temporary HTML destination outside the repository. Do not overwrite an existing report.
2. From the repository root, run:
   `python -m stockfolio.run report --demo --output-path <temporary-html-path>`.
   Use the project's Python environment. The demo defaults to 2026-10-14.
3. Verify successful exit and a non-empty HTML file. Check that `const DATA =` contains valid JSON,
   `as_of` is `2026-10-14`, both data sources are present and timeline points exist.
   Confirm template placeholders `/*STYLE*/` and `/*SCRIPT*/` have been replaced.
4. Use focused tests for changed options or boundary dates. For Excel/archive checks, prefer temporary test
   fixtures over writing to existing demo export destinations; `--output-path` does not redirect Excel.
5. For UI changes, use available browser tools to open the synthetic report. Check the changed interaction,
   date selection, theme switching and narrow-screen layout as applicable.
   If browser tools are unavailable, report visual verification as not performed. Do not substitute a file
   existence check for a UI check.
6. Remove only the temporary output you created. Do not remove existing reports or broad directories.

Never run the private report command, open `stockfolio.toml` or inspect personal data.
Include data checks, visual checks and any failures or limitations in the validation summary.
