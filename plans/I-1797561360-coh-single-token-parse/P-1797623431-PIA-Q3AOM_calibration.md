# Plan Calibration Report: P-1797623431-PIA-Q3AOM

- **Plan Reference:** [`plans/I-1797561360-coh-single-token-parse/P-1797623431-PIA-Q3AOM.md`](P-1797623431-PIA-Q3AOM.md)
- **Execution ID:** `E-1797624305-PIA-Q3AOM`
- **Execution Branch:** `I-1797561360-coh-single-token-parse/P-1797623431-PIA-Q3AOM/E-1797624305-PIA-Q3AOM/_`
- **Intent Branch:** `I-1797561360-coh-single-token-parse/_`
- **Evaluating Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Plan Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Evaluation Timestamp:** `2026-12-18T21:18:26.000Z`
- **Evaluated Commit SHA:** `e54c86ac9f37af74bbb87d817273b5e2adb58c31`
- **Base SHA:** `1c414d9650508ddef2a8f882a50d907664167f80`
- **Merge-Base SHA:** `1c414d9650508ddef2a8f882a50d907664167f80`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Execution Duration:** `915.9s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.90`             | `1.00`            | `0.10`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `14.50`            | `0.91`            | `13.59`                               | Moderate        | Overestimated Risk         |
| **Impact**                                         | `0.70`             | `0.70`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `0.40`             | `0.50`            | `0.10`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `0.40`             | `0.40`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `-2.52`            | `0.13`            | `2.65`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `-2.52`            | `0.13`            | `2.65`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.90 - 1.00| = 0.10$
- **Entropy Error:** $|14.50 - 0.91| = 13.59$
- **Impact Error:** $|0.70 - 0.70| = 0.00$
- **Cost Error:** $|0.40 - 0.50| = 0.10$
- **Learning Value Error:** $|0.40 - 0.40| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.90 \times 0.7 + 0.5 \times 0.4 - 0.3 \times 14.50 - 0.40 + 1.40 = -2.52$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 0.7 + 0.5 \times 0.4 - 0.3 \times 0.91 - 0.50 = 0.13$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 0.7 + 0.5 \times 0.4 - 0.3 \times 0.91 - 0.50 = 0.13$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +2.65$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `2.9` (7 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1797623431-PIA-Q3AOM` executed with minimal error ($p\_success\_error = 0.10$, $cost\_error = 0.10$). The
calibration step successfully completed the execution lifecycle and delivered verified post-execution analysis.

---

## 5. Touch Set Accuracy

- **Precision (declared entries the diff touched):** `100.0%`
- **Recall (changed files the touch set covered):** `100.0%`

Changed files outside the touch set:

- none

Declared entries the diff did not touch:

- none

---

## 6. Review Churn

- **Review churn:** partial: counting began after a resume
- **Full reviews:** `1`
- **Scoped reviews:** `1`
- **Approval carry-overs:** `0`
- **Pipeline runs:** `3`
- **Pipeline reruns:** `0`
- **Non-defect churn (target merge):** `0`
- **Non-defect churn (bookkeeping):** `0`
- **Non-defect churn (CI noise):** `0`
- **Review iterations:** `5` of cap `25`; converged: `yes`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0
comment(s) across 12 changed file(s).

- Changed files checked: 12
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
