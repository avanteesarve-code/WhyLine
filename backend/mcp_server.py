"""Read-only MCP server exposing WhyLine's live market tools."""

from __future__ import annotations

import json
import os
from typing import Any

import httpx

try:
    from mcp.server.mcpserver import MCPServer
except ImportError:
    from mcp.server.fastmcp import FastMCP as MCPServer

BASE = os.getenv("WHYLINE_URL", "http://localhost:8000").rstrip("/")

server = MCPServer("whyline")


async def _tool(name: str, arguments: dict[str, Any]) -> str:
    try:
        async with httpx.AsyncClient(timeout=10.0) as http:
            resp = await http.post(f"{BASE}/api/tools/{name}", json=arguments)
            resp.raise_for_status()
            return json.dumps(resp.json(), indent=2)
    except httpx.HTTPError as exc:
        return json.dumps({"error": "backend_unreachable", "detail": type(exc).__name__})


@server.tool()
async def market_summary() -> str:
    """Overview of monitored symbols, anomaly counts, and recent detections."""
    return await _tool("market_summary", {})


@server.tool()
async def list_symbols() -> str:
    """List the symbols and candle interval WhyLine is monitoring."""
    return await _tool("list_symbols", {})


@server.tool()
async def get_quote(symbol: str) -> str:
    """Latest price and recent anomaly count for one symbol."""
    return await _tool("get_quote", {"symbol": symbol})


@server.tool()
async def list_anomalies(
    limit: int = 10, symbol: str | None = None, live_only: bool = False
) -> str:
    """Recent flagged candles with detection evidence and related-news status."""
    args: dict[str, Any] = {"limit": limit, "live_only": live_only}
    if symbol:
        args["symbol"] = symbol
    return await _tool("list_anomalies", args)


@server.tool()
async def explain_anomaly(
    anomaly_id: str | None = None, symbol: str | None = None
) -> str:
    """Explain one anomaly, or the newest anomaly when no id is given."""
    args: dict[str, Any] = {}
    if anomaly_id:
        args["anomaly_id"] = anomaly_id
    if symbol:
        args["symbol"] = symbol
    return await _tool("explain_anomaly", args)


@server.tool()
async def related_news(limit: int = 8, symbol: str | None = None) -> str:
    """Real related headlines attached to recent anomalies."""
    args: dict[str, Any] = {"limit": limit}
    if symbol:
        args["symbol"] = symbol
    return await _tool("related_news", args)


if __name__ == "__main__":
    server.run()
