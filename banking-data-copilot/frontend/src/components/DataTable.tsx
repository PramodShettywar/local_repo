import { ArrowDown, ArrowUp } from "lucide-react";
import { useMemo, useState } from "react";
import { full, period } from "../lib/format";
import type { Cell, Column } from "../lib/types";
import { Button, cx } from "./ui";

const PAGE = 25;

/** Sortable table. Numbers are right-aligned with tabular figures. */
export function DataTable({ columns, rows, caption }: { columns: Column[]; rows: Cell[][]; caption: string }) {
  const [sort, setSort] = useState<{ i: number; dir: 1 | -1 } | null>(null);
  const [page, setPage] = useState(0);
  const numeric = useMemo(() => columns.map((c, i) => !/(^|_)id$/.test(c.name) && rows.some((r) => typeof r[i] === "number") && rows.every((r) => r[i] === null || typeof r[i] === "number")), [columns, rows]);
  const sorted = useMemo(() => {
    if (!sort) return rows;
    const { i, dir } = sort;
    return [...rows].sort((a, b) => {
      const x = a[i], y = b[i];
      if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;
      return (typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y))) * dir;
    });
  }, [rows, sort]);
  const pages = Math.max(1, Math.ceil(rows.length / PAGE));
  const p = Math.min(page, pages - 1);

  if (!rows.length) return <p className="py-6 text-center text-muted">No rows.</p>;
  return (
    <div>
      <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={caption}>
        <table className="w-full border-collapse text-sm">
          <caption className="sr-only">{caption}</caption>
          <thead>
            <tr className="border-b border-line">
              {columns.map((c, i) => {
                const on = sort?.i === i;
                return (
                  <th key={c.name} scope="col" aria-sort={on ? (sort.dir === 1 ? "ascending" : "descending") : "none"} className={cx("p-0 font-medium text-muted", numeric[i] ? "text-right" : "text-left")}>
                    <button type="button" onClick={() => { setSort(on && sort.dir === (numeric[i] ? 1 : -1) ? null : { i, dir: on ? (-sort.dir as 1 | -1) : numeric[i] ? -1 : 1 }); setPage(0); }}
                      className={cx("inline-flex items-end gap-1 px-2.5 py-2 leading-tight hover:text-ink", numeric[i] ? "text-right" : "text-left")}>
                      {c.label}
                      {on && (sort.dir === 1 ? <ArrowUp className="size-3.5 shrink-0" aria-hidden /> : <ArrowDown className="size-3.5 shrink-0" aria-hidden />)}
                    </button>
                  </th>
                );
              })}
            </tr>
          </thead>
          <tbody>
            {sorted.slice(p * PAGE, (p + 1) * PAGE).map((r, n) => (
              <tr key={n} className="border-b border-line/60 last:border-0 hover:bg-canvas/70">
                {r.map((v, i) => <td key={i} className={cx("px-2.5 py-1.5 whitespace-nowrap", numeric[i] && "num text-right")}>{columns[i].kind === "time" ? period(v) : full(v, columns[i].unit, columns[i].name)}</td>)}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {pages > 1 && (
        <div className="mt-3 flex items-center justify-between gap-3 text-sm text-muted">
          <span className="num">Rows {p * PAGE + 1} to {Math.min((p + 1) * PAGE, rows.length)} of {rows.length.toLocaleString("en-US")}</span>
          <span className="flex gap-2">
            <Button onClick={() => setPage(p - 1)} disabled={p === 0}>Previous</Button>
            <Button onClick={() => setPage(p + 1)} disabled={p === pages - 1}>Next</Button>
          </span>
        </div>
      )}
    </div>
  );
}
