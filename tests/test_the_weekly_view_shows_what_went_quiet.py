"""`loops --new` is the weekly view: what went quiet since the last scan.

It used to keep only findings first seen by the last scan and then only those
already a week old, which almost nothing is: a deferral is seen days after it was
said, so it is never new and stale at once. The view stayed empty and said
"Nothing was dropped" while open loops piled up.
"""

import tempfile
import time
import unittest
from datetime import date
from pathlib import Path

from lib import index, notes
from tests.helpers import World, user


def loose_end(text, day):
    return index.Entry(kind="loose-end", confidence="strong", matched=["x"], quote=text,
                       subject=text, project="-p", project_label="p", session="s1",
                       timestamp=f"{day}T10:00:00Z", line_number=1, terms=["tunnel"])


class WhatWentQuietSinceTheLastScan(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.state = Path(self.tmp.name) / "index.json"
        # Said 10 days before "today" (2026-12-16); first scan 5 days before it.
        self.old = loose_end("let's pick the tunnel question up next week", "2026-12-06")
        self.fresh = loose_end("let's look at the footer copy later", "2026-12-14")
        index.save([self.old, self.fresh], self.state, now="2026-12-11T09:00:00+00:00")
        index.save([self.old, self.fresh], self.state, now="2026-12-16T09:00:00+00:00")
        self.entries = index.load(self.state, allowlist=["-p"], repo_allowlist=[])
        self.today = date(2026, 12, 16)

    def weekly(self):
        return notes.terminal_loops(
            self.entries, 7, 25, today=self.today, new_only=True,
            scanned=index.scanned_at(self.state), previous=index.previous_scanned_at(self.state))

    def test_a_loop_that_turned_a_week_old_since_the_last_scan_is_listed(self):
        out = self.weekly()
        self.assertIn("tunnel question", out)
        self.assertNotIn("footer copy", out, "not a week old yet")
        self.assertNotIn("Nothing was dropped", out)

    def test_a_loop_that_was_already_quiet_at_the_last_scan_is_not_listed_again(self):
        old = loose_end("an older one, said the week before", "2026-11-30")
        index.save([old, self.old], self.state, now="2026-12-11T09:00:00+00:00")
        index.save([old, self.old], self.state, now="2026-12-16T09:00:00+00:00")
        self.entries = index.load(self.state, allowlist=["-p"], repo_allowlist=[])
        out = self.weekly()
        self.assertIn("tunnel question", out)
        self.assertNotIn("an older one", out)

    def test_the_view_never_says_nothing_was_dropped_while_open_loops_exist(self):
        out = notes.terminal_loops(self.entries, 7, 25, today=date(2026, 12, 17), new_only=True,
                                   scanned=index.scanned_at(self.state),
                                   previous=index.scanned_at(self.state))
        self.assertNotIn("Nothing was dropped", out)
        self.assertIn("1 open loop", out)
        self.assertIn("paper-trail loops", out)

    def test_with_no_loops_at_all_it_may_say_so(self):
        out = notes.terminal_loops([], 7, 25, today=self.today, new_only=True)
        self.assertIn("Nothing was dropped", out)


class TheCommand(unittest.TestCase):
    def test_a_second_scan_that_finds_nothing_new_points_at_the_open_loops(self):
        world = World(rows=[user("We need to look at the tunnel latency, let's pick that up "
                                 "next session", cwd="/somewhere")])
        self.addCleanup(world.close)
        world.run("scan", "--quiet")
        self.assertIn("tunnel latency", world.run("loops", "--new"))
        time.sleep(1.1)   # scans are stamped to the second
        world.run("scan", "--quiet")
        out = world.run("loops", "--new")
        self.assertNotIn("Nothing was dropped", out)
        self.assertIn("paper-trail loops", out)


if __name__ == "__main__":
    unittest.main()
