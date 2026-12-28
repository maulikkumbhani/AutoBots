import React, { useEffect, useMemo, useRef, useState } from "react";
import { createChart, ColorType, IChartApi, ISeriesApi, IPriceLine, PriceScaleMode } from "lightweight-charts";
import { Candle, IndicatorValues } from "../types";

interface TrendlinePoint {
  time: string;
  value: number;
}

interface TrendlineSegments {
  resistance?: TrendlinePoint[];
  support?: TrendlinePoint[];
  broken?: TrendlinePoint[];
}

interface DrawnTrendline {
  id: string;
  t1: number;
  p1: number;
  t2: number;
  p2: number;
  color: string;
}

interface DrawnHLine {
  id: string;
  price: number;
  color: string;
}

type DrawTool = "explore" | "trendline" | "hline";

interface Props {
  symbol?: string;
  timeframe?: string;
  currentPrice?: number | null;
  candles: Candle[];
  indicators?: IndicatorValues[] | null;
  showEma9?: boolean;
  showEma20?: boolean;
  showEma50?: boolean;
  showBollinger?: boolean;
  showVolume?: boolean;
  showTrendlines?: boolean;
  targetPrice?: number | null;
  stopLossPrice?: number | null;
  entryPrice?: number | null;
  targetHitTime?: string | null;
  priceVelocity?: number | null;
  trendlineSegments?: TrendlineSegments | null;
  signalMarkers?: Array<{
    time: string;
    position: "aboveBar" | "belowBar";
    color: string;
    shape: "arrowUp" | "arrowDown" | "circle";
    text: string;
  }>;
}

function getTfSeconds(tf: string | undefined): number {
  const s = (tf || "15m").trim().toLowerCase();
  if (s === "1m" || s === "m1") return 60;
  if (s === "5m" || s === "m5") return 300;
  if (s === "15m" || s === "m15") return 900;
  if (s === "30m" || s === "m30") return 1800;
  if (s === "1h" || s === "h1") return 3600;
  if (s === "4h" || s === "h4") return 14400;
  if (s === "1d" || s === "days" || s === "d1") return 86400;
  if (s === "1w" || s === "week" || s === "w1") return 604800;
  return 900;
}

export const TradingViewChart: React.FC<Props> = ({
  symbol = "XAUUSD",
  timeframe = "15m",
  candles,
  indicators = [],
  showEma9 = true,
  showEma20 = true,
  showEma50 = true,
  showBollinger = true,
  showVolume = true,
  showTrendlines = true,
  targetPrice = null,
  stopLossPrice = null,
  entryPrice = null,
  targetHitTime = null,
  trendlineSegments = null,
  signalMarkers = [],
}) => {
  const chartContainerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const candleSeriesRef = useRef<ISeriesApi<"Candlestick"> | null>(null);
  const volumeSeriesRef = useRef<ISeriesApi<"Histogram"> | null>(null);
  const ema9SeriesRef = useRef<ISeriesApi<"Line"> | null>(null);
  const ema20SeriesRef = useRef<ISeriesApi<"Line"> | null>(null);
  const ema50SeriesRef = useRef<ISeriesApi<"Line"> | null>(null);
  const bbUpperSeriesRef = useRef<ISeriesApi<"Line"> | null>(null);
  const bbLowerSeriesRef = useRef<ISeriesApi<"Line"> | null>(null);
  const resTrendSeriesRef = useRef<ISeriesApi<"Line"> | null>(null);
  const supTrendSeriesRef = useRef<ISeriesApi<"Line"> | null>(null);
  const brkTrendSeriesRef = useRef<ISeriesApi<"Line"> | null>(null);
  const customLineSeriesRefs = useRef<ISeriesApi<"Line">[]>([]);
  const customHLineRefs = useRef<IPriceLine[]>([]);
  const targetLineRef = useRef<IPriceLine | null>(null);
  const stopLossLineRef = useRef<IPriceLine | null>(null);
  const entryLineRef = useRef<IPriceLine | null>(null);
  const isFirstLoadRef = useRef(true);
  const lastSymbolRef = useRef(symbol);

  // Interactive TradingView / Exness controls
  const [futureSpaceBars, setFutureSpaceBars] = useState<number>(30);
  const [logScale, setLogScale] = useState<boolean>(false);
  const [autoScalePrice, setAutoScalePrice] = useState<boolean>(true);
  const [volumeVisible, setVolumeVisible] = useState<boolean>(showVolume);
  const [isFullscreen, setIsFullscreen] = useState<boolean>(false);
  const [drawTool, setDrawTool] = useState<DrawTool>("explore");
  const [pendingAnchor, setPendingAnchor] = useState<{ time: number; price: number } | null>(null);

  const storageKeyLines = `tv_drawn_lines_${symbol}`;
  const storageKeyHLines = `tv_drawn_hlines_${symbol}`;

  const [drawnLines, setDrawnLines] = useState<DrawnTrendline[]>(() => {
    try {
      const raw = localStorage.getItem(storageKeyLines);
      return raw ? JSON.parse(raw) : [];
    } catch {
      return [];
    }
  });
  const [drawnHLines, setDrawnHLines] = useState<DrawnHLine[]>(() => {
    try {
      const raw = localStorage.getItem(storageKeyHLines);
      return raw ? JSON.parse(raw) : [];
    } catch {
      return [];
    }
  });

  // Load saved drawings when switching symbols
  useEffect(() => {
    try {
      const rawL = localStorage.getItem(`tv_drawn_lines_${symbol}`);
      setDrawnLines(rawL ? JSON.parse(rawL) : []);
      const rawH = localStorage.getItem(`tv_drawn_hlines_${symbol}`);
      setDrawnHLines(rawH ? JSON.parse(rawH) : []);
    } catch {
      setDrawnLines([]);
      setDrawnHLines([]);
    }
    setPendingAnchor(null);
  }, [symbol]);

  useEffect(() => {
    try {
      localStorage.setItem(`tv_drawn_lines_${symbol}`, JSON.stringify(drawnLines));
    } catch {}
  }, [drawnLines, symbol]);

  useEffect(() => {
    try {
      localStorage.setItem(`tv_drawn_hlines_${symbol}`, JSON.stringify(drawnHLines));
    } catch {}
  }, [drawnHLines, symbol]);

  const [crosshairOhlc, setCrosshairOhlc] = useState<{
    open: number;
    high: number;
    low: number;
    close: number;
    volume: number;
    time: number;
  } | null>(null);

  // Refs synced for chart click listener without recreating chart
  const drawToolRef = useRef<DrawTool>(drawTool);
  const pendingAnchorRef = useRef<{ time: number; price: number } | null>(pendingAnchor);
  const lastCandleTimeRef = useRef<number>(0);
  const tfSecondsRef = useRef<number>(getTfSeconds(timeframe));
  useEffect(() => { drawToolRef.current = drawTool; }, [drawTool]);
  useEffect(() => { pendingAnchorRef.current = pendingAnchor; }, [pendingAnchor]);
  useEffect(() => { tfSecondsRef.current = getTfSeconds(timeframe); }, [timeframe]);

  const isForex =
    symbol.toUpperCase().includes("GBP") ||
    symbol.toUpperCase().includes("EUR") ||
    symbol.toUpperCase().includes("USD/");
  const decimals = isForex ? 4 : 2;

  // Sanitized candles (protects chart scale against corrupted provider spike bars)
  const sanitizedData = useMemo(() => {
    const raw = (candles || [])
      .map((c) => ({
        time: Math.floor(new Date(c.timestamp).getTime() / 1000),
        open: Number(c.open),
        high: Number(c.high),
        low: Number(c.low),
        close: Number(c.close),
        volume: Number(c.volume || 0),
      }))
      .filter((c) => !isNaN(c.time) && !isNaN(c.close) && c.close > 0 && c.open > 0)
      .sort((a, b) => a.time - b.time);

    if (raw.length === 0) {
      return { formattedCandles: [] as any[], formattedVolume: [] as any[], candleMap: new Map<number, any>() };
    }

    const closes = raw.map((c) => c.close).sort((a, b) => a - b);
    const medianClose = closes[Math.floor(closes.length / 2)] || raw[raw.length - 1].close;

    const formattedCandles: Array<{ time: any; open: number; high: number; low: number; close: number }> = [];
    const formattedVolume: Array<{ time: any; value: number; color: string }> = [];
    const candleMap = new Map<number, { open: number; high: number; low: number; close: number; volume: number }>();

    for (let i = 0; i < raw.length; i++) {
      const c = raw[i];
      // Drop gross outlier bars (>12% away from dataset median close)
      if (medianClose > 0 && Math.abs(c.close - medianClose) / medianClose > 0.12) {
        continue;
      }

      let o = c.open;
      let h = c.high;
      let l = c.low;
      let cl = c.close;

      // Prevent a corrupted single-bar wick from stretching the axis across 300+ fake points
      if (formattedCandles.length > 0) {
        const prevClose = formattedCandles[formattedCandles.length - 1].close;
        if (prevClose > 0 && Math.abs(cl - prevClose) / prevClose > 0.045) {
          continue;
        }
        if (prevClose > 0 && (h - l) / prevClose > 0.05) {
          const band = prevClose * 0.015;
          h = Math.min(h, Math.max(o, cl) + band);
          l = Math.max(l, Math.min(o, cl) - band);
        }
      }

      if (formattedCandles.length === 0 || c.time > (formattedCandles[formattedCandles.length - 1].time as number)) {
        formattedCandles.push({ time: c.time as any, open: o, high: h, low: l, close: cl });
        formattedVolume.push({
          time: c.time as any,
          value: c.volume,
          color: cl >= o ? "rgba(16, 185, 129, 0.35)" : "rgba(239, 68, 68, 0.35)",
        });
        candleMap.set(c.time, { open: o, high: h, low: l, close: cl, volume: c.volume });
      }
    }

    if (formattedCandles.length > 0) {
      lastCandleTimeRef.current = formattedCandles[formattedCandles.length - 1].time as number;
    }

    return { formattedCandles, formattedVolume, candleMap };
  }, [candles]);

  const candleMapRef = useRef(sanitizedData.candleMap);
  useEffect(() => {
    candleMapRef.current = sanitizedData.candleMap;
  }, [sanitizedData.candleMap]);

  // Initialize chart instance once
  useEffect(() => {
    if (!chartContainerRef.current) return;
    const container = chartContainerRef.current;

    const chart = createChart(container, {
      layout: {
        background: { type: ColorType.Solid, color: "#080b11" },
        textColor: "#94a3b8",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "rgba(255, 255, 255, 0.045)" },
        horzLines: { color: "rgba(255, 255, 255, 0.045)" },
      },
      width: container.clientWidth,
      height: container.clientHeight > 120 ? container.clientHeight : 430,
      timeScale: {
        barSpacing: 10,
        minBarSpacing: 2,
        timeVisible: true,
        secondsVisible: true,
        borderColor: "rgba(255, 255, 255, 0.1)",
        rightOffset: 30,
        fixRightEdge: false,
        fixLeftEdge: false,
        shiftVisibleRangeOnNewBar: true,
        tickMarkFormatter: (time: number, tickMarkType: number) => {
          const d = new Date(time * 1000);
          if (tickMarkType < 2) {
            return d.toLocaleDateString("en-IN", {
              timeZone: "Asia/Kolkata",
              month: "short",
              year: "2-digit",
            });
          }
          if (tickMarkType === 2) {
            return d.toLocaleDateString("en-IN", {
              timeZone: "Asia/Kolkata",
              day: "numeric",
              month: "short",
            });
          }
          return d.toLocaleTimeString("en-IN", {
            timeZone: "Asia/Kolkata",
            hour: "2-digit",
            minute: "2-digit",
            hour12: false,
          });
        },
      },
      localization: {
        locale: "en-IN",
        dateFormat: "yyyy-MM-dd",
        timeFormatter: (time: number) => {
          const d = new Date(time * 1000);
          return (
            d.toLocaleTimeString("en-IN", {
              timeZone: "Asia/Kolkata",
              hour: "2-digit",
              minute: "2-digit",
              second: "2-digit",
              hour12: false,
            }) + " IST"
          );
        },
      },
      crosshair: {
        mode: 0, // Normal free crosshair like TradingView/Exness
        vertLine: { color: "rgba(148, 163, 184, 0.45)", width: 1, style: 2, labelBackgroundColor: "#1e293b" },
        horzLine: { color: "rgba(148, 163, 184, 0.45)", width: 1, style: 2, labelBackgroundColor: "#1e293b" },
      },
      rightPriceScale: {
        autoScale: true,
        scaleMargins: {
          top: 0.1,
          bottom: 0.18,
        },
        mode: PriceScaleMode.Normal,
        borderVisible: true,
        borderColor: "rgba(255, 255, 255, 0.1)",
        alignLabels: true,
      },
      handleScale: {
        axisPressedMouseMove: {
          time: true,
          price: true,
        },
        axisDoubleClickReset: {
          time: true,
          price: true,
        },
        mouseWheel: true,
        pinch: true,
      },
      handleScroll: {
        mouseWheel: true,
        pressedMouseMove: true,
        horzTouchDrag: true,
        vertTouchDrag: true,
      },
    });

    chartRef.current = chart;

    candleSeriesRef.current = chart.addCandlestickSeries({
      upColor: "#10b981",
      downColor: "#ef4444",
      borderUpColor: "#10b981",
      borderDownColor: "#ef4444",
      wickUpColor: "#10b981",
      wickDownColor: "#ef4444",
      borderVisible: true,
      wickVisible: true,
    });

    const vol = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "vol_scale",
    });
    vol.priceScale().applyOptions({
      scaleMargins: { top: 0.84, bottom: 0.0 },
    });
    volumeSeriesRef.current = vol;

    ema9SeriesRef.current = chart.addLineSeries({
      color: "#a855f7",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
      title: "EMA 9",
    });
    ema20SeriesRef.current = chart.addLineSeries({
      color: "#38bdf8",
      lineWidth: 1,
      priceLineVisible: false,
      lastValueVisible: false,
      title: "EMA 20",
    });
    ema50SeriesRef.current = chart.addLineSeries({
      color: "#f59e0b",
      lineWidth: 2,
      priceLineVisible: false,
      lastValueVisible: false,
      title: "EMA 50",
    });
    bbUpperSeriesRef.current = chart.addLineSeries({
      color: "rgba(236, 72, 153, 0.55)",
      lineWidth: 1,
      lineStyle: 2,
      priceLineVisible: false,
      lastValueVisible: false,
      title: "BB+",
    });
    bbLowerSeriesRef.current = chart.addLineSeries({
      color: "rgba(236, 72, 153, 0.55)",
      lineWidth: 1,
      lineStyle: 2,
      priceLineVisible: false,
      lastValueVisible: false,
      title: "BB-",
    });

    // Automated THE FIX Break & Retest Trendlines (projected forward into upcoming space)
    resTrendSeriesRef.current = chart.addLineSeries({
      color: "#ef4444",
      lineWidth: 2,
      lineStyle: 0,
      lastValueVisible: true,
      priceLineVisible: false,
      title: "RES TL",
    });
    supTrendSeriesRef.current = chart.addLineSeries({
      color: "#10b981",
      lineWidth: 2,
      lineStyle: 0,
      lastValueVisible: true,
      priceLineVisible: false,
      title: "SUP TL",
    });
    brkTrendSeriesRef.current = chart.addLineSeries({
      color: "#f59e0b",
      lineWidth: 2,
      lineStyle: 2,
      lastValueVisible: false,
      priceLineVisible: false,
      title: "RETEST",
    });

    // Crosshair hover OHLCV readout
    chart.subscribeCrosshairMove((param) => {
      if (!param || !param.time || typeof param.time !== "number") {
        setCrosshairOhlc(null);
        return;
      }
      const bar = candleMapRef.current.get(param.time);
      if (bar) {
        setCrosshairOhlc({ ...bar, time: param.time });
      }
    });

    // Interactive TradingView-style Click Drawing Handler (Trendline / Horizontal Line)
    chart.subscribeClick((param) => {
      const mode = drawToolRef.current;
      if (mode === "explore" || !candleSeriesRef.current || !param.point) return;
      const clickedPrice = candleSeriesRef.current.coordinateToPrice(param.point.y);
      if (clickedPrice == null || isNaN(clickedPrice) || clickedPrice <= 0) return;

      if (mode === "hline") {
        setDrawnHLines((prev) => [
          ...prev,
          { id: `hl_${Date.now()}`, price: Number(clickedPrice), color: "#38bdf8" },
        ]);
        setDrawTool("explore");
        return;
      }

      if (mode === "trendline") {
        let clickedTime: number | null = typeof param.time === "number" ? param.time : null;
        if (clickedTime === null && param.logical !== undefined && lastCandleTimeRef.current > 0) {
          // Support clicking inside right-side upcoming timeline whitespace
          const totalBars = candleMapRef.current.size;
          const barOffset = Math.round(Number(param.logical) - (totalBars - 1));
          clickedTime = lastCandleTimeRef.current + barOffset * tfSecondsRef.current;
        }
        if (clickedTime === null) return;

        const first = pendingAnchorRef.current;
        if (!first) {
          setPendingAnchor({ time: clickedTime, price: Number(clickedPrice) });
        } else {
          if (clickedTime !== first.time) {
            const [tStart, pStart, tEnd, pEnd] =
              first.time < clickedTime
                ? [first.time, first.price, clickedTime, Number(clickedPrice)]
                : [clickedTime, Number(clickedPrice), first.time, first.price];
            setDrawnLines((prev) => [
              ...prev,
              { id: `tl_${Date.now()}`, t1: tStart, p1: pStart, t2: tEnd, p2: pEnd, color: "#fbbf24" },
            ]);
          }
          setPendingAnchor(null);
          setDrawTool("explore");
        }
      }
    });

    const handleResize = () => {
      if (chartContainerRef.current && chartRef.current) {
        const w = chartContainerRef.current.clientWidth;
        const h = chartContainerRef.current.clientHeight;
        chartRef.current.applyOptions({
          width: w,
          height: h > 120 ? h : 430,
        });
      }
    };
    window.addEventListener("resize", handleResize);
    const resizeObserver = new ResizeObserver(() => handleResize());
    resizeObserver.observe(container);

    return () => {
      window.removeEventListener("resize", handleResize);
      resizeObserver.disconnect();
      chart.remove();
      chartRef.current = null;
    };
  }, []);

  // Re-apply right-hand future whitespace, scale mode, and autoScale options cleanly
  useEffect(() => {
    if (!chartRef.current) return;
    chartRef.current.timeScale().applyOptions({ rightOffset: futureSpaceBars });
    chartRef.current.priceScale("right").applyOptions({
      mode: logScale ? PriceScaleMode.Logarithmic : PriceScaleMode.Normal,
      autoScale: autoScalePrice,
    });
  }, [futureSpaceBars, logScale, autoScalePrice]);

  // Recalculate chart dimensions when toggling fullscreen
  useEffect(() => {
    const timer = setTimeout(() => {
      if (chartContainerRef.current && chartRef.current) {
        chartRef.current.applyOptions({
          width: chartContainerRef.current.clientWidth,
          height: chartContainerRef.current.clientHeight > 120 ? chartContainerRef.current.clientHeight : 430,
        });
      }
    }, 60);
    return () => clearTimeout(timer);
  }, [isFullscreen]);

  // Update price precision when switching between Forex and Metals/Indices
  useEffect(() => {
    if (!candleSeriesRef.current) return;
    candleSeriesRef.current.applyOptions({
      priceFormat: isForex
        ? { type: "price", precision: 4, minMove: 0.0001 }
        : { type: "price", precision: 2, minMove: 0.01 },
    });
  }, [symbol, isForex]);

  // Render candles, indicators, forward-projected trendlines, and deduplicated markers
  useEffect(() => {
    if (!chartRef.current || !candleSeriesRef.current || sanitizedData.formattedCandles.length === 0) return;

    const { formattedCandles, formattedVolume } = sanitizedData;
    candleSeriesRef.current.setData(formattedCandles);

    if (volumeSeriesRef.current) {
      volumeSeriesRef.current.setData(volumeVisible ? formattedVolume : []);
    }

    const lastCandlePrice = formattedCandles[formattedCandles.length - 1].close;
    const isRealisticValue = (val: number | null | undefined) => {
      if (val == null || isNaN(val) || val <= 0) return false;
      if (lastCandlePrice <= 0) return true;
      return Math.abs(val - lastCandlePrice) / lastCandlePrice < 0.08;
    };

    const safeIndicators = Array.isArray(indicators) ? indicators : [];
    const sortedIndicators = [...safeIndicators]
      .map((ind) => ({
        ...ind,
        time: Math.floor(new Date(ind.timestamp).getTime() / 1000) as any,
      }))
      .filter((ind) => !isNaN(ind.time))
      .sort((a, b) => (a.time as number) - (b.time as number));

    const dedupedInd: typeof sortedIndicators = [];
    for (const ind of sortedIndicators) {
      if (dedupedInd.length === 0 || (ind.time as number) > (dedupedInd[dedupedInd.length - 1].time as number)) {
        dedupedInd.push(ind);
      }
    }

    if (ema9SeriesRef.current) {
      ema9SeriesRef.current.setData(
        showEma9 ? dedupedInd.filter((ind) => isRealisticValue(ind.ema_9)).map((ind) => ({ time: ind.time, value: ind.ema_9! })) : []
      );
    }
    if (ema20SeriesRef.current) {
      ema20SeriesRef.current.setData(
        showEma20 ? dedupedInd.filter((ind) => isRealisticValue(ind.ema_20)).map((ind) => ({ time: ind.time, value: ind.ema_20! })) : []
      );
    }
    if (ema50SeriesRef.current) {
      ema50SeriesRef.current.setData(
        showEma50 ? dedupedInd.filter((ind) => isRealisticValue(ind.ema_50)).map((ind) => ({ time: ind.time, value: ind.ema_50! })) : []
      );
    }
    if (bbUpperSeriesRef.current && bbLowerSeriesRef.current) {
      if (showBollinger) {
        bbUpperSeriesRef.current.setData(dedupedInd.filter((ind) => isRealisticValue(ind.bb_upper)).map((ind) => ({ time: ind.time, value: ind.bb_upper! })));
        bbLowerSeriesRef.current.setData(dedupedInd.filter((ind) => isRealisticValue(ind.bb_lower)).map((ind) => ({ time: ind.time, value: ind.bb_lower! })));
      } else {
        bbUpperSeriesRef.current.setData([]);
        bbLowerSeriesRef.current.setData([]);
      }
    }

    // Format and project automated Break & Retest trendlines into upcoming timeline space
    const tfSec = getTfSeconds(timeframe);
    const formatTrendlineSeries = (pts: TrendlinePoint[] | undefined, projectForward: boolean) => {
      if (!showTrendlines || !pts || pts.length < 2) return [];
      const sorted = pts
        .map((pt) => ({
          time: Math.floor(new Date(pt.time).getTime() / 1000),
          value: Number(pt.value),
        }))
        .filter((pt) => !isNaN(pt.time) && !isNaN(pt.value) && pt.value > 0 && isRealisticValue(pt.value))
        .sort((a, b) => a.time - b.time);

      const deduped: Array<{ time: any; value: number }> = [];
      for (const pt of sorted) {
        if (deduped.length === 0 || pt.time > (deduped[deduped.length - 1].time as number)) {
          deduped.push({ time: pt.time as any, value: pt.value });
        }
      }

      if (projectForward && deduped.length >= 2) {
        const first = deduped[0];
        const last = deduped[deduped.length - 1];
        const dtTotal = (last.time as number) - (first.time as number);
        if (dtTotal > 0) {
          const slopePerSec = (last.value - first.value) / dtTotal;
          const projBars = Math.min(20, Math.max(8, Math.floor(futureSpaceBars * 0.6)));
          const baseEndTime = Math.max(last.time as number, lastCandleTimeRef.current || (last.time as number));
          for (let k = 1; k <= projBars; k++) {
            const ft = baseEndTime + k * tfSec;
            const fv = Number((first.value + slopePerSec * (ft - (first.time as number))).toFixed(decimals));
            if (isRealisticValue(fv)) {
              deduped.push({ time: ft as any, value: fv });
            }
          }
        }
      }
      return deduped;
    };

    if (resTrendSeriesRef.current) resTrendSeriesRef.current.setData(formatTrendlineSeries(trendlineSegments?.resistance, true));
    if (supTrendSeriesRef.current) supTrendSeriesRef.current.setData(formatTrendlineSeries(trendlineSegments?.support, true));
    if (brkTrendSeriesRef.current) brkTrendSeriesRef.current.setData(formatTrendlineSeries(trendlineSegments?.broken, false));

    // Markers deduplicated by (time, position) so markers never stack into a vertical column
    const markerBucket = new Map<string, any>();
    for (const m of signalMarkers) {
      const t = Math.floor(new Date(m.time).getTime() / 1000);
      if (isNaN(t)) continue;
      markerBucket.set(`${t}_${m.position}`, {
        time: t as any,
        position: m.position,
        color: m.color,
        shape: m.shape,
        text: m.text,
      });
    }
    const formattedMarkers = Array.from(markerBucket.values()).sort((a, b) => (a.time as number) - (b.time as number));
    candleSeriesRef.current.setMarkers(formattedMarkers);

    // Clean initial/symbol-switch TradingView framing: last ~70 bars + future whitespace
    if (isFirstLoadRef.current || lastSymbolRef.current !== symbol) {
      const total = formattedCandles.length;
      const visibleBars = Math.min(total, 75);
      chartRef.current.timeScale().setVisibleLogicalRange({
        from: Math.max(0, total - visibleBars),
        to: total + futureSpaceBars,
      });
      isFirstLoadRef.current = false;
      lastSymbolRef.current = symbol;
    }
  }, [sanitizedData, indicators, showEma9, showEma20, showEma50, showBollinger, volumeVisible, showTrendlines, trendlineSegments, signalMarkers, symbol, timeframe, futureSpaceBars, decimals]);

  // Render User-Drawn Interactive Trendlines & Horizontal Lines
  useEffect(() => {
    const chart = chartRef.current;
    const candleSeries = candleSeriesRef.current;
    if (!chart || !candleSeries) return;

    // Clean up prior custom line series
    for (const s of customLineSeriesRefs.current) {
      try { chart.removeSeries(s); } catch {}
    }
    customLineSeriesRefs.current = [];

    for (const h of customHLineRefs.current) {
      try { candleSeries.removePriceLine(h); } catch {}
    }
    customHLineRefs.current = [];

    // Create interactive trendline rays
    const tfSec = getTfSeconds(timeframe);
    for (const dl of drawnLines) {
      const dt = dl.t2 - dl.t1;
      if (dt <= 0) continue;
      const ls = chart.addLineSeries({
        color: dl.color,
        lineWidth: 2,
        priceLineVisible: false,
        lastValueVisible: true,
        title: "My TL",
      });
      const slope = (dl.p2 - dl.p1) / dt;
      const endT = dl.t2 + Math.max(10, Math.floor(futureSpaceBars * 0.5)) * tfSec;
      const endP = Number((dl.p1 + slope * (endT - dl.t1)).toFixed(decimals));
      ls.setData([
        { time: dl.t1 as any, value: dl.p1 },
        { time: dl.t2 as any, value: dl.p2 },
        { time: endT as any, value: endP },
      ]);
      customLineSeriesRefs.current.push(ls);
    }

    // Create interactive Horizontal S/R lines
    for (const hl of drawnHLines) {
      const pl = candleSeries.createPriceLine({
        price: hl.price,
        color: hl.color,
        lineWidth: 1,
        lineStyle: 1,
        axisLabelVisible: true,
        title: "S/R LEVEL",
      });
      customHLineRefs.current.push(pl);
    }
  }, [drawnLines, drawnHLines, timeframe, futureSpaceBars, decimals]);

  // Synchronize Target, Stop-Loss, and Entry price lines (tight 5% sanity guard)
  useEffect(() => {
    if (!candleSeriesRef.current) return;
    const fc = sanitizedData.formattedCandles;
    const lastClose = fc.length > 0 ? fc[fc.length - 1].close : 0;
    const isPriceLineRealistic = (p: number | null | undefined) => {
      if (!p || isNaN(p) || p <= 0) return false;
      if (lastClose <= 0) return true;
      return Math.abs(p - lastClose) / lastClose < 0.05;
    };

    const removeLine = (ref: React.MutableRefObject<IPriceLine | null>) => {
      if (ref.current && candleSeriesRef.current) {
        try { candleSeriesRef.current.removePriceLine(ref.current); } catch {}
        ref.current = null;
      }
    };

    removeLine(targetLineRef);
    if (isPriceLineRealistic(targetPrice)) {
      let etaLabel = "";
      if (targetHitTime) {
        try {
          const d = new Date(targetHitTime);
          if (!isNaN(d.getTime())) {
            etaLabel = ` [ETA ${d.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" })}]`;
          }
        } catch {}
      }
      targetLineRef.current = candleSeriesRef.current.createPriceLine({
        price: targetPrice!,
        color: "#10b981",
        lineWidth: 2,
        lineStyle: 1,
        axisLabelVisible: true,
        title: `TP${etaLabel}`,
      });
    }

    removeLine(stopLossLineRef);
    if (isPriceLineRealistic(stopLossPrice)) {
      stopLossLineRef.current = candleSeriesRef.current.createPriceLine({
        price: stopLossPrice!,
        color: "#ef4444",
        lineWidth: 2,
        lineStyle: 1,
        axisLabelVisible: true,
        title: "SL",
      });
    }

    removeLine(entryLineRef);
    if (isPriceLineRealistic(entryPrice)) {
      entryLineRef.current = candleSeriesRef.current.createPriceLine({
        price: entryPrice!,
        color: "#6366f1",
        lineWidth: 1,
        lineStyle: 2,
        axisLabelVisible: true,
        title: "ENTRY",
      });
    }

    return () => {
      removeLine(targetLineRef);
      removeLine(stopLossLineRef);
      removeLine(entryLineRef);
    };
  }, [targetPrice, stopLossPrice, entryPrice, targetHitTime, sanitizedData.formattedCandles.length]);

  // Zoom & Navigation Action Handlers
  const handleZoom = (factor: number) => {
    const ts = chartRef.current?.timeScale();
    if (!ts) return;
    const range = ts.getVisibleLogicalRange();
    if (!range) return;
    const span = range.to - range.from;
    const newSpan = Math.max(12, Math.min(450, span * factor));
    ts.setVisibleLogicalRange({
      from: range.to - newSpan,
      to: range.to,
    });
  };

  const handleResetView = () => {
    const total = sanitizedData.formattedCandles.length;
    if (!chartRef.current || total === 0) return;
    const visibleBars = Math.min(total, 75);
    chartRef.current.timeScale().setVisibleLogicalRange({
      from: Math.max(0, total - visibleBars),
      to: total + futureSpaceBars,
    });
    chartRef.current.priceScale("right").applyOptions({ autoScale: true });
    setAutoScalePrice(true);
  };

  const handleGoLive = () => {
    chartRef.current?.timeScale().scrollToRealTime();
    chartRef.current?.timeScale().applyOptions({ rightOffset: futureSpaceBars });
  };

  const handleClearDrawings = () => {
    setDrawnLines([]);
    setDrawnHLines([]);
    setPendingAnchor(null);
    setDrawTool("explore");
  };

  const latestBar = sanitizedData.formattedCandles.length > 0 ? sanitizedData.formattedCandles[sanitizedData.formattedCandles.length - 1] : null;
  const activeBar = crosshairOhlc || (latestBar ? { ...latestBar, volume: sanitizedData.formattedVolume[sanitizedData.formattedVolume.length - 1]?.value || 0 } : null);
  const barChgPct = activeBar && activeBar.open > 0 ? ((activeBar.close - activeBar.open) / activeBar.open) * 100 : 0;

  return (
    <div
      className="chart-container-wrapper"
      style={
        isFullscreen
          ? {
              position: "fixed",
              inset: "12px",
              zIndex: 9999,
              height: "calc(100vh - 24px)",
              display: "flex",
              flexDirection: "column",
              background: "#07090e",
              border: "1px solid rgba(99, 102, 241, 0.5)",
              borderRadius: "12px",
            }
          : {
              width: "100%",
              height: "100%",
              display: "flex",
              flexDirection: "column",
            }
      }
    >
      {/* TradingView / Exness Top Toolbar */}
      <div className="chart-header-bar" style={{ flexWrap: "wrap", gap: "8px", padding: "8px 12px" }}>
        <div className="chart-legend" style={{ flexWrap: "wrap", gap: "10px", alignItems: "center" }}>
          <div className="legend-item">
            <span className="color-dot" style={{ background: "#a855f7" }}></span>
            <span>EMA 9</span>
          </div>
          <div className="legend-item">
            <span className="color-dot" style={{ background: "#38bdf8" }}></span>
            <span>EMA 20</span>
          </div>
          <div className="legend-item">
            <span className="color-dot" style={{ background: "#f59e0b" }}></span>
            <span>EMA 50</span>
          </div>
          <div className="legend-item">
            <span className="color-dot" style={{ background: "#ec4899" }}></span>
            <span>BB</span>
          </div>
          {showTrendlines && (
            <div className="legend-item">
              <span className="color-dot" style={{ background: "#10b981" }}></span>
              <span style={{ color: "#34d399" }}>Auto Trendlines</span>
            </div>
          )}
          {targetPrice && sanitizedData.formattedCandles.length > 0 && Math.abs(targetPrice - sanitizedData.formattedCandles[sanitizedData.formattedCandles.length - 1].close) / sanitizedData.formattedCandles[sanitizedData.formattedCandles.length - 1].close < 0.05 && (
            <div className="legend-item" style={{ color: "#10b981", fontWeight: 700 }}>
              <span>TP: {Number(targetPrice).toFixed(decimals)}</span>
            </div>
          )}
          {stopLossPrice && sanitizedData.formattedCandles.length > 0 && Math.abs(stopLossPrice - sanitizedData.formattedCandles[sanitizedData.formattedCandles.length - 1].close) / sanitizedData.formattedCandles[sanitizedData.formattedCandles.length - 1].close < 0.05 && (
            <div className="legend-item" style={{ color: "#ef4444", fontWeight: 700 }}>
              <span>SL: {Number(stopLossPrice).toFixed(decimals)}</span>
            </div>
          )}
        </div>

        {/* Interactive Zoom, Drawing Tools, Extra Timeline Space, Scale, Fullscreen */}
        <div style={{ display: "flex", alignItems: "center", gap: "5px", flexWrap: "wrap" }}>
          {/* Drawing Tools */}
          <div style={{ display: "flex", background: "rgba(255,255,255,0.04)", borderRadius: "6px", padding: "2px", gap: "2px" }}>
            <button
              onClick={() => { setDrawTool("explore"); setPendingAnchor(null); }}
              style={{
                padding: "3px 7px",
                fontSize: "10px",
                fontWeight: 700,
                borderRadius: "4px",
                border: "none",
                cursor: "pointer",
                background: drawTool === "explore" ? "#6366f1" : "transparent",
                color: drawTool === "explore" ? "#fff" : "#94a3b8",
              }}
              title="Pan, drag price axis, and pinch/wheel zoom"
            >
              🖱 Cursor
            </button>
            <button
              onClick={() => { setDrawTool("trendline"); setPendingAnchor(null); }}
              style={{
                padding: "3px 7px",
                fontSize: "10px",
                fontWeight: 700,
                borderRadius: "4px",
                border: "none",
                cursor: "pointer",
                background: drawTool === "trendline" ? "#f59e0b" : "transparent",
                color: drawTool === "trendline" ? "#000" : "#94a3b8",
              }}
              title="Click 2 points anywhere on chart (or future timeline) to draw a trendline ray"
            >
              ╱ Trendline
            </button>
            <button
              onClick={() => { setDrawTool("hline"); setPendingAnchor(null); }}
              style={{
                padding: "3px 7px",
                fontSize: "10px",
                fontWeight: 700,
                borderRadius: "4px",
                border: "none",
                cursor: "pointer",
                background: drawTool === "hline" ? "#38bdf8" : "transparent",
                color: drawTool === "hline" ? "#000" : "#94a3b8",
              }}
              title="Click any price level to pin a horizontal Support/Resistance line"
            >
              ─ H-Line
            </button>
            {(drawnLines.length > 0 || drawnHLines.length > 0) && (
              <button
                onClick={handleClearDrawings}
                style={{
                  padding: "3px 7px",
                  fontSize: "10px",
                  fontWeight: 700,
                  borderRadius: "4px",
                  border: "none",
                  cursor: "pointer",
                  background: "rgba(239,68,68,0.18)",
                  color: "#fca5a5",
                }}
                title="Clear your drawn trendlines & horizontal lines"
              >
                ✕ ({drawnLines.length + drawnHLines.length})
              </button>
            )}
          </div>

          {/* Zoom In / Out / Reset / Go Live */}
          <div style={{ display: "flex", background: "rgba(255,255,255,0.04)", borderRadius: "6px", padding: "2px", gap: "2px" }}>
            <button
              onClick={() => handleZoom(0.7)}
              style={{ padding: "3px 7px", fontSize: "11px", fontWeight: 800, borderRadius: "4px", border: "none", cursor: "pointer", background: "transparent", color: "#e2e8f0" }}
              title="Zoom In (+)"
            >
              ＋
            </button>
            <button
              onClick={() => handleZoom(1.4)}
              style={{ padding: "3px 7px", fontSize: "11px", fontWeight: 800, borderRadius: "4px", border: "none", cursor: "pointer", background: "transparent", color: "#e2e8f0" }}
              title="Zoom Out (-)"
            >
              －
            </button>
            <button
              onClick={handleResetView}
              style={{ padding: "3px 7px", fontSize: "10px", fontWeight: 700, borderRadius: "4px", border: "none", cursor: "pointer", background: "transparent", color: "#cbd5e1" }}
              title="Reset zoom & auto-fit price axis"
            >
              Reset
            </button>
            <button
              onClick={handleGoLive}
              style={{ padding: "3px 7px", fontSize: "10px", fontWeight: 700, borderRadius: "4px", border: "none", cursor: "pointer", background: "rgba(16,185,129,0.16)", color: "#34d399" }}
              title="Jump to latest live bar + future timeline space"
            >
              Live ⏭
            </button>
          </div>

          {/* Extra Future Timeline Space */}
          <div style={{ display: "flex", alignItems: "center", gap: "2px", background: "rgba(99,102,241,0.12)", borderRadius: "6px", padding: "2px 4px" }} title="Extra right-side future timeline bars for trendline projections">
            <span style={{ fontSize: "9px", fontWeight: 800, color: "#a5b4fc", padding: "0 3px" }}>SPACE:</span>
            {[15, 30, 50, 80].map((bars) => (
              <button
                key={bars}
                onClick={() => setFutureSpaceBars(bars)}
                style={{
                  padding: "2px 5px",
                  fontSize: "9px",
                  fontWeight: 800,
                  borderRadius: "3px",
                  border: "none",
                  cursor: "pointer",
                  background: futureSpaceBars === bars ? "#6366f1" : "transparent",
                  color: futureSpaceBars === bars ? "#fff" : "#94a3b8",
                }}
              >
                +{bars}
              </button>
            ))}
          </div>

          {/* Price Scale Controls & Fullscreen */}
          <button
            onClick={() => setLogScale(!logScale)}
            style={{
              padding: "3px 6px",
              fontSize: "9px",
              fontWeight: 800,
              borderRadius: "4px",
              border: "1px solid rgba(255,255,255,0.1)",
              cursor: "pointer",
              background: logScale ? "#38bdf8" : "transparent",
              color: logScale ? "#000" : "#94a3b8",
            }}
            title="Toggle Logarithmic Price Scale"
          >
            LOG
          </button>
          <button
            onClick={() => setVolumeVisible(!volumeVisible)}
            style={{
              padding: "3px 6px",
              fontSize: "9px",
              fontWeight: 800,
              borderRadius: "4px",
              border: "1px solid rgba(255,255,255,0.1)",
              cursor: "pointer",
              background: volumeVisible ? "rgba(56,189,248,0.16)" : "transparent",
              color: volumeVisible ? "#38bdf8" : "#94a3b8",
            }}
            title="Toggle Volume Histogram"
          >
            VOL
          </button>
          <button
            onClick={() => setIsFullscreen(!isFullscreen)}
            style={{
              padding: "3px 7px",
              fontSize: "10px",
              fontWeight: 800,
              borderRadius: "4px",
              border: "1px solid rgba(255,255,255,0.12)",
              cursor: "pointer",
              background: isFullscreen ? "#ef4444" : "rgba(255,255,255,0.06)",
              color: "#fff",
            }}
            title={isFullscreen ? "Exit Fullscreen Chart" : "Expand Chart Fullscreen"}
          >
            {isFullscreen ? "✕ Exit" : "⛶ Full"}
          </button>
        </div>
      </div>

      {/* Interactive OHLC Readout & Draw Prompt Overlay */}
      <div
        style={{
          display: "flex",
          justifyContent: "space-between",
          alignItems: "center",
          flexWrap: "wrap",
          gap: "8px",
          padding: "4px 12px",
          background: "#080b11",
          borderBottom: "1px solid rgba(255,255,255,0.04)",
          fontFamily: "var(--font-mono)",
          fontSize: "10px",
        }}
      >
        <div style={{ display: "flex", gap: "10px", flexWrap: "wrap", alignItems: "center" }}>
          <strong style={{ color: "#e2e8f0" }}>{symbol} ({timeframe.toUpperCase()})</strong>
          {activeBar && (
            <>
              <span style={{ color: "#94a3b8" }}>
                O <strong style={{ color: "#f8fafc" }}>{activeBar.open.toFixed(decimals)}</strong>
              </span>
              <span style={{ color: "#94a3b8" }}>
                H <strong style={{ color: "#34d399" }}>{activeBar.high.toFixed(decimals)}</strong>
              </span>
              <span style={{ color: "#94a3b8" }}>
                L <strong style={{ color: "#f87171" }}>{activeBar.low.toFixed(decimals)}</strong>
              </span>
              <span style={{ color: "#94a3b8" }}>
                C{" "}
                <strong style={{ color: barChgPct >= 0 ? "#34d399" : "#f87171" }}>
                  {activeBar.close.toFixed(decimals)} ({barChgPct >= 0 ? "+" : ""}
                  {barChgPct.toFixed(2)}%)
                </strong>
              </span>
              <span style={{ color: "#64748b" }}>
                Vol <strong>{Math.round(activeBar.volume)}</strong>
              </span>
            </>
          )}
        </div>

        <div style={{ color: drawTool !== "explore" ? "#fbbf24" : "#64748b", fontWeight: drawTool !== "explore" ? 700 : 500 }}>
          {drawTool === "trendline"
            ? pendingAnchor
              ? "📍 Click 2nd point on chart (or right future space) to complete trendline..."
              : "📍 Click 1st anchor point on chart to start trendline..."
            : drawTool === "hline"
            ? "📍 Click any price level to pin Horizontal Support/Resistance line..."
            : "Wheel/Pinch: Zoom • Drag Price Axis: Scale • Drag Chart: Pan • IST (UTC+5:30)"}
        </div>
      </div>

      {/* Main Chart Canvas */}
      <div
        ref={chartContainerRef}
        style={{
          width: "100%",
          flex: 1,
          minHeight: isFullscreen ? "400px" : "340px",
          position: "relative",
          cursor: drawTool !== "explore" ? "crosshair" : "grab",
        }}
      />
    </div>
  );
};
