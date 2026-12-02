"""Reads a dashboard project: config.json, spec.json and the contract CSVs.

Everything here either returns clean, aligned data or raises ContractError with
a one-line fix. Nothing is dropped without being written to the run log.
"""
from __future__ import annotations

import json
import os
from typing import Dict, List, Optional

import common
from common import ContractError

UNITS = ("pct", "rate", "usd_m", "x", "bps", "count")
ROLES = ("subject", "peer", "gsib")
SIDES = ("asset", "funding", "income", "fte")
SCOPES = ("both", "consolidated")
FLAGS = ("", "NR", "NA", "F")
LAYOUTS = ("overview", "peer", "trend", "composition", "bridge", "checks", "custom")
CONTROLS = ("basis", "window", "gsib", "peer_set")
HOUSE_FUNCTIONS = ("rankBars", "trendLine", "bridge", "stack", "ratioStrip", "keyRatioTable", "checksTable")
DERIVED = {
    "nim": {"label": "Net interest margin", "unit": "rate"},
    "asset_yield": {"label": "Yield on earning assets", "unit": "rate"},
    "funding_cost": {"label": "Cost of total funding", "unit": "rate"},
    "nii": {"label": "Net interest income", "unit": "usd_m"},
    "earning_assets": {"label": "Average earning assets", "unit": "usd_m"},
}
AMOUNT_SCALE = {"usd": 1e-6, "usd_k": 1e-3, "usd_m": 1.0}
CONFIG_KEYS = {"data_path", "mapping_path", "output", "source", "synthetic", "amount_unit", "annualisation"}
SPEC_KEYS = {"mode", "topic", "as_of", "controls", "windows", "peer_sets", "include_ma_banks", "views", "allow"}
VIEW_KEYS = {
    "overview": {"id", "tab", "layout", "strip", "table"},
    "peer": {"id", "tab", "layout", "metrics"},
    "trend": {"id", "tab", "layout", "strip", "metrics"},
    "composition": {"id", "tab", "layout", "stack", "order"},
    "bridge": {"id", "tab", "layout", "scope", "mix_detail"},
    "checks": {"id", "tab", "layout"},
    "custom": {"id", "tab", "layout", "slots", "script"},
}
SLOT_KEYS = {"fn", "metric", "metrics", "stack", "order", "scope", "mix_detail"}


def _one_of(value, allowed, where: str):
    if value not in allowed:
        raise ContractError("%s: '%s' is not allowed; use one of: %s" % (where, value, ", ".join(str(a) for a in allowed)))
    return value


def _keys(obj: dict, allowed, where: str) -> None:
    if not isinstance(obj, dict):
        raise ContractError("%s must be an object in braces" % where)
    unknown = sorted(k for k in obj if k not in allowed)
    if unknown:
        raise ContractError("%s: unknown key(s) %s; allowed keys: %s" % (where, ", ".join(unknown), ", ".join(sorted(allowed))))


def _read_json(path: str, name: str) -> dict:
    if not os.path.isfile(path):
        raise ContractError("%s is missing (expected at %s)" % (name, path))
    try:
        return json.loads(common.read_text(path))
    except ValueError as exc:
        raise ContractError("%s is not valid JSON: %s" % (name, exc))


class Project:
    """A loaded, validated dashboard project."""

    def __init__(self, root: str, data_override: Optional[str] = None):
        self.root = os.path.abspath(root)
        self.runlog: List[str] = []
        self.skipped: List[dict] = []
        self.tables: Dict[str, List[dict]] = {}
        self.tokens = common.load_tokens()
        self._load_config(data_override)
        self._load_spec()
        self._load_entities()
        self._load_metrics()
        self._load_values_and_lines()
        self._validate_views()
        self.input_hash = common.canonical_hash(
            self.tables, extra=common.script_json({"spec": self.spec, "config": self.config_public}))

    # ------------------------------------------------------------ config and spec

    def log(self, message: str) -> None:
        self.runlog.append(message)

    def _load_config(self, data_override: Optional[str]) -> None:
        cfg = _read_json(os.path.join(self.root, "config.json"), "config.json")
        local = os.path.join(self.root, "config.local.json")
        if os.path.isfile(local):
            cfg.update(_read_json(local, "config.local.json"))
            self.log("config.local.json applied")
        _keys(cfg, CONFIG_KEYS, "config.json")
        cfg.setdefault("data_path", "data")
        cfg.setdefault("mapping_path", "data")
        cfg.setdefault("output", "dist/index.html")
        cfg.setdefault("source", "")
        cfg.setdefault("synthetic", False)
        cfg.setdefault("amount_unit", "usd_m")
        cfg.setdefault("annualisation", "actual/365")
        _one_of(cfg["amount_unit"], tuple(AMOUNT_SCALE), "config.json amount_unit")
        _one_of(cfg["annualisation"], ("actual/365", "periods"), "config.json annualisation")
        if not str(cfg["source"]).strip():
            raise ContractError("config.json: 'source' is empty; say where the data comes from (it is printed under every chart)")
        if data_override:
            cfg["data_path"] = data_override
            self.log("data path overridden on the command line")
        self.config = cfg
        self.data_dir = os.path.normpath(os.path.join(self.root, cfg["data_path"]))
        self.mapping_dir = os.path.normpath(os.path.join(self.root, cfg["mapping_path"]))
        self.output_path = os.path.normpath(os.path.join(self.root, cfg["output"]))
        # The data path itself never reaches the page or the hash: it differs by machine.
        self.config_public = {k: cfg[k] for k in ("source", "synthetic", "amount_unit", "annualisation")}
        self.scale = AMOUNT_SCALE[cfg["amount_unit"]]

    def _load_spec(self) -> None:
        spec = _read_json(os.path.join(self.root, "spec.json"), "spec.json")
        _keys(spec, SPEC_KEYS, "spec.json")
        spec.setdefault("mode", "live")
        _one_of(spec["mode"], ("live", "standalone"), "spec.json mode")
        if not str(spec.get("topic", "")).strip():
            raise ContractError("spec.json: 'topic' is required, for example \"Peer comparison\" or \"Net interest margin and funding mix\"")
        spec.setdefault("as_of", "latest")
        spec.setdefault("controls", [])
        spec.setdefault("windows", [8])
        spec.setdefault("peer_sets", [])
        spec.setdefault("include_ma_banks", False)
        spec.setdefault("allow", [])
        limit = self.tokens["limits"]["max_controls"]
        if not isinstance(spec["controls"], list) or len(spec["controls"]) > limit:
            raise ContractError("spec.json controls: at most %d page controls, chosen from: %s" % (limit, ", ".join(CONTROLS)))
        for c in spec["controls"]:
            _one_of(c, CONTROLS, "spec.json controls")
        if len(set(spec["controls"])) != len(spec["controls"]):
            raise ContractError("spec.json controls: each control may be listed once")
        if (not isinstance(spec["windows"], list) or not spec["windows"]
                or any((not isinstance(w, int)) or isinstance(w, bool) or w < 1 for w in spec["windows"])):
            raise ContractError("spec.json windows: a list of period counts, for example [8, 12, 20]")
        if len(spec["windows"]) > 4:
            raise ContractError("spec.json windows: at most four period options")
        if len(spec["windows"]) > 1 and "window" not in spec["controls"]:
            raise ContractError("spec.json: several windows need \"window\" in controls, or keep one window")
        if not isinstance(spec["allow"], list) or any(not isinstance(a, str) for a in spec["allow"]):
            raise ContractError("spec.json allow: a list of anti-pattern ids, for example [\"AP11\"]")
        if not isinstance(spec.get("views"), list) or not spec["views"]:
            raise ContractError("spec.json: 'views' is required: a list with at least one view")
        if not isinstance(spec["include_ma_banks"], bool):
            raise ContractError("spec.json include_ma_banks: true or false")
        self.spec = spec

    # ------------------------------------------------------------ mapping files

    def _load_entities(self) -> None:
        rows = common.read_csv(os.path.join(self.mapping_dir, "entities.csv"),
                               ["entity", "label", "role"], ["sets", "break_periods"])
        self.tables["entities"] = rows
        self.entities: List[dict] = []
        seen = set()
        for r in rows:
            where = "entities.csv line %s" % r["_row"]
            if not r["entity"] or not r["label"]:
                raise ContractError("%s: entity and label are both required" % where)
            if r["entity"] in seen:
                raise ContractError("%s: entity '%s' is listed twice" % (where, r["entity"]))
            seen.add(r["entity"])
            _one_of(r["role"], ROLES, where + " role")
            breaks = [b.strip() for b in r["break_periods"].split(";") if b.strip()]
            for b in breaks:
                common.parse_period(b)
            sets = [s.strip() for s in r["sets"].split(";") if s.strip()]
            self.entities.append({"id": r["entity"], "label": r["label"], "role": r["role"], "sets": sets, "breaks": breaks})
        subjects = [e for e in self.entities if e["role"] == "subject"]
        if len(subjects) != 1:
            raise ContractError("entities.csv: exactly one row must have role 'subject' (found %d)" % len(subjects))
        self.subject = subjects[0]
        self.peers = [e for e in self.entities if e["role"] == "peer"]
        self.gsibs = [e for e in self.entities if e["role"] == "gsib"]
        self.entity_by_id = {e["id"]: e for e in self.entities}
        named_sets = sorted({s for e in self.peers for s in e["sets"]})
        self.peer_sets: Dict[str, List[str]] = {"peers": [e["id"] for e in self.peers]}
        for s in named_sets:
            if s == "peers":
                raise ContractError("entities.csv: the set name 'peers' is reserved for all peers")
            self.peer_sets[s] = [e["id"] for e in self.peers if s in e["sets"]]
        for s in self.spec["peer_sets"]:
            if s not in self.peer_sets:
                raise ContractError("spec.json peer_sets: '%s' is not a set in entities.csv (sets found: %s)"
                                    % (s, ", ".join(sorted(self.peer_sets))))
        if "peer_set" in self.spec["controls"] and len(self.spec["peer_sets"]) < 2:
            raise ContractError("spec.json: the peer_set control needs at least two names in peer_sets")
        if "gsib" in self.spec["controls"] and not self.gsibs:
            raise ContractError("spec.json: the gsib control needs at least one entity with role 'gsib' in entities.csv")
        self.log("entities.csv: 1 subject, %d peers, %d GSIBs" % (len(self.peers), len(self.gsibs)))

    def _load_metrics(self) -> None:
        path = os.path.join(self.mapping_dir, "metrics.csv")
        self.metrics: Dict[str, dict] = {}
        if not os.path.isfile(path):
            self.tables["metrics"] = []
            return
        rows = common.read_csv(path, ["metric", "label", "unit"],
                               ["basis", "pair", "parent", "amount", "rank_from", "order"])
        self.tables["metrics"] = rows
        for r in rows:
            where = "metrics.csv line %s" % r["_row"]
            mid = r["metric"]
            if not mid or not r["label"]:
                raise ContractError("%s: metric and label are both required" % where)
            if mid in self.metrics:
                raise ContractError("%s: metric '%s' is listed twice" % (where, mid))
            if mid in DERIVED:
                raise ContractError("%s: '%s' is a reserved name (computed from lines.csv); rename this metric" % (where, mid))
            _one_of(r["unit"], UNITS, where + " unit")
            _one_of(r["basis"], ("", "fte", "reported"), where + " basis")
            _one_of(r["rank_from"], ("", "highest", "lowest"), where + " rank_from")
            order = common.parse_number(r["order"], where + " order")
            self.metrics[mid] = {"id": mid, "label": r["label"], "unit": r["unit"], "basis": r["basis"],
                                 "pair": r["pair"], "parent": r["parent"], "amount": r["amount"],
                                 "rank_from": r["rank_from"] or "highest", "order": order if order is not None else 0.0,
                                 "row": int(r["_row"])}
        for m in self.metrics.values():
            where = "metrics.csv line %d" % m["row"]
            for key in ("pair", "parent", "amount"):
                if m[key] and m[key] not in self.metrics:
                    raise ContractError("%s: %s '%s' is not a metric in this file" % (where, key, m[key]))
            if m["pair"]:
                other = self.metrics[m["pair"]]
                if not m["basis"] or not other["basis"] or m["basis"] == other["basis"]:
                    raise ContractError("%s: a pair links one 'fte' metric to one 'reported' metric" % where)
                if other["pair"] != m["id"]:
                    raise ContractError("%s: pair must point both ways (%s and %s)" % (where, m["id"], other["id"]))
            if m["parent"] and (m["unit"] != "usd_m" or self.metrics[m["parent"]]["unit"] != "usd_m"):
                raise ContractError("%s: a parent links one $ component to its $ total (unit usd_m for both)" % where)
            if m["amount"] and self.metrics[m["amount"]]["unit"] != "usd_m":
                raise ContractError("%s: amount must name a $ metric (unit usd_m)" % where)
        self.log("metrics.csv: %d metrics" % len(self.metrics))

    # ------------------------------------------------------------ data files

    def _load_values_and_lines(self) -> None:
        vpath = os.path.join(self.data_dir, "values.csv")
        lpath = os.path.join(self.data_dir, "lines.csv")
        vrows = common.read_csv(vpath, ["period", "entity", "metric", "value"], ["flag"]) if os.path.isfile(vpath) else []
        lrows = common.read_csv(lpath, ["period", "line", "balance", "income"]) if os.path.isfile(lpath) else []
        # A file with a header and no rows (the scaffold's template) counts as absent.
        has_values, has_lines = bool(vrows), bool(lrows)
        if not has_values and not has_lines:
            raise ContractError("no data rows: fill values.csv (peer panels) or lines.csv (margin, funding, bridge) in %s" % self.data_dir)
        self.tables["values"], self.tables["lines"] = vrows, lrows
        if has_values and not self.metrics:
            raise ContractError("values.csv needs metrics.csv in %s" % self.mapping_dir)

        kinds = set()
        idx = set()
        for name, rows in (("values.csv", vrows), ("lines.csv", lrows)):
            for r in rows:
                try:
                    kind = common.parse_period(r["period"])[0]
                except ContractError as exc:
                    raise ContractError("%s line %s: %s" % (name, r["_row"], exc))
                kinds.add(kind)
                idx.add(common.period_index(r["period"]))
        if not idx:
            raise ContractError("the data files have a header but no rows")
        if len(kinds) != 1:
            raise ContractError("periods mix quarters and months; use one frequency for the whole dashboard")
        self.kind = kinds.pop()
        lo, hi = min(idx), max(idx)
        gaps = [common.period_from_index(self.kind, i) for i in range(lo, hi + 1) if i not in idx]
        if gaps:
            raise ContractError("periods are not continuous; missing: %s" % ", ".join(gaps[:8]))
        all_periods = [common.period_from_index(self.kind, i) for i in range(lo, hi + 1)]
        pos = {p: i for i, p in enumerate(all_periods)}
        n = len(all_periods)

        # ---- values
        self.values: Dict[str, Dict[str, List[Optional[float]]]] = {}
        self.flags: Dict[str, Dict[str, Dict[str, str]]] = {}
        seen = {}
        for r in vrows:
            where = "values.csv line %s" % r["_row"]
            if r["entity"] not in self.entity_by_id:
                raise ContractError("%s: entity '%s' is not in entities.csv; add it there or remove the row" % (where, r["entity"]))
            if r["metric"] not in self.metrics:
                raise ContractError("%s: metric '%s' is not in metrics.csv; add it there or remove the row" % (where, r["metric"]))
            key = (r["period"], r["entity"], r["metric"])
            if key in seen:
                raise ContractError("%s: duplicate of line %s (%s, %s, %s); keep one" % (where, seen[key], key[0], key[1], key[2]))
            seen[key] = r["_row"]
            flag = _one_of(r["flag"].upper(), FLAGS, where + " flag")
            value = common.parse_number(r["value"], where + " value")
            if flag in ("NR", "NA") and value is not None:
                raise ContractError("%s: a row flagged %s must have a blank value" % (where, flag))
            metric = self.metrics[r["metric"]]
            if value is not None and metric["unit"] == "usd_m":
                value *= self.scale
            series = self.values.setdefault(r["metric"], {}).setdefault(r["entity"], [None] * n)
            series[pos[r["period"]]] = value
            if flag:
                self.flags.setdefault(r["metric"], {}).setdefault(r["entity"], {})[r["period"]] = flag
        if vrows:
            self.log("values.csv: %d rows, %s to %s" % (len(vrows), all_periods[0], all_periods[-1]))

        # ---- lines
        self.lines: List[dict] = []
        self.reported: Dict[str, List[Optional[float]]] = {}
        if has_lines:
            mrows = common.read_csv(os.path.join(self.mapping_dir, "line_map.csv"),
                                    ["line", "label", "side", "tier", "order", "scope"], ["tier_label"])
            self.tables["line_map"] = mrows
            line_map = {}
            for r in mrows:
                where = "line_map.csv line %s" % r["_row"]
                if r["line"] in line_map:
                    raise ContractError("%s: line '%s' is listed twice" % (where, r["line"]))
                _one_of(r["side"], SIDES, where + " side")
                _one_of(r["scope"], SCOPES, where + " scope")
                if r["side"] in ("asset", "funding") and not r["tier"]:
                    raise ContractError("%s: an asset or funding line needs a tier" % where)
                order = common.parse_number(r["order"], where + " order")
                line_map[r["line"]] = {"id": r["line"], "label": r["label"] or r["line"], "side": r["side"],
                                       "tier": r["tier"], "tier_label": r["tier_label"] or r["tier"].replace("_", " ").capitalize(),
                                       "order": order if order is not None else 0.0, "scope": r["scope"],
                                       "balance": [0.0] * n, "income": [0.0] * n, "rows": 0, "row": int(r["_row"])}
            seen_l = {}
            for r in lrows:
                where = "lines.csv line %s" % r["_row"]
                if r["line"] not in line_map:
                    raise ContractError("%s: line '%s' is not in line_map.csv; add it there with its side and tier" % (where, r["line"]))
                key = (r["period"], r["line"])
                if key in seen_l:
                    raise ContractError("%s: duplicate of line %s (%s, %s); keep one" % (where, seen_l[key], key[0], key[1]))
                seen_l[key] = r["_row"]
                ln = line_map[r["line"]]
                bal = common.parse_number(r["balance"], where + " balance")
                inc = common.parse_number(r["income"], where + " income")
                if ln["side"] in ("income", "fte") and bal not in (None, 0.0):
                    raise ContractError("%s: '%s' is an income-only line (side %s); leave its balance blank" % (where, r["line"], ln["side"]))
                ln["balance"][pos[r["period"]]] = (bal or 0.0) * self.scale
                ln["income"][pos[r["period"]]] = (inc or 0.0) * self.scale
                ln["rows"] += 1
            for ln in line_map.values():
                if ln["rows"] == 0:
                    self.skipped.append({"what": "line_map.csv line %d" % ln["row"], "item": ln["label"],
                                         "reason": "mapped line has no rows in lines.csv"})
                    self.log("SKIP mapped line with no rows: %s" % ln["id"])
                else:
                    self.lines.append(ln)
            self.lines.sort(key=lambda x: (x["order"], x["id"]))
            self.log("lines.csv: %d rows, %d lines" % (len(lrows), len(self.lines)))
            rpath = os.path.join(self.data_dir, "reported.csv")
            if os.path.isfile(rpath):
                rrows = common.read_csv(rpath, ["period", "scope", "basis", "measure", "value"])
                self.tables["reported"] = rrows
                for r in rrows:
                    where = "reported.csv line %s" % r["_row"]
                    _one_of(r["scope"], ("consolidated", "standalone"), where + " scope")
                    _one_of(r["basis"], ("fte", "reported"), where + " basis")
                    _one_of(r["measure"], ("nii", "base"), where + " measure (give $ totals, not a rounded ratio)")
                    if r["period"] not in pos:
                        raise ContractError("%s: period %s is outside the data" % (where, r["period"]))
                    value = common.parse_number(r["value"], where + " value")
                    key = "%s|%s|%s" % (r["scope"], r["basis"], r["measure"])
                    series = self.reported.setdefault(key, [None] * n)
                    if series[pos[r["period"]]] is not None:
                        raise ContractError("%s: duplicate reported total for %s" % (where, key))
                    series[pos[r["period"]]] = None if value is None else value * self.scale
                self.log("reported.csv: %d rows" % len(rrows))

        # ---- as-of and forecast
        def actual_until() -> int:
            last = -1
            subj = self.subject["id"]
            for mid, per_entity in self.values.items():
                series = per_entity.get(subj)
                if not series:
                    continue
                fl = self.flags.get(mid, {}).get(subj, {})
                for t in range(n - 1, -1, -1):
                    if series[t] is not None and fl.get(all_periods[t]) != "F":
                        last = max(last, t)
                        break
            if self.lines:
                last = max(last, n - 1)
            return last

        if self.spec["as_of"] == "latest":
            as_of_i = actual_until()
            if as_of_i < 0:
                raise ContractError("the subject has no values; check entities.csv and values.csv")
        else:
            if self.spec["as_of"] not in pos:
                raise ContractError("spec.json as_of: '%s' is not a period in the data (%s to %s)"
                                    % (self.spec["as_of"], all_periods[0], all_periods[-1]))
            as_of_i = pos[self.spec["as_of"]]
        self.periods = all_periods
        self.n = n
        self.as_of_i = as_of_i
        self.as_of = all_periods[as_of_i]
        longest = max(self.spec["windows"])
        if as_of_i - longest + 1 < 0:
            raise ContractError("spec.json windows: %s need history back to %s; the data starts at %s"
                                % (common.period_word(self.kind, longest),
                                   common.period_from_index(self.kind, common.period_index(self.as_of) - longest + 1),
                                   all_periods[0]))
        for e in self.entities:
            for b in e["breaks"]:
                if common.parse_period(b)[0] != self.kind:
                    raise ContractError("entities.csv: break period '%s' for %s does not match the data frequency" % (b, e["id"]))
        self.has_lines = bool(self.lines)
        self.has_fte = any(ln["side"] == "fte" for ln in self.lines)
        self.has_consolidated = any(ln["scope"] == "consolidated" for ln in self.lines)

    # ------------------------------------------------------------ views

    def metric_exists(self, mid: str) -> bool:
        return mid in self.metrics or (self.has_lines and mid in DERIVED)

    def _need_metric(self, mid, where: str) -> None:
        if not isinstance(mid, str) or not self.metric_exists(mid):
            known = sorted(self.metrics) + (sorted(DERIVED) if self.has_lines else [])
            raise ContractError("%s: '%s' is not a metric; known ids: %s" % (where, mid, ", ".join(known) or "(none)"))

    def _metric_list(self, value, where: str, minimum: int, maximum: int) -> None:
        if not isinstance(value, list) or not (minimum <= len(value) <= maximum):
            raise ContractError("%s: a list of %d to %d metric ids" % (where, minimum, maximum))
        for mid in value:
            self._need_metric(mid, where)

    def _validate_views(self) -> None:
        limits = self.tokens["limits"]
        ids = set()
        for i, view in enumerate(self.spec["views"]):
            where = "spec.json views[%d]" % i
            if not isinstance(view, dict):
                raise ContractError("%s must be an object in braces" % where)
            layout = _one_of(view.get("layout"), LAYOUTS, where + " layout")
            _keys(view, VIEW_KEYS[layout], where)
            for key in ("id", "tab"):
                if not isinstance(view.get(key), str) or not view[key].strip():
                    raise ContractError("%s: '%s' is required" % (where, key))
            if common.slug(view["id"]) != view["id"]:
                raise ContractError("%s id: use lower-case letters, digits and hyphens (got '%s')" % (where, view["id"]))
            if view["id"] in ids:
                raise ContractError("%s: view id '%s' is used twice" % (where, view["id"]))
            ids.add(view["id"])
            if "strip" in view:
                self._metric_list(view["strip"], where + " strip", 1, limits["max_strip"])
            if layout == "overview":
                if "strip" not in view or "table" not in view:
                    raise ContractError("%s: an overview view needs 'strip' (up to %d metrics) and 'table' (metrics)"
                                        % (where, limits["max_strip"]))
                self._metric_list(view["table"], where + " table", 1, 16)
            elif layout in ("peer", "trend"):
                self._metric_list(view.get("metrics"), where + " metrics", 1, 4)
                if layout == "peer":
                    for mid in view["metrics"]:
                        if mid not in self.metrics:
                            raise ContractError("%s: '%s' has no peer data; a peer view needs metrics from metrics.csv" % (where, mid))
            elif layout == "composition":
                self._check_stack(view, where)
            elif layout == "bridge":
                self._check_bridge(view, where)
            elif layout == "custom":
                slots = view.get("slots")
                if not isinstance(slots, list) or not (1 <= len(slots) <= 4):
                    raise ContractError("%s slots: a list of one to four house calls" % where)
                for j, slot in enumerate(slots):
                    sw = "%s slots[%d]" % (where, j)
                    _keys(slot, SLOT_KEYS, sw)
                    fn = _one_of(slot.get("fn"), HOUSE_FUNCTIONS[:6], sw + " fn")
                    if fn in ("rankBars", "trendLine"):
                        self._need_metric(slot.get("metric"), sw + " metric")
                        if fn == "rankBars" and slot["metric"] not in self.metrics:
                            raise ContractError("%s: rankBars needs a metric from metrics.csv" % sw)
                    elif fn in ("ratioStrip", "keyRatioTable"):
                        top = limits["max_strip"] if fn == "ratioStrip" else 16
                        self._metric_list(slot.get("metrics"), sw + " metrics", 1, top)
                    elif fn == "stack":
                        self._check_stack(slot, sw)
                    elif fn == "bridge":
                        self._check_bridge(slot, sw)
                if "script" in view:
                    path = os.path.join(self.root, str(view["script"]))
                    if not os.path.isfile(path):
                        raise ContractError("%s script: file not found at %s" % (where, path))
        if "checks" not in [v["layout"] for v in self.spec["views"]]:
            self.spec["views"].append({"id": "checks", "tab": "Data checks", "layout": "checks"})
            self.log("Data checks view appended (every build has one)")

    def _check_stack(self, obj: dict, where: str) -> None:
        stack = obj.get("stack")
        _one_of(obj.get("order", "ordered"), ("ordered", "unordered"), where + " order")
        if stack == "funding":
            if not self.has_lines:
                raise ContractError("%s: the 'funding' stack needs lines.csv and line_map.csv" % where)
            return
        if stack not in self.metrics:
            raise ContractError("%s stack: use \"funding\" or the id of a $ total in metrics.csv that other metrics name as parent" % where)
        children = [m for m in self.metrics.values() if m["parent"] == stack]
        if not children:
            raise ContractError("%s stack: no metric names '%s' as its parent in metrics.csv" % (where, stack))
        cap = self.tokens["limits"]["max_stack_tiers"]
        if len(children) > cap:
            raise ContractError("%s stack: %d components; at most %d bands. Group the smallest into one metric" % (where, len(children), cap))

    def _check_bridge(self, obj: dict, where: str) -> None:
        if not self.has_lines:
            raise ContractError("%s: a bridge needs lines.csv and line_map.csv" % where)
        _one_of(obj.get("mix_detail", "tier"), ("tier", "side"), where + " mix_detail")
        scope = _one_of(obj.get("scope", "headline"), ("headline", "consolidated", "standalone"), where + " scope")
        if scope == "consolidated" and not self.has_consolidated:
            raise ContractError("%s scope: no line in line_map.csv has scope 'consolidated'" % where)
