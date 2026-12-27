// Impact figures from under 20 maps are grey, and don't count as what stands out. Openings won and flashes that blinded need 50, clutches 100. Needs Playwright and D3=<path to d3.min.js>.
// still a prospect on the page: not joined with a player, not on a team (lists.json)
const LJ0 = JSON.parse(require("fs").readFileSync(require("path").join(__dirname, "../../map/lists.json"))), PR = r => r[3] === "none" && !LJ0.same[r[9]] && !LJ0.split[r[9]] && !LJ0.on[r[9]];
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const http = require("http"), fs = require("fs"), path = require("path"), ROOT = path.join(__dirname, "../..");
const TYPE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".png": "image/png"};
// the site's own files, with made-up Impact figures for the 240 highest by Elo: from 10, 20, 30 and 50 maps by turns, better the higher the Elo
const radar = JSON.parse(fs.readFileSync(ROOT + "/map/radar.json")), MAPS = [10, 20, 30, 50];
for (const r of radar.rows) { r[26] = []; r[28] = []; }
const tal = radar.rows.filter(r => PR(r) && r[9] && r[11] && !r[27] && r[24].length && !r[25].length).sort((a, b) => b[11] - a[11]).slice(0, 240);
tal.forEach((r, i) => { const m = MAPS[i % 4]; r[26] = [m, m * 21, 25 - i / 20, Math.round(70 - i / 8), 60, 40, 5, Math.round(100 - i / 4) / 100, 50, 5, i % 5 ? "Entry" : "Support"]; });
// what else could stand out is made average
for (const r of tal) if (r[24].length) { r[24][4] = 50; r[24][9] = 10; r[24][7] = 0; }
tal[3][24][7] = 12;   // a change in ADR big enough to mean something; under 11 is grey
tal[1][30] = ["2026-12-20", "2026-12-18"]; tal[3][30] = ["2026-12-20", "2026-12-20"]; tal[0].length = Math.min(tal[0].length, 30);   // when they were read; the first from a file without it
const MADE = {"radar.json": JSON.stringify(radar), "opponents.json": JSON.stringify({keys: [], rows: {}})};
const srv = http.createServer((q, r) => { const f = path.join(ROOT, decodeURIComponent(q.url.split("?")[0]).replace(/\/$/, "/index.html")), made = MADE[path.basename(f)]; if (!f.startsWith(ROOT) || (!made && !fs.existsSync(f))) { r.writeHead(404); return r.end(); } r.writeHead(200, {"content-type": TYPE[path.extname(f)] || "application/octet-stream"}); r.end(made || fs.readFileSync(f)); });
let fails = 0; const ok = (n, c, got) => { if (!c) fails++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(got))); };
(async () => {
  await new Promise(go => srv.listen(0, go)); const BASE = `http://localhost:${srv.address().port}/`, errs = [];
  const br = await chromium.launch({executablePath: process.env.CHROME || undefined, args: ["--no-sandbox"]});
  const open = async vp => { const c = await br.newContext({viewport: vp}), p = await c.newPage(); p.on("pageerror", e => errs.push(e.message));
    await c.route(u => !u.href.startsWith("http://localhost"), r => new URL(r.request().url()).pathname.includes("/d3/") ? r.fulfill({path: process.env.D3, contentType: "text/javascript"}) : r.abort()); return p; };
  const go = async (p, h, sel) => { await p.goto("about:blank"); await p.goto(BASE + h); await p.waitForSelector(sel, {timeout: 20000}); await p.waitForTimeout(600); };
  const p = await open({width: 1440, height: 900}); await go(p, "#view=upcoming", "#pbody tr"); await p.click("#sbtn"); await p.click("#sgrp [data-sg=all]"); await p.waitForTimeout(400);
  const row = nick => p.evaluate(n => { const r = [...document.querySelectorAll("#pbody tr")].find(r => r.querySelector(".pn .lnk, .pn [data-prof]").innerText.trim().endsWith(n)), t = r && [...r.querySelectorAll("td.thin")]; return r && {grey: t.length, which: t.map(x => x.textContent.trim().split(" ")[0]),  color: t.length && getComputedStyle(t[0]).color, name: getComputedStyle(r.querySelector("td.n")).color, sub: ""}; }, nick);
  const [a, b, c, d] = [await row(tal[0][0]), await row(tal[1][0]), await row(tal[2][0]), await row(tal[3][0])];
  ok("10 maps: every Impact figure is grey", a && a.grey >= 8 && a.color !== a.name, a); 
  ok("20 and 30 maps: only openings won and clutches", b && c && b.grey === 2 && c.grey === 2, [b, c]); ok("50 maps: only clutches", d && d.grey === 1 && d.which[0] === "60%", d);
  ok("Support from an older file is called Utility", await p.evaluate(() => { const o = [...document.querySelector("#rrole").options].map(o => o.textContent); return o.some(t => /^Utility \([1-9]/.test(t)) && !o.some(t => /Support/.test(t)); })); await p.screenshot({path: "/tmp/thin-list.png"});
  const prof = async r => { await go(p, "#player=fc:" + r[9], ".pfhead"); await p.waitForSelector(".gemcard", {state: "attached"}); return p.evaluate(() => { const g = document.querySelector(".gemcard"); document.querySelectorAll("details.allst").forEach(d => { d.open = true; }); return {thin: g.querySelectorAll(".facts .thin").length, says: /Grey because under 20 maps/.test(g.textContent), so: [...document.querySelectorAll(".so li strong")].map(x => x.textContent)}; }); };
  let v = await prof(tal[0]); ok("profile, 10 maps: grey, says why, and nothing from it stands out", v.thin >= 8 && v.says && !v.so.some(t => /opening|clutch|flash/.test(t)), v); await p.locator(".gemcard").screenshot({path: "/tmp/thin-card.png"});
  v = await prof(tal[1]); ok("20 maps: three figures and the small change in ADR still grey; flashes can stand out, opening fights not yet", v.thin === 4 && !v.says && v.so.includes("Helps with flashes") && !v.so.includes("Wins the opening fights"), v);
  const said = () => p.evaluate(() => [...document.querySelectorAll(".gemcard h3")].map(x => x.textContent).join("|") + (/added on a later night/.test(document.querySelector(".gemcard").textContent) ? "|later" : ""));
  let u = await said(); ok("when they were updated, and that the rest comes", /^Recent form · updated 20 Dec.*\|Impact · updated 18 Dec.*\|later$/.test(u), u);
  v = await prof(tal[2]); ok("30 maps: opening fights not yet", v.thin === 4 && !v.so.includes("Wins the opening fights"), v);
  v = await prof(tal[3]); ok("50 maps: opening fights too, clutches never from this few", v.thin === 1 && !v.so.includes("Wins the clutches") && v.so.includes("Wins the opening fights"), v);
  u = await said(); ok("nothing missing: only the day", /updated 20 Dec.*updated 20 Dec/.test(u) && !/later/.test(u), u);
  await prof(tal[0]); u = await said(); ok("no day in the file: none shown", !/updated/.test(u), u);
  const m = await open({width: 390, height: 844}); await go(m, "#view=upcoming", "#pbody tr"); await go(m, "#view=upcoming&sort=-op", "#pbody td.pn"); ok("phone, sorted by one of them: the row says why it's grey", (await m.locator("#pbody .psub").allInnerTexts()).slice(0, 80).some(t => /only 10 maps/.test(t)), (await m.locator("#pbody .psub").allInnerTexts()).slice(0, 4)); ok("fits on a phone", await m.evaluate(() => document.documentElement.scrollWidth <= innerWidth)); await m.screenshot({path: "/tmp/thin-phone.png"});
  ok("no script errors", !errs.length, errs); await br.close(); srv.close(); console.log(fails ? fails + " FAILED" : "all passed"); process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
