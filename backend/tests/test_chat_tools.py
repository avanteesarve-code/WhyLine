"""Tests for WhyLine chat/tool endpoints and tool execution."""

from __future__ import annotations

from fastapi.testclient import TestClient

import chat
import tools
from config import Settings
from main import create_app
from models import Candle


START = 1_700_000_000


def make_app():
    settings = Settings(symbols=("BTCUSDT", "ETHUSDT"), iforest_min_buffer=10**9)
    return create_app(settings, connect_binance=False)


def seed(market):
    candles = [
        Candle(time=START + 60 * i, open=100, high=101, low=99, close=100 + i * 0.1, volume=10)
        for i in range(70)
    ]
    market.seed("BTCUSDT", candles, [])


def test_tool_catalog():
    with TestClient(make_app()) as client:
        body = client.get("/api/tools").json()
    names = {t["function"]["name"] for t in body["tools"]}
    assert "market_summary" in names
    assert "explain_anomaly" in names
    assert "system_prompt" in body


def test_tool_quote_and_unknown():
    app = make_app()
    seed(app.state.market)
    with TestClient(app) as client:
        quote = client.post("/api/tools/get_quote", json={"symbol": "BTC"}).json()
        missing = client.post("/api/tools/get_quote", json={"symbol": "NOPEUSDT"}).json()
    assert quote["symbol"] == "BTCUSDT"
    assert quote["price"] > 0
    assert missing["error"] == "unknown_symbol"


def test_chat_requires_groq_key():
    app = make_app()
    with TestClient(app) as client:
        resp = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hi"}]})
    assert resp.status_code == 503


def test_chat_success(monkeypatch):
    app = make_app()

    async def fake_reply(messages, market, settings):
        assert messages[-1].content == "hello"
        return "BTC looks calm."

    monkeypatch.setattr(chat, "reply", fake_reply)
    with TestClient(app) as client:
        resp = client.post("/api/chat", json={"messages": [{"role": "user", "content": "hello"}]})
    assert resp.status_code == 200
    assert resp.json()["reply"] == "BTC looks calm."
