# Tracked data

Tracked updates describe the model portfolio you follow. Copy them into a text file and import them to build its
allocation history.

## Import file

Copy updates into a UTF-8 text file. Put a `DATE:` line before every update:

```text
DATE: 2026-11-20

Weekly update             <- text before the header is ignored

95:5 EQUITY:OPTIONS RATIO
...

DATE: 2026-11-27

95:5 EQUITY:OPTIONS RATIO
...
```

```powershell
python -m stockfolio.run import-updates
python -m stockfolio.run import-updates "D:\Exports\other-weeks.txt"
```

Place one `.txt` file in `<workspace>/imports/updates/` to use the default selection. An explicit path overrides
the folder and may select a file from anywhere. The import stops when the folder has no text file or more than one.

The import stops with an error, and adds nothing, when a date is invalid, text appears before the first `DATE:`
line, or an update has no portfolio header. Updates already in the workspace are skipped, so the same file can be
imported again after adding new weeks. Unrecognized lines are listed, and the update is still imported.

## Update content

```text
95:5 EQUITY:OPTIONS RATIO                           header, required as the first line
7 POSITIONS                                         optional
LISTING FORMAT: ...                                 ignored

SEMICONDUCTORS - 34%                                category, upper case; the weight is optional
20% - $ACME* @ $48.20                               weight, ticker, * = core, @ share cost basis
14% - $BOLT @ $22.10 + Mar '27 $25C @$2.40          options after +
6% - $HALO @ $18.30 (NEW) + Feb '27 $20C @$1.50 and $22C @$0.90
8% - $FLUX (options only) Jan '27 $40C @$3.10       no share cost basis: options only
20-22% - $ACME*                                     a range counts as its midpoint
Negligible - $DYNE @ $14.75                         weight 0
12-13%: $ABC* - $10.00                              older style: cost after " - "
1-2%: $XYZ - Core (+ $5C Dec '26) - $20.00          older style: "- Core" marks a core position

HEDGES: $INDEX Dec '26 $500P @$9.80 - 2%            a hedge gets its own HEDGES category

CASH: 18%                                           the last parsed line; "CASH - 18%" and a negative value also work
Anything below the cash line is ignored.
```

- Bold markers (`**`), chat mentions and blank lines are ignored.
- Tickers use up to six uppercase letters or periods, starting with a letter. Unsupported symbols are reported
  as unrecognized lines, not shortened to another ticker.
- A position before the first category belongs to an uncategorized group.
- Share costs may use a comma as the thousands separator, e.g. `@ $1,250.00`.
- A ticker listed in several categories counts with the sum of its weights in the comparison.
- Options are kept as written, e.g. `Mar '27 $25C @$2.40`. They are shown in the report but not analyzed.
- The tracked weight of a ticker with options is treated as a share allocation in the rebalancing estimate.
