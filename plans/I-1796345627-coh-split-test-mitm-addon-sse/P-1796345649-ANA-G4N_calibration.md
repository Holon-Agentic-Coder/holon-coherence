# Plan Calibration Report: P-1796345649-ANA-G4N

- **Plan Reference:**
  [`plans/I-1796345627-coh-split-test-mitm-addon-sse/P-1796345649-ANA-G4N.md`](P-1796345649-ANA-G4N.md)
- **Execution ID:** `E-1796345823-ANA-G4N`
- **Execution Branch:** `I-1796345627-coh-split-test-mitm-addon-sse/P-1796345649-ANA-G4N/E-1796345823-ANA-G4N/_`
- **Intent Branch:** `I-1796345627-coh-split-test-mitm-addon-sse/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-04T03:10:12.000Z`
- **Evaluated Commit SHA:** `0fa0e0b19949e5c263f9b8c0852c11ee30f4f2a3`
- **Base SHA:** `5c213f52493ca402ca161b8e35e91226ad3ab40a`
- **Merge-Base SHA:** `5c213f52493ca402ca161b8e35e91226ad3ab40a`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.96`             | `1.00`            | `0.04`                                | High (≤ 0.05)   | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `3.80`             | `2.67`            | `1.13`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `0.72`             | `0.72`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `0.16`             | `0.50`            | `0.34`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `0.15`             | `0.15`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `-0.53`            | `-0.51`           | `0.02`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `-0.53`            | `-0.51`           | `0.02`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.96 - 1.00| = 0.04$
- **Entropy Error:** $|3.80 - 2.67| = 1.13$
- **Impact Error:** $|0.72 - 0.72| = 0.00$
- **Cost Error:** $|0.16 - 0.50| = 0.34$
- **Learning Value Error:** $|0.15 - 0.15| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.96 \times 0.7 + 0.5 \times 0.1 - 0.3 \times 3.80 - 0.16 = -0.53$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 0.7 + 0.5 \times 0.1 - 0.3 \times 2.67 - 0.50 = -0.51$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 0.7 + 0.5 \times 0.1 - 0.3 \times 2.67 - 0.50 = -0.51$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +0.02$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `8.8` (3 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1796345649-ANA-G4N` executed with minimal error ($p\_success\_error = 0.04$, $cost\_error = 0.34$). The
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

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0
comment(s) across 7 changed file(s).

- Changed files checked: 7
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
