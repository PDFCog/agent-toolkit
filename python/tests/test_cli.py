"""The pdfcog command, run in-process against a fake PDFCog API on localhost.

Covers sign-in (the key is never printed), every operation's flags, files (path, link, stdin,
upload), results (data, link, download), jobs, the workflow commands, JSON and human output, and
exit codes.
"""
from __future__ import annotations

import base64
import io
import json
import os
import stat
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from pdfcog import OPERATIONS, __version__, _config
from pdfcog import cli

KEY = "pdfcog_live_" + "k3y" * 10 + "WXYZ"
PDF = b"%PDF-1.4\n" + b"x" * 200


class Fake:
    def __init__(self):
        self.calls = []            # dicts: method, path, json or raw, content_type, auth
        self.remaining = 100
        self.override = {}         # path -> (status, body, headers)
        self.jobs = {}
        self.job_result = {}
        self.file_auth = []        # Authorization headers seen on downloads


def handler_for(api: Fake):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def _send(self, status, body, headers=None, ctype="application/json"):
            raw = body if isinstance(body, bytes) else json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(raw)))
            for k, v in (headers or {}).items():
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(raw)

        def _record(self, raw=b""):
            ctype = self.headers.get("Content-Type") or ""
            call = {"method": self.command, "path": self.path, "content_type": ctype, "auth": self.headers.get("Authorization"),
                    "agent": self.headers.get("User-Agent"), "raw": raw, "json": json.loads(raw) if raw and "json" in ctype else None}
            api.calls.append(call)
            return call

        def _ok_key(self):
            if self.headers.get("Authorization") != f"Bearer {KEY}":
                self._send(401, {"error": "Invalid or missing API key.", "code": "unauthorized"})
                return False
            return True

        def do_GET(self):
            if self.path.startswith("/files/"):
                api.file_auth.append(self.headers.get("Authorization"))
                if self.path.endswith("gone.pdf"):
                    return self._send(404, {"error": "Not found"})
                return self._send(200, PDF, ctype="application/pdf")
            self._record()
            if not self._ok_key():
                return
            if self.path in api.override:
                return self._send(*api.override[self.path])
            if self.path == "/api/v1/usage":
                return self._send(200, {"tier": "starter", "rateLimit": {"remaining": api.remaining}, "limits": {"maxFileBytes": 26214400}})
            if self.path == "/api/v1/templates":
                return self._send(200, {"templates": [{"id": "t1", "name": "Invoice"}]})
            if self.path.startswith("/api/v1/jobs/"):
                parts = self.path.split("/")
                job_id = parts[4]
                if job_id not in api.jobs:
                    return self._send(404, {"error": "Job not found.", "code": "job_not_found"})
                if len(parts) == 6:
                    return self._send(200, api.job_result[job_id])
                states = api.jobs[job_id]
                state = states.pop(0) if len(states) > 1 else states[0]
                view = {"jobId": job_id, "status": state, "percent": 40}
                if state == "failed":
                    view.update(error="This PDF is a scan.", code="no_text_layer")
                if state == "ready" and "url" in api.job_result.get(job_id, {}):
                    view["result"] = api.job_result[job_id]
                return self._send(200, view)
            self._send(404, {"error": "Not found", "code": "not_found"})

        def do_POST(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            call = self._record(raw)
            if not self._ok_key():
                return
            if self.path in api.override:
                return self._send(*api.override[self.path])
            op = next((o for o in OPERATIONS if o["path"] == self.path), None)
            if not op:
                return self._send(404, {"error": "Not found", "code": "not_found"})
            if op["data"]:
                return self._send(200, {"operation": op["id"], "pages": 3})
            return self._send(200, {"url": f"{api.base_url}/files/{op['id']}.pdf", "name": f"{op['id']}.pdf", "bytes": len(PDF)})

    return Handler


@pytest.fixture()
def api(tmp_path, monkeypatch):
    fake = Fake()
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_for(fake))
    threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    fake.base_url = f"http://127.0.0.1:{server.server_address[1]}"
    monkeypatch.setenv("PDFCOG_BASE_URL", fake.base_url)
    monkeypatch.setenv("PDFCOG_CONFIG_DIR", str(tmp_path / "config"))
    monkeypatch.setenv("PDFCOG_API_KEY", KEY)
    monkeypatch.chdir(tmp_path)
    yield fake
    server.shutdown()


class Tty(io.StringIO):
    def isatty(self):
        return True


class Stdin(io.StringIO):
    def __init__(self, text="", tty=False, data=None):
        super().__init__(text)
        self._tty = tty
        if data is not None:
            self.buffer = io.BytesIO(data)

    def isatty(self):
        return self._tty


def run(*argv, stdin=None, tty=False):
    """(exit code, stdout, stderr). Output is JSON unless tty is true."""
    out, err = (Tty() if tty else io.StringIO()), io.StringIO()
    code = cli.main([str(a) for a in argv], stdin=stdin or Stdin(), stdout=out, stderr=err)
    return code, out.getvalue(), err.getvalue()


def ok(*argv, **kw):
    code, out, err = run(*argv, **kw)
    assert code == 0, (code, out, err)
    return json.loads(out)


def failed(*argv, **kw):
    code, out, err = run(*argv, **kw)
    assert code != 0 and out == "", (code, out, err)
    return code, json.loads(err)["error"]


def posts(api):
    return [c for c in api.calls if c["method"] == "POST"]


# -- Help and discovery -------------------------------------------------------------------------

def test_top_help_lists_commands_and_exit_codes():
    code, out, _ = run()
    assert code == 0
    for word in ("login", "status", "plan", "pipeline", "einvoice", "explain", "guide", "Exit codes", "--json", str(len(OPERATIONS))):
        assert word in out
    assert run("--help")[1] == out == run("help")[1]


def test_version():
    assert ok("version") == {"version": __version__, "operations": len(OPERATIONS)}
    assert ok("--version")["version"] == __version__
    assert run("version", tty=True)[1].strip() == f"pdfcog {__version__}"


def test_every_operation_has_a_parser_help_and_example():
    for op in OPERATIONS:
        parser = cli.build_op_parser(op)
        text = parser.format_help()
        assert op["title"] in text and "Example:" in text
        assert "pdf_job_status" not in text, op["id"]          # MCP tool names are reworded for the command
        example = cli.op_example(op).split()
        assert example[0] == "pdfcog"
        # The example's own flags are flags the operation has.
        target = cli._OPS[op["id"]] if example[1] != "einvoice" else cli._OPS["einvoice-" + example[2]]
        assert target is op
        flags = {a for action in parser._actions for a in action.option_strings}
        assert all(tok in flags for tok in example if tok.startswith("--")), (op["id"], example)
        for name in op["inputSchema"].get("properties", {}):
            if name not in cli.FILE_PROPS:
                assert cli.flag_name(name) in flags, (op["id"], name)


def test_operation_help_exits_zero_and_needs_no_key(monkeypatch, api):
    monkeypatch.delenv("PDFCOG_API_KEY")
    code, out, _ = run("compress", "--help")
    assert code == 0 and "--level {light,balanced,strong}" in out and api.calls == []


def test_ops_list_search_and_show(api):
    listed = ok("ops")
    assert listed["count"] == len(OPERATIONS) and {"id", "command", "title", "returns", "runsAs", "summary"} <= set(listed["operations"][0])
    found = ok("ops", "--search", "invoice")
    assert "parse-document" in [o["id"] for o in found["operations"]] and found["count"] < len(OPERATIONS)
    one = ok("ops", "protect")
    assert one["required"] == ["password"] and one["fields"]["password"]["flag"] == "--password" and one["takes"] == "one" and one["returns"] == "file"
    assert ok("ops", "pdf_to_text")["id"] == "to-text"
    assert api.calls == []
    human = run("ops", "--search", "barcode", tty=True)[1]
    assert "read-barcodes" in human and "{" not in human


def test_unknown_command_suggests_a_close_one():
    code, err = failed("comprss", "x.pdf")
    assert code == 2 and err["code"] == "unknown_operation" and "compress" in err["hint"]


def test_guide_is_for_agents():
    code, out, _ = run("guide")
    assert code == 0 and out.startswith("# pdfcog command")
    for word in ("pdfcog status --json", "Exit codes: 0 success", "6 the job is still running", "--run", "Never print API keys", "pdfcog login"):
        assert word in out
    assert "{max_steps}" not in out and "{exit_codes}" not in out


# -- Sign-in ------------------------------------------------------------------------------------

def test_login_from_stdin_saves_the_key_privately_and_never_prints_it(api, monkeypatch):
    monkeypatch.delenv("PDFCOG_API_KEY")
    code, out, err = run("login", "--with-key", stdin=Stdin(KEY + "\n"))
    assert code == 0 and KEY not in out + err
    data = json.loads(out)
    assert data["signedIn"] is True and data["plan"] == "starter" and data["key"] == "pdfcog_live_...WXYZ"
    path = Path(data["savedTo"])
    assert path == _config.credentials_path() and json.loads(path.read_text())["hosts"][api.base_url]["apiKey"] == KEY
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600 and stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    # The saved key now signs calls in.
    status = ok("status")
    assert status["connected"] is True and status["auth"] == {"key": "pdfcog_live_...WXYZ", "source": "saved"} and status["requestsLeft"] == 100
    assert KEY not in json.dumps(status)


def test_login_hidden_prompt_in_a_terminal(api, monkeypatch):
    monkeypatch.delenv("PDFCOG_API_KEY")
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": KEY)
    code, out, err = run("login", stdin=Stdin(tty=True), tty=True)
    assert code == 0 and "Signed in" in out and "dashboard" in err and KEY not in out + err
    assert _config.saved_key(api.base_url) == KEY


def test_login_refuses_a_key_as_argument_and_a_bad_key(api, monkeypatch):
    monkeypatch.delenv("PDFCOG_API_KEY")
    code, err = failed("login", KEY)
    assert code == 2 and "shell history" in err["message"] and KEY not in json.dumps(err) and api.calls == []
    code, err = failed("login", "--with-key", stdin=Stdin("pdfcog_live_wrongwrongwrongwrong\n"))
    assert code == 3 and err["code"] == "unauthorized" and "Nothing was saved" in err["message"] and "wrongwrong" not in json.dumps(err)
    assert not _config.credentials_path().exists()
    assert failed("login", "--with-key", stdin=Stdin(""))[0] == 2
    assert failed("login", "--with-key", stdin=Stdin("short\n"))[1]["code"] == "invalid_key"


def test_login_does_not_save_when_pdfcog_is_unreachable(monkeypatch, tmp_path):
    monkeypatch.setenv("PDFCOG_CONFIG_DIR", str(tmp_path / "c"))
    monkeypatch.delenv("PDFCOG_API_KEY", raising=False)
    code, err = failed("login", "--with-key", "--base-url", "http://127.0.0.1:9", "--timeout", "2", stdin=Stdin(KEY + "\n"))
    assert code == 5 and err["code"] == "network_error" and not (tmp_path / "c").exists()


def test_environment_key_wins_and_logout_removes_only_the_saved_key(api, monkeypatch):
    _config.save_key(api.base_url, "pdfcog_live_savedsavedsavedsaved")
    assert ok("status")["auth"]["source"] == "environment"
    out = ok("logout")
    assert out["signedOut"] is True and "PDFCOG_API_KEY is still set" in out["note"] and not _config.credentials_path().exists()
    assert ok("logout")["signedOut"] is False
    monkeypatch.delenv("PDFCOG_API_KEY")
    code, err = failed("status")
    assert code == 3 and err["code"] == "no_api_key" and "pdfcog login" in err["hint"]


def test_a_saved_key_is_never_sent_to_another_address(api, monkeypatch):
    monkeypatch.delenv("PDFCOG_API_KEY")
    _config.save_key("https://api.pdfcog.com", KEY)
    assert failed("status")[0] == 3 and api.calls == []


def test_plain_http_is_refused_except_on_this_machine(api):
    code, err = failed("status", "--base-url", "http://example.com")
    assert code == 2 and err["code"] == "insecure_base_url"
    assert failed("status", "--base-url", "https://user:pw@example.com")[1]["code"] == "invalid_base_url"
    assert failed("status", "--base-url", "ftp://example.com")[1]["code"] == "invalid_base_url"


def test_a_refused_key_exits_3_with_the_fix(api, monkeypatch):
    monkeypatch.setenv("PDFCOG_API_KEY", "pdfcog_live_revokedrevokedrevoked")
    code, err = failed("status")
    assert code == 3 and err["status"] == 401 and "dashboard" in err["hint"] and "revoked" not in json.dumps(err)


def test_status_for_people(api):
    code, out, _ = run("status", tty=True)
    assert code == 0 and "Plan: starter" in out and "Requests left: 100" in out and "pdfcog_live_...WXYZ" in out and KEY not in out


def test_usage_and_templates(api):
    assert ok("usage")["tier"] == "starter"
    assert ok("templates")["templates"][0]["id"] == "t1"
    assert api.calls[0]["agent"] == f"pdfcog-cli/{__version__}"


# -- Operations ---------------------------------------------------------------------------------

def test_data_operation_with_a_local_file(api, tmp_path):
    (tmp_path / "a.pdf").write_bytes(PDF)
    assert ok("info", "a.pdf") == {"operation": "info", "pages": 3}
    body = posts(api)[0]["json"]
    assert body == {"file": {"base64": base64.b64encode(PDF).decode(), "name": "a.pdf"}}


def test_link_input_flags_and_field_spellings(api):
    out = ok("compress", "https://example.com/big.pdf", "--level", "strong", "--grayscale", "--expiresIn", "600", "--dpi=90")
    assert out["url"].endswith("/files/compress.pdf") and out["name"] == "compress.pdf"
    assert posts(api)[0]["json"] == {"url": "https://example.com/big.pdf", "level": "strong", "grayscale": True, "expiresIn": 600, "dpi": 90, "output": "link"}
    ok("to-text", "https://example.com/a.pdf", "--no-layout", "--pages", "1-3")
    assert posts(api)[1]["json"] == {"url": "https://example.com/a.pdf", "layout": False, "pages": "1-3"}


def test_flags_before_or_after_and_run_alias(api):
    assert ok("--json", "run", "info", "https://example.com/a.pdf")["pages"] == 3
    assert ok("pdf_info", "https://example.com/a.pdf", "--quiet")["pages"] == 3


def test_download_with_o_and_O_without_sending_the_key(api, tmp_path):
    out = ok("rotate", "https://example.com/a.pdf", "--angle", "90", "-o", "turned.pdf")
    assert out["saved"] == "turned.pdf" and out["savedBytes"] == len(PDF) and (tmp_path / "turned.pdf").read_bytes() == PDF
    out = ok("repair", "https://example.com/a.pdf", "-O")
    assert out["saved"] == "repair.pdf" and (tmp_path / "repair.pdf").read_bytes() == PDF
    assert api.file_auth == [None, None]
    assert not list(tmp_path.glob(".*.part"))


def test_existing_output_is_kept_unless_force_and_no_request_is_spent(api, tmp_path):
    (tmp_path / "out.pdf").write_text("mine")
    code, err = failed("repair", "https://example.com/a.pdf", "-o", "out.pdf")
    assert code == 2 and err["code"] == "file_exists" and "--force" in err["hint"] and posts(api) == []
    assert (tmp_path / "out.pdf").read_text() == "mine"
    ok("repair", "https://example.com/a.pdf", "-o", "out.pdf", "--force")
    assert (tmp_path / "out.pdf").read_bytes() == PDF
    assert failed("repair", "https://example.com/a.pdf", "-o", "missing-folder/out.pdf")[1]["code"] == "invalid_output"
    assert failed("repair", "https://example.com/a.pdf", "-o", "x.pdf", "-O")[0] == 2


def test_a_failed_download_keeps_the_link_in_the_hint(api):
    api.override["/api/v1/pdf/repair"] = (200, {"url": f"{api.base_url}/files/gone.pdf", "name": "gone.pdf"})
    code, err = failed("repair", "https://example.com/a.pdf", "-o", "x.pdf")
    assert code == 1 and err["code"] == "download_failed" and "/files/gone.pdf" in err["hint"] and not Path("x.pdf").exists()


def test_data_result_saved_as_json(api, tmp_path):
    out = ok("info", "https://example.com/a.pdf", "-o", "info.json")
    assert out["saved"] == "info.json" and json.loads((tmp_path / "info.json").read_text())["pages"] == 3


def test_many_files_local_links_and_no_mix(api, tmp_path):
    (tmp_path / "a.pdf").write_bytes(PDF)
    (tmp_path / "b.pdf").write_bytes(PDF + b"2")
    ok("merge", "a.pdf", "b.pdf")
    assert [f["name"] for f in posts(api)[0]["json"]["files"]] == ["a.pdf", "b.pdf"]
    ok("merge", "https://example.com/a.pdf", "https://example.com/b.pdf")
    assert posts(api)[1]["json"]["urls"] == ["https://example.com/a.pdf", "https://example.com/b.pdf"]
    code, err = failed("merge", "a.pdf", "https://example.com/b.pdf")
    assert code == 2 and err["code"] == "mixed_inputs" and len(posts(api)) == 2


def test_input_mistakes_are_caught_before_any_request(api, tmp_path):
    (tmp_path / "a.pdf").write_bytes(PDF)
    cases = [
        (("info",), "missing_input"),
        (("info", "nope.pdf"), "file_not_found"),
        (("info", "a.pdf", "a.pdf"), "too_many_inputs"),
        (("protect", "a.pdf"), "missing_argument"),
        (("from-url", "a.pdf"), "invalid_input"),
        (("from-html", "https://example.com/"), "invalid_input"),
        (("fill-form", "a.pdf", "--fields", "{not json"), "invalid_json"),
        (("fill-form", "a.pdf", "--fields", "@missing.json"), "file_not_readable"),
        (("info", "a.pdf", "--args", '{"nope": 1}'), "unknown_field"),
        (("info", "a.pdf", "--args", "[1]"), "invalid_json"),
        (("einvoice", "create", "a.pdf"), "invalid_input"),
    ]
    for argv, want in cases:
        code, err = failed(*argv)
        assert (code, err["code"]) == (2, want), (argv, err)
    code, err = failed("compress", "a.pdf", "--level", "extreme")
    assert code == 2 and "invalid choice" in err["message"] and "--help" in err["hint"]
    assert failed("rotate", "a.pdf", "--angle", "ninety")[0] == 2
    assert posts(api) == []


def test_json_and_text_arguments_from_files_and_stdin(api, tmp_path):
    (tmp_path / "a.pdf").write_bytes(PDF)
    (tmp_path / "values.json").write_text('{"name": "Jane", "agree": true}')
    (tmp_path / "page.html").write_text("<h1>Hi</h1>")
    ok("fill-form", "a.pdf", "--fields", "@values.json", "--flatten")
    assert posts(api)[0]["json"]["fields"] == {"name": "Jane", "agree": True} and posts(api)[0]["json"]["flatten"] is True
    ok("fill-form", "a.pdf", "--fields", '{"a": 1}')
    assert posts(api)[1]["json"]["fields"] == {"a": 1}
    ok("from-html", "--html", "@page.html", "--page-size", "a4")
    assert posts(api)[2]["json"] == {"html": "<h1>Hi</h1>", "pageSize": "a4", "output": "link"}
    ok("from-markdown", "--markdown", "@-", stdin=Stdin("# Title"))
    assert posts(api)[3]["json"]["markdown"] == "# Title"
    ok("from-template", "--template", "<p>{{n}}</p>", "--data", '{"n": 1}')
    assert posts(api)[4]["json"]["data"] == {"n": 1}
    ok("watermark", "a.pdf", "--text", "@home")     # only long text fields read @files
    assert posts(api)[5]["json"]["text"] == "@home"
    ok("info", "--args", '{"url": "https://example.com/a.pdf"}')
    assert posts(api)[6]["json"] == {"url": "https://example.com/a.pdf"}
    ok("compress", "a.pdf", "--args", '{"level": "light", "dpi": 72}', "--level", "strong")
    assert posts(api)[7]["json"]["level"] == "strong" and posts(api)[7]["json"]["dpi"] == 72


def test_stdin_file_and_image_argument(api, tmp_path):
    ok("info", "-", "--name", "scan.pdf", stdin=Stdin(data=PDF))
    assert posts(api)[0]["json"]["file"] == {"base64": base64.b64encode(PDF).decode(), "name": "scan.pdf"}
    (tmp_path / "a.pdf").write_bytes(PDF)
    (tmp_path / "logo.png").write_bytes(b"\x89PNG")
    ok("watermark", "a.pdf", "--image", "logo.png")
    assert posts(api)[1]["json"]["image"] == {"base64": base64.b64encode(b"\x89PNG").decode(), "name": "logo.png"}
    assert failed("info", "-", stdin=Stdin(data=b""))[1]["code"] == "file_not_readable"


def test_password_is_read_hidden_and_never_shown(api, tmp_path):
    (tmp_path / "a.pdf").write_bytes(PDF)
    ok("protect", "a.pdf", "--password", "-", stdin=Stdin("s3cret-pass-word\n"))
    assert posts(api)[0]["json"]["password"] == "s3cret-pass-word"
    api.override["/api/v1/pdf/unlock"] = (422, {"error": "The password s3cret-pass-word was wrong.", "code": "invalid_password"})
    code, err = failed("unlock", "a.pdf", "--password", "s3cret-pass-word")
    assert code == 1 and err["code"] == "invalid_password" and "s3cret" not in json.dumps(err) and err["hint"]


def test_big_local_files_go_as_a_multipart_upload(api, tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "INLINE_MAX_BYTES", 100)
    (tmp_path / 'big "x".pdf').write_bytes(PDF)
    (tmp_path / "logo.png").write_bytes(b"\x89PNG")
    ok("watermark", 'big "x".pdf', "--image", "logo.png", "--opacity", "0.5", "--pages", "1-2")
    call = posts(api)[0]
    assert call["content_type"].startswith("multipart/form-data; boundary=")
    raw = call["raw"]
    assert b'name="file"; filename="big _x_.pdf"' in raw and PDF in raw and b'name="image"; filename="logo.png"' in raw
    assert b'name="opacity"\r\n\r\n0.5\r\n' in raw and b'name="output"\r\n\r\nlink\r\n' in raw and b'name="pages"\r\n\r\n1-2\r\n' in raw
    (tmp_path / "b.pdf").write_bytes(PDF)
    ok("merge", 'big "x".pdf', "b.pdf")
    assert posts(api)[1]["raw"].count(b'name="file"; filename=') == 2
    (tmp_path / "small.pdf").write_bytes(b"%PDF")
    ok("fill-form", "small.pdf", "--upload", "--fields", '{"a": true}', "--no-strict")
    raw = posts(api)[2]["raw"]
    assert b'name="fields"\r\n\r\n{"a": true}\r\n' in raw and b'name="strict"\r\n\r\nfalse\r\n' in raw


def test_api_errors_map_to_exit_codes_with_a_hint(api):
    url = "https://example.com/a.pdf"
    api.override["/api/v1/pdf/to-text"] = (422, {"error": "This PDF has no text layer.", "code": "no_text_layer"})
    code, err = failed("to-text", url)
    assert code == 1 and err["status"] == 422 and err["hint"].startswith("Run pdfcog ocr first")
    api.override["/api/v1/pdf/info"] = (429, {"error": "Too many requests.", "code": "rate_limited"}, {"Retry-After": "30"})
    code, err = failed("info", url)
    assert code == 4 and "30 seconds" in err["message"]
    api.override["/api/v1/pdf/hash"] = (413, {"error": "Too large.", "code": "file_too_large"})
    assert failed("hash", url)[0] == 1
    api.override["/api/v1/pdf/ocr"] = (403, {"error": "Not allowed.", "code": "forbidden_scope"})
    assert failed("ocr", url)[0] == 3
    api.override["/api/v1/pdf/repair"] = (500, b"<html>boom</html>", None, "text/html")
    code, err = failed("repair", url)
    assert code == 1 and err["code"] == "http_error"
    code, _, text = run("to-text", url, tty=True)
    assert code == 1 and "error: This PDF has no text layer. [no_text_layer]\nhint: Run pdfcog ocr first" in text


def test_network_failure_exits_5(monkeypatch):
    monkeypatch.setenv("PDFCOG_API_KEY", KEY)
    code, err = failed("info", "https://example.com/a.pdf", "--base-url", "http://127.0.0.1:9", "--timeout", "2")
    assert code == 5 and err["code"] == "network_error"


# -- Jobs ---------------------------------------------------------------------------------------

def job_op(api, op_id, states, result):
    job = (op_id[0] * 32)[:32]
    api.override[f"/api/v1/pdf/{op_id}"] = (202, {"jobId": job, "status": "queued"})
    api.jobs[job], api.job_result[job] = states, result
    return job


def test_a_job_is_followed_to_its_file(api, tmp_path, monkeypatch):
    monkeypatch.setattr(cli.PDFCog, "__init__", _fast_init(cli.PDFCog.__init__))
    job_op(api, "ocr", ["queued", "running", "ready"], {"url": f"{api.base_url}/files/ocr.pdf", "name": "ocr.pdf"})
    out = ok("ocr", "https://example.com/scan.pdf", "-o", "text.pdf")
    assert out["jobId"] == "o" * 32 and out["saved"] == "text.pdf" and (tmp_path / "text.pdf").read_bytes() == PDF


def _fast_init(original):
    def init(self, *a, **kw):
        original(self, *a, **kw)
        self.poll_interval = 0.01
    return init


def test_a_slow_job_exits_6_and_job_finishes_it(api, tmp_path, monkeypatch):
    monkeypatch.setattr(cli.PDFCog, "__init__", _fast_init(cli.PDFCog.__init__))
    job = job_op(api, "ocr", ["running", "running", "running", "ready"], {"url": f"{api.base_url}/files/ocr.pdf", "name": "ocr.pdf"})
    code, out, err = run("ocr", "https://example.com/scan.pdf", "--wait", "0", "-o", "text.pdf")
    data = json.loads(out)
    assert code == 6 and data["jobId"] == job and f"pdfcog job {job}" in data["note"] and not (tmp_path / "text.pdf").exists()
    code, out, _ = run("job", job)
    assert code == 6 and json.loads(out)["status"] == "running"
    done = ok("job", job, "--wait", "5", "-o", "text.pdf")
    assert done["saved"] == "text.pdf" and (tmp_path / "text.pdf").read_bytes() == PDF
    assert ok("job", job)["status"] == "ready"


def test_a_data_job_and_a_failed_job(api, monkeypatch):
    monkeypatch.setattr(cli.PDFCog, "__init__", _fast_init(cli.PDFCog.__init__))
    job_op(api, "parse-document", ["running", "ready"], {"items": [{"amount": 20}], "checks": {"passed": True}})
    assert ok("parse-document", "https://example.com/i.pdf", "--template-id", "invoice")["checks"]["passed"] is True
    assert posts(api)[0]["json"] == {"url": "https://example.com/i.pdf", "templateId": "invoice"}
    job = job_op(api, "find-tables", ["running", "failed"], {})
    code, err = failed("find-tables", "https://example.com/i.pdf")
    assert code == 1 and err["code"] == "no_text_layer" and err["jobId"] == job and "pdfcog ocr" in err["hint"]
    api.jobs["z" * 32] = ["failed"]
    code, err = failed("job", "z" * 32)
    assert code == 1 and err["code"] == "no_text_layer" and err["status"] == "failed"
    assert failed("job", "not a job id")[1]["code"] == "invalid_job_id"
    assert failed("job", "y" * 32)[1]["code"] == "job_not_found"


# -- Workflow commands --------------------------------------------------------------------------

def test_plan_gives_commands_and_needs_no_key(monkeypatch, api):
    monkeypatch.delenv("PDFCOG_API_KEY")
    plan = ok("plan", "read supplier invoices into a spreadsheet", "--files", "40")
    assert plan["matched"] and plan["steps"][0]["command"] == "pdfcog parse-document FILE_OR_URL --template-id invoice"
    assert plan["requests"] == {"perFile": 1, "files": 40, "total": 40} and "pdfcog status" in plan["next"] and plan["askUserFirst"]
    assert "pdfcog_" not in json.dumps(plan).replace("outsidePdfcog", "") and "dryRun" not in json.dumps(plan)
    none = ok("plan", "zzz qqq")
    assert none["matched"] is False and "pdfcog pipeline" in none["message"] and none["recipes"]
    assert failed("plan")[0] == 2
    human = run("plan", "merge", "and", "compress", "pdfs", tty=True)[1]
    assert "1. pdfcog " in human and "Next:" in human
    assert api.calls == []


def test_every_recipe_plans_into_runnable_commands():
    from pdfcog._workflows import RECIPES
    for recipe in RECIPES:
        plan = ok("plan", " ".join(recipe["keywords"][:3]))
        assert plan["matched"], recipe["id"]
        for step in plan["steps"]:
            words = step["command"].split()
            parser = cli.build_op_parser(cli.find_operation(words[1]))
            flags = {a for action in parser._actions for a in action.option_strings}
            assert all(w in flags for w in words if w.startswith("--")), step["command"]


def test_explain(monkeypatch):
    monkeypatch.delenv("PDFCOG_API_KEY", raising=False)
    out = ok("explain", "no_text_layer")
    assert out["known"] and out["nextCommand"] == "pdfcog ocr" and "pdfcog ocr" in out["fix"] and "nextTool" not in out
    assert ok("explain", "--status", "429")["code"] == "rate_limited"
    assert ok("explain", "something_new")["known"] is False
    assert failed("explain")[0] == 2
    assert "Fix:" in run("explain", "encrypted_pdf", tty=True)[1]


def test_pipeline_is_a_dry_run_unless_run(api, tmp_path):
    out = ok("pipeline", "https://example.com/scan.pdf", "--step", "ocr", "--step", "compress:level=strong,dpi=90")
    assert out["dryRun"] is True and out["requests"] == 2 and out["requestsLeft"] == 100 and "--run" in out["message"]
    assert posts(api) == []
    out = ok("pipeline", "https://example.com/scan.pdf", "--step", "ocr", "--step", 'compress:{"level": "strong"}', "--run", "-o", "clean.pdf")
    assert out["dryRun"] is False and out["saved"] == "clean.pdf" and (tmp_path / "clean.pdf").read_bytes() == PDF
    first, second = posts(api)
    assert first["path"].endswith("/ocr") and first["json"]["url"] == "https://example.com/scan.pdf"
    assert second["json"] == {"level": "strong", "url": f"{api.base_url}/files/ocr.pdf", "output": "link"}


def test_pipeline_steps_from_json_local_file_and_data_end(api, tmp_path):
    (tmp_path / "a.pdf").write_bytes(PDF)
    (tmp_path / "steps.json").write_text('[{"operation": "pdf_rotate", "args": {"angle": 90}}, {"operation": "info"}]')
    out = ok("pipeline", "a.pdf", "--steps", "@steps.json", "--run")
    assert out["final"] == {"kind": "data", "data": {"operation": "info", "pages": 3}}
    assert posts(api)[0]["json"]["file"]["name"] == "a.pdf" and posts(api)[0]["json"]["angle"] == 90
    human = run("pipeline", "a.pdf", "--step", "ocr", tty=True)[1]
    assert human.startswith("Dry run: 1 request(s) for ocr; 100 left. Nothing ran.")


def test_pipeline_mistakes_and_limits(api, tmp_path):
    url = "https://example.com/a.pdf"
    for argv, want in [(("pipeline", url), "usage"), (("pipeline", "--step", "ocr"), "invalid_pipeline"), (("pipeline", url, "--step", "info", "--step", "ocr"), "invalid_pipeline"),
                       (("pipeline", url, "--step", "nope"), "unknown_operation"), (("pipeline", url, "--step", "ocr:level"), "invalid_step"),
                       (("pipeline", url, *["--step", "rotate:angle=90"] * 7), "invalid_pipeline")]:
        code, err = failed(*argv)
        assert (code, err["code"]) == (2, want), argv
    assert api.calls == []
    api.remaining = 1
    code, err = failed("pipeline", url, "--step", "ocr", "--step", "compress", "--run")
    assert code == 4 and err["code"] == "rate_limited" and err["requestsLeft"] == 1 and posts(api) == []
    api.remaining = 100
    api.override["/api/v1/pdf/compress"] = (422, {"error": "Encrypted.", "code": "encrypted_pdf"})
    code, err = failed("pipeline", url, "--step", "rotate:angle=90", "--step", "compress", "--run")
    assert code == 1 and err["code"] == "encrypted_pdf" and err["failedStep"] == 2 and err["completed"][0]["operation"] == "rotate" and "pdfcog unlock" in err["hint"]


def test_einvoice_group(api, tmp_path):
    (tmp_path / "invoice.json").write_text('{"number": "INV-1"}')
    (tmp_path / "base.pdf").write_bytes(PDF)
    ok("einvoice", "validate", "invoice.json", "--profile", "xrechnung")
    assert posts(api)[0]["path"] == "/api/v1/einvoice/validate" and posts(api)[0]["json"] == {"invoice": {"number": "INV-1"}, "profile": "xrechnung"}
    ok("einvoice", "create", "invoice.json", "--profile", "xrechnung", "--format", "xml")
    assert posts(api)[1]["json"] == {"invoice": {"number": "INV-1"}, "profile": "xrechnung", "format": "xml"}
    ok("einvoice", "embed", "base.pdf", "--invoice", "@invoice.json", "--profile", "factur-x-en16931", "-o", "e.pdf")
    assert posts(api)[2]["json"]["file"]["name"] == "base.pdf" and posts(api)[2]["json"]["invoice"] == {"number": "INV-1"}
    ok("einvoice", "extract", "https://example.com/e.pdf")
    assert posts(api)[3]["json"] == {"url": "https://example.com/e.pdf"}
    ok("einvoice-validate", "base.pdf")
    assert posts(api)[4]["json"]["file"]["name"] == "base.pdf"
    assert failed("einvoice")[0] == 2 and failed("einvoice", "send")[0] == 2
    code, out, _ = run("einvoice", "--help")
    assert code == 0 and "validate" in out and "extract" in out


# -- Output contract ----------------------------------------------------------------------------

def test_errors_are_json_on_stderr_and_stdout_stays_empty(api):
    code, out, err = run("info")
    body = json.loads(err)
    assert out == "" and set(body) == {"error"} and {"message", "code", "exitCode"} <= set(body["error"]) and body["error"]["exitCode"] == code == 2


def test_exit_codes_are_documented_everywhere():
    for code, meaning in cli.EXIT_CODES.items():
        assert f"{code} {meaning}" in cli.guide_text()
    assert "0 ok, 1 failed, 2 wrong usage, 3 not signed in, 4 limit reached, 5 network, 6 still running" in cli.TOP_HELP


def test_mask_and_redact():
    assert _config.mask(KEY) == "pdfcog_live_...WXYZ" and _config.mask("short") == "..." and _config.mask(None) == ""
    assert KEY not in _config.redact(f"Bearer {KEY}", KEY) and _config.redact("x", None, "") == "x"


def test_runs_as_a_module_and_as_a_script(api):
    env = {**os.environ, "PYTHONPATH": str(Path(cli.__file__).resolve().parents[1])}
    done = subprocess.run([sys.executable, "-m", "pdfcog", "info", "https://example.com/a.pdf"], capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 0 and json.loads(done.stdout)["pages"] == 3 and done.stderr == ""
    done = subprocess.run([sys.executable, "-m", "pdfcog", "info"], capture_output=True, text=True, env=env, timeout=60)
    assert done.returncode == 2 and done.stdout == "" and json.loads(done.stderr)["error"]["code"] == "missing_input"


def test_site_docs_and_agent_skill_agree_with_the_command():
    """The docs page data and the agent skill name the same exit codes and only commands that exist."""
    import re
    repo = Path(cli.__file__).resolve().parents[4]
    docs, skill = repo / "site/src/components/docs/cli.mjs", repo / "agent-toolkit/skills/pdfcog-cli/SKILL.md"
    if not docs.exists() or not skill.exists():
        pytest.skip("not in the repository checkout")
    text = docs.read_text(encoding="utf-8")
    block = text[text.index("exitCodes: ["):text.index("agent: [")]
    assert [int(n) for n in re.findall(r"\[(\d+), \"", block)] == list(cli.EXIT_CODES)
    line = "0 ok, 1 failed, 2 wrong usage"
    assert line in cli.TOP_HELP and line in skill.read_text(encoding="utf-8")
    known = set(cli._simple_parsers()) | set(cli._OPS) | {"einvoice", "ID"}
    used = set(re.findall(r"pdfcog ([a-zA-Z][\w-]*)", text + skill.read_text(encoding="utf-8")))
    assert used <= known | {"Python", "command"}, sorted(used - known)
    assert f'"pdfcog>={".".join(__version__.split(".")[:2])}"' in text


# -- Found by QA on PR 104 ----------------------------------------------------------------------

def test_login_never_echoes_a_key_given_in_any_flag_form(api, monkeypatch):
    monkeypatch.delenv("PDFCOG_API_KEY")
    for argv in (["--key=" + KEY], ["--with-key=" + KEY], ["--key", KEY], ["--api-key=" + KEY], [KEY, "--json"], ["-k" + KEY]):
        code, out, err = run("login", *argv, stdin=Stdin(""))
        assert code == 2 and "WXYZ" not in out + err and KEY not in out + err and "shell history" in err, argv
    assert api.calls == [] and not _config.credentials_path().exists()


def test_key_shaped_text_is_masked_wherever_it_shows(api):
    other = "pdfcog_live_" + "Z" * 30
    code, out, err = run("info", other)
    assert code == 2 and other not in out + err


def test_never_a_traceback(api, tmp_path, monkeypatch):
    (tmp_path / "a.pdf").write_bytes(PDF)
    for argv, want in [(("status", "--timeout", "inf"), 2), (("status", "--timeout", "nan"), 2), (("status", "--timeout", "-1"), 2), (("info", "a.pdf", "--wait", "-5"), 2),
                       (("status", "--base-url", "http://[::1"), 2), (("--bogus",), 2), (("--bogus", "--json"), 2)]:
        code, out, err = run(*argv)
        assert code == want and out == "" and json.loads(err)["error"]["code"], argv
    assert run("--json")[0] == 0
    api.override["/api/v1/usage"] = (200, [1, 2])
    assert run("status")[0] == 0
    del api.override["/api/v1/usage"]
    _config.credentials_path().parent.mkdir(parents=True)
    _config.credentials_path().write_text('{"hosts": ["x"]}')
    assert ok("status")["connected"] is True
    monkeypatch.setattr(cli, "get_started", lambda c: 1 / 0)
    code, err = failed("status")
    assert code == 1 and err["code"] == "internal_error" and "Traceback" not in json.dumps(err)


def test_login_says_so_when_the_key_cannot_be_saved(api, tmp_path, monkeypatch):
    monkeypatch.delenv("PDFCOG_API_KEY")
    (tmp_path / "blocker").write_text("a file, not a folder")
    monkeypatch.setenv("PDFCOG_CONFIG_DIR", str(tmp_path / "blocker" / "config"))
    code, err = failed("login", "--with-key", stdin=Stdin(KEY + "\n"))
    assert code == 1 and err["code"] == "config_not_writable" and "PDFCOG_API_KEY" in err["hint"] and KEY not in json.dumps(err)


def test_O_onto_an_existing_name_keeps_the_link(api, tmp_path):
    ok("repair", "https://example.com/a.pdf", "-O")
    code, err = failed("repair", "https://example.com/a.pdf", "-O")
    assert code == 1 and err["code"] == "file_exists" and err["url"].endswith("/files/repair.pdf") and "--force" in err["hint"]
    assert ok("repair", "https://example.com/a.pdf", "-O", "--force")["saved"] == "repair.pdf"


def test_short_and_pipeline_passwords_are_masked(api, tmp_path):
    (tmp_path / "a.pdf").write_bytes(PDF)
    api.override["/api/v1/pdf/protect"] = (422, {"error": "Bad password hunter2 given.", "code": "invalid_password"})
    code, err = failed("protect", "a.pdf", "--password", "hunter2")
    assert "hunter2" not in json.dumps(err)
    code, err = failed("pipeline", "a.pdf", "--step", "protect:password=hunter2", "--run")
    assert code == 1 and "hunter2" not in json.dumps(err)


def test_wording_is_for_the_command_not_for_mcp(api, monkeypatch):
    for op in OPERATIONS:
        assert "pdf_job_status" not in ok("ops", op["id"])["description"]
    monkeypatch.setenv("PDFCOG_API_KEY", "pdfcog_live_revokedrevokedrevoked")
    hint = failed("status")[1]["hint"]
    assert "pdfcog login" in hint and "connector" not in hint
    monkeypatch.setenv("PDFCOG_API_KEY", KEY)
    code, err = failed("job", "not a job id")
    assert code == 2 and "from-image" not in err.get("hint", "")
