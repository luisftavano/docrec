(() => {
  const $ = (s, r = document) => r.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const fmtBytes = (n) => { const u = ['B', 'KB', 'MB', 'GB', 'TB']; let i = 0; while (n >= 1024 && i < 4) { n /= 1024; i++; } return `${n.toFixed(i ? 1 : 0)} ${u[i]}`; };
  const fmtTime = (t) => { t = Math.max(0, Math.floor(t || 0)); const h = Math.floor(t / 3600), m = Math.floor(t % 3600 / 60), s = t % 60; return `${String(h).padStart(2, '0')}:${String(m).padStart(2, '0')}:${String(s).padStart(2, '0')}`; };
  const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

  // Doczin: o mascote muda de expressão conforme o que está acontecendo.
  const dzUrl = (state, size = 52, color) => `/doczin.svg?state=${state}&size=${size}` + (color ? `&color=${color}` : '');
  let mascotState = 'happy';
  let dragging = false;
  function setMascot(state) { if (state !== mascotState) { mascotState = state; $('#mascot').src = dzUrl(state, 52); } }
  function updateMascot() {
    const busy = uploads.some((u) => u.status === 'up') || videos.some((v) => v.status === 'processing' || v.status === 'queued');
    setMascot(dragging ? 'wow' : busy ? 'working' : 'happy');
    // faixa com o Doczin grande "carregando" enquanto há envio ou processamento
    const box = document.getElementById('busy');
    if (box) {
      const up = uploads.filter((u) => u.status === 'up').length;
      const proc = videos.filter((v) => v.status === 'processing' || v.status === 'queued').length;
      box.hidden = !(up || proc);
      if (up || proc) {
        const parts = [];
        if (up) parts.push(`enviando ${up} arquivo${up > 1 ? 's' : ''}`);
        if (proc) parts.push(`processando ${proc} vídeo${proc > 1 ? 's' : ''}`);
        document.getElementById('busy-text').textContent = 'O Doczin está ' + parts.join(' e ') + '…';
        const img = document.getElementById('busy-img');
        if (!img.dataset.on) { img.src = dzUrl('working', 84); img.dataset.on = '1'; }
      } else { document.getElementById('busy-img').dataset.on = ''; }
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
  const DEFAULTS = { transcribe: true, language: 'auto', whisper_model: '', frames: true, frames_max: 60, compress: false, compress_height: '720', delete_original: false, summary: true, doc_type: 'geral', context: '' };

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
    $('#summary-hint').textContent = cfg.summary ? `IA: ${cfg.summary_by}. Lê a transcrição e escreve o documento; usa limite/tokens só nesta etapa.` : 'Desativado: configure uma IA de texto no servidor (veja o README).';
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
    if (v.status === 'queued') return '<span class="badge">Na fila</span>';
    return `<span class="badge">${esc(v.step || 'Processando')} ${Math.round(v.progress * 100)}%</span>`;
  }
  const snippet = (s) => esc(s).replace(/\[\[/g, '<mark>').replace(/\]\]/g, '</mark>');

  function renderList() {
    $('#empty').hidden = videos.length > 0;
    $('#empty-text').textContent = query ? 'Nada encontrado para essa busca.' : 'Nenhum vídeo ainda. Envie o primeiro acima.';
    $('#empty-img').src = dzUrl(query ? 'sad' : 'sleep', 96);
    $('#list').innerHTML = videos.map((v) => `
      <div class="row" data-open="${v.id}" tabindex="0">
        <div><div class="title">${esc(v.name)}</div>
          <div class="sub">${fmtBytes(v.size)}${v.duration ? ' · ' + fmtTime(v.duration) : ''}${v.language ? ' · ' + esc(v.language) : ''}</div></div>
        ${badge(v)}
        ${v.status === 'processing' ? `<div class="bar" style="grid-column:1/-1"><i style="width:${Math.round(v.progress * 100)}%"></i></div>` : ''}
        ${v.status === 'error' ? `<div class="snip err">${esc(v.error)}</div>` : ''}
        ${v.warning && v.status === 'done' ? `<div class="snip warn">${esc(v.warning)}</div>` : ''}
        ${v.snippet ? `<div class="snip">${snippet(v.snippet)}</div>` : ''}
      </div>`).join('');
    updateMascot();
  }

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

  async function openVideo(id) {
    openId = id; tab = 'resumo';
    $('#modal').hidden = false; document.body.style.overflow = 'hidden';
    $('#m-body').innerHTML = '<p class="muted">Carregando…</p>';
    await loadDetail(true);
  }

  function closeModal() { openId = null; detail = null; $('#modal').hidden = true; document.body.style.overflow = ''; $('#m-body').innerHTML = ''; }

  async function loadDetail(force) {
    if (!openId) return;
    try {
      const d = await api(`/api/videos/${openId}`);
      const changed = !detail || detail.status !== d.status || detail.step !== d.step || force;
      detail = d;
      if (changed) renderModal();
    } catch (e) { $('#m-body').innerHTML = `<p class="err">${esc(e.message)}</p>`; }
  }

  function renderModal() {
    const d = detail; const m = d.meta || {};
    const chips = [fmtBytes(d.size), d.duration ? fmtTime(d.duration) : '', m.width ? `${m.width}×${m.height}` : (d.is_audio_only ? 'somente áudio' : ''), d.language && `idioma: ${d.language}`, m.container].filter(Boolean);
    const player = d.playable ? (d.is_audio_only
      ? `<audio id="player" controls preload="metadata" src="/files/${d.id}/${d.playable}"></audio>`
      : `<video id="player" controls preload="metadata" src="/files/${d.id}/${d.playable}"></video>`)
      : (d.status === 'done' ? (d.original ? '<p class="muted">Este formato não toca no navegador. Marque “Converter para mp4” e reprocese, ou baixe o original na aba Arquivos.</p>' : '<p class="muted">O vídeo original foi apagado. A transcrição, os quadros e o documento continuam aqui.</p>') : '');
    const state = d.status === 'error' ? `<div class="err-row"><img src="${dzUrl('sad', 56)}" width="56" height="56" alt=""><p class="err"><b>Erro:</b> ${esc(d.error)}</p></div>`
      : (d.status === 'processing' || d.status === 'queued') ? `<p class="muted">${esc(d.step || 'Na fila')} · ${Math.round(d.progress * 100)}%</p><div class="bar"><i style="width:${Math.round(d.progress * 100)}%"></i></div>` : '';
    const warn = d.warning ? `<p class="warn">${esc(d.warning)}</p>` : '';
    const tabs = [['resumo', 'Resumo'], ['transcricao', 'Transcrição'], ['quadros', `Quadros (${d.frames.length})`], ['arquivos', 'Arquivos']];
    $('#m-body').innerHTML = `
      <h3 class="m-title" id="m-title">${esc(d.name)}</h3>
      <div class="chips">${chips.map((c) => `<span class="chip">${esc(c)}</span>`).join('')}</div>
      ${state}${warn}${player}
      ${d.status === 'done' ? `<div class="tabs">${tabs.map(([k, l]) => `<button class="tab ${k === tab ? 'on' : ''}" data-tab="${k}">${l}</button>`).join('')}</div><div id="m-content"></div>` : ''}
      <div class="actions">
        ${(d.status === 'done' || d.status === 'error') && d.original ? '<button class="btn" data-act="retry" title="Usa as opções que estão na tela principal">Reprocessar com as opções da tela</button>' : ''}
        ${d.docs && d.docs.pdf ? `<a class="btn primary" href="/files/${d.id}/documento.pdf" target="_blank" rel="noopener">Abrir o PDF</a>` : ''}
        ${d.status === 'done' && d.segments && d.segments.length ? '<button class="btn primary" data-act="resum" title="Usa o tipo e o contexto que estão na tela principal; não transcreve de novo">Refazer só o resumo</button>' : ''}
        ${d.status === 'done' ? `<button class="btn" data-act="rebuild" title="Aplica o estilo salvo, sem gastar tokens">Refazer o documento com o estilo atual</button>` : ''}
        ${d.status === 'done' ? `<a class="btn" href="/api/videos/${d.id}/export.zip">Baixar documentação (.zip)</a>` : ''}
        ${d.status === 'done' && d.can_drop_original ? `<button class="btn" data-act="drop-original" title="Libera espaço no servidor. O resumo, a transcrição, os quadros e o documento continuam, e dá para refazer o resumo depois.">Apagar só o vídeo original (${fmtBytes(d.size)})</button>` : ''}
        <button class="btn danger" data-act="delete" ${d.status === 'processing' ? 'disabled' : ''}>Apagar</button>
      </div>`;
    if (d.status === 'done') renderTab();
  }

  function renderTab() {
    const d = detail; const box = $('#m-content'); if (!box) return;
    document.querySelectorAll('.tab').forEach((b) => b.classList.toggle('on', b.dataset.tab === tab));
    if (tab === 'resumo') {
      box.innerHTML = d.summary ? `<div class="md">${md(d.summary)}</div>` : '<p class="muted">Sem resumo. Marque “Montar o documento com resumo…” nas opções e use “Refazer só o resumo”.</p>';
    } else if (tab === 'transcricao') {
      if (!d.segments.length) { box.innerHTML = '<p class="muted">Sem transcrição para este arquivo.</p>'; return; }
      box.innerHTML = `<input class="find" id="find" type="search" placeholder="Procurar nesta transcrição…"><div id="segs"></div>`;
      const draw = (q) => {
        const rx = q ? new RegExp(q.replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi') : null;
        $('#segs').innerHTML = d.segments.filter((s) => !rx || (rx.lastIndex = 0, rx.test(s.text))).map((s) =>
          `<div class="seg"><button class="ts" data-seek="${s.start}">${fmtTime(s.start)}</button><span>${rx ? esc(s.text).replace(new RegExp(esc(q).replace(/[.*+?^${}()|[\]\\]/g, '\\$&'), 'gi'), (x) => `<mark>${x}</mark>`) : esc(s.text)}</span></div>`).join('') || '<p class="muted">Nada encontrado.</p>';
      };
      draw(''); $('#find').addEventListener('input', (e) => draw(e.target.value.trim()));
    } else if (tab === 'quadros') {
      box.innerHTML = d.frames.length ? `<div class="frames">${d.frames.map((f) => `<figure data-seek="${f.t}"><img loading="lazy" src="/files/${d.id}/${f.file}" alt="Quadro em ${fmtTime(f.t)}"><figcaption>${fmtTime(f.t)}</figcaption></figure>`).join('')}</div>` : '<p class="muted">Sem quadros extraídos.</p>';
    } else {
      const f = (name, label) => `<a href="/files/${d.id}/${name}?download=1">${label}</a>`;
      const items = [f('documento.md', 'Documento em texto (documento.md)'), f('transcript.txt', 'Transcrição com horários (.txt)'), f('transcript.srt', 'Legendas (.srt)')];
      if (d.docs && d.docs.html) items.unshift(f('documento.html', 'Documento em HTML, no estilo da empresa'));
      if (d.docs && d.docs.pdf) items.unshift(f('documento.pdf', 'Documento em PDF, no estilo da empresa'));
      if (d.summary) items.push(f('summary.md', 'Resumo (.md)'));
      if (d.compressed) items.push(f(d.compressed, 'Vídeo convertido (mp4)'));
      if (d.original) items.push(f(d.original, 'Arquivo original'));
      items.push(`<a href="/api/videos/${d.id}/export.zip?video=1">Tudo em .zip, com o mp4 convertido</a>`);
      box.innerHTML = `<div class="files">${items.join('')}</div>`;
    }
  }

  // ------------------------------------------------------------ eventos
  document.addEventListener('click', async (e) => {
    const t = e.target.closest('[data-open],[data-tab],[data-seek],[data-act],[data-retry-up]');
    if (!t) return;
    if (t.dataset.open) return openVideo(t.dataset.open);
    if (t.dataset.tab) { tab = t.dataset.tab; return renderTab(); }
    if (t.dataset.seek) { const p = $('#player'); if (p) { p.currentTime = Number(t.dataset.seek); p.play().catch(() => {}); p.scrollIntoView({ block: 'nearest' }); } return; }
    if (t.dataset.retryUp !== undefined) { const u = uploads[Number(t.dataset.retryUp)]; if (u) { u.status = 'wait'; renderUploads(); if (!uploading) runUploads(); } return; }
    if (t.dataset.act === 'retry') {
      try { await api(`/api/videos/${openId}/retry`, { method: 'POST', json: { options: readOptions() } }); await loadDetail(true); refresh(); } catch (err) { alert(err.message); }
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
      t.disabled = true; t.textContent = 'Refazendo…';
      try {
        const r = await api(`/api/videos/${openId}/rebuild-docs`, { method: 'POST' });
        if (!r.ok) alert((r.problems || []).join(' '));
        await loadDetail(true);
      } catch (err) { alert(err.message); }
    }
    if (t.dataset.act === 'delete' && confirm('Apagar este vídeo e toda a documentação dele? Não dá para desfazer.')) {
      try { await api(`/api/videos/${openId}`, { method: 'DELETE' }); closeModal(); refresh(); } catch (err) { alert(err.message); }
    }
  });
  document.addEventListener('keydown', (e) => {
    if (e.key === 'Escape' && openId) closeModal();
    if (e.key === 'Enter' && e.target.matches?.('.row')) openVideo(e.target.dataset.open);
  });
  $('#m-close').addEventListener('click', closeModal);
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
    ['DocRec', ['#4f46e5', '#1d2330', '#f59e0b', '#ffffff', '#1d2330', '#667085']],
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

  // ------------------------------------------------------------ início
  (async () => {
    loadOptions();
    try { cfg = await api('/api/config'); } catch { /* usa padrão */ }
    applyConfig();
    route();
    refresh();
    setInterval(() => { if (!query) refresh(); if (openId && detail && !['done', 'error'].includes(detail.status)) loadDetail(false); }, 2000);
  })();
})();
