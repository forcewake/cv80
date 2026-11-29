"""Photo presets, framing and prepared-byte preservation on macOS."""

import io
import random
import subprocess
import sys
import unittest
from contextlib import nullcontext, redirect_stderr
from unittest.mock import patch

from cv80_cli import CLIError, macos
from tests.cli_case import CLITestCase
from tests.printer import ScriptedPrinter
from tests.raster import DecodedRaster, gray_png, write_png


@unittest.skipUnless(sys.platform == "darwin", "requires macOS ImageIO and sips")
class PresetTests(CLITestCase):
    def prepare(self, image, preset=None):
        target = self.directory / f"{image.stem}-{preset or 'default'}.jpg"
        args = ["--preset", preset] if preset else []
        self.cli("prepare", image, target, *args)
        self.assertTrue(target.read_bytes().startswith(b"\xff\xd8"))
        self.assertLessEqual(target.stat().st_size, 1_153_433)
        return target

    def test_prepared_sends_exact_jpeg_in_both_orientations(self):
        for width, height in ((20, 30), (30, 20)):
            with self.subTest(width=width, height=height):
                source = self.directory / "input.png"
                gray_png(source, width, height, lambda x, y: (x + y) % 256)
                prepared = self.prepare(source, "standard")
                jpeg = prepared.read_bytes()
                # A valid JPEG comment makes even a visually identical re-encode detectable.
                jpeg = jpeg[:2] + b"\xff\xfe\x00\x06CV80" + jpeg[2:]
                prepared.write_bytes(jpeg)
                peer = ScriptedPrinter()
                with patch.object(macos, "session", return_value=nullcontext(peer)), \
                        redirect_stderr(io.StringIO()):
                    self.cli("print", "--prepared", prepared, "--address", "00:00:00:00:00:00")
                self.assertEqual(peer.uploaded, jpeg)
                self.assertEqual(peer.commits, 1)

    def test_prepared_rejects_bad_files_before_bluetooth(self):
        source = self.directory / "small.png"
        gray_png(source, 19, 27, lambda x, y: 100)
        small = self.directory / "small.jpg"
        subprocess.run(["/usr/bin/sips", "-s", "format", "jpeg", source, "--out", small],
                       check=True, capture_output=True)
        good = self.prepare(source).read_bytes()
        candidate = self.directory / "candidate.jpg"
        samples = [(small.read_bytes(), "dimensions"), (source.read_bytes(), "complete JPEG"),
                   (good[:-2], "complete JPEG"), (b"\xff\xd8garbage\xff\xd9", "JPEG"),
                   (bytes(1_153_434), "byte limit")]
        with patch.object(macos, "select_address", self.fail):
            for data, message in samples:
                candidate.write_bytes(data)
                with self.subTest(message=message, length=len(data)), \
                        self.assertRaisesRegex(CLIError, message):
                    self.cli("print", "--prepared", candidate)

    def test_photo_brightens_neutral_gray_and_preserves_endpoints(self):
        image = self.directory / "tones.png"
        levels = (0, 48, 128, 200, 255)
        gray_png(image, 165, 260, lambda x, y: levels[x // 33])
        standard = self.prepare(image, "standard")
        photo = self.prepare(image, "photo")
        self.assertEqual(self.prepare(image).read_bytes(), photo.read_bytes())
        base = DecodedRaster(standard)
        tuned = DecodedRaster(photo)
        self.assertEqual((tuned.width, tuned.height), (1056, 1664))
        for n, level in enumerate(levels):
            x, y = (2 * n + 1) * tuned.width // 10, tuned.height // 2
            before = base.rgb(x, y)
            after = tuned.rgb(x, y)
            with self.subTest(level=level):
                self.assertLessEqual(max(abs(value - level) for value in before), 2, "standard changed")
                self.assertLessEqual(max(after) - min(after), 2, "neutral gray acquired a color cast")
                if level in (0, 255):
                    self.assertLessEqual(abs(after[0] - level), 2)
                    self.assertLessEqual(abs(after[0] - before[0]), 2)
                elif level in (48, 128):
                    self.assertGreater(after[0], before[0] + 3)

    def test_bw_from_color_has_neutral_channels_and_separates_shadows(self):
        grays = (0, 8, 16, 32, 64, 128, 200, 255)
        colors = [(v, v, v) for v in grays] + [(255, 0, 0), (0, 255, 0), (0, 0, 255)]
        image = self.directory / "color-bands.png"
        row = b"".join(bytes(rgb) * 15 for rgb in colors)
        write_png(image, 165, 260, 2, [row] * 260)
        raster = DecodedRaster(self.prepare(image, "bw"))
        self.assertEqual((raster.width, raster.height), (1056, 1664))
        values = []
        for index, color in enumerate(colors):
            rgb = raster.rgb((2 * index + 1) * raster.width // (2 * len(colors)), raster.height // 2)
            self.assertLessEqual(max(rgb) - min(rgb), 2, f"{color} was not rendered neutral")
            values.append(rgb[0])
        gray = values[:len(grays)]
        self.assertLessEqual(gray[0], 2)
        self.assertGreaterEqual(gray[-1], 253)
        self.assertGreaterEqual(gray[3], 32, "32-level shadows were darkened")
        for lower, upper in zip(gray, gray[1:]):
            self.assertGreaterEqual(upper - lower, 4, "distinct gray steps merged")
        red, green, blue = values[-3:]
        self.assertGreater(green, red + 10)
        self.assertGreater(red, blue + 10)

    def test_compare_repeats_the_same_center_crop_in_both_orientations(self):
        for portrait in (True, False):
            with self.subTest(portrait=portrait):
                image = self.directory / ("portrait.png" if portrait else "landscape.png")
                w, h = (132, 208) if portrait else (208, 132)
                # Vary tone along both axes to catch wrong crop, mirroring, or stretching.
                gray_png(image, w, h, lambda x, y: 24 + (11 * (x // 9) + 17 * (y // 7)) % 197)
                base = DecodedRaster(self.prepare(image, "standard"))
                tuned = DecodedRaster(self.prepare(image, "photo"))
                sheet = DecodedRaster(self.prepare(image, "compare"))
                self.assertEqual((sheet.width, sheet.height), (1056, 1664) if portrait else (1664, 1056))
                pw = sheet.width if portrait else sheet.width // 2
                ph = sheet.height // 2 if portrait else sheet.height
                header, footer = 80, 112
                crop_x = (sheet.width - pw) // 2
                crop_y = (sheet.height - (ph - header - footer)) // 2
                for x, y in ((173, 169), (297, 397), (465, 505), (641, 263), (731, 615)):
                    a = sheet.rgb(x, y + header)
                    b = sheet.rgb(x if portrait else x + pw, y + header + (ph if portrait else 0))
                    for shown, reference in ((a, base), (b, tuned)):
                        expected = reference.rgb(x + crop_x, y + crop_y)
                        self.assertLessEqual(max(abs(s - e) for s, e in zip(shown, expected)), 3,
                                             f"wrong panel crop or tone at {x},{y}")

                control_rows = []
                for panel, (x0, y0) in enumerate(((0, 0), (0, ph) if portrait else (pw, 0))):
                    # The first glyph of each header is isolated by a space. A has
                    # short leftmost strokes near its foot; B has a full-height stem.
                    ink = [(x, y) for y in range(10, header - 5) for x in range(30, 72)
                           if sheet.rgb(x0 + x, y0 + y)[0] < 96]
                    self.assertTrue(ink, "missing A/B label")
                    left = min(x for x, y in ink)
                    stem_height = len({y for x, y in ink if left <= x < left + 3})
                    self.assertGreater(len(ink), 80)
                    if panel == 0:
                        self.assertLess(stem_height, 12, "expected A on the standard panel")
                    else:
                        self.assertGreater(stem_height, 17, "expected B on the photo panel")

                    controls = []
                    for n, tone in enumerate((48, 128, 255)):
                        x = (2 * n + 1) * pw // 6
                        rgb = sheet.rgb(x0 + x, y0 + ph - footer // 2)
                        self.assertLessEqual(max(abs(value - tone) for value in rgb), 2,
                                             f"incorrect neutral reference {tone} in panel {panel}")
                        controls.append(rgb)
                    # A border distinguishes the white reference from the white footer.
                    self.assertLess(max(sheet.rgb(x0 + 5 * pw // 6, y0 + ph - 22)), 180)
                    control_rows.append(controls)
                self.assertEqual(control_rows[0], control_rows[1])

    def test_high_detail_photo_stays_within_printer_limit(self):
        width, height = 1056, 1664
        image = self.directory / "noise.png"
        noise = random.Random(80).randbytes(width * height)
        gray_png(image, width, height, lambda x, y: noise[y * width + x])
        # At native resolution this noise cannot fit at maximum JPEG quality.
        output = self.prepare(image, "photo")
        raster = DecodedRaster(output)
        self.assertEqual((raster.width, raster.height), (width, height))

    def test_print_uses_selected_preset_once(self):
        image = self.directory / "print.png"
        gray_png(image, 40, 32, lambda x, y: (3 * x + 2 * y) % 256)
        for preset in (None, "standard", "photo", "bw", "compare"):
            with self.subTest(preset=preset):
                reference = self.prepare(image, preset or "photo").read_bytes()
                printer = ScriptedPrinter()
                options = ["--preset", preset] if preset else []
                with patch.object(macos, "session", return_value=nullcontext(printer)), \
                        redirect_stderr(io.StringIO()):
                    self.cli("print", image, "--address", "00:00:00:00:00:00", *options)
                self.assertEqual(printer.commits, 1)
                self.assertEqual(printer.uploaded, reference)
