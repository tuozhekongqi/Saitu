"""Timing and interruption for one bounded model HTTP request."""
from contextvars import copy_context
from http.client import HTTPConnection, HTTPSConnection
import socket
import threading
import time
from urllib.error import HTTPError
from urllib.request import HTTPHandler, HTTPSHandler


class ModelTransportError(TimeoutError):
    def __init__(self, diagnostic, trace):
        super().__init__(diagnostic)
        self.diagnostic = diagnostic
        self.trace = trace


class RequestProgress:
    def __init__(self, options, trace):
        self.options = options
        self.trace = trace
        self.started = self.changed = time.monotonic()
        self.phase = 'connecting'
        self.socket = None
        self.closed = False
        self.done = threading.Event()
        self.lock = threading.Lock()
        self.value = self.error = None

    def attach(self, sock):
        with self.lock:
            if self.closed:
                sock.close()
                raise TimeoutError('expired connection')
            self.socket = sock
            self.phase = 'waiting_headers'
            self.changed = time.monotonic()
        return sock

    def headers(self):
        self._advance('waiting_first_token')

    def token(self):
        self._advance('streaming')

    def _advance(self, phase):
        with self.lock:
            self.changed = time.monotonic()
            self.trace.setdefault(phase + '_seconds', round(self.changed - self.started, 3))
            self.phase = phase

    def abort(self):
        with self.lock:
            self.closed = True
            if self.socket is not None:
                try:
                    self.socket.shutdown(socket.SHUT_RDWR)
                except OSError:
                    pass

    def run(self, opener, redirect_handler, request, parse):
        def connection(base):
            class TracedConnection(base):
                def connect(inner):
                    super().connect()
                    self.attach(inner.sock)
            return TracedConnection

        def connect():
            handlers = (redirect_handler, HTTPHandler(), HTTPSHandler())
            handlers[1].http_open = lambda req: handlers[1].do_open(connection(HTTPConnection), req)
            handlers[2].https_open = lambda req: handlers[2].do_open(
                connection(HTTPSConnection), req, context=handlers[2]._context)
            try:
                with opener(*handlers).open(request, timeout=self.options['timeout']) as response:
                    self.headers()
                    self.value = parse(response, self)
            except HTTPError as exc:
                # A rejected request is already accounted for by the gateway. Keep
                # only status and safe identifiers, and close the response on exit.
                exc.close()
                self.error = exc
            except Exception as exc:
                self.error = exc
            finally:
                self.done.set()

        threading.Thread(target=copy_context().run, args=(connect,), daemon=True).start()
        try:
            report_at = self.started
            while not self.done.is_set():
                now = time.monotonic()
                with self.lock:
                    phase, changed = self.phase, self.changed
                    timing = dict(self.trace)
                total_left = self.options['deadline'] - now
                phase_limit, diagnostic = {
                    'connecting': (self.options['connect_timeout'], 'connect_timeout'),
                    'waiting_headers': (self.options['first_timeout'], 'headers_timeout'),
                    'waiting_first_token': (self.options['first_timeout'], 'first_token_timeout'),
                    'streaming': (self.options['idle_timeout'], 'stream_stalled'),
                }[phase]
                phase_left = changed + phase_limit - now
                if total_left <= 0 or phase_left <= 0:
                    raise ModelTransportError('total_timeout' if total_left <= 0 else diagnostic, timing)
                if self.options.get('progress') and now >= report_at:
                    self.options['progress'](phase, timing)
                    report_at = now + 5
                self.done.wait(min(total_left, phase_left, 0.2))
            if time.monotonic() >= self.options['deadline']:
                raise ModelTransportError('total_timeout', dict(self.trace))
            if self.error is not None:
                raise self.error
            return self.value
        finally:
            self.abort()
