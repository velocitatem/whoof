"use client";

export default function Error({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <div className="marketing-bg flex min-h-screen flex-col items-center justify-center px-4">
      <div className="cyber-panel cyber-panel--accent max-w-lg p-10">
        <p className="font-mono text-[10px] uppercase tracking-[0.4em] text-[var(--warn)]">Error</p>
        <h2 className="mt-4 font-[family-name:var(--font-display)] text-2xl font-semibold text-[var(--text-primary)]">
          Something went wrong
        </h2>
        <p className="mt-3 font-mono text-sm text-[var(--text-muted)]">{error.message || "An unexpected error occurred"}</p>
        <button className="cyber-btn-primary mt-8 px-6 py-3" type="button" onClick={() => reset()}>
          Try again
        </button>
      </div>
    </div>
  );
}
