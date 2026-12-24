# Recipe: invoice PDF to JSON, with a totals check

One call reads an invoice into fields and line items. The `checks` object tells you which invoices a
person should look at. The invoice template works by rules, not a language model, so the same file gives
the same answer.

```python
from pdfcog import PDFCog

pdf = PDFCog()   # reads PDFCOG_API_KEY
inv = pdf.run("parse-document", url="https://pdfcog.com/samples/invoices/eu-invoice.pdf", templateId="invoice")

inv["fields"]["total"]      # {"amount": ..., "currency": "EUR"}
inv["items"]                # [{description, quantity, unitPrice, amount}, ...]
inv["checks"]["passed"]     # True, False or None
```

Runnable: [`examples/invoice_to_json.py`](../examples/invoice_to_json.py).

## Branch on `checks.passed`

- `true`: the items add up to the subtotal, subtotal plus tax equals the total (to the cent), and each row's
  quantity times price matches. Accept it.
- `false`: something does not add up. Send it to a person.
- `null`: the document could not vouch for its items (no total found, a column that could not be read,
  several different totals). Send it to a person. `null` is never a guess.

`true` is not a guarantee. On our fuzz test sets, 3 of the 2,602 clean invoices that passed (about 1 in 870)
had a wrong value; see the [benchmark](https://github.com/PDFCog/invoice-benchmark). Spot-check a sample.

## Scans

The built-in invoice template reads scans of up to 10 pages by OCR (`ocr: true` in the answer). A row the
engine had to repair from its own arithmetic is marked `repaired`, and such an invoice never gets `true`.

## As an agent tool

```python
from pdfcog.langchain import PDFCogToolkit
tools = PDFCogToolkit(include=["parse-document"]).get_tools()
```

LlamaIndex: `from pdfcog.llamaindex import PDFCogToolSpec`. Over MCP: the `pdf_parse_document` tool.
