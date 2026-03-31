import { DashCard } from "@/components/dashboard/dash-primitives";

export type MlMetricsPayload = {
  model_name: string | null;
  model_version: string | null;
  trained_at: string | null;
  last_trained_at: string | null;
  metrics: Record<string, number | string | null> | null;
};

function fmt(n: number | null | undefined, digits = 3): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  return n.toFixed(digits);
}

function row(label: string, value: string) {
  return (
    <div className="flex justify-between gap-4 border-b border-slate-100 py-2 text-sm last:border-0">
      <span className="text-slate-600">{label}</span>
      <span className="font-medium tabular-nums text-slate-900">{value}</span>
    </div>
  );
}

export function MetricsPanel({ data }: { data: MlMetricsPayload | null }) {
  if (!data?.model_name || !data.metrics) {
    return (
      <DashCard>
        <p className="text-sm text-slate-500">
          No trained model yet. Run retrain or the pipeline after you have enough daily data.
        </p>
      </DashCard>
    );
  }

  const m = data.metrics;
  return (
    <DashCard>
      <div className="space-y-1">
        {row("Model", `${data.model_name} ${data.model_version ?? ""}`.trim())}
        {data.trained_at ? row("Trained at (registry)", data.trained_at) : null}
        {data.last_trained_at ? row("Last pipeline train", data.last_trained_at) : null}
        {row("Training rows", fmt(m.rows as number | undefined, 0))}
        {row("Train split rows", fmt(m.train_rows as number | undefined, 0))}
        {row("Test split rows", fmt(m.test_rows as number | undefined, 0))}
        {typeof m.model_kind === "string"
          ? row("Selected estimator", m.model_kind)
          : null}
        {row("Ridge holdout MAE", fmt(m.ridge_holdout_mae as number | undefined))}
        {row("GBR holdout MAE", fmt(m.gbr_holdout_mae as number | undefined))}
        {row("Train MAE", fmt(m.train_mae as number | undefined))}
        {row("Test MAE (eval)", fmt(m.test_mae as number | undefined))}
        {row("Train RMSE", fmt(m.train_rmse as number | undefined))}
        {row("Test RMSE (eval)", fmt(m.test_rmse as number | undefined))}
        {row("Train R²", fmt(m.train_r2 as number | undefined, 4))}
        {row("Test R² (eval)", fmt(m.test_r2 as number | undefined, 4))}
        {row("Residual std (holdout)", fmt(m.residual_std as number | undefined))}
      </div>
    </DashCard>
  );
}
