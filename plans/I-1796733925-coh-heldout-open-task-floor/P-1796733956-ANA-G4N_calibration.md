# Plan Calibration Report: P-1796733956-ANA-G4N

- **Plan Reference:**
  [`plans/I-1796733925-coh-heldout-open-task-floor/P-1796733956-ANA-G4N.md`](P-1796733956-ANA-G4N.md)
- **Execution ID:** `E-1796734121-ANA-G4N`
- **Execution Branch:** `I-1796733925-coh-heldout-open-task-floor/P-1796733956-ANA-G4N/E-1796734121-ANA-G4N/_`
- **Intent Branch:** `I-1796733925-coh-heldout-open-task-floor/_`
- **Evaluating Agent:** `claude-agent/claude-fable-5-2`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-08T13:05:38.000Z`
- **Evaluated Commit SHA:** `18dd84c43ddd730bfb112c70c51f180e73d8755f`
- **Base SHA:** `5600a077afe6598c098b3d8ba2edcbcdfe3169ca`
- **Merge-Base SHA:** `5600a077afe6598c098b3d8ba2edcbcdfe3169ca`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Actual Tokens:** `78,887`
- **Execution Duration:** `315.6s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.89`             | `1.00`            | `0.11`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `3.00`             | `0.53`            | `2.47`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `15.00`            | `15.00`           | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `2.20`             | `1.87`            | `0.33`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `3.00`             | `3.00`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `12.17`            | `14.47`           | `2.30`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `12.17`            | `14.47`           | `2.30`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.89 - 1.00| = 0.11$
- **Entropy Error:** $|3.00 - 0.53| = 2.47$
- **Impact Error:** $|15.00 - 15.00| = 0.00$
- **Cost Error:** $|2.20 - 1.87| = 0.33$
- **Learning Value Error:** $|3.00 - 3.00| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.89 \times 15.0 + 0.5 \times 3.0 - 0.3 \times 3.00 - 2.20 + 0.42 = 12.17$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 15.0 + 0.5 \times 3.0 - 0.3 \times 0.53 - 1.87 = 14.47$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 15.0 + 0.5 \times 3.0 - 0.3 \times 0.53 - 1.87 = 14.47$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +2.30$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `1.6` (5 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1796733956-ANA-G4N` executed with minimal error ($p\_success\_error = 0.11$, $cost\_error = 0.33$). The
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
comment(s) across 10 changed file(s).

- Changed files checked: 10
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
