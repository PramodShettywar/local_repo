import { BarChart3, Table2 } from "lucide-react";
import { useState, useSyncExternalStore } from "react";
import { Area, Bar, CartesianGrid, Cell as Slice, ComposedChart, Line, Pie, PieChart, ReferenceLine, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis } from "recharts";
import { compact, full, period } from "../lib/format";
import type { Cell, ChartSpec, Column } from "../lib/types";
import { DataTable } from "./DataTable";
import { Button, cx } from "./ui";

// Fixed order, checked for colour-blind separation. A series keeps its slot whatever else is shown.
export const PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
const PREVIOUS = "#9aa5b1", GRID = "#e7e7e7", AXIS = "#c2c2c2", INK = "#5c6470";
const tick = { fill: INK, fontSize: 12 };

export const seriesColor = (key: string, i: number, spec?: ChartSpec) =>
  key.startsWith("previous_") ? PREVIOUS : PALETTE[(spec?.series.some((s) => s.key.startsWith("previous_")) ? i - 1 : i) % PALETTE.length];

const query = () => window.matchMedia?.("(max-width: 639px)");
const useNarrow = () => useSyncExternalStore((f) => { const m = query(); m?.addEventListener("change", f); return () => m?.removeEventListener("change", f); }, () => query()?.matches ?? false);

const cut = (s: string, n = 27) => (s.length > n ? `${s.slice(0, n - 1)}…` : s);

function Legend({ items }: { items: { label: string; color: string; note?: string; area?: boolean }[] }) {
  return (
    <ul className="mb-2 flex flex-wrap gap-x-4 gap-y-1 text-xs text-muted">
      {items.map((s) => (
        <li key={s.label} className="flex items-center gap-1.5">
          <span aria-hidden className={cx("size-2.5 rounded-[3px]", s.area && "opacity-25")} style={{ background: s.color }} />
          {s.label}{s.note && <span className="num text-ink">{s.note}</span>}
        </li>
      ))}
    </ul>
  );
}

function Tip({ head, rows }: { head?: string; rows: { label: string; value: string; color?: string }[] }) {
  return (
    <div className="rounded-md border border-line bg-white px-3 py-2 text-xs shadow-md">
      {head && <p className="mb-1 font-medium text-ink">{head}</p>}
      {rows.map((r) => (
        <p key={r.label} className="flex items-center gap-1.5 text-muted">
          {r.color && <span aria-hidden className="size-2 rounded-[2px]" style={{ background: r.color }} />}
          {r.label}<span className="num ml-auto pl-3 font-medium text-ink">{r.value}</span>
        </p>
      ))}
    </div>
  );
}

function mix(a: number[], b: number[], t: number) {
  return `rgb(${a.map((x, i) => Math.round(x + (b[i] - x) * t)).join(" ")})`;
}

function Heatmap({ spec }: { spec: ChartSpec }) {
  const { x, y, series, data, diverging, value_unit = "" } = spec;
  const uniq = (k: string) => [...new Set(data.map((d) => String(d[k])))];
  const xs = uniq(x.key), ys = uniq(y.key!), v = series[0].key;
  const at = new Map(data.map((d) => [`${d[y.key!]}|${d[x.key]}`, d[v] as number | null]));
  const max = Math.max(...data.map((d) => Math.abs((d[v] as number) ?? 0)), 1e-9);
  return (
    <div className="overflow-x-auto" tabIndex={0} role="region" aria-label={spec.title}>
      <table className="w-full border-separate border-spacing-0.5 text-xs">
        <thead>
          <tr><td>{y.label && <span className="text-muted">{y.label} / {x.label.toLowerCase()}</span>}</td>{xs.map((c) => <th key={c} scope="col" className="max-w-20 px-1 pb-1 align-bottom font-normal leading-tight text-muted">{c}</th>)}</tr>
        </thead>
        <tbody>
          {ys.map((r) => (
            <tr key={r}>
              <th scope="row" className="min-w-24 max-w-36 pr-2 text-right font-normal leading-tight text-muted">{r}</th>
              {xs.map((c) => {
                const n = at.get(`${r}|${c}`);
                const t = Math.abs(n ?? 0) / max;
                const bg = n == null ? "#fafafa" : diverging ? mix([240, 241, 243], n < 0 ? [226, 97, 32] : [31, 111, 209], t) : mix([233, 242, 253], [24, 91, 174], t);
                return <td key={c} title={`${r}, ${c}: ${full(n, value_unit)}`} className="num h-9 min-w-13 rounded-[3px] text-center" style={{ background: bg, color: t > 0.75 && !(diverging && n! < 0) ? "#fff" : "#191919" }}>{n == null ? "–" : diverging ? n.toFixed(2) : compact(n, value_unit)}</td>;
              })}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Donut({ spec }: { spec: ChartSpec }) {
  const k = spec.series[0].key, total = spec.data.reduce((s, d) => s + (d[k] as number), 0) || 1;
  return (
    <div className="flex flex-col items-center gap-4 sm:flex-row">
      <div className="h-60 w-full max-w-60 shrink-0">
        <ResponsiveContainer>
          <PieChart>
            <Pie data={spec.data} dataKey={k} nameKey={spec.x.key} innerRadius="58%" outerRadius="95%" stroke="#fff" strokeWidth={2} startAngle={90} endAngle={-270} isAnimationActive={false}>
              {spec.data.map((d, i) => <Slice key={String(d[spec.x.key])} fill={PALETTE[i % PALETTE.length]} />)}
            </Pie>
            <Tooltip content={({ active, payload }) => active && payload?.length ? <Tip rows={[{ label: String(payload[0].name), value: `${full(payload[0].value as number, spec.y.unit)} (${((100 * (payload[0].value as number)) / total).toFixed(1)}%)` }]} /> : null} />
          </PieChart>
        </ResponsiveContainer>
      </div>
      <ul className="w-full space-y-1.5 text-sm">
        {spec.data.map((d, i) => (
          <li key={i} className="flex items-center gap-2">
            <span aria-hidden className="size-2.5 rounded-[3px]" style={{ background: PALETTE[i % PALETTE.length] }} />{String(d[spec.x.key])}
            <span className="num ml-auto text-muted">{full(d[k], spec.y.unit)}</span>
            <span className="num w-14 text-right font-medium">{((100 * (d[k] as number)) / total).toFixed(1)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function Points({ spec, height }: { spec: ChartSpec; height: number }) {
  const { x, y, series, label_key } = spec;
  return (
    <ResponsiveContainer width="100%" height={height}>
      <ScatterChart margin={{ top: 8, right: 12, bottom: 4, left: 0 }}>
        <CartesianGrid stroke={GRID} />
        <XAxis type="number" dataKey={x.key} domain={["auto", "auto"]} tick={tick} stroke={AXIS} tickLine={false} tickFormatter={(v) => compact(v, x.unit)} />
        <YAxis type="number" dataKey={series[0].key} domain={["auto", "auto"]} tick={tick} stroke={AXIS} tickLine={false} axisLine={false} width={56} tickFormatter={(v) => compact(v, y.unit)} />
        <Tooltip cursor={{ stroke: AXIS }} content={({ active, payload }) => {
          const d = active && (payload?.[0]?.payload as Record<string, Cell> | undefined);
          return d ? <Tip head={label_key ? String(d[label_key]) : undefined} rows={[{ label: x.label, value: full(d[x.key], x.unit) }, { label: y.label, value: full(d[series[0].key], y.unit) }]} /> : null;
        }} />
        <Scatter data={spec.data} fill={PALETTE[0]} fillOpacity={0.7} stroke="#fff" strokeWidth={1} isAnimationActive={false} />
      </ScatterChart>
    </ResponsiveContainer>
  );
}

function Bars({ spec, height }: { spec: ChartSpec; height: number }) {
  const { type, x, y, series, horizontal, bin_width, band } = spec;
  const line = type === "line", histo = type === "histogram";
  const data: Record<string, unknown>[] = band ? spec.data.map((d) => ({ ...d, __band: d[band.low] == null ? null : [d[band.low], d[band.high]] })) : spec.data;
  const name = (v: Cell | undefined) => histo ? `${compact(v as number, x.unit)} to ${compact((v as number) + (bin_width ?? 1), x.unit)}` : period(v);
  const longest = Math.max(...data.map((d) => cut(String(d[x.key] ?? "")).length));
  const negative = data.some((d) => series.some((s) => (d[s.key] as number) < 0));
  const h = horizontal ? Math.max(height, data.length * (series.length > 1 ? 34 : 26) + 40) : height;
  const nums = data.flatMap((d) => series.map((s) => d[s.key] as number)).filter((v) => typeof v === "number");
  const lo = Math.min(...nums), hi = Math.max(...nums);
  // Lines may start above zero when the movement would otherwise be invisible; bars always start at zero
  const domain = line && lo > 0 && (hi - lo) / hi < 0.5 ? ["auto", "auto"] as const : undefined;
  const value = { type: "number" as const, tick, stroke: AXIS, tickLine: false, axisLine: false, tickFormatter: (v: number) => compact(v, y.unit), domain: domain as ["auto", "auto"] | undefined };
  const cat = { type: "category" as const, dataKey: x.key, tick, stroke: AXIS, tickLine: false };
  return (
    <ResponsiveContainer width="100%" height={h}>
      <ComposedChart data={data} layout={horizontal ? "vertical" : "horizontal"} margin={{ top: 8, right: 14, bottom: 4, left: 0 }} barCategoryGap={histo ? 1 : "22%"} barGap={2}>
        <CartesianGrid stroke={GRID} vertical={!!horizontal} horizontal={!horizontal} />
        {horizontal ? <XAxis {...value} /> : <XAxis {...cat} minTickGap={line ? 20 : 4} interval={line || histo || data.length > 8 ? "preserveStartEnd" : 0} tickFormatter={(v) => histo ? compact(v, x.unit) : cut(period(v), data.length > 5 ? 12 : 18)} />}
        {horizontal ? <YAxis {...cat} width={Math.min(window.innerWidth < 640 ? 130 : 200, longest * 7 + 14)} interval={0} tickFormatter={(v) => cut(String(v))} /> : <YAxis {...value} width={56} />}
        {negative && (horizontal ? <ReferenceLine x={0} stroke={INK} /> : <ReferenceLine y={0} stroke={INK} />)}
        <Tooltip cursor={line ? { stroke: AXIS } : { fill: "#00000008" }} content={({ active, payload, label }) => active && payload?.length ? (
          <Tip head={name(label as Cell)} rows={payload.filter((p) => p.value != null).map((p) => p.dataKey === "__band"
            ? { label: band!.label, value: (p.value as unknown as number[]).map((v) => compact(v, y.unit, 2)).join(" to ") }
            : { label: String(p.name), value: full(p.value as number, y.unit), color: p.color })} />) : null} />
        {band && <Area dataKey="__band" name={band.label} fill={PALETTE[1]} fillOpacity={0.16} stroke="none" isAnimationActive={false} activeDot={false} />}
        {series.map((s, i) => line
          ? <Line key={s.key} dataKey={s.key} name={s.label} stroke={seriesColor(s.key, i, spec)} strokeWidth={2} strokeDasharray={s.key === "forecast" ? "5 4" : undefined} dot={data.length <= 2 ? { r: 4 } : false} activeDot={{ r: 4, stroke: "#fff", strokeWidth: 2 }} isAnimationActive={false} />
          : <Bar key={s.key} dataKey={s.key} name={s.label} fill={seriesColor(s.key, i, spec)} maxBarSize={histo ? undefined : 24} radius={horizontal ? [0, 4, 4, 0] : [4, 4, 0, 0]} isAnimationActive={false} />)}
      </ComposedChart>
    </ResponsiveContainer>
  );
}

/** Columns for the table view, in the order the chart uses them. */
function tableOf(spec: ChartSpec): { columns: Column[]; rows: Cell[][] } {
  const seen = new Set<string>();
  const cols = [
    ...(spec.label_key ? [{ name: spec.label_key, label: spec.label_key.endsWith("_id") ? "ID" : spec.series[0].label, unit: "" }] : []),
    ...(spec.y.key ? [{ name: spec.y.key, label: spec.y.label || "Row", unit: "" }] : []),
    { name: spec.x.key, label: spec.type === "histogram" ? `${spec.x.label}, from` : spec.x.label || "Item", unit: spec.x.unit, kind: spec.type === "line" ? "time" : undefined },
    ...spec.series.map((s) => ({ name: s.key, label: spec.type === "scatter" ? spec.y.label : s.label, unit: spec.value_unit ?? spec.y.unit })),
    ...(spec.band ? [{ name: spec.band.low, label: "Range, low", unit: spec.y.unit }, { name: spec.band.high, label: "Range, high", unit: spec.y.unit }] : []),
  ].filter((c) => !seen.has(c.name) && seen.add(c.name));
  return { columns: cols, rows: spec.data.map((d) => cols.map((c) => d[c.name] ?? null)) };
}

/** Draws any chart specification the API sends, with a legend, tooltip and table view. */
export function Chart({ spec: given, height = 250, className }: { spec: ChartSpec; height?: number; className?: string }) {
  // On phones, five or more named bars only fit when they lie flat
  const narrow = useNarrow();
  const spec = narrow && given.type === "bar" && given.data.length > 4 ? { ...given, horizontal: true } : given;
  const [table, setTable] = useState(false);
  const { type, series, horizontal, x, y, band } = spec;
  const [across, up] = horizontal ? [y.label, x.label] : [x.label, y.label];
  const plain = type === "heatmap" || type === "pie";
  return (
    <figure className={cx("min-w-0", className)}>
      <div className="mb-2 flex items-start justify-between gap-3">
        <figcaption className="text-[0.9375rem] font-semibold leading-snug">{spec.title}</figcaption>
        <Button kind="ghost" className="-mt-1.5 -mr-2 shrink-0 px-2 text-xs" onClick={() => setTable(!table)} aria-pressed={table}>
          {table ? <BarChart3 className="size-4" aria-hidden /> : <Table2 className="size-4" aria-hidden />}{table ? "Chart" : "Table"}
        </Button>
      </div>
      {table ? <DataTable {...tableOf(spec)} caption={spec.title} /> : (
        <>
          {!plain && (series.length > 1 || band) && <Legend items={[...series.map((s, i) => ({ label: s.label, color: seriesColor(s.key, i, spec) })), ...(band ? [{ label: band.label, color: PALETTE[1], area: true }] : [])]} />}
          {!plain && up && <p className="text-xs text-muted">{up}</p>}
          {type === "heatmap" ? <Heatmap spec={spec} /> : type === "pie" ? <Donut spec={spec} /> : (
            <div role="img" aria-label={`${spec.title}. Use the Table button for the values.`}>{type === "scatter" ? <Points spec={spec} height={height} /> : <Bars spec={spec} height={height} />}</div>
          )}
          {!plain && across && <p className="text-center text-xs text-muted">{across}</p>}
        </>
      )}
    </figure>
  );
}
