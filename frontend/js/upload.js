/** FinMemAgent Frontend — PDF Upload */

document.addEventListener('DOMContentLoaded', () => {
  setTimeout(setupUpload, 100);
});

function setupUpload() {
  const zone = document.getElementById('upload-zone');
  const input = document.getElementById('file-input');
  const status = document.getElementById('upload-status');

  if (!zone) return;

  zone.addEventListener('click', () => input.click());

  zone.addEventListener('dragover', (e) => { e.preventDefault(); zone.style.borderColor = '#1a73e8'; });
  zone.addEventListener('dragleave', () => { zone.style.borderColor = ''; });
  zone.addEventListener('drop', (e) => {
    e.preventDefault();
    zone.style.borderColor = '';
    handleFiles(e.dataTransfer.files);
  });

  input.addEventListener('change', () => handleFiles(input.files));
}

async function handleFiles(files) {
  const status = document.getElementById('upload-status');
  for (const file of files) {
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      status.innerHTML += `<div style="color:var(--danger);font-size:12px">❌ ${file.name} — 仅支持PDF</div>`;
      continue;
    }

    const formData = new FormData();
    formData.append('file', file);

    try {
      const resp = await fetch(`${API_BASE}/upload/pdf`, {
        method: 'POST',
        body: formData,
      });
      const data = await resp.json();
      status.innerHTML += `<div style="color:var(--success);font-size:12px">✅ ${data.doc_id} — ${data.chunks_count} 页 (${data.domain})</div>`;
    } catch (e) {
      status.innerHTML += `<div style="color:var(--danger);font-size:12px">❌ ${file.name} — 上传失败</div>`;
    }
  }
}
