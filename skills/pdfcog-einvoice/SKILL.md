---
name: pdfcog-einvoice
description: Make, check and read legally structured e-invoices (Factur-X, ZUGFeRD, XRechnung, EN 16931) with PDFCog.
---

# E-invoices

Order matters:

1. Confirm the profile with the user: `xrechnung` (German public buyers), `zugferd-en16931` or `factur-x-en16931` (PDF with embedded XML for B2B in Germany or France).
2. `pdf_einvoice_validate` with the invoice (JSON, XML, or e-invoice PDF) and the profile. It lists every issue with rule, severity and path. Fix all `error` issues with the user first.
3. `pdf_einvoice_create` writes the XML for the profile. It refuses an invoice that breaks a rule.
4. `pdf_einvoice_embed` attaches the XML to a PDF/A-3 PDF. PDFCog does not convert a PDF to PDF/A-3 yet: `pdfa_base_required` means the base PDF must come from the user's invoicing tool already as PDF/A-3.
5. To read one back: `pdf_einvoice_extract` (error `no_einvoice_xml` means it is an ordinary PDF: use `pdf_parse_document`).

Be honest: PDFCog checks the EN 16931 core subset and the XRechnung BR-DE rules, not the official schematron. Say that a Peppol or tax-authority validator may still apply. Ask before sending an invoice to a customer or portal.
