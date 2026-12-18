# Plan Calibration Report: P-1797597176-PIA-Q3AOM

- **Plan Reference:**
  [`plans/I-1797597149-coh-local-endpoint-tests/P-1797597176-PIA-Q3AOM.md`](P-1797597176-PIA-Q3AOM.md)
- **Execution ID:** `E-1797597346-PIA-Q3AOM`
- **Execution Branch:** `I-1797597149-coh-local-endpoint-tests/P-1797597176-PIA-Q3AOM/E-1797597346-PIA-Q3AOM/_`
- **Intent Branch:** `I-1797597149-coh-local-endpoint-tests/_`
- **Evaluating Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Plan Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Evaluation Timestamp:** `2026-12-18T13:05:07.000Z`
- **Evaluated Commit SHA:** `a7af2083bbeea865ac02885201e1d47da8ebb04b`
- **Base SHA:** `36d84d7a42930b275718aae5d7391d7f7f7ccb99`
- **Merge-Base SHA:** `36d84d7a42930b275718aae5d7391d7f7f7ccb99`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Execution Duration:** `640.0s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.85`             | `1.00`            | `0.15`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `11.00`            | `0.61`            | `10.39`                               | Moderate        | Overestimated Risk         |
| **Impact**                                         | `1.80`             | `1.80`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `0.20`             | `0.50`            | `0.30`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `0.80`             | `0.80`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `-0.39`            | `1.52`            | `1.91`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `-0.39`            | `1.52`            | `1.91`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.85 - 1.00| = 0.15$
- **Entropy Error:** $|11.00 - 0.61| = 10.39$
- **Impact Error:** $|1.80 - 1.80| = 0.00$
- **Cost Error:** $|0.20 - 0.50| = 0.30$
- **Learning Value Error:** $|0.80 - 0.80| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.85 \times 1.8 + 0.5 \times 0.8 - 0.3 \times 11.00 - 0.20 + 1.18 = -0.39$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 1.8 + 0.5 \times 0.8 - 0.3 \times 0.61 - 0.50 = 1.52$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 1.8 + 0.5 \times 0.8 - 0.3 \times 0.61 - 0.50 = 1.52$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +1.91$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `1.9` (3 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1797597176-PIA-Q3AOM` executed with minimal error ($p\_success\_error = 0.15$, $cost\_error = 0.30$). The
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
- **Scoped reviews:** `1`
- **Approval carry-overs:** `0`
- **Pipeline runs:** `2`
- **Pipeline reruns:** `0`
- **Non-defect churn (target merge):** `0`
- **Non-defect churn (bookkeeping):** `0`
- **Non-defect churn (CI noise):** `0`
- **Review iterations:** `2` of cap `25`; converged: `yes`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0
comment(s) across 8 changed file(s).

- Changed files checked: 8
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
