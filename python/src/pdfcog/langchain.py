"""PDFCog tools for LangChain (langchain-core 0.3 or later).

    from pdfcog.langchain import PDFCogToolkit
    tools = PDFCogToolkit().get_tools()              # 15 everyday tools; include=None for all 51
    agent = create_agent(model, tools)              # or llm.bind_tools(tools)
"""
from __future__ import annotations

from typing import Iterable, List, Optional

try:
    from langchain_core.tools import BaseTool, StructuredTool
except ImportError as err:  # pragma: no cover
    raise ImportError("pdfcog.langchain needs langchain-core: pip install 'pdfcog[langchain]'") from err

from ._tools import DEFAULT_TOOLS, tool_function, tool_specs
from .client import PDFCog

__all__ = ["PDFCogToolkit", "pdfcog_tools"]


def pdfcog_tools(client: Optional[PDFCog] = None, include: Optional[Iterable[str]] = DEFAULT_TOOLS, *, max_chars: int = 60000) -> List[BaseTool]:
    """LangChain tools for PDFCog operations. Each answers with JSON text, errors included."""
    client = client or PDFCog()
    tools: List[BaseTool] = []
    for spec in tool_specs(include, local_files=client.files_dir is not None):
        tools.append(StructuredTool.from_function(
            func=tool_function(client, spec, max_chars),
            name=spec["name"],
            description=spec["description"],
            args_schema=spec["inputSchema"],
            infer_schema=False,
        ))
    return tools


class PDFCogToolkit:
    """A toolkit in LangChain's style: PDFCogToolkit(client, include).get_tools()."""

    def __init__(self, client: Optional[PDFCog] = None, include: Optional[Iterable[str]] = DEFAULT_TOOLS, *, max_chars: int = 60000):
        self.client = client or PDFCog()
        self.include = include
        self.max_chars = max_chars

    def get_tools(self) -> List[BaseTool]:
        return pdfcog_tools(self.client, self.include, max_chars=self.max_chars)
