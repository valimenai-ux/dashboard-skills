"""Build, contract and check tests. Run: python -m unittest discover -s tests"""
from __future__ import annotations

import contextlib
import csv
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import build  # noqa: E402
import check  # noqa: E402
import common  # noqa: E402


class Sandbox(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="bd-test-")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def project(self, example: str) -> str:
        """A private copy of an example's inputs (no built output)."""
        dest = os.path.join(self.tmp, example + "-%d" % len(os.listdir(self.tmp)))
        src = os.path.join(ROOT, "examples", example)
        os.makedirs(dest)
        for name in ("spec.json", "config.json"):
            shutil.copyfile(os.path.join(src, name), os.path.join(dest, name))
        shutil.copytree(os.path.join(src, "data"), os.path.join(dest, "data"))
        return dest

    def run_build(self, project: str, *extra):
        err, out = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            code = build.main([project] + list(extra))
        return code, err.getvalue().strip(), out.getvalue()

    def edit_json(self, path: str, fn) -> None:
        with open(path, "r", encoding="utf-8") as f:
            obj = json.load(f)
        fn(obj)
        with open(path, "w", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(obj, indent=2) + "\n")

    def rows(self, path: str):
        with open(path, "r", encoding="utf-8", newline="") as f:
            return list(csv.reader(f))

    def write_rows(self, path: str, rows) -> None:
        with open(path, "w", encoding="utf-8", newline="") as f:
            csv.writer(f, lineterminator="\n").writerows(rows)

    def check(self, project: str, browser: bool = False) -> dict:
        return check.run(os.path.join(project, "dist", "index.html"), os.path.join(project, "spec.json"),
                         no_browser=not browser, shots_dir=os.path.join(project, "screenshots"), quiet=True)


class Goldens(Sandbox):
    def test_committed_examples_are_fresh_deterministic_and_clean(self):
        for example in ("peer", "nim-story"):
            p = self.project(example)
            self.assertEqual(self.run_build(p)[0], 0, example)
            first = common.read_bytes(os.path.join(p, "dist", "index.html"))
            self.assertEqual(self.run_build(p, "--out", os.path.join(p, "dist", "again.html"))[0], 0)
            self.assertEqual(first, common.read_bytes(os.path.join(p, "dist", "again.html")), "%s: two builds differ" % example)
            committed = os.path.join(ROOT, "examples", example, "dist", "index.html")
            self.assertTrue(os.path.isfile(committed), "build the examples first: python launch.py --examples")
            self.assertEqual(first, common.read_bytes(committed), "%s: committed dist is stale; rebuild it" % example)
            summary = self.check(p)
            self.assertTrue(summary["ok"], "\n".join(summary["report"]))
            self.assertEqual(summary["lint"], {})

    def test_page_has_no_address_outside_the_vendored_library(self):
        p = self.project("peer")
        self.run_build(p)
        page = check.Page(common.read_text(os.path.join(p, "dist", "index.html")))
        outside = "".join(s["text"] for s in page.scripts if s["id"] != "bd-vendor") + "".join(s["text"] for s in page.styles)
        addresses = [a for a in re.findall(r"(?:https?|wss?|ftp)://[^\s\"'<>)]+", outside) if a not in check.NAMESPACES]
        self.assertEqual(addresses, [])

    def test_no_clock_and_no_machine_path_in_the_page(self):
        p = self.project("nim-story")
        self.run_build(p)
        text = common.read_text(os.path.join(p, "dist", "index.html"))
        self.assertNotIn(self.tmp, text)
        self.assertNotIn(os.path.expanduser("~"), text)


class Contract(Sandbox):
    """Every malformed input stops the build with exit 2 and one line that says what to fix."""

    def expect(self, project: str, phrase: str):
        code, err, _out = self.run_build(project)
        self.assertEqual(code, 2, err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertIn(phrase, err)
        self.assertFalse(os.path.isfile(os.path.join(project, "dist", "index.html")))

    def spec_case(self, fn, phrase, example="peer"):
        p = self.project(example)
        self.edit_json(os.path.join(p, "spec.json"), fn)
        self.expect(p, phrase)

    def test_spec_errors(self):
        self.spec_case(lambda s: s.update(palette="custom"), "unknown key(s) palette; allowed keys:")
        self.spec_case(lambda s: s["views"][1].update(layout="pie"), "use one of: overview, peer, trend")
        self.spec_case(lambda s: s["views"][1].update(title="My chart"), "unknown key(s) title")
        self.spec_case(lambda s: s.update(controls=["basis", "window", "gsib", "peer_set"]), "at most 3 page controls")
        self.spec_case(lambda s: s["views"][1].update(metrics=["nim_ftee"]), "'nim_ftee' is not a metric; known ids:")
        self.spec_case(lambda s: s.update(windows=[400]), "need history back to")
        self.spec_case(lambda s: s.update(topic=""), "'topic' is required")
        self.spec_case(lambda s: s.update(mode="story"), "use one of: live, standalone")
        self.spec_case(lambda s: s["views"][0].update(strip=["nim_fte"] * 6), "a list of 1 to 5 metric ids")
        self.spec_case(lambda s: s["views"].append({"id": "walk", "tab": "Walk", "layout": "bridge"}), "a bridge needs lines.csv")
        self.spec_case(lambda s: s["views"][2].update(metrics=["nim_fte", "dep_nib"]), "give the $ components their own view")

    def test_spec_not_json(self):
        p = self.project("peer")
        with open(os.path.join(p, "spec.json"), "w", encoding="utf-8") as f:
            f.write("{ not json")
        self.expect(p, "spec.json is not valid JSON")

    def data_case(self, name, fn, phrase, example="peer"):
        p = self.project(example)
        path = os.path.join(p, "data", name)
        rows = self.rows(path)
        fn(rows)
        self.write_rows(path, rows)
        self.expect(p, phrase)

    def test_data_errors(self):
        self.data_case("entities.csv", lambda r: r[2].__setitem__(2, "subject"), "exactly one row must have role 'subject'")
        self.data_case("values.csv", lambda r: r.append(list(r[1])), "duplicate of line 2")
        self.data_case("values.csv", lambda r: r[1].__setitem__(1, "PEER_Z"), "entity 'PEER_Z' is not in entities.csv")
        self.data_case("values.csv", lambda r: r[1].__setitem__(2, "nim"), "metric 'nim' is not in metrics.csv")
        self.data_case("values.csv", lambda r: r[1].__setitem__(3, "abc"), "'abc' is not a number")
        self.data_case("values.csv", lambda r: r[1].__setitem__(4, "NR"), "a row flagged NR must have a blank value")
        self.data_case("values.csv", lambda r: r[0].__setitem__(3, "amount"), "missing column(s) value")
        self.data_case("values.csv", lambda r: [row.__setitem__(0, "2031Q1") for row in r[1:20]], "periods are not continuous")
        self.data_case("values.csv", lambda r: r[1].__setitem__(0, "2026-09"), "periods mix quarters and months")
        self.data_case("metrics.csv", lambda r: r[1].__setitem__(4, ""), "pair must point both ways")
        self.data_case("metrics.csv", lambda r: r[1].__setitem__(2, "percent"), "use one of: pct, rate, usd_m")
        self.data_case("lines.csv", lambda r: r[1].__setitem__(1, "mystery"), "line 'mystery' is not in line_map.csv", "nim-story")
        self.data_case("line_map.csv", lambda r: r[1].__setitem__(2, "liability"), "use one of: asset, funding, income, fte", "nim-story")

    def test_config_errors(self):
        p = self.project("peer")
        self.edit_json(os.path.join(p, "config.json"), lambda c: c.update(source=""))
        self.expect(p, "'source' is empty")
        p = self.project("peer")
        self.edit_json(os.path.join(p, "config.json"), lambda c: c.update(theme="dark"))
        self.expect(p, "unknown key(s) theme")

    def test_income_without_balance_is_named(self):
        p = self.project("nim-story")
        path = os.path.join(p, "data", "lines.csv")
        rows = self.rows(path)
        target = [r for r in rows if r[1] == "cds"][5]
        target[2] = "0"
        self.write_rows(path, rows)
        self.expect(p, "line 'cds' has income but no balance")


class Blocking(Sandbox):
    def test_lines_that_miss_the_reported_total_stop_the_build(self):
        p = self.project("nim-story")
        path = os.path.join(p, "data", "reported.csv")
        rows = self.rows(path)
        for r in rows[1:]:
            if r[1] == "consolidated" and r[3] == "nii":
                r[4] = "%.3f" % (float(r[4]) * 1.01)      # a 1% gap: the old dashboard absorbed this in a plug bar
        self.write_rows(path, rows)
        code, err, _out = self.run_build(p)
        self.assertEqual(code, 1, err)
        self.assertIn("there is no plug bar", err)
        self.assertFalse(os.path.isfile(os.path.join(p, "dist", "index.html")))

    def test_residual_above_tolerance_is_a_visible_non_blocking_failure(self):
        p = self.project("nim-story")
        path = os.path.join(p, "data", "lines.csv")
        rows = [r for r in self.rows(path) if r[1] != "advances"]
        self.write_rows(path, rows)
        rep = os.path.join(p, "data", "reported.csv")
        os.remove(rep)
        code, err, out = self.run_build(p)
        self.assertEqual(code, 0, err)
        self.assertIn("1 failed", out)
        data = json.loads(check.Page(common.read_text(os.path.join(p, "dist", "index.html"))).block("bd-data"))
        self.assertGreaterEqual(data["meta"]["checks_failed"], 1)
        self.assertTrue(any("Other, net" in b["name"] for b in list(data["figures"]["funding-stack-funding"]["variants"].values())[0]["bands"]))


class Modes(Sandbox):
    def test_standalone_mode_writes_template_headlines(self):
        p = self.project("nim-story")
        self.edit_json(os.path.join(p, "spec.json"), lambda s: s.update(mode="standalone"))
        self.assertEqual(self.run_build(p)[0], 0)
        text = common.read_text(os.path.join(p, "dist", "index.html"))
        self.assertIn('data-bd-role="headline"', text)
        data = json.loads(check.Page(text).block("bd-data"))
        bridge = [v for v in data["views"] if v["layout"] == "bridge"][0]
        self.assertRegex(list(bridge["headlines"].values())[0], r"^Net interest margin \d\.\d\d% to \d\.\d\d%, .* bps: rates ")
        self.assertTrue(self.check(p)["ok"])

    def test_live_mode_has_no_headline_slot(self):
        p = self.project("nim-story")
        self.run_build(p)
        self.assertNotIn('data-bd-role="headline"', common.read_text(os.path.join(p, "dist", "index.html")))

    def test_forecast_rows_extend_the_subject_line_only(self):
        p = self.project("peer")
        path = os.path.join(p, "data", "values.csv")
        rows = self.rows(path)
        rows += [["2026Q4", "SUBJ", "nim_fte", "2.81", "F"], ["2027Q1", "SUBJ", "nim_fte", "2.84", "F"]]
        self.write_rows(path, rows)
        self.assertEqual(self.run_build(p)[0], 0)
        data = json.loads(check.Page(common.read_text(os.path.join(p, "dist", "index.html"))).block("bd-data"))
        self.assertEqual(data["meta"]["as_of"], "2026Q3")
        v = data["figures"]["trend-trend-nim-fte"]["variants"]["fte|12|peers|out"]
        self.assertEqual(v["forecast_from"], 11)
        self.assertEqual(len(v["x"]), 14)
        self.assertEqual(v["median"]["y"][-2:], [None, None])
        self.assertIn("forecast", v["subtitle"])
        self.assertTrue(self.check(p)["ok"])

    def test_peer_set_control_gives_each_set_its_own_median(self):
        p = self.project("peer")
        self.edit_json(os.path.join(p, "spec.json"), lambda s: s.update(controls=["basis", "window", "peer_set"], peer_sets=["peers", "larger"]))
        self.assertEqual(self.run_build(p)[0], 0)
        data = json.loads(check.Page(common.read_text(os.path.join(p, "dist", "index.html"))).block("bd-data"))
        variants = data["figures"]["peer-rank-nim-fte"]["variants"]
        self.assertEqual(len(variants["fte|larger|12|in"]["audit"]["cohort"]), 6)
        self.assertEqual(len(variants["fte|larger|12|out"]["audit"]["cohort"]), 5)       # the merged bank is not pooled
        self.assertEqual(len(variants["fte|larger|12|out"]["audit"]["rank_cohort"]), 6)  # but it is still ranked
        self.assertNotEqual(variants["fte|larger|12|out"]["audit"]["median"], variants["fte|peers|12|out"]["audit"]["median"])
        self.assertTrue(self.check(p)["ok"])

    def test_ma_banks_can_be_included_by_spec_or_address(self):
        p = self.project("peer")
        self.run_build(p)
        data = json.loads(check.Page(common.read_text(os.path.join(p, "dist", "index.html"))).block("bd-data"))
        variants = data["figures"]["trend-trend-nim-fte"]["variants"]
        self.assertEqual(len(variants["fte|12|peers|out"]["audit"]["cohort"]), 11)
        self.assertEqual(len(variants["fte|12|peers|in"]["audit"]["cohort"]), 12)
        self.assertIn("Peer F", variants["fte|12|peers|out"]["notes"][0])
        self.assertEqual(data["meta"]["defaults"]["ma"], "out")
        # One peer median per state: the rank chart, the table and the trend agree at the as-of period.
        rank = data["figures"]["peer-rank-nim-fte"]["variants"]["fte|peers|12|out"]
        table = data["figures"]["overview-table"]["variants"]["fte|peers|12|out|share"]
        self.assertEqual(rank["audit"]["median"], variants["fte|12|peers|out"]["audit"]["median"][-1])
        self.assertEqual(rank["audit"]["median"], table["audit"]["rows"][0]["median"])
        self.assertTrue(any("Peer F" in n and "Shown and ranked" in n for n in rank["notes"]))

    def test_custom_view_declarative_and_script(self):
        p = self.project("peer")
        self.edit_json(os.path.join(p, "spec.json"), lambda s: s["views"].insert(3, {
            "id": "extra", "tab": "Returns", "layout": "custom", "script": "extra.js",
            "slots": [{"fn": "trendLine", "metric": "roaa"}, {"fn": "rankBars", "metric": "rotce"}]}))
        with open(os.path.join(p, "extra.js"), "w", encoding="utf-8") as f:
            f.write("var shown = data.figures['extra-trend-roaa'];\n")
        self.assertEqual(self.run_build(p)[0], 0)
        self.assertTrue(self.check(p)["ok"])
        with open(os.path.join(p, "extra.js"), "w", encoding="utf-8") as f:
            f.write("Plotly.newPlot(slots[0], [{type: 'pie'}]);\n")
        self.assertEqual(self.run_build(p)[0], 0)
        summary = self.check(p)
        self.assertFalse(summary["ok"])
        self.assertIn("AP34", summary["failing"])
        self.assertIn("AP04", summary["failing"])


class Tamper(Sandbox):
    """Editing the built page, the tokens or house.js to get a pass must fail."""

    def setUp(self):
        Sandbox.setUp(self)
        self.p = self.project("nim-story")
        self.run_build(self.p)
        self.html_path = os.path.join(self.p, "dist", "index.html")
        self.html = common.read_text(self.html_path)

    def result(self, text: str) -> dict:
        common.write_text(self.html_path, text)
        return self.check(self.p)

    def test_bridge_step_changed_by_a_fifth_of_a_basis_point(self):
        m = re.search(r'"steps":\[(-?[0-9.e-]+)', self.html)
        summary = self.result(self.html.replace(m.group(0), '"steps":[%r' % (float(m.group(1)) + 0.002), 1))
        self.assertFalse(summary["parts"]["reconcile"])

    def test_subject_slipped_into_a_peer_cohort(self):
        p = self.project("peer")
        self.run_build(p)
        path = os.path.join(p, "dist", "index.html")
        text = common.read_text(path)
        common.write_text(path, text.replace('"cohort":["PEER_A"', '"cohort":["SUBJ","PEER_A"', 1))
        self.assertFalse(self.check(p)["parts"]["reconcile"])

    def test_external_font_link(self):
        summary = self.result(self.html.replace("<title>", '<link rel="stylesheet" href="https://fonts.example.org/css?family=X"><title>', 1))
        self.assertIn("AP21", summary["failing"])

    def test_house_js_edited_in_the_page(self):
        summary = self.result(self.html.replace("var HALF = 1 / 2;", "var HALF = 1 / 2; var EXTRA = 1;", 1))
        self.assertFalse(summary["parts"]["integrity"])

    def test_embedded_tokens_edited(self):
        summary = self.result(self.html.replace('"body": 13', '"body": 9', 1))
        self.assertFalse(summary["parts"]["integrity"])

    def test_extra_script_block(self):
        summary = self.result(self.html.replace("</body>", "<script>var x = 1;</script></body>", 1))
        self.assertFalse(summary["parts"]["integrity"])

    def test_unsealed_asset_change_is_caught(self):
        sealed = json.loads(common.read_text(common.INTEGRITY_PATH))
        for rel in common.INTEGRITY_FILES:
            actual = common.sha256_hex(common.read_bytes(os.path.join(common.ASSETS_DIR, rel)))
            self.assertEqual(sealed["files"][rel], actual, "assets/%s changed; run python scripts/install.py --seal" % rel)


class Tools(Sandbox):
    def test_init_scaffolds_a_project_that_explains_the_next_step(self):
        target = os.path.join(self.tmp, "new")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(build.main(["--init", target]), 0)
        for name in ("config.json", "launch.py", "launch.cmd", ".gitignore", "data/entities.csv", "data/values.csv", "data/lines.csv"):
            self.assertTrue(os.path.isfile(os.path.join(target, name)), name)
        self.assertIn(b"\r\n", common.read_bytes(os.path.join(target, "launch.cmd")))
        code, err, _ = self.run_build(target)
        self.assertEqual(code, 2)
        self.assertIn("'source' is empty", err)

    def test_header_only_templates_do_not_block_a_lines_project(self):
        target = os.path.join(self.tmp, "lines-only")
        with contextlib.redirect_stdout(io.StringIO()):
            build.main(["--init", target])
        src = os.path.join(ROOT, "examples", "nim-story")
        for name in ("entities.csv", "lines.csv", "line_map.csv", "reported.csv"):
            shutil.copyfile(os.path.join(src, "data", name), os.path.join(target, "data", name))
        shutil.copyfile(os.path.join(src, "spec.json"), os.path.join(target, "spec.json"))
        self.edit_json(os.path.join(target, "config.json"), lambda c: c.update(source="Synthetic lines", synthetic=True))
        code, err, _ = self.run_build(target)       # values.csv and metrics.csv are still header-only templates
        self.assertEqual(code, 0, err)

    def test_install_round_trip_and_drift(self):
        project = os.path.join(self.tmp, "proj")
        home = os.path.join(self.tmp, "home")
        os.makedirs(project)
        os.makedirs(home)
        installer = [sys.executable, os.path.join(ROOT, "scripts", "install.py")]
        run = lambda *a: subprocess.run(installer + list(a), stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(run("--project", project, "--user", "--home", home).returncode, 0)
        for path in (os.path.join(project, ".github", "skills", "board-dashboard", "SKILL.md"),
                     os.path.join(project, ".claude", "skills", "board-dashboard", "scripts", "build.py"),
                     os.path.join(project, ".github", "instructions", "board-dashboard.instructions.md"),
                     os.path.join(home, ".copilot", "skills", "board-dashboard", "assets", "tokens.json"),
                     os.path.join(home, ".claude", "skills", "board-dashboard", "launch.py")):
            self.assertTrue(os.path.isfile(path), path)
        copy = os.path.join(project, ".github", "skills", "board-dashboard")
        self.assertFalse(os.path.isdir(os.path.join(copy, "tests")))
        self.assertFalse(os.path.isdir(os.path.join(copy, "examples", "peer", "dist")))
        self.assertEqual(run("--project", project, "--check").returncode, 0)
        with open(os.path.join(copy, "SKILL.md"), "a", encoding="utf-8") as f:
            f.write("\nlocal edit\n")
        self.assertEqual(run("--project", project, "--check").returncode, 1)
        refused = run("--project", project)
        self.assertEqual(refused.returncode, 2)
        self.assertIn(b"edited by hand", refused.stderr)
        self.assertEqual(run("--project", project, "--force").returncode, 0)
        unmanaged = os.path.join(self.tmp, "other")
        os.makedirs(os.path.join(unmanaged, ".github", "skills", "board-dashboard"))
        self.assertEqual(run("--project", unmanaged).returncode, 2)
        # The installed copy builds an example on its own.
        built = subprocess.run([sys.executable, os.path.join(copy, "scripts", "build.py"), os.path.join(copy, "examples", "peer"),
                                "--out", os.path.join(self.tmp, "from-copy.html")], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.assertEqual(built.returncode, 0, built.stderr)

    def test_launcher_builds_and_checks_a_project(self):
        p = self.project("nim-story")
        done = subprocess.run([sys.executable, os.path.join(ROOT, "launch.py"), p, "--no-open", "--no-browser"],
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        text = done.stdout.decode("utf-8", "replace")
        self.assertEqual(done.returncode, 0, text)
        self.assertIn("All checks passed", text)
        self.assertTrue(all(ord(c) < 128 for c in text), "launcher output must be plain ASCII")

    def test_synthetic_generator_is_repeatable_and_uses_no_real_names(self):
        a, b = os.path.join(self.tmp, "a"), os.path.join(self.tmp, "b")
        gen = os.path.join(ROOT, "scripts", "make_synthetic.py")
        for out in (a, b):
            subprocess.run([sys.executable, gen, "--kind", "peer", "--out", out, "--seed", "3", "--peers", "9"], stdout=subprocess.PIPE, check=True)
        self.assertEqual(common.read_bytes(os.path.join(a, "values.csv")), common.read_bytes(os.path.join(b, "values.csv")))
        labels = [r[1] for r in self.rows(os.path.join(a, "entities.csv"))[1:]]
        self.assertTrue(all(re.match(r"^(Subject Bank|Peer [A-Z]|GSIB \d)$", x) for x in labels), labels)


@unittest.skipIf(os.environ.get("BD_SKIP_BROWSER") == "1" or not check.find_browsers(), "no Edge or Chrome on this machine")
class Browser(Sandbox):
    def test_offline_run_every_view_with_exports(self):
        p = self.project("nim-story")
        self.run_build(p)
        summary = self.check(p, browser=True)
        self.assertTrue(summary["ok"], "\n".join(summary["report"]))
        self.assertNotIn("skipped", summary["tier"])
        for view in ("margin", "funding", "bridge", "checks"):
            self.assertTrue(os.path.getsize(os.path.join(p, "screenshots", view + ".png")) > 10000, view)

    def test_script_error_and_request_are_caught_in_the_browser(self):
        p = self.project("nim-story")
        self.edit_json(os.path.join(p, "spec.json"), lambda s: s["views"].insert(0, {
            "id": "broken", "tab": "Broken", "layout": "custom", "script": "broken.js", "slots": [{"fn": "trendLine", "metric": "nim"}]}))
        with open(os.path.join(p, "broken.js"), "w", encoding="utf-8") as f:
            f.write("var img = new Image(); img.src = 'https://example.org/pixel.png'; missingFunction();\n")
        self.run_build(p)
        summary = self.check(p, browser=True)
        self.assertFalse(summary["parts"]["browser"])
        text = "\n".join(summary["report"])
        self.assertIn("blocked request", text)
        self.assertIn("script error", text)


if __name__ == "__main__":
    unittest.main()
