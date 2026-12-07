# Plan Calibration Report: P-1796638432-ANA-G4N

- **Plan Reference:** [`plans/I-1796638405-coh-experimental-package/P-1796638432-ANA-G4N.md`](P-1796638432-ANA-G4N.md)
- **Execution ID:** `E-1796638585-ANA-G4N`
- **Execution Branch:** `I-1796638405-coh-experimental-package/P-1796638432-ANA-G4N/E-1796638585-ANA-G4N/_`
- **Intent Branch:** `I-1796638405-coh-experimental-package/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-07T10:32:52.000Z`
- **Evaluated Commit SHA:** `33c528b5cdbc3e8167b56899f3647d6d771ce4a9`
- **Base SHA:** `31db70280f393fedc8f8bccde252fae083c1b148`
- **Merge-Base SHA:** `31db70280f393fedc8f8bccde252fae083c1b148`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Actual Tokens:** `66,009`
- **Execution Duration:** `232.7s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.90`             | `1.00`            | `0.10`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `3.30`             | `0.77`            | `2.53`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `9.00`             | `9.00`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `2.20`             | `1.87`            | `0.33`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `0.80`             | `0.80`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `5.74`             | `7.30`            | `1.56`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `5.74`             | `7.30`            | `1.56`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.90 - 1.00| = 0.10$
- **Entropy Error:** $|3.30 - 0.77| = 2.53$
- **Impact Error:** $|9.00 - 9.00| = 0.00$
- **Cost Error:** $|2.20 - 1.87| = 0.33$
- **Learning Value Error:** $|0.80 - 0.80| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.90 \times 9.0 + 0.5 \times 0.8 - 0.3 \times 3.30 - 2.20 + 0.43 = 5.74$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 9.0 + 0.5 \times 0.8 - 0.3 \times 0.77 - 1.87 = 7.30$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 9.0 + 0.5 \times 0.8 - 0.3 \times 0.77 - 1.87 = 7.30$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$ $$\Delta EV = +1.56$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `2.4` (11 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1796638432-ANA-G4N` executed with minimal error ($p\_success\_error = 0.10$, $cost\_error = 0.33$). The
calibration step successfully completed the execution lifecycle and delivered verified post-execution analysis.

---

## 5. Touch Set Accuracy

- **Precision (declared entries the diff touched):** `78.6%`
- **Recall (changed files the touch set covered):** `100.0%`

Changed files outside the touch set:

- none

Declared entries the diff did not touch:

- `src/holon_coherence/openbrain_memory.py`
- `src/holon_coherence/rag_indexer.py`
- `src/holon_coherence/ringer_orchestrator.py`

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
comment(s) across 13 changed file(s).

- Changed files checked: 13
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
