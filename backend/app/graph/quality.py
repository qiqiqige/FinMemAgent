from __future__ import annotations

from typing import Any


def quality_gate(state: dict[str, Any]) -> dict[str, Any]:
    quality = dict(state.get('quality', {}))
    citation_coverage = float(quality.get('citation_coverage', 0.0))
    mean_support = float(quality.get('mean_support', 0.0))
    token_budget = int(state.get('token_budget', 0))
    token_used = int(state.get('token_used', 0))
    passed = (
        not state.get('needs_clarification', False)
        and citation_coverage >= 0.8
        and mean_support >= 0.45
        and (token_budget <= 0 or token_used <= token_budget)
    )
    if not passed:
        return {
            'needs_clarification': True,
            'quality': {**quality, 'quality_gate_pass': 0.0},
            'tool_trace': [
                *state.get('tool_trace', []),
                {'stage': 'quality_gate', 'detail': 'blocked unsupported or over-budget answer'},
            ],
        }
    return {
        'quality': {**quality, 'quality_gate_pass': 1.0},
        'tool_trace': [
            *state.get('tool_trace', []),
            {'stage': 'quality_gate', 'detail': 'evidence passed answer gate'},
        ],
    }
