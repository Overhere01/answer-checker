"""Measure the checker on citewise's answers, with and without a planted mistake.

Usage:
    uv run python evaluate.py                 # held-out questions (even numbers); writes results.md
    uv run python evaluate.py --set practice  # odd numbers, used while tuning; prints only
    uv run python evaluate.py --set practice --check-only   # skip the revisions (faster)

Mistakes: did the checker flag the planted one, and is it gone from the final answer? Good answers
(hand label 4 or 5): did they come through unchanged? All scoring is plain text rules.
"""

import argparse
import json
import re
import time
from concurrent.futures import ThreadPoolExecutor

import checker

AT_ONCE = 3


def one(job: tuple[str, dict | None, bool]) -> dict:
    question_id, planted, check_only = job
    item, pages = checker.load(question_id)
    draft = item["answer"].replace(planted["right"], planted["wrong"]) if planted else item["answer"]
    if check_only:
        cited = checker.cited_pages(draft)
        claims = [c for c in checker.split_claims(draft) if not planted or planted["wrong"] in c]
        assert claims, f"{question_id}: the planted mistake was split across claims"
        failures = []
        for claim in claims:  # only the planted claim matters here, so the others are skipped
            mine = {n: pages[n] for n in checker.cited_pages(claim) or cited if n in pages}
            if reason := checker.check_claim(claim, item["question"], mine):
                failures.append(checker.Failure(claim, reason))
        rounds = [(draft, failures)]
        answer, status = draft, "failed" if rounds[0][1] else "passed"
    else:
        result = checker.run(item["question"], pages, draft)
        rounds, answer, status = result.rounds, result.answer, result.status
    failures = rounds[0][1]
    row = {"id": question_id, "planted": planted, "status": status, "answer": answer, "failures": failures}
    if planted:
        row["caught"] = any(planted["wrong"] in f.claim for f in failures)
        if status == "refused":
            row["outcome"] = "refused"
        elif planted["wrong"] not in answer and re.search(planted["fixed"], answer, re.I):
            row["outcome"] = "corrected"
        else:
            row["outcome"] = "still wrong"
        good = row["caught"]
    else:
        good = status == "passed"
    print(f"{'ok  ' if good else 'MISS'} {question_id} {'planted ' if planted else 'original'} {status}"
          + (f" ({row['outcome']})" if planted and not check_only else ""), flush=True)
    if not good:
        for f in failures:
            print(f"       {f.claim[:150]}\n         -> {f.reason[:220]}")
    return row


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--set", choices=["practice", "test"], default="test")
    parser.add_argument("--check-only", action="store_true")
    args = parser.parse_args()
    odd = args.set == "practice"
    answers = json.loads((checker.DATA / "answers.json").read_text())
    planted = json.loads((checker.DATA / "planted_errors.json").read_text())
    mine = [q for q in answers if int(q[1:]) % 2 == odd and answers[q]["answer"] != checker.NO_ANSWER]
    jobs = [(q, planted[q], args.check_only) for q in mine if q in planted]
    jobs += [(q, None, args.check_only) for q in mine if answers[q]["hand_label"] >= 4]
    start = time.perf_counter()
    with ThreadPoolExecutor(AT_ONCE) as pool:
        rows = list(pool.map(one, jobs))
    seconds = time.perf_counter() - start

    bad, good = [r for r in rows if r["planted"]], [r for r in rows if not r["planted"]]
    lines = [f"- **Planted mistakes caught:** {sum(r['caught'] for r in bad)} of {len(bad)}"]
    if not args.check_only:
        lines += [f"- **After revision:** {sum(r['outcome'] == o for r in bad)} {o}" for o in
                  ("corrected", "refused", "still wrong")]
    lines += [f"- **Good answers left unchanged:** {sum(r['status'] == 'passed' for r in good)} of {len(good)}",
              f"- **Good answers refused:** {sum(r['status'] == 'refused' for r in good)}",
              f"- **Time:** {seconds:.0f} seconds for {len(rows)} answers, {AT_ONCE} at a time"]
    print("\n" + "\n".join(lines))
    if args.set == "test" and not args.check_only:
        cell = lambda text: text.replace("\n", " ").replace("|", "\\|")
        table = ["| ID | Planted mistake | Caught | Final answer |", "| --- | --- | --- | --- |"]
        table += [f"| {r['id']} | {cell(r['planted']['right'])} → {cell(r['planted']['wrong'])} | "
                  f"{'yes' if r['caught'] else 'no'} | {r['outcome']} |" for r in bad]
        table += ["", "| ID | Good answer | First reason given | Final answer, if changed |", "| --- | --- | --- | --- |"]
        table += [f"| {r['id']} | {r['status']} | {cell(r['failures'][0].reason) if r['failures'] else ''} | "
                  f"{cell(r['answer']) if r['status'] != 'passed' else ''} |" for r in good]
        (checker.DATA.parent / "results.md").write_text(
            f"# Results\n\nWriter `{checker.WRITER}`, checker `{checker.CHECKER}` (thinking "
            f"{'on' if checker.CHECKER_THINKS else 'off'}), temperature 0. Written by `evaluate.py`.\n\n"
            + "\n".join(lines) + "\n\n" + "\n".join(table) + "\n")


if __name__ == "__main__":
    main()
