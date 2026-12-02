# Data contract and spec

Everything `scripts/build.py` reads. Files are UTF-8 CSV with a header row. A column not
listed here is an error. The build never changes these files.

Contents: project layout, config.json, entities.csv, metrics.csv, values.csv, lines.csv,
line_map.csv, reported.csv, spec.json, computed metric ids, what gets logged.

## Project layout

```
PROJECT/
  spec.json          what to show (you write this)
  config.json        where the data is and what to call its source
  config.local.json  optional, not committed: overrides for this machine (real data path)
  data/              the CSV files below (default for both data_path and mapping_path)
  dist/index.html    the built dashboard
  screenshots/       one PNG per view, written by check.py
  launch.py, launch.cmd   one-click build for people
```

## config.json

| Key | Meaning | Default |
|---|---|---|
| `data_path` | folder with `values.csv`, `lines.csv`, `reported.csv`. May be outside the project | `data` |
| `mapping_path` | folder with `entities.csv`, `metrics.csv`, `line_map.csv` (the files a person edits) | `data` |
| `output` | where to write the page | `dist/index.html` |
| `source` | where the numbers come from, in a few words, for example "Regulatory filings, company reports" or "Synthetic data from make_synthetic.py". Required | none |
| `synthetic` | `true` prints a synthetic-data notice on the page | `false` |
| `amount_unit` | unit of every $ figure in the CSVs: `usd`, `usd_k` or `usd_m`. Shown as whole $M | `usd_m` |
| `annualisation` | `actual/365` or `periods` (times four for quarters, twelve for months) | `actual/365` |

Real data: keep it outside the repository and point `data_path` at it in
`config.local.json`, or pass `--data FOLDER` to `build.py`.

## entities.csv (always required)

`entity,label,role,sets,break_periods`

| Column | Rule |
|---|---|
| `entity` | short id, unique |
| `label` | name shown on the page. Synthetic data: "Subject Bank", "Peer A", "GSIB 1" |
| `role` | `subject` (exactly one row), `peer` or `gsib` |
| `sets` | optional custom peer sets, separated by `;`. Each set gets its own median |
| `break_periods` | optional periods of an M&A discontinuity, separated by `;`. While the period shown contains the break, the bank is left out of every peer median and band (on every tab, so the median is one number) and named under the chart. It is still drawn and ranked |

## metrics.csv (the mapping a person edits; needed with values.csv, not needed for lines.csv)

`metric,label,unit,basis,pair,parent,amount,rank_from,order`

| Column | Rule |
|---|---|
| `metric` | id used in `values.csv` and `spec.json` |
| `label` | measure name shown on the page; neutral words only |
| `unit` | `rate` (margins, yields, costs: two decimals, changes in bps), `pct` (other percentages: one decimal), `usd_m`, `x`, `bps`, `count` |
| `basis` | `fte`, `reported` or blank |
| `pair` | the same measure on the other tax basis. Both rows must point at each other |
| `parent` | for a $ component: the $ total it is part of. The page then shows its share of parent by default |
| `amount` | for a ratio: the $ metric printed as its small second line |
| `rank_from` | `highest` (default) or `lowest`, which changes the wording to "3rd lowest of 13". Leave it blank unless the user asks: a rank is a position by value, not a verdict, including for cost and efficiency measures |
| `order` | number; order of components in a stack |

## values.csv (peer panels)

`period,entity,metric,value,flag`

- `period`: `2026Q3` or `2026-09`. One frequency per dashboard; no gaps.
- `value`: a number. Blank means there is no value.
- `flag`: blank, `NR` (not reporting), `NA` (not applicable) or `F` (forecast). A row
  flagged `NR` or `NA` has a blank value. A blank value with no flag is reported as
  "missing". Forecast rows may run past the last actual period; they extend the
  subject's line only, dashed.
- One row per period, entity and metric. A duplicate stops the build.
- A data file that has only its header row (the template from `--init`) is ignored.

## lines.csv and line_map.csv (margin, funding mix, bridge for one bank)

`lines.csv`: `period,line,balance,income`
- `balance`: average balance for the period. Blank for income-only lines.
- `income`: interest for the period, not annualised. Asset income positive; funding
  expense entered as a positive number.

`line_map.csv`: `line,label,side,tier,tier_label,order,scope`

| Column | Rule |
|---|---|
| `side` | `asset` (earning asset), `funding`, `income` (income only: fees, hedges, adjustments; may be negative), `fte` (tax-equivalent adjustment, counted on the FTE basis only) |
| `tier` | group for the stack and the bridge. Required for `asset` and `funding` |
| `tier_label` | name shown for the tier |
| `order` | number; tiers appear in this order, cheapest funding first |
| `scope` | `both`, or `consolidated` for a line that exists only in the consolidated figures |

Do not include subtotal rows. Every line that moves the margin must be its own row,
because the bridge has no balancing bar.

## reported.csv (optional control totals)

`period,scope,basis,measure,value`: `scope` is `consolidated` or `standalone`; `basis`
is `fte` or `reported`; `measure` is `nii` or `base` (earning assets), in $. Give $
totals, not a rounded ratio. When present, the lines must reach these totals within the
tie tolerance or the build stops.

## spec.json

Only these keys exist. An unknown key stops the build and the message lists the allowed ones.

| Key | Values | Default |
|---|---|---|
| `mode` | `live` or `standalone` | `live` |
| `topic` | a few plain words for the page title, after the entity name | required |
| `as_of` | `latest` or a period | `latest` |
| `controls` | up to three of `basis`, `window`, `gsib`, `peer_set` | none |
| `windows` | list of up to four period counts (whole numbers, none longer than the history in the data); the first is the default. More than one needs `window` in `controls` | `[8]` |
| `peer_sets` | set names from `entities.csv` (`peers` means all peers). Needs `peer_set` in `controls` | none |
| `include_ma_banks` | `true` keeps banks with a break in the pooled statistics | `false` |
| `views` | list of views, see `layouts.md` | required |
| `allow` | anti-pattern ids to waive | none |

Each view has `id` (lower-case letters, digits, hyphens), `tab` (the tab label) and
`layout`, plus the keys that layout takes. There is no key for a title, a headline, a
note, a colour or a size.

## Computed metric ids (available when lines.csv exists)

`nim` (net interest margin), `asset_yield`, `funding_cost`, `nii` (net interest income
for the period, $M), `earning_assets`. Do not define metrics with these ids.

## What gets logged

Every file read, every mapped line with no rows, every bank left out of a median and
every waived rule appears in the build output and in the Data checks view. Coverage is
reported for each measure a view shows, for the banks that enter its median or rank;
measures that are in the files but shown by no view are named in the run log. Nothing is
dropped silently.
