// Browser tests of docs/index.html on made-up deals, so they don't depend on this week's flyers.
// cd tests && npm install && npx playwright install chromium && npm test
import assert from "node:assert/strict"; import fs from "node:fs"; import http from "node:http"; import path from "node:path"; import { fileURLToPath } from "node:url";
import { chromium } from "playwright";
const DOCS = path.resolve(path.dirname(fileURLToPath(import.meta.url)), "../docs");
const NOW = "2026-12-19T10:00:00+01:00", T = "2026-12-19", TM = "2026-12-20", END = "2026-12-24";
const deal = (store, name, price, unit, unit_price, unit_basis, category, more = {}) => ({ store, upcoming: false, name, brand: null, unit, price, old_price: null, discount: null, club_price: null, category, note: null,
  valid_from: "2026-12-14", valid_to: END, page: 1, image: null, unit_price, unit_basis, hist: null, ...more });
const M = "Mliečne a vajcia", S = "Sladké a slané", O = "Ovocie a zelenina";
const DEALS = [
  deal("Tesco", "Maslo", 1.5, "250 g", 6, "kg", M), deal("Lidl", "Tatranské maslo", 1.25, "250 g", 5, "kg", M, { valid_to: TM }), deal("Billa", "Maslo", 0.9, "100 g", 9, "kg", M),
  deal("Kaufland", "Maslo", 1, "250 g", 4, "kg", M, { valid_to: "2026-12-18" }),                                       // ended yesterday
  deal("Lidl", "Maslové sušienky", 0.5, "250 g", 2, "kg", S), deal("Kaufland", "Perla s maslovou príchuťou", 1, "500 g", 2, "kg", M), // not butter
  deal("Tesco", "Mlieko 1,5 %", 0.8, "1 l", 0.8, "l", M), deal("Lidl", "Mlieko", 0.9, "1 l", 0.9, "l", M), deal("Tesco", "Telové mlieko", 2, "400 ml", 5, "l", "Drogéria a čistenie"),
  deal("Tesco", "Banány", 1.2, "1 kg", 1.2, "kg", O, { valid_to: TM }), deal("Lidl", "Banány", 1, "1 kg", 1, "kg", O, { note: "s Lidl Plus" }), deal("Billa", "Banány v čokoláde", 1, "100 g", 10, "kg", S, { valid_to: TM }),
  deal("Tesco", "Vajcia M", 2, "10 ks", null, null, M), deal("Tesco", "Káva <img src=x onerror=window.hacked=1>", 5, "500 g", 10, "kg", "Trvanlivé potraviny", { club_price: 4 }),
  ...Array.from({ length: 95 }, (_, i) => deal("Kaufland", `Keks číslo ${i}`, 1, "100 g", 10, "kg", S)),
];
const DATA = { week: T, generated: T + "T08:00:00", source: "ai", complete: true, deals: DEALS,
  stores: Object.fromEntries(["Tesco", "Billa", "Lidl", "Kaufland"].map(s => [s, { valid_from: "2026-12-14", valid_to: END, web: "https://example.test/" + s }])) };
const WATCH = ["maslo", "mlieko", "banány"];
const mime = { ".html": "text/html; charset=utf-8", ".js": "text/javascript", ".json": "application/json", ".png": "image/png", ".webmanifest": "application/manifest+json" };
const serve = () => new Promise(ok => { const s = http.createServer((q, r) => { let p = new URL(q.url, "http://x").pathname; if (p.endsWith("/")) p += "index.html";
  const f = path.join(DOCS, p), body = p === "/deals.json" ? JSON.stringify(DATA) : p === "/images.json" ? "{}" : fs.existsSync(f) ? fs.readFileSync(f) : null;
  r.writeHead(body == null ? 404 : 200, { "Content-Type": mime[path.extname(p)] || "text/plain" }); r.end(body); }).listen(0, "127.0.0.1", () => ok(s)); });

const browser = await chromium.launch(), server = await serve(), tests = {};
async function open({ storage = {}, data, now = NOW, rpc, sw = "block", srv = server, ready = "#view *", tab: start = "home", hash = "", status } = {}) {
  const ctx = await browser.newContext({ viewport: { width: 375, height: 812 }, hasTouch: true, isMobile: true, serviceWorkers: sw, locale: "sk-SK", timezoneId: "Europe/Bratislava" }), page = await ctx.newPage();
  page.errors = []; page.on("pageerror", e => page.errors.push(e.message));
  if (sw === "block") await ctx.route(u => u.hostname !== "127.0.0.1", r => rpc && r.request().url().includes("/rpc/") ? rpc(r) : r.abort());
  if (status) await ctx.route("**/deals.json", r => r.fulfill({ status, body: "" }));
  if (data) await ctx.route("**/deals.json", r => r.fulfill({ json: data }));
  await page.clock.setFixedTime(new Date(now));
  await ctx.addInitScript(s => { if (sessionStorage.seeded) return; sessionStorage.seeded = 1; for (const k in s) localStorage.setItem(k, JSON.stringify(s[k])); }, storage);
  await page.goto(`http://127.0.0.1:${srv.address().port}/${hash}`); if (start) { await page.locator("#view *").first().waitFor(); await page.tap(`nav [data-tab="${start}"]`); } await page.locator(ready).first().waitFor();
  return { ctx, page, get: k => page.evaluate(k => JSON.parse(localStorage.getItem(k)), k), names: () => page.locator(".deal").evaluateAll(a => a.map(c => c.querySelector(".store")?.textContent + " " + c.querySelector(".name").textContent)) };
}
const tab = (page, t) => page.tap(`nav [data-tab="${t}"]`);

tests["cheapest butter per kg: real butter only, all stores, cheapest first"] = async () => {
  const { page, names } = await open(); await page.fill("#q", "maslo"); await page.locator(".deal").first().waitFor();
  assert.deepEqual((await names()).slice(0, 3), ["Lidl Tatranské maslo", "Tesco Maslo", "Billa Maslo"]);
  assert.match(await page.locator(".deal").first().innerText(), /najlacnejšie/); assert.equal(await page.locator(".end.good").count(), 1);
  assert.ok(!(await names()).includes("Kaufland Maslo"), "ended deals are not offered"); return page;
};
tests["10-item question: the store with everything at the lowest cost wins, not the lowest subtotal"] = async () => {
  const { page } = await open({ storage: { "akcie.watch": WATCH } });
  // Lidl .25 kg * 5 + .9 + 1 = 3.15, Tesco 1.5 + .8 + 1.2 = 3.5, Billa only butter 2.25
  assert.equal(await page.locator("#verdict .big").innerText(), "v Lidli za 3,15 €");
  await page.tap("[data-cmp] summary"); assert.deepEqual(await page.locator("[data-cmpstore]").evaluateAll(a => a.map(x => x.dataset.cmpstore)), ["Lidl", "Tesco", "Billa", "Kaufland"]);
  const billa = await page.locator('[data-cmpstore="Billa"]').innerText(); assert.match(billa, /1 z 3/); assert.match(billa, /Nemá v akcii: mlieko, banány/); assert.match(billa, /v Lidli: 1,25 €/);
  await page.tap("[data-fill]"); assert.equal((await page.evaluate(() => JSON.parse(localStorage["akcie.mylist"]))).length, 3); assert.match(await page.locator("#listBadge").innerText(), /3/); return page;
};
tests["our things ending tomorrow: exactly those"] = async () => {
  const { page, names } = await open({ storage: { "akcie.watch": WATCH } }); await page.tap('[data-ends="tomorrow"]');
  assert.deepEqual(await names(), ["Lidl Tatranské maslo", "Tesco Banány"]); return page;
};
tests["just after midnight 'tomorrow' is the phone's tomorrow"] = async () => {
  const { page, names } = await open({ storage: { "akcie.watch": WATCH }, now: "2026-12-19T00:20:00+01:00" }); await page.tap('[data-ends="tomorrow"]');
  assert.deepEqual(await names(), ["Lidl Tatranské maslo", "Tesco Banány"]); return page;
};
tests["the app opens on Všetky akcie with every store"] = async () => {
  const { page } = await open({ tab: null, ready: ".deal", storage: { "akcie.watch": WATCH } }); assert.equal(await page.locator("nav [aria-current]").innerText(), "Všetky akcie");
  assert.equal(await page.locator("[data-shop]").count(), 4); assert.ok(await page.locator("#filtersBtn").isVisible()); return page;
};
tests["first start: pick items by tapping, then the answer"] = async () => {
  const { page, get } = await open({ ready: ".pick" }); for (const w of WATCH) await page.tap(`[data-item="${w}"]`);
  await page.fill("#watchText", "Keks"); await page.press("#watchText", "Enter"); await page.tap("[data-finish]");
  assert.deepEqual(await get("akcie.watch"), [...WATCH, "Keks"]); assert.ok(await page.locator("#verdict").isVisible()); return page;
};
tests["offline: the app and the last deals open without a network"] = async () => {
  const srv = await serve(), { page, ctx } = await open({ sw: "allow", srv, storage: { "akcie.watch": WATCH } });
  await page.evaluate(() => navigator.serviceWorker.ready); await page.waitForFunction(async () => !!(await caches.match("deals.json")) && !!(await caches.match("./")));
  srv.closeAllConnections(); await new Promise(ok => srv.close(ok)); await ctx.setOffline(true); await page.reload(); await tab(page, "home"); await page.locator("#verdict").waitFor();
  assert.match(await page.locator("#view").innerText(), /Si offline/); assert.equal(await page.locator("#verdict .big").innerText(), "v Lidli za 3,15 €");
  await page.locator(".deal .addbtn").first().tap(); await page.reload(); await tab(page, "home"); await page.locator("#verdict").waitFor(); assert.match(await page.locator("#listBadge").innerText(), /1/); return page;
};
const OLD_ITEM = { key: "Tesco|Maslo|1.5", name: "Maslo", store: "Tesco", price: 1.5, old_price: null, unit: "250 g", qty: 2, min: 1, cat: M, done: false, t: 1 };
tests["data saved by the previous version keeps working"] = async () => {
  const storage = { "akcie.mylist": [OLD_ITEM, { key: "own|chlieb|1", name: "chlieb", store: "Vlastné", price: null, done: false, t: 1 }], "akcie.watch": ["Maslo", "Pilsner"], "akcie.closed": ["Tesco"], "akcie.hidden": ["Billa"], "akcie.sort": "price",
    "akcie.quick": [], "akcie.stores": [], "akcie.cat": "", "akcie.target": "mine", "akcie.theme": "light", "akcie.emp": false, "akcie.shopMode": false };
  const { page, get, names } = await open({ storage });
  assert.equal(await page.evaluate(() => document.documentElement.dataset.theme), "light");
  assert.ok((await names()).length >= 1); assert.equal(await page.locator('[data-cmpstore="Billa"]').count(), 0, "hidden store is not compared");
  await tab(page, "list"); const list = await page.locator("#view").innerText(); assert.match(list, /2 × 1,50 €/); assert.match(list, /chlieb/);
  await tab(page, "deals"); assert.equal(await page.locator('[data-shop="Tesco"]').getAttribute("open"), null);
  for (const k in storage) assert.deepEqual(await get(k), storage[k], k); return page;
};
tests["list from before sharing existed becomes the personal list"] = async () => {
  const { page, get } = await open({ storage: { "akcie.list": [OLD_ITEM] } }); assert.equal((await get("akcie.mylist"))[0].key, OLD_ITEM.key); assert.deepEqual(await get("akcie.list"), []); return page;
};
tests["shared list: shows the other phone's items, sends ours, a delete wins"] = async () => {
  let remote = { list: [{ key: "own|chlieb|1", name: "chlieb", store: "Vlastné", price: null, done: false, t: 5 }], tomb: {} }; const CODE = "abcd-efgh-jkmn-pqrs";
  const rpc = r => { const b = r.request().postDataJSON(); assert.equal(b.p_code, CODE); if (r.request().url().endsWith("save_household")) remote = b.p_data; return r.fulfill({ json: r.request().url().endsWith("get_household") ? { data: remote } : null }); };
  const { page } = await open({ storage: { "akcie.code": CODE, "akcie.target": "shared", "akcie.watch": WATCH }, rpc });
  const until = async f => { for (let i = 0; i < 100 && !f(); i++) await page.waitForTimeout(50); assert.ok(f()); };
  await page.waitForFunction(() => document.querySelector("#listBadge").textContent === "1");
  await page.locator(".deal .addbtn").first().tap(); await until(() => remote.list.length === 2); assert.ok(remote.list.some(i => i.name === "Tatranské maslo" && i.price === 1.25));
  await tab(page, "list"); await page.tap('[data-del="own|chlieb|1"]'); await until(() => remote.tomb["l:own|chlieb|1"]); assert.equal(remote.list.length, 1); return page;
};
tests["card prices: counted with cards, left out without them; employee card on top"] = async () => {
  const { page } = await open({ storage: { "akcie.watch": ["banány", "káva"] } }), price = w => page.locator(".deal", { has: page.locator(".word", { hasText: w }) }).locator(".price").textContent();
  assert.equal(await price("banány"), "1,00 €"); assert.equal(await price("káva"), "4,00 €");
  await page.tap("#settingsBtn"); await page.locator("#setCards").setChecked(false); assert.equal(await price("banány"), "1,20 €"); assert.equal(await price("káva"), "5,00 €");
  await page.locator("#setCards").setChecked(true); await page.locator("#setEmp").setChecked(true); assert.equal(await price("káva"), "3,40 €"); return page;
};
tests["an unprocessed store is named"] = async () => {
  const data = structuredClone(DATA); data.complete = false; data.stores.Lidl.todo = 12; data.deals = data.deals.filter(d => d.store !== "Lidl");
  const { page } = await open({ storage: { "akcie.watch": WATCH }, data }); assert.match(await page.locator('[data-todo="Lidl"]').innerText(), /Lidl: nový leták ešte nie je spracovaný \(zostáva 12 strán\)/i);
  await tab(page, "deals"); assert.equal(await page.locator('[data-todo="Lidl"]').count(), 1); return page;
};
tests["when the deals can't be loaded, the app says so"] = async () => {
  const { page } = await open({ status: 500, ready: "text=Nepodarilo sa načítať akcie" }); assert.ok(await page.locator("text=Nepodarilo sa načítať akcie").isVisible()); return page;
};
tests["old data is admitted"] = async () => { const { page } = await open({ now: "2026-12-23T10:00:00+01:00" }); assert.match(await page.locator("#view").innerText(), /naposledy stiahnuté 19\.12\./); return page; };
tests["catalogue: scrolling reaches every deal, adding doesn't jump"] = async () => {
  const { page } = await open(); await tab(page, "deals"); const rows = page.locator('[data-shop="Kaufland"] .deal'); assert.ok(await rows.count() < 60, "drawn in parts");
  for (let i = 0; i < 40 && await page.locator(".more").count(); i++) { await page.evaluate(() => scrollTo(0, document.body.scrollHeight)); await page.waitForTimeout(60); }
  assert.equal(await rows.count(), 96); const add = rows.nth(60).locator(".addbtn"); await add.scrollIntoViewIfNeeded(); const y = await page.evaluate(() => scrollY); await add.tap();
  assert.equal(await page.evaluate(() => scrollY), y); assert.equal(await rows.count(), 96); assert.match(await add.getAttribute("class"), /on/); return page;
};
tests["list: a typed item shows its offer; ticking it off makes it a suggestion"] = async () => {
  const { page } = await open({ storage: { "akcie.watch": ["mlieko"] } }); await tab(page, "list"); await page.fill("#addText", "maslo"); await page.press("#addText", "Enter");
  assert.match(await page.locator(".item").innerText(), /V akcii v Lidli: Tatranské maslo, 1,25 €/);
  await tab(page, "home"); assert.equal(await page.locator(".word", { hasText: "maslo" }).count(), 1, "open list items join our items");
  await tab(page, "list"); await page.locator("[data-done]").tap(); await page.tap("#clearDone"); await tab(page, "home"); await page.tap('[data-item="maslo"]');
  assert.deepEqual(await page.evaluate(() => JSON.parse(localStorage["akcie.watch"])), ["mlieko", "maslo"]); return page;
};
tests["detail, filters and shop mode open; names from flyers are never run as code"] = async () => {
  const { page } = await open({ storage: { "akcie.watch": ["káva"] } }); await page.locator(".deal .name").tap(); await page.locator("#sheet.open").waitFor(); assert.match(await page.locator("#sheet").innerText(), /<img/); await page.locator("#sheet .sclose").tap();
  await page.locator("#sheetBack").waitFor({ state: "hidden" }); await page.locator(".deal .addbtn").tap(); await tab(page, "deals"); await page.tap("#filtersBtn"); await page.tap('[data-quick="watched"]'); await page.tap("#fDone"); assert.equal(await page.locator(".deal").count(), 1);
  await page.locator("#sheetBack").waitFor({ state: "hidden" }); await tab(page, "list"); await page.tap("#shopModeOn"); assert.match(await page.locator("#view").innerText(), /V košíku 0 \/ 1/); assert.equal(await page.evaluate(() => window.hacked), undefined); return page;
};
tests["no emojis"] = async () => { assert.doesNotMatch(fs.readFileSync(path.join(DOCS, "index.html"), "utf8"), /\p{Extended_Pictographic}/u); };

const only = process.argv[2], jobs = Object.entries(tests).filter(([n]) => !only || n.includes(only)); let failed = 0;
const worker = async () => { for (let j; (j = jobs.shift());) { const [name, fn] = j; let page;
  try { page = await fn(); assert.deepEqual(page?.errors ?? [], []); console.log("ok    " + name); } catch (e) { failed++; console.log("FAIL  " + name + "\n      " + e.message.split("\n").slice(0, 8).join("\n      ")); } } };
await Promise.all(Array.from({ length: 4 }, worker));
await browser.close(); server.closeAllConnections(); server.close(); console.log(failed ? `${failed} failed` : "all passed"); process.exit(failed ? 1 : 0);
