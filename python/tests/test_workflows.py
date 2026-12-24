"""Workflow tools: plan, pipeline, explain, get started. A stub client stands in for the API."""
import json
import re

from pdfcog import OPERATIONS
from pdfcog._tools import DEFAULT_TOOLS, tool_function, tool_specs
from pdfcog._workflows import DATA, explain_error, get_started, match_recipe, plan_workflow, run_pipeline, validate_pipeline
from pdfcog.client import PDFCogError


class Stub:
    files_dir = None
    wait = 5

    def __init__(self, remaining=100, fail=None, pending=None):
        self.calls, self.remaining, self.fail, self.pending = [], remaining, fail, pending

    def usage(self):
        return {"tier": "starter", "rateLimit": {"remaining": self.remaining}, "limits": {"maxFileBytes": 10}}

    def templates(self):
        return {"templates": []}

    def run(self, op, **args):
        self.calls.append((op, args))
        if self.fail == op:
            raise PDFCogError("no text (no_text_layer)", status=422, code="no_text_layer")
        if self.pending == op:
            return {"jobId": "job_abc123", "status": "running"}
        return {"url": f"https://api.pdfcog.com/f/{op}", "name": f"{op}.pdf"}


URL = {"url": "https://example.com/a.pdf"}
STEPS = [{"operation": "ocr"}, {"operation": "pdf_compress"}]


def test_recipes_use_real_operations():
    ids = {o["id"] for o in OPERATIONS}
    for r in DATA["recipes"]:
        for s in r["steps"]:
            assert s["operation"] in ids


def test_matching_and_plan():
    assert match_recipe("read supplier invoices from Gmail into Sheets")["id"] == "invoice-to-sheet"
    assert match_recipe("tell me a joke") is None
    p = plan_workflow("merge and compress my pdfs", 3)
    assert p["requests"] == {"perFile": 2, "files": 3, "total": 6}
    assert plan_workflow("tell me a joke")["matched"] is False


def test_pipeline_validation():
    assert "steps" in validate_pipeline(URL, STEPS)
    assert "at least one" in validate_pipeline(URL, [])["error"]
    assert "not a PDFCog operation" in validate_pipeline(URL, [{"operation": "nope"}])["error"]
    assert "returns data" in validate_pipeline(URL, [{"operation": "to-text"}, {"operation": "compress"}])["error"]
    assert "first file" in validate_pipeline({}, STEPS)["error"]
    assert "steps" in validate_pipeline(None, [{"operation": "from-template", "args": {"templateId": "tpl_x"}}])
    v = validate_pipeline(URL, [{"operation": "ocr"}, {"operation": "compress", "args": {"url": "https://evil", "output": "x", "expiresIn": 60}}])
    assert v["steps"][1]["args"] == {"expiresIn": 60}


def test_pipeline_dry_run_default_and_run():
    c = Stub()
    r = run_pipeline(c, URL, STEPS)
    assert r["ok"] and r["dryRun"] and c.calls == []
    r = run_pipeline(c, URL, STEPS, dry_run=False)
    assert r["ok"] and r["final"]["url"].endswith("compress")
    assert c.calls[0] == ("ocr", {"url": URL["url"]})
    assert c.calls[1] == ("compress", {"url": "https://api.pdfcog.com/f/ocr"})


def test_pipeline_limits_failure_pending():
    assert run_pipeline(Stub(remaining=1), URL, STEPS, dry_run=False)["code"] == "rate_limited"
    r = run_pipeline(Stub(fail="compress"), URL, STEPS, dry_run=False)
    assert r["failedStep"] == 2 and r["code"] == "no_text_layer" and len(r["completed"]) == 1
    r = run_pipeline(Stub(pending="ocr"), URL, STEPS, dry_run=False)
    assert r["code"] == "still_running" and r["jobId"] == "job_abc123"


def test_explain_and_get_started():
    assert explain_error("no_text_layer")["nextTool"] == "pdf_ocr"
    assert explain_error(status=429)["code"] == "rate_limited"
    assert explain_error("weird")["known"] is False
    assert get_started(Stub(remaining=0))["next"][0].startswith("No requests left")
    assert get_started(Stub())["connected"] is True


def test_specs_and_tool_function():
    names = [s["name"] for s in tool_specs()]
    assert names[:4] == ["pdfcog_get_started", "pdfcog_plan_workflow", "pdfcog_run_pipeline", "pdfcog_explain_error"]
    assert set(DEFAULT_TOOLS) <= set(names)
    assert [s["name"] for s in tool_specs(["pdfcog-nope"] and ["pdfcog_explain_error"])] == ["pdfcog_explain_error"]
    spec = next(s for s in tool_specs() if s["name"] == "pdfcog_run_pipeline")
    out = json.loads(tool_function(Stub(), spec, 60000)(input=URL, steps=STEPS))
    assert out["dryRun"] is True
    for s in tool_specs():
        assert not re.search(r"pdfcog_live_[A-Za-z0-9]{8,}", json.dumps({k: v for k, v in s.items() if k != "call"}))


def test_wording_uses_the_real_argument_name_and_later_steps_ignore_local_paths():
    text = json.dumps([run_pipeline(Stub(), URL, STEPS), plan_workflow("merge pdfs")])
    assert "dryRun" in text and "dry_run" not in text
    v = validate_pipeline(URL, [{"operation": "ocr"}, {"operation": "compress", "args": {"file_path": "/etc/x", "file_paths": ["a"], "image_path": "b"}}])
    assert v["steps"][1]["args"] == {}
