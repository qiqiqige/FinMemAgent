from backend.app.rl.reward import compute_reward


def test_reward_prefers_supported_low_cost_answer():
    good = compute_reward(correctness=1, citation_support=1, coverage=1, total_tokens=1000, token_budget=4000, latency_ms=500, invalid_tool_calls=0, unsupported_claim_rate=0)
    bad = compute_reward(correctness=0, citation_support=0.2, coverage=0.2, total_tokens=4000, token_budget=4000, latency_ms=10000, invalid_tool_calls=2, unsupported_claim_rate=0.8)
    assert good > bad
