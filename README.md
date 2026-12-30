# Answer checker

Checks every claim in an AI answer against the page it cites. A claim that fails is sent back to be corrected, and if it still fails after two tries, the answer is refused. It runs on your own computer with a small open model (`qwen3:8b`).

For example, an AI answer about the FDA Food Code said to wash hands "for at least 10 to 15 seconds". The cited page has both that figure, for the rubbing step, and the real rule. The checker flagged the claim, and the corrected answer says "at least 20 seconds".

## Why this is a workflow, not an agent

An agent chooses its own next step. Here the steps are always the same, so they are written in code:

1. **Draft** an answer from the pages, or take an existing one.
2. **Check** each claim against its cited page.
3. **Revise** the answer if any claim failed, then check it again, at most twice.
4. **Refuse** if a claim still fails.

For an example where the model does choose, see [helpdesk-agent](https://github.com/Overhere01/helpdesk-agent).

## What the code checks

A small model can be talked into agreeing with a wrong claim, so its verdict isn't enough. A claim also fails if:

- it cites no page that was searched
- it has a number that isn't on the cited page
- the checking model's supporting quote isn't really on the page
- the quote gives different numbers from the claim
- the model gives no usable verdict

## Results

I planted one mistake in each of 20 answers, such as "weekly" for "daily", then ran the checker once on questions kept aside while it was tuned. The same 20 answers were also run without the mistake.

| Measure | Result |
| --- | --- |
| Planted mistakes caught | **15 of 20** |
| Good answers left unchanged | **18 of 20** |
| Time | 779 seconds for all 40, three at a time, on an M5 Pro MacBook Pro |

After revision, 9 of the 15 caught answers were scored as corrected, 4 were refused and 2 were scored as still wrong. When I reran those two to read them, neither still had the mistake: one said "two minutes" where the scoring rule looked for "2", and the other dropped the false sentence. The scores are as first recorded.

**The five it missed** (Q06, Q10, Q22, Q24, Q36) include "weekly" for "daily" and 130°F for 135°F. The wrong answer was passed as if it were right, so this lowers the risk of a wrong answer but doesn't remove it.

**The two good answers it refused:**

- **Q12 was a fair flag.** 165°F is the right temperature for chicken, but the page the answer cites for it doesn't say so.
- **Q20 was a false alarm.** The claim was right, but the checker quoted only part of the rule.

With 20 questions, treat these scores as a rough guide. Every result is in [results.md](results.md).

**Thinking caught more but cost too much.** On the practice questions, before the last rule was added, letting the checking model think first gave:

| Practice questions | Thinking off | Thinking on |
| --- | --- | --- |
| Planted mistakes caught | 9 of 11 | 11 of 11 |
| Good answers left unchanged | 14 of 18 | 11 of 18 |
| Time for 29 answers | 108 seconds | 82 minutes |

It is off by default. Set `CHECKER_THINK=true` to turn it on.

## Run it

You need [uv](https://docs.astral.sh/uv/) and [Ollama](https://ollama.com).

```bash
ollama pull qwen3:8b
uv sync
uv run python checker.py Q01               # check a saved answer
uv run python checker.py Q01 --new-draft   # write a new answer first
```

Questions run from Q01 to Q50.

```bash
make test    # the steps and code checks, with a scripted model; needs no Ollama
make eval    # the 20 kept-aside questions, with the real model; rewrites results.md
```

Set `WRITER_MODEL` or `CHECKER_MODEL` to try other Ollama models.

## The data

- `data/pages.json`: 228 pages of the FDA Food Code, a US government work in the public domain.
- `data/answers.json`: 50 questions, with answers written by [citewise](https://github.com/Overhere01/citewise) and scored by hand for [llm-jury](https://github.com/Overhere01/llm-jury).
- `data/planted_errors.json`: the 31 planted mistakes, 11 for practice and 20 for the test, all written before tuning.

## Limits

- It checks an answer against its cited pages. It can't tell if a better page was never found.
- The planted mistakes each change one fact. Real mistakes can be subtler, and only two of the 50 saved answers were scored as wrong by hand, both in the practice half.
- The same model writes and checks by default, so the two can share blind spots.
- It isn't a source of food safety advice.
