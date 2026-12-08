# Plan Calibration Report: P-1796727431-ANA-G4N

- **Plan Reference:**
  [`plans/I-1796727403-coh-scrub-four-secret-shapes/P-1796727431-ANA-G4N.md`](P-1796727431-ANA-G4N.md)
- **Execution ID:** `E-1796727578-ANA-G4N`
- **Execution Branch:** `I-1796727403-coh-scrub-four-secret-shapes/P-1796727431-ANA-G4N/E-1796727578-ANA-G4N/_`
- **Intent Branch:** `I-1796727403-coh-scrub-four-secret-shapes/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-08T11:09:31.000Z`
- **Evaluated Commit SHA:** `25383f16d1c67426d3f16314037dff0737e27901`
- **Base SHA:** `7a160bdbd0935e5516de72f14a3e16034bb7eaac`
- **Merge-Base SHA:** `7a160bdbd0935e5516de72f14a3e16034bb7eaac`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Actual Tokens:** `56,171`
- **Execution Duration:** `236.5s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.93`             | `1.00`            | `0.07`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `2.10`             | `0.30`            | `1.80`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `13.00`            | `13.00`           | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `1.40`             | `1.19`            | `0.21`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `1.80`             | `1.80`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `11.44`            | `12.62`           | `1.18`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `11.44`            | `12.62`           | `1.18`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.93 - 1.00| = 0.07$
- **Entropy Error:** $|2.10 - 0.30| = 1.80$
- **Impact Error:** $|13.00 - 13.00| = 0.00$
- **Cost Error:** $|1.40 - 1.19| = 0.21$
- **Learning Value Error:** $|1.80 - 1.80| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.93 \times 13.0 + 0.5 \times 1.8 - 0.3 \times 2.10 - 1.40 + 0.48 = 11.44$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 13.0 + 0.5 \times 1.8 - 0.3 \times 0.30 - 1.19 = 12.62$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 13.0 + 0.5 \times 1.8 - 0.3 \times 0.30 - 1.19 = 12.62$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +1.18$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `0.9` (2 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1796727431-ANA-G4N` executed with minimal error ($p\_success\_error = 0.07$, $cost\_error = 0.21$). The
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
