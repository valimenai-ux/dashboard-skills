#!/usr/bin/env python3
"""Check a built dashboard. Exit code 0 only if every part passes.

    python scripts/check.py <project>/dist/index.html
    python scripts/check.py page.html --spec spec.json --no-browser

Parts: (0) integrity of the embedded house assets, (1) reconciliation re-derived
from the embedded data, (2) lint against references/anti-patterns.md, (3) an
offline run in a headless browser with one screenshot per view, (4) the visual
rubric for whoever looks at the screenshots.

Standard library only. This file never imports compute.py: the reconciliation
here is an independent second calculation.
"""
from __future__ import annotations

import argparse
import html as html_module
import json
import os
import re
import shutil
import statistics
import subprocess
import sys
from html.parser import HTMLParser

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import common  # noqa: E402

RULES = {
    "AP01": "grid of KPI cards", "AP02": "colour outside tokens", "AP03": "gradient, shadow, glass or rounded corner",
    "AP04": "banned chart type", "AP05": "emoji or decorative icon", "AP06": "generic title",
    "AP07": "no single headline", "AP08": "two y-axes", "AP09": "boxed legend",
    "AP10": "vertical gridlines, chart border or plot background", "AP11": "rotated or truncated labels",
    "AP12": "$ level as a peer headline", "AP13": "chart without unit, basis or period",
    "AP14": "red/green or traffic-light status", "AP15": "precision noise", "AP16": "narrative in live mode",
    "AP17": "bar not from zero without a break mark", "AP18": "rainbow or more than the series limit",
    "AP19": "animation", "AP20": "sidebar, modal or too many controls", "AP21": "external reference",
    "AP22": "same measure on different scales", "AP23": "zebra stripes or heavy table borders",
    "AP24": "many lines at equal weight", "AP25": "centred layout or titles", "AP26": "walk without bar labels",
    "AP27": "mixed negative formats", "AP28": "evaluating words in a title", "AP29": "dashed gridlines",
    "AP32": "time axis reversed", "AP33": "value label on every point of a line",
    "AP34": "chart library called outside house.js", "AP35": "text below the minimum size",
}
NOT_WAIVABLE = {"AP21", "AP34"}
VERIFIED_BLOCKS = ("bd-vars", "bd-css", "bd-hook", "bd-tokens", "bd-vendor", "bd-house", "bd-start")
DATA_BLOCKS = ("bd-data", "bd-manifest")
NAMESPACES = ("http://www.w3.org/2000/svg", "http://www.w3.org/1999/xhtml", "http://www.w3.org/1999/xlink",
              "http://www.w3.org/1998/Math/MathML", "http://www.w3.org/XML/1998/namespace")
STOP_WORDS = {"the", "a", "an", "of", "for", "and", "my", "our", "your", "bank", "banking", "financial", "finance",
              "executive", "company", "corporate", "business", "page", "view", "new", "main"}
RUBRIC = [
    "One view heading, top left, larger than every panel title; nothing centred.",
    "No text overlaps other text or a mark.",
    "No label is clipped, cut short or rotated.",
    "End-of-line labels sit beside their own line and do not collide.",
    "Charts in a row share a top edge and a baseline; the same measure has the same scale.",
    "Subject in the accent, peers grey, peer median a dashed ink line; bridge steps in the two variance colours.",
    "Every chart states unit, period and basis under its title; the footer names the source.",
    "Percentages, rates, bps and $M follow the format table; no stray decimals.",
    "Bars start at zero or carry a break mark; a bridge has totals at both ends.",
    "The data-checks line is in the footer; failures are the only coloured status.",
]


def load_deny() -> dict:
    with open(os.path.join(common.ASSETS_DIR, "lint-denylist.json"), "r", encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- parsing

class Page(HTMLParser):
    """Splits a page into blocks, elements, text and addresses. No pattern matching on raw HTML."""

    VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}

    def __init__(self, text: str):
        HTMLParser.__init__(self, convert_charrefs=True)
        self.elements = []        # (tag, attrs dict)
        self.texts = []           # (parent tag, parent classes, text, ancestor tags)
        self.scripts = []         # {"id", "type", "src", "text"}
        self.styles = []          # {"id", "text"}
        self.stack = []
        self._buffer = None
        self.feed(text)
        self.close()

    def handle_starttag(self, tag, attrs):
        a = {k: (v if v is not None else "") for k, v in attrs}
        self.elements.append((tag, a))
        if tag == "script":
            self._buffer = {"kind": "script", "id": a.get("id", ""), "type": a.get("type", ""), "src": a.get("src", ""), "text": []}
        elif tag == "style":
            self._buffer = {"kind": "style", "id": a.get("id", ""), "text": []}
        if tag not in self.VOID:
            self.stack.append((tag, a))

    def handle_startendtag(self, tag, attrs):
        self.elements.append((tag, {k: (v if v is not None else "") for k, v in attrs}))

    def handle_endtag(self, tag):
        if tag in ("script", "style") and self._buffer is not None:
            block = self._buffer
            block["text"] = "".join(block["text"])
            (self.scripts if block["kind"] == "script" else self.styles).append(block)
            self._buffer = None
        for i in range(len(self.stack) - 1, -1, -1):
            if self.stack[i][0] == tag:
                del self.stack[i:]
                break

    def handle_data(self, data):
        if self._buffer is not None:
            self._buffer["text"].append(data)
            return
        if data.strip() and self.stack:
            tag, a = self.stack[-1]
            self.texts.append((tag, a.get("class", "").split(), data.strip(), [t for t, _ in self.stack]))

    def block(self, block_id: str):
        for b in self.scripts + self.styles:
            if b["id"] == block_id:
                return b["text"]
        return None

    def classes(self):
        out = []
        for _tag, a in self.elements:
            out += a.get("class", "").split()
        return out


def strings_in(obj):
    """Every string value inside parsed JSON."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for v in obj.values():
            for s in strings_in(v):
                yield s
    elif isinstance(obj, list):
        for v in obj:
            for s in strings_in(v):
                yield s


# ---------------------------------------------------------------- part 0: integrity

def check_integrity(page: Page, tokens: dict) -> list:
    problems = []
    generator = [a.get("content") for t, a in page.elements if t == "meta" and a.get("name") == "generator"]
    if "board-dashboard" not in generator or page.block("bd-data") is None:
        return ["not built by scripts/build.py: the house blocks are missing"]
    manifest = json.loads(common.read_text(common.INTEGRITY_PATH)) if os.path.isfile(common.INTEGRITY_PATH) else None
    if manifest is None:
        problems.append("assets/integrity.json is missing")
    else:
        for rel in common.INTEGRITY_FILES:
            actual = common.sha256_hex(common.read_bytes(os.path.join(common.ASSETS_DIR, rel)))
            if manifest.get("files", {}).get(rel) != actual:
                problems.append("assets/%s was changed after it was sealed; restore it (git checkout) rather than editing it" % rel)
    shell = Page(common.read_text(common.SHELL_PATH))

    def filled(text: str) -> str:
        for name in ("layout.two_col_min", "layout.page_min", "layout.page_max"):
            group, key = name.split(".")
            text = text.replace("{{token:%s}}" % name, common._css_number(tokens[group][key]) + tokens["css"]["unit"])
        return text

    expected = {
        "bd-vars": common.css_variables(tokens),
        "bd-css": filled(shell.block("bd-css")),
        "bd-hook": shell.block("bd-hook"),
        "bd-tokens": common.read_text(common.TOKENS_PATH),
        "bd-vendor": common.read_text(common.VENDOR_PATH),
        "bd-house": common.read_text(common.HOUSE_PATH),
        "bd-start": shell.block("bd-start"),
    }
    for block_id, want in expected.items():
        got = page.block(block_id)
        if got is None:
            problems.append("block %s is missing from the page" % block_id)
        elif got != want:
            problems.append("block %s differs from the skill's asset; rebuild with scripts/build.py" % block_id)
    known = set(VERIFIED_BLOCKS) | set(DATA_BLOCKS) | {"bd-custom"}
    for s in page.scripts:
        if s["id"] not in known:
            problems.append("unexpected script block%s; only house blocks and a custom view script are allowed" % (" '%s'" % s["id"] if s["id"] else ""))
    for s in page.styles:
        if s["id"] not in known:
            problems.append("unexpected style block; all styling comes from the shell")
    return problems


# ---------------------------------------------------------------- part 1: reconciliation

def reconcile(data: dict, tokens: dict) -> list:
    """Independent re-derivation of every sum-of-parts identity. Returns (label, ok, detail) rows."""
    out = []
    raw = data["raw"]
    tie = tokens["limits"]["bridge_tie_bp"]
    periods = raw["periods"]
    pos = {p: i for i, p in enumerate(periods)}
    roles = {e["id"]: e["role"] for e in raw["entities"]}
    subject = [e["id"] for e in raw["entities"] if e["role"] == "subject"]
    metrics = {m["id"]: m for m in raw["metrics"]}

    def value(metric: str, entity: str, t: int, unit_mode: str):
        series = raw["values"].get(metric, {}).get(entity)
        v = series[t] if series else None
        if unit_mode == "share":
            parent = raw["values"].get(metrics[metric]["parent"], {}).get(entity)
            pv = parent[t] if parent else None
            return None if (v is None or pv in (None, 0)) else v / pv * 100.0
        return v

    def margin(scope: str, basis: str, t: int):
        base = 0.0
        income = 0.0
        for ln in raw.get("lines", []):
            if ln["scope"] == "consolidated" and scope != "consolidated":
                continue
            if ln["side"] == "fte" and basis != "fte":
                continue
            if ln["side"] == "asset":
                base += ln["balance"][t]
            income += -ln["income"][t] if ln["side"] == "funding" else ln["income"][t]
        return income * raw["ann"][t] / base * 100.0

    def check_cohort(audit: dict, where: str, t: int):
        cohort = audit["cohort"]
        if any(e in cohort for e in subject):
            out.append(("%s: peer cohort excludes the subject" % where, False, "the subject is inside the cohort"))
            return
        if any(roles.get(e) != "peer" for e in cohort):
            out.append(("%s: peer cohort holds peers only" % where, False, "a GSIB or unknown entity is inside the cohort"))
            return
        vals = [value(audit["metric"], e, t, audit["unit_mode"]) for e in cohort]
        vals = [v for v in vals if v is not None]
        mine = statistics.median(vals) if vals else None
        theirs = audit["median"] if not isinstance(audit["median"], list) else None
        if theirs is None and not isinstance(audit["median"], list):
            ok = mine is None
        elif isinstance(audit["median"], list):
            return
        else:
            ok = mine is not None and abs(mine - theirs) <= 1e-9 * max(1.0, abs(mine))
        out.append(("%s: peer median recomputed without the subject" % where, ok, "embedded %r, recomputed %r" % (theirs, mine)))
        if audit.get("rank") is not None and subject:
            ranked = audit.get("rank_cohort") or cohort
            if any(e in ranked for e in subject) or any(roles.get(e) != "peer" for e in ranked):
                out.append(("%s: rank cohort holds peers only" % where, False, ""))
                return
            vals = [value(audit["metric"], e, t, audit["unit_mode"]) for e in ranked]
            vals = [v for v in vals if v is not None]
            sv = value(audit["metric"], subject[0], t, audit["unit_mode"])
            if audit.get("rank_from") == "lowest":
                rank = 1 + sum(1 for v in vals if v < sv)
            else:
                rank = 1 + sum(1 for v in vals if v > sv)
            ok = rank == audit["rank"] and len(vals) + 1 == audit["rank_n"]
            out.append(("%s: rank recomputed" % where, ok, "embedded %s of %s, recomputed %s of %s" % (audit["rank"], audit["rank_n"], rank, len(vals) + 1)))

    for fid in sorted(data["figures"]):
        fig = data["figures"][fid]
        for key in sorted(fig["variants"]):
            v = fig["variants"][key]
            where = "%s [%s]" % (fid, key or "default")
            audit = v.get("audit")
            if fig["fn"] == "bridge":
                total = audit["start"] + sum(audit["steps"])
                gap = abs(total - audit["end"]) * 100.0
                out.append(("%s: bridge start plus steps equals end" % where, gap <= tie, "gap %.6f bps (tolerance %s)" % (gap, tie)))
                s0 = margin(audit["scope"], audit["basis"], pos[audit["from"]])
                s1 = margin(audit["scope"], audit["basis"], pos[audit["to"]])
                gap2 = max(abs(s0 - audit["start"]), abs(s1 - audit["end"])) * 100.0
                out.append(("%s: bridge ends recomputed from the embedded lines" % where, gap2 <= tie, "gap %.6f bps" % gap2))
                rows = [r for r in v["table"]["rows"] if r["kind"] == "row"]
                total_row = [r for r in v["table"]["rows"] if r["kind"] == "total"][0]
                col_gap = max(abs(sum(r["raw"][i] for r in rows) - total_row["raw"][i]) for i in range(5))
                row_gap = max(abs(r["raw"][0] + r["raw"][1] + r["raw"][2] + r["raw"][3] - r["raw"][4]) for r in rows)
                tot_gap = abs(total_row["raw"][4] - (audit["end"] - audit["start"]) * 100.0)
                worst = max(col_gap, row_gap, tot_gap)
                out.append(("%s: reconciliation table rows and columns sum" % where, worst <= tie, "largest gap %.6f bps" % worst))
            elif fig["fn"] == "stack":
                worst = 0.0
                for j, total in enumerate(audit["totals"]):
                    if total is None:
                        continue
                    parts = [b["y"][j] for b in v["bands"]]
                    if any(p is None for p in parts):
                        continue
                    worst = max(worst, abs(sum(parts) - total) / max(1.0, abs(total)))
                out.append(("%s: stack bands sum to the total" % where, worst <= 1e-9, "largest relative gap %.2e" % worst))
            elif fig["fn"] == "rankBars":
                check_cohort(audit, where, pos[audit["period"]])
                if audit.get("gsib_median") is not None:
                    g = [value(audit["metric"], e["id"], pos[audit["period"]], audit["unit_mode"]) for e in raw["entities"] if e["role"] == "gsib"]
                    g = [x for x in g if x is not None]
                    ok = bool(g) and abs(statistics.median(g) - audit["gsib_median"]) <= 1e-9 * max(1.0, abs(audit["gsib_median"]))
                    out.append(("%s: GSIB median over GSIBs only" % where, ok, ""))
            elif fig["fn"] == "trendLine" and audit:
                cohort = audit["cohort"]
                bad = any(e in cohort for e in subject) or any(roles.get(e) != "peer" for e in cohort)
                worst = 0.0
                for j, period in enumerate(audit["periods"]):
                    vals = [value(audit["metric"], e, pos[period], audit["unit_mode"]) for e in cohort]
                    vals = [x for x in vals if x is not None]
                    mine = statistics.median(vals) if vals else None
                    theirs = audit["median"][j]
                    if (mine is None) != (theirs is None):
                        worst = float("inf")
                    elif mine is not None:
                        worst = max(worst, abs(mine - theirs))
                out.append(("%s: trend medians recomputed without the subject" % where, (not bad) and worst <= 1e-9, "largest gap %.2e" % worst))
            elif fig["fn"] in ("ratioStrip", "keyRatioTable"):
                for i, row in enumerate(audit["rows"]):
                    check_cohort(row, "%s row %d" % (where, i + 1), pos[audit["period"]])
            elif fig["fn"] == "checksTable":
                fails = sum(1 for r in v["rows"] if r["status"] == "fail")
                out.append(("%s: failure count matches the rows shown" % where, fails == v["counts"]["fail"], ""))
    return out


# ---------------------------------------------------------------- part 2: lint

def emoji_in(text: str) -> str:
    for ch in text:
        o = ord(ch)
        if (0x1F000 <= o <= 0x1FAFF or 0x2600 <= o <= 0x27BF or 0x2190 <= o <= 0x21FF or 0x2B00 <= o <= 0x2BFF
                or 0x25B2 <= o <= 0x25C5 or o in (0xFE0F, 0x200D, 0x2B50, 0x2705, 0x274C)):
            return ch
    return ""


def lint(page: Page, spec, tokens: dict, house: bool, data=None, manifest=None) -> dict:
    """Return {id: [evidence, ...]} for every anti-pattern found."""
    deny = load_deny()
    limits = tokens["limits"]
    token_colours = set(common.token_colours(tokens))
    found = {}

    def hit(rule: str, evidence: str) -> None:
        found.setdefault(rule, [])
        if len(found[rule]) < 3 and evidence not in found[rule]:
            found[rule].append(evidence[:160])

    skip = set(VERIFIED_BLOCKS) | set(DATA_BLOCKS) if house else set()
    js = "\n".join(s["text"] for s in page.scripts if s["id"] not in skip and "json" not in s["type"])
    css = "\n".join(s["text"] for s in page.styles if s["id"] not in skip)
    inline = "\n".join("%s{%s}" % (t, a["style"]) for t, a in page.elements if a.get("style"))
    css_all = css + "\n" + inline
    code = js + "\n" + css_all
    classes = page.classes()
    class_set = set(c.lower() for c in classes)
    text_nodes = page.texts
    visible = [t[2] for t in text_nodes]
    json_strings = []
    if data is not None:
        json_strings = [s for s in strings_in({"meta": data["meta"], "views": data["views"], "figures": data["figures"]})]
    spec_strings = list(strings_in(spec)) if spec else []

    def word_re(words):
        return re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(re.escape(w) for w in words), re.I)

    # AP01 card grid
    for c in sorted(class_set & set(deny["card_classes"])):
        hit("AP01", "class '%s'" % c)
    if manifest:
        for fid, f in manifest["figures"].items():
            for v in f["variants"].values():
                if f["fn"] == "ratioStrip" and v.get("items", 0) > limits["max_strip"]:
                    hit("AP01", "%s has %d figures; the strip holds at most %d" % (fid, v["items"], limits["max_strip"]))

    # AP02 colours outside tokens
    for m in re.finditer(r"(?<![&\w])#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})\b", code):
        value = m.group(0).upper()
        if len(value) == 4:
            value = "#" + "".join(ch * 2 for ch in value[1:])
        if value not in token_colours or not house:
            hit("AP02", "colour %s written in the page" % m.group(0))
    for m in re.finditer(r"\b(?:rgba?|hsla?|oklch|oklab)\s*\([^)]*\)", code):
        hit("AP02", "colour function %s" % m.group(0))
    named = "|".join(deny["colour_names"])
    for m in re.finditer(r"(?:color|background|background-color|border[a-z-]*|fill|stroke|outline[a-z-]*)\s*:\s*[^;}\"']*?\b(%s)\b" % named, css_all, re.I):
        hit("AP02", "named colour '%s' in a style" % m.group(1))
    for m in re.finditer(r"[\"'](%s)[\"']" % named, js, re.I):
        hit("AP02", "named colour '%s' in script" % m.group(1))
    for s in spec_strings:
        if re.search(r"#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})\b|\brgba?\s*\(", s):
            hit("AP02", "colour written in spec.json: %s" % s)

    # AP03 gradients, shadows, glass, radius
    for m in re.finditer(r"(?:linear|radial|conic)-gradient\s*\(|box-shadow|text-shadow|drop-shadow|backdrop-filter|filter\s*:\s*blur", code, re.I):
        hit("AP03", m.group(0))
    for m in re.finditer(r"border-radius\s*:\s*([0-9.]+)(px|%|rem|em)", css_all, re.I):
        if m.group(2) != "px" or float(m.group(1)) > limits["max_radius_px"]:
            hit("AP03", m.group(0))
    for c in classes:
        if re.match(r"^(rounded|shadow)(-|$)", c):
            hit("AP03", "class '%s'" % c)

    # AP04 banned chart types
    banned = "|".join(deny["banned_trace_types"])
    for m in re.finditer(r"type\s*:\s*[\"'](%s)[\"']" % banned, js, re.I):
        hit("AP04", m.group(0))
    for m in re.finditer(r"\bhole\s*:|\bis3D\b|\bscene\s*:|PieChart|DoughnutChart|RadarChart|GaugeChart", js):
        hit("AP04", m.group(0))
    if manifest:
        for fid, f in manifest["figures"].items():
            if f["fn"] not in ("rankBars", "trendLine", "bridge", "stack", "ratioStrip", "keyRatioTable", "checksTable"):
                hit("AP04", "%s uses '%s', not a house function" % (fid, f["fn"]))

    # AP05 emoji and icons
    for s in visible + json_strings + spec_strings + [js]:
        ch = emoji_in(s)
        if ch:
            hit("AP05", "symbol U+%04X in text" % ord(ch))
    for c in sorted(class_set & set(deny["icon_classes"])):
        hit("AP05", "icon class '%s'" % c)
    for tag, a in page.elements:
        # A built page draws its charts at run time; pictures in the markup are decoration.
        if tag in ("img", "picture") or (tag == "svg" and not house):
            hit("AP05", "<%s> in the markup" % tag)

    # AP06 generic titles, AP28 evaluating words, AP07 hierarchy
    titles = [(tag, text) for tag, _cls, text, _anc in text_nodes if tag in ("title", "h1", "h2", "h3")]
    generic = set(deny["generic_titles"])
    for tag, text in titles:
        words = [w for w in re.findall(r"[A-Za-z]+", text.lower()) if w not in STOP_WORDS]
        if tag in ("title", "h1") and words and all(w in generic for w in words):
            hit("AP06", "<%s> '%s' names no entity, measure or period" % (tag, text))
        m = word_re(deny["evaluating_words"]).search(text)
        if m:
            hit("AP28", "<%s> '%s' uses '%s'" % (tag, text, m.group(0)))
    if manifest:
        for fid, f in manifest["figures"].items():
            for v in f["variants"].values():
                m = word_re(deny["evaluating_words"]).search(v["title"])
                if m:
                    hit("AP28", "%s title uses '%s'" % (fid, m.group(0)))
    h1 = sum(1 for tag, _a in page.elements if tag == "h1")
    if h1 != 1:
        hit("AP07", "%d <h1> headings; a page has exactly one" % h1)
    if house:
        counts = {}
        current = None
        for tag, a in page.elements:
            if tag == "section" and "view" in a.get("class", "").split():
                current = a.get("data-view")
                counts[current] = 0
            elif tag == "h2" and current is not None:
                counts[current] += 1
        for view_id, n in counts.items():
            if n != 1:
                hit("AP07", "view '%s' has %d headlines; exactly one" % (view_id, n))

    # AP08 two y-axes, AP09 boxed legend, AP10 chart chrome, AP11 rotated or truncated labels
    for m in re.finditer(r"yaxis2|overlaying\s*:|secondary_y|yAxisID|yAxisIndex|\by2\s*:", js):
        hit("AP08", m.group(0))
    for m in re.finditer(r"showlegend\s*:\s*true|legend\s*:\s*\{[^}]*(?:borderwidth|bordercolor|bgcolor)|\.legend[^{]*\{[^}]*border", code, re.I):
        hit("AP09", m.group(0)[:60])
    if manifest:
        for fid, f in manifest["figures"].items():
            for v in f["variants"].values():
                if v.get("direct_labels", 0) > limits["max_direct_labels"]:
                    hit("AP09", "%s labels %d lines directly; at most %d" % (fid, v["direct_labels"], limits["max_direct_labels"]))
    for m in re.finditer(r"plot_bgcolor|paper_bgcolor|mirror\s*:\s*true|xaxis\s*:\s*\{[^{}]*showgrid\s*:\s*true|drawBorder\s*:\s*true", js):
        hit("AP10", m.group(0)[:60])
    for m in re.finditer(r"tickangle\s*:\s*-?[1-9]|textangle\s*:\s*-?[1-9]|maxRotation\s*:\s*[1-9]|text-overflow\s*:\s*ellipsis|transform\s*:\s*rotate|writing-mode", code, re.I):
        hit("AP11", m.group(0))

    # AP12 $ level as a peer headline
    if manifest:
        peer_views = [v for v in manifest["views"] if v["layout"] in ("peer", "overview")]
        for view in peer_views:
            for fid in view["figures"]:
                f = manifest["figures"][fid]
                for v in f["variants"].values():
                    if f["fn"] in ("rankBars", "ratioStrip", "keyRatioTable") and v.get("lead_unit") == "usd_m":
                        hit("AP12", "%s leads with a $ level; lead with the ratio or the share of parent" % fid)
    for tag, cls, text, _anc in text_nodes:
        if re.match(r"^\$\s?\d", text) and any(re.search(r"value|figure|number|amount|kpi|stat", c, re.I) for c in cls):
            hit("AP12", "headline figure '%s'" % text)

    # AP13 unit, basis, period
    draws = len(re.findall(r"\.newPlot\s*\(|\.react\s*\(|new\s+Chart\s*\(|echarts\.init\s*\(|Highcharts\.chart\s*\(|new\s+ApexCharts", js))
    if manifest:
        unit_words = {"pct": "%", "rate": "%", "usd_m": "$M", "bps": "bps", "x": "x", "count": "", "mixed": "%"}
        for fid, f in manifest["figures"].items():
            for key, v in f["variants"].items():
                sub = v["subtitle"]
                period = common.period_label(v["period"], tokens)
                missing = []
                if unit_words.get(v["unit"], "") not in sub:
                    missing.append("unit")
                if period not in sub and period not in v["title"]:
                    missing.append("period")
                if v["basis"] and not re.search(r"FTE|as-reported|as reported", sub, re.I):
                    missing.append("basis")
                if not v.get("source"):
                    missing.append("source")
                if missing:
                    hit("AP13", "%s [%s] lacks %s" % (fid, key, ", ".join(missing)))
    elif draws:
        hit("AP13", "%d chart(s) drawn with no subtitle stating unit, period and basis" % draws)

    # AP14 red/green and traffic lights
    for c in sorted(class_set & set(deny["status_classes"])):
        hit("AP14", "status class '%s'" % c)
    for m in re.finditer(r"\.(?:positive|negative|success|danger|up|down|green|red)\b", css):
        hit("AP14", "style rule %s" % m.group(0))

    # AP15 precision noise
    too_many = limits["max_decimals"] + 1
    noise = re.compile(r"(?<![\w.])\$?\d[\d,]*\.\d{%d,}(?![\w.])" % too_many)
    for s in visible + json_strings:
        m = noise.search(s)
        if m:
            hit("AP15", "'%s' has more than %d decimals" % (m.group(0), limits["max_decimals"]))

    # AP16 narrative in live mode
    live = (spec or {}).get("mode", "live") == "live"
    if live:
        for c in sorted(class_set & set(deny["narrative_classes"])):
            hit("AP16", "class '%s'" % c)
        for s in visible + ([] if house else [js]):
            m = word_re(deny["narrative_words"]).search(s)
            if m:
                hit("AP16", "'%s' in '%s'" % (m.group(0), s[:60]))
        for s in json_strings + spec_strings:
            m = word_re(deny["narrative_words"]).search(s)
            if m:
                hit("AP16", "'%s' in '%s'" % (m.group(0), s[:60]))
        if house and any(a.get("data-bd-role") == "headline" for _t, a in page.elements):
            hit("AP16", "a headline element exists in live mode")

    # AP17 bars not from zero
    if manifest:
        for fid, f in manifest["figures"].items():
            for v in f["variants"].values():
                if f["fn"] in ("rankBars", "stack", "bridge") and not (v.get("zero_based") or v.get("break_mark")):
                    hit("AP17", "%s is not zero-based and has no break mark" % fid)
    if re.search(r"type\s*:\s*[\"']bar[\"']", js):
        for m in re.finditer(r"beginAtZero\s*:\s*false|(?:range|min)\s*:\s*\[?\s*[1-9][\d.]*", js):
            hit("AP17", m.group(0))

    # AP18 rainbow, too many series; AP24 many lines at equal weight
    for m in re.finditer(r"(?:colorscale|colorway|scheme)\s*:\s*[\"'](?:Rainbow|Jet|HSV|Turbo|Portland|Spectral)[\"']", js, re.I):
        hit("AP18", m.group(0))
    names = len(re.findall(r"\bname\s*:", js))
    if names > limits["max_series"]:
        hit("AP18", "%d named series in script; at most %d per chart" % (names, limits["max_series"]))
    if manifest:
        for fid, f in manifest["figures"].items():
            for v in f["variants"].values():
                if v.get("series", 0) > limits["max_series"]:
                    hit("AP18", "%s has %d series; at most %d" % (fid, v["series"], limits["max_series"]))
    line_traces = len(re.findall(r"mode\s*:\s*[\"']lines", js))
    widths = set(re.findall(r"\bwidth\s*:\s*([0-9.]+)", js))
    if line_traces > limits["max_series"] and len(widths) <= 1:
        hit("AP24", "%d line series at one weight; highlight the subject and grey the rest" % line_traces)
    loops = re.search(r"for\s*\([^)]*<\s*(\d+)[^)]*\)\s*\{[^}]*mode\s*:\s*[\"']lines", js)
    if loops and int(loops.group(1)) > limits["max_series"]:
        hit("AP24", "a loop draws %s lines at one weight" % loops.group(1))

    # AP19 animation
    for m in re.finditer(r"@keyframes|animation\s*:|transition\s*:\s*[a-z]|\.animate\s*\(|transition\s*:\s*\{|frames\s*:|animationDuration|duration\s*:\s*[1-9]", code, re.I):
        hit("AP19", m.group(0))

    # AP20 sidebar, modals, controls
    for tag, a in page.elements:
        if tag in ("aside", "dialog"):
            hit("AP20", "<%s> element" % tag)
    for c in sorted(class_set & set(deny["nav_classes"])):
        hit("AP20", "class '%s'" % c)
    if house:
        page_controls = len(manifest["controls"]) if manifest else 0
        if page_controls > limits["max_controls"]:
            hit("AP20", "%d page controls; at most %d" % (page_controls, limits["max_controls"]))
        for view in (manifest or {}).get("views", []):
            if len(view["toggles"]) > limits["max_view_toggles"]:
                hit("AP20", "view '%s' has %d display toggles; at most %d" % (view["id"], len(view["toggles"]), limits["max_view_toggles"]))
    else:
        n = sum(1 for t, a in page.elements if t in ("select", "input", "textarea") and a.get("type") != "hidden")
        if n > limits["max_controls"]:
            hit("AP20", "%d form controls; at most %d" % (n, limits["max_controls"]))

    # AP21 external references
    def external(value: str) -> bool:
        v = value.strip()
        if v in NAMESPACES:
            return False
        return bool(re.match(r"^(?:[a-z][a-z0-9+.-]*:)?//", v, re.I)) or v.lower().startswith(("http:", "https:", "ftp:", "ws:", "wss:"))

    for tag, a in page.elements:
        for key in ("src", "href", "action", "poster", "data", "srcset", "xlink:href", "formaction"):
            if key in a and external(a[key]):
                hit("AP21", "<%s %s=\"%s\">" % (tag, key, a[key][:80]))
        if tag == "link" and a.get("rel", "").lower() in ("stylesheet", "preload", "preconnect", "dns-prefetch", "icon") and a.get("href") and not a["href"].startswith("data:"):
            hit("AP21", "<link rel=%s href=\"%s\">" % (a.get("rel"), a["href"][:80]))
        if tag == "script" and a.get("src"):
            hit("AP21", "<script src=\"%s\">" % a["src"][:80])
        if tag in ("iframe", "object", "embed"):
            hit("AP21", "<%s> element" % tag)
    for m in re.finditer(r"@import|@font-face|url\(\s*[\"']?(?!data:)[^)\"']+", css_all, re.I):
        hit("AP21", m.group(0)[:80])
    for m in re.finditer(r"[\"'`]((?:https?:|wss?:|ftp:)?//[^\"'`\s]+)[\"'`]", js):
        if m.group(1) not in NAMESPACES:
            hit("AP21", "address in script: %s" % m.group(1)[:80])
    for m in re.finditer(r"\bfetch\s*\(|XMLHttpRequest|new\s+WebSocket|sendBeacon|EventSource|\bimport\s*\(|importScripts", js):
        hit("AP21", "network call in script: %s" % m.group(0))
    for s in json_strings + spec_strings:
        if re.search(r"(?:https?:|wss?:|ftp:)//", s):
            hit("AP21", "address in data or spec: %s" % s[:80])

    # AP22 same measure on different scales
    by_title = {}
    for m in re.finditer(r"yaxis\w*\s*:\s*\{[^{}]*?title\s*:\s*(?:\{[^{}]*?text\s*:\s*)?[\"']([^\"']+)[\"'][^{}]*?(?:\}[^{}]*?)?range\s*:\s*\[([^\]]+)\]", js):
        by_title.setdefault(m.group(1).strip().lower(), set()).add(re.sub(r"\s+", "", m.group(2)))
    for title, ranges in by_title.items():
        if len(ranges) > 1:
            hit("AP22", "'%s' is drawn on scales %s" % (title, " and ".join(sorted(ranges))))
    if data is not None:
        for view in data["views"]:
            seen = {}
            for fid in view["figures"]:
                f = data["figures"][fid]
                if f["fn"] != "trendLine":
                    continue
                for key, v in f["variants"].items():
                    name = (v["title"].split(": ", 1)[-1].split(",")[0], v["meta"]["unit"], key)
                    rng = tuple(v["range"]["all"]["range"])
                    if name in seen and seen[name] != rng:
                        hit("AP22", "view '%s' draws %s on two scales" % (view["id"], name[0]))
                    seen[name] = rng

    # AP23 zebra stripes, heavy table borders
    for m in re.finditer(r"nth-child\s*\(\s*(?:even|odd|2n(?:\s*\+\s*1)?)\s*\)|table-striped|\bstriped\b", css + " " + " ".join(classes), re.I):
        hit("AP23", m.group(0))
    for m in re.finditer(r"(?:table|td|th|tr)[^{}]*\{[^}]*border(?:-[a-z]+)?\s*:\s*([2-9]|[1-9]\d)px", css, re.I):
        hit("AP23", "table border %spx" % m.group(1))

    # AP25 centred layout
    for m in re.finditer(r"text-align\s*:\s*center|margin\s*:\s*(?:0(?:px)?\s+)?auto|justify-content\s*:\s*center|xanchor\s*:\s*[\"']center[\"']|title_x\s*:\s*0\.5", code, re.I):
        hit("AP25", m.group(0))
    for tag, a in page.elements:
        if tag == "center" or a.get("align", "").lower() == "center":
            hit("AP25", "<%s> centred" % tag)

    # AP26 walk without labels, AP29 dashed gridlines, AP32 reversed time axis, AP33 label on every point
    for m in re.finditer(r"type\s*:\s*[\"']waterfall[\"'][^{}]*\}", js):
        if "text" not in m.group(0):
            hit("AP26", "waterfall trace without bar labels")
    if manifest:
        for fid, f in manifest["figures"].items():
            for v in f["variants"].values():
                if f["fn"] == "bridge" and (v.get("labels") != "values" or v.get("axes", 0) != 0):
                    hit("AP26", "%s: a walk labels every bar and has no value axis" % fid)
    for m in re.finditer(r"griddash\s*:\s*[\"'](?:dash|dot|dashdot|longdash)[\"']|borderDash\s*:\s*\[\s*[1-9]|grid[^{}]*\{[^}]*(?:border-style|stroke-dasharray)\s*:\s*(?:dashed|dotted|[1-9])", code, re.I):
        hit("AP29", m.group(0)[:60])
    for m in re.finditer(r"xaxis\w*\s*:\s*\{[^{}]*autorange\s*:\s*[\"']reversed[\"']|reverse\s*:\s*true", js):
        hit("AP32", m.group(0)[:60])
    for m in re.finditer(r"mode\s*:\s*[\"'][^\"']*lines[^\"']*text[^\"']*[\"']|mode\s*:\s*[\"'][^\"']*text[^\"']*lines[^\"']*[\"']", js):
        hit("AP33", m.group(0))

    # AP27 mixed negative formats
    texts_for_signs = visible + json_strings
    paren = [s_ for s_ in texts_for_signs if re.search(r"(?<![\w.])\(\$?\d[\d,.]*\)", s_)]
    minus = [s_ for s_ in texts_for_signs if re.search(r"(?<![\w.)\d-])[-\u2212]\$?\d", s_)]
    if paren and minus:
        hit("AP27", "'%s' and '%s' write negatives two ways" % (paren[0][:40], minus[0][:40]))

    # AP34 chart library outside house.js
    for m in re.finditer(r"\bPlotly\b|\[\s*[\"']Plot[\"']\s*\+|echarts\b|Highcharts\b|\bChart\s*\(|\bd3\.\w+|ApexCharts|google\.charts", js):
        hit("AP34", "'%s' in script outside house.js" % m.group(0))

    # AP35 text below the minimum
    floor = limits["min_text_px"]
    for m in re.finditer(r"font(?:-size)?\s*:\s*[^;}]*?(\d+(?:\.\d+)?)px", css_all, re.I):
        if float(m.group(1)) < floor:
            hit("AP35", "%spx text; the minimum is %spx" % (m.group(1), floor))
    for m in re.finditer(r"(?:size|fontSize)\s*:\s*(\d+(?:\.\d+)?)\b", js):
        if float(m.group(1)) < floor:
            hit("AP35", "text size %s in script; the minimum is %s" % (m.group(1), floor))
    return found


def lint_observed(result: dict, tokens: dict, found: dict, where: str) -> None:
    """Add what the browser actually rendered to the lint findings."""
    limits = tokens["limits"]
    token_colours = set(common.token_colours(tokens))
    o = result.get("observed", {})

    def hit(rule, evidence):
        found.setdefault(rule, [])
        if len(found[rule]) < 3:
            found[rule].append(("%s: %s" % (where, evidence))[:160])

    for colour in o.get("colours", []):
        if colour not in token_colours:
            hit("AP02", "rendered colour %s on %s" % (colour, o.get("colour_where", {}).get(colour, "?")))
    family = tokens["font"]["family"]
    for font in o.get("fonts", []):
        if font.replace("'", '"') != family:
            hit("AP02", "rendered font %s is not the token font" % font)
    if o.get("min_text_px") is not None and o["min_text_px"] < limits["min_text_px"]:
        hit("AP35", "rendered text of %spx on %s" % (o["min_text_px"], o.get("min_text_where")))
    for p in o.get("plots", []):
        if p.get("yaxes", 1) > 1:
            hit("AP08", "a chart rendered %d y-axes" % p["yaxes"])
        if p.get("legend"):
            hit("AP09", "a chart rendered a legend box")
        for t in p.get("traces", []):
            if t not in ("bar", "scatter"):
                hit("AP04", "trace type '%s' rendered" % t)
    if o.get("headings", 1) != 1:
        hit("AP07", "%d headlines rendered in the view" % o["headings"])
    if o.get("controls", 0) > limits["max_controls"] or o.get("toggles", 0) > limits["max_view_toggles"]:
        hit("AP20", "%d page controls and %d view toggles rendered" % (o.get("controls", 0), o.get("toggles", 0)))


# ---------------------------------------------------------------- part 3: offline browser run

def find_browsers() -> list:
    found = []
    override = os.environ.get("BOARD_DASHBOARD_BROWSER")
    if override:
        found.append(override)
    home = os.path.expanduser("~")
    if sys.platform.startswith("win"):
        roots = [os.environ.get("ProgramFiles(x86)", ""), os.environ.get("ProgramFiles", ""), os.environ.get("LOCALAPPDATA", "")]
        for root in roots:
            if root:
                found.append(os.path.join(root, "Microsoft", "Edge", "Application", "msedge.exe"))
        for root in roots:
            if root:
                found.append(os.path.join(root, "Google", "Chrome", "Application", "chrome.exe"))
    elif sys.platform == "darwin":
        for base in ("/Applications", os.path.join(home, "Applications")):
            found.append(os.path.join(base, "Microsoft Edge.app", "Contents", "MacOS", "Microsoft Edge"))
            found.append(os.path.join(base, "Google Chrome.app", "Contents", "MacOS", "Google Chrome"))
            found.append(os.path.join(base, "Chromium.app", "Contents", "MacOS", "Chromium"))
    else:
        for name in ("microsoft-edge", "microsoft-edge-stable", "google-chrome", "google-chrome-stable", "chromium", "chromium-browser"):
            path = shutil.which(name)
            if path:
                found.append(path)
    return [p for p in found if p and os.path.isfile(p)]


def page_url(html_path: str, view: str, extra: dict) -> str:
    from pathlib import Path
    params = ["view=%s" % view] + ["%s=%s" % (k, v) for k, v in sorted(extra.items())] + ["selftest=1"]
    return Path(html_path).resolve().as_uri() + "#" + "&".join(params)


def read_selftest(dom: str):
    m = re.search(r'data-bd-selftest="([^"]*)"', dom)
    if not m:
        return None
    try:
        return json.loads(html_module.unescape(m.group(1)))
    except ValueError:
        return None


def run_flags(browser: str, html_path: str, view: str, extra: dict, shot: str, profile: str, width: int, height: int):
    """One headless launch by command-line flags only. Returns (selftest dict or None, message)."""
    url = page_url(html_path, view, extra)
    args = [browser, "--headless", "--no-first-run", "--no-default-browser-check", "--disable-extensions", "--hide-scrollbars",
            "--disable-gpu", "--user-data-dir=%s" % profile, "--window-size=%d,%d" % (width, height),
            "--host-resolver-rules=MAP * ~NOTFOUND", "--dump-dom"]
    for budget in (15000, 30000):
        cmd = args + ["--virtual-time-budget=%d" % budget] + (["--screenshot=%s" % shot] if shot else []) + [url]
        try:
            proc = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=120)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return None, "browser did not run: %s" % exc
        result = read_selftest(proc.stdout.decode("utf-8", "replace"))
        if result is not None:
            return result, ""
    return None, "the page did not report back (headless mode may be disabled by policy)"


def run_playwright(html_path: str, jobs: list, width: int):
    """Drive an installed Edge or Chrome through Playwright, if the package is importable."""
    try:
        from playwright.sync_api import sync_playwright
    except Exception:
        return None
    results = []
    try:
        with sync_playwright() as p:
            browser = None
            for channel in ("msedge", "chrome", None):
                try:
                    browser = p.chromium.launch(channel=channel) if channel else p.chromium.launch()
                    break
                except Exception:
                    continue
            if browser is None:
                return None
            context = browser.new_context(viewport={"width": width, "height": 900}, offline=True)
            for view, extra, shot in jobs:
                page = context.new_page()
                requests, errors = [], []
                page.on("request", lambda r: requests.append(r.url) if not r.url.startswith(("file:", "data:", "blob:", "about:")) else None)
                page.on("pageerror", lambda e: errors.append(str(e)))
                page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
                page.goto(page_url(html_path, view, extra))
                # A selector wait, not an evaluated string: the page's policy forbids eval.
                page.wait_for_selector("html[data-bd-selftest]", state="attached", timeout=60000)
                result = json.loads(page.get_attribute("html", "data-bd-selftest"))
                result["requests"] = list(result.get("requests", [])) + requests
                result["errors"] = list(result.get("errors", [])) + [e for e in errors if e not in result.get("errors", [])]
                if shot:
                    page.screenshot(path=shot, full_page=True)
                results.append((view, extra, result, ""))
                page.close()
            browser.close()
    except Exception as exc:
        return [("", {}, None, "Playwright failed: %s" % exc)]
    return results


def browser_run(html_path: str, data: dict, tokens: dict, shots_dir: str, found: dict, report: list):
    """Open every view by hash, offline. Returns (tier name, ok)."""
    views = [v["id"] for v in data["views"]]
    controls = data["meta"]["controls"]
    alt = {c["id"]: c["options"][-1]["value"] for c in controls}
    alt.update({"banks": "1", "fit": "1", "unit": "usd"})
    width = 1440
    os.makedirs(shots_dir, exist_ok=True)
    jobs = []
    for view in views:
        jobs.append((view, {}, os.path.join(shots_dir, "%s.png" % view)))
        jobs.append((view, alt, ""))
    results = run_playwright(html_path, jobs, width)
    tier = "Playwright"
    if results is None:
        browsers = find_browsers()
        if not browsers:
            report.append("  screenshots skipped: no Edge or Chrome found, and Playwright is not installed")
            return "screenshots skipped", True
        browser = browsers[0]
        tier = "%s by flags" % os.path.basename(browser).replace(".exe", "")
        # Keep the throwaway profile out of the system temp folder: a Store-packaged
        # Python writes temp files where the browser cannot see them.
        profile = os.path.join(os.path.expanduser("~"), ".board-dashboard", "profile-%d" % os.getpid())
        os.makedirs(profile, exist_ok=True)
        results = []
        try:
            for view, extra, shot in jobs:
                result, message = run_flags(browser, html_path, view, extra, "", profile, width, 900)
                if result is not None and shot:
                    height = max(900, int(result.get("observed", {}).get("page_height", 900)) + 40)
                    again, _msg = run_flags(browser, html_path, view, extra, shot, profile, width, height)
                    if again is None or not os.path.isfile(shot):
                        message = "the screenshot was not written"
                results.append((view, extra, result, message))
        finally:
            shutil.rmtree(profile, ignore_errors=True)
        if all(r[2] is None for r in results):
            report.append("  screenshots skipped: %s" % results[0][3])
            return "screenshots skipped", True
    ok = True
    e = tokens["export"]
    px = e["css_px_per_inch"] * e["scale"]
    want = {k: (int(round(s["w_in"] * px)), int(round(s["h_in"] * px))) for k, s in e["sizes"].items()}
    ppm = int(round(px / 0.0254))
    for view, extra, result, message in results:
        label = "view '%s'%s" % (view, " (alternate state)" if extra else "")
        problems = []
        if result is None:
            problems.append(message or "no result")
        else:
            if result.get("failed"):
                problems.append("the view failed to render")
            for kind in ("errors", "blocked", "requests"):
                for item in result.get(kind, []):
                    problems.append("%s: %s" % ({"errors": "script error", "blocked": "blocked request", "requests": "network request"}[kind], str(item)[:120]))
            o = result.get("observed", {})
            if o.get("scroll_width", 0) > o.get("client_width", 0):
                problems.append("content is wider than the window (%s > %s)" % (o["scroll_width"], o["client_width"]))
            for fid, ex in result.get("exports", {}).items():
                if not ex.get("csv_rows"):
                    problems.append("%s: CSV export is empty" % fid)
                strip = data["figures"][fid]["fn"] == "ratioStrip"
                for which in ("full", "half"):
                    if which not in ex:
                        continue
                    got = (ex[which]["w"], ex[which]["h"])
                    if got[0] != want[which][0] or (not strip and got[1] != want[which][1]):
                        problems.append("%s: %s PNG is %dx%d, expected %dx%d" % (fid, which, got[0], got[1], want[which][0], want[which][1]))
                    if ex[which]["ppm"] != ppm:
                        problems.append("%s: %s PNG density tag is %s, expected %s" % (fid, which, ex[which]["ppm"], ppm))
            lint_observed(result, tokens, found, label)
        if problems:
            ok = False
            report.append("  FAIL %s" % label)
            for p in problems[:6]:
                report.append("       %s" % p)
        else:
            report.append("  ok   %s" % label)
    return tier, ok


# ---------------------------------------------------------------- driver

def run(html_path: str, spec_path, no_browser: bool, shots_dir, quiet: bool = False) -> dict:
    tokens = common.load_tokens()
    text = common.read_text(html_path)
    page = Page(text)
    report = []
    summary = {"html": os.path.abspath(html_path), "parts": {}, "lint": {}, "waived": [], "tier": ""}
    spec = None
    if spec_path and os.path.isfile(spec_path):
        spec = json.loads(common.read_text(spec_path))
    allow = list((spec or {}).get("allow", []))

    report.append("0. Integrity")
    integrity = check_integrity(page, tokens)
    house = not integrity or not integrity[0].startswith("not built")
    for p in integrity:
        report.append("  FAIL %s" % p)
    if not integrity:
        report.append("  ok   embedded tokens, house.js, shell and library match the sealed assets")
    summary["parts"]["integrity"] = not integrity

    data = manifest = None
    report.append("1. Reconciliation (re-derived from the embedded data)")
    recon_ok = True
    if house and page.block("bd-data"):
        data = json.loads(page.block("bd-data"))
        manifest = json.loads(page.block("bd-manifest"))
        rows = reconcile(data, tokens)
        bad = [r for r in rows if not r[1]]
        for label, _ok, detail in bad[:12]:
            report.append("  FAIL %s. %s" % (label, detail))
        report.append("  %d identities checked, %d failed" % (len(rows), len(bad)))
        recon_ok = not bad
    else:
        report.append("  FAIL no embedded data to reconcile")
        recon_ok = False
    summary["parts"]["reconcile"] = recon_ok

    found = lint(page, spec, tokens, house, data, manifest)

    tier, browser_ok = "browser run skipped", True
    report_browser = ["3. Offline run (every view by address, network blocked)"]
    if no_browser:
        report_browser.append("  screenshots skipped: --no-browser")
    elif data is None:
        report_browser.append("  screenshots skipped: not a house build")
    else:
        if shots_dir is None:
            shots_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(html_path))), "screenshots")
        tier, browser_ok = browser_run(html_path, data, tokens, shots_dir, found, report_browser)
        summary["screenshots"] = shots_dir
    summary["parts"]["browser"] = browser_ok
    summary["tier"] = tier

    report.append("2. Lint (references/anti-patterns.md)")
    failing = []
    for rule in sorted(found):
        waived = rule in allow and rule not in NOT_WAIVABLE
        if waived:
            summary["waived"].append(rule)
        else:
            failing.append(rule)
        report.append("  %s %s %s: %s" % ("WAIVED" if waived else "FAIL  ", rule, RULES.get(rule, ""), found[rule][0]))
        for more in found[rule][1:]:
            report.append("           %s" % more)
    for rule in allow:
        if rule in NOT_WAIVABLE:
            report.append("  note  %s cannot be waived" % rule)
        elif rule not in RULES:
            report.append("  note  '%s' in spec.json allow is not an anti-pattern id" % rule)
    if not found:
        report.append("  ok   no anti-pattern found (%d rules)" % len(RULES))
    summary["lint"] = found
    summary["failing"] = failing
    summary["parts"]["lint"] = not failing
    report += report_browser

    report.append("4. Look at the screenshots")
    if summary.get("screenshots") and tier != "screenshots skipped":
        report.append("  One PNG per view is in %s" % summary["screenshots"])
    report.append("  Check each against this rubric (an agent that can view images does it now; otherwise ask the person):")
    for i, line in enumerate(RUBRIC, start=1):
        report.append("   %2d. %s" % (i, line))

    ok = all(summary["parts"].values())
    ran = ["integrity", "reconcile", "lint"]
    tail = "browser: %s" % tier if tier not in ("screenshots skipped", "browser run skipped") else "screenshots skipped"
    report.append("RESULT: %s (%s; %s)" % ("PASS" if ok else "FAIL", ", ".join(ran), tail))
    summary["ok"] = ok
    summary["report"] = report
    if not quiet:
        print("\n".join(report))
    return summary


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Check a built dashboard: integrity, reconciliation, lint, offline run.")
    parser.add_argument("html", help="the built HTML file")
    parser.add_argument("--spec", help="spec.json (default: beside the project's dist folder)")
    parser.add_argument("--screenshots", help="folder for one PNG per view (default: <project>/screenshots)")
    parser.add_argument("--no-browser", action="store_true", help="skip the offline browser run")
    parser.add_argument("--json", help="also write the full result as JSON to this file")
    args = parser.parse_args(argv)
    if not os.path.isfile(args.html):
        print("check: file not found: %s" % args.html, file=sys.stderr)
        return 2
    spec_path = args.spec
    if not spec_path:
        for candidate in (os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(args.html))), "spec.json"),
                          os.path.join(os.path.dirname(os.path.abspath(args.html)), "spec.json")):
            if os.path.isfile(candidate):
                spec_path = candidate
                break
    summary = run(args.html, spec_path, args.no_browser, args.screenshots)
    if args.json:
        common.write_text(args.json, json.dumps(summary, indent=2, sort_keys=True) + "\n")
    return 0 if summary["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
