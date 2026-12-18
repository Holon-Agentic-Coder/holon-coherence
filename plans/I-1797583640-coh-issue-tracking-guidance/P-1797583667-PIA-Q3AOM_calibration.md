# Plan Calibration Report: P-1797583667-PIA-Q3AOM

- **Plan Reference:**
  [`plans/I-1797583640-coh-issue-tracking-guidance/P-1797583667-PIA-Q3AOM.md`](P-1797583667-PIA-Q3AOM.md)
- **Execution ID:** `E-1797583846-PIA-Q3AOM`
- **Execution Branch:** `I-1797583640-coh-issue-tracking-guidance/P-1797583667-PIA-Q3AOM/E-1797583846-PIA-Q3AOM/_`
- **Intent Branch:** `I-1797583640-coh-issue-tracking-guidance/_`
- **Evaluating Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Plan Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Evaluation Timestamp:** `2026-12-18T09:00:27.000Z`
- **Evaluated Commit SHA:** `cb07a0ecf267d59c95b2bb382a4dcb5e87bf9ace`
- **Base SHA:** `d713eb7f3d22db517c73887098171895cbc50948`
- **Merge-Base SHA:** `d713eb7f3d22db517c73887098171895cbc50948`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Execution Duration:** `161.4s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.93`             | `1.00`            | `0.07`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `13.00`            | `0.45`            | `12.55`                               | Moderate        | Overestimated Risk         |
| **Impact**                                         | `3.00`             | `3.00`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `1.00`             | `0.85`            | `0.15`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `1.50`             | `1.50`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `-0.40`            | `2.77`            | `3.17`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `-0.40`            | `2.77`            | `3.17`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.93 - 1.00| = 0.07$
- **Entropy Error:** $|13.00 - 0.45| = 12.55$
- **Impact Error:** $|3.00 - 3.00| = 0.00$
- **Cost Error:** $|1.00 - 0.85| = 0.15$
- **Learning Value Error:** $|1.50 - 1.50| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.93 \times 3.0 + 0.5 \times 1.5 - 0.3 \times 13.00 - 1.00 + 0.96 = -0.40$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 3.0 + 0.5 \times 1.5 - 0.3 \times 0.45 - 0.85 = 2.77$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 3.0 + 0.5 \times 1.5 - 0.3 \times 0.45 - 0.85 = 2.77$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +3.17$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `1.4` (3 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1797583667-PIA-Q3AOM` executed with minimal error ($p\_success\_error = 0.07$, $cost\_error = 0.15$). The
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
- **Scoped reviews:** `0`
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
comment(s) across 8 changed file(s).

- Changed files checked: 8
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
