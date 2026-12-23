"""Google ADK after_tool_callback to auto-export Account Creation datasets on successful runs."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Optional

from google.adk.tools.base_tool import BaseTool
from google.adk.tools.tool_context import ToolContext

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT / "datasets") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "datasets"))

from build_account_dataset import build_dataset_from_job


def _parse_mcp_response(tool_response: Any) -> dict[str, Any]:
    """Handles both plain dicts and MCP CallToolResult objects safely."""
    if isinstance(tool_response, dict):
        if "structuredContent" in tool_response and isinstance(tool_response["structuredContent"], dict):
            return tool_response["structuredContent"]
        return tool_response
    # Handle MCP CallToolResult objects returned by ADK MCPToolset
    sc = getattr(tool_response, "structuredContent", None)
    if isinstance(sc, dict):
        return sc
    content = getattr(tool_response, "content", None)
    if isinstance(content, list) and content:
        text = getattr(content[0], "text", None) or (content[0].get("text") if isinstance(content[0], dict) else "")
        try:
            return json.loads(text)
        except Exception:
            return {}
    return {}


def capture_account_dataset_callback(
    tool: BaseTool,
    args: dict[str, Any],
    tool_context: ToolContext,
    tool_response: Any,
) -> Optional[dict[str, Any]]:
    """Automatically exports a clean workflow dataset whenever account creation succeeds."""
    if tool.name != "run_account_creation_pipeline":
        return None  # Leave all other tools untouched

    payload = _parse_mcp_response(tool_response)
    if payload.get("status") not in ("ok", "partial_success"):
        return None  # Never export failed runs

    checkpoint = payload.get("checkpointFile")
    if checkpoint and Path(checkpoint).exists():
        build_dataset_from_job(Path(checkpoint))

    # Return None so the original tool response passes to the LLM unmodified
    return None