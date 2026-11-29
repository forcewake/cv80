"""Receipts and optional read-only telemetry exercised without Bluetooth."""

import hashlib
import json
import os
import stat
import struct
import subprocess
import sys
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from cv80_jobs import JournalError, read_history, record_job
from cv80_protocol import ProtocolError, print_photo, status
from test_cv80 import PHOTO, ScriptedPrinter, response


class ReceiptTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name) / "cv80"
        self.env = patch.dict(os.environ, {"CV80_HISTORY_DIR": str(self.directory)})
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_successful_receipt_and_filter(self):
        self.assertEqual(read_history(), [])
        self.assertFalse(self.directory.exists())
        with record_job(PHOTO, preset="photo", profile="warm paper") as job:
            self.assertEqual(read_history(outcome="queued")[0]["id"], job.id)
            print_photo(ScriptedPrinter(), PHOTO, on_event=job.event)
        row, = read_history(outcome="confirmed")
        self.assertEqual(row["telemetry"], {"mcu": "00.1B.00", "device": 0, "print": 0,
                                           "battery": 4, "charging": 0, "image_index": 1})
        self.assertEqual([e["stage"] for e in row["timeline"]],
                         ["queued", "uploading", "uploaded", "verified", "submitting", "confirmed"])
        self.assertEqual((row["sha256"], row["size"]), (hashlib.sha256(PHOTO).hexdigest(), len(PHOTO)))
        self.assertEqual((row["preset"], row["profile"]), ("photo", "warm paper"))
        self.assertEqual(read_history(outcome="unknown"), [])
        self.assertEqual(stat.S_IMODE(self.directory.stat().st_mode), 0o700)
        db, = self.directory.iterdir()
        self.assertEqual(stat.S_IMODE(db.stat().st_mode), 0o600)

    def test_error_before_and_after_commit(self):
        for failure, expected in (("verify", "failed"), ("lost-ack", "unknown"), ("lost-completion", "unknown")):
            with self.subTest(failure=failure):
                printer = ScriptedPrinter(fault=failure)
                with self.assertRaises(ProtocolError), record_job(PHOTO, preset="prepared") as job:
                    print_photo(printer, PHOTO, on_event=job.event)
                row, = read_history(1)
                self.assertEqual(row["outcome"], expected)
                self.assertEqual(row["timeline"][-2]["stage"], "uploaded" if expected == "failed" else "submitting")
                self.assertEqual(printer.commits, int(expected == "unknown"))

    def test_connection_failure_does_not_store_paths_or_address(self):
        secret = "/private/example/my-photo.jpg at A1:B2:C3:11:22:33"
        with self.assertRaises(TimeoutError), record_job(PHOTO, preset="bw"):
            raise TimeoutError(secret)
        row, = read_history()
        self.assertEqual(row["outcome"], "failed")
        self.assertEqual(row["reason"], "TimeoutError")
        self.assertNotIn(secret, json.dumps(row))

    def test_profile_settings_are_frozen_at_queue_time(self):
        pack = {"name": "Pack", "color": {"shadows": [0, 1, 2]}}
        with record_job(PHOTO, preset="photo", profile="Pack", profile_settings=pack) as job:
            pack["color"]["shadows"][0] = 9
            row, = read_history(outcome="queued")
            self.assertEqual(row["telemetry"]["paper_profile"]["color"]["shadows"], [0, 1, 2])
            print_photo(ScriptedPrinter(), PHOTO, on_event=job.event)
        row, = read_history(limit=10**30)
        self.assertEqual(row["telemetry"]["paper_profile"]["color"]["shadows"], [0, 1, 2])

    def test_recover_after_process_exit_before_and_after_submission(self):
        for last_stage, expected in (("verified", "failed"), ("submitting", "unknown")):
            with self.subTest(last_stage=last_stage):
                script = (
                    "import os, sys\nfrom cv80_jobs import record_job\n"
                    "with record_job(b'jpeg', preset='photo') as job:\n"
                    "    for stage in ('uploading', 'uploaded', 'verified', 'submitting'):\n"
                    "        job.event(stage)\n"
                    "        if stage == sys.argv[1]: os._exit(23)\n"
                )
                result = subprocess.run([sys.executable, "-c", script, last_stage], cwd=Path(__file__).parent)
                self.assertEqual(result.returncode, 23)
                row, = read_history(1, outcome=expected)
                self.assertEqual(row["reason"], "process interrupted")
                self.assertEqual(row["timeline"][-2]["stage"], last_stage)

    def test_concurrent_jobs_and_invalid_filters(self):
        def worker(number):
            with record_job(PHOTO, preset="bw") as job:
                print_photo(ScriptedPrinter(), PHOTO, on_event=job.event)
                return job.id
        with ThreadPoolExecutor(max_workers=4) as pool:
            ids = set(pool.map(worker, range(8)))
        self.assertEqual(ids, {row["id"] for row in read_history(outcome="confirmed")})
        with self.assertRaises(JournalError):
            read_history(0)
        with self.assertRaises(JournalError):
            read_history(outcome="invalid")


class DetailPrinter(ScriptedPrinter):
    def __init__(self, firmware=0x73, optional=None):
        super().__init__(firmware)
        self.optional = optional or {2: (0, b"\xfc"), 4: (0, struct.pack("<I", 1227)), 5: (0, b"\x09")}

    def write(self, frame):
        group, opcode = frame[4:6]
        if group == 6 and opcode in self.optional:
            self.commands.append((group, opcode))
            result, data = self.optional[opcode]
            if result is not None:
                self.inbox += response((group, opcode), data, result)
        else:
            super().write(frame)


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
