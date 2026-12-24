"""The pdfcog command: PDFCog from a terminal, for people and for AI agents.

    pdfcog login                         save an API key (typed hidden, or piped with --with-key)
    pdfcog status                        connection, plan and requests left
    pdfcog compress report.pdf -o small.pdf
    pdfcog parse-document invoice.pdf --template-id invoice
    pdfcog pipeline scan.pdf --step ocr --step compress        a dry run unless --run

Made for scripts and agents: JSON on stdout when --json is given or stdout is not a terminal,
errors as JSON on stderr, fixed exit codes, no prompts unless a terminal is attached, and a key is
never printed or taken as an argument. Uses only the standard library.
"""
from __future__ import annotations

import argparse
import base64
import difflib
import getpass
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from . import __version__, _config
from ._tools import job_status
from ._workflows import MAX_STEPS, explain_error, get_started, plan_workflow, run_pipeline, validate_pipeline
from .client import DEFAULT_BASE_URL, OPERATIONS, PDFCog, PDFCogError

EXIT_OK, EXIT_FAILED, EXIT_USAGE, EXIT_AUTH, EXIT_LIMIT, EXIT_NETWORK, EXIT_RUNNING = 0, 1, 2, 3, 4, 5, 6
EXIT_CODES = {
    EXIT_OK: "success",
    EXIT_FAILED: "the API refused the call or the operation failed",
    EXIT_USAGE: "wrong usage: unknown command, bad flag, missing argument, unreadable file",
    EXIT_AUTH: "not signed in, or the key was refused",
    EXIT_LIMIT: "a plan limit was reached (requests, file size); wait or tell the user",
    EXIT_NETWORK: "PDFCog could not be reached",
    EXIT_RUNNING: "the job is still running; its jobId is in the output, check it with: pdfcog job JOBID",
}

# JSON bodies may hold 10 MiB of files; above this the files go as a multipart upload instead.
INLINE_MAX_BYTES = 8 * 1024 * 1024
JSON_FILE_MAX_BYTES = 10 * 1024 * 1024
DOWNLOAD_MAX_BYTES = 2 * 1024 * 1024 * 1024
LOOPBACK = {"localhost", "127.0.0.1", "::1"}
FILE_PROPS = ("file", "url", "files", "urls")
# Long text arguments: "@path" reads the text from a file, "@-" from stdin.
TEXT_FILE_PROPS = {"html", "markdown", "xml", "template", "header", "footer"}
SECRET_PROPS = {"password"}
DASHBOARD = "https://pdfcog.com/dashboard/"

_OPS = {o["id"]: o for o in OPERATIONS}
_OP_ALIASES = {**{o["id"]: o["id"] for o in OPERATIONS}, **{o["name"]: o["id"] for o in OPERATIONS},
               **{o["id"].replace("-", "_"): o["id"] for o in OPERATIONS}}


class CliError(Exception):
    def __init__(self, message: str, *, code: str = "error", exit_code: int = EXIT_FAILED, status: int = 0,
                 hint: Optional[str] = None, extra: Optional[Dict[str, Any]] = None):
        super().__init__(message)
        self.message, self.code, self.exit_code, self.status, self.hint, self.extra = message, code, exit_code, status, hint, extra or {}


def usage_error(message: str, hint: Optional[str] = None, code: str = "usage") -> CliError:
    return CliError(message, code=code, exit_code=EXIT_USAGE, hint=hint)


class Ctx:
    """What a command needs to print: the streams, the output mode and the secrets to keep out."""

    def __init__(self, stdout, stderr, json_mode: bool, quiet: bool = False):
        self.stdout, self.stderr, self.json_mode, self.quiet = stdout, stderr, json_mode, quiet
        self.secrets: List[str] = []    # API keys: masked in everything printed
        self.passwords: List[str] = []  # PDF passwords: masked in error text, where an API might quote them

    def _scrub(self, value: Any) -> Any:
        """Error details with passwords replaced, in values only, before they are turned into JSON."""
        if isinstance(value, str):
            for secret in self.passwords:
                if len(secret) >= 4:
                    value = value.replace(secret, "***")
            return value
        if isinstance(value, dict):
            return {k: self._scrub(v) for k, v in value.items()}
        return [self._scrub(v) for v in value] if isinstance(value, list) else value

    def _clean(self, text: str) -> str:
        text = _config.redact(text, *self.secrets)
        return re.sub(r"pdfcog_live_[A-Za-z0-9_-]{4,}", lambda m: _config.mask(m.group(0)) or "pdfcog_live_...", text)

    def emit(self, data: Any, human: Optional[str] = None) -> None:
        """The result: JSON in JSON mode, otherwise the human text (or indented JSON when there is none)."""
        if self.json_mode or human is None:
            text = json.dumps(data, indent=2, ensure_ascii=False)
        else:
            text = human
        self.stdout.write(self._clean(text) + "\n")

    def note(self, text: str) -> None:
        """A line for a person, on stderr; left out in JSON and quiet mode."""
        if not self.json_mode and not self.quiet:
            self.stderr.write(self._clean(text) + "\n")

    def fail(self, err: CliError) -> int:
        try:
            return self._fail(err)
        except OSError:
            return err.exit_code

    def _fail(self, err: CliError) -> int:
        err.message, err.hint, err.extra = self._scrub(err.message), self._scrub(err.hint), self._scrub(err.extra)
        if self.json_mode:
            body: Dict[str, Any] = {"message": err.message, "code": err.code, "exitCode": err.exit_code}
            if err.status:
                body["status"] = err.status
            if err.hint:
                body["hint"] = err.hint
            body.update(err.extra)
            self.stderr.write(self._clean(json.dumps({"error": body}, indent=2, ensure_ascii=False)) + "\n")
        else:
            self.stderr.write(self._clean(f"error: {err.message} [{err.code}]") + "\n")
            if err.hint:
                self.stderr.write(self._clean(f"hint: {err.hint}") + "\n")
        return err.exit_code


# -- Words: MCP tool names to commands ----------------------------------------------------------

_TOOL_COMMANDS = {
    "pdfcog_get_started": "pdfcog status", "pdfcog_plan_workflow": "pdfcog plan", "pdfcog_run_pipeline": "pdfcog pipeline",
    "pdfcog_explain_error": "pdfcog explain", "pdf_job_status": "pdfcog job", "list_templates": "pdfcog templates",
}


def tool_to_command(tool: str) -> Optional[str]:
    if tool in _TOOL_COMMANDS:
        return _TOOL_COMMANDS[tool]
    op_id = _OP_ALIASES.get(tool)
    return f"pdfcog {op_id}" if op_id else None


def cli_words(text: Any) -> Any:
    """Advice written for the MCP tools, reworded for this command (pdf_ocr becomes pdfcog ocr)."""
    if isinstance(text, list):
        return [cli_words(t) for t in text]
    if not isinstance(text, str):
        return text
    text = re.sub(r"\b(pdfcog_[a-z_]+|pdf_[a-z_]+|list_templates)\b", lambda m: tool_to_command(m.group(1)) or m.group(1), text)
    text = text.replace("with dryRun true first", "as a dry run first (the default)").replace("Set dryRun to false", "Add --run")
    text = text.replace("Give the first file in input as url or file.", "Give the first file (a local path or a link) before the steps.")
    text = text.replace("saved with the save_template tool", "saved in the PDFCog account (pdfcog templates lists them)")
    return text.replace("dryRun false", "--run").replace("dryRun true", "a dry run")


# -- Errors -------------------------------------------------------------------------------------

def exit_and_hint(code: str, status: int = 0) -> Tuple[int, Optional[str]]:
    """The exit code for a kind of failure, and the documented fix in this command's words."""
    if code in ("no_api_key",) or status in (401, 403) or code in ("unauthorized", "forbidden_scope"):
        exit_code = EXIT_AUTH
    elif status == 429 or code in ("rate_limited", "quota_exceeded", "server_busy"):
        exit_code = EXIT_LIMIT
    elif code == "network_error":
        exit_code = EXIT_NETWORK
    elif code == "still_running":
        exit_code = EXIT_RUNNING
    elif code == "invalid_pipeline":
        exit_code = EXIT_USAGE
    else:
        exit_code = EXIT_FAILED
    hint = None
    if code == "no_api_key":
        hint = "Run: pdfcog login (or set PDFCOG_API_KEY). A free key: https://pdfcog.com/signup/"
    elif code == "network_error":
        hint = "Check the connection and PDFCOG_BASE_URL, then try again."
    elif code == "invalid_job_id":
        exit_code, hint = EXIT_USAGE, "Use the jobId a command printed."
    elif code == "unauthorized" or status == 401:
        hint = f"Create a key at {DASHBOARD} and run pdfcog login, or correct PDFCOG_API_KEY."
    else:
        known = explain_error(code, status or None, None)
        if known.get("known"):
            hint = cli_words(known["fix"])
    return exit_code, hint


def from_api_error(err: PDFCogError) -> CliError:
    """A client error as a CLI error: the exit code by kind, the documented fix as the hint."""
    code, status = err.code, err.status
    exit_code, hint = exit_and_hint(code, status)
    extra = {"jobId": err.job_id} if err.job_id else {}
    return CliError(err.message, code=code, exit_code=exit_code, status=status, hint=hint, extra=extra)


# -- Sign-in ------------------------------------------------------------------------------------

def base_url_from(args: argparse.Namespace) -> str:
    url = (getattr(args, "base_url", None) or os.environ.get("PDFCOG_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
    try:
        parts = urllib.parse.urlsplit(url)
        host = parts.hostname
    except ValueError:
        parts, host = None, None
    if parts is None or parts.scheme not in ("http", "https") or not host:
        raise usage_error(f"{url!r} is not an http or https address.", code="invalid_base_url")
    if parts.scheme == "http" and parts.hostname not in LOOPBACK:
        raise usage_error("Refusing to send an API key over plain http. Use an https address.", code="insecure_base_url")
    if parts.username or parts.password:
        raise usage_error("The API address may not hold a user name or password.", code="invalid_base_url")
    return url


def _seconds(value: Any, flag: str, default: float, *, zero: bool = False) -> float:
    if value is None:
        return default
    if value != value or value in (float("inf"), float("-inf")) or value < 0 or (value == 0 and not zero) or value > 86400:
        raise usage_error(f"{flag} must be a number of seconds {'from 0' if zero else 'above 0'} up to 86400.", code="invalid_argument")
    return float(value)


def make_client(ctx: Ctx, args: argparse.Namespace, *, need_key: bool = True) -> PDFCog:
    base = base_url_from(args)
    key, source = _config.resolve_key(base)
    if key:
        ctx.secrets.append(key)
    elif need_key:
        raise from_api_error(PDFCogError("Not signed in: no PDFCog API key was found.", code="no_api_key"))
    client = PDFCog(key or "", base_url=base, timeout=_seconds(getattr(args, "timeout", None), "--timeout", 120.0),
                    wait=_seconds(getattr(args, "wait", None), "--wait", 300.0, zero=True))
    client.user_agent = f"pdfcog-cli/{__version__}"
    client.key_source = source  # type: ignore[attr-defined]
    return client


def _read_key(ctx: Ctx, args: argparse.Namespace, stdin) -> str:
    if args.extra:
        raise usage_error("Do not pass a key as an argument: it would stay in the shell history.",
                          hint="Run `pdfcog login` and paste it at the hidden prompt, or pipe it: pdfcog login --with-key < key.txt")
    if args.with_key or not stdin.isatty():
        key = stdin.readline().strip()
        if not key:
            raise usage_error("No key arrived on stdin.", hint="Pipe it: pdfcog login --with-key < key.txt . Or set PDFCOG_API_KEY instead of signing in.")
        return key
    ctx.stderr.write(f"Create or copy an API key at {DASHBOARD}\nPaste it here (it is not shown): ")
    ctx.stderr.flush()
    try:
        key = getpass.getpass("").strip()
    except (EOFError, KeyboardInterrupt):
        raise usage_error("Sign-in was cancelled.", code="cancelled") from None
    if not key:
        raise usage_error("No key was entered.")
    return key


def cmd_login(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    base = base_url_from(args)
    key = _read_key(ctx, args, stdin)
    ctx.secrets.append(key)
    if re.search(r"\s", key) or len(key) < 16:
        raise usage_error("That does not look like a PDFCog API key.", hint=f"Keys start with pdfcog_live_ . Copy one from {DASHBOARD}", code="invalid_key")
    client = PDFCog(key, base_url=base, timeout=_seconds(args.timeout, "--timeout", 30.0))
    client.user_agent = f"pdfcog-cli/{__version__}"
    try:
        usage = client.usage()
    except PDFCogError as err:
        out = from_api_error(err)
        out.message += " Nothing was saved."
        raise out from None
    try:
        path = _config.save_key(base, key)
    except OSError as err:
        raise CliError(f"The key is good, but it could not be saved in {_config.config_dir()}: {err.strerror or err}", code="config_not_writable",
                       hint="Set PDFCOG_CONFIG_DIR to a folder you can write to, or set PDFCOG_API_KEY instead of signing in.") from None
    data: Dict[str, Any] = {"signedIn": True, "key": _config.mask(key), "plan": usage.get("tier") if isinstance(usage, dict) else None,
                            "savedTo": str(path), "baseUrl": base}
    if os.environ.get(_config.ENV_KEY):
        data["note"] = "PDFCOG_API_KEY is set in this shell and wins over the saved key."
    ctx.emit(data, f"Signed in. Key {data['key']} saved to {path} (readable only by you)." + (f"\nPlan: {data['plan']}" if data["plan"] else "")
             + (f"\nNote: {data['note']}" if data.get("note") else ""))
    return EXIT_OK


def cmd_logout(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    base = base_url_from(args)
    removed = _config.delete_key(base)
    data: Dict[str, Any] = {"signedOut": removed, "baseUrl": base}
    if os.environ.get(_config.ENV_KEY):
        data["note"] = "PDFCOG_API_KEY is still set in this shell; unset it to stop using that key."
    ctx.emit(data, ("The saved key was removed." if removed else "No saved key to remove.") + (f"\nNote: {data['note']}" if data.get("note") else ""))
    return EXIT_OK


def cmd_status(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    client = make_client(ctx, args)
    try:
        usage = client.usage()
    except PDFCogError as err:
        raise from_api_error(err) from None
    client.usage = lambda: usage  # type: ignore[method-assign]
    data = get_started(client)
    data["next"] = ['Say the job in one sentence: pdfcog plan "read invoices into a sheet"', "List operations: pdfcog ops", "Help for one: pdfcog compress --help"] \
        if data.get("requestsLeft") != 0 else cli_words(data.get("next"))
    data["auth"] = {"key": _config.mask(client.api_key), "source": client.key_source}  # type: ignore[attr-defined]
    data["baseUrl"], data["cliVersion"] = client.base_url, __version__
    lines = [f"Connected to {client.base_url} with key {data['auth']['key']} ({data['auth']['source']}).",
             f"Plan: {data.get('plan')}    Requests left: {data.get('requestsLeft')}    Saved templates: {data.get('savedTemplates')}"]
    lines += [f"Next: {n}" for n in data["next"]]
    ctx.emit(data, "\n".join(lines))
    return EXIT_OK


def cmd_usage(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    client = make_client(ctx, args)
    try:
        ctx.emit(client.usage())
    except PDFCogError as err:
        raise from_api_error(err) from None
    return EXIT_OK


def cmd_templates(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    client = make_client(ctx, args)
    try:
        ctx.emit(client.templates())
    except PDFCogError as err:
        raise from_api_error(err) from None
    return EXIT_OK


# -- Operations: flags from the API's own schemas -----------------------------------------------

def flag_name(prop: str) -> str:
    return "--" + re.sub(r"(?<!^)(?=[A-Z])", "-", prop).lower()


def _is_file_object(spec: Dict[str, Any]) -> bool:
    return spec.get("type") == "object" and "base64" in (spec.get("properties") or {})


def _help(text: str) -> str:
    return re.sub(r"\s+", " ", cli_words(text or "")).strip().replace("%", "%%")


def op_summary(op: Dict[str, Any]) -> Dict[str, Any]:
    return {"id": op["id"], "command": f"pdfcog {op['id']}", "title": op["title"], "returns": "data" if op["data"] else "file",
            "runsAs": op["mode"], "summary": re.split(r"(?<=\.)\s", op["description"], maxsplit=1)[0]}


def takes_inputs(op: Dict[str, Any]) -> str:
    """How the operation takes files: "many", "one", or "" for none."""
    props = op["inputSchema"].get("properties", {})
    if "files" in props or "urls" in props:
        return "many"
    return "one" if "file" in props or "url" in props else ""


EXAMPLES = {
    "from-html": "pdfcog from-html --html @page.html -o page.pdf",
    "from-markdown": "pdfcog from-markdown --markdown @notes.md -o notes.pdf",
    "from-image": "pdfcog from-image scan1.jpg scan2.jpg -o scans.pdf",
    "from-office": "pdfcog from-office report.docx -o report.pdf",
    "from-email": "pdfcog from-email message.eml -o message.pdf",
    "from-template": "pdfcog from-template --template @invoice.html --data @invoice.json -o invoice.pdf",
    "decode-email": "pdfcog decode-email message.eml",
    "extract-email-attachments": "pdfcog extract-email-attachments message.eml -o attachments.zip",
    "convert-spreadsheet": "pdfcog convert-spreadsheet prices.xlsx --format csv -o prices.csv",
    "parse-document": "pdfcog parse-document invoice.pdf --template-id invoice",
    "watermark": "pdfcog watermark input.pdf --text DRAFT -o draft.pdf",
    "barcode": "pdfcog barcode --text https://pdfcog.com --type qrcode -o code.png",
    "add-attachments": "pdfcog add-attachments report.pdf data.csv -o report-with-data.pdf",
    "merge-any": "pdfcog merge-any cover.docx report.pdf photo.jpg -o all.pdf",
    "einvoice-validate": "pdfcog einvoice validate invoice.json --profile xrechnung",
    "einvoice-create": "pdfcog einvoice create invoice.json --profile xrechnung --format xml -o invoice.xml",
    "einvoice-embed": "pdfcog einvoice embed invoice-pdfa3.pdf --invoice @invoice.json --profile factur-x-en16931 -o e-invoice.pdf",
    "einvoice-extract": "pdfcog einvoice extract e-invoice.pdf",
}


def op_example(op: Dict[str, Any]) -> str:
    if op["id"] in EXAMPLES:
        return EXAMPLES[op["id"]]
    props = op["inputSchema"].get("properties", {})
    parts = [f"pdfcog {op['id']}"]
    kind = takes_inputs(op)
    if kind == "many":
        parts.append("a.pdf b.pdf")
    elif kind == "one":
        parts.append("https://example.com/page" if "file" not in props else "input.pdf")
    for name in op["inputSchema"].get("required", []):
        spec = props.get(name, {})
        if name in FILE_PROPS:
            continue
        if spec.get("type") in ("object", "array"):
            parts.append(f"{flag_name(name)} @{name}.json")
        elif spec.get("type") in ("integer", "number"):
            parts.append(f"{flag_name(name)} 90" if name == "angle" else f"{flag_name(name)} 1")
        else:
            parts.append(f"{flag_name(name)} {'-' if name in SECRET_PROPS else '1-3' if name == 'pages' else 'TEXT'}")
    if not op["data"]:
        parts.append("-o result" + _extension(op))
    return " ".join(parts)


def _extension(op: Dict[str, Any]) -> str:
    oid = op["id"]
    for key, ext in (("to-csv", ".csv"), ("to-xlsx", ".xlsx"), ("to-html", ".html"), ("to-image", ".zip"), ("split", ".zip"), ("extract-", ".zip"),
                     ("barcode", ".png"), ("convert-spreadsheet", ".csv"), ("einvoice-create", ".xml")):
        if oid.startswith(key) or oid == key:
            return ext
    return ".pdf"


class _Parser(argparse.ArgumentParser):
    out: Any = None  # where --help goes; main() sets it to its stdout

    def _print_message(self, message, file=None):
        if message:
            (self.out or sys.stdout).write(message)

    def error(self, message: str):  # argparse would print usage and exit; the CLI answers in its own format
        raise usage_error(message[:1].upper() + message[1:], hint=f"See: {self.prog} --help")


def _common() -> argparse.ArgumentParser:
    common = argparse.ArgumentParser(add_help=False)
    g = common.add_argument_group("output and connection")
    g.add_argument("--json", action="store_true", help="JSON on stdout and JSON errors on stderr (the default when stdout is not a terminal)")
    g.add_argument("--quiet", "-q", action="store_true", help="no progress notes on stderr")
    g.add_argument("--base-url", metavar="URL", help="API address (default: PDFCOG_BASE_URL or https://api.pdfcog.com)")
    g.add_argument("--timeout", type=float, metavar="SECONDS", help="seconds to wait for one HTTP answer (default 120)")
    return common


def _parser(prog: str, description: str, epilog: str = "") -> _Parser:
    return _Parser(prog=prog, description=description, epilog=epilog, parents=[_common()], formatter_class=argparse.RawDescriptionHelpFormatter)


def _add_result_flags(p: argparse.ArgumentParser) -> None:
    g = p.add_argument_group("result")
    g.add_argument("-o", "--output", metavar="PATH", help="save the result here (a file result is downloaded; data is written as JSON)")
    g.add_argument("-O", "--save", action="store_true", help="download a file result into this folder under the name PDFCog gives it")
    g.add_argument("--force", action="store_true", help="overwrite an existing file")
    g.add_argument("--wait", type=float, metavar="SECONDS", help="seconds to follow a long job before handing back its jobId (default 300; 0 does not wait)")


def build_op_parser(op: Dict[str, Any]) -> _Parser:
    props = op["inputSchema"].get("properties", {})
    required = [r for r in op["inputSchema"].get("required", []) if r not in FILE_PROPS]
    kind = takes_inputs(op)
    notes = [f"Returns: {'data (JSON on stdout)' if op['data'] else 'a file: a download link valid for one hour, saved with -o PATH or -O'}.",
             "Uses one request of the plan." + (" Runs as a job: followed for --wait seconds." if op["mode"] == "job" else "")]
    if required:
        notes.append("Required: " + ", ".join(flag_name(r) for r in required) + ".")
    epilog = "\n".join(notes) + f"\n\nExample:\n  {op_example(op)}\n\nReference: https://pdfcog.com/api-reference/"
    p = _parser(f"pdfcog {op['id']}", f"{op['title']}. {cli_words(op['description'])}".replace("%", "%%"), epilog)
    if not kind and "invoice" in props:
        p.add_argument("inputs", nargs="*", metavar="INVOICE_JSON", help="the invoice as a .json file (the same as --invoice @path)")
    if kind:
        what = "files or links, in order (all local paths, or all http(s) links)" if kind == "many" else \
            ("a link" if "file" not in props else "a local path" if "url" not in props else "a local path, an http(s) link, or - for stdin")
        p.add_argument("inputs", nargs="*", metavar="FILE_OR_URL", help=what + (". A .json path is read as --invoice" if "invoice" in props else ""))
        if "file" in props or "files" in props:
            p.add_argument("--name", metavar="NAME", help="file name to send for stdin input (default input.pdf)")
            p.add_argument("--upload", action="store_true", help="send local files as a multipart upload even when they are small")
    g = p.add_argument_group("operation fields")
    for name, spec in props.items():
        if name in FILE_PROPS:
            continue
        flags = [flag_name(name)]
        text = _help(spec.get("description", ""))
        kwargs: Dict[str, Any] = {"dest": f"f_{name}", "default": None}
        kind_ = spec.get("type")
        if _is_file_object(spec):
            kwargs.update(metavar="PATH", help=(text + " " if text else "") + "Give a local file path.")
        elif spec.get("enum") and kind_ in ("string", "integer", "number"):
            kwargs.update(choices=spec["enum"], type={"integer": int, "number": float}.get(kind_, str), help=text or None)
        elif kind_ == "boolean":
            kwargs.update(action=argparse.BooleanOptionalAction, help=text or None)
        elif kind_ == "integer":
            kwargs.update(type=int, metavar="N", help=text or None)
        elif kind_ == "number":
            kwargs.update(type=float, metavar="N", help=text or None)
        elif kind_ == "string":
            extra = " @path reads it from a file, @- from stdin." if name in TEXT_FILE_PROPS else " Give - to type it hidden or read it from stdin." if name in SECRET_PROPS else ""
            kwargs.update(metavar="TEXT", help=(text + extra).strip() or None)
        else:
            kwargs.update(metavar="JSON", help=(text + " JSON text, @path for a JSON file, or @- for stdin.").strip())
        g.add_argument(*flags, **kwargs)
    g.add_argument("--args", metavar="JSON", help="all fields as one JSON object (or @path, @-); flags given as well win")
    _add_result_flags(p)
    return p


def _read_text_source(value: str, stdin, what: str) -> str:
    if value == "@-":
        return stdin.read()
    path = Path(value[1:]).expanduser()
    try:
        return path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as err:
        raise usage_error(f"Could not read {what} from {str(path)!r}: {err}", code="file_not_readable") from None


def _json_value(value: str, stdin, what: str) -> Any:
    text = _read_text_source(value, stdin, what) if value.startswith("@") else value
    try:
        return json.loads(text)
    except ValueError as err:
        raise usage_error(f"{what} is not valid JSON: {err}", hint=f"Give JSON text, or @path to read a JSON file. Example: {what} '{{\"key\": \"value\"}}'", code="invalid_json") from None


def _read_local(path_text: str, stdin, name: Optional[str] = None) -> Tuple[str, bytes]:
    if path_text == "-":
        data = stdin.buffer.read() if hasattr(stdin, "buffer") else stdin.read()
        if isinstance(data, str):
            data = data.encode("utf-8")
        if not data:
            raise usage_error("No file arrived on stdin.", code="file_not_readable")
        return name or "input.pdf", data
    path = Path(path_text).expanduser()
    if not path.is_file():
        raise usage_error(f"No file at {path_text!r}.", hint="Give a local path, an http(s) link, or - for stdin.", code="file_not_found")
    try:
        return name or path.name, path.read_bytes()
    except OSError as err:
        raise usage_error(f"Could not read {path_text!r}: {err}", code="file_not_readable") from None


def _b64(name: str, data: bytes) -> Dict[str, str]:
    return {"base64": base64.b64encode(data).decode("ascii"), "name": name}


def _is_url(text: str) -> bool:
    return bool(re.match(r"^https?://", text, re.I))


def collect_op_args(op: Dict[str, Any], ns: argparse.Namespace, stdin) -> Tuple[Dict[str, Any], List[tuple]]:
    """(fields, uploads): the request fields, and the files to send as a multipart upload (empty for JSON)."""
    props = op["inputSchema"].get("properties", {})
    prog = f"pdfcog {op['id']}"
    args: Dict[str, Any] = {}
    if ns.args:
        base = _json_value(ns.args, stdin, "--args")
        if not isinstance(base, dict):
            raise usage_error("--args must be a JSON object.", code="invalid_json")
        unknown = sorted(set(base) - set(props))
        if unknown:
            raise usage_error(f"{op['id']} has no field {', '.join(unknown)}.", hint=f"Fields: {', '.join(props)}. See: {prog} --help", code="unknown_field")
        args.update(base)
    images: List[tuple] = []
    for name, spec in props.items():
        if name in FILE_PROPS:
            continue
        value = getattr(ns, f"f_{name}", None)
        if value is None:
            continue
        kind = spec.get("type")
        if _is_file_object(spec):
            fname, data = _read_local(value, stdin)
            images.append((name, fname, data))
            continue
        if kind == "string" and not spec.get("enum"):
            if name in TEXT_FILE_PROPS and value.startswith("@"):
                value = _read_text_source(value, stdin, flag_name(name))
            elif name in SECRET_PROPS and value == "-":
                value = getpass.getpass(f"{name}: ") if stdin.isatty() else stdin.readline().rstrip("\r\n")
        elif kind not in ("string", "integer", "number", "boolean"):
            value = _json_value(value, stdin, flag_name(name))
        args[name] = value

    inputs = list(getattr(ns, "inputs", None) or [])
    if "invoice" in props and props["invoice"].get("type") == "object" and "invoice" not in args:
        for item in list(inputs):
            if not _is_url(item) and item.lower().endswith(".json"):
                args["invoice"] = _json_value("@" + item, stdin, "the invoice file")
                inputs.remove(item)
                break
    locals_: List[Tuple[str, bytes]] = []
    kind = takes_inputs(op)
    if not kind and inputs:
        raise usage_error(f"{op['id']} takes the invoice as a .json file, not {inputs[0]!r}.", hint=f"Example: {op_example(op)}", code="invalid_input")
    if kind == "many":
        urls = [i for i in inputs if _is_url(i)]
        if urls and len(urls) != len(inputs):
            raise usage_error("Give all local paths or all links, not a mix.", hint="Upload the local files somewhere public, or download the links first.", code="mixed_inputs")
        if urls:
            args["urls"] = urls
        else:
            locals_ = [_read_local(i, stdin, ns.name if i == "-" else None) for i in inputs]
    elif kind == "one":
        if len(inputs) > 1:
            raise usage_error(f"{op['id']} takes one file, {len(inputs)} were given.", hint="Run it once per file, or join them first: pdfcog merge a.pdf b.pdf -o all.pdf", code="too_many_inputs")
        if inputs:
            item = inputs[0]
            if _is_url(item):
                if "url" not in props:
                    raise usage_error(f"{op['id']} reads a local file, not a link.", code="invalid_input")
                args["url"] = item
            elif "file" not in props:
                raise usage_error(f"{op['id']} takes an http(s) link, not a local file.", hint=f"Example: {op_example(op)}", code="invalid_input")
            else:
                locals_ = [_read_local(item, stdin, ns.name)]
    has_input = bool(locals_) or any(args.get(k) for k in FILE_PROPS)
    alternatives = [k for k in ("html", "markdown", "invoice") if k in props]
    if kind and not has_input and not any(args.get(k) is not None for k in alternatives):
        or_flag = f" (or {', '.join(flag_name(a) for a in alternatives)})" if alternatives else ""
        raise usage_error(f"{op['id']} needs {'files' if kind == 'many' else 'a file'}{or_flag}.", hint=f"Example: {op_example(op)}", code="missing_input")
    if has_input and "url" in args and "file" in args:
        raise usage_error("Give a file or a link, not both.", code="invalid_input")
    missing = [r for r in op["inputSchema"].get("required", []) if r not in FILE_PROPS and args.get(r) is None and not any(i[0] == r for i in images)]
    if missing:
        raise usage_error(f"Missing {', '.join(flag_name(m) for m in missing)}.", hint=f"Example: {op_example(op)}", code="missing_argument")

    total = sum(len(d) for _, d in locals_) + sum(len(d) for _, _, d in images)
    if locals_ and (getattr(ns, "upload", False) or total > INLINE_MAX_BYTES):
        uploads = [("file", n, d) for n, d in locals_] + list(images)
        return args, uploads
    if total > JSON_FILE_MAX_BYTES:
        raise usage_error("These files are over 10 MiB together, too big to send inside JSON.", hint="Give the main file as a local path (it is uploaded) or as a public link.", code="file_too_large")
    if kind == "many" and locals_:
        args["files"] = [_b64(n, d) for n, d in locals_]
    elif locals_:
        args["file"] = _b64(*locals_[0])
    for name, fname, data in images:
        args[name] = _b64(fname, data)
    return args, []


# -- Results ------------------------------------------------------------------------------------

def _still_running(res: Any) -> bool:
    return isinstance(res, dict) and bool(res.get("jobId")) and not res.get("url") and res.get("status") in ("queued", "running") and "note" in res


def _safe_name(name: Any, fallback: str = "pdfcog-result") -> str:
    base = os.path.basename(str(name or "").replace("\\", "/")).strip().lstrip(".")
    base = re.sub(r"[\x00-\x1f]", "", base)
    return base or fallback


def _target(path_text: str, force: bool) -> Path:
    target = Path(path_text).expanduser()
    if target.is_dir():
        raise usage_error(f"{path_text!r} is a folder. Give a file path, or use -O to keep PDFCog's file name.", code="invalid_output")
    if target.exists() and not target.is_file():
        raise usage_error(f"{path_text!r} is not a regular file, so it is not written to.", code="invalid_output")
    if target.exists() and not force:
        raise usage_error(f"{path_text!r} already exists.", hint="Add --force to overwrite it, or pick another path.", code="file_exists")
    if not target.parent.exists():
        raise usage_error(f"The folder {str(target.parent)!r} does not exist.", code="invalid_output")
    return target


def download(url: str, target: Path, timeout: float = 120.0) -> int:
    """Fetch a result link (no key is sent) into target, through a temporary file beside it."""
    if not _is_url(url):
        raise CliError("The result link is not an http(s) address.", code="download_failed")
    tmp = target.with_name(f".{target.name}.{os.getpid()}.part")
    req = urllib.request.Request(url, headers={"User-Agent": f"pdfcog-cli/{__version__}"})
    size = 0
    try:
        with urllib.request.urlopen(req, timeout=timeout) as res, open(tmp, "wb") as out:
            while True:
                chunk = res.read(1024 * 256)
                if not chunk:
                    break
                size += len(chunk)
                if size > DOWNLOAD_MAX_BYTES:
                    raise CliError("The result is larger than this command downloads.", code="download_failed")
                out.write(chunk)
        os.replace(tmp, target)
    except (urllib.error.URLError, OSError, ValueError) as err:
        raise CliError(f"Could not download the result: {getattr(err, 'reason', err)}", code="download_failed",
                       hint=f"The link works for up to an hour; fetch it yourself: {url}") from None
    finally:
        if tmp.exists():
            tmp.unlink()
    return size


def _write_text(target: Path, text: str) -> None:
    try:
        target.write_text(text, encoding="utf-8")
    except OSError as err:
        raise CliError(f"Could not write {str(target)!r}: {err.strerror or err}", code="write_failed", hint="Run it again without -o to print the result.") from None


def _kb(n: Any) -> str:
    return f"{n / 1024:.0f} KB" if isinstance(n, (int, float)) and n < 1024 * 1024 else f"{n / 1024 / 1024:.1f} MB" if isinstance(n, (int, float)) else "?"


def finish_result(ctx: Ctx, ns: argparse.Namespace, res: Any, *, data: bool) -> int:
    """Print a result, saving it when -o or -O was given. A job that is still running exits 6."""
    if _still_running(res):
        out = {**res, "note": f"Still running. Check it with: pdfcog job {res['jobId']} --wait 300"}
        ctx.emit(out, f"Still running (job {res['jobId']}, {res.get('percent', 0)}%).\nCheck it with: pdfcog job {res['jobId']} --wait 300")
        return EXIT_RUNNING
    output, save = getattr(ns, "output", None), getattr(ns, "save", False)
    link = res.get("url") if isinstance(res, dict) and not data else None
    if link and (output or save):
        try:
            target = _target(output or _safe_name(res.get("name")), ns.force)
        except CliError as err:
            if output:
                raise
            # -O: the name is only known now, after the request ran. Keep the link so nothing is lost.
            raise CliError(f"The result was made, but not saved: {err.message}", code=err.code, exit_code=EXIT_FAILED,
                           hint=f"The link works for about an hour: {link} . Save it with -o PATH, or add --force.", extra={"url": link}) from None
        size = download(link, target, float(getattr(ns, "timeout", None) or 120.0))
        res = {**res, "saved": str(target), "savedBytes": size}
        ctx.emit(res, f"Saved {target} ({_kb(size)}).")
    elif link:
        ctx.emit(res, f"{res.get('name') or 'Result'} ({_kb(res.get('bytes'))}): {link}\nThe link works for about an hour. Save it with -o PATH next time.")
    elif output:
        target = _target(output, ns.force)
        text = res if isinstance(res, str) else json.dumps(res, indent=2, ensure_ascii=False)
        _write_text(target, text + ("" if text.endswith("\n") else "\n"))
        ctx.emit({"saved": str(target), "savedBytes": target.stat().st_size}, f"Saved {target}.")
    else:
        ctx.emit(res)
    return EXIT_OK


def _kebab_flags(op: Dict[str, Any], argv: List[str]) -> List[str]:
    """Flags written as the API spells its fields (--pageSize) also work: they become --page-size."""
    names = {f"--{n}": flag_name(n) for n in op["inputSchema"].get("properties", {})}
    out = []
    for token in argv:
        head, eq, tail = token.partition("=")
        out.append(names[head] + eq + tail if head in names else token)
    return out


def cmd_operation(ctx: Ctx, op: Dict[str, Any], argv: List[str], stdin) -> int:
    ns = build_op_parser(op).parse_args(_kebab_flags(op, argv))
    if ns.output and ns.save:
        raise usage_error("Give -o PATH or -O, not both.")
    if ns.output:
        _target(ns.output, ns.force)  # fail before spending a request
    args, uploads = collect_op_args(op, ns, stdin)
    ctx.passwords += [str(args[k]) for k in SECRET_PROPS if args.get(k)]
    client = make_client(ctx, ns)
    ctx.note(f"{op['title']}: running..." + (" (uploading)" if uploads else ""))
    try:
        res = client.upload(op["id"], uploads, **args) if uploads else client.run(op["id"], **args)
    except PDFCogError as err:
        raise from_api_error(err) from None
    return finish_result(ctx, ns, res, data=op["data"])


# -- Other commands -----------------------------------------------------------------------------

def cmd_ops(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    if args.id:
        op = find_operation(args.id)
        data = {**op_summary(op), "description": cli_words(op["description"]), "example": op_example(op), "help": f"pdfcog {op['id']} --help",
                "fields": {n: {"flag": flag_name(n), **{k: s[k] for k in ("type", "enum", "default", "minimum", "maximum", "description") if k in s}}
                           for n, s in op["inputSchema"].get("properties", {}).items() if n not in FILE_PROPS},
                "required": [r for r in op["inputSchema"].get("required", []) if r not in FILE_PROPS], "takes": takes_inputs(op) or "no file"}
        ctx.emit(data, build_op_parser(op).format_help().rstrip())
        return EXIT_OK
    words = [w.lower() for w in (args.search or "").split()]
    found = [op_summary(o) for o in OPERATIONS if all(w in (o["id"] + " " + o["title"] + " " + o["description"]).lower() for w in words)]
    width = max((len(o["id"]) for o in found), default=10)
    lines = [f"{o['id']:<{width}}  {o['returns']:<4}  {o['title']}" for o in found]
    lines.append(f"\n{len(found)} operations. Fields and an example for one: pdfcog ops ID   (or pdfcog ID --help)")
    ctx.emit({"count": len(found), "operations": found}, "\n".join(lines))
    return EXIT_OK


def find_operation(key: str) -> Dict[str, Any]:
    op_id = _OP_ALIASES.get(key) or _OP_ALIASES.get(key.lower().replace("_", "-"))
    if not op_id:
        close = difflib.get_close_matches(key.lower(), list(_OPS), n=3, cutoff=0.5)
        raise usage_error(f"{key!r} is not a PDFCog operation.", hint=("Did you mean: " + ", ".join(close) + ". " if close else "") + "List them: pdfcog ops", code="unknown_operation")
    return _OPS[op_id]


def cmd_job(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    if args.output and args.save:
        raise usage_error("Give -o PATH or -O, not both.")
    client = make_client(ctx, args)
    try:
        view = job_status(client, args.job_id, wait=float(args.wait or 0))
    except PDFCogError as err:
        raise from_api_error(err) from None
    state = view.get("status")
    if state in ("failed", "cancelled"):
        known = explain_error(str(view.get("code") or ""), None, str(view.get("error") or ""))
        raise CliError(str(view.get("error") or "The job failed."), code=str(view.get("code") or state), hint=cli_words(known["fix"]) if known.get("known") else None,
                       extra={"jobId": args.job_id, "status": state})
    if state != "ready":
        ctx.emit(view, f"Job {args.job_id}: {state} ({view.get('percent', 0)}%). Check again: pdfcog job {args.job_id} --wait 300")
        return EXIT_RUNNING
    result = view.get("result")
    if isinstance(result, dict) and result.get("url") and (args.output or args.save):
        return finish_result(ctx, args, {**result, "jobId": args.job_id}, data=False)
    if args.output and result is not None:
        return finish_result(ctx, args, result, data=True)
    ctx.emit(view)
    return EXIT_OK


def step_command(step: Dict[str, Any]) -> str:
    op = _OPS.get(step["operation"])
    parts = [f"pdfcog {step['operation']}"]
    args = step.get("args") or {}
    if isinstance(args.get("urls"), list):
        parts += [str(u) for u in args["urls"]]
    elif args.get("url"):
        parts.append(str(args["url"]))
    elif op and takes_inputs(op):
        parts.append("FILE_OR_URL")
    for key, value in args.items():
        if key in FILE_PROPS:
            continue
        if isinstance(value, bool):
            parts.append(flag_name(key) if value else "--no-" + flag_name(key)[2:])
        elif isinstance(value, (dict, list)):
            parts.append(f"{flag_name(key)} '{json.dumps(value)}'")
        else:
            parts.append(f"{flag_name(key)} {value}")
    return " ".join(parts)


def cmd_plan(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    goal = " ".join(args.goal).strip()
    if not goal:
        raise usage_error("Say the job in a few words.", hint='Example: pdfcog plan "read supplier invoices into a spreadsheet"')
    plan = plan_workflow(goal[:1000], args.files)
    if not plan.get("matched"):
        plan["message"] = "No ready-made recipe fits. Pick the operations for each step (pdfcog ops --search WORD) and chain them with pdfcog pipeline."
        ctx.emit(plan, plan["message"] + "\nRecipes: " + ", ".join(r["id"] for r in plan["recipes"]))
        return EXIT_OK
    for step in plan["steps"]:
        step["command"] = step_command(step)
        step["purpose"] = cli_words(step["purpose"])
    plan["outsidePdfcog"], plan["checks"], plan["askUserFirst"] = cli_words(plan["outsidePdfcog"]), cli_words(plan["checks"]), cli_words(plan["askUserFirst"])
    plan["next"] = "Run pdfcog status, try ONE file with the first command and show the result, then do the rest (pdfcog pipeline is a dry run unless --run)."
    lines = [f"{plan['recipe']['title']}", plan["recipe"]["summary"], ""]
    lines += [f"{s['order']}. {s['command']}\n   {s['purpose']} Returns {s['returns']}." for s in plan["steps"]]
    lines.append(f"\nRequests: {plan['requests']['total']} ({plan['requests']['perFile']} per file, {plan['requests']['files']} file(s)).")
    for title, key in (("Outside PDFCog", "outsidePdfcog"), ("Check", "checks"), ("Ask the user first", "askUserFirst")):
        lines += [f"\n{title}:"] + [f"  - {x}" for x in plan[key]] if plan[key] else []
    lines.append(f"\nNext: {plan['next']}")
    ctx.emit(plan, "\n".join(lines))
    return EXIT_OK


def cmd_explain(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    if not (args.code or args.status or args.message):
        raise usage_error("Give an error code, --status or --message.", hint="Example: pdfcog explain no_text_layer")
    out = explain_error(args.code, args.status, args.message)
    out["cause"], out["fix"] = cli_words(out["cause"]), cli_words(out["fix"])
    out["nextCommand"] = tool_to_command(out.pop("nextTool", "") or "")
    out["docs"] = "https://pdfcog.com/docs/errors/"
    ctx.emit(out, f"{out.get('code') or 'unknown'}: {out['cause']}\nFix: {out['fix']}" + (f"\nNext: {out['nextCommand']}" if out["nextCommand"] else ""))
    return EXIT_OK


def _parse_value(text: str) -> Any:
    try:
        return json.loads(text)
    except ValueError:
        return text


def parse_step(text: str, stdin) -> Dict[str, Any]:
    """A step as OPERATION, OPERATION:{json} or OPERATION:key=value,key=value."""
    name, _, rest = text.partition(":")
    op = find_operation(name.strip())
    step_args: Dict[str, Any] = {}
    rest = rest.strip()
    if rest.startswith("{") or rest.startswith("@"):
        step_args = _json_value(rest, stdin, f"the arguments of step {op['id']}")
        if not isinstance(step_args, dict):
            raise usage_error(f"The arguments of step {op['id']} must be a JSON object.", code="invalid_json")
    elif rest:
        props = op["inputSchema"].get("properties", {})
        for pair in rest.split(","):
            key, eq, value = pair.partition("=")
            key = key.strip()
            if not eq or not key:
                raise usage_error(f"A {op['id']} step has an argument that is not key=value.", code="invalid_step",
                                  hint="Write OPERATION:key=value,key=value or JSON after the colon. Example: --step 'watermark:text=DRAFT,opacity=0.2'")
            # Text fields keep what was typed (a password 0.50 stays 0.50); other fields are read as JSON.
            step_args[key] = value.strip() if props.get(key, {}).get("type") == "string" else _parse_value(value.strip())
    return {"operation": op["id"], "args": step_args}


def cmd_pipeline(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    steps: List[Dict[str, Any]] = []
    if args.steps:
        raw = _json_value(args.steps, stdin, "--steps")
        if not isinstance(raw, list):
            raise usage_error("--steps must be a JSON array of {operation, args}.", code="invalid_json")
        steps += raw
    steps += [parse_step(s, stdin) for s in args.step or []]
    if not steps:
        raise usage_error("Give at least one --step.", hint="Example: pdfcog pipeline scan.pdf --step ocr --step compress:level=strong")
    if args.output and args.save:
        raise usage_error("Give -o PATH or -O, not both.")
    if args.output:
        _target(args.output, args.force)
    source: Dict[str, Any] = {}
    if args.input:
        if _is_url(args.input):
            source = {"url": args.input}
        else:
            name, data = _read_local(args.input, stdin, args.name)
            if len(data) > JSON_FILE_MAX_BYTES:
                raise usage_error("A pipeline takes a local file up to 10 MiB.", hint="Give a public link to the file instead.", code="file_too_large")
            source = {"file": _b64(name, data)}
    for step in steps:
        if isinstance(step, dict) and isinstance(step.get("args"), dict):
            ctx.passwords += [str(step["args"][k]) for k in SECRET_PROPS if step["args"].get(k)]
    checked = validate_pipeline(source, steps)
    if "error" in checked:
        raise usage_error(cli_words(checked["error"]), hint="Steps and an example: pdfcog pipeline --help", code="invalid_pipeline")
    client = make_client(ctx, args)
    try:
        usage = client.usage()  # free; a refused key or no connection must not look like a good dry run
    except PDFCogError as err:
        raise from_api_error(err) from None
    client.usage = lambda: usage if isinstance(usage, dict) else {}  # type: ignore[method-assign]
    out = run_pipeline(client, source, steps, dry_run=not args.run)
    if not out.get("ok"):
        code = str(out.get("code") or "error")
        exit_code, hint = exit_and_hint(code)
        if code == "still_running":
            hint = f"Check it with: pdfcog job {out['jobId']} --wait 300, then run the remaining steps on its result link."
        detail = {k: v for k, v in out.items() if k not in ("ok", "error", "code", "hint")}
        raise CliError(cli_words(str(out.get("error") or "The pipeline failed.")), code=code, exit_code=exit_code, hint=hint, extra=detail)
    if out.get("dryRun"):
        out["message"] = "Checked, nothing ran. Show the plan to the user, then add --run."
        ctx.emit(out, f"Dry run: {out['requests']} request(s) for {' > '.join(s['operation'] for s in out['steps'])}; {out.get('requestsLeft')} left. Nothing ran.\nAdd --run to run it.")
        return EXIT_OK
    final = out.get("final") or {}
    if final.get("kind") == "link" and (args.output or args.save):
        try:
            target = _target(args.output or _safe_name(final.get("name")), args.force)
        except CliError as err:
            raise CliError(f"The pipeline ran, but the result was not saved: {err.message}", code=err.code, exit_code=EXIT_FAILED,
                           hint=f"The link works for about an hour: {final['url']} . Save it with -o PATH, or add --force.", extra={"url": final["url"]}) from None
        size = download(final["url"], target, float(args.timeout or 120.0))
        out.update(saved=str(target), savedBytes=size)
        ctx.emit(out, f"Ran {len(out['completed'])} step(s). Saved {target} ({_kb(size)}).")
    elif final.get("kind") == "link":
        ctx.emit(out, f"Ran {len(out['completed'])} step(s). Result: {final['url']}\nThe link works for about an hour.")
    elif args.output:
        target = _target(args.output, args.force)
        _write_text(target, json.dumps(final.get("data"), indent=2, ensure_ascii=False) + "\n")
        out.update(saved=str(target))
        ctx.emit(out, f"Ran {len(out['completed'])} step(s). Saved {target}.")
    else:
        ctx.emit(out)
    return EXIT_OK


GUIDE = """# pdfcog command: guide for AI agents

PDFCog edits, converts, reads and creates PDF files. One operation call is one request on the user's plan.
Checking status, usage, jobs, plans and errors is free.

## Start

1. `pdfcog status --json` checks the sign-in, plan and requests left. Exit code 3 means not signed in:
   ask the user to run `pdfcog login` (they paste a key at a hidden prompt) or to set PDFCOG_API_KEY.
   Never ask the user to paste a key into the chat, and never put a key on a command line.
2. `pdfcog plan "the job in the user's words" --json` gives ordered commands, a request count,
   what to ask the user first and what to check in the results.
3. Try ONE file first and show the result. Then do the rest.

## Run operations

- `pdfcog ops --json` lists all operations; `pdfcog ops ID --json` or `pdfcog ID --help` shows the fields of one.
- `pdfcog ID FILE_OR_URL [--field value] [-o PATH]`. A file can be a local path, an http(s) link or `-` (stdin).
- Operations that read (info, to-text, parse-document, find-tables ...) print JSON data on stdout.
- Operations that make a file print `{url, name, bytes}`: a download link that works for an hour and needs
  no key. `-o PATH` downloads it (`--force` to overwrite); `-O` keeps PDFCog's file name.
- JSON fields take JSON text or `@file.json`: `pdfcog fill-form form.pdf --fields @values.json -o filled.pdf`.
- Long jobs are followed for `--wait` seconds (default 300). Exit code 6 means still running:
  `pdfcog job JOBID --wait 300 -o PATH` finishes it.
- Chains: `pdfcog pipeline FILE_OR_URL --step ocr --step compress:level=strong` is a DRY RUN (counts requests).
  Add `--run` only after the user agrees. Up to {max_steps} steps; only the last may return data.
- E-invoices: `pdfcog einvoice validate|create|embed|extract` (Factur-X, ZUGFeRD, XRechnung).

## Output and errors

- stdout is JSON when `--json` is given or stdout is not a terminal. Errors go to stderr as
  `{"error": {"message", "code", "exitCode", "status", "hint"}}`. Follow the hint once; then tell the user.
- `pdfcog explain CODE --json` explains any error code: cause, fix, next command.
- Exit codes: {exit_codes}

## Rules

- Never print API keys or passwords. Ask the user for a PDF password; never invent one (`--password -` reads it hidden).
- Ask before writing to the user's sheets, mail or storage, and before `pipeline --run`.
- A scan has no text (code no_text_layer): run `pdfcog ocr` first.
- Plans and billing are changed by the user at https://pdfcog.com/pricing/, never by a command.

Docs: https://pdfcog.com/docs/cli/  All docs for agents: https://pdfcog.com/llms.txt
"""


def guide_text() -> str:
    codes = "; ".join(f"{k} {v}" for k, v in EXIT_CODES.items())
    return GUIDE.replace("{max_steps}", str(MAX_STEPS)).replace("{exit_codes}", codes + ".")


def cmd_guide(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    ctx.stdout.write(guide_text())
    return EXIT_OK


def cmd_version(ctx: Ctx, args: argparse.Namespace, stdin) -> int:
    ctx.emit({"version": __version__, "operations": len(OPERATIONS)}, f"pdfcog {__version__}")
    return EXIT_OK


# -- The command line ---------------------------------------------------------------------------

TOP_HELP = """pdfcog {version}: PDFCog from the terminal, for people and AI agents.

Usage: pdfcog COMMAND [arguments] [--json] [--quiet]

Account
  login               save an API key (pasted hidden, or piped: pdfcog login --with-key < key.txt)
  logout              remove the saved key
  status              sign-in, plan, requests left, what to do next (start here)
  usage               the plan's limits and recent use, as JSON

Do a job
  plan "GOAL"         turn a goal in plain words into ordered commands (free, no request used)
  ops [ID]            list the {count} operations, or show the fields and an example of one
  ID FILE_OR_URL      run an operation, for example: pdfcog compress report.pdf -o small.pdf
  pipeline FILE ...   chain up to {max_steps} operations; a dry run unless --run
  job JOBID           check or finish a long job
  einvoice ACTION     validate, create, embed or extract an e-invoice (Factur-X, ZUGFeRD, XRechnung)
  templates           saved templates of the account

Help
  explain CODE        cause and fix of an error code
  guide               the full guide for AI agents (markdown)
  ID --help           fields of one operation; every command takes --help

Examples
  pdfcog parse-document invoice.pdf --template-id invoice --json
  pdfcog merge a.pdf b.pdf -o all.pdf
  pdfcog from-html --html @page.html -o page.pdf
  pdfcog pipeline scan.pdf --step ocr --step compress:level=strong --run -o clean.pdf

Sign-in: PDFCOG_API_KEY if set, otherwise the key saved by `pdfcog login`. A key is never printed
and never taken as an argument. A free key: https://pdfcog.com/signup/

Output: JSON on stdout with --json or when stdout is not a terminal; errors on stderr.
Exit codes: 0 ok, 1 failed, 2 wrong usage, 3 not signed in, 4 limit reached, 5 network, 6 still running.
Docs: https://pdfcog.com/docs/cli/
"""

VALUE_FLAGS = {"--base-url", "--timeout"}
EINVOICE_ACTIONS = ("validate", "create", "embed", "extract")


def _simple_parsers() -> Dict[str, Tuple[Any, _Parser]]:
    out: Dict[str, Tuple[Any, _Parser]] = {}

    def add(name: str, description: str, epilog: str = "") -> _Parser:
        p = _parser(f"pdfcog {name}", description, epilog)
        out[name] = (globals()[f"cmd_{name}"], p)
        return p

    p = add("login", "Save a PDFCog API key for this computer. The key is checked with PDFCog first, stored in a file only you can read, and never printed.",
            "In a terminal: paste the key at the hidden prompt.\nIn a script or agent: pdfcog login --with-key < key.txt   (or just set PDFCOG_API_KEY and skip login)\n"
            f"Create a key: {DASHBOARD}")
    p.add_argument("--with-key", action="store_true", help="read the key from stdin (one line)")
    p.add_argument("extra", nargs="*", help=argparse.SUPPRESS)
    add("logout", "Remove the key saved by pdfcog login.")
    add("status", "Check the sign-in and show the plan, requests left and saved templates. Free. Exit code 3 when not signed in.")
    add("usage", "The key's plan, limits and recent use, as JSON. Free.")
    add("templates", "Saved parser and HTML templates of the account, as JSON. Free.")
    p = add("ops", "List the operations, or show one with its fields, flags and an example. Needs no key.", "Examples:\n  pdfcog ops --search invoice\n  pdfcog ops compress --json")
    p.add_argument("id", nargs="?", metavar="ID", help="an operation id, for example compress")
    p.add_argument("--search", metavar="WORDS", help="only operations whose name or description has these words")
    p = add("job", "Check a job that was still running. Free. Exit code 0 when ready, 6 when still running, 1 when it failed.", "Example:\n  pdfcog job JOBID --wait 300 -o result.pdf")
    p.add_argument("job_id", metavar="JOBID")
    _add_result_flags(p)
    p = add("plan", "Turn a goal in plain words into ordered commands, a request count, what to ask the user first and what to check. Free, needs no key.",
            'Example:\n  pdfcog plan "read supplier invoices into a spreadsheet" --files 40')
    p.add_argument("goal", nargs="*", metavar="GOAL")
    p.add_argument("--files", type=int, metavar="N", help="how many files the job has (for the request count)")
    p = add("explain", "Explain an error code or message: cause, fix and the next command to try. Free, needs no key.", "Example:\n  pdfcog explain no_text_layer")
    p.add_argument("code", nargs="?", metavar="CODE")
    p.add_argument("--status", type=int, metavar="HTTP_STATUS")
    p.add_argument("--message", metavar="TEXT")
    p = add("pipeline", f"Run up to {MAX_STEPS} operations in a row on one file: each result feeds the next step. Only the last step may return data. "
            "Without --run this is a dry run that checks the steps and counts requests; nothing runs and nothing is used.",
            "Steps: OPERATION, OPERATION:key=value,key=value or OPERATION:{json}\n\nExamples:\n  pdfcog pipeline scan.pdf --step ocr --step compress:level=strong\n"
            "  pdfcog pipeline https://example.com/a.pdf --step 'watermark:{\"text\": \"DRAFT\"}' --step protect:password=... --run -o out.pdf")
    p.add_argument("input", nargs="?", metavar="FILE_OR_URL", help="the first file: a local path (up to 10 MiB), an http(s) link, or - for stdin")
    p.add_argument("--step", action="append", metavar="STEP", help="one step; repeat in order")
    p.add_argument("--steps", metavar="JSON", help="all steps as a JSON array of {operation, args} (or @path, @-)")
    p.add_argument("--run", action="store_true", help="really run it (each step uses one request). Ask the user first")
    p.add_argument("--name", metavar="NAME", help="file name to send for stdin input")
    _add_result_flags(p)
    add("guide", "Print the guide for AI agents (markdown): how to sign in, run operations, read output and handle errors.")
    add("version", "Print the version.")
    return out


def _split_globals(argv: Sequence[str]) -> Tuple[List[str], List[str]]:
    """Flags given before the command are moved behind it, so both orders work."""
    lead: List[str] = []
    i = 0
    while i < len(argv) and argv[i].startswith("-") and argv[i] != "-":
        lead.append(argv[i])
        if argv[i] in VALUE_FLAGS and i + 1 < len(argv):
            i += 1
            lead.append(argv[i])
        i += 1
    return lead, list(argv[i:])


def main(argv: Optional[Sequence[str]] = None, *, stdin=None, stdout=None, stderr=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    stdin, stdout, stderr = stdin or sys.stdin, stdout or sys.stdout, stderr or sys.stderr
    json_mode = "--json" in argv or not (hasattr(stdout, "isatty") and stdout.isatty())
    ctx = Ctx(stdout, stderr, json_mode, quiet="--quiet" in argv or "-q" in argv)
    _Parser.out = stdout
    try:
        lead, rest = _split_globals(argv)
        top_help = TOP_HELP.format(version=__version__, count=len(OPERATIONS), max_steps=MAX_STEPS)
        if not rest:
            if "--version" in lead or "-V" in lead:
                return cmd_version(ctx, argparse.Namespace(), stdin)
            bad = [f for i, f in enumerate(lead) if f.startswith("-") and f not in ("-h", "--help", "--json", "--quiet", "-q") and f not in VALUE_FLAGS
                   and not (i and lead[i - 1] in VALUE_FLAGS)]
            if bad:
                raise usage_error("That flag is not known, and no command was given.", hint="See: pdfcog --help")
            stdout.write(top_help)
            return EXIT_OK
        command, rest = rest[0], rest[1:] + lead
        command = {"whoami": "status", "get-started": "status", "start": "status", "help": "help", "describe": "ops", "operations": "ops"}.get(command, command)
        if command == "help":
            if rest and not rest[0].startswith("-"):
                command, rest = rest[0], rest[1:] + ["--help"]
            else:
                stdout.write(top_help)
                return EXIT_OK
        if command == "einvoice":
            if not rest or rest[0] not in EINVOICE_ACTIONS:
                if any(f in rest for f in ("-h", "--help")):
                    stdout.write("Usage: pdfcog einvoice {validate,create,embed,extract} ...\n\n" + "\n".join(
                        f"  {a:<9} {op_summary(_OPS['einvoice-' + a])['summary']}" for a in EINVOICE_ACTIONS) + "\n\nFields of one: pdfcog einvoice validate --help\n")
                    return EXIT_OK
                raise usage_error("Say what to do with the e-invoice: validate, create, embed or extract.", hint="Example: pdfcog einvoice validate invoice.json --profile xrechnung")
            command, rest = "einvoice-" + rest[0], rest[1:]
        if command == "run":
            if not rest or rest[0].startswith("-"):
                raise usage_error("Say which operation to run.", hint="Example: pdfcog run compress report.pdf -o small.pdf . List them: pdfcog ops")
            command, rest = rest[0], rest[1:]
        if command == "login":
            allowed, skip = {"--with-key", "--json", "--quiet", "-q", "-h", "--help"}, False
            for token in rest:
                if skip:
                    skip = False
                elif token in VALUE_FLAGS:
                    skip = True
                elif token not in allowed and not any(token.startswith(f + "=") for f in VALUE_FLAGS):
                    raise usage_error("pdfcog login takes no key or other value as an argument: it would stay in the shell history.",
                                      hint="Run `pdfcog login` and paste the key at the hidden prompt, or pipe it: pdfcog login --with-key < key.txt")
        simple = _simple_parsers()
        if command in simple:
            func, parser = simple[command]
            return func(ctx, parser.parse_args(rest), stdin)
        return cmd_operation(ctx, find_operation(command), rest, stdin)
    except CliError as err:
        return ctx.fail(err)
    except PDFCogError as err:
        return ctx.fail(from_api_error(err))
    except SystemExit as stop:  # argparse --help
        return int(stop.code or 0)
    except OSError as err:
        if isinstance(err, BrokenPipeError):
            return EXIT_OK
        return ctx.fail(CliError(f"{err.strerror or err}" + (f": {err.filename}" if err.filename else ""), code="os_error"))
    except Exception as err:  # never a traceback: an agent reads the error, it does not debug the tool
        return ctx.fail(CliError(f"Unexpected problem ({type(err).__name__}): {err}", code="internal_error", hint="Run it again; if it repeats, report it to contact@pdfcog.com with the command (without keys)."))
    except KeyboardInterrupt:
        return ctx.fail(CliError("Interrupted.", code="interrupted", exit_code=130))
    except BrokenPipeError:
        return EXIT_OK


def run() -> None:
    sys.exit(main())


if __name__ == "__main__":
    run()
