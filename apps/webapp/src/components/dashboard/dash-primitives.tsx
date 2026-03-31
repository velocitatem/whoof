import { cn } from "@/lib/cn";

export function DashCard({ className, children }: { className?: string; children: React.ReactNode }) {
  return (
    <div
      className={cn(
        "rounded-2xl border border-slate-200/90 bg-white p-6 shadow-[0_1px_3px_rgba(15,23,42,0.06)]",
        className
      )}
    >
      {children}
    </div>
  );
}

export function DashInset({ className, children }: { className?: string; children: React.ReactNode }) {
  return (
    <div className={cn("rounded-xl border border-slate-100 bg-slate-50/80 p-4", className)}>{children}</div>
  );
}

export function DashSectionHeader({
  id,
  eyebrow,
  title,
  description,
  className,
}: {
  id?: string;
  eyebrow?: string;
  title: string;
  description?: string;
  className?: string;
}) {
  const headingId = id ? `${id}-heading` : undefined;
  return (
    <div className={cn("scroll-mt-28", className)} {...(id ? { id } : {})}>
      {eyebrow ? (
        <p className="text-[11px] font-semibold uppercase tracking-[0.2em] text-teal-700/90">{eyebrow}</p>
      ) : null}
      <h2 id={headingId} className="mt-1 text-xl font-semibold tracking-tight text-slate-900">
        {title}
      </h2>
      {description ? <p className="mt-2 max-w-2xl text-sm leading-relaxed text-slate-600">{description}</p> : null}
    </div>
  );
}

export function KpiTile({
  label,
  value,
  hint,
  tone = "neutral",
}: {
  label: string;
  value: React.ReactNode;
  hint?: string;
  tone?: "neutral" | "ok" | "warn" | "bad";
}) {
  const toneRing =
    tone === "ok"
      ? "ring-emerald-500/15"
      : tone === "warn"
        ? "ring-amber-500/15"
        : tone === "bad"
          ? "ring-rose-500/15"
          : "ring-slate-200/80";
  return (
    <div className={cn("rounded-2xl border border-slate-200/90 bg-white p-5 shadow-sm ring-1", toneRing)}>
      <p className="text-xs font-medium uppercase tracking-wider text-slate-500">{label}</p>
      <div className="mt-2 text-2xl font-semibold tabular-nums tracking-tight text-slate-900">{value}</div>
      {hint ? <p className="mt-2 text-xs text-slate-500">{hint}</p> : null}
    </div>
  );
}
