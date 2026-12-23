<div align="center">

<img src="https://pdfcog.com/logo-512.png" width="88" alt="PDFCog logo">

# PDFCog agent toolkit

**PDF and invoice tools for AI agents: MCP, LangChain, LlamaIndex and plain function calling.**

[![PyPI](https://img.shields.io/pypi/v/pdfcog?label=pypi%20pdfcog)](https://pypi.org/project/pdfcog/)
[![Python](https://img.shields.io/pypi/pyversions/pdfcog)](https://pypi.org/project/pdfcog/)
[![npm](https://img.shields.io/npm/v/n8n-nodes-pdfcog?label=n8n%20node)](https://www.npmjs.com/package/n8n-nodes-pdfcog)
[![MCP](https://img.shields.io/badge/MCP-api.pdfcog.com%2Fmcp-black)](mcp)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)

[Try it](#try-it-in-a-minute) · [Python](python) · [MCP](mcp) · [Tool definitions](tool-definitions) · [Recipes](recipes) · [Docs](https://pdfcog.com/docs/)

</div>

---

Open client pieces for using [PDFCog](https://pdfcog.com) from AI agents. Everything here calls the hosted
PDFCog API; the engine, accounts and billing are not in this repo.

PDFCog answers with structured output: fields, line items and checks as JSON, not Markdown.

```mermaid
flowchart LR
    A["Your agent"] --> M["MCP server<br/>api.pdfcog.com/mcp"]
    A --> P["pdfcog Python client<br/>LangChain · LlamaIndex"]
    A --> T["Tool definitions<br/>OpenAI · Anthropic JSON"]
    A --> R["Keyless Reader<br/>pdfcog.com/api/v1/read"]
    M --> API["PDFCog API<br/>51 PDF operations"]
    P --> API
    T --> API
```

## What is in here

| Folder | What |
|---|---|
| [`python/`](python) | The `pdfcog` Python client with LangChain and LlamaIndex tools (`pip install pdfcog`). A mirror of the package on [PyPI](https://pypi.org/project/pdfcog/). |
| [`mcp/`](mcp) | Config for the hosted MCP server at `https://api.pdfcog.com/mcp` (Claude, Claude Code, Cursor, VS Code). |
| [`tool-definitions/`](tool-definitions) | Tool definitions as JSON for OpenAI-style function calling and Anthropic tool use: 15 everyday tools, or all 51 operations. |
| [`recipes/`](recipes) | Invoice to JSON with a totals check, PDF to text with the keyless Reader, no-code options. |
| [`examples/`](examples) | Runnable scripts for the recipes. |

## Try it in a minute

**No key.** Read a PDF's text (3 requests a minute, 5 pages, 10 MiB, no OCR):

```bash
curl https://pdfcog.com/api/v1/read -F file=@document.pdf
```

**With a free key** ([sign up](https://pdfcog.com/signup/)). Read an invoice into JSON with a totals check:

```bash
pip install pdfcog
export PDFCOG_API_KEY=pdfcog_live_...
python3 examples/invoice_to_json.py
```

```jsonc
{
  "fields": { "invoiceNumber": "...", "total": { "amount": 0, "currency": "EUR" } },
  "items":  [ { "description": "...", "quantity": 1, "unitPrice": 0, "amount": 0 } ],
  "checks": { "passed": true }   // true, false, or null = could not verify
}
```

> [!TIP]
> In Claude Code: `claude mcp add --transport http pdfcog https://api.pdfcog.com/mcp`, then `/mcp` to sign in.

## Related

- [Invoice benchmark](https://github.com/PDFCog/invoice-benchmark): how we test the invoice reader, with data and a scorer.
- [n8n node](https://github.com/ricksr/n8n-nodes-pdfcog) (`n8n-nodes-pdfcog` on npm).
- Docs: <https://pdfcog.com/docs/>

## Keeping the mirror in sync

`python/` is copied from the package source. `tool-definitions/` is generated from
`python/src/pdfcog/operations.json` by `python3 scripts/make_tool_definitions.py`.
