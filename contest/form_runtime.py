"""Inject a typed, dependency-free form into a generated HTML page."""
__all__ = ["FORM_SCRIPT"]
FORM_SCRIPT = r"""<script>
(() => {
  "use strict";
  const NAME_RE = /^[A-Za-z][A-Za-z0-9_-]{0,63}$/, INT_RE = /^[+-]?\d+$/;
  const NUM_RE = /^[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d{1,4})?$/, DATE_RE = /^\d{4}-\d{2}-\d{2}$/;
  const FORBIDDEN = new Set(["__proto__", "prototype", "constructor"]);
  const TYPES = new Set(["text", "integer", "number", "boolean", "date", "enum"]);
  const mounted = new WeakMap();
  let seqId = 0;
  const isDate = (s) => {
    if (s.length !== 10 || !DATE_RE.test(s)) return false;
    const y = +s.slice(0, 4), m = +s.slice(5, 7), d = +s.slice(8, 10), dt = new Date(Date.UTC(y, m - 1, d));
    return dt.getUTCFullYear() === y && dt.getUTCMonth() === m - 1 && dt.getUTCDate() === d;
  };
  function mountSaituForm(opts) {
    if (!opts || typeof opts !== "object") throw new TypeError("无效表单配置");
    const { form, fields, state, path, method, status } = opts;
    if (!(form instanceof HTMLFormElement)) throw new TypeError("无效表单元素");
    if (!state || typeof state.submit !== "function") throw new TypeError("无效状态组件");
    if (mounted.has(form)) mounted.get(form)();
    const uid = ++seqId, ac = new AbortController(), { signal } = ac, root = document.createElement("div");
    const ownStatus = !(status instanceof Element), statusEl = ownStatus ? document.createElement("div") : status;
    if (!statusEl.hasAttribute("role")) statusEl.setAttribute("role", "status");
    if (!statusEl.hasAttribute("aria-live")) statusEl.setAttribute("aria-live", "polite");
    const seen = new Set(), items = [];
    for (const raw of Array.isArray(fields) ? fields : []) {
      if (!raw || typeof raw !== "object") continue;
      const name = typeof raw.name === "string" ? raw.name : "", type = typeof raw.type === "string" ? raw.type : "";
      if (!NAME_RE.test(name) || FORBIDDEN.has(name) || seen.has(name) || !TYPES.has(type)) throw new TypeError("字段定义无效");
      seen.add(name);
      const label = typeof raw.label === "string" && raw.label.trim() ? raw.label.trim() : name;
      const required = raw.required === true, id = `saitu-${uid}-${name}`;
      const row = document.createElement("div"), lbl = document.createElement("label");
      lbl.htmlFor = id; lbl.textContent = required ? `${label} *` : label;
      let ctrl, choiceSet = null;
      if (type === "enum") {
        ctrl = document.createElement("select"); choiceSet = new Set();
        const ph = document.createElement("option"); ph.value = ""; ph.textContent = "请选择"; ctrl.append(ph);
        for (const c of Array.isArray(raw.choices) ? raw.choices : []) {
          if (typeof c !== "string" || !c || choiceSet.has(c)) continue;
          choiceSet.add(c);
          const o = document.createElement("option"); o.value = c; o.textContent = c; ctrl.append(o);
        }
      } else {
        ctrl = document.createElement("input");
        ctrl.type = type === "boolean" ? "checkbox" : type === "integer" || type === "number" ? "number" : type;
        if (type === "integer") ctrl.step = "1"; else if (type === "number") ctrl.step = "any";
      }
      ctrl.id = id; ctrl.name = name;
      if (required && type !== "boolean") { ctrl.required = true; ctrl.setAttribute("aria-required", "true"); }
      const it = { name, label, type, required, ctrl, choiceSet, rev: 0 };
      const bump = () => { it.rev++; ctrl.removeAttribute("aria-invalid"); };
      ctrl.addEventListener("input", bump, { signal }); ctrl.addEventListener("change", bump, { signal });
      row.append(type === "boolean" ? ctrl : lbl, type === "boolean" ? lbl : ctrl);
      root.append(row); items.push(it);
    }
    const btn = document.createElement("button"); btn.type = "submit"; btn.textContent = "提交";
    root.append(btn); if (ownStatus) root.append(statusEl);
    const prevNoVal = form.noValidate; form.noValidate = true; form.append(root);
    let submitting = false, destroyed = false, localMsg = "";
    const setErr = (m) => { localMsg = m; statusEl.textContent = m; };
    const clearErr = () => { if (localMsg && statusEl.textContent === localMsg) statusEl.textContent = ""; localMsg = ""; };
    form.addEventListener("submit", async (e) => {
      e.preventDefault(); if (submitting || destroyed) return;
      const payload = Object.create(null); let firstBad = null, errMsg = "";
      for (const it of items) {
        it.ctrl.removeAttribute("aria-invalid"); let bad = "";
        if (it.type === "boolean") {
          const v = Boolean(it.ctrl.checked);
          payload[it.name] = v;
        } else if (it.ctrl.validity && it.ctrl.validity.badInput) bad = `「${it.label}」格式无效`;
        else {
          const raw = it.ctrl.value, trim = raw.trim();
          if (!trim) { if (it.required) bad = `${it.type === "enum" ? "请选择" : "请填写"}「${it.label}」`; }
          else if (it.type === "text") payload[it.name] = raw;
          else if (it.type === "integer") { const n = trim.length <= 24 && INT_RE.test(trim) ? Number(trim) : NaN; if (!Number.isSafeInteger(n)) bad = `「${it.label}」必须为整数`; else payload[it.name] = n; }
          else if (it.type === "number") { const n = trim.length <= 32 && NUM_RE.test(trim) ? Number(trim) : NaN; if (!Number.isFinite(n)) bad = `「${it.label}」必须为有效数字`; else payload[it.name] = n; }
          else if (it.type === "date") { if (!isDate(trim)) bad = `「${it.label}」必须为有效日期`; else payload[it.name] = trim; }
          else if (it.type === "enum") { if (!it.choiceSet.has(raw)) bad = `「${it.label}」选项无效`; else payload[it.name] = raw; }
        }
        if (bad) { it.ctrl.setAttribute("aria-invalid", "true"); if (!firstBad) { firstBad = it.ctrl; errMsg = bad; } }
      }
      if (firstBad) { setErr(errMsg); firstBad.focus(); return; }
      clearErr(); submitting = true; btn.disabled = true; form.setAttribute("aria-busy", "true");
      const snap = items.map((it) => it.rev);
      try {
        const ok = await state.submit(typeof path === "string" ? path : "", payload, typeof method === "string" && method ? method : "POST");
        if (!destroyed && ok === true) items.forEach((it, i) => { if (it.rev !== snap[i]) return; if (it.type === "boolean") it.ctrl.checked = false; else it.ctrl.value = ""; it.ctrl.removeAttribute("aria-invalid"); });
      } catch { if (!destroyed && ownStatus) setErr("提交结果待核对，请先重新读取。"); } finally { submitting = false; if (!destroyed) { btn.disabled = false; form.removeAttribute("aria-busy"); } }
    }, { signal });
    const destroy = () => { if (destroyed) return; destroyed = true; ac.abort(); clearErr(); root.remove(); form.noValidate = prevNoVal; form.removeAttribute("aria-busy"); if (mounted.get(form) === destroy) mounted.delete(form); };
    destroy.destroy = destroy; mounted.set(form, destroy); return destroy;
  }
  globalThis.mountSaituForm = mountSaituForm;
})();
</script>"""
