"""Reading agent session files without loading them into memory.

Two agents write these files and they do not agree on anything except the
container. Claude Code writes one folder per working directory and one record
per turn with the text at `message.content`. Codex writes one folder per day, a
`session_meta` record holding the working directory, and the text at
`payload.content[].text`. Which one a file is written by is worked out by reading
its first record, not by where it sits or what it is called — a layout is a
convention and a convention changes, while a record either says `session_meta` or
it does not.

A session file is JSON Lines: one JSON object per line, appended as the
conversation happens. The biggest on this machine is 13 MB and there are over
three thousand of them, so everything here streams a line at a time and holds
only what it keeps.

The hard part is not parsing. It is telling apart the three things that all
arrive wearing the `user` role:

  1. what a person actually typed
  2. what the harness injected (tool results, reminders, skill bodies, hooks)
  3. what another agent sent (dispatch prompts, scheduled runs, inter-agent mail)

Only the first is a decision. The other two are plumbing, and counting them as
decisions is how a tool like this fills up with noise and gets abandoned.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .redact import redact

# Openings the harness writes on a person's behalf. Matched at the start of the
# message only, so a person quoting one of these phrases mid-sentence still counts.
HARNESS_PREFIXES = (
    "caveat:",
    "base directory for this skill:",
    "[request interrupted",
    "[image:",
    "<",
    "this session is being continued",
    "please continue the conversation",
    "analysis:",
    "the user sent a new message",
)

# Openings that mean another agent is talking, not a person.
#
# Only the general ones are shipped. The rest are yours: a machine running its
# own agents has its own dispatch vocabulary — a scheduler that opens with "run
# the nightly sweep", a pod that says "task 41 dispatched to" — and those
# phrases are as particular to a setup as its project names. Put them one per
# line in `_config/machine-prefixes.txt`, lowercase, matched at the start of a
# message only.
#
# The identity rule below catches most dispatches without any of this, because
# a script that opens a session almost always begins by saying who you are.
MACHINE_PREFIXES = (
    "you are headless",
    "reply with exactly:",
)


def read_machine_prefixes(path=None) -> tuple[str, ...]:
    """The shipped openings, plus whatever this machine adds."""
    from .places import config_dir

    path = path or (config_dir() / "machine-prefixes.txt")
    extra = []
    if path.exists():
        for raw in path.read_text(encoding="utf-8").splitlines():
            line = raw.strip().lower()
            if line and not line.startswith("#"):
                extra.append(line)
    return MACHINE_PREFIXES + tuple(extra)

# How an agent is told who it is. These words open 81 of the 81 dispatch prompts
# in this corpus — "You are the release scout running LOCALLY", "You are the
# nightly analyzer", "You are the build agent, following your CLAUDE.md" — and they
# only ever appear as the FIRST thing in a session, because that is what a
# dispatch is: a fresh session opened by a script that hands over an identity.
#
# The same words later in a conversation are a person talking to an agent, and
# they are some of the sharpest things in the corpus: "You are notoriously bad at
# estimating times", "You are a co-founder, you have the direction in permanent
# memory", "You are creating work for me!". Fifteen of those, all after the
# opening turn, none of them machine-written.
#
# So position is the whole rule, and it separates the two sets perfectly on real
# data: 81 in the first slot, every one a dispatch; 15 later, every one a person.
# A length cut would not have worked — the shortest dispatch is 755 characters
# and one of his replies is 1,494.
IDENTITY_OPENERS = ("you are", "you're", "you will be")

# Hook output injected above a person's message. The text after it is real, so
# these lines are stripped rather than causing the message to be dropped.
HOOK_MARKERS = (
    "[ambition-engine]",
    "[hygiene-guard]",
    "usersubmithook",
)


CLAUDE = "claude"
CODEX = "codex"


def detect_format(path: Path) -> str:
    """Which agent wrote this file. Read from the first record, not the path."""
    try:
        handle = path.open("r", encoding="utf-8", errors="ignore")
    except OSError:
        return CLAUDE
    with handle:
        for number, raw in enumerate(handle):
            raw = raw.strip()
            if not raw.startswith("{"):
                continue
            try:
                record = json.loads(raw)
            except (ValueError, TypeError):
                continue
            # The record must SAY it is session metadata. A substring test says
            # yes to any file whose first lines merely quote the words, and a
            # transcript is full of text about transcripts.
            if isinstance(record, dict) and record.get("type") == "session_meta":
                return CODEX
            if number > 3:
                break
    return CLAUDE


def _claude_turn(record: dict):
    """(role, text) from a Claude Code record, or None."""
    if record.get("type") != "user":
        return None
    body = record.get("message")
    if not isinstance(body, dict):
        return None
    text = _extract_text(body.get("content"))
    return ("user", text) if text else None


def _codex_turn(record: dict):
    """(role, text) from a Codex record, or None.

    Only `response_item` messages are turns. The rest of that file is function
    calls, reasoning traces and token counts — the machine talking to itself.
    """
    if record.get("type") != "response_item":
        return None
    payload = record.get("payload")
    if not isinstance(payload, dict) or payload.get("type") != "message":
        return None
    role = payload.get("role")
    if role not in ("user", "assistant"):
        return None
    parts = []
    for block in payload.get("content") or []:
        if isinstance(block, dict) and block.get("type") in ("input_text", "output_text"):
            parts.append(block.get("text", ""))
    text = " ".join(p for p in parts if p).strip()
    return (role, text) if text else None


@dataclass(frozen=True)
class Message:
    """One message that a person plausibly typed."""

    text: str
    timestamp: str
    session: str
    project: str
    line_number: int
    path: str = ""              # the file it was read from, kept rather than
                                # rebuilt later: only one agent's layout can be
                                # reconstructed from (project, session).
    source: str = "claude"

    @property
    def day(self) -> str:
        return self.timestamp[:10]


def _extract_text(content) -> str | None:
    """Pull plain text out of a message body, or None if it carries no text.

    A body is either a bare string or a list of typed blocks. A list holding a
    tool_result is the harness handing back output, never a person typing.
    """
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return None
    parts = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "tool_result":
            return None
        if block.get("type") == "text":
            parts.append(block.get("text", ""))
    joined = " ".join(p for p in parts if p).strip()
    return joined or None


def _strip_hooks(text: str) -> str:
    """Remove hook banners that sit above what the person typed."""
    lines = text.splitlines()
    kept = [
        line
        for line in lines
        if not any(marker in line.lower() for marker in HOOK_MARKERS)
    ]
    return "\n".join(kept).strip()


def is_harness_written(text: str) -> bool:
    lowered = text.lstrip().lower()
    return any(lowered.startswith(prefix) for prefix in HARNESS_PREFIXES)


def is_machine_written(text: str, prefixes: tuple[str, ...] | None = None) -> bool:
    lowered = text.lstrip().lower()
    return any(lowered.startswith(prefix) for prefix in (prefixes or read_machine_prefixes()))


def is_an_identity_handover(text: str) -> bool:
    """Does this message open by telling someone who they are?

    Only meaningful for the first message in a session. See IDENTITY_OPENERS.
    """
    lowered = text.lstrip().lower()
    return any(lowered.startswith(opener) for opener in IDENTITY_OPENERS)


def iter_typed_messages(
    path: Path,
    project: str,
    min_chars: int,
    max_chars: int,
    fmt: str | None = None,
    source: str = "claude",
) -> Iterator[Message]:
    """Yield the messages in one session file that a person plausibly typed.

    `max_chars` exists because pasting a document into the prompt is common and
    a pasted document is not a decision. `min_chars` drops "ok", "yes", "go" —
    real, but carrying nothing a note could hold.
    """
    session = path.stem
    spoken = 0
    fmt = fmt or detect_format(path)
    turn_of = _codex_turn if fmt == CODEX else _claude_turn
    try:
        handle = path.open("r", encoding="utf-8", errors="ignore")
    except OSError:
        return
    with handle:
        for line_number, raw in enumerate(handle, start=1):
            raw = raw.strip()
            if not raw or not raw.startswith("{"):
                continue
            try:
                record = json.loads(raw)
            except (ValueError, TypeError):
                continue
            turn = turn_of(record)
            if turn is None or turn[0] != "user":
                continue
            text = turn[1]
            text = _strip_hooks(text).strip()
            if not text:
                continue
            if is_harness_written(text) or is_machine_written(text):
                continue
            if len(text) < min_chars or len(text) > max_chars:
                continue
            if spoken == 0 and is_an_identity_handover(text):
                # A session that opens by assigning an identity was started by a
                # script, not by a person sitting down to talk.
                continue
            spoken += 1
            yield Message(
                # Cleaned here, where it is read, so no copy of it anywhere —
                # index, notes, a prompt — can carry a pasted key.
                text=redact(text),
                timestamp=str(record.get("timestamp", "")),
                session=session,
                project=project,
                line_number=line_number,
                path=str(path),
                source=source,
            )


def session_shape(path: Path) -> tuple[int, int]:
    """(user messages, assistant messages) without keeping any of their text.

    Used to spot dispatch sessions: one user message and a pile of assistant
    turns is an agent being given a job, not a person having a conversation.
    """
    users = 0
    assistants = 0
    try:
        handle = path.open("r", encoding="utf-8", errors="ignore")
    except OSError:
        return (0, 0)
    with handle:
        for raw in handle:
            if '"type":"user"' in raw or '"type": "user"' in raw:
                users += 1
            elif '"type":"assistant"' in raw or '"type": "assistant"' in raw:
                assistants += 1
    return (users, assistants)


# --- what a session touched ------------------------------------------------
#
# The three notes only need what a person typed. Joining a conversation to a
# commit needs two more things: when the session was open, and which code it had
# its hands on. Both are read here, in one more streaming pass, without keeping
# any of the conversation.

# Written by hand rather than parsed, because this runs over every line of 1.6 GB
# and json.loads on all of it costs minutes. Whitespace-tolerant on purpose: the
# files are compact today, and a pretty-printed one would otherwise read as a
# session with no clock and no working directory — which looks like an empty
# result, not a broken reader. The stranger test found exactly that.
TIMESTAMP = re.compile(r'"timestamp"\s*:\s*"([^"]*)"')
CWD = re.compile(r'"cwd"\s*:\s*"([^"]*)"')
# How many paths one session may contribute. A session that lists a whole tree
# should not be able to grow the index without bound; 4000 is far above the
# busiest real session measured (a few hundred).
MAX_PATHS_PER_SESSION = 4000


@dataclass
class Footprint:
    """When a session was open, and which allowed repositories it touched."""

    session: str
    project: str
    cwd: str = ""
    start: str = ""
    end: str = ""
    repos: list[str] = None
    files: list[str] = None

    def __post_init__(self):
        if self.repos is None:
            self.repos = []
        if self.files is None:
            self.files = []


def path_gate(allowed_roots: list[str]) -> tuple[str, "re.Pattern | None"]:
    """A cheap substring test and a regex, both built from the allowed roots.

    Every allowed repository on this machine sits under one parent, so a single
    substring check throws away most lines before any regex runs. If the roots
    ever stop sharing a prefix the gate empties and every line is examined —
    slower, never wrong.
    """
    if not allowed_roots:
        return ("", None)
    prefix = os.path.commonprefix(allowed_roots)
    prefix = prefix[: prefix.rfind("/") + 1] if "/" in prefix else ""
    if len(prefix) < 8:
        return ("", re.compile(r"/[A-Za-z0-9._+@~/-]{4,}"))
    return (prefix, re.compile(re.escape(prefix) + r"[A-Za-z0-9._+@~/-]*"))


def session_footprint(
    path: Path,
    project: str,
    allowed_roots: list[str],
    repo_for_path,
) -> Footprint:
    """Read one session for its time span and the repositories it worked in.

    Nothing from the conversation is kept. Paths outside the allowed
    repositories are dropped at the moment they are seen rather than filtered
    later, so a path this tool may not name never enters the index at all.
    """
    gate, pattern = path_gate(allowed_roots)
    footprint = Footprint(session=path.stem, project=project)
    repos: set[str] = set()
    files: set[str] = set()
    first = ""
    last = ""
    try:
        handle = path.open("r", encoding="utf-8", errors="ignore")
    except OSError:
        return footprint
    with handle:
        for raw in handle:
            found = TIMESTAMP.search(raw)
            if found:
                stamp = found.group(1)
                if stamp:
                    if not first:
                        first = stamp
                    last = stamp
            if not footprint.cwd:
                found = CWD.search(raw)
                if found:
                    footprint.cwd = found.group(1)
            if pattern is None:
                continue
            if gate and gate not in raw:
                continue
            if len(files) >= MAX_PATHS_PER_SESSION:
                continue
            for found in pattern.findall(raw):
                candidate = found.rstrip("/.,;:")
                repo = repo_for_path(candidate, allowed_roots)
                if repo is None:
                    continue
                repos.add(repo)
                if candidate != repo:
                    files.add(candidate)
    footprint.start = first
    footprint.end = last if last >= first else first
    footprint.repos = sorted(repos)
    footprint.files = sorted(files)
    return footprint
