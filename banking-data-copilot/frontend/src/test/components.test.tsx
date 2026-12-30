import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { vi } from "vitest";
import { Answer, SqlCode } from "../components/Answer";
import { Chart, seriesColor } from "../components/Chart";
import { DataTable } from "../components/DataTable";
import type { ChartSpec } from "../lib/types";
import { chart, message } from "./fixtures";

const noop = () => {};

describe("Chart", () => {
  test("has a title, axis labels and a table with exact values", async () => {
    render(<Chart spec={chart} />);
    expect(screen.getByText("Card spend by segment")).toBeVisible();
    expect(screen.getByText("Card spend (USD)")).toBeVisible();
    expect(screen.getByText("Customer segment")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: "Table" }));
    expect(within(screen.getByRole("table")).getByText("$3,317,424")).toBeVisible();
  });
  const two = [{ key: "a", label: "Alpha" }, { key: "b", label: "Beta" }];
  const specs: ChartSpec[] = [
    { ...chart, type: "line", data: [{ p: "2026-01", a: 1, b: 2 }, { p: "2026-02", a: 2, b: 3 }], x: { key: "p", label: "Period", unit: "" }, series: two },
    { ...chart, type: "bar", horizontal: true, series: [{ key: "previous_x", label: "Alpha" }, { key: "current_x", label: "Beta" }], data: [{ segment: "S", previous_x: -1, current_x: 2 }] },
  ];
  test.each(specs)("$type with two series has a legend", (spec) => { render(<Chart spec={spec} />); expect(screen.getAllByText("Alpha")[0]).toBeVisible(); expect(screen.getAllByText("Beta")[0]).toBeVisible(); });
  test("pie shows shares, heatmap shows cells", () => {
    render(<Chart spec={{ ...chart, type: "pie", data: [{ segment: "A", card_spend: 75 }, { segment: "B", card_spend: 25 }] }} />);
    expect(screen.getByText("75.0%")).toBeVisible();
    render(<Chart spec={{ ...chart, type: "heatmap", title: "H", data: [{ c: "x1", r: "y1", v: -0.5 }], x: { key: "c", label: "", unit: "" }, y: { key: "r", label: "", unit: "" }, series: [{ key: "v", label: "r" }], diverging: true }} />);
    expect(screen.getByText("-0.50")).toBeVisible();
  });
  test.each(["histogram", "scatter"] as const)("%s renders", (type) => { render(<Chart spec={{ ...chart, type, data: [{ x: 500, y: 3 }, { x: 525, y: 8 }], x: { key: "x", label: "Score", unit: "" }, series: [{ key: "y", label: "Records" }], bin_width: 25 }} />); expect(screen.getByRole("img")).toBeInTheDocument(); });
  test("previous period is grey and the current one keeps the first colour", () => {
    const s = specs[1];
    expect([seriesColor("previous_x", 0, s), seriesColor("current_x", 1, s)]).toEqual(["#9aa5b1", "#257de0"]);
  });
});

test("DataTable sorts and pages", async () => {
  render(<DataTable caption="t" columns={[{ name: "n", label: "Number", unit: "" }]} rows={Array.from({ length: 30 }, (_, i) => [i])} />);
  const first = () => screen.getAllByRole("cell")[0].textContent;
  expect(first()).toBe("0");
  await userEvent.click(screen.getByRole("button", { name: "Number" }));
  expect(first()).toBe("29");
  await userEvent.click(screen.getByRole("button", { name: "Next" }));
  expect(screen.getByText("Rows 26 to 30 of 30")).toBeVisible();
});

test("SQL is shown exactly, with strings left alone", () => {
  const sql = "SELECT a FROM t WHERE b = 'x FROM y'";
  const { container } = render(<SqlCode sql={sql} />);
  expect(container.textContent).toBe(sql);
  expect([...container.querySelectorAll(".text-accent")].map((e) => e.textContent)).toEqual(["SELECT", "FROM", "WHERE"]);
});

describe("Answer", () => {
  test("separates facts, estimates and hypotheses, and shows SQL, steps and limits", async () => {
    render(<Answer message={message()} onAsk={noop} onEdit={noop} />);
    for (const t of ["Observed", "Estimate", "Hypothesis", "Compare spend per card."]) expect(screen.getByText(t)).toBeVisible();
    await userEvent.click(screen.getByRole("tab", { name: "SQL" }));
    expect(screen.getByText("Written by fixed rules")).toBeVisible();
    expect(screen.getByLabelText("SQL query").textContent).toContain("SELECT c.segment");
    await userEvent.click(screen.getByRole("tab", { name: "Steps" }));
    expect(screen.getByText("SQL validation")).toBeVisible();
    await userEvent.click(screen.getByRole("tab", { name: "Limitations" }));
    expect(screen.getByText("The figures come from a synthetic bank.")).toBeVisible();
  });
  test("offers suggestions when it cannot answer", async () => {
    const onAsk = vi.fn();
    render(<Answer message={message({ status: "clarify", answer: "I could not match this.", suggestions: ["Try this"] })} onAsk={onAsk} onEdit={noop} />);
    await userEvent.click(screen.getByRole("button", { name: "Try this" }));
    expect(onAsk).toHaveBeenCalledWith("Try this");
    expect(screen.queryByRole("tab")).toBeNull();
  });
});
