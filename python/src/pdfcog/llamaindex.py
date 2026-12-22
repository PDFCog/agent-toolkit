"""PDFCog tools for LlamaIndex (llama-index-core 0.12 or later).

    from pdfcog.llamaindex import PDFCogToolSpec
    tools = PDFCogToolSpec().to_tool_list()          # 15 everyday tools; include=None for all 51
    agent = FunctionAgent(tools=tools, llm=llm)
"""
from __future__ import annotations

from typing import Any, Dict, Iterable, List, Optional

try:
    from llama_index.core.tools import FunctionTool
    from pydantic import BaseModel, ConfigDict
except ImportError as err:  # pragma: no cover
    raise ImportError("pdfcog.llamaindex needs llama-index-core: pip install 'pdfcog[llamaindex]'") from err

from ._tools import DEFAULT_TOOLS, tool_function, tool_specs
from .client import PDFCog

__all__ = ["PDFCogToolSpec", "pdfcog_tools"]


def _schema_model(name: str, schema: Dict[str, Any]) -> type:
    """A pydantic model whose JSON schema is the API's own (LlamaIndex reads tools' fn_schema)."""
    frozen = dict(schema)

    class Args(BaseModel):
        model_config = ConfigDict(extra="allow")

        @classmethod
        def model_json_schema(cls, *args: Any, **kwargs: Any) -> Dict[str, Any]:  # type: ignore[override]
            return dict(frozen)

    Args.__name__ = Args.__qualname__ = "".join(p.title() for p in name.split("_")) + "Args"
    return Args


def pdfcog_tools(client: Optional[PDFCog] = None, include: Optional[Iterable[str]] = DEFAULT_TOOLS, *, max_chars: int = 60000) -> List[FunctionTool]:
    """LlamaIndex FunctionTools for PDFCog operations. Each answers with JSON text, errors included."""
    client = client or PDFCog()
    tools = []
    for spec in tool_specs(include, local_files=client.files_dir is not None):
        tools.append(FunctionTool.from_defaults(
            fn=tool_function(client, spec, max_chars),
            name=spec["name"],
            description=spec["description"],
            fn_schema=_schema_model(spec["name"], spec["inputSchema"]),
        ))
    return tools


class PDFCogToolSpec:
    """LlamaIndex-style spec: PDFCogToolSpec(client, include).to_tool_list()."""

    def __init__(self, client: Optional[PDFCog] = None, include: Optional[Iterable[str]] = DEFAULT_TOOLS, *, max_chars: int = 60000):
        self.client = client or PDFCog()
        self.include = include
        self.max_chars = max_chars

    def to_tool_list(self) -> List[FunctionTool]:
        return pdfcog_tools(self.client, self.include, max_chars=self.max_chars)
