const ARZEN_TOKEN = document.querySelector('meta[name="arzen-token"]')?.getAttribute('content') || '';

const state = {
  tabId: (crypto.randomUUID ? crypto.randomUUID() : String(Math.random()).slice(2)),
  conversationId: null,
  currentDir: '.',
  currentFile: null,
  currentFileTruncated: false,
  attachments: [],
  lastSeoReport: null,
  abortController: null,
};

const $ = (id) => document.getElementById(id);

function esc(s) {
  return String(s ?? '')
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#39;');
}

function safeJsonParse(str, fallback = null) {
  if (!str) return fallback;
  try {
    return JSON.parse(str);
  } catch {
    return fallback;
  }
}

function renderMarkdown(text) {
  const codeBlocks = [];
  let safe = String(text || '').replace(/```([a-zA-Z0-9_-]*)\n([\s\S]*?)```/g, (_, lang, code) => {
    const idx = codeBlocks.length;
    codeBlocks.push(`<div class="code-block"><button class="copy-code-btn" type="button" data-label="Copy" aria-label="Copy code"></button><pre><code>${esc(code)}</code></pre></div>`);
    return `\uE000CB_${idx}\uE001`;
  });

  safe = esc(safe)
    .replace(/`([^`\n]+)`/g, '<code>$1</code>')
    .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>')
    .replace(/^### (.+)$/gm, '<h3>$1</h3>')
    .replace(/^## (.+)$/gm, '<h2>$1</h2>')
    .replace(/\n/g, '<br />');

  return safe.replace(/\uE000CB_(\d+)\uE001/g, (_, idx) => codeBlocks[Number(idx)] || '');
}

function focusChatInput() {
  const el = $('chatInput');
  if (el && $('tab-chat')?.classList.contains('active')) {
    el.focus({ preventScroll: true });
  }
}

async function api(url, opts = {}) {
  const res = await fetch(url, {
    ...opts,
    headers: {
      'Content-Type': 'application/json',
      'X-Arzen-Token': ARZEN_TOKEN,
      ...(opts.headers || {}),
    },
  });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.error || `HTTP ${res.status}`);
  return data;
}

function sendPing() {
  fetch('/api/client/ping', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Arzen-Token': ARZEN_TOKEN },
    body: JSON.stringify({ tabId: state.tabId }),
    keepalive: true,
  }).catch(() => {});
}

function sendBye() {
  const payload = JSON.stringify({ tabId: state.tabId });
  const url = `/api/client/bye?token=${encodeURIComponent(ARZEN_TOKEN)}`;
  if (navigator.sendBeacon) {
    navigator.sendBeacon(url, new Blob([payload], { type: 'application/json' }));
  } else {
    fetch(url, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Arzen-Token': ARZEN_TOKEN },
      body: payload,
      keepalive: true,
    }).catch(() => {});
  }
}

window.addEventListener('pagehide', sendBye);
window.addEventListener('beforeunload', sendBye);

function switchTab(tabName) {
  document.querySelectorAll('.tab').forEach((b) => b.classList.toggle('active', b.dataset.tab === tabName));
  document.querySelectorAll('.panel').forEach((p) => p.classList.toggle('active', p.id === `tab-${tabName}`));
  if (tabName === 'chat') focusChatInput();
}

document.querySelectorAll('.tab').forEach((btn) => {
  btn.addEventListener('click', () => switchTab(btn.dataset.tab));
});

async function refreshTelemetry(forceGpu = false) {
  try {
    const t = await api(`/api/system${forceGpu ? '?gpu=1' : ''}`);
    if (t.gpu) {
      const usedGB = (t.gpu.vramUsedMiB / 1024).toFixed(1);
      const totalGB = (t.gpu.vramTotalMiB / 1024).toFixed(1);
      const loaded = t.loadedModels.length ? ` · ${t.loadedModels[0].name}` : '';
      $('gpuStat').textContent = `RTX 3050 · ${usedGB}/${totalGB} GB · ${t.gpu.tempC}°C${loaded}`;
    } else {
      $('gpuStat').textContent = t.ollamaOnline ? 'Ollama Ready' : 'Ollama Starting...';
    }
    $('ramStat').textContent = `RAM ${t.ram.usedGB}/${t.ram.totalGB} GB`;
    return t;
  } catch {
    $('gpuStat').textContent = 'Telemetry offline';
    return null;
  }
}

async function loadInitial() {
  // Send heartbeat immediately before awaiting Ollama/models so reload grace never expires
  sendPing();
  setInterval(sendPing, 2000);
  focusChatInput();

  try {
    const [settings, agentsData, modelsData] = await Promise.all([
      api('/api/settings'),
      api('/api/agents'),
      api('/api/models').catch(() => ({ models: [] })),
    ]);

    $('workspaceInput').value = settings.workspaceRoot;
    $('workspaceInput').title = settings.workspaceRoot;
    $('thinkToggle').checked = settings.thinkMode === 'true';
    $('toolsToggle').checked = settings.toolsEnabled === 'true';

    const agentSel = $('agentSelect');
    agentSel.innerHTML = agentsData.agents
      .map((a) => `<option value="${esc(a.id)}">${esc(a.name)} (${esc(a.source)})</option>`)
      .join('');

    if (modelsData.models?.length) {
      const modelSel = $('modelSelect');
      const preferred = ['qwen3.5:4b', 'qwen2.5:7b'];
      const names = new Set(modelsData.models.map((m) => m.name));
      const opts = [];
      if (names.has('qwen3.5:4b')) opts.push(`<option value="qwen3.5:4b">Fast · qwen3.5:4b</option>`);
      if (names.has('qwen2.5:7b')) opts.push(`<option value="qwen2.5:7b">Heavy · qwen2.5:7b</option>`);
      for (const m of modelsData.models) {
        if (!preferred.includes(m.name) && !m.name.includes('30b') && !m.name.includes('67b')) {
          opts.push(`<option value="${esc(m.name)}">${esc(m.name)} (${m.sizeGB} GB)</option>`);
        }
      }
      if (opts.length) modelSel.innerHTML = opts.join('');
      modelSel.value = settings.defaultModel;
    }
  } catch (err) {
    console.error('Init config error:', err);
  }

  await Promise.allSettled([loadConversations(), loadFiles('.'), searchMemories(''), refreshTelemetry(true)]);
  setInterval(() => refreshTelemetry(false), 15000);
  focusChatInput();
}

async function loadConversations() {
  try {
    const { conversations } = await api('/api/conversations');
    const list = $('chatList');
    list.innerHTML = conversations
      .map(
        (c) => `
        <div class="chat-item ${c.id === state.conversationId ? 'active' : ''}" data-id="${esc(c.id)}">
          <span class="chat-item-title">${esc(c.title)}</span>
          <button class="chat-del" data-del="${esc(c.id)}" title="Delete">✕</button>
        </div>`,
      )
      .join('');

    list.querySelectorAll('.chat-item').forEach((el) => {
      el.addEventListener('click', (e) => {
        if (e.target.dataset.del) return;
        openConversation(el.dataset.id);
      });
    });

    list.querySelectorAll('.chat-del').forEach((btn) => {
      btn.addEventListener('click', async (e) => {
        e.stopPropagation();
        const id = btn.dataset.del;
        try {
          await api(`/api/conversations/${encodeURIComponent(id)}`, { method: 'DELETE' });
          if (state.conversationId === id) startNewChat();
          await loadConversations();
        } catch (err) {
          alert(err.message);
        }
      });
    });
  } catch {}
}

function startNewChat() {
  state.abortController?.abort();
  state.conversationId = null;
  $('messages').innerHTML = `
    <div class="empty-hero">
      <img class="hero-logo" src="/zenstro-logo.png" alt="ZENSTRO" />
      <div class="hero-kicker">ZENSTRO LOCAL WORKSPACE · ECC ENABLED</div>
      <h1>Arzen</h1>
      <p>Private local execution on RTX 3050 — chat, code workspace, and technical SEO.</p>
      <div class="quick-actions">
        <button class="action-card chip" data-prompt="List the folders in my active workspace.">
          <span class="action-title">Workspace Files</span>
          <span class="action-desc">Browse &amp; search local code</span>
        </button>
        <button class="action-card chip" data-prompt="Run an SEO audit on https://zenstro.in and summarize top fixes.">
          <span class="action-title">Site Audit</span>
          <span class="action-desc">Technical HTML &amp; meta check</span>
        </button>
        <button class="action-card chip" data-prompt="Write a clean TypeScript API rate limiter.">
          <span class="action-title">Code Assist</span>
          <span class="action-desc">Fast local code generation</span>
        </button>
      </div>
    </div>`;
  bindQuickPrompts();
  loadConversations();
  focusChatInput();
}

function appendMessageElement({ role, content, thinking, toolCalls, metrics, images }) {
  const hero = $('messages').querySelector('.empty-hero');
  if (hero) hero.remove();

  const div = document.createElement('div');
  div.className = `msg ${role}`;
  const metricsTxt = metrics?.tokPerSec ? `${metrics.tokPerSec} tok/s · ${metrics.evalCount} tok` : '';

  div.innerHTML = `
    <div class="msg-header">
      <span class="msg-author">${role === 'user' ? 'You' : 'Arzen'}</span>
      <span class="msg-metrics">${esc(metricsTxt)}</span>
    </div>
    <div class="tool-badges"></div>
    <div class="msg-images"></div>
    <details class="thinking-box ${thinking ? '' : 'hidden'}">
      <summary class="thinking-summary">Thinking (click to view)</summary>
      <div class="thinking-content">${esc(thinking || '')}</div>
    </details>
    <div class="msg-body">${role === 'user' ? esc(content).replace(/\n/g, '<br />') : renderMarkdown(content)}</div>
  `;

  const imgBox = div.querySelector('.msg-images');
  if (Array.isArray(images)) {
    for (const item of images) {
      if (typeof item?.dataUrl === 'string' && item.dataUrl.startsWith('data:image/')) {
        const img = document.createElement('img');
        img.className = 'msg-img-thumb';
        img.src = item.dataUrl;
        img.alt = item.name || 'Attached image';
        imgBox.appendChild(img);
      }
    }
  }

  const badgeBox = div.querySelector('.tool-badges');
  if (Array.isArray(toolCalls)) {
    for (const tc of toolCalls) {
      const b = document.createElement('span');
      b.className = `tool-badge ${tc.ok === false ? 'err' : ''}`;
      b.textContent = `tool: ${tc.name}`;
      badgeBox.appendChild(b);
    }
  }

  $('messages').appendChild(div);
  wireCopyButtons(div);
  $('messages').scrollTop = $('messages').scrollHeight;
  return div;
}

function wireCopyButtons(container) {
  container.querySelectorAll('.copy-code-btn').forEach((btn) => {
    btn.onclick = () => {
      const code = btn.nextElementSibling?.querySelector('code')?.textContent || '';
      navigator.clipboard.writeText(code).catch(() => {});
      btn.dataset.label = 'Copied';
      setTimeout(() => { btn.dataset.label = 'Copy'; }, 1200);
    };
  });
}

async function openConversation(id) {
  state.abortController?.abort();
  state.conversationId = id;
  try {
    const { messages } = await api(`/api/conversations/${encodeURIComponent(id)}/messages`);
    $('messages').innerHTML = '';
    for (const m of messages) {
      appendMessageElement({
        role: m.role,
        content: m.content,
        thinking: m.thinking,
        toolCalls: safeJsonParse(m.tool_calls_json, null),
        metrics: safeJsonParse(m.metrics_json, null),
        images: safeJsonParse(m.images_json, null),
      });
    }
    await loadConversations();
  } catch (err) {
    alert(err.message);
  }
  focusChatInput();
}

function readImageFileAsAttachment(file) {
  if (!file || !String(file.type || '').startsWith('image/')) return;
  const currentImgs = state.attachments.filter((a) => a.type === 'image');
  if (currentImgs.length >= 3) {
    alert('Maximum 3 images can be attached per message.');
    return;
  }

  const reader = new FileReader();
  reader.onload = () => {
    const rawUrl = String(reader.result || '');
    const img = new Image();
    img.onload = () => {
      const maxEdge = 1280;
      let w = img.width || 1;
      let h = img.height || 1;
      if (Math.max(w, h) > maxEdge) {
        const scale = maxEdge / Math.max(w, h);
        w = Math.max(1, Math.round(w * scale));
        h = Math.max(1, Math.round(h * scale));
      }
      const canvas = document.createElement('canvas');
      canvas.width = w;
      canvas.height = h;
      const ctx = canvas.getContext('2d');
      ctx.drawImage(img, 0, 0, w, h);

      const usePng = file.type === 'image/png' && w * h <= 800000;
      const outMime = usePng ? 'image/png' : 'image/jpeg';
      const outUrl = usePng ? canvas.toDataURL('image/png') : canvas.toDataURL('image/jpeg', 0.88);
      const comma = outUrl.indexOf(',');
      const base64 = comma !== -1 ? outUrl.slice(comma + 1) : '';
      if (!base64) return;
      state.attachments.push({
        type: 'image',
        name: file.name || `pasted-image-${currentImgs.length + 1}.${usePng ? 'png' : 'jpg'}`,
        mimeType: outMime,
        dataUrl: outUrl,
        base64,
      });
      renderAttachments();
      focusChatInput();
    };
    img.src = rawUrl;
  };
  reader.readAsDataURL(file);
}

function renderAttachments() {
  const bar = $('attachmentBar');
  if (!state.attachments.length) {
    bar.classList.add('hidden');
    bar.innerHTML = '';
    return;
  }
  bar.classList.remove('hidden');
  bar.innerHTML = '';
  state.attachments.forEach((a, idx) => {
    const pill = document.createElement('span');
    pill.className = 'att-pill';
    if (a.type === 'image' && typeof a.dataUrl === 'string' && a.dataUrl.startsWith('data:image/')) {
      const thumb = document.createElement('img');
      thumb.className = 'att-thumb';
      thumb.src = a.dataUrl;
      thumb.alt = a.name || 'image';
      pill.appendChild(thumb);
      const label = document.createElement('span');
      label.textContent = a.name || `image-${idx + 1}`;
      pill.appendChild(label);
    } else {
      const label = document.createElement('span');
      label.textContent = `@${a.path}`;
      pill.appendChild(label);
    }
    const del = document.createElement('button');
    del.type = 'button';
    del.textContent = '✕';
    del.onclick = () => {
      state.attachments.splice(idx, 1);
      renderAttachments();
    };
    pill.appendChild(del);
    bar.appendChild(pill);
  });
}

async function sendMessage(text) {
  const prompt = String(text || '').trim();
  const images = state.attachments.filter((a) => a.type === 'image');
  if ((!prompt && images.length === 0) || state.abortController) return;

  switchTab('chat');
  appendMessageElement({ role: 'user', content: prompt || '[Image]', images });
  const assistantEl = appendMessageElement({ role: 'assistant', content: '' });
  const bodyEl = assistantEl.querySelector('.msg-body');
  const authorEl = assistantEl.querySelector('.msg-author');
  const thinkBox = assistantEl.querySelector('.thinking-box');
  const thinkSummary = assistantEl.querySelector('.thinking-summary');
  const thinkContent = assistantEl.querySelector('.thinking-content');
  const badgeEl = assistantEl.querySelector('.tool-badges');
  const metricsEl = assistantEl.querySelector('.msg-metrics');
  const msgScroller = $('messages');

  bodyEl.innerHTML = '<span class="muted-inline">Generating...</span>';

  const ac = new AbortController();
  state.abortController = ac;
  $('sendBtn').disabled = true;
  $('stopBtn').classList.remove('hidden');

  let contentBuf = '';
  let thinkingBuf = '';
  let dirtyBody = false;
  let dirtyThink = false;
  let rafId = null;

  const flushUi = () => {
    rafId = null;
    const nearBottom = msgScroller.scrollHeight - msgScroller.scrollTop - msgScroller.clientHeight < 140;
    if (dirtyThink) {
      thinkBox.classList.remove('hidden');
      thinkSummary.textContent = contentBuf ? 'Thinking (click to view)' : 'Thinking... (click to view)';
      thinkContent.textContent = thinkingBuf;
      dirtyThink = false;
    }
    if (dirtyBody) {
      bodyEl.innerHTML = renderMarkdown(contentBuf);
      dirtyBody = false;
    }
    if (nearBottom) {
      msgScroller.scrollTop = msgScroller.scrollHeight;
    }
  };

  const scheduleFlush = () => {
    if (!rafId) rafId = requestAnimationFrame(flushUi);
  };

  try {
    const res = await fetch('/api/chat', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-Arzen-Token': ARZEN_TOKEN },
      signal: ac.signal,
      body: JSON.stringify({
        conversationId: state.conversationId,
        message: prompt,
        model: $('modelSelect').value,
        agentId: $('agentSelect').value,
        think: $('thinkToggle').checked,
        toolsEnabled: $('toolsToggle').checked,
        attachments: state.attachments,
      }),
    });

    if (!res.ok) {
      const errJson = await res.json().catch(() => ({}));
      throw new Error(errJson.error || `HTTP ${res.status}`);
    }

    state.attachments = [];
    renderAttachments();

    const reader = res.body.getReader();
    const decoder = new TextDecoder();
    let sseBuf = '';
    let eventName = 'message';

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;
      sseBuf += decoder.decode(value, { stream: true });
      const lines = sseBuf.split('\n');
      sseBuf = lines.pop() ?? '';

      for (const rawLine of lines) {
        const line = rawLine.trimEnd();
        if (!line) continue;
        if (line.startsWith('event:')) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith('data:')) {
          const payload = safeJsonParse(line.slice(5).trim(), {});
          if (eventName === 'meta') {
            state.conversationId = payload.conversationId;
            if (authorEl) {
              const parts = [];
              if (payload.routedAgent && payload.routedAgent !== 'arzen-core') parts.push(`ECC: ${payload.routedAgent}`);
              if (payload.seoPaired && payload.routedAgent !== 'zenstro-seo') parts.push('OpenSEO');
              if (parts.length) authorEl.textContent = `Arzen · ${parts.join(' + ')}`;
            }
          } else if (eventName === 'thinking') {
            thinkingBuf += payload.token || '';
            dirtyThink = true;
            scheduleFlush();
          } else if (eventName === 'token') {
            contentBuf += payload.token || '';
            dirtyBody = true;
            scheduleFlush();
          } else if (eventName === 'tool_start') {
            const b = document.createElement('span');
            b.className = 'tool-badge';
            b.textContent = `running: ${payload.name}...`;
            badgeEl.appendChild(b);
          } else if (eventName === 'tool_result') {
            const last = badgeEl.lastElementChild;
            if (last) {
              last.className = `tool-badge ${payload.ok ? '' : 'err'}`;
              last.textContent = `${payload.ok ? '✓' : '✕'} ${payload.name}`;
            }
          } else if (eventName === 'done') {
            if (rafId) cancelAnimationFrame(rafId);
            flushUi();
            if (!contentBuf) {
              bodyEl.innerHTML = '<span class="muted-inline">(Done)</span>';
            }
            if (thinkingBuf) thinkSummary.textContent = 'Thought process (click to view)';
            if (payload.metrics?.tokPerSec) {
              metricsEl.textContent = `${payload.metrics.tokPerSec} tok/s · ${payload.metrics.evalCount} tok`;
            }
            wireCopyButtons(assistantEl);
            loadConversations();
            refreshTelemetry(true);
          } else if (eventName === 'error') {
            bodyEl.innerHTML = `<span class="sev-critical">Error: ${esc(payload.error)}</span>`;
          }
        }
      }
    }
  } catch (err) {
    if (err.name === 'AbortError') {
      if (!contentBuf) bodyEl.innerHTML = '<span class="muted-inline">(Stopped)</span>';
    } else {
      bodyEl.innerHTML = `<span class="sev-critical">Error: ${esc(err.message)}</span>`;
    }
  } finally {
    if (rafId) cancelAnimationFrame(rafId);
    state.abortController = null;
    $('sendBtn').disabled = false;
    $('stopBtn').classList.add('hidden');
    focusChatInput();
  }
}

document.addEventListener('keydown', (e) => {
  if (!$('tab-chat')?.classList.contains('active')) return;
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const activeTag = document.activeElement?.tagName;
  if (activeTag === 'INPUT' || activeTag === 'TEXTAREA' || activeTag === 'SELECT') return;
  if (e.key.length === 1 || e.key === 'Backspace') {
    focusChatInput();
  }
});

$('chatForm').addEventListener('submit', (e) => {
  e.preventDefault();
  const txt = $('chatInput').value;
  $('chatInput').value = '';
  sendMessage(txt);
});

$('chatInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter' && !e.shiftKey) {
    e.preventDefault();
    $('chatForm').requestSubmit();
  }
});

document.addEventListener('paste', (e) => {
  if (!$('tab-chat')?.classList.contains('active')) return;
  const activeTag = document.activeElement?.tagName;
  if (activeTag === 'INPUT' && document.activeElement?.id !== 'chatInput') return;
  const items = Array.from(e.clipboardData?.items || []);
  const imgItems = items.filter((it) => it.kind === 'file' && String(it.type || '').startsWith('image/'));
  if (!imgItems.length) return;
  e.preventDefault();
  for (const it of imgItems) {
    const f = it.getAsFile();
    if (f) readImageFileAsAttachment(f);
  }
});

$('attachImgBtn').addEventListener('click', () => $('imageUploadInput').click());
$('imageUploadInput').addEventListener('change', (e) => {
  for (const f of Array.from(e.target.files || [])) {
    readImageFileAsAttachment(f);
  }
  e.target.value = '';
});

$('stopBtn').addEventListener('click', () => state.abortController?.abort());
$('newChatBtn').addEventListener('click', startNewChat);

function bindQuickPrompts() {
  document.querySelectorAll('.chip').forEach((c) => {
    c.onclick = () => sendMessage(c.dataset.prompt);
  });
}
bindQuickPrompts();

function resetFileEditor() {
  state.currentFile = null;
  state.currentFileTruncated = false;
  $('currentFilePath').textContent = 'Select a file';
  $('fileEditor').value = '';
  $('fileEditor').readOnly = false;
  $('attachFileBtn').disabled = true;
  $('saveFileBtn').disabled = true;
}

$('saveWorkspaceBtn').addEventListener('click', async () => {
  try {
    const out = await api('/api/settings', {
      method: 'POST',
      body: JSON.stringify({ workspaceRoot: $('workspaceInput').value }),
    });
    $('workspaceInput').value = out.workspaceRoot;
    $('workspaceInput').title = out.workspaceRoot;
    resetFileEditor();
    await loadFiles('.');
  } catch (err) {
    alert(err.message);
  }
});

$('modelSelect').addEventListener('change', () => {
  api('/api/settings', { method: 'POST', body: JSON.stringify({ defaultModel: $('modelSelect').value }) }).catch(() => {});
});
$('toolsToggle').addEventListener('change', () => {
  api('/api/settings', { method: 'POST', body: JSON.stringify({ toolsEnabled: String($('toolsToggle').checked) }) }).catch(() => {});
});

$('freeVramBtn').addEventListener('click', async () => {
  try {
    const sys = await api('/api/system');
    const loadedNames = (sys?.loadedModels || []).map((m) => m.name);
    const toUnload = Array.from(new Set([...loadedNames, $('modelSelect').value].filter(Boolean)));
    await Promise.all(toUnload.map((model) => api('/api/models/unload', { method: 'POST', body: JSON.stringify({ model }) })));
    await refreshTelemetry(true);
  } catch (err) {
    alert(err.message);
  }
});

async function loadFiles(dir = '.') {
  try {
    state.currentDir = dir;
    $('breadcrumb').textContent = dir;
    const data = await api(`/api/files/list?dir=${encodeURIComponent(dir)}`);
    const parent = dir !== '.' ? `<div class="file-row" data-up="1">📁 ..</div>` : '';
    $('fileList').innerHTML =
      parent +
      data.entries
        .map(
          (e) => `<div class="file-row" data-type="${esc(e.type)}" data-path="${esc(e.path)}">
            <span>${e.type === 'dir' ? '📁' : '📄'} ${esc(e.name)}</span>
            <span class="muted">${e.size != null ? Math.ceil(e.size / 1024) + ' KB' : ''}</span>
          </div>`,
        )
        .join('');

    $('fileList').querySelectorAll('.file-row').forEach((row) => {
      row.onclick = () => {
        if (row.dataset.up) {
          const parts = state.currentDir.split('/').filter(Boolean);
          parts.pop();
          return loadFiles(parts.length ? parts.join('/') : '.');
        }
        if (row.dataset.type === 'dir') return loadFiles(row.dataset.path);
        return openFile(row.dataset.path);
      };
    });
  } catch (err) {
    $('fileList').innerHTML = `<div class="muted-box sev-critical">${esc(err.message)}</div>`;
  }
}

async function openFile(relPath, jumpLine = null) {
  try {
    const data = await api(`/api/files/read?path=${encodeURIComponent(relPath)}&start=1&end=2500`);
    state.currentFile = data.path;
    state.currentFileTruncated = Boolean(data.truncated);
    $('currentFilePath').textContent = data.truncated
      ? `${data.path} (${data.totalLines} lines · read-only preview)`
      : `${data.path} (${data.totalLines} lines)`;
    $('fileEditor').value = data.content;
    $('fileEditor').readOnly = Boolean(data.truncated);
    $('attachFileBtn').disabled = false;
    $('saveFileBtn').disabled = Boolean(data.truncated);
    if (jumpLine && jumpLine > 1) {
      const lines = data.content.split('\n');
      const offset = lines.slice(0, jumpLine - 1).join('\n').length;
      $('fileEditor').focus();
      $('fileEditor').setSelectionRange(offset, offset);
    }
  } catch (err) {
    alert(err.message);
  }
}

$('refreshFilesBtn').addEventListener('click', () => loadFiles(state.currentDir));

async function runCodeSearch() {
  const q = $('fileSearchInput').value.trim();
  if (!q) return loadFiles(state.currentDir);
  try {
    const data = await api(`/api/files/search?q=${encodeURIComponent(q)}`);
    $('breadcrumb').textContent = `Search: "${q}" (${data.matches.length})`;
    $('fileList').innerHTML = data.matches
      .map(
        (m) => `<div class="file-row" data-path="${esc(m.path)}" data-line="${Number(m.line)}">
          <span>${esc(m.path)}:${Number(m.line)}</span>
        </div>`,
      )
      .join('');
    $('fileList').querySelectorAll('.file-row').forEach((r) => {
      r.onclick = () => openFile(r.dataset.path, Number(r.dataset.line));
    });
  } catch (err) {
    alert(err.message);
  }
}

$('fileSearchBtn').addEventListener('click', runCodeSearch);
$('fileSearchInput').addEventListener('keydown', (e) => {
  if (e.key === 'Enter') {
    e.preventDefault();
    runCodeSearch();
  }
});

$('attachFileBtn').addEventListener('click', () => {
  if (!state.currentFile) return;
  if (!state.attachments.some((a) => a.path === state.currentFile)) {
    state.attachments.push({ path: state.currentFile, content: $('fileEditor').value });
  }
  renderAttachments();
  switchTab('chat');
});

$('saveFileBtn').addEventListener('click', async () => {
  if (!state.currentFile || state.currentFileTruncated) return;
  try {
    await api('/api/files/write', {
      method: 'POST',
      body: JSON.stringify({ path: state.currentFile, content: $('fileEditor').value }),
    });
    $('saveFileBtn').textContent = 'Saved ✓';
    setTimeout(() => ($('saveFileBtn').textContent = 'Save File'), 1200);
  } catch (err) {
    alert(err.message);
  }
});

$('seoForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  const url = $('seoUrlInput').value.trim();
  if (!url) return;
  $('seoRunBtn').disabled = true;
  $('seoRunBtn').textContent = 'Auditing...';
  $('seoResults').innerHTML = '<div class="muted-box">Crawling & analyzing HTML via OpenSEO engine...</div>';

  try {
    const report = await api('/api/seo/audit', {
      method: 'POST',
      body: JSON.stringify({ url, maxPages: Number($('seoPagesSelect').value) }),
    });
    state.lastSeoReport = report;
    $('seoAskArzenBtn').disabled = false;

    const scoreClass = report.score >= 80 ? 'score-good' : report.score >= 55 ? 'score-warn' : 'score-bad';
    $('seoResults').innerHTML = `
      <div class="seo-summary">
        <div class="score-box">
          <div class="score-num ${scoreClass}">${Number(report.score)}</div>
          <div class="label">SEO Score</div>
        </div>
        <div>
          <div><strong>Target:</strong> ${esc(report.targetUrl)}</div>
          <div><strong>Pages Crawled:</strong> ${Number(report.pagesAudited)} · <strong>Issues:</strong> ${Number(report.issues.length)}</div>
          <div><strong>robots.txt:</strong> ${report.siteMeta.robotsTxt ? '✓ Found' : '✕ Missing'} · <strong>sitemap.xml:</strong> ${report.siteMeta.sitemapXml ? '✓ Found' : '✕ Missing'}</div>
        </div>
      </div>

      <table class="seo-table">
        <thead><tr><th>Page</th><th>Status</th><th>TTFB</th><th>Title</th><th>H1</th><th>Words</th><th>Issues</th></tr></thead>
        <tbody>
          ${report.pages
            .map(
              (p) => `<tr>
                <td class="mono">${esc(p.url)}</td>
                <td>${Number(p.statusCode)}</td>
                <td>${Number(p.responseTimeMs)} ms</td>
                <td>${esc(p.title || '—')}</td>
                <td>${esc(p.h1 || '—')}</td>
                <td>${Number(p.wordCount)}</td>
                <td>${Number(p.issuesCount)}</td>
              </tr>`,
            )
            .join('')}
        </tbody>
      </table>

      <table class="seo-table">
        <thead><tr><th>Severity</th><th>Code</th><th>Issue</th><th>URL</th></tr></thead>
        <tbody>
          ${report.issues
            .map(
              (i) => `<tr>
                <td class="sev-${esc(i.severity)}">${esc(i.severity.toUpperCase())}</td>
                <td class="mono">${esc(i.code)}</td>
                <td>${esc(i.message)}</td>
                <td class="mono">${esc(i.url)}</td>
              </tr>`,
            )
            .join('')}
        </tbody>
      </table>
    `;
  } catch (err) {
    $('seoResults').innerHTML = `<div class="muted-box sev-critical">Audit error: ${esc(err.message)}</div>`;
  } finally {
    $('seoRunBtn').disabled = false;
    $('seoRunBtn').textContent = 'Run Audit';
  }
});

$('seoAskArzenBtn').addEventListener('click', () => {
  if (!state.lastSeoReport) return;
  $('agentSelect').value = 'ecc-auto';
  const r = state.lastSeoReport;
  const prompt = `Here is the live OpenSEO audit for ${r.targetUrl} (Score ${r.score}/100, ${r.pagesAudited} pages):\nTop issues: ${JSON.stringify(r.issues.slice(0, 12))}\nPages: ${JSON.stringify(r.pages.map((p) => ({ url: p.url, title: p.title, meta: p.metaDescription, h1: p.h1, words: p.wordCount })))}\n\nGive a crisp prioritized SEO fix plan + exact improved <title>, <meta description>, and JSON-LD schema.`;
  sendMessage(prompt);
});

async function searchMemories(q) {
  try {
    const { memories } = await api(`/api/memory/search?q=${encodeURIComponent(q)}`);
    $('memList').innerHTML = memories.length
      ? memories
          .map(
            (m) => `<div class="mem-item">
              <div class="mem-item-title">${esc(m.title)}</div>
              <div>${esc(m.summary || m.body)}</div>
              <div class="mem-item-meta">[${esc(m.kind)} · ${esc(m.scope)}] ${esc((m.tags || []).join(', '))}</div>
            </div>`,
          )
          .join('')
      : '<div class="muted-box">No memories found yet.</div>';
  } catch (err) {
    $('memList').innerHTML = `<div class="muted-box sev-critical">${esc(err.message)}</div>`;
  }
}

$('memSearchBtn').addEventListener('click', () => searchMemories($('memSearchInput').value));
$('memDoctorBtn').addEventListener('click', async () => {
  try {
    const doc = await api('/api/memory/doctor');
    alert(`ECC Memory Vault: ${doc.ok ? 'HEALTHY' : 'ISSUE'}\nMemories: ${doc.memoryCount}\nInvalid: ${doc.invalidFileCount}`);
  } catch (err) {
    alert(err.message);
  }
});
$('memSaveForm').addEventListener('submit', async (e) => {
  e.preventDefault();
  try {
    await api('/api/memory/save', {
      method: 'POST',
      body: JSON.stringify({
        title: $('memTitle').value,
        kind: $('memKind').value,
        tags: $('memTags').value,
        body: $('memBody').value,
      }),
    });
    $('memTitle').value = '';
    $('memBody').value = '';
    $('memTags').value = '';
    await searchMemories('');
  } catch (err) {
    alert(err.message);
  }
});

loadInitial();
