# Exness Web Terminal Indicators (Indie v5)

## `FIX_BreakAndRetest_Exness.py`

A direct conversion of **THE FIX - BREAK & RETEST** (MQL5 / Pine Script) into **Charting.com Indie v5** for the **Exness Web Terminal** chart.

### Features
- **All-Timeframe Start-to-End Trendlines**: Works seamlessly on `1m`, `5m`, `15m`, `1h`, `4h`, `1D`, `1W`, and `1M` charts, drawing zero-pierce, maximum-touch **Resistance** (red) and **Support** (green) trendlines anchored from the exact start pivot to the current candle + right-ray projection.
- **Historical Trendline Trail**: Optionally retains past trendlines (`Keep Past Trendlines Visible`, dashed) from start pivot to break/replacement bar across the chart.
- **Top-Down Higher-Timeframe Overlay**: Optional HTF structure filter (`4h`, `1D`, `1W`, `1M`, etc.) plus dashed HTF Macro Resistance & Support lines overlaid on lower-timeframe charts.
- **3-Step Break & Retest Signal Engine**:
  1. **Break**: Bar closes beyond trendline + ATR buffer.
  2. **Retest**: Price returns within `Max Bars to Wait for Retest` and touches the broken line (yellow circle marker + dashed yellow retest line).
  3. **Confirmation Entry**: Bar closes back in the breakout direction (`BUY` / `SELL` label markers).
- **Risk & Exit Visuals**: Plots live **Trailing Stop-Loss** (red dotted), **Clustered S&R Take-Profit Target** (teal dotted), and **Exit** markers (orange cross) on SL/TP or opposing-line violation.

### How to Add to Exness Web Terminal
1. Open the **Exness Web Terminal** and switch the chart to any timeframe (`1m`, `4h`, `1D`, `1W`, `1M`, etc.) on `XAUUSD` or any symbol.
2. Click **Indicators** -> **Create Custom Indicator** (Indie v5 editor).
3. Copy the entire contents of `FIX_BreakAndRetest_Exness.py` and paste it into the editor.
4. Click **Save** and **Add to Chart**.
