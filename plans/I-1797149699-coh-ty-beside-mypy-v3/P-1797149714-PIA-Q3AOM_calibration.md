# Plan Calibration Report: P-1797149714-PIA-Q3AOM

- **Plan Reference:** [`plans/I-1797149699-coh-ty-beside-mypy-v3/P-1797149714-PIA-Q3AOM.md`](P-1797149714-PIA-Q3AOM.md)
- **Execution ID:** `E-1797149851-PIA-Q3AOM`
- **Execution Branch:** `I-1797149699-coh-ty-beside-mypy-v3/P-1797149714-PIA-Q3AOM/E-1797149851-PIA-Q3AOM/_`
- **Intent Branch:** `I-1797149699-coh-ty-beside-mypy-v3/_`
- **Evaluating Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Plan Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Evaluation Timestamp:** `2026-12-13T08:39:18.000Z`
- **Evaluated Commit SHA:** `d1f6513869b754ab6d963fb31f2f5d72930b913b`
- **Base SHA:** `414a9a95b0996db54cdc5bf5a623bdfa9d259287`
- **Merge-Base SHA:** `414a9a95b0996db54cdc5bf5a623bdfa9d259287`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Execution Duration:** `422.8s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.85`             | `1.00`            | `0.15`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `14.00`            | `1.96`            | `12.04`                               | Moderate        | Overestimated Risk         |
| **Impact**                                         | `0.70`             | `0.70`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `0.35`             | `0.50`            | `0.15`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `0.60`             | `0.60`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `-2.82`            | `-0.09`           | `2.73`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `-2.82`            | `-0.09`           | `2.73`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.85 - 1.00| = 0.15$
- **Entropy Error:** $|14.00 - 1.96| = 12.04$
- **Impact Error:** $|0.70 - 0.70| = 0.00$
- **Cost Error:** $|0.35 - 0.50| = 0.15$
- **Learning Value Error:** $|0.60 - 0.60| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.85 \times 0.7 + 0.5 \times 0.6 - 0.3 \times 14.00 - 0.35 + 0.83 = -2.82$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 0.7 + 0.5 \times 0.6 - 0.3 \times 1.96 - 0.50 = -0.09$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 0.7 + 0.5 \times 0.6 - 0.3 \times 1.96 - 0.50 = -0.09$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +2.73$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `6.4` (24 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1797149714-PIA-Q3AOM` executed with minimal error ($p\_success\_error = 0.15$, $cost\_error = 0.15$). The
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
- **Review iterations:** `3` of cap `4`; converged: `yes`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 1 comment(s), removed 0 docstring(s) and removed 0
comment(s) across 29 changed file(s).

- Changed files checked: 29
- Added docstrings: 0
- Added comments (not '# why:'): 1
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
