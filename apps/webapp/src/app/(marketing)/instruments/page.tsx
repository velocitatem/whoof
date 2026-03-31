import Link from "next/link";

export default async function Instruments() {
  return (
    <div className="mx-auto max-w-2xl px-4 py-16">
      <div className="cyber-panel p-8">
        <p className="font-mono text-[10px] uppercase tracking-[0.35em] text-amber-400/90">System</p>
        <h1 className="mt-3 font-[family-name:var(--font-display)] text-2xl font-semibold text-[var(--text-primary)]">
          Instruments
        </h1>
        <p className="mt-4 text-sm text-[var(--text-muted)]">
          This page is disabled while Supabase is removed from the frontend path.
        </p>
        <Link className="cyber-btn-ghost mt-6 inline-flex px-4 py-2 text-sm" href="/dashboard">
          Back to Dashboard
        </Link>
      </div>
    </div>
  );
}
