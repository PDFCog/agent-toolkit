"""The LangChain and LlamaIndex adapters: names, schemas as the model sees them, and calls."""
import json

import pytest

from conftest import INVOICE, KEY
from pdfcog import OPERATIONS, PDFCog
from pdfcog._tools import DEFAULT_TOOLS, MAX_DESCRIPTION, WORKFLOW_TOOLS, short_description

langchain_core = pytest.importorskip("langchain_core")
llama = pytest.importorskip("llama_index.core")

from langchain_core.utils.function_calling import convert_to_openai_tool  # noqa: E402

from pdfcog.langchain import PDFCogToolkit, pdfcog_tools  # noqa: E402
from pdfcog.llamaindex import PDFCogToolSpec  # noqa: E402


def client(api, **kw):
    return PDFCog(KEY, base_url=api.base_url, poll_interval=0.01, **kw)


def by_name(tools, attr=lambda t: t.name):
    return {attr(t): t for t in tools}


def test_default_and_full_tool_sets():
    c = PDFCog(KEY)
    names = [t.name for t in PDFCogToolkit(c).get_tools()]
    assert set(names) == set(DEFAULT_TOOLS) | {"pdf_job_status"}
    every = PDFCogToolkit(c, include=None).get_tools()
    assert len(every) == len(OPERATIONS) + 1 + len(WORKFLOW_TOOLS)
    assert [t.name for t in pdfcog_tools(c, include=["parse-document"])] == ["pdf_parse_document", "pdf_job_status"]
    assert [t.name for t in pdfcog_tools(c, include=["pdf_info"])] == ["pdf_info"]  # sync only: no job tool
    with pytest.raises(KeyError):
        pdfcog_tools(c, include=["pdf_nope"])


def test_langchain_schema_is_the_api_schema():
    tools = by_name(PDFCogToolkit(PDFCog(KEY), include=None).get_tools())
    for w in WORKFLOW_TOOLS:
        assert convert_to_openai_tool(tools[w])["function"]["name"] == w
    for op in OPERATIONS:
        fn = convert_to_openai_tool(tools[op["name"]])["function"]
        assert fn["name"] == op["name"] and fn["description"] == short_description(op["description"])
        assert len(fn["description"]) <= MAX_DESCRIPTION
        assert fn["parameters"]["properties"] == op["inputSchema"]["properties"]
        assert fn["parameters"].get("required", []) == op["inputSchema"].get("required", [])
        assert "file_path" not in fn["parameters"]["properties"]


def test_llamaindex_schema_is_the_api_schema():
    tools = by_name(PDFCogToolSpec(PDFCog(KEY), include=None).to_tool_list(), lambda t: t.metadata.name)
    for op in OPERATIONS:
        fn = tools[op["name"]].metadata.to_openai_tool()["function"]
        assert fn["name"] == op["name"] and fn["description"] == short_description(op["description"])
        assert len(fn["description"]) <= MAX_DESCRIPTION
        assert fn["parameters"]["properties"] == op["inputSchema"]["properties"]


def test_local_path_arguments_only_with_files_dir(tmp_path):
    t = by_name(PDFCogToolkit(PDFCog(KEY, files_dir=tmp_path), include=None).get_tools())
    props = convert_to_openai_tool(t["pdf_merge"])["function"]["parameters"]["properties"]
    assert "file_paths" in props
    assert "file_path" in convert_to_openai_tool(t["pdf_parse_document"])["function"]["parameters"]["properties"]
    assert "image_path" in convert_to_openai_tool(t["pdf_watermark"])["function"]["parameters"]["properties"]


def test_langchain_invoke_parses_an_invoice(api):
    tool = by_name(PDFCogToolkit(client(api)).get_tools())["pdf_parse_document"]
    out = json.loads(tool.invoke({"url": "https://example.com/i.pdf", "templateId": "invoice"}))
    assert out == INVOICE


def test_langchain_tool_call_message(api):
    tool = by_name(PDFCogToolkit(client(api)).get_tools())["pdf_info"]
    msg = tool.invoke({"type": "tool_call", "id": "call_1", "name": "pdf_info", "args": {"url": "https://example.com/a.pdf"}})
    assert msg.tool_call_id == "call_1" and json.loads(msg.content) == {"pages": 5, "encrypted": False}


def test_errors_come_back_as_text_not_exceptions(api):
    tool = by_name(PDFCogToolkit(client(api)).get_tools())["pdf_ocr"]
    out = json.loads(tool.invoke({"url": "https://example.com/big.pdf"}))
    assert out["code"] == "file_too_large" and out["status"] == 413


def test_llamaindex_call_and_job_status(api):
    tools = by_name(PDFCogToolSpec(client(api, wait=0.05)).to_tool_list(), lambda t: t.metadata.name)
    out = tools["pdf_parse_document"].call(url="https://example.com/i.pdf", templateId="slow")
    started = json.loads(out.content)
    assert started["status"] == "running"
    api.jobs[started["jobId"]] = ["ready"]
    api.job_result[started["jobId"]] = INVOICE
    done = json.loads(tools["pdf_job_status"].call(jobId=started["jobId"]).content)
    assert done["result"] == INVOICE


def test_long_answers_are_cut(api):
    tool = by_name(PDFCogToolkit(client(api), max_chars=100).get_tools())["pdf_to_text"]
    out = tool.invoke({"url": "https://example.com/a.pdf"})
    assert len(out) < 200 and "cut at 100 characters" in out


def test_short_description():
    assert short_description("Short.") == "Short."
    long = "First sentence. " * 100
    out = short_description(long)
    assert len(out) <= MAX_DESCRIPTION and out.endswith("https://pdfcog.com/api-reference/") and ". Details" in out


def test_job_status_tool_never_raises(api):
    tools = by_name(PDFCogToolkit(client(api)).get_tools())
    for args in ({}, {"jobId": "a b"}, {"jobId": "a\nb"}):
        out = json.loads(tools["pdf_job_status"].invoke(args) if args else tools["pdf_job_status"].func())
        assert out["code"] in ("invalid_job_id",)
