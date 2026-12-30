export type Cell = string | number | boolean | null;
export interface Column { name: string; label: string; unit: string; kind?: string }
export interface Axis { key?: string; label: string; unit: string }
export interface Series { key: string; label: string }
export interface ChartSpec {
  type: "bar" | "line" | "pie" | "histogram" | "scatter" | "heatmap";
  title: string;
  data: Record<string, Cell>[];
  x: Axis & { key: string };
  y: Axis;
  series: Series[];
  horizontal?: boolean;
  bin_width?: number;
  label_key?: string;
  value_unit?: string;
  diverging?: boolean;
  band?: { low: string; high: string; label: string };
}
export interface Kpi { label: string; value: number | null; unit: string; delta: { value: number; unit: string; favourable: boolean | null } | null; note: string }
export interface Table { title: string; columns: Column[]; rows: Cell[][] }
export interface Panel { kpis?: Kpi[]; charts: ChartSpec[]; tables: Table[]; findings: string[]; metrics?: Record<string, unknown> }
export interface Step { agent: string; label: string; status: "running" | "done" | "failed"; ms?: number; detail?: string }
export interface Payload {
  question: string; status: "ok" | "clarify" | "refused" | "error"; answer: string;
  sql?: string; sql_source?: "rules" | "llm" | "user"; sql_explanation?: string; tables?: string[];
  columns?: Column[]; rows?: Cell[][] | null; row_count?: number; truncated?: boolean; elapsed_ms?: number | null;
  analysis?: { findings: { type: string; text: string }[] } | null;
  narrative?: { headline: string; hypotheses: string[]; recommendations: string[] } | null; narrative_source?: string;
  chart?: ChartSpec | null; limitations?: string[]; suggestions?: string[];
  corrections?: { stage: string; attempt: number; sql: string; error: string }[]; llm_error?: string;
  trace?: Step[]; report_pdf?: string | null; validation?: { ok?: boolean; errors?: string[]; warnings?: string[] };
}
export interface Message { id: string; conversation_id: string; question: string; status: string; payload: Payload }
export interface Conversation { id: string; title: string; updated_at: string }
export interface Report { id: string; created_at: string; title: string; kind: string; size_bytes: number }
export interface HistoryRow { id: string; conversation_id: string; question: string; status: string; created_at: string; sql: string | null; row_count: number | null }
export interface AuditRow { id: number; created_at: string; event: string; status: string; question: string | null; sql: string | null; detail: string | null; row_count: number | null; elapsed_ms: number | null }
export interface Meta {
  as_of: string; suggestions: string[];
  llm: { mode: "demo" | "llm"; provider: string | null; model: string | null; strategy: string; reason: string | null };
  usage: { calls: number; input_tokens: number; output_tokens: number; cost_usd: number | null };
  limits: { rows: number; timeout_seconds: number };
}
export interface CatalogTable { table: string; origin: "synthetic" | "public"; source: string; description: string; rows: number; columns: { name: string; type: string; description: string }[]; relationships: string[] }
export interface QualityCheck { check: string; violations: number; passed: boolean }
export interface SqlResult { sql: string; warnings: string[]; columns: Column[]; rows: Cell[][]; truncated: boolean; elapsed_ms: number }
