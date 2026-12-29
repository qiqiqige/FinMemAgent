from backend.app.compression.context_policy import ContextCompressor


def test_compressor_preserves_table_group_and_budget():
    candidates = [
        {"evidence_id": "t1", "doc_id": "A", "table_id": "T", "kind": "table", "text": "row 1", "token_count": 20, "fact_ids": ["revenue"], "support_score": 0.95},
        {"evidence_id": "t2", "doc_id": "A", "table_id": "T", "kind": "table", "text": "row 2", "token_count": 20, "fact_ids": ["cost"], "support_score": 0.95},
        {"evidence_id": "b1", "doc_id": "B", "text": "independent evidence", "token_count": 20, "fact_ids": ["period"], "support_score": 0.9},
    ]
    result = ContextCompressor().pack(candidates, {"revenue", "cost"}, token_budget=45, max_items=3)
    assert result.token_used <= 45
    assert any(item.get("table_rows") == ["t1", "t2"] for item in result.selected)
    assert result.stats["compression_ratio"] <= 1.0


def test_compressor_handles_generator_input():
    result = ContextCompressor().pack(
        ({"evidence_id": str(i), "doc_id": "A", "text": "x", "token_count": 1} for i in range(3)),
        set(),
        token_budget=2,
    )
    assert result.token_used == 2
