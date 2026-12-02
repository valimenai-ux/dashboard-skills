#!/usr/bin/env python3
"""Write a synthetic dataset in the board-dashboard CSV contract.

    python scripts/make_synthetic.py --kind peer --out examples/peer/data
    python scripts/make_synthetic.py --kind nim  --out examples/nim-story/data

Same arguments give the same bytes on every machine: one seeded generator,
arithmetic only, fixed end period. Names are "Subject Bank", "Peer A" onward and
"GSIB 1" onward; no figure describes any real institution.
"""
from __future__ import annotations

import argparse
import os
import random
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402

LETTERS = "ABCDEFGHIJKLMNOPQRSTUVWXYZ"


def write_csv(folder: str, name: str, header, rows) -> None:
    lines = [",".join(header)]
    for row in rows:
        cells = []
        for cell in row:
            text = "" if cell is None else str(cell)
            if "," in text or '"' in text:
                text = '"' + text.replace('"', '""') + '"'
            cells.append(text)
        lines.append(",".join(cells))
    common.write_text(os.path.join(folder, name), "\n".join(lines) + "\n")


def num(value: float, places: int) -> str:
    return ("%." + str(places) + "f") % value


def periods_back(end: str, count: int):
    kind = common.parse_period(end)[0]
    last = common.period_index(end)
    return [common.period_from_index(kind, i) for i in range(last - count + 1, last + 1)]


# ---------------------------------------------------------------- peer panel

def make_peer(out: str, seed: int, n_peers: int, n_gsibs: int, n_periods: int, end: str) -> None:
    rng = random.Random(seed)
    periods = periods_back(end, n_periods)

    def u(lo: float, hi: float) -> float:
        return lo + (hi - lo) * rng.random()

    entities = [("SUBJ", "Subject Bank", "subject", "", "")]
    half = n_peers // 2
    merged = "PEER_%s" % LETTERS[min(5, n_peers - 1)]
    silent = "PEER_%s" % LETTERS[max(0, n_peers - 2)]
    for i in range(n_peers):
        eid = "PEER_%s" % LETTERS[i]
        sets = "larger" if i < half else "smaller"
        breaks = periods[max(1, n_periods - 6)] if eid == merged else ""
        entities.append((eid, "Peer %s" % LETTERS[i], "peer", sets, breaks))
    for i in range(n_gsibs):
        entities.append(("GSIB_%d" % (i + 1), "GSIB %d" % (i + 1), "gsib", "", ""))
    write_csv(out, "entities.csv", ["entity", "label", "role", "sets", "break_periods"], entities)

    metrics = [
        # metric, label, unit, basis, pair, parent, amount, rank_from, order
        ("nim_fte", "Net interest margin", "rate", "fte", "nim_rep", "", "nii_fte", "", 1),
        ("nim_rep", "Net interest margin", "rate", "reported", "nim_fte", "", "nii_rep", "", 2),
        ("eff_fte", "Efficiency ratio", "pct", "fte", "eff_rep", "", "", "", 3),
        ("eff_rep", "Efficiency ratio", "pct", "reported", "eff_fte", "", "", "", 4),
        ("roaa", "Return on average assets", "rate", "", "", "", "net_income", "", 5),
        ("rotce", "Return on tangible common equity", "pct", "", "", "", "", "", 6),
        ("cet1", "CET1 ratio", "pct", "", "", "", "", "", 7),
        ("ldr", "Loans to deposits", "pct", "", "", "", "", "", 8),
        ("cod", "Cost of deposits", "rate", "", "", "", "", "", 9),
        ("nco", "Net charge-offs to average loans", "rate", "", "", "", "", "", 10),
        ("deposits", "Total deposits", "usd_m", "", "", "", "", "", 20),
        ("dep_nib", "Non-interest-bearing deposits", "usd_m", "", "", "deposits", "", "", 21),
        ("dep_core", "Interest-bearing core deposits", "usd_m", "", "", "deposits", "", "", 22),
        ("dep_time", "Time deposits", "usd_m", "", "", "deposits", "", "", 23),
        ("dep_brokered", "Brokered deposits", "usd_m", "", "", "deposits", "", "", 24),
        ("nii_fte", "Net interest income", "usd_m", "fte", "nii_rep", "", "", "", 30),
        ("nii_rep", "Net interest income", "usd_m", "reported", "nii_fte", "", "", "", 31),
        ("net_income", "Net income", "usd_m", "", "", "", "", "", 32),
    ]
    write_csv(out, "metrics.csv", ["metric", "label", "unit", "basis", "pair", "parent", "amount", "rank_from", "order"], metrics)

    # A common rate path: a plateau, then easing. Arithmetic only.
    path = []
    for t in range(n_periods):
        frac = t / float(max(1, n_periods - 1))
        path.append(5.3 if frac < 0.45 else 5.3 - (frac - 0.45) / 0.55 * 1.4)

    rows = []
    for eid, _label, role, _sets, _breaks in entities:
        big = role == "gsib"
        size = u(900000, 2600000) if big else (u(60000, 110000) if eid == "SUBJ" else u(25000, 190000))
        nim0 = u(1.6, 2.4) if big else u(2.6, 3.6)
        beta = u(0.05, 0.16)
        eff0 = u(58, 68) if big else u(52, 66)
        roaa0 = u(0.85, 1.25)
        cet10 = u(11.5, 14.5) if big else u(10.2, 13.0)
        ldr0 = u(55, 72) if big else u(72, 96)
        cod_beta = u(0.34, 0.5) if big else u(0.3, 0.52)
        nco0 = u(0.35, 0.7) if big else u(0.12, 0.45)
        nib0 = u(0.2, 0.34)
        time0 = u(0.1, 0.2)
        brk0 = u(0.02, 0.09)
        fte_gap = u(0.02, 0.07)
        growth = u(0.004, 0.016)
        assets = size
        for t, period in enumerate(periods):
            assets *= 1.0 + growth + u(-0.006, 0.008)
            if eid == merged and t >= max(1, n_periods - 6):
                merged_assets = assets * 1.38
            else:
                merged_assets = assets
            drift = (path[t] - path[0])
            nim_fte = nim0 + beta * drift + u(-0.05, 0.05) + (0.012 * t if eid == "SUBJ" else 0.0)
            nim_rep = nim_fte - fte_gap
            earning = merged_assets * 0.9
            nii_fte = earning * nim_fte / 100.0 / 4.0
            nii_rep = earning * nim_rep / 100.0 / 4.0
            eff_fte = eff0 - 0.1 * t * (1.0 if eid == "SUBJ" else 0.4) + u(-1.2, 1.2)
            eff_rep = eff_fte + fte_gap * 9.0
            roaa = roaa0 + 0.04 * drift + u(-0.06, 0.06)
            net_income = merged_assets * roaa / 100.0 / 4.0
            rotce = roaa * u(11.0, 13.5)
            cet1 = cet10 + 0.03 * t + u(-0.15, 0.15)
            deposits = merged_assets * u(0.78, 0.82)
            ldr = ldr0 + u(-1.0, 1.0) + 0.1 * t
            cod = 0.25 + cod_beta * path[t] + u(-0.04, 0.04)
            nco = nco0 + u(-0.05, 0.05)
            nib = deposits * (nib0 - 0.002 * t + u(-0.004, 0.004))
            time = deposits * (time0 + 0.003 * t + u(-0.004, 0.004))
            brokered = deposits * (brk0 + u(-0.003, 0.003))
            core = deposits * 0.985 - nib - time - brokered   # the last 1.5% is unclassified
            values = [("nim_fte", nim_fte, 4), ("nim_rep", nim_rep, 4), ("eff_fte", eff_fte, 3), ("eff_rep", eff_rep, 3),
                      ("roaa", roaa, 4), ("rotce", rotce, 3), ("cet1", cet1, 3), ("ldr", ldr, 3), ("cod", cod, 4),
                      ("nco", nco, 4), ("deposits", deposits, 3), ("dep_nib", nib, 3), ("dep_core", core, 3),
                      ("dep_time", time, 3), ("dep_brokered", brokered, 3), ("nii_fte", nii_fte, 3),
                      ("nii_rep", nii_rep, 3), ("net_income", net_income, 3)]
            for mid, value, places in values:
                flag = ""
                text = num(value, places)
                if eid == silent and t >= n_periods - 2:
                    text, flag = "", "NR"                      # stopped reporting
                elif role == "gsib" and mid == "dep_brokered" and eid.endswith("_1"):
                    text, flag = "", "NA"                      # line does not apply to this filer
                elif eid == "PEER_B" and mid == "nco" and t == n_periods - 3:
                    text, flag = "", ""                        # an unexplained gap: reported as "missing"
                rows.append((period, eid, mid, text, flag))
    write_csv(out, "values.csv", ["period", "entity", "metric", "value", "flag"], rows)


# ---------------------------------------------------------------- attribution (NIM story)

def make_nim(out: str, seed: int, n_periods: int, end: str) -> None:
    rng = random.Random(seed)
    periods = periods_back(end, n_periods)

    def u(lo: float, hi: float) -> float:
        return lo + (hi - lo) * rng.random()

    write_csv(out, "entities.csv", ["entity", "label", "role", "sets", "break_periods"],
              [("SUBJ", "Subject Bank", "subject", "", "")])

    line_map = [
        # line, label, side, tier, tier_label, order, scope
        ("loans_comm", "Commercial loans", "asset", "loans", "Loans", 10, "both"),
        ("loans_resi", "Residential loans", "asset", "loans", "Loans", 11, "both"),
        ("loans_cons", "Consumer loans", "asset", "loans", "Loans", 12, "both"),
        ("securities", "Securities", "asset", "securities", "Securities", 20, "both"),
        ("cash", "Cash and deposits with banks", "asset", "cash", "Cash", 30, "both"),
        ("cons_assets", "Consolidation: earning assets", "asset", "consolidation", "Consolidation adjustments", 40, "consolidated"),
        ("dda", "Non-interest-bearing deposits", "funding", "free", "Non-interest-bearing and equity", 50, "both"),
        ("equity", "Equity", "funding", "free", "Non-interest-bearing and equity", 51, "both"),
        ("sweep", "Affiliate sweep", "funding", "sweep", "Affiliate sweep", 60, "both"),
        ("aff_dep", "Other affiliate deposits", "funding", "affiliate", "Other affiliate funding", 70, "both"),
        ("int_chk", "Interest checking", "funding", "core", "Core interest-bearing", 80, "both"),
        ("mma", "Money market", "funding", "core", "Core interest-bearing", 81, "both"),
        ("savings", "Savings", "funding", "core", "Core interest-bearing", 82, "both"),
        ("cds", "Client time deposits", "funding", "core", "Core interest-bearing", 83, "both"),
        ("brokered", "Brokered time deposits", "funding", "wholesale", "Wholesale", 90, "both"),
        ("advances", "Term advances", "funding", "wholesale", "Wholesale", 91, "both"),
        ("fees", "Loan fees", "income", "", "", 100, "both"),
        ("hedges", "Hedge income", "income", "", "", 101, "both"),
        ("fte_adj", "Tax-equivalent adjustment", "fte", "", "", 102, "both"),
        ("paa", "Purchase accounting adjustments", "income", "", "", 110, "consolidated"),
    ]
    write_csv(out, "line_map.csv", ["line", "label", "side", "tier", "tier_label", "order", "scope"], line_map)

    policy = []
    for t in range(n_periods):
        frac = t / float(max(1, n_periods - 1))
        policy.append(5.3 if frac < 0.35 else 5.3 - (frac - 0.35) / 0.65 * 1.45)

    level = {"loans_comm": 9800.0, "loans_resi": 6200.0, "loans_cons": 1500.0, "securities": 5400.0, "cash": 1900.0,
             "dda": 5100.0, "equity": 2600.0, "sweep": 4300.0, "aff_dep": 1500.0, "int_chk": 2100.0, "mma": 4200.0,
             "savings": 900.0, "cds": 1700.0, "advances": 1300.0}
    growth = {"loans_comm": 0.009, "loans_resi": 0.006, "loans_cons": 0.004, "securities": 0.002, "cash": -0.004,
              "dda": -0.003, "equity": 0.004, "sweep": 0.012, "aff_dep": 0.001, "int_chk": 0.003, "mma": 0.007,
              "savings": -0.002, "cds": 0.011, "advances": 0.004}
    rate = {"loans_comm": (3.4, 0.6), "loans_resi": (3.9, 0.12), "loans_cons": (5.2, 0.45), "securities": (2.0, 0.25),
            "cash": (0.05, 0.98), "dda": (0.0, 0.0), "equity": (0.0, 0.0), "sweep": (0.1, 0.16), "aff_dep": (0.3, 0.55),
            "int_chk": (0.1, 0.3), "mma": (0.2, 0.72), "savings": (0.05, 0.2), "cds": (0.4, 0.82),
            "advances": (0.25, 0.97), "brokered": (0.3, 0.95)}
    launch = n_periods // 3          # brokered deposits start from nothing here
    rows = []
    reported = []
    for t, period in enumerate(periods):
        days = common.days_in_period(period)
        factor = days / 365.0
        bal, inc = {}, {}
        for key in level:
            level[key] *= 1.0 + growth[key] + u(-0.004, 0.004)
            bal[key] = round(level[key], 3)
        bal["brokered"] = 0.0 if t < launch else round(180.0 + 55.0 * (t - launch), 3)
        earning = bal["loans_comm"] + bal["loans_resi"] + bal["loans_cons"] + bal["securities"] + bal["cash"]
        funding = sum(bal[k] for k in ("dda", "equity", "sweep", "aff_dep", "int_chk", "mma", "savings", "cds", "brokered"))
        # Term advances fill most of the gap; under 1% of earning assets stays unclassified.
        bal["advances"] = round(max(200.0, earning * 0.994 - funding), 3)
        for key in bal:
            base_rate, beta = rate[key]
            lag = policy[max(0, t - 2)] if key in ("loans_resi", "securities", "cds", "savings") else policy[t]
            inc[key] = round(bal[key] * (base_rate + beta * lag) / 100.0 * factor, 3) if bal[key] else 0.0
        inc["fees"] = round(earning * 0.0011 * factor + u(-0.2, 0.2), 3)
        inc["hedges"] = round(-earning * 0.0009 * factor * (policy[t] - 4.2), 3)
        inc["fte_adj"] = round(earning * 0.0006 * factor, 3)
        inc["paa"] = round(-(5.0 - 0.06 * t + u(-0.1, 0.1)), 3)
        bal["cons_assets"] = round(260.0 + 2.0 * t, 3)
        inc["cons_assets"] = 0.0
        for key, _label, side, _tier, _tl, _order, _scope in line_map:
            balance = "" if side in ("income", "fte") else num(bal[key], 3)
            rows.append((period, key, balance, num(inc[key], 3)))
        # Disclosed control totals, built from the same lines so the walk ties to them.
        assets_sa = earning
        nii_sa_rep = (inc["loans_comm"] + inc["loans_resi"] + inc["loans_cons"] + inc["securities"] + inc["cash"]
                      + inc["fees"] + inc["hedges"]
                      - sum(inc[k] for k in ("sweep", "aff_dep", "int_chk", "mma", "savings", "cds", "brokered", "advances")))
        for scope, base, nii in (("standalone", assets_sa, nii_sa_rep),
                                 ("consolidated", assets_sa + bal["cons_assets"], nii_sa_rep + inc["paa"])):
            reported.append((period, scope, "reported", "base", num(base, 3)))
            reported.append((period, scope, "reported", "nii", num(nii, 3)))
            reported.append((period, scope, "fte", "base", num(base, 3)))
            reported.append((period, scope, "fte", "nii", num(nii + inc["fte_adj"], 3)))
    write_csv(out, "lines.csv", ["period", "line", "balance", "income"], rows)
    write_csv(out, "reported.csv", ["period", "scope", "basis", "measure", "value"], reported)


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Write a synthetic board-dashboard dataset.")
    parser.add_argument("--kind", choices=("peer", "nim"), required=True)
    parser.add_argument("--out", required=True, help="folder to write the CSV files into")
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--peers", type=int, default=12, help="peer: number of peers (2 to 26)")
    parser.add_argument("--gsibs", type=int, default=6, help="peer: number of GSIBs (0 to 9)")
    parser.add_argument("--periods", type=int, default=0, help="number of periods (default 20 quarters or 36 months)")
    parser.add_argument("--end", default="", help="last period, like 2026Q3 or 2026-11")
    args = parser.parse_args(argv)
    if args.kind == "peer":
        if not (2 <= args.peers <= 26) or not (0 <= args.gsibs <= 9):
            parser.error("--peers must be 2 to 26 and --gsibs 0 to 9")
        make_peer(args.out, args.seed, args.peers, args.gsibs, args.periods or 20, args.end or "2026Q3")
    else:
        make_nim(args.out, args.seed, args.periods or 36, args.end or "2026-11")
    print("wrote synthetic %s data to %s (seed %d)" % (args.kind, args.out, args.seed))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
