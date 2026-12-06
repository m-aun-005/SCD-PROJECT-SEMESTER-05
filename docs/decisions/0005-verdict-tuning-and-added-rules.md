# ADR-0005: Two added verdict rules and tuned thresholds

- **Title**: Add a risk-score blocker and a scorer-confidence abstain to M11, then tune T_go / T_no / floor on the labelled set
- **Status**: Accepted
- **Context**: Guide §10 asks us to tune the verdict rules on a hand-labelled set. Our set has 30 cases (24 tune, 6 holdout) in `eval/verdict/labelled_ideas.json`. With the spec's starting rules (T_go 70, T_no 50, floor 1.5) the engine agreed with the human verdict on 83.3% of the tune split but only 50% (3/6) of the holdout. A threshold search on the tune split could not fix the holdout, because the misses came from the rules, not the numbers:
  - **lbl_26**: Risk scored 1.0 ("serious exposure without mitigation" in the rubric), but no blocker was named, so the Risk gate passed and the floor rule only gave PIVOT. Both members said NO-GO.
  - **lbl_27**: every scorer had confidence 0.45, but many sources lifted the overall confidence to 0.56 (formula 0.7 · mean + 0.3 · min(1, sources / 5)). The engine answered GO; the humans said INSUFFICIENT EVIDENCE.
- **Options**:
  1. Keep the spec's rules and only move the thresholds.
  2. Add two rules, both off by default in the code and switched on in `config/verdict.yaml` (the ConfigMap):
     - `gates.risk_score_blocker_max: 1.0`: a confident Risk score ≤ 1.0 fails the Risk gate, even when no blocker is named. A risk scorer that abstained (score 0, confidence below `min_confidence`) does not count, because unknown risk must lead to abstaining, not to NO-GO.
     - `thresholds.min_mean_dimension_confidence: 0.5`: the engine abstains when the scorers' own mean confidence is below 0.5, even if many sources lift the overall confidence above `min_confidence`.
  3. Re-label the two cases to match the engine.
- **Decision**: Option 2. Then search the thresholds on the tune split (GO-on-NO-GO errors penalised ×2, ties broken toward the current values): **T_go 71, T_no 51, floor 1.75**.
- **Why**: Each rule follows a principle the spec already states. The rubric's Risk score of ≤ 1 describes a blocker, so it should block like a named one. "Abstain rather than guess" (U10) should not be overridden by source count when the scorers themselves are unsure. Option 3 would change human labels to fit the machine. Results (`eval/verdict/tuning_report.md`):

  | Rules | Tune | Holdout | GO on a NO-GO |
  |---|---:|---:|---:|
  | Spec starting rules (70 / 50 / 1.5) | 83.3% (20/24) | 50.0% (3/6) | 0 |
  | Added rules, spec thresholds | 83.3% (20/24) | 83.3% (5/6) | 0 |
  | Added rules, tuned 71 / 51 / 1.75 | 95.8% (23/24) | 83.3% (5/6) | 0 |

  Remaining misses:
  - **lbl_17** (holdout): score 69.0, humans said GO, engine said PIVOT, flagged BORDERLINE.
  - **lbl_33** (tune): the spec's Duplicate gate. We keep the spec rule.
- **Cost**:
  - **Holdout no longer fully independent.** The two rules were chosen after reading holdout errors, so the 83.3% holdout figure is optimistic for them. Only the thresholds were searched on the tune split alone. New labelled cases would give a clean check.
  - **Worked example no longer GO.** The spec's worked example (70.5) is now PIVOT (BORDERLINE) under T_go 71.
  - **Test changes.** Unit tests that check the spec's rules pin them with the built-in defaults; the tuned rules have their own tests. The nightly baseline now expects ≥ 90% agreement on the whole set (currently 93.3%, 28/30).
- **AI use**:
  - The AI assistant found the two rule gaps from the holdout errors, implemented them and ran the search.
  - The AI assistant found and fixed a bug in its first version, where an abstained Risk scorer caused NO-GO.
  - We reviewed the rules against the rubric and accepted them.

## Update (same day): abstained scorers do not breach the floor

The first live run (`docs/evidence/logs/E2E00_summary.md`) showed a third gap. When a scorer
call fails, for example on a provider rate limit, or the scorer cites no evidence, it abstains
with score 0 and confidence 0. The floor rule then read that 0 as a real weakness and turned a GO
into PIVOT ("competition 0.00 is below floor").

The engine now treats a first-five dimension with no evidence ids and confidence below
`min_confidence` as unknown. Such a dimension gives INSUFFICIENT_EVIDENCE naming it, never a floor
PIVOT. This follows the same principle as the abstained-risk case above.

The rule applies in the spec defaults too, because it only changes cases the spec does not
describe (a dimension with no score). The labelled-set results are unchanged:

- tune 95.8%;
- holdout 83.3%.
