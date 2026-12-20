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


    state = {'text': '', 'revision': 0}

    def do_GET(self):
        self.respond(200, self.state)

    def do_PUT(self):
        update = self.read_json()
        if update['revision'] != self.state['revision']:
            self.respond(409, self.state)
            return
        self.state.update(text=update['text'], revision=self.state['revision'] + 1)
        self.respond(200, self.state)


HTTPServer((os.environ.get('HOST', '127.0.0.1'), int(os.environ.get('PORT', 18080))), Handler).serve_forever()
