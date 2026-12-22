# Recipe: no-code and low-code

- **n8n**: the community node [`n8n-nodes-pdfcog`](https://www.npmjs.com/package/n8n-nodes-pdfcog)
  ([source](https://github.com/ricksr/n8n-nodes-pdfcog)). Install it from Settings, Community Nodes, add a
  PDFCog API credential, and every operation is a node action. The node can also be used as an AI agent tool.
- **Zapier**: a PDFCog app has been submitted to Zapier and is in review. Until it is live, call the API with a
  Webhooks by Zapier step: `POST https://api.pdfcog.com/api/v1/pdf/parse-document` with the header
  `Authorization: Bearer <key>`.
- **Any HTTP tool**: the REST API is documented at <https://pdfcog.com/api-reference/>.
