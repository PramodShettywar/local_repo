import type { Cell } from "./types";

const nf = (min: number, max: number) => new Intl.NumberFormat("en-US", { minimumFractionDigits: min, maximumFractionDigits: max });

function wrap(v: number, body: string, unit: string): string {
  const sign = v < 0 ? "-" : "";
  if (unit === "USD") return `${sign}$${body}`;
  if (unit === "%") return `${sign}${body}%`;
  if (unit === "x") return `${sign}${body}x`;
  return sign + body;
}

/** Short form for axes and headline figures: $63.5M, 2,300, 10.3%. */
export function compact(v: number, unit = "", digits = 1): string {
  const a = Math.abs(v);
  if (unit === "%") return wrap(v, nf(0, 1).format(a), unit);
  if (a >= 1e9) return wrap(v, `${nf(0, digits).format(a / 1e9)}B`, unit);
  if (a >= 1e6) return wrap(v, `${nf(0, digits).format(a / 1e6)}M`, unit);
  if (a >= 1e4) return wrap(v, `${nf(0, digits).format(a / 1e3)}K`, unit);
  return wrap(v, nf(0, a < 10 && a % 1 !== 0 ? 2 : a < 100 ? 1 : 0).format(a), unit);
}

/** Exact form for tables and tooltips. */
export function full(v: Cell | undefined, unit = "", name = ""): string {
  if (v === null || v === undefined || v === "") return "–";
  if (typeof v !== "number") return String(v);
  if (/(^|_)id$/.test(name)) return String(v);
  const a = Math.abs(v);
  if (unit === "USD") return wrap(v, nf(a < 1000 && a % 1 !== 0 ? 2 : 0, a < 1000 ? 2 : 0).format(a), unit);
  if (unit === "%") return wrap(v, nf(1, 2).format(a), unit);
  return wrap(v, nf(0, a >= 1000 ? 0 : 2).format(a), unit);
}

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/** "2026-03" becomes "Mar 26"; anything else is returned unchanged. */
export function period(v: Cell | undefined): string {
  const m = /^(\d{4})-(\d{2})$/.exec(String(v ?? ""));
  return m ? `${MONTHS[+m[2] - 1]} ${m[1].slice(2)}` : String(v ?? "");
}

export const when = (iso: string) => new Date(iso).toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
export const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric" });
export const size = (b: number) => (b < 1e6 ? `${Math.round(b / 1024)} KB` : `${(b / 1e6).toFixed(1)} MB`);
