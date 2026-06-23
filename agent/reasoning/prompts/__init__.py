from __future__ import annotations

"""Centralized prompt templates for FinMemAgent V2.

All reasoning prompts are stored here as structured templates, not bare strings.
Each prompt module exports PROMPT (the system prompt string) and optionally
FEW_SHOT_EXAMPLES (list of dicts for in-context learning).
"""
