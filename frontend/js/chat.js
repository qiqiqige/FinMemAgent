/** FinMemAgent Frontend — Chat helpers and keyboard shortcuts */

// Ctrl+Enter to send
document.addEventListener('keydown', (e) => {
  if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
    e.preventDefault();
    if (typeof sendMessage === 'function') sendMessage();
  }
});
