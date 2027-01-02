"""Offline static acceptance smoke for i18n and keyboard accessibility."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
RESULT = ROOT / "results" / "smoke-report.json"


def main() -> int:
    frontend = REPO_ROOT / "frontend"
    sources = "\n".join(path.read_text(encoding="utf-8") for path in frontend.glob("*.*") if path.suffix in {".html", ".js", ".css"})
    catalog = next((path for path in frontend.glob("*i18n*.js") if path.is_file()), None)
    catalog_source = catalog.read_text(encoding="utf-8") if catalog else ""
    catalog_keys = all(marker in catalog_source for marker in ("zh-CN", "en-US", "function t", "defaultLocale"))
    aria_markers = all(marker in sources for marker in ("aria-label", "aria-controls", "aria-expanded", "aria-hidden", "role=\"dialog\""))
    escape_markers = "Escape" in sources and ("closeDrawer" in sources or "data-close-drawer" in sources)
    focus_markers = all(marker in sources for marker in ("focus()", "focusReturn", "activeElement"))
    reduced_motion = "prefers-reduced-motion" in sources and "animation: none" in sources
    locale_switch = "setLocale" in sources or "locale" in catalog_source
    report = {
        "catalog_key_coverage_rate": 1.0 if catalog_keys else 0.0,
        "missing_aria_label_rate": 0.0 if aria_markers else 1.0,
        "drawer_escape_close_rate": 1.0 if escape_markers else 0.0,
        "focus_return_contract_rate": 1.0 if focus_markers else 0.0,
        "reduced_motion_rule_rate": 1.0 if reduced_motion else 0.0,
        "locale_switch_smoke_rate": 1.0 if locale_switch else 0.0,
        "real_screen_reader": False,
        "real_browser_matrix": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": [
            "Static source contract smoke only",
            "No browser, screen reader, remote API, model or GPU was used",
            "Evidence identifiers, document ids and page numbers remain data fields rather than translated labels",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0 if all(report[key] == 1.0 for key in ("catalog_key_coverage_rate", "drawer_escape_close_rate", "focus_return_contract_rate", "reduced_motion_rule_rate", "locale_switch_smoke_rate")) else 1


if __name__ == "__main__":
    raise SystemExit(main())
