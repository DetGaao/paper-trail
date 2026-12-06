"""Joining what was said to what changed.

The three notes answer "what did I decide". This module answers the question
underneath it: **why is this file like this?**

The join is arithmetic, not judgement. A conversation happened between two
timestamps. A commit landed at a timestamp. If the conversation was working in
that repository and the commit landed while it was open, the commit belongs to
whatever was said just before it. No model, no embedding, no guess about
meaning — two clocks and a set of file paths.

Three things make it harder than that sentence sounds, and each is handled here:

1. **The clocks disagree.** Session files stamp UTC with a `Z`. Git stamps local
   time with an offset. Comparing the strings, or comparing a naive datetime to
   an aware one, silently produces zero matches — which reads as "there is
   nothing to find" rather than "the comparison is broken". Everything is
   converted to epoch seconds at the edge.

2. **Work does not land in the repository you are standing in.** The session
   that built this tool ran in `toolbox` and committed to `paper-trail` and
   `notes-repo`. Joining on the working directory alone would have missed every
   commit this tool exists to explain. So a session claims a repository by
   *evidence*: the repository's path appeared in it.

3. **Several conversations run at once on this machine.** Time alone would hand
   a commit to whichever session happened to be open. A commit is therefore
   attributed on file-level evidence where it exists — the changed file was
   named in that conversation — and marked `weak` where only the repository
   matches. Contested commits say how many other sessions were also live.
"""

from __future__ import annotations

import subprocess
from dataclasses import dataclass, field
from datetime import datetime, timezone

from .redact import redact

RECORD = "\x01"
FIELD = "\x1f"


@dataclass(frozen=True)
class Commit:
    """One commit, with the files it touched, in one allowed repository."""

    sha: str
    when: str                       # as git reports it, local time with offset
    epoch: float                    # UTC seconds, which is what may be compared
    subject: str
    repo: str
    files: tuple[str, ...]          # repository-relative

    @property
    def short(self) -> str:
        return self.sha[:7]

    @property
    def day(self) -> str:
        return self.when[:10]

    @property
    def file_count_label(self) -> str:
        if not self.files:
            return "no files (an empty or merge commit)"
        shown = ", ".join(self.files[:3])
        if len(self.files) > 3:
            return f"{shown} +{len(self.files) - 3} more"
        return shown


def to_epoch(stamp: str) -> float | None:
    """Seconds since the epoch, UTC, from either clock's way of writing a time.

    Accepts `2026-08-21T03:41:30.475Z` (how a session file writes it) and
    `2026-08-21T10:41:09+07:00` (how git writes it). Those two are the same
    moment. Returns None rather than raising, because one unparseable timestamp
    in a 1.6 GB corpus should drop one record, not the run.
    """
    if not stamp:
        return None
    text = stamp.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        moment = datetime.fromisoformat(text)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return moment.timestamp()


def _run_git(repo: str, args: list[str]) -> str:
    """Git, with no interactive anything and no pager. Empty string on failure."""
    try:
        done = subprocess.run(
            ["git", "-C", repo, "--no-pager", *args],
            capture_output=True,
            text=True,
            timeout=60,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    if done.returncode != 0:
        return ""
    return done.stdout


def _parse_log(output: str, repo: str) -> list[Commit]:
    commits: list[Commit] = []
    for chunk in output.split(RECORD):
        chunk = chunk.strip("\n")
        if not chunk:
            continue
        head, _, body = chunk.partition("\n")
        parts = head.split(FIELD)
        if len(parts) < 3:
            continue
        sha, when, subject = parts[0], parts[1], FIELD.join(parts[2:])
        files = []
        for line in body.splitlines():
            if not line.strip():
                continue
            cells = line.split("\t")
            if len(cells) != 3:
                continue
            name = cells[2]
            # A rename arrives as `old => new` inside braces. Keep the new name;
            # it is the one that exists to be asked about.
            if " => " in name:
                name = name.split(" => ")[-1].replace("}", "").strip()
            files.append(name)
        epoch = to_epoch(when)
        if epoch is None:
            continue
        commits.append(
            Commit(
                sha=sha,
                when=when,
                epoch=epoch,
                subject=subject.strip(),
                repo=repo,
                files=tuple(files),
            )
        )
    return commits


_PRETTY = f"--pretty=format:{RECORD}%H{FIELD}%aI{FIELD}%s"


def since_stamp(earliest: str, days_before: int = 1) -> str:
    """A `--since` value git reads the way you meant it.

    Git parses a bare `2026-06-02` with its approximate-date reader, which fills
    in the CURRENT time of day. Asking for commits since a date therefore hides
    everything committed earlier in the morning than the moment you asked — a
    silent truncation on the boundary day, with nothing to show that a commit was
    dropped. A full timestamp with a zone is read exactly, and a day of margin
    means the boundary cannot bite at all.
    """
    moment = to_epoch(earliest)
    if moment is None:
        return ""
    return datetime.fromtimestamp(moment - days_before * 86400, timezone.utc).isoformat()


def commits_in(repo: str, since: str | None = None) -> list[Commit]:
    """Every commit in a repository, on every branch, newest first.

    `--all` on purpose. Work sits on a feature branch for days before it merges,
    and a commit that only exists on a branch is still the answer to "why is
    this file like this".
    """
    args = ["log", "--all", "--numstat", "--no-renames", _PRETTY]
    if since:
        args.append(f"--since={since}")
    return _parse_log(_run_git(repo, args), repo)


def commits_touching(repo: str, relative_path: str, limit: int = 20) -> list[Commit]:
    """The commits that changed one file, newest first.

    Tries the renamed history first. `--follow` is the only way to see the life
    of a file that was moved, and it only works one path at a time and only
    along HEAD, so a file that lives on a branch falls through to `--all`.
    """
    followed = _parse_log(
        _run_git(
            repo,
            ["log", "--follow", "--numstat", f"--max-count={limit}", _PRETTY, "--", relative_path],
        ),
        repo,
    )
    if followed:
        return followed
    return _parse_log(
        _run_git(
            repo,
            ["log", "--all", "--numstat", "--no-renames", f"--max-count={limit}", _PRETTY, "--", relative_path],
        ),
        repo,
    )


def with_full_file_lists(repo: str, commits: list[Commit]) -> list[Commit]:
    """Replace each commit's file list with everything it actually changed.

    `git log -- <path>` filters the numstat to the path you asked about, so a
    nineteen-file commit comes back claiming it touched one file. Reporting that
    number would be the same defect as a count named for the whole and computed
    from a subset, which this codebase has already shipped once. One `git show`
    covers every commit in the answer.
    """
    if not commits:
        return commits
    output = _run_git(
        repo, ["show", "--numstat", "--no-renames", _PRETTY, *[c.sha for c in commits]]
    )
    full = {c.sha: c.files for c in _parse_log(output, repo)}
    return [
        Commit(
            sha=c.sha,
            when=c.when,
            epoch=c.epoch,
            subject=c.subject,
            repo=c.repo,
            files=full.get(c.sha, c.files),
        )
        for c in commits
    ]


def diff_of(commit: Commit, budget: int) -> str:
    """What a commit actually changed, trimmed to a budget.

    The subject line is a claim about the change; the diff is the change. Asking
    which sentence in a conversation caused a commit without showing the diff is
    asking about a title.

    Redacted before it is cut: a secret split by the cut has lost the part its
    pattern needs, and the cut text would carry the rest of it out.
    """
    text = redact(
        _run_git(
            commit.repo,
            ["show", "--no-color", "--stat", "--patch", "--no-renames", commit.sha],
        )
    )
    if len(text) <= budget:
        return text
    return text[:budget] + "\n… diff truncated here; the first hunks are the substance."


# --- the join -------------------------------------------------------------


@dataclass
class Claim:
    """One session's case for owning one commit."""

    session: str
    project: str
    strength: str                   # "strong" when the changed file was named
    distance: float                 # seconds between the commit and what was said
    entry_key: str = ""             # the finding it lands on, if any
    contested: int = 0              # other sessions also live in that repo


STRONG = "strong"
WEAK = "weak"


def _has_file_evidence(commit: Commit, touched: set[str]) -> bool:
    return any(f"{commit.repo}/{name}" in touched for name in commit.files)


def claims_for(commit: Commit, spans, grace_seconds: float) -> list[Claim]:
    """Which sessions could have produced this commit.

    Time is necessary and nowhere near sufficient. Twenty-two always-on servers
    run on this machine, and a session-start hook prints a list of every agent's
    launcher, so *mentioning* a repository proves nothing — the session that
    built this tool mentions fourteen of them and committed to three.

    So a session must have had its hands on the code, in one of two ways:

      strong  one of the files the commit changed was named in the session
      weak    the commit is in the repository the session was standing in

    A repository that merely appears in the text, with no file touched and no
    working directory to back it up, is not a claim at all. That rule is what
    keeps a printed list of launchers from claiming every commit on the disk.
    """
    out: list[Claim] = []
    for span in spans:
        if span.start_epoch is None or span.end_epoch is None:
            continue
        if not (span.start_epoch - grace_seconds <= commit.epoch <= span.end_epoch + grace_seconds):
            continue
        if _has_file_evidence(commit, set(span.files)):
            strength = STRONG
        elif commit.repo == span.cwd_repo:
            strength = WEAK
        else:
            continue
        out.append(
            Claim(
                session=span.session,
                project=span.project,
                strength=strength,
                distance=abs(commit.epoch - span.end_epoch),
            )
        )
    return out


def best_claim(claims: list[Claim]) -> Claim | None:
    """File evidence beats time. Among equals, the closest conversation wins."""
    if not claims:
        return None
    ranked = sorted(claims, key=lambda c: (0 if c.strength == STRONG else 1, c.distance))
    winner = ranked[0]
    winner.contested = len(claims) - 1
    return winner
