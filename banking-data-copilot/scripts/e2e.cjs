// Browser check of the running app, end to end. It also refreshes docs/screenshots.
// Needs Playwright: npm i -g playwright && npx playwright install chromium
// Run: node scripts/e2e.cjs [http://localhost:8000]
const { chromium } = require("playwright");
const assert = require("node:assert"), fs = require("node:fs"), path = require("node:path");
const URL_ = process.argv[2] ?? "http://localhost:8000", OUT = path.join(__dirname, "../docs/screenshots");
const PAGES = ["/", "/customers", "/loans", "/transactions", "/copilot", "/data-science", "/data-science?tab=forecast", "/data-science?tab=clusters", "/data-science?tab=anomalies", "/data-science?tab=explore", "/reports", "/reports?tab=history", "/reports?tab=audit", "/data", "/data?tab=catalog", "/data?tab=quality"];
const results = [];
const step = async (name, f) => { const t = Date.now(); await f(); results.push(name); console.log(`ok  ${name} (${Date.now() - t} ms)`); };

(async () => {
  const browser = await chromium.launch();
  const errors = [];
  const watch = (p) => { p.on("pageerror", (e) => errors.push(`${p.url()} ${e}`)); p.on("console", (m) => m.type() === "error" && !/422/.test(m.text()) && errors.push(`${p.url()} ${m.text()}`)); return p; };
  const settled = async (p) => { await p.locator("[aria-label=Loading]").waitFor({ state: "detached", timeout: 60000 }); await p.waitForLoadState("networkidle"); await p.waitForTimeout(250); };
  const desk = await browser.newContext({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2, acceptDownloads: true, permissions: ["clipboard-read", "clipboard-write"] });
  const phone = await browser.newContext({ viewport: { width: 390, height: 844 }, deviceScaleFactor: 2 });
  const p = watch(await desk.newPage()), m = watch(await phone.newPage());
  const shot = (pg, name, fullPage = false) => pg.screenshot({ path: `${OUT}/${name}.png`, fullPage });
  const ask = async (q) => { const n = await p.locator("article").count(); await p.getByLabel("Your question").fill(q); await p.keyboard.press("Enter"); const a = p.locator("article").nth(n); await a.waitFor({ timeout: 30000 }); await p.waitForTimeout(700); return a; };
  const saves = async (click, ext) => { const [d] = await Promise.all([p.waitForEvent("download", { timeout: 30000 }), click()]); assert(d.suggestedFilename().endsWith(ext)); assert(fs.statSync(await d.path()).size > 100); };

  await step("every page opens without errors or sideways scrolling, desktop and phone", () => Promise.all([desk, desk, phone, phone].map(async (ctx, i) => {
    const pg = watch(await ctx.newPage());
    for (const u of PAGES.filter((_, n) => n % 2 === i % 2)) { await pg.goto(URL_ + u); await settled(pg); assert(await pg.locator("h1").first().isVisible()); const over = await pg.evaluate(() => document.documentElement.scrollWidth - innerWidth); assert(over <= 0, `${u} overflows by ${over}px`); }
    await pg.close();
  })));
  await step("overview filters change the figures", async () => {
    await p.goto(URL_ + "/"); await settled(p); await shot(p, "overview");
    const before = await p.locator("dl").first().innerText();
    await p.getByLabel("Region").selectOption("South"); await p.waitForURL(/region=South/); 
    await p.waitForFunction((old) => { const now = document.querySelector("dl")?.innerText; return now && now !== old; }, before, { timeout: 20000 });
  });
  await step("question, follow-up, SQL and steps", async () => {
    await p.goto(URL_ + "/copilot"); await p.getByRole("button", { name: "Which branches have declining deposits?" }).click(); await p.locator("article").waitFor(); await p.waitForTimeout(700); await p.mouse.move(5, 5); await shot(p, "copilot-answer");
    const a = await ask("Why?"); assert.match(await a.innerText(), /South contributed/);
    await a.getByRole("tab", { name: "SQL" }).click(); await a.getByRole("button", { name: "Copy SQL" }).click(); assert.match(await p.evaluate(() => navigator.clipboard.readText()), /^WITH|^SELECT/);
    await a.getByRole("tab", { name: "SQL" }).scrollIntoViewIfNeeded(); await p.evaluate(() => scrollBy(0, 350)); await p.waitForTimeout(400); await shot(p, "copilot-sql");
    await a.getByRole("tab", { name: "Steps" }).click(); assert.match(await a.innerText(), /SQL validation/);
    await saves(() => a.getByRole("button", { name: "CSV" }).click(), ".csv"); await saves(() => a.getByRole("button", { name: "PDF report" }).click(), ".pdf");
  });
  await step("write requests are refused", async () => assert.match(await (await ask("delete all customers")).innerText(), /read-only/));
  await step("the conversation survives a reload, and a new one starts empty", async () => { await p.reload(); await p.locator("article").nth(2).waitFor(); await p.getByRole("button", { name: "New conversation" }).click(); assert.equal(await p.locator("article").count(), 0); });
  await step("SQL workbench runs SELECT and blocks DROP", async () => { await p.goto(URL_ + "/data"); await p.getByRole("button", { name: "Run", exact: true }).click(); await p.getByText(/5 rows in/).waitFor(); await p.getByRole("textbox", { name: "SQL" }).fill("DROP TABLE loans"); await p.getByRole("button", { name: "Run", exact: true }).click(); await p.getByRole("alert").waitFor(); await shot(p, "sql-blocked"); });
  await step("bank report is created and listed", async () => { await p.goto(URL_ + "/reports"); await saves(() => p.getByRole("button", { name: "Create report" }).click(), ".pdf"); await p.getByText("Bank performance report, last 12 months").waitFor(); await shot(p, "reports"); });
  await step("another browser sees none of it", async () => { const c = await browser.newContext(); const o = await c.newPage(); await o.goto(URL_ + "/reports"); await o.getByText("No reports yet").waitFor(); await c.close(); });
  await step("phone menu works", async () => { await m.goto(URL_ + "/"); await settled(m); await m.getByRole("button", { name: "Open menu" }).click(); await m.getByRole("dialog").getByRole("link", { name: "Loans" }).click(); await m.getByRole("heading", { name: "Loans", exact: true }).waitFor(); await settled(m); await m.waitForTimeout(400); await shot(m, "loans-phone"); });
  for (const [u, n] of [["/customers", "customers"], ["/loans", "loans"], ["/transactions", "transactions"], ["/data-science", "data-science-churn"], ["/data-science?tab=forecast", "data-science-forecast"]]) { await p.goto(URL_ + u); await settled(p); await shot(p, n); }
  assert.deepEqual(errors, []);
  console.log(`${results.length} browser checks passed, no console errors`);
  await browser.close();
})().catch((e) => { console.error("FAILED", e); process.exit(1); });
