import { Chart, type ChartConfiguration } from "chart.js/auto";
import { useEffect, useRef } from "react";
import { useCssVar } from "../useCssVar";

export interface ScatterPoint {
  x: number;
  y: number;
}

/** Streudiagramm über Chart.js -- Farben zur Laufzeit aus CSS-Custom-Properties
 * gelesen (useCssVar), damit Theme-Wechsel automatisch übernommen wird. */
export function ScatterChart({ points, xLabel, yLabel }: { points: ScatterPoint[]; xLabel: string; yLabel: string }) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const chartRef = useRef<Chart | null>(null);
  const accent = useCssVar("--accent");
  const border = useCssVar("--border");
  const textMuted = useCssVar("--text-muted");

  useEffect(() => {
    if (!canvasRef.current) return;
    chartRef.current?.destroy();

    const config: ChartConfiguration = {
      type: "scatter",
      data: {
        datasets: [
          {
            label: "Übergänge",
            data: points,
            backgroundColor: `${accent}99`,
            borderColor: accent,
          },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: {
            title: { display: true, text: xLabel, color: textMuted },
            grid: { color: border },
            ticks: { color: textMuted },
          },
          y: {
            title: { display: true, text: yLabel, color: textMuted },
            grid: { color: border },
            ticks: { color: textMuted },
          },
        },
      },
    };
    chartRef.current = new Chart(canvasRef.current, config);
    return () => chartRef.current?.destroy();
  }, [points, xLabel, yLabel, accent, border, textMuted]);

  return <canvas ref={canvasRef} role="img" aria-label={`Streudiagramm ${xLabel} gegen ${yLabel}`} />;
}
