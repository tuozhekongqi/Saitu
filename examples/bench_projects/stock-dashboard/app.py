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


    stock = 0

    def do_GET(self):
        if self.path == '/':
            self.respond(200, f"""<!doctype html><html lang="en"><head><meta name="viewport" content="width=device-width">
<title>Stock dashboard</title></head><body><h1>Stock dashboard</h1><output>{Handler.stock}</output></body></html>""", 'text/html')
        else:
            self.respond(200, {'stock': Handler.stock})

    def do_POST(self):
        next_stock = Handler.stock + self.read_json()['delta']
        if next_stock < 0:
            self.respond(409, {'stock': Handler.stock})
        else:
            Handler.stock = next_stock
            self.respond(200, {'stock': Handler.stock})


HTTPServer((os.environ.get('HOST', '127.0.0.1'), int(os.environ.get('PORT', 18080))), Handler).serve_forever()
