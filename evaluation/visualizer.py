from __future__ import annotations

"""Evaluation visualizer — text-based and HTML metric reports.

Generates readable summary tables and optional HTML dashboards
from evaluation results.
"""

from typing import Any


def print_metrics_table(metrics: dict[str, Any], title: str = "Evaluation Results") -> None:
    """Print a formatted metrics table to stdout."""
    width = 60
    print(f"\n{'=' * width}")
    print(f"  {title}")
    print(f"{'=' * width}")

    for category, values in _categorize_metrics(metrics).items():
        print(f"\n--- {category} ---")
        for key, value in values.items():
            if isinstance(value, float):
                print(f"  {key:30s}: {value:.4f}")
            elif isinstance(value, int):
                print(f"  {key:30s}: {value:,}")
            elif isinstance(value, str):
                print(f"  {key:30s}: {value}")

    print(f"{'=' * width}\n")


def generate_html_report(
    metrics: dict[str, Any],
    output_path: str = "evaluation_report.html",
) -> str:
    """Generate an HTML evaluation report.

    Args:
        metrics: Metrics dict from run_full_evaluation().
        output_path: Path to write the HTML file.

    Returns:
        HTML string.
    """
    html = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1.0">
<title>FinMemAgent Evaluation Report</title>
<style>
  body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif;
         max-width: 900px; margin: 40px auto; padding: 20px;
         background: #f8f9fa; color: #212529; }
  h1 { color: #1a73e8; border-bottom: 2px solid #1a73e8; padding-bottom: 10px; }
  h2 { color: #333; margin-top: 30px; }
  .metric-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(200px, 1fr));
                  gap: 12px; margin: 15px 0; }
  .metric-card { background: white; border-radius: 8px; padding: 15px;
                 box-shadow: 0 1px 3px rgba(0,0,0,0.1); }
  .metric-value { font-size: 24px; font-weight: bold; color: #1a73e8; }
  .metric-label { font-size: 12px; color: #666; text-transform: uppercase; }
  .good { color: #0d904f; }
  .warn { color: #e37400; }
  .bad { color: #d93025; }
  table { width: 100%; border-collapse: collapse; margin: 15px 0; }
  th, td { padding: 8px 12px; text-align: left; border-bottom: 1px solid #e0e0e0; }
  th { background: #f1f3f4; font-weight: 600; }
  .error-list { max-height: 300px; overflow-y: auto; font-size: 13px; }
</style>
</head>
<body>
<h1>🤖 FinMemAgent Evaluation Report</h1>
"""

    # Overall metrics
    html += '<h2>Overall Performance</h2>\n<div class="metric-grid">\n'
    html += _metric_card("Accuracy", metrics.get("accuracy", 0), "good" if metrics.get("accuracy", 0) > 0.8 else "warn")
    html += _metric_card("Final Score", metrics.get("final_score", 0), "good" if metrics.get("final_score", 80) > 80 else "warn")
    html += _metric_card("ECE", metrics.get("ece", {}).get("ece", 0) if isinstance(metrics.get("ece"), dict) else 0)
    html += _metric_card("Format Validity", metrics.get("format_validity", {}).get("format_validity", 1) if isinstance(metrics.get("format_validity"), dict) else 1)
    html += '</div>\n'

    # Efficiency
    html += '<h2>Efficiency</h2>\n<div class="metric-grid">\n'
    eff = metrics.get("efficiency", {})
    html += _metric_card("Total Tokens", f"{eff.get('total_tokens', 0):,}")
    html += _metric_card("Avg/Question", f"{eff.get('avg_tokens_per_question', 0):.0f}")
    html += _metric_card("Token Score", eff.get("token_score", 0))
    html += '</div>\n'

    # Domain breakdown
    html += '<h2>Domain Accuracy</h2>\n<table>\n<tr><th>Domain</th><th>Accuracy</th><th>Correct</th><th>Total</th></tr>\n'
    for domain, stats in sorted((metrics.get("domain_accuracy") or {}).items()):
        acc = stats.get("accuracy", 0)
        cls = "good" if acc > 0.8 else "warn" if acc > 0.6 else "bad"
        html += f'<tr><td>{domain}</td><td class="{cls}">{acc:.2%}</td><td>{stats.get("correct", 0)}</td><td>{stats.get("total", 0)}</td></tr>\n'
    html += '</table>\n'

    # Error list
    errors = metrics.get("errors", [])
    if errors:
        html += f'<h2>Errors ({len(errors)})</h2>\n<div class="error-list">\n<table>\n<tr><th>QID</th><th>Gold</th><th>Prediction</th></tr>\n'
        for err in errors[:50]:
            html += f'<tr><td>{err.get("qid", "")}</td><td>{err.get("gold", "")}</td><td class="bad">{err.get("pred", "")}</td></tr>\n'
        html += '</table>\n</div>\n'

    html += '</body>\n</html>'

    if output_path:
        with open(output_path, "w", encoding="utf-8") as f:
            f.write(html)
        print(f"HTML report written to {output_path}")

    return html


def _metric_card(label: str, value: Any, css_class: str = "") -> str:
    """Generate an HTML metric card."""
    if isinstance(value, float):
        display = f"{value:.4f}" if value < 1 else f"{value:.2f}"
    else:
        display = str(value)
    return f'<div class="metric-card"><div class="metric-value {css_class}">{display}</div><div class="metric-label">{label}</div></div>\n'


def _categorize_metrics(metrics: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Group flat metrics into categories for display."""
    categories: dict[str, dict[str, Any]] = {
        "Task Success": {},
        "Retrieval": {},
        "Efficiency": {},
        "Confidence": {},
        "Other": {},
    }

    task_keys = {"accuracy", "correct", "total", "errors", "domain_accuracy",
                 "format_validity", "final_score"}
    retrieval_keys = {"recall@5", "recall@10", "recall@20", "precision@5",
                      "precision@10", "precision@20", "mrr", "coverage_ratio"}
    efficiency_keys = {"total_tokens", "avg_tokens_per_question",
                       "token_score", "budget_remaining"}
    confidence_keys = {"ece", "auroc", "brier_score", "mean", "min", "max"}

    for key, value in metrics.items():
        if key in task_keys:
            categories["Task Success"][key] = value
        elif key in retrieval_keys:
            categories["Retrieval"][key] = value
        elif key in efficiency_keys:
            categories["Efficiency"][key] = value
        elif key in confidence_keys:
            categories["Confidence"][key] = value
        elif isinstance(value, (int, float, str)):
            categories["Other"][key] = value

    # Remove empty categories
    return {k: v for k, v in categories.items() if v}
