import { useState } from "react";
import { Chart } from "../components/Chart";
import { DataTable } from "../components/DataTable";
import { Tabs } from "../components/Tabs";
import { Button, cx, Findings, Notice, PageHead, Panel, Select, Skeleton } from "../components/ui";
import { useApi } from "../lib/api";
import type { Panel as Data } from "../lib/types";

const pct = (v: number) => `${(v * 100).toFixed(1)}%`, num = (v: number) => v.toLocaleString("en-US"), d3 = (v: number) => v.toFixed(3);
type Shown = [key: string, label: string, format: (v: never) => string, help: string];
const METRICS: Record<string, Shown[]> = {
  churn: [["roc_auc", "ROC AUC", d3, "0.5 is guessing, 1.0 is perfect"], ["pr_auc", "PR AUC", d3, "Compare with the share who left"], ["base_rate", "Share who left", pct, "In the test period"], ["lift_top_decile", "Lift, top 10%", ((v: number) => `${v.toFixed(1)}x`), "Churners found against random picks"]],
  clusters: [["clusters", "Clusters", num, "Chosen by silhouette score"], ["silhouette", "Silhouette", d3, "Near 0 means overlapping groups"], ["customers", "Customers", num, "Active, with full history"]],
  anomalies: [["flagged", "Purchases flagged", num, "Out of all card purchases scored"], ["precision", "Precision", pct, "Flags that were planted anomalies"], ["recall", "Recall", pct, "Planted anomalies that were found"], ["pr_auc", "PR AUC", d3, "Ranking quality, 1.0 is perfect"]],
  forecast: [["method", "Method chosen", String, "Lowest error in backtests"], ["mape", "Average error", ((v: number) => `${v.toFixed(1)}%`), "MAPE on months held out"], ["mape_last_value", "Simple guess error", ((v: number) => `${v.toFixed(1)}%`), "Repeating the last known value"]],
  eda: [],
};

function View({ kind, path }: { kind: string; path: string }) {
  const { data, error, loading, reload } = useApi<Data>(path);
  if (error && !data) return <Notice tone="bad" action={<Button onClick={reload}>Try again</Button>}>{error}</Notice>;
  if (!data) return <><p className="mb-4 text-sm text-muted">Training on the current data. The first load can take a few seconds.</p><Skeleton rows={1} /></>;
  const shown = METRICS[kind].filter(([k]) => data.metrics?.[k] != null);
  return (
    <div className={cx("space-y-4 transition-opacity", loading && "opacity-50")}>
      {shown.length > 0 && (
        <dl className="flex flex-wrap gap-px overflow-hidden rounded-lg border border-line bg-line">
          {shown.map(([k, label, f, help]) => <div key={k} className="min-w-44 flex-1 bg-white px-4 py-3.5"><dt className="text-sm text-muted">{label}</dt><dd className="mt-0.5 text-2xl font-semibold tracking-tight">{f(data.metrics![k] as never)}</dd><dd className="mt-1 text-xs text-muted">{help}</dd></div>)}
        </dl>
      )}
      <Panel title="What the numbers say"><Findings items={data.findings} /></Panel>
      <div className="grid gap-4 lg:grid-cols-2">{[...data.charts].sort((a, b) => Number(b.type === "heatmap") - Number(a.type === "heatmap")).map((c, i, all) => <Panel key={c.title} className={cx((c.type === "heatmap" || i === all.length - 1 && all.filter((x) => x.type !== "heatmap").length % 2 === 1) && "lg:col-span-2")}><Chart spec={c} height={300} /></Panel>)}</div>
      {data.tables.map((t) => <Panel key={t.title} title={t.title}><DataTable columns={t.columns} rows={t.rows} caption={t.title} /></Panel>)}
    </div>
  );
}

function Forecast() {
  const [s, set] = useState("deposit_balance");
  return (
    <div className="space-y-4">
      <Select label="Series" value={s} onChange={(e) => set(e.target.value)}><option value="deposit_balance">Deposit balance</option><option value="transaction_volume">Transaction volume</option><option value="card_spend">Credit card spend</option><option value="loan_disbursements">Loan disbursements</option></Select>
      <View kind="forecast" path={`/api/ds/forecast?series=${s}`} />
    </div>
  );
}

export const DataScience = () => (
  <div className="mx-auto max-w-[88rem] px-4 py-6 sm:px-6">
    <PageHead title="Data science">Models trained on the synthetic bank. Read every score as an estimate; the notes say how it was measured.</PageHead>
    <Tabs items={[{ id: "churn", label: "Churn prediction", body: <View kind="churn" path="/api/ds/churn" /> }, { id: "forecast", label: "Forecasts", body: <Forecast /> }, { id: "clusters", label: "Customer clusters", body: <View kind="clusters" path="/api/ds/clusters" /> },
      { id: "anomalies", label: "Anomalies", body: <View kind="anomalies" path="/api/ds/anomalies" /> }, { id: "explore", label: "Exploration", body: <View kind="eda" path="/api/ds/eda" /> }]} />
  </div>
);
