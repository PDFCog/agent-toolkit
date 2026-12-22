"""Against the live API. Skipped unless PDFCOG_API_KEY is set (uses about 4 requests):
    PDFCOG_API_KEY=... python -m pytest tests/test_remote.py -q
"""
import json
import os

import pytest

from pdfcog import PDFCog

pytestmark = pytest.mark.skipif(not os.environ.get("PDFCOG_API_KEY"), reason="PDFCOG_API_KEY not set")
INVOICE_URL = "https://pdfcog.com/samples/invoices/eu-invoice.pdf"
FIVE_PAGES = "https://pdfcog.com/examples/fixtures/five-pages.pdf"


def test_live_info_and_merge_link():
    c = PDFCog()
    assert c.run("info", url=FIVE_PAGES)["pages"] == 5
    out = c.run("merge", urls=[FIVE_PAGES, FIVE_PAGES], expiresIn=60)
    assert out["url"].startswith("https://") and out.get("pages") in (None, 10)


def test_live_invoice_through_both_frameworks():
    pytest.importorskip("langchain_core")
    pytest.importorskip("llama_index.core")
    lc = pytest.importorskip("pdfcog.langchain")
    li = pytest.importorskip("pdfcog.llamaindex")
    tool = {t.name: t for t in lc.PDFCogToolkit(include=["parse-document"]).get_tools()}["pdf_parse_document"]
    out = json.loads(tool.invoke({"url": INVOICE_URL, "templateId": "invoice"}))
    assert out["checks"]["passed"] is True and len(out["items"]) == 4
    tool = {t.metadata.name: t for t in li.PDFCogToolSpec(include=["parse-document"]).to_tool_list()}["pdf_parse_document"]
    out = json.loads(tool.call(url=INVOICE_URL, templateId="invoice").content)
    assert out["fields"]["total"] == {"amount": 9353.4, "currency": "EUR"}
