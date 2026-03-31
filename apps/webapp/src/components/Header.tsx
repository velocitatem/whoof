import Link from "next/link";
import { getLocale } from "@/libs/locales";

export default function Header() {
  const { common } = getLocale("en");

  return (
    <header className="sticky top-0 z-40 border-b border-[var(--panel-edge)] bg-white/90 backdrop-blur-md">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-6 px-4 py-4">
        <Link
          href="/"
          className="font-[family-name:var(--font-display)] text-lg font-semibold tracking-[0.18em] text-[var(--text-primary)]"
        >
          <span className="text-[var(--accent)]">/</span>
          {common.header.brand}
        </Link>
        <nav className="hidden items-center gap-8 md:flex">
          <Link className="text-xs font-medium uppercase tracking-[0.2em] text-[var(--text-muted)] hover:text-[var(--accent)]" href="/">
            {common.header.nav.home}
          </Link>
          <Link className="text-xs font-medium uppercase tracking-[0.2em] text-[var(--text-muted)] hover:text-[var(--accent)]" href="/dashboard">
            {common.header.nav.dashboard}
          </Link>
          <Link className="text-xs font-medium uppercase tracking-[0.2em] text-[var(--text-muted)] hover:text-[var(--accent)]" href="/blog">
            {common.header.nav.blog}
          </Link>
        </nav>
        <Link
          className="cyber-btn-ghost rounded-sm px-4 py-2 text-xs font-medium uppercase tracking-[0.15em]"
          href="/login"
        >
          {common.header.actions.signIn}
        </Link>
      </div>
    </header>
  );
}
