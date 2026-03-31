export type InsightItem = {
  headline: string;
  body: string;
  kind: string;
  relevant_date: string;
  recommendation: string;
};

export function AdvicePanel({ items }: { items: InsightItem[] }) {
  if (!items.length) {
    return (
      <p className="text-sm text-slate-500">
        Run the pipeline to generate actionable insights.
      </p>
    );
  }
  return (
    <ul className="flex flex-col gap-3">
      {items.map((item) => (
        <li
          key={`${item.headline}-${item.relevant_date}`}
          className="rounded-xl border border-slate-200 bg-white px-4 py-3 shadow-sm"
        >
          <p className="font-[family-name:var(--font-display)] text-sm font-semibold text-slate-900">
            {item.headline}
          </p>
          <p className="mt-1 text-sm text-slate-600">{item.body}</p>
          <p className="mt-2 text-xs font-medium text-teal-700">{item.recommendation}</p>
          <p className="mt-1 text-[11px] text-slate-400">{item.relevant_date}</p>
        </li>
      ))}
    </ul>
  );
}
