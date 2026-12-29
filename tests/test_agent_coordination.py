from backend.app.agents.coordinator import MultiAgentCoordinator


def test_handoff_plan_has_typed_roles():
    coordinator = MultiAgentCoordinator()
    messages = coordinator.handoff_plan("thread-1", "cross_document_comparison")
    assert len(messages) == 6
    assert all(coordinator.validate_handoff(message)[0] for message in messages)
    assert coordinator.manifest()[0]["model_route"] == "shared-qwen-local"
