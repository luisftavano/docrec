(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtBytes = (n) => { const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (n >= 1024 && i < 4) { n /= 1024; i++; } return `${n.toFixed(i ? 1 : 0)} ${u[i]}`; };
  const fmtTime = (t) => { t = Math.max(0, Math.floor(t || 0)); const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60; return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`; };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // Doczin: o mascote muda de expressão conforme o que está acontecendo.
  const DZ = '084975';
  const DZ_BUSY = 'e02926';
  const dzUrl = (state, size = 28, color = (state === 'working' ? DZ_BUSY : DZ)) => `/doczin.svg?state=${state}&size=${size}&color=${color}`;
  let mascotState = 'happy';
  let dragging = false;
  function setMascot(state) { if (state !== mascotState) { mascotState = state; $('#mascot').src = dzUrl(state, 28); } }
  const DOC_IC = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M14 3H7a2 2 0 0 0-2 2v14a2 2 0 0 0 2 2h10a2 2 0 0 0 2-2V8z"/><path d="M14 3v5h5M9 13h6M9 17h4"/></svg>';
  function updateMascot() {
    const up = uploads.filter((u) => u.status === 'up').length;
    const proc = videos.filter((v) => v.status === 'processing' || v.status === 'queued').length;
    setMascot(dragging ? 'wow' : (up || proc) ? 'working' : 'happy');
    $('#busy').hidden = !(up || proc);
    if (up || proc) {
      const parts = [];
      if (up) parts.push(`enviando ${up} arquivo${up > 1 ? 's' : ''}`);
      if (proc) parts.push(`preparando ${proc} documento${proc > 1 ? 's' : ''}`);
      $('#busy-text').textContent = 'O Doczin está ' + parts.join(' e ') + '. Pode fechar a página, ele continua.';
    }
  }

  let cfg = { transcribe: { ok: false }, summary: false };
  let videos = [];
  let query = '';
  let openId = null;
  let detail = null;
  let tab = 'resumo';
  const uploads = [];
  let uploading = false;

  async function api(url, { method = 'GET', json, body } = {}) {
    const res = await fetch(url, { method, body: json ? JSON.stringify(json) : body, headers: json ? { 'Content-Type': 'application/json' } : undefined });
    if (res.status === 401) { location.href = '/login'; throw new Error('Sessão expirada'); }
    if (!res.ok) {
      let msg = `Erro ${res.status}`;
      try { const j = await res.json(); msg = j.detail || msg; } catch { /* sem corpo JSON */ }
      const err = new Error(msg); err.status = res.status; throw err;
    }
    return res.status === 204 ? null : res.json();
  }

  // ------------------------------------------------------------ opções
  const OPT_IDS = { transcribe: 'o-transcribe', language: 'o-language', whisper_model: 'o-model', frames: 'o-frames', frames_max: 'o-frames-max', compress: 'o-compress', compress_height: 'o-height', delete_original: 'o-delete', summary: 'o-summary', doc_type: 'o-doctype', context: 'o-context' };
  const DEFAULTS = { transcribe: true, language: 'auto', whisper_model: '', frames: true, frames_max: 60, compress: false, compress_height: '720', delete_original: false, summary: true, doc_type: 'treinamento', context: '' };

  function readOptions() {
    const o = {};
    for (const [k, id] of Object.entries(OPT_IDS)) {
      const el = $('#' + id);
      o[k] = el.type === 'checkbox' ? el.checked : (el.type === 'number' ? Number(el.value) || 40 : el.value);
    }
    o.compress_height = Number(o.compress_height);
    return o;
  }
  function loadOptions() {
    let saved = {};
    try { saved = JSON.parse(localStorage.getItem('docrec-options') || '{}'); } catch { /* ignora */ }
    const o = { ...DEFAULTS, ...saved };
    for (const [k, id] of Object.entries(OPT_IDS)) {
      const el = $('#' + id);
      if (el.type === 'checkbox') el.checked = !!o[k]; else el.value = o[k];
    }
    setDocType(o.doc_type);
  }
  function setDocType(v) {
    $('#o-doctype').value = v;
    document.querySelectorAll('[data-doctype]').forEach((b) => b.setAttribute('aria-checked', String(b.dataset.doctype === v)));
  }
  function saveOptions() { try { const o = readOptions(); delete o.context; localStorage.setItem('docrec-options', JSON.stringify(o)); } catch { /* ignora */ } }

  function applyConfig() {
    const banners = [];
    if (!cfg.transcribe.ok) banners.push(`Transcrição indisponível neste servidor: ${esc(cfg.transcribe.detail)}. Os vídeos ainda serão catalogados, mas sem texto.`);
    if (!cfg.protected) banners.push('Este app está sem senha: qualquer pessoa com o link pode enviar e ver vídeos. Defina a variável APP_PASSWORD no servidor.');
    if (cfg.free_bytes < 5 * 1024 ** 3) banners.push(`Pouco espaço livre no servidor (${fmtBytes(cfg.free_bytes)}).`);
    $('#banners').innerHTML = banners.map((b) => `<div class="banner">${b}</div>`).join('');
    $('#model-wrap').hidden = cfg.transcribe.provider !== 'local';
    $('#o-transcribe').disabled = !cfg.transcribe.ok;
    if (!cfg.transcribe.ok) $('#o-transcribe').checked = false;
    $('#o-summary').disabled = !cfg.summary;
    if (!cfg.summary) $('#o-summary').checked = false;
    $('#dz-text').placeholder = cfg.summary ? 'Pergunte ou peça um ajuste…' : 'O chat precisa de uma IA configurada no servidor.';
    $('#summary-hint').textContent = cfg.summary ? `Quem escreve: ${cfg.summary_by}.` : 'Desativado: configure uma IA de texto no servidor (veja o README).';
  }

  // ------------------------------------------------------------ upload
  function enqueue(files) {
    for (const file of files) uploads.push({ file, id: null, status: 'wait', pct: 0, msg: '', opts: readOptions() });
    renderUploads();
    if (!uploading) runUploads();
  }

  async function runUploads() {
    uploading = true;
    for (;;) {
      const u = uploads.find((x) => x.status === 'wait');
      if (!u) break;
      await uploadOne(u);
    }
    uploading = false;
  }

  async function uploadOne(u) {
    u.status = 'up'; u.msg = ''; renderUploads();
    try {
      if (!u.id) {
        const r = await api('/api/uploads', { method: 'POST', json: { name: u.file.name, size: u.file.size, options: u.opts } });
        Object.assign(u, { id: r.id, chunks: r.chunks, chunkSize: r.chunk_size });
      }
      const st = await api(`/api/uploads/${u.id}`);
      const got = new Set(st.received);
      for (let i = 0; i < u.chunks; i++) {
        if (!got.has(i)) await putChunk(u, i);
        u.pct = (i + 1) / u.chunks; renderUploads();
      }
      await api(`/api/uploads/${u.id}/complete`, { method: 'POST' });
      uploads.splice(uploads.indexOf(u), 1);
      renderUploads(); refresh();
    } catch (e) {
      u.status = 'err'; u.msg = e.message; renderUploads();
    }
  }

  async function putChunk(u, i) {
    const blob = u.file.slice(i * u.chunkSize, (i + 1) * u.chunkSize);
    let last;
    for (let attempt = 0; attempt < 5; attempt++) {
      try { await api(`/api/uploads/${u.id}/chunk/${i}`, { method: 'PUT', body: blob }); return; } catch (e) {
        last = e;
        if (e.status && e.status < 500 && e.status !== 408 && e.status !== 429) throw e;
        await sleep(1000 * 2 ** attempt);
      }
    }
    throw last;
  }

  function renderUploads() {
    $('#uploads').innerHTML = uploads.map((u, i) => `
      <div class="up">
        <span class="name">${esc(u.file.name)} <span class="muted">· ${fmtBytes(u.file.size)}</span></span>
        <span>${u.status === 'wait' ? '<span class="muted">Aguardando</span>' : u.status === 'err'
          ? `<span class="err">${esc(u.msg)}</span> <button class="btn small" data-retry-up="${i}">Tentar de novo</button>`
          : `${Math.round(u.pct * 100)}%`}</span>
        <div class="bar"><i style="width:${Math.round(u.pct * 100)}%"></i></div>
      </div>`).join('');
    updateMascot();
  }

  // ------------------------------------------------------------ biblioteca
  async function refresh() {
    try {
      videos = await api('/api/videos' + (query ? `?q=${encodeURIComponent(query)}` : ''));
      renderList();
    } catch { /* tenta de novo no próximo ciclo */ }
  }

  function badge(v) {
    if (v.status === 'done') return '<span class="badge done">Pronto</span>';
    if (v.status === 'error') return '<span class="badge error">Erro</span>';
    if (v.status === 'queued') return '<span class="badge work">Na fila</span>';
    return `<span class="badge work">${esc(v.step || 'Processando')} ${Math.round(v.progress * 100)}%</span>`;
  }
  const snippet = (s) => esc(s).replace(/\[\[/g, '<mark>').replace(/\]\]/g, '</mark>');

  function renderList() {
    $('#empty').hidden = videos.length > 0;
    $('#empty-text').textContent = query ? 'Nada encontrado para essa busca.' : 'Nenhum documento ainda. Envie a primeira gravação acima.';
    $('#empty-img').src = dzUrl(query ? 'sad' : 'sleep', 64, '9fc0e0');
    const html = videos.map((v) => `
      <div class="row" data-open="${v.id}" tabindex="0">
        <span class="doc-ic ${v.status === 'error' ? 'error' : v.status === 'done' ? '' : 'work'}" aria-hidden="true">${DOC_IC}</span>
        <div class="row-main"><div class="title">${esc(v.name)}</div>
          <div class="sub">${fmtBytes(v.size)}${v.duration ? ' · ' + fmtTime(v.duration) : ''}${v.language ? ' · ' + esc(v.language) : ''}</div></div>
        ${badge(v)}
        ${v.status === 'processing' ? `<div class="bar"><i style="width:${Math.round(v.progress * 100)}%"></i></div>` : ''}
        ${v.status === 'error' ? `<div class="snip err">${esc(v.error)}</div>` : ''}
        ${v.warning && v.status === 'done' ? `<div class="snip warn">${esc(v.warning)}</div>` : ''}
        ${v.snippet ? `<div class="snip">${snippet(v.snippet)}</div>` : ''}
      </div>`).join('');
    if (html !== lastListHtml) { $('#list').innerHTML = html; lastListHtml = html; }
    if (!query) syncDzDocs();
    updateMascot();
  }
  let lastListHtml = null;

  // ------------------------------------------------------------ detalhe
  const md = (text) => {
    const lines = esc(text).split('\n'); let out = '', inList = false;
    for (const raw of lines) {
      const line = raw.replace(/\*\*(.+?)\*\*/g, '<b>$1</b>');
      if (/^\s*[-*] /.test(line)) { if (!inList) { out += '<ul>'; inList = true; } out += `<li>${line.replace(/^\s*[-*] /, '')}</li>`; continue; }
      if (inList) { out += '</ul>'; inList = false; }
      if (/^#{1,3} /.test(line)) out += `<h2>${line.replace(/^#{1,3} /, '')}</h2>`;
      else if (line.trim()) out += `<p>${line}</p>`;
    }
    return out + (inList ? '</ul>' : '');
  };

  // ------------------------------------------------------------ detalhe do documento + Doczin
  const chats = {};
  let dz = { sections: [], can_undo: false, busy: false, form: null };
  let dzId = null, dzDetail = null, dzDocsHtml = null;
  let docVer = 0;
  const chatFor = (id) => (chats[id] = chats[id] || []);
  const files = {}; // anexo da conversa, por documento; fica só neste navegador
  let attaching = false;

  async function openVideo(id) {
    openId = id; tab = 'doc';
    $('#modal').hidden = false; document.body.style.overflow = 'hidden';
    $('#m-body').innerHTML = '<div class="state muted">Abrindo…</div>';
    await loadDetail(true);
  }

  function closeModal() { openId = null; detail = null; $('#modal').hidden = true; document.body.style.overflow = ''; $('#m-body').innerHTML = ''; }

  async function loadDetail(force) {
    if (!openId) return;
    try {
      const d = await api(`/api/videos/${openId}`);
      const changed = !detail || detail.status !== d.status || detail.step !== d.step || force;
      const progressOnly = !changed && detail && detail.progress !== d.progress;
      detail = d;
      if (changed) { renderModal(); if (d.status === 'done') { if (dzId !== openId) bindDz(openId, d); else { dzDetail = d; renderDz(); } } }
      else if (progressOnly) { const b = $('#m-bar'); if (b) b.style.width = `${Math.round(d.progress * 100)}%`; const p = $('#m-pct'); if (p) p.textContent = `${Math.round(d.progress * 100)}%`; }
    } catch (e) { $('#m-body').innerHTML = `<div class="state err">${esc(e.message)}</div>`; }
  }

  function renderModal() {
    const d = detail; const m = d.meta || {};
    const sub = [d.duration ? fmtTime(d.duration) : '', fmtBytes(d.size), m.width ? `${m.width}×${m.height}` : (d.is_audio_only ? 'somente áudio' : '')].filter(Boolean).join(' · ');
    const head = `<div class="m-head"><span class="doc-ic" aria-hidden="true">${DOC_IC}</span><div><h3 class="m-title" id="m-title">${esc(d.name)}</h3><div class="m-sub">${esc(sub)}</div></div></div>`;
    if (d.status === 'processing' || d.status === 'queued') {
      const pct = Math.round(d.progress * 100);
      $('#m-body').innerHTML = `${head}<div class="state"><div style="display:flex;gap:12px;align-items:center"><img src="${dzUrl('working', 40)}" width="40" height="40" alt="">
        <div><b>${esc(d.step || 'Na fila')}</b> <span class="muted" id="m-pct">${pct}%</span><div class="muted">O Doczin está preparando o documento. Pode fechar esta janela.</div></div></div>
        <div class="bar"><i id="m-bar" style="width:${pct}%"></i></div></div>`;
      return;
    }
    if (d.status === 'error') {
      $('#m-body').innerHTML = `${head}<div class="state"><div class="err-box"><img src="${dzUrl('sad', 32)}" width="32" height="32" alt=""><div><b>Não deu certo.</b><br>${esc(d.error)}</div></div>
        <div style="display:flex;gap:8px;margin-top:14px">${d.original ? '<button class="btn" data-act="retry">Tentar de novo</button>' : ''}<button class="btn danger" data-act="delete">Apagar</button></div></div>`;
      return;
    }
    const tabs = [['doc', 'Documento'], ['transcricao', 'Transcrição'], ['video', d.is_audio_only ? 'Áudio' : 'Vídeo e prints'], ['arquivos', 'Arquivos']];
    $('#m-body').innerHTML = `${head}
      ${d.warning ? `<div class="notice">${esc(d.warning)}</div>` : ''}
      <div class="m-main">
        <section class="m-doc">
          <div class="tabs" role="tablist">${tabs.map(([k, l]) => `<button class="tab ${k === tab ? 'on' : ''}" data-tab="${k}" role="tab">${l}</button>`).join('')}</div>
          <div id="m-content"></div>
          <div class="m-foot">
            ${d.docs && d.docs.pdf ? `<a class="btn primary" href="/files/${d.id}/documento.pdf" target="_blank" rel="noopener">Abrir PDF</a>` : ''}
            <a class="btn" href="/api/videos/${d.id}/export.zip">Baixar .zip</a>
            <span class="grow"></span>
            <button class="btn soft" data-dz-open><img src="${dzUrl('happy', 20)}" width="20" height="20" alt="">Ajustar com o Doczin</button>
            <details class="more"><summary class="btn ghost">Mais</summary><div class="more-menu">
              <button data-act="rebuild">Aplicar a aparência atual</button>
              ${d.original ? '<button data-act="retry">Processar tudo de novo (transcreve outra vez)</button>' : ''}
              <hr>
              ${d.can_drop_original ? `<button data-act="drop-original">Apagar só o vídeo original (${fmtBytes(d.size)})</button>` : ''}
              <button class="danger" data-act="delete">Apagar documento</button>
            </div></details>
          </div>
        </section>
      </div>`;
    renderTab();
  }

  function renderTab() {
    const d = detail; const box = $('#m-content'); if (!box) return;
    document.querySelectorAll('.tab').forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
    box.className = tab === 'doc' && d.docs && d.docs.html ? '' : 'pad';
    if (tab === 'doc') {
      box.innerHTML = d.docs && d.docs.html ? `<iframe class="docframe" id="docframe" title="Documento" src="/files/${d.id}/documento.html?v=${docVer}"></iframe>`
        : (d.summary ? `<div class="md">${md(d.summary)}</div>` : '<p class="muted">Este item ainda não tem documento. Peça ao Doczin para “Refazer tudo”.</p>');
    } else if (tab === 'transcricao') {
      if (!d.segments.length) { box.innerHTML = '<p class="muted">Sem transcrição para este arquivo.</p>'; return; }
      box.innerHTML = `<input class="find" id="find" type="search" placeholder="Procurar na transcrição"><div id="segs"></div>`;
      const draw = (q) => {
        const rx = q ? new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi') : null;
        $('#segs').innerHTML = d.segments.filter((s) => !rx || (rx.lastIndex = 0, rx.test(s.text))).map((s) =>
          `<div class="seg-line"><button class="ts" data-seek="${s.start}">${fmtTime(s.start)}</button><span>${rx ? esc(s.text).replace(new RegExp(esc(q).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi'), (x) => `<mark>${x}</mark>`) : esc(s.text)}</span></div>`).join('') || '<p class="muted">Nada encontrado.</p>';
      };
      draw(''); $('#find').addEventListener('input', (e) => draw(e.target.value.trim()));
    } else if (tab === 'video') {
      const player = d.playable ? (d.is_audio_only
        ? `<audio id="player" controls preload="metadata" src="/files/${d.id}/${d.playable}"></audio>`
        : `<video id="player" controls preload="metadata" src="/files/${d.id}/${d.playable}"></video>`)
        : (d.original ? '<p class="muted">Este formato não toca no navegador. Baixe o original na aba Arquivos.</p>' : '<p class="muted">O vídeo original foi apagado para liberar espaço. O documento e a transcrição continuam aqui.</p>');
      const frames = d.frames.length ? `<div class="frames">${d.frames.map((f) => `<figure data-seek="${f.t}"><img loading="lazy" src="/files/${d.id}/${f.file}" alt="Quadro em ${fmtTime(f.t)}"><figcaption>${fmtTime(f.t)}</figcaption></figure>`).join('')}</div>` : '';
      box.innerHTML = player + frames;
    } else {
      const f = (name, label) => `<a href="/files/${d.id}/${name}?download=1">${label}</a>`;
      const items = [f('documento.md', 'Documento em texto (.md)'), f('transcript.txt', 'Transcrição com horários (.txt)'), f('transcript.srt', 'Legendas (.srt)')];
      if (d.docs && d.docs.html) items.unshift(f('documento.html', 'Documento em HTML'));
      if (d.docs && d.docs.pdf) items.unshift(f('documento.pdf', 'Documento em PDF'));
      if (d.compressed) items.push(f(d.compressed, 'Vídeo convertido (mp4)'));
      if (d.original) items.push(f(d.original, 'Arquivo original'));
      items.push(`<a href="/api/videos/${d.id}/export.zip?video=1">Tudo em .zip, com o vídeo</a>`);
      box.innerHTML = `<div class="files">${items.join('')}</div>`;
    }
  }

  // ---- Doczin: ações fixas + conversa
  async function bindDz(id, d) {
    if (!id) return;
    if (dzId === id && dzDetail) return renderDz();
    dzId = id; dzDetail = d || null; dz = { sections: [], can_undo: false, busy: false, form: null, thinking: false };
    syncDzDocs(); renderDz();
    try {
      if (!dzDetail) dzDetail = await api(`/api/videos/${id}`);
      const r = await api(`/api/videos/${id}/doczin`);
      if (dzId !== id) return;
      dz.sections = r.sections; dz.can_undo = r.can_undo;
    } catch { /* painel continua com o básico */ }
    if (dzId === id) renderDz();
  }

  function syncDzDocs() {
    const done = videos.filter((v) => v.status === 'done');
    const html = (done.length ? '' : '<option value="">Nenhum documento pronto ainda</option>')
      + done.map((v) => `<option value="${v.id}">${esc(v.name)}</option>`).join('');
    const sel = $('#dz-doc');
    if (html !== dzDocsHtml) { sel.innerHTML = html; dzDocsHtml = html; }
    if (dzId && sel.value !== dzId && done.some((v) => v.id === dzId)) sel.value = dzId;
  }

  let tipTimer;
  function setPanel(open) {
    $('#dz-panel').hidden = !open;
    const fab = $('#dz-fab'); fab.setAttribute('aria-expanded', String(open)); fab.classList.toggle('open', open); fab.classList.remove('tip'); clearTimeout(tipTimer);
    if (open) {
      try { localStorage.setItem('docrec-dz-seen', '1'); } catch { /* ignora */ }
      if (!dzId) { const first = videos.find((v) => v.status === 'done'); if (first) bindDz(first.id); }
      syncDzDocs(); renderDz(); setTimeout(() => { const t = $('#dz-text'); if (!t.disabled) t.focus(); }, 60);
    }
  }
  function showTip() {
    let seen = false; try { seen = localStorage.getItem('docrec-dz-seen') === '1'; } catch { /* ignora */ }
    if (seen) return;
    const fab = $('#dz-fab'); fab.classList.add('tip'); tipTimer = setTimeout(() => fab.classList.remove('tip'), 7000);
  }

  const QUICK = [['replace', 'Corrigir um nome'], ['redo', 'Refazer uma seção'], ['remove', 'Tirar uma seção'], ['shorten', 'Deixar mais curto'], ['undo', 'Desfazer'], ['resum', 'Refazer tudo']];
  function renderDz() {
    const q = $('#dz-quick'); if (!q) return;
    const busy = dz.busy || dz.thinking;
    $('#dz-fab-img').src = dzUrl(busy ? 'working' : 'happy', 80);
    $('#dz-text').disabled = !cfg.summary || !dzId; $('#dz-input').querySelector('.send').disabled = !cfg.summary || !dzId;
    $('#dz-clip').disabled = !cfg.summary || !dzId || attaching;
    renderAttached();
    if (!dzId) { q.hidden = true; $('#dz-form').innerHTML = ''; renderLog(); return; }
    q.hidden = false;
    const ai = !!cfg.summary, hasSec = dz.sections.length > 0;
    const off = { replace: false, redo: !ai || !hasSec, remove: !hasSec, shorten: !ai, undo: !dz.can_undo, resum: !ai || !(dzDetail && dzDetail.segments && dzDetail.segments.length) };
    q.innerHTML = QUICK.map(([k, l]) => `<button class="chip-btn" data-dz="${k}" ${dz.busy || off[k] ? 'disabled' : ''}>${l}</button>`).join('');
    const secOpts = dz.sections.map((s) => `<option value="${s.i}">${esc(s.titulo)} (${fmtTime(s.inicio)})</option>`).join('');
    const f = dz.form;
    $('#dz-form').innerHTML = !f ? '' : `<form class="dz-form" id="dz-action-form">
      ${f === 'replace' ? `<span class="label">Trocar no documento todo</span><input type="text" id="dz-old" placeholder="Palavra errada, ex.: TOTS" maxlength="120" required><input type="text" id="dz-new" placeholder="Como deve ficar, ex.: TOTVS" maxlength="120" required>` : ''}
      ${f === 'redo' || f === 'remove' ? `<span class="label">${f === 'redo' ? 'Qual seção o Doczin deve reescrever a partir do vídeo?' : 'Qual seção tirar do documento?'}</span><select id="dz-sec">${secOpts}</select>` : ''}
      <div class="row2"><button type="button" class="btn small ghost" data-dz-cancel>Cancelar</button><button class="btn small primary" type="submit" ${dz.busy ? 'disabled' : ''}>${f === 'replace' ? 'Trocar' : f === 'redo' ? 'Refazer seção' : 'Tirar seção'}</button></div></form>`;
    renderLog();
    const face = $('#dz-face'); if (face) face.src = dzUrl(busy ? 'working' : 'happy', 34);
  }

  const kb = (n) => (n >= 1048576 ? `${(n / 1048576).toFixed(1).replace('.', ',')} MB` : `${Math.max(1, Math.round(n / 1024))} KB`);
  function renderAttached() {
    const box = $('#dz-attached'); const f = dzId && files[dzId];
    box.hidden = !f && !attaching;
    box.innerHTML = attaching ? '<div class="file-chip"><span>Lendo o arquivo…</span></div>'
      : f ? `<div class="file-chip" title="O Doczin usa este arquivo nas respostas"><b>${esc(f.name)}</b><span>${kb(f.size)}${f.cut ? ', só o começo' : ''}</span><button type="button" data-dz-unattach aria-label="Tirar o arquivo">×</button></div>` : '';
    $('#dz-text').placeholder = f ? 'Pergunte sobre o arquivo…' : 'Pergunte ou peça um ajuste…';
  }

  async function attachFile(file) {
    const id = dzId; if (!id || !file || attaching) return;
    const log = chatFor(id);
    if (file.size > 10 * 1024 * 1024) { log.push({ role: 'assistant', text: 'Esse arquivo passa de 10 MB. Mande um menor ou só a parte que importa.', error: true }); return renderDz(); }
    attaching = true; renderDz();
    try {
      const fd = new FormData(); fd.append('file', file);
      const r = await api('/api/doczin/attach', { method: 'POST', body: fd });
      files[id] = r;
      log.push({ role: 'note', text: `Arquivo anexado: ${r.name}${r.cut ? ' (é grande, li só o começo)' : ''}. Vou usar ele nas próximas respostas.` });
    } catch (e) { log.push({ role: 'assistant', text: e.message, error: true }); }
    attaching = false; renderDz();
    const t = $('#dz-text'); if (!t.disabled) t.focus();
  }

  function renderLog() {
    const log = $('#dz-log'); if (!log) return;
    if (!dzId) { log.innerHTML = '<div class="msg dz-msg">Oi! Quando um documento ficar pronto, eu respondo dúvidas sobre ele e faço ajustes no texto. Envie uma gravação para começar.</div>'; return; }
    const msgs = chatFor(dzId);
    const name = dzDetail ? `“${esc(dzDetail.name)}”` : 'este documento';
    log.innerHTML = (msgs.length ? '' : `<div class="msg dz-msg">Oi! Estou com ${name} aberto. Pergunte o que quiser sobre ele, por exemplo: “Quais são os passos para cadastrar um produto?”\n\nPara ajustar o texto, use os botões acima. Pelo clipe você pode anexar um arquivo, como um procedimento da empresa ou uma lista com os nomes certos.</div>`)
      + msgs.map((m, i) => {
        if (m.role === 'note') return `<div class="msg note">${esc(m.text)}</div>`;
        if (m.role === 'user') return `<div class="msg me">${esc(m.text)}</div>`;
        const pairs = m.action && m.action.type === 'replace_many' && !m.done ? `<ul class="pairs">${m.action.pairs.map((p) => `<li>“${esc(p.old)}” por “${esc(p.new)}”</li>`).join('')}</ul>` : '';
        const act = m.action && !m.done ? `${pairs}<div class="act"><button class="btn small primary" data-dz-apply="${i}" ${dz.busy ? 'disabled' : ''}>${esc(actionLabel(m.action))}</button><button class="btn small ghost" data-dz-skip="${i}">Agora não</button></div>` : '';
        return `<div class="msg dz-msg ${m.error ? 'err-msg' : ''}">${esc(m.text)}${act}</div>`;
      }).join('')
      + (dz.thinking ? '<div class="msg dz-msg"><span class="typing"><i></i><i></i><i></i></span></div>' : '');
    log.scrollTop = log.scrollHeight;
  }

  function actionLabel(a) {
    const sec = (i) => (dz.sections[i] ? `“${dz.sections[i].titulo}”` : `a seção ${i + 1}`);
    return { replace: `Trocar “${a.old}” por “${a.new}”`, replace_many: `Fazer as ${a.pairs ? a.pairs.length : ''} trocas`, remove_section: `Tirar ${sec(a.section)}`, redo_section: `Refazer ${sec(a.section)}`, shorten: 'Deixar mais curto', undo: 'Desfazer a última mudança' }[a.type] || 'Aplicar';
  }

  const WORKING = { replace: 'Trocando os termos…', replace_many: 'Trocando os termos…', remove_section: 'Tirando a seção…', redo_section: 'Reescrevendo a seção a partir do vídeo. Pode levar um minuto…', shorten: 'Deixando o texto mais curto…', undo: 'Desfazendo…' };
  async function runAction(body) {
    const id = dzId, log = chatFor(id); if (!id) return;
    dz.busy = true; dz.form = null; log.push({ role: 'note', text: WORKING[body.action] || 'Ajustando…' }); renderDz();
    try {
      const r = await api(`/api/videos/${id}/doczin`, { method: 'POST', json: body });
      log.push({ role: 'assistant', text: r.message + (r.problems && r.problems.length ? `\n(${r.problems.join(' ')})` : '') });
      if (dzId === id) { dz.sections = r.sections; dz.can_undo = r.can_undo; }
      docVer++;
      try { const fresh = await api(`/api/videos/${id}`); if (dzId === id) dzDetail = fresh; if (openId === id) { detail = fresh; if (tab === 'doc') renderTab(); } } catch { /* mantém */ }
    } catch (e) { log.push({ role: 'assistant', text: e.message, error: true }); }
    dz.busy = false; if (dzId === id) renderDz();
  }

  async function sendChat(text) {
    const id = dzId, log = chatFor(id); if (!id) return;
    log.push({ role: 'user', text }); dz.thinking = true; renderDz();
    try {
      const msgs = log.filter((m) => (m.role === 'user' || m.role === 'assistant') && !m.error).map((m) => ({ role: m.role, text: m.text }));
      const r = await api(`/api/videos/${id}/doczin/chat`, { method: 'POST', json: { messages: msgs, file: files[id] || null } });
      log.push({ role: 'assistant', text: r.reply, action: r.action });
    } catch (e) { log.push({ role: 'assistant', text: e.message, error: true }); }
    dz.thinking = false; if (dzId === id) renderDz();
  }

  document.addEventListener('submit', (e) => {
    if (e.target.id === 'dz-input') {
      e.preventDefault(); const t = $('#dz-text'); const text = t.value.trim();
      if (text && !dz.thinking) { t.value = ''; sendChat(text); }
    } else if (e.target.id === 'dz-action-form') {
      e.preventDefault();
      if (dz.form === 'replace') runAction({ action: 'replace', old: $('#dz-old').value.trim(), new: $('#dz-new').value.trim() });
      else runAction({ action: dz.form === 'redo' ? 'redo_section' : 'remove_section', section: Number($('#dz-sec').value) });
    }
  });
  document.addEventListener('keydown', (e) => {
    if (e.target.id === 'dz-text' && e.key === 'Enter' && !e.shiftKey) { e.preventDefault(); $('#dz-input').requestSubmit(); }
  });

  // ------------------------------------------------------------ eventos
  document.addEventListener('click', async (e) => {
    const t = e.target.closest('[data-open],[data-tab],[data-seek],[data-act],[data-retry-up],[data-dz],[data-dz-cancel],[data-dz-apply],[data-dz-skip],[data-doctype],[data-dz-open],[data-dz-unattach],#dz-fab,#dz-close,#dz-clip');
    if (!t) return;
    if (t.id === 'dz-fab') return setPanel($('#dz-panel').hidden);
    if (t.id === 'dz-close') return setPanel(false);
    if (t.id === 'dz-clip') return $('#dz-file').click();
    if (t.dataset.dzUnattach !== undefined) { if (dzId && files[dzId]) { chatFor(dzId).push({ role: 'note', text: `Tirei o arquivo ${files[dzId].name} da conversa.` }); delete files[dzId]; } return renderDz(); }
    if (t.dataset.dzOpen !== undefined) { if (detail && detail.status === 'done') bindDz(detail.id, detail); return setPanel(true); }
    if (t.dataset.doctype) { setDocType(t.dataset.doctype); saveOptions(); return; }
    if (t.dataset.dz) {
      const k = t.dataset.dz;
      if (k === 'replace' || k === 'redo' || k === 'remove') { dz.form = dz.form === k ? null : k; renderDz(); const first = $('#dz-old') || $('#dz-sec'); if (first) first.focus(); return; }
      if (k === 'shorten') return runAction({ action: 'shorten' });
      if (k === 'undo') return runAction({ action: 'undo' });
      if (k === 'resum') {
        if (!confirm('Refazer o documento todo a partir da transcrição? Leva alguns minutos, e os ajustes feitos aqui se perdem.')) return;
        const id = dzId;
        try {
          await api(`/api/videos/${id}/retry`, { method: 'POST', json: { options: { summary: true, reuse_transcript: true } } });
          chatFor(id).push({ role: 'note', text: 'Refazendo o documento todo. Ele aparece na lista como “Processando” até ficar pronto.' }); renderDz();
          if (openId === id) await loadDetail(true); refresh();
        } catch (err) { alert(err.message); }
        return;
      }
    }
    if (t.dataset.dzCancel !== undefined) { dz.form = null; return renderDz(); }
    if (t.dataset.dzSkip !== undefined) { const m = chatFor(dzId)[Number(t.dataset.dzSkip)]; if (m) m.done = true; return renderLog(); }
    if (t.dataset.dzApply !== undefined) {
      const m = chatFor(dzId)[Number(t.dataset.dzApply)]; if (!m || !m.action) return;
      m.done = true; const a = m.action;
      return runAction({ action: a.type, old: a.old, new: a.new, section: a.section, pairs: a.pairs });
    }
    if (t.dataset.open) return openVideo(t.dataset.open);
    if (t.dataset.tab) { tab = t.dataset.tab; return renderTab(); }
    if (t.dataset.seek) { const p = $('#player'); if (p) { p.currentTime = Number(t.dataset.seek); p.play().catch(() => {}); p.scrollIntoView({ block: 'nearest' }); } return; }
    if (t.dataset.retryUp !== undefined) { const u = uploads[Number(t.dataset.retryUp)]; if (u) { u.status = 'wait'; renderUploads(); if (!uploading) runUploads(); } return; }
    if (t.dataset.act === 'retry') {
      if (!confirm('Processar de novo desde o começo? A fala é transcrita outra vez e o documento é refeito. Pode levar bastante tempo em vídeos longos.')) return;
      try { await api(`/api/videos/${openId}/retry`, { method: 'POST', json: { options: {} } }); await loadDetail(true); refresh(); } catch (err) { alert(err.message); }
    }
    if (t.dataset.act === 'resum') {
      try {
        const o = readOptions();
        await api(`/api/videos/${openId}/retry`, { method: 'POST', json: { options: { summary: true, doc_type: o.doc_type, context: o.context, reuse_transcript: true } } });
        await loadDetail(true); refresh();
      } catch (err) { alert(err.message); }
      return;
    }
    if (t.dataset.act === 'drop-original') {
      if (!confirm('Apagar o vídeo original deste item? O resumo, a transcrição, os quadros e o documento continuam, e dá para refazer o resumo depois. Não dá para desfazer.')) return;
      try { await api(`/api/videos/${openId}/original`, { method: 'DELETE' }); await loadDetail(true); refresh(); } catch (err) { alert(err.message); }
      return;
    }
    if (t.dataset.act === 'rebuild') {
      t.disabled = true; t.textContent = 'Aplicando…'; docVer++;
      try {
        const r = await api(`/api/videos/${openId}/rebuild-docs`, { method: 'POST' });
        if (!r.ok) alert((r.problems || []).join(' '));
        await loadDetail(true);
      } catch (err) { alert(err.message); }
    }
    if (t.dataset.act === 'delete' && confirm('Apagar este documento, a transcrição e o vídeo? Não dá para desfazer.')) {
      try { await api(`/api/videos/${openId}`, { method: 'DELETE' }); closeModal(); refresh(); } catch (err) { alert(err.message); }
    }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape') {
      if (!$('#dz-panel').hidden && ($('#dz-panel').contains(document.activeElement) || !openId)) { setPanel(false); $('#dz-fab').focus(); }
      else if (openId) closeModal();
    }
    if (e.key === 'Enter' && e.target.matches?.('.row')) openVideo(e.target.dataset.open);
  });
  $('#m-close').addEventListener('click', closeModal);
  $('#dz-doc').addEventListener('change', (e) => { if (e.target.value) bindDz(e.target.value); });
  $('#dz-file').addEventListener('change', (e) => { const f = e.target.files[0]; e.target.value = ''; if (f) attachFile(f); });
  const panel = $('#dz-panel');
  panel.addEventListener('dragover', (e) => { if (dzId && cfg.summary && e.dataTransfer.types.includes('Files')) { e.preventDefault(); panel.classList.add('drop'); } });
  panel.addEventListener('dragleave', (e) => { if (!panel.contains(e.relatedTarget)) panel.classList.remove('drop'); });
  panel.addEventListener('drop', (e) => { panel.classList.remove('drop'); if (!dzId || !cfg.summary) return; e.preventDefault(); const f = e.dataTransfer.files[0]; if (f) attachFile(f); });
  $('#modal').addEventListener('click', (e) => { if (e.target.id === 'modal') closeModal(); });

  const drop = $('#drop'), input = $('#file');
  input.addEventListener('change', () => { if (input.files.length) enqueue([...input.files]); input.value = ''; });
  ['dragenter', 'dragover'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.add('over'); dragging = true; updateMascot(); }));
  ['dragleave', 'drop'].forEach((ev) => drop.addEventListener(ev, (e) => { e.preventDefault(); drop.classList.remove('over'); dragging = false; updateMascot(); }));
  drop.addEventListener('drop', (e) => { const files = [...e.dataTransfer.files]; if (files.length) enqueue(files); });
  drop.addEventListener('keydown', (e) => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });

  let searchTimer;
  $('#search').addEventListener('input', (e) => { clearTimeout(searchTimer); searchTimer = setTimeout(() => { query = e.target.value.trim(); refresh(); }, 300); });
  document.querySelectorAll('.opts input, .opts select').forEach((el) => el.addEventListener('change', saveOptions));

  window.addEventListener('beforeunload', (e) => { if (uploads.some((u) => u.status === 'up' || u.status === 'wait')) { e.preventDefault(); e.returnValue = ''; } });


  // ------------------------------------------------------------ estilo da documentação
  const PRESETS = [
    ['Libercon', ['#084975', '#0a2238', '#e02926', '#ffffff', '#1d2330', '#5b6b7c']],
    ['Azul corporativo', ['#0b5394', '#1f2937', '#f59e0b', '#ffffff', '#1f2937', '#6b7280']],
    ['Engenharia', ['#d9480f', '#262b33', '#fab005', '#ffffff', '#262b33', '#6b7280']],
    ['Verde sóbrio', ['#1b7f5c', '#1c2b27', '#c9a227', '#ffffff', '#1c2b27', '#5f6f69']],
    ['Grafite', ['#374151', '#111827', '#9ca3af', '#ffffff', '#111827', '#6b7280']],
  ];
  const COLOR_KEYS = [['primary', 'Primária (capa e títulos de seção)'], ['secondary', 'Secundária (título do documento)'], ['accent', 'Destaque (linhas e detalhes)'],
    ['background', 'Fundo da página'], ['text', 'Texto'], ['muted', 'Texto secundário']];
  let brand = null, fontList = [], brandDefaults = null, savedJson = '', stylePartsBuilt = false, previewSeq = 0, previewTimer, dirtyTimer;
  const HEX = /^#[0-9a-fA-F]{6}$/;

  function buildStyleParts() {
    if (stylePartsBuilt) return; stylePartsBuilt = true;
    $('#st-presets').innerHTML = PRESETS.map(([n, c], i) => `<button type="button" class="preset" data-preset="${i}"><i>${c.slice(0, 3).map((x) => `<b style="background:${x}"></b>`).join('')}</i>${esc(n)}</button>`).join('');
    $('#st-colors').innerHTML = COLOR_KEYS.map(([k, l]) => `<div class="color"><span>${esc(l)}</span><input type="color" data-color="${k}" aria-label="${esc(l)}"><input type="text" data-hex="${k}" maxlength="7" spellcheck="false"></div>`).join('');
    for (const slot of ['heading', 'body']) {
      $('#st-font-' + slot).innerHTML = `<span class="lab">Fonte do ${slot === 'heading' ? 'título' : 'texto'}</span>
        <select data-font="${slot}">${fontList.map((f) => `<option value="${esc(f.key)}">${esc(f.label)}</option>`).join('')}<option value="__upload__" disabled>Fonte da empresa (arquivo enviado)</option></select>
        <label class="btn small file">Enviar fonte<input type="file" data-font-file="${slot}" accept=".ttf,.otf,.woff,.woff2" hidden></label>
        <span class="up-info" data-font-info="${slot}"></span>`;
    }
  }

  function refreshAssets() {
    const box = $('#st-logo-box');
    box.innerHTML = brand.logo ? `<img src="/brand-files/${esc(brand.logo)}?t=${Date.now()}" alt="Logo">` : '<span class="muted">sem logo</span>';
    $('#st-logo-del').hidden = !brand.logo;
    for (const slot of ['heading', 'body']) {
      const f = brand.fonts[slot], sel = document.querySelector(`[data-font="${slot}"]`);
      const up = sel.querySelector('option[value="__upload__"]');
      up.disabled = !(f.source === 'upload' && f.file);
      sel.value = up.disabled ? (f.source === 'system' ? f.family : sel.value) : (f.source === 'upload' ? '__upload__' : f.family);
      document.querySelector(`[data-font-info="${slot}"]`).innerHTML = f.source === 'upload' && f.file
        ? `Arquivo enviado: ${esc(f.family)} <button type="button" class="btn small danger" data-font-del="${slot}">Remover</button>` : '';
    }
  }

  function fillForm(b) {
    $('#st-company').value = b.company;
    for (const [k] of COLOR_KEYS) {
      document.querySelector(`[data-color="${k}"]`).value = b.colors[k];
      document.querySelector(`[data-hex="${k}"]`).value = b.colors[k];
    }
    $('#st-page').value = b.layout.page; $('#st-fpr').value = String(b.layout.frames_per_row);
    $('#st-cover').checked = b.layout.cover; $('#st-doczin').checked = b.layout.doczin; $('#st-footer').value = b.layout.footer;
    document.querySelectorAll('[data-show]').forEach((el) => { el.checked = !!b.layout.show[el.dataset.show]; });
    $('#st-lang').value = b.writing.language; $('#st-tone').value = b.writing.tone; $('#st-detail').value = b.writing.detail;
    document.querySelectorAll('[data-sec]').forEach((el) => { el.checked = !!b.writing.sections[el.dataset.sec]; });
    $('#st-instr').value = b.writing.instructions;
    $('#st-vocab').value = b.writing.vocabulary || '';
    refreshAssets();
  }

  function readFont(slot) {
    const v = document.querySelector(`[data-font="${slot}"]`).value;
    return v === '__upload__' ? { source: 'upload', family: brand.fonts[slot].family, file: brand.fonts[slot].file } : { source: 'system', family: v, file: null };
  }

  function readBrand() {
    const colors = {};
    for (const [k] of COLOR_KEYS) { const v = document.querySelector(`[data-hex="${k}"]`).value.trim(); colors[k] = HEX.test(v) ? v.toLowerCase() : brand.colors[k]; }
    const show = {}; document.querySelectorAll('[data-show]').forEach((el) => { show[el.dataset.show] = el.checked; });
    const sections = {}; document.querySelectorAll('[data-sec]').forEach((el) => { sections[el.dataset.sec] = el.checked; });
    return {
      company: $('#st-company').value, logo: brand.logo, colors,
      fonts: { heading: readFont('heading'), body: readFont('body') },
      layout: { page: $('#st-page').value, cover: $('#st-cover').checked, doczin: $('#st-doczin').checked, footer: $('#st-footer').value, frames_per_row: Number($('#st-fpr').value), show },
      writing: { language: $('#st-lang').value, tone: $('#st-tone').value, detail: $('#st-detail').value, sections, instructions: $('#st-instr').value, vocabulary: $('#st-vocab').value },
    };
  }

  function showDirty() {
    const dirty = JSON.stringify(readBrand()) !== savedJson;
    const el = $('#dirty'); el.hidden = !dirty; el.textContent = 'Alterações não salvas';
  }

  function schedulePreview() {
    clearTimeout(previewTimer);
    previewTimer = setTimeout(async () => {
      const seq = ++previewSeq;
      try {
        const res = await fetch('/api/brand/preview', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(readBrand()) });
        if (res.ok && seq === previewSeq) $('#st-preview').srcdoc = await res.text();
      } catch { /* prévia é só conforto */ }
    }, 400);
  }
  const onStyleChange = () => { showDirty(); schedulePreview(); };

  async function loadBrand() {
    try {
      const r = await api('/api/brand');
      brand = r.brand; fontList = r.fonts; brandDefaults = r.defaults;
      buildStyleParts(); fillForm(brand);
      savedJson = JSON.stringify(readBrand()); showDirty(); schedulePreview();
    } catch (e) { alert(e.message); }
  }

  async function saveBrand() {
    const btn = $('#st-save'); btn.disabled = true;
    try {
      const r = await api('/api/brand', { method: 'PUT', json: readBrand() });
      brand = r.brand; fillForm(brand); savedJson = JSON.stringify(readBrand());
      const el = $('#dirty'); el.hidden = false; el.textContent = 'Estilo salvo ✓';
      clearTimeout(dirtyTimer); dirtyTimer = setTimeout(showDirty, 2500);
      return true;
    } catch (e) { alert(e.message); return false; } finally { btn.disabled = false; }
  }

  async function uploadAsset(url, file, label) {
    try {
      const r = await api(url + '?filename=' + encodeURIComponent(file.name), { method: 'POST', body: file });
      // só troca os arquivos; o resto do formulário (ainda não salvo) fica como está
      brand.logo = r.brand.logo; brand.fonts = r.brand.fonts;
      refreshAssets(); showDirty(); schedulePreview();
    } catch (e) { alert(`${label}: ${e.message}`); }
  }
  async function removeAsset(url) {
    try { const r = await api(url, { method: 'DELETE' }); brand.logo = r.brand.logo; brand.fonts = r.brand.fonts; refreshAssets(); showDirty(); schedulePreview(); } catch (e) { alert(e.message); }
  }

  async function applyToAll() {
    if (JSON.stringify(readBrand()) !== savedJson && !(await saveBrand())) return;
    const status = $('#st-apply-status'); const btn = $('#st-apply'); btn.disabled = true;
    try {
      let s = await api('/api/documents/rebuild', { method: 'POST' });
      if (!s.total) { status.textContent = 'Ainda não há documentos prontos.'; return; }
      while (s.running) { status.textContent = `Refazendo documentos… ${s.done}/${s.total}`; await sleep(1000); s = await api('/api/documents/rebuild'); }
      status.textContent = `Pronto: ${s.total - s.failed} de ${s.total} documentos atualizados.` + (s.failed ? ` ${s.failed} com problema no PDF.` : '');
    } catch (e) { status.textContent = e.message; } finally { btn.disabled = false; }
  }

  const form = $('#style-form');
  form.addEventListener('input', (e) => {
    const t = e.target;
    if (t.dataset.color) document.querySelector(`[data-hex="${t.dataset.color}"]`).value = t.value;
    if (t.dataset.hex && HEX.test(t.value.trim())) document.querySelector(`[data-color="${t.dataset.hex}"]`).value = t.value.trim();
    onStyleChange();
  });
  form.addEventListener('change', (e) => {
    const t = e.target;
    if (t.dataset.fontFile && t.files[0]) { uploadAsset(`/api/brand/font/${t.dataset.fontFile}`, t.files[0], 'Fonte'); t.value = ''; return; }
    if (t.id === 'st-logo-file' && t.files[0]) { uploadAsset('/api/brand/logo', t.files[0], 'Logo'); t.value = ''; return; }
    onStyleChange();
  });
  form.addEventListener('click', (e) => {
    const t = e.target.closest('[data-preset],[data-font-del],#st-logo-del,#st-reset,#st-apply');
    if (!t) return;
    if (t.dataset.preset !== undefined) {
      PRESETS[Number(t.dataset.preset)][1].forEach((c, i) => { const k = COLOR_KEYS[i][0]; document.querySelector(`[data-color="${k}"]`).value = c; document.querySelector(`[data-hex="${k}"]`).value = c; });
      onStyleChange();
    } else if (t.dataset.fontDel) removeAsset(`/api/brand/font/${t.dataset.fontDel}`);
    else if (t.id === 'st-logo-del') removeAsset('/api/brand/logo');
    else if (t.id === 'st-reset') { if (confirm('Voltar todas as opções de estilo para o padrão? (Só vale depois de salvar.)')) { const keep = { logo: brand.logo, fonts: brand.fonts }; brand = { ...brandDefaults, ...keep }; fillForm({ ...brandDefaults, logo: keep.logo, fonts: keep.fonts }); onStyleChange(); } }
    else if (t.id === 'st-apply') applyToAll();
  });
  $('#st-save').addEventListener('click', saveBrand);

  // ------------------------------------------------------------ navegação
  function route() {
    const estilo = location.hash === '#estilo';
    $('#view-docs').hidden = estilo; $('#view-estilo').hidden = !estilo;
    $('#nav-docs').classList.toggle('on', !estilo); $('#nav-estilo').classList.toggle('on', estilo);
    if (estilo && !brand) loadBrand();
    window.scrollTo(0, 0);
  }
  window.addEventListener('hashchange', route);

  // ------------------------------------------------------------ entrada do Doczin
  // Na primeira abertura da aba, o Doczin cai balançando como uma folha de papel e pousa no lugar do logo.
  function intro() {
    let seen = false;
    try { seen = sessionStorage.getItem('docrec-intro') === '1'; sessionStorage.setItem('docrec-intro', '1'); } catch { /* sem storage */ }
    if (seen || !document.body.animate || matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    const box = $('#intro'), img = $('#intro-img'), logo = $('#mascot');
    box.hidden = false; logo.style.visibility = 'hidden';
    const vh = innerHeight;
    const fall = img.animate([
      { transform: `translate(-60px, ${-vh * 0.62}px) rotate(-14deg)`, opacity: 0 },
      { transform: `translate(46px, ${-vh * 0.36}px) rotate(11deg)`, opacity: 1, offset: 0.28 },
      { transform: `translate(-34px, ${-vh * 0.14}px) rotate(-8deg)`, offset: 0.55 },
      { transform: 'translate(16px, -12px) rotate(4deg)', offset: 0.8 },
      { transform: 'translate(0, 0) rotate(0deg)', opacity: 1 },
    ], { duration: 1500, easing: 'cubic-bezier(.37,0,.63,1)', fill: 'forwards' });
    fall.finished.then(() => {
      const a = img.getBoundingClientRect(), b = logo.getBoundingClientRect();
      const dx = (b.left + b.width / 2) - (a.left + a.width / 2), dy = (b.top + b.height / 2) - (a.top + a.height / 2), sc = b.width / a.width;
      box.animate([{ backgroundColor: getComputedStyle(box).backgroundColor }, { backgroundColor: 'rgba(245,246,251,0)' }], { duration: 650, easing: 'ease-out', fill: 'forwards' });
      return img.animate([
        { transform: 'translate(0,0) rotate(0deg) scale(1)' },
        { transform: `translate(${dx * 0.55}px, ${dy * 0.45}px) rotate(-6deg) scale(${(1 + sc) / 2})`, offset: 0.6 },
        { transform: `translate(${dx}px, ${dy}px) rotate(0deg) scale(${sc})` },
      ], { duration: 750, easing: 'cubic-bezier(.22,1,.36,1)', fill: 'forwards' }).finished;
    }).finally(() => { logo.style.visibility = ''; box.hidden = true; });
  }

  // ------------------------------------------------------------ início
  intro();
  (async () => {
    loadOptions();
    try { cfg = await api('/api/config'); } catch { /* usa padrão */ }
    applyConfig();
    route();
    await refresh(); syncDzDocs(); renderDz();
    setTimeout(showTip, 2600);
    setInterval(() => { if (!query) refresh(); if (openId && detail && !['done', 'error'].includes(detail.status)) loadDetail(false); }, 2000);
  })();
})();
