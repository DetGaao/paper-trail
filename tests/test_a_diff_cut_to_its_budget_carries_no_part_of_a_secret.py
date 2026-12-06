"""However the diff is cut to fit, a secret in it is masked before the cut.

A connection string cut before its @ has lost what its pattern needs, and a key
cut below its minimum length has too. So `diff_of` redacts first and cuts after,
the way `explain.window` does.
"""

import os
import subprocess
import tempfile
import unittest
from pathlib import Path

from lib import consent, explain, provenance
from tests.helpers import runner


def a_commit_adding(line: str):
    tmp = tempfile.TemporaryDirectory()
    repo = tmp.name
    env = dict(os.environ, GIT_AUTHOR_NAME="T", GIT_AUTHOR_EMAIL="t@example.com",
               GIT_COMMITTER_NAME="T", GIT_COMMITTER_EMAIL="t@example.com")
    run = lambda *a: subprocess.run(["git", "-C", repo, *a], env=env, capture_output=True, text=True)
    run("init", "-q", "-b", "main")
    Path(repo, "settings.py").write_text(line + "\n", encoding="utf-8")
    run("add", "-A")
    run("commit", "-q", "-m", "add the settings")
    return tmp, provenance.commits_in(repo)[0]


class ADiffCutToItsBudget(unittest.TestCase):
    def prompt_for(self, line: str, cut_before: str) -> str:
        tmp, commit = a_commit_adding(line)
        self.addCleanup(tmp.cleanup)
        whole = provenance._run_git(commit.repo, ["show", "--no-color", "--stat", "--patch",
                                                  "--no-renames", commit.sha])
        budget = whole.index(cut_before)
        diff = provenance.diff_of(commit, budget)
        message = type("M", (), {"timestamp": "2026-06-02T02:10:00Z", "text": "set it up"})()
        outgoing = consent.Outgoing(
            purpose="why --explain", runner=runner(), projects=["p"], items=1, unit="commit",
            contents="a test.",
            prompts=[explain.build_attribution_prompt(commit, diff, [message])])
        return outgoing.prompts[0]

    def test_a_password_in_a_database_address_cut_just_before_its_at_sign(self):
        prompt = self.prompt_for(
            "DATABASE_URL=postgres://admin:hunter2secretpassword@db.example.com/app", "@db.")
        self.assertNotIn("hunter2secret", prompt)

    def test_a_password_cut_in_the_middle(self):
        prompt = self.prompt_for(
            "DATABASE_URL=postgres://app:Xy9kLm2PqR7vT4wZ@db.internal/app", "PqR7")
        self.assertNotIn("Xy9kLm2", prompt)

    def test_a_key_cut_below_its_minimum_length(self):
        key = "".join(["sk-", "ant-", "api03-", "Zq8vY2kP4mN7xR1tB6wE9uI3oA5sD0fG"])
        prompt = self.prompt_for(f"API_KEY={key}", "vY2kP")
        self.assertNotIn("api03-Zq8", prompt)


if __name__ == "__main__":
    unittest.main()
