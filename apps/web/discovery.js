import {
  reicon,
  enhanceSelects,
  bindInteractiveRegion,
  updateScrollProximity,
  mountTopbarActions,
  createGlobalModelControl,
  createGlobalPreferencesControl,
  openGlobalPreferencesModal,
  updateSharedPreferencesState,
  setQuickMenuGroups,
  closeQuickMenu
} from './navigation.js';

const byId = id => document.getElementById(id);
let viewFilter = 'all', sortMode = 'smart', quickQuery = '', lastRun = null, activeFind = null, presets = { topics: [], provinces: [] }, token = '', busy = false, stopRequested = false;
let directory = { sources: [], candidates: [], changes: [], preferences: {} };

const runKey = 'saitu.radar.last-run.v1';
try {
  const saved = JSON.parse(localStorage.getItem(runKey));
  if (saved && Array.isArray(saved.urls) && saved.mode === 'filter') lastRun = saved;
} catch {}

function saveRun(run) {
  if (run?.mode === 'find') {
    activeFind = run;
    return;
  }
  lastRun = run;
  try { localStorage.setItem(runKey, JSON.stringify(lastRun)); } catch {}
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

/* ---------- Mount Unified Single-Purpose Topbar Controls ---------- */
const modelBtn = createGlobalModelControl(() => {
  perform(async () => '', '');
});
const prefBtn = createGlobalPreferencesControl(() => {
  perform(async () => '偏好已更新。');
});
mountTopbarActions(modelBtn, prefBtn);

/* ---------- API & Busy Guard ---------- */
async function ensureToken() {
  if (token) return;
  const boot = await api('/api/bootstrap');
  token = boot.token;
  presets = boot.presets || presets;
}

async function api(path, body) {
  const options = body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Contest-Token': token },
    body: JSON.stringify(body)
  };
  const response = await fetch(path, { ...options, signal: AbortSignal.timeout(path === '/api/run' ? 400000 : 120000) });
  const data = await response.json();
  if (!response.ok) {
    if (response.status === 403) token = '';
    throw Error(data.error?.message || '读取失败');
  }
  return data;
}

function link(title, url, className) {
  const a = el('a', title, className);
  a.href = url;
  if (url.startsWith('https://') || url.startsWith('http://')) {
    a.target = '_blank';
    a.rel = 'noopener noreferrer';
  }
  return a;
}

function iconLink(title, url, iconName, className) {
  const a = link('', url, className);
  a.append(el('span', title), reicon(iconName));
  return a;
}

function setBusy(on) {
  busy = on;
  byId('filter').classList.toggle('is-syncing', on);
  document.querySelectorAll('#filter, #find-form button').forEach(b => { b.disabled = on; });
}

async function perform(fn, progress = '正在处理…') {
  if (busy) return;
  setBusy(true);
  byId('feedback').textContent = progress;
  try {
    await ensureToken();
    const message = await fn();
    render(await api('/api/discovery'));
    byId('feedback').textContent = message || '';
  } catch (error) {
    byId('feedback').textContent = error.message;
  } finally {
    setBusy(false);
    byId('progress').hidden = true;
  }
}

/* ---------- Radar-Only Safe-Triangle Quick Filter Menu (4 Pure Filter Dimensions) ---------- */
function quickPatchPref(patch) {
  closeQuickMenu();
  const merged = { ...(directory.preferences || {}), ...patch };
  perform(async () => {
    const res = await api('/api/preferences', merged);
    updateSharedPreferencesState(res.preferences || merged);
    return '已更新筛选条件。';
  });
}

const FALLBACK_TOPICS = ['人工智能', '软件开发', '算法竞赛', '数据挖掘', '数学建模', '电子设计', '机器人', '网络安全'];

setQuickMenuGroups(() => {
  const p = directory.preferences || {};
  const curId = p.identity || 'any';
  const curQual = p.quality_tier || 'any';
  const curFmt = p.participation_format || 'any';
  const curTopics = new Set(p.topics || []);
  const topicPool = (presets.topics && presets.topics.length) ? presets.topics : FALLBACK_TOPICS;
  return [
    {
      key: 'quality',
      label: '赛事等级',
      items: [
        { label: '不限等级', checked: curQual === 'any', run: () => quickPatchPref({ quality_tier: 'any' }) },
        { label: '白名单与大厂', checked: curQual === 'trusted', run: () => quickPatchPref({ quality_tier: 'trusted' }) },
        { label: '仅教育部白名单', checked: curQual === 'whitelist', run: () => quickPatchPref({ quality_tier: 'whitelist' }) }
      ]
    },
    {
      key: 'identity',
      label: '参赛身份',
      items: [
        { label: '不限身份', checked: curId === 'any', run: () => quickPatchPref({ identity: 'any' }) },
        { label: '本专科生', checked: curId === 'undergrad', run: () => quickPatchPref({ identity: 'undergrad' }) },
        { label: '硕博研究生', checked: curId === 'grad', run: () => quickPatchPref({ identity: 'grad' }) },
        { label: '社会开发者', checked: curId === 'developer', run: () => quickPatchPref({ identity: 'developer' }) }
      ]
    },
    {
      key: 'format',
      label: '参赛形式',
      items: [
        { label: '线上线下均可', checked: curFmt === 'any', run: () => quickPatchPref({ participation_format: 'any' }) },
        { label: '仅全程线上', checked: curFmt === 'online', run: () => quickPatchPref({ participation_format: 'online' }) },
        { label: '偏好线下活动', checked: curFmt === 'offline', run: () => quickPatchPref({ participation_format: 'offline' }) }
      ]
    },
    {
      key: 'topics',
      label: '热门方向',
      items: [
        { label: '不限方向', checked: curTopics.size === 0, run: () => quickPatchPref({ topics: [] }) },
        ...topicPool.slice(0, 8).map(t => ({
          label: t,
          checked: curTopics.has(t),
          run: () => {
            const next = new Set(directory.preferences?.topics || []);
            if (next.has(t)) next.delete(t); else next.add(t);
            quickPatchPref({ topics: [...next] });
          }
        })),
        { label: '更多偏好设置…', checked: false, run: () => openGlobalPreferencesModal() }
      ]
    }
  ];
});

/* ---------- Data Normalization & Extraction ---------- */
const RANK = { open: 0, upcoming: 1, unknown: 2, closed: 3 };

function cleanText(text) {
  return String(text || '')
    .replace(/^[>\p{Emoji_Presentation}\p{Extended_Pictographic}\uFE0F\s•·\-—*]+/gu, '')
    .replace(/^[>\s•·\-—*]+/g, '')
    .replace(/^[（(]?\d+[)）.、]\s*/, '')
    .replace(/[（(]北京时间[)）]/g, '')
    .replace(/\s+/g, ' ')
    .trim();
}

function pointText(p) {
  return p ? [p.quote, p.date_evidence?.quote].filter(Boolean).filter((v, i, a) => a.indexOf(v) === i).map(cleanText).join(' · ') : '';
}

function hasOverlap(a, b) {
  if (a.includes(b) || b.includes(a)) return true;
  const shorter = a.length < b.length ? a : b, longer = a.length < b.length ? b : a;
  if (shorter.length >= 16) {
    for (let i = 0; i <= shorter.length - 14; i += 4) {
      if (longer.includes(shorter.slice(i, i + 14))) return true;
    }
  }
  return false;
}

function appendRichText(node, text) {
  const urlRe = /https?:\/\/[^\s，。；）》】]+/g;
  let last = 0, match;
  while ((match = urlRe.exec(text)) !== null) {
    if (match.index > last) node.append(document.createTextNode(text.slice(last, match.index)));
    node.append(link(match[0], match[0]));
    last = match.index + match[0].length;
  }
  if (last < text.length) node.append(document.createTextNode(text.slice(last)));
}

function parseUpcomingTimestamps(b, c) {
  const startOfToday = new Date();
  startOfToday.setHours(0, 0, 0, 0);
  const minValid = startOfToday.getTime();
  const texts = [...b.schedule.map(r => r[1]), c.listing_deadline || ''];
  const future = [];
  for (const txt of texts) {
    const matches = [...String(txt).matchAll(/(20\d\d)[年./-](\d{1,2})[月./-](\d{1,2})/g)];
    if (!matches.length) continue;
    // For range "A 至 B", the deadline of that stage is the end of the range (last match in that row)
    const endMatch = matches[matches.length - 1];
    const ts = new Date(Number(endMatch[1]), Number(endMatch[2]) - 1, Number(endMatch[3]), 23, 59, 59).getTime();
    if (ts >= minValid) future.push(ts);
  }
  return future.sort((a, b) => a - b);
}

function deadlineTimestamp(b, c) {
  const future = parseUpcomingTimestamps(b, c);
  return future.length ? future[0] : Number.POSITIVE_INFINITY;
}

function countdownBadge(status, b, c) {
  if (status !== 'open') return '';
  const future = parseUpcomingTimestamps(b, c);
  if (!future.length) return '';
  const days = Math.ceil((future[0] - Date.now()) / 86400000);
  if (days < 0 || days > 35) return '';
  return days <= 0 ? '今日截止' : '剩 ' + days + ' 天';
}

function formatRegRow(tracks, times) {
  const pool = [
    ...tracks.flatMap(t => [...(t.times || []).filter(p => /报名|申报|申请/.test(p.label)), ...(t.registration?.evidence || [])]),
    ...times.filter(p => /报名|申报/.test((p.label || '') + (p.quote || '')))
  ];
  const texts = [...new Set(pool.map(pointText).filter(Boolean))];
  const start = texts.find(s => /^报名开始[：:]/.test(s));
  const end = texts.find(s => /^报名截止[：:]/.test(s));
  if (start && end) {
    return ['报名时间', start.replace(/^报名开始[：:]\s*/, '') + ' 至 ' + end.replace(/^报名截止[：:]\s*/, '')];
  }
  const range = texts.find(s => /截止|截至|结束|关闭|至|\d\s*[—~～]\s*\d/.test(s)) || texts[0];
  return range ? ['报名时间', range] : null;
}

function normalizePair(k, v) {
  k = cleanText(k); v = cleanText(v);
  if (!v || /^[^：:]{1,12}[：:]\s*[.。…\s]*$/.test(v)) return null;
  const m = v.match(/^([\u4e00-\u9fa5A-Za-z0-9]{2,6})[：:]\s*(.+)$/);
  if (m && !/^https?$/i.test(m[1]) && (m[1].includes(k.slice(0, 2)) || k.includes(m[1].slice(0, 2)) || /^(?:报名|作品|初赛|复赛|决赛|赛事|参赛|提交|组队)/.test(m[1]))) {
    k = m[1]; v = cleanText(m[2]);
  }
  return v ? [k || '要点', v] : null;
}

function brief(c) {
  const r = c.report || {}, tracks = r.tracks || [], facts = c.facts || {};
  const all = t => [...tracks.flatMap(x => x[t] || []), ...(r.common?.[t] || [])];
  const conds = all('conditions'), trackTimes = all('times'), aiTimes = r.times || [], notes = r.notes || [];
  const times = [...aiTimes, ...trackTimes];
  let status = 'unknown', label = '报名待核实';
  for (const t of tracks) {
    const reg = t.registration || {}, s = reg.status in RANK ? reg.status : 'unknown';
    if (RANK[s] < RANK[status]) { status = s; label = reg.label || label; }
  }
  if (tracks.length && tracks.every(t => t.registration?.status === 'closed')) { status = 'closed'; label = '报名已截止'; }

  const badName = /提取码|百度网盘|环境异常/.test(r.name || '');
  const name = (!badName && r.name) ? r.name : c.title;

  const schedule = [], specs = [], kept = [];
  function pushUnique(target, rawK, rawV) {
    const pair = normalizePair(rawK, rawV);
    if (!pair) return;
    const [k, v] = pair;
    if (k === '赛道设置' && name && (name.includes(v) || v.includes(name))) return;
    if (kept.some(prev => hasOverlap(prev, v))) return;
    kept.push(v);
    target.push([k, v]);
  }

  const regRow = formatRegRow(tracks, times);
  if (regRow) pushUnique(schedule, regRow[0], regRow[1]);
  else if (facts.deadline) pushUnique(facts.deadline.length <= 60 ? schedule : specs, '截止时间', facts.deadline);

  if (aiTimes.length) {
    for (const p of aiTimes) {
      const txt = pointText(p);
      if (!txt || (regRow && /报名/.test((p.label || '') + txt.slice(0, 6)))) continue;
      pushUnique(txt.length <= 70 ? schedule : specs, p.label || '赛程节点', txt);
    }
  } else {
    const byStage = new Map();
    for (const p of trackTimes) {
      const lbl = p.label || '赛程节点', txt = pointText(p);
      if (!txt || (regRow && lbl === '报名') || !/\d/.test(txt)) continue;
      if (!byStage.has(lbl) || txt.length < byStage.get(lbl).length) byStage.set(lbl, txt);
    }
    for (const [lbl, txt] of byStage) pushUnique(txt.length <= 70 ? schedule : specs, lbl, txt);
  }

  const trackNames = r.common ? tracks.map(t => t.name).filter(s => s && !/^\d{1,2}月/.test(s)) : [];
  if (trackNames.length) pushUnique(specs, '赛道设置', trackNames.join('、'));

  let summary = cleanText(r.summary || '');
  if (/环境异常|无法访问具体信息|请输入提取码/.test(summary)) summary = '';
  if (summary) kept.push(summary);

  for (const n of notes) {
    const q = cleanText(n.quote);
    if (q.length < 6 || (q.length < 8 && !/\d|人|可|不|限|须|需/.test(q))) continue;
    pushUnique(specs, n.label || '参赛要点', q);
  }

  if (c.prize) pushUnique(schedule, '奖金激励', c.prize);
  const cond = lbl => conds.find(p => p.label === lbl);
  const who = c.confirmed?.audience || cond('资格与组队')?.quote || facts.audience; if (who) pushUnique(specs, '参赛对象', who);
  const how = c.confirmed?.format || cond('到场要求')?.quote || facts.format; if (how) pushUnique(specs, '参赛形式', how);
  const ai = cond('AI 使用')?.quote; if (ai) pushUnique(specs, 'AI 规则', ai);
  const pub = cond('作品公开与复用')?.quote; if (pub) pushUnique(specs, '公开要求', pub);
  const mat = c.confirmed?.materials || cond('提交材料')?.quote || facts.materials; if (mat) pushUnique(specs, '作品要求', mat);
  const fee = cond('费用与须知')?.quote; if (fee) pushUnique(specs, '费用说明', fee);
  const reg = c.confirmed?.region || facts.region; if (reg) pushUnique(specs, '地区要求', reg);

  const isRich = Boolean(schedule.length || specs.length || (summary && !c.url.includes('pan.baidu.com') && !badName));
  if (!summary && (c.url.includes('pan.baidu.com') || badName)) summary = '外部附件通知';
  const built = { status, label, schedule, specs, summary, name, isRich, urgent: '' };
  built.urgent = countdownBadge(status, built, c);
  return built;
}

/* ---------- Card Components (Unified Single-Concept 备赛 Action) ---------- */
function prepAction(c, title) {
  if (c.opportunity_id) {
    const a = el('a', undefined, 'btn-quiet btn-accent-text');
    a.href = '/research#o=' + encodeURIComponent(c.opportunity_id);
    a.append(reicon('folder'), el('span', '进入备赛'));
    return a;
  }
  const btn = el('button', undefined, 'btn-quiet btn-accent-text');
  btn.type = 'button';
  btn.append(reicon('plus'), el('span', '加入备赛'));
  btn.onclick = () => perform(async () => {
    const opp = await api('/api/opportunities', { title: String(title || c.title).slice(0, 100), source_url: c.url, from_radar: true });
    location.href = '/research#o=' + encodeURIComponent(opp.id);
    return '';
  });
  return btn;
}

function buildMetaLine(c, srcName) {
  const meta = el('span', undefined, 'card-meta');
  if (c.authority) {
    meta.append(el('span', c.authority, 'authority-tag'), document.createTextNode(' · '));
  }
  const metaParts = [srcName];
  if (!c.excluded && c.fit) metaParts.push(c.fit.replace(/；/g, ' · '));
  meta.append(document.createTextNode(metaParts.join(' · ')));
  return meta;
}

function richCard(c, titles) {
  const b = brief(c);
  const srcName = titles.get(c.source_id) || (c.source_id === null ? '网页检索 · ' + new URL(c.url).hostname : new URL(c.url).hostname);
  const node = el('article', undefined, 'card');
  bindInteractiveRegion(node);

  const head = el('div', undefined, 'card-head');
  head.append(buildMetaLine(c, srcName));

  const badges = el('div', undefined, 'head-badges');
  for (const w of c.warnings || []) badges.append(el('span', w, 'status-label'));
  if (directory.changes.some(x => x.url === c.url)) badges.append(el('span', '公告已更新', 'status-label open'));
  const statusText = c.excluded ? '不匹配' : (b.status === 'open' && b.urgent) ? (b.label + ' · ' + b.urgent) : b.label;
  const st = el('span', undefined, 'status-label ' + (c.excluded ? 'closed' : b.status));
  if (b.status === 'open' && !c.excluded) st.append(el('i', undefined, 'dot open'));
  st.append(document.createTextNode(statusText));
  badges.append(st);
  head.append(badges);
  node.append(head);

  const h = el('h3'); h.append(link(b.name, c.url)); node.append(h);
  if (b.summary) node.append(el('p', b.summary, 'summary'));

  if (b.schedule.length || b.specs.length) {
    const ul = el('ul', undefined, 'fact-list');
    for (const [k, v] of b.schedule) {
      const li = el('li'), val = el('span', undefined, 'fact-val is-key-date');
      appendRichText(val, v);
      li.append(el('span', k, 'fact-key'), val);
      ul.append(li);
    }
    for (const [k, v] of b.specs) {
      const li = el('li'), val = el('span', undefined, 'fact-val');
      appendRichText(val, v);
      li.append(el('span', k, 'fact-key'), val);
      ul.append(li);
    }
    node.append(ul);
  }

  if (c.excluded) node.append(el('p', c.excluded, 'gap-note'));

  const foot = el('div', undefined, 'card-foot');
  const fetched = c.report?.source?.fetched_at;
  const tags = [];
  if (c.opportunity_id) tags.push('已备赛');
  tags.push(fetched ? new Date(fetched).toLocaleDateString() : '待同步');
  foot.append(el('span', tags.join(' · '), 'stamp'));

  const actions = el('div', undefined, 'foot-actions intent-ctrl');
  actions.append(prepAction(c, b.name));
  if (c.opportunity_id) {
    const re = el('button', undefined, 'btn-quiet'); re.type = 'button';
    re.append(reicon('refresh'), el('span', '复查'));
    re.onclick = () => perform(async () => {
      const r = await api('/api/recheck', { url: c.url });
      return r.changes.length ? '已记录公告条件变化。' : '未发现条件变化。';
    });
    const un = el('button', undefined, 'btn-quiet'); un.type = 'button';
    un.append(reicon('trash'), el('span', '移出'));
    un.onclick = () => perform(async () => {
      await api('/api/opportunities/unfollow', { source_url: c.url });
      return '已移出备赛。';
    });
    actions.append(re, un);
  }
  actions.append(iconLink('公告', c.url, 'arrowUpRight', 'btn-quiet'));
  foot.append(actions);
  node.append(foot);
  return node;
}

function compactCard(c, titles) {
  const b = brief(c);
  const srcName = titles.get(c.source_id) || new URL(c.url).hostname;
  const node = el('article', undefined, 'compact-card');
  bindInteractiveRegion(node);

  const head = el('div', undefined, 'card-head');
  head.append(buildMetaLine(c, srcName));
  head.append(el('span', b.label, 'status-label ' + b.status));

  const h = el('h3'); h.append(link(b.name, c.url));
  const gap = (c.report?.gaps || []).map(cleanText).filter(Boolean)[0];
  const note = b.summary || gap || '待补充正文';

  const foot = el('div', undefined, 'card-foot');
  const fetched = c.report?.source?.fetched_at;
  const tags = [];
  if (c.opportunity_id) tags.push('已备赛');
  tags.push(fetched ? new Date(fetched).toLocaleDateString() : '待同步');

  const actions = el('div', undefined, 'foot-actions intent-ctrl');
  actions.append(prepAction(c, b.name), iconLink('公告', c.url, 'arrowUpRight', 'btn-quiet'));
  foot.append(el('span', tags.join(' · '), 'stamp'), actions);
  node.append(head, h, el('p', note, 'compact-note'), foot);
  return node;
}

/* ---------- Page Rendering ---------- */
function render({ sources = [], candidates = [], preferences = {}, changes = [] }) {
  directory = { sources, candidates, changes, preferences };
  updateSharedPreferencesState(preferences);
  renderMatches();
}

function matchesKeyword(c, b, sourceTitle, kw) {
  if (!kw) return true;
  const hay = [b.name, b.summary, sourceTitle || '', c.authority || '', c.fit || '', ...b.schedule.flat(), ...b.specs.flat()].join(' ').toLowerCase();
  return hay.includes(kw);
}

function renderMatches() {
  const titles = new Map(directory.sources.map(s => [s.id, s.title]));
  const rows = new Map(directory.candidates.map(c => [c.url, c]));
  const screened = [...rows.values()]
    .filter(c => c.report?.source?.version)
    .sort((a, b) => String(b.report.source.fetched_at).localeCompare(String(a.report.source.fetched_at)))
    .slice(0, 18);
  const unscreenedFallback = screened.length ? screened : [...rows.values()].slice(0, 18);
  const currentRun = activeFind || lastRun;
  const basePool = activeFind
    ? activeFind.urls.map(u => rows.get(u)).filter(Boolean)
    : (lastRun ? lastRun.urls.map(u => rows.get(u)).filter(Boolean) : unscreenedFallback);
  const savedPool = [...rows.values()].filter(c => c.opportunity_id || c.saved);

  const showExcludedInPool = Boolean(activeFind);
  const eligible = basePool.filter(c => showExcludedInPool || !c.excluded);
  const briefed = new Map();
  const getBrief = c => { if (!briefed.has(c.url)) briefed.set(c.url, brief(c)); return briefed.get(c.url); };

  const banner = byId('find-banner');
  banner.hidden = !activeFind;
  if (activeFind) {
    byId('find-banner-text').textContent = `定向检索「${activeFind.query}」：共 ${eligible.length} 条`;
  }

  byId('count-all').textContent = eligible.length;
  byId('count-open').textContent = eligible.filter(c => getBrief(c).status === 'open').length;
  byId('count-unknown').textContent = eligible.filter(c => getBrief(c).status !== 'open').length;
  byId('count-saved').textContent = savedPool.length;

  for (const tab of document.querySelectorAll('.filter-tab')) {
    tab.setAttribute('aria-selected', String(tab.dataset.view === viewFilter));
  }

  let list = viewFilter === 'saved' ? savedPool
    : viewFilter === 'open' ? eligible.filter(c => getBrief(c).status === 'open')
    : viewFilter === 'unknown' ? eligible.filter(c => getBrief(c).status !== 'open')
    : eligible;

  const kw = quickQuery.trim().toLowerCase();
  if (kw) list = list.filter(c => matchesKeyword(c, getBrief(c), titles.get(c.source_id), kw));

  const TIER_RANK = { whitelist: 0, top_industry: 1, standard: 2, caution: 3 };
  list = [...list].sort((a, b) => {
    const ba = getBrief(a), bb = getBrief(b);
    if (sortMode === 'deadline') {
      return Number(Boolean(a.excluded)) - Number(Boolean(b.excluded))
        || deadlineTimestamp(ba, a) - deadlineTimestamp(bb, b)
        || (RANK[ba.status] ?? 2) - (RANK[bb.status] ?? 2);
    }
    if (sortMode === 'recent') {
      const ta = String(a.report?.source?.fetched_at || a.found_at || '');
      const tb = String(b.report?.source?.fetched_at || b.found_at || '');
      return Number(Boolean(a.excluded)) - Number(Boolean(b.excluded)) || tb.localeCompare(ta);
    }
    return Number(Boolean(a.excluded)) - Number(Boolean(b.excluded))
      || (RANK[ba.status] ?? 2) - (RANK[bb.status] ?? 2)
      || Number(bb.isRich) - Number(ba.isRich)
      || (TIER_RANK[a.authority_tier] ?? 2) - (TIER_RANK[b.authority_tier] ?? 2)
      || Number(bb.specs.length > 0) - Number(ba.specs.length > 0)
      || b.topic_matches - a.topic_matches;
  });

  const richGrid = byId('candidates'), compactSec = byId('compact-section'), compactGrid = byId('compact-candidates');
  const excluded = byId('excluded'), removed = excluded.querySelector('div');
  richGrid.replaceChildren(); compactGrid.replaceChildren(); removed.replaceChildren(); byId('notes').replaceChildren();

  if (viewFilter !== 'saved' && currentRun) for (const issue of currentRun.issues || []) byId('notes').append(el('p', issue));

  const richItems = list.filter(c => getBrief(c).isRich || viewFilter === 'saved' || Boolean(activeFind));
  const compactItems = list.filter(c => !richItems.includes(c));

  if (!list.length) {
    const msg = activeFind || kw ? '无匹配赛事'
      : viewFilter === 'saved' ? '暂无已备赛赛事'
      : viewFilter === 'open' ? '暂无报名中赛事'
      : '暂无赛事';
    richGrid.append(el('p', msg, 'empty'));
  } else if (richItems.length) {
    for (const c of richItems) richGrid.append(richCard(c, titles));
  }

  compactSec.hidden = !compactItems.length;
  compactSec.querySelector('summary').replaceChildren(reicon('chevronRight'), el('span', `待补充正文（${compactItems.length}）`));
  for (const c of compactItems) compactGrid.append(compactCard(c, titles));

  const dropped = (viewFilter === 'saved' || showExcludedInPool) ? [] : basePool.filter(c => c.excluded);
  excluded.hidden = !dropped.length;
  excluded.querySelector('summary').replaceChildren(reicon('chevronRight'), el('span', `已过滤（${dropped.length}）`));
  for (const c of dropped) {
    const p = el('p'); p.append(link(c.report?.name || c.title, c.url), document.createTextNode(' · ' + c.excluded)); removed.append(p);
  }
  updateScrollProximity();
}

/* ---------- Workflows & Controls ---------- */
function showProgress(done, total) {
  byId('progress').hidden = false;
  byId('progress-bar').value = total ? Math.min(100, Math.max(5, Math.round(done / total * 100))) : 8;
  byId('progress-text').textContent = total ? '已完成 ' + done + ' / ' + total : '正在同步来源…';
}

function launch(kind, query = '') {
  if (viewFilter === 'saved') viewFilter = 'all';
  if (kind === 'filter') activeFind = null;
  if (kind === 'find') quickQuery = '';
  stopRequested = false;
  return perform(async () => {
    showProgress(0, 0);
    let report = await api('/api/run', { mode: kind, query });
    let urls = [...report.urls], issues = [...(report.issues || [])];
    saveRun({ mode: kind, query, urls, issues });
    while (true) {
      render(await api('/api/discovery'));
      showProgress(urls.length, report.total);
      if (!report.more || stopRequested) break;
      report = await api('/api/run', { mode: kind, query, seen: urls });
      if (!report.urls.length) break;
      urls = [...new Set([...urls, ...report.urls])];
      issues = [...new Set([...issues, ...(report.issues || [])])];
      saveRun({ mode: kind, query, urls, issues });
    }
    return stopRequested ? '已停止，保留 ' + urls.length + ' 条记录。' : '';
  }, kind === 'filter' ? '正在同步赛事来源…' : '正在定向检索…');
}

byId('filter').onclick = () => launch('filter');
byId('find-form').onsubmit = e => {
  e.preventDefault();
  const q = byId('query').value.trim();
  if (!q) return;
  launch('find', q);
};
byId('stop').onclick = () => { stopRequested = true; byId('progress-text').textContent = '当前批次完成后停止…'; };
byId('sort-mode').onchange = e => { sortMode = e.target.value; renderMatches(); };
byId('exit-find').onclick = () => { activeFind = null; byId('query').value = ''; byId('find-form').classList.remove('has-value'); quickQuery = ''; renderMatches(); };

for (const tab of document.querySelectorAll('.filter-tab')) {
  tab.onclick = () => { viewFilter = tab.dataset.view; renderMatches(); };
}
byId('query').addEventListener('input', e => {
  const v = e.target.value;
  byId('find-form').classList.toggle('has-value', Boolean(v.trim()));
  if (!v.trim() && activeFind) activeFind = null;
  quickQuery = v.trim().startsWith('https://') ? '' : v;
  renderMatches();
});

enhanceSelects();
perform(async () => {}, '');
