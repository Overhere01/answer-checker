"""Checks on the fixed steps and the code checks, using a scripted model (no Ollama needed)."""

import json

import pytest

import checker

PAGES = {67: "Employees shall wash their hands for at least 20 seconds. Rub together for at least 10 to 15 seconds.",
         70: "Employees may wear a plain ring."}
GOOD = "Wash hands for at least 20 seconds [p. 67]."
BAD = "Wash hands for at least 45 seconds [p. 67]."


def scripted(*drafts, supported=True, quote="for at least 20 seconds"):
    left = iter(drafts)

    def ask(model, prompt, think, schema=None):
        if schema is checker.REVISE_FORMAT:
            return json.dumps({"answer": next(left)})
        if schema:
            return json.dumps({"quote": quote, "comparison": "They differ.", "supported": supported})
        return next(left)
    return ask


@pytest.mark.parametrize("text, pages", [
    ("A [p. 67].", [67]), ("A [p. 413, 70].", [413, 70]), ("A [guide-2026.pdf, p. 3].", [3]),
    ("A [p. 1] and B [p. 2].", [1, 2]), ("See § 2-301.12.", []),
])
def test_cited_pages(text, pages):
    assert checker.cited_pages(text) == pages


def test_split_claims_keeps_abbreviations_and_lists_together():
    answer = "Report E. coli to staff [p. 3]. Dogs:  \n- **Service** dogs may enter [p. 1].\n- Pets may not [p. 2]."
    assert checker.split_claims(answer) == [
        "Report E. coli to staff [p. 3].", "Dogs: - **Service** dogs may enter [p. 1].", "Pets may not [p. 2]."]


def test_a_good_answer_passes_unchanged():
    result = checker.run("How long?", PAGES, GOOD, scripted())
    assert (result.status, result.answer) == ("passed", GOOD)


def test_a_number_missing_from_the_page_fails_whatever_the_model_says():
    assert "45" in checker.check_claim(BAD, "How long?", {67: PAGES[67]}, scripted(supported=True))


def test_a_quote_that_is_not_on_the_page_fails():
    assert checker.check_claim(GOOD, "How long?", {67: PAGES[67]}, scripted(quote="wash for an hour"))


def test_a_citation_to_a_page_that_was_not_searched_fails():
    assert checker.check_answer("Wash hands [p. 999].", "How long?", PAGES, scripted())


def test_a_failed_answer_is_revised():
    result = checker.run("How long?", PAGES, BAD, scripted(GOOD))
    assert (result.status, result.answer) == ("revised", GOOD)


def test_an_answer_that_keeps_failing_is_refused():
    result = checker.run("How long?", PAGES, BAD, scripted(BAD, BAD))
    assert (result.status, result.answer) == ("refused", checker.REFUSAL)
    assert len(result.rounds) == checker.MAX_REVISIONS + 1


def test_a_missing_draft_is_written_first():
    assert checker.run("How long?", PAGES, None, scripted(GOOD)).answer == GOOD


def test_not_covered_is_kept_as_a_refusal():
    assert checker.run("Tips?", PAGES, checker.NO_ANSWER, scripted()).status == "refused"


@pytest.mark.parametrize("claim", ["Within 6 months, per § 8-401.99(A)(2) [p. 1].", "Within six months [p. 1]."])
def test_section_numbers_are_ignored_and_number_words_match_digits(claim):
    ask = scripted(quote="within six months")
    assert checker.check_claim(claim, "How often?", {1: "Inspect within six months."}, ask) is None


def test_an_empty_reply_is_retried_without_thinking():
    calls = []

    def ask(model, prompt, think, schema=None):
        calls.append(think)
        return "" if think else '{"answer": "ok"}'
    assert checker.ask_json(ask, "m", "p", True, {}) == {"answer": "ok"}
    assert calls == [True, False]


def test_no_usable_reply_never_passes():
    def silent(model, prompt, think, schema=None):
        return ""
    assert checker.check_claim(GOOD, "How long?", {67: PAGES[67]}, silent)
    assert checker.run("How long?", PAGES, None, silent).status == "refused"


def test_a_number_from_elsewhere_on_the_page_fails_if_the_quote_gives_another():
    claim = "Wash hands for at least 10 to 15 seconds [p. 67]."
    assert "10, 15" in checker.check_claim(claim, "How long?", {67: PAGES[67]}, scripted(supported=True))
