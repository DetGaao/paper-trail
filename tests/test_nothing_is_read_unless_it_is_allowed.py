"""The safety test.

If this one ever fails, the tool is reading something it was not allowed to,
and nothing else in the suite matters.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib import discovery  # noqa: E402


def _make_tree(root: Path, projects: dict[str, int]) -> None:
    for name, files in projects.items():
        folder = root / name
        folder.mkdir(parents=True)
        for n in range(files):
            (folder / f"session-{n}.jsonl").write_text(
                json.dumps({"type": "user", "message": {"content": "hello there friend"}}) + "\n",
                encoding="utf-8",
            )


class NothingIsReadUnlessItIsAllowed(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        _make_tree(self.root, {"allowed-project": 2, "private-project": 3})

    def tearDown(self):
        self.tmp.cleanup()

    def test_an_empty_allowlist_reads_nothing_and_says_so(self):
        with self.assertRaises(discovery.NothingAllowed):
            discovery.find_sessions(self.root, [])

    def test_only_allowed_projects_produce_session_files(self):
        found = discovery.find_sessions(self.root, ["allowed-project"])
        self.assertEqual(len(found), 2)
        self.assertEqual({s.project for s in found}, {"allowed-project"})

    def test_a_denied_project_never_appears_in_any_result(self):
        found = discovery.find_sessions(self.root, ["allowed-project"])
        for session in found:
            self.assertNotIn("private-project", str(session.path))

    def test_a_project_added_later_is_invisible_until_named(self):
        _make_tree(self.root, {"brand-new-project": 4})
        found = discovery.find_sessions(self.root, ["allowed-project"])
        self.assertEqual({s.project for s in found}, {"allowed-project"})

    def test_allowing_a_prefix_does_not_allow_its_neighbours(self):
        """`reports` must not reach `reports-private`.

        Prefix and glob matching read as narrow and widen silently the moment a
        similarly-named folder appears. Exact match only.
        """
        _make_tree(self.root, {"allowed-project-private": 2})
        found = discovery.find_sessions(self.root, ["allowed-project"])
        self.assertEqual({s.project for s in found}, {"allowed-project"})

    def test_listing_candidates_counts_without_opening_anything(self):
        rows = discovery.list_candidates(self.root, ["allowed-project"])
        by_name = {name: (is_on, count) for name, is_on, count in rows}
        self.assertEqual(by_name["allowed-project"], (True, 2))
        self.assertEqual(by_name["private-project"], (False, 3))

    def test_empty_files_are_skipped(self):
        (self.root / "allowed-project" / "empty.jsonl").write_text("", encoding="utf-8")
        found = discovery.find_sessions(self.root, ["allowed-project"])
        self.assertEqual(len(found), 2)


class OneProjectHasOneNameWhicheverAgentWroteIt(unittest.TestCase):
    """Codex files by date, so its sessions are given the name Claude Code would
    have used for the same directory. If the two ever disagree, a project allowed
    once would be read from one agent and silently skipped from the other."""

    def test_the_name_matches_what_claude_code_actually_writes(self):
        # Both pairs observed on a real machine. The second is the one that
        # catches a rule written from the obvious characters only: an underscore
        # becomes a dash, and so does a dot and a space.
        self.assertEqual(
            discovery.project_key("/Users/you/code/2 - work/toolchain"),
            "-Users-you-code-2---work-toolchain",
        )
        self.assertEqual(
            discovery.project_key("/private/var/folders/vd/4kxh7cn11_j16dhmr/T/x.y/estate"),
            "-private-var-folders-vd-4kxh7cn11-j16dhmr-T-x-y-estate",
        )

    def test_a_project_that_is_not_allowed_is_not_read_from_codex_either(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            day = root / "sessions" / "2026" / "06" / "02"
            day.mkdir(parents=True)
            (day / "rollout-x.jsonl").write_text(
                json.dumps({"type": "session_meta", "payload": {"cwd": "/work/secret"}}) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(discovery.find_codex_sessions(root, ["-work-allowed"]), [])
            self.assertEqual(
                len(discovery.find_codex_sessions(root, ["-work-secret"])), 1
            )


if __name__ == "__main__":
    unittest.main()


class TakingAProjectBackOutStopsItBeingUsed(unittest.TestCase):
    """Revocation has to bite when the index is USED, not at the next scan.

    The boundary was enforced only while scanning. That left every other command
    reading findings straight out of the saved index: remove a project from the
    allowlist and `loops` still printed its quotes, `notes` wrote them into a new
    file, and `explain` reopened the transcript on disk and sent both sides of it
    to a model. The file said the project was not allowed the whole time.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "index.json"
        from lib.index import Entry, save

        save(
            [
                Entry(kind="decision", confidence="strong", matched=["x"], quote="q",
                      subject="s", project="-kept", project_label="kept", session="s1",
                      timestamp="2026-08-21T03:00:00Z", line_number=1),
                Entry(kind="decision", confidence="strong", matched=["x"], quote="secret",
                      subject="secret", project="-revoked", project_label="revoked",
                      session="s2", timestamp="2026-08-21T03:00:00Z", line_number=1),
            ],
            self.state,
            now="2026-08-21T03:00:00",
        )

    def test_a_revoked_project_is_gone_from_the_loaded_index(self):
        from lib.index import load

        kept = load(self.state, allowlist=["-kept"])
        self.assertEqual([e.project for e in kept], ["-kept"])

    def test_nothing_is_allowed_means_nothing_is_returned(self):
        from lib.index import load

        self.assertEqual(load(self.state, allowlist=[]), [])

    def test_the_saved_file_still_holds_it_until_the_next_scan(self):
        # The index on disk is a cache, not a permission. This pins the fact that
        # the filter is what protects the boundary, so nobody later "optimises"
        # it away on the grounds that the file looks clean.
        raw = self.state.read_text(encoding="utf-8")
        self.assertIn("-revoked", raw)


class TakingARepositoryBackOutStopsItBeingNamed(unittest.TestCase):
    """A finding lives in a project; the commits on it live in repositories.

    Those are two lists on purpose, so filtering the finding by project was only
    half the boundary. Revoking a repository left its commit subjects, SHAs and
    file names in the notes and in the text sent to a model, because they were
    already written into the index.
    """

    def entry_with_commits(self):
        from lib.index import Entry

        return Entry(
            kind="decision", confidence="strong", matched=["x"], quote="q", subject="s",
            project="-kept", project_label="kept", session="s1",
            timestamp="2026-08-21T03:00:00Z", line_number=1,
            changes=[
                {"sha": "aaa", "repo": "/repos/open", "subject": "public thing",
                 "when": "", "files": ["a.py"], "file_count": 1, "strength": "strong",
                 "contested": 0, "gap_minutes": 1},
                {"sha": "bbb", "repo": "/repos/secret", "subject": "the client's name",
                 "when": "", "files": ["b.py"], "file_count": 1, "strength": "strong",
                 "contested": 0, "gap_minutes": 1},
            ],
        )

    def test_a_revoked_repository_is_stripped_from_the_commits_on_a_finding(self):
        from lib.index import _still_allowed

        kept = _still_allowed([self.entry_with_commits()], ["-kept"], ["/repos/open"])
        self.assertEqual([c["repo"] for c in kept[0].changes], ["/repos/open"])

    def test_the_finding_survives_even_when_all_its_commits_are_revoked(self):
        from lib.index import _still_allowed

        kept = _still_allowed([self.entry_with_commits()], ["-kept"], [])
        self.assertEqual(len(kept), 1, "what was said is still allowed")
        self.assertEqual(kept[0].changes, [], "where it landed is not")


class AFindingsIdentityIncludesItsProject(unittest.TestCase):
    def test_two_projects_cannot_share_a_cached_explanation(self):
        from lib.index import Entry

        def entry(project):
            return Entry(kind="decision", confidence="strong", matched=[], quote="",
                         subject="", project=project, project_label=project,
                         session="s1", timestamp="", line_number=5)

        # Same session name, same line, same kind. Without the project in the
        # key these share one cache entry, and a model's summary of a private
        # conversation prints against an allowed one.
        self.assertNotEqual(entry("-private").key(), entry("-public").key())


class TheBoundaryIsNotAStringPrefix(unittest.TestCase):
    def test_climbing_out_of_an_allowed_repository_is_refused(self):
        self.assertIsNone(
            discovery.repo_for_path("/repos/alpha/../private/secrets.py", ["/repos/alpha"])
        )
        self.assertEqual(
            discovery.repo_for_path("/repos/alpha/./lib/a.py", ["/repos/alpha"]),
            "/repos/alpha",
        )

    def test_a_symlink_in_an_allowed_folder_is_not_that_projects_transcript(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "allowed").mkdir()
            (root / "elsewhere").mkdir()
            real = root / "elsewhere" / "private.jsonl"
            real.write_text('{"type":"user","message":{"content":"secret"}}\n', encoding="utf-8")
            (root / "allowed" / "own.jsonl").write_text("{}\n", encoding="utf-8")
            (root / "allowed" / "borrowed.jsonl").symlink_to(real)
            found = discovery.find_sessions(root, ["allowed"])
        self.assertEqual([f.path.name for f in found], ["own.jsonl"])


class ASessionMustSayItIsOne(unittest.TestCase):
    def test_a_file_that_merely_mentions_session_meta_is_not_a_codex_session(self):
        from lib import transcripts

        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "history.jsonl"
            path.write_text(
                json.dumps({"type": "response_item", "payload": {"type": "message",
                            "content": [{"type": "input_text",
                                         "text": 'we should parse "session_meta" first'}]},
                            "cwd": "/work/private"}) + "\n",
                encoding="utf-8",
            )
            self.assertEqual(transcripts.detect_format(path), transcripts.CLAUDE)
            self.assertEqual(discovery.find_codex_sessions(Path(tmp), ["-work-private"]), [])


class ANameThatTwoDirectoriesShareIsReported(unittest.TestCase):
    def test_a_collision_is_detected_rather_than_left_to_be_discovered(self):
        # `my-app` and `my_app` become one name, so allowing one allows both.
        # That is in the naming scheme, not fixable here — but it can be seen.
        pairs = [
            (discovery.project_key("/code/my-app"), "/code/my-app"),
            (discovery.project_key("/code/my_app"), "/code/my_app"),
            (discovery.project_key("/code/other"), "/code/other"),
        ]
        clashes = discovery.colliding_directories(pairs)
        self.assertEqual(list(clashes), ["-code-my-app"])
        self.assertEqual(clashes["-code-my-app"], ["/code/my-app", "/code/my_app"])
