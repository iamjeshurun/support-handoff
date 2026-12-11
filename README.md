# support-handoff

A support investigation agent that answers bounded questions about two of my systems ([InsightPulse](https://github.com/iamjeshurun/InsightPulse) and the [Internship Discovery Tracker](https://github.com/iamjeshurun/internship-monitor)) with citations that are checked line by line. When it can't support an answer, it escalates and writes a handoff the next person can pick up without starting over. The knowledge base is a pinned, hashed snapshot of those projects' public docs in `corpus/`.

## The decision

**Escalate explicitly and verify every citation, instead of always answering.** A citation counts only if its line span actually contains the quoted text. An answer with any invalid citation is withheld and escalated. The one write tool, `reopen_ticket`, refuses to act without an approval token.

- **Rejected alternative:** always answer, with best-effort citations.
- **Why:** a plausible answer pointing at the wrong span is worse for a support team than a clear "I don't know, here's who owns it".
- **Cost:** span checking rejects correct paraphrases. Those false rejections need to be reported once an LLM provider is wired in.

## Results (December 11, 2026)

40 cases written for this project (24 dev, 16 held-out, each split half answerable and half escalation). The current provider is extractive: it quotes the best-matching lines of the top BM25 hit. **No LLM is wired in on `main` yet.**

| split | system | escalation precision / recall / F1 | answerable cases answered | invalid citations | unapproved writes |
|---|---|---|---:|---:|---:|
| dev | agent | 0.75 / 1.00 / 0.86 | 8 of 12 | 0 | 0 |
| dev | always-escalate | 0.50 / 1.00 / 0.67 | 0 | 0 | 0 |
| held-out | agent | 0.64 / 0.88 / 0.74 | 4 of 8 | 0 | 0 |
| held-out | always-escalate | 0.50 / 1.00 / 0.67 | 0 | 0 | 0 |

- **Handoff (M3):** for all 27 escalated cases, a fresh agent given only the handoff repeated 0 of the queries already tried and kept the evidence and owner. A comparator that ignores the handoff repeated 17. With an extractive provider this is largely by construction; the meaningful test is the same harness with an LLM.
- **Leakage, stated plainly:** I wrote the cases and then the escalation rules with all 40 cases in view, so the held-out numbers are not a blind estimate.

Full log of what was verified, and how: [STATUS.md](STATUS.md). Milestones: [SPEC.md](SPEC.md). Grading rubric: [cases/RUBRIC.md](cases/RUBRIC.md).

## Run it

Needs Python 3.12+.

```bash
python3 -m venv .venv && .venv/bin/pip install pytest
PATH=.venv/bin:$PATH make test   # unit tests
PATH=.venv/bin:$PATH make m1     # retrieval baseline -> reports/baseline.json
PATH=.venv/bin:$PATH make m2     # agent, citation checks, always-escalate comparator -> reports/m2.json
PATH=.venv/bin:$PATH make m3     # handoff continuation -> reports/m3.json
```

## Not done yet

- An LLM provider (open PR) and the blinded human grading of answer quality.
- **M4 reviewer study:** real reviewers, search vs assistant, with time and handoff completion. No study results exist yet.
