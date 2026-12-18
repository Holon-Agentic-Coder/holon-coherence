# Plan Calibration Report: P-1797562965-PIA-Q3AOM

- **Plan Reference:**
  [`plans/I-1797562935-coh-required-check-names/P-1797562965-PIA-Q3AOM.md`](P-1797562965-PIA-Q3AOM.md)
- **Execution ID:** `E-1797563303-PIA-Q3AOM`
- **Execution Branch:** `I-1797562935-coh-required-check-names/P-1797562965-PIA-Q3AOM/E-1797563303-PIA-Q3AOM/_`
- **Intent Branch:** `I-1797562935-coh-required-check-names/_`
- **Evaluating Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Plan Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Evaluation Timestamp:** `2026-12-18T03:44:20.000Z`
- **Evaluated Commit SHA:** `6fdda72eb041e927297335f382e0e25713509cab`
- **Base SHA:** `f070b50acaa31fc1e7ebf2a3fbfdc701e3058da8`
- **Merge-Base SHA:** `f070b50acaa31fc1e7ebf2a3fbfdc701e3058da8`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Execution Duration:** `685.5s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.92`             | `1.00`            | `0.08`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `14.50`            | `0.42`            | `14.08`                               | Moderate        | Overestimated Risk         |
| **Impact**                                         | `3.50`             | `3.50`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `1.20`             | `1.02`            | `0.18`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `2.00`             | `2.00`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `-0.42`            | `3.35`            | `3.77`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `-0.42`            | `3.35`            | `3.77`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.92 - 1.00| = 0.08$
- **Entropy Error:** $|14.50 - 0.42| = 14.08$
- **Impact Error:** $|3.50 - 3.50| = 0.00$
- **Cost Error:** $|1.20 - 1.02| = 0.18$
- **Learning Value Error:** $|2.00 - 2.00| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.92 \times 3.5 + 0.5 \times 2.0 - 0.3 \times 14.50 - 1.20 + 0.91 = -0.42$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 3.5 + 0.5 \times 2.0 - 0.3 \times 0.42 - 1.02 = 3.35$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 3.5 + 0.5 \times 2.0 - 0.3 \times 0.42 - 1.02 = 3.35$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +3.77$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `1.3` (1 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1797562965-PIA-Q3AOM` executed with minimal error ($p\_success\_error = 0.08$, $cost\_error = 0.18$). The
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
- **Review iterations:** `3` of cap `25`; converged: `yes`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0
comment(s) across 6 changed file(s).

- Changed files checked: 6
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
