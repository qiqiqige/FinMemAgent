"""Compatibility exports for the legacy ``agent.reasoning.prompts.py`` module.

The upstream repository contains both a sibling module named ``prompts.py`` and
this package directory. Python imports the package first, so the public prompt
builders were missing on Windows and in a normal package import. Load the
sibling module explicitly and re-export its public builders without changing the
upstream solver contract.
"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

_legacy_path = Path(__file__).resolve().parent.parent / "prompts.py"
_spec = importlib.util.spec_from_file_location("agent.reasoning._legacy_prompts", _legacy_path)
if _spec is None or _spec.loader is None:  # pragma: no cover
    raise ImportError(f"cannot load prompt builders from {_legacy_path}")
_legacy = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = _legacy
_spec.loader.exec_module(_legacy)

for _name in dir(_legacy):
    if _name.startswith("_"):
        continue
    globals()[_name] = getattr(_legacy, _name)

__all__ = [name for name in globals() if name.startswith("build_") or name == "format_evidence"]
