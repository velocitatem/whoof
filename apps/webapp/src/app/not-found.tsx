import Link from "next/link";

export default function NotFound() {
  return (
    <div className="marketing-bg flex min-h-screen flex-col items-center justify-center px-4">
      <div className="cyber-panel cyber-panel--accent max-w-md p-10 text-center">
        <p className="font-mono text-[10px] uppercase tracking-[0.4em] text-[var(--bad)]">404</p>
        <h2 className="mt-4 font-[family-name:var(--font-display)] text-2xl font-semibold text-[var(--text-primary)]">Not found</h2>
        <p className="mt-3 text-sm text-[var(--text-muted)]">The requested resource is not in this mesh.</p>
        <Link className="cyber-btn-primary mt-8 inline-flex px-6 py-3" href="/">
          Return home
        </Link>
      </div>
    </div>
  );
}
