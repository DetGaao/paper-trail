"""A scan now runs on a timer, so nobody owns the moment the index is rewritten.

Until 2026-09-18 every scan was something a person had just typed, and the
second the index spent truncated belonged to that person. A weekly launchd job
in `toolbox` now runs `scan` beside whatever session happens to be open, so
that second belongs to nobody and a reader can land in it. A reader that lands
in it does not get a short answer, which would at least look wrong — it gets a
JSON error on a file this tool wrote itself.

So the rename is the write. These tests are about what is on disk at the two
moments that can go wrong: while the new content is being written, and after a
write that failed.
"""

import json
import tempfile
import unittest
from unittest import mock
from pathlib import Path

from lib import places


class TheIndexIsNeverReadHalfWritten(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.path = self.dir / "index.json"

    def read(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    def test_the_file_a_reader_opens_is_always_whole(self):
        places.write_state(self.path, json.dumps({"entries": [1]}))
        places.write_state(self.path, json.dumps({"entries": [1, 2, 3]}))
        self.assertEqual(self.read(), {"entries": [1, 2, 3]})

    def test_a_write_that_dies_leaves_the_last_good_answer(self):
        places.write_state(self.path, json.dumps({"entries": ["the last good scan"]}))

        with mock.patch.object(places.os, "fdopen", side_effect=OSError("disk went away")):
            with self.assertRaises(OSError):
                places.write_state(self.path, "{partial")

        self.assertEqual(self.read(), {"entries": ["the last good scan"]})

    def test_a_rename_that_fails_leaves_the_last_good_answer(self):
        places.write_state(self.path, json.dumps({"entries": ["the last good scan"]}))

        with mock.patch.object(places.os, "replace", side_effect=OSError("no space")):
            with self.assertRaises(OSError):
                places.write_state(self.path, json.dumps({"entries": ["never arrived"]}))

        self.assertEqual(self.read(), {"entries": ["the last good scan"]})
        self.assertEqual([p.name for p in self.dir.iterdir()], ["index.json"])

    def test_a_failed_write_does_not_leave_its_scratch_file_behind(self):
        with mock.patch.object(places.os, "replace", side_effect=OSError("no space")):
            with self.assertRaises(OSError):
                places.write_state(self.path, json.dumps({"entries": []}))

        self.assertEqual(sorted(p.name for p in self.dir.iterdir()), [])

    def test_it_makes_the_state_directory_the_way_the_old_write_did(self):
        nested = self.dir / "does" / "not" / "exist" / "index.json"
        places.write_state(nested, json.dumps({"entries": []}))
        self.assertEqual(json.loads(nested.read_text(encoding="utf-8")), {"entries": []})


if __name__ == "__main__":
    unittest.main()
