import base64
import json

import pytest

from conftest import INVOICE, KEY
from pdfcog import OPERATIONS, PDFCog, PDFCogError, operation


def client(api, **kw):
    return PDFCog(KEY, base_url=api.base_url, poll_interval=0.01, **kw)


def test_operations_list_is_complete():
    assert len(OPERATIONS) >= 51
    assert operation("parse-document") is operation("pdf_parse_document")
    for op in OPERATIONS:
        assert op["name"].startswith("pdf_") and op["path"].startswith("/api/v1/") and op["inputSchema"]["type"] == "object"
    with pytest.raises(KeyError):
        operation("pdf_nope")


def test_sync_file_operation_asks_for_a_link(api):
    out = client(api).run("merge", urls=["https://example.com/a.pdf", "https://example.com/b.pdf"])
    assert out["url"].endswith("/files/abc")
    method, path, body = api.calls[-1]
    assert (method, path) == ("POST", "/api/v1/pdf/merge") and body["output"] == "link"


def test_data_operation_sends_no_output_and_drops_none(api):
    assert client(api).run("pdf_info", url="https://example.com/a.pdf", pages=None) == {"pages": 5, "encrypted": False}
    body = api.calls[-1][2]
    assert "output" not in body and "pages" not in body


def test_text_answer_is_wrapped(api):
    assert client(api).run("to-text", url="https://example.com/a.pdf") == {"result": "x" * 500}


def test_file_job_is_followed_to_its_link(api):
    out = client(api).run("compress", url="https://example.com/a.pdf", callback="https://evil.example", **{"async": True})
    assert out["url"].endswith("/files/def") and out["jobId"] == "c" * 32
    body = api.calls[0][2]
    assert "callback" not in body and "async" not in body


def test_data_job_reads_its_result(api):
    out = client(api).run("parse-document", url="https://example.com/i.pdf", templateId="invoice")
    assert out == INVOICE
    assert ("GET", "/api/v1/jobs/" + "p" * 32 + "/result", None) in api.calls


def test_failed_job_raises_with_code(api):
    with pytest.raises(PDFCogError) as e:
        client(api).run("parse-document", url="https://example.com/i.pdf", templateId="broken")
    assert e.value.code == "no_match" and e.value.job_id == "f" * 32


def test_wait_runs_out_returns_job_id(api):
    out = client(api, wait=0.05).run("parse-document", url="https://example.com/i.pdf", templateId="slow")
    assert out["jobId"] == "s" * 32 and out["status"] == "running" and "note" in out


def test_api_errors_and_bad_key(api, monkeypatch):
    monkeypatch.delenv("PDFCOG_API_KEY", raising=False)
    with pytest.raises(PDFCogError) as e:
        client(api).run("ocr", url="https://example.com/big.pdf")
    assert (e.value.status, e.value.code) == (413, "file_too_large")
    with pytest.raises(PDFCogError) as e:
        PDFCog("wrong", base_url=api.base_url).run("info", url="https://example.com/a.pdf")
    assert e.value.code == "unauthorized"
    with pytest.raises(PDFCogError) as e:
        PDFCog("", base_url=api.base_url).run("info", url="https://example.com/a.pdf")
    assert e.value.code == "no_api_key"


def test_network_error_is_a_pdfcog_error():
    with pytest.raises(PDFCogError) as e:
        PDFCog(KEY, base_url="http://127.0.0.1:9", timeout=2).run("info", url="https://example.com/a.pdf")
    assert e.value.code == "network_error"


def test_job_check_and_usage(api):
    c = client(api)
    api.jobs["p" * 32] = ["ready"]
    api.job_result["p" * 32] = INVOICE
    view = c.job("p" * 32)
    assert view["status"] == "ready" and view["result"] == INVOICE
    assert c.usage() == {"tier": "internal"}


def test_local_files_off_by_default(api, tmp_path):
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4 a")
    with pytest.raises(PDFCogError) as e:
        client(api).run("info", file_path=str(tmp_path / "a.pdf"))
    assert e.value.code == "local_files_off"
    assert api.calls == []


def test_local_files_inside_folder_only(api, tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "in" / "a.pdf").write_bytes(b"%PDF-1.4 a")
    (tmp_path / "secret.txt").write_text("no")
    c = client(api, files_dir=tmp_path / "in")
    c.run("info", file_path="a.pdf")
    sent = api.calls[-1][2]["file"]
    assert base64.b64decode(sent["base64"]) == b"%PDF-1.4 a" and sent["name"] == "a.pdf" and "file_path" not in api.calls[-1][2]
    for bad in ("../secret.txt", str(tmp_path / "secret.txt")):
        with pytest.raises(PDFCogError) as e:
            c.run("info", file_path=bad)
        assert e.value.code == "path_not_allowed"
    with pytest.raises(PDFCogError) as e:
        c.run("info", file_path="missing.pdf")
    assert e.value.code == "file_not_found"
    c.run("merge", file_paths=["a.pdf", "a.pdf"])
    assert len(api.calls[-1][2]["files"]) == 2


def test_local_file_symlink_out_of_folder_is_refused(api, tmp_path):
    (tmp_path / "in").mkdir()
    (tmp_path / "secret.txt").write_text("no")
    (tmp_path / "in" / "link.pdf").symlink_to(tmp_path / "secret.txt")
    with pytest.raises(PDFCogError) as e:
        client(api, files_dir=tmp_path / "in").run("info", file_path="link.pdf")
    assert e.value.code == "path_not_allowed"


def test_operations_json_matches_the_api_spec():
    """The committed tool list must match server/mcp-tools.generated.mjs (needs Node and the repo)."""
    import shutil
    import subprocess
    from pathlib import Path
    script = Path(__file__).resolve().parent.parent / "scripts" / "export-operations.mjs"
    server = script.parents[3] / "server" / "mcp-tools.generated.mjs"
    if not shutil.which("node") or not server.exists():
        pytest.skip("needs node and the pdfcog repo")
    run = subprocess.run(["node", str(script), "--check"], capture_output=True, text=True)
    assert run.returncode == 0, run.stderr


def test_qa_round1_fixes(api, tmp_path):
    c = client(api)
    # Data result of a job that outlived the wait is kept, even when it is not JSON.
    api.jobs["x" * 32] = ["ready"]
    api.job_result["x" * 32] = "<doc/>"
    assert c.job("x" * 32)["result"] == "<doc/>"
    # Job ids are checked before they reach a URL.
    for bad in ("a b", "a\nb", "../usage", "", None):
        with pytest.raises(PDFCogError) as e:
            c.job(bad)
        assert e.value.code == "invalid_job_id"
    # Redirects are refused (the key must not follow them).
    with pytest.raises(PDFCogError) as e:
        c._request("GET", "/api/v1/redirect")
    assert e.value.code == "redirect_refused"
    # 429 says when to retry.
    with pytest.raises(PDFCogError) as e:
        c._request("GET", "/api/v1/busy")
    assert e.value.status == 429 and "7 seconds" in e.value.message
    # A file operation that answers without JSON is an error, not a result.
    with pytest.raises(PDFCogError) as e:
        c.run("rotate", url="https://example.com/a.pdf", angle=90)
    assert e.value.code == "no_link"
    # File-job extras stay next to the link.
    out = c.run("compress", url="https://example.com/a.pdf")
    assert out["rotatedPages"] == [{"page": 1, "angle": 90}]
    # NUL in a path and a single string for file_paths.
    (tmp_path / "a.pdf").write_bytes(b"%PDF-1.4")
    lc = client(api, files_dir=tmp_path)
    with pytest.raises(PDFCogError) as e:
        lc.run("info", file_path="a\x00")
    assert e.value.code == "invalid_path"
    lc.run("merge", file_paths="a.pdf")
    assert len(api.calls[-1][2]["files"]) == 1
