"use client";

import {
  CartesianGrid,
  Line,
  LineChart,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { axisProps, chartColors, tooltipStyle } from "@/components/dashboard/charts/chart-theme";

export type ForecastPoint = {
  date: string;
  predicted_recovery: number;
  trend_label?: string;
  confidence_lower?: number | null;
  confidence_upper?: number | null;
};

type ForecastHeroProps = {
  items: ForecastPoint[];
};

export function ForecastHero({ items }: ForecastHeroProps) {
  const chartData = items.map((it) => ({
    date: it.date.slice(5),
    pred: it.predicted_recovery,
    trend: it.trend_label ?? "",
  }));

  const today = new Date().toISOString().slice(5, 10);

  return (
    <div className="w-full rounded-2xl border border-slate-200/80 bg-white p-4 shadow-sm">
      <h2 className="mb-4 font-[family-name:var(--font-display)] text-lg font-semibold text-slate-900">
        Recovery forecast
      </h2>
      <div className="h-[320px] w-full">
        <ResponsiveContainer width="100%" height="100%">
          <LineChart data={chartData} margin={{ top: 8, right: 8, left: 0, bottom: 0 }}>
            <CartesianGrid stroke={chartColors.grid} vertical={false} />
            <XAxis dataKey="date" {...axisProps} />
            <YAxis domain={[0, 100]} {...axisProps} tickCount={6} />
            <Tooltip contentStyle={tooltipStyle} formatter={(v: number) => [v?.toFixed(1), "Recovery"]} />
            <ReferenceLine y={66} stroke={chartColors.ok} strokeDasharray="4 4" />
            <ReferenceLine y={33} stroke={chartColors.bad} strokeDasharray="4 4" />
            <Line
              type="monotone"
              dataKey="pred"
              stroke={chartColors.accent}
              strokeWidth={2}
              dot={(props) => {
                const t = chartData[props.index]?.trend;
                if (t === "peak")
                  return <circle cx={props.cx} cy={props.cy} r={5} fill={chartColors.ok} />;
                if (t === "valley")
                  return <circle cx={props.cx} cy={props.cy} r={5} fill={chartColors.bad} />;
                return <circle cx={props.cx} cy={props.cy} r={0} />;
              }}
            />
          </LineChart>
        </ResponsiveContainer>
      </div>
      <p className="mt-2 text-[11px] text-slate-400">Reference 66 / 33. Today: {today}</p>
    </div>
  );
}
