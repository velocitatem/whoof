import Link from "next/link";
import { getLocale } from "@/libs/locales";

export default function Footer() {
  const { common } = getLocale("en");

  return (
    <footer className="border-t border-[var(--panel-edge)] bg-white/90">
      <div className="mx-auto grid max-w-6xl gap-10 px-4 py-14 md:grid-cols-3">
        <div>
          <h3 className="font-[family-name:var(--font-display)] text-sm font-semibold uppercase tracking-[0.2em] text-[var(--text-primary)]">
            {common.footer.brand}
          </h3>
          <p className="mt-3 max-w-xs text-sm leading-relaxed text-[var(--text-muted)]">{common.footer.description}</p>
        </div>
        <div>
          <h4 className="font-mono text-[10px] uppercase tracking-[0.35em] text-[var(--accent)]">{common.footer.legal.title}</h4>
          <ul className="mt-4 space-y-2 text-sm">
            <li>
              <Link className="text-[var(--text-muted)] hover:text-[var(--text-primary)]" href="/privacy-policy">
                {common.footer.legal.privacyPolicy}
              </Link>
            </li>
            <li>
              <Link className="text-[var(--text-muted)] hover:text-[var(--text-primary)]" href="/tos">
                {common.footer.legal.termsOfService}
              </Link>
            </li>
          </ul>
        </div>
        <div>
          <h4 className="font-mono text-[10px] uppercase tracking-[0.35em] text-[var(--accent)]">{common.footer.company.title}</h4>
          <ul className="mt-4 space-y-2 text-sm">
            <li>
              <Link className="text-[var(--text-muted)] hover:text-[var(--text-primary)]" href="/blog">
                {common.footer.company.blog}
              </Link>
            </li>
            <li>
              <Link className="text-[var(--text-muted)] hover:text-[var(--text-primary)]" href="/dashboard">
                {common.footer.company.dashboard}
              </Link>
            </li>
          </ul>
        </div>
      </div>
      <div className="border-t border-[var(--panel-edge)] py-6 text-center">
        <p className="font-mono text-[10px] uppercase tracking-[0.25em] text-[var(--text-muted)]">{common.footer.copyright}</p>
      </div>
    </footer>
  );
}
