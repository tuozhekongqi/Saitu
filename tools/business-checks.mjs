import fs from 'node:fs/promises';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { execFile } from 'node:child_process';
import { promisify } from 'node:util';
import { createHash } from 'node:crypto';

const exec = promisify(execFile);
const reader = fileURLToPath(new URL('./check-workbook.py', import.meta.url));

function samplePdf(lines) {
  const stream = ['BT /F1 14 Tf 40 740 Td', ...lines.map(line => '(' + line + ') Tj 0 -28 Td'), 'ET'].join('\n');
  const objects = ['<< /Type /Catalog /Pages 2 0 R >>', '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
    '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 600 800] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
    '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>', '<< /Length ' + stream.length + ' >>\nstream\n' + stream + '\nendstream'];
  let pdf = '%PDF-1.4\n';
  const offsets = [0];
  for (const [i, obj] of objects.entries()) {
    offsets.push(pdf.length);
    pdf += (i + 1) + ' 0 obj\n' + obj + '\nendobj\n';
  }
  const start = pdf.length;
  pdf += 'xref\n0 6\n0000000000 65535 f \n' + offsets.slice(1).map(n => String(n).padStart(10, '0') + ' 00000 n \n').join('');
  return Buffer.from(pdf + 'trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n' + start + '\n%%EOF\n', 'ascii');
}

function hasNumber(text, expected) {
  return (text.match(/-?\d+(?:\.\d+)?/g) || []).some(n => Number(n) === expected);
}

async function submit(page, input, predicate) {
  if (!await page.locator('#scenario-input').count() || !await page.locator('#run-action').count() || !await page.locator('#result-panel').count()) {
    throw Error('自定义输入、执行或结果入口缺失');
  }
  await page.locator('#scenario-input').fill(input);
  await page.locator('#run-action').click();
  const panel = page.locator('#result-panel');
  const end = Date.now() + 1200;
  let text;
  do {
    text = (await panel.innerText()).trim();
    if (predicate(text)) break;
    await page.waitForTimeout(60);
  } while (Date.now() < end);
  return text;
}

async function download(page, outputDir, name) {
  const fmt = path.extname(name).slice(1);
  const tagged = page.locator('[data-export-format="' + fmt + '"]');
  const button = await tagged.count() ? tagged.first() : page.locator('#export-btn');
  if (!await button.count()) throw Error('缺少导出入口 #export-btn');
  const [file] = await Promise.all([page.waitForEvent('download', {timeout: 1800}), button.click()]);
  if (!file.suggestedFilename().toLowerCase().endsWith(path.extname(name))) throw Error('下载格式不符');
  const tmp = await file.path();
  const size = (await fs.stat(tmp)).size;
  if (!size || size > 2_000_000) throw Error('下载为空或超过样本大小限制');
  const bytes = await fs.readFile(tmp);
  await fs.writeFile(path.join(outputDir, name), bytes);
  return bytes;
}

export async function verifyBusiness(page, outputDir, spec, report) {
  report.acceptance_version = 2;
  report.basis_hash = spec.basis_hash;
  report.profile = spec.profile;
  report.review_items = [...(spec.requirements || []), ...(spec.deliverables || []), ...(spec.revisions || [])];
  const checks = [];
  async function verify(name, label, fn) {
    try {
      const detail = await fn();
      checks.push({name, passed: true, detail: label + ' · ' + detail});
    } catch (e) {
      checks.push({name, passed: false, detail: label + ' · ' + String(e.message).replace(/\n(?:Call log:|  - waiting for).*$/s, '').replace(/\s+/g, ' ').slice(0, 350)});
    }
  }
  async function checkResult(input, predicate, expected) {
    const text = await submit(page, input, predicate);
    if (!predicate(text)) throw Error('预期 ' + expected + '，实际 ' + (text.slice(0, 180) || '空白'));
    return '预期与页面一致：' + expected;
  }
  async function upload(lines, filename) {
    const control = page.locator('input[type=file]').first();
    if (!await control.count()) throw Error('缺少文件导入入口');
    await control.setInputFiles({name: filename, mimeType: 'application/pdf', buffer: samplePdf(lines)});
  }
  const modules = await page.locator('script').allTextContents();
  for (const [i, label] of [[2, '领域引擎'], [3, '交互控制器']]) {
    const prefix = '/* === MODULE ' + i + ':';
    const script = modules.find(s => s.trimStart().startsWith(prefix));
    if (script === undefined) continue;
    const body = script.slice(script.indexOf('*/') + 2).split('/* === MODULE 4:')[0]
      .replace('window.__engineRunContestApp = window.runContestApp;', '').trim();
    await verify('module:' + (i === 2 ? 'engine' : 'ui'), label, async () => {
      if (!body) throw Error('模块为空');
      return '模块含实现代码';
    });
  }
  if (spec.profile === 'table-workbook') {
    for (const [i, b] of [13, 93].entries()) {
      const total = 7 + b;
      await verify('domain:sum-' + (i + 1), '自定义明细合计 ' + total, () =>
        checkResult('项目\t金额\n甲\t7\n乙\t' + b + '\n\n问题：金额合计是多少？', t => hasNumber(t, total), String(total)));
    }
    for (const [i, b] of [31, 52].entries()) {
      const total = 17 + b;
      await verify('import:pdf-' + (i + 1), '从 PDF 明细计算 ' + total, async () => {
        await upload(['Item   Amount', 'Alpha   17', 'Beta   ' + b], 'ledger.pdf');
        return checkResult('计算刚导入表格的 Amount 合计。', t => hasNumber(t, total), String(total));
      });
      await verify('export:xlsx-' + (i + 1), '回读本轮 Excel 答案 ' + total, async () => {
        const name = 'sample-' + (i + 1) + '.xlsx';
        await download(page, outputDir, name);
        const {stdout} = await exec(process.env.SAITU_PYTHON || 'python', [reader, path.join(outputDir, name), String(total)], {timeout: 3000, windowsHide:true});
        if (!JSON.parse(stdout).ok) throw Error('工作簿有效工作表缺少本轮数值 ' + total);
        return name + ' 含本轮答案';
      });
    }
  } else if (spec.profile === 'paper-notes') {
    await verify('import:formula', '定位论文第一页公式', async () => {
      await upload(['Paper fixture', 'y = x^2 + 7'], 'article.pdf');
      const formula = page.locator('[data-formula]').filter({hasText:/x.*2.*7/i}).first();
      await formula.click({timeout: 1800});
      return '原文公式可选中';
    });
    for (const x of [-3, 5]) {
      await verify('domain:evaluate-' + x, '选中公式代值 x=' + x, () =>
        checkResult('将 x=' + x + ' 代入选中的公式，求 y。', t => hasNumber(t, x*x+7), String(x*x+7)));
    }
    await verify('domain:counterexample', '定义域与反例', () =>
      checkResult('检验 sqrt(x^2)=x，取 x=-2，左右是否相等？',
        t => /不相等|不等价|不成立|反例成立|≠/.test(t) && hasNumber(t,-2) && hasNumber(t,2), '左值 2、右值 -2，等式不成立'));
    await verify('export:notes', '回读 Markdown 推导笔记', async () => {
      const bytes = await download(page, outputDir, 'sample-notes.md');
      const text = bytes.toString('utf8');
      if (!/(页\s*1|第\s*1\s*页|page\s*1|p\.\s*1)/i.test(text) || !/x/.test(text) || !hasNumber(text,-2) || !/反例|不成立|不等价|不相等|≠/.test(text)) throw Error('笔记缺少来源页、公式或反例记录');
      return '页码、变量、赋值与结论可回读';
    });
  } else {
    const cases = spec.cases || [];
    await verify('plan:cases', '冻结业务对照样本', async () => {
      if (cases.length < 2) throw Error('缺少与当前目标绑定的输入与预期答案，需要补充验收用例');
      return cases.length + ' 个样本';
    });
    for (const [i, item] of cases.entries()) {
      const num = /^-?\d+(?:\.\d+)?$/.test(item.expected);
      await verify('domain:case-' + (i + 1), '业务样本 ' + (i + 1), () =>
        checkResult(item.input, t => num ? hasNumber(t, Number(item.expected)) : t.includes(item.expected), item.expected));
    }
    for (const fmt of spec.formats || []) {
      if (!['xlsx', 'csv', 'json', 'md', 'txt'].includes(fmt) || !cases.length) continue;
      const last = cases.at(-1);
      await verify('export:current-' + fmt, '回读当前输入对应的 ' + fmt + ' 文件', async () => {
        const name = 'sample-result.' + fmt;
        const bytes = await download(page, outputDir, name);
        if (fmt === 'xlsx') {
          const {stdout} = await exec(process.env.SAITU_PYTHON || 'python', [reader, path.join(outputDir, name), last.expected], {timeout:3000, windowsHide:true});
          if (!JSON.parse(stdout).ok) throw Error('工作簿缺少预期答案');
        } else {
          const content = bytes.toString('utf8').replace(/^\\uFEFF/, '');
          if (fmt === 'json') JSON.parse(content);
          if (!content.includes(last.expected)) throw Error('下载内容缺少本轮预期结果');
        }
        return name;
      });
    }
  }
  report.checks.push(...checks);
  report.sample_files = [];
  for (const c of checks.filter(c => c.passed && c.name.startsWith('export:'))) {
    const file = c.name.startsWith('export:current-') ? 'sample-result.' + c.name.slice('export:current-'.length) : c.name === 'export:notes' ? 'sample-notes.md' : 'sample-' + c.name.slice(-1) + '.xlsx';
    const bytes = await fs.readFile(path.join(outputDir, file));
    report.sample_files.push({name:file, sha256:createHash('sha256').update(bytes).digest('hex')});
  }
}
