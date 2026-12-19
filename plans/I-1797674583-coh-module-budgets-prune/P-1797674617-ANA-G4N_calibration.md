# Plan Calibration Report: P-1797674617-ANA-G4N

- **Plan Reference:** [`plans/I-1797674583-coh-module-budgets-prune/P-1797674617-ANA-G4N.md`](P-1797674617-ANA-G4N.md)
- **Execution ID:** `E-1797718305-ANA-G4N`
- **Execution Branch:** `I-1797674583-coh-module-budgets-prune/P-1797674617-ANA-G4N/E-1797718305-ANA-G4N/_`
- **Intent Branch:** `I-1797674583-coh-module-budgets-prune/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-19T22:28:04.000Z`
- **Evaluated Commit SHA:** `9ce9e22af10ad97eb6a31b039472f5ed7452229a`
- **Base SHA:** `df0832db65722f64d8430877d9443f3596c22b4c`
- **Merge-Base SHA:** `df0832db65722f64d8430877d9443f3596c22b4c`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Actual Tokens:** `58,066`
- **Execution Duration:** `124.8s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction          |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :---------------------- |
| **$P(\text{success})$**                            | `0.95`             | `1.00`            | `0.05`                                | High (≤ 0.05)   | Slight Underconfidence  |
| **Entropy ($\Delta S$)**                           | `4.00`             | `0.11`            | `3.89`                                | Moderate        | Overestimated Risk      |
| **Impact**                                         | `6.00`             | `6.00`            | `0.00`                                | Exact           | Perfectly Calibrated    |
| **Cost**                                           | `0.20`             | `0.50`            | `0.30`                                | High (≤ 1.0)    | Highly Accurate         |
| **Learning Value**                                 | `0.20`             | `0.20`            | `0.00`                                | Exact           | Perfectly Calibrated    |
| **Expected Value — Clean (without bugs)**          | `6.06`             | `5.57`            | `0.49`                                | High            | Optimistic Overestimate |
| **Expected Value — Observed (with bugs included)** | `6.06`             | `5.57`            | `0.49`                                | High            | Optimistic Overestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty            |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.95 - 1.00| = 0.05$
- **Entropy Error:** $|4.00 - 0.11| = 3.89$
- **Impact Error:** $|6.00 - 6.00| = 0.00$
- **Cost Error:** $|0.20 - 0.50| = 0.30$
- **Learning Value Error:** $|0.20 - 0.20| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.95 \times 6.0 + 0.5 \times 0.2 - 0.3 \times 4.00 - 0.20 + 1.66 = 6.06$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 6.0 + 0.5 \times 0.2 - 0.3 \times 0.11 - 0.50 = 5.57$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 6.0 + 0.5 \times 0.2 - 0.3 \times 0.11 - 0.50 = 5.57$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = -0.49$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `0.2` (1 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1797674617-ANA-G4N` executed with minimal error ($p\_success\_error = 0.05$, $cost\_error = 0.30$). The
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
- **Pipeline runs:** `1`
- **Pipeline reruns:** `0`
- **Non-defect churn (target merge):** `0`
- **Non-defect churn (bookkeeping):** `0`
- **Non-defect churn (CI noise):** `0`
- **Review iterations:** `1` of cap `25`; converged: `yes`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0
comment(s) across 6 changed file(s).

- Changed files checked: 6
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
