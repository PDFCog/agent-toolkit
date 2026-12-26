<div align="center">

<img src="https://pdfcog.com/logo-512.png" width="88" alt="PDFCog logo">

# PDFCog agent toolkit

**Give your AI agent 55 PDF tools. Invoices come back as JSON with a totals check.**

[![PyPI](https://img.shields.io/pypi/v/pdfcog?label=pypi%20pdfcog&logo=pypi&logoColor=white)](https://pypi.org/project/pdfcog/)
[![Python](https://img.shields.io/pypi/pyversions/pdfcog?logo=python&logoColor=white)](https://pypi.org/project/pdfcog/)
[![MCP](https://img.shields.io/badge/MCP-api.pdfcog.com%2Fmcp-black)](mcp)
[![n8n node](https://img.shields.io/npm/v/n8n-nodes-pdfcog?label=n8n%20node&logo=n8n&logoColor=white)](https://www.npmjs.com/package/n8n-nodes-pdfcog)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[Quick start](#quick-start) · [MCP](mcp) · [Skills](skills) · [Python](python) · [CLI](#from-a-terminal) · [Tool definitions](tool-definitions) · [Recipes](recipes) · [Docs](https://pdfcog.com/docs/)

</div>

---

Everything an agent needs to work with PDFs through [PDFCog](https://pdfcog.com): a hosted MCP server, agent
skills, a Python client with LangChain and LlamaIndex tools, a command line tool, and plain JSON tool
definitions for function calling.

- **Structured output, not Markdown.** Fields, line items and tables come back as JSON your code can use.
- **A totals check you can branch on.** Each invoice says whether its numbers add up to the cent.
- **No AI in the reading.** The invoice reader works by rules, so the same file gives the same answer.

```mermaid
flowchart LR
    A["Your agent"] --> M["MCP server<br/>api.pdfcog.com/mcp"]
    A --> S["Skills<br/>npx skills add"]
    A --> P["Python · LangChain · LlamaIndex<br/>pip install pdfcog"]
    A --> C["pdfcog CLI"]
    A --> T["Tool definitions<br/>OpenAI · Anthropic JSON"]
    M --> API["PDFCog API<br/>55 PDF operations"]
    S --> API
    P --> API
    C --> API
    T --> API
```

## Quick start

### 1. No key, no account: read a PDF

```bash
curl https://pdfcog.com/api/v1/read -F file=@document.pdf
```

```jsonc
// shortened
{
  "text": "Nordlicht Design GmbH\n\nINVOICE\n\nHafenstrasse 12, 20457 Hamburg, Germany\n\n...",
  "pageCount": 1,
  "pages": 1,
  "textFound": true
}
```

Free for 3 requests a minute and 20 a day, up to 5 pages and 10 MiB, without OCR.

### 2. Connect your agent

| Agent | How |
|---|---|
| **Claude Code** | `claude mcp add --transport http pdfcog https://api.pdfcog.com/mcp`, then `/mcp` to sign in |
| **Claude** (web, desktop, mobile) | Settings → Connectors → Add custom connector → `https://api.pdfcog.com/mcp` |
| **Cursor** | Merge [`mcp/cursor.json`](mcp/cursor.json) into `~/.cursor/mcp.json` |
| **VS Code** | Put [`mcp/vscode.json`](mcp/vscode.json) in `.vscode/mcp.json` |
| **Any agent with skills** | `npx skills add pdfcog/agent-toolkit` (Node 20.12 or later) |

Sign in with your PDFCog account in the browser, or use an API key. A free key takes a minute:
[pdfcog.com/signup](https://pdfcog.com/signup/). More clients and details: [`mcp/`](mcp).

### 3. Read an invoice into JSON

```bash
pip install pdfcog
export PDFCOG_API_KEY=pdfcog_live_...
python3 examples/invoice_to_json.py
```

This is the answer for PDFCog's [sample invoice](https://pdfcog.com/samples/invoices/eu-invoice.pdf), shortened:

```jsonc
{
  "fields": {
    "invoiceNumber": "NL-2026-0412",
    "invoiceDate": "2026-12-14",
    "dueDate": "2027-01-13",
    "subtotal": { "amount": 7860, "currency": "EUR" },
    "tax": { "amount": 1493.4, "currency": "EUR" },
    "total": { "amount": 9353.4, "currency": "EUR" }
  },
  "items": [
    { "description": "Brand workshop (full day)", "quantity": 2, "unitPrice": 1250, "amount": 2500 },
    { "description": "Design system licence, 12 months", "quantity": 1, "unitPrice": 3480, "amount": 3480 },
    { "description": "Support hours", "quantity": 12, "unitPrice": 95, "amount": 1140 },
    { "description": "Icon set, 40 icons", "quantity": 40, "unitPrice": 18.5, "amount": 740 }
  ],
  "checks": {
    "itemsMatchSubtotal": true,
    "subtotalPlusTaxMatchesTotal": true,
    "rowsMatchQuantityTimesPrice": true,
    "passed": true      // true, false, or null = could not verify
  }
}
```

Accept the invoice when `checks.passed` is `true`. Send it to a person when it is `false` or `null`.

## What is in here

| Folder | What you get |
|---|---|
| [`mcp/`](mcp) | Configuration for the hosted MCP server at `https://api.pdfcog.com/mcp`: Claude, Claude Code, Cursor, VS Code. |
| [`skills/`](skills) | Five agent skills that teach an agent to do whole jobs: any PDF job, invoices, e-invoices, templates, and the CLI. |
| [`python/`](python) | The `pdfcog` Python client, its LangChain and LlamaIndex tools and the `pdfcog` command. The same source as the package on [PyPI](https://pypi.org/project/pdfcog/). |
| [`tool-definitions/`](tool-definitions) | JSON tool definitions for OpenAI-style function calling and Anthropic tool use: 20 everyday tools, or all 60. |
| [`recipes/`](recipes) | Short guides: invoice to JSON, PDF to text without a key, n8n and Zapier. |
| [`examples/`](examples) | Scripts you can run for each recipe. |

## Pick your route

### MCP

One URL, every operation as a tool, plus four workflow tools that let an agent plan a job, run a chain of
steps as a dry run first, and understand an error. Guide: [`mcp/README.md`](mcp/README.md).

### Skills

```bash
npx skills add pdfcog/agent-toolkit
```

| Skill | Use it for |
|---|---|
| [`pdfcog`](skills/pdfcog/SKILL.md) | Any PDF job: check the account, plan, chain steps, explain errors. |
| [`pdfcog-invoices`](skills/pdfcog-invoices/SKILL.md) | Invoice PDFs and scans into fields, line items and a totals check. |
| [`pdfcog-einvoice`](skills/pdfcog-einvoice/SKILL.md) | Factur-X, ZUGFeRD and XRechnung: validate, create, embed, extract. |
| [`pdfcog-templates`](skills/pdfcog-templates/SKILL.md) | Reusable HTML templates and PDFs made in batches. |
| [`pdfcog-cli`](skills/pdfcog-cli/SKILL.md) | The `pdfcog` command, for agents that work in a shell. No MCP needed. |

### Python, LangChain and LlamaIndex

```python
from pdfcog import PDFCog

pdf = PDFCog()   # reads PDFCOG_API_KEY
invoice = pdf.run("parse-document", url="https://pdfcog.com/samples/invoices/eu-invoice.pdf", templateId="invoice")
invoice["checks"]["passed"]   # True
```

```python
from pdfcog.langchain import PDFCogToolkit

tools = PDFCogToolkit().get_tools()   # hand these to any LangChain agent
```

The client has no dependencies. Full guide: [`python/README.md`](python/README.md).

### From a terminal

```bash
pip install pdfcog
pdfcog login                                              # paste a key at a hidden prompt
pdfcog parse-document invoice.pdf --template-id invoice
pdfcog compress report.pdf -o small.pdf
pdfcog pipeline scan.pdf --step ocr --step compress:level=strong   # a dry run until you add --run
```

Output is JSON, errors carry a hint, and exit codes are made for scripts. Guide: [pdfcog.com/docs/cli](https://pdfcog.com/docs/cli/).

### Function calling without a framework

Load [`tool-definitions/openai-tools-everyday.json`](tool-definitions/openai-tools-everyday.json) or
[`anthropic-tools-everyday.json`](tool-definitions/anthropic-tools-everyday.json) into your model call, and
send each tool call to the REST API. [API reference](https://pdfcog.com/api-reference/).

## Every PDFCog package is agent ready

| Package | How an agent uses it |
|---|---|
| Hosted MCP server | `https://api.pdfcog.com/mcp`: every operation as a tool, files by link or base64. Best for clients that support remote servers. |
| [`pdfcog`](https://pypi.org/project/pdfcog/) (Python, CLI) | `pdfcog mcp` runs a local MCP server that can also read files in one folder you choose. `pdfcog.ai` gives `anthropic_tools()`, `openai_tools()` and `run_tool()`; LangChain and LlamaIndex tools too. Needs `pdfcog` 0.3 or later. |
| [`@pdfcog/invoice-kit`](https://github.com/PDFCog/invoice-kit) | `npx @pdfcog/invoice-kit mcp` serves `check_invoice`, `write_invoice_xml`, `read_invoice` and `embed_invoice_pdf` offline; `@pdfcog/invoice-kit/ai` has the same as tool definitions. Needs 0.2.0 or later. |
| [`n8n-nodes-pdfcog`](https://github.com/ricksr/n8n-nodes-pdfcog) | Usable as an n8n AI Agent tool for text-driven operations; for files by link use n8n's MCP Client Tool with the hosted server. |

The local servers do not replace the hosted one: use them when your client cannot reach a remote server, or when files
live on your machine.

## What is not in here

This repository holds the open client pieces. They call the hosted PDFCog API. The reading engine, the
server, accounts and billing are not open source. Each operation call counts as one request on your
PDFCog plan; there is a free plan.

## Related

- [**invoice-kit**](https://github.com/PDFCog/invoice-kit): our open-source TypeScript library for Factur-X, ZUGFeRD and XRechnung. It runs offline.
- [**invoice-benchmark**](https://github.com/PDFCog/invoice-benchmark): how we test the invoice reader, with the data, a scorer and every miss.
- [n8n node](https://github.com/ricksr/n8n-nodes-pdfcog) (`n8n-nodes-pdfcog` on npm).
- Docs: <https://pdfcog.com/docs/> · Agent setup guide: <https://pdfcog.com/docs/ai-onboarding/>

## Contributing

Issues and pull requests are welcome, most of all for new recipes, client configurations and fixes to the
skills. See [CONTRIBUTING.md](CONTRIBUTING.md). To report a security problem, see [SECURITY.md](SECURITY.md).

## License

[MIT](LICENSE) © PDFCog
