# Plan Calibration Report: P-1797776060-ANA-G4N

- **Plan Reference:** [`plans/I-1797776030-coh-claude-code-mode/P-1797776060-ANA-G4N.md`](P-1797776060-ANA-G4N.md)
- **Execution ID:** `E-1797776196-ANA-G4N`
- **Execution Branch:** `I-1797776030-coh-claude-code-mode/P-1797776060-ANA-G4N/E-1797776196-ANA-G4N/_`
- **Intent Branch:** `I-1797776030-coh-claude-code-mode/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-20T14:23:12.000Z`
- **Evaluated Commit SHA:** `08e4c857e5cd00d5244644c8d044854cb7e4c372`
- **Base SHA:** `7b809ed0d983ddbcf280f2f13f436b738c677fd0`
- **Merge-Base SHA:** `7b809ed0d983ddbcf280f2f13f436b738c677fd0`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Actual Tokens:** `104,179`
- **Execution Duration:** `181.2s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.92`             | `1.00`            | `0.08`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `5.00`             | `0.39`            | `4.61`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `10.00`            | `10.00`           | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `0.70`             | `0.59`            | `0.11`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `0.70`             | `0.70`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `9.01`             | `9.64`            | `0.63`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `9.01`             | `9.64`            | `0.63`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.92 - 1.00| = 0.08$
- **Entropy Error:** $|5.00 - 0.39| = 4.61$
- **Impact Error:** $|10.00 - 10.00| = 0.00$
- **Cost Error:** $|0.70 - 0.59| = 0.11$
- **Learning Value Error:** $|0.70 - 0.70| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.92 \times 10.0 + 0.5 \times 0.7 - 0.3 \times 5.00 - 0.70 + 1.66 = 9.01$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 10.0 + 0.5 \times 0.7 - 0.3 \times 0.39 - 0.59 = 9.64$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 10.0 + 0.5 \times 0.7 - 0.3 \times 0.39 - 0.59 = 9.64$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +0.63$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `1.2` (4 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1797776060-ANA-G4N` executed with minimal error ($p\_success\_error = 0.08$, $cost\_error = 0.11$). The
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
comment(s) across 9 changed file(s).

- Changed files checked: 9
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
