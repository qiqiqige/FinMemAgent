const API = window.FINGRAPH_API || 'http://localhost:8000';
const form = document.querySelector('#chat-form');
const queryInput = document.querySelector('#query');
const messages = document.querySelector('#messages');
const trace = document.querySelector('#trace');
const status = document.querySelector('#status');
const fileInput = document.querySelector('#file-input');
const fileList = document.querySelector('#file-list');

function addMessage(kind, title, text, citations = []) {
  const node = document.createElement('div');
  node.className = `message ${kind}`;
  node.innerHTML = `<b>${title}</b><p></p>`;
  node.querySelector('p').textContent = text;
  citations.forEach((citation) => {
    const cite = document.createElement('div');
    cite.className = 'citation';
    cite.textContent = `${citation.doc_id || 'document'}${citation.page ? ` · p.${citation.page}` : ''} ${citation.quote || ''}`;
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
    const response = await fetch(`${API}/v1/chat`, { method: 'POST', headers: {'Content-Type':'application/json'}, body: JSON.stringify({query, token_budget: 4000}) });
    const data = await response.json();
    addMessage('bot', '稽言', data.answer || '没有返回结果', data.citations || []);
    renderTrace(data.trace || []);
    status.textContent = `${data.status} · ${data.token_used || 0} tokens`;
  } catch (error) {
    addMessage('bot', '系统', '后端未连接。请先运行 uvicorn backend.app.main:app --reload。');
    status.textContent = '连接失败';
  }
});

fileInput.addEventListener('change', async () => {
  const file = fileInput.files[0];
  if (!file) return;
  const row = document.createElement('div'); row.className = 'file'; row.innerHTML = `<span>${file.name}</span><small>上传中</small>`; fileList.querySelector('.empty')?.remove(); fileList.appendChild(row);
  const body = new FormData(); body.append('file', file);
  try { const response = await fetch(`${API}/v1/documents`, {method:'POST', body}); const data = await response.json(); row.querySelector('small').textContent = data.status || 'accepted'; }
  catch { row.querySelector('small').textContent = '待后端'; }
});
