# Anti-patterns

What a generic dashboard does by default, why it fails in front of a board, and what the
house does instead. `scripts/check.py` enforces every row marked **Lint: yes**.

A rule can be waived only by naming its id in `spec.json` under `"allow"`, for example
`"allow": ["AP11"]`. The waiver is printed in the check report and in the Data checks
view. AP21 and AP34 cannot be waived; neither can integrity or reconciliation.

Limits such as the smallest text size or the largest number of series are tokens in
`assets/tokens.json` under `limits`; this file names the token instead of repeating
the number.

| Id | Banned default | Why it fails | Do instead | Lint |
|---|---|---|---|---|
| AP01 | Grid of KPI cards with icons, shadows, rounded corners | Every number shouts equally; nothing says how the bank compares | `ratioStrip` (at most `limits.max_strip` figures) or `keyRatioTable`: value, peer median, rank | yes |
| AP02 | Chart-library default colours; any colour or font written by hand | The page stops looking like one house; meaning of colour drifts | Tokens only. Subject in the accent, peers neutral, median in ink | yes |
| AP03 | Gradients, shadows, glass, corner radius above `limits.max_radius_px` | Decoration competes with data | Flat fills, hairline rules | yes |
| AP04 | Pie, donut, gauge, radar, 3D | Angles and areas cannot be compared accurately | Ranked bars, a stack that sums to the whole, or a table | yes |
| AP05 | Emoji and decorative icons | Reads as a consumer app | None | yes |
| AP06 | Generic title: Dashboard, Overview, Analytics | Says nothing about what is shown | Entity, measure, period, basis | yes |
| AP07 | Everything the same weight | The reader cannot find the headline | Exactly one page title, one headline per view | yes |
| AP08 | Two y-axes on one chart | The two scales are arbitrary, so the crossing points mean nothing | Two aligned panels, or index both series | yes |
| AP09 | Boxed legend | Eyes travel between legend and line | Direct labels up to `limits.max_direct_labels` series; an unboxed wrapping legend beyond that | yes |
| AP10 | Vertical gridlines, chart borders, tinted plot background | Ink that is not data | Horizontal hairlines only | yes |
| AP11 | Rotated or truncated labels | Slow to read; cut names mislead | Horizontal bars, wrapped labels | yes |
| AP12 | A $ level as the headline of a peer view | Size is not performance; big banks always win | Ratio first; $ as a small second line; $ components default to share of parent | yes |
| AP13 | Missing unit, basis or period | The number cannot be quoted | Unit, period and basis in every chart subtitle; source below | yes |
| AP14 | Red and green on moves with no good or bad direction; traffic-light tables | Judgement disguised as colour; fails for colour-blind readers | Neutral ink. Colour only failures and the signed steps of a bridge, and those with the `color.increase` and `color.decrease` tokens, never red and green | yes |
| AP15 | Precision noise | Suggests accuracy that is not there | The format table by metric type in tokens (`format.types`) | yes |
| AP16 | Narrative or "insight" boxes in live mode | The tool shows, the presenter tells | None in live mode; template headlines in standalone mode only | yes |
| AP17 | A bar not starting at zero, or a truncated walk total, without a break mark | Length no longer equals value | Zero baseline, or a visible break mark on walk totals | yes |
| AP18 | Rainbow colours on ordered tiers; more than `limits.max_series` series | Order is lost; lines cannot be told apart | One-hue ramp for ordered tiers; highlight one series and grey the rest, or small multiples | yes |
| AP19 | Animation; key numbers only in a tooltip | A board pack is read on paper and on a projector | Static first; hover adds detail only | yes |
| AP20 | Sidebar navigation, modals, more than `limits.max_controls` page controls or `limits.max_view_toggles` toggles in a view | The reader has to operate the page before reading it | Top tabs, a short control bar | yes |
| AP21 | Any external address, CDN or web font | Breaks offline; leaks that the file was opened | Vendored library, system fonts, zero requests | yes |
| AP22 | The same measure drawn on different scales side by side | Invites a false comparison | Shared scale across the row | yes |
| AP23 | Zebra stripes, heavy table borders | Borders outweigh the numbers | Hairlines, right-aligned tabular figures | yes |
| AP24 | Every bank as a line of equal weight | Spaghetti; the subject disappears | Subject, median, middle-half band; individual banks on demand in grey | yes |
| AP25 | Centred layout and titles | Scanning starts at the left edge | Left-aligned | yes |
| AP26 | A walk read from a value axis or legend | Steps of a few basis points cannot be read off an axis | Label every bar; totals at both ends; no value axis | yes |
| AP27 | Negatives written two ways on one page | Minus signs and parentheses read as different things | One negative format (`format.negative`); a plus sign on variances only | yes |
| AP28 | Evaluating words in a title: strong, weak, improved | A title is a label, not a verdict | Neutral title; in standalone mode the headline slot carries a factual sentence | yes |
| AP29 | Dashed gridlines | Dashes mean median or forecast here | Solid hairline grid | yes |
| AP30 | Colour assigned by rank, so a filter repaints the survivors | The reader learned "blue is the subject" | Colour follows the role: subject, peer, median, GSIB | no |
| AP31 | A light-to-dark ramp on categories with no order | Implies a ranking that is not there | Ramp for ordered tiers only (`"order": "ordered"`); otherwise the categorical set | no |
| AP32 | Newest period on the left of a chart axis | Time reads left to right | Oldest left, newest right | yes |
| AP33 | A value label on every point of a line | Labels bury the shape | Label the end of the line; the axis carries the rest | yes |
| AP34 | The chart library called outside `house.js` | House style is bypassed | Call `house.*` functions only | yes |
| AP35 | Text smaller than `limits.min_text_px` | Unreadable on a projector and when pasted into a slide | The type scale in tokens | yes |

## How each rule is checked

- **Written evidence**: the checker reads the page with an HTML parser and searches the
  markup, styles and scripts outside the verified house blocks.
- **Declared evidence**: `build.py` writes a manifest saying, for every figure, its unit,
  basis, period, series count, axes and whether bars start at zero.
- **Rendered evidence**: when a browser is available, the page reports what it actually
  drew (colours, fonts, smallest text, trace types, axes) and the checker compares that
  with tokens.

AP30 and AP31 are not linted: both need judgement about what the categories mean. The
house functions make them hard to do by accident, because colour is assigned by role
and the ramp is used only when the spec says the tiers are ordered.
