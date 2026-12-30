import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { vi } from "vitest";
import { App } from "../App";
import { get, post } from "../lib/api";
import { json, message, meta, mockApi, panel, sse } from "./fixtures";

const open = (path: string) => render(<MemoryRouter initialEntries={[path]}><App /></MemoryRouter>);
const base = { "/api/meta": () => json(meta), "/api/conversations": () => json([]) };

test("an expired session is renewed once and the request repeated", async () => {
  let n = 0;
  const f = mockApi({ "/api/x": () => (n++ ? json({ ok: 1 }) : json({ detail: "expired" }, 401)) });
  expect(await get("/api/x")).toEqual({ ok: 1 });
  expect(f.mock.calls.filter(([u]) => u === "/api/session").length).toBeGreaterThanOrEqual(1);
});

test("server messages reach the user", async () => {
  mockApi({ "/api/y": () => json({ detail: "Too many requests." }, 429) });
  await expect(post("/api/y", {})).rejects.toThrow("Too many requests.");
});

test("dashboard shows figures and sends the filters", async () => {
  const f = mockApi({ ...base, "/api/dashboard/loans": () => json(panel) });
  open("/loans");
  expect(await screen.findByText("10.3%")).toBeVisible();
  expect(screen.getByText("Deposits fell 5.5% over 12 months.")).toBeVisible();
  expect(screen.getByText(/Demo mode: no LLM in use/)).toBeInTheDocument();
  await userEvent.selectOptions(screen.getByLabelText("Region"), "South");
  await waitFor(() => expect(f.mock.calls.some(([u]) => u === "/api/dashboard/loans?months=12&region=South")).toBe(true));
});

test("dashboard failure can be retried", async () => {
  let fail = true;
  mockApi({ ...base, "/api/dashboard/overview": () => (fail ? json({ detail: "Database is down." }, 503) : json(panel)) });
  open("/");
  expect(await screen.findByText("Database is down.")).toBeVisible();
  fail = false;
  await userEvent.click(screen.getByRole("button", { name: "Try again" }));
  expect(await screen.findByText("10.3%")).toBeVisible();
});

test("copilot streams an answer and keeps the conversation for the follow-up", async () => {
  const sent: { question: string; conversation_id: string | null }[] = [];
  mockApi({ ...base, "/api/chat/stream": (init) => { sent.push(JSON.parse(String(init!.body))); return sse({ type: "start", conversation_id: "c1" }, { type: "step", agent: "understand", label: "Query understanding", status: "done" }, { type: "result", message: { ...message(), id: `m${sent.length}` } }); } });
  open("/copilot");
  await userEvent.click(await screen.findByRole("button", { name: "What is the customer churn rate?" }));
  expect(await screen.findByText(/Affluent has the highest credit card spend/)).toBeVisible();
  await userEvent.type(screen.getByLabelText("Your question"), "why?{Enter}");
  await waitFor(() => expect(screen.getAllByText(/Affluent has the highest credit card spend/)).toHaveLength(2));
  expect(sent).toEqual([{ question: "What is the customer churn rate?", conversation_id: null }, { question: "why?", conversation_id: "c1" }]);
});

test("a dropped connection gives the question back", async () => {
  mockApi({ ...base, "/api/chat/stream": () => sse({ type: "start", conversation_id: "c1" }) });
  open("/copilot");
  await userEvent.type(await screen.findByLabelText("Your question"), "churn{Enter}");
  expect(await screen.findByText(/connection closed before the answer/)).toBeVisible();
  expect(screen.getByLabelText("Your question")).toHaveValue("churn");
});

test("blocked SQL shows the reason", async () => {
  mockApi({ ...base, "/api/sql/run": () => json({ detail: "Only SELECT queries are allowed, not DROP." }, 422) });
  open("/data");
  await userEvent.click(await screen.findByRole("button", { name: "Run" }));
  expect(await screen.findByRole("alert")).toHaveTextContent("Only SELECT queries are allowed");
});

test("deleting a report asks first", async () => {
  const f = mockApi({ ...base, "/api/reports": () => json([{ id: "r1", created_at: "2026-12-01T10:00:00Z", title: "Q3 report", kind: "portfolio", size_bytes: 174495 }]) });
  const ask = vi.spyOn(window, "confirm").mockReturnValue(false);
  open("/reports");
  await userEvent.click(await screen.findByRole("button", { name: "Delete Q3 report" }));
  expect(ask).toHaveBeenCalled();
  expect(f.mock.calls.some(([, i]) => i?.method === "DELETE")).toBe(false);
});

test("unknown address", async () => {
  mockApi(base);
  open("/nope");
  expect(await screen.findByText("Page not found")).toBeVisible();
});
