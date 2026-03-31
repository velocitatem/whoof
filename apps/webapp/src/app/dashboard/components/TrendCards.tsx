import { chartColors } from "@/components/dashboard/charts/chart-theme";

export type Driver = {
  feature: string;
  contribution: number;
  insight_text?: string | null;
};

export type TrendCardItem = {
  date: string;
  predicted_recovery: number;
  trend_label: string;
  drivers: Driver[];
};

function mergeDrivers(rows: TrendCardItem[]): Driver[] {
  const map = new Map<string, { sum: number; insight_text?: string | null }>();
  for (const row of rows) {
    for (const d of row.drivers) {
      const prev = map.get(d.feature);
      map.set(d.feature, {
        sum: (prev?.sum ?? 0) + d.contribution,
        insight_text: d.insight_text ?? prev?.insight_text,
      });
    }
  }
  return Array.from(map.entries())
    .map(([feature, v]) => ({
      feature,
      contribution: v.sum,
      insight_text: v.insight_text,
    }))
    .sort((a, b) => Math.abs(b.contribution) - Math.abs(a.contribution))
    .slice(0, 5);
}

export function TrendCards({ items }: { items: TrendCardItem[] }) {
  const notable = items.filter(
    (i) => i.trend_label === "peak" || i.trend_label === "valley"
  );
  if (notable.length === 0) {
    return (
      <p className="text-sm text-slate-500">
        No strong peaks or valleys in the current forecast window.
      </p>
    );
  }

  const groups: Array<{ label: string; rows: TrendCardItem[] }> = [];
  for (const row of notable) {
    const last = groups[groups.length - 1];
    if (last && last.label === row.trend_label) {
      last.rows.push(row);
    } else {
      groups.push({ label: row.trend_label, rows: [row] });
    }
  }

  return (
    <ul className="flex flex-col gap-3">
      {groups.map((g, idx) => {
        const scores = g.rows.map((r) => r.predicted_recovery);
        const minS = Math.min(...scores);
        const maxS = Math.max(...scores);
        const start = g.rows[0].date;
        const end = g.rows[g.rows.length - 1].date;
        const rangeLabel = start === end ? start : `${start} - ${end}`;
        const merged = mergeDrivers(g.rows);
        const isPeak = g.label === "peak";
        return (
          <li
            key={`${g.label}-${idx}-${start}`}
            className={`rounded-xl border px-4 py-3 ${
              isPeak
                ? "border-emerald-200 bg-emerald-50/80"
                : "border-rose-200 bg-rose-50/80"
            }`}
          >
            <div className="flex items-baseline justify-between gap-2">
              <span className="font-medium text-slate-900">{rangeLabel}</span>
              <span
                className="text-xs font-semibold uppercase tracking-wide"
                style={{
                  color: isPeak ? chartColors.ok : chartColors.bad,
                }}
              >
                {g.label}
                {g.rows.length > 1 ? ` (${g.rows.length}d)` : ""}
              </span>
            </div>
            <p className="mt-1 text-2xl font-semibold tabular-nums text-slate-700">
              {g.rows.length > 1
                ? `${minS.toFixed(1)} - ${maxS.toFixed(1)}`
                : g.rows[0].predicted_recovery.toFixed(1)}
            </p>
            <ul className="mt-2 space-y-1 text-xs text-slate-600">
              {merged.map((d) => (
                <li key={d.feature}>
                  <span className="font-medium text-slate-800">{d.feature}</span>{" "}
                  <span className="text-slate-500">
                    ({d.contribution.toFixed(2)})
                  </span>
                  {d.insight_text ? (
                    <span className="block text-slate-500">{d.insight_text}</span>
                  ) : null}
                </li>
              ))}
            </ul>
          </li>
        );
      })}
    </ul>
  );
}
