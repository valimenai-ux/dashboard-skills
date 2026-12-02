# Chart selection for bank finance data

One rule per question. Find the question the reader is asking, use the layout named.
If one number answers the question, do not draw a chart: put it in the strip.

| The reader asks | Use | Layout |
|---|---|---|
| How does the bank compare with peers on one measure today? | Sorted horizontal bars, subject highlighted, dashed peer median, values in a right-aligned column | `peer` |
| How does it compare on many measures today? | Key-ratio table: value, peer median, rank, sparkline of recent periods, peer-range strip (low to high, tick at the median, dot at the subject) | `overview` |
| How has a measure moved over time? | Line, oldest period on the left | `trend` |
| How has it moved against peers? | Subject line, dashed peer median, shaded middle half of peers, labels at the line ends | `trend` |
| Why did the margin change between two dates? | Bridge: totals at both ends, a bar per effect labelled in bps, connectors, break mark on a cut base, reconciliation table underneath | `bridge` |
| What is the funding or deposit mix, and how is it shifting? | Stack that sums to the total: columns up to eight periods, area from twelve, labels at the right edge | `composition` |
| Two measures in different units, together? | Two panels in one row sharing the time axis. Never a second y-axis | `trend` with two metrics |
| Actual against forecast? | One line: solid for actual, dashed for forecast, a divider and the words "Actual" and "Forecast". Flag forecast rows `F` in `values.csv` | `trend` |
| What is the one headline number? | No chart. A strip figure with its peer median and rank | `overview` or a `strip` on `trend` |
| Did the data reconcile? | Checks table | `checks` |

## Rules behind the table

- **Position beats angle and area.** Bars and lines on a common scale are read
  accurately; slices, rings, dials and bubbles are not. That is why there is no pie,
  donut, gauge or radar.
- **Structure runs down the page, time runs across it.** Banks or products at one date
  are horizontal bars; periods are always on the horizontal axis.
- **Bars start at zero.** A walk whose totals would dwarf the steps cuts the base and
  shows a break mark.
- **Same measure, same scale.** Panels of one measure in a row share an axis range.
- **Label the mark, not a legend.** Up to four series are labelled at the line end. Past
  six series, highlight the subject and grey the rest.
- **Ratios before dollars in peer views.** A $ level ranks banks by size; a ratio ranks
  them by performance. $ appears as a small second line.
- **Ordered tiers take the one-hue ramp** (cheapest funding lightest). Unordered
  categories take the categorical set. The unclassified remainder is always the grey
  "Other, net" band.
- **Scenario notation.** Actual is a solid line; forecast is the same line, dashed,
  after a divider. A forecast never redraws history.

## How many

The build enforces these; you do not need to look the numbers up. They are tokens in
`assets/tokens.json` under `limits`.

| Thing | Limit (token) |
|---|---|
| Strip figures | `limits.max_strip` |
| Series in one chart | `limits.max_series`; grey individual-bank lines count as one |
| Directly labelled series | `limits.max_direct_labels` |
| Stack bands including "Other, net" | `limits.max_stack_tiers` |
| Columns before a stack becomes an area | `limits.max_stack_columns` |
| Panels per row | two |
| Page controls, view toggles | `limits.max_controls`, `limits.max_view_toggles` |
