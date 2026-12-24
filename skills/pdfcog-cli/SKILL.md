---
name: pdfcog-cli
description: Use when you work in a shell and need a PDF job done with the pdfcog command (merge, split, compress, OCR, convert, fill forms, read invoices, e-invoices). No MCP connection needed. Covers sign-in without showing the key, JSON output, exit codes and chains.
---

# PDFCog from the terminal

The `pdfcog` command runs every PDFCog operation. Install: `pip install "pdfcog>=0.2"` (Python 3.9+). `pdfcog guide` prints this guide with every detail; `pdfcog ID --help` lists the fields of one operation. Docs: https://pdfcog.com/docs/cli.md

## Steps

1. Run `pdfcog status --json`. It says whether the sign-in works, the plan and the requests left.
   - Exit code 3: not signed in. Ask the user to run `pdfcog login` (they paste a key at a hidden prompt) or to set `PDFCOG_API_KEY`. Never ask for the key in the chat and never put a key on a command line.
   - Requests left 0: stop and tell the user; plans are changed by the user at https://pdfcog.com/pricing/, never by you.
2. Run `pdfcog plan "the goal in the user's words" --json`. Read `askUserFirst` and `outsidePdfcog`, and ask those questions before changing anything outside PDFCog (sheets, mail, storage).
3. Try ONE file first, for example `pdfcog parse-document invoice.pdf --template-id invoice --json`. Show the result, then do the rest.
4. For a chain on one file use `pdfcog pipeline FILE --step ocr --step compress:level=strong`. That is a dry run that counts requests. Add `--run` only after the user agrees.
5. When a command fails, read `error.hint` on stderr and try that fix once, or run `pdfcog explain CODE --json`. If it fails again, stop and tell the user what you tried.

## How commands behave

- `pdfcog ops --json` lists the operations; `pdfcog ops ID --json` shows fields, flags and an example.
- A file is a local path, an http(s) link or `-` (stdin). Fields are flags: `pageSize` is `--page-size`. JSON fields take JSON text or `@file.json`.
- Reading operations print JSON on stdout. Operations that make a file print `{url, name, bytes}` (a one-hour link that needs no key); `-o PATH` downloads it, `-O` keeps PDFCog's name, `--force` overwrites.
- stdout is JSON with `--json` or when it is not a terminal. Errors are JSON on stderr: `{"error": {"message", "code", "exitCode", "status", "hint"}}`.
- Exit codes: 0 ok, 1 failed, 2 wrong usage (nothing was used), 3 not signed in, 4 limit reached, 5 network, 6 still running (`pdfcog job JOBID --wait 300 -o PATH` finishes it).
- E-invoices: `pdfcog einvoice validate|create|embed|extract`.

## Rules

- Each operation call is one request on the user's plan; status, usage, plan, explain, job checks and dry runs are free.
- Never print API keys or passwords. Never invent a password for `pdfcog protect`: ask, or use `--password -` so the user types it hidden.
- A scan has no text (code `no_text_layer`): run `pdfcog ocr` first.
