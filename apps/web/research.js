import {
  reicon,
  bindInteractiveRegion,
  mountTopbarActions,
  createGlobalModelControl,
  createGlobalPreferencesControl,
  openGlobalPreferencesModal
} from './navigation.js';

const $ = s => document.querySelector(s);
const enc = encodeURIComponent;

const FIELDS = [
  { k: 'deadline', label: '截止时间', radarKey: 'deadline', kind: 'date' },
  { k: 'student_only', label: '参赛对象', radarKey: 'audience', kind: 'bool', t: '仅限在校学生', f: '不限学生身份' },
  { k: 'online', label: '参赛形式', radarKey: 'format', kind: 'bool', t: '全程线上可完成', f: '含线下到场环节' },
  { k: 'region', label: '地区要求', radarKey: 'region', kind: 'text' },
  { k: 'deliverables', label: '交付要求', radarKey: 'materials', kind: 'area' }
];

const S = {
  token: null,
  list: [],
  projects: [],
  selId: null,
  detail: null,
  brief: null,
  editingRules: false,
  busy: false,
  ideating: false,
  seq: 0,
  objectives: new Map(),
  preferredTitles: new Map(),
  ideasByOpp: new Map(),
  critiqueByOpp: new Map()
};

function h(tag, a, ...kids) {
  const e = document.createElement(tag);
  for (const [k, v] of Object.entries(a || {})) {
    if (v == null || v === false) continue;
    if (k === 'class') e.className = v;
    else if (k === 'value' || k === 'checked') e[k] = v;
    else if (k.startsWith('on')) e.addEventListener(k.slice(2), v);
    else e.setAttribute(k, v === true ? '' : String(v));
  }
  for (const c of kids.flat(9)) {
    if (c != null && c !== false && c !== '') e.append(c instanceof Node ? c : String(c));
  }
  return e;
}

function foldSummary(text) {
  return h('summary', null, reicon('chevronRight'), h('span', null, text));
}

function displayTitle(title) {
  return String(title || '').replace(/\s*(?:（待核验）|\(待核验\))\s*$/, '').trimEnd() || '未命名比赛';
}

function formatIsoReadable(iso) {
  if (!iso) return '';
  const m = String(iso).match(/^(\d{4}-\d{2}-\d{2})T(\d{2}:\d{2})/);
  if (m) return `${m[1]} ${m[2]}`;
  const d = new Date(iso);
  return isNaN(d) ? String(iso) : d.toLocaleString('zh-CN', { hour12: false, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
}

function toDatetimeLocalValue(iso) {
  if (!iso || typeof iso !== 'string') return '';
  const m = iso.match(/^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2})/);
  if (m) return m[1];
  const d = new Date(iso);
  if (isNaN(d)) return '';
  const pad = n => String(n).padStart(2, '0');
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

function deadlineMeta(iso) {
  if (!iso) return { ts: Number.POSITIVE_INFINITY, badge: '', urgent: false };
  const d = new Date(iso);
  if (isNaN(d)) return { ts: Number.POSITIVE_INFINITY, badge: '', urgent: false };
  const days = Math.ceil((d.getTime() - Date.now()) / 86400000);
  if (days < 0) return { ts: Number.POSITIVE_INFINITY - 1, badge: '已截止', urgent: false };
  if (days === 0) return { ts: d.getTime(), badge: '今日截止', urgent: true };
  if (days <= 7) return { ts: d.getTime(), badge: `剩 ${days} 天`, urgent: true };
  const pad = n => String(n).padStart(2, '0');
  return { ts: d.getTime(), badge: `${pad(d.getMonth() + 1)}-${pad(d.getDate())} 截止`, urgent: false };
}

function notify(msg, kind = 'info') {
  const n = $('#notice');
  n.className = 'notice ' + kind;
  n.textContent = msg || '';
}

/* ---------- Mount Global Controls ---------- */
const modelBtn = createGlobalModelControl();
const prefBtn = createGlobalPreferencesControl(() => {
  if (S.selId) select(S.selId, { force: true });
});
mountTopbarActions(modelBtn, prefBtn);

if (new URLSearchParams(location.search).get('view') === 'profile') {
  history.replaceState(null, '', '/research');
  setTimeout(() => openGlobalPreferencesModal(), 80);
}

/* ---------- API ---------- */
async function api(path, { method = 'GET', body, timeout = 65000 } = {}) {
  const headers = { Accept: 'application/json' };
  if (method !== 'GET') {
    headers['Content-Type'] = 'application/json';
    headers['X-Contest-Token'] = await ensureToken();
  }
  const ctl = new AbortController(), timer = setTimeout(() => ctl.abort(), timeout);
  try {
    const res = await fetch(path, { method, headers, body: body ? JSON.stringify(body) : undefined, signal: ctl.signal, cache: 'no-store' });
    const data = await res.json().catch(() => null);
    if (!res.ok) {
      if (res.status === 401 || res.status === 403) S.token = null;
      throw new Error(data?.error?.message || `请求失败（HTTP ${res.status}）`);
    }
    return data;
  } finally {
    clearTimeout(timer);
  }
}

async function ensureToken() {
  if (S.token) return S.token;
  const b = await api('/api/bootstrap');
  S.token = b.token;
  S.projects = b.projects || [];
  return S.token;
}

/* ---------- Sidebar List with Deadline Countdown & Urgency Sort ---------- */
async function loadList() {
  const [oppRes, projRes] = await Promise.all([
    api('/api/opportunities'),
    api('/api/projects').catch(() => ({ projects: S.projects }))
  ]);
  const raw = oppRes.opportunities || [];
  S.list = [...raw].sort((a, b) => deadlineMeta(a.deadline).ts - deadlineMeta(b.deadline).ts);
  S.projects = projRes.projects || [];
  renderList();
}

function renderList() {
  const ul = $('#list');
  if (!S.list.length) {
    ul.replaceChildren(h('li', { class: 'muted' }, '暂无备赛记录'));
    return;
  }
  ul.replaceChildren(...S.list.map(o => {
    const dm = deadlineMeta(o.deadline);
    return h('li', null, h('button', {
      type: 'button',
      class: 'item',
      'data-id': String(o.id),
      'aria-current': String(String(o.id) === S.selId),
      onclick: () => select(String(o.id))
    },
      h('span', { class: 'item-t' }, displayTitle(o.title)),
      dm.badge ? h('span', { class: 'item-m' },
        h('span', { class: 'tag ' + (dm.urgent ? 'ok' : '') },
          dm.urgent ? h('i', { class: 'dot open', 'aria-hidden': 'true' }) : null,
          dm.badge
        )
      ) : null
    ));
  }));
}

async function select(id, { force = false } = {}) {
  id = String(id);
  if (!force && S.selId === id && S.detail) return;
  S.selId = id;
  S.editingRules = false;
  history.replaceState(null, '', '/research#o=' + enc(id));
  renderList();
  const my = ++S.seq;
  try {
    const [detail, briefRes] = await Promise.all([
      api('/api/opportunities/' + enc(id)),
      api('/api/opportunities/' + enc(id) + '/brief').catch(() => ({ brief: null }))
    ]);
    if (my !== S.seq) return;
    S.detail = detail;
    S.brief = briefRes?.brief || null;
    renderDetail();
  } catch (e) {
    if (my !== S.seq) return;
    $('#main').replaceChildren(h('section', { class: 'doc-section' },
      h('p', { class: 'err' }, e.message),
      h('div', { class: 'acts' }, h('button', { type: 'button', class: 'btn', onclick: () => select(id, { force: true }) }, '重试'))
    ));
  }
}

/* ---------- Effective Rule Values ---------- */
function effectiveField(d, F) {
  const saved = d.review_current ? d.review?.fields?.[F.k] : null;
  const sug = d.suggested_fields?.[F.k];
  const rawVal = saved?.value !== undefined && saved?.value !== null ? saved.value : (sug?.value ?? null);
  const quote = d.radar?.facts?.[F.radarKey] || '';
  return { value: rawVal, quote };
}

function formatFieldDisplay(F, eff) {
  if (eff.value !== null && eff.value !== undefined && eff.value !== '') {
    if (F.kind === 'date') return formatIsoReadable(eff.value);
    if (F.kind === 'bool') return eff.value ? F.t : F.f;
    return String(eff.value);
  }
  return eff.quote || '';
}

/* ---------- Section 1: 参赛要点 + Inline Edit + Remove ---------- */
function renderFactSheet(d) {
  const extLink = h('a', {
    class: 'btn sm ghost intent-ctrl',
    href: d.source_url,
    target: '_blank',
    rel: 'noopener noreferrer'
  }, h('span', null, '公告原文'), reicon('arrowUpRight'));

  const syncBtn = h('button', {
    type: 'button',
    class: 'btn sm ghost intent-ctrl',
    id: 'sync-src-btn',
    disabled: S.busy,
    onclick: () => syncSource(d)
  }, reicon('refresh'), h('span', null, '同步公告'));

  const editBtn = h('button', {
    type: 'button',
    class: 'btn sm ghost intent-ctrl',
    id: 'edit-rules-btn',
    onclick: () => { S.editingRules = !S.editingRules; renderDetail(); }
  }, reicon('edit'), h('span', null, S.editingRules ? '收起编辑' : '修正要点'));

  const delBtn = h('button', {
    type: 'button',
    class: 'btn sm ghost intent-ctrl',
    id: 'delete-opp-btn',
    disabled: S.busy,
    onclick: async () => {
      S.busy = true;
      try {
        await api(`/api/opportunities/${enc(d.id)}/delete`, { method: 'POST', body: {} });
        S.busy = false;
        S.detail = null;
        S.selId = null;
        notify('已移出备赛。', 'ok');
        await loadList();
        if (S.list[0]) select(S.list[0].id);
        else $('#main').replaceChildren(h('p', { class: 'empty' }, '从赛事雷达点击「加入备赛」或左上角「添加比赛」开始'));
      } catch (e) {
        S.busy = false;
        notify(e.message, 'bad');
      }
    }
  }, reicon('trash'), h('span', null, '移出备赛'));

  const head = h('div', { class: 'surface-head' },
    h('h2', { id: 'd-title', tabindex: '-1' }, '参赛要点'),
    h('div', { class: 'acts' }, editBtn, syncBtn, extLink, delBtn)
  );

  const sec = h('section', { class: 'doc-section fact-sheet', 'aria-labelledby': 'd-title' }, head);

  if (d.last_error) {
    sec.append(h('p', { class: 'why' }, typeof d.last_error === 'string' ? d.last_error : '公告自动读取受限，可点击同步公告或在下方粘贴补充正文。'));
  }

  if (d.assessment?.status === 'blocked') {
    sec.append(h('div', { class: 'acts' },
      h('p', { class: 'err' }, (d.assessment.reasons || []).join(' ')),
      h('button', { type: 'button', class: 'btn sm', onclick: () => openGlobalPreferencesModal() }, '调整参赛偏好')
    ));
  }

  if (S.editingRules) {
    sec.append(buildInlineRuleEditor(d));
    return sec;
  }

  const rows = [];
  const addRow = (k, v) => rows.push(h('div', null, h('dt', null, k), h('dd', null, v)));
  addRow('赛事名称', displayTitle(d.title));
  if (d.radar?.authority) addRow('赛事等级', h('span', { class: 'authority-tag' }, d.radar.authority));
  if (d.radar?.prize) addRow('奖金激励', h('strong', null, d.radar.prize));

  const rep = d.radar?.report;
  const openTrack = rep?.tracks?.find(t => t.registration?.status === 'open') || rep?.tracks?.[0];
  if (openTrack?.registration?.label) addRow('当前状态', openTrack.registration.label);

  for (const F of FIELDS) {
    if (F.k === 'deliverables' && d.rule_guide?.facts.some(f => f.kind === 'material')
        && !(d.review_current && d.review?.fields?.deliverables?.value)) continue;
    const disp = formatFieldDisplay(F, effectiveField(d, F));
    if (disp) addRow(F.label, disp);
  }

  const guide = d.rule_guide;
  if (guide?.warnings.length) addRow('参赛风险', h('div', {class:'plan-warning'},
    guide.warnings.map(text => h('p', null, text))));
  if (guide?.facts.length) {
    const labels = {registration:'报名日期', submission:'交件日期', event:'活动日期', team:'参赛资格',
      material:'提交材料', platform:'指定平台', judging:'评审依据'};
    addRow(guide.origin === 'pasted' ? '人工摘录 · 待核对' : '原文提取 · 待核对',
      guide.captured_at ? '记录于 ' + new Date(guide.captured_at).toLocaleString('zh-CN', {hour12:false}) : '请选择行号查看来源');
    for (const [kind, label] of Object.entries(labels)) {
      const facts = guide.facts.filter(f => f.kind === kind);
      if (!facts.length) continue;
      addRow(label, h('ul',{class:'brief-list'},facts.map(f => h('li', null,
        h('span', null, (f.conditional ? '条件项 · ' : '') + f.value),
        h('button', {class:'rule-source', type:'button', title:f.quote, onclick: ev => {
          $('#src-text').open = true;
          const row = $('#source-line-' + f.line);
          if (!row) return;
          document.querySelectorAll('#ledger .hit').forEach(item => item.classList.remove('hit'));
          row.classList.add('hit');
          row.focus();
          row.scrollIntoView({block:'center'});
          const back = $('#source-back');
          back.hidden = false;
          const origin = ev.currentTarget;
          back.onclick = () => { origin.focus(); origin.scrollIntoView({block:'center'}); };
        }}, '第 ' + f.line + ' 行')))));
    }
  }
  const deep = d.current?.deep_insights || [];
  if (deep.length) {
    addRow('评审与红线', h('ul', { class: 'brief-list' },
      deep.slice(0, 4).map(ins => h('li', null,
        h('strong', null, ins.category),
        h('span', { class: 'muted' }, ins.quote)
      ))
    ));
  }

  sec.append(h('dl', { class: 'kv' }, rows));
  return sec;
}

function buildInlineRuleEditor(d) {
  const form = h('form', { class: 'settings-rows', id: 'quick-rule-form' });
  const eff = Object.fromEntries(FIELDS.map(F => [F.k, effectiveField(d, F).value]));
  const materials = d.rule_guide?.facts.filter(f => f.kind === 'material') || [];
  if (materials.length && !(d.review_current && d.review?.fields?.deliverables?.value)) {
    const combined = materials.map(f => (f.conditional ? '条件项 · ' : '') + f.value).join('\n');
    eff.deliverables = combined.length <= 2000 ? combined : '';
  }

  const dtInput = h('input', {
    id: 'qr-deadline',
    type: 'datetime-local',
    value: toDatetimeLocalValue(eff.deadline)
  });
  form.append(h('div', { class: 'setting-row' },
    h('label', { class: 'setting-label', for: 'qr-deadline' }, '截止时间'),
    h('div', { class: 'setting-ctrl' }, dtInput)
  ));

  for (const F of FIELDS.filter(x => x.kind === 'bool')) {
    const curVal = eff[F.k] === true ? 'true' : eff[F.k] === false ? 'false' : 'unknown';
    const radios = h('div', { class: 'tri three' },
      [['unknown', '不限 / 未定'], ['true', F.t], ['false', F.f]].map(([val, txt]) =>
        h('label', null, h('input', { type: 'radio', name: 'qr-' + F.k, value: val, checked: curVal === val }), txt)
      )
    );
    form.append(h('div', { class: 'setting-row' },
      h('span', { class: 'setting-label' }, F.label),
      h('div', { class: 'setting-ctrl' }, radios)
    ));
  }

  const regIn = h('input', { id: 'qr-region', maxlength: '80', value: eff.region || '', placeholder: '不限地区' });
  form.append(h('div', { class: 'setting-row' },
    h('label', { class: 'setting-label', for: 'qr-region' }, '地区要求'),
    h('div', { class: 'setting-ctrl' }, regIn)
  ));

  const delivIn = h('textarea', { id: 'qr-deliverables', rows: '2', maxlength: '2000', value: eff.deliverables || '', placeholder: '例如：可交互原型源码、项目技术方案报告与演示视频' });
  form.append(h('div', { class: 'setting-row align-top' },
    h('label', { class: 'setting-label', for: 'qr-deliverables' }, '交付要求'),
    h('div', { class: 'setting-ctrl' }, delivIn)
  ));

  form.append(h('div', { class: 'acts' },
    h('button', { type: 'submit', class: 'btn primary', id: 'qr-save', disabled: S.busy }, '保存要点'),
    h('button', { type: 'button', class: 'btn ghost', onclick: () => { S.editingRules = false; renderDetail(); } }, '取消')
  ));

  form.onsubmit = async ev => {
    ev.preventDefault();
    const boolOf = k => {
      const v = form.querySelector(`input[name="qr-${k}"]:checked`)?.value;
      return v === 'true' ? true : v === 'false' ? false : null;
    };
    const dtRaw = dtInput.value.trim();
    const deadlineIso = dtRaw ? ((dtRaw.length === 16 ? dtRaw + ':00' : dtRaw) + '+08:00') : null;
    const payload = {
      fields: {
        deadline: { value: deadlineIso },
        student_only: { value: boolOf('student_only') },
        online: { value: boolOf('online') },
        region: { value: regIn.value.trim() || null },
        deliverables: { value: delivIn.value.trim() || null }
      }
    };
    S.busy = true;
    try {
      const updated = await api(`/api/opportunities/${enc(d.id)}/quick-review`, { method: 'POST', body: payload });
      S.detail = updated;
      S.editingRules = false;
      S.busy = false;
      notify('参赛要点已更新。', 'ok');
      await loadList();
      renderDetail();
    } catch (e) {
      S.busy = false;
      notify(e.message, 'bad');
    }
  };
  return form;
}

/* ---------- Section 2: 参赛构想 + AI 选题参谋 & 评委视角诊断 ---------- */
function renderIdeaLaunch(d) {
  const linkedProj = S.projects.find(p => p.opportunity_id === d.id);
  const defaultGoal = S.objectives.get(d.id) ?? S.brief?.objective ?? linkedProj?.brief ?? '';
  const objective = h('textarea', {
    id: 'work-goal',
    rows: '3',
    maxlength: '2000',
    placeholder: '输入你想做的作品方向，或点击右上角「AI 推荐选题」获取高分切口灵感',
    value: defaultGoal,
    oninput: e => S.objectives.set(d.id, e.target.value)
  });

  const suggestBtn = h('button', {
    type: 'button',
    class: 'btn sm',
    id: 'ideate-suggest-btn',
    disabled: S.ideating,
    onclick: async () => {
      S.ideating = true;
      renderDetail();
      try {
        const res = await api(`/api/opportunities/${enc(d.id)}/ideate`, {
          method: 'POST',
          body: { mode: 'suggest' }
        });
        S.ideasByOpp.set(d.id, res);
        S.ideating = false;
        renderDetail();
      } catch (e) {
        S.ideating = false;
        notify(e.message, 'bad');
        renderDetail();
      }
    }
  }, reicon('sparkle'), h('span', null, S.ideating ? '正在构思…' : 'AI 推荐选题'));

  const critiqueBtn = h('button', {
    type: 'button',
    class: 'btn sm ghost',
    id: 'ideate-critique-btn',
    disabled: S.ideating,
    onclick: async () => {
      const curGoal = objective.value.trim();
      if (!curGoal) {
        objective.focus();
        notify('请先填写初步构想，或点击「AI 推荐选题」。', 'warn');
        return;
      }
      S.ideating = true;
      renderDetail();
      try {
        const res = await api(`/api/opportunities/${enc(d.id)}/ideate`, {
          method: 'POST',
          body: { mode: 'critique', objective: curGoal }
        });
        S.critiqueByOpp.set(d.id, res);
        S.ideating = false;
        renderDetail();
      } catch (e) {
        S.ideating = false;
        notify(e.message, 'bad');
        renderDetail();
      }
    }
  }, h('span', null, '评委视角诊断'));

  const ideaResult = S.ideasByOpp.get(d.id);
  const ideas = ideaResult?.ideas || [];
  const ideasNode = ideas.length ? h('div', { class: 'idea-grid', id: 'idea-cards' },
    ideas.map(item => h('button', {
      type: 'button',
      class: 'idea-card',
      onclick: () => {
        S.objectives.set(d.id, item.objective);
        S.preferredTitles.set(d.id, item.title);
        notify(`已填入选题《${item.title}》，可直接微调或点击创建。`, 'ok');
        renderDetail();
        $('#work-goal')?.focus();
      }
    },
      h('strong', null, item.title),
      item.pain_point ? h('p', null, '痛点：' + item.pain_point) : null,
      item.highlight ? h('p', null, '亮点：' + item.highlight) : null,
      h('span', { class: 'idea-pick' }, '选用此选题 →')
    ))
  ) : null;

  const critique = S.critiqueByOpp.get(d.id);
  const critiqueNode = critique ? h('div', { class: 'critique-box', id: 'critique-panel' },
    h('p', null, h('strong', null, critique.source === 'ai' ? '模型建议　' : '规则提示 · 未使用模型　'), critique.score_summary),
    h('ul', null, (critique.suggestions || []).map(s => h('li', null, s))),
    critique.refined_objective ? h('div', { class: 'acts' },
      h('button', {
        type: 'button',
        class: 'btn sm',
        id: 'apply-critique-btn',
        onclick: () => {
          S.objectives.set(d.id, critique.refined_objective);
          S.critiqueByOpp.delete(d.id);
          notify('已采用升级后的高分构想。', 'ok');
          renderDetail();
        }
      }, '采用升级构想'),
      h('button', {
        type: 'button',
        class: 'btn sm ghost',
        onclick: () => { S.critiqueByOpp.delete(d.id); renderDetail(); }
      }, '收起')
    ) : null
  ) : null;

  const launchBtn = h('button', {
    type: 'button',
    class: 'btn primary',
    id: 'launch-project',
    disabled: S.busy,
    onclick: async () => {
      const goal = objective.value.trim();
      if (!goal) {
        objective.focus();
        notify('请先填写参赛构想或选用推荐选题。', 'warn');
        return;
      }
      S.busy = true;
      launchBtn.disabled = true;
      launchBtn.textContent = '正在创建项目…';
      try {
        const chosenTitle = S.preferredTitles.get(d.id) || displayTitle(d.title);
        const proj = await api('/api/projects', {
          method: 'POST',
          body: {
            opportunity_id: d.id,
            title: chosenTitle.slice(0, 80),
            objective: goal
          }
        });
        location.href = '/#' + enc(proj.id);
      } catch (e) {
        S.busy = false;
        launchBtn.disabled = false;
        launchBtn.replaceChildren(h('span', null, '创建待审核项目'), reicon('arrowRight'));
        notify(e.message, 'bad');
      }
    }
  }, h('span', null, '创建待审核项目'), reicon('arrowRight'));

  const existingLink = linkedProj
    ? h('a', { class: 'btn', href: '/#' + enc(linkedProj.id) }, h('span', null, '查看已创建项目'), reicon('arrowRight'))
    : null;

  return h('section', { class: 'doc-section d-brief', 'aria-labelledby': 'idea-h' },
    h('div', { class: 'surface-head' },
      h('h2', { id: 'idea-h' }, '参赛构想'),
      h('div', { class: 'acts' }, suggestBtn, critiqueBtn)
    ),
    ideas.length ? h('p', {class:'muted'}, ideaResult.source === 'ai' ? '模型推荐 · 请核对赛题要求' : '领域示例 · 本次未使用模型') : null,
    ideasNode,
    h('label', { class: 'form-field', for: 'work-goal' }, '作品目标与核心场景', objective),
    critiqueNode,
    h('div', { class: 'acts' }, launchBtn, existingLink)
  );
}

/* ---------- Section 3: 公告原文（单一折叠参考 + 按需粘贴与重试同步） ---------- */
function renderSourceSection(d) {
  const cur = d.current;
  const ta = h('textarea', {
    id: 'paste',
    rows: '5',
    maxlength: '16000',
    placeholder: '粘贴赛事公告正文或附件规则段落'
  });
  const pasteBtn = h('button', {
    type: 'button',
    class: cur ? 'btn sm' : 'btn',
    disabled: S.busy,
    onclick: async () => {
      const txt = ta.value.trim();
      if (!txt) { ta.focus(); return; }
      S.busy = true;
      try {
        await api(`/api/opportunities/${enc(d.id)}/source`, {
          method: 'POST',
          body: { revision: d.revision, mode: 'paste', text: txt }
        });
        S.busy = false;
        notify('已保存公告正文。', 'ok');
        await loadList();
        await select(d.id, { force: true });
      } catch (e) {
        S.busy = false;
        notify(e.message, 'bad');
      }
    }
  }, '保存正文');

  if (!cur || !cur.lines?.length) {
    return h('section', { class: 'doc-section', 'aria-labelledby': 'src-h' },
      h('div', { class: 'surface-head' },
        h('h2', { id: 'src-h' }, '补充公告正文'),
        h('button', { type: 'button', class: 'btn sm', disabled: S.busy, onclick: () => syncSource(d) }, reicon('refresh'), h('span', null, '自动抓取正文'))
      ),
      ta,
      h('div', { class: 'acts' }, pasteBtn)
    );
  }

  const ledger = h('ul', { class: 'ledger', id: 'ledger', tabindex: '0', 'aria-label': '公告原文' },
    cur.lines.map(l => h('li', {id:'source-line-' + l.number, tabindex:'-1'},
      h('span', { class: 'ln-n' }, String(l.number)),
      h('span', { class: 'ln-t' }, l.text || ' '),
      h('span', { class: 'ln-tags' })
    ))
  );

  return h('section', { class: 'doc-section', 'aria-labelledby': 'src-h' },
    h('details', { class: 'fold-row', id: 'src-text' },
      foldSummary(`公告原文（${cur.lines.length} 行）`),
      h('button', {id:'source-back',class:'btn sm',type:'button',hidden:true}, '返回参赛要点'),
      ledger,
      h('details', { class: 'fold-row' },
        foldSummary('手动粘贴替换正文'),
        ta,
        h('div', { class: 'acts' }, pasteBtn)
      )
    )
  );
}

async function syncSource(d) {
  S.busy = true;
  notify('正在深度抓取公告与附件正文…', 'info');
  try {
    await api(`/api/opportunities/${enc(d.id)}/source`, {
      method: 'POST',
      body: { revision: d.revision, mode: 'auto' }
    });
    S.busy = false;
    notify('已同步最新公告。', 'ok');
    await loadList();
    await select(d.id, { force: true });
  } catch (e) {
    S.busy = false;
    notify(e.message, 'bad');
  }
}

function renderDetail() {
  const d = S.detail;
  if (!d) return;
  const main = $('#main');
  main.replaceChildren(
    renderFactSheet(d),
    renderIdeaLaunch(d),
    renderSourceSection(d)
  );
  main.querySelectorAll('.doc-section').forEach(bindInteractiveRegion);
}

/* ---------- Create New Contest Dialog ---------- */
async function createOpp(ev) {
  ev.preventDefault();
  const title = $('#n-title').value.trim(), url = $('#n-url').value.trim(), err = $('#new-err');
  err.textContent = '';
  if (!title) { err.textContent = '请填写比赛名称。'; $('#n-title').focus(); return; }
  try {
    const parsed = new URL(url);
    if (parsed.protocol !== 'https:' && parsed.protocol !== 'http:') throw new Error();
  } catch {
    err.textContent = '请填写完整的网址（https://…）。';
    $('#n-url').focus();
    return;
  }
  const btn = $('#new-ok');
  btn.disabled = true;
  btn.textContent = '正在添加…';
  try {
    const created = await api('/api/opportunities', {
      method: 'POST',
      body: { title, source_url: url, from_radar: true }
    });
    $('#new-dlg').close();
    $('#new-form').reset();
    await loadList();
    await select(created.id, { force: true });
    notify('已添加比赛。', 'ok');
  } catch (e) {
    err.textContent = e.message;
  } finally {
    btn.disabled = false;
    btn.textContent = '添加比赛';
  }
}

async function boot() {
  bindInteractiveRegion($('#side-col'));
  document.querySelectorAll('[data-close]').forEach(b => b.addEventListener('click', () => b.closest('dialog').close()));
  $('#new-btn').addEventListener('click', () => {
    $('#new-err').textContent = '';
    $('#new-dlg').showModal();
    $('#n-title').focus();
  });
  $('#new-form').addEventListener('submit', createOpp);
  await ensureToken().catch(() => {});
  await loadList().catch(() => {});
  const hashId = location.hash.startsWith('#o=') ? decodeURIComponent(location.hash.slice(3)) : '';
  const target = S.list.some(o => String(o.id) === hashId) ? hashId : S.list[0]?.id;
  if (target) select(target);
  else $('#main').replaceChildren(h('p', { class: 'empty' }, '从赛事雷达点击「加入备赛」或左上角「添加比赛」开始'));
}

boot();
