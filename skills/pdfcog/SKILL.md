---
name: pdfcog
description: Use for any PDF job with PDFCog (merge, split, compress, OCR, convert, fill forms, read tables or invoices, generate PDFs). Plans the whole job, checks the account, chains steps and explains errors.
---

# PDFCog: do the whole job

PDFCog runs as an MCP server at `https://api.pdfcog.com/mcp` (sign in with OAuth in the client, or send `Authorization: Bearer $PDFCOG_API_KEY`). If the PDFCog tools are missing, tell the user to add the connector: https://pdfcog.com/docs/ai-onboarding/. If you work in a shell and the `pdfcog` command is installed, use the `pdfcog-cli` skill instead: the same steps as commands.

## Steps

1. Call `pdfcog_get_started` once per job. It says whether the connection works, which plan the user is on and how many requests are left. If requests are 0, stop and tell the user; plans are changed by the user at https://pdfcog.com/pricing/, never by you.
2. Call `pdfcog_plan_workflow` with the user's goal in their words. Read `askUserFirst` and `outsidePdfcog`: ask those questions before changing anything outside PDFCog (sheets, mail, storage).
3. Try ONE file with the single tool first (for example `pdf_parse_document`). Look at the result with the user, then do the rest.
4. For a chain of operations on one file use `pdfcog_run_pipeline`. It starts as a dry run that counts requests. Set `dryRun` to false only after the user agrees.
5. For repeating jobs call `pdfcog_generate_integration` (n8n, Zapier, Python, Node, curl). Keys are placeholders: never paste a real key into a file.
6. When a call fails, call `pdfcog_explain_error` with the code and try the suggested fix once. If it fails again, stop and tell the user what you tried.

## Rules

- Files go in by public `url` (best) or inline `file: {base64, name}` up to 10 MiB. Results are one-hour download links that need no key.
- Each operation call is one request on the user's plan; checking usage, jobs and plans is free.
- A call that answers with `jobId` is still running: call `pdf_job_status`.
- Never print API keys, webhook secrets or passwords. Never invent a password for `pdf_protect`: ask.
- Scans have no text: run `pdf_ocr` first (error code `no_text_layer`).
