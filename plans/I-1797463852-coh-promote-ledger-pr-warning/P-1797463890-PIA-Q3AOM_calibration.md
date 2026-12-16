# Plan Calibration Report: P-1797463890-PIA-Q3AOM

- **Plan Reference:**
  [`plans/I-1797463852-coh-promote-ledger-pr-warning/P-1797463890-PIA-Q3AOM.md`](P-1797463890-PIA-Q3AOM.md)
- **Execution ID:** `E-1797464027-PIA-Q3AOM`
- **Execution Branch:** `I-1797463852-coh-promote-ledger-pr-warning/P-1797463890-PIA-Q3AOM/E-1797464027-PIA-Q3AOM/_`
- **Intent Branch:** `I-1797463852-coh-promote-ledger-pr-warning/_`
- **Evaluating Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Plan Agent:** `pi-agent/Qwen4-35B-A3B-oQ4e-mtp`
- **Evaluation Timestamp:** `2026-12-16T23:38:46.000Z`
- **Evaluated Commit SHA:** `05d5caf4965385cf901381cbd492445d2f029a83`
- **Base SHA:** `8aa3e88cf220cc36170b311d75475277b5a882da`
- **Merge-Base SHA:** `8aa3e88cf220cc36170b311d75475277b5a882da`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Execution Duration:** `89.1s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.93`             | `1.00`            | `0.07`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `6.40`             | `0.21`            | `6.19`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `0.60`             | `0.60`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `0.50`             | `0.50`            | `0.00`                                | Exact           | Highly Accurate            |
| **Learning Value**                                 | `0.30`             | `0.30`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `-0.85`            | `0.19`            | `1.04`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `-0.85`            | `0.19`            | `1.04`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.93 - 1.00| = 0.07$
- **Entropy Error:** $|6.40 - 0.21| = 6.19$
- **Impact Error:** $|0.60 - 0.60| = 0.00$
- **Cost Error:** $|0.50 - 0.50| = 0.00$
- **Learning Value Error:** $|0.30 - 0.30| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.93 \times 0.6 + 0.5 \times 0.3 - 0.3 \times 6.40 - 0.50 + 0.86 = -0.85$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 0.6 + 0.5 \times 0.3 - 0.3 \times 0.21 - 0.50 = 0.19$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 0.6 + 0.5 \times 0.3 - 0.3 \times 0.21 - 0.50 = 0.19$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +1.04$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `0.6` (2 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1797463890-PIA-Q3AOM` executed with minimal error ($p\_success\_error = 0.07$, $cost\_error = 0.00$). The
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
- **Review iterations:** `1` of cap `25`; converged: `yes`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0
comment(s) across 7 changed file(s).

- Changed files checked: 7
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
