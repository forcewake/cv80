"""Exercise the print conversation and status reads against a scripted device."""

import unittest

from cv80_protocol import ProtocolError, print_photo, status
from tests.printer import PHOTO, DetailPrinter, ScriptedPrinter


class PrintTests(unittest.TestCase):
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


class StatusDetailTests(unittest.TestCase):
    def test_detail_decodes_signed_temperature_sheet_count_and_raw_paper_type(self):
        printer = DetailPrinter()
        state = status(printer, details=True)
        self.assertEqual((state["temperature_c"], state["total_printed"], state["paper_type_code"]), (-4, 1227, 9))
        self.assertEqual(state["battery_unit"], "level")
        self.assertEqual(printer.commands[-3:], [(6, 2), (6, 4), (6, 5)])
        self.assertTrue(all(group in (5, 6) for group, _ in printer.commands))

    def test_default_and_untested_firmware_skip_optional_probes(self):
        printer = DetailPrinter()
        self.assertNotIn("temperature_c", status(printer))
        self.assertNotIn((6, 2), printer.commands)
        older = DetailPrinter(0x42)
        self.assertIsNone(status(older, details=True)["temperature_c"])
        self.assertNotIn((6, 2), older.commands)

    def test_optional_rejections_continue_but_lost_replies_end_probes(self):
        peer = DetailPrinter(optional={2: (-1, b""), 4: (None, b""), 5: (0, b"")})
        state = status(peer, details=True)
        self.assertEqual(state["battery"], 4)
        self.assertEqual(set(state["unavailable"]), {"temperature_c", "total_printed", "paper_type_code"})
        self.assertEqual(peer.commands[-2:], [(6, 2), (6, 4)])
