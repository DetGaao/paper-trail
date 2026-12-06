"""Someone who uses only Codex can set Paper Trail up.

`setup` and `projects` used to stop at a missing Claude Code folder, before they
looked at Codex at all.
"""

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import REPO, without_pt_settings

COMMAND = [sys.executable, str(REPO / "bin" / "paper-trail")]


class ACodexOnlyMachine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        home = Path(cls.tmp.name)
        day = home / "codex" / "sessions" / "2026" / "06" / "02"
        day.mkdir(parents=True)
        (day / "rollout-a.jsonl").write_text(
            json.dumps({"type": "session_meta", "payload": {"cwd": "/Users/you/code/invoices"}})
            + "\n" + json.dumps({"type": "response_item", "payload": {"type": "message"}}) + "\n",
            encoding="utf-8")
        cls.config = home / "config"
        cls.config.mkdir()
        shutil_settings = (REPO / "_config" / "settings.env").read_text(encoding="utf-8")
        (cls.config / "settings.env").write_text(shutil_settings, encoding="utf-8")
        cls.env = without_pt_settings(
            PT_CONFIG_DIR=str(cls.config), PT_STATE_DIR=str(home / "state"),
            PT_TRANSCRIPTS_ROOT=str(home / "no-such-claude-folder"),
            PT_CODEX_ROOT=str(home / "codex"))

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_it(self, *args):
        done = subprocess.run(COMMAND + list(args), env=self.env, capture_output=True, text=True,
                              timeout=60, stdin=subprocess.DEVNULL)
        return done.returncode, done.stdout + done.stderr

    def test_setup_finds_the_codex_project_and_writes_the_list(self):
        code, out = self.run_it("setup")
        self.assertEqual(code, 0, out)
        written = (self.config / "projects.txt").read_text(encoding="utf-8")
        self.assertIn("-Users-you-code-invoices", written)

    def test_projects_lists_it(self):
        code, out = self.run_it("projects", "--min-sessions", "1")
        self.assertEqual(code, 0, out)
        self.assertIn("-Users-you-code-invoices", out)

    def test_doctor_does_not_call_the_missing_claude_folder_a_problem(self):
        _code, out = self.run_it("doctor")
        self.assertNotIn("does not exist", out)


if __name__ == "__main__":
    unittest.main()
