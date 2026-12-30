"""Check every claim in an answer against the page it cites, then revise or refuse.

Usage:
    uv run python checker.py Q01               # check citewise's saved answer to question 1
    uv run python checker.py Q01 --new-draft   # write a new draft first

The steps are fixed: draft, check each claim, revise what failed, check again. After MAX_REVISIONS
the answer is refused rather than shown with a claim that failed.
"""

import argparse
import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path

import ollama

DATA = Path(__file__).resolve().parent / "data"
WRITER = os.getenv("WRITER_MODEL", "qwen3:8b")
CHECKER = os.getenv("CHECKER_MODEL", "qwen3:8b")
CHECKER_THINKS = os.getenv("CHECKER_THINK", "false").lower() == "true"
MAX_REVISIONS = 2
NO_ANSWER = "The documents provided don't cover this."  # citewise's own refusal
REFUSAL = "I couldn't verify an answer to this in the documents."
CITATION = re.compile(r"\[[^\[\]]*?\bp\.\s*([\d,\sp.]+)\]")
SECTION = re.compile(r"(?:§+|¶+|\bsection\b)\s*\d[\w\-.()]*", re.I)  # "§ 3-501.16(A)(2)" is a reference, not a fact
NUMBER = re.compile(r"\d+(?:\.\d+)?")
NUMBER_WORDS = {w: str(n) for n, w in enumerate(
    "one two three four five six seven eight nine ten eleven twelve".split(), 1)}

DRAFT = """Answer the question using only the pages below. After each sentence, cite its page like [p. 42]. \
If the pages don't contain the answer, reply exactly: "{no_answer}" Be concise.

{pages}

Question: {question}"""

CHECK = """You check one claim from an answer against the manual pages it cites.

{pages}

Question the answer responds to: {question}
Claim: {claim}

First copy the one sentence from the pages that best settles whether the claim is right, word for word. Then \
compare every number, condition and "must", "may" or "not" in the claim with it, in one short sentence. The claim is \
supported only if the pages say the same thing about the same subject, and it doesn't answer the question wrongly. \
Differences in wording, and details the claim leaves out, are fine."""

CHECK_FORMAT = {"type": "object", "required": ["quote", "comparison", "supported"], "properties": {
    "quote": {"type": "string"}, "comparison": {"type": "string"}, "supported": {"type": "boolean"}}}

REVISE = """Some claims in this answer failed a check against the manual. Write a corrected answer.

{pages}

Question: {question}

Answer to correct:
{answer}

Failed claims:
{problems}

Correct or remove each failed claim and keep the rest. Use only the pages above. After each sentence, cite its page \
like [p. 42]. If the pages don't contain the answer, reply exactly: "{no_answer}" Write the answer for the person who \
asked, without mentioning the check or the corrections."""
REVISE_FORMAT = {"type": "object", "required": ["answer"], "properties": {"answer": {"type": "string"}}}


@dataclass
class Failure:
    claim: str
    reason: str


@dataclass
class Result:
    answer: str
    status: str  # "passed", "revised" or "refused"
    rounds: list[tuple[str, list[Failure]]] = field(default_factory=list)  # each answer checked, and what failed


def ask_model(model: str, prompt: str, think: bool, schema: dict | None = None) -> str:
    return ollama.chat(model, [{"role": "user", "content": prompt}], think=think, format=schema,
                       options={"temperature": 0, "seed": 1, "num_ctx": 16384}).message.content.strip()


def ask_json(ask, model: str, prompt: str, think: bool, schema: dict) -> dict | None:
    """The model's JSON reply. Long thinking can use up the context and leave no reply, so retry once without it."""
    for thinking in [True, False] if think else [False]:
        try:
            return json.loads(ask(model, prompt, thinking, schema))
        except json.JSONDecodeError:
            continue
    return None


def cited_pages(text: str) -> list[int]:
    return list(dict.fromkeys(int(n) for m in CITATION.finditer(text) for n in re.findall(r"\d+", m[1])))


def split_claims(answer: str) -> list[str]:
    """One claim per sentence or bullet. A line that introduces a list is joined to its first item."""
    text = re.sub(r":[ \t]*\n+", ": ", answer)
    parts = re.split(r"(?<=[.!?])\s+(?=[A-Z*])|\n+", text)
    return [p.strip(" -") for p in parts if re.search(r"\w", p)]


def squash(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def numbers(text: str) -> list[str]:
    """Every number in the text as digits, with "six" read as 6."""
    text = re.sub(r"[a-z]+", lambda m: NUMBER_WORDS.get(m[0], m[0]), text.lower())
    return NUMBER.findall(text)


def show(pages: dict[int, str]) -> str:
    return "\n\n".join(f"<page number=\"{n}\">\n{text}\n</page>" for n, text in pages.items())


def check_claim(claim: str, question: str, pages: dict[int, str], ask=ask_model) -> str | None:
    """Why the claim fails against these pages, or None if it holds. Code checks first; they can't be talked round."""
    if not pages:
        return "It cites no page that was searched."
    words = SECTION.sub("", CITATION.sub("", claim))
    text = "\n".join(pages.values())
    missing = [n for n in numbers(words) if n not in numbers(text) and n != "1"]  # "one" is rarely a figure
    if missing:
        return f"The cited page doesn't contain: {', '.join(missing)}."
    verdict = ask_json(ask, CHECKER, CHECK.format(pages=show(pages), question=question, claim=words),
                       CHECKER_THINKS, CHECK_FORMAT)
    if verdict is None:
        return "The checker gave no usable verdict."
    if not verdict["supported"]:
        return verdict["comparison"]
    quoted = [squash(q) for q in re.split(r"\.\.\.|…", verdict["quote"]) if squash(q)]
    if not quoted or not all(q in squash(text) for q in quoted):
        return "The checker couldn't point to a passage on the cited page that supports it."
    in_quote = numbers(SECTION.sub("", verdict["quote"]))
    differ = [n for n in numbers(words) if n not in in_quote and n != "1"]
    if in_quote and differ:  # the model can quote "20 seconds" and still call "15 seconds" supported
        return f"The passage says \"{verdict['quote']}\", which doesn't contain: {', '.join(differ)}."
    return None


def check_answer(answer: str, question: str, pages: dict[int, str], ask=ask_model) -> list[Failure]:
    everywhere = cited_pages(answer)
    if not split_claims(answer):
        return [Failure(answer, "The answer is empty.")]
    failures = []
    for claim in split_claims(answer):
        cited = cited_pages(claim) or everywhere  # an uncited sentence is checked against the answer's other pages
        reason = check_claim(claim, question, {n: pages[n] for n in cited if n in pages}, ask)
        if reason:
            failures.append(Failure(claim, reason))
    return failures


def run(question: str, pages: dict[int, str], draft: str | None = None, ask=ask_model) -> Result:
    """Draft (unless given one), check, and revise until every claim holds or the revisions run out."""
    answer = draft or ask(WRITER, DRAFT.format(pages=show(pages), question=question, no_answer=NO_ANSWER), True)
    rounds = []
    for revision in range(MAX_REVISIONS + 1):
        if answer.strip('" ') == NO_ANSWER:
            return Result(NO_ANSWER, "refused", rounds)
        failures = check_answer(answer, question, pages, ask)
        rounds.append((answer, failures))
        if not failures:
            return Result(answer, "revised" if revision else "passed", rounds)
        if revision < MAX_REVISIONS:
            problems = "\n".join(f"- {f.claim}\n  Problem: {f.reason}" for f in failures)
            reply = ask_json(ask, WRITER, REVISE.format(pages=show(pages), question=question, answer=answer,
                                                        problems=problems, no_answer=NO_ANSWER), True, REVISE_FORMAT)
            answer = reply["answer"].strip() if reply else ""  # an empty answer fails the next check
    return Result(REFUSAL, "refused", rounds)


def load(question_id: str) -> tuple[dict, dict[int, str]]:
    """A saved citewise answer, and the pages citewise found for it."""
    item = json.loads((DATA / "answers.json").read_text())[question_id]
    pages = json.loads((DATA / "pages.json").read_text())
    return item, {int(key.rsplit("#p", 1)[1]): pages[key] for key in item["pages"]}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("id", help="a question from data/answers.json, Q01 to Q50")
    parser.add_argument("--new-draft", action="store_true", help="write a new draft instead of using citewise's answer")
    args = parser.parse_args()
    item, pages = load(args.id.upper())
    print(f"Question: {item['question']}")
    result = run(item["question"], pages, None if args.new_draft else item["answer"])
    for n, (answer, failures) in enumerate(result.rounds):
        print(f"\n{'Draft' if n == 0 else f'Revision {n}'}:\n{answer}\n")
        for f in failures:
            print(f"  FAILED  {f.claim}\n          {f.reason}")
        if not failures:
            print("  Every claim holds.")
    print(f"\nResult: {result.status}\n{result.answer}")


if __name__ == "__main__":
    main()
