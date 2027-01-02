from __future__ import annotations

import re
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
INDEX = ROOT / "frontend" / "index.html"
APP = ROOT / "frontend" / "app.js"
STYLES = ROOT / "frontend" / "styles.css"
I18N = ROOT / "frontend" / "i18n.js"


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def test_frontend_files_exist_and_expose_stable_dom_contract() -> None:
    html = _read(INDEX)
    app = _read(APP)

    required_ids = {
        "session-title",
        "connection-banner",
        "scenario-grid",
        "suggestion-list",
        "document-context",
        "messages",
        "run-plan",
        "run-plan-steps",
        "query",
        "route-select",
        "attach-button",
        "submit-button",
        "audit-drawer",
        "evidence-drawer",
        "audit-content",
        "evidence-content",
        "session-drawer",
        "session-content",
        "session-search-input",
    }
    missing = sorted(
        item
        for item in required_ids
        if not re.search(rf'id=["\']{re.escape(item)}["\']', html)
    )
    assert not missing, f"missing frontend contract ids: {missing}"
    assert re.search(r'id=["\']file-input["\']', html)
    assert "fetch(" in app


def test_frontend_has_task_first_empty_state_and_evidence_language() -> None:
    html = _read(INDEX)
    app = _read(APP)

    assert html.count("scenario-card") >= 4
    assert html.count("suggestion") >= 3
    assert any(term in html for term in ("财务指标", "指标对比", "表格核对"))
    assert any(term in html for term in ("监管条款", "风险扫描"))
    assert any(term in html for term in ("示例财报", "体验示例", "加载示例"))
    assert "引用" in html
    assert "页码" in html or "page" in app
    assert "表格" in html or "table_id" in app


def test_frontend_state_machine_and_api_paths_are_declared() -> None:
    app = _read(APP)
    states = {
        "idle",
        "uploading",
        "planning",
        "retrieving",
        "analyzing_table",
        "verifying",
        "completed",
        "needs_clarification",
        "degraded",
        "error",
    }
    missing_states = sorted(state for state in states if state not in app)
    assert not missing_states, f"missing frontend state names: {missing_states}"
    for path in (
        "/v1/chat",
        "/v1/documents",
        "/v1/model/health",
        "/v1/agents/manifest",
        "/v1/infra/health",
    ):
        assert path in app
    assert "route-select" in app
    assert "audit-drawer" in app
    assert "evidence-drawer" in app
    assert "session-drawer" in app
    assert "/v1/sessions" in app


def test_frontend_uses_inline_plan_and_drawers_instead_of_fixed_three_column_workspace() -> None:
    html = _read(INDEX)
    css = _read(STYLES)

    assert "run-plan-steps" in html
    assert "audit-drawer" in html
    assert "evidence-drawer" in html
    assert "workspace" not in html or "three-column" not in html
    assert not re.search(r"grid-template-columns\s*:\s*260px\s+1fr\s+260px", css)
    assert "@media (max-width: 900px)" in css
    assert "@media (max-width: 485px)" in css
    assert "overflow-x: hidden" in css or "overflow-x:hidden" in css


def test_frontend_keeps_connection_and_run_controls_accessible() -> None:
    html = _read(INDEX)

    assert "connection-banner" in html
    assert "重试" in html or "retry" in html
    assert "停止" in html or "stop" in html
    assert re.search(r'<button[^>]+id="attach-button"', html)
    assert re.search(r'<button[^>]+id="submit-button"', html)
    assert re.search(r'<select[^>]+id="route-select"', html)


def test_frontend_exposes_document_progress_and_health_explanation() -> None:
    html = _read(INDEX)
    app = _read(APP)

    assert "model-health-explanation" in html
    assert "/v1/documents/" in app and "/progress" in app
    assert "progressLabel" in app
    assert "explanation.user_message" in app
    assert "dataset.progress" in app


def test_frontend_exposes_history_export_and_failure_replay_actions() -> None:
    html = _read(INDEX)
    app = _read(APP)

    assert "会话历史" in html
    assert "搜索问题或文档" in html
    assert "/export?format=markdown" in app
    assert "/replay" in app
    assert "execute: false" in app
    assert "准备回放" in app


def test_frontend_exposes_locator_copy_page_jump_and_table_highlight() -> None:
    app = _read(APP)
    css = _read(STYLES)

    assert "safeEvidenceLocator" in app
    assert "copyCitation" in app
    assert "jumpToEvidencePage" in app
    assert "URLSearchParams" in app
    assert "data-evidence-cell" in app
    assert "aria-current" in app
    assert "evidence-cell-highlight" in css
    assert "复制引用" in app
    assert "打开第" in app


def test_frontend_i18n_catalog_has_default_and_english_fallback() -> None:
    html = _read(INDEX)
    i18n = _read(I18N)

    assert 'script src="./i18n.js"' in html
    assert "'zh-CN'" in i18n and "'en-US'" in i18n
    for key in ("session.history", "audit.records", "session.search", "chat.start"):
        assert key in i18n
    assert "FinGraphI18n" in i18n
    assert "setLocale" in i18n and "applyDataI18n" in i18n
    assert "data-i18n" in html


def test_frontend_reduced_motion_rule_is_present() -> None:
    css = _read(STYLES)
    assert "prefers-reduced-motion: reduce" in css
    assert "focus-visible" in css


def test_frontend_exposes_keyboard_drawer_and_reduced_motion_contract() -> None:
    html = _read(INDEX)
    app = _read(APP)
    css = _read(STYLES)

    assert html.count('role="dialog"') >= 3
    assert html.count('aria-modal="true"') >= 3
    assert 'tabindex="-1"' in html
    assert "handleDrawerKeyboard" in app
    assert "event.key === 'Escape'" in app
    assert "drawerFocusOrigins" in app
    assert "prefers-reduced-motion" in css
    assert ".drawer-panel:focus-visible" in css
