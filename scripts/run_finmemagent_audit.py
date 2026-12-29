from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.app.integrations.finmemagent_bridge import FinMemAgentBridge


def main() -> None:
    parser = argparse.ArgumentParser(description="Offline audit for the FinMemAgent bridge")
    parser.add_argument("--query", default="比较两份年报的结论")
    parser.add_argument("--token-budget", type=int, default=1200)
    parser.add_argument("--output", default="experiments/EXP-003-finmemagent-audit/results.json")
    args = parser.parse_args()

    bridge = FinMemAgentBridge()
    health = bridge.health()
    plan = bridge.plan(args.query, doc_ids=["doc_a", "doc_b"], token_budget=args.token_budget)
    required_agents = {"planner", "retrieval_agent", "verifier", "synthesizer"}
    observed_agents = {item["agent"] for item in plan["stages"]}
    result = {
        "experiment": "EXP-003-finmemagent-audit",
        "answer_key_available": False,
        "model_called": False,
        "upstream_commit": health.get("commit"),
        "health": health,
        "dry_run_task_type": plan.get("task_type"),
        "dry_run_stage_count": len(plan.get("stages", [])),
        "required_agents_present": sorted(required_agents & observed_agents),
        "pass": bool(
            health.get("present")
            and health.get("legacy_pipeline_present")
            and health.get("retriever_reference_present")
            and required_agents <= observed_agents
            and plan.get("status") == "dry_run"
            and not plan.get("model_called", False)
        ),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
