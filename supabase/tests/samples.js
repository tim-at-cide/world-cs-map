// Average kills, and the stats from the last 20, 30, 50 or 100 matches: every form stat follows in the lists, nothing else on the site does. Needs Playwright and D3=<path to d3.min.js>.
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const http = require("http"), fs = require("fs"), path = require("path"), ROOT = path.join(__dirname, "../..");
const TYPE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".png": "image/png"}, read = f => JSON.parse(fs.readFileSync(ROOT + "/map/" + f));
// the site's own files, with made-up kills and other numbers of matches: the fewer matches, the better the figures
const radar = read("radar.json"), LJ = read("lists.json"), PR = r => r[3] === "none" && !LJ.same[r[9]] && !LJ.split[r[9]] && !LJ.on[r[9]];
const KEYS = ["n", "wr", "adr", "lo", "hi", "adrl", "avk", "kr", "kd", "mk", "cv"], rows = {};
const have = radar.rows.filter(r => r[9] && r[24].length); radar.samples = [20, 50, 100]; radar.window = 30;
have.forEach((r, i) => { r[24].length = 15; r[24][0] = 30; r[24].push(Math.round(190 - 60 * i / have.length) / 10); rows[r[9]] = Object.fromEntries([20, 50, 100].map(w => [w, [w, 80 - w / 2, 120 - w / 2, 60, 130, 70, 25 - w / 20, .9, 1.4 - w / 200, 22, .2 + (i % 50) / 100]])); });
const T = have.filter(r => PR(r) && r[24][0] === 30 && !r[27]).sort((a, b) => b[11] - a[11])[0], FEW = have.filter(r => PR(r) && !r[27] && r !== T)[0];
FEW[24][0] = 30; rows[FEW[9]][100][0] = 35;
const now = r => r[27] ? -1 : r[11], pj = read("prospects.json"), byId = new Map(radar.rows.map(r => [r[9], r])); pj.rows = pj.rows.map(r => byId.get(r[9]) || r);
const MADE = {"radar.json": JSON.stringify(radar), "samples.json": JSON.stringify({keys: KEYS, rows}), "prospects.json": JSON.stringify(pj)};
const srv = http.createServer((q, r) => { const f = path.join(ROOT, decodeURIComponent(q.url.split("?")[0]).replace(/\/$/, "/index.html")), b = path.basename(f), made = MADE[b]; if (b === "samples.json") asked++; if (!f.startsWith(ROOT) || made === null || (!made && !fs.existsSync(f))) { r.writeHead(404); return r.end(); } r.writeHead(200, {"content-type": TYPE[path.extname(f)] || "text/plain"}); r.end(made || fs.readFileSync(f)); });
let fails = 0, asked = 0; const ok = (n, c, got) => { if (!c) fails++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(got))); };
(async () => {
  await new Promise(go => srv.listen(0, go)); const BASE = `http://localhost:${srv.address().port}/`, errs = [];
  const br = await chromium.launch({executablePath: process.env.CHROME || undefined, args: ["--no-sandbox"]});
  const open = async (vp, o = {}) => { const c = await br.newContext({viewport: vp, acceptDownloads: true, ...o}), p = await c.newPage(); await p.addInitScript(() => new MutationObserver(() => document.querySelectorAll("details.allst:not([open])").forEach(d => { d.open = true; })).observe(document, {childList: true, subtree: true})); p.on("pageerror", e => errs.push(e.message));
    await c.route(u => !u.href.startsWith("http://localhost"), r => new URL(r.request().url()).pathname.includes("/d3/") ? r.fulfill({path: process.env.D3, contentType: "text/javascript"}) : r.abort()); return p; };
  const w = p => p.waitForTimeout(500), full = p => p.waitForFunction(() => /^[\d,]+ of/.test(document.querySelector("#pcount").textContent), null, {timeout: 30000});
  const go = async (p, h) => { await p.goto("about:blank"); await p.goto(BASE + h); await full(p); await w(p); };
  const heads = p => p.locator("#phr th").allInnerTexts().then(a => a.map(t => t.replace(/ [↑↓]$/, "").trim()));
  const cell = async (p, nick, col) => { const i = (await heads(p)).indexOf(col); return i < 0 ? null : p.evaluate(([n, i]) => { const r = [...document.querySelectorAll("#pbody tr")].find(r => r.querySelector(".pn .lnk").innerText.trim().endsWith(n)); return r && r.cells[i].innerText.replace(/\s+/g, " ").trim(); }, [nick, i]); };
  const noScroll = p => p.evaluate(() => document.documentElement.scrollWidth <= innerWidth), shot = (p, n) => process.env.SHOTS ? p.screenshot({path: `${process.env.SHOTS}/${n}.png`}) : 0;
  const p = await open({width: 1280, height: 900}, process.env.SHOTS ? {deviceScaleFactor: 2} : {});
  await go(p, "#view=upcoming"); ok("average kills is there from the start", (await heads(p)).includes("Avg. kills"), await heads(p)); ok("fits at 1,280 px", await noScroll(p)); await shot(p, "computer-list");
  ok("nothing fetched until it's chosen", asked === 0); await p.fill("#pq", T[0]); await w(p); const was = [await cell(p, T[0], "Avg. kills"), await cell(p, T[0], "ADR"), await cell(p, T[0], "Openings won"), await cell(p, T[0], "In 30 days")];
  ok("from 30 matches to begin with", was[0] === T[24][15].toFixed(1) && was[1].startsWith(String(T[24][3])), was);
  await p.click("#fbtn"); await p.selectOption("#rwin", "50"); await w(p); await w(p); const got = [await cell(p, T[0], "Avg. kills"), await cell(p, T[0], "ADR"), await cell(p, T[0], "K/D"), await cell(p, T[0], "Openings won"), await cell(p, T[0], "In 30 days")];
  ok("50 matches: kills, ADR and K/D follow", got[0] === "22.5" && got[1] === "95" && got[2] === "1.15", got); ok("Impact and activity don't", got[3] === was[2] && got[4] === was[3], got);
  ok("and it says so", /last 50 at most/.test(await p.locator("#rwinnote").innerText())); ok("in the address", /matches=50/.test(await p.evaluate(() => location.hash)));
  ok("the column's text says 50", /last 50 FACEIT/.test(await p.locator('#phr [data-sort="avk"]').getAttribute("data-tip"))); await p.fill("#pq", ""); await w(p); await shot(p, "computer-filter");
  await p.selectOption("#rwin", "100"); await p.fill("#pq", FEW[0]); await w(p); ok("someone with fewer matches: how many", (await cell(p, FEW[0], "Avg. kills")) === "20.0 35", await cell(p, FEW[0], "Avg. kills"));
  await p.click("#fbtn"); await w(p); ok("in sight with the filters folded", /Stats from the last 100 matches/.test(await p.locator("#fchips").innerText()), await p.locator("#fchips").innerText());
  await p.fill("#pq", ""); const [dl] = await Promise.all([p.waitForEvent("download"), p.click("#pcsv")]), csv = fs.readFileSync(await dl.path(), "utf8").trim().split("\n").map(l => l.split(",")); const at = csv[0].indexOf("recent_kills_per_match"); ok("in the CSV", at > 0 && csv[0].indexOf("recent_matches") > 0 && fs.readFileSync(await dl.path(), "utf8").includes(",20,"), at);
  if (await p.locator("#rvsbox").evaluate(e => !e.hidden)) { await p.click("#fbtn"); await p.selectOption("#rvs", "2500"); await w(p); ok("a level of opponents takes over", (await p.inputValue("#rwin")) === "" && /vs=2500/.test(await p.evaluate(() => location.hash)) && !/matches=/.test(await p.evaluate(() => location.hash)));
    await p.selectOption("#rwin", "20"); await w(p); await w(p); ok("and the other way around", (await p.inputValue("#rvs")) === "" && /matches=20/.test(await p.evaluate(() => location.hash))); }
  await p.selectOption("#rwin", "50"); await w(p); await p.click("#rsfadd"); await p.selectOption('#rsf [data-sf="k"]', "avk"); await p.fill('#rsf [data-sf="min"]', "23"); await w(p); ok("a filter on kills uses the same matches: nobody", /^0 of/.test(await p.locator("#pcount").innerText()), await p.locator("#pcount").innerText());
  await p.fill('#rsf [data-sf="min"]', "22"); await w(p); ok("and everyone with the figures", !/^0 of/.test(await p.locator("#pcount").innerText())); await p.click("#preset"); await w(p); ok("Clear goes back to 30", (await p.inputValue("#rwin")) === "" && !/matches/.test(await p.evaluate(() => location.hash)));
  await go(p, "#view=upcoming&matches=50&q=" + encodeURIComponent(T[0])); await w(p); ok("a link opens it", (await cell(p, T[0], "Avg. kills")) === "22.5", await cell(p, T[0], "Avg. kills"));
  await p.locator("#pbody .pn .lnk").first().click(); await p.waitForSelector(".gemcard"); const card = (await p.locator(".gemcard").innerText()).replace(/\s+/g, " "); ok("the profile has kills per match, from its own 30", card.includes(`${T[24][15].toFixed(1)} kills per match`) && /last 30 FACEIT/.test(card), card);
  await go(p, "#view=pro&matches=50&sort=-avk"); ok("Pros: a column when it's sorted on", (await heads(p)).includes("Avg. kills"), await heads(p)); ok("and nobody is hidden", await p.evaluate(() => listNow().rows.length > listNow().rows.filter(x => x.r && x.r.f).length));
  const m = await open({width: 390, height: 844}, process.env.SHOTS ? {deviceScaleFactor: 2} : {}); await go(m, "#view=upcoming&matches=50&sort=-avk"); ok("phone: no sideways scroll", await noScroll(m)); ok("sorted by kills: said on each row", /Avg\. kills 22\.5/.test(await m.locator("#pbody tr .psub").first().innerText()), await m.locator("#pbody tr .psub").first().innerText()); await shot(m, "phone-list");
  await m.click("#players .ftog"); await w(m); await m.locator("#rwinbox").scrollIntoViewIfNeeded(); ok("nor with the filters open", await noScroll(m)); await shot(m, "phone-filter");
  delete radar.samples; for (const r of have) r[24].length = 15; MADE["radar.json"] = JSON.stringify(radar); MADE["prospects.json"] = JSON.stringify(pj); MADE["samples.json"] = '{"keys":[],"rows":{}}';
  await go(p, "#view=upcoming&matches=50"); ok("before there's any data: nothing of it shows", !(await heads(p)).includes("Avg. kills") && await p.locator("#rwinbox").evaluate(e => e.hidden) && (await p.inputValue("#rwin")) === "", await heads(p));
  ok("no script errors", !errs.length, errs); await br.close(); srv.close(); console.log(fails ? fails + " FAILED" : "all passed"); process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
