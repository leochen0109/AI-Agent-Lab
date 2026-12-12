/* 万镜 Agent · 本地版 — single-file vanilla JS front-end */
const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => [...r.querySelectorAll(s)];
const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
const S = {
  meta: null, pid: null, proj: null, rev: -1, tab: null, userTab: false, panelSig: '', chatSig: '',
  scriptEdit: false, poll: null, lastPid: localStorage.getItem('lastPid') || '',
  draft: { text: '', mode: 'create', skill: '', atts: [], files: [] },
  homeCat: '全部',
};
const SHOT_SIZES = ['大远景','远景','全景','中景','近景','特写','大特写'];
const ANGLES = ['平视','俯视','仰视','鸟瞰','过肩','主观视角','荷兰角'];
const MOVES = ['固定','缓慢推进','拉远','左摇','右摇','跟拍','环绕','升降','手持'];
const TRANS = ['切','淡入','淡出','叠化'];
const MODES = [['create','✦ 创作'],['video','▶ 视频'],['image','▣ 图片'],['music','♪ 音乐']];
// Homepage covers are static assets keyed by skill id (spec §3); a missing one shows a neutral fallback.

async function api(method, url, body, isForm) {
  const opt = { method, headers: {} };
  if (body !== undefined) {
    if (isForm) opt.body = body;
    else { opt.body = JSON.stringify(body); opt.headers['Content-Type'] = 'application/json'; }
  }
  const r = await fetch(url, opt);
  let data = null;
  try { data = await r.json(); } catch { data = null; }
  if (!r.ok) throw new Error((data && data.detail) || `HTTP ${r.status}`);
  return data;
}
function toast(msg, ms = 2600) {
  const t = document.createElement('div'); t.className = 'toast'; t.textContent = msg;
  document.body.appendChild(t); setTimeout(() => t.remove(), ms);
}
function lightbox(src, video) {
  const d = document.createElement('div'); d.className = 'lightbox';
  d.innerHTML = video ? `<video src="${src}" controls autoplay></video>` : `<img src="${src}">`;
  d.onclick = e => { if (e.target === d || !video) d.remove(); };
  document.body.appendChild(d);
}
const F = (rel, pid = S.pid) => rel ? `/files/${pid}/${rel.split('/').map(encodeURIComponent).join('/')}` : '';
function pickFiles(accept, multiple = true) {
  return new Promise(res => {
    const inp = $('#filepick'); inp.value = ''; inp.accept = accept || ''; inp.multiple = multiple;
    inp.onchange = () => res([...inp.files]); inp.click();
  });
}
// minimal, safe markdown for agent replies: **bold**, `code`, # headings, - / 1. lists
function md(text) {
  const inline = t => esc(t).replace(/\*\*(.+?)\*\*/g, '<b>$1</b>').replace(/`([^`]+)`/g, '<code>$1</code>');
  const out = []; let list = null;
  for (const raw of String(text || '').split('\n')) {
    const line = raw.trimEnd();
    const li = line.match(/^\s*(?:[-*•]|\d+[.)])\s+(.*)$/);
    if (li) { if (!list) { list = []; } list.push(`<li>${inline(li[1])}</li>`); continue; }
    if (list) { out.push(`<ul>${list.join('')}</ul>`); list = null; }
    const h = line.match(/^#{1,4}\s+(.*)$/);
    if (h) out.push(`<div class="mdh">${inline(h[1])}</div>`);
    else if (line.trim()) out.push(`<p>${inline(line)}</p>`);
  }
  if (list) out.push(`<ul>${list.join('')}</ul>`);
  return out.join('');
}
function ago(ts) { const d = (Date.now() / 1000 - ts); if (d < 60) return '刚刚'; if (d < 3600) return Math.floor(d / 60) + ' 分钟前'; if (d < 86400) return Math.floor(d / 3600) + ' 小时前'; return new Date(ts * 1000).toLocaleDateString(); }

// ============================================================ router
async function boot() {
  S.meta = await api('GET', '/api/meta');
  renderFoot();
  window.addEventListener('hashchange', route);
  route();
}
// V5.1 (VA51-1): media mode as a cost-safety pill; project-level mock override wins inside a project
function modePill(mode, override) {
  if (mode === 'real') return `<span class="mpill real" title="会调用付费的图像 / 视频 / 配音模型">● 真实模型</span>`;
  if (override === 'mock') return `<span class="mpill pmock" title="本项目单独设为模拟媒体，不产生媒体费用">● 项目模拟 · ¥0</span>`;
  return `<span class="mpill mock" title="全局模拟媒体：画面为占位图，不产生媒体费用">● 模拟媒体 · ¥0</span>`;
}
const fmtK = n => (n || 0) < 1000 ? String(n || 0) : ((n || 0) / 1000).toFixed(1) + 'k';
function usagePill(p) {
  const u = p && p.llm_usage;
  if (!u || !(u.calls > 0)) return '';
  const tok = (u.input_tokens || 0) + (u.output_tokens || 0);
  return `<span class="upill" title="大模型累计：输入 ${u.input_tokens || 0} · 输出 ${u.output_tokens || 0} tokens">${u.calls} 次调用 · ${fmtK(tok)} tokens</span>`;
}
// V5.1 (VA51-4): hard rule findings only; reviewer opinions (review_*) never block
const CHECK_TAB = { script: 'script', anchors: 'anchors', storyboard: 'storyboard', prompts: 'storyboard' };
function hardChecks(p) {
  if (!p || !p.checks || typeof p.checks !== 'object') return null;
  return Object.entries(p.checks).flatMap(([k, v]) => (Array.isArray(v) ? v : []).map(i => ({ ...i, stage: k })))
    .filter(i => i && i.code && !String(i.code).startsWith('review_'));
}
function checksPill(p) {
  const hard = hardChecks(p);
  if (hard === null) return '';
  if (!hard.length) return `<span class="cpill ok" title="规则校验（剧本 / 主体 / 分镜 / 提示词）没有未解决的硬性问题">✓ 工作流校验通过</span>`;
  const tip = hard.slice(0, 6).map(i => `${i.where}：${i.message}`).join('\n') + (hard.length > 6 ? `\n另有 ${hard.length - 6} 条` : '');
  return `<button class="cpill warn" id="checksJump" title="${esc(tip)}">⚠ ${hard.length} 项校验提示</button>`;
}
function jumpToChecks() {
  const p = S.proj; const hard = hardChecks(p) || [];
  const first = hard[0];
  S.tab = p.shots && p.shots.length ? 'storyboard' : (CHECK_TAB[first && first.stage] || 'storyboard');
  S.userTab = true; S.panelSig = ''; renderTabs(); renderPanel();
  const box = document.querySelector('#pbody .warnbox');
  if (box) { box.scrollIntoView({ behavior: 'smooth', block: 'start' }); box.classList.add('flash'); setTimeout(() => box.classList.remove('flash'), 1400); }
}
function renderFoot() {
  const st = S.meta.settings;
  const p = S.pid && S.proj && S.proj.id === S.pid ? S.proj : null;
  $('#foot').innerHTML = `生成模式<br>${modePill(st._media_effective)}
    ${p && (p.media_mode_override === 'mock' || p.media_mode !== st._media_effective) ? `<br><span class="fsub">当前项目</span><br>${modePill(p.media_mode, p.media_mode_override)}` : ''}
    <br><span style="display:inline-block;margin-top:6px">${st._llm_ready ? '大模型已配置' : '<a href="#/settings" style="color:var(--warn)">⚠ 未配置大模型 Key</a>'}</span>`;
}
function route() {
  const h = location.hash.replace(/^#\/?/, '') || 'home';
  const [r, arg] = h.split('/');
  if (S.fxStop) { S.fxStop(); S.fxStop = null; }          // V6.2: the home animation stops when the page changes
  $$('.nav a').forEach(a => a.classList.toggle('on', a.dataset.r === r));
  clearInterval(S.poll); S.poll = null;
  if (r !== 'agent') { S.pid = null; renderFoot(); }
  if (r === 'home') return renderHome();
  if (r === 'agent') {
    const pid = arg || S.lastPid;
    if (!pid) return renderHome();
    if (!arg) { location.hash = `#/agent/${pid}`; return; }
    return openWorkspace(pid);
  }
  if (r === 'projects') return renderProjects();
  if (r === 'assets') return renderAssets();
  if (r === 'settings') return renderSettings();
  renderHome();
}

// ============================================================ composer (shared)
function composerHTML(big) {
  const d = S.draft;
  const skill = S.meta.skills.find(s => s.id === d.skill);
  const st = S.meta.styles;
  const home = big;
  return `<div class="composer ${big ? 'big' : ''}" id="composer">
    <div class="modes">${MODES.map(([k, v]) => `<button data-mode="${k}" class="${d.mode === k ? 'on' : ''}">${v}</button>`).join('')}</div>
    <div class="attach" id="attachList">${attachHTML()}</div>
    <textarea id="cin" placeholder="${d.mode === 'music' ? '上传一段音乐作为配乐，或描述你想要的视频' : '使用 “/” 调用技能，例如 “/短剧创作”。或者输入创意、粘贴剧本、上传商品图……'}">${esc(d.text)}</textarea>
    <div class="crow">
      <button class="iconbtn" id="cup" title="上传图片 / 剧本txt / 音乐">＋</button>
      ${skill ? `<span class="pill on">/${esc(skill.name)} <a id="cskillx" style="cursor:pointer">✕</a></span>` : ''}
      ${home ? `<select id="caspect" title="画幅"><option value="">画幅 自动</option>${['16:9','9:16','1:1'].map(a => `<option ${d.aspect === a ? 'selected' : ''}>${a}</option>`).join('')}</select>
      <select id="cdur" title="时长"><option value="">时长 自动</option>${[15,30,45,60,90,120].map(a => `<option value="${a}" ${+d.duration === a ? 'selected' : ''}>${a} 秒</option>`).join('')}</select>
      <select id="cstyle" title="风格"><option value="">风格 自动</option>${st.map(s => `<option value="${s.id}" ${d.style === s.id ? 'selected' : ''}>${esc(s.name_zh)}</option>`).join('')}</select>
      <select id="clang" title="语言 / Language"><option value="">语言 自动</option><option value="zh" ${d.language === 'zh' ? 'selected' : ''}>中文</option><option value="en" ${d.language === 'en' ? 'selected' : ''}>English</option></select>` : ''}
      ${modelBadge('pill')}
      ${!home && S.proj && S.proj.running ? `<button class="stop" id="cstop">■ 停止</button>` : `<button class="send" id="csend" title="发送 (Ctrl+Enter)">➤</button>`}
    </div>
  </div>`;
}
function attachHTML() {
  return S.draft.atts.map((a, i) => `<span class="a">${a.kind === 'image' ? `<img src="${a.preview || F(a.path)}">` : a.kind === 'audio' ? '♪' : '📄'}
    ${esc(a.name)}<button data-rm="${i}">✕</button></span>`).join('');
}
function bindComposer(onSend) {
  const root = $('#composer'); if (!root) return;
  const ta = $('#cin', root);
  ta.oninput = () => { S.draft.text = ta.value; skillMenu(ta); };
  ta.onkeydown = e => {
    const menu = $('.skillmenu', root);
    if (menu && (e.key === 'Enter' || e.key === 'Tab')) { e.preventDefault(); const a = $('.act', menu) || $('div', menu); a && a.click(); return; }
    if (menu && (e.key === 'ArrowDown' || e.key === 'ArrowUp')) {
      e.preventDefault(); const items = $$('div', menu); let i = items.findIndex(x => x.classList.contains('act'));
      items.forEach(x => x.classList.remove('act')); i = (i + (e.key === 'ArrowDown' ? 1 : -1) + items.length) % items.length; items[i].classList.add('act'); return;
    }
    if (e.key === 'Escape' && menu) { menu.remove(); return; }
    if (e.key === 'Enter' && (e.ctrlKey || e.metaKey || !e.shiftKey) && !e.isComposing) { e.preventDefault(); onSend(); }
  };
  $$('[data-mode]', root).forEach(b => b.onclick = () => { S.draft.mode = b.dataset.mode; rerenderComposer(onSend); });
  $('#csend', root) && ($('#csend', root).onclick = onSend);
  $('#cstop', root) && ($('#cstop', root).onclick = () => api('POST', `/api/projects/${S.pid}/cancel`).then(() => toast('正在停止…')));
  $('#cskillx', root) && ($('#cskillx', root).onclick = () => { S.draft.skill = ''; rerenderComposer(onSend); });
  $('#caspect', root) && ($('#caspect', root).onchange = e => S.draft.aspect = e.target.value);
  $('#cdur', root) && ($('#cdur', root).onchange = e => S.draft.duration = e.target.value);
  $('#cstyle', root) && ($('#cstyle', root).onchange = e => S.draft.style = e.target.value);
  $('#clang', root) && ($('#clang', root).onchange = e => S.draft.language = e.target.value);
  $('#cup', root).onclick = async () => {
    const files = await pickFiles('image/*,.txt,.md,audio/*');
    for (const f of files) {
      const kind = f.type.startsWith('image') ? 'image' : f.type.startsWith('audio') ? 'audio' : 'text';
      if (S.pid) {
        const fd = new FormData(); fd.append('file', f);
        try { const it = await api('POST', `/api/projects/${S.pid}/upload`, fd, true); S.draft.atts.push(it); } catch (e) { toast(e.message); }
      } else {
        S.draft.atts.push({ name: f.name, kind, preview: kind === 'image' ? URL.createObjectURL(f) : '', file: f });
      }
    }
    $('#attachList').innerHTML = attachHTML(); bindAttachRm(onSend);
  };
  bindAttachRm(onSend);
}
function bindAttachRm(onSend) { $$('#attachList [data-rm]').forEach(b => b.onclick = () => { S.draft.atts.splice(+b.dataset.rm, 1); $('#attachList').innerHTML = attachHTML(); bindAttachRm(onSend); }); }
function rerenderComposer(onSend) { const c = $('#composer'); if (!c) return; c.outerHTML = composerHTML(!S.pid); bindComposer(onSend); }
function skillMenu(ta) {
  const root = $('#composer'); $('.skillmenu', root)?.remove();
  const m = ta.value.match(/(^|\s)\/([^\s/]*)$/); if (!m) return;
  const q = m[2];
  const list = S.meta.skills.filter(s => !q || s.name.includes(q) || s.id.includes(q));
  if (!list.length) return;
  const menu = document.createElement('div'); menu.className = 'skillmenu';
  menu.innerHTML = list.map((s, i) => `<div data-sk="${s.id}" class="${i === 0 ? 'act' : ''}"><span>/${esc(s.name)}</span><small>${esc(s.tagline)}</small></div>`).join('');
  root.appendChild(menu);
  $$('[data-sk]', menu).forEach(d => d.onclick = () => {
    S.draft.skill = d.dataset.sk; S.draft.text = ta.value.replace(/(^|\s)\/[^\s/]*$/, '$1').trimStart();
    applySkillDefaults(S.draft.skill);
    rerenderComposer(S.pid ? sendWorkspace : sendHome); $('#cin').focus();
  });
}
function applySkillDefaults(id) {
  const s = S.meta.skills.find(x => x.id === id); if (!s || S.pid) return;
  S.draft.aspect = s.defaults.aspect; S.draft.duration = s.defaults.target_duration; S.draft.style = s.defaults.style_id;
}

// ============================================================ home
async function renderHome() {
  const cats = ['全部', ...new Set(S.meta.skills.map(s => s.category))];
  const skills = S.meta.skills.filter(s => S.homeCat === '全部' || s.category === S.homeCat);
  if (S.fxStop) { S.fxStop(); S.fxStop = null; }
  $('#main').innerHTML = `<div class="home">
    <div class="hero"><h1>你想创作什么，告诉 Agent</h1></div>
    <div class="cwrap">${window.VAFX ? VAFX.mascot() : ''}${composerHTML(true)}</div>
    <div class="chips">${S.meta.skills.slice(0, 5).map(s => `<span class="pill" data-skill="${s.id}">/ ${esc(s.name)}</span>`).join('')}
      <span class="pill" id="moreSkills">更多技能 ›</span></div>
    <div class="tabs">${cats.map(c => `<button class="${c === S.homeCat ? 'on' : ''}" data-cat="${esc(c)}">${esc(c)}</button>`).join('')}</div>
    <div class="tgrid">${skills.map((s, i) => `<div class="tcard" data-tpl="${s.id}" data-skill-id="${s.id}"><div class="cov ${s.cover ? '' : 'nocover'}">
        ${s.cover ? `<img src="${esc(s.cover)}" alt="${esc(s.cover_alt || s.name + '封面')}" ${i < 3 ? 'fetchpriority="high"' : 'loading="lazy"'} decoding="async" onerror="this.parentNode.classList.add('nocover');this.remove()">` : ''}
        <span class="cname">${esc(s.name)}</span></div>
      <div class="meta"><b>${esc(s.tagline)}</b><span>例：${esc(s.example)}</span></div></div>`).join('')}</div>
    <h3 class="sec">最近项目</h3><div class="pgrid" id="recent"></div>
  </div>
  <section class="fxhero" aria-label="一句话拍成短片">
    <canvas id="fxc" aria-hidden="true"></canvas>
    <h2>一句话 · 拍成短片</h2>
    <form class="fxbar" id="fxbar"><button type="button" class="iconbtn" id="fxup" title="上传图片 / 剧本txt / 音乐">＋</button>
      <label for="fxin" class="sr">创作需求</label><input id="fxin" placeholder="输入创意或粘贴剧本，回车开始创作" autocomplete="off">
      <button class="send" type="submit" title="开始创作">➤</button></form>
    <div class="fxnote">内容由 AI 生成，请谨慎甄别</div>
  </section>`;
  bindComposer(sendHome);
  if (window.VAFX) S.fxStop = VAFX.mount($('#fxc'));
  $('#fxup').onclick = () => $('#cup') && $('#cup').click();
  $('#fxbar').onsubmit = e => { e.preventDefault(); const v = $('#fxin').value.trim(); if (!v) return $('#fxin').focus(); S.draft.text = v; const ta = $('#cin'); if (ta) ta.value = v; sendHome(); };
  $$('[data-skill]').forEach(p => p.onclick = () => { S.draft.skill = p.dataset.skill; applySkillDefaults(p.dataset.skill); renderHome(); });
  $('#moreSkills').onclick = () => { const ta = $('#cin'); ta.value = '/'; S.draft.text = '/'; ta.focus(); skillMenu(ta); };
  $$('[data-cat]').forEach(b => b.onclick = () => { S.homeCat = b.dataset.cat; renderHome(); });
  $$('[data-tpl]').forEach(c => c.onclick = () => {
    const s = S.meta.skills.find(x => x.id === c.dataset.tpl); S.draft.skill = s.id; S.draft.text = s.example; applySkillDefaults(s.id); renderHome(); $('#cin').focus();
  });
  const list = await api('GET', '/api/projects');
  $('#recent').innerHTML = list.slice(0, 8).map(projCard).join('') || '<div class="stat">还没有项目，从上面开始创作吧。</div>';
  bindProjCards();
}
function projCard(p) {
  return `<div class="pcard" data-open="${p.id}"><div class="th" style="background-image:url('${p.cover ? F(p.cover, p.id) : ''}')"></div>
    <div class="t">${esc(p.title || '未命名')}<small>${p.shots} 个镜头 · ${p.has_video ? '已出片' : '制作中'} · ${p.has_video && p.made_at ? '出片于 ' + ago(p.made_at) : ago(p.updated_at)}</small></div>
    <button class="del" data-delp="${p.id}">删除</button></div>`;
}
function bindProjCards() {
  $$('[data-open]').forEach(c => c.onclick = e => { if (e.target.dataset.delp) return; location.hash = `#/agent/${c.dataset.open}`; });
  $$('[data-delp]').forEach(b => b.onclick = async () => { if (!confirm('删除这个项目及其所有素材？')) return; await api('DELETE', `/api/projects/${b.dataset.delp}`); route(); });
}
async function sendHome() {
  const d = S.draft;
  const text = d.text.trim();
  if (!text && !d.atts.length) return toast('先说说你想做什么吧');
  if (!S.meta.settings._llm_ready) { toast('请先在「设置」里填写 API Key'); location.hash = '#/settings'; return; }
  const body = { brief: text, skill: d.skill };
  if (d.aspect) body.aspect = d.aspect;
  if (d.duration) body.target_duration = +d.duration;
  if (d.style) body.style_id = d.style;
  if (d.language) body.language = d.language;
  const { id } = await api('POST', '/api/projects', body);
  const paths = [];
  for (const a of d.atts) {
    if (!a.file) continue;
    const fd = new FormData(); fd.append('file', a.file);
    const it = await api('POST', `/api/projects/${id}/upload`, fd, true); paths.push(it.path);
  }
  await api('POST', `/api/projects/${id}/chat`, { text, mode: d.mode, skill: d.skill, attachments: paths });
  S.draft = { text: '', mode: 'create', skill: '', atts: [], files: [] };
  location.hash = `#/agent/${id}`;
}

// ============================================================ workspace
async function openWorkspace(pid) {
  S.pid = pid; S.rev = -1; S.panelSig = ''; S.chatSig = ''; S.tab = null; S.userTab = false; S.scriptEdit = false;
  localStorage.setItem('lastPid', pid); S.lastPid = pid;
  S.draft.atts = []; S.draft.text = '';
  try { S.proj = await api('GET', `/api/projects/${pid}`); } catch { toast('项目不存在'); location.hash = '#/home'; return; }
  S.rev = S.proj.rev;
  $('#main').innerHTML = `<div class="ws">
    <section class="chatcol">
      <div class="chathead"><input id="ptitle" value="${esc(S.proj.title)}"><span class="hpills" id="hpills"></span></div>
      <div class="msgs" id="msgs"></div>
      <div class="quick" id="quick"></div>
      <div id="compWrap"></div>
    </section>
    <section class="panel">
      <div class="ptabs" id="ptabs"></div>
      <div class="pbody" id="pbody"></div>
    </section></div>`;
  $('#ptitle').onchange = e => api('PATCH', `/api/projects/${pid}/settings`, { title: e.target.value });
  $('#compWrap').innerHTML = composerHTML(false); bindComposer(sendWorkspace);
  renderAll(true);
  bindPanel();
  S.poll = setInterval(poll, 1200);
}
async function poll() {
  if (!S.pid) return;
  try {
    const r = await api('GET', `/api/projects/${S.pid}?rev=${S.rev}`);
    if (r.unchanged) return;
    const wasRunning = S.proj && S.proj.running;
    S.proj = r; S.rev = r.rev;
    renderAll(wasRunning !== r.running);
    if (wasRunning && !r.running) { S.meta = await api('GET', '/api/meta'); renderFoot(); }
  } catch (e) { /* server restarting */ }
}
function autoTab() {
  const p = S.proj;
  if (p.output && p.output.video && !p.output.stale) return 'film';
  if (p.shots.length) return 'storyboard';
  if (p.anchors.length) return 'anchors';
  if (p.script) return 'script';
  if (p.quick && p.quick.length) return 'film';
  return 'script';
}
// V5.3 (VA53-2): the models actually in use; "自动回退" only when the user allowed fallback
function modelBadge(cls) {
  const st = (S.meta && S.meta.settings) || {};
  const llmM = st.llm_model || '?', vid = st.video_model || '?';
  const fb = st.allow_model_fallback ? ' · 自动回退' : '';
  return `<span class="${cls}" title="在「设置」里选择模型。${st.allow_model_fallback ? '已允许失败时自动换用备用模型' : '只使用所选模型，失败时直接报错'}">⚙ LLM ${esc(llmM)} · Video ${esc(vid)}${fb}</span>`;
}
function renderHeaderPills() {
  const p = S.proj; const box = $('#hpills');
  if (!box) return;
  const html = checksPill(p) + usagePill(p) + modelBadge('mbadge') + modePill(p.media_mode, p.media_mode_override);
  if (box.dataset.sig !== html) {
    box.innerHTML = html; box.dataset.sig = html;
    const j = $('#checksJump'); if (j) j.onclick = jumpToChecks;
    renderFoot();
  }
}
function renderAll(composerToo) {
  const p = S.proj;
  renderHeaderPills();
  if (!S.userTab || !S.tab) S.tab = autoTab();
  renderChat();
  renderTabs();
  renderPanel();
  if (composerToo) { $('#compWrap').innerHTML = composerHTML(false); bindComposer(sendWorkspace); }
}
async function sendWorkspace() {
  const d = S.draft; const text = d.text.trim();
  if (!text && !d.atts.length) return;
  try {
    await api('POST', `/api/projects/${S.pid}/chat`, { text, mode: d.mode, skill: d.skill, attachments: d.atts.map(a => a.path) });
    S.draft.text = ''; S.draft.atts = []; S.userTab = false;
    S.proj.running = true; $('#compWrap').innerHTML = composerHTML(false); bindComposer(sendWorkspace);
    poll();
  } catch (e) { toast(e.message); }
}

// ------------------------------------------------------------ chat
const TOOL_ICON = { running: '', done: '✓', failed: '!', cancelled: '–' };
function summarize(e) {
  const r = e.result || {};
  if (r.error) return `<div class="res e">${esc(r.error)}</div>`;
  let s = '';
  switch (e.name) {
    case 'write_script': s = `《${r.title || ''}》${r.logline ? ' · ' + r.logline : ''}\n${r.scenes} 场 · ${r.lines} 行${r.style ? ' · 风格：' + r.style : ''}`; break;
    case 'design_anchors': s = (r.anchors || []).map(a => `${a.type === 'character' ? '👤' : a.type === 'scene' ? '🏞' : '🎁'} ${a.name}`).join('  '); break;
    case 'plan_storyboard': s = `${r.shots} 个镜头 · 共 ${r.total_duration}s`; break;
    case 'assemble_film': s = `成片 ${r.duration}s · ${r.shots} 镜（${r.real_video_shots} 镜为模型生成视频）`; break;
    case 'run_production': {
      const f = r.film; s = [r.anchors && `设定图 ${r.anchors.rendered}`, r.storyboard && `分镜 ${r.storyboard.shots} 镜`, r.keyframes && `首帧 ${r.keyframes.rendered}`,
        r.videos && `视频 ${r.videos.rendered}`, f && `成片 ${f.duration}s`].filter(Boolean).join(' · ');
      const errs = Object.values(r).flatMap(x => (x && x.errors) || []); if (errs.length) s += `\n⚠ ${errs.slice(0, 2).join('\n⚠ ')}`; break;
    }
    case 'quick_image': return `<div class="thumbs"><img src="${F(r.image)}" onclick="lightbox(this.src)"></div>`;
    case 'quick_video': return `<div class="thumbs"><video src="${F(r.video)}" controls></video></div>`;
    default:
      if (r.rendered !== undefined) s = `完成 ${r.rendered}${r.failed ? `，失败 ${r.failed}` : ''}${r.mode === 'mock' ? '（模拟）' : ''}` + (r.errors && r.errors.length ? `\n⚠ ${r.errors.join('\n⚠ ')}` : '');
      else if (r.lines !== undefined) s = `配音 ${r.lines} 条${r.failed ? `，失败 ${r.failed}` : ''}`;
      else if (r.video) s = `成片 ${r.duration}s`;
  }
  return s ? `<div class="res">${esc(s)}</div>` : '';
}
function renderChat() {
  const p = S.proj;
  const sig = JSON.stringify(p.chat) + p.running;
  if (sig === S.chatSig) return; S.chatSig = sig;
  const box = $('#msgs'); const atBottom = box.scrollHeight - box.scrollTop - box.clientHeight < 80;
  const html = p.chat.map(e => {
    if (e.role === 'user') {
      const sk = S.meta.skills.find(s => s.id === e.skill);
      return `<div class="msg user"><div><div class="who" style="text-align:right">${[sk ? '/' + esc(sk.name) : '', e.mode && e.mode !== 'create' ? MODES.find(m => m[0] === e.mode)[1] : ''].filter(Boolean).join(' · ')}</div>
        <div class="bubble">${esc(e.text)}${(e.attachments || []).map(a => a.kind === 'image' ? `<br><img src="${F(a.path)}" style="max-height:90px;border-radius:8px;margin-top:6px">` : `<br>📎 ${esc(a.name)}`).join('')}</div></div></div>`;
    }
    if (e.role === 'assistant') return `<div class="msg assistant"><div><div class="who">万镜 Agent</div><div class="bubble md ${e.error ? 'err' : ''}">${md(e.text)}</div></div></div>`;
    const pr = e.progress; const pct = pr && pr.total ? Math.round(pr.done / pr.total * 100) : 0;
    const el = e.elapsed !== undefined ? `${e.elapsed}s` : (e.status === 'running' ? `${Math.round(Date.now() / 1000 - e.started)}s` : '');
    return `<div class="tool"><div class="h"><span class="st ${e.status}">${TOOL_ICON[e.status] || ''}</span><b>${esc(e.label)}</b><span class="el">${el}</span></div>
      ${e.status === 'running' && pr ? `<div class="bar"><i style="width:${pct}%"></i></div><div class="res">${esc(pr.label)} ${pr.done}/${pr.total}</div>` : ''}
      ${e.status !== 'running' ? summarize(e) : ''}</div>`;
  }).join('');
  box.innerHTML = html || `<div class="empty"><b>告诉 Agent 你想做什么</b>例如：做一个 60 秒的国风短剧，雨夜狐仙借伞</div>`;
  if (p.running) box.innerHTML += `<div class="tool"><div class="h"><span class="st running"></span>Agent 思考中…</div></div>`;
  if (atBottom || p.running) box.scrollTop = box.scrollHeight;
  const q = [];
  if (!p.running) {
    if (!p.script) q.push('一键成片', '先出剧本给我看看');
    else if (!p.output || !p.output.video) q.push('继续，一键成片', '把画风换成国风动漫', '先只做分镜');
    else q.push(p.output.stale ? '重新合成成片' : '台词再有张力一点', '把第2个镜头改成特写', '换成竖屏 9:16 重做');
  }
  $('#quick').innerHTML = q.map(t => `<span class="pill" data-q="${esc(t)}">${esc(t)}</span>`).join('');
  $$('[data-q]').forEach(b => b.onclick = () => { S.draft.text = b.dataset.q; sendWorkspace(); });
}

// ------------------------------------------------------------ panel
const TABS = [['script', '剧本'], ['anchors', '主体'], ['storyboard', '故事板'], ['review', 'QA 审核'], ['ab', '新旧版对比'], ['film', '成片'], ['assets', '素材'], ['psettings', '项目设置']];
const hasSource = p => !!(p.source_project || p.v1_source_id);
function renderTabs() {
  const p = S.proj;
  const n = { anchors: p.anchors.length, storyboard: p.shots.length, review: p.shots.filter(x => stOf(x) === 'Needs Review').length };
  $('#ptabs').innerHTML = TABS.filter(([k]) => k !== 'ab' || hasSource(p)).map(([k, v]) => `<button data-tab="${k}" class="${S.tab === k ? 'on' : ''}">${v}${n[k] ? `<span class="n">${n[k]}</span>` : ''}</button>`).join('') +
    `<div class="right">${p.running ? '<span class="tag run">Agent 工作中</span>' : ''}</div>`;
  $$('[data-tab]').forEach(b => b.onclick = () => { S.tab = b.dataset.tab; S.userTab = true; S.panelSig = ''; renderTabs(); renderPanel(); });
}
function editing() {
  const a = document.activeElement;
  if (a && $('#pbody') && $('#pbody').contains(a) && ['INPUT', 'TEXTAREA', 'SELECT'].includes(a.tagName)) return true;
  return $$('#pbody video').some(v => !v.paused);
}
function renderPanel(force) {
  const p = S.proj;
  const sig = JSON.stringify([S.tab, p.cost, p.runs, S.tab === 'ab' ? null : p.ab, p.script, p.anchors, p.shots, p.segments, p.review_modes, p.output, p.settings, p.quick, p.bgm, p.running, S.scriptEdit, p.media_mode]);
  if (!force && sig === S.panelSig) return;
  if (!force && editing()) return;
  S.panelSig = sig;
  const body = $('#pbody'); const st = body.scrollTop;
  body.innerHTML = stagesHTML() + ({ script: scriptHTML, anchors: anchorsHTML, storyboard: boardHTML, film: filmHTML, review: reviewHTML, ab: abHTML, assets: assetsHTML, psettings: psettingsHTML }[S.tab] || scriptHTML)();
  body.scrollTop = st;
}
const disabled = () => S.proj.running ? 'disabled' : '';

// ---- live production stage tracker
const isNative = (p = S.proj) => !!(p && p.settings && p.settings.pipeline === 'native');
const RM = { auto_pass: ['ok', '自动通过'], auto_fixed: ['ok', '已自动修复'], needs_user: ['warn', '需人工确认'],
  user_confirmed: ['', '人工已确认'], pending: ['', '未执行'] };
function reviewStrip(p) {
  const rm = p.review_modes || [];
  if (!rm.length) return '';
  return `<div class="rmstrip" title="每个环节的审核方式（V6 A8）">${rm.map(m => { const [c, t] = RM[m.mode] || ['', m.mode];
    return `<span class="rm"><b>${esc(m.label)}</b><span class="tag ${c}" title="${esc(m.note)}">${t}</span>${m.advisory ? `<em title="评审意见，不阻断">${m.advisory} 条建议</em>` : ''}</span>`; }).join('')}</div>`;
}
function nativeStagesHTML() {
  const p = S.proj, an = p.anchors, sg = p.segments || [];
  const st = [
    ['剧本', p.script ? 1 : 0, 1, false, 0],
    ['主体', an.filter(a => a.image).length, an.length, an.some(a => (a.status || {}).image === 'running'), an.filter(a => (a.status || {}).image === 'failed').length],
    ['片段分镜', sg.length ? 1 : 0, 1, false, 0],
    ['片段视频', sg.filter(g => g.status === 'done').length, sg.length, sg.some(g => g.status === 'running'), sg.filter(g => g.status === 'failed').length],
    ['成片', p.output && p.output.video && !p.output.stale ? 1 : 0, 1, false, 0],
  ];
  const cur = p.chat.slice().reverse().find(e => e.role === 'tool' && e.status === 'running');
  return `<div class="stages">${st.map(([n, d, t, r, f]) => {
    const cls = r ? 'run' : (t && d >= t ? 'ok' : d ? 'part' : '');
    return `<div class="stg ${cls}"><b>${n}</b><span>${t > 1 || n === '片段视频' || n === '主体' ? `${d}/${t}` : (d ? '✓' : '—')}</span>${f ? `<em>${f} 失败</em>` : ''}</div>`;
  }).join('<i class="arr">›</i>')}</div>${reviewStrip(p)}
  ${cur ? `<div class="nowbar"><span class="st running"></span>${esc(cur.label)}${cur.progress ? ` · ${esc(cur.progress.label)} ${cur.progress.done}/${cur.progress.total}` : ''}<span class="stat" style="margin-left:auto">${Math.round(Date.now() / 1000 - cur.started)}s</span></div>` : ''}`;
}
function stagesHTML() {
  if (isNative()) return nativeStagesHTML();
  const p = S.proj, sh = p.shots, an = p.anchors;
  const cnt = (arr, f) => arr.filter(f).length;
  const run = (arr, k) => arr.some(x => (x.status || {})[k] === 'running');
  const fail = (arr, k) => arr.filter(x => (x.status || {})[k] === 'failed').length;
  const voiced = sh.filter(s => s.dialogue || s.narration);
  const st = [
    ['剧本', p.script ? 1 : 0, 1, false, 0],
    ['主体', cnt(an, a => a.image), an.length, run(an, 'image'), fail(an, 'image')],
    ['分镜', sh.length ? 1 : 0, 1, false, 0],
    ['首帧', cnt(sh, s => s.keyframe), sh.length, run(sh, 'keyframe'), fail(sh, 'keyframe')],
    ['配音', cnt(voiced, s => s.audio || s.narr_audio), voiced.length, false, 0],
    ['视频', cnt(sh, s => s.video_real), sh.length, run(sh, 'video'), fail(sh, 'video')],
    ['成片', p.output && p.output.video && !p.output.stale ? 1 : 0, 1, false, 0],
  ];
  const cur = p.chat.slice().reverse().find(e => e.role === 'tool' && e.status === 'running');
  return `<div class="stages">${st.map(([n, d, t, r, f]) => {
    const cls = r ? 'run' : (t && d >= t ? 'ok' : d ? 'part' : '');
    return `<div class="stg ${cls}"><b>${n}</b><span>${t > 1 || n === '首帧' || n === '视频' || n === '主体' || n === '配音' ? `${d}/${t}` : (d ? '✓' : '—')}</span>${f ? `<em>${f} 失败</em>` : ''}</div>`;
  }).join('<i class="arr">›</i>')}</div>
  ${cur ? `<div class="nowbar"><span class="st running"></span>${esc(cur.label)}${cur.progress ? ` · ${esc(cur.progress.label)} ${cur.progress.done}/${cur.progress.total}` : ''}<span class="stat" style="margin-left:auto">${Math.round(Date.now() / 1000 - cur.started)}s</span></div>` : ''}`;
}

// ---- every generated asset, previewable + downloadable
function assetsHTML() {
  const p = S.proj; const rows = [];
  p.anchors.forEach(a => (a.history || (a.image ? [a.image] : [])).forEach((h, i) => rows.push({ kind: 'image', grp: '主体设定图', name: `${a.name}${i ? ' v' + (i + 1) : ''}`, path: h })));
  p.shots.forEach(s => {
    (s.history || (s.keyframe ? [s.keyframe] : [])).forEach((h, i) => rows.push({ kind: 'image', grp: '分镜首帧', name: `${s.id}${i ? ' v' + (i + 1) : ''}`, path: h }));
    (s.history_video || (s.video ? [s.video] : [])).forEach((h, i) => rows.push({ kind: 'video', grp: '镜头视频', name: `${s.id}${i ? ' v' + (i + 1) : ''}${s.video === h ? (s.video_real ? ' · AI' : ' · 动态分镜') : ''}`, path: h }));
    if (s.audio) rows.push({ kind: 'audio', grp: '配音', name: `${s.id} 台词 · ${s.speaker || ''}`, path: s.audio });
    if (s.narr_audio) rows.push({ kind: 'audio', grp: '配音', name: `${s.id} 旁白`, path: s.narr_audio });
  });
  (p.quick || []).forEach(q => rows.push({ kind: q.kind, grp: '快速生成', name: q.prompt.slice(0, 20), path: q.path }));
  const o = p.output || {};
  if (o.video) rows.push({ kind: 'video', grp: '成片', name: `成片 ${o.duration}s ${o.resolution || ''}`, path: o.video });
  if (o.srt) rows.push({ kind: 'file', grp: '成片', name: '字幕 SRT', path: o.srt });
  if (!rows.length) return `<div class="empty"><b>还没有素材</b>生成的设定图、首帧、配音、视频和成片都会出现在这里。</div>`;
  const groups = [...new Set(rows.map(r => r.grp))];
  return groups.map(g => { const rs = rows.filter(r => r.grp === g); return `<h4 class="agh">${g} · ${rs.length}</h4><div class="assetgrid">${rs.map(r => `<div class="asset">
    ${r.kind === 'image' ? `<img src="${F(r.path)}" data-zoom="${F(r.path)}" loading="lazy">` : r.kind === 'video' ? `<video src="${F(r.path)}" controls preload="metadata"></video>` : r.kind === 'audio' ? `<audio src="${F(r.path)}" controls preload="none"></audio>` : '<div class="ph">📄</div>'}
    <div class="an"><span>${esc(r.name)}</span><a class="btn sm" href="${F(r.path)}" download>⬇</a></div></div>`).join('')}</div>`; }).join('');
}

// ---- script
function scriptHTML() {
  const sc = S.proj.script;
  if (!sc) return `<div class="empty"><b>还没有剧本</b>在左侧告诉 Agent 你的创意，编剧 Agent 会先写出分场剧本。</div>`;
  const ed = S.scriptEdit;
  return `<div class="script"><div class="toolbar">
      <button class="btn" data-x="scriptEdit">${ed ? '取消编辑' : '✎ 编辑剧本'}</button>
      ${ed ? '<button class="btn pri" data-x="scriptSave">保存</button>' : ''}
      <button class="btn" data-act="design_anchors" ${disabled()}>提取主体锚点</button>
      <button class="btn" data-act="plan_storyboard" ${disabled()}>生成分镜</button>
      <button class="btn pri" data-act="run_production" data-from="anchors" ${disabled()}>▶ 一键成片</button></div>
    ${ed ? `<input id="scTitle" value="${esc(sc.title)}" style="font-size:20px;font-weight:700;width:100%;margin-bottom:6px"><input id="scLog" value="${esc(sc.logline)}" style="width:100%;margin-bottom:14px">`
      : `<h2>${esc(sc.title)}</h2><div class="log">${esc(sc.logline || '')}${sc.genre ? ' · ' + esc(sc.genre) : ''}${sc.tone ? ' · ' + esc(sc.tone) : ''}</div>`}
    ${(sc.scenes || []).map((s, si) => `<div class="scene"><h4>${esc(s.heading || s.location)}</h4>${s.summary ? `<div class="stat" style="margin-bottom:6px">${esc(s.summary)}</div>` : ''}
      ${(s.lines || []).map((l, li) => ed ? `<div class="line"><label class="stat">${l.type === 'dialogue' ? esc(l.speaker) + '（台词）' : l.type === 'narration' ? '旁白' : '动作'}</label>
          <textarea data-sl="${si}.${li}">${esc(l.text)}</textarea></div>`
        : l.type === 'dialogue' ? `<div class="line dialogue"><b>${esc(l.speaker)}</b>${l.emotion ? `<span class="stat">（${esc(l.emotion)}）</span>` : ''}：${esc(l.text)}</div>`
        : l.type === 'narration' ? `<div class="line narration">【${esc(l.speaker || '旁白')}】${esc(l.text)}</div>`
        : `<div class="line action">△ ${esc(l.text)}</div>`).join('')}</div>`).join('')}</div>`;
}

// ---- anchors
const TYPE_NAME = { character: '角色', scene: '场景', prop: '道具' };
function stTag(status, key, errors) {
  const v = (status || {})[key]; const err = (errors || {})[key];
  if (v === 'running') return `<span class="tag run">生成中</span>`;
  if (v === 'failed') return `<span class="tag err" title="${esc(err)}">失败</span>`;
  if (v === 'stale') return `<span class="tag warn">待更新</span>`;
  if (err) return `<span class="tag warn" title="${esc(err)}">已降级</span>`;
  return '';
}
function anchorsHTML() {
  const p = S.proj;
  const tb = `<div class="toolbar"><button class="btn pri" data-act="render_anchors" ${disabled()}>生成全部设定图</button>
    <button class="btn" data-act="design_anchors" ${disabled()}>重新提取</button>
    <button class="btn" data-x="newAnchor">＋ 新建主体</button><button class="btn" data-x="importLib">从资产库导入</button>
    <span class="stat">主体锚点是全片一致性的基准：所有分镜都会以设定图作为参考图生成。可上传真人照/商品图并锁定。</span></div>`;
  if (!p.anchors.length) return tb + `<div class="empty"><b>还没有主体</b>写完剧本后，主体设计师会提取角色、场景、道具。</div>`;
  const voices = S.meta.voices;
  return tb + ['character', 'scene', 'prop'].map(t => {
    const list = p.anchors.filter(a => a.type === t); if (!list.length) return '';
    return `<div class="agrp"><h4>${TYPE_NAME[t]} · ${list.length}</h4><div class="agrid">${list.map(a => `<div class="acard">
      <div class="img" ${a.image ? `style="background-image:url('${F(a.image)}')" data-zoom="${F(a.image)}"` : ''}>${!a.image ? `<div class="ov">${a.status && a.status.image === 'running' ? '生成中…' : '尚未生成设定图'}</div>` : ''}</div>
      <div class="bd"><div class="nm"><input data-af="name" data-aid="${a.id}" value="${esc(a.name)}">${a.variant_of ? `<span class="vbadge" title="状态变体：由「${esc(a.variant_of)}」的设定图派生">状态变体 · ${esc(a.variant_of)}</span>` : ''}${a.locked ? '<span class="tag ok">🔒 锁定</span>' : ''}${stTag(a.status, 'image', a.errors)}</div>
        <textarea data-af="visual_prompt" data-aid="${a.id}" placeholder="外观描述（会用于生成设定图）">${esc(a.visual_prompt || a.description)}</textarea>
        ${t === 'character' ? `<select data-af="voice" data-aid="${a.id}">${voices.map(v => `<option value="${esc(v.id)}" ${a.voice === v.id ? 'selected' : ''}>🎙 ${esc(v.name)}</option>`).join('')}</select>` : ''}
        ${(a.history || []).length > 1 ? `<div class="hist">${a.history.map(h => `<img src="${F(h)}" class="${h === a.image ? 'on' : ''}" data-ahist="${esc(h)}" data-aid="${a.id}">`).join('')}</div>` : ''}
        <div class="ops"><button class="btn sm" data-act="render_anchors" data-ids="${a.id}" data-force="1" ${disabled()}>${a.image ? '重新生成' : '生成'}</button>
          <button class="btn sm" data-x="upAnchor" data-aid="${a.id}">上传参考图</button>
          <button class="btn sm" data-x="lockAnchor" data-aid="${a.id}">${a.locked ? '解锁' : '锁定'}</button>
          <button class="btn sm" data-x="libAnchor" data-aid="${a.id}">存入资产库</button>
          <button class="btn sm ghost danger" data-x="delAnchor" data-aid="${a.id}">删除</button></div></div></div>`).join('')}</div></div>`;
  }).join('');
}

// A2: the speaker box must follow `dialogue`. A line with a speaker that is not an anchor name (or no speaker) used to
// fall through to "无台词" even though the shot has dialogue
function speakerSelect(s, chars) {
  const has = !!String(s.dialogue || '').trim();
  const names = chars.map(c => c.name);
  const sp = s.speaker || '';
  const extra = sp && !names.includes(sp) ? [sp] : [];
  const unset = has && !sp;
  const head = has ? `<option value="" ${unset ? 'selected' : ''}>${unset ? '台词（未指定说话人）' : '改为无台词'}</option>` : '<option value="" selected>无台词</option>';
  return `<select data-sf="speaker" data-sid="${s.id}" style="width:104px" ${unset ? 'class="needs"' : ''}>${head}${[...extra, ...names].map(n => `<option ${n === sp ? 'selected' : ''}>${esc(n)}</option>`).join('')}</select>`;
}
// A2: one place that counts everything that needs a human look, so the QA page cannot show "0" while the storyboard warns
function attention(p) {
  const shots = p.shots || [];
  const per = {};
  const add = (sid, msg) => { if (!sid) return; (per[sid] = per[sid] || []).push(msg); };
  const found = ['script', 'anchors', 'storyboard', 'prompts'].flatMap(k => (p.checks || {})[k] || []);
  found.forEach(i => add(i.where, i.message));
  const missing = (p.settings && p.settings.pipeline === 'native') ? [] : shots.filter(x => String(x.dialogue || '').trim() && !x.audio && !x.video_has_voice).map(x => x.id);
  missing.forEach(id => add(id, '对白镜头没有配音，成片会被拦截，请点「重配」'));
  ((p.gate || {}).keys || []).forEach(k => { const [code, sid] = String(k).split(':'); add(sid, '未解决的检查：' + code); });
  const stale = Object.values(p.stale_stages || {});
  return { per, missing, stale, count: new Set([...Object.keys(per)]).size + stale.length, found: found.length, gate: ((p.gate || {}).keys || []).length };
}
// ---- storyboard
// V4: unresolved rule findings and stages an edit has made out of date
function problemsHTML(p) {
  const found = ['script', 'anchors', 'storyboard', 'prompts'].flatMap(k => (p.checks || {})[k] || []);
  const at = attention(p);
  const lines = [...Object.values(p.stale_stages || {}), ...(at.missing.length ? [`${at.missing.join('、')} 对白镜头缺配音，合成成片会被拦截`] : []), ...found.slice(0, 12).map(i => `${i.where}：${i.message}`)];
  if (found.length > 12) lines.push(`另有 ${found.length - 12} 条`);
  return lines.length ? `<div class="warnbox"><b>需要留意</b><br>${lines.map(esc).join('<br>')}</div>` : '';
}
function promptTag(st) {
  return st.prompts === 'stale' ? '<span class="tag warn">提示词待更新</span>' : st.prompts === 'failed' ? '<span class="tag err">提示词缺失</span>' : '';
}
function sel(opts, v, attrs) { const o = opts.includes(v) || !v ? opts : [v, ...opts]; return `<select ${attrs}>${o.map(x => `<option ${x === v ? 'selected' : ''}>${esc(x)}</option>`).join('')}</select>`; }
// V5.1 (VA51-2): what the first and last frame should show, and what the video request could not carry
function stateStrip(s) {
  const a = (s.start_state || '').trim(), b = (s.end_state || '').trim();
  if (!a && !b) return '';
  return `<div class="sstate" title="首帧画 start_state，视频把画面带到 end_state"><span class="k">起止状态</span><span class="v">${esc(a || '—')}</span><span class="arr">→</span><span class="v">${esc(b || '—')}</span>${s.state_change ? '<span class="chg">状态变化</span>' : ''}</div>`;
}
function notesHTML(s) {
  const notes = (Array.isArray(s.notes) ? s.notes : []).filter(n => n && String(n).trim());
  return notes.length ? `<div class="snotes">${notes.map(n => `<span class="ninfo">ℹ ${esc(n)}</span>`).join('')}</div>` : '';
}
const SEGST = { done: ['ok', '已生成'], stale: ['warn', '内容已改·待重做'], failed: ['err', '失败'], running: ['run', '生成中'], pending: ['', '待生成'] };
function nativeBoardHTML() {
  const p = S.proj, sh = p.shots, sg = p.segments || [];
  const total = sh.reduce((a, s) => a + (+s.duration || 0), 0);
  const tb = `<div class="toolbar">
    <button class="btn" data-act="plan_storyboard" ${disabled()}>${sg.length ? '重新规划分镜' : '生成分镜'}</button>
    <button class="btn" data-act="render_segments" ${disabled()} ${sg.length ? '' : 'hidden'}>生成片段视频（只做未生成/已过期）</button>
    <button class="btn pri" data-act="assemble" ${disabled()} ${sg.length ? '' : 'hidden'}>合成成片</button>
    <span class="stat">${sg.length} 个片段 · ${sh.length} 个镜头 · 共 ${total}s · 平均每镜 ${sh.length ? (total / sh.length).toFixed(1) : 0}s${p.est_video_cost_cny ? ` · 全部生成约 ¥${p.est_video_cost_cny}` : ''}</span></div>
    <div class="hint">原生音视频：每个片段一次调用 HappyWan，片段内多个镜头切换，对白、旁白、音效、配乐一起生成。改镜头只会让它所在的片段过期。</div>`;
  if (!sg.length) return tb + `<div class="empty"><b>还没有分镜</b>导演 Agent 会把剧本拆成片段（约 ${p.settings.segment_seconds || 10} 秒一次生成）和镜头（1-4 秒，每个镜头一个事件，写明起止状态）。</div>`;
  const vert = p.settings.aspect === '9:16';
  const chars = p.anchors.filter(a => a.type === 'character'), props = p.anchors.filter(a => a.type === 'prop');
  const byId = Object.fromEntries(sh.map(s => [s.id, s]));
  const anc = Object.fromEntries(p.anchors.map(a => [a.id, a]));
  return tb + problemsHTML(p) + sg.map(g => {
    const [sc, stt] = SEGST[g.status] || ['', g.status || '待生成'];
    const media = g.video ? `<video src="${F(g.video)}" controls preload="none"></video>` : `<div class="ph">${g.status === 'running' ? '片段生成中…' : '尚未生成'}</div>`;
    const refs = (g.refs || []).map((id, i) => anc[id] ? `<span class="ref">${anc[id].image ? `<img src="${F(anc[id].image)}" data-zoom="${F(anc[id].image)}">` : ''}@图${i + 1} ${esc(anc[id].name)}</span>` : '').join('');
    const rows = (g.shot_ids || []).map(id => byId[id]).filter(Boolean).map(s => {
      const chip = (a, field, on) => `<button class="achip ${on ? 'on' : ''}" data-chip="${field}" data-sid="${s.id}" data-name="${esc(a.name)}">${esc(a.name)}</button>`;
      return `<div class="shotrow" id="shot-${s.id}"><div class="sh-h"><b>${s.id}</b><span class="tc">${s.offset}-${(+s.offset) + (+s.duration)}s</span>
          ${sel(SHOT_SIZES, s.shot_size, `data-sf="shot_size" data-sid="${s.id}"`)}${sel(ANGLES, s.angle, `data-sf="angle" data-sid="${s.id}"`)}${sel(MOVES, s.movement, `data-sf="movement" data-sid="${s.id}"`)}
          <input type="number" min="1" max="6" value="${s.duration}" data-sf="duration" data-sid="${s.id}" title="时长(秒)">s
          <button class="btn sm ghost danger" data-x="delShot" data-sid="${s.id}" ${disabled()}>删除</button></div>
        <textarea data-sf="action" data-sid="${s.id}" rows="2">${esc(s.action)}</textarea>
        <div class="r"><input data-sf="start_state" data-sid="${s.id}" value="${esc(s.start_state || '')}" placeholder="起：镜头开始时的状态" style="flex:1" title="一个镜头只写一个事件：起止状态"><input data-sf="end_state" data-sid="${s.id}" value="${esc(s.end_state || '')}" placeholder="止：镜头结束时的状态" style="flex:1"></div>
        <div class="r">${speakerSelect(s, chars)}<input data-sf="dialogue" data-sid="${s.id}" value="${esc(s.dialogue)}" placeholder="台词（模型原生说出）" style="flex:1"><input data-sf="tone" data-sid="${s.id}" value="${esc(s.tone || '')}" placeholder="语气" style="width:18%"></div>
        <div class="r"><input data-sf="narration" data-sid="${s.id}" value="${esc(s.narration)}" placeholder="旁白（画外音）" style="flex:1"><input data-sf="sfx" data-sid="${s.id}" value="${esc(s.sfx || '')}" placeholder="音效" style="width:34%"></div>
        <div class="achips">${chars.map(a => chip(a, 'characters', (s.characters || []).includes(a.name))).join('')}${props.map(a => chip(a, 'props', (s.props || []).includes(a.name))).join('')}</div></div>`;
    }).join('');
    return `<div class="segcard" id="seg-${g.id}"><div class="seghead"><b>${g.id}</b><span class="tag ${sc}">${stt}</span>
        <span class="stat">${g.duration}s · ${(g.shot_ids || []).length} 个镜头 · 场景 ${esc(g.scene || '—')}${g.beat ? ` · ${esc(g.beat)}` : ''}</span>
        <button class="btn sm" data-act="render_segments" data-ids="${g.id}" data-force="1" ${disabled()}>${g.video ? '重新生成本片段' : '生成本片段'}</button></div>
      <div class="segbody"><div class="segmedia ${vert ? 'v' : ''}">${media}
          <div class="snd">${g.music ? `<div>♪ ${esc(g.music)}</div>` : ''}${g.ambience ? `<div>≈ ${esc(g.ambience)}</div>` : ''}</div>
          ${g.error ? `<div class="err-t">${esc(g.error)}</div>` : ''}</div>
        <div class="segshots">${rows}</div></div>
      <details><summary>发送给 HappyWan 的片段提示词 · 参考图 ${(g.refs || []).length} 张</summary><div class="refs">${refs}</div><pre class="segprompt">${esc(g.prompt || '')}</pre></details></div>`;
  }).join('');
}
function boardHTML() {
  if (isNative()) return nativeBoardHTML();
  const p = S.proj; const sh = p.shots;
  const total = sh.reduce((a, s) => a + (+s.duration || 0), 0);
  const vm = S.meta.settings.video_mode;
  const tb = `<div class="toolbar">
    <button class="btn" data-act="plan_storyboard" ${disabled()}>${sh.length ? '重新规划分镜' : '生成分镜'}</button>
    <button class="btn" data-act="render_keyframes" ${disabled()}>生成全部首帧</button>
    <button class="btn" data-act="synth" ${disabled()}>生成配音</button>
    <button class="btn" data-act="render_videos" ${disabled()}>生成全部视频</button>
    <select id="vmode" title="视频生成方式"><option value="i2v" ${vm === 'i2v' ? 'selected' : ''}>首帧图生视频</option><option value="r2v" ${vm === 'r2v' ? 'selected' : ''}>参考图生视频</option><option value="animatic" ${vm === 'animatic' ? 'selected' : ''}>动态分镜（免费）</option></select>
    <button class="btn pri" data-act="assemble" ${disabled()}>合成成片</button>
    <button class="btn" data-x="cloneV3" title="保留剧本、主体与首帧/配音，克隆为 V3 新项目并关联盲选对比">✦ 克隆为 V3 重制版</button>
    <span class="stat">${sh.length} 个镜头 · 共 ${total}s</span></div>`;
  if (!sh.length) return tb + `<div class="empty"><b>还没有分镜</b>导演 Agent 会把剧本拆成镜头：景别、角度、运镜、时长、台词。</div>`;
  const vert = p.settings.aspect === '9:16';
  const chars = p.anchors.filter(a => a.type === 'character'), scenes = p.anchors.filter(a => a.type === 'scene'), props = p.anchors.filter(a => a.type === 'prop');
  return overviewHTML() + tb + problemsHTML(p) + `<div class="sgrid">${sh.map(s => {
    const st = s.status || {};
    const media = s.video ? `<video src="${F(s.video)}" ${s.keyframe ? `poster="${F(s.keyframe)}"` : ''} controls preload="none"></video>`
      : s.keyframe ? `<img src="${F(s.keyframe)}" data-zoom="${F(s.keyframe)}" style="cursor:zoom-in">`
      : `<div class="ph">${st.keyframe === 'running' ? '首帧生成中…' : '尚未生成画面'}</div>`;
    const busy = st.keyframe === 'running' ? '首帧生成中' : st.video === 'running' ? '视频生成中' : '';
    const chip = (a, field, on) => `<button class="achip ${on ? 'on' : ''}" data-chip="${field}" data-sid="${s.id}" data-name="${esc(a.name)}">${esc(a.name)}</button>`;
    return `<div class="scard" id="shot-${s.id}"><div class="media ${vert ? 'v' : ''}">${media}${busy ? `<div class="busy"><span class="st running"></span>${busy}…</div>` : ''}<span class="sid">${s.id}</span>
        <span class="bad">${s.v2_status ? v2tag(s.v2_status) : ''}${promptTag(st)}${stTag(st, 'keyframe', s.errors)}${stTag(st, 'video', s.errors)}${s.video ? (s.video_real ? '<span class="tag ok">AI 视频</span>' : '<span class="tag">动态分镜</span>') : ''}</span></div>
      <div class="bd">
        <div class="r">${sel(SHOT_SIZES, s.shot_size, `data-sf="shot_size" data-sid="${s.id}"`)}${sel(ANGLES, s.angle, `data-sf="angle" data-sid="${s.id}"`)}${sel(MOVES, s.movement, `data-sf="movement" data-sid="${s.id}"`)}
          <input type="number" min="2" max="15" value="${s.duration}" data-sf="duration" data-sid="${s.id}" title="时长(秒)">s</div>
        <label>画面</label><textarea data-sf="action" data-sid="${s.id}">${esc(s.action)}</textarea>
        ${stateStrip(s)}
        <div class="r">${speakerSelect(s, chars)}
          <input data-sf="dialogue" data-sid="${s.id}" value="${esc(s.dialogue)}" placeholder="台词" style="flex:1"></div>
        <input data-sf="narration" data-sid="${s.id}" value="${esc(s.narration)}" placeholder="旁白（画外音）">
        ${s.audio || s.narr_audio ? `<audio controls preload="none" src="${F(s.audio || s.narr_audio)}"></audio>` : ''}
        <div class="achips">${chars.map(a => chip(a, 'characters', (s.characters || []).includes(a.name))).join('')}${scenes.map(a => chip(a, 'scene', s.scene === a.name)).join('')}${props.map(a => chip(a, 'props', (s.props || []).includes(a.name))).join('')}</div>
        <details><summary>提示词 · 转场 ${esc(s.transition || '切')}</summary>
          <label>首帧提示词</label><textarea data-sf="image_prompt" data-sid="${s.id}">${esc(s.image_prompt)}</textarea>
          <label>视频提示词</label><textarea data-sf="video_prompt" data-sid="${s.id}">${esc(s.video_prompt)}</textarea>
          <div class="r"><label>转场</label>${sel(TRANS, s.transition || '切', `data-sf="transition" data-sid="${s.id}"`)}</div></details>
        ${(s.history || []).length > 1 ? `<div class="hist">${s.history.map(h => `<img src="${F(h)}" class="${h === s.keyframe ? 'on' : ''}" data-shist="${esc(h)}" data-sid="${s.id}">`).join('')}</div>` : ''}
        ${s.qa ? `<div class="qa">质检 ${s.qa.total_score != null ? Math.round(s.qa.total_score) + '/100' : s.qa.score != null ? s.qa.score + '/10' : '流程检查'} ${esc([...(s.qa.l1_failures || []), ...((s.qa.flags || []).map(f => f.message))].join('；') || (s.qa.issues || []).slice(0, 2).join('；'))}</div>` : ''}
        ${notesHTML(s)}
        ${candidatesHTML(s)}
        ${s.errors && Object.values(s.errors).length ? `<div class="err-t">${esc(Object.values(s.errors).join(' | '))}</div>` : ''}
      </div>
      <div class="ops"><button class="btn sm" data-act="render_keyframes" data-ids="${s.id}" data-force="1" ${disabled()}>${s.keyframe ? '重绘首帧' : '生成首帧'}</button>
        <button class="btn sm" data-act="render_videos" data-ids="${s.id}" data-force="1" ${disabled()}>${s.video ? '重新生成视频' : '生成视频'}</button>
        <button class="btn sm" data-x="upShotVideo" data-sid="${s.id}" ${disabled()}>上传视频</button>
        <button class="btn sm" data-act="synth" data-ids="${s.id}" data-force="1" ${disabled()} ${s.dialogue || s.narration ? '' : 'hidden'}>配音</button>
        <button class="btn sm ghost" data-x="addShot" data-sid="${s.id}">＋ 插入</button>
        <button class="btn sm ghost danger" data-x="delShot" data-sid="${s.id}">删除</button></div></div>`;
  }).join('')}</div>`;
}


// ---- V2.2 manual review (spec §9.3.1): every Manual Review shot gets a human decision
// spec §5.3 statuses (old names are migrated on the server; mapped here too for safety)
const V2ST = { 'Passed': ['ok', '通过'], 'Approved': ['ok', '人工通过'], 'Needs Review': ['warn', '待人工审核'],
  'Failed': ['err', '未通过'], 'Rejected': ['err', '人工判失败'], 'Script Issue': ['warn', '剧本问题'], 'Checking': ['run', '质检中'],
  'Generating': ['run', '生成中'], 'Pending': ['', '待处理'] };
const OLDST = { 'QA Passed': 'Passed', 'Manual Review': 'Needs Review', 'QA Passed (Human)': 'Approved', 'Script Revision': 'Script Issue', 'QA Running': 'Checking' };
const stOf = x => OLDST[x.v2_status] || x.v2_status;
const v2tag = st => { const [c, t] = V2ST[OLDST[st] || st] || ['', st || '未质检']; return `<span class="tag ${c}">${esc(t)}</span>`; };
const fmtS = v => v == null ? '—' : (+v).toFixed(2) + 's';
function judgeHTML(q) {
  const out = [];
  const c = q.state_confirmation;
  if (c && (c.votes || []).length) out.push(`<div class="jrow"><b>状态复核 · 两个模型</b>${c.votes.map(v => `<p>${esc(v.model)}：${esc(v.verdict)} ${esc(v.evidence || '')}</p>`).join('')}</div>`);
  if (c) out.push(`<div class="jrow"><b>首尾状态 · 复核结论</b> 复核范围：${c.scope === 'persistent' ? '全程（' + (c.frame_times || []).length + ' 帧）' : '结尾 1.5 秒'} · 结论 <span class="tag ${c.verdict === 'contradiction' ? 'err' : c.verdict === 'consistent' ? 'ok' : 'warn'}">${esc(c.verdict)}</span>
    ${c.problem_times && c.problem_times.length ? ` · 问题出现在 ${c.problem_times.map(fmtS).join('、')}` : ''}<p>${esc(c.evidence || '')}</p>
    ${(c.frames || []).length ? `<div class="hist">${c.frames.map((f, i) => `<img src="${F(f)}" data-zoom="${F(f)}" class="${(c.problem_frames || []).includes(i + 1) ? 'on' : ''}" title="${fmtS((c.frame_times || [])[i])}">`).join('')}</div>` : ''}</div>`);
  const lv = (q.audio_check || {}).lip_sync_votes;
  if (lv && lv.length) out.push(`<div class="jrow"><b>口型 · 两位评委</b> 结论 ${esc(q.lip_sync || '')}${lv.map(v => `<p>${esc(v.model)}：${esc(v.error ? '不可用' : v.lip_sync)} ${esc(v.evidence || '')}</p>`).join('')}</div>`);
  const t = q.narration_timing;
  if (t && t.evaluated) out.push(`<div class="jrow"><b>旁白时序</b> 画面状态变化 ${fmtS(t.t_state)} · 旁白说“${esc(t.word)}” ${fmtS(t.t_speech)} · <span class="tag ${t.consistent ? 'ok' : t.consistent === false ? 'err' : 'warn'}">${t.consistent ? '一致' : t.consistent === false ? '旁白过早' : '未测到状态变化'}</span>
    <p>测量方法：${esc(t.method_state)}，${esc(t.method_speech)}${t.fix_plan ? ` · 建议修复：${esc(t.fix_plan.why)}` : ''}</p></div>`);
  if ((q.issues || []).length) out.push(`<div class="jrow"><b>第一评委问题</b><p>${esc(q.issues.join('；'))}</p></div>`);
  return out.join('');
}
function reviewHTML() {
  const p = S.proj; const sh = p.shots;
  const cnt = st => sh.filter(x => stOf(x) === st).length;
  const cost = p.cost || {};
  const head = `<div class="toolbar"><button class="btn" data-act="review_shots" ${disabled()}>按当前 QA 规则全量质检</button>
    <a class="btn" href="/api/projects/${p.id}/export_eval.jsonl" download="${p.id}_eval_export.jsonl" title="单向导出分镜候选、质检标记与人工结论供 Agent Eval Studio 导入">⬇ 导出 Eval Studio JSONL</a>
    <span class="stat">通过 ${cnt('Passed')} · 人工通过 ${cnt('Approved')} · 待人工审核 ${cnt('Needs Review')} · 未通过 ${cnt('Failed')} · 人工判失败 ${cnt('Rejected')} · 剧本问题 ${cnt('Script Issue')} / 共 ${sh.length} 镜</span>
    <span class="stat ${at.count ? 'warnstat' : ''}" id="attn-sum" title="分镜检查、缺配音、未解决检查与过期阶段合计">需留意 ${at.count}${at.missing.length ? ` · 缺配音 ${at.missing.length}` : ''}${at.gate ? ` · 未解决检查 ${at.gate}` : ''}</span>
    ${cost.spent_cny != null ? `<span class="stat">已用 ¥${(+cost.spent_cny).toFixed(2)} / 上限 ¥${(+cost.limit_cny || 0).toFixed(0)}</span>` : ''}</div>
    <div class="v2strip">${sh.map(x => `<span title="${esc((x.qa_video || {}).total_score ?? '')}">${x.id} ${v2tag(x.v2_status)}</span>`).join('')}</div>`;
  const at = attention(p);
  const items = sh.filter(x => ['Needs Review', 'Script Issue', 'Failed', 'Rejected'].includes(stOf(x)) || (x.review_log || []).length || (at.per[x.id] || []).length);
  if (!items.length) return head + `<div class="empty"><b>没有需要人工审核的镜头</b>自动检查有提示、评委意见不一致、超预算或未通过的镜头会出现在这里。</div>`;
  const rd = S.revDraft || {};
  return head + items.map(x => {
    const q = x.qa_video || {};
    const atts = (x.attempts_video || []).filter(a => a.path);
    const sel = (S.revSel || {})[x.id] ?? (atts.find(a => a.path === x.video) || {}).attempt;
    const reasons = [...(q.l1_failures || []).map(r => '确定性检查未通过：' + r), ...(q.flags || []).map(f => f.message + ((f.times || []).length ? `（${f.times.map(fmtS).join('、')}）` : ''))];
    reasons.push(...(at.per[x.id] || []));
    if (!reasons.length) reasons.push(...((q.review_reasons || []).length ? q.review_reasons : [q.total_score != null ? `模型评分 ${q.total_score}/100` : '预算停止或无法判断']));
    const pending = ['Needs Review', 'Script Issue', 'Failed'].includes(stOf(x));
    const dx = rd[x.id] || {};
    return `<div class="rcard" data-rcard="${x.id}"><div class="rh"><b>${x.id}</b> <span class="rtag">${v2tag(x.v2_status)}</span> <span class="stat">AI 评分 ${q.total_score ?? '—'}/100 · 规则版本 ${esc(q.qa_version || '旧版')}</span></div>
      ${pending ? `<div class="warnbox">${reasons.map(esc).join('<br>')}</div>` : ''}
      <div class="rbody"><div class="rcands">${atts.map(a => { const aq = a.qa || {}; return `<label class="rcand ${a.attempt === sel ? 'on' : ''}">
          <video src="${F(a.path)}" controls preload="none" ${a.keyframe ? `poster="${F(a.keyframe)}"` : ''}></video>
          <span><input type="radio" name="rc_${x.id}" data-rsel="${x.id}" value="${a.attempt}" ${a.attempt === sel ? 'checked' : ''}> 候选 #${a.attempt} · ${esc(a.source || '')}${a.path === x.video ? ' · 当前使用' : ''}</span>
          <span class="stat">${aq.total_score ?? '—'} 分${aq.hard_fail ? ' · 硬性失败' : ''}${aq.qa_version !== q.qa_version ? ' · 旧规则评分' : ''}</span></label>`; }).join('')}</div>
        <div class="rinfo"><p class="stat">画面：${esc(x.action || '')}</p>${x.narration ? `<p class="stat">旁白：${esc(x.narration)}</p>` : ''}${x.dialogue ? `<p class="stat">台词：${esc(x.speaker || '')} ${esc(x.dialogue)}</p>` : ''}
          ${(q.sampled_frames || []).length ? `<div class="hist">${q.sampled_frames.map(f => `<img src="${F(f)}" data-zoom="${F(f)}">`).join('')}</div>` : ''}
          ${judgeHTML(q)}</div></div>
      ${pending ? `<div class="rform"><input data-rf="reviewer" data-sid="${x.id}" placeholder="审核人" value="${esc(dx.reviewer ?? S.reviewer ?? '')}" style="width:120px">
        <input data-rf="reason" data-sid="${x.id}" placeholder="结论理由（必填）" value="${esc(dx.reason ?? '')}" style="flex:1">
        <input data-rf="fix" data-sid="${x.id}" placeholder="修复要求（判失败时可填）" value="${esc(dx.fix ?? '')}" style="flex:1"></div>
      <div class="ops rops"><button class="btn sm pri" data-x="hrev" data-d="pass" data-sid="${x.id}">人工通过（采用所选候选）</button>
        <button class="btn sm" data-x="hrev" data-d="fail" data-sid="${x.id}">人工判失败</button>
        <button class="btn sm" data-x="hrev" data-d="fail" data-regen="1" data-sid="${x.id}" ${disabled()}>判失败并重新生成</button>
        <button class="btn sm ghost" data-x="hrev" data-d="script_issue" data-sid="${x.id}">标记为剧本问题</button></div>` : ''}
      <div class="rlog" ${(x.review_log || []).length ? '' : 'hidden'}>${(x.review_log || []).map(r => `<div>${new Date(r.ts * 1000).toLocaleString()} · ${esc(r.reviewer)} · ${esc(r.decision)} · ${esc(r.status_before)} → ${esc(r.status_after)} · 候选 #${esc(r.attempt ?? '')} · ${esc(r.reason)}${r.fix_request ? ' · 修复要求：' + esc(r.fix_request) : ''}</div>`).join('')}</div>
    </div>`;
  }).join('');
}

// ---- project overview (spec §8.1): shot strip, counts, cost, current / interrupted runs
const RUNST = { running: '进行中', done: '已完成', failed: '失败', cancelled: '已停止', interrupted: '已中断' };
function overviewHTML() {
  const p = S.proj; const sh = p.shots; const cost = p.cost || {};
  if (!sh.length) return '';
  const cnt = st => sh.filter(x => stOf(x) === st).length;
  const rs = p.runs || [];
  const cur = rs.find(r => r.status === 'running');
  const intr = rs.filter(r => r.status === 'interrupted').slice(0, 2);
  const runLine = r => `${esc(r.label)} · ${RUNST[r.status] || r.status}${r.progress ? ` · ${esc(r.progress.label)} ${r.progress.done}/${r.progress.total}` : ''} · 已用 ¥${(+r.cost_used || 0).toFixed(2)} · ${ago(r.started)}`;
  return `<div class="ovw">
    <div class="ovstrip">${sh.map(x => { const q = x.qa_video || {}; const [c] = V2ST[stOf(x)] || ['']; return `<a class="ovshot" href="#" data-x="goShot" data-sid="${x.id}" title="${esc(x.id)} ${esc((V2ST[stOf(x)] || [, ''])[1])}">
      ${x.keyframe ? `<img src="${F(x.keyframe)}" loading="lazy">` : '<i></i>'}<span class="dot ${c}"></span><b>${x.id}</b><em>${q.total_score != null ? Math.round(q.total_score) : '—'}</em></a>`; }).join('')}</div>
    <div class="ovsum"><span>通过 ${cnt('Passed') + cnt('Approved')}</span><span class="w">待审核 ${cnt('Needs Review')}</span><span class="e">未通过 ${cnt('Failed') + cnt('Rejected')}</span><span>剧本问题 ${cnt('Script Issue')}</span>${attention(p).count ? `<span class="w" id="ov-attn">需留意 ${attention(p).count}</span>` : ''}
      ${cost.spent_cny != null ? `<span>已花费 ¥${(+cost.spent_cny).toFixed(2)} / 上限 ¥${(+cost.limit_cny || 0).toFixed(0)}</span>` : ''}</div>
    ${cur ? `<div class="ovrun"><span class="st running"></span>${runLine(cur)}<button class="btn sm ghost danger" data-x="stopRun">停止</button></div>` : ''}
    ${intr.map(r => `<div class="ovrun warn">${runLine(r)}<button class="btn sm" data-x="resumeRun" data-rid="${r.id}" ${disabled()}>继续</button></div>`).join('')}
  </div>`;
}
function candidatesHTML(s) {
  const atts = (s.attempts_video || []).filter(a => a.path);
  if (!atts.length) return '';
  return `<details class="cands"><summary>查看全部候选（${atts.length} 个）</summary><div class="clist">${atts.map(a => { const q = a.qa || {}; const use = a.path === s.video; return `<div class="citem ${use ? 'on' : ''}">
      <video src="${F(a.path)}" controls preload="none" ${a.keyframe ? `poster="${F(a.keyframe)}"` : ''}></video>
      <span>#${a.attempt} ${esc(a.source || '')} · ${q.total_score != null ? Math.round(q.total_score) + ' 分' : '未评分'}${(q.l1_failures || []).length ? ' · 检查未通过' : (q.flags || []).length ? ' · 有提示' : ''}${a.human === 'approved' ? ' · 人工通过' : a.human === 'rejected' ? ' · 人工判失败' : ''}</span>
      ${use ? '<span class="tag ok">当前使用</span>' : `<button class="btn sm" data-x="useCand" data-sid="${s.id}" data-att="${a.attempt}" ${disabled()}>设为当前</button>`}</div>`; }).join('')}</div></details>`;
}

// ---- blind V1 / V2 comparison (spec §8.3): sides are random per shot and never labelled
function abHTML() {
  setTimeout(loadAB, 0);
  return `<div id="abBody"><div class="stat">加载对比…</div></div>`;
}
async function loadAB() {
  const box = $('#abBody'); if (!box) return;
  let d;
  try { d = await api('GET', `/api/projects/${S.pid}/ab`); } catch (e) { box.innerHTML = `<div class="empty">${esc(e.message)}</div>`; return; }
  const sm = d.summary;
  const drafts = S.abDraft || {};
  box.innerHTML = `<div class="toolbar" id="abToolbar"><span class="stat">与来源项目 ${esc(d.source_project)} 逐镜盲选：左右顺序随机，不显示版本。已完成 ${sm.answered}/${sm.total}</span>
      ${sm.complete ? `<span class="tag ${sm.target_met ? 'ok' : 'warn'}">新版更好 ${sm.v2_better} · 差不多 ${sm.same} · 旧版更好 ${sm.v1_better}</span>` : ''}</div>
    ${d.items.map(it => `<div class="abrow" data-abrow="${it.sid}"><div class="abh"><b>${it.sid}</b><span class="stat">${esc(it.narration || it.action || '')}</span><span class="tag abtag" ${it.choice ? '' : 'hidden'}>${it.choice ? '已选：' + ({ left: '左更好', right: '右更好', same: '差不多' }[it.choice]) : ''}</span></div>
      <div class="abpair"><video src="${esc(it.left)}" controls preload="metadata"></video><video src="${esc(it.right)}" controls preload="metadata"></video></div>
      <div class="ops"><button class="btn sm ${it.choice === 'left' ? 'pri' : ''}" data-x="abPick" data-c="left" data-sid="${it.sid}">左更好</button>
        <button class="btn sm ${it.choice === 'same' ? 'pri' : ''}" data-x="abPick" data-c="same" data-sid="${it.sid}">差不多</button>
        <button class="btn sm ${it.choice === 'right' ? 'pri' : ''}" data-x="abPick" data-c="right" data-sid="${it.sid}">右更好</button>
        <input data-abr="${it.sid}" placeholder="一句理由（可选）" value="${esc(drafts[it.sid] ?? it.reason ?? '')}" style="flex:1"></div></div>`).join('')}`;
  $$('[data-abr]', box).forEach(inp => {
    inp.oninput = () => { S.abDraft = { ...(S.abDraft || {}), [inp.dataset.abr]: inp.value }; };
    inp.onfocus = () => { S.abActive = inp.dataset.abr; };
    inp.onkeydown = e => {
      if (e.key === 'Enter' && !e.isComposing) {
        e.preventDefault();
        const row = inp.closest('[data-abrow]');
        const curBtn = $('.btn.pri[data-x="abPick"]', row);
        if (curBtn) curBtn.click();
        const nextRow = $$('[data-abrow]', box).find(r => r.dataset.abrow > inp.dataset.abr && !$('.btn.pri[data-x="abPick"]', r))
          || $$('[data-abrow]', box).find(r => r.dataset.abrow > inp.dataset.abr);
        if (nextRow) { nextRow.scrollIntoView({ behavior: 'smooth', block: 'center' }); $('[data-abr]', nextRow)?.focus(); }
      }
    };
  });
  $$('[data-abrow]', box).forEach(r => { r.onmouseenter = () => { S.abActive = r.dataset.abrow; }; });
}

// ---- film
function filmHTML() {
  if (isNative()) return nativeFilmHTML();
  const p = S.proj; const o = p.output || {};
  const quick = (p.quick || []).slice().reverse();
  const real = p.shots.filter(s => s.video_real).length;
  return `<div class="film">
    ${o.video && o.stale ? `<div class="warnbox">分镜或素材有更新，当前成片不是最新版本，建议重新合成。</div>` : ''}
    ${Object.entries(o.segment_qc || {}).map(([gid, attempts]) => {
      const last = attempts.at(-1);
      if (!last) return "";
      const reason = [...last.issues, last.warning, last.retry_error].filter(Boolean).join(" · ");
      return '<div class="stat">' + esc(gid + ' · 质检 ' + attempts.length + ' 次 · ' + (reason || '通过')) + '</div>';
    }).join("")}
    ${o.bgm_note ? `<div class="warnbox">${esc(o.bgm_note)}</div>` : ''}
    ${o.video ? `<video src="${F(o.video)}" controls ${o.cover ? `poster="${F(o.cover)}"` : ''}></video>
      <div class="info"><span class="stat">时长 ${o.duration}s${o.source_resolution ? ` · 生成 ${o.source_resolution} → 成片 ${o.resolution}${o.upscaled ? '（放大）' : ''}` : (o.resolution ? ' · 成片 ' + o.resolution : '')}${o.size_mb ? ' · ' + o.size_mb + ' MB' : ''}${o.bgm ? ' · 配乐：' + ({ uploaded: '已上传', ai: 'AI 生成' }[o.bgm] || '程序合成') : ''}${o.loudness && o.loudness.lufs != null ? ` · 响度 ${o.loudness.lufs} LUFS` : ''}</span><span class="stat">${o.shots} 个镜头 · ${o.real_shots} 个为 AI 生成视频${o.real_shots < o.shots ? '，其余为动态分镜' : ''}</span>
      <a class="btn" href="${F(o.video)}" download="${esc(p.title)}.mp4">⬇ 下载 MP4</a><a class="btn" href="${F(o.srt)}" download="${esc(p.title)}.srt">⬇ 字幕 SRT</a><a class="btn" href="/api/projects/${p.id}/bundle.zip" download="${esc(p.title || p.id)}_bundle.zip">📦 导出成片包 (ZIP)</a></div>`
      : `<div class="empty"><b>还没有成片</b>${p.shots.length ? '分镜已就绪，点击下方「合成成片」即可（没有视频的镜头会自动用首帧做动态分镜）。' : '完成分镜后由剪辑 Agent 拼接、混音、加字幕。'}</div>`}
    <div class="toolbar" style="margin-top:14px">
      <button class="btn pri" data-act="assemble" ${disabled()} ${p.shots.length ? '' : 'hidden'}>${o.video ? '重新合成' : '合成成片'}</button>
      <label class="stat"><input type="checkbox" id="subs" ${S.meta.settings.burn_subtitles ? 'checked' : ''}> 烧录字幕</label>
      <span class="stat">配乐：${p.bgm ? '已上传' : ({ ai: 'AI 生成（失败时自动用程序合成）', ambient: '程序合成', none: '无' }[S.meta.settings.bgm_source || 'none'])}</span><button class="btn sm" data-x="bgm">上传配乐</button>${p.bgm ? `<button class="btn sm ghost danger" data-x="bgmDel">移除配乐</button>` : ''}
      <span class="stat">${real}/${p.shots.length} 镜已有 AI 视频</span></div>
    ${quick.length ? `<h3 class="sec">图片 / 视频模式生成</h3><div class="qgrid">${quick.map(q => q.kind === 'image' ? `<img src="${F(q.path)}" data-zoom="${F(q.path)}" title="${esc(q.prompt)}">` : `<video src="${F(q.path)}" controls title="${esc(q.prompt)}"></video>`).join('')}</div>` : ''}
  </div>`;
}

function nativeFilmHTML() {
  const p = S.proj; const o = p.output || {}; const sg = p.segments || [];
  const done = sg.filter(g => g.status === 'done').length;
  return `<div class="film">
    ${o.video && o.stale ? `<div class="warnbox">分镜或片段有更新，当前成片不是最新版本，建议重新合成。</div>` : ''}
    ${o.video ? `<video src="${F(o.video)}" controls ${o.cover ? `poster="${F(o.cover)}"` : ''}></video>
      <div class="info"><span class="stat">时长 ${o.duration}s · 成片 ${esc(o.resolution || '')}${o.size_mb ? ' · ' + o.size_mb + ' MB' : ''}${o.loudness && o.loudness.lufs != null ? ` · 响度 ${o.loudness.lufs} LUFS` : ''}</span>
      <span class="stat">${o.segments} 个片段 · ${o.real_segments} 个为 HappyWan 原生音视频${o.real_segments < o.segments ? '，其余为模拟占位' : ''}</span>
      <span class="stat">${esc(o.bgm_note || '')}</span>
      <a class="btn" href="${F(o.video)}" download="${esc(p.title)}.mp4">⬇ 下载 MP4</a><a class="btn" href="${F(o.srt)}" download="${esc(p.title)}.srt">⬇ 字幕 SRT</a><a class="btn" href="/api/projects/${p.id}/bundle.zip" download="${esc(p.title || p.id)}_bundle.zip">📦 导出成片包 (ZIP)</a></div>`
      : `<div class="empty"><b>还没有成片</b>${sg.length ? `片段视频 ${done}/${sg.length} 已生成，全部生成后点「合成成片」。` : '完成分镜和片段视频后由剪辑 Agent 拼接、加字幕。'}</div>`}
    <div class="toolbar" style="margin-top:14px">
      <button class="btn pri" data-act="assemble" ${disabled()} ${sg.length ? '' : 'hidden'}>${o.video ? '重新合成' : '合成成片'}</button>
      <label class="stat"><input type="checkbox" id="subs" ${S.meta.settings.burn_subtitles ? 'checked' : ''}> 烧录字幕</label>
      <span class="stat">声音：对白、旁白、音效、配乐全部由视频模型原生生成</span></div></div>`;
}

// ---- project settings
function psettingsHTML() {
  const st = S.proj.settings;
  return `<div class="form">
    <div class="row"><label>画幅</label><select data-ps="aspect">${['16:9','9:16','1:1'].map(a => `<option ${st.aspect === a ? 'selected' : ''}>${a}</option>`).join('')}</select></div>
    <div class="row"><label>目标时长（秒）</label><input type="number" data-ps="target_duration" value="${st.target_duration}" min="10" max="300"></div>
    <div class="row"><label>语言 / Language</label><select data-ps="language">${[['zh', '中文'], ['en', 'English']].map(([k, v]) => `<option value="${k}" ${(st.language || 'zh') === k ? 'selected' : ''}>${v}</option>`).join('')}</select></div>
    <div class="row"><label>叙事方式</label><select data-ps="narrative_mode">${[['dialogue','对白演绎'],['narration','旁白解说'],['first_person','第一人称解说']].map(([k, v]) => `<option value="${k}" ${st.narrative_mode === k ? 'selected' : ''}>${v}</option>`).join('')}</select></div>
    ${isNative() ? `<div class="row"><label>每段一次生成（秒）</label><input type="number" data-ps="segment_seconds" value="${st.segment_seconds || 10}" min="5" max="45" title="HappyWan 一次调用的片段长度（5-45 秒），约每 3 秒一个镜头"></div>` : ''}
    <div class="row"><label>旁白音色</label><select data-ps="narrator_voice"><option value="">默认</option>${S.meta.voices.map(v => `<option value="${esc(v.id)}" ${st.narrator_voice === v.id ? 'selected' : ''}>${esc(v.name)}</option>`).join('')}</select></div>
    ${isNative() ? '' : `<div class="row"><label>同场景尾帧衔接</label><input type="checkbox" data-ps="chain_last_frame" ${st.chain_last_frame ? 'checked' : ''} style="justify-self:start"></div>`}
    <h3>视觉风格 <span class="stat">当前：${esc(st.style_name || '未指定')}</span></h3>
    <div class="stylegrid">${S.meta.styles.map(s => `<div data-style="${s.id}" class="${st.style_id === s.id ? 'on' : ''}">${esc(s.name_zh)}<small>${esc(s.subtitle_zh || '')}</small></div>`).join('')}</div>
    <h3>画风提示词（可自定义）</h3><textarea data-ps="style_prompt" rows="3">${esc(st.style_prompt)}</textarea>
    <h3>负面提示词</h3><textarea data-ps="negative_prompt" rows="2">${esc(st.negative_prompt)}</textarea>
    <p class="stat">修改风格后，可在「主体」「故事板」中点击重新生成，或直接告诉 Agent「按新风格重做画面」。</p></div>`;
}

// ------------------------------------------------------------ panel events (delegated)
function bindPanel() {
  const body = $('#pbody');
  body.addEventListener('click', async e => {
    const t = e.target.closest('[data-act],[data-x],[data-zoom],[data-chip],[data-ahist],[data-shist],[data-style]');
    if (!t) return;
    const pid = S.pid;
    try {
      if (t.dataset.zoom) return lightbox(t.dataset.zoom);
      if (t.dataset.act) {
        const b = { action: t.dataset.act };
        if (t.dataset.ids) b.ids = t.dataset.ids.split(',');
        if (t.dataset.force) b.force = true;
        if (t.dataset.from) b.from_step = t.dataset.from;
        if (t.dataset.act === 'render_videos' && $('#vmode')) b.mode = $('#vmode').value;
        if (t.dataset.act === 'assemble' && $('#subs')) b.subtitles = $('#subs').checked;
        await api('POST', `/api/projects/${pid}/action`, b); S.proj.running = true; renderAll(true); return;
      }
      if (t.dataset.chip) {
        const s = S.proj.shots.find(x => x.id === t.dataset.sid); const f = t.dataset.chip; const n = t.dataset.name;
        let v; if (f === 'scene') v = s.scene === n ? '' : n; else { v = [...(s[f] || [])]; v = v.includes(n) ? v.filter(x => x !== n) : [...v, n]; }
        await api('PATCH', `/api/projects/${pid}/shots/${s.id}`, { [f]: v }); return poll();
      }
      if (t.dataset.ahist) { await api('PATCH', `/api/projects/${pid}/anchors/${t.dataset.aid}`, { image: t.dataset.ahist }); return poll(); }
      if (t.dataset.shist) { await api('PATCH', `/api/projects/${pid}/shots/${t.dataset.sid}`, { keyframe: t.dataset.shist }); return poll(); }
      if (t.dataset.style) { await api('PATCH', `/api/projects/${pid}/settings`, { style_id: t.dataset.style }); return poll(); }
      const x = t.dataset.x;
      if (x === 'scriptEdit') { S.scriptEdit = !S.scriptEdit; return renderPanel(true); }
      if (x === 'scriptSave') {
        const sc = JSON.parse(JSON.stringify(S.proj.script)); sc.title = $('#scTitle').value; sc.logline = $('#scLog').value;
        $$('[data-sl]').forEach(ta => { const [si, li] = ta.dataset.sl.split('.').map(Number); sc.scenes[si].lines[li].text = ta.value; });
        await api('PATCH', `/api/projects/${pid}/script`, sc); S.scriptEdit = false; toast('剧本已保存'); return poll();
      }
      if (x === 'newAnchor') {
        const type = prompt('类型：character（角色）/ scene（场景）/ prop（道具）', 'character'); if (!type) return;
        const name = prompt('名称'); if (!name) return;
        await api('POST', `/api/projects/${pid}/anchors`, { type, name, visual_prompt: '', description: '' }); return poll();
      }
      if (x === 'upAnchor') {
        const [f] = await pickFiles('image/*', false); if (!f) return;
        const fd = new FormData(); fd.append('file', f); await api('POST', `/api/projects/${pid}/anchors/${t.dataset.aid}/image`, fd, true); toast('已设为锁定参考图'); return poll();
      }
      if (x === 'lockAnchor') { const a = S.proj.anchors.find(a => a.id === t.dataset.aid); await api('PATCH', `/api/projects/${pid}/anchors/${a.id}`, { locked: !a.locked }); return poll(); }
      if (x === 'libAnchor') { await api('POST', `/api/projects/${pid}/anchors/${t.dataset.aid}/library`); return toast('已存入资产库'); }
      if (x === 'delAnchor') { if (confirm('删除这个主体？')) { await api('DELETE', `/api/projects/${pid}/anchors/${t.dataset.aid}`); poll(); } return; }
      if (x === 'importLib') return importLibDialog();
      if (x === 'addShot') { await api('POST', `/api/projects/${pid}/shots`, { after: t.dataset.sid, action: '新镜头：描述画面' }); return poll(); }
      if (x === 'upShotVideo') {
        const [f] = await pickFiles('video/*', false); if (!f) return;
        const fd = new FormData(); fd.append('file', f);
        await api('POST', `/api/projects/${pid}/shots/${t.dataset.sid}/video`, fd, true);
        toast(`${t.dataset.sid} 已替换为上传视频`); return poll();
      }
      if (x === 'delShot') { if (confirm(`删除镜头 ${t.dataset.sid}？`)) { await api('DELETE', `/api/projects/${pid}/shots/${t.dataset.sid}`); poll(); } return; }
      if (x === 'bgm') { const [f] = await pickFiles('audio/*', false); if (!f) return; const fd = new FormData(); fd.append('file', f); await api('POST', `/api/projects/${pid}/bgm`, fd, true); toast('配乐已设置，重新合成后生效'); return poll(); }
      if (x === 'bgmDel') { await api('DELETE', `/api/projects/${pid}/bgm`); return poll(); }
      if (x === 'goShot') { e.preventDefault(); const el = document.getElementById('shot-' + t.dataset.sid); if (el) el.scrollIntoView({ behavior: 'smooth', block: 'center' }); return; }
      if (x === 'stopRun') { await api('POST', `/api/projects/${pid}/cancel`); return toast('正在停止当前运行'); }
      if (x === 'resumeRun') { await api('POST', `/api/projects/${pid}/runs/${t.dataset.rid}/resume`); S.proj.running = true; toast('已继续，只处理未完成的部分'); return poll(); }
      if (x === 'useCand') { await api('POST', `/api/projects/${pid}/shots/${t.dataset.sid}/use_candidate`, { attempt: +t.dataset.att, reviewer: S.reviewer || '' }); toast(`${t.dataset.sid} 已切换候选，成片需重新合成`); return poll(); }
      if (x === 'abPick') {
        const sid = t.dataset.sid; const reason = (($(`[data-abr="${sid}"]`) || {}).value || '').trim();
        const r = await api('POST', `/api/projects/${pid}/ab/${sid}`, { choice: t.dataset.c, reason, reviewer: S.reviewer || 'Leo' });
        const row = $(`[data-abrow="${sid}"]`);
        if (row) {
          $$('[data-x="abPick"]', row).forEach(b => b.classList.toggle('pri', b.dataset.c === t.dataset.c));
          const tag = $('.abtag', row);
          if (tag) { tag.hidden = false; tag.textContent = '已选：' + ({ left: '左更好', right: '右更好', same: '差不多' }[t.dataset.c]); }
        }
        const tb = $('#abToolbar'); const sm = r.summary;
        if (tb && sm) {
          tb.innerHTML = `<span class="stat">与来源项目 ${esc(S.proj.source_project || S.proj.v1_source_id || '')} 逐镜盲选：左右顺序随机，不显示版本。已完成 ${sm.answered}/${sm.total}</span>
            ${sm.complete ? `<span class="tag ${sm.target_met ? 'ok' : 'warn'}">新版更好 ${sm.v2_better} · 差不多 ${sm.same} · 旧版更好 ${sm.v1_better}</span>` : ''}`;
        }
        return toast(sm.complete ? '全部镜头已对比，结果已导出' : `${sid} 已记录`);
      }
      if (x === 'cloneV3') {
        const res = await api('POST', `/api/projects/${pid}/clone`, { keep_keyframes: true, keep_voices: true });
        toast(`已克隆 V3 项目：${res.title}`);
        location.hash = `#/agent/${res.id}`;
        return;
      }
      if (x === 'hrev') {
        const sid = t.dataset.sid; const v = f => ($(`[data-rf="${f}"][data-sid="${sid}"]`) || {}).value || '';
        const r = $(`input[name="rc_${sid}"]:checked`);
        const body = { decision: t.dataset.d, reason: v('reason').trim(), reviewer: v('reviewer').trim(), fix_request: v('fix').trim(),
          attempt: t.dataset.d === 'pass' && r ? +r.value : null, regenerate: !!t.dataset.regen };
        if (!body.reason) return toast('请填写结论理由');
        S.reviewer = body.reviewer;
        const res = await api('POST', `/api/projects/${pid}/shots/${sid}/review`, body);
        if (S.revDraft) delete S.revDraft[sid];
        toast(res.regenerating ? `${sid} 已判失败，正在重新生成` : `${sid}：${res.record.status_after}`);
        if (res.regenerating) return poll();
        // V3 §5.1: update the reviewed card in-place so unsaved comments on other cards are never wiped
        const card = $(`[data-rcard="${sid}"]`);
        if (card) {
          const rec = res.record;
          const rtag = $('.rtag', card); if (rtag) rtag.innerHTML = v2tag(rec.status_after);
          $('.rform', card)?.remove(); $('.rops', card)?.remove(); $('.warnbox', card)?.remove();
          const log = $('.rlog', card);
          if (log) {
            log.hidden = false;
            log.innerHTML += `<div>${new Date(rec.ts * 1000).toLocaleString()} · ${esc(rec.reviewer)} · ${esc(rec.decision)} · ${esc(rec.status_before)} → ${esc(rec.status_after)} · 候选 #${esc(rec.attempt ?? '')} · ${esc(rec.reason)}${rec.fix_request ? ' · 修复要求：' + esc(rec.fix_request) : ''}</div>`;
          }
        }
        return;
      }
    } catch (err) { toast(err.message); }
  });
  body.addEventListener('input', e => {
    const t = e.target;
    if (t.dataset && t.dataset.rf) {
      const sid = t.dataset.sid;
      S.revDraft = { ...(S.revDraft || {}), [sid]: { ...((S.revDraft || {})[sid] || {}), [t.dataset.rf]: t.value } };
      if (t.dataset.rf === 'reviewer') S.reviewer = t.value;
    }
  });
  body.addEventListener('change', async e => {
    const t = e.target; const pid = S.pid;
    if (t.dataset.rsel) {   // choose a candidate without re-rendering (keeps what the reviewer typed)
      S.revSel = { ...(S.revSel || {}), [t.dataset.rsel]: +t.value };
      $$(`input[name="rc_${t.dataset.rsel}"]`).forEach(r => r.closest('.rcand').classList.toggle('on', r.checked));
      return;
    }
    if (t.dataset.rf) { if (t.dataset.rf === 'reviewer') S.reviewer = t.value; return; }
    if (t.dataset.abr !== undefined) return;
    try {
      if (t.dataset.sf) {
        let v = t.value; if (t.dataset.sf === 'duration') v = +v;
        const patch = { [t.dataset.sf]: v };
        if (t.dataset.sf === 'speaker' && !v) patch.dialogue = '';
        await api('PATCH', `/api/projects/${pid}/shots/${t.dataset.sid}`, patch);
      } else if (t.dataset.af) {
        await api('PATCH', `/api/projects/${pid}/anchors/${t.dataset.aid}`, { [t.dataset.af]: t.value });
      } else if (t.dataset.ps) {
        let v = t.type === 'checkbox' ? t.checked : t.value;
        if (t.dataset.ps === 'target_duration') v = +v;
        await api('PATCH', `/api/projects/${pid}/settings`, { [t.dataset.ps]: v });
      } else if (t.id === 'vmode') {
        S.meta.settings = await api('POST', '/api/settings', { video_mode: t.value });
      } else if (t.id === 'subs') {
        S.meta.settings = await api('POST', '/api/settings', { burn_subtitles: t.checked });
      }
      setTimeout(() => { t.blur && t.blur(); poll(); }, 50);
    } catch (err) { toast(err.message); }
  });
}
async function importLibDialog() {
  const lib = await api('GET', '/api/library');
  const m = document.createElement('div'); m.className = 'modal';
  m.innerHTML = `<div class="box"><h3 style="margin-top:0">从资产库导入主体</h3>${lib.length ? `<div class="agrid">${lib.map(a => `<div class="acard"><div class="img" style="background-image:url('/lib/${encodeURIComponent(a.image)}')"></div>
    <div class="bd"><b>${esc(a.name)}</b> <span class="tag">${TYPE_NAME[a.type] || a.type}</span><div class="ops"><button class="btn sm pri" data-imp="${a.lib_id}">导入</button></div></div></div>`).join('')}</div>` : '<div class="empty">资产库是空的。在「主体」卡片上点「存入资产库」即可沉淀可复用的角色/场景/道具。</div>'}
    <div class="toolbar" style="margin-top:14px"><button class="btn" data-close>关闭</button></div></div>`;
  document.body.appendChild(m);
  m.onclick = async e => {
    if (e.target === m || e.target.dataset.close !== undefined) return m.remove();
    if (e.target.dataset.imp) { await api('POST', `/api/projects/${S.pid}/library_import`, { lib_id: e.target.dataset.imp }); toast('已导入并锁定'); m.remove(); poll(); }
  };
}

// ============================================================ other pages
async function renderProjects() {
  const list = await api('GET', '/api/projects');
  $('#main').innerHTML = `<div class="page"><h2>项目</h2><div class="desc">所有作品都保存在本地 data/projects 文件夹。</div>
    <div class="pgrid">${list.map(projCard).join('') || '<div class="stat">还没有项目</div>'}</div></div>`;
  bindProjCards();
}
async function renderAssets() {
  const lib = await api('GET', '/api/library');
  $('#main').innerHTML = `<div class="page"><h2>资产库</h2><div class="desc">跨项目复用的主体锚点（角色 / 场景 / 道具）。在项目的「主体」页点「存入资产库」沉淀，新项目里「从资产库导入」即可保持同一形象。</div>
    ${lib.length ? `<div class="agrid">${lib.map(a => `<div class="acard"><div class="img" style="background-image:url('/lib/${encodeURIComponent(a.image)}')" data-z="/lib/${encodeURIComponent(a.image)}"></div>
      <div class="bd"><b>${esc(a.name)}</b> <span class="tag">${TYPE_NAME[a.type] || a.type}</span><div class="stat" style="font-size:12px;margin-top:4px">${esc((a.visual_prompt || a.description || '').slice(0, 80))}</div>
      <div class="ops">${S.lastPid ? `<button class="btn sm pri" data-imp="${a.lib_id}">导入到最近项目</button>` : ''}<button class="btn sm ghost danger" data-del="${a.lib_id}">删除</button></div></div></div>`).join('')}</div>`
      : '<div class="empty"><b>资产库是空的</b>生成主体后，在主体卡片上点「存入资产库」。</div>'}</div>`;
  $('#main').onclick = async e => {
    const t = e.target;
    if (t.dataset.z) return lightbox(t.dataset.z);
    if (t.dataset.imp) { await api('POST', `/api/projects/${S.lastPid}/library_import`, { lib_id: t.dataset.imp }); toast('已导入'); }
    if (t.dataset.del) { await api('DELETE', `/api/library/${t.dataset.del}`); renderAssets(); }
  };
}
async function renderSettings() {
  $('#main').onclick = null;
  const [s, cat] = await Promise.all([api('GET', '/api/settings'), api('GET', '/api/models/available')]);
  const slot = {}; cat.slots.forEach(x => { slot[x.key] = x; });
  const row = (k, label, help, type = 'text', opts) => `<div class="row"><label>${label}</label>${opts
    ? `<select data-k="${k}">${opts.map(([v, n]) => `<option value="${v}" ${String(s[k]) === String(v) ? 'selected' : ''}>${n}</option>`).join('')}</select>`
    : type === 'checkbox' ? `<input type="checkbox" data-k="${k}" ${s[k] ? 'checked' : ''} style="justify-self:start">`
    : `<input type="${type}" data-k="${k}" value="${esc(Array.isArray(s[k]) ? s[k].join(',') : s[k])}" ${type === 'password' ? 'autocomplete="off"' : ''}>`}${help ? `<small>${help}</small>` : ''}</div>`;
  // V5.4: selectors come from /api/models/available; the saved value is whatever is shown (preset or custom)
  const mlabel = (m, sl) => `${m.id}${m.id === sl.default ? '  ★ SOTA' : ''}${m.tag ? `  · ${m.tag}` : ''}`;
  const pick = (k, help) => {
    const sl = slot[k]; const models = cat.domains[sl.domain].models;
    const cur = String(s[k] || ''); const custom = cur && !models.some(m => m.id === cur);
    return `<div class="row"><label>${sl.label}</label><div class="mpick"><select data-mpick="${k}">${models.map(m => `<option value="${m.id}" ${m.id === cur ? 'selected' : ''}>${esc(mlabel(m, sl))}</option>`).join('')}
      <option value="__custom" ${custom ? 'selected' : ''}>自定义…</option></select>
      <input data-k="${k}" value="${esc(cur)}" placeholder="自定义模型名" class="${custom ? '' : 'hidden'}"><span class="sbadge" data-sb="${k}"></span></div>${help ? `<small>${help}</small>` : ''}</div>`;
  };
  const sotaBox = `<div class="sotabox"><div class="sotah"><div><b>当前使用的模型</b><span class="stat"> · 预设核验日期 ${esc(cat.verified_on)}</span></div>
      <button class="btn pri" id="applySota" title="只改模型名称；API Key 和其他设置保持不变">一键应用推荐预设</button></div>
    <div class="sotagrid">${cat.slots.map(x => `<div class="sotacell ${x.is_sota ? 'ok' : 'old'}"><span class="k">${esc(x.label)}</span><code>${esc(x.current || '（未设置）')}</code>
      <span class="sbadge ${x.is_sota ? 'sota' : 'old'}">${x.is_sota ? '推荐' : `非推荐 · 建议 ${esc(x.default)}`}</span></div>`).join('')}</div>
    <div class="stat" style="margin-top:6px">只保留四个核心模型：思考与看图、图像生成、视频生成（自带对白、旁白、音效、配乐）、质检。不再有配音、口型、配乐、语音识别环节。</div>
    <div class="notice">只调用你选的模型，失败时直接报错，不会悄悄换模型。</div></div>`;
  $('#main').innerHTML = `<div class="page"><h2>设置</h2><div class="desc">所有配置保存在本地 data/settings.json。Key 只保存在你的电脑上。</div>${sotaBox}<div class="form">
    <h3>阿里云百炼 · DashScope</h3>
    ${row('dashscope_api_key', 'DashScope API Key', '在 百炼控制台 → API-KEY 获取。填写后图片、视频和质检使用真实模型；不填则为免费的模拟模式。', 'password')}
    ${row('dashscope_region', '地域', '', 'text', [['cn', '中国内地（北京）dashscope.aliyuncs.com'], ['intl', '国际（新加坡）dashscope-intl.aliyuncs.com']])}
    ${row('dashscope_base_url', '自定义 Base URL', '可选，留空按地域自动选择')}
    <h3>四个核心模型</h3>
    ${pick('llm_model', 'Agent 思考、读图、写剧本和分镜，需要支持 function calling；识别上传图片和质检看图也用它。')}
    ${pick('image_model', '生成主体设定图（角色、场景、道具）和首帧，作为「图1、图2…」喂给视频模型保持一致。使用 qwen-image-3.0-pro（多参考图 i2i 已实测通过）。')}
    ${pick('video_model', 'happywan-prime：一次生成 2-45 秒，自带对白、旁白、音效和配乐，口型与声音一致；提示词可写多镜头，最多 50 张参考图。')}
    ${pick('omni_model', '质检：同时检查成片的画面和声音。')}
    <h3>接口与生成参数</h3>
    ${row('llm_base_url', 'LLM Base URL', '留空 = 百炼 OpenAI 兼容接口。')}
    ${row('llm_api_key', 'LLM API Key', '留空 = 使用上面的 DashScope Key', 'password')}
    ${row('segment_seconds', '每段一次生成（秒）', '一次 HappyWan 调用的片段长度，5-45 秒（默认 10），约每 3 秒一个镜头；越长同一次生成里的镜头越连贯，重做一个片段的成本也越高', 'number')}
    ${row('video_resolution', '视频分辨率', 'HappyWan 按秒计费：约 ¥0.36/s（480P）、¥0.72/s（720P）、¥1.44/s（1080P）', 'text', [['1080P', '1080P'], ['720P', '720P'], ['480P', '480P']])}
    <h3>行为</h3>
    ${row('segment_review', '片段模型质检', '每段使用 omni 对照主体参考图，失败最多重做一次，费用计入预算', 'checkbox')}
    ${row('film_cap_cny', '单条成片累计硬上限（元）', '默认 100。确认超预算时可改为 150、200 等，保存后继续', 'number')}
    ${row('budget_limit_cny', '项目预算（元）', '与成片上限同时生效，取较小值', 'number')}
    ${row('media_mode', '生成模式', '', 'text', [['auto', '自动（有 Key 用真实模型）'], ['real', '真实模型'], ['mock', '模拟（不花钱，用于调试流程）']])}
    ${row('burn_subtitles', '烧录字幕', '', 'checkbox')}
    ${row('run_cap_cny', '单次运行上限（元）', '每次质检或修复运行最多花费', 'number')}
    ${row('render_height', '成片分辨率', '', 'text', [['1080', '1080p（高清）'], ['720', '720p（更快）']])}
    ${row('render_crf', '成片画质 CRF', '越小越清晰，建议 16-20', 'number')}
    ${row('image_workers', '图片并发数', '', 'number')}
    ${row('video_workers', '视频并发数', '注意账号的并发限额', 'number')}
    <div class="toolbar" style="margin-top:20px"><button class="btn pri" id="saveSet">保存</button><button class="btn" id="testSet">测试连接</button><span class="stat" id="testRes"></span></div>
  </div>
  <div class="form" id="v2tools">
    <h3>模型能力探测（V3 质量优先）</h3><div id="probeBox" class="stat">加载中…</div>
    <h3>首页封面</h3><div id="coverBox" class="stat">加载中…</div>
    <h3>服务状态</h3><div id="svcBox" class="stat">加载中…</div>
  </div></div>`;
  loadProbe(); loadCovers(); loadService();
  const modelInfo = (k, v) => { const m = cat.domains[slot[k].domain].models.find(x => x.id === v); return m || null; };
  const refreshBadge = k => {
    const v = ($(`input[data-k="${k}"]`).value || '').trim(); const m = modelInfo(k, v); const b = $(`[data-sb="${k}"]`);
    if (!b) return;
    if (v === slot[k].default) { b.className = 'sbadge sota'; b.textContent = 'SOTA'; b.title = ''; }
    else if (m && m.experimental) { b.className = 'sbadge exp'; b.textContent = m.tag || '实验'; b.title = m.note || ''; }
    else if (m) { b.className = 'sbadge'; b.textContent = m.tag || ''; b.title = m.note || ''; }
    else { b.className = 'sbadge exp'; b.textContent = '自定义'; b.title = '不在核验列表中'; }
  };
  $$('[data-mpick]').forEach(sel => {
    sel.onchange = () => {
      const inp = $(`input[data-k="${sel.dataset.mpick}"]`);
      if (sel.value === '__custom') { inp.classList.remove('hidden'); inp.focus(); } else { inp.value = sel.value; inp.classList.add('hidden'); }
      refreshBadge(sel.dataset.mpick);
    };
    $(`input[data-k="${sel.dataset.mpick}"]`).oninput = () => refreshBadge(sel.dataset.mpick);
    refreshBadge(sel.dataset.mpick);
  });
  $('#applySota').onclick = async () => {
    const n = cat.slots.filter(x => !x.is_sota).length;
    if (!confirm(n ? `把 ${n} 项模型设置改为 SOTA 预设？API Key 和其他设置不会改动。` : '所有模型已经是 SOTA 预设，仍要重新写入吗？')) return;
    const r = await api('POST', '/api/settings/apply-sota', {});
    S.meta = await api('GET', '/api/meta'); renderFoot();
    toast(`已应用 SOTA 预设（改动 ${Object.keys(r.applied).length} 项）`); renderSettings();
  };
  // live DashScope model ids (LLM and VL only), added below the verified list; never blocks the page
  api('GET', '/api/models/available?live=1').then(d => {
    const extra = (d.live && d.live.extra) || [];
    if (!extra.length) return;
    ['llm_model'].forEach(k => {
      const sel = $(`select[data-mpick="${k}"]`); if (!sel) return;
      const g = document.createElement('optgroup'); g.label = '百炼实时列表（未核验）';
      extra.forEach(id => { const o = document.createElement('option'); o.value = id; o.textContent = id; g.appendChild(o); });
      sel.insertBefore(g, sel.querySelector('option[value="__custom"]'));
    });
  }).catch(() => {});
  $('#v2tools').onclick = v2toolsClick;
  $('#saveSet').onclick = async () => {
    const patch = {};
    $$('[data-k]').forEach(i => {
      const k = i.dataset.k; let v = i.type === 'checkbox' ? i.checked : i.value;
      if (k.endsWith('_models')) v = v.split(',').map(x => x.trim()).filter(Boolean);
      if (i.type === 'number' || k === 'render_height') v = +v;
      if (k === 'run_cap_cny') v = +v;
      patch[k] = v;
    });
    await api('POST', '/api/settings', patch); S.meta = await api('GET', '/api/meta'); renderFoot(); toast('已保存');
  };
  $('#testSet').onclick = async () => {
    $('#saveSet').click(); $('#testRes').textContent = '测试中…';
    const r = await api('POST', '/api/test_connection');
    $('#testRes').innerHTML = `大模型：${r.llm.ok ? `✅ ${esc(r.llm.model)}` : `❌ ${esc(r.llm.error)}`}<br>DashScope：${r.dashscope.ok ? '✅ 可用' : `⚠ ${esc(r.dashscope.error || r.dashscope.detail)}`}`;
  };
}

// ---- settings: V2 tools (covers, service, model comparison, calibration)
async function loadCovers() {
  const box = $('#coverBox'); if (!box) return;
  const d = await api('GET', '/api/covers');
  const j = d.job || {};
  box.innerHTML = `<div class="toolbar"><button class="btn" data-v2="genAll" ${j.running ? 'disabled' : ''}>为没有封面的技能各生成 3 张候选</button>
      <span>已花费 ¥${(+d.spent_cny || 0).toFixed(2)}${j.running ? ` · 生成中 ${j.done}/${j.total}（${esc(j.skill)}）` : ''}${j.error ? ` · ${esc(j.error)}` : ''}</span></div>
    ${d.skills.map(k => `<div class="covrow"><div class="covh"><b>${esc(k.name)}</b> ${k.cover ? '<span class="tag ok">已选定</span>' : '<span class="tag warn">未选定</span>'}
        ${k.selected ? `<span>${esc(k.selected.selected_by)} · ${new Date(k.selected.selected_at * 1000).toLocaleString()} · ${Math.round(k.selected.bytes / 1024)} KB</span>` : ''}
        <button class="btn sm" data-v2="gen" data-skill="${k.id}" ${j.running ? 'disabled' : ''}>再生成 3 张</button></div>
      <div class="covcands">${k.cover ? `<figure class="sel"><img src="${esc(k.cover)}"><figcaption>当前封面</figcaption></figure>` : ''}
        ${k.candidates.slice(-6).map(c => `<figure class="${c.selected ? 'on' : ''}"><img src="${esc(c.url)}" loading="lazy" data-zoom="${esc(c.url)}">
          <figcaption>${c.text_check && c.text_check.has_text ? `<span class="tag err">疑似有文字</span> ${esc(c.text_check.note || '')}` : c.text_check && c.text_check.checked ? '<span class="tag ok">未检出文字</span>' : '<span class="tag">未检查</span>'}
          <button class="btn sm ${c.selected ? '' : 'pri'}" data-v2="pick" data-skill="${k.id}" data-file="${esc(c.file)}">${c.selected ? '已选' : '选这张'}</button></figcaption></figure>`).join('')}</div></div>`).join('')}`;
  if (j.running) setTimeout(loadCovers, 4000);
}
async function loadService() {
  const box = $('#svcBox'); if (!box) return;
  const d = await api('GET', '/api/service');
  const up = d.uptime_s; const h = Math.floor(up / 3600), m = Math.floor(up % 3600 / 60);
  box.innerHTML = `<p>运行 ${h} 小时 ${m} 分 · 进程 ${d.pid} · 今日花费约 ¥${d.today_spend_cny} · ${d.media_mode === 'real' ? '真实模型' : '模拟模式'}</p>
    <p>正在进行：${d.active.length ? d.active.map(a => esc((a.run && a.run.label) || a.project)).join('，') : '无'}</p>
    ${(d.startup.model_warnings || []).map(w => `<p class="err-t">${esc(w)}</p>`).join('')}
    ${(d.startup.interrupted_runs || []).length ? `<p>启动时发现 ${d.startup.interrupted_runs.length} 个中断的运行，可在对应项目的故事板继续。</p>` : ''}
    <p>关闭浏览器标签页不会中断后台任务。</p>
    <div class="toolbar"><button class="btn danger" data-v2="stop">停止服务</button><button class="btn" data-v2="stopAfter">等待当前运行结束后停止</button></div>`;
}
async function loadProbe() {
  const box = $('#probeBox'); if (!box) return;
  const d = await api('GET', '/api/model_probe');
  const j = d.job || {}; const rep = d.report;
  const entries = rep ? Object.entries(rep.models || {}) : [];
  box.innerHTML = `<div class="toolbar"><button class="btn pri" data-v2="probeRun" ${j.running ? 'disabled' : ''}>探测当前 Key 可用旗舰模型并自动启用</button>
    <span>${j.running ? `探测中 ${j.done}/${j.total}` : rep ? `最近探测：${new Date(rep.probed_at * 1000).toLocaleString()}` : '尚未执行探测'}${j.error ? ` · ${esc(j.error)}` : ''}</span></div>
    ${entries.length ? `<table class="tbl"><tr><th>模型</th><th>类别</th><th>可用</th><th>耗时</th></tr>${entries.map(([m, v]) => `<tr><td>${esc(m)}</td><td>${esc(v.kind || '')}</td><td>${v.available ? '<span class="tag ok">可用</span>' : '<span class="tag err">不可用</span>'}</td><td>${v.elapsed_s != null ? v.elapsed_s + 's' : '—'}</td></tr>`).join('')}</table>` : ''}`;
  if (j.running) setTimeout(loadProbe, 2500);
}
async function loadModelCompare() {
  const box = $('#mcBox'); if (!box) return;
  clearTimeout(S.mcTimer);
  if ($$('video', box).some(v => !v.paused)) { S.mcTimer = setTimeout(loadModelCompare, 3000); return; }
  const d = await api('GET', '/api/model_compare');
  const r = d.latest; const j = d.job;
  const projs = await api('GET', '/api/projects');
  box.innerHTML = `<div class="toolbar"><select id="mcProj">${projs.map(p => `<option value="${p.id}">${esc(p.title)} (${p.id})</option>`).join('')}</select>
      <select id="mcPair"><option value="happywan,happywan-prime">HappyWan vs HappyWan Prime</option><option value="wan3.0-video-prime,happywan-prime">Wan 3.0 Prime vs HappyWan Prime</option><option value="wan3.0-video,wan3.0-video-prime">Wan 3.0 vs Wan 3.0 Prime</option><option value="wan2.7-i2v,wan3.0-video">Wan 2.7 vs Wan 3.0</option></select>
      <select id="mcRes"><option value="1080P">1080P</option><option value="720P">720P</option></select>
      <button class="btn" data-v2="mcRun" ${j.running ? 'disabled' : ''}>运行对比（3 类镜头 × 2 模型）</button>
      <span>${j.running ? `进行中 ${j.done}/${j.total}` : ''}${j.error ? ` · ${esc(j.error)}` : ''} · 当前路由：${Object.keys(d.routes).length ? esc(JSON.stringify(d.routes)) : '无（全部用默认模型）'}</span></div>
    ${r ? `<p>最近一次：${esc(r.run_id)}（${esc((r.models || []).join(' vs '))} · ${esc(r.resolution || '720P')}） · 已用约 ¥${r.spent_cny}${r.error ? ' · ' + esc(r.error) : ''}</p>
      ${r.items.map(it => `<div class="abrow" data-mcrow="${it.type}"><div class="abh"><b>${{ portrait: '人物特写', state_change: '状态变化', scenic: '大场景空镜' }[it.type] || it.type}</b> <span>${esc(it.shot)}</span></div>
        <div class="abpair">${it.left ? `<video src="${esc(it.left)}" controls preload="metadata"></video>` : '<div class="ph">生成失败</div>'}${it.right ? `<video src="${esc(it.right)}" controls preload="metadata"></video>` : '<div class="ph">生成失败</div>'}</div>
        <div class="ops">${['left', 'same', 'right'].map(c => `<button class="btn sm ${it.choice === c ? 'pri' : ''}" data-v2="mcPick" data-run="${r.run_id}" data-type="${it.type}" data-c="${c}">${{ left: '左更好', same: '差不多', right: '右更好' }[c]}</button>`).join('')}</div></div>`).join('')}
      ${r.revealed ? `<p>揭晓：${r.revealed.map(x => `${x.type} 左=${esc(x.left_model)}`).join('；')}</p><button class="btn" data-v2="mcApply" data-run="${r.run_id}">按选择设置路由</button>` : ''}` : '<p>还没有对比结果。</p>'}`;
  if (j.running) S.mcTimer = setTimeout(loadModelCompare, 8000);
}
async function loadCalibration() {
  const box = $('#calBox'); if (!box) return;
  const d = await api('GET', '/api/calibration');
  const rows = Object.entries(d.by_check);
  const trend = v => (v.trend || []).length > 1 ? `，趋势 ${v.trend.slice(-8).map(x => Math.round(x * 100) + '%').join(' → ')}` : '';
  box.innerHTML = `<p>人工标注 ${d.labels} 条。某类模型检查在至少 ${d.gate.min_labels} 条上精确率 ≥ ${d.gate.min_precision} 才能单独判失败。</p>
    ${rows.length ? `<table class="tbl"><tr><th>检查</th><th>提示数</th><th>精确率</th><th>召回率</th><th>可自动判失败</th></tr>${rows.map(([k, v]) => `<tr><td>${esc(k)}</td><td>${v.flagged}</td><td>${v.precision ?? '—'}</td><td>${v.recall ?? '—'}</td><td>${v.may_autofail ? '是' : '否'}</td></tr>`).join('')}</table>` : ''}
    ${Object.entries(d.state_models || {}).map(([m, v]) => `<p>状态复核 ${esc(m)} 与人工一致率 ${v.agreement ?? '—'}（${v.n} 条）${trend(v)}</p>`).join('')}
    ${Object.entries(d.lipsync_models || {}).map(([m, v]) => `<p>口型评委 ${esc(m)} 与人工一致率 ${v.agreement ?? '—'}（${v.n} 条）${trend(v)}</p>`).join('')}`;
}
async function v2toolsClick(e) {
  const t = e.target.closest('[data-v2],[data-zoom]'); if (!t) return;
  try {
    if (t.dataset.zoom) return lightbox(t.dataset.zoom);
    const a = t.dataset.v2;
    if (a === 'probeRun') { await api('POST', '/api/model_probe', { apply: true }); toast('开始探测可用旗舰模型…'); return loadProbe(); }
    if (a === 'genAll') { const d = await api('GET', '/api/covers'); const ids = d.skills.filter(k => !k.cover).map(k => k.id); if (!ids.length) return toast('每个技能都已选定封面'); await api('POST', '/api/covers/generate', { skills: ids, n: 3 }); toast('开始生成封面候选'); return loadCovers(); }
    if (a === 'gen') { await api('POST', '/api/covers/generate', { skills: [t.dataset.skill], n: 3 }); toast('开始生成'); return loadCovers(); }
    if (a === 'pick') { const by = S.reviewer || prompt('挑选人', 'Leo') || ''; S.reviewer = by; await api('POST', '/api/covers/select', { skill: t.dataset.skill, file: t.dataset.file, reviewer: by }); S.meta = await api('GET', '/api/meta'); toast('封面已更新'); return loadCovers(); }
    if (a === 'stop') { if (!confirm('确定停止本地服务？停止后需要重新运行 start 才能使用。')) return; await api('POST', '/api/service/stop', {}); return toast('服务即将停止'); }
    if (a === 'stopAfter') { const r = await api('POST', '/api/service/stop', { when: 'after_runs' }); return toast(`将在 ${r.waiting_for} 个运行结束后停止`); }
    if (a === 'mcRun') { await api('POST', '/api/model_compare/run', { project: $('#mcProj').value, models: $('#mcPair').value, resolution: $('#mcRes').value }); toast('对比已开始'); return loadModelCompare(); }
    if (a === 'mcPick') {
      await api('POST', `/api/model_compare/${t.dataset.run}/choose`, { type: t.dataset.type, choice: t.dataset.c });
      const row = $(`[data-mcrow="${t.dataset.type}"]`);
      if (row) $$('[data-v2="mcPick"]', row).forEach(b => b.classList.toggle('pri', b.dataset.c === t.dataset.c));
      if ($$('[data-mcrow]').every(r => $('.btn.pri[data-v2="mcPick"]', r))) return loadModelCompare();
      return toast(`${t.dataset.type} 已记录`);
    }
    if (a === 'mcApply') { const r = await api('POST', `/api/model_compare/${t.dataset.run}/apply`); toast('路由：' + JSON.stringify(r.routes)); return loadModelCompare(); }
  } catch (err) { toast(err.message); }
}

// V3 §5.2: keyboard shortcuts in QA review (Space = play/pause, 1/2/3 = pick candidate, Enter = next shot).
// Enter keeps the typed draft and moves on; it never records a verdict.
document.addEventListener('focusin', e => { const c = e.target.closest?.('[data-rcard]'); if (c) S.revActive = c.dataset.rcard; });
document.addEventListener('pointerdown', e => { const c = e.target.closest?.('[data-rcard]'); if (c) S.revActive = c.dataset.rcard; });
document.addEventListener('keydown', e => {
  if (!S.pid || S.tab !== 'review' || e.isComposing || e.ctrlKey || e.metaKey || e.altKey) return;
  const el = document.activeElement || {};
  const typing = (el.tagName === 'INPUT' && el.type !== 'radio') || ['TEXTAREA', 'SELECT'].includes(el.tagName);
  const cards = $$('[data-rcard]');
  const card = cards.find(c => c.dataset.rcard === S.revActive) || cards[0];
  if (!card) return;
  if (e.key === 'Enter' && (el.dataset?.rf || !['BUTTON', 'A', 'INPUT', 'TEXTAREA', 'SELECT'].includes(el.tagName))) {
    e.preventDefault();
    const next = cards.slice(cards.indexOf(card) + 1).find(c => $('.rform', c)) || cards[cards.indexOf(card) + 1];
    if (!next) return;
    S.revActive = next.dataset.rcard;
    next.scrollIntoView({ behavior: 'smooth', block: 'start' });
    $('[data-rf="reason"]', next)?.focus({ preventScroll: true });
  } else if (!typing && e.key === ' ') {
    e.preventDefault();
    const v = $('.rcand.on video', card) || $('video', card);
    if (v) v.paused ? v.play().catch(() => {}) : v.pause();
  } else if (!typing && ['1', '2', '3'].includes(e.key)) {
    const radio = $$('input[data-rsel]', card)[+e.key - 1];
    if (radio) { e.preventDefault(); radio.click(); $$('.rcand', card).forEach(x => x.classList.toggle('on', x.contains(radio))); }
  }
});

// V3 §5.2: keyboard shortcuts for Blind A/B (1/2/3 = Left/Same/Right, Space = play/pause pair)
document.addEventListener('keydown', e => {
  if (!S.pid || S.tab !== 'ab') return;
  const tag = (document.activeElement || {}).tagName;
  if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;
  const rows = $$('[data-abrow]');
  if (!rows.length) return;
  const row = rows.find(r => r.dataset.abrow === S.abActive)
    || rows.find(r => !$('.btn.pri[data-x="abPick"]', r))
    || rows[0];
  if (e.key === ' ') {
    e.preventDefault();
    const vids = $$('video', row);
    const anyPlaying = vids.some(v => !v.paused);
    vids.forEach(v => { if (anyPlaying) v.pause(); else v.play().catch(() => {}); });
  } else if (e.key === '1' || e.key === '2' || e.key === '3') {
    e.preventDefault();
    const c = { '1': 'left', '2': 'same', '3': 'right' }[e.key];
    $(`[data-x="abPick"][data-c="${c}"]`, row)?.click();
  }
});

boot();
