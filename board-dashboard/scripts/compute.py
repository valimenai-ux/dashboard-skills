"""Every number the dashboard shows is computed here. Standard library only.

Pure functions: plain lists and dicts in, plain lists and dicts out. No file
access, no formatting, no rounding. `build.py` calls these; `check.py` never
imports this module (it re-derives the identities on its own).
"""
from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence


class ComputeError(ValueError):
    """Raised when inputs cannot produce a number that reconciles."""


# ---------------------------------------------------------------- peer statistics

def median(values: Sequence[float]) -> float:
    xs = sorted(values)
    n = len(xs)
    if n == 0:
        raise ComputeError("median of no values")
    mid = n // 2
    if n % 2:
        return xs[mid]
    return (xs[mid - 1] + xs[mid]) / 2.0


def quantile(values: Sequence[float], q: float) -> float:
    """Linear interpolation between closest ranks (the spreadsheet PERCENTILE.INC method)."""
    xs = sorted(values)
    n = len(xs)
    if n == 0:
        raise ComputeError("quantile of no values")
    if n == 1:
        return xs[0]
    pos = q * (n - 1)
    lo = int(math.floor(pos))
    hi = min(lo + 1, n - 1)
    frac = pos - lo
    return xs[lo] + (xs[hi] - xs[lo]) * frac


def cohort_stats(values: Dict[str, Optional[float]], cohort: Sequence[str]) -> dict:
    """Median and middle-half band over `cohort`, skipping members with no value.

    `cohort` must already exclude the subject; this function refuses nothing,
    the caller's cohort list is what `check.py` audits.
    """
    used = [e for e in cohort if values.get(e) is not None]
    unused = [e for e in cohort if values.get(e) is None]
    if not used:
        return {"n": 0, "of": len(cohort), "median": None, "q1": None, "q3": None,
                "lo": None, "hi": None, "used": used, "unused": unused}
    xs = [float(values[e]) for e in used]
    return {"n": len(xs), "of": len(cohort), "median": median(xs), "q1": quantile(xs, 0.25),
            "q3": quantile(xs, 0.75), "lo": min(xs), "hi": max(xs), "used": used, "unused": unused}


def rank_of(subject: str, values: Dict[str, Optional[float]], cohort: Sequence[str],
            rank_from: str = "highest") -> dict:
    """Rank of the subject among subject plus cohort members that have a value.

    Competition ranking: equal values share the better rank.
    """
    sv = values.get(subject)
    present = [e for e in cohort if values.get(e) is not None]
    absent = [e for e in cohort if values.get(e) is None]
    if sv is None:
        return {"rank": None, "n": len(present), "tied": False, "absent": absent, "rank_from": rank_from}
    others = [float(values[e]) for e in present]
    if rank_from == "lowest":
        better = sum(1 for v in others if v < sv)
    else:
        better = sum(1 for v in others if v > sv)
    tied = any(v == sv for v in others)
    return {"rank": better + 1, "n": len(present) + 1, "tied": tied, "absent": absent, "rank_from": rank_from}


def ordinal(n: int) -> str:
    if 10 <= n % 100 <= 20:
        suffix = "th"
    else:
        suffix = {1: "st", 2: "nd", 3: "rd"}.get(n % 10, "th")
    return "%d%s" % (n, suffix)


def rank_text(r: dict, with_absent: bool = False) -> str:
    """'3rd highest of 13'. No percentiles, no jargon.

    Banks without a value are not counted; the caller names them in a note.
    """
    if r["rank"] is None:
        return "Rank not available"
    word = "lowest" if r["rank_from"] == "lowest" else "highest"
    opposite = "highest" if word == "lowest" else "lowest"
    rank, n = r["rank"], r["n"]
    if rank == 1:
        text = word.capitalize()
    elif rank == n and not r["tied"]:
        text = opposite.capitalize()
    else:
        text = "%s %s" % (ordinal(rank), word)
    if r["tied"]:
        text = "Tied " + text[0].lower() + text[1:]
    text += " of %d" % n
    if with_absent and r["absent"]:
        text += " (%d not reporting)" % len(r["absent"])
    return text


def share_of(value: Optional[float], parent: Optional[float]) -> Optional[float]:
    if value is None or parent is None or parent == 0:
        return None
    return value / parent * 100.0


def excluded_for_breaks(entities: Sequence[dict], window_periods: Sequence[str]) -> List[dict]:
    """Banks whose M&A break falls inside the window (after its first period)."""
    inside = set(window_periods[1:])
    out = []
    for e in entities:
        hits = [p for p in e.get("breaks", []) if p in inside]
        if hits:
            out.append({"id": e["id"], "label": e["label"], "periods": hits})
    return out


# ---------------------------------------------------------------- attribution

def _fsum(xs) -> float:
    return math.fsum(xs)


def scope_lines(lines: Sequence[dict], scope: str, basis: str) -> List[dict]:
    """Lines that belong to a scope ('consolidated' or 'standalone') and tax basis."""
    out = []
    for ln in lines:
        if ln["scope"] == "consolidated" and scope != "consolidated":
            continue
        if ln["side"] == "fte" and basis != "fte":
            continue
        out.append(ln)
    return out


def sign_of(side: str) -> int:
    return -1 if side == "funding" else 1


def base_series(lines: Sequence[dict], n_periods: int) -> List[float]:
    """Earning-asset base: sum of asset balances."""
    return [_fsum(ln["balance"][t] for ln in lines if ln["side"] == "asset") for t in range(n_periods)]


def income_series(lines: Sequence[dict], n_periods: int) -> List[float]:
    """Net interest income: asset and income-only lines add, funding lines subtract."""
    return [_fsum(sign_of(ln["side"]) * ln["income"][t] for ln in lines) for t in range(n_periods)]


def margin_series(lines: Sequence[dict], ann: Sequence[float], n_periods: int) -> List[Optional[float]]:
    """Margin in percent: annualised net income over the base."""
    base = base_series(lines, n_periods)
    inc = income_series(lines, n_periods)
    return [(inc[t] * ann[t] / base[t] * 100.0) if base[t] else None for t in range(n_periods)]


def chain_terms(lines: Sequence[dict], ann: Sequence[float], n_periods: int) -> List[dict]:
    """Chain-linked rate / mix / interaction terms for each line and period.

    For a line with balance B and income I, weight w = B / base and annualised
    rate r = ann * I / B * 100. Between consecutive periods:
        mix         = sign * (w1 - w0) * r0
        rate        = sign * w0 * (r1 - r0)
        interaction = sign * (w1 - w0) * (r1 - r0)
    A line with a zero balance in one of the two periods takes the other
    period's rate, so its whole effect is mix and the identity stays exact.
    Lines without a balance (income only) contribute the change in
    sign * ann * I / base * 100 as a single `other` term.

    Returns one dict per line: {"id", "mix": [...], "rate": [...], "inter": [...], "other": [...]},
    each list indexed by period, element 0 always 0.0. Units: percentage points.
    """
    base = base_series(lines, n_periods)
    for t in range(n_periods):
        if not base[t] or base[t] <= 0:
            raise ComputeError("the earning-asset base is zero or negative in period index %d" % t)
    out = []
    for ln in lines:
        sign = sign_of(ln["side"])
        bal, inc = ln["balance"], ln["income"]
        has_balance = ln["side"] in ("asset", "funding")
        mix = [0.0] * n_periods
        rate = [0.0] * n_periods
        inter = [0.0] * n_periods
        other = [0.0] * n_periods
        if has_balance:
            w = [bal[t] / base[t] for t in range(n_periods)]
            r = []
            for t in range(n_periods):
                if bal[t] == 0:
                    if inc[t] != 0:
                        raise ComputeError(
                            "line '%s' has income but no balance in period index %d; "
                            "give it a balance or map it as side 'income'" % (ln["id"], t))
                    r.append(None)
                else:
                    r.append(ann[t] * inc[t] / bal[t] * 100.0)
            for t in range(1, n_periods):
                r0, r1 = r[t - 1], r[t]
                if r0 is None and r1 is None:
                    continue
                if r0 is None:
                    r0 = r1
                if r1 is None:
                    r1 = r0
                dw = w[t] - w[t - 1]
                dr = r1 - r0
                mix[t] = sign * dw * r0
                rate[t] = sign * w[t - 1] * dr
                inter[t] = sign * dw * dr
        else:
            c = [sign * ann[t] * inc[t] / base[t] * 100.0 for t in range(n_periods)]
            for t in range(1, n_periods):
                other[t] = c[t] - c[t - 1]
        out.append({"id": ln["id"], "mix": mix, "rate": rate, "inter": inter, "other": other})
    return out


STEP_ORDER = ["asset_rate", "asset_mix", "funding_rate", "funding_mix", "other_income", "consolidation", "interaction"]


def bridge_window(lines: Sequence[dict], terms: Sequence[dict], start: int, end: int,
                  mix_detail: str = "tier") -> List[dict]:
    """Sum the chain-linked terms over (start, end] and roll them into bars.

    Returns steps in display order: {"key", "kind", "tier", "value"} with value in
    percentage points at full precision. Nothing here is a residual.
    """
    if not (0 <= start < end):
        raise ComputeError("bridge window needs start before end")
    by_id = {t["id"]: t for t in terms}
    span = range(start + 1, end + 1)
    acc: Dict[str, List[float]] = {}
    tiers_seen: List[str] = []

    def add(key: str, xs: List[float]) -> None:
        acc.setdefault(key, []).extend(xs)

    for ln in lines:
        t = by_id[ln["id"]]
        if ln["side"] == "asset":
            add("asset_rate", [t["rate"][i] for i in span])
            add("asset_mix", [t["mix"][i] for i in span])
            add("interaction", [t["inter"][i] for i in span])
        elif ln["side"] == "funding":
            add("funding_rate", [t["rate"][i] for i in span])
            key = "funding_mix:" + ln["tier"] if mix_detail == "tier" else "funding_mix"
            if key not in acc and mix_detail == "tier":
                tiers_seen.append(ln["tier"])
            add(key, [t["mix"][i] for i in span])
            add("interaction", [t["inter"][i] for i in span])
        elif ln["scope"] == "consolidated":
            add("consolidation", [t["other"][i] for i in span])
        else:
            add("other_income", [t["other"][i] for i in span])

    steps = []
    for key in STEP_ORDER:
        if key == "funding_mix" and mix_detail == "tier":
            for tier in tiers_seen:
                steps.append({"key": "funding_mix:" + tier, "kind": "mix", "tier": tier,
                              "value": _fsum(acc["funding_mix:" + tier])})
            continue
        if key in acc:
            kind = {"asset_rate": "rate", "funding_rate": "rate", "asset_mix": "mix", "funding_mix": "mix",
                    "other_income": "other", "consolidation": "other", "interaction": "interaction"}[key]
            steps.append({"key": key, "kind": kind, "tier": None, "value": _fsum(acc[key])})
    return steps


def structural_zero_steps(lines: Sequence[dict], terms: Sequence[dict], n_periods: int,
                          mix_detail: str = "tier") -> List[str]:
    """Step keys that are exactly zero in every period (a zero-cost tier has no mix bar)."""
    always_zero = None
    for t in range(1, n_periods):
        zero_now = {s["key"] for s in bridge_window(lines, terms, t - 1, t, mix_detail) if s["value"] == 0.0}
        always_zero = zero_now if always_zero is None else (always_zero & zero_now)
    return sorted(always_zero or [])


def tier_table(lines: Sequence[dict], terms: Sequence[dict], ann: Sequence[float],
               start: int, end: int, n_periods: int) -> List[dict]:
    """Reconciliation rows, one per tier: weights, rates and the three effects."""
    base = base_series(lines, n_periods)
    by_id = {t["id"]: t for t in terms}
    span = range(start + 1, end + 1)
    order: List[tuple] = []
    groups: Dict[tuple, List[dict]] = {}
    for ln in lines:
        if ln["side"] in ("asset", "funding"):
            key = (ln["side"], ln["tier"])
        elif ln["scope"] == "consolidated":
            key = ("consolidation", "")
        else:
            key = ("other_income", "")
        if key not in groups:
            groups[key] = []
            order.append(key)
        groups[key].append(ln)
    rows = []
    for key in order:
        members = groups[key]
        side = key[0]
        row = {"side": side, "tier": key[1]}
        if side in ("asset", "funding"):
            def wr(t: int):
                bal = _fsum(m["balance"][t] for m in members)
                inc = _fsum(m["income"][t] for m in members)
                weight = bal / base[t] * 100.0
                rate = (ann[t] * inc / bal * 100.0) if bal else None
                return weight, rate
            row["weight_start"], row["rate_start"] = wr(start)
            row["weight_end"], row["rate_end"] = wr(end)
            row["rate"] = _fsum(by_id[m["id"]]["rate"][i] for m in members for i in span)
            row["mix"] = _fsum(by_id[m["id"]]["mix"][i] for m in members for i in span)
            row["inter"] = _fsum(by_id[m["id"]]["inter"][i] for m in members for i in span)
            row["other"] = 0.0
        else:
            def contrib(t: int):
                return _fsum(sign_of(m["side"]) * ann[t] * m["income"][t] for m in members) / base[t] * 100.0
            row["weight_start"] = row["weight_end"] = None
            row["rate_start"], row["rate_end"] = contrib(start), contrib(end)
            row["rate"] = row["mix"] = row["inter"] = 0.0
            row["other"] = _fsum(by_id[m["id"]]["other"][i] for m in members for i in span)
        row["total"] = row["rate"] + row["mix"] + row["inter"] + row["other"]
        rows.append(row)
    return rows


def stack_series(lines: Sequence[dict], n_periods: int) -> dict:
    """Funding tiers against the earning-asset base, with the residual made visible.

    Returns {"total": [...], "tiers": [{"tier", "values": [...]}], "residual": [...]}.
    The bands plus the residual equal the total in every period, by construction.
    """
    total = base_series(lines, n_periods)
    order: List[str] = []
    sums: Dict[str, List[List[float]]] = {}
    for ln in lines:
        if ln["side"] != "funding":
            continue
        if ln["tier"] not in sums:
            sums[ln["tier"]] = [[] for _ in range(n_periods)]
            order.append(ln["tier"])
        for t in range(n_periods):
            sums[ln["tier"]][t].append(ln["balance"][t])
    tiers = [{"tier": k, "values": [_fsum(sums[k][t]) for t in range(n_periods)]} for k in order]
    residual = [total[t] - _fsum(x["values"][t] for x in tiers) for t in range(n_periods)]
    return {"total": total, "tiers": tiers, "residual": residual}


def component_stack(components: Dict[str, List[Optional[float]]], parent: List[Optional[float]]) -> dict:
    """Generic parts-of-a-whole stack for peer data: parts plus residual equal the parent."""
    n = len(parent)
    residual: List[Optional[float]] = []
    for t in range(n):
        if parent[t] is None or any(components[k][t] is None for k in components):
            residual.append(None)
        else:
            residual.append(parent[t] - _fsum(components[k][t] for k in components))
    return {"total": parent, "residual": residual}


# ---------------------------------------------------------------- axis helpers

def nice_step(span: float, target: int) -> float:
    """A round tick step (1, 2, 2.5 or 5 times a power of ten) giving about `target` ticks."""
    if span <= 0:
        return 1.0
    raw = span / max(target, 1)
    # Largest power of ten not above `raw`, by exact multiplication (no logarithm,
    # so the result is identical on every platform).
    power = 1.0
    while power > raw:
        power /= 10.0
    while power * 10.0 <= raw:
        power *= 10.0
    for m in (1.0, 2.0, 2.5, 5.0, 10.0):
        if raw <= m * power:
            return m * power
    return 10.0 * power


def nice_range(lo: float, hi: float, target: int, include_zero: bool = False) -> dict:
    """Axis range on round numbers that contains [lo, hi]."""
    if include_zero:
        lo, hi = min(lo, 0.0), max(hi, 0.0)
    if hi == lo:
        pad = abs(hi) * 0.05 or 1.0
        lo, hi = lo - pad, hi + pad
    step = nice_step(hi - lo, target)
    a = math.floor(lo / step + 1e-9) * step
    b = math.ceil(hi / step - 1e-9) * step
    ticks = []
    k = 0
    while a + k * step <= b + step * 1e-9:
        ticks.append(round(a + k * step, 10))
        k += 1
    return {"range": [round(a, 10), round(b, 10)], "step": step, "ticks": ticks}
