import { chromium } from "@playwright/test";
const OUT = process.env.OUT, URL = "http://localhost:5174/life-event";
const b = await chromium.launch({ channel: "chrome" }).catch(e => { console.log("no chrome", String(e).slice(0, 200)); return chromium.launch(); }); const log = (...a) => console.log(...a);
async function open(o = {}) {
  const ctx = await b.newContext({ viewport: o.vp ?? { width: 1280, height: 800 } }); const p = await ctx.newPage(); p.setDefaultTimeout(o.t ?? 60000);
  p.on("pageerror", e => log("  PAGEERROR", e.message)); p.on("console", m => m.type() === "error" && log("  CONSOLE", m.text().slice(0, 200)));
  p.on("request", r => { if (/:800\d/.test(r.url()) && r.method() === "POST") log("  >>", r.url().split("/").slice(3).join("/"), r.postData()); });
  if (o.clock) await p.clock.setFixedTime(new Date(o.clock));
  if (o.old) await p.route("http://localhost:8000/**", r => r.continue({ url: r.request().url().replace(":8000", ":8001") }));
  if (o.route) await o.route(p);
  await p.goto(URL); if (!o.nowait) await p.getByRole("heading", { name: /Tax year/ }).waitFor(); return p;
}
const main = p => p.evaluate(() => document.querySelector("main").innerText.replace(/\n+/g, " | "));
const bad = p => p.evaluate(() => [...document.querySelectorAll("input:invalid")].map(i => `${i.id || i.name || i.closest("label")?.innerText}=${JSON.stringify(i.value)}: ${i.validationMessage}`));
const alerts = p => p.evaluate(() => [...document.querySelectorAll("main [role=alert]")].map(e => e.innerText));
const act = p => p.evaluate(() => { const e = document.activeElement; return `${e.tagName}#${e.id}[${e.name ?? ""}] ${(e.getAttribute("aria-label") || e.labels?.[0]?.innerText || e.innerText || "").slice(0, 60)}`; });
const dis = p => p.evaluate(() => [...document.querySelectorAll("main button")].map(b => `${b.innerText.split("\n")[0]}:${b.disabled ? "off" : "on"}`).join(", "));
async function setup(p, v) {
  await p.fill("#person-age", String(v.age)); await p.selectOption("#person-state", v.state ?? "CA"); await p.fill("#person-income", String(v.pay));
  await p.selectOption("#filing-status", v.status); if (v.sp) { await p.getByLabel("Spouse’s age").fill(String(v.sp[0])); await p.getByLabel("Spouse’s annual pay ($)").fill(String(v.sp[1])); }
}
async function ev(p, name, fill = {}, tick) {
  await p.getByRole("button", { name: new RegExp("^" + name + ":") }).click();
  for (const [k, x] of Object.entries(fill)) await p.locator(`[name=${k}]`).fill(String(x));
  if (tick) await p.locator("[name=qualifies]").check();
  await p.getByRole("button", { name: "Compare", exact: true }).click();
  await Promise.race([p.getByRole("button", { name: "Back to setup" }).waitFor(), p.locator("main [role=alert]").first().waitFor()]).catch(e => log("  no result"));
}
const step = async (name, f) => { log("\n### " + name); try { await f(); } catch (e) { log("  FAILED", String(e).slice(0, 400)); } };
const M = "married_filing_jointly", H = "head_of_household", S = "single";
const visitors = {
  "single renter": { age: 28, pay: 45000, status: S, m: { age: 30, pay: 50000 }, tick: true }, "joint couple": { age: 40, pay: 90000, status: M, sp: [38, 40000] },
  "single parent": { age: 32, pay: 28000, status: H, m: { age: 34, pay: 30000 } }, "age 70": { age: 70, pay: 20000, status: S, m: { age: 68, pay: 0 } }, "zero pay": { age: 35, pay: 0, status: S, m: { age: 35, pay: 0 } } };
for (const [n, v] of Object.entries(visitors)) await step("VISITOR " + n, async () => {
  const p = await open(); await setup(p, v); await p.getByRole("button", { name: "Calculate current taxes" }).click(); await p.getByText("Your tax situation in").waitFor(); log("SETUP", await main(p));
  for (const [e, f] of [["Having a child", {}], ["Getting married", v.m], ["Getting a raise", { percent: 25 }], ["Retiring", { social: 24000, pension: 0 }]]) {
    if (!f) { log("(no marriage button:", await p.getByRole("button", { name: /^Getting married:/ }).count(), ")"); continue; }
    await ev(p, e, f); log("RESULT", e, "::", await main(p)); if (n === "single renter" && e === "Getting married") await p.screenshot({ path: `${OUT}/marry.png`, fullPage: true });
    await p.getByRole("button", { name: "Back to setup" }).click({ timeout: 5000 }).catch(() => {});
  }
  if (v.tick) { await ev(p, "Having a child", {}, true); log("RESULT child ticked ::", await main(p)); }
  await p.context().close();
});
await step("KEYBOARD", async () => {
  const p = await open(); await p.locator("#person-age").focus();
  for (let i = 0; i < 9; i++) { log("  focus", await act(p)); await p.keyboard.press("Tab"); }
  await p.getByRole("button", { name: /^Retiring:/ }).focus(); await p.keyboard.press("Enter"); log("  after Enter on Retiring:", await act(p)); await p.keyboard.press("Tab"); log("  tab:", await act(p));
  await p.keyboard.type("24000"); await p.keyboard.press("Tab"); log("  tab:", await act(p)); await p.keyboard.type("0"); await p.keyboard.press("Enter");
  await p.getByRole("button", { name: "Back to setup" }).waitFor(); log("  after result:", await act(p)); await p.keyboard.press("Tab"); log("  tab:", await act(p));
  await p.getByRole("button", { name: "Back to setup" }).focus(); await p.keyboard.press("Enter"); log("  back:", await act(p), "kept", await p.locator("[name=social]").inputValue());
});
await step("ENTRIES own", async () => {
  const p = await open(); await p.getByRole("button", { name: /^Getting a raise:/ }).click();
  for (const [id, x] of [["age", ""], ["age", "17"], ["age", "101"], ["age", "35.5"], ["income", ""], ["income", "-5"], ["income", "1e12"], ["income", "0.005"]]) {
    await p.fill("#person-" + id, x); await p.locator("#person-" + id).blur(); log(id, JSON.stringify(x), "shown", await p.inputValue("#person-" + id), "| alerts", await alerts(p), "| invalid", await bad(p), "|", await dis(p));
    if (await p.getByRole("button", { name: "Calculate current taxes" }).isEnabled()) { await p.getByRole("button", { name: "Calculate current taxes" }).click(); await p.waitForTimeout(6000); log("   sent:", await alerts(p)); }
    await p.fill("#person-" + id, id === "age" ? "35" : "75000");
  }
  log("after repairing the entry, alerts:", await alerts(p));
});
await step("ENTRIES event fields", async () => {
  const p = await open();
  for (const [e, f] of [["Getting a raise", { percent: "" }], ["Getting a raise", { percent: -10 }], ["Getting a raise", { percent: 0 }], ["Getting a raise", { percent: 1e9 }], ["Getting a raise", { percent: 33.333 }], ["Getting married", { age: "", pay: "" }], ["Getting married", { age: 17, pay: -1 }], ["Getting married", { age: 35, pay: 26000000 }], ["Getting married", { age: 35, pay: 24999999 }], ["Retiring", { social: -1, pension: "" }], ["Retiring", { social: 0, pension: 0 }], ["Retiring", { social: 30000000, pension: 0 }]]) {
    log("--", e, JSON.stringify(f)); await p.getByRole("button", { name: new RegExp("^" + e + ":") }).click(); log("  stale alerts on opening:", await alerts(p));
    for (const [k, x] of Object.entries(f)) await p.locator(`[name=${k}]`).fill(String(x));
    await p.getByRole("button", { name: "Compare", exact: true }).click(); await p.waitForTimeout(300); log("  invalid", await bad(p));
    await p.getByRole("status", { name: "Calculating" }).waitFor({ state: "detached" }); await p.waitForTimeout(300);
    const back = p.getByRole("button", { name: "Back to setup" }); if (await back.count()) { log("  RESULT", (await main(p)).slice(0, 700)); await back.click(); } else log("  alerts", await alerts(p));
  }
});
await step("JOINT blanks and changing status", async () => {
  const p = await open(); await p.selectOption("#filing-status", M); await p.getByRole("button", { name: /^Having a child:/ }).click(); await p.getByRole("button", { name: "Compare", exact: true }).click(); log("blank spouse: invalid", await bad(p), "focus", await act(p));
  await p.getByLabel("Spouse’s age").fill("38"); await p.getByLabel("Spouse’s annual pay ($)").fill("-3"); log("negative", await bad(p)); await p.getByLabel("Spouse’s annual pay ($)").fill("26000000"); await p.getByRole("button", { name: "Compare", exact: true }).click(); await p.locator("main [role=alert]").first().waitFor(); log("huge spouse pay:", await alerts(p));
  await p.getByLabel("Spouse’s annual pay ($)").fill("0"); await p.getByRole("button", { name: "Compare", exact: true }).click(); await p.getByRole("button", { name: "Back to setup" }).waitFor(); await p.getByRole("button", { name: "Back to setup" }).click();
  await p.selectOption("#filing-status", S); log("now single; event form open?", await p.getByRole("button", { name: "Compare", exact: true }).count()); await p.selectOption("#filing-status", M); log("spouse kept:", await p.getByLabel("Spouse’s age").inputValue(), await p.getByLabel("Spouse’s annual pay ($)").inputValue());
});
await step("SWITCHING events", async () => {
  const p = await open(); await p.getByRole("button", { name: /^Getting married:/ }).click(); await p.locator("[name=age]").fill("40"); await p.locator("[name=pay]").fill("52000"); await p.getByRole("button", { name: /^Getting a raise:/ }).click(); await p.locator("[name=percent]").fill("10"); await p.getByRole("button", { name: /^Getting married:/ }).click(); log("partner after switching away and back:", JSON.stringify(await p.locator("[name=age]").inputValue()), JSON.stringify(await p.locator("[name=pay]").inputValue()));
});
for (const vp of [{ width: 1280, height: 800 }, { width: 390, height: 844 }]) await step("TRY ANOTHER " + vp.width, async () => {
  const p = await open({ vp }); await ev(p, "Getting a raise", { percent: 10 }); await p.getByRole("button", { name: "Retiring" }).click(); await p.waitForTimeout(500);
  log(await p.evaluate(() => { const r = document.querySelector("[name=social]").getBoundingClientRect(); return `scrollY ${scrollY}, field top ${r.top}, window ${innerHeight}`; }), "focus", await act(p)); await p.screenshot({ path: `${OUT}/another-${vp.width}.png` });
});
await step("YEAR slow, 6 s", async () => {
  const p = await open({ nowait: true, route: p => p.route("**/household/validate", async r => { await new Promise(x => setTimeout(x, 6000)); await r.continue(); }) });
  await p.waitForTimeout(1500); log(await main(p)); log(await dis(p)); await p.screenshot({ path: `${OUT}/slow.png`, fullPage: true });
});
await step("YEAR over 30 s", async () => {
  const p = await open({ nowait: true, route: p => p.route("**/household/validate", async r => { await new Promise(x => setTimeout(x, 40000)); await r.continue().catch(() => {}); }) });
  await p.locator("main [role=alert]").first().waitFor(); log(await alerts(p), await dis(p)); await p.waitForTimeout(12000); log("10 s after it would have answered:", await alerts(p), await dis(p));
});
for (const clock of ["2027-01-01T12:00:00Z", "2036-06-01T12:00:00Z"]) await step("VISITOR'S CLOCK " + clock, async () => { const p = await open({ clock }); log((await main(p)).slice(0, 260)); });
await step("OLD API, new page", async () => {
  const p = await open({ old: true }); log((await main(p)).slice(0, 260)); await ev(p, "Having a child"); log("UNTICKED", await main(p)); await p.getByRole("button", { name: "Back to setup" }).click(); await ev(p, "Having a child", {}, true); log("TICKED", await main(p)); await p.getByRole("button", { name: "Back to setup" }).click(); await ev(p, "Getting married", { age: 33, pay: 60000 }); log("MARRY", await main(p));
});
await b.close();
