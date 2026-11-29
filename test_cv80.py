"""Exercise the print conversation against an independent scripted printer."""

import hashlib
import io
import json
import os
import random
import runpy
import shlex
import struct
import subprocess
import sys
import tempfile
import unittest
import zlib
from concurrent.futures import ThreadPoolExecutor
from contextlib import nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from threading import Barrier
from unittest.mock import patch

from cv80_protocol import ProtocolError, print_photo, status


def response(command, payload=b"", result=0):
    prefix = b"Ab" if command[0] == 0xEE else b"aB"
    return prefix + struct.pack("<H", len(payload) + 7) + bytes(command) + bytes([result & 255]) + payload


class ScriptedPrinter:
    def __init__(self, firmware=0x1B, *, print_state=0, battery=4, fault=None,
                 transfer_state=None, completion_index=None):
        self.firmware = firmware
        self.print_state = print_state
        self.battery = battery
        self.fault = fault
        self.transfer_state = transfer_state
        self.completion_index = completion_index
        self.inbox = bytearray()
        self.commands = []
        self.frames = []
        self.uploaded = bytearray()
        self.chunk_lengths = []
        self.size = 0
        self.index = 0
        self.verified = False
        self.commits = 0

    def read_exact(self, size, timeout):
        if timeout <= 0 or len(self.inbox) < size:
            raise TimeoutError("script has no pending reply")
        data = bytes(self.inbox[:size])
        del self.inbox[:size]
        return data

    def write(self, frame):
        if self.inbox:
            raise AssertionError("client sent a command before consuming the previous reply")
        assert frame[:2] == b"Ab" and int.from_bytes(frame[2:4], "little") == len(frame)
        command = tuple(frame[4:6])
        self.frames.append(frame.hex())
        self.commands.append(command)
        payload = frame[6:]
        reply = b""
        if command == (5, 0):
            assert payload[:16] == bytes.fromhex("00 09 31 2e 30 2e 30 2e 31 32 37 1e 04 00 02 32")
            assert len(payload) == 26 and payload[17:20] == bytes.fromhex("08 7d 02")
            reply = b"\x03ver" + bytes([0, self.firmware, 0, 0, 1, 0]) + b"\x04CV80\x00\x01" + bytes(8)
        elif command == (6, 0xF0):
            assert self.firmware >= 0x42 and not payload
            reply = b"\0"
        elif command == (6, 0):
            assert not payload
            reply = bytes([0, self.print_state & 255, 0])
        elif command == (6, 1):
            assert not payload
            reply = bytes([self.battery])
        elif command == (6, 3):
            assert self.firmware == 0x73 and self.transfer_state is not None and not payload
            reply = self.transfer_state
        elif command == (4, 1):
            assert not payload
        elif command == (7, 0):
            self.size, self.index, reserved, offset = struct.unpack("<IHHI", payload)
            assert self.index != 0 and reserved == offset == 0
            reply = b"\0"
        elif command == (8, 0):
            last, index, length = struct.unpack("<BHH", payload[:5])
            assert index == self.index and 0 < length <= 979 and length == len(payload) - 5
            self.uploaded += payload[5:]
            self.chunk_lengths.append(length)
            assert last == (len(self.uploaded) == self.size)
            if self.firmware >= 0x1B and not last:
                return
        elif command == (8, 1):
            assert payload[:5] == struct.pack("<BHH", 0, self.index, 32)
            assert payload[5:] == hashlib.sha256(self.uploaded).digest()
            self.verified = self.fault != "verify"
            # An unrelated completion must not satisfy verification of this photo.
            self.inbox += response((0xEE, 0), struct.pack("<H", self.index + 1))
            if self.fault != "missing-verify":
                self.inbox += response((0xEE, 0), self.image_event_data(), 0 if self.verified else -22)
        elif command == (4, 0):
            assert self.verified and payload == struct.pack("<H", self.index)
            self.commits += 1
            assert self.commits == 1
            if self.fault == "lost-ack":
                return
            self.inbox += response(command)
            self.inbox += response((0xEE, 0x14), b"\x04")  # Unrelated battery notification.
            if self.fault != "lost-completion":
                self.inbox += response((0xEE, 1), self.image_event_data())
            return
        else:
            raise AssertionError(f"unexpected command: {command}")
        self.inbox += response(command, reply)

    def image_event_data(self):
        if self.completion_index is not None:
            # Newer hardware reports its sequence independently of the host index.
            return struct.pack("<HB", self.completion_index, 0)
        return struct.pack("<H", self.index)


# The protocol layer transports opaque JPEG bytes. ImageIO is tested separately.
PHOTO = b"\xff\xd8" + bytes(range(256)) * 10 + b"\xff\xd9"


class IsolatedSettings:
    def enter_settings(self, directory):
        env = patch.dict(os.environ, {"CV80_PROFILE_DIR": str(directory / "packs"),
                                      "CV80_HISTORY_DIR": str(directory / "history")})
        env.start()
        self.addCleanup(env.stop)


class CLITests(IsolatedSettings, unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.enter_settings(self.directory)
        self.main = runpy.run_path(str(Path(__file__).with_name("cv80")))["main"]
        self.cli_error = self.main.__globals__["CLIError"]

    def test_prepare_protects_source_and_regular_output(self):
        source = self.directory / "source.jpg"
        source.write_bytes(b"original")
        hardlink = self.directory / "hardlink.jpg"
        os.link(source, hardlink)
        symlink = self.directory / "link.jpg"
        symlink.symlink_to(source)
        prepare = self.main.__globals__["prepare"]
        with patch.dict(self.main.__globals__, {"native_tool": self.fail}):
            for output in (source, hardlink, symlink, self.directory, self.directory / "missing" / "out.jpg"):
                with self.subTest(output=output), self.assertRaises(self.cli_error):
                    prepare(source, output)
        self.assertEqual(source.read_bytes(), b"original")

    def test_invalid_input_exits_before_discovery(self):
        for options in ([], ["--prepared"]):
            with self.subTest(options=options), patch.dict(self.main.__globals__, {"select_address": self.fail}), \
                    patch.object(sys, "argv", ["cv80", "print", *options, str(self.directory / "absent.jpg")]), \
                    self.assertRaisesRegex(self.cli_error, "Input image"):
                self.main()

    def test_prepared_conflicts_with_explicit_preset(self):
        with patch.object(sys, "argv", ["cv80", "print", "--prepared", "image.jpg", "--preset", "photo"]), \
                redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            self.main()
        self.assertEqual(error.exception.code, 2)

    def test_concurrent_render_recipes_pair_each_digest_with_its_own_settings(self):
        destination = self.main.__globals__["render_destination"]
        jpeg = self.directory / "out.jpg"
        recipe = self.directory / "recipe.json"
        barrier = Barrier(2)

        def render(preset):
            with destination(jpeg, recipe, [], preset=preset, pack=None, layout="diptych") as staged:
                self.assertNotEqual(staged, jpeg)
                staged.write_bytes(preset.encode())
                barrier.wait(timeout=5)

        with ThreadPoolExecutor(max_workers=2) as pool:
            list(pool.map(render, ["standard", "photo"]))
        metadata = json.loads(recipe.read_bytes())
        self.assertEqual(metadata["sha256"], hashlib.sha256(jpeg.read_bytes()).hexdigest())
        self.assertEqual(metadata["preset"], jpeg.read_text())
        before = jpeg.read_bytes(), recipe.read_bytes()
        with self.assertRaises(ValueError), destination(jpeg, recipe, [], preset="bw", pack=None, layout="photo") as staged:
            staged.write_bytes(b"incomplete")
            raise ValueError("render failed")
        self.assertEqual((jpeg.read_bytes(), recipe.read_bytes()), before)

    def test_missing_toolchain_shows_install_command(self):
        with patch.object(sys, "platform", "darwin"), patch.dict(self.main.__globals__, {"BUILD": self.directory}), \
                patch.object(subprocess, "run", side_effect=FileNotFoundError), redirect_stderr(io.StringIO()), \
                self.assertRaisesRegex(self.cli_error, "xcode-select --install"):
            self.main.__globals__["native_tool"]("platform/image/prepare.swift")


class PrintTests(IsolatedSettings, unittest.TestCase):
    def test_matches_android_request_serializer(self):
        # Vectors produced independently by the APK's request serializer using
        # the same client label and six test bytes in place of a full-size photo.
        printer = ScriptedPrinter()
        print_photo(printer, bytes.fromhex("ffd80506ffd9"))
        self.assertEqual(printer.frames, [
            "4162200005000009312e302e302e3132371e0400023237087d024d4143303830",
            "416206000600", "416206000601", "416206000401",
            "416212000700060000000100000000000000",
            "4162110008000101000600ffd80506ffd9",
            "41622b00080100010020000b1a113f677aacc0d4482092e122558e150c2f479e1338943b9ff4a72400bc32",
            "416206000601", "4162080004000100",
        ])

    def test_read_only_status(self):
        printer = ScriptedPrinter()
        result = status(printer)
        self.assertEqual(result["mcu"], "00.1B.00")
        self.assertEqual(result["battery"], 4)
        self.assertEqual(printer.commands, [(5, 0), (6, 0), (6, 1)])

    def test_upload_both_ack_modes_and_readiness_query(self):
        for version in (0x1A, 0x1B, 0x42):
            with self.subTest(version=version):
                printer = ScriptedPrinter(firmware=version)
                print_photo(printer, PHOTO)
                self.assertEqual(printer.uploaded, PHOTO)
                self.assertEqual(printer.chunk_lengths, [979, 979, len(PHOTO) - 1958])
                self.assertEqual(printer.commits, 1)
                self.assertEqual(printer.inbox, b"")
                self.assertEqual((6, 0xF0) in printer.commands, version >= 0x42)
                self.assertNotIn((6, 3), printer.commands)
                self.assertEqual(printer.index, 1)

    def test_retained_index_from_previous_upload_on_firmware_007300(self):
        # Two consecutive 06/03 responses from the CV80 after upload-only sessions.
        # Both transfer lengths are zero while the retained sequence advances.
        observations = [
            ("00000000000000000200007301007900", 3),
            ("00000000000000000300007301007900", 4),
        ]
        for retained, expected in observations:
            with self.subTest(next_index=expected):
                printer = ScriptedPrinter(0x73, transfer_state=bytes.fromhex(retained),
                                          completion_index=expected)
                print_photo(printer, PHOTO)
                self.assertLess(printer.commands.index((6, 3)), printer.commands.index((4, 1)))
                self.assertEqual(printer.index, expected)
                self.assertEqual(printer.uploaded, PHOTO)
                self.assertEqual(printer.commits, 1)
                self.assertFalse(printer.inbox, "matching print completion was not consumed")

    def test_last_chunk_exactly_full(self):
        printer = ScriptedPrinter()
        print_photo(printer, PHOTO[:977] + b"\xff\xd9")
        self.assertEqual(printer.chunk_lengths, [979])

    def test_abort_before_commit(self):
        for options in ({"fault": "verify"}, {"fault": "missing-verify"}, {"print_state": -23}, {"battery": 1}):
            with self.subTest(options=options):
                printer = ScriptedPrinter(**options)
                with self.assertRaises((ProtocolError, TimeoutError)):
                    print_photo(printer, PHOTO)
                self.assertEqual(printer.commits, 0)
                if "print_state" in options or "battery" in options:
                    self.assertNotIn((4, 1), printer.commands)

    def test_missing_receipt_never_reprints(self):
        for fault in ("lost-ack", "lost-completion"):
            with self.subTest(fault=fault):
                printer = ScriptedPrinter(fault=fault)
                with self.assertRaisesRegex(ProtocolError, "completion is unknown"):
                    print_photo(printer, PHOTO)
                self.assertEqual(printer.commits, 1)

    def test_invalid_jpeg_sends_nothing(self):
        printer = ScriptedPrinter()
        with self.assertRaises(ProtocolError):
            print_photo(printer, b"not a JPEG")
        self.assertEqual(printer.commands, [])

    @unittest.skipUnless(sys.platform == "darwin", "requires macOS ImageIO and Swift")
    def test_mac_cli_with_real_image_and_duplex_pipes(self):
        root = Path(__file__).resolve().parent
        main = runpy.run_path(str(root / "cv80"))["main"]
        build = main.__globals__["native_tool"]
        with tempfile.TemporaryDirectory() as temp:
            directory = Path(temp)
            self.enter_settings(directory)
            peer = directory / "peer"
            peer.write_text("#!/bin/sh\n"
                            f"exec {shlex.quote(sys.executable)} {shlex.quote(str(root / 'test_cv80.py'))} --peer\n")
            peer.chmod(0o700)
            photo = directory / "green.png"
            def chunk(kind, value):
                return (struct.pack(">I", len(value)) + kind + value
                        + struct.pack(">I", zlib.crc32(kind + value)))
            photo.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
                              + chunk(b"IDAT", zlib.compress(b"\x00\x12\xab\x34")) + chunk(b"IEND", b""))
            def dispatch(path):
                return peer if path.endswith("spp.swift") else build(path)
            out = io.StringIO()
            with patch.dict(main.__globals__, {"native_tool": dispatch}), redirect_stdout(out), \
                    patch.object(sys, "argv", ["cv80", "print", str(photo), "--address", "00:00:00:00:00:00"]):
                main()
            self.assertIn("printing finished", out.getvalue())


def run_peer():
    printer = ScriptedPrinter()
    reader = sys.stdin.buffer
    print("READY", file=sys.stderr, flush=True)
    while header := reader.read(4):
        length = int.from_bytes(header[2:], "little")
        printer.write(header + reader.read(length - 4))
        if printer.inbox:
            sys.stdout.buffer.write(printer.inbox)
            sys.stdout.buffer.flush()
            printer.inbox.clear()


def write_png(path, width, height, color_type, rows):
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    header = struct.pack(">IIBBBBB", width, height, 8, color_type, 0, 0, 0)
    path.write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                     + chunk(b"IDAT", zlib.compress(b"".join(b"\x00" + row for row in rows)))
                     + chunk(b"IEND", b""))


def gray_png(path, width, height, intensity):
    write_png(path, width, height, 0, (bytes(intensity(x, y) for x in range(width)) for y in range(height)))


class DecodedRaster:
    """Decode the final JPEG via stock macOS sips and sample its uncompressed BMP."""

    def __init__(self, jpeg):
        bitmap = jpeg.with_suffix(".bmp")
        subprocess.run(["/usr/bin/sips", "-s", "format", "bmp", jpeg, "--out", bitmap],
                       capture_output=True, check=True)
        self.data = bitmap.read_bytes()
        self.offset, = struct.unpack_from("<I", self.data, 10)
        self.width, signed_height, planes, bits, compression = struct.unpack_from("<iiHHI", self.data, 18)
        if self.data[:2] != b"BM" or (planes, bits, compression) != (1, 24, 0):
            raise ValueError("Expected uncompressed 24-bit BMP from sips")
        self.height = abs(signed_height)
        self.bottom_up = signed_height > 0
        self.stride = (3 * self.width + 3) & ~3

    def rgb(self, x, y):
        row = self.height - 1 - y if self.bottom_up else y
        start = self.offset + row * self.stride + 3 * x
        return tuple(reversed(self.data[start:start + 3]))


@unittest.skipUnless(sys.platform == "darwin", "requires macOS ImageIO and sips")
class PresetTests(IsolatedSettings, unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.enter_settings(self.directory)
        self.main = runpy.run_path(str(Path(__file__).with_name("cv80")))["main"]

    def cli(self, *args):
        with patch.object(sys, "argv", ["cv80", *map(str, args)]), redirect_stdout(io.StringIO()):
            self.main()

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
                with patch.dict(self.main.__globals__, {"session": lambda address: nullcontext(peer)}), \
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
        with patch.dict(self.main.__globals__, {"select_address": self.fail}):
            for data, message in samples:
                candidate.write_bytes(data)
                with self.subTest(message=message, length=len(data)), \
                        self.assertRaisesRegex(self.main.__globals__["CLIError"], message):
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
                with patch.dict(self.main.__globals__, {"session": lambda address: nullcontext(printer)}), \
                        redirect_stderr(io.StringIO()):
                    self.cli("print", image, "--address", "00:00:00:00:00:00", *options)
                self.assertEqual(printer.commits, 1)
                self.assertEqual(printer.uploaded, reference)


if __name__ == "__main__":
    if sys.argv[1:] == ["--peer"]:
        run_peer()
    else:
        unittest.main()
