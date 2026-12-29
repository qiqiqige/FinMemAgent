# Public dataset inventory

Generated from the user-supplied `public_dataset_upload/` directory on 2026-12-29.

## Data layers

- Original questions and raw materials are kept under `public_dataset_upload/questions/` and `public_dataset_upload/raw/`.
- `answer_v3.jsonl` contains 100 DeepSeek-style analyses. The file is pretty-printed concatenated JSON rather than one JSON object per line. `scripts/import_weak_labels.py` reads both formats.
- Imported weak labels are written to `runtime/weak_labels/answer_v3.weak.jsonl`. They contain `source=deepseek_review`, confidence, `is_training_gold=false`, and eligibility.

## Counts

| Domain | Questions | Split |
| --- | ---: | --- |
| financial_contracts | 20 | A |
| financial_reports | 20 | A |
| insurance | 20 | A |
| regulatory | 20 | A |
| research | 20 | A |
| **Total** | **100** | **A** |

Weak-label summary

- Parsed DeepSeek records: 100
- Mean confidence: 0.9931
- Eligibility: 100 `preference_candidate`
- Training gold records: 0

The confidence values describe the weak-label producer. They do not establish question-level truth. The official score remains a version-level anchor and is not used to fill per-question answers.
