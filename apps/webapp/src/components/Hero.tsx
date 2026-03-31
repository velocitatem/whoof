import Link from "next/link";
import { getLocale } from "@/libs/locales";

export default function Hero() {
  const { common } = getLocale("en");

  return (
    <section className="relative overflow-hidden px-4 pb-24 pt-20 md:pb-32 md:pt-28">
      <div className="pointer-events-none absolute inset-0 bg-[radial-gradient(ellipse_60%_40%_at_50%_0%,rgba(13,148,136,0.1),transparent)]" />
      <div className="relative mx-auto max-w-4xl text-center">
        <p className="font-mono text-[10px] uppercase tracking-[0.45em] text-[var(--accent)]">Signal layer / v1</p>
        <h1 className="mt-6 font-[family-name:var(--font-display)] text-4xl font-semibold leading-tight tracking-tight text-[var(--text-primary)] md:text-6xl">
          {common.hero.title}
        </h1>
        <p className="mx-auto mt-6 max-w-2xl text-base leading-relaxed text-[var(--text-muted)] md:text-lg">
          {common.hero.description}
        </p>
        <div className="mt-10 flex flex-wrap items-center justify-center gap-4">
          <Link
            href="/dashboard"
            className="cyber-btn-primary inline-flex min-w-[160px] items-center justify-center px-8 py-3.5"
          >
            {common.hero.actions.getStarted}
          </Link>
          <Link href="/blog" className="cyber-btn-ghost inline-flex min-w-[160px] items-center justify-center px-8 py-3.5">
            {common.hero.actions.learnMore}
          </Link>
        </div>
      </div>
    </section>
  );
}
