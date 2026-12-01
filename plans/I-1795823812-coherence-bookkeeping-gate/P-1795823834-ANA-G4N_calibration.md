# Plan Calibration Report: P-1795823834-ANA-G4N

- **Plan Reference:** [`plans/I-1795823812-coherence-bookkeeping-gate/P-1795823834-ANA-G4N.md`](P-1795823834-ANA-G4N.md)
- **Execution ID:** `E-1795835098-ANA-CS5.5M`
- **Execution Branch:** `I-1795823812-coherence-bookkeeping-gate/P-1795823834-ANA-G4N/E-1795835098-ANA-CS5.5M/_`
- **Intent Branch:** `I-1795823812-coherence-bookkeeping-gate/_`
- **Evaluating Agent:** `antigravity-agent/claude-sonnet-5-5-medium`
- **Evaluation Timestamp:** `2026-12-01T04:06:44.000Z`
- **Evaluated Commit SHA:** `0a2c284a9af5a37b9a11b5e12b0e224428f0c530`
- **Base SHA:** `5e24c3bf5ba495812add991aa810651f1470e437`
- **Merge-Base SHA:** `5e24c3bf5ba495812add991aa810651f1470e437`
- **Merged Commits:** `1`
- **Patch Size Base:** `target_merge_base` (merge-base `5e24c3bf5ba495812add991aa810651f1470e437` with the target
  branch)

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.92`             | `1.00`            | `0.08`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `9.00`             | `1.98`            | `7.02`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `0.85`             | `0.85`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `0.26`             | `0.50`            | `0.24`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `0.35`             | `0.35`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `-2.00`            | `-0.07`           | `1.93`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `-2.00`            | `-0.07`           | `1.93`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.92 - 1.00| = 0.08$
- **Entropy Error:** $|9.00 - 1.98| = 7.02$
- **Impact Error:** $|0.85 - 0.85| = 0.00$
- **Cost Error:** $|0.26 - 0.50| = 0.24$
- **Learning Value Error:** $|0.35 - 0.35| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.92 \times 0.8 + 0.5 \times 0.3 - 0.3 \times 9.00 - 0.26 = -2.00$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 0.8 + 0.5 \times 0.3 - 0.3 \times 1.98 - 0.50 = -0.07$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 0.8 + 0.5 \times 0.3 - 0.3 \times 1.98 - 0.50 = -0.07$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +1.93$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `6.5` (9 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1795823834-ANA-G4N` executed with minimal error ($p\_success\_error = 0.08$, $cost\_error = 0.24$). The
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

- **Full reviews:** `9`
- **Scoped reviews:** `3`
- **Approval carry-overs:** `0`
- **Pipeline runs:** `11`
- **Pipeline reruns:** `0`
- **Non-defect churn (target merge):** `0`
- **Non-defect churn (bookkeeping):** `0`
- **Non-defect churn (CI noise):** `0`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0
comment(s) across 14 changed file(s).

- Changed files checked: 14
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
