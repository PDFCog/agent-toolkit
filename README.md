# PDFCog agent toolkit

Open client pieces for using [PDFCog](https://pdfcog.com) from AI agents. Everything here calls the hosted
PDFCog API; the engine, accounts and billing are not in this repo. MIT licensed.

Lead with structured output: PDFCog returns fields, line items and checks as JSON, not Markdown.

| Folder | What |
|---|---|
| [`python/`](python) | The `pdfcog` Python client with LangChain and LlamaIndex tools (`pip install pdfcog`). A mirror of the package on [PyPI](https://pypi.org/project/pdfcog/). |
| [`mcp/`](mcp) | Config for the hosted MCP server at `https://api.pdfcog.com/mcp` (Claude, Claude Code, Cursor, VS Code). |
| [`tool-definitions/`](tool-definitions) | Tool definitions as JSON for OpenAI-style function calling and Anthropic tool use: 15 everyday tools, or all 51 operations. |
| [`recipes/`](recipes) | Invoice to JSON with a totals check, PDF to text with the keyless Reader, no-code options. |
| [`examples/`](examples) | Runnable scripts for the recipes. |

## Try it in a minute

No key: read a PDF's text (3 requests a minute, 5 pages, 10 MiB, no OCR):

```bash
curl https://pdfcog.com/api/v1/read -F file=@document.pdf
```

With a free key ([sign up](https://pdfcog.com/signup/)):

```bash
pip install pdfcog
export PDFCOG_API_KEY=pdfcog_live_...
python3 examples/invoice_to_json.py
```

## Related

- [Invoice benchmark](https://github.com/PDFCog/invoice-benchmark): how we test the invoice reader, with data and a scorer.
- [n8n node](https://github.com/ricksr/n8n-nodes-pdfcog) (`n8n-nodes-pdfcog` on npm).
- Docs: <https://pdfcog.com/docs/>

## Keeping the mirror in sync

`python/` is copied from the package source. `tool-definitions/` is generated from
`python/src/pdfcog/operations.json` by `python3 scripts/make_tool_definitions.py`.
