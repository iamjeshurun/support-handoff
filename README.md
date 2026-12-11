# support-handoff

Answers bounded support cases with verified citations, escalates when it can't, and writes a handoff the next person can continue (SPEC.md). The knowledge base is a pinned snapshot of InsightPulse and Internship Discovery Tracker docs in `corpus/`.

```bash
python3 -m venv .venv && .venv/bin/pip install pytest
PATH=.venv/bin:$PATH make test   # case and span checks
PATH=.venv/bin:$PATH make m1     # retrieval baseline -> reports/baseline.json
```
