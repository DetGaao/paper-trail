"""The notes hold the same quotes as the index, so they are as private as it is.

Files are 0600 and a folder Paper Trail creates is 0700. A folder that was
already there, such as someone's own vault, keeps the mode it had.
"""

import stat
import tempfile
import unittest
from pathlib import Path

from lib import index, notes


def finding():
    return index.Entry(kind="decision", confidence="strong", matched=["x"],
                       quote="let's go with the vault for it", subject="s", project="-p",
                       project_label="p", session="s1", timestamp="2026-08-21T03:00:00Z",
                       line_number=2)


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


class TheNotesArePrivate(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_the_notes_and_the_folders_made_for_them_are_closed_to_other_accounts(self):
        out = self.root / "output" / "vault"
        written = notes.write_all([finding()], out, 7, 1)
        self.assertEqual({mode(p) for p in written}, {0o600})
        self.assertEqual((mode(out), mode(out.parent)), (0o700, 0o700))

    def test_a_folder_that_was_already_there_keeps_its_mode(self):
        out = self.root / "My Vault"
        out.mkdir()
        out.chmod(0o755)
        written = notes.write_all([finding()], out, 7, 1)
        self.assertEqual(mode(out), 0o755)
        self.assertEqual({mode(p) for p in written}, {0o600})

    def test_a_note_written_by_an_older_version_is_made_private_when_rewritten(self):
        out = self.root / "vault"
        notes.write_all([finding()], out, 7, 1)
        for path in out.iterdir():
            path.chmod(0o644)
        written = notes.write_all([finding()], out, 7, 1)
        self.assertEqual({mode(p) for p in written}, {0o600})


if __name__ == "__main__":
    unittest.main()
