export default function LoginPage() {
  const backend = process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:9812";
  const webapp = process.env.NEXT_PUBLIC_WEBAPP_URL ?? "http://localhost:3000";
  const connectUrl = `${backend}/auth/google/connect?return_to=${encodeURIComponent(`${webapp}/dashboard`)}`;

  return (
    <div className="mx-auto max-w-xl space-y-6 px-4 py-16">
      <div className="cyber-panel p-8">
        <p className="font-mono text-[10px] uppercase tracking-[0.35em] text-[var(--accent)]">Auth / OAuth</p>
        <h1 className="mt-3 font-[family-name:var(--font-display)] text-3xl font-semibold tracking-tight text-[var(--text-primary)]">
          Connect Google
        </h1>
        <p className="mt-4 text-sm leading-relaxed text-[var(--text-muted)]">
          This app uses Google OAuth for Calendar and Gmail metadata ingestion. Connect once, then run pipeline
          jobs from the dashboard.
        </p>
        <a
          className="cyber-btn-primary mt-8 inline-flex items-center justify-center px-6 py-3 text-sm font-medium"
          href={connectUrl}
        >
          Continue with Google
        </a>
        <p className="mt-6 text-sm text-[var(--text-muted)]">
          Already connected?{" "}
          <a className="text-[var(--accent)] underline decoration-[var(--accent)]/40 underline-offset-4 hover:decoration-[var(--accent)]" href="/dashboard">
            Open dashboard
          </a>
        </p>
      </div>
    </div>
  );
}
