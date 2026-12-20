"""Worker-only HTTP listener; intentionally no bootstrap, admin or project endpoints."""
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json
from .store import FlowError

class WorkerServer(ThreadingHTTPServer):
    daemon_threads=True
    def __init__(self,port,dispatch):
        self.dispatch=dispatch;super().__init__(('127.0.0.1',port),Handler)

class Handler(BaseHTTPRequestHandler):
    def setup(self):super().setup();self.connection.settimeout(20)
    def log_message(self,*args):pass
    def send_json(self,status,obj):
        b=json.dumps(obj,ensure_ascii=False).encode();self.send_response(status);self.send_header('Content-Type','application/json');self.send_header('Content-Length',str(len(b)));self.send_header('Cache-Control','no-store');self.end_headers();self.wfile.write(b)
    def do_GET(self):self.send_json(404,{'error':'worker-only service'})
    def do_POST(self):
        try:
            if self.path not in ('/api/worker/claim','/api/worker/heartbeat','/api/worker/finish'):return self.send_json(404,{'error':'worker-only service'})
            if self.headers.get('Host') not in {f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'} or self.headers.get('Origin') or self.headers.get('Sec-Fetch-Site')=='cross-site':raise FlowError('HOST','Invalid worker host',403)
            d=self.server.dispatch;worker=self.headers.get('X-Saitu-Worker','');token=self.headers.get('X-Saitu-Worker-Token','')
            with d.store.read() as db:d._auth(db,worker,token)
            if self.headers.get_content_type()!='application/json' or self.headers.get('Transfer-Encoding'):raise ValueError('JSON required')
            n=int(self.headers.get('Content-Length','0'));limit=4000000 if self.path.endswith('/finish') else 65536
            if not 0<n<=limit:raise ValueError('request size')
            raw=self.rfile.read(n)
            if len(raw)!=n:raise ValueError('incomplete request')
            b=json.loads(raw)
            if not isinstance(b,dict):raise ValueError('object required')
            if self.path.endswith('/claim'):return self.send_json(200,{'assignment':d.claim(worker,token)})
            if self.path.endswith('/heartbeat'):d.heartbeat(worker,token,b.get('id'),b.get('fence'))
            else:d.finish(worker,token,b.get('id'),b.get('fence'),b.get('candidate'))
            return self.send_json(200,{'ok':True})
        except FlowError as exc:self.send_json(exc.status,{'error':exc.code})
        except (ValueError,TypeError,KeyError):self.send_json(400,{'error':'invalid request'})
        except Exception:self.send_json(500,{'error':'internal; reconcile before retry'})
