// The HLTV link on talents who have a profile there, and no "Not on Liquipedia" anywhere. Needs Playwright and D3=<path to d3.min.js>.
// still a prospect on the page: not joined with a player, not on a team (lists.json)
const LJ0 = JSON.parse(require("fs").readFileSync(require("path").join(__dirname, "../../map/lists.json"))), PR = r => r[3] === "none" && !LJ0.same[r[9]] && !LJ0.split[r[9]] && !LJ0.on[r[9]];
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const http = require("http"), fs = require("fs"), path = require("path"), ROOT = path.join(__dirname, "../..");
const TYPE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".png": "image/png"};
const radar = JSON.parse(fs.readFileSync(ROOT + "/map/radar.json")), T = radar.rows.filter(r => PR(r) && r[9]), [yes, no] = T;
yes[29] = "Some Nick"; no[29] = "";
const srv = http.createServer((q, r) => { const f = path.join(ROOT, decodeURIComponent(q.url.split("?")[0]).replace(/\/$/, "/index.html")); if (!f.startsWith(ROOT) || !fs.existsSync(f)) { r.writeHead(404); return r.end(); } r.writeHead(200, {"content-type": TYPE[path.extname(f)] || "text/plain"}); r.end(path.basename(f) === "radar.json" ? JSON.stringify(radar) : fs.readFileSync(f)); });
let fails = 0; const ok = (n, c, got) => { if (!c) fails++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(got))); };
(async () => {
  await new Promise(go => srv.listen(0, go)); const BASE = `http://localhost:${srv.address().port}/`, errs = [];
  const br = await chromium.launch({executablePath: process.env.CHROME || undefined, args: ["--no-sandbox"]});
  const c = await br.newContext({viewport: {width: 1280, height: 850}}), p = await c.newPage(); p.on("pageerror", e => errs.push(e.message));
  await c.route(u => !u.href.startsWith("http://localhost"), r => new URL(r.request().url()).pathname.includes("/d3/") ? r.fulfill({path: process.env.D3, contentType: "text/javascript"}) : r.abort());
  const go = async (h, sel) => { await p.goto("about:blank"); await p.goto(BASE + h); await p.waitForSelector(sel, {timeout: 20000}); await p.waitForTimeout(400); };
  const none = async w => { const t = await p.locator("body").innerText(); ok(w + ": no \"not on Liquipedia\"", !/not on liquipedia/i.test(t)); };
  const hl = () => p.locator('#profile a[href*="hltv.org"]').evaluateAll(a => a.map(x => x.href));
  await go("#player=fc:" + yes[9], "#profile .facts"); ok("profile on HLTV: link", (await hl()).join() === "https://www.hltv.org/search?query=Some%20Nick", await hl()); await none("profile"); await p.screenshot({path: "/tmp/hltv-yes.png"});
  await go("#player=fc:" + no[9], "#profile .facts"); ok("no profile on HLTV: no link", !(await hl()).length, await hl()); await none("profile without"); await p.screenshot({path: "/tmp/hltv-no.png"});
  const cols = () => p.locator("#phr th").count(), cells = () => p.locator("#pbody tr").first().locator("td").count();
  await go("#view=upcoming", "#pbody tr"); ok("Talents: as many cells as columns", await cols() === await cells(), [await cols(), await cells()]); await none("Talents"); await p.screenshot({path: "/tmp/hltv-list.png"});
  for (const v of ["pro", "low", "upcoming"]) for (const more of [1, 2]) { await p.click(`[data-find="${v}"]`); await p.click("#sbtn"); if (more === 1) await p.click("#sgrp [data-sg=all]"); await p.waitForTimeout(500); ok(v + (more === 1 ? " with More stats" : " without") + ": as many cells as columns", await cols() === await cells(), [await cols(), await cells()]); }
  await go("#view=upcoming&where=none", "#pbody tr"); ok("an old link with that filter shows the prospects", await p.locator('[data-find="upcoming"][aria-pressed="true"]').count() === 1);
  await go("#view=upcoming&where=pool", "#pbody td.pn"); ok("and one to the pros shows the pros", await p.locator('[data-find="pro"][aria-pressed="true"]').count() === 1);
  ok("no script errors", !errs.length, errs); await br.close(); srv.close(); console.log(fails ? fails + " FAILED" : "all passed"); process.exit(fails ? 1 : 0);
})();
