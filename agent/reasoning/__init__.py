from __future__ import annotations

"""Reasoning package — Iterative Self-check Reasoning (ISR) chain and Domain Reasoning Playbooks (DRP)."""

from agent.reasoning.option_judge import option_judge_all, option_judge_single
from agent.reasoning.domain_calculator import execute_calculation, parse_calculation_request, verify_option_calculation
from agent.reasoning.domain_playbooks import get_playbook, DOMAIN_PLAYBOOKS
from agent.reasoning.verifier import verify, VerdictResult
from agent.reasoning.self_check import self_check
from agent.reasoning.answer_normalizer import normalize_answer, validate_answer
