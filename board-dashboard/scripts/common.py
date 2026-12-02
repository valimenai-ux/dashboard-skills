"""Shared helpers: tokens, periods, number formats, strict CSV reading, safe embedding.

Standard library only. No metric calculation lives here (see compute.py), so
check.py can import this module and stay independent of the calculation code.
"""
from __future__ import annotations

import calendar
import csv
import hashlib
import json
import os
import re
from decimal import Decimal, ROUND_HALF_UP
from typing import Dict, List, Optional, Sequence

SCRIPTS_DIR = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(SCRIPTS_DIR)
ASSETS_DIR = os.path.join(SKILL_DIR, "assets")
TOKENS_PATH = os.path.join(ASSETS_DIR, "tokens.json")
VENDOR_PATH = os.path.join(ASSETS_DIR, "vendor", "plotly-basic.min.js")
HOUSE_PATH = os.path.join(ASSETS_DIR, "house.js")
SHELL_PATH = os.path.join(ASSETS_DIR, "shell.html")
INTEGRITY_PATH = os.path.join(ASSETS_DIR, "integrity.json")
INTEGRITY_FILES = ["tokens.json", "house.js", "shell.html", "vendor/plotly-basic.min.js"]

MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

# Fixed wording used across the page. Neutral, no statistics jargon.
TEXT = {
    "peer_median": "Peer median",
    "gsib_median": "GSIB median",
    "band": "Middle half of peers",
    "banks": "Individual banks",
    "other_net": "Other, net",
    "standalone": "Standalone",
    "consolidated": "Consolidated",
    "fte": "FTE",
    "reported": "As reported",
    "fte_long": "FTE basis",
    "reported_long": "as-reported basis",
    "actual": "Actual",
    "forecast": "Forecast",
    "synthetic": "Synthetic data: illustrative only, not any real institution.",
    "rounding": "Rounded figures may not sum to totals.",
}


class ContractError(ValueError):
    """The input files or the spec do not follow the documented contract."""


# ---------------------------------------------------------------- files

def read_text(path: str) -> str:
    with open(path, "r", encoding="utf-8", newline="") as f:
        return f.read()


def read_bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def write_text(path: str, text: str) -> None:
    folder = os.path.dirname(os.path.abspath(path))
    if not os.path.isdir(folder):
        os.makedirs(folder)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


# ---------------------------------------------------------------- tokens

def load_tokens_raw() -> dict:
    return json.loads(read_text(TOKENS_PATH))


def _lookup(tree: dict, path: str):
    node = tree
    for part in path.split("."):
        if isinstance(node, list):
            node = node[int(part)]
        else:
            if part not in node:
                raise ContractError("tokens.json: reference '@%s' does not exist" % path)
            node = node[part]
    return node


def resolve_tokens(raw: dict) -> dict:
    """Replace every '@a.b.c' string with the value it points to (references may chain)."""
    def walk(node, depth=0):
        if depth > 20:
            raise ContractError("tokens.json: reference loop")
        if isinstance(node, dict):
            return {k: walk(v, depth) for k, v in node.items()}
        if isinstance(node, list):
            return [walk(v, depth) for v in node]
        if isinstance(node, str) and node.startswith("@"):
            return walk(_lookup(raw, node[1:]), depth + 1)
        return node
    return walk(raw)


def load_tokens() -> dict:
    return resolve_tokens(load_tokens_raw())


def _css_number(value) -> str:
    text = repr(float(value))
    return text[:-2] if text.endswith(".0") else text


def css_variables(tokens: dict) -> str:
    """The :root block. Colours, type, spacing and layout numbers become variables."""
    unit = tokens["css"]["unit"]
    unitless = set(tokens["css"]["unitless"])
    lines = []
    for name, value in sorted(tokens["color"].items()):
        if isinstance(value, str):
            lines.append("--color-%s:%s;" % (name.replace("_", "-"), value))
    for i, value in enumerate(tokens["color"]["ramp"]):
        lines.append("--color-ramp-%d:%s;" % (i, value))
    lines.append("--font-family:%s;" % tokens["font"]["family"])
    lines.append("--font-numeric:%s;" % tokens["font"]["numeric"])
    for group in ("type", "space", "layout"):
        for name, value in sorted(tokens[group].items()):
            suffix = "" if "%s.%s" % (group, name) in unitless else unit
            lines.append("--%s-%s:%s%s;" % (group, name.replace("_", "-"), _css_number(value), suffix))
    lines.append("--chart-height-default:%s%s;" % (_css_number(tokens["chart"]["height"]["default"]), unit))
    lines.append("--chart-height-tall:%s%s;" % (_css_number(tokens["chart"]["height"]["tall"]), unit))
    return ":root{" + "".join(lines) + "}"


def token_colours(tokens: dict) -> List[str]:
    """Every colour value defined in tokens, upper-case hex."""
    out = set()
    for value in tokens["color"].values():
        for v in (value if isinstance(value, list) else [value]):
            out.add(str(v).upper())
    return sorted(out)


# ---------------------------------------------------------------- periods

_Q = re.compile(r"^(\d{4})Q([1-4])$")
_M = re.compile(r"^(\d{4})-(0[1-9]|1[0-2])$")


def parse_period(text: str) -> tuple:
    """'2026Q3' -> ('Q', 2026, 3); '2026-09' -> ('M', 2026, 9)."""
    m = _Q.match(text)
    if m:
        return ("Q", int(m.group(1)), int(m.group(2)))
    m = _M.match(text)
    if m:
        return ("M", int(m.group(1)), int(m.group(2)))
    raise ContractError("period '%s' is not like 2026Q3 or 2026-09" % text)


def period_index(text: str) -> int:
    kind, year, n = parse_period(text)
    return year * (4 if kind == "Q" else 12) + (n - 1)


def period_from_index(kind: str, index: int) -> str:
    per = 4 if kind == "Q" else 12
    year, n = divmod(index, per)
    return "%dQ%d" % (year, n + 1) if kind == "Q" else "%d-%02d" % (year, n + 1)


def period_label(text: str, tokens: dict) -> str:
    kind, year, n = parse_period(text)
    if kind == "Q":
        return tokens["format"]["period"]["quarter"].format(q=n, yy="%02d" % (year % 100), yyyy=year)
    return tokens["format"]["period"]["month"].format(mon=MONTHS[n - 1], yy="%02d" % (year % 100), yyyy=year, mm="%02d" % n)


def days_in_period(text: str) -> int:
    kind, year, n = parse_period(text)
    if kind == "M":
        return calendar.monthrange(year, n)[1]
    first = (n - 1) * 3 + 1
    return sum(calendar.monthrange(year, m)[1] for m in (first, first + 1, first + 2))


def periods_per_year(kind: str) -> int:
    return 4 if kind == "Q" else 12


def period_word(kind: str, count: int) -> str:
    word = "quarter" if kind == "Q" else "month"
    return "%d %s%s" % (count, word, "" if count == 1 else "s")


# ---------------------------------------------------------------- number formats

def _round(value: float, decimals: int) -> Decimal:
    q = Decimal(1).scaleb(-decimals)
    return Decimal(repr(float(value))).quantize(q, rounding=ROUND_HALF_UP)


def _group(digits: str) -> str:
    whole, _, frac = digits.partition(".")
    out = ""
    while len(whole) > 3:
        out = "," + whole[-3:] + out
        whole = whole[:-3]
    return whole + out + ("." + frac if frac else "")


def fmt(value: Optional[float], unit: str, tokens: dict, variance: bool = False, extra: int = 0,
        bare: bool = False) -> str:
    """Format by metric type. One rule per type lives in tokens.format.types.

    variance=True writes an explicit plus on increases. Negatives follow
    tokens.format.negative (parentheses). bare=True leaves out prefix and suffix.
    """
    spec = tokens["format"]["types"].get(unit)
    if spec is None:
        raise ContractError("unknown unit '%s' (allowed: %s)" % (unit, ", ".join(sorted(tokens["format"]["types"]))))
    if value is None:
        return tokens["format"]["missing"]
    decimals = int(spec["decimals"]) + extra
    d = _round(value, decimals)
    negative = d < 0
    body = _group(format(abs(d), "f"))
    prefix = "" if bare else spec.get("prefix", "")
    suffix = "" if bare else spec.get("suffix", "")
    if negative:
        if tokens["format"]["negative"] == "parentheses":
            if prefix:
                return "(%s%s%s)" % (prefix, body, suffix)
            return "(%s)%s" % (body, suffix)
        return "-%s%s%s" % (prefix, body, suffix)
    sign = "+" if (variance and d > 0) else ""
    return "%s%s%s%s" % (sign, prefix, body, suffix)


def tick_format(unit: str, tokens: dict, extra: int = 0) -> dict:
    """Axis tick format in the chart library's notation, from the same token table."""
    spec = tokens["format"]["types"][unit]
    paren = "(" if tokens["format"]["negative"] == "parentheses" else ""
    return {"tickformat": "%s,.%df" % (paren, int(spec["decimals"]) + extra),
            "tickprefix": spec.get("prefix", ""), "ticksuffix": spec.get("suffix", "")}


def wrap_label(text: str, width: int) -> List[str]:
    """Wrap at spaces to at most `width` characters per line. Never truncates."""
    words = text.split()
    lines: List[str] = []
    current = ""
    for word in words:
        if current and len(current) + 1 + len(word) > width:
            lines.append(current)
            current = word
        else:
            current = (current + " " + word).strip()
    if current:
        lines.append(current)
    return lines or [""]


# ---------------------------------------------------------------- CSV

def read_csv(path: str, required: Sequence[str], optional: Sequence[str] = ()) -> List[Dict[str, str]]:
    """Read a contract CSV. Header must contain `required`; unknown columns are an error.

    Each row dict carries '_row' (the 1-based line number in the file) so nothing
    is dropped or reported without saying where it came from.
    """
    name = os.path.basename(path)
    if not os.path.isfile(path):
        raise ContractError("%s is missing (expected at %s)" % (name, path))
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        try:
            header = [h.strip() for h in next(reader)]
        except StopIteration:
            raise ContractError("%s is empty; it needs the header row: %s" % (name, ",".join(required)))
        missing = [c for c in required if c not in header]
        if missing:
            raise ContractError("%s: missing column(s) %s; the header must be: %s"
                                % (name, ", ".join(missing), ",".join(list(required) + list(optional))))
        unknown = [c for c in header if c not in required and c not in optional]
        if unknown:
            raise ContractError("%s: unknown column(s) %s; allowed: %s"
                                % (name, ", ".join(unknown), ",".join(list(required) + list(optional))))
        rows = []
        for number, record in enumerate(reader, start=2):
            if not record or all(not cell.strip() for cell in record):
                continue
            if len(record) != len(header):
                raise ContractError("%s line %d: %d cells, the header has %d" % (name, number, len(record), len(header)))
            row = {header[i]: record[i].strip() for i in range(len(header))}
            for c in optional:
                row.setdefault(c, "")
            row["_row"] = str(number)
            rows.append(row)
    return rows


def parse_number(text: str, where: str) -> Optional[float]:
    """Blank -> None. Accepts thousands separators and accounting negatives."""
    t = text.strip()
    if t == "":
        return None
    negative = t.startswith("(") and t.endswith(")")
    if negative:
        t = t[1:-1]
    t = t.replace(",", "").replace("$", "").replace("%", "").strip()
    try:
        value = float(t)
    except ValueError:
        raise ContractError("%s: '%s' is not a number (use blank for missing, NR or NA in the flag column)" % (where, text))
    if value != value or value in (float("inf"), float("-inf")):
        raise ContractError("%s: '%s' is not a finite number" % (where, text))
    return -value if negative else value


def canonical_hash(tables: Dict[str, List[Dict[str, str]]], extra: str = "") -> str:
    """Hash of parsed rows, so line endings and trailing blanks do not change it."""
    h = hashlib.sha256()
    for name in sorted(tables):
        h.update(name.encode("utf-8"))
        for row in tables[name]:
            keys = sorted(k for k in row if k != "_row")
            h.update(json.dumps([[k, row[k]] for k in keys], ensure_ascii=True, separators=(",", ":")).encode("utf-8"))
    h.update(extra.encode("utf-8"))
    return h.hexdigest()


# ---------------------------------------------------------------- embedding

def script_json(obj) -> str:
    """JSON that is safe inside a <script> block and identical on every run."""
    text = json.dumps(obj, sort_keys=True, ensure_ascii=True, separators=(",", ":"), allow_nan=False)
    return text.replace("</", "<\\/").replace("<!--", "<\\!--")


def html_escape(text: str) -> str:
    return (str(text).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;").replace("'", "&#39;"))


def slug(text: str) -> str:
    out = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return out or "x"
