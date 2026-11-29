"""Loopback-only token-authenticated API, bounded active jobs and retained metadata."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, HTTPServer
import hmac
import json
import secrets
import threading
from uuid import uuid4

from . import Brain, GenerationRequest, capabilities
from .identity import identity_metadata


class JobStore:
    def __init__(self, brain: Brain, workers: int = 1, capacity: int = 4, history: int = 128):
        if not 1 <= workers <= capacity <= 16 or not capacity <= history <= 1024:
            raise ValueError("invalid concurrency/history bounds")
        self.brain = brain
        self.pool = ThreadPoolExecutor(max_workers=workers)
        self.slots = threading.BoundedSemaphore(capacity)
        self.lock = threading.Lock()
        self.jobs = {}
        self.history = history

    def submit(self, request):
        if not self.slots.acquire(blocking=False):
            return None
        job = uuid4().hex
        with self.lock:
            while len(self.jobs) >= self.history:
                old = next((key for key, value in self.jobs.items() if value["status"] in {"succeeded", "failed"}), None)
                if old is None:
                    self.slots.release()
                    return None
                del self.jobs[old]
            self.jobs[job] = {"id": job, "status": "queued"}
        try:
            self.pool.submit(self._run, job, request)
        except RuntimeError:
            with self.lock:
                del self.jobs[job]
            self.slots.release()
            raise
        return job

    def _run(self, job, request):
        try:
            with self.lock:
                self.jobs[job]["status"] = "running"
            self.brain.generate(request, job_id=job)
            result = {"id": job, "status": "succeeded"}
        except Exception:
            # Do not disclose prompts, local paths, model response excerpts or stack traces.
            result = {"id": job, "status": "failed", "error": "local generation failed"}
        finally:
            with self.lock:
                self.jobs[job] = result
            self.slots.release()

    def get(self, job):
        with self.lock:
            value = self.jobs.get(job)
            return dict(value) if value else None

    def close(self):
        self.pool.shutdown(wait=True, cancel_futures=False)


def make_server(brain: Brain, *, port: int = 8765, token: str, workers: int = 1, capacity: int = 4):
    if not isinstance(token, str) or len(token) < 32 or not token.isascii():
        raise ValueError("API token must be at least 32 ASCII characters")
    store = JobStore(brain, workers, capacity)

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(5)

        def log_message(self, *args):
            pass

        def reply(self, status, payload):
            raw = json.dumps(payload, allow_nan=False).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            self.wfile.write(raw)

        def authorized(self):
            expected_hosts = {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}
            if self.headers.get("Host") not in expected_hosts or self.headers.get("Origin") is not None:
                self.reply(403, {"error": "loopback clients without Origin only"})
                return False
            if not hmac.compare_digest(self.headers.get("Authorization", "").encode(), ("Bearer " + token).encode()):
                self.reply(401, {"error": "bearer token required"})
                return False
            return True

        def do_GET(self):
            if not self.authorized():
                return
            if self.path == "/v1/capabilities":
                self.reply(200, capabilities())
            elif self.path == "/v1/identity":
                self.reply(200, identity_metadata())
            elif self.path.startswith("/v1/jobs/"):
                result = store.get(self.path[len("/v1/jobs/"):])
                self.reply(200 if result else 404, result or {"error": "not found"})
            else:
                self.reply(404, {"error": "not found"})

        def do_POST(self):
            if not self.authorized():
                return
            if self.path != "/v1/jobs":
                self.reply(404, {"error": "not found"})
                return
            if self.headers.get("Transfer-Encoding") or self.headers.get("Content-Type") != "application/json":
                self.reply(415, {"error": "bounded application/json required"})
                return
            try:
                size = int(self.headers.get("Content-Length", "-1"))
                if not 0 < size <= 65536:
                    raise ValueError("body must be 1..65536 bytes")
                raw = self.rfile.read(size)
                if len(raw) != size:
                    raise ValueError("incomplete body")
                request = GenerationRequest.from_dict(json.loads(raw))
            except (ValueError, UnicodeError, TimeoutError):
                self.reply(400, {"error": "invalid request"})
                return
            job = store.submit(request)
            self.reply(202 if job else 429, {"id": job, "status": "queued"} if job else {"error": "job capacity reached"})

    server = HTTPServer(("127.0.0.1", port), Handler)
    server.jobs = store
    return server


def serve(brain, *, port=8765, token=None):
    token = token or secrets.token_urlsafe(32)
    server = make_server(brain, port=port, token=token)
    print(f"Loopback API: http://127.0.0.1:{server.server_port}\nBearer token: {token}", flush=True)
    try:
        server.serve_forever()
    finally:
        server.server_close()
        server.jobs.close()
