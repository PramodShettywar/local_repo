import { vi } from "vitest";
import type { ChartSpec, Message, Meta, Panel } from "../lib/types";

export const chart: ChartSpec = { type: "bar", title: "Card spend by segment", data: [{ segment: "Affluent", card_spend: 3317424 }, { segment: "Student", card_spend: 202883 }], x: { key: "segment", label: "Customer segment", unit: "" }, y: { label: "Card spend (USD)", unit: "USD" }, series: [{ key: "card_spend", label: "Card spend" }] };
export const meta: Meta = { as_of: "2026-11-30", suggestions: ["What is the customer churn rate?"], llm: { mode: "demo", provider: null, model: null, strategy: "rules", reason: "No LLM provider is configured." }, usage: { calls: 0, input_tokens: 0, output_tokens: 0, cost_usd: null }, limits: { rows: 1000, timeout_seconds: 10 } };
export const panel: Panel = { kpis: [{ label: "Churn rate", value: 10.34, unit: "%", delta: { value: 0.64, unit: "pp", favourable: false }, note: "Last 12 months" }], charts: [chart], tables: [], findings: ["Deposits fell 5.5% over 12 months."] };
export const message = (over: Partial<Message["payload"]> = {}): Message => ({
  id: "m1", conversation_id: "c1", question: "Which segments spend most?", status: "ok",
  payload: {
    question: "Which segments spend most?", status: "ok", answer: "Affluent has the highest credit card spend at $3.32M.", sql: "SELECT c.segment FROM customers AS c WHERE c.segment <> 'FROM here'", sql_source: "rules", sql_explanation: "Reads customers.",
    columns: [{ name: "segment", label: "Segment", unit: "" }, { name: "card_spend", label: "Card spend", unit: "USD" }], rows: [["Affluent", 3317424], ["Student", 202883]], row_count: 2, elapsed_ms: 12,
    analysis: { findings: [{ type: "observed", text: "Affluent makes up 39% of the total." }, { type: "estimate", text: "The trend is upward." }] }, narrative: { headline: "", hypotheses: ["Higher limits may explain it."], recommendations: ["Compare spend per card."] },
    chart, limitations: ["The figures come from a synthetic bank."], trace: [{ agent: "validate", label: "SQL validation", status: "done", ms: 3, detail: "Passed" }], validation: { ok: true, warnings: [] }, ...over,
  },
});

export const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** Server-sent events, cut at an awkward place to prove that partial chunks are joined. */
export function sse(...events: unknown[]) {
  const text = events.map((e) => `data: ${JSON.stringify(e)}\n\n`).join(""), at = Math.floor(text.length / 2);
  return new Response(new ReadableStream({ start(c) { const e = new TextEncoder(); c.enqueue(e.encode(text.slice(0, at))); c.enqueue(e.encode(text.slice(at))); c.close(); } }));
}

export function mockApi(routes: Record<string, (init?: RequestInit, url?: string) => Response>) {
  const f = vi.fn(async (url: string, init?: RequestInit) => {
    if (url === "/api/session") return json({ token: "t1", workspace: "w" });
    const key = Object.keys(routes).filter((k) => url.startsWith(k)).sort((a, b) => b.length - a.length)[0];
    return key ? routes[key](init, url) : json({ detail: `No mock for ${url}` }, 404);
  });
  vi.stubGlobal("fetch", f);
  return f;
}
