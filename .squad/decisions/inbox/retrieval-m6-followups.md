### 2026-11-25: M6 eval follow-ups after #103/#104 reviews (Retrieval)
**By:** Retrieval · **Branch:** `squad/m6-live-followups` · **Approved by:** Rob (S-19 reword)

- **S-19 wording (Rob approved):** `data/README.md` live noise row, `HANDS_ON_LAB.md` SIM-A table and the live
  harness label now read "FQ-019-P1, then FQ-019 or abstain (never another block)". Behaviour is unchanged.
- **IR action on a pending part (Security N1 on #104):** when IR overrides, clears or takes offline a part
  whose candidates have not arrived, the late `candidates.updated` is still sent, but the part keeps IR's
  status **and its empty proposal**, so the tracker matches the `selection_audit` row (which recorded
  `proposed = null`). Tests cover override, clear and offline (Lead N2).
- **No resend (Lead N1 / Security N2 on #104):** a part is marked published before it is published, so a
  failure after its `candidates.updated` never republishes it as abstained.
- **Lab text (Security N3 on #104):** the live section now says each part appears when its own lookup
  finishes and, if a lookup fails partway, the parts already shown stand and the rest abstain.
- **Test only (Lead N1 on #103):** a sibling child answered earlier (FQ-003-P2) does not count as the parent;
  FQ-003-P1 still swaps to FQ-003. Passes on the merged code (locks existing behaviour).
- Decision-note wording: `answered` = proposed by Podium, not IR-confirmed (Security N1 / Lead N2 on #103);
  the #104 latency effect is labelled an estimate (Lead N3).
- No §7, §8, threshold or `data/` label change.
