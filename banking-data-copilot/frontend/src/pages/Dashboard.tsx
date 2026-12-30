import { useSearchParams } from "react-router-dom";
import { Chart } from "../components/Chart";
import { DataTable } from "../components/DataTable";
import { Button, cx, Findings, KpiStrip, Notice, PageHead, Panel, Select, Skeleton } from "../components/ui";
import { useApi } from "../lib/api";
import type { Panel as Data } from "../lib/types";

const TEXT = {
  overview: ["Overview", "Balances, activity, risk and profit across the bank."],
  customers: ["Customers", "Who the customers are, who leaves, and what they are worth."],
  loans: ["Loans", "Lending volume, defaults and late payments."],
  transactions: ["Transactions", "Payment activity by type, channel and category, and card use."],
} as const;
const MONTHS = [3, 6, 12, 24, 36], REGIONS = ["North", "South", "East", "West", "Central"];

/** All four analytics pages share this layout; the API decides their content. */
export function Dashboard({ page }: { page: keyof typeof TEXT }) {
  const [q, setQ] = useSearchParams();
  const months = MONTHS.includes(Number(q.get("months"))) ? Number(q.get("months")) : 12;
  const region = REGIONS.includes(q.get("region") ?? "") ? q.get("region")! : "";
  const { data, error, loading, reload } = useApi<Data>(`/api/dashboard/${page}?months=${months}${region ? `&region=${region}` : ""}`);
  const set = (k: string, v: string) => setQ((p) => { if (v) p.set(k, v); else p.delete(k); return p; }, { replace: true });
  const [title, sub] = TEXT[page];
  return (
    <div className="mx-auto max-w-[88rem] px-4 py-6 sm:px-6">
      <PageHead title={title} action={
        <div className="flex flex-wrap gap-3">
          <Select label="Period" value={months} onChange={(e) => set("months", e.target.value)}>{MONTHS.map((m) => <option key={m} value={m}>Last {m} months</option>)}</Select>
          <Select label="Region" value={region} onChange={(e) => set("region", e.target.value)}><option value="">All regions</option>{REGIONS.map((r) => <option key={r}>{r}</option>)}</Select>
        </div>}>{sub}</PageHead>
      {error && <div className="mb-4"><Notice tone="bad" action={<Button onClick={reload}>Try again</Button>}>{error}</Notice></div>}
      {!data ? !error && <Skeleton /> : (
        <div className={cx("space-y-4 transition-opacity", loading && "opacity-50")} aria-busy={loading}>
          {!!data.kpis?.length && <KpiStrip items={data.kpis} />}
          {!!data.findings.length && <Panel title="What stands out"><Findings items={data.findings} /></Panel>}
          {data.charts[0] && <Panel><Chart spec={data.charts[0]} height={290} /></Panel>}
          <div className="grid gap-4 lg:grid-cols-2">
            {data.charts.slice(1).map((c, i, all) => <Panel key={c.title} className={cx(all.length % 2 === 1 && i === all.length - 1 && "lg:col-span-2")}><Chart spec={c} /></Panel>)}
          </div>
          {data.tables.map((t) => <Panel key={t.title} title={t.title}><DataTable columns={t.columns} rows={t.rows} caption={t.title} /></Panel>)}
        </div>
      )}
    </div>
  );
}
