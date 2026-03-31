import Link from "next/link";
import ClientClock from "@/components/dashboard/ClientClock";
import {
  NavIconChart,
  NavIconHome,
  NavIconLink,
  NavIconPlay,
  NavIconTrend,
} from "@/components/dashboard/nav-icons";
import { cn } from "@/lib/cn";

const pageSections = [
  { href: "#forecast", label: "Forecast", Icon: NavIconTrend },
  { href: "#insights", label: "Peaks / valleys", Icon: NavIconChart },
  { href: "#advice", label: "Advice", Icon: NavIconChart },
  { href: "#controls", label: "Connect", Icon: NavIconPlay },
] as const;

const externalLinks = [
  { href: "/login", label: "Account", Icon: NavIconLink },
  { href: "/", label: "Home", Icon: NavIconHome },
] as const;

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  return (
    <div className="relative flex min-h-screen bg-gradient-to-br from-slate-50 via-white to-teal-50/30 text-slate-900">
      <aside className="relative hidden w-64 shrink-0 flex-col border-r border-slate-200/80 bg-white/80 shadow-[4px_0_24px_rgba(15,23,42,0.04)] backdrop-blur-xl md:flex">
        <div className="border-b border-slate-100 px-5 py-6">
          <Link href="/dashboard" className="group flex items-center gap-3">
            <span className="flex h-10 w-10 items-center justify-center rounded-2xl bg-gradient-to-br from-teal-600 to-teal-700 text-sm font-bold text-white shadow-md shadow-teal-600/25">
              W
            </span>
            <span>
              <span className="block font-[family-name:var(--font-display)] text-base font-bold tracking-tight text-slate-900">
                Whoof
              </span>
              <span className="text-xs font-medium text-slate-500">Recovery</span>
            </span>
          </Link>
        </div>

        <nav className="flex flex-1 flex-col gap-8 overflow-y-auto px-3 py-5" aria-label="Dashboard">
          <div>
            <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-400">Sections</p>
            <ul className="flex flex-col gap-1">
              {pageSections.map((item) => (
                <li key={item.href}>
                  <a
                    href={item.href}
                    className="group flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-900"
                  >
                    <item.Icon className="text-slate-400 transition group-hover:text-teal-600" />
                    {item.label}
                  </a>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <p className="mb-2 px-3 text-[10px] font-semibold uppercase tracking-[0.22em] text-slate-400">Links</p>
            <ul className="flex flex-col gap-1">
              {externalLinks.map((item) => (
                <li key={item.href}>
                  <Link
                    href={item.href}
                    className="group flex items-center gap-3 rounded-xl px-3 py-2.5 text-sm font-medium text-slate-600 transition hover:bg-slate-100 hover:text-slate-900"
                  >
                    <item.Icon className="text-slate-400 transition group-hover:text-teal-600" />
                    {item.label}
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        </nav>
      </aside>

      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 border-b border-slate-200/80 bg-white/85 px-4 py-3 backdrop-blur-xl">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3">
            <div className="flex min-w-0 items-center gap-3">
              <Link href="/dashboard" className="font-[family-name:var(--font-display)] text-sm font-bold text-teal-700 md:hidden">
                Whoof
              </Link>
              <div className="hidden h-6 w-px bg-slate-200 md:block" aria-hidden />
              <p className="hidden text-sm font-medium text-slate-600 md:block">Outlook</p>
            </div>
            <div className="ml-auto flex items-center gap-3">
              <ClientClock />
              <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-50 px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wide text-emerald-800 ring-1 ring-emerald-200/80">
                <span className="h-1.5 w-1.5 rounded-full bg-emerald-500" />
                Live
              </span>
            </div>
          </div>
          <div className="mx-auto mt-3 flex max-w-6xl gap-2 overflow-x-auto pb-0.5 md:hidden" aria-label="Section shortcuts">
            {pageSections.map((item) => (
              <a
                key={item.href}
                href={item.href}
                className={cn(
                  "inline-flex shrink-0 items-center gap-1.5 rounded-full border border-slate-200 bg-white px-3 py-1.5 text-[11px] font-medium text-slate-600 shadow-sm"
                )}
              >
                <item.Icon className="h-3.5 w-3.5 text-teal-600" />
                {item.label}
              </a>
            ))}
          </div>
        </header>

        <main className="mx-auto w-full max-w-6xl flex-1 px-4 pb-16 pt-8 md:px-8">{children}</main>
      </div>
    </div>
  );
}
