// Players with an unclear status: in the Players list when they play on FACEIT, and found by name either way. Needs Playwright and D3=<path to d3.min.js>.
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const http = require("http"), fs = require("fs"), path = require("path"), ROOT = path.join(__dirname, "../..");
const TYPE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".png": "image/png"};
// the site's own data, with the FACEIT days made up so the test doesn't depend on who played lately
const data = JSON.parse(fs.readFileSync(ROOT + "/map/data.json")); for (const a of data.nodes) a.length = 24;
const once = a => data.nodes.filter(b => b[0].toLowerCase().includes(a[0].toLowerCase()) || b[15].toLowerCase().includes(a[0].toLowerCase())).length === 1;
const IN3 = JSON.parse(fs.readFileSync(ROOT + "/map/lists.json")).p, t3 = a => (IN3[a[14] || a[0] + "|" + a[1]] || [2])[0] & 2, unc = data.nodes.filter(a => a[7] === "unknown" && t3(a) && a[0].length > 3 && once(a)), [on, off] = unc, gone = data.nodes.find(a => a[7] === "retired" && t3(a) && a[0].length > 3 && once(a)); on[24] = "2026-12-20";
// Low tier: the players known from Liquipedia but outside the pro pool are there too
const LISTJ = JSON.parse(fs.readFileSync(ROOT + "/map/lists.json")).p, T3 = data.nodes.filter(a => (LISTJ[a[14] || a[0] + "|" + a[1]] || [2])[0] & 2), LP = JSON.parse(fs.readFileSync(ROOT + "/map/radar.json")).rows.filter(r => r[3] === "lp" && r[9]);
const LPON = LP.filter(r => !["staff", "retired"].includes(r[6])).length, PLAY = T3.filter(a => ["signed", "benched", "free"].includes(a[7])).length, UNC = T3.filter(a => a[7] === "unknown").length + LP.filter(r => r[6] === "unknown").length;
const MADE = {"data.json": JSON.stringify(data)};
const srv = http.createServer((q, r) => { const f = path.join(ROOT, decodeURIComponent(q.url.split("?")[0]).replace(/\/$/, "/index.html")), made = MADE[path.basename(f)]; if (!f.startsWith(ROOT) || (!made && !fs.existsSync(f))) { r.writeHead(404); return r.end(); } r.writeHead(200, {"content-type": TYPE[path.extname(f)] || "application/octet-stream"}); r.end(made || fs.readFileSync(f)); });
let fails = 0; const ok = (n, c, got) => { if (!c) fails++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(got))); };
(async () => {
  await new Promise(go => srv.listen(0, go)); const BASE = `http://localhost:${srv.address().port}/`, errs = [];
  // the one a namesake's matches went to is on a team now (split), and someone we already have isn't a prospect (same)
  const LJ = JSON.parse(fs.readFileSync(path.join(ROOT, "map/lists.json"))), LPS = new Set(JSON.parse(fs.readFileSync(path.join(ROOT, "map/radar.json"))).rows.filter(r => r[3] === "lp").map(r => r[9])),   // those are counted with Liquipedia's
    SPLIT = Object.entries(LJ.split).filter(([k, s]) => !LPS.has(k) && s[4][0] & 2).length + Object.values(LJ.on).filter(o => o[2][0] & 2).length;
  // prospects with 20+ ESEA maps in Advanced or higher are in Low tier too (Tim, 26 Dec 2026)
  const LGP = JSON.parse(fs.readFileSync(path.join(ROOT, "map/league.json"))).p, ESEA = JSON.parse(fs.readFileSync(path.join(ROOT, "map/radar.json"))).rows.filter(r => r[3] === "none" && !LJ.same[r[9]] && !LJ.split[r[9]] && !LJ.on[r[9]] && LGP[r[9]] && LGP[r[9]][2] >= 20 && /(Pro|Challenger|Advanced)$/.test(LGP[r[9]][0])).length;
  const br = await chromium.launch({executablePath: process.env.CHROME || undefined, args: ["--no-sandbox"]});
  const open = async vp => { const c = await br.newContext({viewport: vp}), p = await c.newPage(); p.on("pageerror", e => errs.push(e.message));
    await c.route(u => !u.href.startsWith("http://localhost"), r => new URL(r.request().url()).pathname.includes("/d3/") ? r.fulfill({path: process.env.D3, contentType: "text/javascript"}) : r.abort()); return p; };
  const go = async (p, h, sel) => { await p.goto("about:blank"); await p.goto(BASE + h); await p.waitForSelector(sel, {timeout: 20000}); await p.waitForTimeout(600); };
  const p = await open({width: 1440, height: 900}), w = () => p.waitForTimeout(500), n = async () => +(await p.locator("#pcount").innerText()).match(/[\d,]+/)[0].replace(",", ""), rows = () => p.locator("#pbody tr").allInnerTexts();
  const find = async (q, st = "") => { await p.selectOption("#pst", st); await p.fill("#pq", q); await w(); return rows(); };
  await go(p, "#view=low", "#pbody td.pn"); await p.click("#fbtn"); await p.waitForFunction(() => document.querySelector("#rreg").options.length > 2); await w(); ok("the list has the active players and the one on FACEIT", (await n()) === PLAY + 1 + LPON + ESEA + SPLIT, [await n(), PLAY + 1 + LPON + ESEA + SPLIT]);
  ok("and says how many are hidden", (await p.locator("#pcount").innerText()).includes(`(${T3.length - PLAY - 1} coaches, inactive or unclear hidden`), await p.locator("#pcount").innerText());
  let r = await find(on[0]); ok("on FACEIT: found, and says why", r.length === 1 && /Status unclear/.test(r[0]) && /active on FACEIT/.test(r[0]), r); await p.screenshot({path: "/tmp/unclear.png"});
  r = await find(off[0]); ok("not on FACEIT: found by name", r.length === 1 && r[0].includes(off[0]) && !/active on FACEIT/.test(r[0]), r);
  r = await find(off[0], "any"); ok("with coaches and inactive too", r.length === 1 && r[0].includes(off[0]), r);
  r = await find(gone[0]); ok("retired: found by name", r.length === 1 && r[0].includes(gone[0]), r);
  r = await find(off[0], "free"); ok("a chosen status still counts", /No low tier players match/.test(r[0]), r);
  await find("", "all"); ok("Also unclear status: everyone", (await n()) === T3.length + LP.length + ESEA + SPLIT, [await n(), T3.length + LP.length + ESEA + SPLIT]);
  await find("", "unknown"); ok("only the unclear ones", (await n()) === UNC, [await n(), UNC]);
  const m = await open({width: 390, height: 844}); await go(m, "#view=low", "#pbody tr"); await m.evaluate(q => { const i = document.querySelector("#pq"); i.value = q; i.dispatchEvent(new Event("input", {bubbles: true})); }, on[0]); await m.waitForTimeout(500);
  ok("fits on a phone", await m.evaluate(() => document.documentElement.scrollWidth <= innerWidth) && (await m.locator("#pbody tr").count()) === 1);
  ok("no script errors", !errs.length, errs); await br.close(); srv.close(); console.log(fails ? fails + " FAILED" : "all passed"); process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
