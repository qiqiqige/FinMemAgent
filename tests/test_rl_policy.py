from backend.app.rl.policy import EpsilonGreedyRouter
from backend.app.rl.trajectory import AgentStep, serialize_trajectory


def test_router_learns_high_reward_action():
    policy = EpsilonGreedyRouter(['search', 'clarify'], epsilon=0.0)
    policy.update('s', 'clarify', 0.1)
    policy.update('s', 'search', 1.0)
    assert policy.select('s') == 'search'


def test_trajectory_requires_terminal_step():
    steps = [AgentStep('s', 'search', {}, 1.0, True, 10)]
    assert serialize_trajectory(steps)[0]['done'] is True
