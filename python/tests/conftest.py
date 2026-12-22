"""A fake PDFCog API on localhost, enough to test the client and the agent tools without a key."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

KEY = "pdfcog_test_key"
INVOICE = {"template": "invoice", "fields": {"invoiceNumber": "INV-1", "total": {"amount": 20, "currency": "USD"}},
           "items": [{"description": "Widget", "quantity": 2, "unitPrice": 10, "amount": 20}],
           "checks": {"itemsTotal": 20, "passed": True}}


class FakeApi:
    def __init__(self):
        self.calls = []          # (method, path, body)
        self.jobs = {}           # id -> list of states still to show, then final
        self.job_result = {}
        self.polls = {}


def make_handler(api: FakeApi):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, body, ctype="application/json"):
            raw = json.dumps(body).encode() if ctype == "application/json" else body.encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _auth(self):
            if self.headers.get("Authorization") != f"Bearer {KEY}":
                self._send(401, {"error": "Invalid or missing API key.", "code": "unauthorized"})
                return False
            return True

        def do_POST(self):
            body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
            api.calls.append(("POST", self.path, body))
            if not self._auth():
                return
            if self.path == "/api/v1/pdf/rotate":
                return self._send(200, "<html>oops</html>", ctype="text/html")
            if self.path == "/api/v1/pdf/merge":
                return self._send(200, {"url": "https://api.pdfcog.com/api/v1/files/abc", "name": "merged.pdf", "bytes": 10, "pages": 2})
            if self.path == "/api/v1/pdf/info":
                return self._send(200, {"pages": 5, "encrypted": False})
            if self.path == "/api/v1/pdf/to-text":
                return self._send(200, "x" * 500, ctype="text/plain")
            if self.path == "/api/v1/pdf/compress":
                api.jobs["c" * 32] = ["queued", "running", "ready"]
                api.job_result["c" * 32] = {"url": "https://api.pdfcog.com/api/v1/files/def", "name": "small.pdf"}
                return self._send(202, {"jobId": "c" * 32, "status": "queued"})
            if self.path == "/api/v1/pdf/parse-document":
                if body.get("templateId") == "broken":
                    api.jobs["f" * 32] = ["running", "failed"]
                    return self._send(202, {"jobId": "f" * 32, "status": "queued"})
                if body.get("templateId") == "slow":
                    api.jobs["s" * 32] = ["running"] * 1000
                    return self._send(202, {"jobId": "s" * 32, "status": "queued"})
                api.jobs["p" * 32] = ["running", "ready"]
                api.job_result["p" * 32] = INVOICE
                return self._send(202, {"jobId": "p" * 32, "status": "queued"})
            if self.path == "/api/v1/pdf/ocr":
                return self._send(413, {"error": "The file is larger than your plan allows.", "code": "file_too_large"})
            self._send(404, {"error": "Not found", "code": "not_found"})

        def do_GET(self):
            api.calls.append(("GET", self.path, None))
            if not self._auth():
                return
            parts = self.path.split("/")
            if self.path.startswith("/api/v1/jobs/"):
                job_id = parts[4]
                if job_id not in api.jobs:
                    return self._send(404, {"error": "Job not found.", "code": "job_not_found"})
                states = api.jobs[job_id]
                if len(parts) == 6:  # /result
                    r = api.job_result[job_id]
                    return self._send(200, r) if not isinstance(r, str) else self._send(200, r, ctype="application/xml")
                state = states.pop(0) if len(states) > 1 else states[0]
                view = {"jobId": job_id, "status": state, "percent": 50}
                if state == "failed":
                    view.update(error="This template matched no text.", code="no_match")
                if state == "ready" and isinstance(api.job_result.get(job_id), dict) and "url" in api.job_result[job_id]:
                    view["result"] = api.job_result[job_id]
                    view["rotatedPages"] = [{"page": 1, "angle": 90}]
                return self._send(200, view)
            if self.path == "/api/v1/redirect":
                self.send_response(302); self.send_header("Location", "http://127.0.0.2:9/steal"); self.end_headers(); return
            if self.path == "/api/v1/busy":
                raw = json.dumps({"error": "Too many requests.", "code": "server_busy"}).encode()
                self.send_response(429); self.send_header("Content-Type", "application/json"); self.send_header("Retry-After", "7")
                self.send_header("Content-Length", str(len(raw))); self.end_headers(); self.wfile.write(raw); return
            if self.path == "/api/v1/usage":
                return self._send(200, {"tier": "internal"})
            self._send(404, {"error": "Not found", "code": "not_found"})

    return Handler


@pytest.fixture()
def api():
    fake = FakeApi()
    server = ThreadingHTTPServer(("127.0.0.1", 0), make_handler(fake))
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    fake.base_url = f"http://127.0.0.1:{server.server_address[1]}"
    yield fake
    server.shutdown()
