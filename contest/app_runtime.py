"""Loopback-only preview for the compiled kit. Run in a private directory."""
import argparse
import getpass
from html import escape
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path

from saitu_domain import DESIGN, application
from saitu_forms import FORM_SCRIPT

PAGE = """<!doctype html><html lang="zh-CN"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title><style>
:root{--ink:#172d3c;--faint:#506574;--line:#cfdddf;--paper:#f3f7f7;--accent:#006b64;--wash:#daefeb;
font:16px/1.55 "Microsoft YaHei UI",system-ui,sans-serif;color:var(--ink);background:var(--paper)}
*{box-sizing:border-box}body{margin:0}header{display:flex;align-items:center;justify-content:space-between;
padding:18px max(5vw,(100vw - 1170px)/2);gap:12px;background:var(--ink);color:white;flex-wrap:wrap}
strong,h1,h2{font-family:"Microsoft YaHei",sans-serif;letter-spacing:.025em}
strong{font-size:1.2rem;overflow-wrap:anywhere}strong:before{content:"";display:inline-block;width:14px;height:17px;
margin-right:.8rem;border:2px solid white;border-radius:2px;box-shadow:4px 4px var(--accent);vertical-align:-2px}
main{margin:auto;width:min(90%,1170px);padding-bottom:5vh}
#status{min-height:1.55em;color:var(--accent);font-size:.93rem}#status[data-error="1"]{color:#a02e1d}
#access:not(:empty){max-width:410px;margin:5vh auto;border-top:5px solid var(--accent)}
h1{font-size:1.6rem;margin:0 0 18px}h2{font-size:1.15rem;margin:0 0 16px}
#workspace{display:grid;grid-template-columns:minmax(0,1fr) minmax(280px,30%);gap:20px;align-items:start}
#workspace>:only-child{grid-column:1/-1}
#access:not(:empty),#workspace>section{padding:clamp(16px,2vw,28px);background:white;border-radius:10px;
box-shadow:0 4px 14px #172d3c0a;min-width:0}
nav{display:flex;gap:10px;flex-wrap:wrap;margin-bottom:18px}
dialog{width:min(92vw,460px);max-height:90dvh;border:0;border-radius:12px;color:var(--ink);padding:clamp(18px,4vw,28px)}
dialog::backdrop{background:#12233788}
dialog>div:first-child{display:flex;align-items:center;justify-content:space-between;gap:16px;margin-bottom:20px}
dialog h2{margin:0;overflow-wrap:anywhere}dialog>div button{background:var(--wash);color:var(--accent);flex:none}
dialog h2 small{display:block;font-size:.82rem;color:var(--faint);font-weight:400;margin-top:2px}
dialog [role=status]:not(:empty){color:#932513;margin-top:14px;font-size:.93rem}
nav button:not([aria-current]),#user button,#access button+button{background:var(--wash);color:var(--accent)}
label{display:block;font-weight:600;font-size:.94rem}input,select,textarea,button{font:inherit;
border:1px solid var(--line);border-radius:6px;min-height:42px;padding:7px 12px;max-width:100%}
input:not([type=checkbox]),select,textarea{width:100%;margin:5px 0 16px;background:white;color:var(--ink)}
button{background:var(--accent);border-color:transparent;color:white;cursor:pointer;font-weight:600;font-size:.92rem}
button:hover:enabled{filter:brightness(.91)}button:disabled{background:var(--paper);color:var(--faint);cursor:default}
button+button,#user button{margin-left:10px}input:focus-visible,button:focus-visible,select:focus-visible{outline:3px solid #cc8508;outline-offset:2px}
form:has(input[type=search]){display:flex;align-items:center;gap:10px;margin-bottom:18px}
input[type=search]{flex:1;min-width:0;margin:0}.scroll{overflow:auto;max-width:100%;margin-bottom:18px}
table{width:100%;border-collapse:collapse;white-space:nowrap;text-align:left}
th,td{padding:12px 14px;border-bottom:1px solid var(--line);font-size:.92rem}
th{background:var(--paper);color:var(--faint)}td:first-child{font-family:Consolas,monospace;font-weight:600}
td:nth-child(2){color:var(--accent)}td[colspan]{text-align:center;padding:36px;color:var(--faint)}
.scroll+div{display:flex;align-items:center;gap:8px;justify-content:space-between;flex-wrap:wrap;font-size:.86rem;color:var(--faint)}
@media(max-width:810px){#workspace{grid-template-columns:minmax(0,1fr)}#access:not(:empty){margin-top:1em}
.scroll+div span{order:-1;width:100%}#user{font-size:.87rem}}
</style><header><strong id="title">__TITLE__</strong><span id="user"></span></header>
<main><p id="status" role="status"></p><section id="access" data-register="__REGISTER__"></section><nav aria-label="业务分类"></nav>
<section id="workspace"></section></main><script src="/forms.js"></script><script src="/panel.js"></script></html>"""


def serve(app, port):
    title = escape(' · '.join(e['name'] for e in DESIGN['entities'][:3]))
    page = PAGE.replace('__REGISTER__','yes' if DESIGN['execution']['registration'] else 'no')
    scripts = {'/':('text/html',page.replace('__TITLE__',title)),
               '/forms.js':('text/javascript',FORM_SCRIPT.strip().removeprefix('<script>').removesuffix('</script>')),
               '/panel.js':('text/javascript',Path(__file__).with_name('saitu_panel.js').read_text(encoding='utf-8'))}

    class Handler(BaseHTTPRequestHandler):
        timeout = 10

        def log_message(self,*args):
            pass

        def reply(self, code, body, content_type='application/json'):
            raw = (body if isinstance(body,str) else json.dumps(body,ensure_ascii=False,allow_nan=False)).encode()
            self.send_response(code)
            self.send_header('Content-Type',content_type+'; charset=utf-8')
            self.send_header('Content-Length',str(len(raw)))
            self.send_header('Cache-Control','no-store')
            self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; style-src 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers()
            self.wfile.write(raw)

        def local(self):
            host = self.headers.get('Host','')
            port = self.server.server_port
            return (host in (f'127.0.0.1:{port}',f'localhost:{port}')
                    and self.headers.get('Origin','http://'+host)=='http://'+host)

        def do_GET(self):
            if not self.local() or self.path not in scripts:
                return self.reply(404,dict(code='PATH',error='页面不存在'))
            mime, data = scripts[self.path]
            self.reply(200,data,mime)

        def do_POST(self):
            try:
                if (not self.local() or not self.path.startswith('/api/') or self.headers.get_content_type()!='application/json'
                        or self.headers.get('Transfer-Encoding') or len(self.headers.get_all('Content-Length',[]))!=1):
                    raise ValueError()
                size = int(self.headers['Content-Length'])
                if not 1<=size<=131072:
                    raise ValueError()
                def distinct(items):
                    if len(dict(items))!=len(items):
                        raise ValueError()
                    return dict(items)
                body = json.loads(self.rfile.read(size).decode(),object_pairs_hook=distinct)
                json.dumps(body,allow_nan=False,ensure_ascii=False).encode()
            except (ValueError,RecursionError):
                return self.reply(400,dict(code='REQUEST',error='请检查来源、请求格式和大小'))
            token = self.headers.get('Authorization','')
            self.reply(*app.dispatch(self.path[5:],body,token[7:] if token.startswith('Bearer ') else None))

    with ThreadingHTTPServer(('127.0.0.1',port),Handler) as server:
        print(f'http://127.0.0.1:{server.server_port}',flush=True)
        server.serve_forever()


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--db',default=os.getenv('SAITU_APP_DB','business.sqlite3'))
    parser.add_argument('--port',default=int(os.getenv('PORT','8181')),type=int)
    group = parser.add_mutually_exclusive_group()
    group.add_argument('--migrate',action='store_true')
    group.add_argument('--provision',nargs=2,metavar=('USERNAME','ROLE'))
    group.add_argument('--role',nargs=2,metavar=('USERNAME','ROLE'))
    args = parser.parse_args()
    app = application(args.db,migrate=args.migrate)
    if args.provision:
        app.provision(*args.provision,getpass.getpass('Password: '))
    elif args.role:
        app.provision(*args.role)
    elif not args.migrate:
        serve(app,args.port)
