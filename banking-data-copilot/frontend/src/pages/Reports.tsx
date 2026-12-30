import { Download, Trash2 } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router-dom";
import { SqlCode } from "../components/Answer";
import { Tabs } from "../components/Tabs";
import { Button, cx, Notice, PageHead, Panel, Select } from "../components/ui";
import { download, post, remove, useApi } from "../lib/api";
import { size, when } from "../lib/format";
import type { AuditRow, HistoryRow, Report } from "../lib/types";

const TONE: Record<string, string> = { ok: "text-good", blocked: "text-bad", error: "text-bad", refused: "text-warn", clarify: "text-warn" };
const STATUS: Record<string, string> = { ok: "Answered", clarify: "Needs detail", refused: "Refused", error: "Failed", blocked: "Blocked" };
const EVENT: Record<string, string> = { question: "Question", sql_run: "SQL run", sql_validate: "SQL check", report: "Report created", export_csv: "CSV export" };

function ReportList() {
  const { data, error, reload } = useApi<Report[]>("/api/reports");
  const [months, setMonths] = useState(12), [region, setRegion] = useState("");
  const [busy, setBusy] = useState(false), [fail, setFail] = useState<string | null>(null);
  const guard = async (f: () => Promise<unknown>) => { setFail(null); setBusy(true); try { await f(); } catch (e) { setFail((e as Error).message); } finally { setBusy(false); } };
  const create = () => guard(async () => {
    const r = await post<Report>("/api/reports", { kind: "portfolio", months, region: region || null });
    reload();
    await download(`/api/reports/${r.id}/download`, `report-${r.id.slice(0, 8)}.pdf`);
  });
  return (
    <div className="space-y-4">
      <Panel title="Bank performance report">
        <p className="mb-4 max-w-2xl text-muted">A PDF with deposits, customers, loans, profitability and branches. To report on one question, use the PDF button under its answer.</p>
        <div className="flex flex-wrap items-center gap-3">
          <Select label="Period" value={months} onChange={(e) => setMonths(Number(e.target.value))}>{[3, 6, 12, 24].map((m) => <option key={m} value={m}>Last {m} months</option>)}</Select>
          <Select label="Region" value={region} onChange={(e) => setRegion(e.target.value)}><option value="">All regions</option>{["North", "South", "East", "West", "Central"].map((r) => <option key={r}>{r}</option>)}</Select>
          <Button kind="primary" busy={busy} onClick={create}>Create report</Button>
        </div>
      </Panel>
      {(fail || error) && <Notice tone="bad">{fail ?? error}</Notice>}
      <Panel title="Saved reports">
        {!data?.length ? <p className="text-muted">No reports yet. Reports you create are kept here.</p> : (
          <ul className="divide-y divide-line/70">
            {data.map((r) => (
              <li key={r.id} className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5">
                <div className="min-w-0 flex-1 basis-60"><p className="leading-snug">{r.title}</p><p className="num text-xs text-muted">{when(r.created_at)}, PDF, {size(r.size_bytes)}</p></div>
                <Button onClick={() => guard(() => download(`/api/reports/${r.id}/download`, `report-${r.id.slice(0, 8)}.pdf`))}><Download className="size-4" aria-hidden />Download</Button>
                <Button kind="ghost" className="px-2" aria-label={`Delete ${r.title}`} onClick={() => window.confirm(`Delete "${r.title}"?`) && guard(async () => { await remove(`/api/reports/${r.id}`); reload(); })}><Trash2 className="size-4" /></Button>
              </li>
            ))}
          </ul>
        )}
      </Panel>
    </div>
  );
}

function Log<T extends { id: string | number; created_at: string; status: string; sql: string | null; row_count: number | null }>({ path, empty, head }: { path: string; empty: string; head: (r: T) => React.ReactNode }) {
  const { data, error } = useApi<T[]>(path);
  if (error) return <Notice tone="bad">{error}</Notice>;
  if (!data) return <p role="status" className="text-muted">Loading</p>;
  if (!data.length) return <Panel><p className="text-muted">{empty}</p></Panel>;
  return (
    <Panel>
      <ul className="divide-y divide-line/70">
        {data.map((r) => (
          <li key={r.id} className="py-2.5">
            <div className="flex flex-wrap items-baseline gap-x-4 gap-y-0.5"><span className="min-w-0 flex-1 basis-60 leading-snug">{head(r)}</span>
              <span className={cx("text-sm", TONE[r.status])}>{r.status === "ok" && path.includes("audit") ? "Allowed" : STATUS[r.status] ?? r.status}</span>
              <span className="num text-xs text-muted">{r.row_count != null && `${r.row_count.toLocaleString("en-US")} ${r.row_count === 1 ? "row" : "rows"}, `}{when(r.created_at)}</span></div>
            {r.sql && <details className="mt-1 text-sm"><summary className="w-fit cursor-pointer text-muted hover:text-ink">SQL</summary><div className="mt-2"><SqlCode sql={r.sql} /></div></details>}
          </li>
        ))}
      </ul>
    </Panel>
  );
}

export const Reports = () => (
  <div className="mx-auto max-w-5xl px-4 py-6 sm:px-6">
    <PageHead title="Reports">Create and download reports, reopen past questions, and see what was run.</PageHead>
    <Tabs items={[
      { id: "reports", label: "Reports", body: <ReportList /> },
      { id: "history", label: "Query history", body: <Log<HistoryRow> path="/api/history" empty="Questions you ask in the copilot are listed here." head={(r) => <Link className="hover:text-accent hover:underline" to={`/copilot?c=${r.conversation_id}`}>{r.question}</Link>} /> },
      { id: "audit", label: "Audit trail", body: <Log<AuditRow> path="/api/audit" empty="Every question, query, export and report in this workspace is recorded here." head={(r) => <>{EVENT[r.event] ?? r.event}{r.question && <span className="text-muted">: {r.question}</span>}{r.detail && <span className="block text-sm text-bad">{r.detail}</span>}</>} /> },
    ]} />
  </div>
);
