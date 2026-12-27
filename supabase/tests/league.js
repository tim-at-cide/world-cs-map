// League matches on FACEIT: their own column, filter, ranges and place on a profile, hidden until there is data. Also the filters in use, kept
// in sight, and teams in the search. The league figures here are made up. Needs Playwright and D3=<path to d3.min.js>.
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const http = require("http"), fs = require("fs"), path = require("path"), ROOT = path.join(__dirname, "../.."), J = f => JSON.parse(fs.readFileSync(path.join(ROOT, "map", f)));
const TYPE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".png": "image/png"};
const data = J("data.json").nodes, radar = J("radar.json").rows, DIVS = ["Pro", "Challenger", "Advanced", "Main", "Intermediate", "Entry", "Open", "Rookie"];
const LJ = J("lists.json"), EMPTY = {updated: "", days: 180, divs: DIVS, read: 0, teams: [], p: {}}; let LEAGUE = EMPTY;
const srv = http.createServer((q, r) => { const u = decodeURIComponent(q.url.split("?")[0]); if (u === "/map/league.json") { r.writeHead(200, {"content-type": TYPE[".json"]}); return r.end(JSON.stringify(LEAGUE)); }
  const f = path.join(ROOT, u.replace(/\/$/, "/index.html")); if (!f.startsWith(ROOT) || !fs.existsSync(f)) { r.writeHead(404); return r.end(); } r.writeHead(200, {"content-type": TYPE[path.extname(f)] || "text/plain"}); r.end(fs.readFileSync(f)); });
let fails = 0; const ok = (n, c, got) => { if (!c) fails++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(got))); };
(async () => {
  await new Promise(go => srv.listen(0, go)); const BASE = `http://localhost:${srv.address().port}/`;
  const br = await chromium.launch({executablePath: process.env.CHROME || undefined, args: ["--no-sandbox"]}), c = await br.newContext({viewport: {width: 1440, height: 900}}), p = await c.newPage(), errs = []; p.on("pageerror", e => errs.push(e.message));
  await c.route(u => !u.href.startsWith("http://localhost"), r => r.request().url().includes("/d3/") ? r.fulfill({path: process.env.D3, contentType: "text/javascript"}) : r.abort());
  const w = t => p.waitForTimeout(t || 500), txt = s => p.locator(s).first().innerText(), heads = () => p.evaluate(() => [...document.querySelectorAll("#phr th")].filter(x => x.offsetWidth).map(x => x.innerText.replace(/[↑↓\s]+$/, "").trim()));   // in one go: the list can be drawn again between finding the headings and reading them
  const go = async (h, s = "#pbody td.pn") => { await p.goto("about:blank"); await p.goto(BASE + h); await p.waitForSelector(s); await w(900); }, opt = v => p.$$eval("#flg option", (o, v) => { const x = o.find(y => y.value === v); return x ? +x.textContent.match(/\(([\d,]+)\)/)[1].replace(/,/g, "") : null; }, v);
  const total = async () => +(await p.evaluate(() => document.querySelector("#pcount").textContent)).match(/^[\d,]+/)[0].replace(/,/g, "");

  // before the first run there is nothing to say, and nothing is said
  await go("#view=low"); ok("no league figures yet: no column", !(await heads()).includes("League"), await heads()); await p.click("#fbtn"); ok("and no filter", !(await p.locator("#flg").isVisible()));

  // made up: the first 400 prospects by Elo and every pro with an account
  const pr = radar.filter(r => r[3] === "none" && r[9] && !LJ.same[r[9]] && !LJ.split[r[9]] && !LJ.on[r[9]]).slice(0, 400), pool = data.filter(n => n[22] && n[22][0]), fig = a => [55, a, 1.1, .8, 17]; LEAGUE = {...EMPTY, updated: "2026-12-26", teams: [["Jumbo team", "2026-12-13"]], p: {}};
  pr.forEach((r, i) => { const maps = i % 4 === 3 ? 4 : i % 4 === 2 ? 14 : 44; LEAGUE.p[r[9]] = [i % 4 === 1 ? "" : `EU ${DIVS[2 + i % 5]}`, maps, i % 4 === 1 ? 0 : maps, "2026-12-10", maps < 10 ? [] : fig(70 + i % 25), 120, fig(78 + i % 25)]; if (i % 4 === 1) LEAGUE.p[r[9]].push([["Cups", maps]]); if (!i) Object.assign(LEAGUE.p[r[9]], {1: 70, 2: 44, 7: [["Qualifiers", 26]], 8: 0}); });
  pool.forEach((n, i) => { LEAGUE.p[n[22][0]] = [i % 3 ? `EU ${DIVS[2 + i % 5]}` : "", 40, i % 3 ? 40 : 0, "2026-12-10", fig(65 + i % 25), 120, fig(73 + i % 25)]; });
  await go("#view=low"); await p.waitForFunction(() => [...document.querySelectorAll("#phr th")].some(x => x.offsetWidth && x.innerText.includes("League")), null, {timeout: 15000}).catch(() => {});   // the league figures can come after the list
  ok("Low tier has the column", (await heads()).includes("League"), await heads()); await p.click("#fbtn"); await w(); ok("and the filter", await p.locator("#flg").isVisible());
  const adv = await opt("Advanced"), main = await opt("Main"), any = await opt("any"); ok("each step of the filter holds the ones above", adv > 0 && main > adv && any > main, [adv, main, any]);
  await p.selectOption("#flg", "Main"); await w(); ok("the filter gives as many as it says, and has an address", await total() === main && /league=Main/.test(await p.evaluate(() => location.hash)), [await total(), main]);
  await p.click('#phr [data-sort="lg"]'); await w(); const divs = await p.$$eval("#pbody tr", t => t.map(x => (x.innerText.match(/EU (\w+)/) || [])[1]).filter(Boolean)); ok("sorted by division: the highest first", divs[0] === "Advanced" && divs.lastIndexOf("Advanced") < (divs.indexOf("Main") < 0 ? 1e9 : divs.indexOf("Main")), divs.slice(0, 5));
  await go("#view=pro"); ok("Pros don't have it from the start", !(await heads()).includes("League"), await heads());
  await go("#view=upcoming"); ok("Prospects have it last", (await heads()).pop() === "League", await heads()); const cell = i => p.locator(`#pbody tr:has([data-prof="fc:${pr[i][9]}"])`).first().innerText();
  let t = await cell(3); ok("under 10 maps: only how many", /4 maps, too few/.test(t) && !/7\d ADR/.test(t), t); t = await cell(1); ok("no division: what the matches were", /Other leagues\s+71 ADR, 44 maps/.test(t), t);

  // prospects in ESEA Advanced are in Low tier too, and stay in Prospects
  const up = pr.filter(r => (g => g[2] >= 20 && g[0] === "EU Advanced")(LEAGUE.p[r[9]])), no = pr.find(r => LEAGUE.p[r[9]][0] === "EU Main"); await go("#view=low&league=Advanced&sort=-lg");
  const keys = await p.evaluate(() => listNow().rows.map(x => x.k)); ok("prospects in ESEA Advanced are in Low tier too", up.length > 5 && up.every(r => keys.includes("fc:" + r[9])), [up.length, keys.filter(k => k.startsWith("fc:")).length]); t = await p.locator("#pbody").innerText(); ok("and it says who they are, never what the team is called on FACEIT", /Prospect\s+team not known/.test(t) && !/Jumbo/.test(t), t.slice(0, 300));
  await go("#view=low&league=Main"); ok("those in Main aren't", !(await p.evaluate(() => listNow().rows.map(x => x.k))).includes("fc:" + no[9])); await go("#view=upcoming&league=Advanced"); const k2 = await p.evaluate(() => listNow().rows.map(x => x.k)); ok("and they stay in Prospects", up.every(r => k2.includes("fc:" + r[9])));
  await p.fill("#pq", up[0][0].toLowerCase()); await w(700); t = await txt("#pqres"); ok("the search shows them once", (await p.locator(`#pqres [data-prof="fc:${up[0][9]}"]`).count()) === 1 && /also in Prospects/.test(t), t.slice(0, 300));

  // on a profile the three kinds stand side by side
  const pid = pr[0][9]; await go("#player=fc:" + pid, ".done"); t = await txt(".done"); ok("a prospect's profile: leagues and cups beside FACEIT, no ranked matches", /Leagues, cups/.test(t) && /The 70 maps: 44 ESEA, 26 qualifiers/.test(t) && /FACEIT/.test(t) && /EU Advanced/.test(t) && !/Ranked matches/.test(t), t); ok("no FACEIT team name", !/Jumbo/.test(await txt("#profile"))); ok("and what leagues do to the ADR", /ADR in leagues and cups is 8 lower than in pugs/.test(t) && /Most players lose about 8/.test(t), t);

  // the filters in use, when they aren't in sight
  await go("#view=low&league=Main&level=20&available=avail"); const chips = () => p.$$eval("#fchips .fchip", b => b.map(x => x.innerText.replace(/\s*×$/, "").trim())); let ch = await chips();
  ok("what's folded away shows above the list, what's in sight doesn't", ch.length === 2 && ch.some(x => /ESEA Main or higher/.test(x)) && ch.some(x => /^Played for a top 20/.test(x)), ch); const n0 = await total();
  await p.click('#fchips [data-chip="flg"]'); await w(); ch = await chips(); ok("× takes one away", ch.length === 1 && await total() > n0 && !/league=/.test(await p.evaluate(() => location.hash)), [ch, n0, await total()]);
  await p.click("#fbtn"); await w(300); ok("none while the filters are open", !(await p.locator("#fchips").isVisible())); await p.click("#fbtn"); await w(300); await p.selectOption("#flg", "any", {force: true}).catch(() => {}); await w(300);
  if (await p.locator("#fchips [data-clear]").count()) { await p.click("#fchips [data-clear]"); await w(); } else { await p.click('#fchips [data-chip="plvl"]'); await w(); } ok("and all can go", !(await p.locator("#fchips").isVisible()), await chips());

  // teams in the search
  const team = "Vitality"; await go("#view=upcoming"); await p.fill("#pq", team.toLowerCase()); await w(600); t = await txt("#pqres"); ok("the search finds teams", /^Teams/.test(t) && /Vitality/.test(t), t.slice(0, 200)); await p.locator("#pqres [data-tprof]").first().click(); await w(700); ok("and opens them", await p.evaluate(() => document.body.dataset.view) !== "players" && /Vitality/.test(await p.evaluate(() => document.title)), await p.evaluate(() => [document.body.dataset.view, document.title]));

  // a phone says it when the figure sorted on is from few maps
  await p.setViewportSize({width: 390, height: 844}); await go("#view=upcoming&sort=-lgm"); t = await p.locator("#pbody").innerText(); ok("sorted by a league figure on a phone", /only 14 maps/.test(t), t.slice(0, 300));

  // nothing sticks out on a laptop or a phone
  for (const [W, H] of [[1280, 800], [1024, 768], [390, 844]]) { await p.setViewportSize({width: W, height: H}); for (const v of ["pro", "low", "upcoming", "upcoming&pros=1"]) { await go("#view=" + v); const o = await p.evaluate(() => { const t = document.querySelector("#players .ptable"), b = t.parentElement; return [document.documentElement.scrollWidth - innerWidth, b.scrollWidth - b.clientWidth]; }); ok(`${W} px, ${v}: fits`, o[0] <= 0 && (W < 1200 || o[1] <= 1), o); } }
  ok("no errors", !errs.length, errs); console.log(fails ? fails + " FAILED" : "all passed"); await br.close(); srv.close(); process.exit(fails ? 1 : 0);
})();
