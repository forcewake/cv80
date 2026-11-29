"""Run CLI commands with private paper profiles and print history."""

import io
import os
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from cv80_cli.cli import main


class CLITestCase(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        settings = patch.dict(os.environ, {
            "CV80_PROFILE_DIR": str(self.directory / "packs"),
            "CV80_HISTORY_DIR": str(self.directory / "history"),
        })
        settings.start()
        self.addCleanup(settings.stop)

    def cli(self, *args):
        output = io.StringIO()
        with redirect_stdout(output):
            main([str(arg) for arg in args])
        return output.getvalue()
