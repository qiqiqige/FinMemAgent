from pathlib import Path

from backend.app.integrations.finmemagent_bridge import FinMemAgentBridge


def test_finmemagent_bridge_reads_local_commit():
    bridge = FinMemAgentBridge(Path("upstream/FinMemAgent"))
    health = bridge.health()
    assert health["present"] is True
    assert len(health["commit"]) == 40
    assert health["legacy_pipeline_present"] is True


def test_finmemagent_bridge_plan_is_model_free():
    bridge = FinMemAgentBridge(Path("upstream/FinMemAgent"))
    result = bridge.plan("比较两份年报的结论", ["a", "b"], 1200)
    assert result["status"] == "dry_run"
    assert result["task_type"] == "cross_document_comparison"
    assert result["token_budget"] == 1200
    assert {item["agent"] for item in result["stages"]} >= {"planner", "verifier", "synthesizer"}
