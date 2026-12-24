"""Tool definitions shared by the LangChain and LlamaIndex adapters."""
from __future__ import annotations

import copy
import json
import time
from typing import Any, Callable, Dict, Iterable, List, Optional

from .client import OPERATIONS, PDFCog, PDFCogError
from ._workflows import workflow_specs

JOB_STATUS_TOOL = {
    "name": "pdf_job_status",
    "description": "Check a PDFCog job that a tool started but did not finish within its wait. "
                   "Returns its status, and once it is ready its download link or data. Checking is free.",
    "inputSchema": {"type": "object", "properties": {"jobId": {"type": "string", "description": "The jobId a tool returned."}},
                    "required": ["jobId"], "additionalProperties": False},
}

# Workflow tools: plan, run a chain, explain an error, check the account. Always offered first.
WORKFLOW_TOOLS = ("pdfcog_get_started", "pdfcog_plan_workflow", "pdfcog_run_pipeline", "pdfcog_explain_error")

# Good defaults for agents: the workflow tools, the data readers and the everyday file operations. Pass include=None for all 51 operations.
DEFAULT_TOOLS = WORKFLOW_TOOLS + (
    "pdf_parse_document", "pdf_classify_document", "pdf_to_text", "pdf_find_text", "pdf_find_tables",
    "pdf_info", "pdf_ocr", "pdf_merge", "pdf_split", "pdf_compress", "pdf_from_html", "pdf_from_url",
    "pdf_to_csv", "pdf_fill_form", "pdf_form_fields",
)


MAX_DESCRIPTION = 1024  # OpenAI's limit for a tool description; LlamaIndex enforces it too


def short_description(text: str, limit: int = MAX_DESCRIPTION) -> str:
    """The description, cut at a sentence end when it is over the limit, with a pointer to the docs."""
    if len(text) <= limit:
        return text
    more = " Details: https://pdfcog.com/api-reference/"
    cut = text[: limit - len(more)]
    end = cut.rfind(". ")
    return (cut[: end + 1] if end > 0 else cut.rstrip()) + more


def _local_props(schema: Dict[str, Any]) -> Dict[str, Any]:
    props = schema.setdefault("properties", {})
    if "file" in props:
        props["file_path"] = {"type": "string", "description": "Instead of file or url: the path of a local file inside the allowed folder."}
    if "files" in props:
        props["file_paths"] = {"type": "array", "items": {"type": "string"},
                               "description": "Instead of files or urls: paths of local files inside the allowed folder, in order."}
    if "image" in props:
        props["image_path"] = {"type": "string", "description": "Instead of image: the path of a local image inside the allowed folder."}
    return schema


def tool_specs(include: Optional[Iterable[str]] = DEFAULT_TOOLS, *, local_files: bool = False) -> List[Dict[str, Any]]:
    """name, description and JSON schema of each tool, in the API's order."""
    wanted = None if include is None else {i if i.startswith("pdfcog_") else i.replace("-", "_") if i.startswith("pdf_") else "pdf_" + i.replace("-", "_") for i in include}
    specs = [w for w in workflow_specs() if wanted is None or w["name"] in wanted]
    for op in OPERATIONS:
        if wanted is not None and op["name"] not in wanted:
            continue
        schema = copy.deepcopy(op["inputSchema"])
        if local_files:
            _local_props(schema)
        specs.append({"name": op["name"], "description": short_description(op["description"]), "inputSchema": schema, "op": op["id"]})
    if wanted is not None:
        unknown = wanted - {s["name"] for s in specs} - {"pdf_job_status"}
        if unknown:
            raise KeyError(f"Unknown PDFCog tools: {sorted(unknown)}")
    if any(o["mode"] == "job" for o in OPERATIONS if o["name"] in {s["name"] for s in specs}) or (wanted and "pdf_job_status" in wanted):
        specs.append({**copy.deepcopy(JOB_STATUS_TOOL), "op": None})
    return specs


def job_status(client: PDFCog, job_id: Any, wait: float = 20.0) -> Dict[str, Any]:
    """Check a job, and keep checking for up to `wait` seconds while it runs (as the MCP tool does)."""
    deadline = time.monotonic() + min(wait, client.wait)
    while True:
        view = client.job(job_id)
        if view.get("status") not in ("queued", "running") or time.monotonic() >= deadline:
            return view
        time.sleep(client.poll_interval)


def tool_function(client: PDFCog, spec: Dict[str, Any], max_chars: int) -> Callable[..., str]:
    """The function an agent calls: runs the operation and answers with JSON text (errors included)."""
    def call(**kwargs: Any) -> str:
        try:
            if spec["op"] == "workflow":
                result = spec["call"](client, kwargs)
            else:
                result = job_status(client, kwargs.get("jobId")) if spec["op"] is None else client.run(spec["op"], **kwargs)
        except PDFCogError as err:
            result = err.to_dict()
        except Exception as err:  # an agent should read the problem, not crash the run
            result = {"error": f"{type(err).__name__}: {err}", "code": "client_error", "status": 0}
        text = json.dumps(result, ensure_ascii=False)
        if max_chars and len(text) > max_chars:
            text = text[:max_chars] + f'... [cut at {max_chars} characters; ask for fewer pages]'
        return text
    call.__name__ = spec["name"]
    call.__doc__ = spec["description"]
    return call
