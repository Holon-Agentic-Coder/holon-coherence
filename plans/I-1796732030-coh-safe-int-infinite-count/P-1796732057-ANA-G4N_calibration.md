# Plan Calibration Report: P-1796732057-ANA-G4N

- **Plan Reference:**
  [`plans/I-1796732030-coh-safe-int-infinite-count/P-1796732057-ANA-G4N.md`](P-1796732057-ANA-G4N.md)
- **Execution ID:** `E-1796732183-ANA-G4N`
- **Execution Branch:** `I-1796732030-coh-safe-int-infinite-count/P-1796732057-ANA-G4N/E-1796732183-ANA-G4N/_`
- **Intent Branch:** `I-1796732030-coh-safe-int-infinite-count/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-08T12:24:08.000Z`
- **Evaluated Commit SHA:** `2a51966175b81ee516a7e3e7c2b7bfab52163a18`
- **Base SHA:** `d48462df8054acf456c3d839ea94452b9d4be5c4`
- **Merge-Base SHA:** `d48462df8054acf456c3d839ea94452b9d4be5c4`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Actual Tokens:** `59,111`
- **Execution Duration:** `199.0s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.95`             | `1.00`            | `0.05`                                | High (≤ 0.05)   | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `1.10`             | `0.34`            | `0.76`                                | High (≤ 1.0)    | Overestimated Risk         |
| **Impact**                                         | `11.00`            | `11.00`           | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `1.00`             | `0.85`            | `0.15`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `1.50`             | `1.50`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `10.20`            | `10.80`           | `0.60`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `10.20`            | `10.80`           | `0.60`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.95 - 1.00| = 0.05$
- **Entropy Error:** $|1.10 - 0.34| = 0.76$
- **Impact Error:** $|11.00 - 11.00| = 0.00$
- **Cost Error:** $|1.00 - 0.85| = 0.15$
- **Learning Value Error:** $|1.50 - 1.50| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.95 \times 11.0 + 0.5 \times 1.5 - 0.3 \times 1.10 - 1.00 + 0.33 = 10.20$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 11.0 + 0.5 \times 1.5 - 0.3 \times 0.34 - 0.85 = 10.80$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 11.0 + 0.5 \times 1.5 - 0.3 \times 0.34 - 0.85 = 10.80$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +0.60$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `1.0` (4 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1796732057-ANA-G4N` executed with minimal error ($p\_success\_error = 0.05$, $cost\_error = 0.15$). The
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
comment(s) across 9 changed file(s).

- Changed files checked: 9
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
