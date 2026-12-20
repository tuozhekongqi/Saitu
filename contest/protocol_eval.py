"""Real HTTP/SQL protocol harnesses. Run only inside Docker for candidate code.
The host holds expected results; the in-container harness receives inputs only.
"""
import json
from pathlib import Path
from .http_session import validate_http
from .isolated import DockerRunner,independent_acceptance,safe_name,IsolationError
from .p0_review import manifest,review
from .store import digest

HTTP_HARNESS = Path(__file__).with_name('http_session.py').read_text(encoding='utf-8') + r'''
import sys,json,time,socket,subprocess,http.client,os,re,threading,tempfile
from html.parser import HTMLParser
x=json.load(sys.stdin.buffer);cmd=json.loads(sys.argv[1]);out=[]
bindings=Bindings(x)
def pairs(items):
 result={}
 for k,v in items:
  if k in result:raise ValueError('duplicate JSON key')
  result[k]=v
 return result
def constant(v):raise ValueError('nonstandard JSON constant')
class Outline(HTMLParser):
 def __init__(self):
  super().__init__()
  self.data={'lang':'','title':'','headings':[],'labels':[],'forms':[],'viewport':False}
  self.capture=None
  self.text=[]
 def handle_starttag(self,tag,attrs):
  a=dict(attrs)
  if tag=='html':self.data['lang']=a.get('lang','')
  if tag=='meta' and a.get('name')=='viewport':self.data['viewport']='width=device-width' in a.get('content','')
  if tag=='form':self.data['forms'].append({'action':a.get('action',''),'method':a.get('method','get').lower()})
  if tag in ('title','h1','label'):self.capture=tag;self.text=[]
 def handle_data(self,text):
  if self.capture:self.text.append(text)
 def handle_endtag(self,tag):
  if tag!=self.capture:return
  text=' '.join(''.join(self.text).split())
  if tag=='title':self.data['title']=text
  else:self.data['headings' if tag=='h1' else 'labels'].append(text)
  self.capture=None
stderr_lock=threading.Lock()
stderr_tail=bytearray()
stderr_size=0
env=dict(os.environ,PORT='18080',HOST='127.0.0.1',PYTHONDONTWRITEBYTECODE='1')
# Match the HTTP server's POSIX TIME_WAIT handling, but reject a live listener.
try:
 with socket.create_server(('127.0.0.1',18080)):pass
except OSError:raise SystemExit('SAITU_DIAGNOSTIC:server_not_ready')
database=tempfile.TemporaryDirectory()
env['SAITU_APP_DB']=os.path.join(database.name,'case.sqlite3')
p=subprocess.Popen(cmd,stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,bufsize=0,env=env)
def capture_stderr():
 global stderr_size
 with p.stderr as stream:
  while block:=stream.read(4096):
   with stderr_lock:
    stderr_size+=len(block)
    stderr_tail.extend(block)
    if len(stderr_tail)>8192:del stderr_tail[:-8192]
stderr_thread=threading.Thread(target=capture_stderr,daemon=True)
stderr_thread.start()
def fail(reason,offset=0):
 stderr_thread.join(.05)
 with stderr_lock:
  count=min(len(stderr_tail),max(0,stderr_size-offset))
  tail=bytes(stderr_tail[-count:]).decode('utf-8','replace') if count else ''
 kind=r'(?:UnboundLocalError|NameError|ModuleNotFoundError|ImportError|TypeError|KeyError|ValueError|SyntaxError|IndentationError|OperationalError|IntegrityError|FileNotFoundError|PermissionError|AttributeError|IndexError|ZeroDivisionError)'
 frames=r'(?m)^  File "(?:/work/|/tmp/src/)([A-Za-z0-9_.\-/]+)", line ([0-9]{1,7})[^\n]*\n'
 errors=list(re.finditer(r'(?m)^('+kind+r')(?::[^\n]*)?$',tail))
 if errors:
  last=errors[-1]
  location=list(re.finditer(frames,tail[:last.start()]))
  if location:
   file,line=location[-1].groups()
   reason+=':'+last.group(1)+':'+file+':'+line
 raise SystemExit('SAITU_DIAGNOSTIC:'+reason)
try:
 for i in range(60):
  if p.poll() is not None:fail('server_exited')
  try:
   with socket.create_connection(('127.0.0.1',18080),timeout=.2):break
  except OSError:time.sleep(.1)
 else:fail('server_not_ready')
 for r in x:
  with stderr_lock:offset=stderr_size
  c=http.client.HTTPConnection('127.0.0.1',18080,timeout=3)
  try:
   body,headers=bindings.request(r)
   c.request(r['method'],r['path'],body,headers)
   s=c.getresponse();raw=s.read(65537)
   if len(raw)>65536:raise ValueError('response too large')
   if r.get('response')=='html':
    if s.headers.get_content_type()!='text/html':raise ValueError('expected HTML')
    parser=Outline();parser.feed(raw.decode('utf-8'));parser.close();body=parser.data
   else:body=json.loads(raw,object_pairs_hook=pairs,parse_constant=constant) if raw else None
   try: body=bindings.response(r,s.status,body)
   except (ValueError,RecursionError):fail('invalid_http_binding')
   out.append({'status':s.status,'body':body})
  except TimeoutError:
   fail('http_timeout',offset)
  except (ValueError,http.client.HTTPException,OSError):
   fail('invalid_http_response',offset)
  finally:c.close()
 try: bindings.check_output(out)
 except (ValueError,RecursionError):fail('invalid_http_binding')
 print(json.dumps(out,allow_nan=False))
finally:
 p.terminate()
 try:p.wait(timeout=1)
 except subprocess.TimeoutExpired:p.kill();p.wait()
 stderr_thread.join(.25)
 database.cleanup()
'''
SQL_HARNESS = r'''
import sys,json,sqlite3
from pathlib import Path
x=json.load(sys.stdin);db=sqlite3.connect(':memory:');db.executescript(x['setup']);db.execute('PRAGMA query_only=ON');db.execute('PRAGMA trusted_schema=OFF')
allowed={sqlite3.SQLITE_SELECT,sqlite3.SQLITE_READ,sqlite3.SQLITE_FUNCTION,sqlite3.SQLITE_RECURSIVE}
def auth(op,a,b,c,d):
 if op not in allowed or (op==sqlite3.SQLITE_FUNCTION and str(b).lower() in ('load_extension','readfile','writefile')):return sqlite3.SQLITE_DENY
 return sqlite3.SQLITE_OK
db.set_authorizer(auth);count=0
def limit():
 global count
 count+=1
 return int(count>1000)
db.set_progress_handler(limit,1000);q=Path(sys.argv[1]).read_text();rows=db.execute(q,x.get('params',[])).fetchmany(1001)
if len(rows)>1000:raise ValueError('result too large')
print(json.dumps(rows,allow_nan=False))
'''

def protocol_argv(protocol,argv):
    if protocol=='http':
        if not isinstance(argv,list) or not argv or any(not isinstance(x,str) or not x or '\x00' in x for x in argv) or len(json.dumps(argv))>4000:raise ValueError('invalid server argv')
        return ['python','-I','-c',HTTP_HARNESS,json.dumps(argv)]
    if protocol=='sql':
        if not isinstance(argv,list) or len(argv)!=1:raise ValueError('SQL file required')
        return ['python','-I','-c',SQL_HARNESS,str(safe_name(argv[0]))]
    raise ValueError('unknown protocol')

def validate_inputs(protocol,cases):
    for c in cases:
        x=c['input']
        if protocol=='http':
            if 'expected' in c and c['expected'] is None:
                raise ValueError('missing HTTP responses')
            validate_http(x,c.get('expected'))
        elif protocol=='sql':
            if not isinstance(x,dict) or set(x)-{'setup','params'} or not isinstance(x.get('setup'),str) or len(x['setup'])>50000 or not isinstance(x.get('params',[]),(list,dict)):raise ValueError('invalid SQL fixture')
        else:raise ValueError('unknown protocol')

def evaluate_protocol(workspace,image,protocol,argv,cases,*,runner_factory=DockerRunner):
    from .isolated import validate_cases
    validate_cases(cases);validate_inputs(protocol,cases);command=protocol_argv(protocol,argv)
    before=manifest(workspace);audit=review(workspace,before);report={'passed':False,'checks':[]}
    if audit['passed']:
        runner=runner_factory(image);runner.preflight();report=independent_acceptance(runner,workspace,command,cases,expected_manifest=before)
    intact=manifest(workspace)==before
    return {'protocol':protocol,'basis':digest({'protocol':protocol,'image':image,'argv':argv,'cases':cases}),'manifest':before,'audit':audit,'acceptance':report,'passed':audit['passed'] and intact and report['passed'],'integrity':intact,'scope':'isolated real protocol; expected answers compared by host, not included in harness inputs'}


def evaluation_command(protocol, argv):
    """Translate the operator-approved public entrypoint to a trusted harness.
    Never pass the generated harness or private cases to the development model.
    """
    if protocol == 'json':
        return argv
    return protocol_argv(protocol, argv)


def developer_requirements(protocol):
    descriptions = {
        'json': ('Decode ONE JSON value from stdin, including strings, arrays, numbers and null. '
                 'In Python use json.load(sys.stdin) and json.dump(result, sys.stdout). '
                 'Treat "read a string/list" as its decoded JSON type. No raw lines, argv, prompts or examples. '
                 'Write exactly one JSON result to stdout. '
                 'Exit with status 0 after every contract-defined result, including expected validation errors.'),
        'http': ('Implement a JSON HTTP service. Listen on 127.0.0.1:18080, respect PORT and HOST. '
                 'The entrypoint starts the service. Preserve EXACT labels, title, form method, action, field '
                 'counts and JSON field names. For an unspecified single complex form field, support a full JSON '
                 'request object as well as the human format. Intercept form submit, preventDefault, fetch JSON, '
                 'render success and validation errors in a visible live region without leaving the HTML page. '
                 'Use raw Python strings for embedded JS to preserve escapes. No external network.'),
        'sql': 'Provide the SQL query file at the declared entrypoint path. It must contain a single read-only SQLite query, using bound parameters where required. The evaluator supplies the database; do not implement a separate program.',
    }
    try:
        return descriptions[protocol]
    except KeyError as exc:
        raise ValueError('unknown evaluation protocol') from exc
