# Plan Calibration Report: P-1796725771-ANA-G4N

- **Plan Reference:**
  [`plans/I-1796725744-coh-heldout-new-open-defects/P-1796725771-ANA-G4N.md`](P-1796725771-ANA-G4N.md)
- **Execution ID:** `E-1796725911-ANA-G4N`
- **Execution Branch:** `I-1796725744-coh-heldout-new-open-defects/P-1796725771-ANA-G4N/E-1796725911-ANA-G4N/_`
- **Intent Branch:** `I-1796725744-coh-heldout-new-open-defects/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-08T10:45:33.000Z`
- **Evaluated Commit SHA:** `1e068ec208a43d9b0ce9963e4ce600b1789ca7a3`
- **Base SHA:** `279dc79f09a3d2f04444c5f6580b0e4deb829349`
- **Merge-Base SHA:** `279dc79f09a3d2f04444c5f6580b0e4deb829349`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Actual Tokens:** `53,776`
- **Execution Duration:** `478.9s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.90`             | `1.00`            | `0.10`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `2.30`             | `0.36`            | `1.94`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `12.00`            | `12.00`           | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `1.80`             | `1.53`            | `0.27`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `2.50`             | `2.50`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `10.04`            | `11.61`           | `1.57`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `10.04`            | `11.61`           | `1.57`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.90 - 1.00| = 0.10$
- **Entropy Error:** $|2.30 - 0.36| = 1.94$
- **Impact Error:** $|12.00 - 12.00| = 0.00$
- **Cost Error:** $|1.80 - 1.53| = 0.27$
- **Learning Value Error:** $|2.50 - 2.50| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.90 \times 12.0 + 0.5 \times 2.5 - 0.3 \times 2.30 - 1.80 + 0.48 = 10.04$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 12.0 + 0.5 \times 2.5 - 0.3 \times 0.36 - 1.53 = 11.61$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 12.0 + 0.5 \times 2.5 - 0.3 \times 0.36 - 1.53 = 11.61$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +1.57$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `1.1` (3 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1796725771-ANA-G4N` executed with minimal error ($p\_success\_error = 0.10$, $cost\_error = 0.27$). The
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
comment(s) across 8 changed file(s).

- Changed files checked: 8
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
