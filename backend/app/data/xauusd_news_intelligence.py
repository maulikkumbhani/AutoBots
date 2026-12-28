"""
XAUUSD (Gold) Real-Time News Sentiment & Market Stability Timeline Engine.
Combines live Gold/USD macro news headlines with global liquidity session windows
and live candle ATR stability ratios to pinpoint the most stable high-win-rate timelines.
"""

from datetime import datetime, timezone
from typing import Dict, Any, List, Optional
import xml.etree.ElementTree as ET
import logging
import httpx
import pytz
import pandas as pd

logger = logging.getLogger("AutoBot.XAUUSDNews")


BULLISH_GOLD_KEYWORDS = [
    "rate cut", "dovish", "inflation", "recession", "safe haven", "safe-haven",
    "geopolitical", "central bank buying", "gold surges", "gold rises", "gold rallies",
    "dollar falls", "weak dollar", "fed pause", "gold hits", "debt ceiling", "tariff",
    "conflict", "uncertainty", "easing", "gold climbs",
]

BEARISH_GOLD_KEYWORDS = [
    "rate hike", "hawkish", "strong dollar", "dollar rises", "dollar surges",
    "hotter inflation", "treasury yields rise", "yields surge", "gold falls",
    "gold drops", "gold slides", "gold tumbles", "ceasefire", "risk-on",
    "jobs beat", "stronger payrolls", "tightening",
]

HIGH_IMPACT_USD_KEYWORDS = [
    "fomc", "fed", "cpi", "nfp", "non-farm", "nonfarm", "powell", "ppi",
    "gdp", "interest rate", "pce", "jobless claims", "retail sales", "treasury",
]


class XauusdNewsIntelligence:
    """Fetches real Gold news, scores market impact, and computes optimal trading stability windows."""

    def __init__(self):
        self._cached_news: List[Dict[str, Any]] = []
        self._last_fetch_utc: Optional[datetime] = None
        self._cache_ttl_sec = 300  # 5 min cache to avoid spamming RSS endpoints

    def _classify_headline(self, title: str) -> Dict[str, Any]:
        t = title.lower()
        bull_hits = sum(1 for k in BULLISH_GOLD_KEYWORDS if k in t)
        bear_hits = sum(1 for k in BEARISH_GOLD_KEYWORDS if k in t)
        high_impact = any(k in t for k in HIGH_IMPACT_USD_KEYWORDS)

        if bull_hits > bear_hits:
            impact = "BULLISH_GOLD"
            score = min(95, 62 + bull_hits * 12)
        elif bear_hits > bull_hits:
            impact = "BEARISH_GOLD"
            score = min(95, 62 + bear_hits * 12)
        else:
            impact = "NEUTRAL"
            score = 50

        return {
            "impact": impact,
            "confidence": score,
            "is_high_impact": high_impact,
        }

    async def fetch_live_news(self) -> List[Dict[str, Any]]:
        """Pulls fresh Gold / XAUUSD macro headlines from public RSS feeds with fallback."""
        now_utc = datetime.now(timezone.utc)
        if (
            self._cached_news
            and self._last_fetch_utc
            and (now_utc - self._last_fetch_utc).total_seconds() < self._cache_ttl_sec
        ):
            return self._cached_news

        feeds = [
            ("Yahoo Gold Futures", "https://feeds.finance.yahoo.com/rss/2.0/headline?s=GC=F&region=US&lang=en-US"),
            ("Google News XAUUSD", "https://news.google.com/rss/search?q=XAUUSD+OR+gold+price+Fed+USD&hl=en-US&gl=US&ceid=US:en"),
        ]

        parsed_items: List[Dict[str, Any]] = []
        async with httpx.AsyncClient(timeout=4.5, follow_redirects=True) as client:
            for source_name, url in feeds:
                try:
                    resp = await client.get(url, headers={"User-Agent": "Mozilla/5.0"})
                    if resp.status_code != 200 or not resp.text:
                        continue
                    root = ET.fromstring(resp.text)
                    for item in root.findall(".//item")[:8]:
                        title = (item.findtext("title") or "").strip()
                        link = (item.findtext("link") or "").strip()
                        pub_date = (item.findtext("pubDate") or "").strip()
                        if not title:
                            continue
                        cls = self._classify_headline(title)
                        parsed_items.append({
                            "title": title,
                            "source": source_name,
                            "url": link,
                            "published_at": pub_date or now_utc.strftime("%a, %d %b %Y %H:%M GMT"),
                            "impact": cls["impact"],
                            "confidence": cls["confidence"],
                            "is_high_impact": cls["is_high_impact"],
                            "is_live": True,
                        })
                    if len(parsed_items) >= 6:
                        break
                except Exception as e:
                    logger.debug(f"News RSS fetch info ({source_name}): {e}")

        if not parsed_items:
            # Structured baseline macro calendar briefings when offline/rate-limited
            parsed_items = [
                {
                    "title": "XAU/USD COMEX Liquidity & Central Bank Reserve Flows Remain Primary Trend Drivers",
                    "source": "Macro Desk Feed",
                    "url": "",
                    "published_at": now_utc.strftime("%a, %d %b %Y %H:%M GMT"),
                    "impact": "BULLISH_GOLD",
                    "confidence": 68,
                    "is_high_impact": False,
                    "is_live": False,
                },
                {
                    "title": "Watch US Treasury Yields & USD DXY Reaction During 18:00-21:30 IST NY Data Window",
                    "source": "Economic Calendar",
                    "url": "",
                    "published_at": now_utc.strftime("%a, %d %b %Y %H:%M GMT"),
                    "impact": "NEUTRAL",
                    "confidence": 75,
                    "is_high_impact": True,
                    "is_live": False,
                },
                {
                    "title": "Asian & Post-NY Gold Sessions Show Tighter Spreads and Cleaner Mean-Reversion Stability",
                    "source": "Session Analytics",
                    "url": "",
                    "published_at": now_utc.strftime("%a, %d %b %Y %H:%M GMT"),
                    "impact": "NEUTRAL",
                    "confidence": 82,
                    "is_high_impact": False,
                    "is_live": False,
                },
            ]

        self._cached_news = parsed_items[:10]
        self._last_fetch_utc = now_utc
        return self._cached_news

    def evaluate_stability_timeline(
        self,
        df: Optional[pd.DataFrame],
        news_items: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        """
        Evaluates current session window, candle ATR stability ratio, and news risk
        to determine the most stable timeline for high win-rate XAUUSD trades.
        """
        now_utc = datetime.now(timezone.utc)
        ist_tz = pytz.timezone("Asia/Kolkata")
        now_ist = now_utc.astimezone(ist_tz)
        ist_mins = now_ist.hour * 60 + now_ist.minute
        weekday = now_ist.weekday()  # 0=Mon..4=Fri, 5=Sat, 6=Sun

        # 1. Measure live volatility stability from candle ATR ratio
        atr_ratio = 1.0
        cur_atr = 2.0
        if df is not None and not df.empty and len(df) >= 20:
            tr = (df["high"].astype(float) - df["low"].astype(float)).values
            cur_atr = float(tr[-5:].mean())
            base_atr = float(tr[-30:].mean()) if len(tr) >= 30 else float(tr.mean())
            if base_atr > 0:
                atr_ratio = cur_atr / base_atr

        # 2. Define Gold global liquidity timeline windows (in IST)
        sessions = [
            {
                "id": "ASIAN_STABLE",
                "name": "Asian Range & Liquidity Accumulation",
                "window_ist": "06:30 - 12:30 IST",
                "start_m": 6 * 60 + 30,
                "end_m": 12 * 60 + 30,
                "base_stability": 88,
                "win_profile": "High Win-Rate Scalping & Micro-Burst (+$0.50-$1.50)",
                "recommended_strategies": ["MICRO_BURST", "BOLLINGER_REV", "GAP_FVG"],
                "risk_note": "Low spike risk. Respects support/resistance & Bollinger bands cleanly.",
            },
            {
                "id": "LONDON_BREAKOUT",
                "name": "London Open Trendline Breakout",
                "window_ist": "12:30 - 17:30 IST",
                "start_m": 12 * 60 + 30,
                "end_m": 17 * 60 + 30,
                "base_stability": 81,
                "win_profile": "Best Trendline Break & Retest Directional Follow-Through",
                "recommended_strategies": ["TRENDLINE_BRK_RET", "GAP_FVG", "ORDER_BLOCK"],
                "risk_note": "Clean directional structure. Wait for Break -> Retest confirmation.",
            },
            {
                "id": "NY_NEWS_SPIKE",
                "name": "London-NY Overlap & US Macro Data (CPI/NFP/Claims)",
                "window_ist": "17:30 - 21:00 IST",
                "start_m": 17 * 60 + 30,
                "end_m": 21 * 60,
                "base_stability": 44,
                "win_profile": "CAUTION: High News Whipsaw Risk — Half Lot Size / Strict SL",
                "recommended_strategies": ["TRENDLINE_BRK_RET", "CONSENSUS_ML"],
                "risk_note": "USD releases cause rapid 10-25 pt wicks. Avoid blind scalps right at announcements.",
            },
            {
                "id": "POST_NY_STABLE",
                "name": "Post-NY Settled Trend & Evening Continuation",
                "window_ist": "21:00 - 01:30 IST",
                "start_m": 21 * 60,
                "end_m": 25 * 60 + 30,
                "base_stability": 84,
                "win_profile": "Stable Post-News Flow & High-Conviction Retests",
                "recommended_strategies": ["TRENDLINE_BRK_RET", "SCALPER_EMA", "GAP_FVG"],
                "risk_note": "Major US news priced in. Smooth follow-through with predictable stops.",
            },
        ]

        # Normalize post-midnight IST for evening session match
        eval_mins = ist_mins + (24 * 60 if ist_mins < 90 else 0)
        active_session = sessions[0]
        for s in sessions:
            if s["start_m"] <= eval_mins < s["end_m"]:
                active_session = s
                break

        # Weekend check (Sat, or Sun before 04:30 UTC / ~10:00 IST, or Sun night Forex reopen)
        is_weekend_closed = (weekday == 5) or (weekday == 6 and ist_mins < 23 * 60)

        # 3. Combine session base + ATR spike penalty + High-impact news count -> Final Stability Score
        high_impact_count = sum(1 for n in news_items if n.get("is_high_impact"))
        bull_news = sum(1 for n in news_items if n.get("impact") == "BULLISH_GOLD")
        bear_news = sum(1 for n in news_items if n.get("impact") == "BEARISH_GOLD")

        atr_penalty = max(0.0, (atr_ratio - 1.25) * 28.0)
        news_penalty = min(18.0, high_impact_count * 4.5)
        stability_score = int(max(15, min(98, round(active_session["base_stability"] - atr_penalty - news_penalty))))

        if is_weekend_closed:
            regime = "MARKET_CLOSED_WEEKEND"
            mt5_automation_advice = "STANDBY: Global XAUUSD closed until Monday morning open."
            can_auto_trade = False
        elif stability_score >= 75:
            regime = "OPTIMAL_STABLE"
            mt5_automation_advice = "GO FULL AUTO: Stable liquidity structure — Trendline Break & Retest + Micro-Scalp optimal."
            can_auto_trade = True
        elif stability_score >= 55:
            regime = "TRENDING_MODERATE"
            mt5_automation_advice = "SELECTIVE AUTO: Trade confirmed Trendline Retests & Consensus signals with normal SL."
            can_auto_trade = True
        else:
            regime = "HIGH_NEWS_VOLATILITY"
            mt5_automation_advice = "DEFENSIVE / REDUCE LOTS: Elevated news or ATR spike risk — wait for post-spike retest."
            can_auto_trade = False

        if bull_news > bear_news:
            macro_bias = "BULLISH_GOLD"
        elif bear_news > bull_news:
            macro_bias = "BEARISH_GOLD"
        else:
            macro_bias = "BALANCED_NEUTRAL"

        # Mark each timeline window with active status
        timeline_windows = []
        for s in sessions:
            is_current = (s["id"] == active_session["id"]) and (not is_weekend_closed)
            timeline_windows.append({
                "id": s["id"],
                "name": s["name"],
                "window_ist": s["window_ist"],
                "stability_score": s["base_stability"],
                "is_current": is_current,
                "is_optimal": s["base_stability"] >= 80,
                "win_profile": s["win_profile"],
                "recommended_strategies": s["recommended_strategies"],
                "risk_note": s["risk_note"],
            })

        return {
            "symbol": "XAUUSD",
            "current_time_ist": now_ist.strftime("%d %b %Y, %I:%M %p IST"),
            "current_time_utc": now_utc.strftime("%H:%M UTC"),
            "stability_score": stability_score,
            "stability_regime": regime,
            "macro_news_bias": macro_bias,
            "atr_volatility_ratio": round(atr_ratio, 2),
            "current_atr_points": round(cur_atr, 2),
            "high_impact_news_count": high_impact_count,
            "can_auto_trade": can_auto_trade,
            "mt5_automation_advice": mt5_automation_advice,
            "active_window": {
                "id": active_session["id"],
                "name": active_session["name"],
                "window_ist": active_session["window_ist"],
                "win_profile": active_session["win_profile"],
                "risk_note": active_session["risk_note"],
            },
            "best_stable_windows_ist": [
                "06:30 - 12:30 IST (Asian Range Scalp Stability: 88/100)",
                "21:00 - 01:30 IST (Post-NY Settled Trend: 84/100)",
                "12:30 - 17:30 IST (London Trendline Breakout: 81/100)",
            ],
            "avoid_window_ist": "17:30 - 21:00 IST (US CPI/NFP/Claims Volatility Window)",
            "timeline_windows": timeline_windows,
            "news": news_items,
        }


xauusd_news_engine = XauusdNewsIntelligence()
