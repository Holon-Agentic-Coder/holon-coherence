# Plan Calibration Report: P-1796604168-ANA-G4N

- **Plan Reference:** [`plans/I-1796604139-coh-retire-steps-compat-v2/P-1796604168-ANA-G4N.md`](P-1796604168-ANA-G4N.md)
- **Execution ID:** `E-1796604440-ANA-G4N`
- **Execution Branch:** `I-1796604139-coh-retire-steps-compat-v2/P-1796604168-ANA-G4N/E-1796604440-ANA-G4N/_`
- **Intent Branch:** `I-1796604139-coh-retire-steps-compat-v2/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-07T01:26:13.000Z`
- **Evaluated Commit SHA:** `1d703bdc2ec3ed7b52d5f3703b5206869de836e0`
- **Base SHA:** `32b66e4f4d0e9753960fc5a629f8415ebae19721`
- **Merge-Base SHA:** `32b66e4f4d0e9753960fc5a629f8415ebae19721`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.94`             | `1.00`            | `0.06`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `2.80`             | `1.38`            | `1.42`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `7.50`             | `7.50`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `2.40`             | `2.04`            | `0.36`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `1.80`             | `1.80`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `5.21`             | `5.95`            | `0.74`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `5.21`             | `5.95`            | `0.74`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.94 - 1.00| = 0.06$
- **Entropy Error:** $|2.80 - 1.38| = 1.42$
- **Impact Error:** $|7.50 - 7.50| = 0.00$
- **Cost Error:** $|2.40 - 2.04| = 0.36$
- **Learning Value Error:** $|1.80 - 1.80| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.94 \times 7.5 + 0.5 \times 1.8 - 0.3 \times 2.80 - 2.40 + 0.50 = 5.21$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 7.5 + 0.5 \times 1.8 - 0.3 \times 1.38 - 2.04 = 5.95$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 7.5 + 0.5 \times 1.8 - 0.3 \times 1.38 - 2.04 = 5.95$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +0.74$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `4.5` (16 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1796604168-ANA-G4N` executed with minimal error ($p\_success\_error = 0.06$, $cost\_error = 0.36$). The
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

- **Full reviews:** `2`
- **Scoped reviews:** `0`
- **Approval carry-overs:** `0`
- **Pipeline runs:** `1`
- **Pipeline reruns:** `0`
- **Non-defect churn (target merge):** `0`
- **Non-defect churn (bookkeeping):** `0`
- **Non-defect churn (CI noise):** `0`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0
comment(s) across 19 changed file(s).

- Changed files checked: 19
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
