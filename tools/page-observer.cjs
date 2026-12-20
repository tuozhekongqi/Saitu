// Observe a fresh, credential-free browser context. The caller owns service and browser lifetimes.
module.exports = async function observePage(page, origin, plan) {
  const diagnostics = {width: plan.width, responses: [], errors: 0, consoleErrors: 0, blocked: 0, actions: []};
  page.setDefaultTimeout(3000);
  await page.context().route('**/*', route => {
    if (new URL(route.request().url()).origin === origin) return route.continue();
    diagnostics.blocked++;
    return route.abort();
  });
  await page.context().routeWebSocket('**/*', socket => { diagnostics.blocked++; socket.close(); });
  page.on('response', res => {
    if (diagnostics.responses.length < 30) diagnostics.responses.push(res.status());
  });
  page.on('pageerror', () => diagnostics.errors++);
  page.on('console', msg => { if (msg.type() === 'error') diagnostics.consoleErrors++; });
  await page.goto(origin + plan.path, {waitUntil:'domcontentloaded',timeout:9000});
  for (const [action, selector, value] of plan.steps) {
    const target = page.locator('css=' + selector);
    const before = await page.locator('body').ariaSnapshot();
    const requests = diagnostics.responses.length;
    try {
      if (action === 'click') await target.click();
      else if (action === 'fill') await target.fill(value);
      else if (action === 'select') await target.selectOption(value);
      else await target.press('Enter');
      await page.waitForTimeout(220);
      const changed = before !== await page.locator('body').ariaSnapshot();
      diagnostics.actions.push(action === 'click' && !changed && requests === diagnostics.responses.length
        ? 'no_observed_effect' : 'performed');
    } catch {
      diagnostics.actions.push('not_actionable');
      break;
    }
  }
  const layout = await page.evaluate(() => {
    const controls = [...document.querySelectorAll('a,button,input,textarea,select,[role=button]')];
    const issues = [];
    for (const [index, el] of controls.slice(0,150).entries()) {
      const rect = el.getBoundingClientRect();
      if (!rect.width || !rect.height || getComputedStyle(el).visibility === 'hidden') continue;
      const x = rect.left + rect.width/2, y = rect.top + rect.height/2;
      const covered = x >= 0 && x < innerWidth && y >= 0 && y < innerHeight && !el.contains(document.elementFromPoint(x,y));
      if (covered || rect.right > innerWidth+1 || rect.left < -1) issues.push({index, problem:covered?'covered':'offscreen'});
    }
    return {overflow:Math.max(0,document.documentElement.scrollWidth-innerWidth), controls:controls.length, issues:issues.slice(0,12)};
  });
  const tree = await page.locator('body').ariaSnapshot();
  const roles = {};
  for (const [, role] of tree.matchAll(/- (button|link|textbox|spinbutton|checkbox|heading|table|combobox|navigation|searchbox)\b/g)) {
    roles[role] = (roles[role] || 0) + 1;
  }
  const image = await page.screenshot({type:'jpeg',quality:55,animations:'disabled',mask:[page.locator('input,textarea')]});
  return {...diagnostics,...layout, roles, image:image.length<=153600 ? image.toString('base64') : null};
};
