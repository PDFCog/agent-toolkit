"""Workflow tools for agents: plan a job, run a chain, explain an error, check the account.

The same advice as the PDFCog MCP server's workflow tools (data from workflows.json, generated from
server/mcp-workflows.mjs). Nothing here prints a key or secret, creates anything paid, or runs a
chain unless dry_run is false.
"""
from __future__ import annotations

import json
import re
from importlib import resources
from typing import Any, Callable, Dict, List, Optional

from .client import OPERATIONS, PDFCog, PDFCogError, operation

DATA: Dict[str, Any] = json.loads(resources.files("pdfcog").joinpath("workflows.json").read_text(encoding="utf-8"))
RECIPES: List[Dict[str, Any]] = DATA["recipes"]
MAX_STEPS: int = DATA["maxPipelineSteps"]
_OPS = {o["id"]: o for o in OPERATIONS}


def _takes_file(op_id: str) -> bool:
    return "url" in _OPS[op_id]["inputSchema"].get("properties", {})


def _op_id(raw: Any) -> str:
    return re.sub(r"^pdf_", "", str(raw or "")).replace("_", "-")


def match_recipe(goal: str) -> Optional[Dict[str, Any]]:
    text = goal.lower()
    words = set(re.findall(r"[a-z0-9]+", text))
    best, best_score = None, 0
    for r in RECIPES:
        score = sum(1 for k in r["keywords"] if (k in text if " " in k else k in words))
        if r["id"] == "invoice-to-sheet" and ({"invoice", "invoices"} & words):
            score += 2
        if score > best_score:
            best, best_score = r, score
    return best


def plan_workflow(goal: str, file_count: Optional[int] = None) -> Dict[str, Any]:
    r = match_recipe(goal)
    files = max(1, int(file_count)) if file_count else 1
    if not r:
        return {"matched": False, "goal": goal, "message": "No ready-made recipe fits. Pick the operations that match each step and chain them with pdfcog_run_pipeline.",
                "recipes": [{"id": x["id"], "title": x["title"]} for x in RECIPES]}
    steps = [{"order": i + 1, "operation": s["operation"], "tool": "pdf_" + s["operation"].replace("-", "_"), "args": s["args"], "purpose": s["purpose"],
              "returns": "data" if _OPS[s["operation"]]["data"] else "download link"} for i, s in enumerate(r["steps"])]
    per = len(steps)
    return {"matched": True, "goal": goal, "recipe": {"id": r["id"], "title": r["title"], "summary": r["summary"]}, "steps": steps,
            "requests": {"perFile": per, "files": files, "total": per * files},
            "outsidePdfcog": r["outside"], "checks": r["checks"], "askUserFirst": r["confirm"],
            "next": "Run pdfcog_get_started, then pdfcog_run_pipeline with dryRun true first."}


def explain_error(code: Optional[str] = None, status: Optional[int] = None, message: Optional[str] = None) -> Dict[str, Any]:
    errors = DATA["errors"]
    key = (code or "").lower()
    if key not in errors and status and str(status) in DATA["statusHints"]:
        key = DATA["statusHints"][str(status)]
    if key not in errors and message:
        m = message.lower()
        key = next((k for k in errors if k in m or k.replace("_", " ") in m), "")
    if key not in errors:
        return {"known": False, "code": code, "cause": "This code is not one PDFCog documents.",
                "fix": "Run pdf_info on the file; try once more; then tell the user the code and time. See https://pdfcog.com/docs/errors/", "nextTool": "pdf_info"}
    cause, fix, nxt = errors[key]
    return {"known": True, "code": key, "cause": cause, "fix": fix, "nextTool": nxt}


def validate_pipeline(input: Optional[Dict[str, Any]], steps: Any) -> Dict[str, Any]:
    if not isinstance(steps, list) or not steps:
        return {"error": "Give at least one step."}
    if len(steps) > MAX_STEPS:
        return {"error": f"A pipeline has at most {MAX_STEPS} steps."}
    first = _op_id(steps[0].get("operation") if isinstance(steps[0], dict) else "")
    input = input or {}
    if input.get("url") and input.get("file"):
        return {"error": "Give input.url or input.file, not both."}
    if (first not in _OPS or _takes_file(first)) and not (input.get("url") or input.get("file")):
        return {"error": "Give the first file in input as url or file."}
    out = []
    for i, s in enumerate(steps):
        oid = _op_id(s.get("operation") if isinstance(s, dict) else "")
        if oid not in _OPS:
            return {"error": f"Step {i + 1}: {s.get('operation') if isinstance(s, dict) else s!r} is not a PDFCog operation."}
        if _OPS[oid]["data"] and i < len(steps) - 1:
            return {"error": f"Step {i + 1} ({oid}) returns data, so nothing can follow it. Move it to the end."}
        if i > 0 and not _takes_file(oid):
            return {"error": f"Step {i + 1} ({oid}) does not read the previous result. Use it as the first step."}
        args = dict(s.get("args") or {})
        for k in ("output", "callback", "async") + (("file", "url", "file_path", "file_paths", "image_path") if i > 0 else ()):
            args.pop(k, None)
        out.append({"id": oid, "args": args})
    return {"steps": out}


def run_pipeline(client: PDFCog, input: Optional[Dict[str, Any]] = None, steps: Any = None, dry_run: bool = True) -> Dict[str, Any]:
    v = validate_pipeline(input, steps)
    if "error" in v:
        return {"ok": False, "code": "invalid_pipeline", "error": v["error"]}
    try:
        left = client.usage().get("rateLimit", {}).get("remaining")
    except Exception:
        left = None
    plan = [{"order": i + 1, "operation": s["id"]} for i, s in enumerate(v["steps"])]
    base = {"requests": len(plan), "requestsLeft": left, "steps": plan}
    if isinstance(left, int) and left < len(plan):
        return {"ok": False, "code": "rate_limited", **base, "error": f"Needs {len(plan)} requests, {left} left. Tell the user."}
    if dry_run is not False:
        return {"ok": True, "dryRun": True, **base, "message": "Checked, nothing ran. Set dryRun to false after the user agrees."}
    input = input or {}
    current: Dict[str, Any] = {} if not _takes_file(v["steps"][0]["id"]) else ({"url": input["url"]} if input.get("url") else {"file": input["file"]})
    done: List[Dict[str, Any]] = []
    for i, s in enumerate(v["steps"]):
        try:
            res = client.run(s["id"], **{**s["args"], **current})
        except PDFCogError as err:
            return {"ok": False, "dryRun": False, **base, "failedStep": i + 1, "operation": s["id"], "code": err.code, "error": str(err), "completed": done,
                    "hint": f"Call pdfcog_explain_error with code {err.code}."}
        if isinstance(res, dict) and res.get("jobId") and not res.get("url") and isinstance(res.get("status"), str) and res["status"] != "ready":
            return {"ok": False, "dryRun": False, **base, "failedStep": i + 1, "operation": s["id"], "code": "still_running", "jobId": res["jobId"],
                    "error": "Still running: check it with pdf_job_status, then run the rest on its result link.", "completed": done}
        if _OPS[s["id"]]["data"]:
            done.append({"step": i + 1, "operation": s["id"], "data": res})
            return {"ok": True, "dryRun": False, **base, "completed": done, "final": {"kind": "data", "data": res}}
        if not isinstance(res, dict) or not res.get("url"):
            return {"ok": False, "dryRun": False, **base, "failedStep": i + 1, "code": "no_link", "error": "No result link.", "completed": done}
        done.append({"step": i + 1, "operation": s["id"], "url": res["url"], "name": res.get("name")})
        current = {"url": res["url"]}
    return {"ok": True, "dryRun": False, **base, "completed": done, "final": {"kind": "link", "url": done[-1]["url"], "name": done[-1]["name"]}}


def get_started(client: PDFCog) -> Dict[str, Any]:
    try:
        usage = client.usage()
    except PDFCogError as err:
        return {"connected": False, "error": str(err), "code": err.code, "next": ["Create a key at https://pdfcog.com/dashboard/ and set PDFCOG_API_KEY."]}
    usage = usage if isinstance(usage, dict) else {}
    left = usage.get("rateLimit", {}).get("remaining")
    out: Dict[str, Any] = {"connected": True, "plan": usage.get("tier"), "requestsLeft": left, "maxFileBytes": usage.get("limits", {}).get("maxFileBytes")}
    try:
        t = client.templates()
        lst = t.get("templates", t) if isinstance(t, dict) else t
        out["savedTemplates"] = len(lst) if isinstance(lst, list) else None
    except Exception:
        pass
    out["next"] = (["No requests left now. Plans are changed by the user at https://pdfcog.com/pricing/, never from here."] if left == 0
                   else ["Tell me the job in one sentence and I will plan it (pdfcog_plan_workflow)."])
    return out


def _schema(props: Dict[str, Any], required: Optional[List[str]] = None) -> Dict[str, Any]:
    s: Dict[str, Any] = {"type": "object", "properties": props, "additionalProperties": False}
    if required:
        s["required"] = required
    return s


def workflow_specs() -> List[Dict[str, Any]]:
    """Tool specs (same shape as tool_specs) for the four workflow tools; "call" runs them."""
    return [
        {"name": "pdfcog_get_started", "op": "workflow",
         "description": "Start here: checks the connection, plan, requests left and saved templates, and says what to do next. Free.",
         "inputSchema": _schema({}), "call": lambda c, a: get_started(c)},
        {"name": "pdfcog_plan_workflow", "op": "workflow",
         "description": "Turn a goal in plain words (for example: read supplier invoices into a spreadsheet) into ordered PDFCog steps, a request count, what to set up outside PDFCog and what to ask the user first. Free.",
         "inputSchema": _schema({"goal": {"type": "string", "description": "What the user wants done."}, "fileCount": {"type": "integer", "minimum": 1}}, ["goal"]),
         "call": lambda c, a: plan_workflow(str(a.get("goal", ""))[:1000], a.get("fileCount"))},
        {"name": "pdfcog_run_pipeline", "op": "workflow",
         "description": f"Run up to {MAX_STEPS} operations in a row on one file (each result link feeds the next). Only the last step may return data. Each step uses one request. dryRun defaults to true: it checks and counts only; set dryRun false only after the user agrees.",
         "inputSchema": _schema({"input": {"type": "object", "description": "First file: {url} or {file: {base64, name}}."},
                                 "steps": {"type": "array", "maxItems": MAX_STEPS, "items": {"type": "object", "properties": {"operation": {"type": "string"}, "args": {"type": "object"}}, "required": ["operation"]}},
                                 "dryRun": {"type": "boolean", "default": True}}, ["steps"]),
         "call": lambda c, a: run_pipeline(c, a.get("input"), a.get("steps"), a.get("dryRun", True))},
        {"name": "pdfcog_explain_error", "op": "workflow",
         "description": "Explain a PDFCog error code or message: cause, fix and the next tool to try. Free.",
         "inputSchema": _schema({"code": {"type": "string"}, "status": {"type": "integer"}, "message": {"type": "string"}}),
         "call": lambda c, a: explain_error(a.get("code"), a.get("status"), a.get("message"))},
    ]
