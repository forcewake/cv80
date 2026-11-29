"""Exercise CLI validation, recipe handling and print submission."""

import hashlib
import io
import json
import os
import shlex
import subprocess
import sys
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr
from threading import Barrier
from unittest.mock import patch

from cv80_cli import CLIError, macos, rendering
from tests import ROOT
from tests.cli_case import CLITestCase
from tests.raster import write_png


class CLITests(CLITestCase):
    def test_prepare_protects_source_and_regular_output(self):
        source = self.directory / "source.jpg"
        source.write_bytes(b"original")
        hardlink = self.directory / "hardlink.jpg"
        os.link(source, hardlink)
        symlink = self.directory / "link.jpg"
        symlink.symlink_to(source)
        with patch.object(macos, "native_tool", self.fail):
            for output in (source, hardlink, symlink, self.directory, self.directory / "missing" / "out.jpg"):
                with self.subTest(output=output), self.assertRaises(CLIError):
                    rendering.prepare(source, output)
        self.assertEqual(source.read_bytes(), b"original")

    def test_invalid_input_exits_before_discovery(self):
        for options in ([], ["--prepared"]):
            with self.subTest(options=options), patch.object(macos, "select_address", self.fail):
                with self.assertRaisesRegex(CLIError, "Input image"):
                    self.cli("print", *options, self.directory / "absent.jpg")

    def test_prepared_conflicts_with_explicit_preset(self):
        with redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            self.cli("print", "--prepared", "image.jpg", "--preset", "photo")
        self.assertEqual(error.exception.code, 2)

    def test_concurrent_render_recipes_pair_each_digest_with_its_own_settings(self):
        jpeg = self.directory / "out.jpg"
        recipe = self.directory / "recipe.json"
        barrier = Barrier(2)

        def render(preset):
            with rendering.render_destination(
                jpeg, recipe, [], preset=preset, pack=None, layout="diptych"
            ) as staged:
                self.assertNotEqual(staged, jpeg)
                staged.write_bytes(preset.encode())
                barrier.wait(timeout=5)

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(render, ["standard", "photo"]))
        metadata = json.loads(recipe.read_bytes())
        self.assertEqual(metadata["sha256"], hashlib.sha256(jpeg.read_bytes()).hexdigest())
        self.assertEqual(metadata["preset"], jpeg.read_text())
        before = jpeg.read_bytes(), recipe.read_bytes()
        with self.assertRaises(ValueError):
            with rendering.render_destination(jpeg, recipe, [], preset="bw", pack=None, layout="photo") as staged:
                staged.write_bytes(b"incomplete")
                raise ValueError("render failed")
        self.assertEqual((jpeg.read_bytes(), recipe.read_bytes()), before)

    def test_missing_toolchain_shows_install_command(self):
        with patch.object(sys, "platform", "darwin"), patch.object(macos, "BUILD", self.directory), \
                patch.object(subprocess, "run", side_effect=FileNotFoundError), redirect_stderr(io.StringIO()), \
                self.assertRaisesRegex(CLIError, "xcode-select --install"):
            macos.native_tool("platform/image/prepare.swift")

    @unittest.skipUnless(sys.platform == "darwin", "requires macOS ImageIO and Swift")
    def test_mac_cli_with_real_image_and_duplex_pipes(self):
        binary = self.directory / "peer"
        peer_script = ROOT / "tests" / "printer.py"
        binary.write_text("#!/bin/sh\n" + shlex.join([sys.executable, str(peer_script)]) + "\n")
        binary.chmod(0o700)
        photo = self.directory / "green.png"
        write_png(photo, 1, 1, 2, [b"\x12\xab\x34"])
        build = macos.native_tool

        def dispatch(path):
            return binary if path.endswith("spp.swift") else build(path)

        with patch.object(macos, "native_tool", dispatch):
            output = self.cli("print", photo, "--address", "00:00:00:00:00:00")
        self.assertIn("printing finished", output)
