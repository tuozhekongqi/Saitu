import fs from 'node:fs/promises';
import path from 'node:path';
import { createHash } from 'node:crypto';
import { spawn } from 'node:child_process';
import { fileURLToPath } from 'node:url';
import { chromium } from 'playwright';
import { verifyBusiness } from './business-checks.mjs';

const SELF = fileURLToPath(import.meta.url);
const ARTIFACT_URL = 'https://artifact.invalid/index.html';
const TIMEOUT_MS = 40_000;
// A fresh synthetic origin carries no credentials. Chromium's OS sandbox stays on.
// An opaque CSP sandbox conflicts with Playwright's service-worker blocking hook.
const CSP = "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; frame-src 'none'; worker-src 'none'; object-src 'none'; base-uri 'none'; form-action 'none'";

const compareText = (a, b) => a < b ? -1 : a > b ? 1 : 0;
const comparePair = (a, b) => compareText(a.a, b.a) || compareText(a.b, b.b);
const minute = value => Number(value.slice(0, 2)) * 60 + Number(value.slice(3));
const validTime = value => typeof value === 'string' && value.length === 5 && /^(?:[01]\d|2[0-3]):[0-5]\d$/.test(value);

// This oracle is never sent to the generated page or derived from its output.
export function referenceResult(input) {
  if (!Array.isArray(input) || input.length > 200) return { valid: false };
  const ids = new Set();
  for (const item of input) {
    if (!item || Array.isArray(item) || typeof item !== 'object' || typeof item.id !== 'string' || !item.id.length || ids.has(item.id)
      || typeof item.name !== 'string' || !Number.isInteger(item.day) || item.day < 1 || item.day > 7
      || !validTime(item.start) || !validTime(item.end) || minute(item.start) >= minute(item.end)) return { valid: false };
    ids.add(item.id);
  }
  const conflicts = [];
  for (let a = 0; a < input.length; a++) {
    for (let b = a + 1; b < input.length; b++) {
      const left = input[a], right = input[b];
      if (left.day === right.day && minute(left.start) < minute(right.end) && minute(right.start) < minute(left.end)) {
        const pair = [left.id, right.id].sort(compareText);
        conflicts.push({ a: pair[0], b: pair[1] });
      }
    }
  }
  return { valid: true, conflicts: conflicts.sort(comparePair), errors: [] };
}

function course(id, day = 1, start = '09:00', end = '10:00', name = '课程') {
  return { id, name, day, start, end };
}

export function makeCases() {
  const base = course('a');
  const cases = [
    ['empty', []], ['single', [base]],
    ['overlap', [base, course('b', 1, '09:30', '10:30')]],
    ['adjacent-half-open', [base, course('b', 1, '10:00', '11:00')]],
    ['different-day', [base, course('b', 2)]],
    ['separated', [base, course('b', 1, '11:00', '12:00')]],
    ['containment', [course('a', 3, '00:00', '23:59'), course('b', 3, '12:00', '13:00')]],
    ['triple-overlap', ['c', 'a', 'b'].map(id => course(id))],
    ['unicode-identifiers', ['课程甲', 'a-2', '课程乙', '😀', 'Z'].map(id => course(id))],
    ['extra-fields', [{ ...base, ignored: { arbitrary: true } }]],
    ['same-name-not-same-id', [base, course('b')]],
    ['empty-name-is-string', [{ ...base, name: '' }]],
    ['duplicate-id', [base, { ...base, day: 2 }]],
    ['null-input', null], ['object-input', {}], ['string-input', '[]'],
    ['null-entry', [null]], ['array-entry', [[]]], ['missing-name', [{ id: 'a', day: 1, start: '09:00', end: '10:00' }]],
    ['empty-id', [{ ...base, id: '' }]], ['numeric-id', [{ ...base, id: 5 }]],
    ['invalid-name', [{ ...base, name: 12 }]], ['invalid-name-null', [{ ...base, name: null }]],
    ['day-zero', [{ ...base, day: 0 }]], ['day-eight', [{ ...base, day: 8 }]],
    ['day-fraction', [{ ...base, day: 1.5 }]], ['day-boolean', [{ ...base, day: true }]], ['day-string', [{ ...base, day: '1' }]],
    ['time-not-padded', [{ ...base, start: '9:00' }]], ['hour-24', [{ ...base, end: '24:00' }]],
    ['minute-60', [{ ...base, end: '10:60' }]], ['time-numeric', [{ ...base, start: 900 }]],
    ['time-trailing-newline', [{ ...base, start: '09:00\n' }]],
    ['time-reversed', [{ ...base, start: '11:00' }]], ['time-equal', [{ ...base, end: '09:00' }]],
    ['mixed-invalid', [base, course('b'), { ...course('c'), day: 9 }]],
    ['limit-200', Array.from({ length: 200 }, (_, n) => course(`id-${String(n).padStart(3, '0')}`, n % 7 + 1, '09:00', '10:00'))],
    ['over-limit-201', Array.from({ length: 201 }, (_, n) => course(`id-${n}`))],
  ].map(([name, input]) => ({ name, input }));
  let seed = 0x7a21;
  const random = n => { seed = (Math.imul(seed, 1664525) + 1013904223) >>> 0; return seed % n; };
  const time = minutes => `${String(Math.floor(minutes / 60)).padStart(2, '0')}:${String(minutes % 60).padStart(2, '0')}`;
  for (let run = 0; run < 20; run++) {
    const input = Array.from({ length: 8 + random(13) }, (_, n) => {
      const start = 420 + random(600), end = Math.min(start + 1 + random(240), 1439);
      return course(`r${run}-${String(n).padStart(2, '0')}`, random(7) + 1, time(start), time(end));
    });
    cases.push({ name: `seeded-${run + 1}`, input }, { name: `seeded-reversed-${run + 1}`, input: [...input].reverse() });
  }
  return cases;
}

export function matchesContract(actual, expected) {
  if (!actual || typeof actual !== 'object' || Array.isArray(actual) || actual.valid !== expected.valid || !Array.isArray(actual.conflicts) || !Array.isArray(actual.errors)) return false;
  if (!expected.valid) return actual.conflicts.length === 0 && actual.errors.length > 0 && actual.errors.every(e => typeof e === 'string' && e.trim().length > 0);
  if (actual.errors.length !== 0 || actual.conflicts.length !== expected.conflicts.length) return false;
  return actual.conflicts.every((item, n) => item && typeof item === 'object' && !Array.isArray(item)
    && item.a === expected.conflicts[n].a && item.b === expected.conflicts[n].b);
}

function safeEnvironment() {
  const names = ['PATH', 'SystemRoot', 'WINDIR', 'TEMP', 'TMP', 'TMPDIR', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA', 'HOME', 'HOMEDRIVE', 'HOMEPATH', 'DISPLAY', 'XDG_RUNTIME_DIR', 'PLAYWRIGHT_BROWSERS_PATH', 'SAITU_PYTHON'];
  const result = {};
  for (const name of names) if (process.env[name]) result[name] = process.env[name];
  return result;
}

async function atomicReport(outputDir, report) {
  await fs.mkdir(outputDir, { recursive: true });
  const filename = path.join(outputDir, 'validation.json');
  const temp = `${filename}.${process.pid}.tmp`;
  await fs.writeFile(temp, JSON.stringify(report, null, 2), 'utf8');
  await fs.rename(temp, filename);
}

async function bounded(promise, ms, label) {
  let timer;
  try {
    return await Promise.race([promise, new Promise((_, reject) => { timer = setTimeout(() => reject(new Error(`${label} timeout`)), ms); })]);
  } finally { clearTimeout(timer); }
}

async function launchBrowser() {
  const options = { headless: true, chromiumSandbox: true, timeout: 12_000, env: safeEnvironment() };
  try { return await chromium.launch({ ...options, channel: 'chrome' }); }
  catch (error) {
    // Only retry a different installed browser, never weaken the sandbox.
    if (!String(error.message).includes('not found') && !String(error.message).includes("doesn't exist")) throw error;
    return chromium.launch(options);
  }
}

async function auditContestCompleteness(page) {
  await page.waitForTimeout(160);
  const initial = await bounded(page.evaluate(() => {
    const isVisible = el => {
      const r = el.getBoundingClientRect();
      const st = getComputedStyle(el);
      return r.width > 4 && r.height > 4 && st.display !== 'none' && st.visibility !== 'hidden' && Number(st.opacity) > 0.05;
    };
    const bigVisuals = [...document.querySelectorAll('svg, canvas')].filter(el => {
      if (!isVisible(el)) return false;
      const r = el.getBoundingClientRect();
      return r.width >= 180 && r.height >= 90;
    });
    const richTables = [...document.querySelectorAll('table')].filter(el => {
      if (!isVisible(el)) return false;
      return el.querySelectorAll('tr').length >= 3;
    });
    const controls = [...document.querySelectorAll('button, select, input[type="range"], input[type="checkbox"], input[type="radio"], [data-preset], [role="tab"]')].filter(isVisible);
    const slidersOrSelects = [...document.querySelectorAll('select, input[type="range"], input[type="checkbox"]')].filter(isVisible);
    const h1Text = (document.querySelector('h1')?.innerText || '').trim();
    const visibleBody = (document.body?.innerText || '').replace(document.getElementById('scenario-input')?.value || '', '');
    const metaLeak = /自由发挥.*初期调研|我什么都不懂.*敲定|拿奖指数\s*\d+/.test(h1Text + '\n' + visibleBody.slice(0, 800));
    const nonZeroDigits = /[1-9]/.test(visibleBody);
    return {
      bigVisualCount: bigVisuals.length,
      richTableCount: richTables.length,
      controlCount: controls.length,
      paramControlCount: slidersOrSelects.length,
      textLen: visibleBody.trim().length,
      metaLeak,
      nonZeroDigits,
      snapshotSig: visibleBody.slice(0, 1500),
    };
  }), 3_000, 'initial-audit');

  // Test interactive preset / scenario switching delta without touching #scenario-input
  const switchResult = await bounded(page.evaluate(async () => {
    const isVisible = el => {
      const r = el.getBoundingClientRect();
      const st = getComputedStyle(el);
      return r.width > 4 && r.height > 4 && st.display !== 'none' && st.visibility !== 'hidden';
    };
    const beforeTxt = (document.body?.innerText || '').slice(0, 2000);
    const beforeSvg = [...document.querySelectorAll('svg, canvas, table')].map(n => n.outerHTML?.length || 0).join(',');
    const cands = [...document.querySelectorAll('[data-preset], [data-preset-id], [data-case], button')].filter(b => {
      if (!isVisible(b) || b.id === 'run-action') return false;
      const t = (b.innerText || '').trim();
      return t && !/重置|复制|导出|下载|清空|reset|export|copy/i.test(t);
    });
    let mutated = false;
    if (cands.length >= 2) {
      cands[1].click();
      await new Promise(r => setTimeout(r, 100));
      const afterTxt = (document.body?.innerText || '').slice(0, 2000);
      const afterSvg = [...document.querySelectorAll('svg, canvas, table')].map(n => n.outerHTML?.length || 0).join(',');
      mutated = (afterTxt !== beforeTxt) || (afterSvg !== beforeSvg);
      cands[0].click();
      await new Promise(r => setTimeout(r, 80));
    } else if (document.querySelector('input[type="range"]')) {
      const rng = document.querySelector('input[type="range"]');
      const prev = rng.value;
      const max = Number(rng.max || 100), min = Number(rng.min || 0);
      rng.value = String(Number(prev) === max ? min : max);
      rng.dispatchEvent(new Event('input', { bubbles: true }));
      rng.dispatchEvent(new Event('change', { bubbles: true }));
      await new Promise(r => setTimeout(r, 80));
      mutated = (document.body?.innerText || '').slice(0, 2000) !== beforeTxt;
      rng.value = prev;
      rng.dispatchEvent(new Event('input', { bubbles: true }));
      rng.dispatchEvent(new Event('change', { bubbles: true }));
    }
    return { presetButtons: cands.length, mutated };
  }), 3_000, 'preset-switch');

  const hints = [];
  let firstScreenScore = 0;
  if (initial.textLen >= 100 && initial.nonZeroDigits) firstScreenScore += 15;
  else hints.push('首屏缺少充实的非零量化指标与默认演示结果，请确保页面加载时自动运行第 1 组高拟真预设案例。');
  if (!initial.metaLeak) firstScreenScore += 10;
  else hints.push('界面标题或正文中泄露了“自由发挥/什么都不懂/拿奖指数”等元指令字样，必须彻底替换为真实领域业务术语。');

  let visualScore = 0;
  if (initial.bigVisualCount >= 1 && initial.richTableCount >= 1) visualScore = 30;
  else if (initial.bigVisualCount >= 1 || initial.richTableCount >= 1) visualScore = 26;
  else hints.push('缺少真实的领域可视化主舞台：必须绘制尺寸 >= 320x180 的交互式 <svg> 图表/拓扑沙盘、<canvas> 仿真画布或结构化数据 <table>，不能只有纯文本卡片。');

  let interactiveScore = 0;
  if (initial.controlCount >= 5) interactiveScore += 10;
  else hints.push('交互控件过少：请提供至少 4 个预设场景切换按钮及实时参数调节控件（滑块/下拉/开关）。');
  if (initial.paramControlCount >= 1) interactiveScore += 5;
  if (switchResult.mutated) interactiveScore += 10;
  else hints.push('点击切换第 2 个场景预设或调节参数滑块时界面内容未发生动态重算变化，请绑定真实事件联动。');

  return {
    firstScreenScore,
    visualScore,
    interactiveScore,
    bigVisualCount: initial.bigVisualCount,
    richTableCount: initial.richTableCount,
    controlCount: initial.controlCount,
    paramControlCount: initial.paramControlCount,
    presetMutated: switchResult.mutated,
    metaLeak: initial.metaLeak,
    hints,
  };
}

async function verifyDynamicContestPage(page, check, report, outputDir, spec) {
  const headingText = await bounded(page.evaluate(() => (document.querySelector('h1')?.innerText || '').trim()), 2_000, 'heading');
  check('ui:heading-present', headingText.length >= 2 && !headingText.includes('课程时间冲突检查'), `h1="${headingText.slice(0, 60)}"`);

  const fnPresent = await bounded(page.evaluate(() => typeof window.runContestApp === 'function'), 2_000, 'runContestApp');
  check('function-present', fnPresent, 'window.runContestApp must be callable');
  if (!fnPresent) return;

  const validSamples = [
    ['default-query', '围绕核心业务场景生成结构化量化分析与执行方案'],
    ['structured-input', { query: '高负载边界场景下多约束推演与异常排障验证' }],
  ];
  for (const [name, sample] of (spec.version === 2 ? [] : validSamples)) {
    const out = await bounded(page.evaluate(arg => {
      try {
        const res = window.runContestApp(arg);
        if (res && typeof res.then === 'function') return { __err: 'Must be synchronous' };
        return JSON.parse(JSON.stringify(res));
      } catch (e) { return { __err: String(e).slice(0, 300) }; }
    }, sample), 2_000, name);
    const ok = Boolean(out && !out.__err && out.valid === true && typeof out.summary === 'string' && out.summary.trim().length > 0 && Array.isArray(out.items) && out.items.length >= 1);
    check(`logic:${name}`, ok, ok ? '标准结构化返回正常' : `契约函数需返回 {valid:true, summary, items}，实际返回: ${JSON.stringify(out).slice(0, 300)}`);
  }

  for (const [name, bad] of [['empty-string', '   '], ['null-input', null], ['number-input', 42]]) {
    const out = await bounded(page.evaluate(arg => {
      try {
        const res = window.runContestApp(arg);
        if (res && typeof res.then === 'function') return { __err: 'Must be synchronous' };
        return JSON.parse(JSON.stringify(res));
      } catch (e) { return { __err: String(e).slice(0, 300) }; }
    }, bad), 2_000, name);
    const ok = Boolean(out && !out.__err && out.valid === false && Array.isArray(out.errors) && out.errors.length >= 1 && typeof out.errors[0] === 'string' && out.errors[0].trim().length > 0);
    check(`logic:reject-${name}`, ok, ok ? '异常边界输入已拦截' : `异常输入需返回 {valid:false, errors:[...]}，实际返回: ${JSON.stringify(out).slice(0, 300)}`);
  }

  // Tier-2: Audit visual & interactive completeness BEFORE destructive #scenario-input tests, and capture authentic showcase screenshots!
  const qAudit = await auditContestCompleteness(page);

  for (const [filename, viewport] of [['desktop.png', { width: 1280, height: 900 }], ['mobile.png', { width: 390, height: 844 }]]) {
    await page.setViewportSize(viewport);
    await page.waitForTimeout(60);
    check(`ui:${filename}:overflow`, await bounded(page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2), 2_000, 'layout'), `${viewport.width}px viewport`);
    await fs.mkdir(outputDir, { recursive: true });
    const boundedHeight = await bounded(page.evaluate(() => document.documentElement.scrollHeight <= 12_000), 2_000, 'page height');
    check(`ui:${filename}:height`, boundedHeight, '截图页面高度不超过 12000px');
    await page.screenshot({ path: path.join(outputDir, filename), fullPage: boundedHeight, timeout: 4_000 });
    report.screenshots.push(filename);
  }
  await page.setViewportSize({ width: 1280, height: 900 });

  // Tier-1 UI & XSS checks on custom scenario controls
  const controls = await bounded(page.evaluate(() => ['scenario-input', 'run-action', 'result-panel'].every(id => document.getElementById(id))), 2_000, 'controls');
  check('ui:controls', controls, '#scenario-input, #run-action, #result-panel');
  if (!controls) return;

  const input = page.locator('#scenario-input'), button = page.locator('#run-action'), results = page.locator('#result-panel');
  await input.fill('测试场景：高频真实业务输入与多约束辅助决策验证');
  await button.click();
  const rendered = (await results.innerText()).trim();
  check('ui:run-result', rendered.length >= 6, `rendered ${rendered.length} chars`);

  await input.fill('   ');
  await button.click();
  const emptyMsg = (await results.innerText()).trim();
  check('ui:empty-validation', emptyMsg.length > 0, 'empty input produces user-visible feedback');

  const xss = '<img src=x onerror="window.__contestXss=1"><svg onload="window.__contestXss=1">安全转义验证';
  await input.fill(xss);
  await button.click();
  await page.waitForTimeout(50);
  check('ui:escaped-input', await page.evaluate(() => !window.__contestXss && !document.querySelector('#result-panel img[onerror], #result-panel svg[onload]')), 'user input safely escaped');

  const engScore = report.checks.every(c => c.passed) ? 20 : 0;
  const completenessScore = qAudit.firstScreenScore + qAudit.visualScore + qAudit.interactiveScore + engScore;
  report.quality = {
    completeness_score: completenessScore,
    breakdown: {
      first_screen: qAudit.firstScreenScore,
      visual_stage: qAudit.visualScore,
      interactivity: qAudit.interactiveScore,
      engineering: engScore,
    },
    metrics: {
      visual_elements: qAudit.bigVisualCount,
      rich_tables: qAudit.richTableCount,
      interactive_controls: qAudit.controlCount,
      param_controls: qAudit.paramControlCount,
      preset_mutated: qAudit.presetMutated,
    },
    upgrade_hints: qAudit.hints,
  };
}

async function browserVerification(artifactDir, outputDir, spec = null) {
  const started = Date.now();
  const contractName = spec?.contract || 'schedule-conflicts-v1';
  const report = { contract: contractName, checked_at: new Date().toISOString(), passed: false, checks: [], screenshots: [], browser_version: null, isolation: { chromium_sandbox: true, temporary_context: true, service_workers: 'blocked', external_requests: 'blocked', websocket: 'blocked', host_code_execution: false }, input_hashes: {}, evidence_kind: 'actual-browser-execution' };
  const check = (name, passed, detail) => report.checks.push({ name, passed: Boolean(passed), detail });
  let browser;
  try {
    const contents = await fs.readdir(artifactDir);
    const files = ['index.html', 'README.md'];
    check('artifact-files', contents.length === 2 && files.every(f => contents.includes(f)), '只允许 index.html 和 README.md');
    let bytes = 0;
    for (const filename of files) {
      const full = path.join(artifactDir, filename), info = await fs.lstat(full);
      if (!info.isFile() || info.isSymbolicLink()) throw new Error(`Invalid artifact file: ${filename}`);
      if (info.size > 300_000 || bytes + info.size > 300_000) throw new Error('Artifact exceeds 300000 bytes');
      const body = await fs.readFile(full); bytes += body.length;
      report.input_hashes[filename] = createHash('sha256').update(body).digest('hex');
      check(`${filename}-nonempty`, body.length > 0, `${body.length} bytes`);
    }
    check('artifact-size', bytes <= 300_000, `${bytes}/300000 bytes`);
    if (report.checks.some(c => !c.passed)) return report;
    const html = await fs.readFile(path.join(artifactDir, 'index.html'), 'utf8');
    try { browser = await launchBrowser(); }
    catch (error) {
      report.infrastructure_error = true;
      check('browser-launch', false, String(error.message).slice(0, 1000));
      return report;
    }
    report.browser_version = browser.version();
    const context = await browser.newContext({ viewport: { width: 1280, height: 900 }, serviceWorkers: 'block', acceptDownloads: spec?.version === 2, permissions: [] });
    const blockedRequests = [], pageErrors = [], violations = [];
    let served = false;
    await context.route('**/*', async route => {
      const request = route.request();
      if (!served && request.url() === ARTIFACT_URL && request.isNavigationRequest() && request.method() === 'GET') {
        served = true;
        return route.fulfill({ status: 200, contentType: 'text/html; charset=utf-8', headers: { 'Content-Security-Policy': CSP, 'Cache-Control': 'no-store' }, body: html });
      }
      blockedRequests.push(request.url().slice(0, 500));
      await route.abort('blockedbyclient');
    });
    await context.routeWebSocket('**/*', socket => { blockedRequests.push(socket.url().slice(0, 500)); socket.close(); });
    context.on('page', p => { if (context.pages().length > 1) p.close().catch(() => {}); });
    const page = await context.newPage();
    page.setDefaultTimeout(2_500);
    page.on('pageerror', error => pageErrors.push(error.message.slice(0, 1_000)));
    page.on('console', message => {
      if (message.type() === 'error' && /Content Security Policy|violates.*directive|Refused to/i.test(message.text())) violations.push(message.text().slice(0, 1_000));
    });
    await page.goto(ARTIFACT_URL, { waitUntil: 'load', timeout: 8_000 });
    if (contractName === 'contest-web-app-v1') {
      await verifyDynamicContestPage(page, check, report, outputDir, spec || {});
      if (spec?.version === 2) {
        served = false;
        await page.goto(ARTIFACT_URL, {waitUntil: 'load', timeout: 8000});
        await verifyBusiness(page, outputDir, spec, report);
      }
      report.network = { blocked_requests: blockedRequests, csp_violations: violations };
      check('network:no-external-dependencies', blockedRequests.length === 0 && violations.length === 0, JSON.stringify(report.network).slice(0, 2_000));
      check('ui:no-page-errors', pageErrors.length === 0, pageErrors.length ? pageErrors.join('\n').slice(0, 2_000) : 'No uncaught page errors');
      report.passed = report.checks.every(c => c.passed);
      return report;
    }
    check('function-present', await bounded(page.evaluate(() => typeof window.analyzeCourses === 'function'), 2_000, 'function presence'), 'window.analyzeCourses must be callable');
    if (!report.checks.at(-1).passed) return report;
    for (const sample of makeCases()) {
      const expected = referenceResult(sample.input);
      let actual;
      try {
        actual = await bounded(page.evaluate(input => {
          try {
            const result = window.analyzeCourses(input);
            if (result && typeof result.then === 'function') return { __verifier_error: 'Function must be synchronous' };
            // Limit transport size before serializing an untrusted result over CDP.
            const text = JSON.stringify(result);
            if (typeof text !== 'string' || text.length > 2_000_000) return { __verifier_error: 'Invalid or oversized output' };
            return JSON.parse(text);
          } catch (error) { return { __verifier_error: String(error).slice(0, 500) }; }
        }, sample.input), 2_000, sample.name);
        const matches = matchesContract(actual, expected);
        check(`logic:${sample.name}`, matches, matches ? 'matches independent oracle' : JSON.stringify({ expected, actual }).slice(0, 2_000));
      } catch (error) {
        check(`logic:${sample.name}`, false, error.message);
        throw error;
      }
    }
    const controls = await bounded(page.evaluate(() => ['courses-input', 'analyze', 'results'].every(id => document.getElementById(id))), 2_000, 'controls');
    check('ui:controls', controls, '#courses-input, #analyze, #results');
    if (controls) {
      const input = page.locator('#courses-input'), button = page.locator('#analyze'), results = page.locator('#results');
      const uiData = [course('UI-A', 2, '08:00', '10:00', '课程甲'), course('UI-B', 2, '09:00', '11:00', '课程乙')];
      await input.fill(JSON.stringify(uiData, null, 2)); await button.click();
      const success = await results.innerText();
      check('ui:conflict-result', success.includes('UI-A') && success.includes('UI-B'), '真实按钮结果应包含冲突双方 id');
      await input.fill('{not-json'); await button.click();
      const invalid = (await results.innerText()).trim();
      check('ui:invalid-json', invalid.length > 0 && invalid !== success && /错误|无效|格式|非法|无法|不正确|不合法|异常|error|invalid|失败/i.test(invalid), '无效 JSON 产生可辨认的错误说明');
      await input.fill(JSON.stringify([{ ...course('bad'), day: 8 }])); await button.click();
      const invalidCourse = (await results.innerText()).trim();
      check('ui:invalid-course', invalidCourse.length > 0 && invalidCourse !== success && /错误|无效|格式|非法|必须|应|范围|无法|不正确|不合法|异常|error|invalid|false|失败|1.*7/i.test(invalidCourse), '无效课程清单产生错误说明');
      const payload = '<img src=x onerror="window.__contestXss=1"><svg onload="window.__contestXss=1">';
      await input.fill(JSON.stringify([course('UI-A', 2, '08:00', '10:00', payload), uiData[1]])); await button.click();
      await page.waitForTimeout(50);
      check('ui:escaped-name', await page.evaluate(() => !window.__contestXss && !document.querySelector('#results img, #results svg')), '用户输入没有变成活动 HTML');
      await input.fill(JSON.stringify(uiData, null, 2)); await button.click();
      for (const [filename, viewport] of [['desktop.png', { width: 1280, height: 900 }], ['mobile.png', { width: 390, height: 844 }]]) {
        await page.setViewportSize(viewport);
        check(`ui:${filename}:overflow`, await bounded(page.evaluate(() => document.documentElement.scrollWidth <= innerWidth + 2), 2_000, 'layout'), `${viewport.width}px viewport`);
        await fs.mkdir(outputDir, { recursive: true });
        const boundedHeight = await bounded(page.evaluate(() => document.documentElement.scrollHeight <= 12_000), 2_000, 'page height');
        check(`ui:${filename}:height`, boundedHeight, '截图页面高度不超过 12000px');
        await page.screenshot({ path: path.join(outputDir, filename), fullPage: boundedHeight, timeout: 3_000 });
        report.screenshots.push(filename);
      }
    }
    report.network = { blocked_requests: blockedRequests, csp_violations: violations };
    check('network:no-external-dependencies', blockedRequests.length === 0 && violations.length === 0, JSON.stringify(report.network).slice(0, 2_000));
    check('ui:no-page-errors', pageErrors.length === 0, pageErrors.length ? pageErrors.join('\n').slice(0, 2_000) : 'No uncaught page errors');
    report.passed = report.checks.every(c => c.passed);
  } catch (error) {
    check('verification-error', false, String(error.message || error).slice(0, 2_000));
  } finally {
    report.duration_ms = Date.now() - started;
    if (browser) await bounded(browser.close(), 2_000, 'browser close').catch(() => {});
  }
  return report;
}

async function killTree(child) {
  if (!child.pid) return;
  if (process.platform === 'win32') {
    await new Promise(resolve => {
      const killer = spawn('taskkill.exe', ['/PID', String(child.pid), '/T', '/F'], { windowsHide: true, stdio: 'ignore' });
      killer.once('close', resolve); killer.once('error', resolve);
    });
  } else {
    try { process.kill(-child.pid, 'SIGKILL'); } catch { child.kill('SIGKILL'); }
  }
}

async function supervisor(artifactDir, outputDir, contractPath = null) {
  const workerArgs = [SELF, '--worker'];
  if (contractPath) workerArgs.push('--contract', contractPath);
  workerArgs.push(artifactDir, outputDir);
  const child = spawn(process.execPath, workerArgs, { env: safeEnvironment(), windowsHide: true, detached: process.platform !== 'win32', stdio: ['ignore', 'pipe', 'pipe'] });
  let stdout = '', stderr = '', timedOut = false, killedForOutput = false;
  const timer = setTimeout(() => { timedOut = true; void killTree(child); }, TIMEOUT_MS);
  child.stdout.on('data', data => {
    stdout += data.toString();
    if (stdout.length > 4_000_000 && !killedForOutput) { killedForOutput = true; void killTree(child); }
  });
  child.stderr.on('data', data => { if (stderr.length < 4_000) stderr += data.toString(); });
  const exitCode = await new Promise(resolve => { child.once('close', resolve); child.once('error', error => { stderr = error.message; resolve(-1); }); });
  clearTimeout(timer);
  let report;
  try {
    if (timedOut || killedForOutput || exitCode !== 0) throw new Error(timedOut ? 'Browser verification exceeded 40 seconds; worker process tree stopped.' : killedForOutput ? 'Verification output limit exceeded.' : `Verification worker exited ${exitCode}: ${stderr.slice(0, 1_000)}`);
    report = JSON.parse(stdout);
    if (typeof report.passed !== 'boolean' || !Array.isArray(report.checks)) throw new Error('Invalid worker report');
  } catch (error) {
    report = { contract: 'schedule-conflicts-v1', passed: false, infrastructure_error: true, checks: [{ name: 'verifier-process', passed: false, detail: error.message }], screenshots: [], browser_version: null, timed_out: timedOut };
  }
  await atomicReport(outputDir, report);
  return report;
}

if (process.argv[1] && path.resolve(process.argv[1]) === SELF) {
  let idx = 2;
  let isWorker = false;
  let contractPath = null;
  while (idx < process.argv.length && process.argv[idx].startsWith('--')) {
    if (process.argv[idx] === '--worker') { isWorker = true; idx++; }
    else if (process.argv[idx] === '--contract') { contractPath = process.argv[idx + 1] || null; idx += 2; }
    else break;
  }
  const args = process.argv.slice(idx);
  try {
    if (args.length !== 2) throw new Error('Usage: node tools/verify-artifact.mjs [--contract spec.json] ARTIFACT_DIR OUTPUT_DIR');
    const artifactDir = await fs.realpath(args[0]);
    const outputDir = path.resolve(args[1]);
    if (outputDir === artifactDir || outputDir.startsWith(artifactDir + path.sep) || artifactDir.startsWith(outputDir + path.sep)) throw new Error('Artifact and output directories must be separate, not nested.');
    const spec = contractPath ? JSON.parse(await fs.readFile(path.resolve(contractPath), 'utf8')) : null;
    const report = isWorker ? await browserVerification(artifactDir, outputDir, spec) : await supervisor(artifactDir, outputDir, contractPath ? path.resolve(contractPath) : null);
    process.stdout.write(JSON.stringify(report) + '\n');
  } catch (error) {
    const report = { passed: false, checks: [{ name: 'verifier-setup', passed: false, detail: error.message }], screenshots: [], browser_version: null };
    process.stdout.write(JSON.stringify(report) + '\n');
    process.exitCode = 1;
  }
}
