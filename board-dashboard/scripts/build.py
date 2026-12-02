#!/usr/bin/env python3
"""Build one offline HTML dashboard from spec.json plus the contract CSVs.

    python scripts/build.py <project folder>            build <project>/dist/index.html
    python scripts/build.py <project folder> --data D   read values/lines from folder D
    python scripts/build.py --init <new folder>         scaffold an empty project

Exit codes: 0 built; 1 a blocking check failed (nothing is written);
2 the spec or the data does not follow the contract.
Standard library only. Same inputs give the same bytes.
"""
from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402
import compute  # noqa: E402
import loader  # noqa: E402
from common import ContractError, TEXT, fmt  # noqa: E402

UNIT_WORD = {"pct": "%", "rate": "%", "usd_m": "$M", "bps": "bps", "x": "x", "count": "count"}
STEP_LABEL = {"asset_rate": "Asset yields", "asset_mix": "Asset mix", "funding_rate": "Funding costs",
              "funding_mix": "Funding mix", "other_income": "Other income",
              "consolidation": "Consolidation adjustments", "interaction": "Interaction"}
CONTROL_LABEL = {"basis": "Tax basis", "window": "Period", "gsib": TEXT["gsib_median"], "peer_set": "Peer set"}
TOGGLES = {"banks": {"label": TEXT["banks"], "options": [["0", "Off"], ["1", "On"]]},
           "fit": {"label": "Axis", "options": [["0", "All data"], ["1", "Peer range"]]},
           "unit": {"label": "Components", "options": [["share", "Share of total"], ["usd", "$M"]]}}


class BuildFailure(Exception):
    """A blocking check failed; the dashboard is not written."""


class Builder:
    def __init__(self, project: loader.Project):
        self.p = project
        self.t = project.tokens
        self.limits = self.t["limits"]
        self.checks = []          # {"group","label","status","detail","blocking"}
        self.exclusions = []      # M&A exclusions actually applied
        self.figures = {}
        self.manifest = []
        self.views = []
        p = project
        spec = p.spec
        self.bases = ["fte", "reported"] if "basis" in spec["controls"] else ["fte"]
        self.windows = [str(w) for w in spec["windows"]]
        self.sets = list(spec["peer_sets"]) if "peer_set" in spec["controls"] else ["peers"]
        self.subject = p.subject
        self.asof_label = self.plabel(p.as_of)
        self.has_breaks = any(e["breaks"] for e in p.peers)
        self.attribution = {}
        if p.has_lines:
            self._prepare_attribution()

    # ------------------------------------------------------------ small helpers

    def plabel(self, period: str) -> str:
        return common.period_label(period, self.t)

    def window_periods(self, w: str) -> list:
        n = int(w)
        return list(range(self.p.as_of_i - n + 1, self.p.as_of_i + 1))

    def window_words(self, w: str) -> str:
        return common.period_word(self.p.kind, int(w))

    def basis_title(self, basis: str) -> str:
        return TEXT["fte"] if basis == "fte" else TEXT["reported"].lower()

    def basis_sub(self, basis: str) -> str:
        return TEXT["fte_long"] if basis == "fte" else TEXT["reported_long"]

    def add_check(self, group, label, status, detail="", blocking=False):
        self.checks.append({"group": group, "label": label, "status": status, "detail": detail, "blocking": blocking})
        if status == "fail" and blocking:
            raise BuildFailure("%s: %s. %s" % (group, label, detail))

    def source_line(self) -> str:
        text = "Source: %s." % self.p.config["source"].rstrip(".")
        if self.p.config["synthetic"]:
            text += " " + TEXT["synthetic"]
        return text

    def key(self, depends, state) -> str:
        return "|".join(state[d] for d in depends)

    def states(self, depends):
        """Every combination of the state dimensions a figure depends on."""
        dims = {"basis": self.bases, "window": self.windows, "set": self.sets, "unit": ["share", "usd"], "ma": ["out", "in"]}
        combos = [{}]
        for d in depends:
            combos = [dict(c, **{d: v}) for c in combos for v in dims[d]]
        return combos

    def cohort(self, set_id: str) -> list:
        return list(self.p.peer_sets[set_id])

    def median_cohort(self, set_id: str, w: str, ma: str):
        """Peers that enter the median and band, and those left out for an M&A break.

        A bank with a break inside the period shown is left out of every pooled
        statistic for that period, on every tab, so the peer median is one number.
        It is still drawn and still ranked.
        """
        everyone = self.cohort(set_id)
        if ma == "in":
            return everyone, []
        excluded = compute.excluded_for_breaks([self.p.entity_by_id[e] for e in everyone],
                                               [self.p.periods[t] for t in self.window_periods(w)])
        out = {e["id"] for e in excluded}
        return [e for e in everyone if e not in out], excluded

    def break_note(self, excluded: list, view_id: str, w: str, shown: bool) -> list:
        if not excluded:
            return []
        names = ", ".join("%s (%s)" % (e["label"], ", ".join(self.plabel(x) for x in e["periods"])) for e in excluded)
        for e in excluded:
            self.exclusions.append({"view": view_id, "window": self.window_words(w), "bank": e["label"],
                                    "periods": ", ".join(self.plabel(x) for x in e["periods"])})
        lead = "Shown and ranked, but not in the peer median" if shown else "Not in the peer median or band"
        return ["%s, M&A discontinuity in the period: %s." % (lead, names)]

    def file_stem(self, view_id: str, name: str) -> str:
        return "%s_%s_%s" % (common.slug(self.subject["label"]), view_id, common.slug(name))

    # ------------------------------------------------------------ metric access

    def resolve(self, mid: str, basis: str) -> dict:
        """The metric row to use for a tax basis (the FTE or as-reported twin)."""
        if mid in loader.DERIVED and mid not in self.p.metrics:
            d = dict(loader.DERIVED[mid])
            sensitive = self.p.has_fte and mid in ("nim", "nii", "asset_yield")
            d.update({"id": mid, "derived": True, "basis": basis if sensitive else "", "parent": "", "amount": "",
                      "pair": "", "rank_from": "highest"})
            return d
        m = self.p.metrics[mid]
        if m["basis"] and m["basis"] != basis and m["pair"]:
            m = self.p.metrics[m["pair"]]
        return dict(m, derived=False)

    def has_unit_toggle(self, mid: str) -> bool:
        m = self.p.metrics.get(mid)
        return bool(m and m["unit"] == "usd_m" and m["parent"])

    def display(self, m: dict, unit_mode: str) -> dict:
        """Unit and label actually shown: a $ component defaults to its share of parent."""
        if not m["derived"] and m["unit"] == "usd_m" and m["parent"] and unit_mode == "share":
            parent = self.p.metrics[m["parent"]]
            return {"unit": "pct", "label": "%s, share of %s" % (m["label"], parent["label"][0].lower() + parent["label"][1:]),
                    "share": True}
        return {"unit": m["unit"], "label": m["label"], "share": False}

    def series(self, m: dict, entity: str, unit_mode: str, basis: str) -> list:
        """Full-history series for one entity (None where there is no value)."""
        p = self.p
        if m["derived"]:
            if entity != self.subject["id"]:
                return [None] * p.n
            return list(self.attribution[(self.headline_scope, basis)][m["id"]])
        raw = p.values.get(m["id"], {}).get(entity) or [None] * p.n
        if m["unit"] == "usd_m" and m["parent"] and unit_mode == "share":
            parent = p.values.get(m["parent"], {}).get(entity) or [None] * p.n
            return [compute.share_of(raw[t], parent[t]) for t in range(p.n)]
        return list(raw)

    def flag(self, m: dict, entity: str, period: str) -> str:
        return self.p.flags.get(m["id"], {}).get(entity, {}).get(period, "")

    def at(self, m, ids, t, unit_mode, basis) -> dict:
        return {e: self.series(m, e, unit_mode, basis)[t] for e in ids}

    # ------------------------------------------------------------ attribution prep

    def _prepare_attribution(self) -> None:
        p = self.p
        n = p.n
        if p.config["annualisation"] == "actual/365":
            self.ann = [365.0 / common.days_in_period(x) for x in p.periods]
        else:
            self.ann = [float(common.periods_per_year(p.kind))] * n
        self.headline_scope = "consolidated" if p.has_consolidated else "standalone"
        scopes = ["standalone"] + (["consolidated"] if p.has_consolidated else [])
        tie = self.limits["bridge_tie_bp"]
        for scope in scopes:
            for basis in (["fte", "reported"] if p.has_fte else ["fte"]):
                lines = compute.scope_lines(p.lines, scope, basis)
                try:
                    terms = compute.chain_terms(lines, self.ann, n)
                except compute.ComputeError as exc:
                    raise ContractError("lines.csv: %s" % exc)
                base = compute.base_series(lines, n)
                nii = compute.income_series(lines, n)
                margin = compute.margin_series(lines, self.ann, n)
                asset_inc = [sum(l["income"][t] for l in lines if l["side"] == "asset") for t in range(n)]
                fund_inc = [sum(l["income"][t] for l in lines if l["side"] == "funding") for t in range(n)]
                fund_bal = [sum(l["balance"][t] for l in lines if l["side"] == "funding") for t in range(n)]
                self.attribution[(scope, basis)] = {
                    "lines": lines, "terms": terms, "earning_assets": base, "nii": nii, "nim": margin,
                    "asset_yield": [self.ann[t] * asset_inc[t] / base[t] * 100.0 for t in range(n)],
                    "funding_cost": [(self.ann[t] * fund_inc[t] / fund_bal[t] * 100.0) if fund_bal[t] else None for t in range(n)],
                }
                # Disclosed control totals, where supplied: the lines must reach them, to the tie tolerance.
                rep_nii = p.reported.get("%s|%s|nii" % (scope, basis))
                rep_base = p.reported.get("%s|%s|base" % (scope, basis))
                if rep_nii and rep_base:
                    worst, where = 0.0, ""
                    for t in range(n):
                        if rep_nii[t] is None or rep_base[t] is None or not rep_base[t]:
                            continue
                        gap = abs(margin[t] - rep_nii[t] * self.ann[t] / rep_base[t] * 100.0) * 100.0
                        if gap > worst:
                            worst, where = gap, p.periods[t]
                    label = "Lines sum to the reported net interest margin: %s, %s" % (scope, self.basis_sub(basis))
                    if worst > tie:
                        self.add_check("Reconciliation", label, "fail",
                                       "largest gap %.2f bps in %s (tolerance %s bp). A line is missing from lines.csv or "
                                       "line_map.csv; there is no plug bar, so add the line" % (worst, where, tie), blocking=True)
                    self.add_check("Reconciliation", label, "pass", "largest gap %.2f bps" % worst)
                else:
                    self.add_check("Reconciliation", "Reported totals supplied: %s, %s" % (scope, self.basis_sub(basis)),
                                   "not applicable", "no reported.csv rows; the walk ties to the margin computed from lines.csv")

    # ------------------------------------------------------------ figure: rank bars

    def fig_rank(self, view_id: str, mid: str) -> str:
        p = self.p
        fid = "%s-rank-%s" % (view_id, common.slug(mid))
        depends = ["basis", "set"] + (["window", "ma"] if self.has_breaks else []) + (["unit"] if self.has_unit_toggle(mid) else [])
        t = p.as_of_i
        variants = {}
        wrap = self.t["chart"]["label"]["rank_wrap_chars"]
        for st in self.states(depends):
            basis, set_id, unit_mode = st.get("basis", "fte"), st["set"], st.get("unit", "share")
            w = st.get("window", self.windows[0])
            m = self.resolve(mid, basis)
            d = self.display(m, unit_mode)
            cohort = self.cohort(set_id)
            pooled, excluded = self.median_cohort(set_id, w, st.get("ma", "out"))
            ids = [self.subject["id"]] + cohort
            vals = self.at(m, ids + [g["id"] for g in p.gsibs], t, unit_mode, basis)
            stats = compute.cohort_stats(vals, pooled)
            gstats = compute.cohort_stats(vals, [g["id"] for g in p.gsibs]) if p.gsibs else None
            rank = compute.rank_of(self.subject["id"], vals, cohort, m["rank_from"])
            shown = [e for e in ids if vals[e] is not None]
            shown.sort(key=lambda e: (-vals[e], p.entity_by_id[e]["label"]))
            notes = ["%s: %s." % (self.subject["label"], compute.rank_text(rank)[0].lower() + compute.rank_text(rank)[1:])]
            absent = [p.entity_by_id[e]["label"] for e in cohort if vals[e] is None]
            if absent:
                notes.append("No value for %s, so left out of the rank and the median: %s." % (self.asof_label, ", ".join(absent)))
            notes += self.break_note(excluded, view_id, w, True)
            values = [vals[e] for e in shown]
            rng = compute.nice_range(min(values + [0.0]), max(values + [0.0]), self.t["chart"]["ticks"]["target_y"], include_zero=True)
            basis_part = ", %s" % self.basis_title(m["basis"]) if m["basis"] else ""
            sub_basis = ", %s" % self.basis_sub(m["basis"]) if m["basis"] else ""
            set_word = "peers" if set_id == "peers" else "'%s' peers" % set_id
            variants[self.key(depends, st)] = {
                "title": "%s: %s, %s%s" % (self.subject["label"], d["label"], self.asof_label, basis_part),
                "subtitle": "%s%s, %s. Ranked high to low. Peer median of %d %s, excluding %s."
                            % (UNIT_WORD[d["unit"]], sub_basis, self.asof_label, stats["n"], set_word, self.subject["label"]),
                "source": self.source_line(), "notes": notes,
                "labels": ["<br>".join(common.wrap_label(p.entity_by_id[e]["label"], wrap)) for e in shown],
                "values": values, "texts": [fmt(vals[e], d["unit"], self.t) for e in shown],
                "roles": ["subject" if e == self.subject["id"] else "peer" for e in shown],
                "range": rng["range"],
                "median": None if stats["median"] is None else
                {"value": stats["median"], "text": "%s %s" % (TEXT["peer_median"], fmt(stats["median"], d["unit"], self.t))},
                "gsib": None if (not gstats or gstats["median"] is None) else
                {"value": gstats["median"], "text": "%s %s" % (TEXT["gsib_median"], fmt(gstats["median"], d["unit"], self.t))},
                "rank": compute.rank_text(rank),
                "file": self.file_stem(view_id, "%s-%s" % (mid, p.as_of)),
                "csv": {"columns": ["bank", "role", "period", "measure", "unit", "basis", "value"],
                        "rows": [[p.entity_by_id[e]["label"], "subject" if e == self.subject["id"] else "peer", p.as_of,
                                  d["label"], UNIT_WORD[d["unit"]], m["basis"], vals[e]] for e in shown]
                        + [["Peer median", "statistic", p.as_of, d["label"], UNIT_WORD[d["unit"]], m["basis"], stats["median"]]]},
                "audit": {"metric": m["id"], "unit_mode": unit_mode if d["share"] else "level", "period": p.as_of,
                          "cohort": pooled, "rank_cohort": cohort, "median": stats["median"], "rank": rank["rank"], "rank_n": rank["n"],
                          "rank_from": m["rank_from"], "gsib_median": gstats["median"] if gstats else None},
                "meta": {"unit": d["unit"], "basis": m["basis"], "period": p.as_of, "series": 2, "axes": 1,
                         "zero_based": True, "labels": "values", "lead_unit": d["unit"]},
            }
        self.figures[fid] = {"fn": "rankBars", "depends": depends, "variants": variants, "bars": len(p.peers) + 1}
        return fid

    # ------------------------------------------------------------ figure: trend line

    def fig_trend(self, view_id: str, mid: str) -> str:
        p = self.p
        fid = "%s-trend-%s" % (view_id, common.slug(mid))
        derived = mid in loader.DERIVED and mid not in p.metrics
        depends = (["basis", "window"] + ([] if derived else ["set"]) + (["unit"] if self.has_unit_toggle(mid) else [])
                   + (["ma"] if (self.has_breaks and not derived) else []))
        variants = {}
        target = self.t["chart"]["ticks"]["target_y"]
        for st in self.states(depends):
            basis, w, set_id, unit_mode = st.get("basis", "fte"), st["window"], st.get("set", "peers"), st.get("unit", "share")
            m = self.resolve(mid, basis)
            d = self.display(m, unit_mode)
            idx = self.window_periods(w)
            # Forecast periods after the as-of date extend the subject's line only.
            subj_full = self.series(m, self.subject["id"], unit_mode, basis)
            fc = [t for t in range(p.as_of_i + 1, p.n)
                  if subj_full[t] is not None and self.flag(m, self.subject["id"], p.periods[t]) == "F"]
            xs = idx + fc
            labels = [self.plabel(p.periods[t]) for t in xs]
            subject_y = [subj_full[t] for t in xs]
            unit = d["unit"]
            notes, lines_out = [], {}
            band = median_y = gsib_y = None
            banks = []
            lo_peer = hi_peer = None
            cohort_n = 0
            if not derived:
                cohort_all = self.cohort(set_id)
                cohort, excluded = self.median_cohort(set_id, w, st.get("ma", "out"))
                cohort_n = len(cohort)
                notes += self.break_note(excluded, view_id, w, False)
                per_entity = {e: self.series(m, e, unit_mode, basis) for e in cohort_all + [g["id"] for g in p.gsibs]}
                median_y, q1, q3, los, his = [], [], [], [], []
                for t in idx:
                    s = compute.cohort_stats({e: per_entity[e][t] for e in cohort}, cohort)
                    median_y.append(s["median"]); q1.append(s["q1"]); q3.append(s["q3"]); los.append(s["lo"]); his.append(s["hi"])
                pad = [None] * len(fc)
                band = {"lo": q1 + pad, "hi": q3 + pad}
                peer_los = [v for v in los if v is not None]
                peer_his = [v for v in his if v is not None]
                if peer_los:
                    lo_peer, hi_peer = min(peer_los), max(peer_his)
                if p.gsibs:
                    gsib_y = []
                    for t in idx:
                        g = compute.cohort_stats({x["id"]: per_entity[x["id"]][t] for x in p.gsibs}, [x["id"] for x in p.gsibs])
                        gsib_y.append(g["median"])
                    gsib_y = gsib_y + pad
                median_y = median_y + pad
                banks = [{"name": p.entity_by_id[e]["label"], "y": [per_entity[e][t] for t in idx] + pad} for e in cohort_all]
            second = None
            if derived and mid == "nim" and self.headline_scope == "consolidated":
                sa = self.attribution[("standalone", basis)]["nim"]
                second = {"name": TEXT["standalone"], "y": [sa[t] for t in xs]}

            def end_text(name, ys):
                last = [v for v in ys[:len(idx)] if v is not None]
                return "%s %s" % (name, fmt(last[-1], unit, self.t)) if last else name

            everything = [v for v in subject_y if v is not None]
            for ys in (median_y, second["y"] if second else None, band["lo"] if band else None, band["hi"] if band else None):
                if ys:
                    everything += [v for v in ys if v is not None]
            with_gsib = everything + [v for v in (gsib_y or []) if v is not None]
            if not everything:
                raise ContractError("view '%s': metric '%s' has no values in the %s to %s"
                                    % (view_id, mid, self.window_words(w), self.asof_label))
            zero = unit == "usd_m"
            r_all = compute.nice_range(min(everything), max(everything), target, include_zero=zero)
            r_gsib = compute.nice_range(min(with_gsib), max(with_gsib), target, include_zero=zero)
            if lo_peer is not None:
                span = (hi_peer - lo_peer) or abs(hi_peer) * 0.05 or 1.0
                r_fit = compute.nice_range(lo_peer - span * 0.06, hi_peer + span * 0.06, target)
                clipped = [v for v in subject_y if v is not None and (v < r_fit["range"][0] or v > r_fit["range"][1])]
            else:
                r_fit, clipped = r_all, []
            ticks_x = self._x_ticks(len(xs), len(idx) - 1)
            basis_part = ", %s" % self.basis_title(m["basis"]) if m["basis"] else ""
            sub_basis = ", %s" % self.basis_sub(m["basis"]) if m["basis"] else ""
            first, last = labels[0], self.plabel(p.periods[idx[-1]])
            sub = "%s%s, %s to %s." % (UNIT_WORD[unit], sub_basis, self.window_words(w), last)
            if not derived:
                set_word = "peers" if set_id == "peers" else "'%s' peers" % set_id
                sub += " Dashed line: median of %d %s, excluding %s. Shaded: %s." % (
                    cohort_n, set_word, self.subject["label"], TEXT["band"].lower())
            elif second:
                sub += " Thick line: %s. Thin line: %s." % (TEXT["consolidated"].lower(), TEXT["standalone"].lower())
            if fc:
                sub += " Dashed after %s: forecast." % last
            subject_name = (TEXT["consolidated"] if (second and derived) else self.subject["label"])
            series_count = 1 + (1 if median_y else 0) + (1 if band else 0) + (1 if gsib_y else 0) + (1 if second else 0) + (1 if banks else 0)
            csv_rows = []
            for i, t in enumerate(xs):
                per = p.periods[t]
                csv_rows.append([per, subject_name, d["label"], UNIT_WORD[unit], m["basis"], subject_y[i]])
                if second:
                    csv_rows.append([per, second["name"], d["label"], UNIT_WORD[unit], m["basis"], second["y"][i]])
                if median_y:
                    csv_rows.append([per, TEXT["peer_median"], d["label"], UNIT_WORD[unit], m["basis"], median_y[i]])
                    csv_rows.append([per, "Peer lower quartile", d["label"], UNIT_WORD[unit], m["basis"], band["lo"][i]])
                    csv_rows.append([per, "Peer upper quartile", d["label"], UNIT_WORD[unit], m["basis"], band["hi"][i]])
                if gsib_y:
                    csv_rows.append([per, TEXT["gsib_median"], d["label"], UNIT_WORD[unit], m["basis"], gsib_y[i]])
            variants[self.key(depends, st)] = {
                "title": "%s: %s, %s to %s%s" % (self.subject["label"], d["label"], first, last, basis_part),
                "subtitle": sub, "source": self.source_line(), "notes": notes,
                "note_fit": ("Axis fitted to the peer range; %s lies outside it in %d period%s."
                             % (self.subject["label"], len(clipped), "" if len(clipped) == 1 else "s")) if clipped else "",
                "x": labels, "ticks_x": ticks_x,
                "subject": {"name": subject_name, "y": subject_y, "end": end_text(subject_name, subject_y)},
                "second": None if not second else dict(second, end=end_text(second["name"], second["y"])),
                "median": None if not median_y else {"name": TEXT["peer_median"], "y": median_y, "end": end_text(TEXT["peer_median"], median_y)},
                "gsib": None if not gsib_y else {"name": TEXT["gsib_median"], "y": gsib_y, "end": end_text(TEXT["gsib_median"], gsib_y)},
                "band": band, "banks": banks,
                "forecast_from": (len(idx) - 1) if fc else None,
                "range": {"all": r_all, "all_gsib": r_gsib, "fit": r_fit},
                "tick": common.tick_format(unit, self.t),
                "file": self.file_stem(view_id, "%s-%s" % (mid, p.as_of)),
                "csv": {"columns": ["period", "series", "measure", "unit", "basis", "value"], "rows": csv_rows},
                "audit": None if derived else {"metric": m["id"], "unit_mode": unit_mode if d["share"] else "level",
                                               "periods": [p.periods[t] for t in idx], "cohort": cohort,
                                               "median": median_y[:len(idx)],
                                               "gsib_median": gsib_y[:len(idx)] if gsib_y else None},
                "meta": {"unit": unit, "basis": m["basis"], "period": p.as_of, "series": series_count, "axes": 1,
                         "zero_based": zero, "labels": "direct", "lead_unit": unit,
                         "direct_labels": 1 + (1 if median_y else 0) + (1 if gsib_y else 0) + (1 if second else 0)},
            }
        self.figures[fid] = {"fn": "trendLine", "depends": depends, "variants": variants}
        return fid

    def _x_ticks(self, count: int, anchor: int) -> list:
        """Indices of the period labels to print: evenly spaced, always including the as-of period."""
        most = self.t["chart"]["ticks"]["max_x"]
        step = 1
        while (count + step - 1) // step > most:
            step += 1
        return sorted({i for i in range(count) if (anchor - i) % step == 0})

    # ------------------------------------------------------------ figure: stack

    def fig_stack(self, view_id: str, stack: str, order: str) -> str:
        p = self.p
        fid = "%s-stack-%s" % (view_id, common.slug(stack))
        depends = ["window", "unit"]
        limits = self.limits
        if stack == "funding":
            att = self.attribution[(self.headline_scope, self.bases[0])]
            st = compute.stack_series(att["lines"], p.n)
            tier_label = {}
            for ln in att["lines"]:
                if ln["side"] == "funding":
                    tier_label.setdefault(ln["tier"], ln["tier_label"])
            bands = [{"name": tier_label[x["tier"]], "values": x["values"]} for x in st["tiers"]]
            total, residual = st["total"], st["residual"]
            what, parent_label = "Funding mix", "earning assets"
            balance_word = "average balances"
        else:
            parent = p.metrics[stack]
            children = sorted((m for m in p.metrics.values() if m["parent"] == stack), key=lambda m: (m["order"], m["id"]))
            subj = self.subject["id"]
            total = p.values.get(stack, {}).get(subj) or [None] * p.n
            comps = {c["id"]: (p.values.get(c["id"], {}).get(subj) or [None] * p.n) for c in children}
            residual = compute.component_stack(comps, total)["residual"]
            bands = [{"name": c["label"], "values": comps[c["id"]]} for c in children]
            what, parent_label = "%s by component" % parent["label"], parent["label"][0].lower() + parent["label"][1:]
            balance_word = "balances"
        ramp_len = len(self.t["color"]["ramp"])
        if order == "ordered" and len(bands) > ramp_len:
            raise ContractError("view '%s': %d ordered tiers; at most %d plus '%s'. Merge tiers in the mapping, or set "
                                "\"order\": \"unordered\"" % (view_id, len(bands), ramp_len, TEXT["other_net"]))
        tol = limits["stack_residual_pct"]
        worst = 0.0
        for t in self.window_periods(max(self.windows, key=int)):
            if total[t] and residual[t] is not None:
                worst = max(worst, abs(residual[t] / total[t] * 100.0))
            if total[t] is not None and residual[t] is not None:
                gap = abs(sum(b["values"][t] for b in bands) + residual[t] - total[t])
                if gap > 1e-6 * max(1.0, abs(total[t])):
                    self.add_check("Reconciliation", "Stack sums to total: %s" % what, "fail",
                                   "gap %.2f in %s" % (gap, p.periods[t]), blocking=True)
        self.add_check("Reconciliation", "Stack sums to total: %s" % what, "pass", "bands plus '%s' equal the total in every period" % TEXT["other_net"])
        self.add_check("Reconciliation", "'%s' within %s%% of total: %s" % (TEXT["other_net"], tol, what),
                       "pass" if worst <= tol else "fail", "largest residual %.2f%% of %s" % (worst, parent_label))
        variants = {}
        for stt in self.states(depends):
            w, unit_mode = stt["window"], stt["unit"]
            idx = self.window_periods(w)
            n = len(idx)
            if n >= limits["area_from_periods"]:
                mode = "area"
            else:
                mode = "columns"
                idx = idx[-limits["max_stack_columns"]:]
            unit = "pct" if unit_mode == "share" else "usd_m"
            rows_out, csv_rows = [], []
            show_other = any(residual[t] is not None and total[t] and abs(residual[t] / total[t]) > 1e-9 for t in idx)
            all_bands = bands + ([{"name": TEXT["other_net"], "values": residual, "other": True}] if show_other else [])
            if len(all_bands) > limits["max_stack_tiers"]:
                raise ContractError("view '%s': %d bands including '%s'; at most %d" % (view_id, len(all_bands), TEXT["other_net"], limits["max_stack_tiers"]))
            for i, b in enumerate(all_bands):
                ys = []
                for t in idx:
                    v = b["values"][t]
                    if v is None or total[t] is None:
                        ys.append(None)
                    else:
                        ys.append(v / total[t] * 100.0 if unit_mode == "share" else v)
                if b.get("other"):
                    role = "other"
                elif order == "ordered":
                    k = len(bands)
                    role = "ramp:%d" % (int(round(i * (ramp_len - 1) / float(k - 1))) if k > 1 else ramp_len - 1)
                else:
                    role = "cat:%d" % i
                rows_out.append({"name": b["name"], "y": ys, "role": role,
                                 "end": common.wrap_label("%s %s" % (b["name"], fmt(ys[-1], unit, self.t)),
                                                          self.t["chart"]["label"]["stack_wrap_chars"])})
                for j, t in enumerate(idx):
                    csv_rows.append([p.periods[t], b["name"], what, UNIT_WORD[unit], ys[j]])
            tops = [sum(max(0.0, r["y"][j] or 0.0) for r in rows_out) for j in range(len(idx))]
            lows = [sum(min(0.0, r["y"][j] or 0.0) for r in rows_out) for j in range(len(idx))]
            rng = ({"range": [min(0.0, min(lows)), 100.0], "ticks": [0, 25, 50, 75, 100]} if unit_mode == "share" and min(lows) >= 0
                   else compute.nice_range(min(lows), max(tops), self.t["chart"]["ticks"]["target_y"], include_zero=True))
            first, last = self.plabel(p.periods[idx[0]]), self.plabel(p.periods[idx[-1]])
            unit_sub = ("%% of %s" % parent_label) if unit_mode == "share" else "$M"
            variants[self.key(depends, stt)] = {
                "title": "%s: %s, %s to %s" % (self.subject["label"], what[0].lower() + what[1:], first, last),
                "subtitle": "%s, %s, %s to %s. Bands sum to the total%s." % (
                    unit_sub, balance_word, common.period_word(p.kind, len(idx)), last,
                    "; '%s' is the unclassified remainder" % TEXT["other_net"] if show_other else ""),
                "source": self.source_line(), "notes": [],
                "x": [self.plabel(p.periods[t]) for t in idx], "ticks_x": self._x_ticks(len(idx), len(idx) - 1),
                "bands": rows_out, "mode": mode, "range": rng, "tick": common.tick_format(unit, self.t, extra=-1 if unit == "pct" else 0),
                "file": self.file_stem(view_id, "%s-%s" % (stack, p.as_of)),
                "csv": {"columns": ["period", "band", "measure", "unit", "value"], "rows": csv_rows},
                "audit": {"periods": [p.periods[t] for t in idx], "unit_mode": unit_mode,
                          "totals": [100.0 if unit_mode == "share" else total[t] for t in idx]},
                "meta": {"unit": unit, "basis": "", "period": p.as_of, "series": len(rows_out), "axes": 1,
                         "zero_based": True, "labels": "keyed", "lead_unit": unit},
            }
        self.figures[fid] = {"fn": "stack", "depends": depends, "variants": variants}
        return fid

    # ------------------------------------------------------------ figure: bridge

    def fig_bridge(self, view_id: str, scope: str, mix_detail: str) -> str:
        p = self.p
        scope = self.headline_scope if scope == "headline" else scope
        fid = "%s-bridge-%s" % (view_id, scope)
        depends = ["basis", "window"]
        tie = self.limits["bridge_tie_bp"]
        bt = self.t["chart"]["bridge"]
        wrap = self.t["chart"]["label"]["wrap_chars"]
        extra = self.t["format"]["table_extra_decimals"]
        variants = {}
        for st in self.states(depends):
            basis, w = st["basis"], st["window"]
            if not p.has_fte and basis != "fte":
                basis_key = "fte"
            else:
                basis_key = basis
            att = self.attribution[(scope, basis_key)]
            steps_back = int(w)
            end = p.as_of_i
            start = end - steps_back
            if start < 0:
                raise ContractError("view '%s': a walk over %s needs data from %s; the data starts at %s. Use a shorter window"
                                    % (view_id, self.window_words(w),
                                       self.plabel(common.period_from_index(p.kind, common.period_index(p.as_of) - steps_back)),
                                       self.plabel(p.periods[0])))
            zeros = set(compute.structural_zero_steps(att["lines"], att["terms"], p.n, mix_detail))
            steps = [s for s in compute.bridge_window(att["lines"], att["terms"], start, end, mix_detail) if s["key"] not in zeros]
            dropped = [s for s in compute.bridge_window(att["lines"], att["terms"], start, end, mix_detail) if s["key"] in zeros]
            v0, v1 = att["nim"][start], att["nim"][end]
            gap = abs(v0 + sum(s["value"] for s in steps) + sum(s["value"] for s in dropped) - v1) * 100.0
            label = "Bridge ties: %s, %s, %s to %s" % (scope, self.basis_sub(basis_key), self.plabel(p.periods[start]), self.plabel(p.periods[end]))
            if gap > tie:
                self.add_check("Reconciliation", label, "fail", "start plus steps misses the end by %.2f bps (tolerance %s bp)" % (gap, tie), blocking=True)
            self.add_check("Reconciliation", label, "pass", "start plus steps equals end, gap %.2f bps; no plug bar" % gap)
            tier_label = {}
            for ln in att["lines"]:
                if ln["side"] in ("asset", "funding"):
                    tier_label.setdefault(ln["tier"], ln["tier_label"])
            names, bases_, heights, roles, texts, values = [], [], [], [], [], []
            level = v0
            levels = [v0]
            for s in steps:
                name = ("Mix: %s" % tier_label[s["tier"]]) if s["tier"] else STEP_LABEL[s["key"]]
                names.append(name)
                new = level + s["value"]
                bases_.append(min(level, new)); heights.append(abs(s["value"]))
                roles.append("increase" if s["value"] >= 0 else "decrease")
                texts.append(fmt(s["value"] * 100.0, "bps", self.t, variance=True))
                values.append(s["value"] * 100.0)
                level = new
                levels.append(level)
            lo, hi = min(levels + [v1]), max(levels + [v1])
            span = (hi - lo) or abs(hi) * 0.02 or 0.01
            full = span / (1.0 - bt["base_frac"] - bt["headroom_frac"])
            ymin = lo - full * bt["base_frac"]
            broken = ymin > 0
            if not broken:
                ymin = min(0.0, lo)
            ymax = hi + full * bt["headroom_frac"]
            start_l, end_l = self.plabel(p.periods[start]), self.plabel(p.periods[end])
            x = ["<br>".join(common.wrap_label(n, wrap)) for n in [start_l] + names + [end_l]]
            b_base = [ymin] + bases_ + [ymin]
            b_h = [v0 - ymin] + heights + [v1 - ymin]
            b_roles = ["total"] + roles + ["total"]
            b_text = [fmt(v0, "rate", self.t)] + texts + [fmt(v1, "rate", self.t)]
            tops = [v0] + [bases_[i] + heights[i] for i in range(len(steps))] + [v1]
            run = [v0] + levels[1:] + [v1]
            # Reconciliation table: one decimal more than the bars.
            rows = compute.tier_table(att["lines"], att["terms"], self.ann, start, end, p.n)
            table_rows = []
            side_word = {"asset": "Assets", "funding": "Funding"}
            tot = {"rate": 0.0, "mix": 0.0, "inter": 0.0, "other": 0.0, "total": 0.0}
            for r in rows:
                if r["side"] in ("asset", "funding"):
                    name = "%s: %s" % (side_word[r["side"]], tier_label[r["tier"]])
                    cells = [name, fmt(r["weight_start"], "pct", self.t), fmt(r["weight_end"], "pct", self.t),
                             fmt(r["rate_start"], "rate", self.t), fmt(r["rate_end"], "rate", self.t),
                             fmt(r["rate"] * 100.0, "bps", self.t, extra=extra, bare=True, variance=True),
                             fmt(r["mix"] * 100.0, "bps", self.t, extra=extra, bare=True, variance=True),
                             fmt(r["inter"] * 100.0, "bps", self.t, extra=extra, bare=True, variance=True)]
                else:
                    name = STEP_LABEL[r["side"]]
                    cells = [name, "", "", fmt(r["rate_start"], "rate", self.t), fmt(r["rate_end"], "rate", self.t), "", "", ""]
                cells.append(fmt(r["total"] * 100.0, "bps", self.t, extra=extra, bare=True, variance=True))
                table_rows.append({"cells": cells, "kind": "row",
                                   "raw": [r["rate"] * 100.0, r["mix"] * 100.0, r["inter"] * 100.0, r["other"] * 100.0, r["total"] * 100.0]})
                for k in tot:
                    tot[k] += r[k]
            scope_word = TEXT[scope]
            table_rows.append({"cells": ["%s net interest margin" % scope_word, "", "", fmt(v0, "rate", self.t), fmt(v1, "rate", self.t),
                                         fmt(tot["rate"] * 100.0, "bps", self.t, extra=extra, bare=True, variance=True),
                                         fmt(tot["mix"] * 100.0, "bps", self.t, extra=extra, bare=True, variance=True),
                                         fmt(tot["inter"] * 100.0, "bps", self.t, extra=extra, bare=True, variance=True),
                                         fmt((v1 - v0) * 100.0, "bps", self.t, extra=extra, bare=True, variance=True)],
                               "kind": "total", "raw": [tot["rate"] * 100.0, tot["mix"] * 100.0, tot["inter"] * 100.0, tot["other"] * 100.0, (v1 - v0) * 100.0]})
            if scope == "consolidated":
                sa = self.attribution[("standalone", basis_key)]["nim"]
                table_rows.append({"cells": ["Memo: %s net interest margin" % TEXT["standalone"].lower(), "", "",
                                             fmt(sa[start], "rate", self.t), fmt(sa[end], "rate", self.t), "", "", "",
                                             fmt((sa[end] - sa[start]) * 100.0, "bps", self.t, extra=extra, bare=True, variance=True)],
                                   "kind": "memo", "raw": None})
            basis_part = ", %s" % self.basis_title(basis_key) if p.has_fte else ""
            sub_basis = ", %s" % self.basis_sub(basis_key) if p.has_fte else ""
            variants[self.key(depends, st)] = {
                "title": "%s: %s net interest margin, %s to %s%s" % (self.subject["label"], scope_word.lower(), start_l, end_l, basis_part),
                "subtitle": "%% at each end, steps in bps%s, change over %s to %s. Rate and mix effects are chain-linked period by period; "
                            "interaction is its own bar; nothing is a residual." % (sub_basis, self.window_words(w), end_l),
                "source": self.source_line(), "notes": [TEXT["rounding"]],
                "x": x, "base": b_base, "height": b_h, "roles": b_roles, "texts": b_text, "tops": tops, "run": run,
                "ymin": ymin, "ymax": ymax, "broken": broken,
                "table": {"caption": "Reconciliation: %s net interest margin, %s to %s%s. Weights in %% of earning assets, rates in %%, effects in bps."
                                     % (scope_word.lower(), start_l, end_l, sub_basis),
                          "columns": ["", "Weight %s" % start_l, "Weight %s" % end_l, "Rate %s" % start_l, "Rate %s" % end_l,
                                      "Rate effect", "Mix effect", "Interaction", "Total"],
                          "rows": table_rows},
                "file": self.file_stem(view_id, "bridge-%s-%s" % (scope, p.as_of)),
                "csv": {"columns": ["step", "kind", "value", "unit", "basis", "from", "to"],
                        "rows": [[start_l, "total", v0, "%", basis_key, p.periods[start], p.periods[end]]]
                        + [[names[i], roles[i], values[i], "bps", basis_key, p.periods[start], p.periods[end]] for i in range(len(steps))]
                        + [[end_l, "total", v1, "%", basis_key, p.periods[start], p.periods[end]]]},
                "audit": {"scope": scope, "basis": basis_key, "from": p.periods[start], "to": p.periods[end],
                          "start": v0, "end": v1, "steps": [s["value"] for s in steps]},
                "meta": {"unit": "rate", "basis": basis_key if p.has_fte else "", "period": p.as_of, "series": 3, "axes": 0,
                         "zero_based": not broken, "break_mark": broken, "labels": "values", "lead_unit": "rate"},
            }
        self.figures[fid] = {"fn": "bridge", "depends": depends, "variants": variants}
        return fid

    # ------------------------------------------------------------ figure: ratio strip and key-ratio table

    def _ratio_row(self, mid: str, basis: str, set_id: str, unit_mode: str, w: str, ma: str = "out") -> dict:
        """One metric's headline facts at the as-of period: value, second line, median, rank."""
        p = self.p
        m = self.resolve(mid, basis)
        d = self.display(m, unit_mode)
        t = p.as_of_i
        subj = self.subject["id"]
        subj_series = self.series(m, subj, unit_mode, basis)
        row = {"label": d["label"] + (" (%s)" % self.basis_title(m["basis"]) if m["basis"] else ""),
               "unit": d["unit"], "value": subj_series[t], "value_text": fmt(subj_series[t], d["unit"], self.t),
               "second": "", "median": None, "median_text": "", "gsib_text": "", "rank": "", "context": "",
               "basis": m["basis"], "metric": m["id"], "share": d["share"]}
        if m["derived"]:
            if mid == "nim" and self.headline_scope == "consolidated":
                sa = self.attribution[("standalone", basis)]["nim"][t]
                row["second"] = "%s %s" % (TEXT["standalone"], fmt(sa, "rate", self.t))
            prev = subj_series[t - 1] if t > 0 else None
            if prev is not None and subj_series[t] is not None:
                if d["unit"] == "rate":
                    change = fmt((subj_series[t] - prev) * 100.0, "bps", self.t, variance=True)
                else:
                    change = fmt(subj_series[t] - prev, d["unit"], self.t, variance=True)
                row["context"] = "%s vs %s" % (change, self.plabel(p.periods[t - 1]))
        else:
            if d["share"]:
                row["second"] = fmt(self.p.values.get(m["id"], {}).get(subj, [None] * p.n)[t], "usd_m", self.t)
            elif m["amount"]:
                amount = self.resolve(m["amount"], basis)
                row["second"] = "%s %s" % (fmt(p.values.get(amount["id"], {}).get(subj, [None] * p.n)[t], "usd_m", self.t),
                                           amount["label"][0].lower() + amount["label"][1:])
            cohort = self.cohort(set_id)
            pooled, excluded = self.median_cohort(set_id, w, ma)
            ids = [subj] + cohort + [g["id"] for g in p.gsibs]
            vals = self.at(m, ids, t, unit_mode, basis)
            stats = compute.cohort_stats(vals, pooled)
            row["median"] = stats["median"]
            row["median_text"] = fmt(stats["median"], d["unit"], self.t)
            row["cohort"] = pooled
            row["rank_cohort"] = cohort
            row["excluded"] = excluded
            row["lo"], row["hi"] = stats["lo"], stats["hi"]
            if p.gsibs:
                g = compute.cohort_stats(vals, [x["id"] for x in p.gsibs])
                row["gsib_text"] = fmt(g["median"], d["unit"], self.t)
                row["gsib"] = g["median"]
            rk = compute.rank_of(subj, vals, cohort, m["rank_from"])
            row["absent"] = [p.entity_by_id[e]["label"] for e in rk["absent"]]
            row["rank"] = compute.rank_text(rk)
            row["rank_n"], row["rank_i"], row["rank_from"] = rk["n"], rk["rank"], m["rank_from"]
        n_spark = min(self.limits["spark_periods"], t + 1)
        row["spark"] = [subj_series[i] for i in range(t - n_spark + 1, t + 1)]
        return row

    def absent_note(self, rows: list) -> list:
        """Name the banks that had no value, once, under a strip or table."""
        names = []
        for r in rows:
            for label in r.get("absent", []):
                if label not in names:
                    names.append(label)
        if not names:
            return []
        return ["No value for %s on at least one measure, so left out of that rank and median: %s." % (self.asof_label, ", ".join(names))]

    @staticmethod
    def _excluded(rows: list) -> list:
        for r in rows:
            if r.get("excluded"):
                return r["excluded"]
        return []

    def fig_strip(self, view_id: str, mids: list) -> str:
        p = self.p
        fid = "%s-strip" % view_id
        panel = any(m in p.metrics for m in mids)
        depends = (["basis", "set"] + (["window", "ma"] if (self.has_breaks and panel) else [])
                   + (["unit"] if any(self.has_unit_toggle(m) for m in mids) else []))
        variants = {}
        for st in self.states(depends):
            basis, set_id, unit_mode = st.get("basis", "fte"), st["set"], st.get("unit", "share")
            w = st.get("window", self.windows[0])
            rows = [self._ratio_row(m, basis, set_id, unit_mode, w, st.get("ma", "out")) for m in mids]
            items = []
            for r in rows:
                lines = []
                if r["second"]:
                    lines.append(r["second"])
                if r["median_text"]:
                    lines.append("%s %s" % (TEXT["peer_median"], r["median_text"]))
                if r["rank"]:
                    lines.append(r["rank"])
                if r["context"]:
                    lines.append(r["context"])
                items.append({"label": r["label"], "value": r["value_text"], "lines": lines})
            basis_part = ", %s" % self.basis_title(basis) if any(r["basis"] for r in rows) else ""
            sub_basis = ", %s" % self.basis_sub(basis) if any(r["basis"] for r in rows) else ""
            variants[self.key(depends, st)] = {
                "title": "%s: headline ratios, %s%s" % (self.subject["label"], self.asof_label, basis_part),
                "subtitle": "%s%s, %s.%s" % ("% unless marked", sub_basis, self.asof_label,
                                           " Peer medians exclude %s." % self.subject["label"] if panel else ""),
                "source": self.source_line(),
                "notes": self.absent_note(rows) + self.break_note(self._excluded(rows), view_id, w, True),
                "items": items,
                "file": self.file_stem(view_id, "headline-ratios-%s" % p.as_of),
                "csv": {"columns": ["measure", "unit", "basis", "period", "value", "peer_median", "rank"],
                        "rows": [[r["label"], UNIT_WORD[r["unit"]], r["basis"], p.as_of, r["value"], r["median"], r["rank"]] for r in rows]},
                "audit": {"period": p.as_of, "rows": [{"metric": r["metric"], "unit_mode": "share" if r["share"] else "level",
                                                      "cohort": r.get("cohort"), "rank_cohort": r.get("rank_cohort"), "median": r["median"],
                                                      "rank": r.get("rank_i"), "rank_n": r.get("rank_n"),
                                                      "rank_from": r.get("rank_from")} for r in rows if "cohort" in r]},
                "meta": {"unit": "mixed", "basis": basis if any(r["basis"] for r in rows) else "", "period": p.as_of,
                         "series": len(items), "axes": 0, "zero_based": True, "labels": "values",
                         "lead_unit": rows[0]["unit"], "items": len(items)},
            }
        self.figures[fid] = {"fn": "ratioStrip", "depends": depends, "variants": variants}
        return fid

    def fig_table(self, view_id: str, mids: list) -> str:
        p = self.p
        fid = "%s-table" % view_id
        depends = (["basis", "set"] + (["window", "ma"] if self.has_breaks else [])
                   + (["unit"] if any(self.has_unit_toggle(m) for m in mids) else []))
        variants = {}
        n_spark = min(self.limits["spark_periods"], p.as_of_i + 1)
        for st in self.states(depends):
            basis, set_id, unit_mode = st.get("basis", "fte"), st["set"], st.get("unit", "share")
            w = st.get("window", self.windows[0])
            rows = [self._ratio_row(m, basis, set_id, unit_mode, w, st.get("ma", "out")) for m in mids]
            cohort_n = len(self.cohort(set_id))
            out = []
            for r in rows:
                out.append({"label": r["label"], "value": r["value_text"], "second": r["second"],
                            "median": r["median_text"], "gsib": r["gsib_text"], "rank": r["rank"], "spark": r["spark"],
                            "range": None if r.get("lo") is None or r["value"] is None else
                            {"lo": r["lo"], "hi": r["hi"], "median": r["median"], "subject": r["value"]}})
            sub_basis = ", %s" % self.basis_sub(basis) if any(r["basis"] for r in rows) else ""
            basis_part = ", %s" % self.basis_title(basis) if any(r["basis"] for r in rows) else ""
            variants[self.key(depends, st)] = {
                "title": "%s: key ratios against %d peers, %s%s" % (self.subject["label"], cohort_n, self.asof_label, basis_part),
                "subtitle": "%s%s, %s. Peer median excludes %s. Trend: last %s. Range: lowest to highest peer, tick at the median, dot at %s."
                            % ("% unless marked", sub_basis, self.asof_label, self.subject["label"],
                               common.period_word(p.kind, n_spark), self.subject["label"]),
                "source": self.source_line(),
                "notes": self.absent_note(rows) + self.break_note(self._excluded(rows), view_id, w, True),
                "columns": ["Measure", self.subject["label"], TEXT["peer_median"], TEXT["gsib_median"], "Rank",
                            "Trend, %s" % common.period_word(p.kind, n_spark), "Peer range"],
                "rows": out,
                "file": self.file_stem(view_id, "key-ratios-%s" % p.as_of),
                "csv": {"columns": ["measure", "unit", "basis", "period", "value", "peer_median", "gsib_median", "rank"],
                        "rows": [[r["label"], UNIT_WORD[r["unit"]], r["basis"], p.as_of, r["value"], r["median"], r.get("gsib"), r["rank"]] for r in rows]},
                "audit": {"period": p.as_of, "rows": [{"metric": r["metric"], "unit_mode": "share" if r["share"] else "level",
                                                      "cohort": r.get("cohort"), "rank_cohort": r.get("rank_cohort"), "median": r["median"],
                                                      "rank": r.get("rank_i"), "rank_n": r.get("rank_n"),
                                                      "rank_from": r.get("rank_from")} for r in rows if "cohort" in r]},
                "meta": {"unit": "mixed", "basis": basis if any(r["basis"] for r in rows) else "", "period": p.as_of,
                         "series": 1, "axes": 0, "zero_based": True, "labels": "values", "lead_unit": rows[0]["unit"]},
            }
        self.figures[fid] = {"fn": "keyRatioTable", "depends": depends, "variants": variants}
        return fid

    # ------------------------------------------------------------ coverage and checks

    def coverage(self) -> list:
        """One row per bank and metric that is not fully reported in the longest window."""
        p = self.p
        used, stacks = [], []
        for view in p.spec["views"]:
            for key in ("strip", "table", "metrics"):
                used += view.get(key, [])
            stacks.append(view.get("stack"))
            for slot in view.get("slots", []):
                used += slot.get("metrics", []) + ([slot["metric"]] if slot.get("metric") else [])
                stacks.append(slot.get("stack"))
        pooled_ids, subject_ids = [], []

        def add(target, x):
            if x in p.metrics and x not in target:
                target.append(x)

        for mid in used:
            if mid in p.metrics:
                for basis in self.bases:
                    m = self.resolve(mid, basis)
                    add(pooled_ids, m["id"])
                    add(pooled_ids, m["parent"])
                    if m["amount"]:
                        add(subject_ids, self.resolve(m["amount"], basis)["id"])
        for stack in stacks:
            if stack in p.metrics:
                add(subject_ids, stack)
                for m in p.metrics.values():
                    if m["parent"] == stack:
                        add(subject_ids, m["id"])
        unused = [mid for mid in p.metrics if mid not in pooled_ids and mid not in subject_ids]
        if unused:
            p.log("In the files but shown by no view, so not checked for coverage: %s" % ", ".join(sorted(unused)))
        idx = self.window_periods(max(self.windows, key=int))
        rows = []
        passes = 0
        everyone = [e["id"] for e in p.peers] + ([g["id"] for g in p.gsibs] if "gsib" in p.spec["controls"] else []) + [self.subject["id"]]
        pairs = [(mid, e) for mid in pooled_ids for e in everyone] + \
                [(mid, self.subject["id"]) for mid in subject_ids if mid not in pooled_ids]
        for mid, e in pairs:
            m = p.metrics[mid]
            for e in [e]:
                series = p.values.get(mid, {}).get(e) or [None] * p.n
                by_status = {"not reporting": [], "not applicable": [], "missing": []}
                for t in idx:
                    if series[t] is not None:
                        continue
                    f = p.flags.get(mid, {}).get(e, {}).get(p.periods[t], "")
                    by_status["not reporting" if f == "NR" else "not applicable" if f == "NA" else "missing"].append(self.plabel(p.periods[t]))
                if not any(by_status.values()):
                    passes += 1
                    continue
                for status, periods in by_status.items():
                    if periods:
                        detail = "%s: %s" % (common.period_word(p.kind, len(periods)), ", ".join(periods[:6]) + (" ..." if len(periods) > 6 else ""))
                        rows.append({"group": "Coverage", "label": "%s, %s" % (p.entity_by_id[e]["label"], m["label"] + (" (%s)" % self.basis_title(m["basis"]) if m["basis"] else "")),
                                     "status": status, "detail": detail + ". Left out of medians and ranks for those periods.", "blocking": False})
        self.coverage_passes = passes
        return rows

    def build_checks(self) -> dict:
        p = self.p
        self.add_check("Inputs", "Exactly one subject in entities.csv", "pass", self.subject["label"])
        self.add_check("Inputs", "No duplicate rows; every row maps to an entity, a metric or a line", "pass",
                       "%d rows read" % sum(len(v) for k, v in p.tables.items() if k in ("values", "lines", "reported")))
        self.add_check("Inputs", "Periods are continuous", "pass", "%s to %s" % (self.plabel(p.periods[0]), self.plabel(p.periods[-1])))
        if p.metrics and p.peers:
            self.add_check("Peer statistics", "Peer medians exclude the subject and the GSIBs", "pass",
                           "cohorts are listed in the embedded data and recomputed by check.py")
        rows = list(self.checks) + self.coverage()
        counts = {"pass": self.coverage_passes, "fail": 0, "not reporting": 0, "not applicable": 0, "missing": 0}
        for r in rows:
            counts[r["status"]] += 1
        order = {"fail": 0, "missing": 1, "not reporting": 2, "not applicable": 3, "pass": 4}
        shown = sorted((r for r in rows if r["status"] != "pass"), key=lambda r: (order[r["status"]], r["group"], r["label"]))
        passed = [r for r in rows if r["status"] == "pass"]
        inputs = []
        for name in sorted(p.tables):
            if p.tables[name]:
                inputs.append({"file": name + ".csv", "rows": len(p.tables[name])})
        excl, seen = [], {}
        for e in self.exclusions:
            key = (e["bank"], e["periods"])
            if key not in seen:
                seen[key] = {"bank": e["bank"], "periods": e["periods"], "windows": []}
                excl.append(seen[key])
            if e["window"] not in seen[key]["windows"]:
                seen[key]["windows"].append(e["window"])
        for e in excl:
            e["windows"] = ", ".join(e["windows"])
        return {"counts": counts, "rows": shown, "passed": passed, "inputs": inputs, "skipped": p.skipped,
                "exclusions": excl, "waivers": list(p.spec["allow"]), "runlog": p.runlog,
                "summary": "Data checks: %d passed, %d failed, %d not reporting, %d not applicable, %d missing"
                           % (counts["pass"], counts["fail"], counts["not reporting"], counts["not applicable"], counts["missing"])}

    # ------------------------------------------------------------ views

    def build(self) -> dict:
        p = self.p
        spec = p.spec
        peers_n = len(p.peers)
        for view in spec["views"]:
            layout, vid = view["layout"], view["id"]
            figs, strip, toggles = [], None, []
            slots = []
            if layout == "overview":
                strip = self.fig_strip(vid, view["strip"])
                slots = [{"fn": "keyRatioTable", "metrics": view["table"]}]
            elif layout == "peer":
                slots = [{"fn": "rankBars", "metric": m} for m in view["metrics"]]
            elif layout == "trend":
                if "strip" in view:
                    strip = self.fig_strip(vid, view["strip"])
                slots = [{"fn": "trendLine", "metric": m} for m in view["metrics"]]
            elif layout == "composition":
                slots = [{"fn": "stack", "stack": view["stack"], "order": view.get("order", "ordered")}]
            elif layout == "bridge":
                slots = [{"fn": "bridge", "scope": view.get("scope", "headline"), "mix_detail": view.get("mix_detail", "tier")}]
            elif layout == "custom":
                slots = view["slots"]
            for slot in slots:
                fn = slot["fn"]
                if fn == "rankBars":
                    figs.append(self.fig_rank(vid, slot["metric"]))
                elif fn == "trendLine":
                    figs.append(self.fig_trend(vid, slot["metric"]))
                elif fn == "stack":
                    figs.append(self.fig_stack(vid, slot["stack"], slot.get("order", "ordered")))
                elif fn == "bridge":
                    figs.append(self.fig_bridge(vid, slot.get("scope", "headline"), slot.get("mix_detail", "tier")))
                elif fn == "ratioStrip":
                    strip = self.fig_strip(vid, slot["metrics"])
                elif fn == "keyRatioTable":
                    figs.append(self.fig_table(vid, slot["metrics"]))
            all_figs = ([strip] if strip else []) + figs
            fns = [self.figures[f]["fn"] for f in all_figs]
            depends = []
            for f in all_figs:
                for d in self.figures[f]["depends"]:
                    if d not in depends:
                        depends.append(d)
            if any(self.figures[f]["fn"] == "trendLine" and any(v["banks"] for v in self.figures[f]["variants"].values()) for f in figs):
                toggles += ["banks", "fit"]
            if "unit" in depends and len(toggles) < self.limits["max_view_toggles"]:
                toggles.append("unit")
            if len(toggles) > self.limits["max_view_toggles"]:
                raise ContractError("view '%s' needs %d display toggles; at most %d. Move the $ components to their own view"
                                    % (vid, len(toggles), self.limits["max_view_toggles"]))
            if "unit" in depends and "unit" not in toggles:
                raise ContractError("view '%s' mixes trend charts with $ components; give the $ components their own view "
                                    "(at most %d display toggles per view)" % (vid, self.limits["max_view_toggles"]))
            titles, headlines = {}, {}
            order_dep = [d for d in ("basis", "window", "set", "unit", "ma") if d in depends]
            for st in self.states(order_dep):
                basis = st.get("basis", "fte")
                has_basis = any(self.figures[f]["variants"][self.key(self.figures[f]["depends"], st)]["meta"]["basis"] for f in all_figs) if all_figs else False
                bpart = ", %s" % self.basis_title(basis) if has_basis else ""
                w = st.get("window", self.windows[0])
                if layout == "overview":
                    title = "%s: position against %d peers, %s%s" % (self.subject["label"], len(self.cohort(st.get("set", "peers"))), self.asof_label, bpart)
                elif layout == "peer":
                    title = "%s: rank among peers, %s%s" % (self.subject["label"], self.asof_label, bpart)
                elif layout == "trend":
                    against = " against peers" if "trendLine" in fns and any(self.figures[f]["variants"][self.key(self.figures[f]["depends"], st)].get("median") for f in figs) else ""
                    title = "%s: trends%s, %s to %s%s" % (self.subject["label"], against, self.window_words(w), self.asof_label, bpart)
                elif layout == "composition":
                    title = "%s: composition, %s to %s" % (self.subject["label"], self.window_words(w), self.asof_label)
                elif layout == "bridge":
                    v = self.figures[figs[0]]["variants"][self.key(self.figures[figs[0]]["depends"], st)]
                    title = v["title"].replace("net interest margin,", "net interest margin walk,")
                elif layout == "checks":
                    title = "%s: data checks, %s" % (self.subject["label"], self.asof_label)
                else:
                    title = "%s: %s, %s%s" % (self.subject["label"], view["tab"][0].lower() + view["tab"][1:], self.asof_label, bpart)
                k = self.key(order_dep, st)
                titles[k] = title
                if spec["mode"] == "standalone":
                    headlines[k] = self.headline(layout, all_figs, st)
            self.views.append({"id": vid, "tab": view["tab"], "layout": layout, "depends": order_dep, "titles": titles,
                               "headlines": headlines if spec["mode"] == "standalone" else None,
                               "toggles": toggles, "strip": strip, "figures": figs,
                               "script": view.get("script")})
        checks = self.build_checks()
        self.figures["checks"] = {"fn": "checksTable", "depends": [], "variants": {"": dict(
            checks, title="%s: reconciliation and coverage checks, %s" % (self.subject["label"], self.asof_label),
            subtitle="Status of every reconciliation and coverage check for %s. Only failures are coloured." % self.asof_label,
            source=self.source_line(), notes=[], file=self.file_stem("checks", "data-checks-%s" % p.as_of),
            csv={"columns": ["group", "check", "status", "detail"],
                 "rows": [[r["group"], r["label"], r["status"], r["detail"]] for r in checks["rows"] + checks["passed"]]},
            meta={"unit": "count", "basis": "", "period": p.as_of, "series": 1, "axes": 0, "zero_based": True,
                  "labels": "values", "lead_unit": "count"})}}
        for v in self.views:
            if v["layout"] == "checks":
                v["figures"] = ["checks"]
                if spec["mode"] == "standalone":
                    v["headlines"] = {"": "%d checks passed and %d failed for %s." % (checks["counts"]["pass"], checks["counts"]["fail"], self.asof_label)}
        controls = []
        for c in spec["controls"]:
            if c == "basis":
                opts = [{"value": "fte", "label": TEXT["fte"]}, {"value": "reported", "label": TEXT["reported"]}]
            elif c == "window":
                opts = [{"value": w, "label": self.window_words(w)} for w in self.windows]
            elif c == "gsib":
                opts = [{"value": "0", "label": "Off"}, {"value": "1", "label": "On"}]
            else:
                opts = [{"value": s, "label": "All peers (%d)" % peers_n if s == "peers" else "%s (%d)" % (s.capitalize(), len(p.peer_sets[s]))} for s in self.sets]
            controls.append({"id": "set" if c == "peer_set" else c, "label": CONTROL_LABEL[c], "options": opts})
        defaults = {"basis": self.bases[0], "window": self.windows[0], "set": self.sets[0], "gsib": "0", "banks": "0",
                    "fit": "0", "unit": "share", "ma": "in" if spec["include_ma_banks"] else "out"}
        basis_note = " " + TEXT["fte"] + " basis unless switched." if "basis" in spec["controls"] else ""
        meta = {
            "title": "%s: %s" % (self.subject["label"], spec["topic"]),
            "subtitle": "%s.%s" % (self.asof_label, basis_note),
            "subject": self.subject["label"], "topic": spec["topic"], "mode": spec["mode"],
            "as_of": p.as_of, "as_of_label": self.asof_label, "frequency": "quarterly" if p.kind == "Q" else "monthly",
            "synthetic": bool(p.config["synthetic"]), "source": self.source_line(), "input_hash": p.input_hash[:8],
            "controls": controls, "defaults": defaults, "toggles": TOGGLES,
            "words": {"actual": TEXT["actual"], "forecast": TEXT["forecast"]},
            "checks_view": [v["id"] for v in self.views if v["layout"] == "checks"][0],
            "checks_summary": checks["summary"], "checks_failed": checks["counts"]["fail"],
            "waivers": list(spec["allow"]),
        }
        return {"meta": meta, "views": self.views, "figures": self.figures, "raw": self.raw()}

    def headline(self, layout: str, figs: list, st: dict) -> str:
        """Standalone mode only: a factual sentence built from computed numbers by template."""
        if not figs:
            return ""
        f = self.figures[figs[0]]
        v = f["variants"][self.key(f["depends"], st)]
        fn = f["fn"]
        if fn == "ratioStrip":
            item = v["items"][0]
            return "%s %s; %s." % (item["label"], item["value"], "; ".join(x[0].lower() + x[1:] for x in item["lines"]) or "as of %s" % self.asof_label)
        if fn == "rankBars":
            i = v["roles"].index("subject") if "subject" in v["roles"] else None
            value = v["texts"][i] if i is not None else TEXT["fte"]
            med = v["median"]["text"][0].lower() + v["median"]["text"][1:] if v["median"] else ""
            return "%s: %s; %s; %s." % (v["title"].split(": ", 1)[1].split(",")[0], value, med, v["rank"][0].lower() + v["rank"][1:])
        if fn == "trendLine":
            ys = [y for y in v["subject"]["y"] if y is not None]
            unit = v["meta"]["unit"]
            if unit == "rate":
                change = fmt((ys[-1] - ys[0]) * 100.0, "bps", self.t, variance=True)
            else:
                change = fmt(ys[-1] - ys[0], unit, self.t, variance=True)
            measure = v["title"].split(": ", 1)[1].split(",")[0]
            text = "%s: %s, %s since %s" % (measure, v["subject"]["end"], change, v["x"][0])
            if v["median"]:
                text += "; %s" % (v["median"]["end"][0].lower() + v["median"]["end"][1:])
            return text + "."
        if fn == "bridge":
            a = v["audit"]
            by = {}
            for row in v["csv"]["rows"][1:-1]:
                kind = "rates" if row[0] in (STEP_LABEL["asset_rate"], STEP_LABEL["funding_rate"]) else \
                    "interaction" if row[0] == STEP_LABEL["interaction"] else \
                    "mix" if (row[0].startswith("Mix") or row[0] in (STEP_LABEL["asset_mix"], STEP_LABEL["funding_mix"])) else "other"
                by[kind] = by.get(kind, 0.0) + row[2]
            parts = ", ".join("%s %s" % (k, fmt(by[k], "bps", self.t, variance=True)) for k in ("rates", "mix", "other", "interaction") if k in by)
            return "Net interest margin %s to %s, %s: %s." % (fmt(a["start"], "rate", self.t), fmt(a["end"], "rate", self.t),
                                                              fmt((a["end"] - a["start"]) * 100.0, "bps", self.t, variance=True), parts)
        if fn == "stack":
            top = max(v["bands"], key=lambda b: b["y"][-1] or 0.0)
            return "%s at %s, %s at %s." % (" ".join(top["end"]), v["x"][-1], fmt(top["y"][0], v["meta"]["unit"], self.t), v["x"][0])
        if fn == "keyRatioTable":
            r = v["rows"][0]
            return "%s %s; peer median %s; %s." % (r["label"], r["value"], r["median"], r["rank"][0].lower() + r["rank"][1:])
        return ""

    def raw(self) -> dict:
        """Inputs embedded at full precision so check.py can re-derive without this module."""
        p = self.p
        raw = {"periods": p.periods, "as_of": p.as_of, "kind": p.kind,
               "entities": [{"id": e["id"], "label": e["label"], "role": e["role"], "sets": e["sets"], "breaks": e["breaks"]} for e in p.entities],
               "metrics": [{k: m[k] for k in ("id", "label", "unit", "basis", "pair", "parent", "amount", "rank_from")} for m in p.metrics.values()],
               "values": p.values, "flags": p.flags, "annualisation": p.config["annualisation"]}
        if p.has_lines:
            raw["lines"] = [{k: ln[k] for k in ("id", "label", "side", "tier", "scope", "balance", "income")} for ln in p.lines]
            raw["ann"] = self.ann
        return raw


# ---------------------------------------------------------------- page assembly

def view_html(view: dict, figures: dict, meta: dict, default_key) -> str:
    """Static skeleton of one view. house.js fills text and plots; titles are also written here."""
    esc = common.html_escape
    parts = []
    key = default_key(view["depends"])
    title = view["titles"][key]
    parts.append('<section class="view" id="view-%s" data-view="%s" data-layout="%s" hidden>' % (esc(view["id"]), esc(view["id"]), esc(view["layout"])))
    parts.append('<header class="view-head"><div class="view-text">')
    if view["headlines"]:
        parts.append('<h2 class="view-title" data-bd-role="headline">%s</h2>' % esc(view["headlines"][key]))
        parts.append('<p class="view-sub" data-bd-role="view-title">%s</p>' % esc(title))
    else:
        parts.append('<h2 class="view-title" data-bd-role="view-title">%s</h2>' % esc(title))
    parts.append('</div>')
    if view["toggles"]:
        parts.append('<div class="toggles" data-bd-role="toggles">')
        for tg in view["toggles"]:
            spec = meta["toggles"][tg]
            buttons = "".join('<button type="button" class="seg" data-toggle="%s" data-value="%s" aria-pressed="false">%s</button>'
                              % (esc(tg), esc(o[0]), esc(o[1])) for o in spec["options"])
            parts.append('<div class="control" role="group" aria-label="%s"><span class="control-label">%s</span>%s</div>'
                         % (esc(spec["label"]), esc(spec["label"]), buttons))
        parts.append('</div>')
    parts.append('</header>')

    def panel(fid: str, extra_class: str) -> str:
        f = figures[fid]
        v = f["variants"][default_key(f["depends"])]
        png = f["fn"] in ("rankBars", "trendLine", "bridge", "stack", "ratioStrip")
        links = []
        if png:
            links.append('<button type="button" class="link" data-export="png-full">PNG full slide</button>')
            links.append('<button type="button" class="link" data-export="png-half">PNG half slide</button>')
        links.append('<button type="button" class="link" data-export="csv">CSV</button>')
        html = ['<article class="panel %s" data-figure="%s" data-fn="%s">' % (extra_class, esc(fid), esc(f["fn"]))]
        html.append('<header class="panel-head"><div class="panel-text"><h3 class="panel-title" data-bd-role="title">%s</h3>'
                    '<p class="panel-sub" data-bd-role="subtitle">%s</p></div><div class="links">%s</div></header>'
                    % (esc(v["title"]), esc(v["subtitle"]), "".join(links)))
        html.append('<div class="plot plot-%s" data-bd-role="plot"></div>' % esc(f["fn"]))
        html.append('<p class="notes" data-bd-role="notes"></p>')
        html.append('<p class="source" data-bd-role="source" hidden>%s</p>' % esc(v["source"]))
        html.append('</article>')
        return "".join(html)

    if view["strip"]:
        parts.append(panel(view["strip"], "panel-wide"))
    count = len(view["figures"])
    parts.append('<div class="grid" data-count="%d">' % count)
    for i, fid in enumerate(view["figures"]):
        wide = count == 1 or figures[fid]["fn"] in ("bridge", "keyRatioTable", "checksTable")
        parts.append(panel(fid, "panel-wide" if wide else "panel-half"))
    parts.append('</div></section>')
    return "".join(parts)


def render(payload: dict, project: loader.Project) -> str:
    tokens = project.tokens
    raw_tokens_text = common.read_text(common.TOKENS_PATH)
    shell = common.read_text(common.SHELL_PATH)
    house = common.read_text(common.HOUSE_PATH)
    vendor = common.read_text(common.VENDOR_PATH)
    for name, text in (("house.js", house), ("the chart library", vendor), ("tokens.json", raw_tokens_text)):
        if "</script" in text.lower():
            raise ContractError("%s contains a closing script tag and cannot be embedded" % name)
    meta = payload["meta"]
    esc = common.html_escape

    def default_key(depends):
        return "|".join(meta["defaults"][d] for d in depends)

    tabs = "".join('<a class="tab" role="tab" href="#view=%s" data-tab="%s">%s</a>' % (esc(v["id"]), esc(v["id"]), esc(v["tab"]))
                   for v in payload["views"])
    controls = []
    for c in meta["controls"]:
        buttons = "".join('<button type="button" class="seg" data-control="%s" data-value="%s" aria-pressed="false">%s</button>'
                          % (esc(c["id"]), esc(o["value"]), esc(o["label"])) for o in c["options"])
        controls.append('<div class="control" role="group" aria-label="%s"><span class="control-label">%s</span>%s</div>'
                        % (esc(c["label"]), esc(c["label"]), buttons))
    views = "".join(view_html(v, payload["figures"], meta, default_key) for v in payload["views"])
    custom_js = []
    for v in payload["views"]:
        if v.get("script"):
            code = common.read_text(os.path.join(project.root, v["script"]))
            if "</script" in code.lower():
                raise ContractError("custom script %s contains a closing script tag" % v["script"])
            custom_js.append("house.custom(%s,function(house,data,slots,window,document,globalThis,self,top,parent,Function){\"use strict\";\n%s\n});"
                             % (common.script_json(v["id"]), code))
    manifest = {
        "skill": "board-dashboard", "version": tokens["meta"]["version"], "mode": meta["mode"],
        "input_hash": meta["input_hash"], "waivers": meta["waivers"],
        "views": [{"id": v["id"], "layout": v["layout"], "toggles": v["toggles"], "figures": ([v["strip"]] if v["strip"] else []) + v["figures"]}
                  for v in payload["views"]],
        "controls": [c["id"] for c in meta["controls"]],
        "figures": {fid: {"fn": f["fn"], "depends": f["depends"],
                          "variants": {k: dict(v["meta"], title=v["title"], subtitle=v["subtitle"], source=v["source"])
                                       for k, v in f["variants"].items()}}
                    for fid, f in payload["figures"].items()},
    }
    repl = {
        "{{TITLE}}": esc("%s, %s" % (meta["title"], meta["as_of_label"])),
        "{{PAGE_TITLE}}": esc(meta["title"]),
        "{{PAGE_SUB}}": esc(meta["subtitle"]),
        "{{TABS}}": tabs,
        "{{CONTROLS}}": "".join(controls),
        "{{VIEWS}}": views,
        "{{FOOT_CHECKS}}": esc(meta["checks_summary"]),
        "{{FOOT_CHECKS_CLASS}}": "has-fail" if meta["checks_failed"] else "",
        "{{FOOT_SOURCE}}": esc(meta["source"]),
        "{{CHECKS_VIEW}}": esc(meta["checks_view"]),
        "{{FOOT_HASH}}": esc("Inputs %s. As of %s." % (meta["input_hash"], meta["as_of_label"])),
        "{{CSS_VARS}}": common.css_variables(tokens),
        "{{TOKENS_JSON}}": raw_tokens_text,
        "{{DATA_JSON}}": common.script_json(payload),
        "{{MANIFEST_JSON}}": common.script_json(manifest),
        "{{VENDOR_JS}}": vendor,
        "{{HOUSE_JS}}": house,
        "{{CUSTOM_JS}}": "\n".join(custom_js),
    }
    for name in ("layout.two_col_min", "layout.page_min", "layout.page_max"):
        group, key = name.split(".")
        repl["{{token:%s}}" % name] = common._css_number(tokens[group][key]) + tokens["css"]["unit"]
    # Single pass, so text inside the data can never be mistaken for a placeholder.
    pattern = re.compile("|".join(re.escape(k) for k in sorted(repl, key=len, reverse=True)))
    html = pattern.sub(lambda m: repl[m.group(0)], shell)
    return html


INIT_FILES = {
    "config.json": '{\n  "data_path": "data",\n  "mapping_path": "data",\n  "output": "dist/index.html",\n  "source": "",\n  "synthetic": false,\n  "amount_unit": "usd_m",\n  "annualisation": "actual/365"\n}\n',
    ".gitignore": "dist/\nconfig.local.json\n__pycache__/\n",
    "data/entities.csv": "entity,label,role,sets,break_periods\n",
    "data/metrics.csv": "metric,label,unit,basis,pair,parent,amount,rank_from,order\n",
    "data/values.csv": "period,entity,metric,value,flag\n",
    "data/lines.csv": "period,line,balance,income\n",
    "data/line_map.csv": "line,label,side,tier,tier_label,order,scope\n",
}
STUB_PY = '''#!/usr/bin/env python3
"""One-click build for this dashboard. Finds the board-dashboard skill and runs its launcher."""
import os, runpy, sys
HERE = os.path.dirname(os.path.abspath(__file__))
HOME = os.path.expanduser("~")
PLACES = [os.environ.get("BOARD_DASHBOARD_HOME", ""), os.path.join(HERE, ".github", "skills", "board-dashboard"),
          os.path.join(HERE, ".claude", "skills", "board-dashboard"), os.path.join(HERE, ".agents", "skills", "board-dashboard"),
          os.path.join(HOME, ".copilot", "skills", "board-dashboard"), os.path.join(HOME, ".claude", "skills", "board-dashboard"),
          os.path.join(HOME, ".agents", "skills", "board-dashboard")]
for place in PLACES:
    if place and os.path.isfile(os.path.join(place, "launch.py")):
        sys.argv = [os.path.join(place, "launch.py"), HERE] + sys.argv[1:]
        runpy.run_path(sys.argv[0], run_name="__main__")
        break
else:
    print("The board-dashboard skill was not found. Install it (see its README) or set BOARD_DASHBOARD_HOME to its folder.")
    sys.exit(2)
'''


def init_project(target: str) -> int:
    target = os.path.abspath(target)
    if os.path.exists(os.path.join(target, "spec.json")):
        print("build: %s already has a spec.json; nothing changed" % target)
        return 2
    for rel, text in sorted(INIT_FILES.items()):
        path = os.path.join(target, rel)
        if not os.path.exists(path):
            common.write_text(path, text)
    common.write_text(os.path.join(target, "launch.py"), STUB_PY)
    cmd = common.read_bytes(os.path.join(common.SKILL_DIR, "launch.cmd"))
    with open(os.path.join(target, "launch.cmd"), "wb") as f:
        f.write(cmd)
    print("build: project scaffolded at %s" % target)
    print("next: replace the header-only templates in data/ with your data (unused templates may stay), "
          "fill 'source' in config.json, write spec.json (see references/data-contract.md)")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Build one offline dashboard HTML from spec.json and CSVs.")
    parser.add_argument("project", nargs="?", help="project folder holding spec.json and config.json")
    parser.add_argument("--data", help="folder with values.csv / lines.csv, overriding config.json data_path")
    parser.add_argument("--out", help="output file, overriding config.json output")
    parser.add_argument("--init", metavar="FOLDER", help="scaffold a new project and exit")
    args = parser.parse_args(argv)
    if args.init:
        return init_project(args.init)
    if not args.project:
        parser.error("give the project folder, or --init FOLDER")
    try:
        project = loader.Project(args.project, data_override=args.data)
        payload = Builder(project).build()
        html = render(payload, project)
    except ContractError as exc:
        print("build: contract error: %s" % exc, file=sys.stderr)
        return 2
    except BuildFailure as exc:
        print("build: FAILED, nothing written. %s" % exc, file=sys.stderr)
        return 1
    size = len(html.encode("utf-8"))
    budget = project.tokens["limits"]["max_html_bytes"]
    if size > budget:
        print("build: FAILED, the page would be %d bytes; the budget is %d. Use fewer views or shorter windows" % (size, budget), file=sys.stderr)
        return 1
    out = os.path.abspath(args.out) if args.out else project.output_path
    common.write_text(out, html)
    for line in project.runlog:
        print("build: %s" % line)
    print("build: %s" % payload["meta"]["checks_summary"])
    print("build: wrote %s (%d bytes, inputs %s)" % (out, size, payload["meta"]["input_hash"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
