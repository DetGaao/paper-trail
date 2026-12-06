"""What has been paid for is kept, whatever happens after it.

A model call costs money and time. These are the places a call that had
already been answered was thrown away: a later batch failing, and `why --explain`
writing the cache back without the projects it could not see.
"""

import json
import unittest

from tests.helpers import World


class AnswersAreKeptAsTheyArrive(unittest.TestCase):
    def test_explain_keeps_the_batches_answered_before_one_failed(self):
        world = World(overrides={"PT_UNATTENDED_CLOUD_SENDS": "allow", "PT_EXPLAIN_BATCH": "1"})
        self.addCleanup(world.close)
        world.write_session([
            {"type": "user", "timestamp": "2026-06-02T02:10:00Z",
             "message": {"content": "I'd rather use sqlite here, one file beats a server"}},
            {"type": "user", "timestamp": "2026-06-02T03:10:00Z",
             "message": {"content": "Let's go with the monthly invoice run, not weekly"}},
        ])
        world.run("scan", "--quiet")
        out = world.run("explain", "--quiet", PT_FAKE_FAIL_ON_CALL="2")
        self.assertEqual(len(world.calls()), 2, out)
        self.assertIn("exited 1", out)
        cached = json.loads((world.state / "reasons.json").read_text(encoding="utf-8"))
        self.assertEqual(len(cached["reasons"]), 1, "the first answer was paid for and kept")


class WhyExplainLeavesTheCacheAlone(unittest.TestCase):
    def test_it_does_not_rewrite_the_explanations_it_never_touched(self):
        world = World(overrides={"PT_UNATTENDED_CLOUD_SENDS": "allow"})
        self.addCleanup(world.close)
        world.run("scan", "--quiet")
        cache = world.state / "reasons.json"
        cache.write_text(json.dumps({"reasons": {"-revoked:s9:1:decision": {
            "key": "-revoked:s9:1:decision", "what": "paid for", "why": "", "rejected": "",
            "stated": False, "source_hash": "x"}}}), encoding="utf-8")
        before = cache.read_text(encoding="utf-8")
        world.run("why", str(world.repo / "store.py"), "--explain")
        self.assertEqual(len(world.calls()), 1)
        self.assertEqual(cache.read_text(encoding="utf-8"), before)


if __name__ == "__main__":
    unittest.main()
