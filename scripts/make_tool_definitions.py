#!/usr/bin/env python3
"""Regenerate tool-definitions/*.json from python/src/pdfcog/operations.json. Run from the repo root."""
import json, sys
from pathlib import Path

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "python" / "src"))
from pdfcog._tools import DEFAULT_TOOLS, tool_specs  # noqa: E402

out = root / "tool-definitions"
oa = lambda specs: [{"type": "function", "function": {"name": s["name"], "description": s["description"], "parameters": s["inputSchema"]}} for s in specs]
(out / "openai-tools-everyday.json").write_text(json.dumps(oa(tool_specs(DEFAULT_TOOLS)), indent=1) + "\n")
(out / "openai-tools-all.json").write_text(json.dumps(oa(tool_specs(None)), indent=1) + "\n")
(out / "anthropic-tools-everyday.json").write_text(json.dumps(
    [{"name": s["name"], "description": s["description"], "input_schema": s["inputSchema"]} for s in tool_specs(DEFAULT_TOOLS)], indent=1) + "\n")
