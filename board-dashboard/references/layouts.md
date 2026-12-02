# Layouts

One layout per view. Each lists its slots, the house function that fills each slot, the
keys it takes in `spec.json`, what the subtitle contains, and what is forbidden.

Every view has exactly one view heading (panel titles under it are smaller) and at most
two charts per row. Page controls (tax
basis, period, GSIB median or peer set) sit in the bar under the tabs; a view may add up
to two display toggles on its heading line. Titles and subtitles are written by the
build from the data.

## overview

Use for: the first tab of a peer dashboard.

| Slot | Function | Spec key |
|---|---|---|
| Top strip | `ratioStrip`: up to five headline ratios with $ second line, peer median, rank | `strip`: metric ids |
| Table | `keyRatioTable`: value, peer median, GSIB median when switched on, rank, trend sparkline, peer-range strip | `table`: metric ids |

```json
{"id": "overview", "tab": "Overview", "layout": "overview",
 "strip": ["nim_fte", "eff_fte"], "table": ["nim_fte", "eff_fte", "roaa", "dep_nib"]}
```

Subtitle states: unit, basis, period, that medians exclude the subject, what the
sparkline and range strip show.
Forbidden: a $ level as a strip figure (give it a `parent` so it shows as a share);
more than five strip figures; cards.

## peer

Use for: where the subject stands at one date.

| Slot | Function | Spec key |
|---|---|---|
| One to four panels, two per row | `rankBars`: sorted horizontal bars, subject highlighted, dashed median line, values in a right-aligned column | `metrics`: one to four ids from `metrics.csv` |

```json
{"id": "peer", "tab": "Peer rank", "layout": "peer", "metrics": ["nim_fte", "eff_fte"]}
```

Subtitle states: unit, basis, period, ranking order, size of the peer set, that the
median excludes the subject. The note under the chart gives the rank in words and names
any bank without a value and any bank left out of the median for an M&A break.
Forbidden: percentiles; a $ level as the ranked measure; metrics computed from `lines.csv`.

## trend

Use for: a measure over time, with or without peers.

| Slot | Function | Spec key |
|---|---|---|
| Optional top strip | `ratioStrip` | `strip` |
| One to four panels, two per row | `trendLine`: subject line, dashed peer median, shaded middle half of peers, end-of-line labels | `metrics` |

```json
{"id": "trend", "tab": "Trend", "layout": "trend", "metrics": ["nim_fte", "cod"]}
```

Toggles added automatically when peers exist: individual banks (grey lines) and axis
fitted to the peer range. For `nim` from `lines.csv` the thick line is consolidated and
the thin line standalone.
Subtitle states: unit, basis, number of periods and the last period, what the dashed
line and the shading are.
A $ level such as `nii` may sit beside a rate as its own panel: that is the house answer
to "two measures on one chart".
Forbidden: a second y-axis; a $ component that has a `parent` in the same view as other
trend charts (it brings a share/$ toggle; give $ components their own view); more than
four panels.

## composition

Use for: parts of a whole over time.

| Slot | Function | Spec key |
|---|---|---|
| One wide panel | `stack`: stacked columns up to eight periods, stacked area from twelve; labels at the right edge; "Other, net" band for any remainder | `stack`: `"funding"` (tiers from `line_map.csv`) or the id of a $ total in `metrics.csv`; its bands are the metrics whose `parent` column names that total. `order`: `ordered` (default) or `unordered` |

```json
{"id": "funding", "tab": "Funding mix", "layout": "composition", "stack": "funding"}
```

Default is share of total; a toggle switches to $M.
Subtitle states: what the shares are a share of, the periods, that bands sum to the total.
Forbidden: more than five ordered tiers plus "Other, net"; a pie or donut.

## bridge

Use for: why the margin changed between two dates.

| Slot | Function | Spec key |
|---|---|---|
| Wide panel | `bridge`: total at each end, one bar per effect, connectors, a label on every bar, break mark when the base is cut | `scope`: `headline` (default), `consolidated`, `standalone`; `mix_detail`: `tier` (default) or `side` |
| Under it | reconciliation table, drawn automatically | none |

```json
{"id": "bridge", "tab": "NIM bridge", "layout": "bridge"}
```

The window is the period control. The walk covers that many period-to-period changes
and ends at the last period: 12 months compares a month with the same month a year
earlier, 4 quarters with the same quarter a year earlier, 1 period with the one before.
The data must reach back one period further than the longest window.
Subtitle states: % at the ends and bps for the steps, basis, periods, the method.
Forbidden: a balancing bar; a value axis.

## checks

Every build has this view; it is added for you if the spec leaves it out.

| Slot | Function |
|---|---|
| Wide panel | `checksTable`: counts by status, every check that is not a pass, banks left out of pooled statistics, skipped rows, waived rules, inputs, run log |

```json
{"id": "checks", "tab": "Data checks", "layout": "checks"}
```

Forbidden: colouring anything except failures.

## custom

Use only when no layout above fits. List house calls; each fills one slot.

```json
{"id": "returns", "tab": "Returns", "layout": "custom",
 "slots": [{"fn": "trendLine", "metric": "roaa"}, {"fn": "rankBars", "metric": "rotce"}]}
```

`fn` is one of `rankBars`, `trendLine`, `stack`, `bridge`, `ratioStrip`,
`keyRatioTable`. A slot takes the same keys as the matching layout (`metric`,
`metrics`, `stack`, `order`, `scope`, `mix_detail`). Up to four slots.

A custom view may also name a `script` file. That script receives `house`, `data` and
`slots` and may call only the seven `house.*` functions. It cannot reach the page or the
chart library, and it must pass the same lint. Prefer slots; use a script only when the
user asks for something the slots cannot express.
