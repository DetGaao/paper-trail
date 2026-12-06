"""Download it, run it, get an answer — on a machine that is not the author's.

This is the only test that runs the real command-line tool end to end, in a
temporary world of its own: its own transcripts, its own repository, its own
config and state. Nothing here touches the machine it runs on.

It exists because everything else in the suite tests a function. A stranger does
not call functions. They clone the thing, run it, and either get an answer in
the first two minutes or close the tab — and the parts most likely to break for
them are exactly the parts a unit test never sees: a config that does not exist
yet, a folder name shaped nothing like the author's, an empty allowlist, and the
order the commands have to be run in.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from tests.helpers import without_pt_settings

REPO = Path(__file__).resolve().parent.parent
COMMAND = [sys.executable, str(REPO / "bin" / "paper-trail")]

# A working day months ago, in the two clocks that have to agree. Months, so the
# deferral is old enough to have gone quiet — a loose end from this morning is
# not a loose end. The session writes UTC.
# Git writes local time seven hours ahead, which is the same moment.
SAID_AT = "2026-06-02T02:10:00Z"
DEFERRED_AT = "2026-06-02T02:40:00Z"  # after the commit, as a deferral usually is
COMMITTED_AT = "2026-06-02T09:25:00+07:00"


def user(text, when):
    return {"type": "user", "cwd": None, "timestamp": when, "message": {"content": text}}


class AStrangerCanRunIt(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.home = Path(cls.tmp.name)

        # Their code, in a folder shaped nothing like the author's.
        cls.repo = cls.home / "work" / "invoice-app"
        cls.repo.mkdir(parents=True)
        env = dict(os.environ, **{
            "GIT_AUTHOR_NAME": "S", "GIT_AUTHOR_EMAIL": "s@example.com",
            "GIT_COMMITTER_NAME": "S", "GIT_COMMITTER_EMAIL": "s@example.com",
            "GIT_AUTHOR_DATE": COMMITTED_AT, "GIT_COMMITTER_DATE": COMMITTED_AT,
        })
        run = lambda *a: subprocess.run(["git", "-C", str(cls.repo), *a], env=env,
                                        capture_output=True, text=True)
        run("init", "-q", "-b", "main")
        (cls.repo / "store.py").write_text("import sqlite3\n", encoding="utf-8")
        run("add", "-A")
        run("commit", "-q", "-m", "Keep it in one file: sqlite instead of postgres")

        # Their transcripts, in the folder shape Claude Code writes.
        # The name Claude Code gives a working directory. Verified against real
        # folders on this machine, including the underscore case: a temp path
        # like `4kxh7cn11_j16dhmr` is stored as `4kxh7cn11-j16dhmr`.
        folder = re.sub(r"[^A-Za-z0-9-]", "-", str(cls.repo))
        cls.transcripts = cls.home / "transcripts"
        (cls.transcripts / folder).mkdir(parents=True)
        (cls.transcripts / "-tmp-scratch").mkdir(parents=True)
        rows = [
            {"type": "user", "cwd": str(cls.repo), "timestamp": SAID_AT,
             "message": {"content": "We need a datastore for the invoice records and the audit log"}},
            {"type": "assistant", "timestamp": SAID_AT,
             "message": {"content": [{"type": "text", "text": "Postgres means running a server. SQLite is one file on disk."}]}},
            {"type": "user", "cwd": str(cls.repo), "timestamp": SAID_AT,
             "message": {"content": "I'd rather use sqlite here, one file beats running a server for this"}},
            {"type": "user", "cwd": str(cls.repo), "timestamp": DEFERRED_AT,
             "message": {"content": "The invoice numbering scheme still needs deciding, let's pick that up next session"}},
        ]
        (cls.transcripts / folder / "session-one.jsonl").write_text(
            "\n".join(json.dumps(r) for r in rows) + "\n", encoding="utf-8"
        )
        # The same person, the same repository, the other agent. Codex files by
        # date and keeps the working directory inside the file, so this is what
        # proves one line in the allowlist covers a project's whole history
        # whoever wrote it.
        cls.codex = cls.home / "codex"
        day = cls.codex / "sessions" / "2026" / "06" / "02"
        day.mkdir(parents=True)
        codex_rows = [
            {"timestamp": SAID_AT, "type": "session_meta",
             "payload": {"id": "abc", "timestamp": SAID_AT, "cwd": str(cls.repo)}},
            {"timestamp": SAID_AT, "type": "response_item",
             "payload": {"type": "message", "role": "user",
                         "content": [{"type": "input_text", "text": "<environment_context><cwd>x</cwd></environment_context>"}]}},
            {"timestamp": SAID_AT, "type": "response_item",
             "payload": {"type": "message", "role": "assistant",
                         "content": [{"type": "output_text", "text": "The retry loop has no ceiling."}]}},
            {"timestamp": DEFERRED_AT, "type": "response_item",
             "payload": {"type": "message", "role": "user",
                         "content": [{"type": "input_text", "text": "Good catch on the retry ceiling, let's pick that up next session"}]}},
        ]
        (day / "rollout-2026-06-02T09-25-00-abc.jsonl").write_text(
            "\n".join(json.dumps(r) for r in codex_rows) + "\n", encoding="utf-8"
        )

        (cls.transcripts / "-tmp-scratch" / "throwaway.jsonl").write_text(
            json.dumps({"type": "user", "cwd": "/tmp/scratch", "timestamp": SAID_AT,
                        "message": {"content": "Please never read this one, it is private"}}) + "\n",
            encoding="utf-8",
        )

        cls.config = cls.home / "config"
        cls.config.mkdir()
        (cls.config / "settings.env").write_text(
            (REPO / "_config" / "settings.env").read_text(encoding="utf-8"), encoding="utf-8"
        )
        cls.folder = folder
        cls.env = without_pt_settings(**{
            "PT_CONFIG_DIR": str(cls.config),
            "PT_STATE_DIR": str(cls.home / "state"),
            "PT_TRANSCRIPTS_ROOT": str(cls.transcripts),
            "PT_CODEX_ROOT": str(cls.codex),
        })

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def run_it(self, *args):
        done = subprocess.run(COMMAND + list(args), env=self.env, capture_output=True,
                              text=True, timeout=120)
        return done.stdout + done.stderr

    def test_01_with_nothing_allowed_it_says_what_to_do_first(self):
        out = self.run_it()
        self.assertIn("Nothing is allowed", out)
        self.assertIn("paper-trail setup", out)

    def test_02_scanning_before_choosing_refuses_rather_than_reading(self):
        out = self.run_it("scan")
        self.assertIn("No projects are allowed", out)
        self.assertNotIn("private", out)

    def test_03_setup_finds_the_projects_and_leaves_them_all_off(self):
        out = self.run_it("setup")
        self.assertIn("2 projects", out)
        self.assertIn("Codex", out, "both agents' history, one project")
        self.assertIn("Everything is switched OFF", out)
        written = (self.config / "projects.txt").read_text(encoding="utf-8")
        self.assertIn(self.folder, written)
        allowed = [l for l in written.splitlines() if l.strip() and not l.startswith("#")]
        self.assertEqual(allowed, [], "setup must never allow anything by itself")
        self.assertIn(str(self.repo), (self.config / "repos.txt").read_text(encoding="utf-8"))

    @staticmethod
    def _switch_on(path, looks_like):
        """What a person does with the file setup wrote: delete the `# `.

        Matched on shape rather than on an exact path, because the path in the
        file is git's spelling of it, which is not always the one you typed.
        """
        lines = []
        for line in path.read_text(encoding="utf-8").splitlines():
            stripped = line[2:] if line.startswith("# ") else line
            lines.append(stripped if stripped.startswith(looks_like) else line)
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    def test_04_setup_will_not_overwrite_a_choice_already_made(self):
        path = self.config / "projects.txt"
        self._switch_on(path, self.folder)
        self._switch_on(self.config / "repos.txt", "/")
        out = self.run_it("setup")
        self.assertIn("already says what may be read", out)
        self.assertIn(
            self.folder,
            [l.strip() for l in path.read_text().splitlines() if l.strip() and not l.startswith("#")],
        )

    def test_05_it_reads_only_what_was_allowed(self):
        out = self.run_it("scan")
        self.assertIn("Reading 2 sessions", out)      # one from each agent
        self.assertIn("1 of them from Codex", out)
        self.assertNotIn("scratch", out)

    def test_05b_the_other_agents_history_is_in_there_too(self):
        out = self.run_it("loops", "--limit", "10")
        self.assertIn("retry ceiling", out, "the Codex session's loose end")
        self.assertIn("invoice numbering", out, "and the Claude Code one")

    def test_06_the_deferral_is_found(self):
        out = self.run_it("loops", "--limit", "5")
        self.assertIn("invoice numbering", out)

    def test_07_a_file_can_say_which_conversation_decided_it(self):
        out = self.run_it("why", str(self.repo / "store.py"))
        self.assertIn("Keep it in one file", out)              # the commit
        self.assertIn("one file beats running a server", out)  # what was said before it
        self.assertIn("invoice-app", out)
        self.assertNotIn("invoice numbering", out, "that was said after the commit")

    def test_08_a_file_outside_the_allowed_repositories_is_refused(self):
        out = self.run_it("why", str(self.home / "elsewhere" / "secret.py"))
        self.assertIn("is not inside any repository", out)
        self.assertIn("Nothing was read", out)

    def test_09_the_home_screen_reports_what_it_found(self):
        out = self.run_it()
        self.assertIn("open loops", out)
        self.assertIn("paper-trail why", out)

    def test_10_the_notes_are_written_where_asked(self):
        out_dir = self.home / "vault"
        self.run_it("notes", "--out", str(out_dir))
        self.assertTrue((out_dir / "Open loops.md").exists())
        self.assertIn("invoice numbering", (out_dir / "Open loops.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
