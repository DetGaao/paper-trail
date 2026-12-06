"""A key committed in a commit message stays out of the index, the notes and `why`.

The commit subjects Paper Trail copies from git are text a person typed, and a
key in one is as live as a key in a conversation.
"""

import json
import tempfile
import unittest
from pathlib import Path

from lib import index, notes
from tests.helpers import World, agent, user

KEY = "".join(["sk_", "live_", "Zq8vY2kP4mN7xR1tB6wE9uI3o"])


def finding():
    return index.Entry(
        kind="decision", confidence="strong", matched=["x"], quote="let's use the vault for it",
        subject="let's use the vault for it", project="-proj", project_label="proj",
        session="s1", timestamp="2026-08-21T03:00:00Z", line_number=2,
        changes=[{"sha": "abc1234", "repo": "/r/app", "subject": f"rotate to {KEY}",
                  "when": "2026-08-21T10:00:00+07:00", "files": [f"{KEY}.txt"], "file_count": 1,
                  "strength": "strong", "contested": 0, "gap_minutes": 5}])


class AKeyInACommitSubject(unittest.TestCase):
    def test_it_is_masked_in_the_index_file_and_in_the_decisions_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "index.json"
            index.save([finding()], state, now="2026-08-22T00:00:00")
            raw = state.read_text(encoding="utf-8")
            self.assertNotIn(KEY, raw)
            self.assertIn("[redacted]", json.loads(raw)["entries"][0]["changes"][0]["subject"])
            loaded = index.load(state, allowlist=["-proj"], repo_allowlist=["/r/app"])
        text = notes.decisions(loaded) + "".join(notes.changed_lines(loaded[0]))
        self.assertNotIn(KEY, text)

    def test_one_written_before_redaction_existed_is_cleaned_when_loaded(self):
        with tempfile.TemporaryDirectory() as tmp:
            state = Path(tmp) / "index.json"
            old = finding().__dict__
            state.write_text(json.dumps({"entries": [old]}), encoding="utf-8")
            loaded = index.load(state, allowlist=["-proj"], repo_allowlist=["/r/app"])
            kept = index.kept_from_before([], [], state, allowlist=["-proj"],
                                          repo_allowlist=["/r/app"])
        self.assertNotIn(KEY, loaded[0].changes[0]["subject"])
        self.assertNotIn(KEY, kept[0].changes[0]["subject"])

    def test_why_prints_the_subject_masked(self):
        world = World()
        self.addCleanup(world.close)
        (world.repo / "store.py").write_text("import sqlite3\n# more\n", encoding="utf-8")
        world.git("add", "-A")
        world.git("commit", "-q", "-m", f"rotate to {KEY}", date="2026-06-02T09:26:00+07:00")
        world.run("scan", "--quiet")
        out = world.run("why", str(world.repo / "store.py"))
        self.assertIn("rotate to", out)
        self.assertNotIn(KEY, out)


if __name__ == "__main__":
    unittest.main()
