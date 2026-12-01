# Plan Calibration Report: P-1795823850-ANA-G4N

- **Plan Reference:**
  [`plans/I-1795823828-coherence-root-import-cycle/P-1795823850-ANA-G4N.md`](P-1795823850-ANA-G4N.md)
- **Execution ID:** `E-1795823990-ANA-G4N`
- **Execution Branch:** `I-1795823828-coherence-root-import-cycle/P-1795823850-ANA-G4N/E-1795823990-ANA-G4N/_`
- **Intent Branch:** `I-1795823828-coherence-root-import-cycle/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-11-30T23:27:37.000Z`
- **Evaluated Commit SHA:** `171494535ecb8299f32e7b46e8d5f57b79ab2a2a`
- **Base SHA:** `c2b0445387e6ebd0e9a70a6d90774d313019ab8a`
- **Merge-Base SHA:** `c2b0445387e6ebd0e9a70a6d90774d313019ab8a`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.95`             | `1.00`            | `0.05`                                | High (≤ 0.05)   | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `2.00`             | `0.34`            | `1.66`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `0.80`             | `0.80`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `0.08`             | `0.50`            | `0.42`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `0.35`             | `0.35`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `0.26`             | `0.37`            | `0.11`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `0.26`             | `0.37`            | `0.11`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.95 - 1.00| = 0.05$
- **Entropy Error:** $|2.00 - 0.34| = 1.66$
- **Impact Error:** $|0.80 - 0.80| = 0.00$
- **Cost Error:** $|0.08 - 0.50| = 0.42$
- **Learning Value Error:** $|0.35 - 0.35| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.95 \times 0.8 + 0.5 \times 0.3 - 0.3 \times 2.00 - 0.08 = 0.26$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 0.8 + 0.5 \times 0.3 - 0.3 \times 0.34 - 0.50 = 0.37$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 0.8 + 0.5 \times 0.3 - 0.3 \times 0.34 - 0.50 = 0.37$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +0.11$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `1.0` (1 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1795823850-ANA-G4N` executed with minimal error ($p\_success\_error = 0.05$, $cost\_error = 0.42$). The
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

- **Full reviews:** `5`
- **Scoped reviews:** `1`
- **Approval carry-overs:** `0`
- **Pipeline runs:** `5`
- **Pipeline reruns:** `0`
- **Non-defect churn (target merge):** `0`
- **Non-defect churn (bookkeeping):** `0`
- **Non-defect churn (CI noise):** `0`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0
comment(s) across 6 changed file(s).

- Changed files checked: 6
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
