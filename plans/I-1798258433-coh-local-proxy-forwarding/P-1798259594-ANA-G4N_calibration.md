# Plan Calibration Report: P-1798259594-ANA-G4N

- **Plan Reference:** [`plans/I-1798258433-coh-local-proxy-forwarding/P-1798259594-ANA-G4N.md`](P-1798259594-ANA-G4N.md)
- **Execution ID:** `E-1798259837-ANA-G4N`
- **Execution Branch:** `I-1798258433-coh-local-proxy-forwarding/P-1798259594-ANA-G4N/E-1798259837-ANA-G4N/_`
- **Intent Branch:** `I-1798258433-coh-local-proxy-forwarding/_`
- **Evaluating Agent:** `antigravity-agent/gemini-4-neon`
- **Plan Agent:** `antigravity-agent/gemini-4-neon`
- **Evaluation Timestamp:** `2026-12-26T05:19:47.000Z`
- **Evaluated Commit SHA:** `c8081eb6a3a2400022ab90157d46549566d81cec`
- **Base SHA:** `3b3f9a566e5ec69642574cc83da05c8dd8cbad7d`
- **Merge-Base SHA:** `3b3f9a566e5ec69642574cc83da05c8dd8cbad7d`
- **Merged Commits:** `0`
- **Patch Size Base:** `plan`
- **Actual Tokens:** `287,715`
- **Execution Duration:** `909.1s`

---

## 1. Executive Calibration Summary

| Metric                                             | Predicted (`pred`) | Actual (`actual`) | Absolute Error (`abs(pred - actual)`) | Accuracy Rating | Bias Direction             |
| :------------------------------------------------- | :----------------- | :---------------- | :------------------------------------ | :-------------- | :------------------------- |
| **$P(\text{success})$**                            | `0.85`             | `1.00`            | `0.15`                                | Moderate        | Slight Underconfidence     |
| **Entropy ($\Delta S$)**                           | `11.50`            | `2.45`            | `9.05`                                | Moderate        | Overestimated Risk         |
| **Impact**                                         | `16.00`            | `16.00`           | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Cost**                                           | `2.00`             | `1.70`            | `0.30`                                | High (≤ 1.0)    | Highly Accurate            |
| **Learning Value**                                 | `3.00`             | `3.00`            | `0.00`                                | Exact           | Perfectly Calibrated       |
| **Expected Value — Clean (without bugs)**          | `13.31`            | `15.06`           | `1.75`                                | High            | Conservative Underestimate |
| **Expected Value — Observed (with bugs included)** | `13.31`            | `15.06`           | `1.75`                                | High            | Conservative Underestimate |
| **Bug EV Drag**                                    | `0.00`             | `0.00`            | `0.00`                                | -               | Drag Penalty               |

---

## 2. Mathematical Derivations & Calibration Errors

- **Success Probability Error:** $|0.85 - 1.00| = 0.15$
- **Entropy Error:** $|11.50 - 2.45| = 9.05$
- **Impact Error:** $|16.00 - 16.00| = 0.00$
- **Cost Error:** $|2.00 - 1.70| = 0.30$
- **Learning Value Error:** $|3.00 - 3.00| = 0.00$
- **Expected Value Realization:**
  $$EV_{\text{pred}} = 0.85 \times 16.0 + 0.5 \times 3.0 - 0.3 \times 11.50 - 2.00 + 3.66 = 13.31$$
  $$EV_{\text{actual}} = EV_{\text{clean}} = 1.00 \times 16.0 + 0.5 \times 3.0 - 0.3 \times 2.45 - 1.70 = 15.06$$
  $$EV_{\text{with\_bugs}} = 1.00 \times 16.0 + 0.5 \times 3.0 - 0.3 \times 2.45 - 1.70 = 15.06$$
  $$\text{Bug EV Drag} = round(EV_{\text{clean}} - EV_{\text{with\_bugs}}, 2) = 0.00$$
  $$\Delta EV = +1.75$$

---

## 3. Entropy Factor Breakdown

- **State Surface Area (SSA):** Predicted `0.6` vs Observed `8.0` (19 files modified).
- **Irreversibility (IRR):** Predicted `0.0` vs Observed `0.0` (Zero destructive or stateful changes).
- **Conflict Likelihood (CL):** Predicted `0.1` vs Observed `0.0` (Clean sequential branch merges).
- **Sandbox Escape Risk (SER):** Predicted `0.0` vs Observed `0.0` (Zero security exceptions).
- **Novelty (NOV):** Predicted `0.4` vs Observed `0.4` (Standard calibration reporting schema).

---

## 4. Calibration Assessment

Plan `P-1798259594-ANA-G4N` executed with minimal error ($p\_success\_error = 0.15$, $cost\_error = 0.30$). The calibration step successfully completed the execution lifecycle and delivered verified post-execution analysis.

---

## 5. Touch Set Accuracy

- **Precision (declared entries the diff touched):** `76.0%`
- **Recall (changed files the touch set covered):** `100.0%`

Changed files outside the touch set:

- none

Declared entries the diff did not touch:

- `src/holon_coherence/commands/agy_version_probe.py`
- `src/holon_coherence/host_addresses.py`
- `src/holon_coherence/proxy/routing.py`
- `src/holon_coherence/proxy/local_server_selection.py`
- `src/holon_coherence/proxy/steps/identify_provider.py`
- `README.md`

---

## 6. Review Churn

- **Full reviews:** `3`
- **Scoped reviews:** `0`
- **Approval carry-overs:** `0`
- **Pipeline runs:** `3`
- **Pipeline reruns:** `0`
- **Non-defect churn (target merge):** `0`
- **Non-defect churn (bookkeeping):** `0`
- **Non-defect churn (CI noise):** `0`
- **Review iterations:** `3` of cap `25`; converged: `yes`

---

## 7. Self-Explaining Code Counts

Against the merge base with origin/main: added 0 docstring(s), added 0 comment(s), removed 0 docstring(s) and removed 0 comment(s) across 24 changed file(s).

- Changed files checked: 24
- Added docstrings: 0
- Added comments (not '# why:'): 0
- Removed docstrings: 0
- Removed comments (not '# why:'): 0
