const API = window.FINGRAPH_API || 'http://localhost:18000';

const state = {
  status: 'idle',
  threadId: window.sessionStorage.getItem('fingraph-thread-id') || null,
  docIds: [],
  documents: [],
  lastQuery: '',
  lastResponse: null,
  controller: null,
  suggestionOffset: 0,
  progress: {},
  progressTimers: {},
};

const byId = (id) => document.getElementById(id);
const form = byId('chat-form');
const activeForm = byId('chat-form-active');
const queryInput = byId('query');
const activeQueryInput = byId('query-active');
const messages = byId('messages');
const submitButton = byId('submit-button');
const activeSubmitButton = byId('submit-button-active');
const stopButton = byId('stop-button');
const fileInput = byId('file-input');
const attachButton = byId('attach-button');
const activeAttachButton = byId('attach-button-active');
const refreshHealthButton = byId('refresh-health');
const routeSelect = byId('route-select');
const activeRouteSelect = byId('route-select-active');
const documentContexts = [byId('document-context'), byId('document-context-active')].filter(Boolean);
const runPlan = byId('run-plan');
const runPlanSteps = byId('run-plan-steps');
const auditDrawer = byId('audit-drawer');
const evidenceDrawer = byId('evidence-drawer');
const sessionDrawer = byId('session-drawer');
const auditContent = byId('audit-content');
const evidenceContent = byId('evidence-content');
const sessionContent = byId('session-content');
const sessionSearchInput = byId('session-search-input');
const sessionTitle = byId('session-title');
const connectionBanner = byId('connection-banner');
const suggestionList = byId('suggestion-list');
const scenarioGrid = byId('scenario-grid');
const statusLabel = byId('status');
const legacyTrace = byId('trace');
const emptyState = byId('empty-state');
const conversationView = byId('conversation-view');
const connectionStatus = byId('connection-status');
const connectionBannerText = byId('connection-banner-text');
const modelHealthExplanation = byId('model-health-explanation');
const drawerFocusOrigins = new WeakMap();
let activeDrawer = null;

const STATUS_LABELS = {
  idle: '准备开始',
  uploading: '正在解析文档',
  planning: '正在规划任务',
  retrieving: '正在检索证据',
  analyzing_table: '正在核对表格',
  verifying: '正在复核引用',
  completed: '已完成',
  needs_clarification: '需要补充信息',
  degraded: '部分服务不可用',
  error: '运行失败',
};

const PLAN_STEPS = [
  { id: 'planner', label: '规划器', action: '拆解问题和所需事实' },
  { id: 'retrieval', label: '检索员', action: '召回跨文档证据' },
  { id: 'table_analyst', label: '表格分析员', action: '校验表头、单位和期间' },
  { id: 'verifier', label: '证据审查员', action: '检查引用支持和冲突' },
  { id: 'synthesizer', label: '回答整合器', action: '生成带引用的答案' },
];

const SCENARIOS = [
  { title: '对比财务指标', description: '跨年度比较收入、利润和研发投入', prompt: '比较两家公司 2024–2025 年研发投入占比，并列出原文依据。' },
  { title: '核对财报表格', description: '检查表头、单位、年度和数据行', prompt: '核对这份财报中 2025 年收入和研发费用的单位、年度与表格数据。' },
  { title: '查询监管条款', description: '定位条款原文和适用条件', prompt: '找出与信息披露义务相关的监管条款，并说明适用条件。' },
  { title: '扫描合同风险', description: '识别期限、责任和触发条件', prompt: '扫描合同中的提前终止、赔偿责任和自动续期风险，并引用原文。' },
];

const SUGGESTIONS = [
  '把 2024 和 2025 年的收入、毛利率和研发费用整理成一张表。',
  '这份年报中哪些数字带有单位变化？请定位页码和表格。',
  '比较两份研报对同一公司的盈利预测，列出差异来源。',
  '找出保险条款中等待期、免赔额和除外责任的原文。',
  '检查监管文件中对关联交易披露的条件和例外。',
  '从合同里提取付款节点、违约责任和终止条件。',
];

async function getJson(path, options = {}) {
  const response = await fetch(`${API}${path}`, {
    ...options,
    headers: { ...(options.headers || {}) },
    signal: options.signal || undefined,
  });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || data.error || `HTTP ${response.status}`);
  return data;
}

function button(label, className, onClick) {
  const node = document.createElement('button');
  node.type = 'button';
  node.className = className || '';
  node.textContent = label;
  if (onClick) node.addEventListener('click', onClick);
  return node;
}

function setState(next, detail = '') {
  state.status = next;
  document.body.dataset.status = next;
  if (statusLabel) statusLabel.textContent = detail || STATUS_LABELS[next] || next;
  if (submitButton) {
    const running = !['idle', 'completed', 'needs_clarification', 'degraded', 'error'].includes(next);
    submitButton.disabled = running;
    submitButton.textContent = running ? '正在分析' : '开始分析';
  }
  if (activeSubmitButton) {
    const running = !['idle', 'completed', 'needs_clarification', 'degraded', 'error'].includes(next);
    activeSubmitButton.disabled = running;
    activeSubmitButton.querySelector('span')?.replaceChildren(document.createTextNode(running ? '正在分析' : '发送'));
  }
  if (stopButton) stopButton.hidden = !['uploading', 'planning', 'retrieving', 'analyzing_table', 'verifying'].includes(next);
  renderRunPlan(next);
}

function revealConversation() {
  if (emptyState) emptyState.hidden = true;
  if (conversationView) conversationView.hidden = false;
}

function setConnection(message, kind = 'ok') {
  if (!connectionBanner) return;
  connectionBanner.hidden = !message;
  connectionBanner.dataset.kind = kind;
  if (connectionBannerText && message) connectionBannerText.textContent = message;
  if (connectionStatus) {
    connectionStatus.dataset.state = kind === 'error' ? 'offline' : kind === 'warn' ? 'warning' : 'online';
    const label = connectionStatus.querySelector('span');
    if (label) label.textContent = kind === 'error' ? '连接中断' : kind === 'warn' ? '需检查' : '在线';
  }
}

function progressLabel(snapshot = {}) {
  const labels = {
    queued: '排队中', parsing: '解析中', table_reconstruction: '恢复表格',
    indexing_lexical: '建立关键词索引', indexing_vector: '写入向量索引',
    completed: '已就绪', failed: '处理失败',
  };
  const label = labels[snapshot.phase] || '处理中';
  const percent = Number.isFinite(Number(snapshot.progress)) ? ` ${Math.round(Number(snapshot.progress) * 100)}%` : '';
  return `${label}${percent}`;
}

async function loadDocumentProgress(docId, attempt = 0) {
  if (!docId) return;
  try {
    const snapshot = await getJson(`/v1/documents/${encodeURIComponent(docId)}/progress`);
    state.progress[docId] = snapshot;
    renderDocuments();
    if (!['completed', 'failed'].includes(snapshot.status) && attempt < 20) {
      window.clearTimeout(state.progressTimers[docId]);
      state.progressTimers[docId] = window.setTimeout(() => loadDocumentProgress(docId, attempt + 1), 800);
    }
  } catch (error) {
    state.progress[docId] = { phase: 'failed', status: 'failed', user_message: '暂时无法读取解析进度', retryable: true };
    renderDocuments();
  }
}

function clearNode(node) {
  if (node) node.replaceChildren();
}

function renderRunPlan(currentStatus = state.status, traceItems = []) {
  if (!runPlanSteps) return;
  clearNode(runPlanSteps);
  const stageIds = traceItems.map((item) => item.stage).filter(Boolean);
  const activeIndex = PLAN_STEPS.findIndex((step) => {
    if (currentStatus === 'planning') return step.id === 'planner';
    if (currentStatus === 'retrieving') return step.id === 'retrieval';
    if (currentStatus === 'analyzing_table') return step.id === 'table_analyst';
    if (currentStatus === 'verifying') return step.id === 'verifier';
    return false;
  });
  PLAN_STEPS.forEach((step, index) => {
    const row = document.createElement('div');
    row.className = 'run-step';
    const done = currentStatus === 'completed' || stageIds.includes(step.id) || (stageIds.includes('quality_gate') && step.id === 'verifier');
    const active = activeIndex === index;
    row.dataset.state = done ? 'done' : active ? 'active' : 'queued';
    const marker = document.createElement('span');
    marker.className = 'run-step-marker';
    marker.textContent = done ? '✓' : active ? '•' : String(index + 1);
    const body = document.createElement('div');
    const title = document.createElement('strong');
    title.textContent = step.label;
    const description = document.createElement('small');
    description.textContent = step.action;
    body.append(title, description);
    row.append(marker, body);
    runPlanSteps.appendChild(row);
  });
  if (runPlan && currentStatus === 'completed') runPlan.open = false;
  if (runPlan && ['planning', 'retrieving', 'analyzing_table', 'verifying'].includes(currentStatus)) runPlan.open = true;
}

function renderScenarios() {
  if (!scenarioGrid) return;
  clearNode(scenarioGrid);
  SCENARIOS.forEach((scenario) => {
    const card = button('', 'scenario-card');
    const title = document.createElement('strong');
    title.textContent = scenario.title;
    const description = document.createElement('small');
    description.textContent = scenario.description;
    card.append(title, description);
    card.addEventListener('click', () => {
      if (queryInput) queryInput.value = scenario.prompt;
      submitQuery(scenario.prompt);
    });
    scenarioGrid.appendChild(card);
  });
}

function renderSuggestions() {
  if (!suggestionList) return;
  clearNode(suggestionList);
  const start = state.suggestionOffset % SUGGESTIONS.length;
  const selected = [0, 1, 2].map((offset) => SUGGESTIONS[(start + offset) % SUGGESTIONS.length]);
  selected.forEach((suggestion) => {
    const item = button(suggestion, 'suggestion-button');
    item.addEventListener('click', () => {
      if (queryInput) queryInput.value = suggestion;
      submitQuery(suggestion);
    });
    suggestionList.appendChild(item);
  });
}

function addMessage(kind, title, content, citations = [], response = null) {
  if (!messages) return;
  const node = document.createElement('article');
  node.className = `message ${kind}`;
  const heading = document.createElement('strong');
  heading.textContent = title;
  const body = document.createElement('p');
  body.textContent = content || '';
  node.append(heading, body);
  citations.forEach((citation, index) => {
    const cite = button(`[${index + 1}] ${citation.page ? `第 ${citation.page} 页` : '证据'}${citation.table_id ? ` · ${citation.table_id}` : ''}`, 'citation-chip');
    cite.addEventListener('click', () => openEvidence(citation, response, index));
    node.appendChild(cite);
  });
  if (kind === 'system') {
    const retry = button('重试', 'inline-action');
    retry.dataset.retry = 'true';
    node.appendChild(retry);
  }
  messages.appendChild(node);
  messages.scrollTop = messages.scrollHeight;
}

function drawerFocusableElements(drawer) {
  if (!drawer) return [];
  return Array.from(drawer.querySelectorAll('button, [href], input, select, textarea, [tabindex]:not([tabindex="-1"])'))
    .filter((node) => !node.disabled && !node.hidden && node.getClientRects().length);
}

function openDrawer(drawer, trigger = document.activeElement) {
  if (!drawer) return;
  drawerFocusOrigins.set(drawer, trigger instanceof HTMLElement ? trigger : null);
  drawer.hidden = false;
  drawer.setAttribute('aria-hidden', 'false');
  document.body.classList.add('drawer-open');
  activeDrawer = drawer;
  const firstFocusable = drawerFocusableElements(drawer)[0];
  window.requestAnimationFrame(() => (firstFocusable || drawer).focus());
}

function closeDrawer(drawer) {
  if (!drawer) return;
  drawer.hidden = true;
  drawer.setAttribute('aria-hidden', 'true');
  if (!document.querySelector('.drawer:not([hidden])')) document.body.classList.remove('drawer-open');
  if (activeDrawer === drawer) activeDrawer = null;
  const origin = drawerFocusOrigins.get(drawer);
  if (origin && document.contains(origin)) window.requestAnimationFrame(() => origin.focus());
}

function handleDrawerKeyboard(event) {
  if (!activeDrawer || activeDrawer.hidden) return;
  if (event.key === 'Escape') {
    event.preventDefault();
    closeDrawer(activeDrawer);
    return;
  }
  if (event.key !== 'Tab') return;
  const focusable = drawerFocusableElements(activeDrawer);
  if (!focusable.length) {
    event.preventDefault();
    activeDrawer.focus();
    return;
  }
  const first = focusable[0];
  const last = focusable[focusable.length - 1];
  if (event.shiftKey && document.activeElement === first) {
    event.preventDefault();
    last.focus();
  } else if (!event.shiftKey && document.activeElement === last) {
    event.preventDefault();
    first.focus();
  }
}

function showToast(message) {
  const region = byId('toast-region');
  if (!region || !message) return;
  const item = document.createElement('div');
  item.className = 'toast';
  item.textContent = message;
  region.appendChild(item);
  window.setTimeout(() => item.remove(), 3600);
}

function sessionRecordValue(payload) {
  return payload?.session || payload?.record || payload || {};
}

function formatSessionDate(value) {
  if (!value) return '时间未知';
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return String(value);
  return date.toLocaleString('zh-CN', { month: 'numeric', day: 'numeric', hour: '2-digit', minute: '2-digit' });
}

function renderSessionHistory(items = []) {
  if (!sessionContent) return;
  clearNode(sessionContent);
  if (!items.length) {
    const empty = document.createElement('div');
    empty.className = 'drawer-empty';
    empty.textContent = '没有找到匹配的研究会话。';
    sessionContent.appendChild(empty);
    return;
  }
  items.forEach((item) => {
    const record = sessionRecordValue(item);
    const card = document.createElement('article');
    card.className = 'session-card';
    card.dataset.threadId = record.thread_id || '';
    const heading = document.createElement('div');
    heading.className = 'session-card-heading';
    const title = document.createElement('strong');
    title.textContent = record.title || record.last_query || '未命名研究';
    const status = document.createElement('span');
    status.className = 'session-status';
    status.dataset.status = record.status || 'unknown';
    status.textContent = STATUS_LABELS[record.status] || record.status || '已保存';
    heading.append(title, status);
    const meta = document.createElement('small');
    const documentCount = Array.isArray(record.document_ids) ? record.document_ids.length : Number(record.document_count || 0);
    meta.textContent = `${formatSessionDate(record.updated_at || record.created_at)} · ${documentCount} 份文档`;
    const preview = document.createElement('p');
    preview.textContent = record.last_query || record.last_answer || '没有问题摘要';
    card.append(heading, meta, preview);
    const actions = document.createElement('div');
    actions.className = 'session-card-actions';
    const open = button('打开', 'inline-action', () => loadSession(record.thread_id));
    const exportButton = button('导出', 'inline-action', () => exportSession(record.thread_id));
    actions.append(open, exportButton);
    if (['failed', 'error', 'degraded'].includes(record.status)) {
      actions.append(button('准备回放', 'inline-action', () => prepareReplay(record.thread_id)));
    }
    card.appendChild(actions);
    sessionContent.appendChild(card);
  });
}

async function loadSessionHistory(query = '') {
  if (!sessionContent) return;
  sessionContent.innerHTML = '<div class="drawer-empty">正在读取会话记录……</div>';
  try {
    const suffix = query ? `?query=${encodeURIComponent(query)}&limit=30` : '?limit=30';
    const data = await getJson(`/v1/sessions${suffix}`);
    renderSessionHistory(data.sessions || data.items || []);
  } catch (error) {
    sessionContent.innerHTML = '';
    const empty = document.createElement('div');
    empty.className = 'drawer-empty';
    empty.textContent = '暂时无法读取会话记录。';
    sessionContent.appendChild(empty);
    showToast(error.message || '会话历史加载失败');
  }
}

async function loadSession(threadId) {
  if (!threadId) return;
  try {
    const data = await getJson(`/v1/sessions/${encodeURIComponent(threadId)}`);
    const record = sessionRecordValue(data);
    state.threadId = record.thread_id || threadId;
    window.sessionStorage.setItem('fingraph-thread-id', state.threadId);
    state.lastQuery = record.last_query || '';
    state.lastResponse = record.last_response || null;
    if (sessionTitle) sessionTitle.textContent = record.title || '当前会话';
    closeDrawer(sessionDrawer);
    revealConversation();
    clearNode(messages);
    if (state.lastQuery) addMessage('user', '我', state.lastQuery);
    if (record.last_answer) addMessage('bot', '稽言', record.last_answer, record.citations || [], record.last_response || record);
    if (record.last_response) {
      updatePlanFromTrace(record.last_response.trace || record.trace || []);
      renderAudit(record.last_response);
    }
  } catch (error) {
    showToast(error.message || '会话加载失败');
  }
}

async function exportSession(threadId) {
  if (!threadId) return;
  try {
    const response = await fetch(`${API}/v1/sessions/${encodeURIComponent(threadId)}/export?format=markdown`);
    if (!response.ok) throw new Error(`HTTP ${response.status}`);
    const blob = await response.blob();
    const url = URL.createObjectURL(blob);
    const link = document.createElement('a');
    link.href = url;
    link.download = `fingraph-${threadId}.md`;
    link.click();
    URL.revokeObjectURL(url);
  } catch (error) {
    showToast(error.message || '导出失败');
  }
}

async function prepareReplay(threadId) {
  if (!threadId) return;
  try {
    const data = await getJson(`/v1/sessions/${encodeURIComponent(threadId)}/replay`, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ execute: false }) });
    const payload = data.payload || data.replay_payload || data;
    const query = payload.query || payload.last_query || '';
    if (!query) throw new Error('该失败会话没有可回放的问题');
    revealConversation();
    if (activeQueryInput) activeQueryInput.value = query;
    if (queryInput) queryInput.value = query;
    closeDrawer(sessionDrawer);
    showToast('回放参数已放入输入框，确认后再发送');
  } catch (error) {
    showToast(error.message || '失败样例回放准备失败');
  }
}

function addLabeledValue(parent, label, value) {
  const row = document.createElement('div');
  row.className = 'audit-row';
  const labelNode = document.createElement('span');
  labelNode.textContent = label;
  const valueNode = document.createElement('strong');
  valueNode.textContent = value;
  row.append(labelNode, valueNode);
  parent.appendChild(row);
}

function renderAudit(response) {
  if (!auditContent || !response) return;
  clearNode(auditContent);
  const metrics = document.createElement('div');
  metrics.className = 'audit-metrics';
  addLabeledValue(metrics, '执行状态', STATUS_LABELS[response.status] || response.status || '未知');
  addLabeledValue(metrics, '检索证据', String(response.retrieval_count || response.evidence?.length || 0));
  addLabeledValue(metrics, 'Token 使用', `${response.token_used || 0} / ${response.token_budget || 0}`);
  addLabeledValue(metrics, '引用覆盖', `${Math.round((response.quality?.citation_coverage || 0) * 100)}%`);
  addLabeledValue(metrics, '平均支持度', `${Math.round((response.quality?.mean_support || 0) * 100)}%`);
  const compression = response.compression_stats?.compression_ratio;
  addLabeledValue(metrics, '压缩比例', typeof compression === 'number' ? `${Math.round(compression * 100)}%` : '—');
  auditContent.appendChild(metrics);
  const heading = document.createElement('h4');
  heading.textContent = '完整执行轨迹';
  auditContent.appendChild(heading);
  const list = document.createElement('div');
  list.className = 'audit-trace';
  (response.trace || []).forEach((item) => {
    const row = document.createElement('div');
    row.className = 'audit-trace-row';
    const stage = document.createElement('strong');
    stage.textContent = item.stage || 'node';
    const detail = document.createElement('small');
    detail.textContent = item.detail || JSON.stringify(item);
    row.append(stage, detail);
    list.appendChild(row);
  });
  auditContent.appendChild(list);
  if (response.warnings?.length) {
    const warnings = document.createElement('div');
    warnings.className = 'audit-warning';
    warnings.textContent = response.warnings.join('；');
    auditContent.appendChild(warnings);
  }
}

function safeEvidenceLocator(citation = {}, evidence = {}) {
  const metadata = evidence.metadata || {};
  const pageValue = citation.page ?? evidence.page;
  const rowValue = citation.row ?? metadata.row ?? metadata.cell_row;
  const columnValue = citation.column ?? metadata.column ?? metadata.cell_column;
  const page = Number.isInteger(Number(pageValue)) && Number(pageValue) > 0 ? Number(pageValue) : null;
  const row = Number.isInteger(Number(rowValue)) && Number(rowValue) >= 0 ? Number(rowValue) : null;
  const column = Number.isInteger(Number(columnValue)) && Number(columnValue) >= 0 ? Number(columnValue) : null;
  return {
    evidence_id: String(citation.evidence_id || evidence.evidence_id || ''),
    doc_id: String(citation.doc_id || evidence.doc_id || ''),
    page,
    table_id: String(citation.table_id || evidence.table_id || ''),
    row,
    column,
    bbox: citation.bbox || metadata.bbox || null,
    quote: String(citation.quote || evidence.text || ''),
    source_kind: citation.table_id || evidence.table_id ? 'table' : 'paragraph',
  };
}

function citationText(locator) {
  const location = [
    locator.doc_id ? `文档 ${locator.doc_id}` : '',
    locator.page ? `第 ${locator.page} 页` : '',
    locator.table_id ? `表格 ${locator.table_id}` : '',
    locator.row !== null && locator.column !== null ? `单元格 ${locator.row + 1},${locator.column + 1}` : '',
  ].filter(Boolean).join(' · ');
  return `稽言引用${location ? `（${location}）` : ''}\n${locator.quote || '没有返回原文摘录'}\nevidence_id: ${locator.evidence_id || 'unknown'}`;
}

async function copyCitation(locator) {
  const text = citationText(locator);
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
    } else {
      throw new Error('clipboard_unavailable');
    }
    showToast('引用已复制');
  } catch (error) {
    const fallback = document.createElement('textarea');
    fallback.value = text;
    fallback.setAttribute('readonly', '');
    fallback.className = 'citation-copy-fallback';
    document.body.appendChild(fallback);
    fallback.select();
    const copied = document.execCommand?.('copy');
    fallback.remove();
    showToast(copied ? '引用已复制' : '请手动复制引用内容');
  }
}

function jumpToEvidencePage(locator) {
  if (!locator.doc_id || !locator.page) {
    showToast('该证据没有可用页码');
    return;
  }
  const params = new URLSearchParams({ doc_id: locator.doc_id, page: String(locator.page) });
  if (locator.evidence_id) params.set('evidence_id', locator.evidence_id);
  const target = `${API}/v1/documents/${encodeURIComponent(locator.doc_id)}/evidence/${encodeURIComponent(locator.evidence_id || 'page')}?${params.toString()}`;
  window.open(target, '_blank', 'noopener,noreferrer');
  showToast(`已打开第 ${locator.page} 页定位`);
}

function tableRowsFromEvidence(evidence = {}) {
  const metadata = evidence.metadata || {};
  const table = metadata.table || metadata.table_block || evidence.table || {};
  if (Array.isArray(table.cells) && table.cells.length) {
    const cells = table.cells;
    const maxRow = Math.max(...cells.map((cell) => Number(cell.row) || 0));
    const maxColumn = Math.max(...cells.map((cell) => Number(cell.column) || 0));
    const rows = Array.from({ length: maxRow + 1 }, () => Array.from({ length: maxColumn + 1 }, () => ''));
    cells.forEach((cell) => {
      const row = Number(cell.row);
      const column = Number(cell.column);
      if (row >= 0 && column >= 0 && row <= maxRow && column <= maxColumn) rows[row][column] = String(cell.value || '');
    });
    return rows;
  }
  if (Array.isArray(table.rows) && table.rows.length) return table.rows.map((row) => row.map((value) => String(value || '')));
  if (Array.isArray(metadata.headers) && metadata.headers.length) return [metadata.headers.map((value) => String(value || ''))];
  return [];
}

function renderEvidenceTable(parent, evidence, locator) {
  const rows = tableRowsFromEvidence(evidence);
  if (!rows.length) return;
  const table = document.createElement('table');
  table.className = 'evidence-table';
  table.setAttribute('aria-label', locator.table_id ? `表格 ${locator.table_id}` : '表格证据');
  rows.forEach((row, rowIndex) => {
    const tr = document.createElement('tr');
    row.forEach((value, columnIndex) => {
      const cell = document.createElement(rowIndex === 0 ? 'th' : 'td');
      cell.textContent = value;
      cell.setAttribute('data-evidence-cell', `${locator.evidence_id}:${rowIndex}:${columnIndex}`);
      if (locator.row === rowIndex && locator.column === columnIndex) {
        cell.classList.add('evidence-cell-highlight');
        cell.setAttribute('aria-current', 'true');
      }
      tr.appendChild(cell);
    });
    table.appendChild(tr);
  });
  parent.appendChild(table);
}

function renderEvidenceActions(parent, locator) {
  const actions = document.createElement('div');
  actions.className = 'evidence-actions';
  actions.append(
    button('复制引用', 'inline-action', () => copyCitation(locator)),
    button(locator.page ? `打开第 ${locator.page} 页` : '页码不可用', 'inline-action', () => jumpToEvidencePage(locator)),
  );
  parent.appendChild(actions);
}

function openEvidence(citation, response, index = 0) {
  if (!evidenceContent) return;
  clearNode(evidenceContent);
  const evidence = response?.evidence?.find((item) => item.evidence_id === citation.evidence_id) || {};
  const locator = safeEvidenceLocator(citation, evidence);
  const heading = document.createElement('h3');
  heading.textContent = `证据 [${index + 1}]`;
  evidenceContent.appendChild(heading);
  addLabeledValue(evidenceContent, '文档', locator.doc_id || '未知文档');
  addLabeledValue(evidenceContent, '页码', locator.page ? `第 ${locator.page} 页` : '未提供');
  addLabeledValue(evidenceContent, '表格', locator.table_id || '段落证据');
  addLabeledValue(evidenceContent, '支持度', `${Math.round((citation.support_score || evidence.support_score || 0) * 100)}%`);
  if (evidence.parent_id) addLabeledValue(evidenceContent, '父块', evidence.parent_id);
  if (evidence.metadata?.headers?.length) addLabeledValue(evidenceContent, '表头', evidence.metadata.headers.join(' · '));
  renderEvidenceActions(evidenceContent, locator);
  renderEvidenceTable(evidenceContent, evidence, locator);
  const quote = document.createElement('blockquote');
  quote.className = 'evidence-quote';
  quote.textContent = locator.quote || '没有返回原文摘录';
  evidenceContent.appendChild(quote);
  openDrawer(evidenceDrawer);
}

function renderDocuments() {
  documentContexts.forEach((context) => {
    clearNode(context);
    if (!state.documents.length) {
      const empty = document.createElement('span');
      empty.className = 'context-empty';
      empty.textContent = '尚未添加文档，可直接使用示例问题';
      context.appendChild(empty);
      return;
    }
    state.documents.forEach((documentItem) => {
      const chip = document.createElement('span');
      chip.className = 'document-chip';
      const snapshot = state.progress[documentItem.doc_id] || {};
      chip.textContent = `${documentItem.filename || '文档'}${documentItem.page_count ? ` · ${documentItem.page_count} 页` : ''} · ${progressLabel(snapshot)}`;
      chip.title = documentItem.doc_id || '';
      chip.dataset.progress = snapshot.status || 'unknown';
      context.appendChild(chip);
    });
  });
}

function updatePlanFromTrace(traceItems) {
  const last = traceItems[traceItems.length - 1]?.stage;
  const map = { planner: 'planning', retrieval: 'retrieving', table_analyst: 'analyzing_table', verifier: 'verifying' };
  renderRunPlan(map[last] || state.status, traceItems);
  if (legacyTrace) {
    clearNode(legacyTrace);
    traceItems.forEach((item) => {
      const row = document.createElement('div');
      row.className = 'trace-item';
      const stage = document.createElement('strong');
      stage.textContent = item.stage || 'node';
      const detail = document.createElement('small');
      detail.textContent = item.detail || JSON.stringify(item);
      row.append(stage, detail);
      legacyTrace.appendChild(row);
    });
  }
}

async function refreshHealth() {
  if (refreshHealthButton) refreshHealthButton.disabled = true;
  try {
    const [backend, model, infra, manifest] = await Promise.all([
      getJson('/health'),
      getJson('/v1/model/health'),
      getJson('/v1/infra/health'),
      getJson('/v1/agents/manifest'),
    ]);
    const backendOk = backend.status === 'ok';
    const explanation = model.explanation || {};
    const modelOk = model.ok === true || model.status === 'ok' || explanation.state === 'disabled' || explanation.state === 'ready';
    const infraOk = infra.status === 'configured' || infra.status === 'ok';
    if (backendOk && modelOk) setConnection('', 'ok');
    else setConnection(explanation.user_message || '模型服务需要检查', 'warn');
    if (modelHealthExplanation) {
      modelHealthExplanation.hidden = !explanation.next_action || explanation.state === 'ready' || explanation.state === 'disabled';
      modelHealthExplanation.textContent = explanation.next_action || '';
    }
    const stateNode = byId('connection-state');
    if (stateNode) stateNode.textContent = backendOk && modelOk ? '在线' : '需检查';
    const modelNode = byId('model-state');
    if (modelNode) modelNode.textContent = explanation.state === 'disabled' ? '证据链模式' : modelOk ? `${model.model || '模型'} 在线` : '模型不可用';
    const infraNode = byId('infra-state');
    if (infraNode) infraNode.textContent = infraOk ? '基础设施在线' : '基础设施需检查';
    const roleNode = byId('agent-state');
    if (roleNode) roleNode.textContent = `${manifest.agents?.length || 0} 个角色已就绪`;
  } catch (error) {
    setConnection('连接中断，点击重试', 'error');
    const stateNode = byId('connection-state');
    if (stateNode) stateNode.textContent = '离线';
  } finally {
    if (refreshHealthButton) refreshHealthButton.disabled = false;
  }
}

async function uploadFile(file) {
  if (!file) return;
  setState('uploading');
  const body = new FormData();
  body.append('file', file);
  try {
    const data = await getJson('/v1/documents', { method: 'POST', body });
    if (data.status !== 'accepted' || !data.doc_id) throw new Error(data.error || '文档解析失败');
    state.docIds.push(data.doc_id);
    state.documents.push(data);
    state.progress[data.doc_id] = { phase: 'queued', status: 'queued', progress: 0, user_message: '已排队，准备解析文档' };
    renderDocuments();
    loadDocumentProgress(data.doc_id);
    revealConversation();
    addMessage('system', '文档已加入会话', `${data.filename} 已解析，${data.page_count || 0} 页，${data.chunk_count || 0} 个证据块。`);
    setState('idle');
  } catch (error) {
    addMessage('system', '文档解析失败', error.message);
    setState('error');
  }
}

async function loadSampleDocument() {
  const sample = `# 示例公司年度报告\n\n## 经营数据\n\n示例公司 2024 年收入为人民币 120 百万元，2025 年收入为人民币 150 百万元。2025 年研发费用为人民币 18 百万元。\n\n| 年度 | 收入（百万元） | 研发费用（百万元） |\n| --- | ---: | ---: |\n| 2024 | 120 | 12 |\n| 2025 | 150 | 18 |`;
  const file = new File([sample], '示例公司-年度报告.md', { type: 'text/markdown' });
  await uploadFile(file);
}

async function submitQuery(queryOverride = '', retry = false, source = 'empty') {
  const input = source === 'active' ? activeQueryInput : queryInput;
  const selectedRoute = source === 'active' ? activeRouteSelect : routeSelect;
  const query = String(queryOverride || input?.value || '').trim();
  if (!query || state.controller) return;
  revealConversation();
  state.lastQuery = query;
  if (!retry) addMessage('user', '我', query);
  if (input) input.value = '';
  state.controller = new AbortController();
  setState('planning');
  setConnection('', 'ok');
  try {
    const route = selectedRoute?.value || 'auto';
    const body = {
      query,
      token_budget: 4000,
      thread_id: state.threadId,
      doc_ids: state.docIds,
      route,
    };
    const data = await getJson('/v1/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(body),
      signal: state.controller.signal,
    });
    state.threadId = data.thread_id || state.threadId;
    if (state.threadId) window.sessionStorage.setItem('fingraph-thread-id', state.threadId);
    if (sessionTitle) sessionTitle.textContent = state.lastQuery ? state.lastQuery.slice(0, 24) : '当前会话';
    state.lastResponse = data;
    updatePlanFromTrace(data.trace || []);
    const finalStatus = data.status === 'completed' ? 'completed' : data.status === 'needs_clarification' ? 'needs_clarification' : 'error';
    setState(finalStatus);
    addMessage('bot', finalStatus === 'needs_clarification' ? '需要补充信息' : '稽言', data.answer || '没有返回结果', data.citations || [], data);
    renderAudit(data);
    if (data.warnings?.length) addMessage('system', '运行提示', data.warnings.join('；'));
  } catch (error) {
    if (error.name === 'AbortError') {
      setState('idle', '已停止');
      return;
    }
    setState('error');
    setConnection('连接中断，点击重试', 'error');
    addMessage('system', '请求失败', error.message);
  } finally {
    state.controller = null;
    if (stopButton) stopButton.hidden = true;
  }
}

function bindDrawerControls() {
  document.querySelectorAll('[data-close-drawer]').forEach((node) => node.addEventListener('click', () => {
    const drawer = node.closest('.drawer');
    closeDrawer(drawer);
    if (drawer === sessionDrawer && sessionTitle) sessionTitle.setAttribute('aria-expanded', 'false');
  }));
  document.querySelectorAll('[data-open-audit]').forEach((node) => node.addEventListener('click', () => openDrawer(auditDrawer)));
  document.querySelectorAll('[data-close-audit]').forEach((node) => node.addEventListener('click', () => closeDrawer(auditDrawer)));
  document.querySelectorAll('[data-close-evidence]').forEach((node) => node.addEventListener('click', () => closeDrawer(evidenceDrawer)));
}

if (form) form.addEventListener('submit', (event) => {
  event.preventDefault();
  submitQuery('', false, 'empty');
});
if (activeForm) activeForm.addEventListener('submit', (event) => {
  event.preventDefault();
  submitQuery('', false, 'active');
});
if (stopButton) stopButton.addEventListener('click', () => state.controller?.abort());
if (attachButton) attachButton.addEventListener('click', () => fileInput?.click());
if (activeAttachButton) activeAttachButton.addEventListener('click', () => fileInput?.click());
if (fileInput) fileInput.addEventListener('change', async () => {
  const files = Array.from(fileInput.files || []);
  for (const file of files) await uploadFile(file);
  fileInput.value = '';
});
if (refreshHealthButton) refreshHealthButton.addEventListener('click', refreshHealth);

const refreshSuggestions = byId('refresh-suggestions') || byId('shuffle-suggestions');
if (refreshSuggestions) refreshSuggestions.addEventListener('click', () => {
  state.suggestionOffset += 3;
  renderSuggestions();
});
const sampleButton = byId('sample-document') || byId('sample-document-button');
if (sampleButton) sampleButton.addEventListener('click', loadSampleDocument);
const retryConnection = byId('retry-connection');
if (retryConnection) retryConnection.addEventListener('click', refreshHealth);
const auditToggle = byId('audit-toggle');
if (auditToggle) auditToggle.addEventListener('click', () => {
  if (!auditDrawer) return;
  if (auditDrawer.hidden) openDrawer(auditDrawer);
  else closeDrawer(auditDrawer);
  auditToggle.setAttribute('aria-expanded', String(!auditDrawer.hidden));
});
if (sessionTitle) sessionTitle.addEventListener('click', () => {
  if (!sessionDrawer) return;
  if (sessionDrawer.hidden) {
    openDrawer(sessionDrawer);
    sessionTitle.setAttribute('aria-expanded', 'true');
    loadSessionHistory(sessionSearchInput?.value || '');
  } else {
    closeDrawer(sessionDrawer);
    sessionTitle.setAttribute('aria-expanded', 'false');
  }
});
if (sessionSearchInput) {
  let searchTimer = null;
  sessionSearchInput.addEventListener('input', () => {
    window.clearTimeout(searchTimer);
    searchTimer = window.setTimeout(() => loadSessionHistory(sessionSearchInput.value.trim()), 220);
  });
}
if (messages) messages.addEventListener('click', (event) => {
  if (event.target instanceof HTMLElement && event.target.dataset.retry === 'true') submitQuery(state.lastQuery, true);
});
if (queryInput) queryInput.addEventListener('keydown', (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
    event.preventDefault();
    submitQuery();
  }
});
if (activeQueryInput) activeQueryInput.addEventListener('keydown', (event) => {
  if ((event.ctrlKey || event.metaKey) && event.key === 'Enter') {
    event.preventDefault();
    submitQuery('', false, 'active');
  }
});
document.addEventListener('keydown', handleDrawerKeyboard);

renderScenarios();
renderSuggestions();
renderDocuments();
renderRunPlan();
bindDrawerControls();
refreshHealth();
