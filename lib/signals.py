"""What a decision looks like in writing.

Three things are worth pulling out of a transcript, and they are not equally
easy to spot:

  loose end    something put off, which nothing later picked up
  standing rule a correction meant to hold from now on
  decision      an explicit choice between options

Loose ends are the valuable ones and also the most reliable to detect, because
people defer things in a small number of stock phrases. Standing rules are next.
Explicit decisions are the noisiest, so they are marked lower confidence rather
than dropped.

Every pattern here was written against real phrasing found in this machine's own
transcripts, not invented. The comment on each group names the sentence it came
from, so a pattern that stops earning its place can be deleted with confidence.

Nothing is ever discarded for being low confidence. A weak match appears marked
weak. Silently dropping candidates is how the previous trading desk searched
1.4% of the market and reported it as empty.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

LOOSE_END = "loose-end"
STANDING_RULE = "standing-rule"
DECISION = "decision"

STRONG = "strong"
WEAK = "weak"


@dataclass(frozen=True)
class Pattern:
    id: str
    kind: str
    confidence: str
    regex: re.Pattern
    why: str
    # Does the sentence say, in its own words, that this has been said before?
    # Not inferred and not clustered — announced. See REPEATS below.
    repeat: bool = False


def _p(id_: str, kind: str, confidence: str, source: str, why: str, repeat: bool = False) -> Pattern:
    return Pattern(id_, kind, confidence, re.compile(source, re.IGNORECASE), why, repeat)


PATTERNS: list[Pattern] = [
    # --- loose ends -------------------------------------------------------
    # "Ok noted, let's pick that up next session" (toolbox, 2026-08-11)
    # Weak on its own. "Next session" appears in every wrap-up on this machine
    # and postpones nothing most of the time. When it is a real deferral, a
    # stronger pattern in this list fires on the same sentence and lifts it.
    _p("next-session", LOOSE_END, WEAK,
       r"\bnext session\b",
       "work handed to a session that may never have happened"),
    _p("pick-up", LOOSE_END, STRONG,
       r"\bpick (?:that|this|it|them|those) up\b",
       "explicitly postponed"),
    # "Let's put a pin into escalation" (toolbox, 2026-08-08)
    _p("pin", LOOSE_END, STRONG,
       r"\bput a pin\b|\bpin (?:this|that|it) for\b",
       "parked on purpose, with no date"),
    _p("park", LOOSE_END, STRONG,
       r"\bpark(?:ed|ing)?\s+(?:it|this|that|the)\b|\bon the back ?burner\b",
       "parked on purpose"),
    _p("come-back", LOOSE_END, STRONG,
       r"\bcome back to (?:this|that|it|them)\b|\bwhen (?:we|you) (?:get|come) back to\b",
       "a promise to return"),
    # "Can you remember this as a task for next session" (2026-08-11)
    _p("remember-task", LOOSE_END, STRONG,
       r"\bremember (?:this|that|it) (?:as )?a? ?task\b|\bnote (?:this|that) (?:down |as )?(?:a )?task\b",
       "asked to be written down for later"),
    _p("note-this", LOOSE_END, WEAK,
       r"\blet'?s note (?:this|that)\b|\bnoted,? let'?s\b",
       "acknowledged and set aside"),
    _p("add-to-list", LOOSE_END, STRONG,
       r"\badd (?:that|this|it) to the (?:list|backlog|queue)\b",
       "sent to a list"),
    _p("later", LOOSE_END, WEAK,
       r"\b(?:do|handle|fix|build|sort) (?:that|this|it) later\b|\banother time\b",
       "deferred vaguely"),
    # Deliberately narrow. A bare "not now" fires on ordinary sentences like
    # "you confirmed it days ago, are you saying it is not now?", which defers
    # nothing. The deferral needs a verb attached to it.
    _p("not-now", LOOSE_END, WEAK,
       r"\bfor now,? (?:leave|skip|park|hold|ignore)\b"
       r"|\bnot now,? (?:but|we'?ll|let'?s|later)\b",
       "declined for the moment, not for good"),
    _p("revisit", LOOSE_END, STRONG,
       r"\brevisit\b|\bre-?evaluate (?:this|that|it) later\b",
       "marked for a second look"),
    _p("new-session", LOOSE_END, WEAK,
       r"\b(?:in|start) a new session\b|\bnew session (?:for|to)\b",
       "moved to a session that may not exist"),

    # --- standing rules ---------------------------------------------------
    # "Please don't hit the meta api with my account" (2026-08-11)
    _p("please-dont", STANDING_RULE, STRONG,
       r"\bplease (?:don'?t|do not|never)\b",
       "an instruction meant to stick"),
    _p("from-now-on", STANDING_RULE, STRONG,
       r"\bfrom now on\b|\bgoing forward\b|\bin (?:the )?future,?\b",
       "explicitly permanent"),
    # "What did we say about you commenting on other agents work?" (toolbox)
    _p("what-did-we-say", STANDING_RULE, STRONG,
       r"\bwhat did we (?:say|agree|discuss) about\b|\bi (?:already |just )?(?:told|asked) you\b",
       "a rule being repeated, so it did not hold the first time", repeat=True),
    # --- rules being given a second time ----------------------------------
    #
    # A repeat is not worked out by comparing two rules and deciding they mean
    # the same thing. That was tried against this corpus and it fails: overlap
    # in words merges "stop asking questions you do not want answered" with
    # "put the tickets in priority order" because both mention agents, and the
    # groups grow into blobs of nine unrelated rules. Words are not the signal.
    #
    # The signal is that the sentence SAYS it is a repeat. Every pattern below
    # was counted against the real corpus before it was kept, and each shows
    # what it caught:
    #
    #   "I told you yesterday there is no withdrawal this month"         (21)
    #   "You keep repeating steps you have already noted as not working" (25)
    #   "What did we say about the verbose excuses?"                      (3)
    #   "Again, in line with the build principles."                       (7)
    #   "How many times have I asked you NOT to use expressions ..."      (8)
    #   "... to confirm that what we agreed on is in fact considered"    (12)
    #
    # "How many times" is deliberately narrowed to a question about the person
    # asking. Left open it also catches "How many times did they do the open
    # close open close", which is about the market, not about a rule.
    _p("again-restated", STANDING_RULE, STRONG,
       r"(?:^|[.!?]\s+|\n)\s*again,",
       "the same instruction, restated", repeat=True),
    _p("how-many-times", STANDING_RULE, STRONG,
       r"\bhow many times (?:have|do|did|must) i\b",
       "counted out loud, which means it did not stick", repeat=True),
    _p("you-keep", STANDING_RULE, STRONG,
       r"\byou keep (?:doing|saying|telling|changing|repeating|asking|forgetting|adding|using|making|going|coming)\b",
       "a behaviour that came back after being corrected", repeat=True),
    _p("we-agreed", STANDING_RULE, STRONG,
       r"\bwe (?:already )?agreed\b|\bwhat we agreed\b",
       "an agreement being cited back, so it was not held to", repeat=True),
    _p("as-i-said", STANDING_RULE, WEAK,
       r"\bas i (?:said|mentioned|explained)\b",
       "a restatement, marked weak because it is often parenthetical", repeat=True),
    _p("never-always", STANDING_RULE, STRONG,
       r"\b(?:never|always) (?:do|say|use|call|touch|change|assume|estimate|guess|ask|run|delete|push|send)\b",
       "an absolute"),
    # "you have no business making calls to meta" (2026-08-11)
    _p("no-business", STANDING_RULE, STRONG,
       r"\byou have no business\b|\bit is not your (?:right|call|job|place)\b|\bnot your (?:call|decision)\b",
       "a boundary being drawn"),
    _p("dont-want-you", STANDING_RULE, STRONG,
       r"\bi don'?t want you to\b|\bstop (?:doing|saying|trying|asking|guessing)\b",
       "a behaviour being stopped"),
    _p("make-sure", STANDING_RULE, WEAK,
       r"\bmake sure (?:you|to|that you) (?:never|always|do not|don'?t)\b",
       "an instruction with force"),
    _p("the-rule-is", STANDING_RULE, STRONG,
       r"\bthe rule is\b|\bthat'?s the rule\b|\brule:\b",
       "stated as a rule"),

    # --- decisions --------------------------------------------------------
    # "Let's go for it." (2026-08-16)
    _p("lets-go-with", DECISION, WEAK,
       r"\blet'?s (?:go with|go for|use|pick|choose|settle on)\b",
       "a choice being made"),
    # "I would rather have that a flag on the recommendation" (2026-08-14)
    _p("id-rather", DECISION, STRONG,
       r"\bi'?d rather\b|\bi would rather\b",
       "a preference stated over an alternative"),
    # "The focus should be on business ideas I can build" (2026-08-11)
    _p("focus-should-be", DECISION, STRONG,
       r"\b(?:the )?(?:focus|priority|goal|point) (?:should|has to|needs to) be\b",
       "direction being set"),
    # "Yes to T-7 and T-6, no to T-5 for now" (2026-08-06)
    _p("yes-no", DECISION, STRONG,
       r"\byes to .{1,60}?,? ?(?:and )?no to\b",
       "options accepted and rejected in one breath"),
    _p("instead-of", DECISION, WEAK,
       r"\binstead of\b|\brather than\b",
       "one thing chosen over another"),
    _p("decision-marker", DECISION, STRONG,
       r"\bdecision:\b|\bdecided:\b|\bmy call\b|\bthat'?s my call\b",
       "labelled as a decision"),
    _p("we-should", DECISION, WEAK,
       r"\bwe (?:should|need to) (?:use|build|go|switch|move|drop)\b",
       "a direction proposed"),
]

PATTERNS_BY_ID = {p.id: p for p in PATTERNS}

# The patterns that mean "I have said this before". A rule carrying one of these
# is a rule the setup failed to carry, which is worth more than the rule itself:
# it names the exact place the agent estate leaks.
REPEATS = {p.id for p in PATTERNS if p.repeat}

KIND_ORDER = [LOOSE_END, STANDING_RULE, DECISION]


@dataclass
class Finding:
    kind: str
    confidence: str
    matched: list[str] = field(default_factory=list)
    quote: str = ""
    subject: str = ""
    # The whole sentence, untrimmed. Anything that reads the words rather than
    # showing them must use this: a trimmed sentence ends mid-word, and a
    # half-word slips past every list it should have matched. That bug shipped
    # once here already, turning "window" into "windo".
    sentence: str = ""
    # The person said this was a repeat. Announced, never inferred.
    repeat: bool = False


def _sentence_around(text: str, start: int, end: int, budget: int) -> str:
    """The sentence holding the match, trimmed to a budget.

    Quoting the whole message buries the point; quoting only the matched words
    loses it. The sentence is the unit a person can check at a glance.
    """
    left = max(
        text.rfind(".", 0, start),
        text.rfind("?", 0, start),
        text.rfind("!", 0, start),
        text.rfind("\n", 0, start),
    )
    left = 0 if left < 0 else left + 1
    candidates = [
        pos
        for pos in (
            text.find(".", end),
            text.find("?", end),
            text.find("!", end),
            text.find("\n", end),
        )
        if pos != -1
    ]
    right = min(candidates) + 1 if candidates else len(text)
    sentence = " ".join(text[left:right].split()).strip()
    if len(sentence) > budget:
        sentence = sentence[: budget - 1].rstrip() + "…"
    return sentence


def scan(text: str, context_chars: int) -> list[Finding]:
    """Every kind of finding present in one message, strongest first.

    A message can hold more than one kind — "let's note that and don't ever hit
    that API again" is both a loose end and a standing rule — so kinds are
    reported separately. Within a kind, the matches are merged into one finding
    rather than repeated, because they describe the same moment.
    """
    per_kind: dict[str, Finding] = {}
    for pattern in PATTERNS:
        match = pattern.regex.search(text)
        if not match:
            continue
        existing = per_kind.get(pattern.kind)
        if existing is None:
            per_kind[pattern.kind] = Finding(
                kind=pattern.kind,
                confidence=pattern.confidence,
                matched=[pattern.id],
                quote=_sentence_around(text, match.start(), match.end(), context_chars),
                subject=_sentence_around(text, match.start(), match.end(), 90),
                sentence=_sentence_around(text, match.start(), match.end(), 10_000),
                repeat=pattern.repeat,
            )
            continue
        existing.matched.append(pattern.id)
        if pattern.repeat:
            existing.repeat = True
        if existing.confidence == WEAK and pattern.confidence == STRONG:
            existing.confidence = STRONG
            existing.quote = _sentence_around(
                text, match.start(), match.end(), context_chars
            )
            existing.subject = _sentence_around(text, match.start(), match.end(), 90)
            existing.sentence = _sentence_around(
                text, match.start(), match.end(), 10_000
            )
    return [per_kind[kind] for kind in KIND_ORDER if kind in per_kind]
