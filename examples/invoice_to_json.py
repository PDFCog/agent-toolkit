#!/usr/bin/env python3
"""Invoice to JSON with a totals check. Needs `pip install pdfcog` and PDFCOG_API_KEY.

  python3 examples/invoice_to_json.py                       # PDFCog's sample EU invoice
  python3 examples/invoice_to_json.py https://example.com/invoice.pdf
"""
import json, sys
from pdfcog import PDFCog

SAMPLE = "https://pdfcog.com/samples/invoices/eu-invoice.pdf"

inv = PDFCog().run("parse-document", url=sys.argv[1] if len(sys.argv) > 1 else SAMPLE, templateId="invoice")
passed = inv["checks"]["passed"]
print(json.dumps({"fields": inv["fields"], "items": inv["items"], "checks": inv["checks"]}, indent=2))
print({True: "OK: totals add up", False: "REVIEW: totals do not add up", None: "REVIEW: could not verify"}[passed])
sys.exit(0 if passed else 1)
