import json
import os
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import urlsplit

class Handler(BaseHTTPRequestHandler):
    def respond(self, status, data, mime='application/json'):
        body = (json.dumps(data) if mime == 'application/json' else data).encode('utf-8')
        self.send_response(status)
        self.send_header('Content-Type', mime + '; charset=utf-8')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def read_json(self):
        return json.loads(self.rfile.read(int(self.headers['Content-Length'])))


    def do_GET(self):
        english = urlsplit(self.path).path == '/en'
        language, title, label = ('en', 'Intake', 'Display name') if english else ('zh-CN', '登记', '显示名')
        self.respond(200, f"""<!doctype html><html lang="{language}"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width"><title>{title}</title></head><body>
<h1>{title}</h1><form action="/intake" method="post"><label for="name">{label}</label>
<input id="name" name="name"><button type="submit">{title}</button></form></body></html>""", 'text/html')


HTTPServer((os.environ.get('HOST', '127.0.0.1'), int(os.environ.get('PORT', 18080))), Handler).serve_forever()
