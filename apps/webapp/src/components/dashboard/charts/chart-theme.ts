export const chartColors = {
  accent: "#0d9488",
  violet: "#7c3aed",
  ok: "#059669",
  warn: "#d97706",
  bad: "#e11d48",
  muted: "rgba(15, 23, 42, 0.45)",
  grid: "rgba(15, 23, 42, 0.1)",
  text: "#0f172a",
} as const;

export const axisProps = {
  stroke: chartColors.muted,
  tick: { fill: chartColors.muted, fontSize: 10 },
  tickLine: false,
} as const;

export const tooltipStyle = {
  background: "rgba(255, 255, 255, 0.98)",
  border: "1px solid rgba(15, 23, 42, 0.1)",
  borderRadius: 6,
  fontSize: 12,
  boxShadow: "0 4px 14px rgba(15, 23, 42, 0.08)",
} as const;
