# Recipe: PDF to text for an agent, no key

The free Reader turns a PDF into text or per-page JSON over one HTTP call. No signup, no API key.

```bash
curl https://pdfcog.com/api/v1/read -F file=@document.pdf
curl https://pdfcog.com/api/v1/read -F file=@document.pdf -F format=json
```

Answer: `{"text": "...", "pageCount": 12, "pages": 5, "textFound": true}` (with `format=json`, `data` replaces
`text`). Runnable, stdlib only: [`examples/read_keyless.py`](../examples/read_keyless.py).

Limits (they can change; read the response headers `X-RateLimit-*`): 3 requests a minute and 20 a day per IP,
at most 5 pages and 10 MiB per request, no OCR. Files are read in memory, not stored, and not used for
training. The host is `pdfcog.com`; `api.pdfcog.com` does not serve this route.

## What an agent should do with the answer

- `pages` less than `pageCount`: only the first pages were read. Say so, or ask the user for a free key.
- `textFound: false`: a scan. The Reader does not OCR; use the `ocr` operation with a key.
- HTTP 429: wait for `Retry-After` and do not loop.

Need more pages, OCR, tables or invoices? Use the keyed API, [`python/`](../python) or the [MCP server](../mcp).
