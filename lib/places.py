"""Where this tool keeps its two kinds of file, and how to move them.

Two directories, and the difference between them matters:

  config  what you decided may be read, and the numbers that change results.
          Yours. Not shipped, not shared, never committed.
  state   what the scans found, the answers already paid for, and the ledger of
          fixes. Not rebuildable: findings outlive the transcripts they came
          from, because agents delete old sessions. Every file is private (0600).

Both default to sitting beside the code, which is what a single-machine install
wants. Both can be moved with an environment variable, which is what a second
checkout, a test, or a shared machine wants — and without it a test run would
overwrite the real answer to "what may this tool read", which is the one file
that must never be written by accident.
"""

from __future__ import annotations

import os
import tempfile
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent


def config_dir() -> Path:
    return Path(os.environ.get("PT_CONFIG_DIR") or (REPO_ROOT / "_config")).expanduser()


def state_dir() -> Path:
    return Path(os.environ.get("PT_STATE_DIR") or (REPO_ROOT / ".state")).expanduser()


def write_state(path: Path, text: str) -> None:
    """Replace a state file in one step, so a reader never sees half of it.

    Until 2026-09-18 every scan was something a person had just typed, so the
    second or two the index spends truncated belonged to them. It now also runs
    unattended on a timer beside whatever session is open, and a reader that
    lands in that second does not get a short answer, which would at least look
    wrong — it gets a JSON error on a file this tool wrote itself.

    So the rename is the write. There is no moment at which the old index is
    gone and the new one is not there yet, and a write that dies leaves the
    last good scan on disk rather than a stub of the next one.
    """
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".part")
    try:
        handle = os.fdopen(fd, "w", encoding="utf-8")
    except BaseException:
        os.close(fd)
        Path(tmp).unlink(missing_ok=True)
        raise
    try:
        with handle:
            handle.write(text)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp, path)
    except BaseException:
        Path(tmp).unlink(missing_ok=True)
        raise
