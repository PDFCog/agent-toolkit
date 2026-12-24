# Contributing

Thanks for helping. This repository holds the open client pieces for PDFCog; the API itself is hosted and
is not in this repository.

## Good things to send

- A recipe for a job you solved (put it in `recipes/`, with a script in `examples/` that runs).
- Configuration for an MCP client that is not listed in `mcp/`.
- A fix to a skill in `skills/` that made an agent do the wrong thing. Say which agent and what happened.
- A bug in the Python client, the tools or the `pdfcog` command.

A problem with what the API returns for a file (a wrong field, a missed line item) is best reported to
<contact@pdfcog.com> with the file, or as an issue on the [invoice benchmark](https://github.com/PDFCog/invoice-benchmark).
Please do not post invoices with real personal or customer data in a public issue.

## Setup

```bash
git clone https://github.com/PDFCog/agent-toolkit
cd agent-toolkit
python3 -m venv .venv && . .venv/bin/activate
pip install -e "python[langchain]" pytest
cd python && python -m pytest -q
```

The tests run against a fake API on your machine. They need no key and use no requests.

## Generated files

- `python/` is the source of the [`pdfcog` package on PyPI](https://pypi.org/project/pdfcog/).
  `python/src/pdfcog/operations.json` is generated from the API's OpenAPI description, so please do not edit
  tool names or descriptions there by hand; open an issue instead.
- `tool-definitions/*.json` is generated from it. After a change, run from the repository root:

  ```bash
  python3 scripts/make_tool_definitions.py
  ```

## Pull requests

Keep them small and say what you tested. Never put a real API key in a file, an example or a test; use
`pdfcog_live_...` as the placeholder.

By contributing you agree that your contribution is licensed under the [MIT License](LICENSE).
