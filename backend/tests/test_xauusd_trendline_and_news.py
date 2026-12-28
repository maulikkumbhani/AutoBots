from datetime import datetime, timedelta, timezone
import numpy as np
import pandas as pd
from fastapi.testclient import TestClient

from app.main import app
from app.prediction.trendline_break_retest import TrendlineBreakRetestEngine
from app.data.xauusd_news_intelligence import XauusdNewsIntelligence


def _sample_xauusd_df(n: int = 120) -> pd.DataFrame:
    base = datetime(2026, 11, 20, 6, 0, tzinfo=timezone.utc)
    rows = []
    price = 3550.0
    for i in range(n):
        wave = np.sin(i * 0.35) * 4.5 + (i * 0.12)
        o = price + wave * 0.3
        c = o + np.cos(i * 0.4) * 2.2
        h = max(o, c) + 1.4
        l = min(o, c) - 1.3
        rows.append({
            "timestamp": (base + timedelta(minutes=15 * i)).isoformat(),
            "open": round(o, 2),
            "high": round(h, 2),
            "low": round(l, 2),
            "close": round(c, 2),
            "volume": 250.0,
        })
        price = c
    return pd.DataFrame(rows)


def test_trendline_engine_analysis():
    df = _sample_xauusd_df(120)
    engine = TrendlineBreakRetestEngine()
    res = engine.analyze(df, current_price=float(df["close"].iloc[-1]))

    assert res["strategy_id"] == "TRENDLINE_BRK_RET"
    assert res["action_call"] in {
        "BUY",
        "SELL",
        "EXIT_LONG",
        "EXIT_SHORT",
        "HOLD_LONG",
        "HOLD_SHORT",
        "PREPARE_BUY",
        "PREPARE_SELL",
        "WAIT_BUY_RETEST",
        "WAIT_SELL_RETEST",
        "WATCH_BREAK_UP",
        "WATCH_BREAK_DOWN",
        "SCANNING",
    }
    assert res["stop_loss"] > 0
    assert res["take_profit"] > 0
    assert isinstance(res["trendlines"]["resistance"], list)
    assert isinstance(res["trendlines"]["support"], list)
    assert "long_state" in res["state_machine"]


def test_news_stability_timeline_evaluation():
    df = _sample_xauusd_df(80)
    news_engine = XauusdNewsIntelligence()
    sample_news = [
        {"title": "Gold prices surge as US CPI cools", "impact": "BULLISH_GOLD", "is_high_impact": True},
        {"title": "Safe-haven demand steady ahead of Fed minutes", "impact": "BULLISH_GOLD", "is_high_impact": False},
    ]
    report = news_engine.evaluate_stability_timeline(df, sample_news)

    assert 0 <= report["stability_score"] <= 100
    assert report["stability_regime"] in {"OPTIMAL_STABLE", "MODERATE_CHOP", "HIGH_VOLATILITY_CAUTION"}
    assert report["macro_news_bias"] == "BULLISH_GOLD"
    assert len(report["timeline_windows"]) == 4
    assert report["active_window"]["window_ist"]
    assert "IST" in report["avoid_window_ist"]


def test_mt5_routes_trendline_news_and_win_loss_filter():
    client = TestClient(app)

    res_tl = client.get("/api/v1/mt5/bridge/trendline-analysis?symbol=XAUUSD&timeframe=15m")
    assert res_tl.status_code == 200
    body_tl = res_tl.json()
    assert body_tl["strategy_id"] == "TRENDLINE_BRK_RET"

    res_news = client.get("/api/v1/mt5/bridge/news-stability?symbol=XAUUSD&timeframe=15m")
    assert res_news.status_code == 200
    assert "timeline_windows" in res_news.json()

    res_win = client.get("/api/v1/mt5/bridge/trades?outcome=win")
    assert res_win.status_code == 200
    win_data = res_win.json()
    assert all(t["pnl"] > 0 for t in win_data["trades"])
    assert "avg_win" in win_data and "best_strategy" in win_data

    res_loss = client.get("/api/v1/mt5/bridge/trades?outcome=loss")
    assert res_loss.status_code == 200
    assert all(t["pnl"] < 0 for t in res_loss.json()["trades"])

    res_toggle = client.post("/api/v1/mt5/bridge/trendline-auto-execute", json={"toggle_auto": True})
    assert res_toggle.status_code == 200
    assert res_toggle.json()["auto_trade_trendline"] is True
