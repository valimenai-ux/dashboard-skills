"""Unit tests for scripts/compute.py. Run: python -m unittest discover -s tests"""
from __future__ import annotations

import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import compute  # noqa: E402


def make_lines(rng, n_periods, launch=False, runoff=False):
    """Seeded attribution data with every kind of line."""
    lines = []

    def series(lo, hi):
        level = rng.uniform(lo, hi)
        out = []
        for _ in range(n_periods):
            level *= 1.0 + rng.uniform(-0.04, 0.06)
            out.append(level)
        return out

    def add(lid, side, tier, scope, bal, rate_lo, rate_hi):
        income = [b * rng.uniform(rate_lo, rate_hi) / 12.0 for b in bal] if bal else None
        lines.append({"id": lid, "side": side, "tier": tier, "scope": scope,
                      "balance": bal if bal else [0.0] * n_periods, "income": income})

    add("loans", "asset", "loans", "both", series(700, 900), 0.05, 0.07)
    add("secs", "asset", "securities", "both", series(200, 300), 0.02, 0.04)
    add("cash", "asset", "cash", "both", series(40, 80), 0.03, 0.05)
    add("dda", "funding", "free", "both", series(250, 350), 0.0, 0.0)
    add("sweep", "funding", "sweep", "both", series(150, 250), 0.004, 0.012)
    add("core", "funding", "core", "both", series(300, 400), 0.015, 0.03)
    add("whsl", "funding", "wholesale", "both", series(80, 160), 0.04, 0.055)
    lines.append({"id": "fees", "side": "income", "tier": "", "scope": "both",
                  "balance": [0.0] * n_periods, "income": [rng.uniform(0.2, 0.5) for _ in range(n_periods)]})
    lines.append({"id": "fte", "side": "fte", "tier": "", "scope": "both",
                  "balance": [0.0] * n_periods, "income": [rng.uniform(0.05, 0.1) for _ in range(n_periods)]})
    lines.append({"id": "paa", "side": "income", "tier": "", "scope": "consolidated",
                  "balance": [0.0] * n_periods, "income": [-rng.uniform(0.1, 0.3) for _ in range(n_periods)]})
    lines.append({"id": "cons_ea", "side": "asset", "tier": "cash", "scope": "consolidated",
                  "balance": [rng.uniform(5, 15) for _ in range(n_periods)], "income": [0.0] * n_periods})
    if launch:  # a product that starts from nothing in period 3
        bal = [0.0, 0.0, 0.0] + [50.0 + 5 * i for i in range(n_periods - 3)]
        lines.append({"id": "newprod", "side": "funding", "tier": "wholesale", "scope": "both",
                      "balance": bal, "income": [b * 0.05 / 12.0 for b in bal]})
    if runoff:  # a product that runs to nothing
        bal = [40.0 - 10 * i if i < 4 else 0.0 for i in range(n_periods)]
        lines.append({"id": "oldprod", "side": "asset", "tier": "loans", "scope": "both",
                      "balance": bal, "income": [b * 0.06 / 12.0 for b in bal]})
    return lines


class PeerStats(unittest.TestCase):
    def test_median_and_quartiles(self):
        self.assertEqual(compute.median([3, 1, 2]), 2)
        self.assertEqual(compute.median([4, 1, 3, 2]), 2.5)
        xs = list(range(1, 13))
        self.assertAlmostEqual(compute.quantile(xs, 0.25), 3.75)
        self.assertAlmostEqual(compute.quantile(xs, 0.75), 9.25)

    def test_cohort_skips_missing_and_reports_it(self):
        values = {"a": 1.0, "b": None, "c": 3.0, "subj": 99.0}
        s = compute.cohort_stats(values, ["a", "b", "c"])
        self.assertEqual(s["median"], 2.0)
        self.assertEqual((s["n"], s["of"]), (2, 3))
        self.assertEqual(s["unused"], ["b"])
        self.assertNotIn("subj", s["used"])

    def test_rank_wording(self):
        peers = ["p%d" % i for i in range(12)]
        values = {"p%d" % i: float(i) for i in range(12)}
        values["s"] = 9.5
        r = compute.rank_of("s", values, peers)
        self.assertEqual(compute.rank_text(r), "3rd highest of 13")
        values["s"] = 100.0
        self.assertEqual(compute.rank_text(compute.rank_of("s", values, peers)), "Highest of 13")
        values["s"] = -1.0
        self.assertEqual(compute.rank_text(compute.rank_of("s", values, peers)), "Lowest of 13")
        values["s"] = 9.0
        self.assertEqual(compute.rank_text(compute.rank_of("s", values, peers)), "Tied 3rd highest of 13")
        values["s"] = 9.5
        values["p0"] = None
        self.assertEqual(compute.rank_text(compute.rank_of("s", values, peers)), "3rd highest of 12")
        self.assertEqual(compute.rank_text(compute.rank_of("s", values, peers), with_absent=True), "3rd highest of 12 (1 not reporting)")
        values["p0"] = 0.0
        values["s"] = 1.5
        self.assertEqual(compute.rank_text(compute.rank_of("s", values, peers, "lowest")), "3rd lowest of 13")
        self.assertEqual(compute.ordinal(11), "11th")
        self.assertEqual(compute.ordinal(12), "12th")
        self.assertEqual(compute.ordinal(13), "13th")
        self.assertEqual(compute.ordinal(22), "22nd")

    def test_break_inside_window_only(self):
        ents = [{"id": "a", "label": "Peer A", "breaks": ["2025Q2"]}, {"id": "b", "label": "Peer B", "breaks": []}]
        window = ["2025Q2", "2025Q3", "2025Q4"]
        self.assertEqual(compute.excluded_for_breaks(ents, window), [])  # break at the first period: whole window is after it
        window = ["2025Q1", "2025Q2", "2025Q3"]
        self.assertEqual([e["id"] for e in compute.excluded_for_breaks(ents, window)], ["a"])


class Bridge(unittest.TestCase):
    def check_identity(self, seed, **kw):
        rng = random.Random(seed)
        n = 14
        all_lines = make_lines(rng, n, **kw)
        ann = [365.0 / d for d in [31, 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31, 31, 28]]
        for scope in ("standalone", "consolidated"):
            for basis in ("fte", "reported"):
                lines = compute.scope_lines(all_lines, scope, basis)
                margin = compute.margin_series(lines, ann, n)
                terms = compute.chain_terms(lines, ann, n)
                for start in range(0, n - 1):
                    for end in range(start + 1, n):
                        for detail in ("tier", "side"):
                            steps = compute.bridge_window(lines, terms, start, end, detail)
                            total = sum(s["value"] for s in steps)
                            self.assertAlmostEqual(total, margin[end] - margin[start], delta=1e-9,
                                                   msg="%s %s %d-%d" % (scope, basis, start, end))
                        rows = compute.tier_table(lines, terms, ann, start, end, n)
                        self.assertAlmostEqual(sum(r["total"] for r in rows), margin[end] - margin[start], delta=1e-9)
                        self.assertAlmostEqual(sum(r["rate"] for r in rows),
                                               sum(s["value"] for s in steps if s["kind"] == "rate"), delta=1e-9)

    def test_identity_every_window(self):
        for seed in (1, 2, 3):
            self.check_identity(seed)

    def test_identity_with_launch_and_runoff(self):
        self.check_identity(7, launch=True, runoff=True)

    def test_launch_is_pure_mix(self):
        rng = random.Random(5)
        n = 8
        lines = compute.scope_lines(make_lines(rng, n, launch=True), "standalone", "reported")
        ann = [12.0] * n
        terms = {t["id"]: t for t in compute.chain_terms(lines, ann, n)}
        t = terms["newprod"]
        self.assertEqual(t["rate"][3], 0.0)
        self.assertEqual(t["inter"][3], 0.0)
        self.assertLess(t["mix"][3], 0.0)  # new paid funding lowers margin

    def test_row_order_invariance(self):
        rng = random.Random(11)
        n = 10
        lines = compute.scope_lines(make_lines(rng, n), "consolidated", "fte")
        ann = [12.0] * n
        a = compute.bridge_window(lines, compute.chain_terms(lines, ann, n), 0, n - 1, "side")
        shuffled = list(lines)
        random.Random(3).shuffle(shuffled)
        b = compute.bridge_window(shuffled, compute.chain_terms(shuffled, ann, n), 0, n - 1, "side")
        for x, y in zip(a, b):
            self.assertEqual(x["key"], y["key"])
            self.assertAlmostEqual(x["value"], y["value"], delta=1e-12)

    def test_zero_cost_tier_has_structural_zero_mix(self):
        rng = random.Random(4)
        n = 6
        lines = compute.scope_lines(make_lines(rng, n), "standalone", "reported")
        ann = [12.0] * n
        zeros = compute.structural_zero_steps(lines, compute.chain_terms(lines, ann, n), n)
        self.assertIn("funding_mix:free", zeros)
        self.assertNotIn("funding_mix:core", zeros)

    def test_income_without_balance_is_an_error(self):
        n = 3
        lines = [
            {"id": "a", "side": "asset", "tier": "loans", "scope": "both", "balance": [100.0, 100.0, 100.0], "income": [1.0, 1.0, 1.0]},
            {"id": "x", "side": "funding", "tier": "core", "scope": "both", "balance": [10.0, 0.0, 10.0], "income": [0.1, 0.1, 0.1]},
        ]
        with self.assertRaises(compute.ComputeError):
            compute.chain_terms(lines, [12.0] * n, n)

    def test_stack_sums_to_total(self):
        rng = random.Random(9)
        n = 6
        lines = compute.scope_lines(make_lines(rng, n), "consolidated", "fte")
        st = compute.stack_series(lines, n)
        for t in range(n):
            self.assertAlmostEqual(sum(x["values"][t] for x in st["tiers"]) + st["residual"][t], st["total"][t], delta=1e-9)
        self.assertEqual([x["tier"] for x in st["tiers"]], ["free", "sweep", "core", "wholesale"])


class Axis(unittest.TestCase):
    def test_nice_range(self):
        r = compute.nice_range(2.71, 3.38, 5)
        self.assertLessEqual(r["range"][0], 2.71)
        self.assertGreaterEqual(r["range"][1], 3.38)
        self.assertIn(r["step"], (0.1, 0.2, 0.25, 0.5))
        z = compute.nice_range(12.0, 87.0, 5, include_zero=True)
        self.assertEqual(z["range"][0], 0.0)
        self.assertEqual(compute.nice_step(1000.0, 5), 200.0)
        self.assertEqual(compute.nice_step(0.05, 5), 0.01)


if __name__ == "__main__":
    unittest.main()
