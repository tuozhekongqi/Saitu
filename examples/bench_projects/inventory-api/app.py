"""Trusted reference: in-memory idempotent inventory transaction API."""
from http.server import BaseHTTPRequestHandler, HTTPServer
import json

class Handler(BaseHTTPRequestHandler):
    balance = 0
    events = {}

    def reply(self, status, body):
        raw = json.dumps(body).encode()
        self.send_response(status)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        if self.path == '/inventory':
            self.reply(200, {'stock': self.balance})
        else:
            self.reply(404, {'error': 'not_found'})

    def do_POST(self):
        if self.path != '/events':
            self.reply(404, {'error': 'not_found'})
            return
        try:
            size = int(self.headers.get('Content-Length', '0'))
            if not 0 < size <= 4096:
                raise ValueError()
            x = json.loads(self.rfile.read(size))
            if not isinstance(x, dict) or set(x) != {'id', 'delta'} or not isinstance(x['id'], str) or not x['id'] or type(x['delta']) is not int:
                raise ValueError()
        except (ValueError, TypeError):
            self.reply(400, {'error': 'invalid_event'})
            return
        cls = type(self)
        if x['id'] in cls.events:
            if cls.events[x['id']] != x['delta']:
                self.reply(409, {'error': 'id_conflict'})
            else:
                self.reply(200, {'stock': cls.balance, 'duplicate': True})
        elif cls.balance + x['delta'] < 0:
            self.reply(409, {'error': 'insufficient_stock'})
        else:
            cls.balance += x['delta']
            cls.events[x['id']] = x['delta']
            self.reply(201, {'stock': cls.balance, 'duplicate': False})

if __name__ == '__main__':
    HTTPServer(('127.0.0.1', 18080), Handler).serve_forever()
