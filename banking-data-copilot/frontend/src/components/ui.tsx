import { AlertTriangle, ArrowDown, ArrowUp, Check, Copy, Loader2 } from "lucide-react";
import { type ButtonHTMLAttributes, type ReactNode, type SelectHTMLAttributes, useState } from "react";
import { compact } from "../lib/format";
import type { Kpi } from "../lib/types";

export const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");

export function Button({ kind = "secondary", busy, className, children, ...p }: ButtonHTMLAttributes<HTMLButtonElement> & { kind?: "primary" | "secondary" | "ghost"; busy?: boolean }) {
  return (
    <button type="button" {...p} disabled={p.disabled || busy}
      className={cx("inline-flex min-h-9 items-center justify-center gap-1.5 rounded-md px-3 text-sm font-medium transition-colors disabled:opacity-50",
        kind === "primary" && "bg-accent text-white hover:bg-[#14539f]", kind === "secondary" && "border border-line bg-white hover:bg-canvas", kind === "ghost" && "text-muted hover:bg-black/5 hover:text-ink", className)}>
      {busy && <Loader2 className="size-4 animate-spin" aria-hidden />}
      {children}
    </button>
  );
}

export function Select({ label, children, ...p }: SelectHTMLAttributes<HTMLSelectElement> & { label: string }) {
  return (
    <label className="flex items-center gap-2 text-sm text-muted">
      {label}
      <select {...p} className="h-9 rounded-md border border-line bg-white px-2 text-sm text-ink">{children}</select>
    </label>
  );
}

export const Panel = ({ title, action, children, className }: { title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string }) => (
  <section className={cx("min-w-0 rounded-lg border border-line bg-white p-4 sm:p-5", className)}>
    {(title || action) && (
      <div className="mb-3 flex flex-wrap items-start justify-between gap-2">
        <h2 className="text-[0.9375rem] font-semibold leading-snug">{title}</h2>
        {action}
      </div>
    )}
    {children}
  </section>
);

export const PageHead = ({ title, children, action }: { title: string; children?: ReactNode; action?: ReactNode }) => (
  <header className="mb-5 flex flex-wrap items-end justify-between gap-x-6 gap-y-3">
    <div>
      <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
      {children && <p className="mt-0.5 max-w-2xl text-muted">{children}</p>}
    </div>
    {action}
  </header>
);

export function KpiStrip({ items }: { items: Kpi[] }) {
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line lg:grid-cols-4">
      {items.map((k) => {
        const good = k.delta?.favourable;
        const Arrow = (k.delta?.value ?? 0) < 0 ? ArrowDown : ArrowUp;
        return (
          <div key={k.label} className="bg-white px-4 py-3.5 last:odd:col-span-2 lg:last:odd:col-span-1">
            <dt className="text-sm text-muted">{k.label}</dt>
            <dd className="mt-0.5 text-2xl font-semibold tracking-tight">{k.value === null ? "–" : compact(k.value, k.unit, 2)}</dd>
            {(k.delta || k.note) && (
              <dd className="mt-1 text-xs leading-snug text-muted">
                {k.delta && k.delta.value !== 0 && (
                  <span className={cx("mr-1.5 inline-flex items-center gap-0.5 font-medium", good === true && "text-good", good === false && "text-bad")}>
                    <Arrow className="size-3" aria-hidden />
                    {Math.abs(k.delta.value).toFixed(k.delta.unit === "pp" ? 2 : 1)}{k.delta.unit === "%" ? "%" : " pts"}
                    <span className="sr-only">{k.delta.value < 0 ? " lower" : " higher"}{good === true ? ", favourable" : good === false ? ", unfavourable" : ""}</span>
                  </span>
                )}
                {k.note}
              </dd>
            )}
          </div>
        );
      })}
      {/* Fill the last desktop row so the hairline grid has no dark gap */}
      {Array.from({ length: (4 - (items.length % 4)) % 4 }, (_, i) => <div key={i} className="hidden bg-white lg:block" />)}
    </dl>
  );
}

export const Findings = ({ items }: { items: string[] }) => (
  <ul className="space-y-2.5">
    {items.map((f) => <li key={f} className="border-l-2 border-accent/40 pl-3 leading-snug">{f}</li>)}
  </ul>
);

export const Notice = ({ children, action, tone = "warn" }: { children: ReactNode; action?: ReactNode; tone?: "warn" | "bad" }) => (
  <div role={tone === "bad" ? "alert" : undefined} className={cx("flex flex-wrap items-center gap-2.5 rounded-lg border px-4 py-3 text-sm", tone === "bad" ? "border-bad/30 bg-bad/5 text-bad" : "border-warn/25 bg-[#fdf6e7] text-warn")}>
    <AlertTriangle className="size-4 shrink-0" aria-hidden />
    <span className="min-w-0 flex-1">{children}</span>
    {action}
  </div>
);

export const Skeleton = ({ rows = 2 }: { rows?: number }) => (
  <div role="status" aria-label="Loading" className="space-y-4">
    <div className="h-24 animate-pulse rounded-lg bg-black/5" />
    <div className="grid gap-4 lg:grid-cols-2">{Array.from({ length: rows * 2 }, (_, i) => <div key={i} className="h-72 animate-pulse rounded-lg bg-black/5" />)}</div>
  </div>
);

export function CopyButton({ text, label = "Copy" }: { text: string; label?: string }) {
  const [state, set] = useState<"idle" | "done" | "failed">("idle");
  const copy = async () => {
    try { await navigator.clipboard.writeText(text); set("done"); } catch { set("failed"); }
    setTimeout(() => set("idle"), 1800);
  };
  return (
    <Button onClick={copy}>
      {state === "done" ? <Check className="size-4" aria-hidden /> : <Copy className="size-4" aria-hidden />}
      <span aria-live="polite">{state === "done" ? "Copied" : state === "failed" ? "Copy failed" : label}</span>
    </Button>
  );
}
