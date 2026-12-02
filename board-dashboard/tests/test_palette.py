"""Re-validates the palette in assets/tokens.json every time the tests run.

Method (see docs/DESIGN_NOTES.md): WCAG 2.2 contrast ratio; colour-vision
simulation by Machado, Oliveira and Fernandes (2009) at full severity; distance
as Euclidean distance in OKLab times one hundred. Gates: simulated distance at
least 8 (6 where a second cue such as a dash pattern exists), normal-vision
distance at least 15, marks at least 3:1 and text at least 4.5:1 on the ground.
"""
from __future__ import annotations

import itertools
import math
import os
import re
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "scripts"))

import common  # noqa: E402

MACHADO = {
    "protan": [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
    "deutan": [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.011820, 0.042940, 0.968881]],
}
CVD_TARGET, CVD_FLOOR, NORMAL_FLOOR = 8.0, 6.0, 15.0
TEXT_MIN, MARK_MIN, RAMP_LIGHT_MIN = 4.5, 3.0, 2.0
BAND_L = (0.43, 0.77)
CHROMA_MIN = 0.10
RAMP_STEP_MIN = 0.06


def channels(hexcode):
    h = hexcode.lstrip("#")
    return [int(h[i:i + 2], 16) / 255.0 for i in (0, 2, 4)]


def linear(hexcode):
    return [c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4 for c in channels(hexcode)]


def luminance(hexcode):
    r, g, b = linear(hexcode)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast(a, b):
    hi, lo = sorted([luminance(a), luminance(b)], reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def to_ok(rgb_linear):
    r, g, b = rgb_linear
    l = (0.4122214708 * r + 0.5363325363 * g + 0.0514459929 * b) ** (1.0 / 3.0)
    m = (0.2119034982 * r + 0.6806995451 * g + 0.1073969566 * b) ** (1.0 / 3.0)
    s = (0.0883024619 * r + 0.2817188376 * g + 0.6299787005 * b) ** (1.0 / 3.0)
    return [0.2104542553 * l + 0.7936177850 * m - 0.0040720468 * s,
            1.9779984951 * l - 2.4285922050 * m + 0.4505937099 * s,
            0.0259040371 * l + 0.7827717662 * m - 0.8086757660 * s]


def simulate(hexcode, kind):
    r, g, b = linear(hexcode)
    m = MACHADO[kind]
    return [min(1.0, max(0.0, m[i][0] * r + m[i][1] * g + m[i][2] * b)) for i in range(3)]


def distance(a, b, kind=None):
    la = to_ok(simulate(a, kind) if kind else linear(a))
    lb = to_ok(simulate(b, kind) if kind else linear(b))
    return 100.0 * math.sqrt(sum((x - y) ** 2 for x, y in zip(la, lb)))


def cvd_distance(a, b):
    return min(distance(a, b, "protan"), distance(a, b, "deutan"))


def to_polar(hexcode):
    L, a, b = to_ok(linear(hexcode))
    return L, math.hypot(a, b), math.degrees(math.atan2(b, a)) % 360.0


class Palette(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.t = common.load_tokens()
        cls.c = cls.t["color"]

    def test_every_colour_is_six_digit_hex(self):
        for value in common.token_colours(self.t):
            self.assertTrue(re.match(r"^#[0-9A-F]{6}$", value), value)

    def test_text_contrast(self):
        for name in ("ink", "text2"):
            self.assertGreaterEqual(contrast(self.c[name], self.c["ground"]), TEXT_MIN, name)

    def test_mark_contrast(self):
        marks = ["subject", "increase", "decrease", "gsib", "median", "total", "fail", "second"]
        for name in marks:
            self.assertGreaterEqual(contrast(self.c[name], self.c["ground"]), MARK_MIN, name)
        for value in self.c["categorical"]:
            self.assertGreaterEqual(contrast(value, self.c["ground"]), MARK_MIN, value)

    def test_subject_stands_out_from_peers_without_colour(self):
        self.assertGreaterEqual(contrast(self.c["subject"], self.c["peer"]), MARK_MIN)

    def test_increase_decrease_pair(self):
        a, b = self.c["increase"], self.c["decrease"]
        self.assertGreaterEqual(cvd_distance(a, b), CVD_TARGET)
        self.assertGreaterEqual(distance(a, b), NORMAL_FLOOR)

    def test_role_lines_separate(self):
        # Subject (solid), peer median (dashed) and GSIB median (dotted) share a chart.
        # Each pair also differs by dash pattern, so the floor applies; gold against
        # the two blues must clear the full target.
        for a, b, gate in (("subject", "gsib", CVD_TARGET), ("median", "gsib", CVD_TARGET), ("subject", "median", CVD_FLOOR)):
            self.assertGreaterEqual(cvd_distance(self.c[a], self.c[b]), gate, "%s vs %s" % (a, b))
            self.assertGreaterEqual(distance(self.c[a], self.c[b]), NORMAL_FLOOR, "%s vs %s" % (a, b))

    def test_categorical_set(self):
        cats = self.c["categorical"]
        self.assertEqual(len(cats), self.t["limits"]["max_series"])
        self.assertEqual(cats[0], self.c["subject"])
        for value in cats:
            L, C, _ = to_polar(value)
            self.assertTrue(BAND_L[0] <= L <= BAND_L[1], "%s lightness %.3f" % (value, L))
            self.assertGreaterEqual(C, CHROMA_MIN, value)
        for a, b in itertools.combinations(cats, 2):
            self.assertGreaterEqual(cvd_distance(a, b), CVD_TARGET, "%s vs %s" % (a, b))
            self.assertGreaterEqual(distance(a, b), NORMAL_FLOOR, "%s vs %s" % (a, b))

    def test_categorical_avoids_the_decrease_hue(self):
        # A series must never be mistaken for a signed variance.
        _, _, dec_h = to_polar(self.c["decrease"])
        for value in self.c["categorical"]:
            _, _, h = to_polar(value)
            gap = min(abs(h - dec_h), 360.0 - abs(h - dec_h))
            self.assertGreater(gap, 20.0, value)

    def test_ordinal_ramp(self):
        ramp = self.c["ramp"]
        Ls = [to_polar(v)[0] for v in ramp]
        for lighter, darker in zip(Ls, Ls[1:]):
            self.assertGreaterEqual(lighter - darker, RAMP_STEP_MIN)
        hues = [to_polar(v)[2] for v in ramp]
        self.assertLess(max(hues) - min(hues), 15.0)
        self.assertGreaterEqual(contrast(ramp[0], self.c["ground"]), RAMP_LIGHT_MIN)

    def test_type_scale_respects_the_floor(self):
        floor = self.t["limits"]["min_text_px"]
        for name in ("page_title", "view_title", "panel_title", "body", "chart", "small", "strip_figure"):
            self.assertGreaterEqual(self.t["type"][name], floor, name)
        # Exported at the slide size, the smallest text is still at least eight points.
        px_per_pt = self.t["export"]["css_px_per_inch"] / 72.0
        self.assertGreaterEqual(self.t["type"]["small"] / px_per_pt, 8.0)

    def test_export_sizes(self):
        e = self.t["export"]
        full = e["sizes"]["full"]
        half = e["sizes"]["half"]
        px = e["css_px_per_inch"] * e["scale"]
        self.assertEqual((full["w_in"] * px, full["h_in"] * px), (2304.0, 1056.0))
        self.assertEqual((half["w_in"] * px, half["h_in"] * px), (1152.0, 864.0))


if __name__ == "__main__":
    unittest.main()
