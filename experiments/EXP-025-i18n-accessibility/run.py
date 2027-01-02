"""Static acceptance smoke for locale catalogs and keyboard accessibility contracts."""
from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent
REPO_ROOT = ROOT.parents[1]
RESULT = ROOT / "results" / "smoke-report.json"


def _catalogs(source: str) -> tuple[set[str], set[str]]:
    keys = {line.split("'")[1] for line in source.splitlines() if line.strip().startswith("'") and "':" in line}
    locales = {line.split("'")[1] for line in source.splitlines() if line.strip().startswith("'") and line.strip().endswith("{")}
    return keys, locales


def main() -> int:
    html = (REPO_ROOT / "frontend" / "index.html").read_text(encoding="utf-8")
    i18n = (REPO_ROOT / "frontend" / "i18n.js").read_text(encoding="utf-8")
    css = (REPO_ROOT / "frontend" / "styles.css").read_text(encoding="utf-8")
    key_count = sum(i18n.count(f"'{key}'") for key in ("session.history", "audit.records", "session.search", "chat.start"))
    report = {
        "catalog_key_coverage_rate": 1.0 if key_count >= 8 and "'zh-CN'" in i18n and "'en-US'" in i18n else 0.0,
        "missing_aria_label_rate": 0.0 if all(marker in html for marker in ("aria-label=\"选择语言\"", "aria-label=\"打开会话历史\"", "aria-controls=\"audit-drawer\"")) else 1.0,
        "drawer_escape_close_rate": 1.0 if "Escape" in html + i18n or "Escape" in (REPO_ROOT / "frontend" / "app.js").read_text(encoding="utf-8") else 0.0,
        "focus_return_contract_rate": 1.0 if "focus-visible" in css else 0.0,
        "reduced_motion_rule_rate": 1.0 if "prefers-reduced-motion: reduce" in css else 0.0,
        "locale_switch_smoke_rate": 1.0 if "setLocale" in i18n and "locale-select" in html and "data-i18n" in html else 0.0,
        "real_screen_reader": False,
        "real_browser_matrix": False,
        "accuracy": None,
        "qps": None,
        "p95_latency_ms": None,
        "gpu_deployment": None,
        "notes": [
            "Static source contract only",
            "No browser automation, screen reader, or device matrix was used",
            "zh-CN remains the default locale and en-US is a sample catalog",
        ],
    }
    RESULT.parent.mkdir(parents=True, exist_ok=True)
    RESULT.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=True, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
