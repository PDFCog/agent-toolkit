---
name: pdfcog-templates
description: Build a reusable PDF template (invoice, certificate, quote, letter) from a sample and fill it with data using PDFCog saved templates.
---

# Document templates

1. Read the sample: `pdf_to_text` and `pdf_info`.
2. Write an HTML Handlebars template: fields as `{{name}}`, a loop for rows (`{{#each items}}`), page size and margins in the template settings.
3. Show the user the HTML and sample data. Do not save before they agree.
4. `save_template` (checked when saved; the plan limits how many can be kept; `list_templates` shows existing ones).
5. Render one test with `pdf_from_template` and `templateId`; show the link.
6. Give the user the list of fields they must send for each document.
7. Many documents: `pdfcog_generate_integration` with recipe `html-to-pdf-documents`. Each document is one request.
