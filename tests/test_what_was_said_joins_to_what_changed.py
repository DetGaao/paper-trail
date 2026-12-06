"""The join between a conversation and the code it produced.

Every test here is a failure that would be invisible in the output. A broken
clock comparison, a repository claimed on nothing but a mention, a commit
attributed to the session that happened to be open next door — all three produce
a clean-looking answer that is wrong, which is worse than an empty one.
"""

import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from lib import discovery, index, provenance, transcripts, why

ROOTS = ["/repos/alpha", "/repos/alpha-extra", "/repos/nested/inner"]


def span(session="s1", cwd_repo="/repos/alpha", start="", end="", repos=None, files=None):
    return index.SessionSpan(
        session=session,
        project="-project",
        cwd=cwd_repo,
        cwd_repo=cwd_repo,
        start=start,
        end=end,
        repos=repos if repos is not None else [cwd_repo],
        files=files or [],
    )


def commit(sha="a" * 40, when="2026-08-21T10:41:09+07:00", repo="/repos/alpha", files=("lib/notes.py",)):
    return provenance.Commit(
        sha=sha,
        when=when,
        epoch=provenance.to_epoch(when),
        subject="a change",
        repo=repo,
        files=tuple(files),
    )


def entry(timestamp, session="s1", line=1, kind="decision"):
    return index.Entry(
        kind=kind,
        confidence="strong",
        matched=["x"],
        quote="q",
        subject="s",
        project="-project",
        project_label="project",
        session=session,
        timestamp=timestamp,
        line_number=line,
    )


class TheTwoClocksAreComparable(unittest.TestCase):
    def test_a_session_stamp_and_a_git_stamp_of_the_same_moment_are_equal(self):
        # Sessions write UTC with a Z. Git writes local time with an offset.
        # Comparing the strings, or a naive datetime to an aware one, silently
        # finds nothing and reads as "there is nothing to find".
        self.assertEqual(
            provenance.to_epoch("2026-08-21T03:41:09Z"),
            provenance.to_epoch("2026-08-21T10:41:09+07:00"),
        )

    def test_a_stamp_with_no_zone_is_read_as_utc_not_as_local_time(self):
        # Python refuses to compare a naive datetime with an aware one, so a
        # single zoneless timestamp would raise in the middle of a scan.
        self.assertEqual(
            provenance.to_epoch("2026-08-21T03:41:09"),
            provenance.to_epoch("2026-08-21T03:41:09Z"),
        )

    def test_an_unreadable_stamp_drops_one_record_not_the_run(self):
        self.assertIsNone(provenance.to_epoch("not a time"))
        self.assertIsNone(provenance.to_epoch(""))


class OnlyAllowedRepositoriesAreEverNamed(unittest.TestCase):
    def test_a_path_outside_every_allowed_repository_is_refused(self):
        with self.assertRaises(discovery.RepoNotAllowed):
            why.resolve("/repos/somewhere-else/file.py", ROOTS)

    def test_a_sibling_that_merely_starts_the_same_is_not_inside(self):
        # /repos/alpha-extra must not be swallowed by /repos/alpha. A prefix
        # rule that ignores the separator widens the day a folder is created
        # next to an allowed one.
        self.assertEqual(
            discovery.repo_for_path("/repos/alpha-extra/x.py", ROOTS), "/repos/alpha-extra"
        )

    def test_the_innermost_repository_wins(self):
        self.assertEqual(
            discovery.repo_for_path("/repos/nested/inner/x.py", ROOTS + ["/repos/nested"]),
            "/repos/nested/inner",
        )

    def test_a_path_this_tool_may_not_name_never_enters_the_index(self):
        with tempfile.TemporaryDirectory() as tmp:
            session = Path(tmp) / "s1.jsonl"
            session.write_text(
                json.dumps(
                    {
                        "type": "user",
                        "cwd": "/repos/alpha",
                        "timestamp": "2026-08-21T03:00:00Z",
                        "message": {"content": "touching /repos/alpha/lib/a.py and /repos/private/secrets.py"},
                    }
                )
                + "\n",
                encoding="utf-8",
            )
            footprint = transcripts.session_footprint(
                session, "-project", ROOTS, discovery.repo_for_path
            )
        self.assertEqual(footprint.files, ["/repos/alpha/lib/a.py"])
        self.assertEqual(footprint.repos, ["/repos/alpha"])


class MentioningARepositoryIsNotAClaim(unittest.TestCase):
    def test_a_repository_only_named_in_the_text_claims_nothing(self):
        # A session-start hook prints every agent's launcher path. Fourteen
        # repositories get mentioned in a session that committed to three.
        mentioned_only = span(
            cwd_repo="/repos/alpha-extra",
            start="2026-08-21T03:00:00Z",
            end="2026-08-21T04:00:00Z",
            repos=["/repos/alpha", "/repos/alpha-extra"],
            files=[],
        )
        self.assertEqual(provenance.claims_for(commit(), [mentioned_only], 900), [])

    def test_standing_in_the_repository_is_a_weak_claim(self):
        working = span(start="2026-08-21T03:00:00Z", end="2026-08-21T04:00:00Z")
        claims = provenance.claims_for(commit(), [working], 900)
        self.assertEqual([c.strength for c in claims], [provenance.WEAK])

    def test_naming_the_changed_file_is_a_strong_claim(self):
        touched = span(
            start="2026-08-21T03:00:00Z",
            end="2026-08-21T04:00:00Z",
            files=["/repos/alpha/lib/notes.py"],
        )
        claims = provenance.claims_for(commit(), [touched], 900)
        self.assertEqual([c.strength for c in claims], [provenance.STRONG])

    def test_the_session_that_touched_the_file_beats_the_one_that_was_merely_open(self):
        # Twenty-two servers run on this machine. Two sessions in one repository
        # at one time is normal, and time alone cannot tell them apart.
        bystander = span(session="bystander", start="2026-08-21T03:00:00Z", end="2026-08-21T04:00:00Z")
        author = span(
            session="author",
            start="2026-08-21T03:30:00Z",
            end="2026-08-21T03:50:00Z",
            files=["/repos/alpha/lib/notes.py"],
        )
        winner = provenance.best_claim(provenance.claims_for(commit(), [bystander, author], 900))
        self.assertEqual(winner.session, "author")
        self.assertEqual(winner.contested, 1, "the other live session must be reported, not hidden")

    def test_a_commit_outside_the_grace_period_belongs_to_nobody(self):
        finished = span(start="2026-08-21T01:00:00Z", end="2026-08-21T02:00:00Z")
        # The commit is at 03:41 UTC, well over an hour after the last line.
        self.assertEqual(provenance.claims_for(commit(), [finished], 900), [])


class ACommitLandsOnOneThingThatWasSaid(unittest.TestCase):
    def setUp(self):
        self.span = span(
            start="2026-08-21T03:00:00Z",
            end="2026-08-21T04:00:00Z",
            files=["/repos/alpha/lib/notes.py"],
        )

    def link(self, entries, lookback=120):
        return index.link_changes(entries, [self.span], [commit()], lookback, 15)

    def test_it_lands_on_the_last_thing_said_before_it_not_on_all_of_them(self):
        early = entry("2026-08-21T03:00:00Z", line=1)
        late = entry("2026-08-21T03:39:00Z", line=2)
        self.link([early, late])
        self.assertEqual(len(late.changes), 1)
        self.assertEqual(early.changes, [], "attaching to every earlier line flatters the log")

    def test_nothing_said_after_the_commit_can_have_caused_it(self):
        after = entry("2026-08-21T03:50:00Z")
        self.link([after])
        self.assertEqual(after.changes, [])

    def test_beyond_the_lookback_nothing_is_attached(self):
        old = entry("2026-08-21T00:30:00Z")
        stats = self.link([old])
        self.assertEqual(old.changes, [])
        self.assertEqual(stats["claimed"], 1, "the commit is still matched to the session")
        self.assertEqual(stats["landed"], 0, "it just has nothing to land on")

    def test_a_rerun_does_not_double_the_changes(self):
        one = entry("2026-08-21T03:39:00Z")
        self.link([one])
        self.link([one])
        self.assertEqual(len(one.changes), 1)


class AgainstARealRepository(unittest.TestCase):
    """The parts that only fail against git itself."""

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.repo = cls.tmp.name
        env = dict(os.environ)
        env.update(
            {
                "GIT_AUTHOR_NAME": "T", "GIT_AUTHOR_EMAIL": "t@example.com",
                "GIT_COMMITTER_NAME": "T", "GIT_COMMITTER_EMAIL": "t@example.com",
                # Local time seven hours ahead of UTC, which is where these
                # transcripts were written and where the clock bug hides.
                "GIT_AUTHOR_DATE": "2026-08-21T10:41:09+07:00",
                "GIT_COMMITTER_DATE": "2026-08-21T10:41:09+07:00",
            }
        )
        run = lambda *a: subprocess.run(["git", "-C", cls.repo, *a], env=env, capture_output=True, text=True)
        run("init", "-q", "-b", "main")
        for name in ("kept.py", "other.py", "third.py"):
            Path(cls.repo, name).write_text("x\n", encoding="utf-8")
        run("add", "-A")
        run("commit", "-q", "-m", "three files at once")
        Path(cls.repo, "kept.py").write_text("y\n", encoding="utf-8")
        run("add", "-A")
        run("commit", "-q", "-m", "one file later")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_it_reads_the_history_with_the_files_each_commit_touched(self):
        commits = provenance.commits_in(self.repo)
        self.assertEqual([c.subject for c in commits], ["one file later", "three files at once"])
        self.assertEqual(commits[0].files, ("kept.py",))
        self.assertEqual(len(commits[1].files), 3)

    def test_the_git_clock_lands_where_the_session_clock_would(self):
        commits = provenance.commits_in(self.repo)
        self.assertEqual(commits[0].epoch, provenance.to_epoch("2026-08-21T03:41:09Z"))

    def test_asking_about_one_file_does_not_shrink_the_commit_that_changed_ten(self):
        # `git log -- path` filters the file list to the path you asked about,
        # so a three-file commit comes back claiming one. A count named for the
        # whole and computed from a subset has shipped from this codebase once.
        asked = provenance.commits_touching(self.repo, "kept.py")
        self.assertEqual(len(asked[1].files), 1, "this is what git hands back")
        whole = provenance.with_full_file_lists(self.repo, asked)
        self.assertEqual(len(whole[1].files), 3, "and this is what actually changed")

    def test_a_file_never_committed_produces_no_answer_rather_than_a_wrong_one(self):
        self.assertEqual(provenance.commits_touching(self.repo, "never-existed.py"), [])


if __name__ == "__main__":
    unittest.main()
