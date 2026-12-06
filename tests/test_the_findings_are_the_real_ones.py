"""Detection, checked against sentences that were actually typed to an agent.

Every string in this file is a real message from a real transcript, quoted with
its date. They are the regression anchors: if a pattern change stops catching
these, it has stopped catching the thing the product was built for.

Names, amounts and project labels have been changed — the phrasing is what is
under test, and the biography is nobody's business. Nothing else was touched:
the typos, the shouting and the punctuation are exactly as typed, because those
are what a pattern actually has to survive.
"""

import sys
import unittest
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from lib import notes, signals  # noqa: E402
from lib.index import Entry, distinctive_terms, mark_followups  # noqa: E402

CONTEXT = 260


def _kinds(text):
    return {f.kind for f in signals.scan(text, CONTEXT)}


def _repeat(text):
    return any(f.repeat for f in signals.scan(text, CONTEXT))


class ARuleGivenTwiceSaysSoItself(unittest.TestCase):
    """Repeats are announced, not inferred.

    Clustering rules by shared words was tried against the real corpus and it
    fails: it merged "stop asking questions you don't want answered" with "put
    the tickets in priority order" because both mention agents, and the groups
    grew into blobs of nine unrelated rules. These sentences say it themselves.
    """

    def test_being_told_something_a_second_time_is_a_repeat(self):
        """A trading project, 2026-07-24."""
        self.assertTrue(_repeat("I told you yesterday there is no withdrawal this month"))

    def test_asking_what_was_agreed_is_a_repeat(self):
        """A trading project, 2026-08-17."""
        self.assertTrue(_repeat("What did we say about the verbous excuses?"))

    def test_a_behaviour_that_keeps_coming_back_is_a_repeat(self):
        """A trading project, 2026-06-28."""
        self.assertTrue(_repeat("We have to talk about the way you keep changing ticekt formating."))

    def test_citing_the_agreement_back_is_a_repeat(self):
        """A trading project, 2026-08-04."""
        self.assertTrue(_repeat("to confirm that what we agreed on is in fact being considered"))

    def test_counting_out_loud_is_a_repeat(self):
        """A trading project, 2026-07-15."""
        self.assertTrue(
            _repeat("How many times have I asked you NOT to use expresssions that make no sense")
        )

    def test_restating_at_the_start_of_a_sentence_is_a_repeat(self):
        """toolbox, 2026-08-20."""
        self.assertTrue(_repeat("(Even would like an artfact version of it too). Again, 12 year old level."))

    def test_the_market_doing_something_many_times_is_not_a_rule_being_repeated(self):
        """A trading project, 2026-07-15. The counting pattern is about the person asking,
        not about anything that happened many times."""
        self.assertFalse(
            _repeat("How many times did they do the open close open close - deal no-deal")
        )

    def test_running_something_again_is_not_a_repeated_rule(self):
        self.assertFalse(_repeat("Please run the scan again once the market closes"))

    def test_a_first_time_rule_is_not_marked_as_a_repeat(self):
        """2026-08-11."""
        self.assertFalse(_repeat("Please don't hit the meta api with my account"))
        self.assertIn(signals.STANDING_RULE, _kinds("Please don't hit the meta api with my account"))


class TheFindingsAreTheRealOnes(unittest.TestCase):
    # --- loose ends, all real -------------------------------------------

    def test_the_eve_tunnel_deferral_is_caught(self):
        """toolbox, 2026-08-11 03:24. Lost for nine days."""
        self.assertIn(signals.LOOSE_END, _kinds("Ok noted, let's pick that up next session"))

    def test_putting_a_pin_in_something_is_caught(self):
        """toolbox, 2026-08-08."""
        self.assertIn(
            signals.LOOSE_END,
            _kinds("Let's put a pin into escalation ... if it becomes a problem we build it."),
        )

    def test_remembering_something_as_a_task_is_caught(self):
        """A trading project, 2026-08-11."""
        self.assertIn(
            signals.LOOSE_END,
            _kinds("Can you remember this as a task for next session then wrap up"),
        )

    def test_doing_it_next_session_is_caught(self):
        """A client site, 2026-08-11."""
        self.assertIn(
            signals.LOOSE_END,
            _kinds("do the dependency fix first next session if they are safe only of course"),
        )

    # --- standing rules, all real ---------------------------------------

    def test_a_hard_instruction_is_a_standing_rule(self):
        """2026-08-11."""
        self.assertIn(
            signals.STANDING_RULE,
            _kinds("Please don't hit the meta api with my account my last account got banned"),
        )

    def test_a_boundary_is_a_standing_rule(self):
        """2026-08-11."""
        self.assertIn(
            signals.STANDING_RULE,
            _kinds("You have no business making calls to meta for a product that is not yours"),
        )

    def test_a_repeated_rule_is_a_standing_rule(self):
        """toolbox, 2026-08-08."""
        self.assertIn(
            signals.STANDING_RULE,
            _kinds("What did we say about you commenting on other agents work if not in a build?"),
        )

    # --- decisions, all real --------------------------------------------

    def test_a_stated_preference_is_a_decision(self):
        """2026-08-14."""
        self.assertIn(
            signals.DECISION,
            _kinds("I would rather have that a flag on the recommendation than something that hard rejects"),
        )

    def test_setting_direction_is_a_decision(self):
        """2026-08-11."""
        self.assertIn(
            signals.DECISION,
            _kinds("The focus should be on business ideas I can take on build location neutral"),
        )

    # --- the quality rules ----------------------------------------------

    def test_one_message_can_hold_two_kinds(self):
        kinds = _kinds("Let's note that for next session, and please don't ever call that API again")
        self.assertIn(signals.LOOSE_END, kinds)
        self.assertIn(signals.STANDING_RULE, kinds)

    def test_a_weak_match_is_marked_not_deleted(self):
        found = signals.scan("We should use the other approach instead of this one", CONTEXT)
        self.assertTrue(found)
        self.assertEqual(found[0].confidence, signals.WEAK)

    def test_a_strong_match_beats_a_weak_one_in_the_same_message(self):
        found = signals.scan(
            "Let's note this. Actually, please don't do that again.", CONTEXT
        )
        rules = [f for f in found if f.kind == signals.STANDING_RULE]
        self.assertEqual(rules[0].confidence, signals.STRONG)

    def test_ordinary_conversation_produces_nothing(self):
        self.assertEqual(_kinds("Market opens in 14 minutes I think"), set())
        self.assertEqual(_kinds("Did you rerun the preflight?"), set())

    def test_the_quote_is_the_sentence_not_the_whole_message(self):
        text = (
            "First a long preamble about something unrelated entirely. "
            "Let's pick that up next session. "
            "And then some more unrelated trailing chatter here."
        )
        found = signals.scan(text, CONTEXT)
        self.assertIn("next session", found[0].quote)
        self.assertNotIn("trailing chatter", found[0].quote)

    def test_the_quote_is_trimmed_to_the_stated_budget(self):
        found = signals.scan("Let's pick that up next session " + "x" * 500, 80)
        self.assertLessEqual(len(found[0].quote), 80)


class DistinctiveTerms(unittest.TestCase):
    def test_common_words_are_not_distinctive(self):
        terms = distinctive_terms("Let's pick that up next session")
        self.assertEqual(terms, set())

    def test_names_and_nouns_survive(self):
        terms = distinctive_terms("give the reporting agent a tunnel into the archive, the encrypted vault")
        self.assertIn("tunnel", terms)
        self.assertIn("archive", terms)
        self.assertIn("encrypted", terms)


class FollowUpsAreMarkedNotAssumed(unittest.TestCase):
    def _entry(self, subject, timestamp="2026-08-11T03:24:00Z"):
        return Entry(
            kind=signals.LOOSE_END,
            confidence=signals.STRONG,
            matched=["next-session"],
            quote=subject,
            subject=subject,
            project="proj",
            project_label="proj",
            session="s1",
            timestamp=timestamp,
            line_number=1,
            terms=sorted(distinctive_terms(subject)),
        )

    def test_a_later_message_about_the_same_thing_marks_it_handled(self):
        entry = self._entry("give the reporting agent a tunnel into the archive with the encrypted vault")
        timeline = [
            ("proj", "2026-08-14T09:00:00Z", "built the reporting tunnel for the archive, encrypted vault excluded")
        ]
        mark_followups([entry], timeline, 3, 0)
        self.assertEqual(entry.followed_up, "2026-08-14")

    def test_an_earlier_message_cannot_resolve_a_later_deferral(self):
        entry = self._entry("give the reporting agent a tunnel into the archive with the encrypted vault")
        timeline = [
            ("proj", "2026-08-01T09:00:00Z", "reporting tunnel archive encrypted vault chatter")
        ]
        mark_followups([entry], timeline, 3, 0)
        self.assertEqual(entry.followed_up, "")

    def test_a_different_project_does_not_resolve_it(self):
        entry = self._entry("give the reporting agent a tunnel into the archive with the encrypted vault")
        timeline = [
            ("other", "2026-08-14T09:00:00Z", "reporting tunnel archive encrypted vault done")
        ]
        mark_followups([entry], timeline, 3, 0)
        self.assertEqual(entry.followed_up, "")

    def test_a_shallow_overlap_does_not_resolve_it(self):
        entry = self._entry("give the reporting agent a tunnel into the archive with the encrypted vault")
        timeline = [("proj", "2026-08-14T09:00:00Z", "the agent said hello")]
        mark_followups([entry], timeline, 3, 0)
        self.assertEqual(entry.followed_up, "")

    def test_a_vague_deferral_is_left_unjudged_rather_than_guessed(self):
        entry = self._entry("let's pick that up next session")
        timeline = [("proj", "2026-08-14T09:00:00Z", "anything at all here")]
        mark_followups([entry], timeline, 3, 0)
        self.assertEqual(entry.followed_up, "")

    def test_a_standing_rule_is_never_marked_resolved(self):
        entry = self._entry("please don't ever call the meta api again")
        entry.kind = signals.STANDING_RULE
        timeline = [("proj", "2026-08-14T09:00:00Z", "meta api call ban confirmed again")]
        mark_followups([entry], timeline, 3, 0)
        self.assertEqual(entry.followed_up, "")


class AThresholdMustBeReachableByRealData(unittest.TestCase):
    """The bug this class exists to stop coming back.

    The follow-up rule demanded three shared words. Most findings carry two, and
    the code skipped anything with fewer words than the threshold — so no
    finding could ever be marked handled, on any input. The report said zero,
    which reads as "you finish nothing" rather than "this rule is broken".

    Real case: "Tee up the Exportly spike for next session" was answered the
    next day by "if exportly covers invoicer then fine, let's downgrade". One
    shared word, and the right answer is still yes.
    """

    def _entry(self, subject):
        return Entry(
            kind=signals.LOOSE_END,
            confidence=signals.STRONG,
            matched=["next-session"],
            quote=subject,
            subject=subject,
            project="a-project",
            project_label="a-project",
            session="s1",
            timestamp="2026-06-20T14:57:00Z",
            line_number=1,
            terms=sorted(distinctive_terms(subject)),
        )

    def test_a_two_word_subject_can_still_be_marked_handled(self):
        entry = self._entry("Tee up the Exportly spike for next session")
        self.assertEqual(len(entry.terms), 2)
        timeline = [
            ("a-project", "2026-06-21T12:33:00Z",
             "If exportly covers invoicer then fine, let's downgrade")
        ]
        mark_followups([entry], timeline, 3, 40)
        self.assertEqual(entry.followed_up, "2026-06-21")

    def test_one_rare_word_is_enough(self):
        entry = self._entry("Tee up the Exportly spike for next session")
        timeline = [("a-project", "2026-06-21T12:33:00Z", "exportly please")]
        mark_followups([entry], timeline, 3, 40)
        self.assertTrue(entry.followed_up)

    def test_one_common_word_is_not_enough(self):
        entry = self._entry("Let's park the Vercel project for a second")
        # "project" appears in many messages, so it is common vocabulary here.
        timeline = [
            ("a-project", "2026-06-21T09:00:00Z", f"unrelated project talk number {n}")
            for n in range(50)
        ]
        timeline.append(("a-project", "2026-06-22T09:00:00Z", "some other project entirely"))
        mark_followups([entry], timeline, 3, 40)
        self.assertEqual(entry.followed_up, "")

    def test_a_finding_with_no_terms_is_left_unjudged(self):
        entry = self._entry("let's pick that up next session")
        self.assertEqual(entry.terms, [])
        mark_followups([entry], [("a-project", "2026-06-25T09:00:00Z", "anything")], 3, 40)
        self.assertEqual(entry.followed_up, "")


class ADeferralCanPointBackwards(unittest.TestCase):
    """The tunnel case, which is the one the product was pitched on.

    "Ok noted, let's pick that up next session" names nothing by itself. What
    was deferred lived in the message before it. Judged alone, the single most
    valuable finding in the whole index gets filed as housekeeping.
    """

    TUNNEL = (
        "Oh before we go, if I wanted to give the reporting agent a tunnel into the "
        "archive (the private project), but only to selected areas (there is a encripted "
        "vault for example) could I do that?"
    )
    DEFERRAL = "Ok noted, let's pick that up next session"

    def _entry(self, previous):
        from lib.index import _entries_from_message
        from lib.transcripts import Message

        msg = Message(
            text=self.DEFERRAL,
            timestamp="2026-08-11T03:24:00Z",
            session="s1",
            project="proj",
            line_number=9,
        )
        found = [e for e in _entries_from_message(msg, 260, previous) if e.kind == signals.LOOSE_END]
        return found[0]

    def test_alone_it_names_nothing_and_is_housekeeping(self):
        entry = self._entry("")
        self.assertTrue(entry.routine)
        self.assertEqual(entry.terms, [])

    def test_with_the_message_before_it_the_subject_is_recovered(self):
        entry = self._entry(self.TUNNEL)
        self.assertFalse(entry.routine)
        self.assertIn("tunnel", entry.terms)
        self.assertIn("archive", entry.terms)

    def test_the_referenced_message_is_kept_so_it_can_be_shown(self):
        entry = self._entry(self.TUNNEL)
        self.assertIn("tunnel into the archive", entry.refers_to)

    def test_a_previous_message_that_also_names_nothing_does_not_rescue_it(self):
        entry = self._entry("ok sounds good")
        self.assertTrue(entry.routine)

    def _loose(self, text, previous=""):
        from lib.index import _entries_from_message
        from lib.transcripts import Message

        msg = Message(
            text=text, timestamp="2026-07-15T03:00:00Z", session="s1",
            project="proj", line_number=1,
        )
        found = [e for e in _entries_from_message(msg, 260, previous) if e.kind == signals.LOOSE_END]
        return found[0] if found else None

    def test_asking_to_wrap_up_is_housekeeping_even_when_it_mentions_work(self):
        """A product project, 2026-06-21. Seven of the first twenty-two open loops were
        this shape: the work words describe what the NEXT session should do,
        which is what a handover is for. Nothing was deferred."""
        entry = self._loose(
            "Then I want you to wrap up and I start a new session, we FIX what is "
            "broken first then we start this testing over"
        )
        self.assertTrue(entry.routine)

    def test_restarting_the_laptop_is_housekeeping(self):
        """toolbox, 2026-07-15."""
        entry = self._loose(
            "All good, do you think we can wrap up formally so I can restart the "
            "computer and we can pick up whats still open in the next session?"
        )
        self.assertTrue(entry.routine)

    def test_asking_for_something_to_be_kept_points_back_at_what_to_keep(self):
        """A trading project, 2026-08-11. "Remember this as a task" names nothing on its own
        - remember and task are how a deferral is phrased, not what it is about.
        The thing to remember was in the message before it."""
        entry = self._loose(
            "Can you remember this as a task for next session then wrap up to a "
            "proper handover.",
            previous=(
                "1. Wheel out the first one, my recomendation. 2. Ok with the "
                "trailing stop on the second but it should go long-term."
            ),
        )
        self.assertFalse(entry.routine)
        self.assertIn("trailing", entry.terms)

    def test_the_same_sentence_with_nothing_behind_it_is_housekeeping(self):
        """And it says so rather than inventing a subject."""
        entry = self._loose(
            "Can you remember this as a task for next session then wrap up to a "
            "proper handover."
        )
        self.assertTrue(entry.routine)

    def test_a_deferral_that_inherited_its_subject_is_never_housekeeping(self):
        """A website project, 2026-08-02. The whole reason this product exists, and it
        says wrap up in the same breath as dropping the thing."""
        entry = self._loose(
            "Sorry have to run, can we wrap up, let's pick this up the next session please.",
            previous=(
                "But it does mean we need to pick our project to get the site traffic "
                "up again! I hope you saved it somewhere."
            ),
        )
        self.assertFalse(entry.routine)
        self.assertIn("traffic", entry.terms)

    def test_a_deferral_that_names_its_own_work_ignores_the_previous_message(self):
        from lib.index import _entries_from_message
        from lib.transcripts import Message

        msg = Message(
            text="Tee up the Exportly spike for next session",
            timestamp="2026-06-20T10:00:00Z",
            session="s1",
            project="proj",
            line_number=1,
        )
        entry = [e for e in _entries_from_message(msg, 260, self.TUNNEL) if e.kind == signals.LOOSE_END][0]
        self.assertFalse(entry.routine)
        self.assertEqual(entry.refers_to, "")
        self.assertIn("exportly", entry.terms)


class NotesAreGeneratedWhole(unittest.TestCase):
    def _entries(self):
        return [
            Entry(
                kind=signals.LOOSE_END,
                confidence=signals.STRONG,
                matched=["next-session"],
                quote="Ok noted, let's pick that up next session",
                subject="give the reporting agent a tunnel into the archive",
                project="-Users-you-code-toolchain",
                project_label="toolbox",
                session="3b269824",
                timestamp="2026-08-11T03:24:00Z",
                line_number=42,
                terms=["archive", "reporting", "tunnel"],
            )
        ]

    def test_every_note_says_it_is_generated(self):
        entries = self._entries()
        for body in (
            notes.open_loops(entries, 7, date(2026, 8, 21)),
            notes.standing_rules(entries),
            notes.decisions(entries),
            notes.summary(entries, 7, 1, date(2026, 8, 21)),
        ):
            self.assertIn("Generated by Paper Trail", body)
            self.assertIn("generated: true", body)

    def test_a_stale_loop_reports_its_age_and_its_source(self):
        body = notes.open_loops(self._entries(), 7, date(2026, 8, 21))
        self.assertIn("10 days old", body)
        self.assertIn("toolbox", body)
        self.assertIn("line 42", body)

    def test_a_loop_inside_the_window_is_not_called_stale(self):
        body = notes.open_loops(self._entries(), 30, date(2026, 8, 21))
        self.assertIn("Gone quiet (0)", body)
        self.assertIn("Recent, still fair (1)", body)

    def test_a_handled_loop_is_shown_so_it_can_be_disagreed_with(self):
        entries = self._entries()
        entries[0].followed_up = "2026-08-14"
        entries[0].followed_up_quote = "built the tunnel"
        body = notes.open_loops(entries, 7, date(2026, 8, 21))
        self.assertIn("Looks handled (1)", body)
        self.assertIn("2026-08-14", body)


if __name__ == "__main__":
    unittest.main()


class TheIndexAgreesWithThePageItLinksTo(unittest.TestCase):
    """Two places counted the same thing and disagreed: 42 versus 22.

    The index forgot to drop housekeeping matches. Something decided, something
    else displayed, and nothing tied them together.
    """

    def _entries(self):
        def one(subject, routine):
            return Entry(
                kind=signals.LOOSE_END,
                confidence=signals.STRONG,
                matched=["pick-up"],
                quote=subject,
                subject=subject,
                project="p",
                project_label="p",
                session="s",
                timestamp="2026-08-01T00:00:00Z",
                line_number=1,
                terms=["thing"],
                routine=routine,
            )

        return [one("real work dropped", False), one("let's wrap up", True)]

    def test_the_index_count_matches_the_open_loops_count(self):
        entries = self._entries()
        today = date(2026, 8, 21)
        index_body = notes.summary(entries, 7, 1, today)
        page_body = notes.open_loops(entries, 7, today)
        self.assertIn("| 1 | Put off", index_body)
        self.assertIn("**1 things you put off", page_body)

    def test_the_session_count_says_what_it_actually_counted(self):
        body = notes.summary(self._entries(), 7, 134, date(2026, 8, 21))
        self.assertIn("sessions that had something in them", body)
