# Verdict Tuning Report (Guide §10)

- Labelled cases: 30 (24 tune, 6 holdout); unlabelled (skipped): 0
- Inter-rater agreement: 0.5556 raw, Cohen's kappa 0.3872 over 18 independently labelled case(s)
- Before (spec starting rules): T_go=70, T_no=50, floor=1.5; no added rules
- Added rules only (ADR-0005): T_go=70, T_no=50, floor=1.5; risk-score blocker and mean-confidence abstain on
- After (config/verdict.yaml): T_go=71, T_no=51, floor=1.75; risk-score blocker and mean-confidence abstain on
- Threshold search on the tune split recommends T_go=71, T_no=51, floor=1.75 (same as the rules file)

Rules ADR-0005 added were chosen after looking at holdout errors, so the holdout is no longer fully independent for them; the thresholds were searched on the tune split only.

## Before (spec starting rules)

**Tune split** — agreement 83.3% (20/24), GO-on-NO-GO errors: 0

| Human \ System | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE |
|---|---:|---:|---:|---:|
| GO | 6 | 0 | 0 | 0 |
| PIVOT | 2 | 4 | 1 | 0 |
| NO-GO | 0 | 1 | 7 | 0 |
| INSUFFICIENT_EVIDENCE | 0 | 0 | 0 | 3 |

**Holdout split** — agreement 50.0% (3/6), GO-on-NO-GO errors: 0

| Human \ System | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE |
|---|---:|---:|---:|---:|
| GO | 1 | 1 | 0 | 0 |
| PIVOT | 0 | 2 | 0 | 0 |
| NO-GO | 0 | 1 | 0 | 0 |
| INSUFFICIENT_EVIDENCE | 1 | 0 | 0 | 0 |

## Added rules at the spec thresholds

**Tune split** — agreement 83.3% (20/24), GO-on-NO-GO errors: 0

| Human \ System | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE |
|---|---:|---:|---:|---:|
| GO | 6 | 0 | 0 | 0 |
| PIVOT | 2 | 4 | 1 | 0 |
| NO-GO | 0 | 1 | 7 | 0 |
| INSUFFICIENT_EVIDENCE | 0 | 0 | 0 | 3 |

**Holdout split** — agreement 83.3% (5/6), GO-on-NO-GO errors: 0

| Human \ System | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE |
|---|---:|---:|---:|---:|
| GO | 1 | 1 | 0 | 0 |
| PIVOT | 0 | 2 | 0 | 0 |
| NO-GO | 0 | 0 | 1 | 0 |
| INSUFFICIENT_EVIDENCE | 0 | 0 | 0 | 1 |

## After (config/verdict.yaml)

**Tune split** — agreement 95.8% (23/24), GO-on-NO-GO errors: 0

| Human \ System | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE |
|---|---:|---:|---:|---:|
| GO | 6 | 0 | 0 | 0 |
| PIVOT | 0 | 6 | 1 | 0 |
| NO-GO | 0 | 0 | 8 | 0 |
| INSUFFICIENT_EVIDENCE | 0 | 0 | 0 | 3 |

**Holdout split (not used for the threshold search)** — agreement 83.3% (5/6), GO-on-NO-GO errors: 0

| Human \ System | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE |
|---|---:|---:|---:|---:|
| GO | 1 | 1 | 0 | 0 |
| PIVOT | 0 | 2 | 0 | 0 |
| NO-GO | 0 | 0 | 1 | 0 |
| INSUFFICIENT_EVIDENCE | 0 | 0 | 0 | 1 |
