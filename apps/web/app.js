import {
  reicon,
  enhanceSelects,
  syncSelectLabels,
  bindInteractiveRegion,
  mountTopbarActions,
  createGlobalModelControl,
  createGlobalPreferencesControl,
  openGlobalModelModal
} from './navigation.js';

const API = '/api';
const POLL_MS = 2000;
const TIMEOUT_MS = 12000;
const PHASE = {
  draft: ['待立项审核', 'wait'],
  approved: ['已批准方案', 'info'],
  queued: ['排队中', 'run'],
  generating: ['生成中', 'run'],
  verifying: ['自检中', 'run'],
  ready: ['待总审', 'ok'],
  accepted: ['已验收', 'ok'],
  blocked: ['已暂停', 'warn'],
  cancelled: ['已停止', 'mute']
};
const ACTIVE_JOB = new Set(['queued', 'running']);
const ACTIVE_PHASE = new Set(['queued', 'generating', 'verifying']);
const DEFAULT_MATS = [
  { name: 'PROPOSAL.md', title: '项目申报书' },
  { name: 'PITCH_OUTLINE.md', title: '路演与答辩Q&A' },
  { name: 'AI_DISCLOSURE.md', title: 'AI合规声明' },
  { name: 'SUBMISSION_CHECKLIST.md', title: '赛前核对单' }
];

const initialFilter = new URLSearchParams(location.search).get('view') === 'deliveries' ? 'done' : 'all';
if (location.search.includes('view=deliveries')) {
  history.replaceState(null, '', '/' + location.hash);
}

const S = {
  token: '',
  caps: {},
  projects: [],
  opps: [],
  filter: initialFilter,
  listSig: '',
  sel: '',
  proj: null,
  editingIdea: false,
  seq: 0,
  timer: 0,
  tickTimer: 0,
  runStartedAt: 0,
  busy: false,
  dl: false,
  sig: {},
  open: new Set(),
  activeMat: '',
  matCache: {}
};

const $ = id => document.getElementById(id);
const enc = encodeURIComponent;

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'class') el.className = v;
    else if (k === 'value') el.value = v;
    else if (k === 'style') Object.assign(el.style, v);
    else el.setAttribute(k, v === true ? '' : String(v));
  }
  el.append(...kids.flat(9).filter(c => c != null && c !== false && c !== '').map(c => (c instanceof Node ? c : String(c))));
  return el;
}

const when = s => {
  const d = new Date(s);
  return s && !isNaN(d) ? d.toLocaleString('zh-CN', { hour12: false, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' }) : '—';
};
const baseName = s => { s = String(s || ''); return s.slice(Math.max(s.lastIndexOf('/'), s.lastIndexOf(String.fromCharCode(92))) + 1); };
const errText = e => (e == null ? '' : typeof e === 'string' ? e : e.message || e.code || '');
const phaseOf = ph => PHASE[ph] || ['待处理', 'mute'];
const jobSig = j => (j ? [j.id, j.status, j.stage, j.substage, j.cancel_requested, j.attempt_id] : null);
const isRunning = p => !!p && (p.job ? ACTIVE_JOB.has(p.job.status) : ACTIVE_PHASE.has(p.phase));
const isCancelling = p => !!(p.job && p.job.cancel_requested);
const isDone = p => p.phase === 'ready' || p.phase === 'accepted';
const modelOk = () => !!(S.caps.model && S.caps.model.available);

function foldSummary(text) {
  return h('summary', {}, reicon('chevronRight'), h('span', {}, text));
}

function cleanUserText(line) {
  const s = String(line || '');
  if (/window\.runContestApp|window\.analyzeCourses|#scenario-input|#run-action|#result-panel/.test(s)) return '';
  return s.replace(/（(?:app\/|materials\/)[^）]+）/g, '').trim();
}

/* ---------- Lightweight Safe Markdown Renderer (Zero Raw ### / ** Clutter) ---------- */
function appendInlineFormatted(parent, text) {
  const re = /\*\*(.+?)\*\*|`([^`]+)`/g;
  let last = 0, m;
  while ((m = re.exec(text)) !== null) {
    if (m.index > last) parent.append(document.createTextNode(text.slice(last, m.index)));
    if (m[1] !== undefined) parent.append(h('strong', {}, m[1]));
    else parent.append(h('code', {}, m[2]));
    last = re.lastIndex;
  }
  if (last < text.length) parent.append(document.createTextNode(text.slice(last)));
}

function renderMarkdownNodes(mdText) {
  const box = h('div', { class: 'mat-doc' });
  const lines = String(mdText || '').split('\n');
  let listEl = null;
  const flushList = () => { if (listEl) { box.append(listEl); listEl = null; } };

  for (const raw of lines) {
    const ln = raw.trim();
    if (!ln) { flushList(); continue; }
    if (ln.startsWith('# ')) {
      flushList();
      const el = h('h3', {});
      appendInlineFormatted(el, ln.slice(2).trim());
      box.append(el);
    } else if (ln.startsWith('## ') || ln.startsWith('### ')) {
      flushList();
      const txt = ln.replace(/^#{2,3}\s+/, '').trim();
      const el = h('h4', {});
      appendInlineFormatted(el, txt);
      box.append(el);
    } else if (/^(?:[-*]|\d+\.)\s+/.test(ln)) {
      if (!listEl) listEl = h('ul', {});
      const itemTxt = ln.replace(/^(?:[-*]|\d+\.)\s+/, '').replace(/^\[[ xX]\]\s*/, '☐ ');
      const li = h('li', {});
      appendInlineFormatted(li, itemTxt);
      listEl.append(li);
    } else {
      flushList();
      const p = h('p', {});
      appendInlineFormatted(p, ln.replace(/^>\s*/, ''));
      box.append(p);
    }
  }
  flushList();
  return box;
}

function printMaterialDocument(title, mdText) {
  const win = window.open('', '_blank', 'width=900,height=760');
  if (!win) { notify('浏览器拦截了弹出窗口，请允许后重试。', 'warn'); return; }
  const docNode = renderMarkdownNodes(mdText);
  win.document.write(`<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>${title}</title>
  <style>
    body{font-family:-apple-system,BlinkMacSystemFont,"PingFang SC","Microsoft YaHei UI",sans-serif;color:#181818;max-width:760px;margin:40px auto;padding:0 24px;line-height:1.75;font-size:14px}
    h3{font-size:20px;margin:0 0 16px}
    h4{font-size:16px;margin:24px 0 8px}
    p{margin:8px 0;color:#333}
    ul{margin:8px 0;padding-left:20px}
    li{margin:6px 0}
    @media print{body{margin:16px auto}}
  </style></head><body></body></html>`);
  win.document.close();
  win.document.body.append(docNode);
  setTimeout(() => { win.focus(); win.print(); }, 120);
}

/* ---------- Mount Unified Global Topbar Actions ---------- */
const globalModelBtn = createGlobalModelControl(updated => {
  if (updated?.capabilities) S.caps = updated.capabilities;
  if (S.proj) { S.sig = {}; render(); }
});
const globalPrefsBtn = createGlobalPreferencesControl();
mountTopbarActions(globalModelBtn, globalPrefsBtn);

/* ---------- API ---------- */
async function api(path, opt = {}) {
  const ctl = new AbortController();
  const timer = setTimeout(() => ctl.abort(), path.endsWith('/business') ? 195000 : path.endsWith('/recheck') ? 80000 : TIMEOUT_MS);
  let res;
  try {
    res = await fetch(API + path, { ...opt, signal: ctl.signal, headers: { Accept: 'application/json', ...opt.headers } });
  } catch (e) {
    const x = new Error(e.name === 'AbortError' ? '服务响应超时' : '无法连接本地服务');
    x.net = true;
    throw x;
  } finally {
    clearTimeout(timer);
  }
  const body = await res.json().catch(() => null);
  if (!res.ok) {
    const x = new Error(body?.error?.message || `请求失败（HTTP ${res.status}）`);
    x.status = res.status;
    x.code = body?.error?.code || '';
    throw x;
  }
  return body;
}
const post = (path, body) => api(path, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Contest-Token': S.token }, body: JSON.stringify(body) });

function notify(msg, tone = 'info') {
  const n = $('notice');
  n.className = 'notice ' + tone;
  n.textContent = msg || '';
}
function show(node) {
  const m = $('main');
  m.dataset.pid = '';
  m.replaceChildren(node);
}
function keepFocus(fn) {
  const k = document.activeElement?.dataset?.k;
  fn();
  if (k && document.activeElement?.dataset?.k !== k) document.querySelector(`[data-k=${CSS.escape(k)}]`)?.focus();
}

/* ---------- Sidebar Filtering & List ---------- */
function visibleProjects() {
  if (S.filter === 'done') return S.projects.filter(isDone);
  if (S.filter === 'active') return S.projects.filter(p => !isDone(p));
  return S.projects;
}

function syncFilterTabs() {
  for (const btn of document.querySelectorAll('#proj-filters .filter-tab')) {
    btn.setAttribute('aria-selected', String(btn.dataset.filter === S.filter));
  }
}

for (const btn of document.querySelectorAll('#proj-filters .filter-tab')) {
  btn.addEventListener('click', () => {
    S.filter = btn.dataset.filter;
    S.listSig = '';
    syncFilterTabs();
    renderList();
    const vis = visibleProjects();
    if (!vis.some(p => p.id === S.sel)) {
      if (vis[0]) select(vis[0].id);
      else { S.sel = ''; S.proj = null; renderEmpty(); }
    }
  });
}
syncFilterTabs();

function renderList() {
  const vis = visibleProjects();
  const sig = JSON.stringify([S.filter, S.sel, vis.map(p => [p.id, p.title, p.phase])]);
  if (sig === S.listSig) return;
  S.listSig = sig;
  const items = vis.map(p => {
    const [label, tone] = phaseOf(p.phase);
    const active = p.id === S.sel;
    return h('li', {}, h('button', {
      type: 'button',
      class: 'item',
      'data-k': 'item-' + p.id,
      'aria-current': active ? 'true' : null,
      onclick: () => select(p.id)
    },
      h('span', { class: 'item-t' }, p.title || '未命名项目'),
      h('span', { class: 'item-m' },
        h('span', { class: 'tag ' + tone },
          (tone === 'ok' || tone === 'run') ? h('i', { class: 'dot open', 'aria-hidden': 'true' }) : null,
          label
        )
      )
    ));
  });
  keepFocus(() => $('list').replaceChildren(...items));
}

function patchSummary(p) {
  const { attempts, events, ...sum } = p;
  const i = S.projects.findIndex(x => x.id === p.id);
  if (i < 0) S.projects.unshift(sum); else S.projects[i] = { ...S.projects[i], ...sum };
  S.listSig = '';
  renderList();
}

function renderEmpty() {
  const label = S.filter === 'done' ? '暂无已完成项目' : S.filter === 'active' ? '暂无进行中项目' : '暂无研发项目';
  show(h('section', { class: 'empty' }, h('p', {}, label),
    h('div', { class: 'acts', style: { justifyContent: 'center' } },
      h('button', { type: 'button', class: 'btn primary', onclick: () => $('new-btn').click() }, '新建参赛项目'),
      h('a', { class: 'btn', href: '/discovery' }, '从比赛开始'))));
}

async function boot() {
  $('new-btn').disabled = true;
  show(h('p', { class: 'loading' }, '正在载入…'));
  try {
    const [b, oppRes] = await Promise.all([api('/bootstrap'), api('/opportunities').catch(() => ({ opportunities: [] }))]);
    Object.assign(S, { token: b.token || '', caps: b.capabilities || {}, projects: b.projects || [], opps: oppRes.opportunities || [] });
  } catch (e) {
    show(h('section', { class: 'doc-section', role: 'alert' },
      h('h2', {}, '无法连接服务'),
      h('p', {}, e.message),
      h('div', { class: 'acts' }, h('button', { type: 'button', class: 'btn primary', onclick: boot }, '重试'))
    ));
    return;
  }
  $('new-btn').disabled = false;
  renderList();

  let rawHash = '';
  try { rawHash = decodeURIComponent(location.hash.slice(1)); } catch {}
  if (rawHash.startsWith('opp=') || rawHash.startsWith('new=')) {
    const isOpp = rawHash.startsWith('opp=');
    const val = rawHash.slice(4).trim();
    history.replaceState(null, '', '/');
    const vis = visibleProjects();
    if (vis[0]) select(vis[0].id); else renderEmpty();
    openCreate(isOpp ? '' : val, isOpp ? val : '');
    return;
  }

  const vis = visibleProjects();
  const target = S.projects.some(p => p.id === rawHash) ? rawHash : vis[0]?.id;
  if (target) {
    if (!vis.some(p => p.id === target)) { S.filter = 'all'; syncFilterTabs(); renderList(); }
    select(target);
  } else {
    renderEmpty();
  }
}

function select(id) {
  if (id === S.sel && S.proj) return;
  S.sel = id; S.proj = null; S.editingIdea = false; S.open.clear(); S.activeMat = '';
  clearTimeout(S.timer);
  clearInterval(S.tickTimer);
  notify('');
  try { history.replaceState(null, '', '#' + enc(id)); } catch {}
  S.listSig = '';
  renderList();
  load();
}

async function load() {
  const id = S.sel, my = ++S.seq;
  clearTimeout(S.timer);
  if (!id) return;
  try {
    const p = await api('/projects/' + enc(id));
    if (my !== S.seq || id !== S.sel) return;
    S.proj = p;
    if (isRunning(p) && !S.runStartedAt) {
      const lastAttempt = (p.attempts || []).slice(-1)[0];
      const baseTs = lastAttempt?.created_at ? new Date(lastAttempt.created_at).getTime() : new Date(p.updated_at).getTime();
      S.runStartedAt = Number.isFinite(baseTs) ? baseTs : Date.now();
    } else if (!isRunning(p)) {
      S.runStartedAt = 0;
    }
    patchSummary(p);
    render();
  } catch (e) {
    if (my !== S.seq || id !== S.sel) return;
    if (!S.proj) {
      show(h('section', { class: 'doc-section', role: 'alert' },
        h('h2', {}, '无法读取项目'),
        h('p', {}, e.message),
        h('div', { class: 'acts' }, h('button', { type: 'button', class: 'btn', onclick: () => load() }, '重试'))
      ));
      return;
    }
  }
  schedule();
}

function schedule() {
  clearTimeout(S.timer);
  clearInterval(S.tickTimer);
  if (isRunning(S.proj)) {
    S.timer = setTimeout(load, POLL_MS);
    S.tickTimer = setInterval(() => {
      const el = document.getElementById('run-elapsed');
      if (el && S.runStartedAt) {
        const sec = Math.max(1, Math.floor((Date.now() - S.runStartedAt) / 1000));
        el.textContent = `已用时 ${sec}s`;
      }
    }, 1000);
  }
}

/* ---------- Clean Sections: Header + Inline Edit + Delete ---------- */
function vHead(p) {
  const sig = JSON.stringify([p.title, p.brief, p.phase, p.updated_at, p.last_error, jobSig(p.job), S.editingIdea, S.busy]);
  return [sig, () => {
    const [label, tone] = phaseOf(p.phase);
    const run = isRunning(p);
    const statusLabel = run && isCancelling(p) ? '停止中' : label;
    const st = h('span', { class: 'status-label ' + (tone === 'ok' || tone === 'run' ? 'open' : '') },
      (tone === 'ok' || tone === 'run') ? h('i', { class: 'dot open', 'aria-hidden': 'true' }) : null,
      statusLabel
    );
    const err = (!run && p.phase === 'blocked' && p.last_error && !/对账|未知/.test(String(p.last_error))) ? errText(p.last_error) : '';

    const editBtn = !run ? h('button', {
      type: 'button',
      class: 'btn sm ghost',
      id: 'edit-proj-btn',
      onclick: () => { S.editingIdea = !S.editingIdea; render(); }
    }, reicon('edit'), h('span', {}, S.editingIdea ? '收起编辑' : '修改构想')) : null;

    const delBtn = !run ? h('button', {
      type: 'button',
      class: 'btn sm ghost intent-ctrl',
      id: 'delete-proj-btn',
      disabled: S.busy,
      onclick: deleteCurrentProject
    }, reicon('trash'), h('span', {}, '删除项目')) : null;

    let editForm = null;
    if (S.editingIdea && !run) {
      const tIn = h('input', { id: 'ep-title', maxlength: '80', value: p.title || '' });
      const oIn = h('textarea', { id: 'ep-objective', rows: '3', maxlength: '2000' }, p.proposal?.description || p.brief || '');
      const routeIn = h('select', {id:'ep-route'},
        Object.entries({auto:'按构想推荐', offline:'离线交互原型', http:'多文件全栈应用', integration:'外部接入与离线演示'})
          .map(([value, label]) => h('option', {value}, label)));
      if (p.proposal?.plan?.manual) routeIn.value = p.proposal.plan.route;
      editForm = h('form', {
        class: 'field-stack',
        id: 'edit-proj-form',
        onsubmit: async ev => {
          ev.preventDefault();
          const nt = tIn.value.trim(), no = oIn.value.trim();
          if (!nt || !no) return;
          if (no !== p.proposal?.description && ['manual','model'].includes(p.proposal?.business?.origin) &&
              !confirm('修改构想原文会重新解析业务设计，原有字段和状态调整将被替换。继续保存吗？')) return;
          S.busy = true;
          try {
            const updated = await post(`/projects/${enc(p.id)}/update`, { title: nt, objective: no, route:routeIn.value });
            S.proj = updated;
            S.editingIdea = false;
            S.busy = false;
            patchSummary(updated);
            notify('已更新项目构想与方案。', 'ok');
            render();
          } catch (e) {
            S.busy = false;
            notify(e.message, 'bad');
          }
        }
      },
        h('label', { class: 'form-field', for: 'ep-title' }, '项目名称', tIn),
        h('label', { class: 'form-field', for: 'ep-objective' }, '参赛构想', oIn),
        h('label', { class:'form-field', for:'ep-route' }, '研发路线', routeIn),
        h('div', { class: 'acts' },
          h('button', { type: 'submit', class: 'btn primary', id: 'ep-save' }, '保存方案修改'),
          h('button', { type: 'button', class: 'btn ghost', onclick: () => { S.editingIdea = false; render(); } }, '取消')
        )
      );
    }

    return h('article', { class: 'doc-section', 'aria-labelledby': 'p-title' },
      h('div', { class: 'surface-head' },
        h('h2', { id: 'p-title' }, p.title || '未命名项目'),
        h('div', { class: 'head-badges' }, h('a',{class:'btn sm',href:'/multifile?project='+enc(p.id)},'多文件研发'), editBtn, delBtn, h('span', { class: 'muted' }, when(p.updated_at)), st)
      ),
      err ? h('p', { class: 'why' }, err) : null,
      editForm
    );
  }];
}

/* ---------- Live 6-Stage Studio Bar & Elapsed Seconds Timer ---------- */
const STUDIO_STAGES = ['自主定题', '架构蓝图', '算法与样本', '可视化工作台', '实测打磨', '参赛材料'];
const SUBSTAGE_IDX = { ideate: 0, blueprint: 1, engine: 2, workspace: 3, polish: 4, verify: 4, package: 5, done: 5 };

function studioStageIndex(j) {
  if (j.substage && j.substage in SUBSTAGE_IDX) {
    if (j.stage === 'verify') return 4;
    if (j.stage === 'package') return 5;
    return SUBSTAGE_IDX[j.substage];
  }
  return j.stage === 'package' ? 5 : j.stage === 'verify' ? 4 : 0;
}

function vProgress(p) {
  return [JSON.stringify([jobSig(p.job), p.phase, S.busy, modelOk(), Boolean(p.artifact), p.title, p.spec_hash, p.rules_outdated, p.rule_warnings, S.editingIdea]), () => {
    const run = isRunning(p), j = p.job || {};
    if (run) {
      const stageIdx = studioStageIndex(j);
      const sec = S.runStartedAt ? Math.max(1, Math.floor((Date.now() - S.runStartedAt) / 1000)) : 1;
      return h('section', { class: 'doc-section', 'aria-labelledby': 'h-pg' },
        h('div', { class: 'live-run-bar', id: 'h-pg' },
          h('div', { class: 'live-stages' }, STUDIO_STAGES.map((lbl, idx) =>
            h('span', { class: idx === stageIdx ? 'is-current' : idx < stageIdx ? 'is-done' : '' },
              idx < stageIdx ? reicon('check') : (idx === stageIdx ? h('i', { class: 'dot open' }) : null),
              lbl
            )
          )),
          h('div', { class: 'acts' },
            h('span', { class: 'num muted', id: 'run-elapsed' }, isCancelling(p) ? '正在停止…' : `已用时 ${sec}s`),
            !isCancelling(p) ? h('button', {
              type: 'button',
              class: 'btn sm',
              'data-k': 'cancel',
              disabled: S.busy,
              onclick: () => act('cancel', { revision: S.proj.revision }, '已请求停止。')
            }, '停止') : null
          )
        )
      );
    }

    if (isDone(p) && p.artifact) return null;

    if (p.phase === 'draft') {
      return h('section', { class: 'doc-section' },
        p.rules_outdated ? h('p', { role: 'alert' }, '赛事资料已更新，请修改构想并保存，重新核对方案。') : null,
        h('button', { type: 'button', class: 'btn primary', id: 'start-run-btn',
          disabled: S.busy || S.editingIdea || p.rules_outdated, onclick: () => reviewPlan(p) }, '查看方案与预算'));
    }
    if (p.phase === 'approved' && p.rules_outdated) {
      return h('p', {class:'plan-warning', role:'alert'}, '关联赛事已更新。请先修改构想并保存，再按最新规则审核。');
    }
    if (p.phase === 'approved' && ['http', 'integration'].includes(p.proposal?.plan?.route)) {
      return h('section', { class: 'doc-section' },
        h('p', {}, '方案已批准。核对前后端接口和独立验收条件后，再启动研发。'),
        !modelOk() ? h('button', {type:'button', class:'btn', onclick: () => openGlobalModelModal()}, '配置研发模型') : null,
        h('a', { class: 'btn primary', href: '/multifile?project=' + enc(p.id) }, '继续多文件研发'));
    }

    if (p.phase !== 'draft' && !modelOk()) {
      return h('section', { class: 'doc-section', 'aria-labelledby': 'h-pg' },
        h('p', { class: 'why', id: 'h-pg' }, '尚未配置生成模型，请先配置研发模型接入。'),
        h('div', { class: 'acts' },
          h('button', { type: 'button', class: 'btn primary', onclick: () => openGlobalModelModal() }, '配置模型接入')
        )
      );
    }

    const isRetry = p.phase === 'blocked' || p.phase === 'cancelled';
    return h('section', { class: 'doc-section', 'aria-labelledby': 'h-pg' },
      h('div', { class: 'acts' },
        h('button', {
          type: 'button',
          class: 'btn primary',
          'data-k': 'run',
          id: 'start-run-btn',
          disabled: S.busy,
          onclick: () => {
            S.runStartedAt = Date.now();
            act('run', { revision: S.proj.revision, force_retry: isRetry }, '已开始生成作品与参赛材料。');
          }
        }, isRetry ? '重新生成作品' : '开始生成作品')
      )
    );
  }];
}

function reviewPlan(p) {
  const dlg = h('dialog', { class: 'compact-dlg project-review', 'aria-labelledby': 'review-title' });
  const close = () => dlg.close();
  const confirm = () => {
    close();
    if (S.sel !== p.id || p.revision !== S.proj?.revision || p.spec_hash !== S.proj?.spec_hash) {
      notify('项目已变化，请重新查看方案。', 'warn');
      return;
    }
    act('approve', { revision: p.revision, spec_hash: p.spec_hash }, '已批准本版方案。尚未启动研发。');
  };
  dlg.append(h('h2', { id: 'review-title', tabindex:'-1', autofocus:true }, '确认立项 · ' + p.title),
    h('p', {}, `项目上限 ${p.budget_limit} USD · 主流程已结算 ${p.spent} USD · 本轮费用待估算`),
    h('p', { class: 'muted' }, '确认仅批准当前方案和预算。生成、报名与投稿均不会自动开始。'),
    ...proposalNodes(p).filter(Boolean),
    h('div', { class: 'acts' },
      h('button', { type: 'button', class: 'btn', onclick: close }, '返回修改'),
      h('button', { type: 'button', class: 'btn primary', onclick: confirm }, '确认批准本版方案')));
  dlg.addEventListener('close', () => dlg.remove(), {once:true});
  document.body.append(dlg);
  dlg.showModal();
  dlg.scrollTop = 0;
}

function editDesign(p) {
  const draft = structuredClone(p.proposal.business.design);
  const field = h('textarea', { id:'design-json', spellcheck:'false', rows:16, hidden:true,
    'aria-label':'完整业务设计 JSON' });
  const check = (f,key,label) => h('label',{},h('input',{type:'checkbox',checked:f[key],
    'aria-label':f.label + label, onchange:e => { f[key] = e.target.checked; }}),label);
  const controls = h('div',{class:'plan-guide'},
    draft.entities.map(e => h('div',{class:'plan-guide'},
      h('h3',{},e.name),
      e.fields.map(f => h('div',{class:'design-field'},h('span',{},f.label),
        check(f,'required','必填'),check(f,'private','隐私'))),
      e.transitions.map(t => {
        const role = h('select',{onchange:ev => { t.role = ev.target.value; }},
          ['', ...draft.actors].map(r => h('option',{value:r},r || '未授权')));
        role.value = t.role;
        return h('label',{class:'design-edge'},h('span',{},t.source + ' → ' + t.target + ' · ' + t.event), role);
      }))));
  const advanced = h('button',{class:'btn sm',type:'button',onclick:()=>{
    field.value = JSON.stringify(draft,null,2);
    controls.remove();
    advanced.remove();
    field.hidden = false;
    field.focus();
  }},'编辑完整 JSON');
  const error = h('p', { role:'alert', class:'muted' });
  const save = h('button', { type:'button', class:'btn primary', onclick:async () => {
    if (save.disabled || S.busy) return;
    let design;
    try { design = field.hidden ? draft : JSON.parse(field.value); }
    catch { error.textContent = 'JSON 格式有误，请检查引号、括号和逗号。'; return; }
    save.disabled = true;
    try {
      const updated = await post('/projects/' + enc(p.id) + '/business', { revision:p.revision, design });
      dlg.close();
      patchSummary(updated);
      if (S.sel === p.id) await load();
      notify('已保存新版本，请核对业务设计后批准。','ok');
    } catch (e) { error.textContent = e.message; save.disabled = false; }
  }}, '保存设计');
  const dlg = h('dialog', { class:'compact-dlg project-review', 'aria-labelledby':'design-title' },
    h('h2', {id:'design-title'}, '调整业务设计'),
    h('p', {}, '隐私字段在读取和导出时会被遮蔽。请为每项状态变更选择允许操作的角色。'),
    controls, advanced, field, error, h('div',{class:'acts'}, h('button',{type:'button',class:'btn',
      onclick:()=>{ if (!save.disabled) dlg.close(); }},'取消'),save));
  dlg.addEventListener('close', () => dlg.remove(), {once:true});
  dlg.addEventListener('cancel', e => { if (save.disabled) e.preventDefault(); });
  document.body.append(dlg);
  dlg.showModal();
}

function businessView(p, editable) {
  const b = p.proposal.business;
  if (!b) return null;
  const d = b.design, draft = editable && p.phase === 'draft';
  const types = {text:'文本',integer:'整数',number:'数值',boolean:'是非',date:'日期',enum:'枚举'};
  const origin = {rules:'规则初稿',manual:'手动调整',model:'模型提案'};
  const refine = () => {
    if (confirm('使用已配置的云端 API 细化一次，费用计入项目预算。成功后会替换当前设计，仍需你审核。继续吗？'))
      act('business', {revision:p.revision,allow_paid:true}, '业务设计已细化，请核对原文和待确认项。');
  };
  return h('div',{class:'plan-guide business-design'},
    h('h3', {}, '业务设计 · ' + origin[b.origin]),
    b.targets?.length ? b.targets.map(t=>h('p',{},t.dimensions.join('、')+'　'+t.quote)) :
      h('p', {}, '规模目标　' + (b.scale.join('。') || '构想中未明确用户量、数据量或并发目标')),
    h('p', {}, '参与角色　' + (d.actors.join('、') || '待确认')),
    d.entities.map(e => h('div',{class:'plan-rule'}, h('strong',{},e.name + ' · 初始状态为' + e.initial),
      h('p', {}, e.fields.map(f => f.label + '（' + [types[f.type],f.required && '必填',f.private && '隐私',
        f.unique && '唯一', f.index && '索引', f.default !== undefined && '默认 ' + String(f.default)].filter(Boolean).join(' · ') + '）').join('、') || '字段待确认'),
      e.transitions.map(t => h('p',{},t.source + ' → ' + t.target + '　' + (t.role || '待授权') + ' · ' + t.event)),
      h('details',{},h('summary',{},'查看原文与字段标识'),h('p',{},e.quote),
        [...new Set(e.transitions.map(t => t.quote))].map(q => h('p',{},q)),
        e.fields.map(f => h('p',{},f.label + '　' + f.name + (f.choices.length ? ' · ' + f.choices.join('、') : '')))))),
    d.relations.map(r => h('p',{},r.from + '　' + r.cardinality + '　' + r.to + (r.required ? ' · 必填' : '') + ' · ' + r.quote)),
    d.execution && h('div',{class:'plan-rule'},
      h('strong',{},'服务端执行规则'),
      h('p',{},d.execution.registration ? '开放注册，注册角色为' + d.execution.registration : '关闭自行注册，账号由应用维护人员创建。'),
      d.execution.grants.length ? d.execution.grants.map(g => h('p',{},g.role + ' · ' + g.entity + ' · ' +
        (g.scope === 'own' ? '本人' : '全部') + ' · ' +
        g.actions.map(a=>({create:'创建',query:'查询',edit:'编辑',change:'流转'})[a]).join('、'))) :
        h('p',{},'尚未授权业务操作。可在构想中写明「学生可创建、查询自己的申请单」，或编辑完整 JSON。'),
      h('details',{},h('summary',{},'核对字段权限和联动规则（' + d.execution.programs.length + ' 条）'),
        d.execution.programs.map(p=>h('p',{},p.quote)),
        h('pre',{style:{whiteSpace:'pre-wrap',overflowWrap:'anywhere'}},JSON.stringify(d.execution,null,2)))),
    d.questions.length ? h('div',{},h('strong',{},'待确认'),h('ul',{},d.questions.map(q => h('li',{},q)))) : null,
    editable ? h('div',{class:'acts'},
      draft && h('button',{type:'button',class:'btn sm',disabled:S.busy,onclick:()=>editDesign(p)},'调整业务设计'),
      draft && h('button',{type:'button',class:'btn sm',disabled:S.busy || !S.caps.business_api,onclick:refine},'云端细化一次'),
      h('a',{class:'btn sm',href:'/api/projects/'+enc(p.id)+'/components/'+enc(p.spec_hash)},'下载研发组件包')) : null,
    draft && !S.caps.business_api && h('p',{class:'muted'},'如需云端细化，请在「模型接入」配置 API。'));
}

function proposalNodes(p, editable=false) {
  const pr = p.proposal;
  if (!pr) return [h('p', { class: 'muted' }, '暂无方案')];
  const reqs = (pr.requirements || []).map(cleanUserText).filter(Boolean);
  const delivs = (pr.deliverables || []).map(cleanUserText).filter(Boolean);
  const list = (t, xs) => xs.length ? h('div', {}, h('h3', {}, t), h('ul', {}, xs.map(x => h('li', {}, x)))) : null;
  const plan = pr.plan;
  const route = { offline:'离线交互原型', http:'多文件全栈应用', integration:'外部接入与离线演示' };
  const warnings = p.rule_warnings || pr.limitations || [];
  const judging = (pr.contest?.guide?.facts || []).filter(f => ['judging','platform'].includes(f.kind));
  return [
    warnings.length ? h('div', { class:'plan-warning' }, list('参赛风险 · 可先作为练习项目', warnings)) : null,
    p.opportunity_id ? h('a', {class:'btn sm',href:'/research#o='+enc(p.opportunity_id)}, '查看关联赛事与依据') : null,
    pr.description ? h('p', { class: 'summary' }, pr.description) : null,
    plan ? h('div', {class:'plan-guide'},
      h('h3', {}, (plan.manual ? '已选路线 · ' : '推荐路线 · ') + route[plan.route]), h('p', {}, plan.reason),
      !pr.business && plan.roles.length ? h('p', {}, '参与角色　' + plan.roles.join('、')) : null,
      plan.rules.map((r,i) => h('div', {class:'plan-rule'}, h('strong', {}, (pr.business ? 'B'+(i+1)+'　' : '') + r.behavior), h('p', {class:'muted'}, '演示　' + r.demo))),
      list('修改构想时可补充', plan.questions),
      list('评审与接入依据 · 待核对', judging.map(f => '第 ' + f.line + ' 行　' + f.value))) : null,
    businessView(p, editable),
    h('div', { class: 'cols' }, list(plan ? '工程约束' : '功能要点',
      plan ? reqs.filter(x => x !== pr.description && !plan.rules.some(r => r.behavior === x)) : reqs),
      list(pr.contest?.guide?.facts.some(f => f.kind === 'material') ? '赛事交付清单 · 待核对' : '交付计划', delivs))
  ];
}

function vProposal(p) {
  return [JSON.stringify([p.proposal, p.phase, p.rule_warnings, S.busy, p.spec_hash, S.caps.business_api]), () => (
    h('section', { class: 'doc-section', 'aria-labelledby': 'h-pr' },
      h('div', { class: 'surface-head' }, h('h2', { id: 'h-pr' }, '参赛方案')),
      ...proposalNodes(p, true)
    )
  )];
}

/* ---------- Formatted Submission Pack Viewer + Copy + Print/PDF ---------- */
function vResult(p) {
  const a = p.artifact;
  return [JSON.stringify([a, p.phase, p.recheck, S.busy, S.dl, S.activeMat, modelOk()]), () => {
    if (!a) return null;
    const src = `${API}/projects/${enc(p.id)}/preview?v=${enc(a.manifest_hash || '')}`;
    const canDl = isDone(p) || a.accepted;
    const checked = p.recheck?.attempt_id === a.attempt_id ? p.recheck.report : a.validation;
    const canAccept = p.phase === 'ready' && checked?.passed && (p.kind !== 'contest-web-app-v1' || checked.acceptance_version === 2);
    const mats = (a.materials && a.materials.length) ? a.materials : DEFAULT_MATS;

    async function loadMat(mname) {
      if (mname === 'PROPOSAL.docx' || mname === 'PITCH.pptx') {
        window.location.assign(`${API}/projects/${enc(p.id)}/materials/${enc(mname)}`);
        return;
      }
      if (S.activeMat === mname) { S.activeMat = ''; render(); return; }
      S.activeMat = mname;
      const cacheKey = p.id + ':' + a.manifest_hash + ':' + mname;
      if (!S.matCache[cacheKey]) {
        try {
          const r = await api(`/projects/${enc(p.id)}/materials/${enc(mname)}`);
          S.matCache[cacheKey] = r.content || '';
        } catch (e) { S.matCache[cacheKey] = '读取失败：' + e.message; }
      }
      render();
    }

    const activeCacheKey = S.activeMat ? (p.id + ':' + a.manifest_hash + ':' + S.activeMat) : '';
    const activeContent = activeCacheKey ? (S.matCache[activeCacheKey] || '正在载入…') : '';
    const activeTitle = mats.find(m => m.name === S.activeMat)?.title || '参赛文档';

    const matTools = S.activeMat ? h('div', { class: 'acts' },
      h('button', {
        type: 'button',
        class: 'btn sm',
        id: 'copy-mat-btn',
        onclick: async () => {
          try {
            await navigator.clipboard.writeText(activeContent);
            notify(`已复制《${activeTitle}》全文。`, 'ok');
          } catch {
            notify('复制失败，请手动选中文本复制。', 'warn');
          }
        }
      }, reicon('copy'), h('span', {}, '复制全文')),
      h('button', {
        type: 'button',
        class: 'btn sm ghost',
        id: 'print-mat-btn',
        onclick: () => printMaterialDocument(`${p.title || '参赛项目'} · ${activeTitle}`, activeContent)
      }, reicon('printer'), h('span', {}, '导出 PDF'))
    ) : null;

    const openLink = h('a', {
      class: 'btn sm ghost intent-ctrl',
      href: src,
      target: '_blank',
      rel: 'noopener noreferrer'
    }, h('span', {}, '新标签预览'), reicon('arrowUpRight'));

    const previewDet = h('details', { class: 'fold-row', open: '', 'data-k': 'preview' },
      foldSummary('在线交互预览'),
      h('iframe', { class: 'preview-stage', sandbox: 'allow-scripts allow-downloads', src, title: '成果预览：' + (p.title || '未命名项目'), referrerpolicy: 'no-referrer', loading: 'lazy' })
    );

    const revInput = h('input', { id: 'revise-note', maxlength: '1000', placeholder: '输入修改意见继续迭代优化' });
    const revBtn = h('button', {
      type: 'button',
      class: 'btn',
      'data-k': 'revise',
      disabled: S.busy || !modelOk(),
      onclick: () => {
        const note = revInput.value.trim();
        if (!note) { revInput.focus(); return; }
        S.runStartedAt = Date.now();
        act('revise', { revision: S.proj.revision, instruction: note }, '已提交修改意见，正在迭代生成新版本。');
      }
    }, '迭代更新');

    return h('section', { class: 'doc-section', 'aria-labelledby': 'h-rs' },
      h('div', { class: 'surface-head' }, h('h2', { id: 'h-rs' }, '作品与参赛材料'), openLink),
      previewDet,
      h('div', { class: 'field-stack' },
        h('div', { class: 'mat-bar' },
          h('div', { class: 'mat-tabs' }, mats.map(m => h('button', {
            type: 'button',
            class: 'pick-chip',
            'aria-pressed': String(S.activeMat === m.name),
            onclick: () => loadMat(m.name)
          }, m.title))),
          matTools
        ),
        S.activeMat ? renderMarkdownNodes(activeContent) : null
      ),
      h('div', { class: 'acts' },
        h('button', {
          type: 'button',
          class: 'btn primary',
          'data-k': 'dl',
          disabled: !canDl || S.dl,
          onclick: download
        }, S.dl ? '正在打包…' : '下载交付包 ZIP'),
        canAccept ? h('button', {type:'button', class:'btn', disabled:S.busy,
          onclick: () => act('accept', {revision:p.revision, manifest_hash:a.manifest_hash}, '已记录本版本总审。')
        }, '确认本版总审') : null
      ),
      isDone(p) ? h('div', { class: 'revise-row intent-ctrl' }, revInput, revBtn) : null
    );
  }];
}

function vChecks(p) {
  const atts = p.attempts || [], art = p.artifact;
  const last = [...atts].reverse().find(a => a.validation);
  const audit = p.recheck;
  const v = audit && (!last || last.id === audit.attempt_id) ? audit.report : (last?.validation || art?.validation);
  return [JSON.stringify([v, art?.validation?.screenshots, S.busy, p.phase]), () => {
    if (!v) return null;
    const cs = v.checks || [], fails = cs.filter(c => !c.passed);
    const shots = (art?.validation?.screenshots || []).map(baseName).filter(Boolean);
    const ev = f => `${API}/projects/${enc(p.id)}/evidence/${enc(f)}`;
    const qScore = v.quality?.completeness_score;
    const passText = v.acceptance_version === 2 ? '业务样本已通过 · 待总审核对' : (v.contract === 'contest-web-app-v1' ? '历史通用检查通过' : '独立验证通过');

    return h('section', { class: 'doc-section', 'aria-labelledby': 'h-ck' },
      h('div', { class: 'surface-head' },
        h('h2', { id: 'h-ck' }, '质量自检'),
        h('span', { class: 'status-label ' + (v.passed ? 'open' : '') },
          v.passed ? reicon('check') : null,
          v.passed ? passText : `${fails.length || 1} 项待修复`
        )
      ),
      !isRunning(p) && p.kind === 'contest-web-app-v1' ? h('button', {
        type: 'button', class: 'btn sm', disabled: S.busy,
        onclick: () => act('recheck', {revision: p.revision}, '已复核本版，结果见质量自检。')
      }, '复核本版') : null,
      fails.length && audit?.report === v && (isDone(p) || p.phase === 'blocked') ? h('button', {type:'button', class:'btn sm', disabled:S.busy || !modelOk(),
        onclick: () => act('repair', {revision:p.revision}, '已按失败项开始修复。')
      }, '按失败项修复') : null,
      typeof qScore === 'number' ? h('p', { class: 'muted' }, '界面检查 ' + qScore + '/100') : null,
      v.acceptance_version === 2 ? h('details', { class: 'fold-row' },
        foldSummary('业务样本与赛前核对项'),
        h('ul', {}, cs.filter(c => c.passed && /^(domain|import|export):/.test(c.name)).map(c => h('li', {}, c.detail))),
        h('h3', {}, '总审时逐项核对'), h('ul', {}, (v.review_items || []).map(r => h('li', {}, r)))
      ) : null,
      fails.length ? h('ul', { class: 'checks' }, fails.map(c => {
        const rawD = String(c.detail || '').trim();
        const label = (!rawD || rawD === 'true' || rawD === 'false') ? `检查项未达标（${c.name}）` : rawD;
        return h('li', {}, h('span', {}, label), h('span', { class: 'mk bad' }, '未通过'));
      })) : null,
      shots.length ? h('details', { class: 'fold-row', 'data-k': 'ck-shots' },
        foldSummary(`实测画面（${shots.length} 张）`),
        h('div', { class: 'shots' }, shots.map(f =>
          h('a', { href: ev(f), target: '_blank', rel: 'noopener' }, h('img', { src: ev(f), alt: f, loading: 'lazy' }))
        ))
      ) : null
    );
  }];
}

const VIEWS = { head: vHead, result: vResult, progress: vProgress, proposal: vProposal, checks: vChecks };
const ORDER_WORK = ['head', 'progress', 'proposal', 'checks', 'result'];
const ORDER_DELIVER = ['head', 'result', 'checks', 'proposal', 'progress'];

function render() {
  const p = S.proj, main = $('main');
  if (!p) return;
  if (main.dataset.pid !== p.id) {
    main.dataset.pid = p.id; S.sig = {};
    main.replaceChildren(...ORDER_WORK.map(k => h('div', { id: 'sec-' + k })));
  }
  const delivered = p.artifact && isDone(p);
  const order = delivered ? ORDER_DELIVER : ORDER_WORK;
  keepFocus(() => {
    if ([...main.children].map(el => el.id).join() !== order.map(k => 'sec-' + k).join()) {
      main.append(...order.map(k => $('sec-' + k)));
    }
    for (const [k, view] of Object.entries(VIEWS)) {
      const [sig, build] = view(p);
      const fullSig = sig + ':' + (delivered ? 'd' : 'w');
      if (S.sig[k] === fullSig) continue;
      S.sig[k] = fullSig;
      const box = $('sec-' + k);
      box.querySelectorAll('details[data-k]').forEach(d => (d.open ? S.open.add(d.dataset.k) : S.open.delete(d.dataset.k)));
      if (delivered && k === 'proposal') {
        box.replaceChildren(h('details', { class: 'fold-row doc-section', 'data-k': 'archive-proposal' },
          foldSummary('参赛方案'),
          ...proposalNodes(p)
        ));
      } else {
        const content = build();
        box.replaceChildren(...[content].flat(9).filter(Boolean));
      }
      box.querySelectorAll('.doc-section').forEach(bindInteractiveRegion);
      box.querySelectorAll('details[data-k]').forEach(d => { if (S.open.has(d.dataset.k)) d.open = true; });
    }
  });
}

/* ---------- Project Actions ---------- */
async function act(kind, body, okMsg) {
  if (S.busy) return;
  const id = S.sel, my = ++S.seq;
  S.busy = true;
  clearTimeout(S.timer);
  render();
  let np = null, err = null;
  try {
    np = await post(`/projects/${enc(id)}/${kind}`, body);
    patchSummary(np);
  } catch (e) { err = e; }
  S.busy = false;
  if (!err) notify(okMsg, 'ok');
  else notify(err.message, 'bad');
  if (!err && my === S.seq && id === S.sel) {
    S.proj = np;
    render();
    schedule();
  } else if (id === S.sel) {
    await load();
  }
}

async function deleteCurrentProject() {
  if (S.busy || !S.proj) return;
  const id = S.proj.id;
  S.busy = true;
  try {
    await post(`/projects/${enc(id)}/delete`, {});
    S.projects = S.projects.filter(x => x.id !== id);
    S.sel = '';
    S.proj = null;
    S.listSig = '';
    S.busy = false;
    notify('已删除项目。', 'ok');
    renderList();
    const vis = visibleProjects();
    if (vis[0]) select(vis[0].id);
    else renderEmpty();
  } catch (e) {
    S.busy = false;
    notify(e.message, 'bad');
  }
}

async function download() {
  const p = S.proj;
  S.dl = true; render();
  try {
    const res = await fetch(`${API}/projects/${enc(p.id)}/package`);
    if (!res.ok) {
      const b = await res.json().catch(() => null);
      throw new Error(b?.error?.message || `下载失败（HTTP ${res.status}）`);
    }
    const url = URL.createObjectURL(await res.blob());
    const link = h('a', { href: url, download: (p.title || 'contest-project') + '.zip' });
    document.body.append(link); link.click(); link.remove();
    setTimeout(() => URL.revokeObjectURL(url), 30000);
    notify('已开始下载 ZIP 交付包。', 'ok');
  } catch (e) {
    notify(e instanceof TypeError ? '无法连接本地服务' : e.message, 'bad');
  }
  S.dl = false; render();
}

/* ---------- Streamlined New Project Modal ---------- */
function syncOppDefaults() {
  const oppId = $('f-opp').value;
  const opp = S.opps.find(o => o.id === oppId);
  if (opp) {
    if (!$('f-title').value.trim()) $('f-title').value = String(opp.title || '').replace(/\s*(?:（待核验）|\(待核验\))\s*$/, '').slice(0, 80);
    if (!$('f-objective').value.trim() && opp.brief_objective) $('f-objective').value = opp.brief_objective;
  }
}

async function openCreate(prefill = '', oppId = '') {
  const d = $('create-dlg'), opener = document.activeElement;
  try {
    const r = await api('/opportunities');
    S.opps = r.opportunities || [];
  } catch {}
  const sel = $('f-opp');
  sel.replaceChildren(new Option('自由命题', ''));
  for (const o of S.opps) {
    sel.append(new Option(String(o.title || '未命名赛事').slice(0, 48), o.id));
  }
  $('create-form').reset();
  sel.value = oppId && S.opps.some(o => o.id === oppId) ? oppId : '';
  if (prefill) $('f-title').value = String(prefill).slice(0, 80);
  syncOppDefaults();
  syncSelectLabels(d);
  $('create-err').textContent = '';
  d.addEventListener('close', () => (opener?.isConnected ? opener : $('main')).focus(), { once: true });
  d.showModal();
  ($('f-title').value ? $('f-objective') : $('f-title')).focus();
}

async function onCreate(ev) {
  ev.preventDefault();
  const title = $('f-title').value.trim();
  const objective = $('f-objective').value.trim();
  const oppId = $('f-opp').value;
  const err = $('create-err'), btn = $('create-ok');
  err.textContent = '';
  if (!title && !oppId) { err.textContent = '请填写项目名称。'; $('f-title').focus(); return; }
  if (!objective && !oppId) { err.textContent = '请填写参赛构想。'; $('f-objective').focus(); return; }
  btn.disabled = true; btn.textContent = '正在创建…';
  try {
    const payload = { custom: true };
    if (title) payload.title = title;
    if (objective) payload.objective = objective;
    if (oppId) payload.opportunity_id = oppId;
    S.runStartedAt = Date.now();
    const p = await post('/projects', payload);
    $('create-dlg').close();
    if (S.filter === 'done' && !isDone(p)) { S.filter = 'all'; syncFilterTabs(); }
    patchSummary(p);
    select(p.id);
    notify(isRunning(p) ? '项目已创建并开始自动生成。' : '项目已创建。', 'ok');
  } catch (e) {
    err.textContent = e.message;
  } finally {
    btn.disabled = false; btn.textContent = '创建待审核项目';
  }
}

enhanceSelects($('create-dlg'));
bindInteractiveRegion($('side-col'));
$('f-opp').addEventListener('change', () => {
  $('f-title').value = '';
  $('f-objective').value = '';
  syncOppDefaults();
});
document.querySelectorAll('[data-close]').forEach(b => b.addEventListener('click', () => b.closest('dialog').close()));
$('new-btn').addEventListener('click', () => openCreate());
$('create-form').addEventListener('submit', onCreate);
boot();
