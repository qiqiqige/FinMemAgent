/** FinMemAgent Frontend — Session Management */

async function refreshSessionList() {
  try {
    const resp = await fetch(`${API_BASE}/sessions`);
    const data = await resp.json();
    renderSessionList(data.sessions || []);
  } catch (e) {
    console.error('Failed to load sessions:', e);
  }
}

function renderSessionList(sessions) {
  const container = document.getElementById('session-list');
  if (!sessions.length) {
    container.innerHTML = '<p style="font-size:12px;color:#64748b">暂无会话</p>';
    return;
  }

  container.innerHTML = sessions.map(s => `
    <div class="session-item ${s.session_id === AppState.sessionId ? 'active' : ''}"
         onclick="switchSession('${s.session_id}')">
      <div class="sess-name">${escapeHtml(s.name || s.session_id)}</div>
      <div class="sess-meta">${s.questions_answered || 0} 题 · ${((s.token_usage || {}).total || 0).toLocaleString()} tokens</div>
    </div>
  `).join('');
}

async function switchSession(sessionId) {
  AppState.sessionId = sessionId;
  localStorage.setItem('finmem_last_session', sessionId);

  try {
    const resp = await fetch(`${API_BASE}/session/${sessionId}`);
    const data = await resp.json();
    updateSessionStats(data);

    // Reload conversation history
    const container = document.getElementById('chat-messages');
    const conversations = data.conversations || [];
    if (conversations.length) {
      container.innerHTML = '';
      conversations.forEach(c => {
        appendMessage('user', c.question);
        appendMessage('assistant', '', {
          answer: c.answer,
          confidence: c.confidence,
          mode: c.mode,
          reasoning_chain: c.reasoning_chain,
        });
      });
    } else {
      clearChat();
    }
  } catch (e) {
    console.error('Failed to switch session:', e);
  }

  await refreshSessionList();
}
