# indie:lang_version = 5
# ==============================================================================
# THE FIX - BREAK & RETEST  --  Exness Custom Chart Indicator (Indie v5)
#
# Full conversion of FIX_BreakAndRetest_Strategy (Pine / MQL5 EA) into
# Charting.com Indie v5 for Exness Web Terminal charts.
#
# Works on ALL timeframes (1m, 5m, 15m, 1h, 4h, 1D, 1W, 1M) & All Candles:
#   - Auto-draws zero-pierce, maximum-touch Resistance & Support trendlines
#     from exact pivot start (top/bottom) to current bar + right ray projection
#   - Optionally preserves completed historical trendlines (start -> break/end)
#   - Optional Higher-Timeframe (4h / 1D / 1W / 1M) macro structure & levels
#   - 3-Step Break & Retest Signal Engine:
#       1. Close beyond trendline by ATR buffer          (Break)
#       2. Return & touch the same broken trendline      (Retest)
#       3. Confirmation close back in break direction    (Entry)
#   - Live Trailing Stop-Loss, Clustered S&R Take-Profit & Opposing-Line Exit
# ==============================================================================

from math import nan, isnan
from indie import (
    indicator,
    param,
    plot,
    color,
    line_style,
    MainContext,
    Optional,
)
from indie.algorithms import Atr
from indie.drawings import (
    LineSegment,
    AbsolutePosition,
    LabelAbs,
)


# ------------------------------------------------------------------------------
# Higher-Timeframe Bucket Helper (Works on ALL Exness Timeframes natively)
# ------------------------------------------------------------------------------
def _htf_bucket_seconds(chart_sec: float, htf_tf: str) -> float:
    if htf_tf == '15m':
        return 900.0 if chart_sec < 900.0 else chart_sec * 4.0
    if htf_tf == '1h':
        return 3600.0 if chart_sec < 3600.0 else chart_sec * 4.0
    if htf_tf == '4h':
        return 14400.0 if chart_sec < 14400.0 else chart_sec * 4.0
    if htf_tf == '1D':
        return 86400.0 if chart_sec < 86400.0 else chart_sec * 5.0
    if htf_tf == '1W':
        return 604800.0 if chart_sec < 604800.0 else chart_sec * 4.0
    if htf_tf == '1M':
        return 2592000.0 if chart_sec < 2592000.0 else chart_sec * 3.0

    # 'AUTO' mode scales relative to current chart candle duration
    if chart_sec <= 900.0:
        return 14400.0       # 1m / 5m / 15m -> 4H structure
    if chart_sec < 86400.0:
        return 86400.0       # 30m / 1h / 4h -> Daily structure
    if chart_sec < 604800.0:
        return 604800.0      # Daily -> Weekly structure
    return 2592000.0         # Weekly / Monthly -> Monthly / Multi-Month structure


# ------------------------------------------------------------------------------
# Main Indicator
# ------------------------------------------------------------------------------
@indicator('THE FIX - Break & Retest (MTF)', overlay_main_pane=True)
# 1 - Top-down analysis
@param.bool('use_htf', default=False, title='Filter Entries by Higher-Timeframe Structure')
@param.str('htf_tf', default='AUTO', options=['AUTO', '15m', '1h', '4h', '1D', '1W', '1M'], title='Higher Timeframe')
@param.int('htf_pivot', default=5, min=2, max=20, title='HTF Pivot Strength')
@param.bool('show_htf_lines', default=True, title='Show HTF Macro Resistance & Support Levels')
# 2 - Trend lines
@param.int('pvt_left', default=8, min=2, max=50, title='Pivot Left Bars')
@param.int('pvt_right', default=5, min=1, max=30, title='Pivot Right Bars')
@param.int('max_cand', default=5, min=1, max=20, title='Older Anchors to Test')
@param.int('max_span', default=250, min=10, max=500, title='Max Bars Between Anchors')
@param.float('tol_atr', default=0.10, min=0.01, max=2.0, title='Touch / Pierce Tolerance (x ATR)')
@param.bool('need_slope', default=True, title='Resistance Must Descend, Support Must Ascend')
@param.int('pivot_mem', default=30, min=5, max=80, title='Pivots Kept in Memory')
@param.bool('draw_lines', default=True, title='Draw Active Trendlines (Start to End + Ray)')
@param.bool('show_past_lines', default=True, title='Keep Past Trendlines Visible (Start to End)')
@param.int('max_past_lines', default=12, min=0, max=40, title='Max Past Trendlines Kept')
@param.bool('show_tl_trace', default=False, title='Plot Bar-by-Bar Trendline Numeric Trace')
# 3 - Entry criteria
@param.float('brk_buf_atr', default=0.05, min=0.0, max=2.0, title='Break Buffer (x ATR)')
@param.int('max_wait_bars', default=60, min=5, max=250, title='Max Bars to Wait for Retest')
@param.bool('extra_confirm', default=False, title='Require Separate Confirmation Candle')
@param.bool('allow_long', default=True, title='Show Long Entries')
@param.bool('allow_short', default=True, title='Show Short Entries')
# 4 - Risk & exit management
@param.float('stop_buf_atr', default=0.25, min=0.05, max=3.0, title='Stop Buffer Beyond Line (x ATR)')
@param.bool('use_steeper', default=True, title='Use Steeper Swing to Cut Risk')
@param.str('exit_mode', default='EITHER', options=['LINE', 'TP', 'EITHER'], title='Exit Style')
@param.str('trail_mode', default='BOTH', options=['SWING', 'LINE', 'BOTH', 'NONE'], title='Trail Stop With')
@param.float('wiggle_atr', default=0.10, min=0.0, max=2.0, title='Wiggle Room on Line Break (x ATR)')
@param.int('sr_min_touch', default=3, min=2, max=10, title='Min Touch Points for S&R Level')
@param.int('sr_lookback', default=300, min=50, max=500, title='S&R Lookback (Bars)')
@param.float('sr_tol_atr', default=0.30, min=0.05, max=2.0, title='S&R Clustering Tolerance (x ATR)')
@param.float('tp_buf_atr', default=0.10, min=0.0, max=2.0, title='TP Buffer Inside Level (x ATR)')
@param.float('min_rr', default=0.0, min=0.0, max=10.0, title='Min Reward:Risk Filter (0 = Off)')
@param.int('atr_period', default=14, min=2, max=100, title='ATR Period')
# Plots (exact order matches return tuple of calc())
@plot.line('res_trace', title='Resistance Line Trace', color=color.RED(alpha=0.55), line_style=line_style.SOLID, line_width=1)
@plot.line('sup_trace', title='Support Line Trace', color=color.GREEN(alpha=0.55), line_style=line_style.SOLID, line_width=1)
@plot.line('htf_res', title='HTF Macro Resistance', color=color.ORANGE(alpha=0.65), line_style=line_style.DASHED, line_width=1)
@plot.line('htf_sup', title='HTF Macro Support', color=color.AQUA(alpha=0.65), line_style=line_style.DASHED, line_width=1)
@plot.line('sl_line', title='Trailing Stop Loss', color=color.RED(alpha=0.90), line_style=line_style.DOTTED, line_width=2)
@plot.line('tp_line', title='S&R Take-Profit Target', color=color.TEAL(alpha=0.90), line_style=line_style.DOTTED, line_width=2)
@plot.marker(style=plot.marker_style.LABEL, title='Long Entry', size=4, text='BUY', position=plot.marker_position.BELOW, color=color.GREEN)
@plot.marker(style=plot.marker_style.LABEL, title='Short Entry', size=4, text='SELL', position=plot.marker_position.ABOVE, color=color.RED)
@plot.marker(style=plot.marker_style.CIRCLE, title='Retest Touch', size=4, position=plot.marker_position.CENTER, color=color.YELLOW)
@plot.marker(style=plot.marker_style.CROSS, title='Trade Exit', size=5, position=plot.marker_position.ABOVE, color=color.ORANGE)
class Main(MainContext):
    def __init__(
        self,
        use_htf: bool,
        htf_tf: str,
        htf_pivot: int,
        show_htf_lines: bool,
        pvt_left: int,
        pvt_right: int,
        max_cand: int,
        max_span: int,
        tol_atr: float,
        need_slope: bool,
        pivot_mem: int,
        draw_lines: bool,
        show_past_lines: bool,
        max_past_lines: int,
        show_tl_trace: bool,
        brk_buf_atr: float,
        max_wait_bars: int,
        extra_confirm: bool,
        allow_long: bool,
        allow_short: bool,
        stop_buf_atr: float,
        use_steeper: bool,
        exit_mode: str,
        trail_mode: str,
        wiggle_atr: float,
        sr_min_touch: int,
        sr_lookback: int,
        sr_tol_atr: float,
        tp_buf_atr: float,
        min_rr: float,
        atr_period: int,
    ):
        # Store config parameters
        self._use_htf = use_htf
        self._htf_tf = htf_tf
        self._htf_pivot = htf_pivot
        self._show_htf_lines = show_htf_lines
        self._pvt_left = pvt_left
        self._pvt_right = pvt_right
        self._max_cand = max_cand
        self._max_span = max_span
        self._tol_atr = tol_atr
        self._need_slope = need_slope
        self._pivot_mem = pivot_mem
        self._draw_lines = draw_lines
        self._show_past_lines = show_past_lines
        self._max_past_lines = max_past_lines
        self._show_tl_trace = show_tl_trace
        self._brk_buf_atr = brk_buf_atr
        self._max_wait_bars = max_wait_bars
        self._extra_confirm = extra_confirm
        self._allow_long = allow_long
        self._allow_short = allow_short
        self._stop_buf_atr = stop_buf_atr
        self._use_steeper = use_steeper
        self._exit_mode = exit_mode
        self._trail_mode = trail_mode
        self._wiggle_atr = wiggle_atr
        self._sr_min_touch = sr_min_touch
        self._sr_lookback = sr_lookback
        self._sr_tol_atr = sr_tol_atr
        self._tp_buf_atr = tp_buf_atr
        self._min_rr = min_rr
        self._atr_period = atr_period

        # Expand lookback buffers for full span + S&R + pivot windows
        req_bars = 600
        self.high.request_size(req_bars)
        self.low.request_size(req_bars)
        self.close.request_size(req_bars)
        self.time.request_size(req_bars)

        # Higher-timeframe self-aggregating state (zero external timeframe requests)
        self._cur_htf_bucket: int = -1
        self._cur_htf_hi: float = nan
        self._cur_htf_lo: float = nan
        self._htf_highs: list[float] = []
        self._htf_lows: list[float] = []
        self._hph1: float = nan
        self._hph2: float = nan
        self._hpl1: float = nan
        self._hpl2: float = nan
        self._htf_dir_val: float = 0.0

        # Bar-close gating so live ticks never duplicate pivots or state transitions
        self._last_bar_idx: int = -1

        # Pivot memory: price, absolute bar index, epoch timestamp (float)
        self._ph_p: list[float] = []
        self._ph_b: list[int] = []
        self._ph_t: list[float] = []

        self._pl_p: list[float] = []
        self._pl_b: list[int] = []
        self._pl_t: list[float] = []

        self._sr_p: list[float] = []
        self._sr_b: list[int] = []

        # Active trendlines
        self._res_ok: bool = False
        self._res_p: float = 0.0
        self._res_b: int = -1
        self._res_t: float = nan
        self._res_slope: float = 0.0

        self._sup_ok: bool = False
        self._sup_p: float = 0.0
        self._sup_b: int = -1
        self._sup_t: float = nan
        self._sup_slope: float = 0.0

        # Break & retest state machines (0 = idle, 1 = broken waiting retest, 2 = retested waiting confirm)
        self._lu_state: int = 0
        self._lu_ok: bool = False
        self._lu_p: float = 0.0
        self._lu_b: int = -1
        self._lu_t: float = nan
        self._lu_slope: float = 0.0
        self._lu_brk: int = -1
        self._lu_ret: int = -1

        self._sd_state: int = 0
        self._sd_ok: bool = False
        self._sd_p: float = 0.0
        self._sd_b: int = -1
        self._sd_t: float = nan
        self._sd_slope: float = 0.0
        self._sd_brk: int = -1
        self._sd_ret: int = -1

        self._prev_above_res: bool = False
        self._prev_below_sup: bool = False

        # Simulated position / risk management state
        self._pos_dir: int = 0  # 0 = flat, 1 = long, -1 = short
        self._stop_px: float = nan
        self._tp_px: float = nan
        self._entry_bar: int = -1
        self._opp_ok: bool = False
        self._opp_p: float = 0.0
        self._opp_b: int = -1
        self._opp_slope: float = 0.0

        # Chart drawing handles
        self._res_draw: Optional[LineSegment] = None
        self._sup_draw: Optional[LineSegment] = None
        self._brk_draw: Optional[LineSegment] = None
        self._res_label: Optional[LabelAbs] = None
        self._sup_label: Optional[LabelAbs] = None
        self._past_draws: list[LineSegment] = []

        # Per-bar marker flags (sticky across live ticks of same bar_index)
        self._bar_long_px: float = nan
        self._bar_short_px: float = nan
        self._bar_retest_px: float = nan
        self._bar_exit_px: float = nan

    # --------------------------------------------------------------------------
    # Helper methods
    # --------------------------------------------------------------------------
    def _line_val(self, ok: bool, p: float, b: int, slope: float, at_bar: int) -> float:
        if not ok:
            return nan
        return p + slope * float(at_bar - b)

    def _is_pivot_high(self, shift: int) -> tuple[bool, float]:
        if shift + self._pvt_left >= 590 or shift - self._pvt_right < 0:
            return False, 0.0
        if self.bar_index < shift + self._pvt_left:
            return False, 0.0
        p = self.high[shift]
        if isnan(p):
            return False, 0.0
        for i in range(1, self._pvt_left + 1):
            v_l = self.high[shift + i]
            if isnan(v_l) or v_l > p:
                return False, 0.0
        for i in range(1, self._pvt_right + 1):
            v_r = self.high[shift - i]
            if isnan(v_r) or v_r > p:
                return False, 0.0
        return True, p

    def _is_pivot_low(self, shift: int) -> tuple[bool, float]:
        if shift + self._pvt_left >= 590 or shift - self._pvt_right < 0:
            return False, 0.0
        if self.bar_index < shift + self._pvt_left:
            return False, 0.0
        p = self.low[shift]
        if isnan(p):
            return False, 0.0
        for i in range(1, self._pvt_left + 1):
            v_l = self.low[shift + i]
            if isnan(v_l) or v_l < p:
                return False, 0.0
        for i in range(1, self._pvt_right + 1):
            v_r = self.low[shift - i]
            if isnan(v_r) or v_r < p:
                return False, 0.0
        return True, p

    def _push_pivot(self, pa: list[float], ba: list[int], ta: list[float], price: float, bar_idx: int, ts: float, cap: int) -> None:
        pa.append(price)
        ba.append(bar_idx)
        ta.append(ts)
        while len(pa) > cap:
            pa.pop(0)
            ba.pop(0)
            ta.pop(0)

    def _push_sr(self, price: float, bar_idx: int, cap: int) -> None:
        self._sr_p.append(price)
        self._sr_b.append(bar_idx)
        while len(self._sr_p) > cap:
            self._sr_p.pop(0)
            self._sr_b.pop(0)

    def _pick_trendline(
        self,
        pa: list[float],
        ba: list[int],
        ta: list[float],
        is_res: bool,
        tolerance: float,
    ) -> tuple[bool, float, int, float, float, int]:
        n = len(pa)
        if n < 2:
            return False, 0.0, -1, nan, 0.0, -1

        p1 = pa[n - 1]
        b1 = ba[n - 1]
        lo = max(0, n - 1 - self._max_cand)

        best_ok = False
        best_p = 0.0
        best_b = -1
        best_t = nan
        best_slope = 0.0
        best_touch = -1

        for k in range(n - 2, lo - 1, -1):
            p2 = pa[k]
            b2 = ba[k]
            t2 = ta[k]
            span = b1 - b2
            if span <= 0 or span > self._max_span:
                continue

            sl = (p1 - p2) / float(span)
            slope_ok = (not self._need_slope) or (sl <= 0.0 if is_res else sl >= 0.0)
            if not slope_ok:
                continue

            pierced = False
            touch = 0

            for bi in range(b2, b1 + 1):
                off = self.bar_index - bi
                if off < 0 or off >= 590 or bi < 0:
                    continue
                lv = p2 + sl * float(bi - b2)
                px = self.high[off] if is_res else self.low[off]
                if isnan(px):
                    continue
                d = (px - lv) if is_res else (lv - px)

                if d > tolerance:
                    pierced = True
                    break
                if abs(px - lv) <= tolerance:
                    touch += 1

            if (not pierced) and (touch > best_touch):
                best_touch = touch
                best_p = p2
                best_b = b2
                best_t = t2
                best_slope = sl
                best_ok = True

        return best_ok, best_p, best_b, best_t, best_slope, best_touch

    def _find_sr(self, origin: float, above: bool, tolerance: float, cur_bar: int) -> tuple[bool, float]:
        n = len(self._sr_p)
        if n <= 0:
            return False, 0.0

        found = False
        best = 0.0

        for i in range(n):
            lv = self._sr_p[i]
            if cur_bar - self._sr_b[i] > self._sr_lookback:
                continue
            right_side = (lv > origin) if above else (lv < origin)
            nearer = (not found) or ((lv < best) if above else (lv > best))
            if (not right_side) or (not nearer):
                continue

            t = 0
            for j in range(n):
                if (cur_bar - self._sr_b[j] <= self._sr_lookback) and (abs(self._sr_p[j] - lv) <= tolerance):
                    t += 1

            if t >= self._sr_min_touch:
                best = lv
                found = True

        return found, best

    def _swing_low_since(self, since_bar: int) -> tuple[bool, float]:
        ok = False
        v = 0.0
        for i in range(len(self._pl_p) - 1, -1, -1):
            if self._pl_b[i] >= since_bar:
                v = max(v, self._pl_p[i]) if ok else self._pl_p[i]
                ok = True
        return ok, v

    def _swing_high_since(self, since_bar: int) -> tuple[bool, float]:
        ok = False
        v = 0.0
        for i in range(len(self._ph_p) - 1, -1, -1):
            if self._ph_b[i] >= since_bar:
                v = min(v, self._ph_p[i]) if ok else self._ph_p[i]
                ok = True
        return ok, v

    def _archive_line(self, old_seg: Optional[LineSegment], end_ts: float, end_px: float, is_res: bool) -> None:
        if old_seg is None:
            return
        seg = old_seg.value()
        if (not self._show_past_lines) or self._max_past_lines <= 0 or isnan(end_ts) or isnan(end_px):
            self.chart.erase(seg)
            return
        seg.point_b = AbsolutePosition(end_ts, end_px)
        seg.line_style = line_style.DASHED
        seg.line_width = 1
        seg.color = color.RED(alpha=0.38) if is_res else color.GREEN(alpha=0.38)
        self.chart.draw(seg)
        self._past_draws.append(seg)
        while len(self._past_draws) > self._max_past_lines:
            removed = self._past_draws.pop(0)
            self.chart.erase(removed)

    def _update_active_drawings(self, cur_bar: int) -> None:
        if not self._draw_lines:
            if self._res_draw is not None:
                self.chart.erase(self._res_draw.value())
                self._res_draw = None
            if self._sup_draw is not None:
                self.chart.erase(self._sup_draw.value())
                self._sup_draw = None
            if self._brk_draw is not None:
                self.chart.erase(self._brk_draw.value())
                self._brk_draw = None
            if self._res_label is not None:
                self.chart.erase(self._res_label.value())
                self._res_label = None
            if self._sup_label is not None:
                self.chart.erase(self._sup_label.value())
                self._sup_label = None
            return

        cur_ts = self.time[0]
        if isnan(cur_ts):
            return

        # Resistance trendline (start pivot -> live bar)
        if self._res_ok and not isnan(self._res_t):
            res_end = self._line_val(True, self._res_p, self._res_b, self._res_slope, cur_bar + 1)
            p_a = AbsolutePosition(self._res_t, self._res_p)
            p_b = AbsolutePosition(cur_ts, res_end)
            if self._res_draw is None:
                self._res_draw = LineSegment(
                    point_a=p_a,
                    point_b=p_b,
                    color=color.RED,
                    line_style=line_style.SOLID,
                    line_width=2,
                )
            else:
                self._res_draw.value().point_a = p_a
                self._res_draw.value().point_b = p_b
            self.chart.draw(self._res_draw.value())

            if self._res_label is None:
                self._res_label = LabelAbs(
                    text='RES',
                    position=p_b,
                    font_size=11,
                    text_color=color.WHITE,
                    bg_color=color.RED(alpha=0.75),
                )
            else:
                self._res_label.value().position = p_b
            self.chart.draw(self._res_label.value())

        # Support trendline (start pivot -> live bar)
        if self._sup_ok and not isnan(self._sup_t):
            sup_end = self._line_val(True, self._sup_p, self._sup_b, self._sup_slope, cur_bar + 1)
            p_a = AbsolutePosition(self._sup_t, self._sup_p)
            p_b = AbsolutePosition(cur_ts, sup_end)
            if self._sup_draw is None:
                self._sup_draw = LineSegment(
                    point_a=p_a,
                    point_b=p_b,
                    color=color.GREEN,
                    line_style=line_style.SOLID,
                    line_width=2,
                )
            else:
                self._sup_draw.value().point_a = p_a
                self._sup_draw.value().point_b = p_b
            self.chart.draw(self._sup_draw.value())

            if self._sup_label is None:
                self._sup_label = LabelAbs(
                    text='SUP',
                    position=p_b,
                    font_size=11,
                    text_color=color.WHITE,
                    bg_color=color.GREEN(alpha=0.75),
                )
            else:
                self._sup_label.value().position = p_b
            self.chart.draw(self._sup_label.value())

        # Broken trendline being monitored for Retest
        has_brk = (self._lu_state > 0 and self._lu_ok and not isnan(self._lu_t)) or (self._sd_state > 0 and self._sd_ok and not isnan(self._sd_t))
        if has_brk:
            use_long_brk = self._lu_state > 0 and self._lu_ok
            b_p = self._lu_p if use_long_brk else self._sd_p
            b_b = self._lu_b if use_long_brk else self._sd_b
            b_t = self._lu_t if use_long_brk else self._sd_t
            b_sl = self._lu_slope if use_long_brk else self._sd_slope
            b_end = self._line_val(True, b_p, b_b, b_sl, cur_bar + 1)

            p_a = AbsolutePosition(b_t, b_p)
            p_b = AbsolutePosition(cur_ts, b_end)
            if self._brk_draw is None:
                self._brk_draw = LineSegment(
                    point_a=p_a,
                    point_b=p_b,
                    color=color.YELLOW,
                    line_style=line_style.DASHED,
                    line_width=2,
                )
            else:
                self._brk_draw.value().point_a = p_a
                self._brk_draw.value().point_b = p_b
            self.chart.draw(self._brk_draw.value())
        elif self._brk_draw is not None:
            self.chart.erase(self._brk_draw.value())
            self._brk_draw = None

    def _update_htf_structure(self) -> None:
        if self.bar_index < 3:
            return
        htf_h = self.high[1]
        htf_l = self.low[1]
        t1 = self.time[1]
        t2 = self.time[2]
        if isnan(t1) or isnan(t2) or isnan(htf_h) or isnan(htf_l):
            return

        chart_sec = t1 - t2
        if chart_sec <= 0.0:
            chart_sec = 60.0
        bucket_sec = _htf_bucket_seconds(chart_sec, self._htf_tf)
        bucket = int(t1 // bucket_sec)

        if self._cur_htf_bucket < 0:
            self._cur_htf_bucket = bucket
            self._cur_htf_hi = htf_h
            self._cur_htf_lo = htf_l
            return

        if bucket == self._cur_htf_bucket:
            self._cur_htf_hi = max(self._cur_htf_hi, htf_h)
            self._cur_htf_lo = min(self._cur_htf_lo, htf_l)
            return

        # Previous HTF bar bucket just completed -> push to HTF history
        self._htf_highs.append(self._cur_htf_hi)
        self._htf_lows.append(self._cur_htf_lo)
        while len(self._htf_highs) > 80:
            self._htf_highs.pop(0)
            self._htf_lows.pop(0)

        self._cur_htf_bucket = bucket
        self._cur_htf_hi = htf_h
        self._cur_htf_lo = htf_l

        n_htf = len(self._htf_highs)
        s = self._htf_pivot
        if n_htf >= 2 * s + 1:
            idx = n_htf - 1 - s
            ph = self._htf_highs[idx]
            is_ph = True
            for i in range(1, s + 1):
                if self._htf_highs[idx - i] > ph or self._htf_highs[idx + i] > ph:
                    is_ph = False
                    break
            if is_ph:
                self._hph2 = self._hph1
                self._hph1 = ph

            pl = self._htf_lows[idx]
            is_pl = True
            for i in range(1, s + 1):
                if self._htf_lows[idx - i] < pl or self._htf_lows[idx + i] < pl:
                    is_pl = False
                    break
            if is_pl:
                self._hpl2 = self._hpl1
                self._hpl1 = pl

        if not isnan(self._hph1) and not isnan(self._hph2) and not isnan(self._hpl1) and not isnan(self._hpl2):
            if self._hph1 > self._hph2 and self._hpl1 > self._hpl2:
                self._htf_dir_val = 1.0
            elif self._hph1 < self._hph2 and self._hpl1 < self._hpl2:
                self._htf_dir_val = -1.0
            else:
                self._htf_dir_val = 0.0

    # --------------------------------------------------------------------------
    # Main Per-Bar Calculation
    # --------------------------------------------------------------------------
    def calc(self) -> tuple[float, float, float, float, float, float, float, float, float, float]:
        atr_series = Atr.new(self._atr_period)

        need = self._pvt_left + self._pvt_right + self._atr_period + 10
        if self.bar_index < need:
            return nan, nan, nan, nan, nan, nan, nan, nan, nan, nan

        # Execute bar-close strategy logic once whenever a new bar opens
        if self.bar_index > self._last_bar_idx:
            self._last_bar_idx = self.bar_index
            self._update_htf_structure()
            self._bar_long_px = nan
            self._bar_short_px = nan
            self._bar_retest_px = nan
            self._bar_exit_px = nan

            atr = atr_series[1]
            if not isnan(atr) and atr > 0.0:
                cur_bar = self.bar_index - 1
                tol = atr * self._tol_atr
                brk_buf = atr * self._brk_buf_atr
                stop_buf = atr * self._stop_buf_atr
                wiggle_buf = atr * self._wiggle_atr
                tp_buf = atr * self._tp_buf_atr

                # 1. Detect new pivots on closed window (shift = 1 + pvt_right)
                p_shift = 1 + self._pvt_right
                p_abs = self.bar_index - p_shift
                p_ts = self.time[p_shift]

                new_ph, ph_val = self._is_pivot_high(p_shift)
                if new_ph and not isnan(p_ts):
                    self._push_pivot(self._ph_p, self._ph_b, self._ph_t, ph_val, p_abs, p_ts, self._pivot_mem)
                    self._push_sr(ph_val, p_abs, self._pivot_mem * 2)

                new_pl, pl_val = self._is_pivot_low(p_shift)
                if new_pl and not isnan(p_ts):
                    self._push_pivot(self._pl_p, self._pl_b, self._pl_t, pl_val, p_abs, p_ts, self._pivot_mem)
                    self._push_sr(pl_val, p_abs, self._pivot_mem * 2)

                # 2. Refresh trendlines when a new pivot arrives
                if new_ph:
                    ok, bp, bb, bt, bsl, _ = self._pick_trendline(self._ph_p, self._ph_b, self._ph_t, True, tol)
                    if ok:
                        if self._res_ok and (bb != self._res_b or abs(bp - self._res_p) > 1e-9):
                            old_end = self._line_val(True, self._res_p, self._res_b, self._res_slope, cur_bar)
                            self._archive_line(self._res_draw, self.time[1], old_end, True)
                            self._res_draw = None
                        self._res_ok = True
                        self._res_p = bp
                        self._res_b = bb
                        self._res_t = bt
                        self._res_slope = bsl

                if new_pl:
                    ok, bp, bb, bt, bsl, _ = self._pick_trendline(self._pl_p, self._pl_b, self._pl_t, False, tol)
                    if ok:
                        if self._sup_ok and (bb != self._sup_b or abs(bp - self._sup_p) > 1e-9):
                            old_end = self._line_val(True, self._sup_p, self._sup_b, self._sup_slope, cur_bar)
                            self._archive_line(self._sup_draw, self.time[1], old_end, False)
                            self._sup_draw = None
                        self._sup_ok = True
                        self._sup_p = bp
                        self._sup_b = bb
                        self._sup_t = bt
                        self._sup_slope = bsl

                res_val = self._line_val(self._res_ok, self._res_p, self._res_b, self._res_slope, cur_bar)
                sup_val = self._line_val(self._sup_ok, self._sup_p, self._sup_b, self._sup_slope, cur_bar)

                close_cur = self.close[1]
                low_cur = self.low[1]
                high_cur = self.high[1]

                # 3. Manage existing virtual trade FIRST (SL/TP/Trailing/Line Break)
                if self._pos_dir != 0 and cur_bar > self._entry_bar:
                    opp_val = self._line_val(self._opp_ok, self._opp_p, self._opp_b, self._opp_slope, cur_bar)
                    closed_trade = False

                    # Check SL / TP hit on closed bar [1]
                    if self._pos_dir == 1:
                        if not isnan(self._stop_px) and low_cur <= self._stop_px:
                            closed_trade = True
                        elif self._exit_mode != 'LINE' and not isnan(self._tp_px) and high_cur >= self._tp_px:
                            closed_trade = True
                        elif self._exit_mode != 'TP' and not isnan(opp_val) and close_cur < opp_val - wiggle_buf:
                            closed_trade = True
                    else:
                        if not isnan(self._stop_px) and high_cur >= self._stop_px:
                            closed_trade = True
                        elif self._exit_mode != 'LINE' and not isnan(self._tp_px) and low_cur <= self._tp_px:
                            closed_trade = True
                        elif self._exit_mode != 'TP' and not isnan(opp_val) and close_cur > opp_val + wiggle_buf:
                            closed_trade = True

                    if closed_trade:
                        self._bar_exit_px = high_cur if self._pos_dir == 1 else low_cur
                        self._pos_dir = 0
                        self._stop_px = nan
                        self._tp_px = nan
                        self._opp_ok = False
                        self._entry_bar = -1
                    elif self._trail_mode != 'NONE' and not isnan(self._stop_px):
                        # Update trailing stop
                        cand = nan
                        if self._trail_mode == 'SWING' or self._trail_mode == 'BOTH':
                            if self._pos_dir == 1:
                                sw_ok, sw = self._swing_low_since(self._entry_bar)
                                if sw_ok:
                                    cand = sw - stop_buf
                            else:
                                sw_ok, sw = self._swing_high_since(self._entry_bar)
                                if sw_ok:
                                    cand = sw + stop_buf

                        if (self._trail_mode == 'LINE' or self._trail_mode == 'BOTH') and not isnan(opp_val):
                            lc = (opp_val - stop_buf) if self._pos_dir == 1 else (opp_val + stop_buf)
                            if isnan(cand):
                                cand = lc
                            else:
                                cand = max(cand, lc) if self._pos_dir == 1 else min(cand, lc)

                        if not isnan(cand):
                            if self._pos_dir == 1 and cand > self._stop_px and cand < close_cur:
                                self._stop_px = cand
                            elif self._pos_dir == -1 and cand < self._stop_px and cand > close_cur:
                                self._stop_px = cand

                flat = (self._pos_dir == 0)

                # 4. Criterion 1: Break beyond trendline by buffer
                above_res = self._res_ok and (not isnan(res_val)) and (close_cur > res_val + brk_buf)
                below_sup = self._sup_ok and (not isnan(sup_val)) and (close_cur < sup_val - brk_buf)
                broke_up = above_res and (not self._prev_above_res)
                broke_dn = below_sup and (not self._prev_below_sup)
                self._prev_above_res = above_res
                self._prev_below_sup = below_sup

                if self._lu_state == 0 and broke_up and flat:
                    self._lu_state = 1
                    self._lu_ok = True
                    self._lu_p = self._res_p
                    self._lu_b = self._res_b
                    self._lu_t = self._res_t
                    self._lu_slope = self._res_slope
                    self._lu_brk = cur_bar
                    self._lu_ret = -1

                if self._sd_state == 0 and broke_dn and flat:
                    self._sd_state = 1
                    self._sd_ok = True
                    self._sd_p = self._sup_p
                    self._sd_b = self._sup_b
                    self._sd_t = self._sup_t
                    self._sd_slope = self._sup_slope
                    self._sd_brk = cur_bar
                    self._sd_ret = -1

                lu_val = self._line_val(self._lu_ok, self._lu_p, self._lu_b, self._lu_slope, cur_bar)
                sd_val = self._line_val(self._sd_ok, self._sd_p, self._sd_b, self._sd_slope, cur_bar)

                # 5. Criterion 2: Retest touch of the broken trendline
                if self._lu_state == 1 and not isnan(lu_val):
                    if (cur_bar - self._lu_brk > self._max_wait_bars) or (close_cur < lu_val - tol):
                        self._lu_state = 0
                    elif cur_bar > self._lu_brk and low_cur <= lu_val + tol:
                        self._lu_state = 2
                        self._lu_ret = cur_bar
                        self._bar_retest_px = lu_val

                if self._sd_state == 1 and not isnan(sd_val):
                    if (cur_bar - self._sd_brk > self._max_wait_bars) or (close_cur > sd_val + tol):
                        self._sd_state = 0
                    elif cur_bar > self._sd_brk and high_cur >= sd_val - tol:
                        self._sd_state = 2
                        self._sd_ret = cur_bar
                        self._bar_retest_px = sd_val

                # 6. Criterion 3: Confirmation close back in break direction
                long_sig = False
                short_sig = False

                if self._lu_state == 2 and not isnan(lu_val):
                    if close_cur < lu_val - tol or (cur_bar - self._lu_brk > self._max_wait_bars):
                        self._lu_state = 0
                    elif close_cur > lu_val and ((not self._extra_confirm) or cur_bar > self._lu_ret):
                        long_sig = True

                if self._sd_state == 2 and not isnan(sd_val):
                    if close_cur > sd_val + tol or (cur_bar - self._sd_brk > self._max_wait_bars):
                        self._sd_state = 0
                    elif close_cur < sd_val and ((not self._extra_confirm) or cur_bar > self._sd_ret):
                        short_sig = True

                if long_sig and short_sig:
                    if self._lu_brk < self._sd_brk:
                        long_sig = False
                    else:
                        short_sig = False

                htf_dir_val = self._htf_dir_val
                htf_bull_ok = (not self._use_htf) or (htf_dir_val > 0.5)
                htf_bear_ok = (not self._use_htf) or (htf_dir_val < -0.5)

                long_sig = long_sig and flat and self._allow_long and htf_bull_ok
                short_sig = short_sig and flat and self._allow_short and htf_bear_ok

                # 7. Entry setup + SL/TP sizing
                if long_sig or short_sig:
                    is_long = long_sig
                    o_ok = self._sup_ok if is_long else self._res_ok
                    o_p = self._sup_p if is_long else self._res_p
                    o_b = self._sup_b if is_long else self._res_b
                    o_s = self._sup_slope if is_long else self._res_slope

                    if not o_ok:
                        o_ok = self._lu_ok if is_long else self._sd_ok
                        o_p = self._lu_p if is_long else self._sd_p
                        o_b = self._lu_b if is_long else self._sd_b
                        o_s = self._lu_slope if is_long else self._sd_slope

                    if o_ok:
                        o_v = self._line_val(o_ok, o_p, o_b, o_s, cur_bar)
                        entry_px = self.open[0]
                        raw_sl = (o_v - stop_buf) if is_long else (o_v + stop_buf)

                        if self._use_steeper:
                            if is_long:
                                since_b = self._lu_brk if self._lu_brk >= 0 else cur_bar
                                sw_ok, sw = self._swing_low_since(since_b)
                                if sw_ok:
                                    raw_sl = max(raw_sl, sw - stop_buf)
                            else:
                                since_b = self._sd_brk if self._sd_brk >= 0 else cur_bar
                                sw_ok, sw = self._swing_high_since(since_b)
                                if sw_ok:
                                    raw_sl = min(raw_sl, sw + stop_buf)

                        stop_ok = (raw_sl < entry_px) if is_long else (raw_sl > entry_px)
                        r_unit = abs(entry_px - raw_sl)

                        if stop_ok and r_unit > 0.0:
                            sr_ok, sr_lvl = self._find_sr(entry_px, is_long, atr * self._sr_tol_atr, cur_bar)
                            tgt = (sr_lvl - tp_buf) if is_long else (sr_lvl + tp_buf)
                            tgt_ok = sr_ok and ((tgt > entry_px) if is_long else (tgt < entry_px))
                            rr = (abs(tgt - entry_px) / r_unit) if tgt_ok else 0.0

                            need_tp = (self._exit_mode == 'TP')
                            rr_ok = (self._min_rr <= 0.0) or (self._exit_mode == 'LINE') or (tgt_ok and rr >= self._min_rr)

                            if ((not need_tp) or tgt_ok) and rr_ok:
                                self._pos_dir = 1 if is_long else -1
                                self._stop_px = raw_sl
                                self._tp_px = nan if (self._exit_mode == 'LINE' or (not tgt_ok)) else tgt
                                self._entry_bar = cur_bar
                                self._opp_ok = o_ok
                                self._opp_p = o_p
                                self._opp_b = o_b
                                self._opp_slope = o_s

                                if is_long:
                                    self._bar_long_px = self.low[0]
                                else:
                                    self._bar_short_px = self.high[0]

                    self._lu_state = 0
                    self._sd_state = 0

                # Update visual chart drawings (trendlines + rays + labels)
                self._update_active_drawings(cur_bar)

        elif self.is_last_bar and self._draw_lines and not isnan(self.time[0]):
            # Keep active trendline endpoints anchored cleanly to the live candle
            if self._res_ok and self._res_draw is not None:
                res_end = self._line_val(True, self._res_p, self._res_b, self._res_slope, self.bar_index)
                p_b_res = AbsolutePosition(self.time[0], res_end)
                self._res_draw.value().point_b = p_b_res
                self.chart.draw(self._res_draw.value())
                if self._res_label is not None:
                    self._res_label.value().position = p_b_res
                    self.chart.draw(self._res_label.value())
            if self._sup_ok and self._sup_draw is not None:
                sup_end = self._line_val(True, self._sup_p, self._sup_b, self._sup_slope, self.bar_index)
                p_b_sup = AbsolutePosition(self.time[0], sup_end)
                self._sup_draw.value().point_b = p_b_sup
                self.chart.draw(self._sup_draw.value())
                if self._sup_label is not None:
                    self._sup_label.value().position = p_b_sup
                    self.chart.draw(self._sup_label.value())

        # Output series & signals matching @plot decorators in order
        cur_b = self.bar_index - 1
        res_out = self._line_val(self._res_ok, self._res_p, self._res_b, self._res_slope, cur_b) if self._show_tl_trace else nan
        sup_out = self._line_val(self._sup_ok, self._sup_p, self._sup_b, self._sup_slope, cur_b) if self._show_tl_trace else nan
        htf_res_out = self._hph1 if self._show_htf_lines else nan
        htf_sup_out = self._hpl1 if self._show_htf_lines else nan
        sl_out = self._stop_px if self._pos_dir != 0 else nan
        tp_out = self._tp_px if self._pos_dir != 0 else nan

        return (
            res_out,
            sup_out,
            htf_res_out,
            htf_sup_out,
            sl_out,
            tp_out,
            self._bar_long_px,
            self._bar_short_px,
            self._bar_retest_px,
            self._bar_exit_px,
        )
