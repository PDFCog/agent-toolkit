#!/bin/sh
# Sign in with your PDFCog account (browser): run /mcp in Claude Code afterwards.
claude mcp add --transport http pdfcog https://api.pdfcog.com/mcp

# Or use an API key instead (keep it in the environment, not in the file):
#   claude mcp add --transport http pdfcog https://api.pdfcog.com/mcp \
#     --header "Authorization: Bearer $PDFCOG_API_KEY"
