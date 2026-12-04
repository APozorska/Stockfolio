# Contribution standards

These standards apply to human contributors and AI coding agents.

## Branch names

Use `<type>/<short-description>` with an English description in lowercase kebab-case.

| Prefix | Main purpose | Example |
|---|---|---|
| `feature/` | Add a feature. | `feature/ai-setup` |
| `fix/` | Fix a bug. | `fix/duplicate-transactions` |
| `docs/` | Change documentation only. | `docs/import-guide` |
| `refactor/` | Restructure code without changing its behavior. | `refactor/report-builder` |

Choose the prefix by the main goal of the PR, not by every file it changes. Keep one coherent PR per branch.
Tests, documentation and workflow changes supporting a feature belong on the same feature branch; they do not
need separate `test/` or `ci/` prefixes. Do not introduce `chore/`, `maintenance/`, `config/` or `update/` prefixes.

## Commit messages

Use a single concise English title in the imperative, matching the repository's existing style.
Do not add a message body, bullet lists, trailers or `Co-authored-by` attribution.
Apply this format both when suggesting a commit message and when creating a commit.

Example:

```text
Add AI-assisted development setup
```

Create commits only when explicitly requested. A commit request does not authorize a push or PR creation.

## Python docstrings

Use Google-style sections and follow [PEP 257](https://peps.python.org/pep-0257/).
Existing docstrings already use `Args:`, `Returns:`, `Raises:` and `Attributes:`.

- Write docstrings in English with triple double quotes (`"""`).
- Start with a short summary ending in a period. For functions and methods, describe the operation, such as
  "Return", "Load" or "Calculate".
- Use a one-line docstring when it fully explains the contract.
- For longer docstrings, put the summary on the opening line, leave a blank line before additional content,
  and put the closing quotes on their own line.
- Add `Args:`, `Returns:`, `Raises:` and `Attributes:` only when they explain useful information.
  Indent section entries by four spaces and continuation lines by a further four spaces.
- Do not repeat type annotations. Explain meaning, units, constraints and behavior instead.
- Document important financial assumptions: currency, fee treatment, cost basis and rounding.
- Explain date boundaries, ordering, missing-data behavior and relevant exceptions when they affect callers.
- Describe the contract, not the implementation steps. Avoid redundant docstrings for obvious private helpers
  and trivial accessors; document non-obvious behavior regardless of visibility.
- Apply the standard to new and updated docstrings. Do not reformat unrelated existing docstrings.

### Short docstring

```python
def find_latest(self, ticker: str, as_of: date) -> ClosingPrice | None:
    """Return the latest closing price on or before `as_of`, or None."""
```

### Extended docstring

The following illustrates the existing update parser's contract:

```python
def parse(self, text: str) -> list[RawUpdate]:
    """Split text into dated portfolio updates.

    Args:
        text: Update content with a DATE: line before each portfolio header.

    Returns:
        One update per DATE: line, in input order.

    Raises:
        ValueError: No updates, an invalid date, text before the first DATE: line,
            or an update with missing content or no recognized portfolio header.
    """
```

For data models, use `Attributes:` to explain fields whose meaning is not clear from their names and types.
