"""Bounded development tools. The only executable inputs are approved entrypoints and fixed commands."""
from pathlib import Path
import base64
import hashlib
import json
import re
from tempfile import TemporaryDirectory

from .isolated import IsolationError, safe_name, write_workspace
from .module_links import link_issues
from .p0_review import review
from .protocol_eval import protocol_argv, validate_inputs
from .store import digest

# The bind mount stays immutable. Only this invocation can see the writable tmpfs copy.
_COPY = """import json,os,shutil
root='/tmp/src'
shutil.copytree('/work',root,copy_function=shutil.copyfile)
for current,dirs,files in os.walk(root):
    os.chmod(current,0o700)
os.chdir(root)
header=bytearray()
while True:
    c=os.read(0,1)
    if not c or c==b'\\n':break
    header.extend(c)
cmd=json.loads(header)
os.execvp(cmd[0],cmd)
"""
TOOLS = ('check','test','build','http','browser')

# Executed by Node only in the same isolated development container as the local service.
_LAUNCH = """
const {spawn} = require('node:child_process');
const {chromium} = require('playwright');
const [argv,plan] = JSON.parse(require('node:fs').readFileSync(0,'utf8'));
(async()=>{
  const child = spawn(argv[0],argv.slice(1),{stdio:'ignore',shell:false,
    env:{...process.env,HOST:'127.0.0.1',PORT:'18080'}});
  let browser;
  try {
    const origin='http://127.0.0.1:18080';
    for (let n=0;n<60;n++) {
      if (child.exitCode!==null) throw Error();
      const ok=await new Promise(resolve=>{
        const sock=require('node:net').connect(18080,'127.0.0.1');
        sock.once('connect',()=>{sock.destroy();resolve(true)});
        sock.once('error',()=>resolve(false));
      });
      if (ok) break;
      await new Promise(r=>setTimeout(r,100));
    }
    browser=await chromium.launch({chromiumSandbox:true,timeout:12000});
    const page=await browser.newPage({viewport:{width:plan.width,height:844},serviceWorkers:'block',acceptDownloads:false});
    process.stdout.write(JSON.stringify(await module.exports(page,origin,plan)));
  } finally {
    child.kill('SIGKILL');
    if (browser) await browser.close();
  }
})().catch(()=>{process.exitCode=1});
"""


def _browser_plan(text):
    try:
        plan = json.loads(text)
        if (set(plan)!={'path','width','steps'} or type(plan['width'])!=int or not 320<=plan['width']<=1440
                or not re.fullmatch(r'/[a-zA-Z0-9_./-]*',plan['path']) or plan['path'].startswith('//')
                or not isinstance(plan['steps'],list) or len(plan['steps'])>8):
            raise ValueError()
        for step in plan['steps']:
            if (not isinstance(step,list) or len(step)!=3 or step[0] not in ('fill','click','select','enter')
                    or not re.fullmatch(r"[a-zA-Z0-9_ .#=':\[\]()>-]{1,100}",step[1])
                    or not isinstance(step[2],str) or len(step[2])>180):
                raise ValueError()
        return plan
    except (ValueError,TypeError,KeyError,RecursionError) as exc:
        raise IsolationError('invalid browser development steps') from exc


def browser_summary(text, evidence_dir):
    """Never send screenshots, DOM values, console text or arbitrary container keys to the model."""
    data = json.loads(text)
    counts = ('width','errors','consoleErrors','blocked','controls','overflow')
    roles = ('button','link','textbox','spinbutton','checkbox','heading','table','combobox','navigation','searchbox')
    def number(v):
        return type(v)==int and 0<=v<=10**8
    if not isinstance(data,dict) or not all(number(data.get(k)) for k in counts):
        raise ValueError()
    clean = {k:data[k] for k in counts}
    clean['roles'] = {k:v for k,v in data['roles'].items() if k in roles and number(v)}
    clean['responses'] = [v for v in data['responses'][:30] if number(v)]
    clean['actions'] = [a for a in data['actions'][:8] if a in ('performed','no_observed_effect','not_actionable')]
    clean['issues'] = [{'index':i['index'],'problem':i['problem']} for i in data['issues'][:12]
                       if number(i['index']) and i['problem'] in ('covered','offscreen')]
    if data.get('image') and evidence_dir:
        raw = base64.b64decode(data['image'],validate=True)
        if len(raw)>153600 or not raw.startswith(b'\xff\xd8\xff') or not raw.endswith(b'\xff\xd9'):
            raise ValueError()
        name = 'dev-'+hashlib.sha256(raw).hexdigest()+'.jpg'
        try:
            with (Path(evidence_dir)/name).open('xb') as out:
                out.write(raw)
        except FileExistsError:
            pass
        clean['screenshot'] = name
    return clean


def _command(op, path, text, files, argv, protocol):
    if op=='browser' and protocol=='http' and path==argv[-1] and len(text)<=4096:
        probe = Path(__file__).resolve().parents[1]/'tools'/'page-observer.cjs'
        return ['node','-e',probe.read_text(encoding='utf-8')+_LAUNCH], json.dumps([argv,_browser_plan(text)])
    if op=='http' and protocol=='http' and path==argv[-1] and len(text)<=4096:
        try:
            steps = json.loads(text)
            validate_inputs('http',[{'input':steps}])
            return protocol_argv('http',argv), json.dumps(steps,allow_nan=False)
        except (ValueError,TypeError,RecursionError) as exc:
            raise IsolationError('invalid HTTP development steps') from exc
    if not text and path in files:
        if op=='test' and path.endswith('.py') and Path(path).name.startswith('test_'):
            return ['python','-B','-m','unittest',path], ''
        if op=='build':
            if path.endswith('.py'):
                return ['python','-I','-m','py_compile',path], ''
            if path.endswith(('.js','.mjs','.cjs')):
                return ['node','--check',path], ''
    raise IsolationError('invalid workspace action')


def _summary(result, op, files):
    """Reduce untrusted output to locations, exception classes and HTTP shapes. No raw logs."""
    text = result['output'][-16384:]
    report = {'exit_code':result['exit_code']}
    if op=='http' and not result['exit_code']:
        try:
            responses = json.loads(text)
            if isinstance(responses,list) and len(responses)<=12:
                report['responses'] = [
                    {'status':r['status'],'keys':sorted(k for k in r['body'] if
                      re.fullmatch('[A-Za-z_][A-Za-z0-9_]{0,47}',k))[:16] if isinstance(r.get('body'),dict) else []}
                    for r in responses if isinstance(r,dict) and type(r.get('status')) is int]
        except (ValueError,RecursionError):
            report['response_unreadable'] = True
    frames = re.findall(r'File "(?:(?:/tmp/src|/work)/)?([a-zA-Z0-9_./-]+)", line (\d{1,7})',text)
    report['locations'] = [{'file':path,'line':int(line)} for path,line in frames if path in files][-4:]
    report['errors'] = re.findall(r'(?m)^(AssertionError|TypeError|ImportError|ModuleNotFoundError|KeyError|'
                                  r'ValueError|SyntaxError|IndentationError|AttributeError|NameError|'
                                  r'sqlite3\.(?:IntegrityError|OperationalError))\b',text)[-4:]
    hint = re.search(r'SAITU_DIAGNOSTIC:(server_exited|server_not_ready|http_timeout|invalid_http_response|invalid_http_binding)',text)
    if hint:
        report['reason'] = hint[1]
    return report


def observe(files, action, argv, protocol, runner=None, gate=None, evidence_dir=None):
    if (not isinstance(action,dict) or set(action)!={'op','path','match','text'}
            or not all(isinstance(x,str) for x in action.values()) or action['match']
            or action['op'] not in TOOLS):
        raise IsolationError('invalid workspace action')
    op, path, text = action['op'], str(safe_name(action['path'])), action['text']
    if path not in files or op=='check' and text:
        raise IsolationError('invalid workspace action')
    if gate:
        gate()
    with TemporaryDirectory(prefix='saitu-dev-') as tmp:
        root = Path(tmp)/'workspace'
        manifest = write_workspace(root,files)
        audit = review(root,manifest)
        result = dict(op=op,path=path,source=digest(manifest),findings=audit['findings'][:5],
                      interfaces=link_issues(files)[:4])
        if op=='check':
            result['static_passed'] = audit['passed']
        else:
            command, stdin = _command(op,path,text,files,argv,protocol)
            if not audit['passed']:
                result['blocked'] = 'static_policy'
            elif runner is None:
                result['blocked'] = 'isolated_runner_unavailable'
            else:
                raw = runner.run(root,['python','-I','-c',_COPY],json.dumps(command)+'\n'+stdin,gate=gate)
                if op=='browser':
                    result['exit_code'] = raw['exit_code']
                    if raw['exit_code']:
                        result['reason'] = 'browser_or_service_unavailable'
                    else:
                        try:
                            result.update(browser_summary(raw['output'],evidence_dir))
                        except (ValueError,KeyError,TypeError,AttributeError,RecursionError):
                            result['reason'] = 'invalid_browser_result'
                else:
                    result.update(_summary(raw,op,files))
        if gate:
            gate()
        return result
