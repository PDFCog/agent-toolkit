# PDFCog MCP server

A hosted MCP server (Streamable HTTP, no sessions): `https://api.pdfcog.com/mcp`. Every PDFCog operation
(55 of them) is a tool. So are four workflow tools (`pdfcog_get_started`, `pdfcog_plan_workflow`,
`pdfcog_run_pipeline`, `pdfcog_explain_error`), and `pdf_job_status`, `pdfcog_usage`, `list_templates` and `save_template`. The server itself is
not in this repo; this folder holds client configuration. Full guide: <https://pdfcog.com/docs/mcp/>.

Sign-in is your PDFCog account through OAuth (nothing to copy) or an API key in the `Authorization`
header. Each tool call that runs an operation counts as one API request on your plan; checking a job,
usage and templates is free. A free key: <https://pdfcog.com/signup/>.

| Client | How |
|---|---|
| Claude (web, desktop, mobile) | Settings, Connectors, Add custom connector, URL `https://api.pdfcog.com/mcp`, leave the OAuth fields empty, Connect. |
| Claude Code | `claude mcp add --transport http pdfcog https://api.pdfcog.com/mcp`, then `/mcp` to sign in. With a key: [`claude-code.sh`](claude-code.sh). |
| Cursor | Merge [`cursor.json`](cursor.json) into `~/.cursor/mcp.json`. |
| VS Code | Put [`vscode.json`](vscode.json) in `.vscode/mcp.json`; it asks for the key once. |
| Anything else | Any client that takes a remote MCP URL plus a header: `Authorization: Bearer pdfcog_live_...`. |

Files go in as a public `url` or inline as `{"file": {"base64": "...", "name": "x.pdf"}}` (up to 10 MiB per
call). Tools that make a file answer with a temporary download link (one hour by default); tools that
read a PDF answer with the data. `pdf_parse_document` with `templateId: "invoice"` returns fields, line
items and a totals check, see [`../recipes/invoice-to-json.md`](../recipes/invoice-to-json.md).

No key and no account? The keyless Reader reads text from a PDF over plain HTTP, see
[`../recipes/pdf-to-text-for-agents.md`](../recipes/pdf-to-text-for-agents.md). It is not on the MCP server.

The server is also listed on the official MCP Registry as `io.github.ricksr/pdfcog`.
