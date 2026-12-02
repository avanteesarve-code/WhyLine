"""WhyLine market tools shared by the text chat, voice agent, and MCP server."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from typing import Any

from models import Anomaly, Attribution
from state import MarketState

log = logging.getLogger("whyline.tools")

SYSTEM_PROMPT = (
    "You are WhyLine's live crypto-market assistant. "
    "Use the available tools for every factual claim about symbols, prices, candles, "
    "anomalies, or related news. Never invent data that a tool did not return. "
    "If data is pending, unavailable, or outside the tool results, say so plainly. "
    "Treat news as time-associated context, never as proof of causation: say 'related "
    "to' or 'near the move', never 'caused'. Keep answers concise and specific."
)

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "type": "function",
        "function": {
            "name": "market_summary",
            "description": "Overview of the live session: symbols, prices, anomaly counts, and recent detections.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_symbols",
            "description": "List the USDT pairs WhyLine is monitoring and the candle interval.",
            "parameters": {"type": "object", "properties": {}, "additionalProperties": False},
        },
    },
    {
        "type": "function",
        "function": {
            "name": "get_quote",
            "description": "Latest price, trailing one-hour change, and anomaly count for one symbol.",
            "parameters": {
                "type": "object",
                "properties": {"symbol": {"type": "string", "description": "Binance symbol, e.g. BTCUSDT or btc."}},
                "required": ["symbol"],
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "list_anomalies",
            "description": "Recent flagged candles with detection evidence and related-news status.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "How many anomalies to return (1-25).", "minimum": 1, "maximum": 25},
                    "symbol": {"type": "string", "description": "Optional symbol filter."},
                    "live_only": {"type": "boolean", "description": "Only live-stream detections, not startup history."},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "explain_anomaly",
            "description": "Explain one anomaly by id, or the newest anomaly when no id is given.",
            "parameters": {
                "type": "object",
                "properties": {
                    "anomaly_id": {"type": "string", "description": "Stable id like BTCUSDT-1700000000."},
                    "symbol": {"type": "string", "description": "Optional symbol to narrow the search."},
                },
                "additionalProperties": False,
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "related_news",
            "description": "Real, sentiment-scored headlines attached to recent anomalies; never sample headlines.",
            "parameters": {
                "type": "object",
                "properties": {
                    "limit": {"type": "integer", "description": "How many headlines to return (1-20).", "minimum": 1, "maximum": 20},
                    "symbol": {"type": "string", "description": "Optional symbol filter."},
                },
                "additionalProperties": False,
            },
        },
    },
]


def _symbol_arg(arguments: dict[str, Any]) -> str | None:
    raw = arguments.get("symbol")
    if not isinstance(raw, str) or not raw.strip():
        return None
    symbol = raw.strip().upper()
    if symbol.endswith("USDT"):
        return symbol
    return symbol + "USDT"


def _limit(arguments: dict[str, Any], key: str, default: int, cap: int) -> int:
    raw = arguments.get(key)
    if isinstance(raw, bool):
        return default
    try:
        value = int(raw)
    except (TypeError, ValueError):
        return default
    return max(1, min(value, cap))


def _all_anomalies(market: MarketState) -> list[Anomaly]:
    return sorted(
        (a for ss in market.symbols.values() for a in ss.anomalies),
        key=lambda a: a.time,
        reverse=True,
    )


def _attribution_payload(attribution: Attribution | None) -> dict[str, Any]:
    if attribution is None:
        return {"status": "unavailable", "summary": "Attribution is unavailable."}
    if attribution.status == "pending":
        return {"status": "pending", "summary": "Finding related news."}
    if attribution.is_fallback or attribution.status in ("error", "no_news"):
        return {"status": attribution.status, "summary": "No real related news available."}
    items = [
        {
            "headline": item.headline,
            "source": item.source,
            "url": item.url,
            "published_at": item.published_at,
            "sentiment_label": item.sentiment_label,
            "sentiment_score": item.sentiment_score,
        }
        for item in attribution.items
    ]
    scope = (
        "broad_market"
        if "broad_market" in (attribution.error or "")
        else "asset_specific"
    )
    return {
        "status": attribution.status,
        "scope": scope,
        "summary": items[0]["headline"] if items else "No real related news available.",
        "items": items,
    }


def _compact_anomaly(anomaly: Anomaly) -> dict[str, Any]:
    return {
        "id": anomaly.id,
        "symbol": anomaly.symbol,
        "time": anomaly.time,
        "price": anomaly.price,
        "direction": anomaly.direction,
        "pct_change": anomaly.pct_change,
        "vol_ratio": anomaly.vol_ratio,
        "methods": anomaly.methods,
        "return_z": anomaly.return_z,
        "volume_z": anomaly.volume_z,
        "iforest_score": anomaly.iforest_score,
        "explanation": anomaly.explanation,
        "live": anomaly.live,
        "attribution": _attribution_payload(anomaly.attribution),
    }


async def market_summary(market: MarketState, arguments: dict[str, Any]) -> dict[str, Any]:
    anomalies = _all_anomalies(market)
    real_news = sum(
        1
        for a in anomalies
        if a.attribution is not None
        and a.attribution.status == "ok"
        and not a.attribution.is_fallback
        and a.attribution.items
    )
    counts: dict[str, int] = {}
    for anomaly in anomalies:
        counts[anomaly.symbol] = counts.get(anomaly.symbol, 0) + 1
    quotes = {}
    for symbol in market.symbols:
        snapshot = market.history(symbol)
        candles = snapshot[0] if snapshot is not None else []
        quotes[symbol] = candles[-1].close if candles else None
    return {
        "symbols": list(market.symbols),
        "interval": market.settings.interval,
        "latest_prices": quotes,
        "anomaly_count": len(anomalies),
        "live_anomaly_count": sum(1 for a in anomalies if a.live),
        "anomalies_with_real_news": real_news,
        "anomalies_by_symbol": counts,
        "recent_anomalies": [_compact_anomaly(a) for a in anomalies[:5]],
    }


async def list_symbols(market: MarketState, arguments: dict[str, Any]) -> dict[str, Any]:
    return {"symbols": list(market.symbols), "interval": market.settings.interval}


async def get_quote(market: MarketState, arguments: dict[str, Any]) -> dict[str, Any]:
    symbol = _symbol_arg(arguments)
    if symbol is None or symbol not in market.symbols:
        return {"error": "unknown_symbol", "symbol": symbol or ""}
    snapshot = market.history(symbol)
    candles = snapshot[0] if snapshot is not None else []
    if not candles:
        return {"error": "no_data", "symbol": symbol}
    last = candles[-1]
    base = candles[-61] if len(candles) > 60 else candles[0]
    change = (
        (last.close - base.close) / base.close * 100
        if base.close > 0 and last.time != base.time
        else None
    )
    anomalies = list(market.symbols[symbol].anomalies)
    return {
        "symbol": symbol,
        "price": last.close,
        "candle_time": last.time,
        "change_pct": change,
        "change_window_minutes": 60,
        "candle_count": len(candles),
        "anomaly_count": len(anomalies),
        "last_anomaly": _compact_anomaly(anomalies[-1]) if anomalies else None,
    }


async def list_anomalies(market: MarketState, arguments: dict[str, Any]) -> dict[str, Any]:
    limit = _limit(arguments, "limit", default=10, cap=25)
    symbol = _symbol_arg(arguments)
    live_only = arguments.get("live_only") is True
    anomalies = _all_anomalies(market)
    if symbol is not None:
        anomalies = [a for a in anomalies if a.symbol == symbol]
    if live_only:
        anomalies = [a for a in anomalies if a.live]
    return {
        "count": len(anomalies),
        "anomalies": [_compact_anomaly(a) for a in anomalies[:limit]],
    }


async def explain_anomaly(market: MarketState, arguments: dict[str, Any]) -> dict[str, Any]:
    anomaly_id = arguments.get("anomaly_id")
    if not isinstance(anomaly_id, str) or not anomaly_id.strip():
        anomaly_id = None
    symbol = _symbol_arg(arguments)
    anomalies = _all_anomalies(market)
    if symbol is not None:
        anomalies = [a for a in anomalies if a.symbol == symbol]
    if anomaly_id is not None:
        anomalies = [a for a in anomalies if a.id == anomaly_id.strip()]
    if not anomalies:
        return {
            "error": "unknown_anomaly",
            "anomaly_id": anomaly_id,
            "symbol": symbol,
        }
    return _compact_anomaly(anomalies[0])


async def related_news(market: MarketState, arguments: dict[str, Any]) -> dict[str, Any]:
    limit = _limit(arguments, "limit", default=8, cap=20)
    symbol = _symbol_arg(arguments)
    rows: list[dict[str, Any]] = []
    for anomaly in _all_anomalies(market):
        attribution = anomaly.attribution
        if symbol is not None and anomaly.symbol != symbol:
            continue
        if (
            attribution is None
            or attribution.status != "ok"
            or attribution.is_fallback
            or not attribution.items
        ):
            continue
        for item in attribution.items:
            rows.append(
                {
                    "anomaly_id": anomaly.id,
                    "symbol": anomaly.symbol,
                    "anomaly_time": anomaly.time,
                    "headline": item.headline,
                    "source": item.source,
                    "url": item.url,
                    "published_at": item.published_at,
                    "sentiment_label": item.sentiment_label,
                    "sentiment_score": item.sentiment_score,
                }
            )
    rows.sort(key=lambda r: r["published_at"] or r["anomaly_time"], reverse=True)
    return {
        "count": len(rows),
        "items": rows[:limit],
        "note": "News is time-associated context, not proof of causation.",
    }


TOOL_HANDLERS: dict[
    str, Callable[[MarketState, dict[str, Any]], Awaitable[dict[str, Any]]]
] = {
    "market_summary": market_summary,
    "list_symbols": list_symbols,
    "get_quote": get_quote,
    "list_anomalies": list_anomalies,
    "explain_anomaly": explain_anomaly,
    "related_news": related_news,
}


async def execute_tool(
    name: str, arguments: dict[str, Any], market: MarketState
) -> dict[str, Any]:
    handler = TOOL_HANDLERS.get(name)
    if handler is None:
        return {"error": "unknown_tool", "tool": name}
    if not isinstance(arguments, dict):
        arguments = {}
    try:
        return await handler(market, arguments)
    except Exception as exc:
        log.warning("tool %s failed (%s)", name, type(exc).__name__)
        return {"error": "tool_failed", "tool": name}
