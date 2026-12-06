"""`why` — point at a file, get the conversation that decided it.

This is the reverse of the notes. The notes hand you a list and ask you to read
it; a list is long by nature and gets read once. This answers a question you
already have, in front of the file you already have open, and it is short by
nature.

The chain is: file → the commits that changed it → the session that was open
and had its hands on that repository → the last thing a person typed before the
commit landed. Every link is a comparison of times and paths. Nothing here
interprets language.

What it will not do is pretend. When the last thing said was four hours earlier,
it says four hours earlier. When two conversations were live in the same
repository, it says so. A join that always sounds certain cannot be checked, and
this one is checkable line by line: every answer carries its commit, its date
and its quote.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from . import consent, provenance
from . import explain as explain_module
from .discovery import (
    RepoNotAllowed,
    readable_project_name,
    repo_for_path,
    repo_label,
    shared_prefix,
)
from .index import Entry, SessionSpan
from .redact import redact
from .transcripts import Message, iter_typed_messages


@dataclass
class Answer:
    """One commit, and the best available account of why it happened."""

    commit: provenance.Commit
    claim: provenance.Claim | None = None
    quote: str = ""
    said_at: str = ""
    project: str = ""
    gap_minutes: float = 0.0
    kind: str = ""              # loose-end / standing-rule / decision, when the
                                # message also produced a finding
    project_label: str = ""     # short name, worked out from all the projects
    session: str = ""           # so the reasoning can be recovered on request
    line_number: int = 0
    chosen_by: str = "clock"    # "clock" = the last thing said before it.
                                # "diff"  = a model read the change and picked.
    reasoning: str = ""
    confidence: str = ""

    @property
    def gap_in_words(self) -> str:
        minutes = self.gap_minutes
        if minutes < 1:
            return "seconds earlier"
        if minutes < 90:
            return f"{round(minutes)} min earlier"
        hours = minutes / 60
        if hours < 36:
            return f"{hours:.1f} hours earlier"
        return f"{hours / 24:.1f} days earlier"


def resolve(path: str, allowed_roots: list[str]) -> tuple[str, str]:
    """(repository root, path inside it) for a file, or refuse.

    Refusing is the point. A file in a repository nobody allowed is not
    searched, not opened and not named — the same rule that governs which
    conversations may be read, applied to code.
    """
    absolute = os.path.abspath(os.path.expanduser(path))
    repo = repo_for_path(absolute, allowed_roots)
    if repo is None:
        # The same file has more than one name when a symlink is in the way.
        absolute = os.path.realpath(absolute)
        repo = repo_for_path(absolute, allowed_roots)
    if repo is None:
        raise RepoNotAllowed(
            f"{absolute}\n"
            f"  is not inside any repository this tool may open.\n"
            f"  Fix: add the repository root to _config/repos.txt, one path per line.\n"
            f"  Nothing was read."
        )
    relative = absolute[len(repo) :].lstrip("/")
    return repo, relative


def _messages(
    span: SessionSpan, transcripts_root: Path, min_chars: int, max_chars: int
) -> list[Message]:
    """Reopen a session, by the path it was actually read from.

    Rebuilding it as `root / project / session.jsonl` only ever worked for one
    agent. Codex files by date, so every Codex finding reconstructed to a path
    that does not exist, `window()` came back empty, and the finding was dropped
    with nothing said — its quotes never reached `why` and its reasoning was
    never recovered. Measured: of two loose ends in one project, the Claude one
    reached the model twice and the Codex one never.
    """
    path = Path(span.session_path) if span.session_path else (
        transcripts_root / span.project / f"{span.session}.jsonl"
    )
    if not path.exists():
        return []
    return list(
        iter_typed_messages(path, span.project, min_chars, max_chars, source=span.source)
    )


def explain(
    path: str,
    spans: list[SessionSpan],
    entries: list[Entry],
    allowed_roots: list[str],
    transcripts_root: Path,
    min_chars: int,
    max_chars: int,
    grace_minutes: int,
    limit: int = 5,
) -> tuple[str, str, list[Answer]]:
    """Answer "why is this file like this" for one path.

    Returns (repository root, path inside it, answers newest first).
    """
    repo, relative = resolve(path, allowed_roots)
    prefix = shared_prefix(sorted({span.project for span in spans}))
    commits = provenance.with_full_file_lists(
        repo, provenance.commits_touching(repo, relative, limit=limit)
    )
    by_session = {span.session: span for span in spans}
    findings: dict[tuple[str, int], Entry] = {
        (e.session, e.line_number): e for e in entries
    }
    cache: dict[str, list[Message]] = {}

    answers: list[Answer] = []
    for commit in commits:
        answer = Answer(commit=commit)
        claim = provenance.best_claim(
            provenance.claims_for(commit, spans, grace_minutes * 60)
        )
        answer.claim = claim
        if claim is not None:
            span = by_session.get(claim.session)
            if span is not None:
                if claim.session not in cache:
                    cache[claim.session] = _messages(
                        span, transcripts_root, min_chars, max_chars
                    )
                nearest: Message | None = None
                for message in cache[claim.session]:
                    when = provenance.to_epoch(message.timestamp)
                    if when is None or when > commit.epoch:
                        continue
                    nearest = message
                if nearest is not None:
                    when = provenance.to_epoch(nearest.timestamp) or commit.epoch
                    answer.quote = " ".join(nearest.text.split())
                    answer.said_at = nearest.timestamp[:16].replace("T", " ")
                    answer.project = span.project
                    answer.project_label = readable_project_name(span.project, prefix)
                    answer.gap_minutes = (commit.epoch - when) / 60
                    answer.session = nearest.session
                    answer.line_number = nearest.line_number
                    found = findings.get((nearest.session, nearest.line_number))
                    answer.kind = found.kind if found else ""
        answers.append(answer)
    return repo, relative, answers


def as_entry(answer: Answer) -> Entry:
    """The message behind a commit, shaped like a finding.

    `why` can land on a message no pattern matched — most conversation is not a
    stock phrase — and the reasoning behind it is worth just as much. Rather
    than a second code path, the message is wrapped in the same shape the model
    pass already knows how to read.
    """
    return Entry(
        kind="decision",
        confidence="strong",
        matched=["why"],
        quote=answer.quote,
        subject=answer.quote[:90],
        project=answer.project,
        project_label=readable_project_name(answer.project),
        session=answer.session,
        timestamp=answer.said_at.replace(" ", "T"),
        line_number=answer.line_number,
    )


def explain_answers(answers, entries, spans, settings, runner, permit) -> None:
    """Work out which sentence actually caused each change, by reading the change.

    Proximity is what `why` gives you for free: the last thing said before the
    commit. It is right often enough to be useful and wrong often enough to be
    worth checking — a person says a great many things and only some of them turn
    into code.

    This asks a different question. It hands the model the commit's real diff and
    every message typed in the window before it, and asks which one caused *this*
    change. Answering "none of them" is allowed and expected: most commits follow
    from work already under way rather than from a sentence, and a confident wrong
    attribution is worse than an honest gap.

    Every question is built first and put to `permit` as one statement, because
    each one sends source code and typed messages. Fills in the answers in place.
    """
    by_session = {span.session: span for span in spans}
    questions = []
    for answer in answers:
        if answer.claim is None or not answer.session:
            continue
        span = by_session.get(answer.claim.session)
        if span is None:
            continue
        messages = _messages(
            span, settings.transcripts_root, settings.min_message_chars, settings.max_message_chars
        )
        window_start = answer.commit.epoch - settings.join_lookback_minutes * 60
        candidates = []
        for message in messages:
            when = provenance.to_epoch(message.timestamp)
            if when is None or when > answer.commit.epoch or when < window_start:
                continue
            candidates.append(message)
        candidates = candidates[-settings.why_candidates :]
        if not candidates:
            continue
        diff = provenance.diff_of(answer.commit, settings.diff_chars)
        questions.append((answer, candidates, diff))
    if not questions:
        return

    permission = permit(
        consent.Outgoing(
            purpose="why --explain",
            runner=runner,
            prompts=[
                explain_module.build_attribution_prompt(answer.commit, diff, candidates)
                for answer, candidates, diff in questions
            ],
            projects=[answer.project_label for answer, _c, _d in questions],
            items=len(questions),
            unit="commit",
            contents=explain_module.attribution_contents(settings.diff_chars),
        )
    )
    findings = {(e.session, e.line_number): e for e in entries}
    for answer, candidates, diff in questions:
        verdict = explain_module.attribute(answer.commit, diff, candidates, permission)
        answer.reasoning = verdict.why
        answer.confidence = verdict.confidence
        if not verdict.found_one:
            answer.chosen_by = "clock"
            continue
        chosen = candidates[verdict.chose - 1]
        when = provenance.to_epoch(chosen.timestamp) or answer.commit.epoch
        answer.chosen_by = "diff"
        answer.quote = " ".join(chosen.text.split())
        answer.said_at = chosen.timestamp[:16].replace("T", " ")
        answer.session = chosen.session
        answer.line_number = chosen.line_number
        answer.gap_minutes = (answer.commit.epoch - when) / 60
        found = findings.get((chosen.session, chosen.line_number))
        answer.kind = found.kind if found else ""


def render(
    repo: str,
    relative: str,
    answers: list[Answer],
    quote_chars: int,
    reasons: dict | None = None,
) -> str:
    """The terminal answer. Short on purpose: a screenful, not a report."""
    lines = [f"{relative} — {repo_label(repo)}\n"]
    if not answers:
        lines.append(
            "\n  No commits touch this file in any allowed repository.\n"
            "  Either it was never committed, or its repository is not in repos.txt.\n"
        )
        return "".join(lines)
    for answer in answers:
        commit = answer.commit
        others = max(len(commit.files) - 1, 0)
        alongside = f", alongside {others} other file{'s' if others != 1 else ''}" if others else ""
        lines.append(
            f"\n  {commit.short}  {commit.day}  {redact(commit.subject)}\n"
            f"          changed {relative}{alongside}\n"
        )
        if not answer.quote:
            if answer.claim is None:
                lines.append("          no conversation was open in that repository\n")
            else:
                lines.append("          nothing was typed before it in that session\n")
            continue
        marks = [answer.gap_in_words, answer.project_label or readable_project_name(answer.project)]
        if answer.chosen_by == "diff":
            marks.append(f"picked by reading the diff · {answer.confidence} confidence")
        if answer.kind:
            marks.append(answer.kind)
        if answer.claim and answer.claim.strength == provenance.WEAK:
            marks.append("weak: matched on the working directory, not the file")
        if answer.claim and answer.claim.contested:
            marks.append(f"{answer.claim.contested} other session(s) also live")
        lines.append(f"          said {' · '.join(marks)}\n")
        quote = answer.quote
        if len(quote) > quote_chars:
            quote = quote[:quote_chars].rsplit(" ", 1)[0] + " ..."
        lines.append(f'          "{quote}"\n')
        if answer.reasoning:
            lines.append(f"          because: {answer.reasoning}\n")
        elif answer.chosen_by == "clock" and answer.confidence:
            lines.append(
                "          nothing in the conversation explains this change; this is\n"
                "          simply the last thing said before it\n"
            )
        if answer.reasoning:
            # The attribution already answered, against the real diff. A cached
            # answer from the older, proximity-only pass would contradict it on
            # the same screen.
            continue
        reason = (reasons or {}).get(as_entry(answer).key())
        if reason is None or reason.is_empty():
            continue
        lines.append(f"          what: {reason.what}\n")
        if reason.stated and reason.why:
            lines.append(f"          why:  {reason.why}\n")
        else:
            lines.append("          why:  not stated in the conversation\n")
        if reason.rejected:
            lines.append(f"          instead of: {reason.rejected}\n")
    return "".join(lines)
