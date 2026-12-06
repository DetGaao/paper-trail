"""What was found stays found, and nothing of anyone else's is overwritten.

Claude Code deletes session files after 30 days unless told otherwise. A scan
that rebuilt the index from what was on disk dropped every finding older than
that — exactly the old open loops this tool exists to show — and said nothing.

Also here: `notes --out` aimed at a vault that already has a note of the same
name, and the warning that two directories share one allowed name, which only
showed when a repository was allowed too.
"""

import json
import tempfile
import unittest
from pathlib import Path

from lib import index, notes
from lib.discovery import SessionFile
from tests.helpers import World, user


def finding(session, line=1, project="-p", text="let's pick the tunnel question up next week"):
    return index.Entry(kind="loose-end", confidence="strong", matched=["x"], quote=text,
                       subject=text, project=project, project_label=project.strip("-"),
                       session=session, timestamp="2026-06-02T02:10:00Z", line_number=line,
                       terms=["tunnel", "question"])


class TheIndexKeepsWhatItFound(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "index.json"
        index.save([finding("gone"), finding("still-here"), finding("x", project="-revoked")],
                   self.state, now="2026-06-03T00:00:00")

    def session(self, name, project="-p"):
        return SessionFile(path=Path(f"/t/{project}/{name}.jsonl"), project=project, size=1, mtime=0)

    def test_a_finding_whose_transcript_was_deleted_is_kept_and_marked(self):
        kept = index.kept_from_before([], [self.session("still-here")], self.state,
                                      allowlist=["-p", "-revoked"])
        self.assertEqual([(e.session, e.transcript_gone) for e in kept if e.project == "-p"],
                         [("gone", True)])

    def test_a_revoked_project_is_still_dropped(self):
        kept = index.kept_from_before([], [], self.state, allowlist=["-p"])
        self.assertNotIn("-revoked", {e.project for e in kept})

    def test_a_session_read_again_that_no_longer_says_it_drops_the_finding(self):
        # The file is there and was read: if the finding is not produced, the
        # settings or the patterns changed, and the finding has gone with them.
        kept = index.kept_from_before([], [self.session("still-here"), self.session("gone")],
                                      self.state, allowlist=["-p"])
        self.assertEqual(kept, [])


class AKeptFindingKeepsOnlyCommitsFromRepositoriesAllowedNow(unittest.TestCase):
    def test_a_repository_taken_out_of_the_allowlist_leaves_no_trace_in_a_kept_finding(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        kept_repo, removed_repo = Path(tmp.name) / "kept", Path(tmp.name) / "removed"
        kept_repo.mkdir()
        removed_repo.mkdir()
        entry = finding("gone")
        entry.changes = [
            {"repo": str(kept_repo), "sha": "aaaa111", "subject": "KEPTSUBJECT", "files": ["a.py"]},
            {"repo": str(removed_repo), "sha": "bbbb222", "subject": "REMOVEDSUBJECT",
             "files": ["secret.py"]},
        ]
        state = Path(tmp.name) / "index.json"
        index.save([entry], state, now="2026-06-03T00:00:00")

        kept = index.kept_from_before([], [], state, allowlist=["-p"],
                                      repo_allowlist=[str(kept_repo)])
        index.save(kept, state, now="2026-06-04T00:00:00")

        self.assertEqual([c["subject"] for c in kept[0].changes], ["KEPTSUBJECT"])
        on_disk = state.read_text(encoding="utf-8")
        self.assertNotIn("REMOVEDSUBJECT", on_disk)
        self.assertNotIn("secret.py", on_disk)


class AScanAfterTheCleanup(unittest.TestCase):
    def test_the_open_loop_is_still_listed_after_its_transcript_is_deleted(self):
        world = World(rows=[
            user("We need to look at the tunnel latency, let's pick that up next session",
                 cwd="/somewhere"),
        ])
        self.addCleanup(world.close)
        other = world.session.with_name("s2.jsonl")
        world.write_session([user("Unrelated: the invoice footer copy is fine as it is",
                                  when="2026-06-03T02:10:00Z", cwd="/somewhere")], other)
        world.run("scan", "--quiet")
        self.assertIn("tunnel latency", world.run("loops"))
        world.session.unlink()
        out = world.run("scan", "--quiet")
        self.assertIn("kept from earlier scans", out)
        loops = world.run("loops")
        self.assertIn("tunnel latency", loops)
        self.assertIn("transcript deleted since", loops)
        saved = json.loads((world.state / "index.json").read_text(encoding="utf-8"))
        self.assertTrue(any(e["transcript_gone"] for e in saved["entries"]))


class ARepositoryTakenOutBeforeTheNextScan(unittest.TestCase):
    def test_a_kept_finding_loses_its_commits_in_the_stored_index_too(self):
        world = World()
        self.addCleanup(world.close)
        world.write_session([user("Unrelated: the invoice footer copy is fine as it is",
                                  when="2026-06-03T02:10:00Z", cwd=str(world.repo))],
                            world.session.with_name("s2.jsonl"))
        world.run("scan", "--quiet")
        stored = (world.state / "index.json").read_text(encoding="utf-8")
        self.assertIn("Keep it in one file", stored, "the commit was joined to the finding")
        world.session.unlink()
        (world.config / "repos.txt").write_text("", encoding="utf-8")
        world.run("scan", "--quiet")
        stored = (world.state / "index.json").read_text(encoding="utf-8")
        self.assertIn('"transcript_gone": true', stored)
        self.assertNotIn("Keep it in one file", stored)
        self.assertNotIn("store.py", stored)


class ANoteItDidNotWriteIsNeverReplaced(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.vault = Path(self.tmp.name) / "vault"
        self.vault.mkdir()

    def test_a_vault_note_of_the_same_name_stops_the_whole_write(self):
        mine = self.vault / "Decisions.md"
        mine.write_text("# Decisions\n\nMy own notes from the board meeting.\n", encoding="utf-8")
        with self.assertRaises(notes.NotOurs) as caught:
            notes.write_all([finding("s1")], self.vault, 7, 1)
        self.assertIn("Decisions.md", str(caught.exception))
        self.assertEqual(mine.read_text(encoding="utf-8"),
                         "# Decisions\n\nMy own notes from the board meeting.\n")
        self.assertFalse((self.vault / "Open loops.md").exists(), "all of them, or none")

    def test_its_own_notes_are_rewritten_as_before(self):
        notes.write_all([finding("s1")], self.vault, 7, 1)
        notes.write_all([finding("s1"), finding("s2", line=2)], self.vault, 7, 1)
        self.assertIn("tunnel", (self.vault / "Open loops.md").read_text(encoding="utf-8"))

    def test_the_command_says_why_and_writes_nothing(self):
        world = World()
        self.addCleanup(world.close)
        world.run("scan", "--quiet")
        (self.vault / "Paper Trail.md").write_text("my index page\n", encoding="utf-8")
        out = world.run("notes", "--out", str(self.vault))
        self.assertIn("Paper Trail did not write these", out)
        self.assertEqual((self.vault / "Paper Trail.md").read_text(), "my index page\n")


class TwoDirectoriesWithOneName(unittest.TestCase):
    def test_the_clash_is_reported_even_when_no_repository_is_allowed(self):
        world = World(rows=[user("I'd rather keep it in one file for now", cwd="/code/my-app")])
        self.addCleanup(world.close)
        world.write_session([user("I'd rather ship the other one first", cwd="/code/my_app")],
                            world.session.with_name("s2.jsonl"))
        (world.config / "repos.txt").write_text("", encoding="utf-8")
        out = world.run("scan", "--quiet")
        self.assertIn("No repositories allowed", out)
        self.assertIn("Two directories share the name", out)
        self.assertIn("/code/my_app", out)


if __name__ == "__main__":
    unittest.main()
