# Plan Calibration Report: P-1798259594-ANA-G4N

- **Plan Reference:** [`plans/I-1798258433-coh-local-proxy-forwarding/P-1798259594-ANA-G4N.md`](P-1798259594-ANA-G4N.md)
- **Execution ID:** `E-1798259837-ANA-G4N`
- **Execution Branch:** `I-1798258433-coh-local-proxy-forwarding/P-1798259594-ANA-G4N/E-1798259837-ANA-G4N/_`
- **Intent Branch:** `I-1798258433-coh-local-proxy-forwarding/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-26T06:05:43.000Z`
- **Evaluated Commit SHA:** `6b4142dcfcab1f560afa1e1c0e53e72e60608a1e`
- **Base SHA:** `d4149ce693308a1429dd1b3f2470e7072854794d`
- **Merge-Base SHA:** `d4149ce693308a1429dd1b3f2470e7072854794d`
- **Merged Commits:** `1`
- **Patch Size Base:** `plan`
- **Actual Tokens:** `226,907`
- **Execution Duration:** `761.8s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.85`             | `1.00`            | `0.15`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `10.50`            | `3.04`            | `7.46`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `16.00`            | `16.00`           | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `1.80`             | `1.53`            | `0.27`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `3.00`             | `3.00`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `13.81`            | `15.06`           | `1.25`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `13.81`            | `15.06`           | `1.25`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.85 - 1.00| = 0.15$
- **Entropy Error:** $|10.50 - 3.04| = 7.46$
- **Impact Error:** $|16.00 - 16.00| = 0.00$
- **Cost Error:** $|1.80 - 1.53| = 0.27$
- **Learning Value Error:** $|3.00 - 3.00| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.85 \times 16.0 + 0.5 \times 3.0 - 0.3 \times 10.50 - 1.80 + 3.66 = 13.81$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 16.0 + 0.5 \times 3.0 - 0.3 \times 3.04 - 1.53 = 15.06$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 16.0 + 0.5 \times 3.0 - 0.3 \times 3.04 - 1.53 = 15.06$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$
  $$\Delta EV = +1.25$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `10.0` (25 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1798259594-ANA-G4N` executed with minimal error ($p\_success\_error = 0.15$, $cost\_error = 0.27$). The calibration step successfully completed the execution lifecycle and delivered verified post-execution analysis.

---

## 5. Touch Set Accuracy

- **Precision (declared entries the diff touched):** `92.6%`
- **Recall (changed files the touch set covered):** `100.0%`

Changed files outside the touch set:

- none

Declared entries the diff did not touch:

- `src/holon_coherence/commands/agy_version_probe.py`
- `src/holon_coherence/proxy/steps/identify_provider.py`

---

## 6. Review Churn

- **Full reviews:** `4`
- **Scoped reviews:** `1`
- **Approval carry-overs:** `0`
- **Pipeline runs:** `5`
- **Pipeline reruns:** `0`
- **Non-defect churn (target merge):** `0`
- **Non-defect churn (bookkeeping):** `0`
- **Non-defect churn (CI noise):** `0`
- **Review iterations:** `2` of cap `25`; converged: `yes`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0 comment(s) across 31 changed file(s).

- Changed files checked: 31
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
