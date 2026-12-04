# Verdict Tuning Report (Guide §10)

- Labelled cases: 30 (24 tune, 6 holdout); unlabelled (skipped): 0
- Inter-rater agreement: 0.5556 raw, Cohen's kappa 0.3872 over 18 independently labelled case(s)
- Before (current rules): T_go=70, T_no=50, floor=1.5
- After (searched on tune split): T_go=71, T_no=51, floor=1.75

## Before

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

## After

**Tune split** — agreement 95.8% (23/24), GO-on-NO-GO errors: 0

| Human \ System | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE |
|---|---:|---:|---:|---:|
| GO | 6 | 0 | 0 | 0 |
| PIVOT | 0 | 6 | 1 | 0 |
| NO-GO | 0 | 0 | 8 | 0 |
| INSUFFICIENT_EVIDENCE | 0 | 0 | 0 | 3 |

**Holdout split (not used for the search)** — agreement 50.0% (3/6), GO-on-NO-GO errors: 0

| Human \ System | GO | PIVOT | NO-GO | INSUFFICIENT_EVIDENCE |
|---|---:|---:|---:|---:|
| GO | 1 | 1 | 0 | 0 |
| PIVOT | 0 | 2 | 0 | 0 |
| NO-GO | 0 | 1 | 0 | 0 |
| INSUFFICIENT_EVIDENCE | 1 | 0 | 0 | 0 |
