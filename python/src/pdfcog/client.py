"""A small PDFCog API client with no dependencies beyond the standard library.

    from pdfcog import PDFCog
    pdf = PDFCog()                                   # key from PDFCOG_API_KEY
    invoice = pdf.run("parse-document", url="https://example.com/invoice.pdf", templateId="invoice")
    print(invoice["items"], invoice["checks"]["passed"])

Every operation of https://pdfcog.com/api-reference/ is available by its id ("compress") or its tool
name ("pdf_compress"). Operations that make a file answer with a temporary download link; the others
answer with data. Jobs (OCR, Office, parse-document, ...) are followed until they finish.
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import re
import secrets
import time
import urllib.error
import urllib.request
from importlib import resources
from pathlib import Path
from typing import Any, Dict, List, Optional

__all__ = ["PDFCog", "PDFCogError", "OPERATIONS", "operation"]

DEFAULT_BASE_URL = "https://api.pdfcog.com"
USER_AGENT = "pdfcog-python/0.2.0"
JOB_ID = re.compile(r"^[A-Za-z0-9_-]{6,80}$")
# Fields of a finished job worth keeping next to its download link.
JOB_EXTRAS = ("rotatedPages", "undeterminedPages", "textMatches", "inputBytes", "tableSource", "outputBytes", "timing")


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """The API never redirects; refusing keeps the key from following one to another host."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):  # type: ignore[override]
        raise PDFCogError(f"PDFCog answered with a redirect ({code}); not followed.", status=code, code="redirect_refused")


_OPENER = urllib.request.build_opener(_NoRedirect)


def _load_operations() -> List[Dict[str, Any]]:
    text = resources.files("pdfcog").joinpath("operations.json").read_text(encoding="utf-8")
    return json.loads(text)


OPERATIONS: List[Dict[str, Any]] = _load_operations()
_BY_KEY: Dict[str, Dict[str, Any]] = {}
for _op in OPERATIONS:
    _BY_KEY[_op["id"]] = _op
    _BY_KEY[_op["name"]] = _op


def operation(key: str) -> Dict[str, Any]:
    """An operation by id ("parse-document") or tool name ("pdf_parse_document")."""
    try:
        return _BY_KEY[key]
    except KeyError:
        raise KeyError(f"Unknown PDFCog operation {key!r}. See pdfcog.OPERATIONS for the list.") from None


class PDFCogError(Exception):
    """The API refused or failed a call. `status` is the HTTP status (0 for a network failure)."""

    def __init__(self, message: str, *, status: int = 0, code: str = "error", job_id: Optional[str] = None):
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code
        self.job_id = job_id

    def to_dict(self) -> Dict[str, Any]:
        out: Dict[str, Any] = {"error": self.message, "code": self.code, "status": self.status}
        if self.job_id:
            out["jobId"] = self.job_id
        return out


class PDFCog:
    """Client for the PDFCog API.

    api_key   defaults to the PDFCOG_API_KEY environment variable.
    base_url  defaults to PDFCOG_BASE_URL or https://api.pdfcog.com.
    wait      seconds to follow a job before handing back its id (default 300).
    files_dir lets callers name local files by path (``file_path=...``); paths must stay inside
              this folder. Off by default, so a tool call cannot read files on the machine.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        *,
        base_url: Optional[str] = None,
        timeout: float = 120.0,
        wait: float = 300.0,
        poll_interval: float = 1.0,
        files_dir: Optional[str | os.PathLike] = None,
    ):
        self.api_key = api_key or os.environ.get("PDFCOG_API_KEY") or ""
        self.base_url = (base_url or os.environ.get("PDFCOG_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout
        self.wait = wait
        self.poll_interval = poll_interval
        self.files_dir = Path(files_dir).resolve() if files_dir else None
        self.user_agent = USER_AGENT

    # -- HTTP --------------------------------------------------------------------------------

    def _request(self, method: str, path: str, body: Optional[Dict[str, Any]] = None, *,
                 raw: Optional[bytes] = None, content_type: str = "application/json") -> tuple[int, Any]:
        if not self.api_key:
            raise PDFCogError("No PDFCog API key. Pass api_key= or set PDFCOG_API_KEY.", code="no_api_key")
        data = raw if raw is not None else json.dumps(body).encode("utf-8") if body is not None else None
        req = urllib.request.Request(self.base_url + path, data=data, method=method)
        req.add_unredirected_header("Authorization", f"Bearer {self.api_key}")
        req.add_header("Accept", "application/json")
        req.add_header("User-Agent", self.user_agent)
        if data is not None:
            req.add_header("Content-Type", content_type)
        try:
            with _OPENER.open(req, timeout=self.timeout) as res:
                return res.status, _decode(res.read(), res.headers.get("Content-Type", ""))
        except urllib.error.HTTPError as err:
            try:
                raw = err.read()
            except (http.client.HTTPException, OSError):
                raw = b""
            payload = _decode(raw, err.headers.get("Content-Type", "") if err.headers else "")
            if isinstance(payload, dict) and payload.get("error"):
                message = str(payload["error"])
                retry = err.headers.get("Retry-After") if err.headers else None
                if err.code in (429, 503) and retry and retry.strip().isdigit():
                    message += f" Try again in {retry.strip()} seconds."
                raise PDFCogError(message, status=err.code, code=str(payload.get("code") or "error")) from None
            raise PDFCogError(f"PDFCog answered HTTP {err.code}.", status=err.code, code="http_error") from None
        except PDFCogError:
            raise
        except (urllib.error.URLError, http.client.HTTPException, TimeoutError, OSError, ValueError) as err:
            reason = getattr(err, "reason", err)
            raise PDFCogError(f"Could not reach PDFCog: {reason}", code="network_error") from None

    # -- Files -------------------------------------------------------------------------------

    def _local_file(self, path: str) -> Dict[str, str]:
        if self.files_dir is None:
            raise PDFCogError("Local file paths are off. Create the client with files_dir=... to allow them.", code="local_files_off")
        if not isinstance(path, str) or not path or "\x00" in path:
            raise PDFCogError("A file path must be a non-empty text without NUL characters.", code="invalid_path")
        target = (self.files_dir / path).resolve()
        if target != self.files_dir and self.files_dir not in target.parents:
            raise PDFCogError(f"{path!r} is outside the allowed folder.", code="path_not_allowed")
        if not target.is_file():
            raise PDFCogError(f"No file at {path!r}.", code="file_not_found")
        return {"base64": base64.b64encode(target.read_bytes()).decode("ascii"), "name": target.name}

    def _with_local_files(self, args: Dict[str, Any]) -> Dict[str, Any]:
        out = dict(args)
        if out.get("file_path") is not None:
            out["file"] = self._local_file(str(out.pop("file_path")))
        else:
            out.pop("file_path", None)
        if out.get("file_paths") is not None:
            paths = out.pop("file_paths")
            paths = [paths] if isinstance(paths, str) else list(paths)
            out["files"] = [self._local_file(str(p)) for p in paths]
        else:
            out.pop("file_paths", None)
        if out.get("image_path") is not None:
            out["image"] = self._local_file(str(out.pop("image_path")))
        else:
            out.pop("image_path", None)
        return out

    # -- Operations --------------------------------------------------------------------------

    def run(self, op_key: str, **args: Any) -> Dict[str, Any]:
        """Run an operation and return its result: data, or a download link ({url, name, ...})."""
        op = operation(op_key)
        body = {k: v for k, v in self._with_local_files(args).items() if v is not None}
        for key in ("callback", "async"):
            body.pop(key, None)
        if not op["data"]:
            body["output"] = "link"
        deadline = time.monotonic() + self.wait
        status, answer = self._request("POST", op["path"], body)
        return self._finish(op, status, answer, deadline)

    def upload(self, op_key: str, files: List[tuple], **args: Any) -> Dict[str, Any]:
        """Run an operation with files sent as a multipart upload (for files too big for JSON).

        files is a list of (field, file name, bytes), for example [("file", "scan.pdf", data)];
        repeat the field for operations that take several files. Other arguments are form fields.
        """
        op = operation(op_key)
        fields = {k: v for k, v in args.items() if v is not None and k not in ("callback", "async")}
        if not op["data"]:
            fields["output"] = "link"
        raw, content_type = _multipart(fields, files)
        deadline = time.monotonic() + self.wait
        status, answer = self._request("POST", op["path"], raw=raw, content_type=content_type)
        return self._finish(op, status, answer, deadline)

    def _finish(self, op: Dict[str, Any], status: int, answer: Any, deadline: float) -> Dict[str, Any]:
        if status == 202:
            job_id = (answer or {}).get("jobId") if isinstance(answer, dict) else None
            if not job_id:
                raise PDFCogError("PDFCog started a job but sent no job id.", status=status, code="no_job_id")
            return self._follow(op, job_id, deadline)
        return _result(op, answer)

    def job(self, job_id: str) -> Dict[str, Any]:
        """A job's status; once it is ready, its result as well (download link or data)."""
        if not isinstance(job_id, str) or not JOB_ID.match(job_id):
            raise PDFCogError("That is not a PDFCog job id.", code="invalid_job_id")
        _, view = self._request("GET", f"/api/v1/jobs/{job_id}")
        if not isinstance(view, dict):
            raise PDFCogError("PDFCog answered a job check without JSON.", code="bad_answer", job_id=job_id)
        if view.get("status") == "ready" and not view.get("result"):
            _, data = self._request("GET", f"/api/v1/jobs/{job_id}/result")
            view = {**view, "result": data}
        return view

    def usage(self) -> Dict[str, Any]:
        """The key's plan, limits and recent use."""
        return self._request("GET", "/api/v1/usage")[1]

    def templates(self) -> Any:
        """Saved parser and HTML templates of this account."""
        return self._request("GET", "/api/v1/templates")[1]

    def _follow(self, op: Dict[str, Any], job_id: str, deadline: float) -> Dict[str, Any]:
        while True:
            _, view = self._request("GET", f"/api/v1/jobs/{job_id}")
            view = view if isinstance(view, dict) else {}
            state = view.get("status")
            if state == "ready":
                if op["data"]:
                    _, data = self._request("GET", f"/api/v1/jobs/{job_id}/result")
                    return data if isinstance(data, dict) else {"result": data}
                link = view.get("result") or {}
                if not link.get("url"):
                    raise PDFCogError("The job finished but its download link has expired. Run it again.", code="job_expired", job_id=job_id)
                return {**link, **{k: view[k] for k in JOB_EXTRAS if k in view and k not in link}, "jobId": job_id}
            if state in ("failed", "cancelled"):
                raise PDFCogError(str(view.get("error") or "The job failed."), code=str(view.get("code") or state), job_id=job_id)
            if time.monotonic() >= deadline:
                return {"jobId": job_id, "status": state or "running", "percent": view.get("percent", 0),
                        "note": "Still running. Check again later with job(jobId) or the pdf_job_status tool."}
            time.sleep(self.poll_interval)


def _form_value(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False)
    return str(value)


def _multipart(fields: Dict[str, Any], files: List[tuple]) -> tuple[bytes, str]:
    """A multipart/form-data body: plain fields first, then the files."""
    boundary = "pdfcog" + secrets.token_hex(16)
    out: List[bytes] = []
    for key, value in fields.items():
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n'.encode("utf-8"))
        out.append(_form_value(value).encode("utf-8") + b"\r\n")
    for field, name, data in files:
        safe = re.sub(r'["\r\n\\]', "_", str(name or "file"))
        out.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{field}"; filename="{safe}"\r\n'
                   f"Content-Type: application/octet-stream\r\n\r\n".encode("utf-8"))
        out.append(bytes(data) + b"\r\n")
    out.append(f"--{boundary}--\r\n".encode("ascii"))
    return b"".join(out), f"multipart/form-data; boundary={boundary}"


def _decode(raw: bytes, content_type: str) -> Any:
    text = raw.decode("utf-8", errors="replace")
    if "json" in content_type or text[:1] in ("{", "["):
        try:
            return json.loads(text)
        except ValueError:
            pass
    return text


def _result(op: Dict[str, Any], answer: Any) -> Dict[str, Any]:
    if not op["data"] and not isinstance(answer, dict):
        raise PDFCogError("PDFCog answered without a download link.", code="no_link")
    if isinstance(answer, dict):
        if not op["data"] and not answer.get("url"):
            raise PDFCogError("PDFCog answered without a download link.", code="no_link")
        return answer
    return {"result": answer}
