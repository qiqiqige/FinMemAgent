from fastapi.testclient import TestClient

from backend.app.main import app


def test_api_contract_and_offline_chat():
    client = TestClient(app)
    health = client.get("/health")
    assert health.status_code == 200
    assert health.json()["status"] == "ok"

    manifest = client.get("/v1/agents/manifest")
    assert manifest.status_code == 200
    assert {item["role"] for item in manifest.json()["agents"]} == {
        "planner", "document_agent", "retrieval_agent", "table_analyst", "verifier", "memory_agent", "synthesizer"
    }
    ui = client.get("/ui/")
    assert ui.status_code == 200
    assert "FinGraph" in ui.text
    assert client.get("/assets/jiyan.svg").status_code == 200
    infra = client.get("/v1/infra/health")
    assert infra.status_code == 200
    assert infra.json()["services"]["redis_cache"]["driver_available"] is True

    response = client.post(
        "/v1/chat",
        json={
            "query": "2025 年营业收入是多少？",
            "token_budget": 500,
            "candidate_evidence": [
                {
                    "evidence_id": "ev-1",
                    "doc_id": "report-2025",
                    "page": 4,
                    "text": "2025 年营业收入为 120 亿元。",
                    "token_count": 12,
                    "fact_ids": ["revenue_2025"],
                    "support_score": 0.95,
                    "citation": {
                        "evidence_id": "ev-1",
                        "doc_id": "report-2025",
                        "page": 4,
                        "locator": "table-1",
                        "quote": "2025 年营业收入为 120 亿元。",
                        "support_score": 0.95,
                    },
                }
            ],
        },
    )
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "completed"
    assert body["citations"][0]["page"] == 4
    assert body["token_used"] <= body["token_budget"]
    assert "120" in body["answer"]

    reward = client.post("/v1/rl/reward", json={"correctness": 1, "citation_support": 1, "coverage": 1, "total_tokens": 100})
    assert reward.status_code == 200
    assert reward.json()["reward"] > 0

    invoked = client.post("/v1/agents/planner/invoke", json={"query": "规划财报检索"})
    assert invoked.status_code == 200
    assert invoked.json()["dry_run"] is True
