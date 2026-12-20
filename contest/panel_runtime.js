(() => {
  'use strict';
  let session = '';
  async function call(op, body) {
    const headers = {'Content-Type':'application/json'};
    if (session) headers.Authorization = 'Bearer ' + session;
    let response, data;
    try {
      response = await fetch('/api/' + op, {method:'POST', headers, body:JSON.stringify(body),
        credentials:'omit', redirect:'error', signal:AbortSignal.timeout(15000)});
      data = await response.json();
    } catch {
      throw new Error('连接中断，请先查询确认操作结果。');
    }
    if (!response.ok) throw Object.assign(new Error(data.error || '服务暂不可用'), { status:response.status });
    if (op === 'login') session = data.token;
    if (op === 'logout') session = '';
    return data;
  }
  const LIMIT = 12;
  const $ = (s) => document.querySelector(s);
  const el = (tag, props, ...kids) => {
    const n = document.createElement(tag);
    if (props) for (const [k, v] of Object.entries(props)) {
      if (k === 'on') for (const [e, fn] of Object.entries(v)) n.addEventListener(e, fn);
      else if (v != null && v !== false) n[k] = v;
    }
    for (const c of kids) if (c != null) n.append(c);
    return n;
  };
  const clear = (n) => { while (n.firstChild) n.removeChild(n.firstChild); };
  const fmt = (v) => v == null ? '' : Array.isArray(v) ? v.join(', ') : typeof v === 'object' ? JSON.stringify(v) : String(v);
  const ui = { user: $('#user'), status: $('#status'), access: $('#access'), nav: $('nav'), ws: $('#workspace') };
  const S = { user: '', meta: null, entity: '', search: '', offset: 0, total: 0, qSeq: 0, mSeq: 0, busy: false, writing: false };
  const setStatus = (msg, err) => { ui.status.textContent = msg || ''; ui.status.dataset.error = err ? '1' : ''; };
  const resetSession = (msg, err) => {
    S.mSeq++; S.qSeq++; S.meta = null; S.entity = S.user = S.search = ''; S.offset = S.total = 0;
    clear(ui.user); clear(ui.nav); clear(ui.ws); renderAccess(); setStatus(msg, err);
  };
  function renderAccess() {
    clear(ui.access);
    const uIn = el('input', { type: 'text', required: true, autocomplete: 'username', placeholder: '用户名' });
    const pIn = el('input', { type: 'password', required: true, autocomplete: 'current-password', placeholder: '密码' });
    const bLogin = el('button', { type: 'submit', textContent: '登录' });
    const bReg = el('button', { type: 'button', textContent: '注册并登录', on: { click: () => submitAuth(true) } });
    const submitAuth = async (isReg) => {
      if (S.busy) return;
      const username = uIn.value.trim(), password = pIn.value;
      if (!username || !password) return setStatus('请输入用户名和密码', true);
      S.busy = bLogin.disabled = bReg.disabled = true; setStatus(isReg ? '正在注册...' : '正在登录...');
      let regOk = false;
      try {
        if (isReg) { await call('register', { username, password }); regOk = true; }
        await call('login', { username, password });
        pIn.value = ''; S.user = username; await loadMeta(false);
      } catch (e) {
        pIn.value = '';
        setStatus((regOk ? '注册成功但登录失败：' : isReg ? '注册失败：' : '登录失败：') + e.message, true);
      } finally { S.busy = bLogin.disabled = bReg.disabled = false; }
    };
    const registration = ui.access.dataset.register === 'yes';
    bReg.hidden = !registration;
    pIn.placeholder = registration ? '注册时请设置 12 至 128 位密码' : '请输入密码';
    ui.access.append(el('h1', {textContent:'登录工作区'}));
    if (!registration) ui.access.append(el('p',{textContent:'本应用由维护人员分配账号。'}));
    ui.access.append(el('form', { on: { submit: (e) => { e.preventDefault(); submitAuth(false); } } },
      el('label', { textContent: '用户名' }, uIn), el('label', { textContent: '密码' }, pIn), el('div', {}, bLogin, bReg)));
  }
  async function loadMeta(silent) {
    const seq = ++S.mSeq;
    try {
      const meta = await call('meta', {});
      if (seq !== S.mSeq) return;
      S.meta = meta;
      const list = Array.isArray(meta.entities) ? meta.entities : [];
      S.entity = list.some((x) => x.name === S.entity) ? S.entity : (list[0] ? list[0].name : '');
      clear(ui.access); renderHeader(); renderNav(); renderWorkspace();
      if (!silent) setStatus('已加载业务台');
    } catch (e) {
      if (seq !== S.mSeq) return;
      resetSession(silent ? '请先登录' : '加载元数据失败：' + e.message, !silent);
    }
  }
  function renderHeader() {
    clear(ui.user);
    const out = el('button', { type: 'button', textContent: '退出', on: { click: async () => {
      if (S.busy || S.writing) return;
      S.busy = out.disabled = true; setStatus('正在退出...');
      try { await call('logout', {}); resetSession('已退出登录'); }
      catch (e) { setStatus('退出失败：' + e.message, true); }
      finally { S.busy = out.disabled = false; }
    } } });
    ui.user.append(el('span', { textContent: (S.user ? S.user + ' · ' : '') + ((S.meta && S.meta.role) || '用户') + ' ' }), out);
  }
  function renderNav() {
    clear(ui.nav);
    for (const ent of (S.meta && S.meta.entities) || []) {
      const btn = el('button', { type: 'button', textContent: ent.name, on: { click: () => {
        if (S.entity === ent.name || S.writing || S.busy) return;
        S.entity = ent.name; S.search = ''; S.offset = 0; renderNav(); renderWorkspace();
      } } });
      if (ent.name === S.entity) btn.setAttribute('aria-current', 'page');
      ui.nav.append(btn);
    }
  }
  function openEditor(ent, row, refresh) {
    const readable = new Set((ent.columns || []).map((c) => c.name));
    const fields = (ent.fields || []).filter((f) => !f.private && readable.has(f.name));
    if (!fields.length) return setStatus('无可编辑字段');
    const prevFocus = document.activeElement;
    const dlg = document.createElement('dialog'), head = document.createElement('div');
    const title = document.createElement('h2'), cancelBtn = document.createElement('button');
    const form = document.createElement('form'), status = document.createElement('div');
    title.id = 'edit-heading'; dlg.setAttribute('aria-labelledby', title.id);
    title.textContent = `编辑${ent.name} · ${row.id}`;
    title.append(el('small',{textContent:`版本 ${row.version}`}));
    cancelBtn.type = 'button'; cancelBtn.textContent = '取消';
    status.setAttribute('role', 'status');
    head.append(title, cancelBtn); dlg.append(head, form, status);
    const touched = new Set();
    let closed = false, saved = false, dispose;
    const cleanup = () => {
      if (closed || S.writing) return;
      closed = true;
      if (typeof dispose === 'function') dispose();
      if (dlg.open) dlg.close();
      dlg.remove();
      if (prevFocus && typeof prevFocus.focus === 'function' && prevFocus.isConnected !== false) prevFocus.focus();
    };
    const state = {
      async submit(_path, data) {
        if (S.busy || S.writing || saved) { status.textContent = '系统繁忙，请稍候'; return false; }
        const patch = Object.create(null);
        for (const f of fields) {
          const k = f.name, orig = row[k], val = data[k], el = form.elements.namedItem(k);
          if (f.type === 'boolean') {
            if (orig == null) {
              if ((el && el.indeterminate) || (val === false && !touched.has(k))) continue;
              if (val != null) patch[k] = Boolean(val);
            } else if (val != null && Boolean(val) !== Boolean(orig)) patch[k] = Boolean(val);
            continue;
          }
          const origEmpty = orig == null || orig === '', valEmpty = val == null || val === '';
          if (!origEmpty && valEmpty) { status.textContent = `拒绝清空原值：${f.label || k}`; return false; }
          if ((!origEmpty || !valEmpty) && val !== orig && !(typeof orig === 'number' && Number(val) === orig)) patch[k] = val;
        }
        if (!Object.keys(patch).length) { status.textContent = '未修改任何字段'; return false; }
        S.writing = true; cancelBtn.disabled = true;
        try {
          await call('edit', { entity: ent.name, id: row.id, version: row.version, data: patch, request_id: crypto.randomUUID() });
          saved = true;
        } catch (err) {
          status.textContent = err && err.status === 409 ? '记录已更新。请保留你的修改，取消后重新查询。' : (err && err.message) || '保存失败';
          return false;
        } finally { S.writing = false; cancelBtn.disabled = false; }
        cleanup(); setStatus('已保存');
        await refresh(true);
        return true;
      }
    };
    dispose = mountSaituForm({ form, fields, state, path: ent.name, method: 'edit', status });
    form.querySelector('button[type=submit]').textContent = '保存修改';
    for (const f of fields) {
      const orig = row[f.name], el = form.elements.namedItem(f.name);
      if (!el) continue;
      if (f.type === 'boolean') {
        el.checked = orig === true; el.indeterminate = orig == null;
        el.addEventListener('change', () => { el.indeterminate = false; touched.add(f.name); });
      } else if (orig != null) {
        const str = String(orig);
        if (el.tagName === 'SELECT' && ![...el.options].some((o) => o.value === str)) el.appendChild(new Option(str, str));
        el.value = str;
      }
    }
    cancelBtn.addEventListener('click', cleanup);
    dlg.addEventListener('cancel', (e) => { e.preventDefault(); cleanup(); });
    document.body.appendChild(dlg); dlg.showModal();
    form.querySelector('input,select')?.focus();
  }

  function renderWorkspace() {
    clear(ui.ws); S.qSeq++;
    const ent = ((S.meta && S.meta.entities) || []).find((x) => x.name === S.entity);
    if (!ent) return ui.ws.append(el('p', { textContent: '暂无可用实体' }));
    const acts = new Set(ent.actions || []);
    let refresh = null;
    if (acts.has('query')) {
      const sIn = el('input', { type: 'search', value: S.search, placeholder: '搜索' + ent.name });
      sIn.setAttribute('aria-label',sIn.placeholder);
      const prev = el('button', { type: 'button', textContent: '上一页', disabled: true });
      const next = el('button', { type: 'button', textContent: '下一页', disabled: true });
      const info = el('span', { textContent: '共 0 条' });
      const thead = el('thead'), tbody = el('tbody'), cols = ent.columns || [];
      const canEdit = acts.has('edit') && ent.fields.some(f => !f.private && cols.some(c => c.name === f.name));
      const hasActions = canEdit || acts.has('change');
      const hRow = el('tr', {}, el('th', { textContent: '记录 ID' }), el('th', { textContent: '状态' }), el('th', { textContent: '版本' }),
        ...ent.parents.map(p => el('th',{textContent:p.name})),
        ...cols.map((c) => el('th', { textContent: c.label || c.name })), hasActions ? el('th', { textContent: '操作' }) : null);
      thead.append(hRow);
      const runQuery = async (afterWrite) => {
        const seq = ++S.qSeq, name = ent.name;
        if (!afterWrite) setStatus('查询中...');
        try {
          const res = await call('query', { entity: name, search: S.search, limit: LIMIT, offset: S.offset });
          if (seq !== S.qSeq || S.entity !== name || !S.meta) return;
          const items = Array.isArray(res.items) ? res.items : [];
          S.total = Number(res.total) || 0; clear(tbody);
          if (!items.length) tbody.append(el('tr', {}, el('td', { colSpan: hRow.children.length, textContent: '暂无数据' })));
          for (const it of items) {
            const tr = el('tr', {}, el('td', { textContent: fmt(it.id) }), el('td', { textContent: fmt(it.state) }), el('td', { textContent: fmt(it.version) }),
              ...ent.parents.map(p => el('td',{textContent:fmt(it._links?.[p.name])})),
              ...cols.map((c) => el('td', { textContent: fmt(it[c.name]) })));
            if (hasActions) {
              const td = el('td');
              if (canEdit && ent.initial === it.state) {
                td.append(el('button',{ type:'button', textContent:'编辑', on:{ click:() => {
                  if (!S.busy && !S.writing) openEditor(ent, it, runQuery);
                } } }));
              }
              for (const t of (ent.transitions || []).filter((x) => acts.has('change') && x.source === it.state)) {
                const b = el('button', { type: 'button', textContent: t.target ? `${t.event}→${t.target}` : t.event, on: { click: async () => {
                  if (S.writing || S.busy) return;
                  S.writing = b.disabled = true; setStatus('状态更新中...');
                  try {
                    await call('change', { entity: name, id: it.id, event: t.event, version: it.version, request_id: crypto.randomUUID() });
                    setStatus('状态更新成功'); await runQuery(true);
                  } catch (e) { setStatus('状态更新失败：' + e.message, true); }
                  finally { S.writing = b.disabled = false; }
                } } });
                td.append(b);
              }
              tr.append(td);
            }
            tbody.append(tr);
          }
          const page = Math.floor(S.offset / LIMIT) + 1, pages = Math.max(1, Math.ceil(S.total / LIMIT));
          info.textContent = `第 ${page}/${pages} 页，共 ${S.total} 条`;
          prev.disabled = S.offset <= 0; next.disabled = S.offset + LIMIT >= S.total;
          if (!afterWrite) setStatus('');
        } catch (e) {
          if (seq !== S.qSeq || S.entity !== name || !S.meta) return;
          setStatus((afterWrite ? '操作成功，但刷新列表失败：' : '查询失败：') + e.message, true);
        }
      };
      refresh = runQuery;
      prev.addEventListener('click', () => { if (S.offset > 0) { S.offset = Math.max(0, S.offset - LIMIT); runQuery(false); } });
      next.addEventListener('click', () => { if (S.offset + LIMIT < S.total) { S.offset += LIMIT; runQuery(false); } });
      ui.ws.append(el('section', {},
        el('form', { on: { submit: (e) => { e.preventDefault(); S.search = sIn.value.trim(); S.offset = 0; runQuery(false); } } }, sIn, el('button', { type: 'submit', textContent: '查询' })),
        el('div', { className: 'scroll' }, el('table', {}, thead, tbody)), el('div', {}, prev, info, next)));
      runQuery(false);
    } else ui.ws.append(el('p', { textContent: '当前角色无查询权限' }));
    if (acts.has('create')) {
      const form = el('form'), idIn = el('input', { type: 'text', required: true, placeholder: '请输入编号' });
      form.append(el('label', { textContent: '记录 ID *' }, idIn));
      const pInputs = (ent.parents || []).map((p) => {
        const inp = el('input', { type: 'text', required:p.required, placeholder: '关联编号' + (p.many ? '，逗号分隔' : '') + (p.required ? '' : '，可留空') });
        form.append(el('label', { textContent: p.name + (p.required ? ' *' : '') }, inp));
        return { p, inp };
      });
      const state = { async submit(path, data) {
        if (S.writing || S.busy) return false;
        const id = idIn.value.trim();
        if (!id) { setStatus('请填写编号', true); return false; }
        const links = Object.create(null);
        for (const { p, inp } of pInputs) {
          const raw = inp.value.trim();
          if (!raw && p.required) { setStatus('请填写' + p.name + '编号', true); inp.focus(); return false; }
          if (!raw) continue;
          if (p.many) { const arr = raw.split(/[\s,，]+/).filter(Boolean); if (arr.length) links[p.name] = arr; }
          else links[p.name] = raw;
        }
        S.writing = true; setStatus('正在创建...');
        try { await call('create', { entity: path, id, data, links, request_id: crypto.randomUUID() }); }
        catch (e) { setStatus('创建失败：' + e.message, true); return false; }
        finally { S.writing = false; }
        idIn.value = ''; for (const x of pInputs) x.inp.value = '';
        setStatus('创建成功'); if (refresh) await refresh(true);
        return true;
      } };
      mountSaituForm({ form, fields: ent.fields || [], state, path: ent.name, method: 'create', status: ui.status });
      ui.ws.append(el('section', {}, el('h2', { textContent: '新建 ' + ent.name }), form));
    }
  }
  renderAccess();
})();
