---
applyTo: "**"
description: "Load the board-dashboard skill before building any dashboard, chart or HTML report with charts."
---
Before you build or change a dashboard, a chart, a peer view, a NIM bridge, ALCO or board visuals, or any HTML report with charts:

1. Load the `board-dashboard` skill. If it is not in your skill list, read `.github/skills/board-dashboard/SKILL.md` (or `.claude/skills/board-dashboard/SKILL.md`) and follow it step by step.
2. Write only `spec.json` and the CSV files it describes. Do not write chart code, CSS, colours, fonts or sizes; `scripts/build.py` applies the house style.
3. Run `scripts/check.py` on the result and fix what it reports until it exits 0. Never edit files under the skill's `assets/` folder to make a check pass.
4. Use synthetic or scaled data in anything that is committed. Real data stays in the data folder named in `config.json`.
