"""The home screen says when it last read, in the reader's own time.

The scan stamp is written in UTC. Shown with its offset cut off it reads as local
time, seven hours early in Bangkok.
"""

import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from lib import index
from tests.helpers import REPO, without_pt_settings

COMMAND = [sys.executable, str(REPO / "bin" / "paper-trail")]


class TheHomeScreenShowsLocalTime(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        home = Path(self.tmp.name)
        (home / "config").mkdir()
        shutil.copy2(REPO / "_config" / "settings.env", home / "config" / "settings.env")
        (home / "config" / "projects.txt").write_text("-p\n", encoding="utf-8")
        entry = index.Entry(kind="decision", confidence="strong", matched=["x"], quote="q",
                            subject="q", project="-p", project_label="p", session="s1",
                            timestamp="2026-12-05T03:00:00Z", line_number=1)
        index.save([entry], home / "state" / "index.json", now="2026-12-06T02:00:00+00:00")
        self.env = without_pt_settings(
            PT_CONFIG_DIR=str(home / "config"), PT_STATE_DIR=str(home / "state"),
            PT_TRANSCRIPTS_ROOT=str(home / "t"), PT_CODEX_ROOT=str(home / "c"))

    def home_screen(self, zone):
        env = dict(self.env, TZ=zone)
        done = subprocess.run(COMMAND, env=env, capture_output=True, text=True, timeout=60,
                              stdin=subprocess.DEVNULL)
        return done.stdout + done.stderr

    def test_a_scan_made_at_02_00_utc_reads_09_00_in_bangkok(self):
        self.assertIn("Last read 2026-12-06 09:00", self.home_screen("Asia/Bangkok"))

    def test_and_the_evening_before_in_new_york(self):
        self.assertIn("Last read 2026-12-05 21:00", self.home_screen("America/New_York"))


if __name__ == "__main__":
    unittest.main()
