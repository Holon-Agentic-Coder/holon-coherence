# Plan Calibration Report: P-1798259594-ANA-G4N

- **Plan Reference:** [`plans/I-1798258433-coh-local-proxy-forwarding/P-1798259594-ANA-G4N.md`](P-1798259594-ANA-G4N.md)
- **Execution ID:** `E-1798259837-ANA-G4N`
- **Execution Branch:** `I-1798258433-coh-local-proxy-forwarding/P-1798259594-ANA-G4N/E-1798259837-ANA-G4N/_`
- **Intent Branch:** `I-1798258433-coh-local-proxy-forwarding/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `claude-agent/claude-fable-5-2`
- **Evaluation Timestamp:** `2026-12-26T13:12:54.000Z`
- **Evaluated Commit SHA:** `9cdea46447b081ef257775aeb63d935bb5c1cb3c`
- **Base SHA:** `cd38f9b5d582a2b275ac917a211dc86105e0d8f5`
- **Merge-Base SHA:** `cd38f9b5d582a2b275ac917a211dc86105e0d8f5`
- **Merged Commits:** `3`
- **Patch Size Base:** `plan`
- **Actual Tokens:** `1,302,726`
- **Execution Duration:** `230.3s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction          |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :---------------------- |
| **$P(\text{success})$**                            | `0.85`             | `1.00`            | `0.15`                                | Moderate        | Slight Underconfidence  |
| **Entropy ($\Delta S$)**                           | `4.00`             | `3.04`            | `0.96`                                | High (≤ 1.0)    | Overestimated Risk      |
| **Impact**                                         | `8.00`             | `8.00`            | `0.00`                                | Exact           | Perfectly Calibrated    |
| **Cost**                                           | `0.80`             | `0.68`            | `0.12`                                | High (≤ 1.0)    | Highly Accurate         |
| **Learning Value**                                 | `1.50`             | `1.50`            | `0.00`                                | Exact           | Perfectly Calibrated    |
| **Expected Value — Clean (without bugs)**          | `9.21`             | `7.16`            | `2.05`                                | High            | Optimistic Overestimate |
| **Expected Value — Observed (with bugs included)** | `9.21`             | `7.16`            | `2.05`                                | High            | Optimistic Overestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty            |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.85 - 1.00| = 0.15$
- **Entropy Error:** $|4.00 - 3.04| = 0.96$
- **Impact Error:** $|8.00 - 8.00| = 0.00$
- **Cost Error:** $|0.80 - 0.68| = 0.12$
- **Learning Value Error:** $|1.50 - 1.50| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.85 \times 8.0 + 0.5 \times 1.5 - 0.3 \times 4.00 - 0.80 + 3.67 = 9.21$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 8.0 + 0.5 \times 1.5 - 0.3 \times 3.04 - 0.68 = 7.16$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 8.0 + 0.5 \times 1.5 - 0.3 \times 3.04 - 0.68 = 7.16$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$
  $$\Delta EV = -2.05$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `10.0` (26 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1798259594-ANA-G4N` executed with minimal error ($p\_success\_error = 0.15$, $cost\_error = 0.12$). The calibration step successfully completed the execution lifecycle and delivered verified post-execution analysis.

---

## 5. Touch Set Accuracy

- **Precision (declared entries the diff touched):** `92.9%`
- **Recall (changed files the touch set covered):** `100.0%`

Changed files outside the touch set:

- none

Declared entries the diff did not touch:

- `src/holon_coherence/commands/agy_version_probe.py`
- `src/holon_coherence/proxy/steps/identify_provider.py`

---

## 6. Review Churn

- **Full reviews:** `7`
- **Scoped reviews:** `6`
- **Approval carry-overs:** `0`
- **Pipeline runs:** `11`
- **Pipeline reruns:** `1`
- **Non-defect churn (target merge):** `0`
- **Non-defect churn (bookkeeping):** `0`
- **Non-defect churn (CI noise):** `1`
- **Review iterations:** `5` of cap `25`; converged: `yes`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0 comment(s) across 32 changed file(s).

- Changed files checked: 32
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
