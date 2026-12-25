// Pros with the same FACEIT match stats as the talents, and the Elo filter in steps of 100. Needs Playwright and D3=<path to d3.min.js>.
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const http = require("http"), fs = require("fs"), path = require("path"), ROOT = path.join(__dirname, "../..");
const TYPE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".png": "image/png"};
// the site's own files, with made-up stats for 60 pros: better than any talent, so they'd show wherever they shouldn't
const radar = JSON.parse(fs.readFileSync(ROOT + "/map/radar.json")), opp = {}, KEYS = ["from", "n", "opp", "wr", "adr", "lo", "hi", "adrl", "kd", "kr", "mk", "cv", "rounds", "op", "opw", "cl", "cln", "ud", "ef", "fs", "awp"];
for (const r of radar.rows) if (r[3] === "pool") { r[24] = []; r[26] = []; r[28] = []; }
const pros = radar.rows.filter(r => r[3] === "pool" && r[9] && r[11] && !r[27] && r[4] >= 0).sort((a, b) => b[11] - a[11]).slice(0, 700);
pros.forEach((r, i) => { r[24] = [50, 60, 70, 150 - i / 10, 120, 180, 140, 5, 1.2, 40, 50, 5, 2, .2, 99]; r[26] = [50, 1050, 30, 75, 70, 40, 9, 2, 60, 5, "Entry"]; r[28] = [3600, 50]; opp[r[9]] = [[3600, 50, 3600, 70, 150, 120, 180, 140, 2, 1.2, 40, .2, 1050, 30, 75, 70, 40, 9, 2, 60, 5]]; });
const MADE = {"radar.json": JSON.stringify(radar), "opponents.json": JSON.stringify({keys: KEYS, rows: {...JSON.parse(fs.readFileSync(ROOT + "/map/opponents.json")).rows, ...opp}})};
const srv = http.createServer((q, r) => { const f = path.join(ROOT, decodeURIComponent(q.url.split("?")[0]).replace(/\/$/, "/index.html")), made = MADE[path.basename(f)]; if (!f.startsWith(ROOT) || (!made && !fs.existsSync(f))) { r.writeHead(404); return r.end(); } r.writeHead(200, {"content-type": TYPE[path.extname(f)] || "application/octet-stream"}); r.end(made || fs.readFileSync(f)); });
let fails = 0; const ok = (n, c, got) => { if (!c) fails++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(got))); };
(async () => {
  await new Promise(go => srv.listen(0, go)); const BASE = `http://localhost:${srv.address().port}/`, errs = [];
  const br = await chromium.launch({executablePath: process.env.CHROME || undefined, args: ["--no-sandbox"]});
  const open = async vp => { const c = await br.newContext({viewport: vp}), p = await c.newPage(); p.on("pageerror", e => errs.push(e.message));
    await c.route(u => !u.href.startsWith("http://localhost"), r => new URL(r.request().url()).pathname.includes("/d3/") ? r.fulfill({path: process.env.D3, contentType: "text/javascript"}) : r.abort()); return p; };
  const go = async (p, h, sel) => { await p.goto("about:blank"); await p.goto(BASE + h); await p.waitForSelector(sel, {timeout: 20000}); await p.waitForTimeout(600); };
  const p = await open({width: 1440, height: 900}), w = () => p.waitForTimeout(500), n = async () => +(await p.locator("#rcount").innerText()).match(/[\d,]+/)[0].replace(",", ""), names = () => p.evaluate(() => [...document.querySelectorAll("#rbody tr td.pn [data-prof], #rbody tr td.pn .lnk")].map(x => x.textContent.trim()));
  await go(p, "#view=upcoming", "#rvsbox:not([hidden])"); const talents = radar.rows.filter(r => r[3] !== "pool");
  const steps = await p.evaluate(() => [...document.querySelectorAll("#rlvl option")].map(o => [o.value, o.textContent])), at = L => talents.filter(r => !r[27] && r[11] >= L).length;
  ok("Elo in steps of 100, up to the highest anyone has", steps[1][0] === "2100" && steps.slice(1).every(([v], i) => +v === 2100 + 100 * i) && +steps[steps.length - 1][0] === Math.floor(Math.max(...radar.rows.filter(r => !r[27]).map(r => r[11] || 0)) / 100) * 100, steps);
  ok("each with how many", steps.find(s => s[0] === "3300")[1] === `3,300+ Elo (${at(3300).toLocaleString("en")})`, steps.find(s => s[0] === "3300"));
  await p.selectOption("#rlvl", "3300"); await w(); ok("and that's who's in the list", (await n()) === at(3300), [await n(), at(3300)]); ok("in the address", /elo=3300/.test(await p.evaluate(() => location.hash)));
  await p.reload(); await p.waitForSelector("#rbody tr"); await w(); ok("survives a refresh", (await p.inputValue("#rlvl")) === "3300" && (await n()) === at(3300), await p.inputValue("#rlvl"));
  await p.selectOption("#rlvl", ""); await p.click('#rhr [data-rsort="adr"]'); await w(); const top = pros[0]; ok("talents on their own: no pros among them", !(await names()).some(t => t.endsWith(" " + top[0])) && (await n()) === talents.length, await n());
  const sh = () => p.evaluate(() => [...document.querySelectorAll("#rvs option")].map(o => o.textContent).join()), before = await sh(); ok("nor in the numbers on the opponents filter", +before.match(/3,600\+ Elo \(([\d,]+)\)/)[1].replace(",", "") < 700, before);
  await p.selectOption("#rwhere", "pool"); await w(); ok("In the pro pool: their stats, best first", (await names())[0].endsWith(top[0]) && /150/.test(await p.locator("#rbody tr").first().innerText()), [(await names())[0], top[0]]);
  await p.click('[data-rgrp="imp"]'); await w(); ok("Impact too", /75%/.test(await p.locator("#rbody tr").first().innerText())); await p.screenshot({path: "/tmp/pros.png"});
  await p.selectOption("#rwhere", "all"); await p.selectOption("#rvs", "3500"); await w(); ok("Everyone, with the opponents filter: pros in it", (await names()).some(t => t.endsWith(top[0])), (await names()).slice(0, 5));
  // profiles: everyone has a FACEIT part with the match stats, established pros too
  const nodes = JSON.parse(fs.readFileSync(ROOT + "/map/data.json")).nodes, isUp = a => !(((a[23] || []).length && a[23][4] >= 10) || (a[4] && a[4] <= 30));
  const [up, est] = [true, false].map(u => { const r = pros.find(r => nodes[r[4]] && nodes[r[4]][0] === r[0] && nodes[r[4]][14] && (nodes[r[4]][22] || [])[0] === r[9] && isUp(nodes[r[4]]) === u); return r && nodes[r[4]][14]; });
  const prof = async k => { await go(p, "#player=" + encodeURIComponent(k), ".pfhead"); await p.waitForTimeout(1500); return p.evaluate(() => ({form: document.querySelectorAll("#profile .gemcard").length, fc: [...document.querySelectorAll('#profile a[href*="faceit.com/"]')].map(a => !!a.closest(".pflk")).join(), opp: document.querySelectorAll("#profile .oppcard").length, elo: /Elo, level|Elo, last season/.test(document.querySelector("#profile").textContent)})); };
  let v = up && await prof(up); ok("profile of a pro who isn't established: recent form, impact and opponents", v && v.form === 1 && v.opp === 1, [up, v]); await p.screenshot({path: "/tmp/pros-profile.png", fullPage: true});
  v = est && await prof(est); ok("established pros: the same", v && v.elo && v.form === 1 && v.opp === 1, [est, v]); await p.screenshot({path: "/tmp/est.png", fullPage: true});
  ok("one FACEIT link, under the name", v && v.fc === "true", v); v = await prof("fc:" + talents.find(r => r[3] === "none" && r[10])[9]); ok("talents too", v.fc === "true", v); await p.screenshot({path: "/tmp/talent.png"});
  const none = nodes.find(a => a[14] && !(a[22] || []).length && !isUp(a)); v = await prof(none[14]); ok("a pro without a linked account: says so", !v.form && /No FACEIT account linked/.test(await p.locator("#profile").innerText()), none[0]);
  await go(p, "#view=team", "#scof"); await p.click('#scof [data-of="tal"]'); await p.waitForTimeout(900); ok("Team Builder: the same steps, 3,000+ to begin with", (await p.inputValue("#selo")) === "3000" && (await p.locator("#selo option").count()) === steps.length, await p.inputValue("#selo"));
  await p.selectOption("#selo", "3700"); await w(); ok("and they work", (await p.locator("#sugg .cand .cs").allInnerTexts()).every(t => +t.match(/[\d,]+/)[0].replace(",", "") >= 3700) && (await p.locator("#sugg .cand").count()) > 0);
  const m = await open({width: 390, height: 844}); await go(m, "#view=upcoming", "#rbody tr"); ok("fits on a phone", await m.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  ok("no script errors", !errs.length, errs); await br.close(); srv.close(); console.log(fails ? fails + " FAILED" : "all passed"); process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
