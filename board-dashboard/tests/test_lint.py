"""The lint must fire: one fixture per rule, the bad example fails everything, the goldens are clean."""
from __future__ import annotations

import json
import os
import re
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

import check  # noqa: E402
import common  # noqa: E402


def enforceable_ids():
    """Ids marked 'yes' in the Lint column of references/anti-patterns.md."""
    ids = []
    with open(os.path.join(ROOT, "references", "anti-patterns.md"), "r", encoding="utf-8") as f:
        for line in f:
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) == 5 and re.match(r"^AP\d\d$", cells[0]):
                if cells[4] == "yes":
                    ids.append(cells[0])
    return ids


def all_ids():
    ids = []
    with open(os.path.join(ROOT, "references", "anti-patterns.md"), "r", encoding="utf-8") as f:
        for line in f:
            m = re.match(r"^\|\s*(AP\d\d)\s*\|", line)
            if m:
                ids.append(m.group(1))
    return ids


class LintRules(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tokens = common.load_tokens()
        with open(os.path.join(ROOT, "tests", "fixtures", "ap_fixtures.json"), "r", encoding="utf-8") as f:
            cls.fx = json.load(f)

    def lint_fragment(self, fixture):
        title = fixture.get("title", self.fx["default_title"])
        h1 = fixture.get("h1", self.fx["default_title"])
        html = "<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\"><title>%s</title>%s</head><body><h1>%s</h1>%s</body></html>" % (
            title, fixture.get("head", ""), h1, fixture.get("body", ""))
        return set(check.lint(check.Page(html), None, self.tokens, house=False))

    def test_reference_and_checker_list_the_same_rules(self):
        self.assertEqual(sorted(enforceable_ids()), sorted(check.RULES))
        documented = all_ids()
        self.assertEqual(len(documented), len(set(documented)))
        self.assertGreaterEqual(len(documented), 25)

    def test_clean_page_triggers_nothing(self):
        self.assertEqual(self.lint_fragment(self.fx["fixtures"]["_baseline"]), set())

    def test_each_rule_fires_on_its_own_fixture(self):
        fixtures = self.fx["fixtures"]
        for rule in enforceable_ids():
            self.assertIn(rule, fixtures, "no fixture for %s" % rule)
            got = self.lint_fragment(fixtures[rule])
            want = {rule} | set(fixtures[rule].get("also", []))
            self.assertEqual(got, want, "%s fixture triggered %s" % (rule, sorted(got)))

    def test_bad_example_fails_every_enforceable_rule(self):
        summary = check.run(os.path.join(ROOT, "examples", "_bad", "index.html"),
                            os.path.join(ROOT, "examples", "_bad", "spec.json"), no_browser=True, shots_dir=None, quiet=True)
        self.assertFalse(summary["ok"])
        missing = sorted(set(enforceable_ids()) - set(summary["failing"]))
        self.assertEqual(missing, [], "the bad example does not trip: %s" % missing)

    def test_waiver_names_the_id_and_some_cannot_be_waived(self):
        bad = os.path.join(ROOT, "examples", "_bad", "index.html")
        spec = os.path.join(ROOT, "tests", "fixtures", "waiver_spec.json")
        summary = check.run(bad, spec, no_browser=True, shots_dir=None, quiet=True)
        self.assertIn("AP11", summary["waived"])
        self.assertNotIn("AP11", summary["failing"])
        self.assertIn("AP21", summary["failing"])
        self.assertIn("AP34", summary["failing"])


if __name__ == "__main__":
    unittest.main()
