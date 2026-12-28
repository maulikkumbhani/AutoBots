"""
THE FIX - Break & Retest Trendline Strategy Engine (Python / Backend)
Ports the exact 3-step Break & Retest algorithm for XAUUSD into the AutoBots backend:
  1. Zero-pierce, maximum-touch Resistance & Support trendlines (start pivot -> current bar)
  2. State Machine:
     - Criterion 1 (Break): Bar closes beyond trendline by ATR buffer
     - Criterion 2 (Retest): Price pulls back to touch the broken line within N bars
     - Criterion 3 (Confirm Entry): Bar closes back in breakout direction
  3. Exit & Risk Management:
     - Stop-Loss on opposing trendline / steeper swing
     - Take-Profit at nearest clustered Support/Resistance level (S&R)
     - Trailing stop & opposing trendline violation EXIT call
"""

from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime, timezone
import numpy as np
import pandas as pd


class TrendlineBreakRetestEngine:
    """Computes live trendlines, 3-step Break & Retest calls (BUY/SELL/EXIT), and chart overlays."""

    def __init__(
        self,
        pvt_left: int = 6,
        pvt_right: int = 4,
        max_cand: int = 6,
        max_span: int = 250,
        tol_atr: float = 0.12,
        need_slope: bool = True,
        brk_buf_atr: float = 0.05,
        max_wait_bars: int = 60,
        stop_buf_atr: float = 0.25,
        wiggle_atr: float = 0.10,
        sr_min_touch: int = 2,
        sr_lookback: int = 250,
        sr_tol_atr: float = 0.35,
        tp_buf_atr: float = 0.10,
        atr_period: int = 14,
    ):
        self.pvt_left = pvt_left
        self.pvt_right = pvt_right
        self.max_cand = max_cand
        self.max_span = max_span
        self.tol_atr = tol_atr
        self.need_slope = need_slope
        self.brk_buf_atr = brk_buf_atr
        self.max_wait_bars = max_wait_bars
        self.stop_buf_atr = stop_buf_atr
        self.wiggle_atr = wiggle_atr
        self.sr_min_touch = sr_min_touch
        self.sr_lookback = sr_lookback
        self.sr_tol_atr = sr_tol_atr
        self.tp_buf_atr = tp_buf_atr
        self.atr_period = atr_period

    @staticmethod
    def _compute_atr(df: pd.DataFrame, period: int = 14) -> np.ndarray:
        high = df["high"].astype(float).values
        low = df["low"].astype(float).values
        close = df["close"].astype(float).values
        n = len(close)
        tr = np.zeros(n, dtype=float)
        tr[0] = high[0] - low[0]
        for i in range(1, n):
            tr[i] = max(high[i] - low[i], abs(high[i] - close[i - 1]), abs(low[i] - close[i - 1]))
        atr = pd.Series(tr).rolling(window=period, min_periods=1).mean().values
        return atr

    def _pick_trendline(
        self,
        pivots: List[Tuple[int, float, str]],
        highs: np.ndarray,
        lows: np.ndarray,
        is_res: bool,
        tolerance: float,
    ) -> Optional[Dict[str, Any]]:
        n = len(pivots)
        if n < 2:
            return None

        b1, p1, _ = pivots[-1]
        lo = max(0, n - 1 - self.max_cand)
        best: Optional[Dict[str, Any]] = None
        best_touch = -1

        for k in range(n - 2, lo - 1, -1):
            b2, p2, t2 = pivots[k]
            span = b1 - b2
            if span <= 0 or span > self.max_span:
                continue

            slope = (p1 - p2) / float(span)
            if self.need_slope:
                if is_res and slope > 0.0:
                    continue
                if (not is_res) and slope < 0.0:
                    continue

            pierced = False
            touch = 0
            for bi in range(b2, b1 + 1):
                lv = p2 + slope * float(bi - b2)
                px = float(highs[bi]) if is_res else float(lows[bi])
                diff = (px - lv) if is_res else (lv - px)
                if diff > tolerance:
                    pierced = True
                    break
                if abs(px - lv) <= tolerance:
                    touch += 1

            if (not pierced) and touch > best_touch:
                best_touch = touch
                best = {
                    "start_bar": b2,
                    "start_price": float(p2),
                    "start_time": t2,
                    "end_anchor_bar": b1,
                    "end_anchor_price": float(p1),
                    "slope": float(slope),
                    "touches": int(touch),
                }

        return best

    def _find_sr_target(
        self,
        sr_levels: List[Tuple[int, float]],
        origin: float,
        above: bool,
        tolerance: float,
        cur_bar: int,
    ) -> Optional[float]:
        best: Optional[float] = None
        for idx_b, lv in sr_levels:
            if cur_bar - idx_b > self.sr_lookback:
                continue
            if above and lv <= origin:
                continue
            if (not above) and lv >= origin:
                continue
            if best is not None:
                if above and lv >= best:
                    continue
                if (not above) and lv <= best:
                    continue

            touches = sum(
                1 for j_b, j_lv in sr_levels
                if (cur_bar - j_b <= self.sr_lookback) and (abs(j_lv - lv) <= tolerance)
            )
            if touches >= self.sr_min_touch:
                best = lv
        return best

    def analyze(self, df: pd.DataFrame, current_price: Optional[float] = None) -> Dict[str, Any]:
        """Runs bar-by-bar Break & Retest analysis on OHLCV DataFrame and emits BUY / SELL / EXIT calls."""
        if df is None or df.empty or len(df) < 25:
            spot = float(current_price or 3570.0)
            return self._fallback_response(spot)

        df = df.copy().reset_index(drop=True)
        n = len(df)
        highs = df["high"].astype(float).values
        lows = df["low"].astype(float).values
        closes = df["close"].astype(float).values
        if "timestamp" in df.columns:
            times = [str(x) for x in df["timestamp"].values]
        else:
            now_utc = datetime.now(timezone.utc)
            times = [now_utc.isoformat() for _ in range(n)]

        atr_arr = self._compute_atr(df, self.atr_period)
        spot = float(current_price if current_price and current_price > 0 else closes[-1])

        ph_pivots: List[Tuple[int, float, str]] = []
        pl_pivots: List[Tuple[int, float, str]] = []
        sr_pool: List[Tuple[int, float]] = []

        active_res: Optional[Dict[str, Any]] = None
        active_sup: Optional[Dict[str, Any]] = None

        # State machine: 0=IDLE, 1=BROKEN_WAIT_RETEST, 2=RETESTED_WAIT_CONFIRM
        lu_state = 0
        lu_line: Optional[Dict[str, Any]] = None
        lu_brk_bar = -1
        lu_ret_bar = -1

        sd_state = 0
        sd_line: Optional[Dict[str, Any]] = None
        sd_brk_bar = -1
        sd_ret_bar = -1

        prev_above_res = False
        prev_below_sup = False

        # Position simulation for live management & EXIT detection
        pos_dir = 0  # 0=flat, 1=long, -1=short
        entry_px = 0.0
        entry_bar = -1
        stop_px = 0.0
        tp_px = 0.0
        opp_line: Optional[Dict[str, Any]] = None

        chart_markers: List[Dict[str, Any]] = []
        recent_events: List[Dict[str, Any]] = []

        last_signal_action = "WAIT"
        last_signal_reason = "Scanning market structure for clean trendline break & retest."
        exit_alert: Optional[str] = None

        start_i = self.pvt_left + self.pvt_right + 2
        for cur in range(start_i, n):
            atr = float(atr_arr[cur])
            if atr <= 0:
                atr = max(0.5, spot * 0.001)
            tol = atr * self.tol_atr
            brk_buf = atr * self.brk_buf_atr
            stop_buf = atr * self.stop_buf_atr
            wiggle_buf = atr * self.wiggle_atr
            tp_buf = atr * self.tp_buf_atr

            p_idx = cur - self.pvt_right
            if p_idx >= self.pvt_left and p_idx + self.pvt_right < n:
                p_h = float(highs[p_idx])
                is_ph = all(highs[p_idx - j] <= p_h for j in range(1, self.pvt_left + 1)) and all(
                    highs[p_idx + j] <= p_h for j in range(1, self.pvt_right + 1)
                )
                if is_ph:
                    ph_pivots.append((p_idx, p_h, times[p_idx]))
                    if len(ph_pivots) > 30:
                        ph_pivots.pop(0)
                    sr_pool.append((p_idx, p_h))
                    if len(sr_pool) > 60:
                        sr_pool.pop(0)
                    cand_res = self._pick_trendline(ph_pivots, highs, lows, True, tol)
                    if cand_res:
                        active_res = cand_res

                p_l = float(lows[p_idx])
                is_pl = all(lows[p_idx - j] >= p_l for j in range(1, self.pvt_left + 1)) and all(
                    lows[p_idx + j] >= p_l for j in range(1, self.pvt_right + 1)
                )
                if is_pl:
                    pl_pivots.append((p_idx, p_l, times[p_idx]))
                    if len(pl_pivots) > 30:
                        pl_pivots.pop(0)
                    sr_pool.append((p_idx, p_l))
                    if len(sr_pool) > 60:
                        sr_pool.pop(0)
                    cand_sup = self._pick_trendline(pl_pivots, highs, lows, False, tol)
                    if cand_sup:
                        active_sup = cand_sup

            res_val = (
                active_res["start_price"] + active_res["slope"] * float(cur - active_res["start_bar"])
                if active_res
                else None
            )
            sup_val = (
                active_sup["start_price"] + active_sup["slope"] * float(cur - active_sup["start_bar"])
                if active_sup
                else None
            )

            close_c = float(closes[cur])
            high_c = float(highs[cur])
            low_c = float(lows[cur])

            # Manage simulated position & detect EXIT signals
            if pos_dir != 0 and cur > entry_bar:
                opp_val = (
                    opp_line["start_price"] + opp_line["slope"] * float(cur - opp_line["start_bar"])
                    if opp_line
                    else None
                )
                closed_reason = None
                if pos_dir == 1:
                    if stop_px > 0 and low_c <= stop_px:
                        closed_reason = "TRAILING_SL_HIT"
                    elif tp_px > 0 and high_c >= tp_px:
                        closed_reason = "SR_TP_TARGET_HIT"
                    elif opp_val is not None and close_c < opp_val - wiggle_buf:
                        closed_reason = "SUPPORT_LINE_VIOLATION_EXIT"
                else:
                    if stop_px > 0 and high_c >= stop_px:
                        closed_reason = "TRAILING_SL_HIT"
                    elif tp_px > 0 and low_c <= tp_px:
                        closed_reason = "SR_TP_TARGET_HIT"
                    elif opp_val is not None and close_c > opp_val + wiggle_buf:
                        closed_reason = "RESISTANCE_LINE_VIOLATION_EXIT"

                if closed_reason:
                    exit_side = "EXIT_LONG" if pos_dir == 1 else "EXIT_SHORT"
                    chart_markers.append({
                        "time": times[cur],
                        "position": "aboveBar" if pos_dir == 1 else "belowBar",
                        "color": "#f59e0b",
                        "shape": "circle",
                        "text": f"EXIT ({closed_reason.split('_')[0]})",
                    })
                    recent_events.append({
                        "bar": cur,
                        "time": times[cur],
                        "type": exit_side,
                        "price": round(close_c, 2),
                        "reason": closed_reason,
                    })
                    if cur >= n - 3:
                        last_signal_action = exit_side
                        last_signal_reason = f"Close/Exit {('LONG' if pos_dir == 1 else 'SHORT')}: {closed_reason.replace('_', ' ')} @ ${close_c:.2f}"
                        exit_alert = last_signal_reason
                    pos_dir = 0
                    stop_px = 0.0
                    tp_px = 0.0
                    opp_line = None
                    entry_bar = -1
                else:
                    # Update trailing stop from opposing trendline & swing points
                    if opp_val is not None:
                        cand_sl = (opp_val - stop_buf) if pos_dir == 1 else (opp_val + stop_buf)
                        if pos_dir == 1 and cand_sl > stop_px and cand_sl < close_c:
                            stop_px = cand_sl
                        elif pos_dir == -1 and cand_sl < stop_px and cand_sl > close_c:
                            stop_px = cand_sl

            flat = (pos_dir == 0)

            # Criterion 1: Break
            above_res = (res_val is not None) and (close_c > res_val + brk_buf)
            below_sup = (sup_val is not None) and (close_c < sup_val - brk_buf)
            broke_up = above_res and (not prev_above_res)
            broke_dn = below_sup and (not prev_below_sup)
            prev_above_res = above_res
            prev_below_sup = below_sup

            if lu_state == 0 and broke_up and flat and active_res is not None:
                lu_state = 1
                lu_line = active_res
                lu_brk_bar = cur
                lu_ret_bar = -1
                chart_markers.append({
                    "time": times[cur],
                    "position": "belowBar",
                    "color": "#38bdf8",
                    "shape": "arrowUp",
                    "text": "BRK UP",
                })

            if sd_state == 0 and broke_dn and flat and active_sup is not None:
                sd_state = 1
                sd_line = active_sup
                sd_brk_bar = cur
                sd_ret_bar = -1
                chart_markers.append({
                    "time": times[cur],
                    "position": "aboveBar",
                    "color": "#fb7185",
                    "shape": "arrowDown",
                    "text": "BRK DN",
                })

            lu_val = (
                lu_line["start_price"] + lu_line["slope"] * float(cur - lu_line["start_bar"])
                if lu_line
                else None
            )
            sd_val = (
                sd_line["start_price"] + sd_line["slope"] * float(cur - sd_line["start_bar"])
                if sd_line
                else None
            )

            # Criterion 2: Retest
            if lu_state == 1 and lu_val is not None:
                if (cur - lu_brk_bar > self.max_wait_bars) or (close_c < lu_val - tol):
                    lu_state = 0
                elif cur > lu_brk_bar and low_c <= lu_val + tol:
                    lu_state = 2
                    lu_ret_bar = cur
                    chart_markers.append({
                        "time": times[cur],
                        "position": "belowBar",
                        "color": "#eab308",
                        "shape": "circle",
                        "text": "RETEST",
                    })

            if sd_state == 1 and sd_val is not None:
                if (cur - sd_brk_bar > self.max_wait_bars) or (close_c > sd_val + tol):
                    sd_state = 0
                elif cur > sd_brk_bar and high_c >= sd_val - tol:
                    sd_state = 2
                    sd_ret_bar = cur
                    chart_markers.append({
                        "time": times[cur],
                        "position": "aboveBar",
                        "color": "#eab308",
                        "shape": "circle",
                        "text": "RETEST",
                    })

            # Criterion 3: Confirmation Entry
            long_sig = False
            short_sig = False

            if lu_state == 2 and lu_val is not None:
                if close_c < lu_val - tol or (cur - lu_brk_bar > self.max_wait_bars):
                    lu_state = 0
                elif close_c > lu_val:
                    long_sig = True

            if sd_state == 2 and sd_val is not None:
                if close_c > sd_val + tol or (cur - sd_brk_bar > self.max_wait_bars):
                    sd_state = 0
                elif close_c < sd_val:
                    short_sig = True

            if long_sig and short_sig:
                if lu_brk_bar < sd_brk_bar:
                    long_sig = False
                else:
                    short_sig = False

            if (long_sig or short_sig) and flat:
                is_long = long_sig
                o_line = active_sup if is_long else active_res
                if o_line is None:
                    o_line = lu_line if is_long else sd_line
                if o_line is not None:
                    o_v = o_line["start_price"] + o_line["slope"] * float(cur - o_line["start_bar"])
                    raw_sl = (o_v - stop_buf) if is_long else (o_v + stop_buf)
                    if (is_long and raw_sl < close_c) or ((not is_long) and raw_sl > close_c):
                        sr_tgt = self._find_sr_target(sr_pool, close_c, is_long, atr * self.sr_tol_atr, cur)
                        if sr_tgt is not None:
                            tgt = (sr_tgt - tp_buf) if is_long else (sr_tgt + tp_buf)
                        else:
                            risk_dist = abs(close_c - raw_sl)
                            tgt = (close_c + risk_dist * 1.8) if is_long else (close_c - risk_dist * 1.8)

                        pos_dir = 1 if is_long else -1
                        entry_px = close_c
                        entry_bar = cur
                        stop_px = round(raw_sl, 2)
                        tp_px = round(tgt, 2)
                        opp_line = o_line

                        sig_name = "BUY" if is_long else "SELL"
                        chart_markers.append({
                            "time": times[cur],
                            "position": "belowBar" if is_long else "aboveBar",
                            "color": "#10b981" if is_long else "#ef4444",
                            "shape": "arrowUp" if is_long else "arrowDown",
                            "text": f"FIX {sig_name}",
                        })
                        recent_events.append({
                            "bar": cur,
                            "time": times[cur],
                            "type": sig_name,
                            "price": round(close_c, 2),
                            "sl": stop_px,
                            "tp": tp_px,
                            "reason": "3-Step Trendline Break & Retest Confirmed",
                        })
                        if cur >= n - 4:
                            last_signal_action = sig_name
                            last_signal_reason = (
                                f"CONFIRMED {sig_name}: Broke {'Resistance' if is_long else 'Support'} line, "
                                f"retested cleanly, and closed back in breakout direction @ ${close_c:.2f}"
                            )
                lu_state = 0
                sd_state = 0

        # Build live actionable call for the user right now
        last_atr = float(atr_arr[-1]) if len(atr_arr) > 0 else 2.0
        cur_idx = n - 1
        cur_res_val = (
            round(active_res["start_price"] + active_res["slope"] * float(cur_idx - active_res["start_bar"]), 2)
            if active_res
            else round(spot + last_atr * 1.5, 2)
        )
        cur_sup_val = (
            round(active_sup["start_price"] + active_sup["slope"] * float(cur_idx - active_sup["start_bar"]), 2)
            if active_sup
            else round(spot - last_atr * 1.5, 2)
        )

        # Determine final live call status
        if last_signal_action in ("BUY", "SELL", "EXIT_LONG", "EXIT_SHORT"):
            action_call = last_signal_action
            headline = last_signal_reason
        elif pos_dir != 0:
            action_call = "HOLD_LONG" if pos_dir == 1 else "HOLD_SHORT"
            headline = (
                f"Active {'LONG' if pos_dir == 1 else 'SHORT'} from ${entry_px:.2f} | "
                f"Trail SL: ${stop_px:.2f} | S&R TP: ${tp_px:.2f}"
            )
        elif lu_state == 2:
            action_call = "PREPARE_BUY"
            headline = f"Bullish Retest Touched @ ${cur_res_val:.2f} — Enter BUY if candle closes above trendline."
        elif sd_state == 2:
            action_call = "PREPARE_SELL"
            headline = f"Bearish Retest Touched @ ${cur_sup_val:.2f} — Enter SELL if candle closes below trendline."
        elif lu_state == 1:
            action_call = "WAIT_BUY_RETEST"
            lu_now = round(lu_line["start_price"] + lu_line["slope"] * float(cur_idx - lu_line["start_bar"]), 2) if lu_line else cur_res_val
            headline = f"Resistance Broken! Waiting for pullback retest near ${lu_now:.2f} before BUY."
        elif sd_state == 1:
            action_call = "WAIT_SELL_RETEST"
            sd_now = round(sd_line["start_price"] + sd_line["slope"] * float(cur_idx - sd_line["start_bar"]), 2) if sd_line else cur_sup_val
            headline = f"Support Broken! Waiting for pullback retest near ${sd_now:.2f} before SELL."
        else:
            # Proximity readiness
            dist_to_res = round(cur_res_val - spot, 2)
            dist_to_sup = round(spot - cur_sup_val, 2)
            if dist_to_res <= last_atr * 0.6:
                action_call = "WATCH_BREAK_UP"
                headline = f"Price approaching Resistance trendline (${cur_res_val:.2f}, {dist_to_res:+.2f} pts away). Watch for breakout close + retest."
            elif dist_to_sup <= last_atr * 0.6:
                action_call = "WATCH_BREAK_DOWN"
                headline = f"Price approaching Support trendline (${cur_sup_val:.2f}, {dist_to_sup:+.2f} pts below). Watch for breakdown close + retest."
            else:
                action_call = "SCANNING"
                headline = f"Inside Trendline Channel: Support ${cur_sup_val:.2f} — Resistance ${cur_res_val:.2f}. No premature entry."

        # Default SL/TP suggestion even when scanning or preparing
        if pos_dir != 0 and stop_px > 0 and tp_px > 0:
            sug_sl, sug_tp, sug_entry = stop_px, tp_px, round(entry_px, 2)
        elif action_call in ("SELL", "PREPARE_SELL", "WAIT_SELL_RETEST", "WATCH_BREAK_DOWN"):
            sug_entry = round(spot, 2)
            sug_sl = round(cur_res_val + last_atr * self.stop_buf_atr, 2)
            risk_d = max(1.0, abs(sug_sl - sug_entry))
            sug_tp = round(sug_entry - risk_d * 1.8, 2)
        else:
            sug_entry = round(spot, 2)
            sug_sl = round(cur_sup_val - last_atr * self.stop_buf_atr, 2)
            risk_d = max(1.0, abs(sug_entry - sug_sl))
            sug_tp = round(sug_entry + risk_d * 1.8, 2)

        rr_ratio = round(abs(sug_tp - sug_entry) / max(0.01, abs(sug_entry - sug_sl)), 2)

        # Build diagonal trendline series points for frontend Lightweight Charts rendering
        res_series_pts: List[Dict[str, Any]] = []
        if active_res:
            for bi in range(active_res["start_bar"], n):
                res_series_pts.append({
                    "time": times[bi],
                    "value": round(active_res["start_price"] + active_res["slope"] * float(bi - active_res["start_bar"]), 2),
                })

        sup_series_pts: List[Dict[str, Any]] = []
        if active_sup:
            for bi in range(active_sup["start_bar"], n):
                sup_series_pts.append({
                    "time": times[bi],
                    "value": round(active_sup["start_price"] + active_sup["slope"] * float(bi - active_sup["start_bar"]), 2),
                })

        broken_series_pts: List[Dict[str, Any]] = []
        brk_line = lu_line if lu_state > 0 else (sd_line if sd_state > 0 else None)
        if brk_line:
            for bi in range(brk_line["start_bar"], n):
                broken_series_pts.append({
                    "time": times[bi],
                    "value": round(brk_line["start_price"] + brk_line["slope"] * float(bi - brk_line["start_bar"]), 2),
                })

        return {
            "symbol": "XAUUSD",
            "strategy_id": "TRENDLINE_BRK_RET",
            "strategy_name": "THE FIX - Break & Retest Trendline",
            "current_price": round(spot, 2),
            "atr": round(last_atr, 2),
            "action_call": action_call,
            "headline": headline,
            "exit_alert": exit_alert,
            "recommended_side": "SELL" if "SELL" in action_call or "SHORT" in action_call or "DOWN" in action_call else "BUY",
            "entry_price": sug_entry,
            "stop_loss": sug_sl,
            "take_profit": sug_tp,
            "reward_risk_ratio": rr_ratio,
            "resistance_level": cur_res_val,
            "support_level": cur_sup_val,
            "resistance_touches": active_res["touches"] if active_res else 0,
            "support_touches": active_sup["touches"] if active_sup else 0,
            "state_machine": {
                "long_state": lu_state,  # 0=Idle, 1=Broken, 2=Retested
                "short_state": sd_state,
                "position_dir": pos_dir,
            },
            "trendlines": {
                "resistance": res_series_pts,
                "support": sup_series_pts,
                "broken": broken_series_pts,
            },
            "markers": chart_markers[-20:],
            "recent_events": list(reversed(recent_events[-8:])),
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    def _fallback_response(self, spot: float) -> Dict[str, Any]:
        return {
            "symbol": "XAUUSD",
            "strategy_id": "TRENDLINE_BRK_RET",
            "strategy_name": "THE FIX - Break & Retest Trendline",
            "current_price": round(spot, 2),
            "atr": 2.1,
            "action_call": "SCANNING",
            "headline": "Collecting minimum candles for trendline pivot & break-retest structure.",
            "exit_alert": None,
            "recommended_side": "BUY",
            "entry_price": round(spot, 2),
            "stop_loss": round(spot - 3.5, 2),
            "take_profit": round(spot + 6.0, 2),
            "reward_risk_ratio": 1.71,
            "resistance_level": round(spot + 2.8, 2),
            "support_level": round(spot - 2.8, 2),
            "resistance_touches": 0,
            "support_touches": 0,
            "state_machine": {"long_state": 0, "short_state": 0, "position_dir": 0},
            "trendlines": {"resistance": [], "support": [], "broken": []},
            "markers": [],
            "recent_events": [],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }


trendline_engine = TrendlineBreakRetestEngine()
