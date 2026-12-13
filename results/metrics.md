# Evaluation results

60 labeled reports. The baseline uses keyword rules, the agents use qwen2.5:7b.

| Metric | Baseline | Agents |
|---|---|---|
| category_accuracy | 0.9 | 0.95 |
| urgency_accuracy | 0.55 | 0.55 |
| urgency_within_one | 0.967 | 1.0 |
| routing_accuracy | 0.9 | 0.95 |
| duplicate_precision | 0.938 | 0.941 |
| duplicate_recall | 0.938 | 1.0 |
| emergency_precision | 1.0 | 1.0 |
| emergency_recall | 1.0 | 1.0 |
| manual_review_rate | - | 0.0 |
| fallback_rate | - | 0.017 |
| duplicate_check_used_rate | - | 1.0 |
| seconds_per_report | - | 18.2 |
| emergency_recall_without_safety_net | - | 0.833 |