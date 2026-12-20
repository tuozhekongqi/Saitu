"""Browser runtime copied into generated offline apps that opt into JSON state sync."""

STATE_SCRIPT = r"""<script>
(function () {
  function endpoint(path) {
    if (typeof path !== 'string' || !path || /[\\\s]/.test(path) ||
        /^(?:[a-z][a-z0-9+.-]*:|\/\/)/i.test(path)) return null;
    try {
      const url = new URL(path, window.location.href);
      if (url.origin === window.location.origin) return url.href;
    } catch (_) {}
    return null;
  }
  const options = {mode:'same-origin', redirect:'error', cache:'no-store'};
  async function reason(response) {
    try {
      const data = await response.json();
      const msg = data && (data.error || data.message || data.detail);
      if (typeof msg === 'string' && msg.trim()) return msg.slice(0, 160);
    } catch (_) {}
    return 'HTTP ' + response.status;
  }
  window.createSaituState = function ({readUrl, render, status}) {
    const read = endpoint(readUrl);
    let readSeq = 0, writing = false, needsRead = false;
    function show(msg, state, retry = false) {
      status.textContent = msg;
      status.dataset.state = state;
      if (retry) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = '重新读取';
        button.addEventListener('click', refresh);
        status.appendChild(button);
      }
    }
    async function load(afterWrite) {
      const seq = ++readSeq;
      if (!read) { show('读取地址无效', 'error'); return false; }
      show(afterWrite ? '提交成功，正在刷新…' : '正在加载…', 'loading');
      let err = '网络异常';
      try {
        const res = await fetch(read, {...options, headers:{Accept:'application/json'}});
        if (!res.ok) { err = await reason(res); throw new Error(); }
        err = '无法读取 JSON 数据';
        const data = await res.json();
        if (seq !== readSeq) return false;
        err = '页面渲染异常';
        render(data);
        needsRead = false;
      } catch (_) {
        if (seq === readSeq) show((afterWrite ? '提交成功，刷新失败。' : '加载失败。') + err,
                                  afterWrite ? 'warn' : 'error', true);
        return false;
      }
      if (seq === readSeq) show(afterWrite ? '提交成功，数据已刷新' : '数据已加载', 'ok');
      return true;
    }
    async function refresh() { return !writing && load(false); }
    async function submit(path, payload, method = 'POST') {
      if (writing) return false;
      if (needsRead) {
        show('请先重新读取并核对上次写入结果', 'unknown', true);
        return false;
      }
      const url = endpoint(path);
      method = String(method).toUpperCase();
      if (!read || !url || !['POST','PUT','PATCH','DELETE'].includes(method)) {
        show('提交失败，请检查接口地址和请求方法', 'error'); return false;
      }
      let body;
      try { body = JSON.stringify(payload); }
      catch (_) { show('提交失败，请检查输入格式', 'error'); return false; }
      writing = true;
      ++readSeq;
      show('正在提交…', 'loading');
      try {
        let res;
        try {
          res = await fetch(url, {...options, method, body,
            headers:{Accept:'application/json','Content-Type':'application/json'}});
        } catch (_) {
          needsRead = true;
          show('网络异常，写入结果未知，请先重新读取确认', 'unknown', true);
          return false;
        }
        if (!res.ok) {
          needsRead = res.status === 409 || res.status >= 500;
          show('提交失败。' + await reason(res), 'error', true);
          return false;
        }
        needsRead = true;
        await load(true);
        return true;
      } finally { writing = false; }
    }
    refresh();
    return { refresh, submit };
  };
})();
</script>"""


def runtime_source():
    return 'STATE_SCRIPT = r"""' + STATE_SCRIPT + '"""\n'
