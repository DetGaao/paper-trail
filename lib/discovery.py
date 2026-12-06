"""Which session files this tool is allowed to open.

Default deny. Nothing is read unless its project is named in
`_config/projects.txt`. A project added to the machine tomorrow is invisible
until someone writes its name down.

This is deliberately the opposite of an exclusion list. An exclusion list makes
everything readable and relies on you remembering to carve things out, so a new
private project leaks the moment it appears. Here, forgetting fails closed.

The same shape as any component that owns a boundary: it publishes what may be
reached and stays blind to everything else, rather than being handed everything
and asked to look away.
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from functools import lru_cache

from .transcripts import CODEX, detect_format
from pathlib import Path

from .places import REPO_ROOT, config_dir


def projects_path() -> Path:
    return config_dir() / "projects.txt"


def repos_path() -> Path:
    return config_dir() / "repos.txt"


CWD_KEY = re.compile(r'"cwd"\s*:\s*"([^"]*)"')


class NothingAllowed(RuntimeError):
    """Raised when no project has been allowed, so there is nothing to read."""


@dataclass(frozen=True)
class SessionFile:
    """One agent session on disk. `project` is the folder it sits in."""

    path: Path
    project: str
    size: int
    mtime: float
    source: str = "claude"

    def fingerprint(self) -> str:
        return f"{self.size}:{int(self.mtime)}"


def read_allowlist(projects_file: Path | None = None) -> list[str]:
    """The project folder names this tool may open. Order is not meaningful."""
    path = projects_file or projects_path()
    if not path.exists():
        return []
    allowed = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        allowed.append(line)
    return allowed


def is_allowed(project: str, allowlist: list[str]) -> bool:
    """Exact folder-name match only.

    No globbing and no prefix matching on purpose: a prefix rule that reads as
    narrow ("allow reports*") quietly widens the moment a folder called
    reports-private appears next to it.
    """
    return project in allowlist


def project_key(cwd: str) -> str:
    """The folder name Claude Code would have given this working directory.

    Codex files off the date instead of the project, so its sessions have no
    folder to be allowed by. Rather than a second allowlist with a second set of
    names, its sessions are given the name Claude Code would have used for the
    same directory: every character that is not a letter, a digit or a dash
    becomes a dash. `/Users/you/code/invoices` is
    `-Users-you-code-invoices` under both agents, so one line in projects.txt
    allows a project's whole history whoever wrote it.
    """
    return re.sub(r"[^A-Za-z0-9-]", "-", cwd)


def session_cwd(path: Path, limit: int = 200) -> str:
    """The working directory a session ran in, read from its own records.

    Reads forward only until it finds one, and reads nothing else. This is the
    one place a file is opened before its project has been allowed, because
    there is no other way to learn which project it belongs to — and a directory
    path is not a conversation.
    """
    try:
        handle = path.open("r", encoding="utf-8", errors="ignore")
    except OSError:
        return ""
    with handle:
        for number, raw in enumerate(handle):
            found = CWD_KEY.search(raw)
            if found and found.group(1):
                return found.group(1)
            if number > limit:
                break
    return ""


def colliding_directories(pairs: list[tuple[str, str]]) -> dict[str, list[str]]:
    """Allowed names that more than one real directory maps to.

    The name comes from the directory with every character that is not a letter,
    a digit or a dash turned into a dash, which is what Claude Code does — so
    `~/code/my-app` and `~/code/my_app` are one name. Allowing one allows the
    other. That ambiguity is in the naming scheme and cannot be fixed here
    without a second, incompatible list, so it is detected and said out loud
    instead of left to be discovered.
    """
    seen: dict[str, set] = {}
    for key, cwd in pairs:
        seen.setdefault(key, set()).add(cwd)
    return {key: sorted(cwds) for key, cwds in seen.items() if len(cwds) > 1}


def find_codex_sessions(codex_root: Path, allowlist: list[str]) -> list[SessionFile]:
    """Codex sessions, for allowed projects only.

    Codex stores by date, so which project a file belongs to is only knowable
    from inside it. Every `.jsonl` under the root is offered its own first
    records; anything that does not name a working directory is not a session and
    is skipped. Nothing beyond that is read unless the project is allowed.
    """
    sessions: list[SessionFile] = []
    if not allowlist or not codex_root.exists():
        return sessions
    for path in sorted(codex_root.rglob("*.jsonl")):
        try:
            stat = path.stat()
        except OSError:
            continue
        if stat.st_size == 0:
            continue
        # A session, not merely a file with a working directory in it. Codex
        # keeps other things under the same root — a global prompt history
        # spanning every project, an index, plugin fixtures — and admitting a
        # file for containing `"cwd"` would hold only until one of those gained
        # the field. Then one file of every project's prompts is indexed as one
        # allowed project.
        if detect_format(path) != CODEX:
            continue
        cwd = session_cwd(path, limit=5)
        if not cwd:
            continue
        project = project_key(cwd)
        if not is_allowed(project, allowlist):
            continue
        sessions.append(
            SessionFile(
                path=path,
                project=project,
                size=stat.st_size,
                mtime=stat.st_mtime,
                source="codex",
            )
        )
    return sessions


def find_sessions(
    transcripts_root: Path,
    allowlist: list[str],
) -> list[SessionFile]:
    """Every readable session file, for allowed projects only.

    Files are located by listing directories. A directory that is not allowed is
    never descended into, so its contents are not read, stat-ed or named.
    """
    if not allowlist:
        raise NothingAllowed(
            f"No projects are allowed, so there is nothing to read.\n"
            f"  Fix: run `paper-trail setup`, then allow what you want read in\n"
            f"       {projects_path()}\n"
            f"  See what is available: paper-trail projects"
        )

    sessions: list[SessionFile] = []
    if not transcripts_root.exists():
        return sessions

    for entry in sorted(os.scandir(transcripts_root), key=lambda e: e.name):
        if entry.is_symlink() or not entry.is_dir():
            continue
        if not is_allowed(entry.name, allowlist):
            continue
        for child in sorted(os.scandir(entry.path), key=lambda e: e.name):
            if not child.name.endswith(".jsonl"):
                continue
            # A symlink sitting in an allowed folder is not that project's
            # transcript, whatever it is named. Following it reads another
            # project's conversation and files it under this one's name.
            if child.is_symlink():
                continue
            if not child.is_file():
                continue
            stat = child.stat()
            if stat.st_size == 0:
                continue
            sessions.append(
                SessionFile(
                    path=Path(child.path),
                    project=entry.name,
                    size=stat.st_size,
                    mtime=stat.st_mtime,
                )
            )
    return sessions


def list_candidates(transcripts_root: Path, allowlist: list[str]) -> list[tuple[str, bool, int]]:
    """Project folders on disk, with whether each is allowed and how many files it holds.

    Counts come from listing the directory, not from opening anything. This is
    how you decide what to allow without the tool having read it first.
    """
    rows: list[tuple[str, bool, int]] = []
    if not transcripts_root.exists():
        return rows
    for entry in sorted(os.scandir(transcripts_root), key=lambda e: e.name):
        if not entry.is_dir():
            continue
        count = sum(
            1
            for child in os.scandir(entry.path)
            if child.is_file() and child.name.endswith(".jsonl")
        )
        rows.append((entry.name, is_allowed(entry.name, allowlist), count))
    return rows


def shared_prefix(folders: list[str]) -> str:
    """The leading part every project folder has in common, cut at a dash.

    Claude Code stores a session's working directory with every separator turned
    into a dash, so `/Users/you/code/invoices` lands as
    `-Users-you-code-invoices`. Everyone's folders therefore share a long,
    meaningless head that is theirs alone. This works it out from the folders on
    hand instead of knowing anything about whose machine it is running on.
    """
    if len(folders) < 2:
        return ""
    prefix = os.path.commonprefix(folders)
    cut = prefix.rfind("-")
    return prefix[: cut + 1] if cut > 0 else ""


def readable_project_name(folder: str, prefix: str = "") -> str:
    """What to call a project in output.

    With no prefix given it strips the leading dash and nothing else, which is
    always safe and sometimes ugly. Callers that hold the whole list pass
    `shared_prefix(...)` and get short names.
    """
    name = folder[len(prefix) :] if prefix and folder.startswith(prefix) else folder
    name = name.strip("-")
    return name or folder


# --- repositories ---------------------------------------------------------
#
# A second allowlist, answering a different question. `projects.txt` says which
# conversations may be read; `repos.txt` says which code may be opened with git
# and named in the output. The two sets genuinely differ: the repository this
# tool lives in has no transcript folder of its own, and the vault holding the
# plans is not a conversation at all.




class RepoNotAllowed(RuntimeError):
    """Raised when asked about a path outside every allowed repository."""


def read_repo_allowlist(repos_file: Path | None = None) -> list[str]:
    """Repository roots this tool may run git in. Absolute paths, no trailing slash."""
    path = repos_file or repos_path()
    if not path.exists():
        return []
    roots = []
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        roots.append(line.rstrip("/"))
    return roots


@lru_cache(maxsize=64)
def _prefixes(roots: tuple[str, ...]) -> tuple[tuple[str, str], ...]:
    """Every spelling of each allowed root, longest first, mapped to the real one.

    A path has more than one spelling whenever a symlink is involved, and git and
    the transcripts disagree about which to use: git always answers with the
    resolved path, while a session records the directory as it was typed. On this
    platform `/tmp` is a link to `/private/tmp`, so a repository under it matched
    nothing at all — no join, no `why`, and no error to explain why. Anyone whose
    code sits under a symlinked path would have seen an empty tool and assumed
    there was nothing to find.
    """
    pairs = {}
    for root in roots:
        pairs[root] = root
        real = os.path.realpath(root)
        if real != root:
            pairs[real] = root
    return tuple(sorted(pairs.items(), key=lambda pair: -len(pair[0])))


def repo_for_path(path: str, allowed_roots: list[str]) -> str | None:
    """The allowed repository a path belongs to, or None.

    Longest match wins, so a repository nested inside another is attributed to
    the inner one. Matching is on directory boundaries only: `/a/b-other` is not
    inside `/a/b`, and a rule that missed that would quietly widen the moment a
    folder was created next to an allowed one — the same failure `is_allowed`
    avoids by refusing prefix matches on project names.
    """
    # Normalised first. A prefix test on the raw string accepts
    # `/repos/alpha/../private/secrets.py` as being inside `/repos/alpha`, and
    # that path then lands in the index as an allowed one.
    path = os.path.normpath(path)
    for prefix, canonical in _prefixes(tuple(allowed_roots)):
        if path == prefix or path.startswith(prefix + "/"):
            return canonical
    return None


def repo_label(root: str) -> str:
    """What to call a repository in output: its folder name, plus its parent
    when that parent is what tells two of them apart (`services/billing`)."""
    parts = [p for p in root.rstrip("/").split("/") if p]
    if not parts:
        return root
    if len(parts) >= 2 and parts[-2] == "agents":
        return f"{parts[-2]}/{parts[-1]}"
    return parts[-1]
