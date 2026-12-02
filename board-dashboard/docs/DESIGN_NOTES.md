# Design notes

Each design decision in the board-dashboard skill and where it comes from. Colours, fonts and sizes quoted here are evidence, not definitions: the only definition is `assets/tokens.json`.

Sources were fetched on 2026-12-01. Where a source could not be read it is listed at the end, not cited.

**Form and layout**

| Decision | Source |
|---|---|
| Title is who, what, when (entity, measure, period, basis); no evaluating words; a message sits in its own slot above the title and only in standalone mode | IBCS UN 2.1, UN 2.2 (ibcs.com/standards) |
| Order is title, subtitle, plot, source/notes; units and period in the subtitle | FT chart frame (unpkg.com/g-chartframe readme); ONS chart text (service-manual.ons.gov.uk/data-visualisation/guidance/chart-text) |
| Banks at a point in time: sorted horizontal bars | FT Visual Vocabulary, Ranking (github.com/Financial-Times/chart-doctor); IBCS UN 3.4 (structure runs vertically) |
| Over time: lines, oldest on the left | FT Visual Vocabulary, Change over time; IBCS axis direction |
| No pie, donut, gauge, radar, 3D | FT Visual Vocabulary on pies ("difficult to accurately compare"); IBCS SI 2.1 |
| No second y-axis; two aligned panels or an index | Datawrapper, "Why not to use two axes" (datawrapper.de/blog/dualaxis); ONS axes guidance |
| Bars start at zero; a truncated walk total carries a break mark | FT Visual Vocabulary ("must always start at 0"); ONS; JPMorgan 3Q26 slide 3 draws a zigzag at the base of truncated totals |
| Same measure, same scale across a row | IBCS CH 4.1, CO 5.1; Tufte, small multiples |
| Direct labels up to four series, a legend only beyond | UK Analysis Function charts guidance (four lines at most; avoid legends); Urban Institute style guide (five or six series) |
| Horizontal hairline grid only; no borders, backgrounds, shadows | Tufte, data-ink and chartjunk; IBCS SI 1, SI 2.1 |
| Sparkline in the key-ratio table, last point accented, range strip beside it | Tufte, sparklines (edwardtufte.com, sparkline theory and practice); IBCS CO 4.4 |
| Tables: hairlines, right-aligned figures, no vertical rules or stripes | IBCS SI 3.2; all five bank decks |
| Forecast: actual solid, forecast hatched, plan outlined | IBCS UN 3.2 |

**What large banks do in investor material** (3Q26 decks: JPMorgan, Bank of America, PNC, Citizens on sec.gov; RBC Q3 2026 from the PDF's text and drawing code, slides not viewed)

| Decision | Evidence |
|---|---|
| Bridge has no y-axis; every bar is labelled; totals at both ends look different from steps; "Other" last | RBC slide 23 (three NIM walks), JPMorgan slide 3, Citizens slide 5 |
| No red/green on walks; sign carried by the label | none of the walks seen uses red/green; RBC and JPMorgan use one hue family |
| Increase and decrease as blue and burnt orange, never red/green | Datawrapper on colour blindness ("blue is the safest hue"); WCAG SC 1.4.1 |
| Rates to two decimals, changes in whole bps | NIM is two decimals in every deck; changes are "+8 bps", "(3) bps" |
| Negatives in parentheses; plus sign only on variances | all five decks; IBCS UN 1.2 |
| Period labels "3Q26" for quarters (a token; RBC writes "Q3/26") | JPMorgan, Bank of America, PNC, Citizens |
| Footer names the basis (FTE), the source and a rounding note | every deck footnotes FTE or teb and "totals may not sum due to rounding" |
| Descriptive titles by default | JPMorgan, Bank of America, Citizens; PNC and RBC use message titles, which is why standalone mode exists |

**Colour and accessibility**

| Decision | Source |
|---|---|
| Text at least 4.5:1, marks at least 3:1 on the ground; peers in grey are context and rely on value labels | WCAG 2.2 SC 1.4.3, 1.4.11 (w3.org/WAI/WCAG22/Understanding) |
| Colour is never the only cue: median dashed, GSIB dotted, direct labels | WCAG SC 1.4.1 |
| Colour-blind separation tested by simulation, distance in OKLab; gates of 8 (simulated) and 15 (normal vision) | Machado, Oliveira and Fernandes 2009 (inf.ufrgs.br/~oliveira/pubs_files/CVD_Simulation); OKLab (bottosson.github.io/posts/oklab). No standard threshold exists; these are the gates of the validator used on the seed palette |
| Ordered tiers use a one-hue ramp; nominal series use the categorical set; text never wears a series colour | Economist, "Mistakes, we've drawn a few" (one colour plus intensity); Urban Institute |

**Engineering**

| Decision | Source |
|---|---|
| Skill format, names, size limits, paths | agentskills.io/specification; code.claude.com/docs/en/skills; docs.github.com/en/copilot/concepts/agents/about-agent-skills; code.visualstudio.com/docs/agents/reference/agent-skills-reference |
| Instructions file is insurance, not a guarantee | docs.github.com/en/copilot/how-tos/configure-custom-instructions/add-repository-instructions; VS Code custom-instructions reference |
| Chart library: Plotly basic bundle (scatter, bar; 1.19 MB minified at 4.3.1; MIT). Bridge drawn from bars with a base because the waterfall trace is only in larger bundles (finance, 1.3 MB). Subtitle support since 2.34 | unpkg.com/plotly.js@4.3.1/dist/README.md; registry.npmjs.org/plotly.js-basic-dist-min; plotly.js CHANGELOG |
| PNG rendered off-screen at a set width, height and scale | plotly.com/javascript/plotlyjs-function-reference (toImage) |
| Headless capture with `--headless`, `--screenshot`, `--window-size`, `--dump-dom`, `--virtual-time-budget`; old headless left Chrome in 132 | developer.chrome.com/docs/chromium/headless |
| Edge headless and remote debugging can each be disabled by policy, so every tier may fall through | learn.microsoft.com/deployedge (HeadlessModeEnabled, RemoteDebuggingAllowed) |
| Store Python: `python` alias only, no `py`, private temp and AppData | learn.microsoft.com/windows/python/faqs; Python docs, Using Python on Windows |

**Anti-patterns added from research** (beyond the seed list AP01 to AP25): AP26 value axis or legend standing in for labels on a walk; AP27 mixed negative formats; AP28 evaluating words in a title; AP29 dashed gridlines (dashes are reserved for median and forecast); AP30 colour assigned by rank, so a filter repaints the survivors; AP31 a light-to-dark ramp on unordered categories; AP32 newest period on the left of a chart axis; AP33 a value label on every point of a line.

**Where the house rules override a source.** IBCS CH 2.1 forbids broken axes; the house style allows a break mark on a truncated walk, as JPMorgan does. The generic chart method used for palette checks asks for a legend on every multi-series chart, rounded bar ends and a dark mode; the house rules (direct labels, flat marks, light only) win.

**Could not verify.** The Economist's original Medium article (read through a credited translation) and its style-guide PDF; any public FT house style guide; IBCS 1.2 and 2.0 rule numbering (rules are from the 1.1 web text); RBC's slides as rendered; NIM walks at JPMorgan, Bank of America and PNC (their 3Q26 decks have none).

**Settled during the build**

| Decision | Evidence |
|---|---|
| Chart library 4.3.1 (basic bundle) rather than the older 2.35.3 | A spike page under the strict policy rendered with zero violations; the bundle contains no `eval` and no `new Function`; the off-screen PNG came back at the exact slide size from a local file |
| Browser check by command-line flags, with Playwright used when present | Twenty of twenty headless runs returned a screenshot and the page's self-report; the Playwright path was run once in a throwaway environment and passed |
| A bank with an M&A break inside the period shown is left out of every peer median and band on every tab, yet still drawn and ranked | A cold trial pointed out that the rank chart and the trend chart otherwise show two different "peer medians" for the same date |
| The ratio strip exports at the slide width and its own height | A strip is a banner; a full-slide image of it would be mostly blank |
| Forecast is drawn on trend lines only (dashed after a divider) | No example needed forecast bars; hatched and outlined bars are left for when one does |
| Exported PNGs carry a density tag | Without it slide software assumes screen density and inserts the image at twice the stated inches |
