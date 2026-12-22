#!/usr/bin/env python3
"""List the PDFCog tools LangChain gets. Needs `pip install "pdfcog[langchain]"` and PDFCOG_API_KEY.
Pass `tools` to any LangChain agent (create_react_agent, create_agent, ...).
"""
from pdfcog.langchain import PDFCogToolkit

tools = PDFCogToolkit().get_tools()   # 15 everyday tools + pdf_job_status; include=None gives all 51
for t in tools:
    print(t.name, "-", t.description.split(". ")[0])
