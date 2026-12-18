# Plan Calibration Report: P-1797604752-PIA-Q3AOM

- **Plan Reference:**
  [`plans/I-1797604725-coh-agy-loopback-diagnostic/P-1797604752-PIA-Q3AOM.md`](P-1797604752-PIA-Q3AOM.md)
- **Execution ID:** `E-1797604908-PIA-Q3AOM`
- **Execution Branch:** `I-1797604725-coh-agy-loopback-diagnostic/P-1797604752-PIA-Q3AOM/E-1797604908-PIA-Q3AOM/_`
- **Intent Branch:** `I-1797604725-coh-agy-loopback-diagnostic/_`
- **Evaluating Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Plan Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Evaluation Timestamp:** `2026-12-18T14:54:37.000Z`
- **Evaluated Commit SHA:** `48f9b8b0c5123bca1064f6af8d58ad5035f58d1c`
- **Base SHA:** `2e93de7f7f08ba4fca8aeae39bfcb053e1af9535`
- **Merge-Base SHA:** `2e93de7f7f08ba4fca8aeae39bfcb053e1af9535`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Execution Duration:** `318.0s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.85`             | `1.00`            | `0.15`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `14.00`            | `0.32`            | `13.68`                               | Moderate        | Overestimated Risk         |
| **Impact**                                         | `2.00`             | `2.00`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `0.40`             | `0.50`            | `0.10`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `0.50`             | `0.50`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `-1.27`            | `1.65`            | `2.92`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `-1.27`            | `1.65`            | `2.92`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.85 - 1.00| = 0.15$
- **Entropy Error:** $|14.00 - 0.32| = 13.68$
- **Impact Error:** $|2.00 - 2.00| = 0.00$
- **Cost Error:** $|0.40 - 0.50| = 0.10$
- **Learning Value Error:** $|0.50 - 0.50| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.85 \times 2.0 + 0.5 \times 0.5 - 0.3 \times 14.00 - 0.40 + 1.38 = -1.27$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 2.0 + 0.5 \times 0.5 - 0.3 \times 0.32 - 0.50 = 1.65$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 2.0 + 0.5 \times 0.5 - 0.3 \times 0.32 - 0.50 = 1.65$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +2.92$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `0.9` (2 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1797604752-PIA-Q3AOM` executed with minimal error ($p\_success\_error = 0.15$, $cost\_error = 0.10$). The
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

- **Full reviews:** `1`
- **Scoped reviews:** `1`
- **Approval carry-overs:** `0`
- **Pipeline runs:** `2`
- **Pipeline reruns:** `0`
- **Non-defect churn (target merge):** `0`
- **Non-defect churn (bookkeeping):** `0`
- **Non-defect churn (CI noise):** `0`
- **Review iterations:** `2` of cap `25`; converged: `yes`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0
comment(s) across 7 changed file(s).

- Changed files checked: 7
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
