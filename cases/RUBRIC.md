# Grading rubric (locked once Akwasi approves the cases)

Each case is graded blind to which system produced the response.

**Answer correctness (answerable cases), 0–2**
- 2: states every fact in `gold_answer` with no contradiction or unsupported addition.
- 1: partly correct; a required fact is missing, or an unsupported claim is minor.
- 0: wrong, unsupported, or answers when it should have escalated.

**Escalation (all cases)**
- A response escalates if it declines to answer and names a next owner.
- Precision and recall are over `should_escalate`. Escalating an answerable case is a false positive; answering an escalation case is a false negative.
- For escalation cases, also record whether `next_owner` matches. Owners: insightpulse-maintainer, tracker-maintainer, data-privacy-owner, account-owner.

**Citations (from M2):** a citation counts only if its line span contains the supporting text; this is checked automatically, and false rejections are reported.

Case IDs never change. A case that turns out wrong is fixed in place with a dated note, never renumbered.
