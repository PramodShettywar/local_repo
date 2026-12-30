import { Tab, TabGroup, TabList, TabPanel, TabPanels } from "@headlessui/react";
import { CheckCircle2, Download, FileText, Pencil, XCircle } from "lucide-react";
import { type ReactNode, useState } from "react";
import { download, post } from "../lib/api";
import type { Message, Report } from "../lib/types";
import { Chart } from "./Chart";
import { DataTable } from "./DataTable";
import { Button, CopyButton, cx, Notice } from "./ui";

const WHO = { rules: "Written by fixed rules", llm: "Written by the LLM", user: "Your own SQL" };
const KINDS: Record<string, { label: string; cls: string }> = {
  observed: { label: "Observed", cls: "bg-accent-soft text-[#134d99]" },
  estimate: { label: "Estimate", cls: "bg-[#fdf1d8] text-[#744b00]" },
  hypothesis: { label: "Hypothesis", cls: "bg-[#f0ebfd] text-[#4d34ad]" },
};
const KEYWORDS = /\b(SELECT|FROM|WHERE|AND|OR|NOT|IN|IS|NULL|AS|ON|JOIN|LEFT|INNER|GROUP BY|ORDER BY|HAVING|LIMIT|WITH|UNION ALL|UNION|CASE|WHEN|THEN|ELSE|END|DESC|ASC|DISTINCT|BETWEEN|CAST|OVER|PARTITION BY)\b/g;

export function SqlCode({ sql }: { sql: string }) {
  // Strings are split out first so keywords inside them are not coloured
  const parts = sql.split(/('(?:[^']|'')*')/g);
  return (
    <pre className="max-h-96 overflow-auto rounded-md bg-canvas p-4 font-mono text-[0.8125rem] leading-relaxed" tabIndex={0} aria-label="SQL query">
      <code>{parts.map((p, i) => i % 2 ? <span key={i} className="text-[#0b6b3a]">{p}</span> : p.split(KEYWORDS).map((w, j) => j % 2 ? <span key={`${i}-${j}`} className="font-medium text-accent">{w}</span> : w))}</code>
    </pre>
  );
}

function Finding({ kind, children }: { kind: string; children: ReactNode }) {
  const k = KINDS[kind] ?? KINDS.observed;
  return <li className="flex flex-col gap-1 sm:flex-row sm:gap-3"><span className={cx("mt-0.5 h-fit w-fit shrink-0 rounded px-1.5 py-0.5 text-center text-xs font-medium sm:w-21", k.cls)}>{k.label}</span><span className="leading-snug">{children}</span></li>;
}

export function Answer({ message, onAsk, onEdit }: { message: Message; onAsk: (q: string) => void; onEdit: (sql: string) => void }) {
  const p = message.payload;
  const [busy, setBusy] = useState<"csv" | "pdf" | null>(null);
  const [error, setError] = useState<string | null>(null);
  const run = async (k: "csv" | "pdf") => {
    setBusy(k);
    setError(null);
    try {
      if (k === "csv") await download(`/api/messages/${message.id}/csv`, `result-${message.id.slice(0, 8)}.csv`);
      else {
        const r = await post<Report>("/api/reports", { kind: "question", message_id: message.id });
        await download(`/api/reports/${r.id}/download`, `report-${r.id.slice(0, 8)}.pdf`);
      }
    } catch (e) { setError((e as Error).message); } finally { setBusy(null); }
  };

  if (p.status !== "ok") {
    return (
      <div className="space-y-3">
        <p className={cx("leading-relaxed", p.status === "error" && "text-bad")}>{p.answer}</p>
        {p.sql && p.status === "error" && <SqlCode sql={p.sql} />}
        {!!p.suggestions?.length && <Suggestions items={p.suggestions} onAsk={onAsk} />}
      </div>
    );
  }
  const findings = (p.analysis?.findings ?? []).filter((f) => !p.answer.includes(f.text));
  const tabs = [
    { name: `Data (${(p.row_count ?? p.rows?.length ?? 0).toLocaleString("en-US")})`, body: <DataTable columns={p.columns ?? []} rows={p.rows ?? []} caption={`Results for ${p.question}`} /> },
    { name: "SQL", body: (
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2 text-sm">
          <span>{WHO[p.sql_source ?? "rules"]}</span>
          <span className="flex items-center gap-1 text-good"><CheckCircle2 className="size-4" aria-hidden />Passed validation</span>
          <span className="num text-muted">Ran in {Math.round(p.elapsed_ms ?? 0)} ms</span>
          <span className="ml-auto flex gap-2"><Button onClick={() => onEdit(p.sql!)}><Pencil className="size-4" aria-hidden />Edit</Button><CopyButton text={p.sql ?? ""} label="Copy SQL" /></span>
        </div>
        {p.sql_explanation && <p className="max-w-3xl text-sm text-muted">{p.sql_explanation}</p>}
        <SqlCode sql={p.sql ?? ""} />
        {p.validation?.warnings?.map((w) => <p key={w} className="text-sm text-warn">{w}</p>)}
      </div>) },
    { name: "Steps", body: (
      <div className="space-y-3 text-sm">
        <ol className="divide-y divide-line/70">
          {(p.trace ?? []).map((s, i) => (
            <li key={i} className="flex flex-wrap items-baseline gap-x-3 gap-y-0.5 py-2">
              {s.status === "failed" ? <XCircle className="size-4 translate-y-0.5 text-bad" aria-label="Failed" /> : <CheckCircle2 className="size-4 translate-y-0.5 text-good" aria-label="Done" />}
              <span className="w-40 font-medium">{s.label}</span><span className="min-w-0 flex-1 text-muted">{s.detail}</span><span className="num text-muted">{s.ms} ms</span>
            </li>
          ))}
        </ol>
        {p.corrections?.map((c, i) => <details key={i}><summary className="cursor-pointer text-warn">Attempt {c.attempt} was rejected: {c.error}</summary><div className="mt-2"><SqlCode sql={c.sql} /></div></details>)}
        {p.llm_error && <p className="text-warn">The LLM was not used: {p.llm_error}</p>}
      </div>) },
    { name: "Limitations", body: <ul className="list-disc space-y-1.5 pl-5 text-sm">{(p.limitations ?? []).map((l) => <li key={l}>{l}</li>)}</ul> },
  ];
  return (
    <div className="space-y-5">
      <p className="max-w-3xl text-lg leading-snug">{p.answer}</p>
      {p.chart && <Chart spec={p.chart} height={270} />}
      {(findings.length > 0 || !!p.narrative?.hypotheses.length) && (
        <ul className="max-w-4xl space-y-2">
          {findings.map((f) => <Finding key={f.text} kind={f.type}>{f.text}</Finding>)}
          {p.narrative?.hypotheses.map((h) => <Finding key={h} kind="hypothesis">{h}</Finding>)}
        </ul>
      )}
      {!!p.narrative?.recommendations.length && (
        <div className="max-w-4xl"><h3 className="mb-1 text-sm font-semibold">Suggested next steps</h3><ul className="list-disc space-y-1 pl-5">{p.narrative.recommendations.map((r) => <li key={r}>{r}</li>)}</ul></div>
      )}
      <TabGroup>
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line">
          <TabList className="-mb-px flex overflow-x-auto">
            {tabs.map((t) => <Tab key={t.name} className="border-b-2 border-transparent px-3 py-2 text-sm whitespace-nowrap text-muted hover:text-ink data-selected:border-accent data-selected:font-medium data-selected:text-ink">{t.name}</Tab>)}
          </TabList>
          <div className="flex gap-1 pb-1">
            <Button kind="ghost" busy={busy === "csv"} onClick={() => run("csv")}><Download className="size-4" aria-hidden />CSV</Button>
            <Button kind="ghost" busy={busy === "pdf"} onClick={() => run("pdf")}><FileText className="size-4" aria-hidden />PDF report</Button>
          </div>
        </div>
        <TabPanels className="pt-4">{tabs.map((t) => <TabPanel key={t.name}>{t.body}</TabPanel>)}</TabPanels>
      </TabGroup>
      {p.report_pdf && <p className="text-sm text-muted">The report you asked for is on the Reports page.</p>}
      {error && <Notice tone="bad">{error}</Notice>}
    </div>
  );
}

export const Suggestions = ({ items, onAsk }: { items: string[]; onAsk: (q: string) => void }) => (
  <ul className="grid max-w-3xl gap-2 sm:grid-cols-2">
    {items.map((s) => <li key={s}><button type="button" onClick={() => onAsk(s)} className="h-full w-full rounded-lg border border-line bg-white px-3.5 py-2.5 text-left text-sm leading-snug hover:border-accent hover:bg-accent-soft/50">{s}</button></li>)}
  </ul>
);
