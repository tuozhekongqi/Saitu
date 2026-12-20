import test from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs/promises';
import os from 'node:os';
import path from 'node:path';
import { spawn } from 'node:child_process';
import { createServer } from 'node:http';
import { fileURLToPath } from 'node:url';
import { makeCases, matchesContract, referenceResult } from '../tools/verify-artifact.mjs';

const root = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const correct = await fs.readFile(path.join(root, 'tests/fixtures/schedule-correct.html'), 'utf8');

async function verify(t, html) {
  const temp = await fs.mkdtemp(path.join(os.tmpdir(), 'contest-verifier-test-'));
  t.after(() => fs.rm(temp, { recursive: true, force: true }));
  const artifact = path.join(temp, 'artifact'), output = path.join(temp, 'evidence');
  await fs.mkdir(artifact);
  await fs.writeFile(path.join(artifact, 'index.html'), html);
  await fs.writeFile(path.join(artifact, 'README.md'), 'Synthetic verifier test fixture. Not a generated competition artifact.');
  const child = spawn(process.execPath, [path.join(root, 'tools/verify-artifact.mjs'), artifact, output], { cwd: root, windowsHide: true, stdio: ['ignore', 'pipe', 'pipe'] });
  let stdout = '', stderr = '';
  child.stdout.on('data', d => stdout += d); child.stderr.on('data', d => stderr += d);
  const code = await new Promise((resolve, reject) => { child.once('close', resolve); child.once('error', reject); });
  assert.equal(code, 0, stderr);
  const report = JSON.parse(stdout);
  assert.deepEqual(report, JSON.parse(await fs.readFile(path.join(output, 'validation.json'), 'utf8')));
  return { report, output };
}

test('oracle checks half-open intervals and rejects mixed invalid inputs', () => {
  const a = { id:'a',name:'数学',day:1,start:'09:00',end:'10:00' };
  assert.deepEqual(referenceResult([a, {...a,id:'b',start:'10:00',end:'11:00'}]).conflicts, []);
  assert.equal(referenceResult([a,{...a,id:'b',day:true}]).valid,false);
  assert.equal(matchesContract({valid:false,conflicts:[],errors:['problem']},{valid:false}),true);
  assert.equal(matchesContract({valid:false,conflicts:[{a:'a',b:'b'}],errors:['problem']},{valid:false}),false);
  assert.equal(matchesContract({valid:false,conflicts:[],errors:[]},{valid:false}),false);
  assert.equal(makeCases().length,78);
  assert.deepEqual(makeCases(),makeCases());
});

test('known correct fixture passes actual browser checks and produces screenshots', {timeout:60_000}, async t => {
  const {report,output} = await verify(t,correct);
  assert.equal(report.passed,true,JSON.stringify(report.checks.filter(c=>!c.passed)));
  assert.ok(report.browser_version);
  assert.equal(report.isolation.chromium_sandbox,true);
  assert.equal(report.checks.filter(c=>c.name.startsWith('logic:')).length,78);
  assert.deepEqual(report.screenshots,['desktop.png','mobile.png']);
  assert.ok((await fs.stat(path.join(output,'desktop.png'))).size > 100);
});

test('wrong boundary behavior is rejected, even if the page says success', {timeout:60_000}, async t => {
  const html=correct.replace('a.start < b.end && b.start < a.end','a.start <= b.end && b.start <= a.end');
  const {report}=await verify(t,html);
  assert.equal(report.passed,false);
  assert.equal(report.checks.find(c=>c.name==='logic:adjacent-half-open').passed,false);
});

test('external fetch is blocked and reported instead of reaching a local service', {timeout:60_000}, async t => {
  let requests=0;
  const trap=createServer((req,res)=>{requests++;res.end('must not be reached');});
  await new Promise(resolve=>trap.listen(0,'127.0.0.1',resolve));
  t.after(()=>new Promise(resolve=>trap.close(resolve)));
  const html=correct.replace('</script>',`fetch('http://127.0.0.1:${trap.address().port}/secret').catch(()=>{});\n</script>`);
  const {report}=await verify(t,html);
  assert.equal(report.passed,false);
  assert.equal(report.checks.find(c=>c.name==='network:no-external-dependencies').passed,false);
  assert.ok(report.network.csp_violations.length + report.network.blocked_requests.length > 0);
  assert.equal(requests,0,'No browser request reached the real loopback trap server');
});

test('hung generated JavaScript yields a failed report within a bounded time', {timeout:60_000}, async t => {
  const start=Date.now();
  const html=correct.replace("const fail = () =>", "while(true){}; const fail = () =>");
  const {report}=await verify(t,html);
  assert.equal(report.passed,false);
  assert.ok(report.checks.some(c=>!c.passed));
  assert.ok(Date.now()-start < 55_000);
});
