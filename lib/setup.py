"""First run: work out what is on this machine, and write down what may be read.

Everything else in this tool refuses to read anything that is not named in
`_config/projects.txt` and `_config/repos.txt`. That rule is the reason the tool
can be handed to a stranger at all — but it also means a fresh copy does nothing
until those two files exist, and hand-writing them means knowing how Claude Code
mangles a directory into a folder name. Nobody should have to know that.

So this walks the machine and writes both files for you, with **everything
switched off**. You turn on what you want read. Forgetting still fails closed,
which is the whole point, and nothing has been read in the meantime.

One honest exception, and it is worth stating plainly: to learn which repository
a project's sessions ran in, this opens each project's newest session file and
reads forward until it finds the `cwd` field — a directory path. It stops there.
No message, from any project, is read by setup.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from dataclasses import dataclass
from pathlib import Path


@dataclass
class Candidate:
    """One project folder on disk, and where its work actually lives."""

    folder: str
    sessions: int
    megabytes: float
    cwd: str = ""
    repo: str = ""
    newest: str = ""
    source: str = "Claude Code"

    @property
    def has_repo(self) -> bool:
        return bool(self.repo)


CWD = re.compile(r'"cwd"\s*:\s*"([^"]*)"')


def _first_cwd(path: Path, require_session_meta: bool = False) -> str:
    """The working directory a session ran in. Reads no messages.

    `require_session_meta` is for Codex, where the root holds other things —
    a prompt history spanning every project, an index, plugin fixtures. Reading
    a `"cwd"` out of one of those and offering it as a project would put a file
    of everyone's prompts on the list under one project's name.
    """
    try:
        handle = path.open("r", encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    with handle:
        for number, raw in enumerate(handle):
            if require_session_meta:
                line = raw.strip()
                if not line.startswith("{"):
                    continue
                try:
                    record = json.loads(line)
                except (ValueError, TypeError):
                    continue
                if not isinstance(record, dict) or record.get("type") != "session_meta":
                    if number > 3:
                        break
                    continue
                payload = record.get("payload")
                cwd = payload.get("cwd") if isinstance(payload, dict) else None
                return cwd or ""
            found = CWD.search(raw)
            if found and found.group(1):
                return found.group(1)
            if number > 200:
                break
    return ""


def _git_root(directory: str) -> str:
    if not directory or not os.path.isdir(directory):
        return ""
    try:
        done = subprocess.run(
            ["git", "-C", directory, "rev-parse", "--show-toplevel"],
            capture_output=True,
            text=True,
            timeout=20,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return done.stdout.strip() if done.returncode == 0 else ""


def survey_codex(codex_root: Path) -> list[Candidate]:
    """The same, for Codex, which files by date rather than by project.

    Every session has to be opened to learn which directory it ran in — there is
    no folder to read it off. As above, that read stops at the working directory
    and no message is looked at.
    """
    if not codex_root.exists():
        return []
    grouped: dict[str, list] = {}
    for path in sorted(codex_root.rglob("*.jsonl")):
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size == 0:
            continue
        cwd = _first_cwd(path, require_session_meta=True)
        if not cwd:
            continue
        grouped.setdefault(cwd, []).append((path, stat))
    found = []
    for cwd, rows in grouped.items():
        newest = max(stat.st_mtime for _path, stat in rows)
        found.append(
            Candidate(
                folder=re.sub(r"[^A-Za-z0-9-]", "-", cwd),
                sessions=len(rows),
                megabytes=round(sum(stat.st_size for _p, stat in rows) / 1_048_576, 1),
                cwd=cwd,
                repo=_git_root(cwd),
                newest=_when(newest),
                source="Codex",
            )
        )
    return found


def merge(*groups: list[Candidate]) -> list[Candidate]:
    """One list of projects, however many agents worked in them.

    A project worked on with both agents is one project with one line in the
    allowlist, because it is one project. The counts add up and the sources are
    named so you can see where the history came from.
    """
    by_folder: dict[str, Candidate] = {}
    for group in groups:
        for candidate in group:
            held = by_folder.get(candidate.folder)
            if held is None:
                by_folder[candidate.folder] = candidate
                continue
            held.sessions += candidate.sessions
            held.megabytes = round(held.megabytes + candidate.megabytes, 1)
            held.newest = max(held.newest, candidate.newest)
            held.cwd = held.cwd or candidate.cwd
            held.repo = held.repo or candidate.repo
            if candidate.source not in held.source:
                held.source = f"{held.source} + {candidate.source}"
    return sorted(by_folder.values(), key=lambda c: -c.sessions)


def survey(transcripts_root: Path) -> list[Candidate]:
    """Every project folder, biggest first, with the repository it worked in."""
    found: list[Candidate] = []
    if not transcripts_root.exists():
        return found
    for entry in sorted(os.scandir(transcripts_root), key=lambda e: e.name):
        if not entry.is_dir():
            continue
        files = [
            child
            for child in os.scandir(entry.path)
            if child.is_file() and child.name.endswith(".jsonl") and child.stat().st_size > 0
        ]
        if not files:
            continue
        files.sort(key=lambda c: c.stat().st_mtime, reverse=True)
        total = sum(c.stat().st_size for c in files)
        cwd = _first_cwd(Path(files[0].path))
        found.append(
            Candidate(
                folder=entry.name,
                sessions=len(files),
                megabytes=round(total / 1_048_576, 1),
                cwd=cwd,
                repo=_git_root(cwd),
                newest=_when(files[0].stat().st_mtime),
            )
        )
    found.sort(key=lambda c: -c.sessions)
    return found


def _when(mtime: float) -> str:
    from datetime import datetime, timezone

    return datetime.fromtimestamp(mtime, timezone.utc).date().isoformat()


PROJECTS_HEAD = """# Which projects Paper Trail may read. One raw folder name per line.
#
# DEFAULT DENY. A project not named here is never opened, never counted, and
# never appears in a note. A project added to this machine tomorrow stays
# invisible until someone writes its name in this file.
#
# This is deliberately the opposite of a blocklist. A blocklist makes everything
# readable and relies on you remembering to carve things out, so a new private
# project leaks the moment it appears. Here, forgetting fails closed.
#
# Written by `paper-trail setup`, which read no messages to build it.
# Everything below is switched OFF. Delete the `# ` in front of a line to allow
# it, and leave anything private commented out.
#
# Think about what is in these conversations before you allow them: mailboxes,
# medical or legal papers, other people's data, anything under an agreement you
# signed. The tool cannot tell those apart. You can.
"""

REPOS_HEAD = """# Which repositories Paper Trail may open with git, and name in output.
#
# DEFAULT DENY, the same rule as projects.txt and for the same reason.
#
# This is a SECOND list because it answers a different question: which code may
# be named, not which conversations may be read. The sets are not the same. Work
# often lands in a repository other than the one the session was standing in.
#
# One absolute path per line, and it must be the repository root — the folder
# holding `.git`. A subfolder is not enough; work inside it is found through the
# root.
#
# Everything below is switched OFF. Delete the `# ` to allow one.
"""


def render_projects(candidates: list[Candidate], allow: bool = False) -> str:
    lines = [PROJECTS_HEAD]
    mark = "" if allow else "# "
    for candidate in candidates:
        where = candidate.cwd or "unknown working directory"
        lines.append(
            f"\n# {candidate.sessions} sessions · {candidate.megabytes} MB · "
            f"last used {candidate.newest} · {candidate.source}\n"
            f"# {where}\n"
            f"{mark}{candidate.folder}\n"
        )
    return "".join(lines)


def render_repos(candidates: list[Candidate], allow: bool = False) -> str:
    lines = [REPOS_HEAD]
    mark = "" if allow else "# "
    seen: dict[str, int] = {}
    for candidate in candidates:
        if not candidate.repo:
            continue
        seen[candidate.repo] = seen.get(candidate.repo, 0) + candidate.sessions
    for repo, sessions in sorted(seen.items(), key=lambda row: -row[1]):
        lines.append(f"\n# {sessions} sessions worked here\n{mark}{repo}\n")
    return "".join(lines)


def already_chosen(path: Path) -> bool:
    """Does this file already hold a real choice someone made?"""
    if not path.exists():
        return False
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line and not line.startswith("#"):
            return True
    return False
