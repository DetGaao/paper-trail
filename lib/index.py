"""Building the index, and working out what was never picked back up.

Two jobs. The first is mechanical: walk every allowed session, pull out the
messages a person typed, and run the signal patterns over them.

The second is the one the product exists for. A deferral only matters if
nothing later dealt with it, so each loose end is checked against every message
that came after it in the same project. If a later message talks about the same
distinctive things, the item was probably picked up. If nothing does, it was
probably dropped.

"Probably" is doing real work in those sentences and the output says so. This is
a signal, not a verdict: the item is shown either way, marked with what was
found. A check that silently deletes its own candidates is worse than no check,
because the gap it leaves is invisible.
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from . import provenance, signals
from .discovery import SessionFile, readable_project_name, repo_for_path, shared_prefix
from .transcripts import Message, iter_typed_messages, session_footprint

from .places import state_dir, write_state
from .redact import redact

STATE_DIR = state_dir()
STATE_FILE = STATE_DIR / "index.json"
SPANS_FILE = STATE_DIR / "sessions.json"

STOPWORDS = {
    "about", "after", "again", "all", "also", "and", "any", "are", "because",
    "been", "before", "being", "between", "both", "but", "can", "come", "could",
    "did", "does", "doing", "done", "down", "each", "even", "every", "first",
    "from", "get", "give", "going", "good", "got", "have", "here", "how",
    "into", "its", "just", "know", "let", "like", "look", "made", "make",
    "many", "more", "most", "much", "need", "next", "not", "now", "off", "one",
    "only", "other", "our", "out", "over", "own", "please", "put", "really",
    "right", "same", "say", "see", "should", "since", "some", "still", "such",
    "sure", "take", "than", "that", "the", "their", "them", "then", "there",
    "these", "they", "thing", "things", "think", "this", "those", "through",
    "time", "too", "two", "under", "until", "use", "used", "very", "want",
    "was", "way", "well", "were", "what", "when", "where", "which", "while",
    "who", "why", "will", "with", "work", "would", "you", "your", "yes", "session",
    "back", "thats", "dont", "lets", "cant", "wont", "didnt", "something",
    "anything", "everything", "nothing", "actually", "probably", "maybe",
    # The vocabulary of deferral itself. Two messages both saying "let's pick
    # that up" share these words and nothing else, so counting them would mark
    # every loose end as answered by the next loose end.
    "pick", "picked", "park", "parked", "pin", "note", "noted", "later",
    "another", "handle", "handled", "sort", "wrap",
    # Same idea, found the same way: these are how a deferral is phrased, not
    # what it is about. "Can you remember this as a task" and "I think we keep
    # it alive and revisit first thing tomorrow" name nothing between them, and
    # counting these words as a subject stopped both from inheriting the real
    # one from the message before.
    "remember", "task", "tasks", "revisit", "alive", "keep",
}

WORD = re.compile(r"[a-z][a-z0-9\-]{3,}")

# Words about running the session rather than about the work.
#
# The first real scan found that most deferrals are "let's wrap up and start a
# new session", which postpones nothing — it ends a conversation. Those matches
# are real, so they are not deleted. They are separated, because burying four
# genuine dropped items under sixty housekeeping lines is the same as losing
# them.
#
# The test is whether anything is left once these are removed. "Let's wrap now,
# I start a new session and we start with the landing page" keeps `landing` and
# `page`, so it names work. "Ok, let's wrap up then, and I start a new session"
# keeps nothing, so it names none.
SESSION_ADMIN = {
    "session", "sessions", "handover", "handovers", "prompt", "prompts",
    "context", "window", "windows", "restart", "restarting", "resart",
    "computer", "laptop", "machine", "tomorrow", "morning", "tonight",
    "today", "formally", "momentum", "progress", "continue", "wrapup",
    "startup", "explain", "informed", "quick", "short", "warp", "knows",
    "detailed", "survives", "liner", "status", "shut", "save", "start",
    "started", "starts", "give", "want", "make", "run", "provided",
    "perfect", "also", "last", "gonna", "again",
    # Words that sound like content and carry none. Five of the fifteen open
    # loops left after the wrap-up rule were held up by exactly these:
    # "make sure all the important stuff survives and the next session has all
    # the context and information it needs", "Next questions in a new session
    # when they arise?".
    "important", "information", "stuff", "proper", "questions", "arise",
    "formal", "momentum", "lose", "quickly", "whole", "ever", "course",
}

# A loose end has to name at least this many things to count as naming work.
# Two, because one surviving word is usually a typo or a stray adjective.
SUBJECT_TERMS_FOR_REAL_WORK = 2

# Asking to end the session. Not asking for work to be done later.
#
# Stripping session-admin words was not enough on its own. "Then I want you to
# wrap up and I start a new session, we FIX what is broken first then we start
# this testing over" keeps `fix` and `testing`, so it reads as naming work — but
# nothing was deferred there. The work words are describing what the NEXT
# session should do, which is what a handover is for.
#
# Seven of the twenty-two open loops on the first real run were this shape.
# Every phrase below is quoted from one of them.
WRAP_UP_REQUEST = re.compile(
    r"\bwrap[- ]?up\b|\bwrap (?:it |this |up)\b"
    r"|\bhandover\b"
    r"|\b(?:restart|reboot) (?:my |the )?(?:computer|laptop|machine)\b"
    r"|\bshut down (?:my |the )?(?:computer|laptop|machine)\b",
    re.IGNORECASE,
)

# ... unless the same sentence also asks for something to be kept. "Can you
# remember this as a task for next session then wrap up to a proper handover"
# is both, and the half that matters is the half that says write it down.
KEEP_THIS_ANYWAY = {"remember-task", "add-to-list", "pin", "park"}


def is_a_wrap_up_request(sentence: str, matched: list[str]) -> bool:
    if any(pattern in KEEP_THIS_ANYWAY for pattern in matched):
        return False
    return bool(WRAP_UP_REQUEST.search(sentence))


def distinctive_terms(text: str) -> set[str]:
    """The words in a sentence that could identify it again later.

    Short and common words are stripped, because two messages sharing "the" and
    "next" share nothing. What survives is nouns and names, which is what a
    follow-up would repeat.
    """
    return {w for w in WORD.findall(text.lower()) if w not in STOPWORDS}


@dataclass
class Entry:
    """One finding, with everything needed to check it by hand."""

    kind: str
    confidence: str
    matched: list[str]
    quote: str
    subject: str
    project: str
    project_label: str
    session: str
    session_path: str = ""      # where to reopen it. Rebuilding this from
                                # (project, session) only works for one agent.
    source: str = "claude"
    timestamp: str = ""
    line_number: int = 0
    followed_up: str = ""          # date of the message that appears to answer it
    followed_up_quote: str = ""
    terms: list[str] = field(default_factory=list)
    routine: bool = False          # housekeeping, not work that was dropped
    refers_to: str = ""            # the message this one points back at
    repeat: bool = False           # the person said this had been said before
    first_seen: str = ""           # the scan that first saw it, so a second
                                   # read can show only what changed
    changes: list[dict] = field(default_factory=list)  # commits that followed it
    transcript_gone: bool = False  # kept from an earlier scan; the session file
                                   # has since been deleted (Claude Code removes
                                   # old ones), so it cannot be reopened

    @property
    def day(self) -> str:
        return self.timestamp[:10]

    def key(self) -> str:
        # The project is part of the identity. Without it two findings on the
        # same line of two files with the same name share a key, and a cached
        # explanation written for one can be printed against the other — across
        # a boundary that is supposed to hold.
        return f"{self.project}:{self.session}:{self.line_number}:{self.kind}"


def names_work(subject: str) -> bool:
    """Does this sentence name something, or only the session it happened in?"""
    return len(distinctive_terms(subject) - SESSION_ADMIN) >= SUBJECT_TERMS_FOR_REAL_WORK


def _entries_from_message(
    msg: Message, context_chars: int, previous: str = "", prefix: str = ""
) -> list[Entry]:
    """Findings in one message, using the message before it when needed.

    "Ok noted, let's pick that up next session" names nothing on its own. The
    thing being put off was in the message before it, because that is how people
    write: the deferral is the reply, and "that" points backwards.

    Judging such a sentence on its own words files the most valuable finding in
    the pile as housekeeping. This is exactly what happened to the tunnel
    question, which is the example the whole product was pitched on.
    """
    found = signals.scan(msg.text, context_chars)
    label = readable_project_name(msg.project, prefix)
    entries = []
    for f in found:
        # The full sentence, never the trimmed subject. A trimmed sentence ends
        # mid-word and the half-word matches nothing.
        own = f.sentence or f.subject
        terms = distinctive_terms(own)
        refers_to = ""
        # Only a strong deferral may borrow its subject from the message before.
        # "Let's pick that up" points backwards and means it. "Start a new
        # session" is how a conversation ends, and letting it inherit a subject
        # promotes every wrap-up line into a dropped task.
        if (
            f.kind == signals.LOOSE_END
            and f.confidence == signals.STRONG
            and not names_work(own)
            and previous
        ):
            inherited = distinctive_terms(previous)
            if len(inherited - SESSION_ADMIN) >= SUBJECT_TERMS_FOR_REAL_WORK:
                terms = inherited
                refers_to = " ".join(previous.split())[:300]
        entries.append(
            Entry(
                refers_to=refers_to,
                session_path=msg.path,
                source=msg.source,
                repeat=f.repeat,
                kind=f.kind,
                confidence=f.confidence,
                matched=f.matched,
                quote=f.quote,
                subject=f.subject,
                project=msg.project,
                project_label=label,
                session=msg.session,
                timestamp=msg.timestamp,
                line_number=msg.line_number,
                terms=sorted(terms - SESSION_ADMIN),
                routine=(
                    f.kind == signals.LOOSE_END
                    # A deferral that inherited its subject from the message
                    # before it is never housekeeping: something real was named,
                    # one line earlier. "Sorry have to run, can we wrap up, let's
                    # pick this up the next session please" is the whole reason
                    # this product exists, and it says wrap up in the same
                    # breath.
                    and not refers_to
                    and (not names_work(own) or is_a_wrap_up_request(own, f.matched))
                ),
            )
        )
    return entries


def build(
    sessions: list[SessionFile],
    min_chars: int,
    max_chars: int,
    context_chars: int,
    progress=None,
) -> tuple[list[Entry], list[tuple[str, str, str]]]:
    """Scan every session. Returns (findings, timeline).

    `timeline` is every typed message reduced to (project, timestamp, text),
    kept so follow-ups can be checked without opening the files a second time.
    """
    entries: list[Entry] = []
    timeline: list[tuple[str, str, str]] = []
    prefix = shared_prefix(sorted({s.project for s in sessions}))
    for number, session in enumerate(sessions, start=1):
        if progress and number % 200 == 0:
            progress(number, len(sessions))
        previous = ""
        for msg in iter_typed_messages(
            session.path, session.project, min_chars, max_chars, source=session.source
        ):
            timeline.append((msg.project, msg.timestamp, msg.text))
            entries.extend(_entries_from_message(msg, context_chars, previous, prefix))
            previous = msg.text
    entries.sort(key=lambda e: (e.timestamp, e.session, e.line_number))
    timeline.sort(key=lambda row: (row[0], row[1]))
    return entries, timeline


def term_frequency(timeline: list[tuple[str, str, str]]) -> dict[str, int]:
    """How many messages each word appears in, across everything read.

    Used to tell a name from a noun. "exportly" in two messages means those two
    messages are about the same thing. "project" in four hundred means nothing.
    """
    counts: dict[str, int] = {}
    for _project, _timestamp, text in timeline:
        for term in distinctive_terms(text):
            counts[term] = counts.get(term, 0) + 1
    return counts


def mark_followups(
    entries: list[Entry],
    timeline: list[tuple[str, str, str]],
    shared_terms_required: int,
    rare_term_max_messages: int,
) -> None:
    """Fill in `followed_up` for loose ends that something later addressed.

    Two ways to qualify, and the second one is why this works at all:

      1. enough words in common, or
      2. one *rare* word in common

    Counting words alone fails on short subjects. "Tee up the Exportly spike"
    yields two words; the follow-up next day said "if exportly covers invoicer
    then fine, let's downgrade", which shares exactly one. Demanding three made
    it unmatchable — and because most findings carry two or three words, that
    threshold meant **nothing could ever be marked handled**. The report said
    zero, which read as "you finish nothing" rather than "the rule is broken".

    A rare word is worth more than three common ones. That is the fix.

    Only loose ends are checked. A standing rule is not resolved by a later
    message and neither is a decision, so checking them would be theatre.
    """
    frequency = term_frequency(timeline)
    by_project: dict[str, list[tuple[str, str, set[str]]]] = {}
    for project, timestamp, text in timeline:
        by_project.setdefault(project, []).append(
            (timestamp, text, distinctive_terms(text))
        )

    for entry in entries:
        if entry.kind != signals.LOOSE_END or entry.followed_up:
            # Already answered: a finding kept from an earlier scan keeps the
            # follow-up it was given then, even if that message is gone now.
            continue
        wanted = set(entry.terms)
        if not wanted:
            # Names nothing, so nothing can be said either way. Left unjudged
            # on purpose rather than guessed.
            continue
        needed = min(shared_terms_required, len(wanted))
        for timestamp, text, terms in by_project.get(entry.project, []):
            if timestamp <= entry.timestamp:
                continue
            overlap = wanted & terms
            if not overlap:
                continue
            rare = [t for t in overlap if frequency.get(t, 0) <= rare_term_max_messages]
            if len(overlap) >= needed or rare:
                entry.followed_up = timestamp[:10]
                entry.followed_up_quote = " ".join(text.split())[:180]
                break


def _cleaned(entry: Entry) -> Entry:
    """The finding with any pasted key masked, in every field that quotes text.

    Applied on the way in and on the way out: a finding read before redaction
    existed is carried forward by every scan, so cleaning only new ones would
    keep an old key in the index for good.
    """
    entry.quote = redact(entry.quote)
    entry.subject = redact(entry.subject)
    entry.refers_to = redact(entry.refers_to)
    entry.followed_up_quote = redact(entry.followed_up_quote)
    entry.terms = [term for term in entry.terms if redact(term) == term]
    # Commit subjects and file names come from git, typed by a person like the rest.
    entry.changes = [
        {**change, "subject": redact(change.get("subject", "")),
         "files": [redact(f) for f in change.get("files", [])]}
        for change in entry.changes
    ]
    return entry


def save(entries: list[Entry], path: Path = STATE_FILE, now: str = "") -> None:
    """Write the index, remembering which findings were already there.

    A second read of a 300-line note is a chore, so every finding carries the
    scan that first saw it and the views can show only what is new. The first
    ever scan marks everything new, which is true and says so.
    """
    stamp = now or datetime.now(timezone.utc).isoformat(timespec="seconds")
    previous = {e.key(): e.first_seen for e in _load_all(path)}
    before = scanned_at(path)
    for entry in entries:
        entry.first_seen = previous.get(entry.key()) or stamp
    payload = {"scanned_at": stamp, "previous_scanned_at": before,
               "entries": [asdict(_cleaned(e)) for e in entries]}
    write_state(path, json.dumps(payload, indent=1, ensure_ascii=False))


def kept_from_before(
    fresh: list[Entry],
    sessions: list[SessionFile],
    path: Path = STATE_FILE,
    allowlist: list[str] | None = None,
    repo_allowlist: list[str] | None = None,
) -> list[Entry]:
    """Findings from earlier scans whose transcript has been deleted since.

    A scan reads what is on disk, and Claude Code deletes session files after
    30 days unless told otherwise. Rebuilding the index from disk alone silently
    dropped every loop, rule and decision older than that, which are exactly the
    old open loops this tool exists to show. So a finding survives the file it
    came from, marked `transcript_gone`.

    Two things still remove one. A project taken out of the allowlist is gone
    from the index at the next scan, because revoking it is the person saying so.
    And a session that was read again this time but no longer produces the
    finding has spoken for itself: the settings or the patterns changed.
    """
    if allowlist is None:
        from .discovery import read_allowlist

        allowlist = read_allowlist()
    allowed = set(allowlist)
    read_now = {(s.project, Path(s.path).stem) for s in sessions}
    have = {e.key() for e in fresh}
    kept = []
    for entry in _load_all(path):
        if entry.project not in allowed or entry.key() in have:
            continue
        if (entry.project, entry.session) in read_now:
            continue
        entry.transcript_gone = True
        entry.changes = _allowed_changes(entry.changes, repo_allowlist)
        kept.append(_cleaned(entry))
    return kept


def scanned_at(path: Path = STATE_FILE) -> str:
    """When the index was last built.

    Kept beside the findings rather than worked out from them. "The newest
    first_seen" would call every finding new on a scan that found nothing new,
    which is the most misleading answer this view could give.
    """
    if not path.exists():
        return ""
    return json.loads(path.read_text(encoding="utf-8")).get("scanned_at", "")


def local_time(stamp: str) -> str:
    """A scan stamp (UTC) as the reader's own clock shows it: `2026-12-06 09:00`."""
    try:
        when = datetime.fromisoformat(stamp)
    except ValueError:
        return stamp[:16].replace("T", " ")
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    return when.astimezone().strftime("%Y-%m-%d %H:%M")


def previous_scanned_at(path: Path = STATE_FILE) -> str:
    """When the scan before the last one ran, so a view can say what changed since."""
    if not path.exists():
        return ""
    return json.loads(path.read_text(encoding="utf-8")).get("previous_scanned_at", "")


def only_new(entries: list[Entry], stamp: str = "") -> list[Entry]:
    """The findings the most recent scan saw for the first time."""
    stamp = stamp or scanned_at()
    if not stamp:
        return []
    return [e for e in entries if e.first_seen == stamp]


def _allowed_changes(changes, repo_allowlist):
    """Drop commits from repositories that are no longer allowed.

    Filtering the finding by project was not enough: a finding lives in a
    project, but the commits attached to it live in repositories, and the two
    lists are separate on purpose. Take a repository out of `repos.txt` and its
    commit subjects, SHAs and file names kept appearing in the notes and in the
    text sent to a model, because they were already written into the index.
    """
    if repo_allowlist is None:
        from .discovery import read_repo_allowlist

        repo_allowlist = read_repo_allowlist()
    # Asked through `repo_for_path`, not by exact string, because a repository
    # has more than one spelling wherever a symlink is involved and the rest of
    # the code already knows that. A stricter test here silently drops real
    # commits instead of only revoked ones.
    return [c for c in changes if repo_for_path(c.get("repo", ""), repo_allowlist)]


def _still_allowed(rows, allowlist, repo_allowlist=None):
    """Drop anything whose project is no longer named in the allowlist.

    The boundary used to be enforced only while scanning, which meant taking a
    project OUT of the allowlist did nothing until the next scan: the findings
    stayed in the index, `loops` and `notes` kept printing their quotes, and
    `explain` reopened the transcript on disk and sent it to a model. Revocation
    has to bite at the moment of use, not at the moment of the next scan.

    Default-on, and every caller gets it without asking, because a caller that
    forgets is exactly how this happened the first time.
    """
    if allowlist is None:
        from .discovery import read_allowlist

        allowlist = read_allowlist()
    allowed = set(allowlist)
    kept = [row for row in rows if row.project in allowed]
    for row in kept:
        if hasattr(row, "changes"):
            row.changes = _allowed_changes(row.changes, repo_allowlist)
        if hasattr(row, "repos"):
            if repo_allowlist is None:
                from .discovery import read_repo_allowlist

                repo_allowlist = read_repo_allowlist()
            row.repos = [r for r in row.repos if repo_for_path(r, repo_allowlist)]
            row.files = [f for f in row.files if repo_for_path(f, repo_allowlist)]
            if row.cwd_repo and not repo_for_path(row.cwd_repo, repo_allowlist):
                row.cwd_repo = ""
    return kept


def _load_all(path: Path = STATE_FILE) -> list[Entry]:
    """The saved index as written, with no allowlist applied.

    For bookkeeping that must see the whole file — carrying `first_seen` across a
    rescan, and keeping findings whose transcript is gone — never for anything a
    person or a model will see.
    Filtering here once cost every finding its arrival date, silently, because
    `save` could no longer find the entries it was updating.
    """
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    return [Entry(**row) for row in payload.get("entries", [])]


def load(
    path: Path = STATE_FILE,
    allowlist: list[str] | None = None,
    repo_allowlist: list[str] | None = None,
) -> list[Entry]:
    return [_cleaned(e) for e in _still_allowed(_load_all(path), allowlist, repo_allowlist)]


# --- joining what was said to what changed ---------------------------------


@dataclass
class SessionSpan:
    """One conversation reduced to when it ran and what code it touched.

    This is the whole of what the join needs. None of the conversation is here,
    and no path outside the allowed repositories ever reaches it.
    """

    session: str
    project: str
    session_path: str = ""
    source: str = "claude"
    cwd: str = ""
    cwd_repo: str = ""
    start: str = ""
    end: str = ""
    repos: list[str] = field(default_factory=list)
    files: list[str] = field(default_factory=list)

    @property
    def start_epoch(self) -> float | None:
        return provenance.to_epoch(self.start)

    @property
    def end_epoch(self) -> float | None:
        return provenance.to_epoch(self.end)


def build_spans(
    sessions: list[SessionFile], allowed_roots: list[str], progress=None
) -> list[SessionSpan]:
    """Read every session a second time, for its shape rather than its words."""
    spans: list[SessionSpan] = []
    for number, session in enumerate(sessions, start=1):
        if progress and number % 200 == 0:
            progress(number, len(sessions))
        footprint = session_footprint(
            session.path, session.project, allowed_roots, repo_for_path
        )
        # The working directory is worth resolving properly — it is one value per
        # session, and it decides every weak claim. Git always answers with the
        # resolved path while a session records the directory as it was typed, so
        # a repository reached through a symlink matches neither the other's
        # spelling. The harvested file paths are left alone: there are thousands
        # of them and they only ever strengthen a claim, never create one.
        real_cwd = os.path.realpath(footprint.cwd) if footprint.cwd else ""
        spans.append(
            SessionSpan(
                session=footprint.session,
                project=footprint.project,
                session_path=str(session.path),
                source=session.source,
                cwd=footprint.cwd,
                cwd_repo=(
                    repo_for_path(footprint.cwd, allowed_roots)
                    or repo_for_path(real_cwd, allowed_roots)
                    or ""
                ),
                start=footprint.start,
                end=footprint.end,
                repos=footprint.repos,
                files=footprint.files,
            )
        )
    return spans


def gather_commits(allowed_roots: list[str], since: str | None = None) -> list[provenance.Commit]:
    """Every commit in every allowed repository. One git call each."""
    commits: list[provenance.Commit] = []
    for root in allowed_roots:
        commits.extend(provenance.commits_in(root, since=since))
    commits.sort(key=lambda c: c.epoch)
    return commits


def link_changes(
    entries: list[Entry],
    spans: list[SessionSpan],
    commits: list[provenance.Commit],
    lookback_minutes: int,
    grace_minutes: int,
    max_files_shown: int = 6,
) -> dict:
    """Attach each commit to the thing that was said just before it.

    A commit lands on **one** finding: the last one in the winning session
    before it, inside the lookback. Attaching a commit to every finding that
    preceded it would make a busy session look as though every sentence changed
    the code, which is the kind of flattering nonsense that gets a tool closed
    after one read.

    Commits with no finding in front of them are counted and reported, not
    hidden. Most work is not preceded by a sentence a pattern recognises, and a
    join that only ever reports matches cannot be checked.
    """
    lookback = lookback_minutes * 60
    grace = grace_minutes * 60
    by_session: dict[str, list[Entry]] = {}
    for entry in entries:
        entry.changes = []
        by_session.setdefault(entry.session, []).append(entry)
    for group in by_session.values():
        group.sort(key=lambda e: e.timestamp)

    stats = {"commits": len(commits), "claimed": 0, "landed": 0, "strong": 0, "contested": 0}
    for commit in commits:
        claim = provenance.best_claim(provenance.claims_for(commit, spans, grace))
        if claim is None:
            continue
        stats["claimed"] += 1
        if claim.strength == provenance.STRONG:
            stats["strong"] += 1
        if claim.contested:
            stats["contested"] += 1
        chosen: Entry | None = None
        gap = 0.0
        for entry in by_session.get(claim.session, []):
            when = provenance.to_epoch(entry.timestamp)
            if when is None or when > commit.epoch:
                continue
            if commit.epoch - when > lookback:
                continue
            chosen = entry
            gap = (commit.epoch - when) / 60
        if chosen is None:
            continue
        stats["landed"] += 1
        chosen.changes.append(
            {
                "sha": commit.short,
                "repo": commit.repo,
                "subject": commit.subject,
                "when": commit.when,
                "files": list(commit.files[:max_files_shown]),
                "file_count": len(commit.files),
                "strength": claim.strength,
                "contested": claim.contested,
                "gap_minutes": round(gap),
            }
        )
    return stats


def save_spans(spans: list[SessionSpan], path: Path = SPANS_FILE) -> None:
    payload = {"spans": [asdict(s) for s in spans]}
    write_state(path, json.dumps(payload, ensure_ascii=False))


def load_spans(
    path: Path = SPANS_FILE,
    allowlist: list[str] | None = None,
    repo_allowlist: list[str] | None = None,
) -> list[SessionSpan]:
    if not path.exists():
        return []
    payload = json.loads(path.read_text(encoding="utf-8"))
    return _still_allowed(
        [SessionSpan(**row) for row in payload.get("spans", [])], allowlist, repo_allowlist
    )
