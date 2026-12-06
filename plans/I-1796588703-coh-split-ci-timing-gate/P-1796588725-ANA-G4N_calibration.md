# Plan Calibration Report: P-1796588725-ANA-G4N

- **Plan Reference:** [`plans/I-1796588703-coh-split-ci-timing-gate/P-1796588725-ANA-G4N.md`](P-1796588725-ANA-G4N.md)
- **Execution ID:** `E-1796588937-ANA-G4N`
- **Execution Branch:** `I-1796588703-coh-split-ci-timing-gate/P-1796588725-ANA-G4N/E-1796588937-ANA-G4N/_`
- **Intent Branch:** `I-1796588703-coh-split-ci-timing-gate/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-06T20:39:58.000Z`
- **Evaluated Commit SHA:** `6a96774e077b0c57c24883fabed3cb9d5f84e462`
- **Base SHA:** `becae99aab412ef679efa87c9884423c351410a5`
- **Merge-Base SHA:** `becae99aab412ef679efa87c9884423c351410a5`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.94`             | `1.00`            | `0.06`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `4.00`             | `1.15`            | `2.85`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `0.60`             | `0.60`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `0.15`             | `0.50`            | `0.35`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `0.20`             | `0.20`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `-0.69`            | `-0.14`           | `0.55`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `-0.69`            | `-0.14`           | `0.55`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.94 - 1.00| = 0.06$
- **Entropy Error:** $|4.00 - 1.15| = 2.85$
- **Impact Error:** $|0.60 - 0.60| = 0.00$
- **Cost Error:** $|0.15 - 0.50| = 0.35$
- **Learning Value Error:** $|0.20 - 0.20| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.94 \times 0.6 + 0.5 \times 0.2 - 0.3 \times 4.00 - 0.15 = -0.69$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 0.6 + 0.5 \times 0.2 - 0.3 \times 1.15 - 0.50 = -0.14$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 0.6 + 0.5 \times 0.2 - 0.3 \times 1.15 - 0.50 = -0.14$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +0.55$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `3.7` (4 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1796588725-ANA-G4N` executed with minimal error ($p\_success\_error = 0.06$, $cost\_error = 0.35$). The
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
