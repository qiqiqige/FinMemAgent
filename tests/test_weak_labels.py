from backend.app.rl.weak_labels import normalize_weak_label, weak_label_eligibility


def test_deepseek_label_is_not_gold_by_default():
    label = normalize_weak_label({"qid": "Q1", "answer": "B"})
    assert label.is_training_gold is False
    assert weak_label_eligibility(label) == "evaluation_only"


def test_official_score_is_aggregate_only():
    label = normalize_weak_label({"qid": "Q1", "answer": "B", "confidence": 0.95, "official_score": 87})
    assert weak_label_eligibility(label) == "aggregate_only"
