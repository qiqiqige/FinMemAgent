/** FinMemAgent Frontend — Main Application Controller */

const API_BASE = '/api/v1';

// Global state
const AppState = {
  sessionId: null,
  currentAnswer: null,
  totalTokens: 0,
};

// Initialize
document.addEventListener('DOMContentLoaded', () => {
  initApp();
});

async function initApp() {
  // Create or load session
  await loadOrCreateSession();
  // Load session list
  await refreshSessionList();
  // Setup event listeners
  setupEventListeners();
}

async function loadOrCreateSession() {
  // Try loading last session from localStorage
  const lastSession = localStorage.getItem('finmem_last_session');
  if (lastSession) {
    try {
      const resp = await fetch(`${API_BASE}/session/${lastSession}`);
      if (resp.ok) {
        AppState.sessionId = lastSession;
        const data = await resp.json();
        updateSessionStats(data);
        return;
      }
    } catch (e) { /* create new */ }
  }

  // Create new session
  try {
    const resp = await fetch(`${API_BASE}/session`, { method: 'POST' });
    const data = await resp.json();
    AppState.sessionId = data.session_id;
    localStorage.setItem('finmem_last_session', AppState.sessionId);
  } catch (e) {
    console.error('Failed to create session:', e);
  }
}

function setupEventListeners() {
  // Send button
  document.getElementById('btn-send').addEventListener('click', sendMessage);
  // Enter to send (Ctrl+Enter for newline)
  document.getElementById('chat-input').addEventListener('keydown', (e) => {
    if (e.key === 'Enter' && !e.ctrlKey && !e.shiftKey) {
      e.preventDefault();
      sendMessage();
    }
  });
  // New session button
  document.getElementById('btn-new-session').addEventListener('click', async () => {
    AppState.sessionId = null;
    localStorage.removeItem('finmem_last_session');
    await loadOrCreateSession();
    await refreshSessionList();
    clearChat();
  });
}

async function sendMessage() {
  const input = document.getElementById('chat-input');
  const text = input.value.trim();
  if (!text) return;

  // Show user message
  appendMessage('user', text);
  input.value = '';

  // Show thinking indicator
  const thinkingId = appendThinking();

  try {
    const resp = await fetch(`${API_BASE}/chat`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        session_id: AppState.sessionId,
        question: text,
      }),
    });

    removeThinking(thinkingId);

    if (!resp.ok) {
      const err = await resp.json();
      appendMessage('assistant', `❌ 错误: ${err.detail || '请求失败'}`, null);
      return;
    }

    const data = await resp.json();
    AppState.currentAnswer = data;
    AppState.totalTokens += data.total_tokens || 0;

    // Show assistant response
    appendMessage('assistant', '', data);

    // Update panels
    updateDetailsPanel(data);
    updateTokenMeter();

  } catch (e) {
    removeThinking(thinkingId);
    appendMessage('assistant', `❌ 网络错误: ${e.message}`, null);
  }
}

function askExample(question) {
  document.getElementById('chat-input').value = question;
  sendMessage();
}

function appendMessage(role, text, data) {
  const container = document.getElementById('chat-messages');

  // Hide welcome message
  const welcome = container.querySelector('.welcome-message');
  if (welcome) welcome.style.display = 'none';

  const div = document.createElement('div');
  div.className = `message ${role}`;

  const bubble = document.createElement('div');
  bubble.className = 'bubble';

  if (role === 'assistant' && data) {
    // Confidence badge
    const conf = data.confidence || 0;
    const confClass = conf >= 0.7 ? 'conf-high' : conf >= 0.5 ? 'conf-mid' : 'conf-low';
    bubble.innerHTML = `
      <div class="answer-highlight">答案: ${data.answer}</div>
      <span class="confidence-badge ${confClass}">置信度 ${(conf * 100).toFixed(0)}%</span>
      <span style="font-size:12px;color:#666;margin-left:8px">模式: ${data.mode}</span>
      ${data.reasoning_chain ? `<div class="reasoning">${escapeHtml(data.reasoning_chain.substring(0, 600))}${data.reasoning_chain.length > 600 ? '...' : ''}</div>` : ''}
    `;
  } else {
    bubble.textContent = text;
  }

  div.appendChild(bubble);
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
}

function appendThinking() {
  const container = document.getElementById('chat-messages');
  const div = document.createElement('div');
  div.className = 'message assistant thinking';
  div.id = 'thinking-msg';
  const bubble = document.createElement('div');
  bubble.className = 'bubble';
  bubble.textContent = '🤔 思考中...';
  div.appendChild(bubble);
  container.appendChild(div);
  container.scrollTop = container.scrollHeight;
  return 'thinking-msg';
}

function removeThinking(id) {
  const el = document.getElementById(id);
  if (el) el.remove();
}

function clearChat() {
  const container = document.getElementById('chat-messages');
  container.innerHTML = `
    <div class="welcome-message">
      <h2>欢迎使用 FinMemAgent</h2>
      <p>基于五层记忆管理和思维链推理的金融长文本问答系统</p>
      <div class="quick-actions">
        <button class="btn btn-outline" onclick="askExample('2025年公司营业收入相比2024年变化如何？')">📊 财报分析</button>
        <button class="btn btn-outline" onclick="askExample('分红保险的红利分配来源包括哪些？')">🏦 保险条款</button>
        <button class="btn btn-outline" onclick="askExample('借款人哪些情形构成贷款违约？')">📝 合同审查</button>
      </div>
    </div>
  `;
}

function escapeHtml(text) {
  if (!text) return '';
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}
