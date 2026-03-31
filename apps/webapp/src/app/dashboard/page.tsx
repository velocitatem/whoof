import Link from "next/link";
import { runPipelineAction } from "./actions";
import { AdvicePanel, type InsightItem } from "./components/AdvicePanel";
import { ForecastHero, type ForecastPoint } from "./components/ForecastHero";
import { TrendCards, type TrendCardItem } from "./components/TrendCards";
import { MetricsPanel, type MlMetricsPayload } from "./components/MetricsPanel";
import { DashCard, DashSectionHeader } from "@/components/dashboard/dash-primitives";

type ForecastPayload = {
  count: number;
  items: Array<{
    date: string;
    horizon_days: number;
    predicted_recovery: number;
    valley_risk: number;
    risk_level: string;
    trend_label?: string;
    confidence_lower?: number | null;
    confidence_upper?: number | null;
    drivers?: Array<{
      rank: number;
      feature: string;
      contribution: number;
      direction: string;
      rationale?: string | null;
      insight_text?: string | null;
    }>;
  }>;
};

type InsightsPayload = {
  items: InsightItem[];
};

function backendBaseUrl() {
  return process.env.NEXT_PUBLIC_BACKEND_URL ?? "http://localhost:9812";
}

async function fetchJson<T>(path: string): Promise<T | null> {
  try {
    const response = await fetch(`${backendBaseUrl()}${path}`, { cache: "no-store" });
    if (!response.ok) return null;
    return (await response.json()) as T;
  } catch {
    return null;
  }
}

export default async function DashboardPage({
  searchParams,
}: {
  searchParams?: Promise<Record<string, string | string[] | undefined>>;
}) {
  const sp = (await searchParams) ?? {};
  const googleStatus = typeof sp.google_status === "string" ? sp.google_status : null;
  const googleMessage = typeof sp.google_message === "string" ? sp.google_message : null;
  const whoopStatus = typeof sp.whoop_status === "string" ? sp.whoop_status : null;
  const whoopMessage = typeof sp.whoop_message === "string" ? sp.whoop_message : null;
  const jobStatus = typeof sp.job_status === "string" ? sp.job_status : null;
  const jobMessage = typeof sp.job_message === "string" ? sp.job_message : null;

  const [health, google, whoop, forecast, insights, mlMetrics] = await Promise.all([
    fetchJson<{ status: string }>("/health"),
    fetchJson<{ connected: boolean }>("/auth/google/status"),
    fetchJson<{ connected: boolean; source?: string }>("/auth/whoop/status"),
    fetchJson<ForecastPayload>("/forecast?days=14"),
    fetchJson<InsightsPayload>("/insights?days=14"),
    fetchJson<MlMetricsPayload>("/ml/metrics"),
  ]);

  const forecastItems: ForecastPoint[] =
    forecast?.items?.map((i) => ({
      date: i.date,
      predicted_recovery: i.predicted_recovery,
      trend_label: i.trend_label,
      confidence_lower: i.confidence_lower,
      confidence_upper: i.confidence_upper,
    })) ?? [];

  const trendItems: TrendCardItem[] =
    forecast?.items?.map((i) => ({
      date: i.date,
      predicted_recovery: i.predicted_recovery,
      trend_label: i.trend_label ?? "stable",
      drivers: (i.drivers ?? []).map((d) => ({
        feature: d.feature,
        contribution: d.contribution,
        insight_text: d.insight_text,
      })),
    })) ?? [];

  const adviceItems: InsightItem[] = insights?.items ?? [];

  const webapp = process.env.NEXT_PUBLIC_WEBAPP_URL ?? "http://localhost:3000";

  return (
    <div className="flex flex-col gap-10">
      <header className="space-y-2">
        <p className="text-xs font-semibold uppercase tracking-[0.2em] text-teal-700">Whoof</p>
        <h1 className="font-[family-name:var(--font-display)] text-3xl font-bold tracking-tight text-slate-900">
          Recovery outlook
        </h1>
        <p className="max-w-2xl text-sm text-slate-600">
          Predicted recovery scores and where the next peaks and valleys may land.
        </p>
      </header>

      {(googleStatus || whoopStatus || jobStatus) && (
        <div className="rounded-xl border border-slate-200 bg-white px-4 py-3 text-sm text-slate-700">
          {googleStatus ? (
            <p>
              Google: {googleStatus}
              {googleMessage ? ` — ${googleMessage}` : ""}
            </p>
          ) : null}
          {whoopStatus ? (
            <p>
              WHOOP: {whoopStatus}
              {whoopMessage ? ` — ${whoopMessage}` : ""}
            </p>
          ) : null}
          {jobStatus ? (
            <p>
              Job: {jobStatus}
              {jobMessage ? ` — ${jobMessage}` : ""}
            </p>
          ) : null}
        </div>
      )}

      <section id="forecast" className="space-y-3">
        <DashSectionHeader
          title="Forecast"
          description="Model output for the next two weeks."
        />
        {forecastItems.length === 0 ? (
          <p className="text-sm text-slate-500">
            No predictions yet. Connect Google / WHOOP and run the pipeline.
          </p>
        ) : (
          <ForecastHero items={forecastItems} />
        )}
      </section>

      <section id="insights" className="space-y-3">
        <DashSectionHeader
          title="Peaks and valleys"
          description="Days where the forecast is locally highest or lowest."
        />
        <TrendCards items={trendItems} />
      </section>

      <section id="advice" className="space-y-3">
        <DashSectionHeader
          title="What to do"
          description="Plain-language guidance from the forecast trajectory."
        />
        <AdvicePanel items={adviceItems} />
      </section>

      <section id="ml-metrics" className="space-y-3">
        <DashSectionHeader
          title="Model training and evaluation"
          description="Holdout metrics from the latest recovery forecast model (Ridge vs regularized GBR, best holdout MAE wins; 80/20 chronological split)."
        />
        <MetricsPanel data={mlMetrics} />
      </section>

      <section id="controls" className="space-y-4">
        <DashSectionHeader title="Connections" description="OAuth and data refresh." />
        <DashCard>
          <div className="flex flex-col gap-3">
            <div className="flex flex-wrap items-center gap-3 text-sm">
              <span className="text-slate-600">API: {health?.status ?? "unknown"}</span>
              <span className="text-slate-600">Google: {google?.connected ? "connected" : "not connected"}</span>
              <span className="text-slate-600">WHOOP: {whoop?.connected ? "connected" : "not connected"}</span>
            </div>
            <div className="flex flex-wrap gap-2">
              <Link
                href={`${backendBaseUrl()}/auth/google/connect?return_to=${encodeURIComponent(`${webapp}/dashboard`)}`}
                className="inline-flex rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white"
              >
                Connect Google
              </Link>
              <Link
                href={`${backendBaseUrl()}/auth/whoop/connect?return_to=${encodeURIComponent(`${webapp}/dashboard`)}`}
                className="inline-flex rounded-lg bg-slate-900 px-4 py-2 text-sm font-medium text-white"
              >
                Connect WHOOP
              </Link>
              <form action={runPipelineAction}>
                <input type="hidden" name="forecast_days" value="14" />
                <button
                  type="submit"
                  className="inline-flex rounded-lg border border-slate-300 bg-white px-4 py-2 text-sm font-medium text-slate-800"
                >
                  Refresh pipeline
                </button>
              </form>
            </div>
          </div>
        </DashCard>
      </section>
    </div>
  );
}
