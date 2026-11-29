"""Public paper calibration and receipt workflows, using a simulated printer."""

import io
import json
import os
import runpy
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from unittest.mock import patch

import cv80_profiles as packs
from cv80_jobs import read_history
from test_cv80 import DecodedRaster, gray_png
from test_jobs import DetailPrinter


class ProfileTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        env = patch.dict(
            os.environ,
            {"CV80_PROFILE_DIR": str(self.root / "packs"), "CV80_HISTORY_DIR": str(self.root / "history")},
        )
        env.start()
        self.addCleanup(env.stop)
        self.main = runpy.run_path(str(Path(__file__).with_name("cv80")))["main"]

    def cli(self, *args):
        out = io.StringIO()
        with patch.object(sys, "argv", ["cv80", *map(str, args)]), redirect_stdout(out):
            self.main()
        return out.getvalue()

    def test_registry_export_import_and_bounds(self):
        self.cli("profile", "create", "Пачка 1")
        self.cli("profile", "set", "Пачка 1", "--midtones=7,2,-9", "--bw-cell", "C3", "--saturation", "82")
        self.cli("profile", "use", "Пачка 1")
        profile = packs.selected()
        self.assertEqual(profile["color"]["midtones"], [7, 2, -9])
        with self.assertRaises(packs.ProfileError):
            self.cli("profile", "set", "Пачка 1", "--saturation", 200)
        self.assertEqual(packs.selected(), profile)
        self.assertIsNone(packs.selected("none"))
        path = self.root / "one.json"
        self.cli("profile", "export", "Пачка 1", path)
        self.cli("profile", "use", "none")
        with patch.dict(os.environ, {"CV80_PROFILE_DIR": str(self.root / "different")}):
            self.cli("profile", "import", path)
            self.assertEqual(packs.selected("Пачка 1"), profile)
            self.assertIsNone(packs.selected())
            self.cli("profile", "use", "Пачка 1")
            with self.assertRaises(packs.ProfileError):
                self.cli("profile", "import", path)
            path.write_bytes(packs.encoded(dict(profile, saturation=99)))
            self.cli("profile", "import", "--replace", path)
            self.assertEqual(packs.selected()["saturation"], 99)

    def test_nonregular_input_and_incomplete_chart_are_rejected(self):
        pipe = self.root / "input.json"
        os.mkfifo(pipe)
        with self.assertRaisesRegex(packs.ProfileError, "regular file"):
            self.cli("profile", "import", pipe)
        chart = self.root / "chart.jpg"
        chart.write_bytes(b"\xff\xd8\xff\xfe\xff\xff" + packs.CHART_TAG)
        with self.assertRaisesRegex(packs.ProfileError, "Truncated"):
            packs.load_chart(chart)

    def test_concurrent_named_packs_survive(self):
        exe = str(Path(__file__).with_name("cv80").resolve())

        def create(i):
            subprocess.run(
                [sys.executable, exe, "profile", "create", f"Pack {i}"], stdout=subprocess.DEVNULL, check=True
            )

        with ThreadPoolExecutor(max_workers=4) as pool:
            list(pool.map(create, range(8)))
        self.assertEqual(len(packs.list_packs()["packs"]), 8)

    def test_chart_pick_requires_original_pack_state(self):
        self.cli("profile", "create", "Test")
        chart = self.root / "proof.jpg"
        base = packs.selected("Test")
        recipe = {"base": base, "zone": "midtones", "step": 6}
        chart.write_bytes(packs.chart_metadata(b"\xff\xd8\xff\xd9", recipe))
        self.cli("profile", "pick", "Test", chart, "C2")
        self.cli("profile", "pick", "Test", chart, "C2")
        self.assertEqual(packs.selected("Test")["color"]["midtones"], [-6, 6, -6])
        self.cli("profile", "set", "Test", "--saturation", 88)
        with self.assertRaisesRegex(packs.ProfileError, "different pack or revision"):
            self.cli("profile", "pick", "Test", chart, "B3")
        self.assertEqual(packs.selected("Test")["saturation"], 88)

    def test_published_chart_picks_reproduce_exported_profiles(self):
        sample = Path(__file__).parent / "examples" / "paper-calibration"
        runs = {
            "pack-1": [("midtones-step6", "C3")],
            "pack-2": [("midtones-step6", "A3"), ("midtones-step16", "A3"), ("highlights-step16", "A3")],
        }
        for pack, picks in runs.items():
            with self.subTest(pack=pack):
                expected = json.loads((sample / "profiles" / f"{pack}.json").read_text())
                name = expected["name"]
                self.cli("profile", "create", name)
                for chart, cell in picks:
                    self.cli("profile", "pick", name, sample / "charts" / f"{pack}-{chart}.jpg", cell)
                self.assertEqual(json.loads(self.cli("profile", "show", name)), expected)

    @unittest.skipUnless(sys.platform == "darwin", "requires native rendering")
    def test_chart_centers_match_candidate_and_bw_sheet_is_printable(self):
        self.cli("profile", "create", "Check")
        self.cli("profile", "set", "Check", "--midtones=8,2,-8", "--saturation", 115)
        for zone in ("midtones", "color", "bw"):
            with self.subTest(zone=zone):
                chart = self.root / (zone + ".jpg")
                self.cli("profile", "chart", "Check", chart, "--zone", zone)
                recipe = packs.load_chart(chart)
                self.assertEqual(recipe["base"], packs.selected("Check"))
                data = self.main.__globals__["read_prepared"](chart)
                self.assertEqual(data, chart.read_bytes())
                if zone != "bw":
                    raster = DecodedRaster(chart)
                    tiles = packs.chart_tiles(recipe["base"], zone, 6)
                    for i, tile in enumerate(tiles):
                        for j in (2, 7):
                            x = 211 + (i % 3) * 476 + (j % 5) * 90 + 45
                            y = 196 + (i // 3) * 278 + (j // 5) * 96 + 48
                            self.assertLessEqual(
                                max(abs(a - b) for a, b in zip(raster.rgb(x, y), tile["rgb"][j])), 3
                            )

    @unittest.skipUnless(sys.platform == "darwin", "requires native JPEG validation")
    def test_active_pack_receipt_matches_prepared_bytes_and_post_print_measurement(self):
        self.cli("profile", "create", "Work pack")
        self.cli("profile", "set", "Work pack", "--midtones=8,0,-8")
        self.cli("profile", "use", "Work pack")
        source, dest, recipe = [self.root / name for name in ("in.png", "out.jpg", "recipe.json")]
        gray_png(source, 24, 32, lambda x, y: 128)
        self.cli("prepare", source, dest, "--preset", "standard", "--recipe", recipe)
        r, g, b = DecodedRaster(dest).rgb(400, 400)
        self.assertTrue(r > g > b)
        data = json.loads(recipe.read_text())
        self.cli("profile", "use", "none")
        peer = DetailPrinter()
        peer.transfer_state = bytes(16)
        with patch.dict(self.main.__globals__, {"session": lambda addr: nullcontext(peer)}):
            self.cli(
                "print", "--address", "00:00:00:00:00:00", "--prepared", dest, "--recipe", recipe, "--measure"
            )
        (row,) = read_history()
        self.assertEqual(peer.commits, 1)
        self.assertEqual(peer.uploaded, dest.read_bytes())
        self.assertEqual(
            (row["profile"], row["preset"], row["sha256"], row["outcome"]),
            ("Work pack", "standard", data["sha256"], "confirmed"),
        )
        self.assertEqual(row["telemetry"]["after_print"]["total_printed"], 1227)
        self.assertEqual(row["telemetry"]["paper_profile"], data["profile"])
        data["sha256"] = "f" * 64
        recipe.write_text(json.dumps(data))
        with (
            patch.dict(self.main.__globals__, {"select_address": self.fail}),
            self.assertRaisesRegex(self.main.__globals__["CLIError"], "does not match"),
        ):
            self.cli("print", "--prepared", dest, "--recipe", recipe)
