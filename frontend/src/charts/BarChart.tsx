import { Chart, type ChartConfiguration } from "chart.js/auto";
import { useEffect, useRef } from "react";
import { useCssVar } from "../useCssVar";

/** Horizontale Verteilungsbalken. Wenn `signed` gesetzt ist, färben negative
 * Werte in --danger statt --accent (z. B. "Leistung unter etabliert"). */
export function HorizontalBarChart({
  labels, values, signed = false,
}: {
  labels: string[];
  values: number[];
  signed?: boolean;
}) {
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const chartRef = useRef<Chart | null>(null);
  const accent = useCssVar("--accent");
  const danger = useCssVar("--danger");
  const border = useCssVar("--border");
  const textMuted = useCssVar("--text-muted");
  const text = useCssVar("--text");

  useEffect(() => {
    if (!canvasRef.current) return;
    chartRef.current?.destroy();

    const colors = signed ? values.map((v) => (v < 0 ? danger : accent)) : accent;

    const config: ChartConfiguration = {
      type: "bar",
      data: { labels, datasets: [{ data: values, backgroundColor: colors }] },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: { legend: { display: false } },
        scales: {
          x: { grid: { color: border }, ticks: { color: textMuted } },
          y: { grid: { display: false }, ticks: { color: text } },
        },
      },
    };
    chartRef.current = new Chart(canvasRef.current, config);
    return () => chartRef.current?.destroy();
  }, [labels, values, signed, accent, danger, border, textMuted, text]);

  return <canvas ref={canvasRef} role="img" aria-label="Verteilungsbalken" />;
}
