# Finance conventions

How the numbers are computed and written. All of it is implemented in
`scripts/compute.py` and `scripts/common.py`; nothing here needs to be re-done by hand.

## Number formats

Set once in `assets/tokens.json` under `format`.

| Metric type (`unit`) | Shown as | Example |
|---|---|---|
| `rate`: margins, yields, costs of funds, any measure whose change is quoted in bps | two decimals, percent sign | 3.24% |
| `pct`: every other percentage | one decimal, percent sign | 58.2% |
| change in a `rate` | whole basis points, plus sign on increases | +4 bps |
| `usd_m` | whole millions, thousands separator | $1,234M |
| `x` | one decimal | 1.3x |
| negative | parentheses | (3) bps, ($12M) |
| no value | the `format.missing` token | n/a |

The reconciliation table under a bridge shows one more decimal than the bars so the
reader can see that the parts add up. Periods are written as in bank decks: "3Q26" for a
quarter, "Nov 2026" for a month.

## Peer statistics

- **Peer median**: the median of the peers that have a value. The subject is never in
  it. A GSIB is never in it. A custom peer set has its own median.
- **GSIB median**: the median of the GSIBs only, drawn as a dotted line.
- **Middle half of peers**: from the lower to the upper quartile of the same peers
  (linear interpolation between ranks). Shown as the shaded band on trends.
- **Rank**: counted over the subject plus the peers that have a value. "3rd highest of
  13" means two peers are higher. Equal values share the better rank and read "Tied 3rd
  highest". Set `rank_from` to `lowest` in `metrics.csv` to count from the bottom. There
  are no percentiles.
- **A bank without a value** is left out of that period's median and rank, named under
  the chart and listed in Data checks as not reporting, not applicable or missing.
- **M&A discontinuity**: while the period shown (the window control) contains a bank's
  break period, that bank is left out of every peer median and band, on every tab, so
  "the peer median" is the same number on the rank chart, the table and the trend. The
  bank is named under each chart. It is still drawn as a bar, still counted in the rank
  and still available as an individual line.

## Tax basis

Net interest margin and efficiency default to the fully taxable-equivalent (FTE) basis.
The as-reported twin is linked with `pair` in `metrics.csv`. One page control switches
every paired measure together, and the basis is written in each affected title and
subtitle. A measure with no twin is unaffected and carries no basis label. A missing
twin is never replaced by the other basis.

## Dollars and shares

Peer views lead with ratios. A ratio may name an `amount`, printed as its small second
line. A $ component names its `parent`; the page shows the component as a share of that
parent, and a toggle switches to $M.

## Consolidated and standalone

Consolidated is the headline. Standalone sits beside it: as the second line under the
strip figure, as the thin line on the margin trend, and as the memo row of the
reconciliation table. A line that exists only in the consolidated figures has `scope`
`consolidated` in `line_map.csv`.

## Margin

For a period: net interest income is asset income plus income-only lines less funding
expense (plus the FTE adjustment on the FTE basis). The base is the sum of earning-asset
balances. Margin = annualised net interest income / base. Annualisation is actual/365
by default (`config.json`).

## The bridge

Chain-linked rate and mix, period by period, with interaction as its own bar.

For each line: weight w = balance / base, rate r = annualised income / balance, sign
plus for assets and minus for funding. Between consecutive periods:

```
mix         = sign x (w1 - w0) x r0
rate        = sign x w0 x (r1 - r0)
interaction = sign x (w1 - w0) x (r1 - r0)
```

Income-only lines contribute the change in income / base. The three effects of every
line and period are added up over the window and rolled into bars: asset yields, asset
mix, funding costs, one mix bar per funding tier, other income, consolidation
adjustments, interaction. A window of N periods is N period-to-period changes ending at
the last period, so 12 months is a year-on-year walk.

- **No plug.** Start plus bars equals end exactly, by algebra. The build fails if it
  does not hold to the `limits.bridge_tie_bp` token.
- **Reported totals.** If `reported.csv` is supplied, the lines must reach those totals
  within the same tolerance. A gap means a line is missing: add it.
- **A product that starts or runs off** takes the neighbouring period's rate, so its
  whole effect shows as mix.
- **Reading a mix bar.** Mix is measured against a rate of zero. A funding tier that
  grows as a share of the base shows a negative bar equal to the cost it adds; the tier
  it displaced shows the offsetting positive bar. Read the mix bars together.
- **A tier that costs nothing** in every period has no mix bar.

## Stacks

Bands follow the order in the mapping. Whatever the bands do not explain is drawn as
"Other, net", so the stack always sums to the total. Its size is reported in Data
checks and fails (without stopping the build) above the `limits.stack_residual_pct` token.

## Check statuses

`pass`, `fail`, `not reporting`, `not applicable`, `missing`. Only `fail` is coloured.
Passes are shown as a count. A blocking failure (a bridge that does not tie, lines that
miss a reported total, a stack that does not sum) stops the build and nothing is
written. Other failures are shown and counted.

## Modes

- **live** (default): no narrative, no interpretive titles, no annotation that draws a
  conclusion. Titles are entity, measure, period, basis.
- **standalone**: each view gets one factual headline built by template from computed
  numbers, for example the margin at each end and the size of each group of effects.
  It is never free text.
