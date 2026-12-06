"""The reason behind a decision, which patterns cannot reach.

Everything else in this tool is deterministic: a phrase matched, two clocks
compared, a file path found in a session. That gets you *what* was decided and
*where it landed*. It cannot get you *why*, because the reason is almost never
in the same sentence as the decision — it is spread across the three messages
before it, usually in the agent's reply that laid out the options.

So a model is used here, under three rules. (It is one of three commands that
send text to a model: `explain`, `why --explain` and `fix`. All three pass the
same gate in `consent.py` first, and all three go out through `run_model` below,
which opens only for the prompts that gate stated and was allowed to send.)

1. **It never invents.** The prompt gives it a window of the real conversation
   and forbids anything not present in it. "Not stated" is a valid, expected
   answer and appears in the output as such. A reason that reads well and was
   never said is worse than no reason at all.
2. **It costs nothing to install.** It shells out to a runner the person
   already has. No API key, no SDK, no dependency, and the stdlib-only rule
   holds. If the runner is missing, everything else still works and says so.
3. **It is paid for once.** Answers are cached against the exact text they were
   drawn from, so a re-scan does not re-run the model.

Which model is not this tool's business. The command is a template in the
settings — `claude -p --model {model}`, `codex exec -m {model} -`,
`ollama run {model}` — so a Codex user, or someone running a model on their own
machine with nothing leaving it, uses the same tool. A template with no
`{prompt}` in it gets the prompt on standard input, which is how the shipped ones
take it: an argument would show the text to every other user of the machine.
"""

from __future__ import annotations

import hashlib
import json
import re
import shlex
import subprocess
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path

from . import consent, transcripts
from .places import state_dir, write_state
from .redact import redact

STATE_DIR = state_dir()
CACHE_FILE = STATE_DIR / "reasons.json"

# One message from the conversation window, trimmed. Long enough to hold an
# argument, short enough that a batch of five fits in one prompt.
MESSAGE_BUDGET = 900


ANSI = re.compile(r"\x1b\[[0-9;?]*[a-zA-Z]|\x1b\][^\x07]*\x07|\r")


class ModelUnavailable(RuntimeError):
    """Raised when the runner is not there or would not answer.

    `ran` says whether it started at all. A runner that started may have done
    work and been paid for; one that never started has done neither.
    """

    def __init__(self, message: str, ran: bool = False):
        super().__init__(message)
        self.ran = ran


@dataclass
class Reason:
    """What a model made of one decision, with its own uncertainty attached."""

    key: str
    what: str = ""
    why: str = ""
    rejected: str = ""
    stated: bool = False        # was the reason actually said, or is it missing
    source_hash: str = ""

    def is_empty(self) -> bool:
        return not (self.what or self.why)

    def gives_a_reason(self) -> bool:
        """True only when a reason was said. "Not stated" is an answer, not a reason."""
        return self.stated and bool(self.why.strip())


def _claude_message(record: dict):
    """(role, text) from a Claude Code record — both sides, unlike the reader
    used everywhere else, because the reason lives in the agent's turn."""
    role = record.get("type")
    if role not in ("user", "assistant"):
        return None
    body = record.get("message")
    if not isinstance(body, dict):
        return None
    text = _text_of(body.get("content"))
    return (role, text) if text else None


def _text_of(content) -> str:
    if isinstance(content, str):
        return content
    if not isinstance(content, list):
        return ""
    parts = []
    for block in content:
        if not isinstance(block, dict):
            continue
        if block.get("type") == "text":
            parts.append(block.get("text", ""))
    return " ".join(p for p in parts if p).strip()


def window(path: Path, line_number: int, before: int, after: int) -> list[tuple[str, str]]:
    """The conversation around one line, both sides of it.

    Both sides matters. A decision is usually a person agreeing with something
    an agent just proposed, so the reasoning sits in the assistant turn above it
    and the user turn is "yes, do that". Reading only what the person typed —
    which is right for every other view in this tool — would return the word
    "yes" and no reason at all.
    """
    rows: list[tuple[int, str, str]] = []
    turn_of = (
        transcripts._codex_turn
        if transcripts.detect_format(path) == transcripts.CODEX
        else _claude_message
    )
    try:
        handle = path.open("r", encoding="utf-8", errors="ignore")
    except OSError:
        return []
    with handle:
        for number, raw in enumerate(handle, start=1):
            if number > line_number + (after * 6):
                # Past the window. Reading on costs the rest of the file, which
                # on a large transcript is the whole cost of the call.
                break
            if number < line_number - (before * 6):
                # Six records per exchange is generous: tool calls and results
                # sit between the turns and are skipped below.
                continue
            raw = raw.strip()
            if not raw.startswith("{"):
                continue
            try:
                record = json.loads(raw)
            except (ValueError, TypeError):
                continue
            turn = turn_of(record)
            if turn is None:
                continue
            rows.append((number, turn[0], turn[1]))

    if not rows:
        return []
    at = min(range(len(rows)), key=lambda i: abs(rows[i][0] - line_number))
    chosen = rows[max(0, at - before) : at + after + 1]
    trimmed = []
    for _number, role, text in chosen:
        text = redact(text)
        trimmed.append((role, text if len(text) <= MESSAGE_BUDGET else text[:MESSAGE_BUDGET] + " …"))
    return trimmed


def source_hash(quote: str, conversation: list[tuple[str, str]]) -> str:
    """Fingerprint of exactly what the model was shown, so a cached answer is
    only reused while the thing it explains has not changed."""
    digest = hashlib.sha256()
    digest.update(quote.encode("utf-8"))
    for role, text in conversation:
        digest.update(role.encode("utf-8"))
        digest.update(text.encode("utf-8"))
    return digest.hexdigest()[:16]


PROMPT_HEAD = """You are reading extracts from real conversations between a person and their \
coding agents, to recover WHY a decision was made.

For each numbered item you get the sentence where the decision was spotted and the \
conversation around it. The reason is usually in the agent's turn just before the \
person agreed to something.

Rules, in order of importance:
1. Use ONLY what is in the extract. Never infer, never fill a gap with something \
plausible, never use outside knowledge about these projects.
2. If the reason is not actually stated in the extract, set "stated" to false and \
leave "why" empty. This is a normal and useful answer. A reason that reads well and \
was never said is the worst thing you can return.
3. Quote or closely paraphrase the person's own words. Keep their phrasing.
4. "what" is one sentence, plain language, no jargon.
5. "rejected" is what was turned down, if the extract says so. Otherwise empty.

Return ONLY a JSON array, one object per item, in the same order:
[{"n": 1, "what": "...", "why": "...", "rejected": "...", "stated": true}]
No prose before or after the JSON.
"""


def _conversation_lines(item: dict) -> str:
    lines = ["\nConversation around it:"]
    for role, text in item["conversation"]:
        who = "PERSON" if role == "user" else "AGENT"
        lines.append(f"\n[{who}] {text}")
    return "".join(lines)


# What each item of the prompt holds: how the consent statement names it, and how
# the prompt writes it. One list, so the statement cannot say less than the
# prompt sends, which is how "Commits that followed" went unmentioned once.
ITEM_PARTS = (
    ("the project's name and the date",
     lambda item: f"\nProject: {item['project']}   Date: {item['day']}"),
    ("the sentence spotted as a decision",
     lambda item: f"\nThe sentence spotted: {item['quote']}"),
    ("the subjects and file names of the commits that followed it",
     lambda item: f"\nCommits that followed: {item['changes']}" if item.get("changes") else ""),
    ("the conversation around it, including the agent's replies, which the notes never show",
     _conversation_lines),
)


def _listed(says: list[str]) -> str:
    return (", ".join(says[:-1]) + ", and " if len(says) > 1 else "") + says[-1] + "."


def item_contents() -> str:
    """What one extract of the explain prompt holds, for the consent statement."""
    return _listed([says for says, _render in ITEM_PARTS])


def build_prompt(items: list[dict]) -> str:
    """One prompt covering several decisions. Batched because a call takes about
    eight seconds regardless of size, so one call per decision would turn a scan
    into a coffee break."""
    parts = [PROMPT_HEAD]
    for number, item in enumerate(items, start=1):
        parts.append(f"\n\n=== ITEM {number} ===")
        parts.extend(render(item) for _says, render in ITEM_PARTS)
    return "".join(parts)


def build_command(template: str, prompt: str, model: str) -> tuple[list[str], str | None]:
    """Turn the configured template into an argument list, and maybe stdin.

    `{model}` is substituted wherever it appears. `{prompt}` is substituted as a
    single argument, however long it is. A template with no `{prompt}` in it
    means the runner wants the prompt on standard input, which is how `ollama
    run` and most local servers take one.

    Substitution happens after splitting, never before: a prompt full of quotes
    and newlines must never be able to change the shape of the command that runs
    it.
    """
    try:
        parts = shlex.split(template)
        argv = consent.resolved_command(template, model)
    except ValueError as exc:
        raise ModelUnavailable(
            f"The runner command has a quote that is never closed, so it cannot be run:\n"
            f"  {template}"
        ) from exc
    if not parts:
        raise ModelUnavailable(
            "PT_EXPLAIN_COMMAND is empty, so there is nothing to ask.\n"
            "  Examples: `claude -p --model {model}`, "
            "`codex exec -m {model} -`, `ollama run {model}`"
        )
    wants_stdin = not any("{prompt}" in part for part in parts)
    argv = [prompt if part == "{prompt}" else part.replace("{prompt}", prompt) for part in argv]
    # Returned, not re-derived. `run_model` used to work it out again by testing
    # whether the prompt appeared as an argument exactly, which disagrees with
    # this the moment a template embeds it in a larger one — `llm -m {model}
    # "Answer this: {prompt}"` would have sent the prompt twice.
    return argv, wants_stdin


def run_model(prompt: str, permission: "consent.Permission", timeout: int = 600,
              cwd: str | None = None) -> str:
    """Send one prompt, if the gate allowed exactly this prompt.

    This is the only place this tool sends text anywhere. It runs only with a
    `Permission` from `consent.gate`, and only for a prompt that permission
    names, so nothing can leave without having been stated first.

    Raises ModelUnavailable rather than returning something empty, which a caller
    would otherwise report as "no reasons found" — a broken runner and a corpus
    with nothing in it must never look the same.
    """
    prompt = redact(prompt)
    if not permission.covers(prompt):
        raise consent.NotSent(
            "This text was not part of what was stated before sending, so it was not sent."
        )
    runner = permission.runner
    argv, on_stdin = build_command(runner.command, prompt, runner.model)
    try:
        done = subprocess.run(
            argv,
            # Closed, not inherited, when the prompt went in as an argument.
            # A runner that finds an open stdin may sit there waiting for more
            # input — codex says "Reading additional input from stdin..." and
            # hangs, which looks exactly like a slow model.
            input=prompt if on_stdin else None,
            stdin=None if on_stdin else subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=timeout,
            # Only `fix` passes one: a builder has to run inside the repository
            # it is changing. Explaining a decision has no working directory of
            # its own and leaves this None.
            cwd=cwd,
        )
    except OSError as exc:
        raise ModelUnavailable(
            f"`{argv[0]}` could not be started ({exc.strerror or exc}), so nothing was asked.\n"
            f"  Everything else in this tool works without it.\n"
            f"  Fix: point {runner.setting or 'the runner setting'} at a runner you have. Examples:\n"
            f"    claude -p --model {{model}}\n"
            f"    codex exec -m {{model}} -\n"
            f"    ollama run {{model}}"
        ) from exc
    except subprocess.TimeoutExpired as exc:
        raise ModelUnavailable(
            f"`{argv[0]}` did not answer within {timeout}s. A local model on a "
            f"large batch may simply need longer: lower PT_EXPLAIN_BATCH.",
            ran=True,
        ) from exc
    if done.returncode != 0:
        raise ModelUnavailable(
            f"`{argv[0]}` exited {done.returncode}: {done.stderr.strip()[:300]}",
            ran=True,
        )
    return done.stdout


def parse_answer(raw: str, count: int) -> list[dict]:
    """Find the answer inside whatever the runner printed around it.

    Every runner decorates. Claude fences JSON in backticks. Codex prints a
    banner, then the answer, then a token count, then transport errors — and
    prints the answer twice. A local model may think out loud first. Taking the
    text between the first `[` and the last `]` fails on all of that, and failing
    throws away a call that has already been paid for.

    So every `[` in the output is tried as the start of a JSON value and the
    decoder is allowed to stop where the value ends, ignoring the rest. The best
    candidate wins: the one with the most usable rows.
    """
    # A runner writing to something that is not a terminal still paints one:
    # `ollama run` wraps words with cursor-movement codes, which land in the
    # middle of the JSON and stop it parsing.
    raw = ANSI.sub("", raw)
    decoder = json.JSONDecoder()
    best: list[dict] = []
    for position, character in enumerate(raw):
        if character != "[":
            continue
        try:
            value, _end = decoder.raw_decode(raw[position:])
        except ValueError:
            continue
        if not isinstance(value, list):
            continue
        rows = []
        for row in value:
            if not isinstance(row, dict):
                continue
            number = row.get("n")
            if not isinstance(number, int) or not (1 <= number <= count):
                # An item number nobody asked about would write one finding's
                # reasoning onto a different finding.
                continue
            rows.append(row)
        if len(rows) > len(best):
            best = rows
    return best


# --- which sentence actually caused this change ---------------------------


@dataclass
class Attribution:
    """A model's answer to "which of these caused that", with its doubt kept."""

    sha: str = ""
    chose: int = 0              # 1-based index into the candidates; 0 means none
    why: str = ""
    confidence: str = "low"
    source_hash: str = ""

    @property
    def found_one(self) -> bool:
        return self.chose > 0


ATTRIBUTION_HEAD = """You are given a commit — its message and its actual diff — and \
the things a person typed to their coding agent around the time it landed.

Say which ONE of those messages caused this change, by reading the change itself.

Rules, in order of importance:
1. Judge on the diff, not on the timing. The message closest in time is often not \
the cause; a person says many things and only some of them turn into code.
2. If none of the messages caused this change, answer 0. That is a normal answer \
and often the right one — most commits follow from work already under way, not \
from a sentence. A confident wrong attribution is worse than none.
3. "why" must point at something specific in the diff and something specific in \
the message. If you cannot do that, you have not found it: answer 0.
4. "confidence" is "high" only when the message names something you can see in \
the diff — a file, a symbol, a behaviour, a number.

Return ONLY this JSON, nothing before or after:
{"chose": <number or 0>, "why": "...", "confidence": "high|low"}
"""


def _typed_messages(candidates: list) -> str:
    lines = ["\n=== WHAT THE PERSON TYPED, oldest first ==="]
    for number, message in enumerate(candidates, start=1):
        when = message.timestamp[:16].replace("T", " ")
        text = " ".join(message.text.split())
        if len(text) > MESSAGE_BUDGET:
            text = text[:MESSAGE_BUDGET] + " …"
        lines.append(f"\n\n[{number}] {when}\n{text}")
    return "".join(lines)


# The same arrangement as ITEM_PARTS, for `why --explain`: (what the statement
# says, how the prompt writes it from the commit, its `git show` text and the
# candidate messages). `{diff_chars}` is the budget in the settings.
ATTRIBUTION_PARTS = (
    ("the commit's short id, date and subject line",
     lambda commit, diff, candidates:
     f"\n\n=== THE COMMIT ===\n{commit.short} {commit.when}: {commit.subject}\n"),
    ("what `git show` prints for it: the author's name and email, the full commit message "
     "(with any Co-authored-by lines), the changed files and the diff itself "
     "(source code, up to {diff_chars} characters)",
     lambda commit, diff, candidates: f"\n{diff}\n"),
    ("the messages typed in the session before it, with their times",
     lambda commit, diff, candidates: _typed_messages(candidates)),
)


def attribution_contents(diff_chars: int) -> str:
    """What one commit's question holds, for the consent statement."""
    return _listed([says.format(diff_chars=f"{diff_chars:,}") for says, _render in ATTRIBUTION_PARTS])


def build_attribution_prompt(commit, diff: str, candidates: list) -> str:
    return ATTRIBUTION_HEAD + "".join(
        render(commit, diff, candidates) for _says, render in ATTRIBUTION_PARTS
    )


def parse_attribution(raw: str, count: int) -> dict | None:
    """The single object, out of whatever surrounded it."""
    text = ANSI.sub("", raw)
    decoder = json.JSONDecoder()
    best = None
    for position, character in enumerate(text):
        if character != "{":
            continue
        try:
            value, _end = decoder.raw_decode(text[position:])
        except ValueError:
            continue
        if not isinstance(value, dict) or "chose" not in value:
            continue
        chose = value.get("chose")
        if not isinstance(chose, int) or not (0 <= chose <= count):
            continue
        best = value
    return best


def attribute(commit, diff: str, candidates: list, permission: "consent.Permission") -> Attribution:
    """Ask which message caused this commit. Never guesses on the caller's behalf.

    The prompt is the one `build_attribution_prompt` makes, which is what the
    caller stated and was allowed to send.
    """
    if not candidates:
        return Attribution(sha=commit.short)
    prompt = build_attribution_prompt(commit, diff, candidates)
    answer = parse_attribution(run_model(prompt, permission), len(candidates))
    if answer is None:
        return Attribution(sha=commit.short)
    return Attribution(
        sha=commit.short,
        chose=int(answer.get("chose") or 0),
        why=str(answer.get("why", "")).strip(),
        confidence="high" if str(answer.get("confidence", "")).lower() == "high" else "low",
        source_hash=source_hash(commit.sha + diff, [(m.timestamp, m.text) for m in candidates]),
    )


def _cleaned(reason: Reason) -> Reason:
    """The answer with any key in it masked. A model told to quote the person's
    own words quoted keys, in answers cached before redaction existed."""
    return replace(reason, what=redact(reason.what), why=redact(reason.why),
                   rejected=redact(reason.rejected))


def _load_all(path: Path = CACHE_FILE) -> dict[str, Reason]:
    """Every cached answer, cleaned, with no allowlist applied. Bookkeeping only."""
    if not path.exists():
        return {}
    payload = json.loads(path.read_text(encoding="utf-8"))
    return {key: _cleaned(Reason(**row)) for key, row in payload.get("reasons", {}).items()}


def load_cache(path: Path = CACHE_FILE, allowlist: list[str] | None = None) -> dict[str, Reason]:
    """Cached reasoning, for allowed projects only.

    A reason is written against a finding's key, which begins with its project.
    Revoking a project has to take its cached explanations out of reach too —
    they are model-written summaries of exactly the conversation that was just
    withdrawn.
    """
    if allowlist is None:
        from .discovery import read_allowlist

        allowlist = read_allowlist()
    allowed = set(allowlist)
    return {
        key: reason
        for key, reason in _load_all(path).items()
        if key.split(":", 1)[0] in allowed
    }


def save_cache(reasons: dict[str, Reason], path: Path = CACHE_FILE) -> None:
    """Add these answers to the file, keeping every answer already in it.

    Kept, not rewritten from what was loaded: `load_cache` hides a revoked
    project's answers, and writing that filtered set back deleted them for good.
    Allowing the project again would then mean paying for every one twice.
    """
    merged = _load_all(path)
    merged.update({key: _cleaned(r) for key, r in reasons.items()})
    payload = {"reasons": {key: asdict(r) for key, r in merged.items()}}
    write_state(path, json.dumps(payload, indent=1, ensure_ascii=False))


def item_for(entry, transcripts_root: Path, before: int, after: int) -> dict:
    """Everything the model is allowed to see about one finding.

    The path comes from the finding, not from a rule about where sessions live:
    the two agents disagree about that, and reconstructing it silently excluded
    every Codex finding from this pass.
    """
    path = (
        Path(entry.session_path)
        if getattr(entry, "session_path", "")
        else transcripts_root / entry.project / f"{entry.session}.jsonl"
    )
    conversation = window(path, entry.line_number, before, after)
    changes = "; ".join(
        f"{c['subject']} ({', '.join(c['files'][:2])})" for c in entry.changes[:3]
    )
    return {
        "key": entry.key(),
        "project": entry.project_label,
        "day": entry.day,
        "quote": " ".join(entry.quote.split()),
        "changes": changes,
        "conversation": conversation,
    }


def explain_entries(
    entries,
    transcripts_root: Path,
    runner: "consent.Runner",
    permit,
    batch_size: int,
    before: int,
    after: int,
    cache: dict[str, Reason] | None = None,
    progress=None,
    save=None,
) -> tuple[dict[str, Reason], dict]:
    """Recover the reasoning behind a list of findings, cheaply and once.

    Anything already explained from the same text is skipped, so the second run
    over a corpus costs nothing. Everything that will be sent, including a
    cached finding whose conversation has changed since, is put to `permit`
    before the first call. `save` is called after every answered batch, so a
    later failure loses nothing that was already paid for.

    Returns (reasons by key, stats).
    """
    reasons = dict(cache or {})
    stats = {"cached": 0, "explained": 0, "not_stated": 0, "calls": 0, "failed": 0}

    pending: list[dict] = []
    for entry in entries:
        item = item_for(entry, transcripts_root, before, after)
        if not item["conversation"]:
            continue
        item["hash"] = source_hash(item["quote"], item["conversation"])
        known = reasons.get(item["key"])
        if known is not None and known.source_hash == item["hash"]:
            stats["cached"] += 1
            continue
        pending.append(item)

    batches = [pending[start : start + batch_size] for start in range(0, len(pending), batch_size)]
    prompts = [build_prompt(batch) for batch in batches]
    if not prompts:
        return reasons, stats
    permission = permit(
        consent.Outgoing(
            purpose="explain",
            runner=runner,
            prompts=prompts,
            projects=[item["project"] for item in pending],
            items=len(pending),
            unit="extract",
            contents=item_contents(),
        )
    )

    if progress:
        progress(0, len(pending))
    done = 0
    for batch, prompt in zip(batches, prompts):
        stats["calls"] += 1
        raw = run_model(prompt, permission)
        done += len(batch)
        if progress:
            progress(done, len(pending))
        rows = parse_answer(raw, len(batch))
        if not rows:
            stats["failed"] += len(batch)
            continue
        for row in rows:
            item = batch[row["n"] - 1]
            stated = bool(row.get("stated")) and bool(str(row.get("why", "")).strip())
            reasons[item["key"]] = Reason(
                key=item["key"],
                what=str(row.get("what", "")).strip(),
                why=str(row.get("why", "")).strip() if stated else "",
                rejected=str(row.get("rejected", "")).strip(),
                stated=stated,
                source_hash=item["hash"],
            )
            stats["explained" if stated else "not_stated"] += 1
        if save:
            save(reasons)
    return reasons, stats
