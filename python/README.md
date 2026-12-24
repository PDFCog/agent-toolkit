# pdfcog: PDF and invoice tools for Python, the terminal, LangChain and LlamaIndex

The official Python client and command line tool for the [PDFCog API](https://pdfcog.com). It covers all 55 operations
(convert, merge, compress, OCR, forms, barcodes, e-invoices and more) and reads invoices into JSON line items
with a totals check. The `pdfcog` command runs them from a terminal, and LangChain and LlamaIndex tools are
included, so an agent can call any operation.

```bash
pip install pdfcog                 # client only, no dependencies
pip install "pdfcog[langchain]"    # + LangChain tools
pip install "pdfcog[llamaindex]"   # + LlamaIndex tools (Python 3.10+)
export PDFCOG_API_KEY=pdfcog_live_...   # free key: https://pdfcog.com/signup/
```

## Command line

```bash
pdfcog login                                  # paste a key at the hidden prompt (or set PDFCOG_API_KEY)
pdfcog status                                 # sign-in, plan, requests left
pdfcog parse-document invoice.pdf --template-id invoice
pdfcog compress report.pdf -o small.pdf
pdfcog plan "read supplier invoices into a spreadsheet"
pdfcog pipeline scan.pdf --step ocr --step compress:level=strong        # a dry run unless --run
```

Made for scripts and AI agents that work in a shell:

- Every operation is a command with the same id; its fields are flags (`pageSize` is `--page-size`).
  `pdfcog ops` lists them and `pdfcog ID --help` shows one. A file is a local path, a link or `-` (stdin).
- Output is JSON on stdout with `--json` or when stdout is not a terminal. Errors are JSON on stderr:
  `{"error": {"message", "code", "exitCode", "hint"}}`.
- Exit codes: 0 ok, 1 failed, 2 wrong usage, 3 not signed in, 4 limit reached, 5 network, 6 still running.
- The key is never printed and never taken as an argument. `pdfcog login` stores it in a file only you
  can read; `PDFCOG_API_KEY` wins over it.
- `pdfcog guide` prints the guide for agents. Full docs: https://pdfcog.com/docs/cli/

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
`pdf.upload("compress", [("file", "big.pdf", data)])` sends a file as a multipart upload, for files over 10 MiB.

## LangChain

```python
from pdfcog.langchain import PDFCogToolkit

tools = PDFCogToolkit().get_tools()                 # 4 workflow tools + 15 everyday tools + pdf_job_status
tools = PDFCogToolkit(include=None).get_tools()     # all 55 operations + workflow tools + pdf_job_status
tools = PDFCogToolkit(include=["parse-document", "ocr"]).get_tools()
```

## LlamaIndex

```python
from pdfcog.llamaindex import PDFCogToolSpec

tools = PDFCogToolSpec().to_tool_list()
```

## Workflow tools

Four tools let an agent do a whole job, not one call: `pdfcog_get_started` (plan and requests left),
`pdfcog_plan_workflow` (a goal in words to ordered steps), `pdfcog_run_pipeline` (up to 6 operations in a row;
a dry run unless `dryRun` is false) and `pdfcog_explain_error` (cause, fix, next tool). They match the MCP server's.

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

- Command line guide: https://pdfcog.com/docs/cli/
- Python guide: https://pdfcog.com/docs/python/
- API reference: https://pdfcog.com/api-reference/
- Invoice parser: https://pdfcog.com/invoice-parser-api/
- Support: contact@pdfcog.com

MIT licensed.
