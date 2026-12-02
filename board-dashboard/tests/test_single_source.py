"""Proves assets/tokens.json is the only place a colour, font or size is written.

Scans every tracked text file except: the token file itself, the vendored
library, the lint's deny-list (the words it searches for), the deliberately bad
example, test fixtures, built outputs, and the two decision records that quote
evidence (PLAN.md, docs/DESIGN_NOTES.md).
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "scripts"))

EXCLUDED_FILES = {"assets/tokens.json", "assets/lint-denylist.json", "assets/integrity.json", "PLAN.md", "docs/DESIGN_NOTES.md"}
EXCLUDED_DIRS = ("assets/vendor/", "examples/_bad/", "tests/fixtures/", ".git/")
EXCLUDED_PARTS = ("/dist/", "/screenshots/", "/__pycache__/")
TEXT_EXT = {".py", ".js", ".html", ".json", ".md", ".csv", ".cmd", ".txt", ".css", ""}
CODE_EXT = {".py", ".js", ".html", ".css"}

with open(os.path.join(ROOT, "assets", "lint-denylist.json"), "r", encoding="utf-8") as _f:
    DENY = json.load(_f)

HEX = re.compile(r"(?<![&\w])#(?:[0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})\b")
FUNC = re.compile(r"\b(?:rgb|rgba|hsl|hsla|oklch|oklab|lab|lch)\s*\(")
UNIT = re.compile(r"(?<![\w.#-])\d+(?:\.\d+)?\s?(?:px|pt|rem|em|vh|vw)\b")
FONT = re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(re.escape(n) for n in DENY["font_names"]))
NAMED = re.compile(r"""(?:["'](?:%s)["']|:\s*(?:%s)\s*[;}])""" % ("|".join(DENY["colour_names"]), "|".join(DENY["colour_names"])))
# In house.js every size comes from tokens, so the only numerals allowed are these.
JS_ALLOWED_NUMBERS = {"0", "1", "2", "100"}
JS_NUMBER = re.compile(r"(?<![\w.$])\d+(?:\.\d+)?(?![\w.])")
JS_EXEMPT = re.compile(r"/\* bd:bytes-begin \*/.*?/\* bd:bytes-end \*/", re.S)
JS_STRING_OR_COMMENT = re.compile(r"""//[^\n]*|/\*.*?\*/|'(?:\\.|[^'\\])*'|"(?:\\.|[^"\\])*\"""", re.S)


def tracked_files():
    try:
        out = subprocess.run(["git", "-C", ROOT, "ls-files", "--cached", "--others", "--exclude-standard"],
                             stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True).stdout.decode("utf-8")
        files = [line for line in out.splitlines() if line]
    except (OSError, subprocess.CalledProcessError):
        files = []
        for base, _dirs, names in os.walk(ROOT):
            for name in names:
                files.append(os.path.relpath(os.path.join(base, name), ROOT).replace(os.sep, "/"))
    keep = []
    for rel in sorted(files):
        if rel in EXCLUDED_FILES or rel.startswith(EXCLUDED_DIRS) or any(p in "/" + rel for p in EXCLUDED_PARTS):
            continue
        if os.path.splitext(rel)[1].lower() not in TEXT_EXT:
            continue
        if os.path.isfile(os.path.join(ROOT, rel)):
            keep.append(rel)
    return keep


def scan_text(rel, text):
    """Return a list of (line number, kind, excerpt) for style literals in one file."""
    hits = []
    code = os.path.splitext(rel)[1].lower() in CODE_EXT
    for number, line in enumerate(text.splitlines(), start=1):
        for kind, pattern in (("hex colour", HEX), ("colour function", FUNC), ("size with unit", UNIT), ("font name", FONT)):
            m = pattern.search(line)
            if m:
                hits.append((number, kind, m.group(0)))
        if code:
            m = NAMED.search(line)
            if m:
                hits.append((number, "named colour", m.group(0)))
    if rel == "assets/house.js":
        body = JS_EXEMPT.sub("", text)
        body = JS_STRING_OR_COMMENT.sub(lambda m: "\n" * m.group(0).count("\n"), body)
        for number, line in enumerate(body.splitlines(), start=1):
            for m in JS_NUMBER.finditer(line):
                if m.group(0) not in JS_ALLOWED_NUMBERS:
                    hits.append((number, "numeral in house.js", m.group(0)))
    return hits


def scan_repo():
    problems = []
    for rel in tracked_files():
        with open(os.path.join(ROOT, rel), "r", encoding="utf-8", errors="replace") as f:
            text = f.read()
        for number, kind, excerpt in scan_text(rel, text):
            problems.append("%s:%d: %s: %s" % (rel, number, kind, excerpt))
    return problems


class SingleSource(unittest.TestCase):
    def test_no_style_literal_outside_tokens(self):
        problems = scan_repo()
        self.assertEqual(problems, [], "\n" + "\n".join(problems[:40]))

    def test_the_scan_fires(self):
        # Mutation check: each planted literal must be caught, or the test above proves nothing.
        with open(os.path.join(ROOT, "tests", "fixtures", "planted_literals.json"), "r", encoding="utf-8") as f:
            planted = json.load(f)
        for rel, lines in planted["must_catch"].items():
            for line in lines:
                self.assertTrue(scan_text(rel, line), "not caught in %s: %s" % (rel, line))
        for rel, lines in planted["must_allow"].items():
            for line in lines:
                self.assertEqual(scan_text(rel, line), [], "false alarm in %s: %s" % (rel, line))

    def test_no_real_institution_names(self):
        names = re.compile(r"(?<![\w-])(?:%s)(?![\w-])" % "|".join(re.escape(n) for n in DENY["real_institution_names"]))
        problems = []
        for rel in tracked_files():
            with open(os.path.join(ROOT, rel), "r", encoding="utf-8", errors="replace") as f:
                for number, line in enumerate(f, start=1):
                    m = names.search(line)
                    if m:
                        problems.append("%s:%d: %s" % (rel, number, m.group(0)))
        # Built outputs and data are scanned too: synthetic names only.
        for base in ("examples/peer", "examples/nim-story"):
            for sub in ("data", "dist"):
                folder = os.path.join(ROOT, base, sub)
                if not os.path.isdir(folder):
                    continue
                for name in sorted(os.listdir(folder)):
                    if name.endswith((".csv", ".json")):
                        with open(os.path.join(folder, name), "r", encoding="utf-8", errors="replace") as f:
                            for number, line in enumerate(f, start=1):
                                m = names.search(line)
                                if m:
                                    problems.append("%s/%s/%s:%d: %s" % (base, sub, name, number, m.group(0)))
        self.assertEqual(problems, [], "\n" + "\n".join(problems[:40]))


if __name__ == "__main__":
    unittest.main()
