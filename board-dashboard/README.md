# board-dashboard

A portable agent skill that makes AI-built bank finance dashboards come out in one house
style: a single offline HTML file that reconciles, with every chart downloadable as a
slide-sized PNG and as CSV. It works in Claude Code and, unchanged, in GitHub Copilot.

This folder is the skill. Everything it needs is inside it: Python standard library
only, the chart library vendored, no network at build or run time.

- The agent writes `spec.json` and CSV files. It never writes chart code or styles.
- `scripts/build.py` turns them into `dist/index.html`.
- `scripts/check.py` re-derives the reconciliation, lints the page against
  [references/anti-patterns.md](references/anti-patterns.md), opens every view offline in
  a headless browser and saves one screenshot per view.

## Try it (macOS, Linux or Windows)

```bash
git clone https://github.com/valimenai-ux/dashboard-skills.git
```

```bash
python3 dashboard-skills/board-dashboard/launch.py --examples
```

On Windows use `python` instead of `python3`, or double-click `launch.cmd` inside a
dashboard project. Both examples build, pass the checks and write screenshots next to
themselves in `examples/peer/` and `examples/nim-story/`. Open `dist/index.html` in
either with the network off: every tab, control, PNG and CSV download still works.

## Install the skill

The folder must be named `board-dashboard` wherever it lives (the skill name has to
match its folder). `scripts/install.py` copies it; it never symlinks and needs no
administrator rights. Run the commands below from inside the `board-dashboard` folder.

| Where | Command | Folders written |
|---|---|---|
| One project | `python3 scripts/install.py --project PATH` | `PATH/.github/skills/board-dashboard`, `PATH/.claude/skills/board-dashboard`, `PATH/.github/instructions/board-dashboard.instructions.md` |
| Your user | `python3 scripts/install.py --user` | `~/.copilot/skills/board-dashboard`, `~/.claude/skills/board-dashboard` |

Run the same command again after `git pull`. `--check` reports drift without changing
anything. A copy that was edited by hand is not overwritten unless you pass `--force`;
move such edits into this folder instead.

You can also skip the installer: copy the `board-dashboard` folder into one of those
`skills` folders.

### Claude Code

Open the project. Ask for a dashboard, or type `/board-dashboard`.

### GitHub Copilot (VS Code agent mode, Copilot CLI)

1. Install into the project (table above) and reload the window.
2. Switch Copilot Chat to Agent mode and ask for the dashboard, or type `/board-dashboard`.
3. The instructions file in `.github/instructions/` tells Copilot to load the skill
   before any dashboard or chart work. It is insurance, not a guarantee: instruction
   files guide the model, they do not force it. Typing `/board-dashboard` is the one
   certain trigger.
4. If skills are switched off by company policy, say: "Read
   `.github/skills/board-dashboard/SKILL.md` and follow it step by step." The skill is
   plain files, so this works without skill discovery.

## Corporate Windows laptop

Nothing needs installing beyond Python and a browser.

1. **Get the folder.** `git clone` the repository, or download its ZIP on a machine that
   can and copy the `board-dashboard` folder across. It works without `.git`.
2. **Python.** Microsoft Store Python is fine. In a terminal `python --version` should
   print a version from the 3.9 line or newer. The Store version has no `py` command;
   `launch.cmd` tries `python` first, then `py -3`.
3. **Build.** In a dashboard project, double-click `launch.cmd`. It builds, checks and
   opens the dashboard. From a terminal: `python launch.py`.
4. **No pip, no proxy problem.** The build and the checker use only the standard
   library, so there is no package download and nothing for the SSL proxy to intercept.
5. **Screenshots** use the installed Edge in headless mode with a throwaway profile under
   your user folder. If company policy disables headless mode the checker says
   `screenshots skipped` and still runs integrity, reconciliation and lint.
6. **Real data stays outside the repository.** Create `config.local.json` beside
   `config.json` (it is git-ignored) with the real path, for example
   `{"data_path": "C:/Treasury/NIM/data"}`, or run
   `python launch.py` after setting it. Mappings (`metrics.csv`, `line_map.csv`,
   `entities.csv`) stay in the project and are edited there.

### Optional: Playwright

Only if you want the checker to drive the browser through Playwright rather than
command-line flags: `python launch.py --setup-extras`. This is the only path that
creates a virtual environment (under `%USERPROFILE%\venvs\board-dashboard`, checked to
be on drive C:) and calls pip. It verifies certificates normally first; only if the
corporate SSL proxy makes verification fail does it retry once with `--trusted-host`
for `pypi.org` and `files.pythonhosted.org`, and it says so. If `PIP_CERT` or
`PIP_INDEX_URL` is set it leaves your configuration alone. No browser is downloaded.

### Ten-minute acceptance check on the laptop

None of this was run on Windows before hand-off. Please run it once and note what happens.

1. `python launch.py --examples` in the `board-dashboard` folder: both end with `RESULT: PASS`.
2. The `RESULT` line names the browser (`browser: msedge by flags`) or says
   `screenshots skipped`. Either is acceptable; note which.
3. Turn Wi-Fi off. Open `examples\peer\dist\index.html` by double-click.
4. Click every tab and each control. The address bar changes (`#view=...`); copy it into
   a new tab and the same view opens.
5. On a chart click `PNG full slide`, then `CSV`. Both download.
6. Insert the PNG into PowerPoint: it should arrive at the full-slide size in
   `assets/tokens.json` (`export.sizes`) without resizing.
7. Run `python -m unittest discover -s tests` in the `board-dashboard` folder: all tests
   pass (browser tests skip themselves if no browser can run).
8. In a scratch folder: `python scripts\build.py --init demo`, then double-click
   `demo\launch.cmd`. It should stop with a one-line message asking for `source` in
   `config.json`.

## Make a dashboard by hand

```bash
python3 scripts/build.py --init my-dashboard
```

Put CSVs in `my-dashboard/data/` following
[references/data-contract.md](references/data-contract.md), fill `source` in
`config.json`, write `spec.json` using [references/layouts.md](references/layouts.md), then:

```bash
python3 launch.py my-dashboard
```

For synthetic practice data: `python3 scripts/make_synthetic.py --kind peer --out my-dashboard/data`
(or `--kind nim`). The same arguments always give the same files.

## What is in this folder

| Path | What it is |
|---|---|
| `SKILL.md` | the instructions an agent follows |
| `references/` | data contract and spec, layouts, chart selection, finance conventions, anti-patterns |
| `assets/tokens.json` | the only place a colour, font or size is written |
| `assets/house.js` | chart functions with the style built in; the only code that calls the chart library |
| `assets/shell.html` | page shell: header, tabs, controls, footer |
| `assets/vendor/` | the chart library, its licence and a notice with its checksum |
| `assets/integrity.json` | checksums of the four files above; the checker refuses a page built from altered assets |
| `assets/lint-denylist.json` | the words the lint searches for |
| `scripts/build.py`, `loader.py`, `compute.py`, `common.py` | read, compute, assemble |
| `scripts/check.py` | integrity, reconciliation, lint, offline run, rubric |
| `scripts/make_synthetic.py`, `scripts/install.py` | synthetic data; install and seal |
| `launch.py`, `launch.cmd` | one-click build, check and open |
| `examples/peer`, `examples/nim-story` | golden examples, built by the skill itself |
| `examples/_bad` | a deliberately generic dashboard that must fail every lint rule |
| `copilot/` | the instructions file installed to `.github/instructions/` |
| `tests/` | `python3 -m unittest discover -s tests` |
| `docs/DESIGN_NOTES.md` | each design decision and its source |

## Changing the house style

Edit `assets/tokens.json` only. Then:

```bash
python3 scripts/install.py --seal
```

```bash
python3 launch.py --examples
```

```bash
python3 -m unittest discover -s tests
```

The palette test re-validates contrast and colour-blind separation; the single-source
test fails if a colour, font or size is written anywhere else. Commit the rebuilt
examples with the token change. To see the single-source rule hold with plain git:

```bash
git grep -nE "#[0-9A-Fa-f]{6}\b|\brgba?\(|[0-9](px|pt|rem)\b" -- . ":(exclude)assets/tokens.json" ":(exclude)assets/vendor" ":(exclude)assets/lint-denylist.json" ":(exclude)assets/integrity.json" ":(exclude)examples/_bad" ":(exclude,glob)examples/*/dist/**" ":(exclude)tests/fixtures" ":(exclude)docs/DESIGN_NOTES.md"
```

It prints nothing.

## Limits

- CSV input only. Convert spreadsheets with a small script in the project's `prep/` folder.
- The page shows preset period windows and peer sets; there is no free date range.
- The bridge is the rate and mix walk of a margin. A walk that does not tie stops the build.
- Tables download as CSV; charts and the ratio strip also download as PNG.
- Light theme, laptop and projector widths. No dark mode, no phone layout.
