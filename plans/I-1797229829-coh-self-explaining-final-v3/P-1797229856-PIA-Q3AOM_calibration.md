# Plan Calibration Report: P-1797229856-PIA-Q3AOM

- **Plan Reference:**
  [`plans/I-1797229829-coh-self-explaining-final-v3/P-1797229856-PIA-Q3AOM.md`](P-1797229856-PIA-Q3AOM.md)
- **Execution ID:** `E-1797229914-PIA-Q3AOM`
- **Execution Branch:** `I-1797229829-coh-self-explaining-final-v3/P-1797229856-PIA-Q3AOM/E-1797229914-PIA-Q3AOM/_`
- **Intent Branch:** `I-1797229829-coh-self-explaining-final-v3/_`
- **Evaluating Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Plan Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Evaluation Timestamp:** `2026-12-14T06:55:20.000Z`
- **Evaluated Commit SHA:** `6a6526d810d73368a542c8a869edcea2989c532a`
- **Base SHA:** `1d41fe752862f98e5c061850c610bbca4eeb24c1`
- **Merge-Base SHA:** `1d41fe752862f98e5c061850c610bbca4eeb24c1`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Execution Duration:** `325.6s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.90`             | `1.00`            | `0.10`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `1.00`             | `1.46`            | `0.46`                                | High (≤ 1.0)    | Underestimated Risk        |
| **Impact**                                         | `40.00`            | `40.00`           | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `2.00`             | `1.70`            | `0.30`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `10.00`            | `10.00`           | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `38.70`            | `42.86`           | `4.16`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `38.70`            | `42.86`           | `4.16`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.90 - 1.00| = 0.10$
- **Entropy Error:** $|1.00 - 1.46| = 0.46$
- **Impact Error:** $|40.00 - 40.00| = 0.00$
- **Cost Error:** $|2.00 - 1.70| = 0.30$
- **Learning Value Error:** $|10.00 - 10.00| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.90 \times 40.0 + 0.5 \times 10.0 - 0.3 \times 1.00 - 2.00 = 38.70$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 40.0 + 0.5 \times 10.0 - 0.3 \times 1.46 - 1.70 = 42.86$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 40.0 + 0.5 \times 10.0 - 0.3 \times 1.46 - 1.70 = 42.86$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +4.16$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `4.7` (8 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1797229856-PIA-Q3AOM` executed with minimal error ($p\_success\_error = 0.10$, $cost\_error = 0.30$). The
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
- **Scoped reviews:** `2`
- **Approval carry-overs:** `0`
- **Pipeline runs:** `3`
- **Pipeline reruns:** `0`
- **Non-defect churn (target merge):** `0`
- **Non-defect churn (bookkeeping):** `0`
- **Non-defect churn (CI noise):** `0`
- **Review iterations:** `3` of cap `4`; converged: `yes`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 1
comment(s) across 13 changed file(s).

- Changed files checked: 13
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 1
