# pdfcog: PDF and invoice tools for Python, LangChain and LlamaIndex

The official Python client for the [PDFCog API](https://pdfcog.com). It covers all 51 PDF operations
(convert, merge, compress, OCR, forms, barcodes and more) and reads invoices into JSON line items
with a totals check. LangChain and LlamaIndex tools are included, so an agent can call any operation.

```bash
pip install pdfcog                 # client only, no dependencies
pip install "pdfcog[langchain]"    # + LangChain tools
pip install "pdfcog[llamaindex]"   # + LlamaIndex tools (Python 3.10+)
export PDFCOG_API_KEY=pdfcog_live_...   # free key: https://pdfcog.com/signup/
```

## Plain client

```python
from pdfcog import PDFCog

pdf = PDFCog()   # reads PDFCOG_API_KEY
invoice = pdf.run("parse-document", url="https://pdfcog.com/samples/invoices/eu-invoice.pdf", templateId="invoice")
invoice["items"]              # [{description, quantity, unitPrice, amount}, ...]
invoice["checks"]["passed"]   # True, False, or None ("could not verify")

pdf.run("compress", url="https://example.com/big.pdf")   # {url, name, bytes, ...}: a 1-hour download link
```

Every operation works by id (`"compress"`) or tool name (`"pdf_compress"`). File operations answer
with a temporary download link, and data operations answer with data. Jobs are followed for up to
`wait` seconds (300 by default). After that, you get `{jobId, status}`, and `pdf.job(jobId)` finishes it.
Failures raise `PDFCogError` (`.status`, `.code`). The client uses only the standard library.

## LangChain

```python
from pdfcog.langchain import PDFCogToolkit

tools = PDFCogToolkit().get_tools()                 # 15 everyday tools + pdf_job_status
tools = PDFCogToolkit(include=None).get_tools()     # all 51 operations + pdf_job_status
tools = PDFCogToolkit(include=["parse-document", "ocr"]).get_tools()
```

## LlamaIndex

```python
from pdfcog.llamaindex import PDFCogToolSpec

tools = PDFCogToolSpec().to_tool_list()
```

## How the tools behave

- Tool names, descriptions and argument schemas match the
  [PDFCog MCP server](https://pdfcog.com/docs/mcp/). Descriptions over 1,024 characters are
  shortened to fit OpenAI's limit.
- A tool answers with JSON text. Errors come back as `{"error", "code", "status"}` text and are
  not raised, so the agent can read them and recover. Answers longer than `max_chars` (60,000) are cut.
- **Local files are off by default.** Use `PDFCog(files_dir="./inbox")` to let tools take
  `file_path`, `file_paths` or `image_path`. Paths are read only inside that folder, symlinks
  included. Otherwise, agents pass a public `url` or a base64 `file`.
- Each operation call is one API request on your PDFCog plan.

## Links

- Python guide: https://pdfcog.com/docs/python/
- API reference: https://pdfcog.com/api-reference/
- Invoice parser: https://pdfcog.com/invoice-parser-api/
- Support: contact@pdfcog.com

MIT licensed.
