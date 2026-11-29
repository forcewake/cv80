"""Offline checks for the macOS photo renderer and the JPEGs it produces."""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from cv80_cli import macos
from tests.raster import DecodedRaster, gray_png, write_png


@unittest.skipUnless(sys.platform == "darwin", "requires macOS ImageIO, Core Image and Vision")
class ImageFeatureTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tool = macos.native_tool("platform/image/prepare.swift")

    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.input = self.directory / "source.png"
        self.output = self.directory / "preview.jpg"
        self.profile = self.directory / "pack.json"
        self.link = "https://example.org/sun"

    def run_tool(self, *args, check=True):
        # Let unittest/CI show native diagnostics when a valid render unexpectedly fails.
        return subprocess.run([self.tool, *map(str, args)], stdout=subprocess.PIPE,
                              stderr=None if check else subprocess.PIPE, text=True, check=check)

    def photo(self, *options):
        self.run_tool(self.input, self.output, *options)
        return DecodedRaster(self.output)

    def sheet(self, kind, *args):
        self.run_tool("--sheet", kind, self.output, *args)
        self.assertLessEqual(self.output.stat().st_size, 1_153_433)
        raster = DecodedRaster(self.output)
        self.assertEqual((raster.width, raster.height), (1056, 1664))
        return raster

    def write_profile(self, shadows=(0, 0, 0), midtones=(0, 0, 0), highlights=(0, 0, 0),
                      cell="A1", saturation=None):
        data = {"version": 1, "name": "Test pack", "bw_cell": cell,
                "color": {"shadows": shadows, "midtones": midtones, "highlights": highlights}}
        if saturation is not None:
            data["saturation"] = saturation
        self.profile.write_text(json.dumps(data))

    def close_rgb(self, actual, expected, tolerance=3):
        self.assertLessEqual(max(abs(a - e) for a, e in zip(actual, expected)), tolerance,
                             f"{actual} differs from {expected}")

    def test_neutral_profile_and_explicit_framing_preserve_legacy_jpeg(self):
        gray_png(self.input, 84, 42, lambda x, y: (9 * x + 5 * y) % 256)
        self.write_profile()
        for mode in ("photo", "bw", "standard", "compare"):
            with self.subTest(mode=mode):
                self.run_tool(self.input, self.output, mode)
                expected = self.output.read_bytes()
                self.run_tool(self.input, self.output, "--preset", mode, "--focus", "0.5,0.5",
                              "--fit", "fill", "--profile", self.profile)
                self.assertEqual(self.output.read_bytes(), expected)

    def test_profile_anchors_and_smooth_interpolation(self):
        levels = (0, 64, 80, 128, 220, 255)
        gray_png(self.input, 180, 230, lambda x, y: levels[x // 30])
        # Match the image aspect to the output so all six stripe midpoints survive the crop.
        self.write_profile((20, -8, 4), (-12, 16, 0), (5, -20, 14))
        raster = self.photo("standard", "--fit", "contain", "--profile", self.profile)
        expected = [(0, 0, 0), (84, 56, 68), (95, 76, 83), (116, 144, 128),
                    (225, 200, 234), (255, 255, 255)]
        for i, rgb in enumerate(expected):
            self.close_rgb(raster.rgb((2 * i + 1) * raster.width // 12, raster.height // 2), rgb)
        self.write_profile(shadows=(33, 0, 0))
        self.assertNotEqual(self.run_tool(self.input, self.output, "--profile", self.profile,
                                          check=False).returncode, 0)

    def test_bw_cell_then_common_correction_and_untreated_compare_controls(self):
        gray_png(self.input, 42, 62, lambda x, y: 120)
        untinted = self.photo("bw").rgb(528, 832)[0]
        self.assertIn(untinted, range(112, 145))
        self.write_profile(cell="B2")
        self.close_rgb(self.photo("bw", "--profile", self.profile).rgb(528, 832),
                       (untinted + 4, untinted, untinted - 12))
        self.close_rgb(self.photo("standard", "--profile", self.profile).rgb(528, 832), (120,) * 3)
        self.write_profile((9, -12, 8), (9, -12, 8), (9, -12, 8), "B2")
        self.close_rgb(self.photo("bw", "--profile", self.profile).rgb(528, 832),
                       (untinted + 13, untinted - 12, untinted - 4))
        direct = self.photo("photo", "--profile", self.profile).rgb(200, 300)
        sheet = self.photo("compare", "--profile", self.profile)
        self.close_rgb(sheet.rgb(200, 300), (120,) * 3)
        self.close_rgb(sheet.rgb(200, 1132), direct)
        for panel in (0, 832):
            for x, gray in ((176, 48), (528, 128), (880, 255)):
                self.close_rgb(sheet.rgb(x, panel + 776), (gray,) * 3)

    def test_saturation_preserves_gray_and_bw_cell(self):
        color = (200, 64, 24)
        row = bytes(color) * 25 + bytes([128, 128, 128]) * 25
        write_png(self.input, 50, 70, 2, [row] * 70)
        self.write_profile(cell="B2", saturation=60)
        tuned = self.photo("standard", "--profile", self.profile)
        gray = round(0.2126 * color[0] + 0.7152 * color[1] + 0.0722 * color[2])
        expected = tuple(round(gray + (c - gray) * 0.60) for c in color)
        self.close_rgb(tuned.rgb(200, 800), expected)
        self.close_rgb(tuned.rgb(820, 800), (128, 128, 128))
        self.run_tool(self.input, self.output, "bw", "--profile", self.profile)
        corrected_bw = self.output.read_bytes()
        self.write_profile(cell="B2", saturation=140)
        self.run_tool(self.input, self.output, "bw", "--profile", self.profile)
        self.assertEqual(self.output.read_bytes(), corrected_bw)

    def test_edge_framing_and_contain(self):
        for portrait in (False, True):
            with self.subTest(portrait=portrait):
                w, h = (30, 120) if portrait else (120, 30)
                gray_png(self.input, w, h, lambda x, y: (25, 128, 220)[(y if portrait else x) // 40])
                for focus, expected in (("0,0", 25), ("1,1", 220)):
                    raster = self.photo("standard", "--focus", focus)
                    self.close_rgb(raster.rgb(raster.width // 2, raster.height // 2), (expected,) * 3)
                entire = self.photo("standard", "--fit", "contain")
                self.close_rgb(entire.rgb(10, 10), (255,) * 3)
                self.close_rgb(entire.rgb(entire.width // 2, entire.height // 2), (128,) * 3)

    def test_diptych_keeps_order_and_caption(self):
        gray_png(self.input, 20, 20, lambda x, y: 32)
        second = self.directory / "second.png"
        gray_png(second, 20, 20, lambda x, y: 188)
        sheet = self.sheet("diptych", self.input, second, "--preset", "standard", "--caption", "November 29")
        self.close_rgb(sheet.rgb(400, 400), (32,) * 3)
        self.close_rgb(sheet.rgb(400, 1150), (188,) * 3)
        ink = min(sheet.rgb(x, y)[0] for y in range(1520, 1630, 2) for x in range(36, 260, 2))
        self.assertLess(ink, 80)

    def decode_qr(self, fractions):
        # Give each proof slot its own region. Some detectors coalesce duplicate payloads.
        swift = """
import Foundation
import Vision
let args = CommandLine.arguments
let file = URL(fileURLWithPath: args[1])
let count = Int(args[2])!
for row in 0..<count {
    let r = VNDetectBarcodesRequest()
    r.symbologies = [.qr]
    r.regionOfInterest = CGRect(x: 0, y: Double(row) / Double(count), width: 1, height: 1 / Double(count))
    try VNImageRequestHandler(url: file).perform([r])
    print(r.results?.first?.payloadStringValue ?? "")
}
"""
        scan = subprocess.run(["xcrun", "swift", "-", self.output, str(fractions)], input=swift,
                              stdout=subprocess.PIPE, text=True, check=True)
        self.assertEqual(scan.stdout.splitlines(), [self.link] * fractions)

    def test_qr_photo_and_three_physical_sizes(self):
        gray_png(self.input, 20, 20, lambda x, y: 87)
        card = self.sheet("qr", self.input, "--url", self.link, "--caption", "Listen", "--preset", "standard")
        self.close_rgb(card.rgb(500, 500), (87,) * 3)
        self.decode_qr(1)
        proof = self.sheet("qr-test", "--url", self.link)
        self.decode_qr(3)
        # This payload has 25 modules per side and four extra white modules on each edge.
        for row, mm in enumerate((12, 16, 20)):
            width, height = mm * 1056 / 50, mm * 1664 / 76
            left, top = 694 - width / 2, (row + 0.5) * 1664 / 3 - height / 2
            def sample(x, y):
                return proof.rgb(round(left + x * width / 33), round(top + y * height / 33))
            self.close_rgb(sample(4.5, 4.5), (0,) * 3)
            self.close_rgb(sample(28.5, 4.5), (0,) * 3)
            self.close_rgb(sample(4.5, 28.5), (0,) * 3)
            for quiet in (0.5, 1.5, 2.5, 3.5):
                self.close_rgb(sample(quiet, 4.5), (255,) * 3)
                self.close_rgb(sample(4.5, quiet), (255,) * 3)
                self.close_rgb(sample(33 - quiet, 4.5), (255,) * 3)
                self.close_rgb(sample(4.5, 33 - quiet), (255,) * 3)
        dense = self.run_tool("--sheet", "qr-test", self.output, "--url", self.link + "x" * 170, check=False)
        self.assertNotEqual(dense.returncode, 0)
        self.assertIn("shorter URL", dense.stderr)
        refused = self.run_tool("--sheet", "qr-test", self.output, "--url", "file:///tmp/song", check=False)
        self.assertNotEqual(refused.returncode, 0)
