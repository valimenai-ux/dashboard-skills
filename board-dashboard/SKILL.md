---
name: board-dashboard
description: Builds bank finance dashboards as one offline HTML file in a fixed house style a CFO or investor relations team can put in front of a board. Use this skill whenever the user asks for a dashboard, a chart, a peer view or peer comparison, a NIM bridge or walk, a funding or deposit mix, ALCO or board visuals, or any HTML report with charts, even if they do not say "dashboard". You write a spec.json and CSV files; the bundled scripts draw, reconcile, lint and screenshot the result. Do not hand-write chart code, CSS or colours when this skill is available.
compatibility: Python 3.9 or newer, standard library only. No network. Edge or Chrome is used for screenshots if installed.
---

# Board dashboard

You produce one offline HTML dashboard for a bank finance audience. Your whole job is:
a `spec.json` that says which views to show, and data in the CSV contract. The scripts in
this folder apply the house style, compute every number, reconcile, lint and screenshot.

Why it works this way: written style rules do not hold, so the look lives in code. If
you write chart code, CSS, a colour, a font or a size, the check fails. Do not try.

## Paths and commands

- `SKILL` below means the folder that contains this file, usually
  `.claude/skills/board-dashboard` or `.github/skills/board-dashboard` under the folder
  you are working in, or the same under `~/.claude/` or `~/.copilot/`. `PROJECT` is the
  dashboard's own folder.
- Use `python` on Windows and `python3` on macOS or Linux. If one is not found, try the other.
- Paths use forward slashes on every system.

## Steps

Follow in order. Do not skip a step. Do not ask the user to confirm routine steps.

1. **Find the data.** List the files the user pointed to. Read only headers and a few
   rows. If the user has not said where the data is, ask once. Never invent data. Never
   print rows of real data into the chat.
2. **Create the project** (skip if `PROJECT/config.json` exists):
   `python SKILL/scripts/build.py --init PROJECT`
   It writes `config.json`, the launchers and header-only CSV templates in `PROJECT/data/`.
3. **Read `SKILL/references/data-contract.md`.** It defines every CSV column and every
   `spec.json` key. Then put the data into `PROJECT/data/` in that contract, replacing
   the templates you need (a template left with only its header is ignored):
   - Peer comparison: `entities.csv`, `metrics.csv`, `values.csv`.
   - Margin, funding mix or bridge for one bank: `entities.csv`, `lines.csv`,
     `line_map.csv`, and `reported.csv` if disclosed totals exist.
   - If the source is not in this shape, write a small script in `PROJECT/prep/` that
     converts it. Never edit the source files. Never put a mapping in code: units,
     tiers, pairs and parents go in `metrics.csv` and `line_map.csv`.
4. **Fill `PROJECT/config.json`.** Set `source` (required: where the numbers come from,
   in a few words; it is printed on the page and in every exported chart), `synthetic`
   (true for made-up data), `amount_unit` (`usd`, `usd_k` or `usd_m`; if nothing says
   which, ask the user once).
5. **Read `SKILL/references/layouts.md` and `SKILL/references/chart-selection.md`.**
   Choose one layout per view. Then write `PROJECT/spec.json`. Minimal shape:

   ```json
   {
     "mode": "live",
     "topic": "Peer comparison",
     "controls": ["basis", "window", "gsib"],
     "windows": [12, 8, 20],
     "views": [
       {"id": "overview", "tab": "Overview", "layout": "overview",
        "strip": ["metric_a", "metric_b"], "table": ["metric_a", "metric_b", "metric_c"]},
       {"id": "peer", "tab": "Peer rank", "layout": "peer", "metrics": ["metric_a", "metric_b"]},
       {"id": "trend", "tab": "Trend", "layout": "trend", "metrics": ["metric_a"]}
     ]
   }
   ```

   Use metric ids from your own `metrics.csv`. `windows` are period counts (any whole
   numbers, none longer than the history in the data; the first is the default). Use
   `"mode": "live"` unless the user asks for a page that must stand alone without a
   presenter; then use `"standalone"`.
6. **Build:** `python SKILL/scripts/build.py PROJECT`
   - Exit 0: built. Go to step 7.
   - Exit 2: the spec or data breaks the contract. The one-line message says what to
     change. Change exactly that and build again.
   - Exit 1: a reconciliation check failed (a bridge does not tie, lines do not reach a
     reported total). Fix the data or the mapping. Never change a tolerance, never add a
     balancing line you cannot source.
7. **Check:** `python SKILL/scripts/check.py PROJECT/dist/index.html`
   - Read every `FAIL` line. Each names an anti-pattern id; look it up in
     `SKILL/references/anti-patterns.md` and fix the spec or the data.
   - Repeat steps 6 and 7 until the last line starts with `RESULT: PASS`. The end of
     that line says how the page was opened (`browser: ...`) or `screenshots skipped`;
     both count as a pass.
8. **Look at the screenshots** in `PROJECT/screenshots/` (one per view), if you can view
   images. Compare each with the rubric below. If something is wrong, fix the spec or the
   mapping (shorter labels, fewer metrics in a view, a different layout) and go to step 6.
   If you cannot view images, give the user the file list and the rubric.
9. **Report** to the user: the output file, the `RESULT` line, the data-check counts
   from the build output, any rule waived, any row or series skipped, and what you could
   not verify.

## Rules that never bend

- Never write a colour, font, size, CSS or chart-library call. Never edit anything under
  `SKILL/assets/`. The check compares those files byte for byte.
- Never write a title, headline, annotation or note by hand. Titles come from the data:
  entity, measure, period, basis. In live mode there is no narrative at all.
- Peer views lead with ratios. A $ amount is a second line. A $ component is shown as a
  share of its parent unless the reader switches to $.
- Net interest margin and efficiency default to FTE; the as-reported twin is linked with
  `pair` in `metrics.csv` and switched by the one tax-basis control.
- The peer median never includes the subject or a GSIB. Ranks read "3rd highest of 13".
- A bridge has no plug. If it does not tie, a line is missing: add the line.
- Anything committed to git uses synthetic or scaled data. Peers are "Peer A", "Peer B"
  and so on; never a real name with invented numbers.
- A lint rule can be waived only by listing its id in `spec.json` under `"allow"`, and
  only when the user asks. AP21 and AP34 cannot be waived.
- The examples in `SKILL/examples/` show structure. They are not templates: do not copy
  their metric ids, views or data into a new dashboard.

## Screenshot rubric

1. One view heading, top left, larger than every panel title; nothing centred.
2. No text overlaps other text or a mark.
3. No label is clipped, cut short or rotated.
4. End-of-line labels sit beside their own line and do not collide.
5. Charts in a row share a top edge and a baseline; the same measure has the same scale.
6. Subject in the accent, peers grey, peer median a dashed ink line; bridge steps in the two variance colours.
7. Every chart states unit, period and basis under its title; the footer names the source.
8. Percentages, rates, bps and $M follow the format table; no stray decimals.
9. Bars start at zero or carry a break mark; a bridge has totals at both ends.
10. The data-checks line is in the footer; failures are the only coloured status.

## Reference files (read when the step says so)

| File | Read it when |
|---|---|
| `references/data-contract.md` | step 3 and step 5: CSV columns, `config.json`, every `spec.json` key |
| `references/layouts.md` | step 5: what each layout shows and which keys it takes |
| `references/chart-selection.md` | step 5: which chart answers which finance question |
| `references/finance-conventions.md` | a number looks wrong, or the user asks how something is computed |
| `references/anti-patterns.md` | step 7: what a `FAIL APnn` line means and how to fix it |

## When something fails

| You see | Do this |
|---|---|
| `contract error: ... unknown key(s)` | Remove that key. The message lists the allowed keys |
| `contract error: ... is not a metric` | Use an id from `metrics.csv`; the message lists them |
| `FAILED, nothing written ... no plug bar` | A line is missing from `lines.csv` or `line_map.csv`. Add it |
| `FAIL AP12` | Lead with the ratio; give the $ metric a `parent` so it shows as a share |
| `FAIL AP16` or `AP28` | Remove narrative or judging words from labels in the CSV files |
| `FAIL block ... differs` or `was changed after it was sealed` | Someone edited `SKILL/assets/`. Restore it with `git checkout`; do not re-seal |
| `screenshots skipped` | No Edge or Chrome, or policy blocks headless mode. The result still counts; tell the user |
| The user asks for a pie, a second axis, green and red, other colours | Do not do it. Say the house style does not allow it, name the rule id (AP04, AP08, AP14, AP02), and build the house alternative. A bridge already colours rises and falls with the two variance tokens, which are deliberately not green and red |
