// Elo from before FACEIT's latest reset: marked, sorted last, and never counted as this season's. Needs Playwright and D3=<path to d3.min.js>.
// still a prospect on the page: not joined with a player, not on a team (lists.json)
const LJ0 = JSON.parse(require("fs").readFileSync(require("path").join(__dirname, "../../map/lists.json"))), PR = r => r[3] === "none" && !LJ0.same[r[9]] && !LJ0.split[r[9]] && !LJ0.on[r[9]];
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const http = require("http"), fs = require("fs"), path = require("path"), ROOT = path.join(__dirname, "../..");
const TYPE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".png": "image/png"};
// the site's own files, with one talent and one pro on last season's Elo and everyone else on this season's
const radar = JSON.parse(fs.readFileSync(ROOT + "/map/radar.json")), data = JSON.parse(fs.readFileSync(ROOT + "/map/data.json"));
radar.season = ["2026-12-09", 10]; for (const r of radar.rows) r[27] = 0; for (const n of data.nodes) if (n[22]) n[22].length = Math.min(n[22].length, 5);
const tal = radar.rows.find(r => PR(r) && r[9] && r[14]), pn = data.nodes.findIndex(n => n[7] === "signed" && n[22] && n[22][2] && radar.rows.some(r => r[9] === n[22][0])), pro = radar.rows.find(r => r[9] === data.nodes[pn][22][0]);
for (const r of [tal, pro]) { r[11] = 9876; r[14] = null; r[27] = 1; } data.nodes[pn][22][2] = 9876; data.nodes[pn][22][5] = 1;
const MADE = {"radar.json": JSON.stringify(radar), "data.json": JSON.stringify(data)};
const srv = http.createServer((q, r) => { const f = path.join(ROOT, decodeURIComponent(q.url.split("?")[0]).replace(/\/$/, "/index.html")); if (!f.startsWith(ROOT) || !fs.existsSync(f)) { r.writeHead(404); return r.end(); } r.writeHead(200, {"content-type": TYPE[path.extname(f)] || "text/plain"}); r.end(MADE[path.basename(f)] || fs.readFileSync(f)); });
let fails = 0; const ok = (n, c, got) => { if (!c) fails++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(got))); };
(async () => {
  await new Promise(go => srv.listen(0, go)); const BASE = `http://localhost:${srv.address().port}/`, errs = [];
  const br = await chromium.launch({executablePath: process.env.CHROME || undefined, args: ["--no-sandbox"]});
  const open = async vp => { const c = await br.newContext({viewport: vp}), p = await c.newPage(); await p.addInitScript(() => new MutationObserver(() => document.querySelectorAll("details.allst:not([open])").forEach(d => { d.open = true; })).observe(document, {childList: true, subtree: true})); /* they are folded under All stats */ p.on("pageerror", e => errs.push(e.message));
    await c.route(u => !u.href.startsWith("http://localhost"), r => new URL(r.request().url()).pathname.includes("/d3/") ? r.fulfill({path: process.env.D3, contentType: "text/javascript"}) : r.abort()); return p; };
  const go = async (p, h, sel) => { await p.goto("about:blank"); await p.goto(BASE + h); await p.waitForSelector(sel, {timeout: 20000}); await p.waitForTimeout(400); };
  const p = await open({width: 1440, height: 900}), elo = () => p.locator("#pbody tr").evaluateAll(a => a.map(x => x.innerText.replace(/\s+/g, " ")));
  await go(p, "#view=upcoming", "#pbody td.pn"); await p.click("#sbtn"); await p.click("#sgrp [data-sg=all]"); await p.click("#fbtn"); await p.waitForTimeout(500); ok("the highest Elo in Talents isn't last season's", !(await elo()).some(t => /9,876|last season/.test(t)), (await elo())[0]);
  await p.click('#phr [data-sort="elo"]'); ok("nor the lowest", !/last season/.test((await elo())[0])); await p.click('#phr [data-sort="elo"]');
  await p.fill("#pq", tal[0]); await p.waitForTimeout(400); ok("marked, with no place yet", (await elo()).some(t => /9,876 ?last season/.test(t) && /not ranked yet/.test(t)), await elo()); await p.screenshot({path: "/tmp/season-talents.png"});
  await p.selectOption("#rlvl", "4000"); await p.waitForTimeout(300); ok("doesn't pass the Elo filter", !(await elo()).some(t => /9,876/.test(t)), await elo());
  await p.selectOption("#rlvl", ""); await p.fill("#pq", ""); await p.click('[data-find="low"]'); await p.waitForTimeout(400); await p.click('#phr [data-sort="elo"]'); ok("Low tier: the same", !/last season/.test((await elo())[0]));
  for (const g of ["low", "pro", "upcoming"]) {   // sorting by a number column broke the list on 22 Dec 2026
    await p.click(`[data-find="${g}"]`); await p.waitForTimeout(400); if (g !== "upcoming") { await p.click("#sbtn"); await p.click("#sgrp [data-sg=all]"); } await p.waitForTimeout(400); const ks = await p.locator("#phr [data-sort]").evaluateAll(b => b.map(x => x.dataset.sort)), bad = [];
    for (const k of ks) { const e0 = errs.length; await p.click(`#phr [data-sort="${k}"]`); if (errs.length > e0 || !(await p.locator(`#phr th[aria-sort] [data-sort="${k}"]`).count()) || (await p.locator("#pbody tr").count()) < 50) bad.push(k); }
    ok(`${g} sorts by all ${ks.length} columns`, ks.length > 20 && !bad.length, bad); }
  await go(p, "#player=fc:" + tal[9], "#profile .facts"); await p.waitForFunction(() => /Elo, last season/.test(document.querySelector("#profile").innerText)); ok("profile says so", /not ranked in Season 10 yet/.test(await p.locator("#profile").innerText())); await p.screenshot({path: "/tmp/season-profile.png"});
  await go(p, "#view=pro&sort=-fc", "#pbody td.pn"); await p.evaluate(() => localStorage.removeItem("pp-lmore")); await go(p, "#view=pro&sort=-fc", "#pbody td.pn"); ok("Pros: no FACEIT there, and an old link sorted by it still opens", !(await p.locator('#phr [data-sort="fc"]').count()) && !/last season/.test(await p.locator("#pbody").innerText()) && (await p.locator("#pbody tr").count()) > 50);
  const m = await open({width: 390, height: 844}); await go(m, "#view=upcoming", "#pbody tr"); await m.fill("#pq", tal[0]); await m.waitForTimeout(400); ok("phone: no sideways scroll", await m.evaluate(() => document.documentElement.scrollWidth <= innerWidth)); await m.screenshot({path: "/tmp/season-phone.png"});
  ok("no script errors", !errs.length, errs); await br.close(); srv.close(); console.log(fails ? fails + " FAILED" : "all passed"); process.exit(fails ? 1 : 0);
})();
