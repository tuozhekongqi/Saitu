// Shared SaiTu Navigation (3 Core Stages), Reicon 24x24 Icons, Single-Purpose Modals & Safe-Triangle Menu
const SVG_NS = 'http://www.w3.org/2000/svg';

export const REICON_PATHS = {
  radar: [
    ['path', { d: 'M6 4C7.67 2.75 9.75 2 12 2C17.52 2 22 6.48 22 12C22 17.52 17.52 22 12 22C6.48 22 2 17.52 2 12C2 10.19 2.48 8.49 3.33 7.02L12 12' }],
    ['path', { d: 'M6.83 8.96C6.3 9.85 6 10.89 6 12C6 15.31 8.69 18 12 18C15.31 18 18 15.31 18 12C18 8.69 15.31 6 12 6C11.09 6 10.22 6.2 9.45 6.57' }]
  ],
  chevronDown: [['polyline', { points: '20.3333 8.6666 12 17 3.6667 8.6666' }]],
  chevronRight: [['polyline', { points: '8.6666 3.6667 17 12 8.6666 20.3333' }]],
  check: [['polyline', { points: '20 6 9 17 4 12' }]],
  search: [['circle', { cx: '11.5', cy: '11.5', r: '9.5' }], ['path', { d: 'M18.5 18.5L22 22' }]],
  arrowUpRight: [['path', { d: 'M7 17L17 7' }], ['path', { d: 'M10 7H17V14' }]],
  arrowRight: [['path', { d: 'M5 12H19' }], ['path', { d: 'M13 6L19 12L13 18' }]],
  plus: [['path', { d: 'M12 5V19' }], ['path', { d: 'M5 12H19' }]],
  close: [
    ['path', { d: 'M12 22C17.5 22 22 17.5 22 12C22 6.5 17.5 2 12 2C6.5 2 2 6.5 2 12C2 17.5 6.5 22 12 22Z' }],
    ['path', { d: 'M9.17 14.83L14.83 9.17' }],
    ['path', { d: 'M14.83 14.83L9.17 9.17' }]
  ],
  settings: [
    ['path', { d: 'M12 15C13.6569 15 15 13.6569 15 12C15 10.3431 13.6569 9 12 9C10.3431 9 9 10.3431 9 12C9 13.6569 10.3431 15 12 15Z' }],
    ['path', { d: 'M2 12.88V11.12C2 10.08 2.85 9.22 3.9 9.22C5.71 9.22 6.45 7.94 5.54 6.37C5.02 5.47 5.33 4.3 6.24 3.78L7.97 2.79C8.76 2.32 9.78 2.6 10.25 3.39L10.36 3.58C11.26 5.15 12.74 5.15 13.65 3.58L13.76 3.39C14.23 2.6 15.25 2.32 16.04 2.79L17.77 3.78C18.68 4.3 18.99 5.47 18.47 6.37C17.56 7.94 18.3 9.22 20.11 9.22C21.15 9.22 22.01 10.07 22.01 11.12V12.88C22.01 13.92 21.16 14.78 20.11 14.78C18.3 14.78 17.56 16.06 18.47 17.63C18.99 18.54 18.68 19.7 17.77 20.22L16.04 21.21C15.25 21.68 14.23 21.4 13.76 20.61L13.65 20.42C12.75 18.85 11.27 18.85 10.36 20.42L10.25 20.61C9.78 21.4 8.76 21.68 7.97 21.21L6.24 20.22C5.33 19.7 5.02 18.53 5.54 17.63C6.45 16.06 5.71 14.78 3.9 14.78C2.85 14.78 2 13.92 2 12.88Z' }]
  ],
  sliders: [
    ['path', { d: 'M22 6.5H16' }], ['path', { d: 'M6 6.5H2' }],
    ['path', { d: 'M10 10C11.933 10 13.5 8.433 13.5 6.5C13.5 4.567 11.933 3 10 3C8.067 3 6.5 4.567 6.5 6.5C6.5 8.433 8.067 10 10 10Z' }],
    ['path', { d: 'M22 17.5H18' }], ['path', { d: 'M8 17.5H2' }],
    ['path', { d: 'M14 21C15.933 21 17.5 19.433 17.5 17.5C17.5 15.567 15.933 14 14 14C12.067 14 10.5 15.567 10.5 17.5C10.5 19.433 12.067 21 14 21Z' }]
  ],
  refresh: [
    ['path', { d: 'M11.3333 17L14.3333 19.9999L11.3333 22.9999' }],
    ['path', { d: 'M6.2067 6.0067C4.6365 7.5217 3.6667 9.6478 3.6667 12C3.6667 16.6026 7.4 20.3333 12 20.3333C12.8 20.3333 13.56 20.2213 14.2933 20.0133' }],
    ['path', { d: 'M12.6666 7L9.6666 4L12.6666 1' }],
    ['path', { d: 'M17.7925 17.9916C19.3528 16.4766 20.3333 14.3512 20.3333 12C20.3333 7.3973 16.6 3.6667 12 3.6667C11.2267 3.6667 10.48 3.7719 9.7733 3.9679' }]
  ],
  folder: [
    ['path', { d: 'M22 11V17C22 21 21 22 17 22H7C3 22 2 21 2 17V7C2 3 3 2 7 2H8.5C10 2 10.33 2.44 10.9 3.2L12.4 5.2C12.78 5.7 13 6 14 6H17C21 6 22 7 22 11Z' }]
  ],
  edit: [
    ['path', { d: 'M13.26 3.6L5.05 12.29C4.74 12.62 4.44 13.27 4.38 13.72L4.01 16.96C3.88 18.13 4.72 18.93 5.88 18.73L9.1 18.18C9.55 18.1 10.18 17.77 10.49 17.43L18.7 8.74C20.12 7.24 20.76 5.53 18.55 3.44C16.35 1.37 14.68 2.1 13.26 3.6Z' }],
    ['path', { d: 'M11.89 5.05C12.32 7.81 14.56 9.92 17.34 10.2' }],
    ['path', { d: 'M3 22H21' }]
  ],
  sparkle: [
    ['path', { d: 'M12 3L14.2 9.8L21 12L14.2 14.2L12 21L9.8 14.2L3 12L9.8 9.8L12 3Z' }]
  ],
  trash: [
    ['path', { d: 'M21 5.98C17.67 5.65 14.32 5.48 10.98 5.48C9 5.48 7.02 5.58 5.04 5.78L3 5.98' }],
    ['path', { d: 'M8.5 4.97L8.72 3.66C8.88 2.71 9 2 10.69 2H13.31C15 2 15.13 2.75 15.28 3.67L15.5 4.97' }],
    ['path', { d: 'M18.85 9.14L18.2 19.21C18.09 20.78 18 22 15.21 22H8.79C6 22 5.91 20.78 5.8 19.21L5.15 9.14' }]
  ],
  copy: [
    ['path', { d: 'M16 12.9V17.1C16 20.6 14.6 22 11.1 22H6.9C3.4 22 2 20.6 2 17.1V12.9C2 9.4 3.4 8 6.9 8H11.1C14.6 8 16 9.4 16 12.9Z' }],
    ['path', { d: 'M22 6.9V11.1C22 14.6 20.6 16 17.1 16H16V12.9C16 9.4 14.6 8 11.1 8H8V6.9C8 3.4 9.4 2 12.9 2H17.1C20.6 2 22 3.4 22 6.9Z' }]
  ],
  printer: [
    ['path', { d: 'M7.25 7H16.75V5C16.75 3 16 2 13.75 2H10.25C8 2 7.25 3 7.25 5V7Z' }],
    ['path', { d: 'M16 15V19C16 21 15 22 13 22H11C9 22 8 21 8 19V15H16Z' }],
    ['path', { d: 'M21 10V15C21 17 20 18 18 18H16V15H8V18H6C4 18 3 17 3 15V10C3 8 4 7 6 7H18C20 7 21 8 21 10Z' }]
  ]
};

function makeNode(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined && text !== null) node.textContent = text;
  if (className) node.className = className;
  return node;
}

export function reicon(name, extraClass = '') {
  const box = makeNode('span', undefined, extraClass ? ('reicon ' + extraClass) : 'reicon');
  box.setAttribute('aria-hidden', 'true');
  const svg = document.createElementNS(SVG_NS, 'svg');
  svg.setAttribute('width', '18');
  svg.setAttribute('height', '18');
  svg.setAttribute('viewBox', '0 0 24 24');
  svg.setAttribute('fill', 'none');
  svg.setAttribute('stroke', 'currentColor');
  svg.setAttribute('stroke-width', '1.5');
  svg.setAttribute('stroke-linecap', 'round');
  svg.setAttribute('stroke-linejoin', 'round');
  for (const [tag, attrs] of (REICON_PATHS[name] || [])) {
    const child = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs)) child.setAttribute(k, v);
    svg.append(child);
  }
  box.append(svg);
  return box;
}

/* ---------- Intent-Revealed Secondary Controls ---------- */
let hasUserScrolled = false, scrollRaf = 0;
export function bindInteractiveRegion(node) {
  if (!node) return;
  node.addEventListener('pointerdown', () => node.classList.add('is-interacting'));
  node.addEventListener('mouseleave', () => node.classList.remove('is-interacting'));
  node.addEventListener('focusout', e => {
    if (!node.contains(e.relatedTarget)) node.classList.remove('is-interacting');
  });
}

export function updateScrollProximity() {
  scrollRaf = 0;
  if (!hasUserScrolled) return;
  const viewH = window.innerHeight || 800;
  const bandTop = viewH * 0.18, bandBottom = viewH * 0.74;
  for (const card of document.querySelectorAll('.card, .compact-card, .doc-section')) {
    const r = card.getBoundingClientRect();
    const center = (r.top + r.bottom) / 2;
    const near = r.bottom > bandTop && r.top < bandBottom && center >= bandTop && center <= bandBottom;
    card.classList.toggle('is-scroll-near', near);
  }
}

window.addEventListener('scroll', () => {
  if (window.scrollY > 24) hasUserScrolled = true;
  if (!scrollRaf) scrollRaf = requestAnimationFrame(updateScrollProximity);
}, { passive: true });

/* ---------- Custom Select Enhancer ---------- */
export function closeSelectMenus(except = null) {
  for (const wrap of document.querySelectorAll('.select-wrap')) {
    if (wrap === except) continue;
    wrap.querySelector('.select-trigger')?.setAttribute('aria-expanded', 'false');
    const menu = wrap.querySelector('.select-menu');
    if (menu) menu.hidden = true;
  }
}

export function syncSelectLabels(root = document) {
  for (const wrap of root.querySelectorAll('.select-wrap')) {
    const sel = wrap.querySelector('select'), lbl = wrap.querySelector('.select-label');
    if (sel && lbl) {
      const active = sel.selectedOptions[0] || sel.options[0];
      lbl.textContent = active ? active.textContent : '';
    }
  }
}

export function enhanceSelects(root = document) {
  for (const sel of root.querySelectorAll('select')) {
    if (sel.parentElement?.classList.contains('select-wrap')) continue;
    const wrap = makeNode('div', undefined, 'select-wrap');
    sel.replaceWith(wrap);
    sel.hidden = true;

    const trigger = makeNode('button', undefined, 'select-trigger');
    trigger.type = 'button';
    trigger.setAttribute('aria-haspopup', 'listbox');
    trigger.setAttribute('aria-expanded', 'false');
    if (sel.getAttribute('aria-label')) trigger.setAttribute('aria-label', sel.getAttribute('aria-label'));
    const lbl = makeNode('span', '', 'select-label');
    trigger.append(lbl, reicon('chevronDown'));

    const menu = makeNode('div', undefined, 'select-menu');
    menu.setAttribute('role', 'listbox');
    menu.hidden = true;

    trigger.onclick = e => {
      e.preventDefault(); e.stopPropagation();
      const willOpen = menu.hidden;
      closeSelectMenus(wrap);
      if (!willOpen) { trigger.setAttribute('aria-expanded', 'false'); menu.hidden = true; return; }
      menu.replaceChildren();
      for (const opt of sel.options) {
        const item = makeNode('button', undefined, 'select-opt');
        item.type = 'button'; item.setAttribute('role', 'option');
        const selected = opt.value === sel.value;
        item.setAttribute('aria-selected', String(selected));
        item.append(makeNode('span', opt.textContent));
        if (selected) item.append(reicon('check'));
        item.onclick = ev => {
          ev.preventDefault(); ev.stopPropagation();
          sel.value = opt.value;
          lbl.textContent = opt.textContent;
          trigger.setAttribute('aria-expanded', 'false');
          menu.hidden = true;
          sel.dispatchEvent(new Event('change', { bubbles: true }));
        };
        menu.append(item);
      }
      const rect = trigger.getBoundingClientRect(), dlg = trigger.closest('dialog')?.getBoundingClientRect();
      const spaceBelow = (dlg ? dlg.bottom : window.innerHeight) - rect.bottom;
      const spaceAbove = rect.top - (dlg ? dlg.top : 0);
      menu.classList.toggle('flip-up', spaceBelow < 240 && spaceAbove > spaceBelow);
      trigger.setAttribute('aria-expanded', 'true');
      menu.hidden = false;
      menu.querySelector('[aria-selected=true]')?.scrollIntoView({ block: 'nearest' });
    };
    wrap.append(sel, trigger, menu);
  }
  syncSelectLabels(root);
}
document.addEventListener('click', () => closeSelectMenus());

/* ---------- Unified 3-Stage Topbar ---------- */
const isDiscovery = location.pathname === '/discovery';
const isResearch = location.pathname.startsWith('/research');
const activeKey = isDiscovery ? 'discovery' : isResearch ? 'research' : 'projects';
document.body.dataset.view = activeKey;

const NAV_ENTRIES = [
  ['discovery', '赛事雷达', '/discovery'],
  ['research', '赛事资料', '/research'],
  ['projects', '研发项目', '/']
];

const VIEW_TITLES = Object.fromEntries(NAV_ENTRIES.map(([k, t]) => [k, t]));

const topbar = makeNode('header', undefined, 'topbar');
const inner = makeNode('div', undefined, 'wrap topbar-inner');
const left = makeNode('div', undefined, 'topbar-left');

const brand = makeNode('a', undefined, 'brand');
brand.href = '/discovery';
brand.append(reicon('radar'), makeNode('span', '赛途', 'brand-word'));

const primaryNav = makeNode('nav', undefined, 'primary-nav');
primaryNav.setAttribute('aria-label', '主导航');
for (const [key, label, href] of NAV_ENTRIES) {
  const a = makeNode('a', label, 'nav-link');
  a.href = href;
  if (key === activeKey) a.setAttribute('aria-current', 'page');
  primaryNav.append(a);
}

/* Safe-Triangle Multi-Level Menu — Only shown when contextual filter groups are registered */
const menuWrap = makeNode('div', undefined, 'nav-menu-wrap');
menuWrap.id = 'quick-menu-wrap';
menuWrap.hidden = true;
const menuBtn = makeNode('button', undefined, 'nav-link');
menuBtn.type = 'button';
menuBtn.id = 'quick-menu-btn';
menuBtn.setAttribute('aria-haspopup', 'true');
menuBtn.setAttribute('aria-expanded', 'false');
menuBtn.append(makeNode('span', '快捷筛选'), reicon('chevronDown', 'chevron-ind'));

const menuStage = makeNode('div', undefined, 'cascade-stage');
menuStage.id = 'quick-menu-stage';
menuStage.hidden = true;
const menuParent = makeNode('ul', undefined, 'menu-panel menu-parent');
menuParent.id = 'quick-menu-parent';
menuParent.setAttribute('role', 'menu');
menuParent.setAttribute('aria-label', '筛选维度');
const menuSub = makeNode('ul', undefined, 'menu-panel menu-sub');
menuSub.id = 'quick-menu-sub';
menuSub.setAttribute('role', 'menu');
menuSub.setAttribute('aria-label', '筛选项');
menuSub.hidden = true;
menuStage.append(menuParent, menuSub);
menuWrap.append(menuBtn, menuStage);

left.append(brand, primaryNav, menuWrap);
const rightSlot = makeNode('div', undefined, 'topbar-right');
rightSlot.id = 'topbar-actions';
inner.append(left, rightSlot);
topbar.append(inner);

const skip = document.querySelector('.skip');
if (skip) {
  skip.after(topbar);
  skip.addEventListener('click', ev => {
    const target = document.getElementById(skip.hash.slice(1));
    if (target) {
      ev.preventDefault();
      target.focus();
    }
  });
} else {
  document.body.prepend(topbar);
}

const pageH1 = document.querySelector('#page-title, h1');
if (pageH1) pageH1.textContent = VIEW_TITLES[activeKey];
document.title = '赛途 · ' + VIEW_TITLES[activeKey];

export function mountTopbarActions(...nodes) {
  rightSlot.replaceChildren(...nodes.filter(Boolean));
}

/* ---------- Shared Bootstrap & API State for Global Modals ---------- */
let sharedToken = '', sharedProvider = null, sharedPresets = { topics: [], provinces: [] }, sharedPrefs = null, sharedCustomSources = [];
const prefListeners = new Set(), modelListeners = new Set();

async function navApi(path, body) {
  const opts = body === undefined ? {} : {
    method: 'POST',
    headers: { 'Content-Type': 'application/json', 'X-Contest-Token': sharedToken },
    body: JSON.stringify(body)
  };
  const res = await fetch(path, opts);
  const data = await res.json();
  if (!res.ok) {
    if (res.status === 403) sharedToken = '';
    throw new Error(data.error?.message || '请求失败');
  }
  return data;
}

async function ensureBootstrap() {
  if (!sharedToken || !sharedProvider) {
    const b = await navApi('/api/bootstrap');
    sharedToken = b.token || '';
    sharedProvider = b.provider || null;
    sharedPresets = b.presets || sharedPresets;
    sharedCustomSources = b.custom_sources || [];
  }
  if (!sharedPrefs) {
    const p = await navApi('/api/preferences');
    sharedPrefs = p.preferences || {};
  }
}

/* ---------- 1. Single-Purpose Global Model Modal (模型接入) ---------- */
export function createGlobalModelControl(onUpdated) {
  if (onUpdated) modelListeners.add(onUpdated);
  const btn = makeNode('button', undefined, 'nav-link');
  btn.type = 'button';
  btn.id = 'global-model-btn';
  const lbl = makeNode('span', '模型接入');
  lbl.id = 'global-model-label';
  btn.append(reicon('settings'), lbl);

  function formatProviderLabel(p) {
    if (!p || p.kind === 'cli') return '模型接入';
    if (p.kind === 'rules') return '免模型';
    if (p.kind === 'local') return 'Ollama · ' + p.model;
    return (p.preset_name || p.base) + ' · ' + p.model;
  }

  let dlg = document.getElementById('global-model-dlg');
  let detectTimer = 0, detectSeq = 0;

  if (!dlg) {
    dlg = makeNode('dialog', undefined, 'compact-dlg');
    dlg.id = 'global-model-dlg';
    dlg.setAttribute('aria-labelledby', 'gm-title');

    const head = makeNode('div', undefined, 'dialog-head');
    const title = makeNode('h2', '模型接入', 'section-title');
    title.id = 'gm-title';
    const closeBtn = makeNode('button', undefined, 'icon-close');
    closeBtn.type = 'button';
    closeBtn.id = 'close-model-dlg';
    closeBtn.setAttribute('aria-label', '关闭');
    closeBtn.append(reicon('close'));
    closeBtn.onclick = () => dlg.close();
    head.append(title, closeBtn);

    const form = makeNode('form');
    form.id = 'gm-form';
    const seg = makeNode('fieldset', undefined, 'seg');
    for (const [v, t] of [['key', 'API 密钥'], ['local', '本机 Ollama'], ['custom', '自定义接口'], ['rules', '免模型']]) {
      const l = makeNode('label');
      const r = document.createElement('input');
      r.type = 'radio'; r.name = 'gm-kind'; r.value = v;
      if (v === 'key') r.checked = true;
      l.append(r, t);
      seg.append(l);
    }

    const keyBox = makeNode('div', undefined, 'field-stack');
    const keyIn = document.createElement('input');
    keyIn.id = 'gm-key';
    keyIn.type = 'password'; keyIn.placeholder = 'API Key'; keyIn.autocomplete = 'off';
    const keyLbl = makeNode('label', 'API Key', 'form-field'); keyLbl.append(keyIn);
    const status = makeNode('p', '', 'status-note');
    const two = makeNode('div', undefined, 'two');
    const presetSel = document.createElement('select');
    presetSel.id = 'gm-preset';
    presetSel.setAttribute('aria-label', '服务商');
    presetSel.append(new Option('自动识别', ''));
    const modelSel = document.createElement('select');
    modelSel.id = 'gm-model-select';
    modelSel.setAttribute('aria-label', '常用模型');
    const l1 = makeNode('label', '服务商', 'form-field'); l1.append(presetSel);
    const l2 = makeNode('label', '常用模型', 'form-field'); l2.append(modelSel);
    two.append(l1, l2);
    const manualIn = document.createElement('input'); manualIn.placeholder = '模型 ID';
    const manualLbl = makeNode('label', '模型 ID', 'form-field'); manualLbl.hidden = true; manualLbl.append(manualIn);
    const consoleLink = makeNode('a', undefined, 'ext-link');
    consoleLink.target = '_blank'; consoleLink.rel = 'noopener noreferrer'; consoleLink.hidden = true;
    const consoleTxt = makeNode('span', '控制台');
    consoleLink.append(consoleTxt, reicon('arrowUpRight'));
    keyBox.append(keyLbl, status, two, manualLbl, consoleLink);

    const endBox = makeNode('div', undefined, 'field-stack'); endBox.hidden = true;
    const baseIn = document.createElement('input'); baseIn.type = 'url'; baseIn.placeholder = 'https://…/v1';
    const mNameIn = document.createElement('input'); mNameIn.placeholder = '模型名称';
    mNameIn.setAttribute('list', 'gm-custom-models');
    const customList = document.createElement('datalist'); customList.id = 'gm-custom-models';
    const cKeyIn = document.createElement('input'); cKeyIn.type = 'password'; cKeyIn.placeholder = 'API Key';
    const bl = makeNode('label', '接口地址', 'form-field'); bl.append(baseIn);
    const ml = makeNode('label', '模型名称', 'form-field'); ml.append(mNameIn, customList);
    const cl = makeNode('label', 'API Key', 'form-field'); cl.append(cKeyIn);
    endBox.append(bl, ml, cl);

    const acts = makeNode('div', undefined, 'dialog-actions');
    const save = makeNode('button', '保存配置', 'btn-primary'); save.type = 'submit';
    acts.append(save);
    form.append(seg, keyBox, endBox, acts);
    dlg.append(head, form);
    dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
    dlg.addEventListener('close', () => closeSelectMenus());
    document.body.append(dlg);
    enhanceSelects(dlg);

    const kindOf = () => form.querySelector('input[name="gm-kind"]:checked').value;
    const presetInfo = id => (sharedProvider?.presets || []).find(p => p.id === id);

    function fillModels(models, chosen) {
      modelSel.replaceChildren();
      for (const m of models) modelSel.append(new Option(m, m));
      if (chosen && !models.includes(chosen)) modelSel.prepend(new Option(chosen, chosen));
      modelSel.append(new Option('手动输入模型 ID', '__manual'));
      modelSel.value = chosen || models[0] || '__manual';
      manualLbl.hidden = modelSel.value !== '__manual';
      syncSelectLabels(dlg);
    }

    function showMode() {
      const k = kindOf();
      const same = sharedProvider && ((k === 'custom' && sharedProvider.kind === 'api' && !sharedProvider.preset) || (k === 'local' && sharedProvider.kind === 'local'));
      keyBox.hidden = k !== 'key';
      endBox.hidden = k !== 'custom' && k !== 'local';
      cl.hidden = k !== 'custom';
      if (k === 'custom' || k === 'local') {
        baseIn.value = same ? sharedProvider.base : k === 'local' ? 'http://localhost:11434/v1' : '';
        mNameIn.value = same ? sharedProvider.model : '';
      }
      const info = presetInfo(presetSel.value);
      consoleLink.hidden = k !== 'key' || !info;
      if (info) {
        consoleLink.href = info.console;
        consoleTxt.textContent = info.name + ' 控制台';
      }
    }

    dlg._populate = () => {
      if (!sharedProvider) return;
      if (presetSel.options.length <= 1) {
        for (const p of sharedProvider.presets || []) presetSel.append(new Option(p.name, p.id));
      }
      const rawKind = sharedProvider.kind === 'api' ? (sharedProvider.preset ? 'key' : 'custom') : sharedProvider.kind;
      const k = (rawKind === 'cli' || !form.querySelector(`input[name="gm-kind"][value="${rawKind}"]`)) ? 'key' : rawKind;
      form.querySelector(`input[name="gm-kind"][value="${k}"]`).checked = true;
      presetSel.value = sharedProvider.preset || '';
      const defP = presetInfo(sharedProvider.preset) || presetInfo('deepseek') || (sharedProvider.presets || [])[0];
      const liveCached = (sharedProvider.preset && Array.isArray(sharedProvider.cached_models) && sharedProvider.cached_models.length)
        ? sharedProvider.cached_models
        : null;
      const fallbackModels = sharedProvider.preset ? (presetInfo(sharedProvider.preset)?.models || []) : (defP ? defP.models : []);
      fillModels(liveCached || fallbackModels, sharedProvider.preset ? sharedProvider.model : '');
      keyIn.value = '';
      keyIn.placeholder = sharedProvider.has_key && sharedProvider.preset ? '已保存密钥（留空沿用）' : 'API Key';
      cKeyIn.value = '';
      cKeyIn.placeholder = (sharedProvider.has_key && !sharedProvider.preset && sharedProvider.kind === 'api') ? '已保存密钥（留空沿用）' : 'API Key';
      status.textContent = sharedProvider.preset ? (sharedProvider.preset_name + ' · ' + sharedProvider.model) : '';
      showMode();
      syncSelectLabels(dlg);
      // Automatically sync live /models from account API when modal opens with a saved key
      if (k === 'key' && sharedProvider.has_key && sharedProvider.preset) {
        detect(true);
      } else if ((k === 'local' || k === 'custom') && baseIn.value.trim()) {
        detectCustomEndpoint();
      }
    };

    async function detectCustomEndpoint() {
      const base = baseIn.value.trim(), key = cKeyIn.value.trim();
      if (!base) return;
      try {
        await ensureBootstrap();
        const r = await navApi('/api/provider/detect', { base, key });
        customList.replaceChildren(...(r.models || []).map(m => new Option(m, m)));
        if (!mNameIn.value.trim() && r.recommended) mNameIn.value = r.recommended;
      } catch {}
    }

    async function detect(preserveCurrent = false) {
      const key = keyIn.value.trim(), preset = presetSel.value;
      if (key.length < 8 && !(preset && sharedProvider?.has_key && sharedProvider.preset === preset)) return;
      const my = ++detectSeq;
      if (!preserveCurrent) status.textContent = '正在同步可用模型列表…';
      try {
        await ensureBootstrap();
        const r = await navApi('/api/provider/detect', { key, preset });
        if (my !== detectSeq) return;
        presetSel.value = r.preset;
        const keepModel = preserveCurrent && sharedProvider?.preset === r.preset && sharedProvider?.model
          ? sharedProvider.model
          : r.recommended;
        fillModels(r.models, keepModel);
        if (sharedProvider && sharedProvider.preset === r.preset && !key) {
          sharedProvider.cached_models = r.models;
        }
        status.className = r.verified ? 'status-note ok' : 'status-note';
        status.textContent = r.verified ? `${r.name} · 已同步 ${r.models.length} 个可用模型` : r.message;
        showMode();
        syncSelectLabels(dlg);
      } catch (e) { if (my === detectSeq && !preserveCurrent) status.textContent = e.message; }
    }

    form.querySelectorAll('input[name="gm-kind"]').forEach(r => {
      r.onchange = () => {
        showMode();
        if (kindOf() === 'local') detectCustomEndpoint();
      };
    });
    keyIn.addEventListener('input', () => { clearTimeout(detectTimer); detectTimer = setTimeout(() => detect(false), 450); });
    baseIn.addEventListener('change', detectCustomEndpoint);
    cKeyIn.addEventListener('change', detectCustomEndpoint);
    presetSel.onchange = () => {
      const info = presetInfo(presetSel.value);
      if (info) fillModels(info.models, info.models[0]);
      showMode();
      if (keyIn.value.trim() || sharedProvider?.has_key) detect();
    };
    modelSel.onchange = () => { manualLbl.hidden = modelSel.value !== '__manual'; };

    form.onsubmit = async e => {
      e.preventDefault();
      const k = kindOf(); let body;
      if (k === 'key') {
        if (!presetSel.value) await detect();
        const m = modelSel.value === '__manual' ? manualIn.value.trim() : modelSel.value;
        body = { kind: 'api', preset: presetSel.value, model: m, key: keyIn.value.trim() };
      } else if (k === 'custom') body = { kind: 'api', base: baseIn.value, model: mNameIn.value, key: cKeyIn.value };
      else if (k === 'local') body = { kind: 'local', base: baseIn.value, model: mNameIn.value, key: '' };
      else body = { kind: k };
      try {
        await ensureBootstrap();
        sharedProvider = await navApi('/api/provider', body);
        document.querySelectorAll('#global-model-label').forEach(n => { n.textContent = formatProviderLabel(sharedProvider); });
        dlg.close();
        for (const fn of modelListeners) fn(sharedProvider);
      } catch (err) {
        status.className = 'status-note';
        status.textContent = err.message;
      }
    };
  }

  btn.onclick = async () => {
    closeQuickMenu();
    await ensureBootstrap().catch(() => {});
    dlg._populate?.();
    dlg.showModal();
  };

  ensureBootstrap().then(() => {
    lbl.textContent = formatProviderLabel(sharedProvider);
  }).catch(() => {});

  return btn;
}

export function openGlobalModelModal() {
  document.getElementById('global-model-btn')?.click();
}

/* ---------- 2. Single-Purpose Global Preferences Modal (参赛偏好 — Replaces 我的画像) ---------- */
const IDENTITY_NAMES = { undergrad: '本专科', grad: '研究生', developer: '开发者' };
const QUALITY_NAMES = { trusted: '白名单与大厂', whitelist: '仅白名单' };
const FORMAT_NAMES = { online: '仅线上', offline: '线下' };
const FALLBACK_TOPICS = ['人工智能', '软件开发', '算法竞赛', '数据挖掘', '数学建模', '电子设计', '机器人', '网络安全', '创新创业', '数字创意', '学术科技', '金融科技'];

export function formatPrefSummaryText(p = {}) {
  const parts = [];
  if (QUALITY_NAMES[p.quality_tier]) parts.push(QUALITY_NAMES[p.quality_tier]);
  if (IDENTITY_NAMES[p.identity]) parts.push(IDENTITY_NAMES[p.identity]);
  if (p.province) parts.push(p.province);
  if (FORMAT_NAMES[p.participation_format]) parts.push(FORMAT_NAMES[p.participation_format]);
  if (p.topics?.length) parts.push(p.topics.length + ' 个方向');
  return parts.length ? parts.join(' · ') : '参赛偏好';
}

export function updateSharedPreferencesState(prefs) {
  sharedPrefs = prefs || {};
  const txt = formatPrefSummaryText(sharedPrefs);
  document.querySelectorAll('#pref-summary').forEach(n => { n.textContent = txt; });
}

export function createGlobalPreferencesControl(onSaved) {
  if (onSaved) prefListeners.add(onSaved);
  const btn = makeNode('button', undefined, 'nav-link');
  btn.type = 'button';
  btn.id = 'open-prefs';
  const lbl = makeNode('span', '参赛偏好');
  lbl.id = 'pref-summary';
  btn.append(reicon('sliders'), lbl);

  let dlg = document.getElementById('global-prefs-dlg');
  if (!dlg) {
    dlg = makeNode('dialog');
    dlg.id = 'global-prefs-dlg';
    dlg.setAttribute('aria-labelledby', 'gp-title');

    dlg.innerHTML = `
      <div class="dialog-head">
        <h2 id="gp-title" class="section-title">参赛偏好</h2>
        <button type="button" class="icon-close" id="close-prefs" aria-label="关闭"></button>
      </div>
      <form id="pref-form" class="settings-rows">
        <div class="setting-row">
          <span class="setting-label">参赛身份</span>
          <div class="setting-ctrl">
            <div class="seg-inline" id="identity-seg" role="radiogroup" aria-label="参赛身份">
              <button type="button" class="seg-btn" data-identity="any" aria-checked="true" role="radio">不限</button>
              <button type="button" class="seg-btn" data-identity="undergrad" aria-checked="false" role="radio">本专科生</button>
              <button type="button" class="seg-btn" data-identity="grad" aria-checked="false" role="radio">硕博研究生</button>
              <button type="button" class="seg-btn" data-identity="developer" aria-checked="false" role="radio">社会开发者</button>
            </div>
          </div>
        </div>
        <div class="setting-row">
          <span class="setting-label">赛事等级</span>
          <div class="setting-ctrl">
            <div class="seg-inline three" id="quality-seg" role="radiogroup" aria-label="赛事等级">
              <button type="button" class="seg-btn" data-quality="any" aria-checked="true" role="radio">不限等级</button>
              <button type="button" class="seg-btn" data-quality="trusted" aria-checked="false" role="radio">白名单与大厂</button>
              <button type="button" class="seg-btn" data-quality="whitelist" aria-checked="false" role="radio">仅教育部白名单</button>
            </div>
          </div>
        </div>
        <div class="setting-row">
          <span class="setting-label">组队与到场</span>
          <div class="setting-ctrl two">
            <select id="pref-team" aria-label="组队方式">
              <option value="any">个人或组队均可</option>
              <option value="solo_only">仅单人参赛</option>
              <option value="cross_school">需跨校组队</option>
            </select>
            <select id="format" aria-label="到场方式">
              <option value="any">线上线下均可</option>
              <option value="online">仅全程线上</option>
              <option value="offline">偏好线下活动</option>
            </select>
          </div>
        </div>
        <div class="setting-row">
          <span class="setting-label">所在省校</span>
          <div class="setting-ctrl two">
            <select id="pref-province" aria-label="所在省市"><option value="">不限省市</option></select>
            <input id="pref-school" maxlength="50" placeholder="高校名称" aria-label="所在高校">
          </div>
        </div>
        <div class="setting-row align-top">
          <span class="setting-label">关注方向</span>
          <div class="setting-ctrl stack-md">
            <div id="topic-chips" class="chip-picker"></div>
            <input id="topics" placeholder="自定义方向" aria-label="自定义方向">
          </div>
        </div>
        <div class="setting-row align-top">
          <span class="setting-label">交付形态</span>
          <div class="setting-ctrl">
            <div id="deliverable-chips" class="chip-picker">
              <button type="button" class="pick-chip" data-deliv="software" aria-pressed="false">软件应用</button>
              <button type="button" class="pick-chip" data-deliv="algorithm" aria-pressed="false">算法模型</button>
              <button type="button" class="pick-chip" data-deliv="hardware" aria-pressed="false">智能硬件</button>
              <button type="button" class="pick-chip" data-deliv="paper_plan" aria-pressed="false">论文方案</button>
            </div>
          </div>
        </div>
        <div class="setting-row">
          <span class="setting-label">代码与排雷</span>
          <div class="setting-ctrl two">
            <select id="pref-reuse" aria-label="代码复用与开源偏好">
              <option value="any">代码与开源不限</option>
              <option value="allow_existing">复用既有项目</option>
              <option value="keep_closed">不接受强制开源</option>
            </select>
            <input id="pref-blocked" placeholder="排除词" aria-label="排除词">
          </div>
        </div>
        <div class="setting-row">
          <span class="setting-label">全网检索</span>
          <div class="setting-ctrl">
            <label class="toggle-line">
              <input type="checkbox" id="pref-active-search" class="toggle-input" checked>
              <span class="toggle-track" aria-hidden="true"></span>
              <span class="toggle-text">启用搜索引擎补充检索</span>
            </label>
          </div>
        </div>
        <details class="fold-row" id="campus-feed-fold">
          <summary id="campus-feed-sum"></summary>
          <div class="field-stack">
            <div class="campus-row">
              <input id="campus-name" maxlength="60" placeholder="来源名称（如教务处）">
              <input id="campus-url" type="url" placeholder="https://…（公开通知列表网址）">
              <button type="button" class="btn sm" id="campus-add">添加</button>
            </div>
            <p id="campus-err" class="err"></p>
            <ul id="campus-list" class="campus-list"></ul>
          </div>
        </details>
        <div class="dialog-actions">
          <button type="button" class="btn-quiet intent-ctrl" id="reset-prefs">恢复默认</button>
          <button type="submit" class="btn-primary">保存偏好</button>
        </div>
      </form>
    `;

    dlg.querySelector('#close-prefs').append(reicon('close'));
    dlg.querySelector('#close-prefs').onclick = () => dlg.close();
    const campusSum = dlg.querySelector('#campus-feed-sum');
    campusSum.append(reicon('chevronRight'), makeNode('span', '自定义关注通知源（如本校教务处）'));

    function renderCampusFeeds() {
      const ul = dlg.querySelector('#campus-list');
      ul.replaceChildren();
      for (const s of (sharedCustomSources || [])) {
        const li = makeNode('li');
        li.append(makeNode('span', `${s.title} · ${s.url}`, 'muted'));
        const rm = makeNode('button', '移除', 'btn-quiet');
        rm.type = 'button';
        rm.onclick = async () => {
          try {
            await ensureBootstrap();
            const res = await navApi('/api/discovery/sources/remove', { id: s.id });
            sharedCustomSources = res.custom_sources || [];
            renderCampusFeeds();
          } catch {}
        };
        li.append(rm);
        ul.append(li);
      }
    }

    dlg.querySelector('#campus-add').onclick = async () => {
      const nameIn = dlg.querySelector('#campus-name'), urlIn = dlg.querySelector('#campus-url'), errEl = dlg.querySelector('#campus-err');
      errEl.textContent = '';
      const title = nameIn.value.trim() || '自定义竞赛源', url = urlIn.value.trim();
      if (!url) { urlIn.focus(); return; }
      try {
        await ensureBootstrap();
        const res = await navApi('/api/discovery/sources', { title, url, hours: 12, enabled: true });
        sharedCustomSources = res.custom_sources || [];
        nameIn.value = ''; urlIn.value = '';
        renderCampusFeeds();
      } catch (err) {
        errEl.textContent = err.message;
      }
    };
    dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
    dlg.addEventListener('close', () => closeSelectMenus());
    document.body.append(dlg);
    bindInteractiveRegion(dlg.querySelector('#pref-form'));

    for (const b of dlg.querySelectorAll('#identity-seg .seg-btn')) {
      b.onclick = () => {
        dlg.querySelectorAll('#identity-seg .seg-btn').forEach(x => x.setAttribute('aria-checked', String(x === b)));
      };
    }
    for (const b of dlg.querySelectorAll('#quality-seg .seg-btn')) {
      b.onclick = () => {
        dlg.querySelectorAll('#quality-seg .seg-btn').forEach(x => x.setAttribute('aria-checked', String(x === b)));
      };
    }
    for (const b of dlg.querySelectorAll('#deliverable-chips .pick-chip')) {
      b.onclick = () => b.setAttribute('aria-pressed', String(b.getAttribute('aria-pressed') !== 'true'));
    }

    function ensureChipAndProvinceOptions() {
      const provSel = dlg.querySelector('#pref-province');
      if (provSel.options.length <= 1) {
        for (const p of (sharedPresets.provinces || [])) provSel.append(new Option(p, p));
      }
      const chipBox = dlg.querySelector('#topic-chips');
      if (!chipBox.children.length) {
        const list = (sharedPresets.topics && sharedPresets.topics.length) ? sharedPresets.topics : FALLBACK_TOPICS;
        for (const t of list) {
          const b = makeNode('button', t, 'pick-chip');
          b.type = 'button';
          b.dataset.topic = t;
          b.setAttribute('aria-pressed', 'false');
          b.onclick = () => b.setAttribute('aria-pressed', String(b.getAttribute('aria-pressed') !== 'true'));
          chipBox.append(b);
        }
      }
      enhanceSelects(dlg);
    }

    dlg._fill = (p = {}) => {
      ensureChipAndProvinceOptions();
      const topicList = (sharedPresets.topics && sharedPresets.topics.length) ? sharedPresets.topics : FALLBACK_TOPICS;
      const presetSet = new Set(topicList);
      const topics = p.topics || [];
      dlg.querySelectorAll('#topic-chips .pick-chip').forEach(b => {
        b.setAttribute('aria-pressed', String(topics.includes(b.dataset.topic)));
      });
      dlg.querySelector('#topics').value = topics.filter(t => !presetSet.has(t)).join('、');
      dlg.querySelector('#format').value = p.participation_format || 'any';
      const idVal = p.identity || 'any';
      dlg.querySelectorAll('#identity-seg .seg-btn').forEach(b => b.setAttribute('aria-checked', String(b.dataset.identity === idVal)));
      const qVal = p.quality_tier || 'any';
      dlg.querySelectorAll('#quality-seg .seg-btn').forEach(b => b.setAttribute('aria-checked', String(b.dataset.quality === qVal)));
      dlg.querySelector('#pref-team').value = p.team_mode || 'any';
      dlg.querySelector('#pref-reuse').value = p.reuse_preference || 'any';
      dlg.querySelector('#pref-province').value = p.province || '';
      dlg.querySelector('#pref-school').value = p.school || '';
      dlg.querySelector('#pref-blocked').value = (p.blocked_keywords || []).join('、');
      dlg.querySelector('#pref-active-search').checked = p.active_search !== false;
      const delivs = new Set(p.deliverables || []);
      dlg.querySelectorAll('#deliverable-chips .pick-chip').forEach(b => {
        b.setAttribute('aria-pressed', String(delivs.has(b.dataset.deliv)));
      });
      renderCampusFeeds();
      syncSelectLabels(dlg);
    };

    dlg._collect = () => {
      const picked = [...dlg.querySelectorAll('#topic-chips .pick-chip[aria-pressed=true]')].map(b => b.dataset.topic);
      const extra = dlg.querySelector('#topics').value.split(/[,，、]+/).map(x => x.trim()).filter(Boolean);
      const topics = [...new Set([...picked, ...extra])].slice(0, 12);
      const deliverables = [...dlg.querySelectorAll('#deliverable-chips .pick-chip[aria-pressed=true]')].map(b => b.dataset.deliv);
      const blocked_keywords = dlg.querySelector('#pref-blocked').value.split(/[,，、\s]+/).map(x => x.trim()).filter(Boolean).slice(0, 15);
      return {
        topics,
        participation_format: dlg.querySelector('#format').value,
        identity: dlg.querySelector('#identity-seg .seg-btn[aria-checked=true]')?.dataset.identity || 'any',
        quality_tier: dlg.querySelector('#quality-seg .seg-btn[aria-checked=true]')?.dataset.quality || 'any',
        team_mode: dlg.querySelector('#pref-team').value,
        deliverables,
        reuse_preference: dlg.querySelector('#pref-reuse').value,
        province: dlg.querySelector('#pref-province').value,
        school: dlg.querySelector('#pref-school').value.trim(),
        blocked_keywords,
        active_search: dlg.querySelector('#pref-active-search').checked
      };
    };

    dlg.querySelector('#reset-prefs').onclick = () => {
      dlg._fill({ topics: [], participation_format: 'any', identity: 'any', quality_tier: 'any', team_mode: 'any', deliverables: [], reuse_preference: 'any', province: '', school: '', blocked_keywords: [], active_search: true });
    };

    dlg.querySelector('#pref-form').onsubmit = async e => {
      e.preventDefault();
      const payload = dlg._collect();
      try {
        await ensureBootstrap();
        const res = await navApi('/api/preferences', payload);
        updateSharedPreferencesState(res.preferences || payload);
        dlg.close();
        for (const fn of prefListeners) fn(sharedPrefs);
      } catch {}
    };
  }

  btn.onclick = async () => {
    closeQuickMenu();
    await ensureBootstrap().catch(() => {});
    dlg._fill?.(sharedPrefs || {});
    dlg.showModal();
  };

  ensureBootstrap().then(() => {
    updateSharedPreferencesState(sharedPrefs || {});
  }).catch(() => {});

  return btn;
}

export function openGlobalPreferencesModal() {
  document.getElementById('open-prefs')?.click();
}

/* ---------- Safe-Triangle Multi-Level Menu Controller ---------- */
const OPEN_DELAY_MS = 140;
const CLOSE_DELAY_MS = 220;
const TRIANGLE_HOLD_MS = 360;

let openTimer = 0, closeTimer = 0, triangleTimer = 0;
let activeSubKey = '', pendingSubKey = '';
let prevMouse = null, currMouse = null, activeAnchor = null;
let customGroupsProvider = null;

export function setQuickMenuGroups(fn) {
  customGroupsProvider = fn;
  menuWrap.hidden = !fn;
}

function getGroups() {
  return customGroupsProvider ? customGroupsProvider() : [];
}

function clearMenuTimers() {
  clearTimeout(openTimer); openTimer = 0;
  clearTimeout(closeTimer); closeTimer = 0;
  clearTimeout(triangleTimer); triangleTimer = 0;
  pendingSubKey = '';
}

function crossSign(p1, p2, p3) {
  return (p1.x - p3.x) * (p2.y - p3.y) - (p2.x - p3.x) * (p1.y - p3.y);
}

function pointInTriangle(pt, v1, v2, v3) {
  const d1 = crossSign(pt, v1, v2);
  const d2 = crossSign(pt, v2, v3);
  const d3 = crossSign(pt, v3, v1);
  const hasNeg = (d1 < 0) || (d2 < 0) || (d3 < 0);
  const hasPos = (d1 > 0) || (d2 > 0) || (d3 > 0);
  return !(hasNeg && hasPos);
}

function isInsideSubmenuSafeTriangle(pt) {
  if (menuSub.hidden || !activeSubKey) return false;
  const subRect = menuSub.getBoundingClientRect();
  const parRect = menuParent.getBoundingClientRect();
  if (subRect.width === 0 || subRect.height === 0) return false;
  if (pt.x >= parRect.right - 4 && pt.y >= Math.min(subRect.top, parRect.top) - 8 && pt.y <= Math.max(subRect.bottom, parRect.bottom) + 8) {
    return true;
  }
  const topCorner = { x: subRect.left, y: Math.min(subRect.top, parRect.top) - 12 };
  const bottomCorner = { x: subRect.left, y: Math.max(subRect.bottom, parRect.bottom) + 12 };
  if (prevMouse && pt.x > prevMouse.x && pointInTriangle(pt, prevMouse, topCorner, bottomCorner)) return true;
  if (activeAnchor && pt.x > activeAnchor.x + 2 && pointInTriangle(pt, activeAnchor, topCorner, bottomCorner)) return true;
  return false;
}

function onCursorSample(x, y) {
  const next = { x, y };
  if (!currMouse) { prevMouse = next; currMouse = next; }
  else if (Math.hypot(next.x - currMouse.x, next.y - currMouse.y) >= 2) { prevMouse = currMouse; currMouse = next; }
  if (menuStage.hidden) return;
  const activeBtn = menuParent.querySelector('.menu-item.is-active');
  if (activeBtn) {
    const r = activeBtn.getBoundingClientRect();
    if (next.x >= r.left && next.x <= r.right && next.y >= r.top && next.y <= r.bottom) activeAnchor = next;
  }
  if (!menuSub.hidden) {
    const sr = menuSub.getBoundingClientRect(), pr = menuParent.getBoundingClientRect();
    if (next.x >= pr.right - 2 && next.x <= sr.right && next.y >= sr.top - 8 && next.y <= sr.bottom + 8) {
      clearTimeout(triangleTimer); triangleTimer = 0;
      clearTimeout(openTimer); openTimer = 0;
      pendingSubKey = '';
      return;
    }
  }
  if (pendingSubKey && pendingSubKey !== activeSubKey) {
    clearTimeout(triangleTimer);
    if (isInsideSubmenuSafeTriangle(next)) {
      triangleTimer = setTimeout(() => { const k = pendingSubKey; pendingSubKey = ''; renderSubmenu(k); }, TRIANGLE_HOLD_MS);
    } else {
      const k = pendingSubKey; pendingSubKey = '';
      clearTimeout(openTimer);
      openTimer = setTimeout(() => renderSubmenu(k), OPEN_DELAY_MS);
    }
  }
}

document.addEventListener('pointermove', e => onCursorSample(e.clientX, e.clientY), { capture: true, passive: true });
document.addEventListener('mousemove', e => onCursorSample(e.clientX, e.clientY), { capture: true, passive: true });

function renderSubmenu(key) {
  const group = getGroups().find(g => g.key === key);
  if (!group) return;
  activeSubKey = key;
  pendingSubKey = '';
  for (const btn of menuParent.querySelectorAll('.menu-item')) {
    const isAct = btn.dataset.subkey === key;
    btn.classList.toggle('is-active', isAct);
    if (isAct) {
      const r = btn.getBoundingClientRect();
      if (r.width > 0) {
        activeAnchor = (currMouse && currMouse.x >= r.left && currMouse.x <= r.right && currMouse.y >= r.top && currMouse.y <= r.bottom)
          ? currMouse : { x: r.left + r.width * 0.4, y: (r.top + r.bottom) * 0.5 };
      }
    }
  }
  menuSub.replaceChildren();
  for (const item of group.items) {
    const li = makeNode('li'); li.setAttribute('role', 'none');
    const btn = makeNode('button', undefined, 'menu-item');
    btn.type = 'button';
    btn.setAttribute('role', 'menuitemcheckbox');
    btn.setAttribute('aria-checked', String(Boolean(item.checked)));
    const main = makeNode('span', undefined, 'menu-item-main');
    main.append(makeNode('span', item.label, 'menu-item-label'));
    btn.append(main, reicon('check', 'check-mark'));
    btn.onclick = () => { closeQuickMenu(); item.run(); };
    li.append(btn);
    menuSub.append(li);
  }
  menuSub.hidden = false;
}

function buildParentMenu() {
  menuParent.replaceChildren();
  const groups = getGroups();
  for (const g of groups) {
    const li = makeNode('li'); li.setAttribute('role', 'none');
    const btn = makeNode('button', undefined, 'menu-item');
    btn.type = 'button';
    btn.dataset.subkey = g.key;
    btn.setAttribute('role', 'menuitem');
    btn.setAttribute('aria-haspopup', 'true');
    const main = makeNode('span', undefined, 'menu-item-main');
    main.append(makeNode('span', g.label, 'menu-item-label'));
    btn.append(main, reicon('chevronRight', 'menu-item-meta'));
    btn.addEventListener('mouseenter', e => {
      clearTimeout(closeTimer);
      clearTimeout(triangleTimer);
      const curr = { x: e.clientX, y: e.clientY };
      if (activeSubKey && activeSubKey !== g.key && isInsideSubmenuSafeTriangle(curr)) {
        pendingSubKey = g.key;
        triangleTimer = setTimeout(() => { pendingSubKey = ''; renderSubmenu(g.key); }, TRIANGLE_HOLD_MS);
        return;
      }
      pendingSubKey = '';
      clearTimeout(openTimer);
      openTimer = setTimeout(() => renderSubmenu(g.key), OPEN_DELAY_MS);
    });
    btn.addEventListener('focus', () => renderSubmenu(g.key));
    btn.onclick = () => renderSubmenu(g.key);
    li.append(btn);
    menuParent.append(li);
  }
}

export function closeQuickMenu() {
  clearMenuTimers();
  activeSubKey = '';
  activeAnchor = null;
  menuSub.hidden = true;
  menuStage.hidden = true;
  menuBtn.setAttribute('aria-expanded', 'false');
}

let openedAt = 0;
function openQuickMenu(immediate = false) {
  const groups = getGroups();
  if (!groups.length) return;
  clearTimeout(closeTimer);
  clearTimeout(openTimer);
  const show = () => {
    const latest = getGroups();
    buildParentMenu();
    if (menuStage.hidden) openedAt = Date.now();
    menuStage.hidden = false;
    menuBtn.setAttribute('aria-expanded', 'true');
    renderSubmenu(activeSubKey && latest.some(g => g.key === activeSubKey) ? activeSubKey : latest[0]?.key);
  };
  if (immediate || !menuStage.hidden) show();
  else openTimer = setTimeout(show, OPEN_DELAY_MS);
}

menuWrap.addEventListener('mouseenter', () => openQuickMenu(false));
menuWrap.addEventListener('mouseleave', () => {
  clearTimeout(openTimer);
  clearTimeout(triangleTimer);
  clearTimeout(closeTimer);
  closeTimer = setTimeout(closeQuickMenu, CLOSE_DELAY_MS);
});
menuSub.addEventListener('mouseenter', () => {
  clearTimeout(closeTimer);
  clearTimeout(triangleTimer);
  clearTimeout(openTimer);
});
menuBtn.addEventListener('click', e => {
  e.stopPropagation();
  if (menuStage.hidden) openQuickMenu(true);
  else if (Date.now() - openedAt > 450) closeQuickMenu();
});
document.addEventListener('keydown', e => {
  if (e.key === 'Escape' && !menuStage.hidden) closeQuickMenu();
});
document.addEventListener('click', e => {
  if (!menuStage.hidden && !menuWrap.contains(e.target)) closeQuickMenu();
});
