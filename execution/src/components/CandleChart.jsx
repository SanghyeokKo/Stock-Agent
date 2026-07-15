import { useEffect, useRef } from "react";
import { createChart, CrosshairMode } from "lightweight-charts";

// 한국식 캔들: 상승 적색 / 하락 청색
const UP = "#e0483d", DOWN = "#3d7de0";

export default function CandleChart({ candles }) {
  const containerRef = useRef(null);
  const chartRef = useRef(null);

  useEffect(() => {
    if (!containerRef.current) return;

    const chart = createChart(containerRef.current, {
      autoSize: true,
      layout: {
        background: { color: "transparent" },
        textColor: "#8b95a5",
        fontFamily: "'IBM Plex Mono', monospace",
        fontSize: 11,
      },
      grid: {
        vertLines: { color: "#1a212b" },
        horzLines: { color: "#1a212b" },
      },
      crosshair: { mode: CrosshairMode.Normal },
      rightPriceScale: { borderColor: "#232a34" },
      timeScale: { borderColor: "#232a34", rightOffset: 4 },
    });
    chartRef.current = chart;

    const candleSeries = chart.addCandlestickSeries({
      upColor: UP, downColor: DOWN,
      borderUpColor: UP, borderDownColor: DOWN,
      wickUpColor: UP, wickDownColor: DOWN,
    });

    const volumeSeries = chart.addHistogramSeries({
      priceFormat: { type: "volume" },
      priceScaleId: "vol",
    });
    chart.priceScale("vol").applyOptions({
      scaleMargins: { top: 0.82, bottom: 0 },   // 하단 18%만 거래량
    });

    if (candles?.length) {
      candleSeries.setData(candles);
      volumeSeries.setData(candles.map((c) => ({
        time: c.time,
        value: c.volume,
        color: c.close >= c.open ? "rgba(224,72,61,0.35)" : "rgba(61,125,224,0.35)",
      })));
      chart.timeScale().fitContent();
    }

    return () => chart.remove();
  }, [candles]);

  return <div ref={containerRef} className="w-full h-[380px]" />;
}
