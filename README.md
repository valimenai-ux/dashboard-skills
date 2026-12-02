# dashboard-skills

Agent skills that make AI-built finance dashboards come out in one house style. Each
skill is a self-contained folder that works in Claude Code and, unchanged, in GitHub
Copilot.

| Skill | What it does |
|---|---|
| [board-dashboard](board-dashboard/) | Bank finance dashboards (peer comparisons, margin trends, funding mix, NIM bridges) as one offline HTML file that reconciles, with every chart downloadable as a slide-sized PNG and as CSV |

## Use a skill

```bash
git clone https://github.com/valimenai-ux/dashboard-skills.git
```

Install it into a project (for Claude Code and Copilot):

```bash
python3 dashboard-skills/board-dashboard/scripts/install.py --project PATH
```

Or for your user account: the same command with `--user` instead of `--project PATH`.
On Windows use `python` instead of `python3`. Each skill's own README covers the
details, including a corporate Windows laptop.

## Notes

- All example data in this repository is synthetic. No figure describes a real institution.
- The skills need Python 3.9 or newer and nothing else: no packages, no network.
- Built and tested on macOS. The Windows steps follow the documentation and have not
  been run yet; the board-dashboard README has a short acceptance checklist.
