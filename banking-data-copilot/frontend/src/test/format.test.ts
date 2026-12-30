import { compact, full, period } from "../lib/format";

test.each([[63_994_072, "USD", "$64M"], [-1_092_274, "USD", "-$1.1M"], [2300, "count", "2,300"], [191_653, "count", "191.7K"], [10.34, "%", "10.3%"], [2.79, "x", "2.79x"], [0, "USD", "$0"]])("compact %s %s", (v, u, out) => expect(compact(v, u)).toBe(out));
test.each([[709.38, "USD", "", "$709.38"], [3317424.4, "USD", "", "$3,317,424"], [1537, "", "customer_id", "1537"], [null, "USD", "", "–"], [-28.12, "%", "", "-28.12%"], ["North", "", "", "North"]] as const)("full %s", (v, u, n, out) => expect(full(v, u, n)).toBe(out));
test("period", () => { expect(period("2026-03")).toBe("Mar 26"); expect(period("2026-Q3")).toBe("2026-Q3"); });
