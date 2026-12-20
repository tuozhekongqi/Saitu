// Only the captured document and script bodies supplied by the source reader
// may load. The browser never needs an account, cookies or direct network.
const chunks = [];
for await (const chunk of process.stdin) chunks.push(chunk);
const {url, html, assets} = JSON.parse(Buffer.concat(chunks).toString('utf8'));
const policy = "default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; connect-src 'none'; worker-src 'none'; frame-src 'none'; form-action 'none'; base-uri 'none'";
const options = {headless:true, chromiumSandbox:true, timeout:10000,
  args:['--proxy-server=http://127.0.0.1:9','--proxy-bypass-list=<-loopback>','--disable-quic','--force-webrtc-ip-handling-policy=disable_non_proxied_udp']};
let browser;
let failure = 'PLAYWRIGHT_UNAVAILABLE';
try {
  const { chromium } = await import('playwright');
  failure = 'CHROMIUM_UNAVAILABLE';
  try {
    browser = await chromium.launch(process.env.SAITU_CHROMIUM === 'playwright' ? options : {...options,channel:'chrome'});
  } catch (error) {
    if (process.env.SAITU_CHROMIUM === 'playwright' || !/not found|doesn't exist/i.test(String(error))) throw error;
    browser = await chromium.launch(options);
  }
  failure = 'RENDER_INCOMPLETE';
  const context = await browser.newContext({serviceWorkers:'block',acceptDownloads:false});
  await context.setOffline(true);
  await context.routeWebSocket('**/*', ws=>ws.close());
  let documentSent = false;
  let missingScript = false;
  await context.route('**/*', route=>{
    const r=route.request();
    if (r.method()==='GET' && !documentSent && r.resourceType()==='document' && r.url()===url) {
      documentSent=true;
      return route.fulfill({contentType:'text/html; charset=utf-8',headers:{'Content-Security-Policy':policy},body:html});
    }
    if (r.method()==='GET' && r.resourceType()==='script' && Object.hasOwn(assets,r.url())) {
      return route.fulfill({contentType:'text/javascript',body:Buffer.from(assets[r.url()],'base64')});
    }
    if (['script','xhr','fetch'].includes(r.resourceType())) missingScript=true;
    return route.abort();
  });
  const page=await context.newPage();
  let scriptError=false;
  page.on('pageerror',()=>{scriptError=true});
  await page.addInitScript(()=>{
    window.__saituBlockedContent=false;
    document.addEventListener('securitypolicyviolation',event=>{
      if (['connect-src','script-src','script-src-elem','frame-src','worker-src'].includes(event.violatedDirective))
        window.__saituBlockedContent=true;
    });
  });
  await page.goto(url,{waitUntil:'load',timeout:6500});
  await page.waitForFunction(()=>document.body?.innerText.trim().length>0,null,{timeout:2500});
  // Wait for async hydration and require a stable text snapshot.
  let prior='',stable=0;
  for(let i=0;i<12 && stable<3;i++){
    await page.waitForTimeout(200);
    const text=await page.locator('body').innerText();
    stable=text===prior?stable+1:0;
    prior=text;
  }
  if(stable<3||missingScript||scriptError||page.url()!==url||await page.evaluate(()=>window.__saituBlockedContent)) throw Error('incomplete');
  if(await page.locator('input[type=password]').count()) throw Error('login');
  const result=await page.evaluate(()=>{
    const root=document.querySelector('main,article,[role=main]')||document.body;
    return {title:document.title,text:root.innerText};
  });
  if(!result.text.trim()||result.text.length>50000) throw Error('length');
  process.stdout.write(JSON.stringify(result));
} catch {
  process.stderr.write(failure);
  process.exitCode=1;
} finally {
  await browser?.close();
}
