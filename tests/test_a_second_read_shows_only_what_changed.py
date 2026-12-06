"""Reading the same 300-line note twice is a chore, so the second read is short.

Every `load` here names the project it allows. That is not test ceremony: since
the boundary moved to load time, a caller that does not say what is allowed gets
nothing, which is the safe direction and the reason these tests had to change.

Every finding remembers the scan that first saw it. The trap this guards is the
tempting shortcut: working "new" out from the newest first_seen in the file. On
a scan that finds nothing new, that calls *everything* new — the most misleading
answer this view could give, and it would look right until the day it mattered.
"""

import tempfile
import unittest
from pathlib import Path

from lib import index


def entry(line, session="s1"):
    return index.Entry(
        kind="decision",
        confidence="strong",
        matched=["x"],
        quote="q",
        subject="s",
        project="-p",
        project_label="p",
        session=session,
        timestamp="2026-08-21T03:00:00Z",
        line_number=line,
    )


class ASecondReadShowsOnlyWhatChanged(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.state = Path(self.tmp.name) / "index.json"
        self.addCleanup(self.tmp.cleanup)

    def test_the_first_scan_calls_everything_new_and_that_is_true(self):
        first = [entry(1), entry(2)]
        index.save(first, self.state, now="2026-08-21T03:00:00")
        self.assertEqual(len(index.only_new(index.load(self.state, allowlist=["-p"]), "2026-08-21T03:00:00")), 2)

    def test_a_finding_that_was_already_there_keeps_the_date_it_arrived(self):
        index.save([entry(1)], self.state, now="2026-08-21T03:00:00")
        again = [entry(1), entry(2)]
        index.save(again, self.state, now="2026-08-22T09:00:00")
        kept, fresh = index.load(self.state, allowlist=["-p"])
        self.assertEqual(kept.first_seen, "2026-08-21T03:00:00")
        self.assertEqual(fresh.first_seen, "2026-08-22T09:00:00")

    def test_only_the_finding_that_arrived_this_time_is_new(self):
        index.save([entry(1)], self.state, now="2026-08-21T03:00:00")
        index.save([entry(1), entry(2)], self.state, now="2026-08-22T09:00:00")
        new = index.only_new(index.load(self.state, allowlist=["-p"]), "2026-08-22T09:00:00")
        self.assertEqual([e.line_number for e in new], [2])

    def test_a_scan_that_finds_nothing_new_says_nothing_is_new(self):
        index.save([entry(1)], self.state, now="2026-08-21T03:00:00")
        index.save([entry(1)], self.state, now="2026-08-22T09:00:00")
        self.assertEqual(index.only_new(index.load(self.state, allowlist=["-p"]), "2026-08-22T09:00:00"), [])

    def test_the_scan_time_is_stored_not_deduced_from_the_findings(self):
        index.save([entry(1)], self.state, now="2026-08-21T03:00:00")
        index.save([entry(1)], self.state, now="2026-08-22T09:00:00")
        self.assertEqual(index.scanned_at(self.state), "2026-08-22T09:00:00")


if __name__ == "__main__":
    unittest.main()
