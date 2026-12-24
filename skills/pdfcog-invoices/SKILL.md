---
name: pdfcog-invoices
description: Read supplier invoices (PDF or scan) into fields, line items and a to-the-cent totals check with PDFCog, then hand rows to a sheet or accounting tool.
---

# Invoices to data

1. `pdfcog_plan_workflow` with the goal (for example "supplier invoices from Gmail into Google Sheets").
2. Test one invoice: `pdf_parse_document` with `templateId: "invoice"` and `url` or `file`. No AI: the same file gives the same answer.
3. Show the user `fields`, `items` and `checks.passed`:
   - `true`: the totals add up to the cent.
   - `false` or `null`: do not trust the row. Put it aside as "Needs review".
   - `ocr: true`: it was a scan; amounts deserve a second look.
4. If attachments might not be invoices, run `pdf_classify_document` first and skip the others.
5. For the automation use `pdfcog_generate_integration` with recipe `invoice-to-sheet` or `invoice-from-email`.
6. Before writing to the user's spreadsheet or accounting tool, say which sheet and which columns.

An e-invoice PDF (Factur-X, ZUGFeRD) carries XML: use `pdf_einvoice_extract` instead; it is exact.
