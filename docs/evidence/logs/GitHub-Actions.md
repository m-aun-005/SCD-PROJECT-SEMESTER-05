# GitHub Actions evidence

- GA01. All checks passed after the UI runtime was upgraded to the patched Alpine nginx package. [Successful run](https://github.com/m-aun-005/SCD-PROJECT-SEMESTER-05/actions/runs/47415366911)
- GA02. The initial run passed the backend tests, UI tests and Kubernetes manifest validation. The UI image scan reported critical vulnerabilities in the original runtime packages and stopped the matrix. [Failed run](https://github.com/m-aun-005/SCD-PROJECT-SEMESTER-05/actions/runs/47414514442)

The linked runs are the recorded results; the screenshots are GA01 and GA02 in `docs/evidence/screenshots/`.
