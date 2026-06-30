/** FinMemAgent Frontend — Visualization and Details Panel */

function updateDetailsPanel(data) {
  updateConfidenceGauge(data.confidence || 0);
  updateJudgmentsList(data.judgments || []);
  updateEvidenceList(data.evidence_ids || []);
}

function updateConfidenceGauge(confidence) {
  const el = document.getElementById('gauge-value');
  const label = document.querySelector('.gauge-label');
  const pct = (confidence * 100).toFixed(0);
  el.textContent = `${pct}%`;
  el.style.color = confidence >= 0.7 ? '#0d904f' : confidence >= 0.5 ? '#e37400' : '#d93025';
  label.textContent = confidence >= 0.7 ? '高置信度' : confidence >= 0.5 ? '中等置信度' : '低置信度';
}

function updateJudgmentsList(judgments) {
  const container = document.getElementById('judgments-list');
  if (!judgments.length) {
    container.innerHTML = '<p class="empty">无判断数据</p>';
    return;
  }

  container.innerHTML = judgments.map(j => `
    <div class="judgment-item">
      <span class="opt">选项${j.option}</span>
      <span class="verdict-${j.verdict || 'unknown'}">${j.verdict || 'unknown'}</span>
      <span style="float:right;font-size:12px">conf: ${(j.confidence || 0).toFixed(2)}</span>
      ${j.reason ? `<div style="font-size:11px;color:#64748b;margin-top:2px">${escapeHtml(j.reason.substring(0, 80))}</div>` : ''}
    </div>
  `).join('');
}

function updateEvidenceList(evidenceIds) {
  const container = document.getElementById('evidence-list');
  if (!evidenceIds.length) {
    container.innerHTML = '<p class="empty">无证据数据</p>';
    return;
  }
  container.innerHTML = evidenceIds.map((eid, i) => `
    <div class="evidence-item">[${eid}] 证据片段 #${i + 1}</div>
  `).join('');
}

function updateSessionStats(sessionData) {
  const qCount = sessionData.questions_answered || 0;
  const tokens = (sessionData.token_usage || {}).total || 0;
  document.getElementById('stat-questions').textContent = qCount;
  document.getElementById('stat-tokens').textContent = tokens.toLocaleString();
  AppState.totalTokens = tokens;
  updateTokenMeter();
}

function updateTokenMeter() {
  const budget = 5000000;
  const used = AppState.totalTokens;
  const pct = Math.min(100, (used / budget) * 100);
  const fill = document.getElementById('meter-fill');
  fill.style.width = `${pct}%`;
  fill.className = 'meter-fill' + (pct > 80 ? ' danger' : pct > 50 ? ' warn' : '');
  document.getElementById('meter-text').textContent = `${used.toLocaleString()} / ${budget.toLocaleString()}`;
}

function escapeHtml(text) {
  if (!text) return '';
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}
