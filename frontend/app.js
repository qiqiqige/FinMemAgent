const API = window.FINGRAPH_API || 'http://localhost:18000';
const form = document.querySelector('#chat-form');
const queryInput = document.querySelector('#query');
const messages = document.querySelector('#messages');
const trace = document.querySelector('#trace');
const status = document.querySelector('#status');
const fileInput = document.querySelector('#file-input');
const fileList = document.querySelector('#file-list');
const submitButton = document.querySelector('#submit-button');
const refreshHealthButton = document.querySelector('#refresh-health');
const backendState = document.querySelector('#backend-state');
const modelState = document.querySelector('#model-state');
const infraState = document.querySelector('#infra-state');
const agentState = document.querySelector('#agent-state');
let threadId = null;
const docIds = [];

async function getJson(path, options = {}) {
  const response = await fetch(`${API}${path}`, { ...options, headers: { ...(options.headers || {}) } });
  const data = await response.json().catch(() => ({}));
  if (!response.ok) throw new Error(data.detail || `HTTP ${response.status}`);
  return data;
}

function setServiceState(node, label, ok) {
  node.textContent = label;
  node.className = ok ? 'ok' : 'warn';
}

async function refreshHealth() {
  refreshHealthButton.disabled = true;
  try {
    const [backend, model, infra, manifest] = await Promise.all([
      getJson('/health'), getJson('/v1/model/health'), getJson('/v1/infra/health'), getJson('/v1/agents/manifest'),
    ]);
    setServiceState(backendState, backend.status === 'ok' ? '在线' : '异常', backend.status === 'ok');
    setServiceState(modelState, model.status === 'ok' ? `${model.model || '模型'} 在线` : '不可用', model.status === 'ok');
    setServiceState(infraState, infra.status === 'configured' ? '已配置' : '检查中', infra.status === 'configured');
    setServiceState(agentState, `${(manifest.agents || []).length} 个角色`, true);
  } catch (error) {
    [backendState, modelState, infraState, agentState].forEach((node) => setServiceState(node, '不可达', false));
  } finally { refreshHealthButton.disabled = false; }
}

function addMessage(kind, title, text, citations = []) {
  const node = document.createElement('div');
  node.className = `message ${kind}`;
  node.innerHTML = `<b>${title}</b><p></p>`;
  node.querySelector('p').textContent = text;
  citations.forEach((citation) => {
    const cite = document.createElement('div');
    cite.className = 'citation';
    const score = typeof citation.support_score === 'number' ? ` · 支持度 ${(citation.support_score * 100).toFixed(0)}%` : '';
    cite.textContent = `${citation.doc_id || 'document'}${citation.page ? ` · p.${citation.page}` : ''}${citation.table_id ? ` · ${citation.table_id}` : ''}${score} ${citation.quote || ''}`;
    node.appendChild(cite);
  });
  messages.appendChild(node);
  messages.scrollTop = messages.scrollHeight;
}

function renderTrace(items) {
  trace.innerHTML = '';
  if (!items.length) { trace.innerHTML = '<div class="empty">没有轨迹</div>'; return; }
  items.forEach((item) => {
    const row = document.createElement('div');
    row.className = 'trace-item';
    row.innerHTML = `<b>${item.stage || 'node'}</b><small></small>`;
    row.querySelector('small').textContent = item.detail || JSON.stringify(item);
    trace.appendChild(row);
  });
}

form.addEventListener('submit', async (event) => {
  event.preventDefault();
  const query = queryInput.value.trim();
  if (!query) return;
  addMessage('user', '我', query);
  queryInput.value = '';
  status.textContent = '运行中…';
  try {
    submitButton.disabled = true;
    const data = await getJson('/v1/chat', { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({query, token_budget: 4000, thread_id: threadId, doc_ids: docIds}) });
    threadId = data.thread_id || threadId;
    addMessage('bot', '稽言', data.answer || '没有返回结果', data.citations || []);
    renderTrace(data.trace || []);
    const compression = data.compression_stats?.compression_ratio;
    const ratio = typeof compression === 'number' ? ` · 压缩 ${(compression * 100).toFixed(0)}%` : '';
    status.textContent = `${data.status} · ${data.token_used || 0}/${data.token_budget || 0} tokens${ratio}`;
    if (data.warnings?.length) addMessage('system', '运行提示', data.warnings.join('；'));
  } catch (error) {
    addMessage('bot', '系统', `请求失败：${error.message}`);
    status.textContent = '连接失败';
  } finally { submitButton.disabled = false; }
});

fileInput.addEventListener('change', async () => {
  const file = fileInput.files[0];
  if (!file) return;
  const row = document.createElement('div'); row.className = 'file'; row.innerHTML = `<span>${file.name}</span><small>上传中</small>`; fileList.querySelector('.empty')?.remove(); fileList.appendChild(row);
  const body = new FormData(); body.append('file', file);
  try { const data = await getJson('/v1/documents', {method:'POST', body}); if (data.doc_id) docIds.push(data.doc_id); row.querySelector('small').textContent = `${data.status || 'accepted'} · ${data.chunk_count || 0} chunks`; }
  catch (error) { row.querySelector('small').textContent = `失败：${error.message}`; }
});

refreshHealthButton.addEventListener('click', refreshHealth);
refreshHealth();
