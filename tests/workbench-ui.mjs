import test from 'node:test';
import { chromium } from 'playwright';
import { spawn, execFileSync } from 'node:child_process';
import { once } from 'node:events';
import fs from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import assert from 'node:assert/strict';

test('saitu streamlined 3-stage workbench and radar integration', async () => {
  const temp = fs.mkdtempSync(path.join(os.tmpdir(), 'saitu-ui-'));
  const venvPython = path.resolve(process.platform === 'win32' ? '.venv/Scripts/python.exe' : '.venv/bin/python');
  const py = process.env.SAITU_TEST_PYTHON || (fs.existsSync(venvPython) ? venvPython :
    process.platform === 'win32' ? execFileSync('py', ['-3', '-X', 'utf8', '-c', 'import sys;print(sys.executable)'], { encoding: 'utf8' }).trim() : 'python3');
  const srv = spawn(py, ['-X', 'utf8', '-m', 'contest', '--port', '0', '--data', temp], {
    windowsHide: true,
    stdio: ['ignore', 'pipe', 'ignore'],
    env: { ...process.env, CONTEST_CLAUDE_EXE: 'nonexistent.exe', RADAR_AI_URL: '', RADAR_AI_MODEL: '', RADAR_AI_KEY: '' }
  });
  let browser;
  try {
    const [chunk] = await once(srv.stdout, 'data');
    const base = chunk.toString().match(/http:\/\/127\.0\.0\.1:\d+/)[0];
    if (process.env.SAITU_CHROMIUM === 'playwright') {
      browser = await chromium.launch({ headless: true });
    } else {
      try {
        browser = await chromium.launch({ channel: 'chrome', headless: true });
      } catch (error) {
        if (!/not found|doesn't exist/i.test(error.message)) throw error;
        browser = await chromium.launch({ headless: true });
      }
    }
    const page = await browser.newPage({ viewport: { width: 1440, height: 900 } });
    const errors = [];
    page.on('pageerror', e => errors.push(e.message));
    page.setDefaultTimeout(8000);

    const nav = page.getByRole('navigation', { name: '主导航' });
    const dir = process.env.SAITU_UI_EVIDENCE || 'output/verification/ui-minimal';
    fs.mkdirSync(dir, { recursive: true });

    // 1. Verify 3-stage topbar & zero duplicate quick-menu on /research
    await page.goto(base + '/research');
    await page.locator('#new-btn').waitFor();
    assert.deepEqual(await nav.locator('.nav-link').allTextContents(), ['赛事雷达', '赛事资料', '研发项目']);
    assert.equal(await page.locator('#quick-menu-wrap').isVisible(), false);

    // 2. Add contest, paste notice, verify auto-extracted facts & inline 1-click rule edit without line-number ceremony
    await page.locator('#new-btn').click();
    await page.locator('#n-title').fill('合成赛事 · 浏览器验收（待核验）');
    await page.locator('#n-url').fill('https://example.com/contest');
    await page.locator('#new-ok').click();
    await page.locator('#d-title').waitFor();
    assert.deepEqual(await page.locator('#list .item').allTextContents(), ['合成赛事 · 浏览器验收']);

    await page.locator('#paste').fill('参赛对象：仅限全日制高校在校学生。\n全程线上提交作品。\n提交材料：可交互源码 ZIP 与技术方案报告。');
    await page.getByRole('button', { name: '保存正文', exact: true }).click();
    await page.locator('.fact-sheet').getByText('仅限在校学生').waitFor();
    await page.locator('.fact-sheet').getByText(/可交互源码 ZIP/).waitFor();

    // Test lightweight inline rule correction (zero line-number inputs, zero confirmation popup)
    await page.locator('#edit-rules-btn').click();
    await page.locator('#qr-region').fill('全国高校');
    await page.locator('#qr-save').click();
    await page.locator('.fact-sheet').getByText('全国高校', { exact: true }).waitFor();

    // Without a provider, rules can suggest questions but cannot rewrite the draft.
    await page.locator('#ideate-suggest-btn').click();
    await page.locator('.idea-card').first().waitFor();
    assert.equal(await page.locator('.idea-card').count(), 3);
    await page.locator('.idea-card').first().click();
    assert.ok((await page.locator('#work-goal').inputValue()).length > 10);

    const draft = await page.locator('#work-goal').inputValue();
    await page.locator('#ideate-critique-btn').click();
    await page.locator('.critique-box').waitFor();
    assert.match(await page.locator('.critique-box').innerText(), /未使用模型/);
    assert.equal(await page.locator('#apply-critique-btn').count(), 0);
    assert.equal(await page.locator('#work-goal').inputValue(), draft);

    // Exercise adoption separately with an explicit fixture, never a paid call.
    const revision = '按校园道路的遮雨比例比较两条步行路线';
    await page.route('**/ideate', route => route.fulfill({json: {
      source: 'ai', score_summary: '浏览器测试样例', suggestions: ['补充对照路线'], refined_objective: revision,
    }}), {times: 1});
    await page.locator('#ideate-critique-btn').click();
    await page.locator('#apply-critique-btn').click();
    assert.equal(await page.locator('#work-goal').inputValue(), revision);

    const researchNested = await page.evaluate(() => {
      const sel = '.card, .compact-card, .preview-stage, .mat-doc, .idea-card, .critique-box, .live-run-bar, pre';
      return [...document.querySelectorAll(sel)].filter(el => el.parentElement?.closest(sel)).length;
    });
    assert.equal(researchNested, 0);
    await page.screenshot({ path: path.join(dir, 'research-desktop.png') });

    // 3. Direct 1-click handoff from 参赛构想 -> 创建并生成作品 -> 研发项目 (zero intermediate modals!)
    await page.locator('#work-goal').fill('帮助学生规划校园无障碍避雨步行路线');
    await page.locator('#launch-project').click();
    await page.locator('#h-pr').waitFor();
    const proposalText = await page.innerText('#sec-proposal');
    assert.match(proposalText, /帮助学生规划校园无障碍避雨步行路线/);
    assert.equal(proposalText.includes('课程时间冲突检查器'), false);
    assert.equal(proposalText.includes('window.runContestApp'), false);
    assert.equal(proposalText.includes('#scenario-input'), false);
    assert.equal(await page.locator('.meter, .money, #sys-btn, #confirm-dlg').count(), 0);

    // Test inline project title & objective editing
    await page.locator('#edit-proj-btn').click();
    await page.locator('#ep-objective').fill('帮助学生与轮椅出行者规划校园无障碍避雨步行路线');
    await page.locator('#ep-save').click();
    await page.locator('#sec-proposal .summary').getByText(/轮椅出行者/).waitFor();

    // Zero nested surface/card DOM audit
    const nestedSurfaces = await page.evaluate(() => {
      const sel = '.card, .compact-card, .preview-stage, .mat-doc, .idea-card, .critique-box, .live-run-bar, pre';
      return [...document.querySelectorAll(sel)].filter(el => el.parentElement?.closest(sel)).length;
    });
    assert.equal(nestedSurfaces, 0);

    // Verify merged status filters (全部 / 进行中 / 已完成) & standalone 自由命题 creation
    assert.deepEqual(await page.locator('#proj-filters .filter-tab').allTextContents(), ['全部', '进行中', '已完成']);
    await page.locator('#new-btn').click();
    await page.locator('#create-dlg[open]').waitFor();
    assert.equal((await page.locator('#create-dlg').innerText()).includes('课程时间冲突检查器'), false);
    assert.equal((await page.locator('#create-dlg').innerText()).includes('美元'), false);
    await page.keyboard.press('Escape');
    await page.screenshot({ path: path.join(dir, 'projects-desktop.png') });

    // Exercise server-side contract validation without starting a development run.
    const boot = await (await page.request.get(base + '/api/bootstrap')).json();
    assert.equal(boot.projects.length, 1);
    const fixtureProject = boot.projects[0];
    const approval = await page.request.post(base + '/api/projects/' + fixtureProject.id + '/approve', {
      headers: {'X-Contest-Token':boot.token},
      data: {revision:fixtureProject.revision,spec_hash:fixtureProject.spec_hash},
    });
    assert.equal(approval.status(), 200);
    const multi = await browser.newPage({viewport: {width: 390,height: 844}});
    await multi.goto(base + '/multifile?project=' + fixtureProject.id);
    await multi.getByRole('heading', {name:'多文件研发工作台'}).waitFor();
    const save = multi.getByRole('button',{name:'保存已预览合同'});
    assert.equal(await save.isEnabled(),false);
    await multi.getByLabel('已批准的 Docker 镜像').fill('python@sha256:' + 'a'.repeat(64));
    await multi.getByText('手动编写命令行文本用例', {exact:true}).click();
    await multi.getByLabel('输入', {exact:true}).fill('公开测试');
    await multi.getByLabel('预期输出', {exact:true}).fill('公开结果');
    await multi.getByLabel('保留输入', {exact:true}).fill('不同的保留测试');
    await multi.getByLabel('保留预期输出', {exact:true}).fill('保留结果');
    await multi.locator('#builder-preview:enabled').waitFor();
    await multi.getByRole('button',{name:'检查并预览合同'}).press('Enter');
    await multi.locator('#builder-summary').filter({hasText:/公开 1 项，保留 1 项/}).waitFor();
    await multi.screenshot({path:path.join(dir,'multifile-form-mobile.png'),fullPage:true});
    await save.press('Enter');
    await multi.getByRole('heading',{name:/待审批合同/}).waitFor();
    await multi.close();

    // 4. Global single-purpose Preferences & Model modals + Radar Safe-Triangle quick filter menu
    await page.locator('#open-prefs').click();
    await page.locator('#global-prefs-dlg[open]').waitFor();
    assert.equal(await page.locator('#global-prefs-dlg .tabs').count(), 0);
    assert.equal(await page.locator('#query-preview-list').count(), 0);
    await page.locator('#topic-chips button[data-topic="人工智能"]').click();
    await page.locator('#quality-seg button[data-quality="whitelist"]').click();
    assert.equal(await page.locator('#campus-feed-fold').count(), 1);
    await page.getByRole('button', { name: '保存偏好', exact: true }).click();
    await page.locator('#global-prefs-dlg').waitFor({ state: 'hidden' });

    await nav.getByRole('link', { name: '赛事雷达', exact: true }).click();
    await page.waitForFunction(() => document.querySelector('h1')?.textContent === '赛事雷达');
    assert.equal((await page.locator('#find-form .inline-find').textContent()).trim(), '全网深搜');
    await page.waitForFunction(() => document.getElementById('pref-summary')?.textContent?.includes('仅白名单'));
    assert.equal(await page.locator('#quick-menu-wrap').isVisible(), true);
    await page.locator('#quick-menu-btn').click();
    await page.locator('#quick-menu-parent').waitFor({ state: 'visible' });
    await page.locator('#quick-menu-sub').waitFor({ state: 'visible' });
    assert.equal((await page.locator('#quick-menu-parent').innerText()).includes('整理模型'), false);
    await page.keyboard.press('Escape');

    await page.locator('#global-model-btn').click();
    await page.locator('#global-model-dlg[open]').waitFor();
    assert.equal(await page.locator('#global-model-dlg .tabs').count(), 0);
    assert.equal(await page.locator('#gm-form .seg').getByText(/Claude CLI/i).count(), 0);
    await page.locator('#close-model-dlg').click();
    await page.screenshot({ path: path.join(dir, 'discovery-desktop.png') });

    const visual = {browser: browser.version(), platform: process.platform, widths: [320, 390, 1024, 1440],
      keyboard: true, pages: []};
    const cdp = await page.context().newCDPSession(page);
    await cdp.send('DOM.enable');
    await cdp.send('CSS.enable');

    // 5. Responsive layout and actual font selection on all 3 core stages.
    for (const url of ['/discovery', '/research', '/']) {
      await page.goto(base + url);
      await page.locator('h1').waitFor();
      await page.evaluate(() => document.fonts.ready);
      const { root } = await cdp.send('DOM.getDocument');
      const { nodeId } = await cdp.send('DOM.querySelector', { nodeId: root.nodeId, selector: 'h1' });
      const { fonts } = await cdp.send('CSS.getPlatformFontsForNode', { nodeId });
      const chinese = fonts.some(font => font.glyphCount > 0 &&
        /CJK|Noto Sans SC|YaHei|PingFang|SimHei|SimSun|DengXian|Heiti|Songti/i.test(font.familyName));
      visual.pages.push({url, fonts, chinese});
      if (process.env.SAITU_REQUIRE_CJK === '1') assert.ok(chinese, '中文标题未使用中文字形 ' + url);
      for (const width of visual.widths) {
        await page.setViewportSize({ width, height: 844 });
        assert.ok(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth), `页面溢出 ${url} @ ${width}`);
        const stem = url.slice(1) || 'projects';
        await page.screenshot({ path: path.join(dir, `${stem}-${width}.png`) });
        if (width === 390) await page.screenshot({ path: path.join(dir, (url.slice(1) || 'projects') + '-mobile.png') });
      }
    }

    assert.deepEqual(errors, []);
    fs.writeFileSync(path.join(dir, 'visual.json'), JSON.stringify(visual, null, 2) + '\n');
  } finally {
    await browser?.close();
    const closed = srv.exitCode === null ? once(srv, 'exit') : null;
    srv.kill();
    if (closed) await closed;
    fs.rmSync(temp, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 });
  }
});
