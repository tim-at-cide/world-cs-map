// The same person twice, and two people as one (Tim, 26 Dec 2026, from a user): accounts that belong to a pro aren't prospects too, those that might are
// said to, and a namesake's team and results are on the right profile. The pairs are made up from real rows. Needs Playwright and D3=<path to d3.min.js>.
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const http = require("http"), fs = require("fs"), path = require("path"), ROOT = path.join(__dirname, "../.."), J = f => JSON.parse(fs.readFileSync(path.join(ROOT, "map", f)));
const TYPE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".png": "image/png"}, data = J("data.json").nodes, rows = J("radar.json").rows, L = J("lists.json"), key = n => n[14] || n[0] + "|" + n[1];
const pr = rows.filter(r => r[3] === "none" && r[9] && r[11] > 3000 && !L.maybe[r[9]]).slice(20, 23), lone = data.filter(n => n[7] === "signed" && n[8] && !(n[22] || []).length && n[14]).slice(0, 2), old = data.find(n => n[7] === "free" && n[14] && /^Last: /.test(n[8]) && (n[23] || []).length > 8 && n[23][8].length > 1);
const [J1, T1, S1] = pr, sp = old[23][8]; L.same = {[J1[9]]: [key(lone[0]), "team"]}; L.twin = {[T1[9]]: [key(lone[1]), "name"]};
L.split = {[S1[9]]: [key(old), "Enjoy", 127, 1, [3, 44, 44, 0, "PRIVATE", 46, "2026-11-20"], [63, 35, 0, 0, 63, 35, 0, 0, [sp[0]]]]}; L.fix[key(old)] = [[9, 4, 0, 0, 0, 0, 0, 0], [0], [sp[0][0]], ["R2", "2025-10-25", [209, "VELOX", "2024-12"]]];
const srv = http.createServer((q, r) => { const u = decodeURIComponent(q.url.split("?")[0]); if (u === "/map/lists.json") { r.writeHead(200, {"content-type": TYPE[".json"]}); return r.end(JSON.stringify(L)); }
  const f = path.join(ROOT, u.replace(/\/$/, "/index.html")); if (!f.startsWith(ROOT) || !fs.existsSync(f)) { r.writeHead(404); return r.end(); } r.writeHead(200, {"content-type": TYPE[path.extname(f)] || "text/plain"}); r.end(fs.readFileSync(f)); });
let fails = 0; const ok = (n, c, got) => { if (!c) fails++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(got))); };
(async () => {
  await new Promise(go => srv.listen(0, go)); const BASE = `http://localhost:${srv.address().port}/`, br = await chromium.launch({executablePath: process.env.CHROME || undefined, args: ["--no-sandbox"]}), c = await br.newContext({viewport: {width: 1440, height: 900}}), p = await c.newPage(), errs = []; p.on("pageerror", e => errs.push(e.message));
  await c.route(u => !u.href.startsWith("http://localhost"), r => r.request().url().includes("/d3/") ? r.fulfill({path: process.env.D3, contentType: "text/javascript"}) : r.abort());
  const go = async (h, s) => { await p.goto("about:blank"); await p.goto(BASE + h); await p.waitForSelector(s); await p.waitForTimeout(1800); }, pf = () => p.locator("#profile").innerText(), list = () => p.evaluate(() => listNow().all.map(x => [x.k, x.in, x.n.now, x.n.rank, x.r ? x.r.pid : ""]));
  await go("#view=upcoming", "#pbody td.pn"); let A = await list(), at = k => A.find(x => x[0] === k);
  ok("an account that belongs to a pro isn't a prospect too", !at("fc:" + J1[9])); ok("it's on the pro", (at(key(lone[0])) || [])[4] === J1[9], at(key(lone[0])));
  ok("one that might be is still there", !!at("fc:" + T1[9])); ok("the namesake is on the team, in Pros, with its rank", (x => x && (x[1] & 3) === 3 && !(x[1] & 4) && x[2] === "Enjoy" && x[3] === 127)(at("fc:" + S1[9])), at("fc:" + S1[9]));
  await p.fill("#pq", T1[0]); await p.waitForTimeout(700); let t = await p.locator("#pbody").innerText(); ok("the list says who it might be", t.includes(`Same as ${lone[1][0]}`), t.slice(0, 300));
  await go("#player=fc:" + J1[9], "#profile h2"); t = await pf(); ok("an old link to the account leads to the pro", t.includes(`This is ${lone[0][0]}`), t.slice(0, 400));
  await go("#player=fc:" + S1[9], "#profile h2"); t = await pf(); ok("the namesake's profile: team and results", /On Enjoy, by Valve's lineups/.test(t) && /Ranked matches/.test(t) && /#127/.test(t) && /56%/.test(t), t.slice(0, 600));
  await go("#player=" + encodeURIComponent(key(old)), "#profile h2"); t = await pf(); ok("and the other one keeps only what's left", /last team: R2|last team R2|R2/.test(t) && !/Estimated value/.test(t.split("About the player")[0]), t.slice(0, 500));
  await go("#player=" + encodeURIComponent(key(lone[1])), "#profile h2"); await p.locator("[data-pfadd]").first().click(); await p.waitForTimeout(400); await p.evaluate(k => { location.hash = "#player=fc:" + k; }, T1[9]); await p.waitForTimeout(1500); t = await pf(); ok("the profile says it might be the same player", t.includes(`Might be the same player as ${lone[1][0]}`), t.slice(0, 500));
  await p.locator("[data-pfadd]").first().click(); await p.waitForTimeout(400); await p.evaluate(() => { location.hash = "#view=team"; }); await p.waitForTimeout(900); t = await p.locator("#slots").innerText(); ok("both in a lineup: it warns", t.includes(`Same player as ${lone[1][0]} above?`), t.slice(0, 400));
  ok("no errors", !errs.length, errs); console.log(fails ? fails + " FAILED" : "all passed"); await br.close(); srv.close(); process.exit(fails ? 1 : 0);
})();
