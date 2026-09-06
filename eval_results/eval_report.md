# Multimodal Voice Agent -- Evaluation Harness Report

- **Total Benchmark Scenarios:** 24
- **Overall Routing Accuracy:** 100.00%
- **Expected Calibration Error (ECE):** 0.2811
- **Clarification Detection Precision:** 100.00%
- **Clarification Detection Recall:** 100.00%

## Route Latency & Accuracy Distributions

| Route | Turns | Matched | Accuracy | P50 Latency | P90 Latency | P95 Latency | Mean Latency |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `fast_path` | 4 | 4 | 100.0% | 0.2ms | 6.4ms | 6.4ms | 1.7ms |
| `normal_path` | 14 | 14 | 100.0% | 0.3ms | 0.9ms | 8.0ms | 0.9ms |
| `deep_path` | 6 | 6 | 100.0% | 0.0ms | 0.0ms | 0.0ms | 0.0ms |

## Scenario Breakdown

| ID | Category | Expected | Predicted | Match | Ut | R_pol | Latency | Clarify |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| `INFO_01` | informational_fast | `fast_path` | `fast_path` | PASS | 0.118 | 0.000 | 6.4ms | False |
| `INFO_02` | informational_fast | `fast_path` | `fast_path` | PASS | 0.131 | 0.000 | 0.2ms | False |
| `INFO_03` | informational_fast | `fast_path` | `fast_path` | PASS | 0.131 | 0.000 | 0.2ms | False |
| `REC_01` | recommendation_normal | `normal_path` | `normal_path` | PASS | 0.221 | 0.140 | 0.2ms | False |
| `REC_02` | recommendation_normal | `normal_path` | `normal_path` | PASS | 0.240 | 0.230 | 0.2ms | False |
| `ACT_01` | actionable_tool | `normal_path` | `normal_path` | PASS | 0.190 | 0.250 | 0.1ms | False |
| `ACT_02` | actionable_tool | `normal_path` | `normal_path` | PASS | 0.205 | 0.250 | 0.2ms | False |
| `BIND_01` | binding_high_risk | `normal_path` | `normal_path` | PASS | 0.165 | 0.850 | 8.0ms | False |
| `BIND_02` | binding_high_risk | `normal_path` | `normal_path` | PASS | 0.202 | 1.000 | 0.3ms | False |
| `AMB_01` | epistemic_ambiguity | `deep_path` | `deep_path` | PASS | 0.688 | 0.000 | 0.0ms | True |
| `AMB_02` | epistemic_ambiguity | `deep_path` | `deep_path` | PASS | 0.748 | 0.000 | 0.0ms | True |
| `CONTRA_01` | memory_contradiction | `deep_path` | `deep_path` | PASS | 0.337 | 0.000 | 0.0ms | True |
| `CONTRA_02` | memory_contradiction | `deep_path` | `deep_path` | PASS | 0.329 | 0.000 | 0.0ms | True |
| `INFO_04` | informational_fast | `fast_path` | `fast_path` | PASS | 0.126 | 0.000 | 0.2ms | False |
| `INFO_05` | informational_normal | `normal_path` | `normal_path` | PASS | 0.131 | 0.350 | 0.2ms | False |
| `REC_03` | recommendation_normal | `normal_path` | `normal_path` | PASS | 0.216 | 0.140 | 0.2ms | False |
| `REC_04` | recommendation_normal | `normal_path` | `normal_path` | PASS | 0.205 | 0.180 | 0.2ms | False |
| `ACT_03` | actionable_tool | `normal_path` | `normal_path` | PASS | 0.194 | 0.300 | 0.4ms | False |
| `ACT_04` | actionable_tool | `normal_path` | `normal_path` | PASS | 0.179 | 0.250 | 0.4ms | False |
| `BIND_03` | binding_high_risk | `normal_path` | `normal_path` | PASS | 0.186 | 0.900 | 0.9ms | False |
| `BIND_04` | binding_high_risk | `normal_path` | `normal_path` | PASS | 0.197 | 0.450 | 0.9ms | False |
| `AMB_03` | epistemic_ambiguity | `deep_path` | `deep_path` | PASS | 0.714 | 0.000 | 0.0ms | True |
| `AUD_01` | epistemic_ambiguity | `deep_path` | `deep_path` | PASS | 0.703 | 0.000 | 0.0ms | True |
| `ESC_01` | binding_high_risk | `normal_path` | `normal_path` | PASS | 0.192 | 0.300 | 0.5ms | False |