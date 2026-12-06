"""Revoking a project takes it out of everything this tool shows or sends.

The index and its commits were covered in August. Two more stores hold a
project's words and had no test after revocation: the cached explanations and the
session file. (The ledger `fix` keeps has its own file beside this one.)

Revocation hides; it does not destroy. A paid explanation for a project taken
out for a while is still there when the project is allowed again.
"""

import tempfile
import unittest
from pathlib import Path

from lib import explain, index


class TheExplanationCache(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "reasons.json"
        explain.save_cache({
            "-kept:s1:1:decision": explain.Reason(key="-kept:s1:1:decision", what="kept"),
            "-revoked:s2:1:decision": explain.Reason(key="-revoked:s2:1:decision",
                                                     what="the client's plan"),
        }, self.path)

    def test_a_revoked_projects_answers_are_out_of_reach(self):
        loaded = explain.load_cache(self.path, allowlist=["-kept"])
        self.assertEqual(list(loaded), ["-kept:s1:1:decision"])

    def test_saving_after_a_revocation_keeps_what_was_paid_for(self):
        # `load_cache` hides the revoked project. Writing that filtered set
        # back used to delete its answers for good.
        loaded = explain.load_cache(self.path, allowlist=["-kept"])
        loaded["-kept:s3:1:decision"] = explain.Reason(key="-kept:s3:1:decision", what="new")
        explain.save_cache(loaded, self.path)
        back = explain.load_cache(self.path, allowlist=["-kept", "-revoked"])
        self.assertIn("-revoked:s2:1:decision", back)
        self.assertIn("-kept:s3:1:decision", back)


class TheSessionFile(unittest.TestCase):
    def test_a_revoked_projects_sessions_are_out_of_reach(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "sessions.json"
            index.save_spans([
                index.SessionSpan(session="s1", project="-kept", cwd="/code/kept"),
                index.SessionSpan(session="s2", project="-revoked", cwd="/code/secret"),
            ], path)
            spans = index.load_spans(path, allowlist=["-kept"], repo_allowlist=[])
        self.assertEqual([s.project for s in spans], ["-kept"])


if __name__ == "__main__":
    unittest.main()
