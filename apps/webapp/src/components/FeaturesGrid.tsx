import { getLocale } from "@/libs/locales";

export default function FeaturesGrid() {
  const { common } = getLocale("en");

  return (
    <section className="border-t border-[var(--panel-edge)] px-4 py-20">
      <div className="mx-auto max-w-6xl">
        <h2 className="text-center font-[family-name:var(--font-display)] text-2xl font-semibold uppercase tracking-[0.2em] text-[var(--text-primary)] md:text-3xl">
          {common.features.title}
        </h2>
        <div className="mt-14 grid gap-5 sm:grid-cols-2 lg:grid-cols-3">
          {common.features.items.map((feature, index) => (
            <div
              key={index}
              className="cyber-panel cyber-panel--accent relative overflow-hidden p-6 transition hover:border-[rgba(13,148,136,0.35)]"
            >
              <span className="font-mono text-[10px] text-[var(--text-muted)]">0{index + 1}</span>
              <h3 className="mt-3 font-[family-name:var(--font-display)] text-lg font-semibold text-[var(--text-primary)]">
                {feature.title}
              </h3>
              <p className="mt-2 text-sm leading-relaxed text-[var(--text-muted)]">{feature.description}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
