from backend.app.memory.budget import BudgetLedger, estimate_tokens, select_by_budget


def test_budget_ledger_tracks_remaining():
    ledger = BudgetLedger(100)
    ledger.record("retrieve", prompt=40, completion=10)
    assert ledger.used == 50
    assert ledger.remaining == 50
    assert ledger.can_spend(45)
    assert not ledger.can_spend(51)


def test_estimator_is_positive_for_text():
    assert estimate_tokens("研发投入") > 0


def test_select_by_budget_skips_overflow():
    items = [{"id": "a", "token_count": 40}, {"id": "b", "token_count": 70}]
    assert [x["id"] for x in select_by_budget(items, 60)] == ["a"]
