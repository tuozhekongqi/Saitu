"""Real Docker HTTP and SQLite integration; fail closed when Docker unavailable."""
import json,sys,tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from contest.isolated import write_workspace
from contest.protocol_eval import evaluate_protocol

def main():
    image=sys.argv[1]
    with tempfile.TemporaryDirectory() as d:
        root=Path(d);sql=root/'sql';http=root/'http'
        write_workspace(sql,{'README.md':'Run a SELECT query against an in-memory fixture.','query.sql':'SELECT sum(n) FROM t'})
        # Non-root container must be able to traverse source mount (Docker mounts the workspace itself).
        write_workspace(http,{'README.md':'Serve a JSON health response on port 18080.','app.py':'''from http.server import BaseHTTPRequestHandler,HTTPServer
class H(BaseHTTPRequestHandler):
 def do_GET(self):
  self.send_response(200);self.end_headers();self.wfile.write(b'{"ok":true}')
HTTPServer(('127.0.0.1',18080),H).serve_forever()
'''})
        reports=[evaluate_protocol(sql,image,'sql',['query.sql'],[{'id':'sum','input':{'setup':'CREATE TABLE t(n); INSERT INTO t VALUES (1),(2);'},'expected':[[3]]}]),evaluate_protocol(http,image,'http',['python','app.py'],[{'id':'health','input':[{'method':'GET','path':'/health'}],'expected':[{'status':200,'body':{'ok':True}}]}])]
        print(json.dumps(reports,indent=2));return int(not all(x['passed'] for x in reports))
if __name__=='__main__':raise SystemExit(main())
