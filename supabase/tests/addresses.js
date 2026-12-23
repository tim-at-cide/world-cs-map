// Every page and its filters have an address: refresh, Back and links. Needs Playwright and D3=<path to d3.min.js>.
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const http = require("http"), fs = require("fs"), path = require("path"), ROOT = path.join(__dirname, "../..");
const TYPE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".png": "image/png"};
const srv = http.createServer((q, r) => { const f = path.join(ROOT, decodeURIComponent(q.url.split("?")[0]).replace(/\/$/, "/index.html")); if (!f.startsWith(ROOT) || !fs.existsSync(f)) { r.writeHead(404); return r.end(); } r.writeHead(200, {"content-type": TYPE[path.extname(f)] || "text/plain"}); r.end(fs.readFileSync(f)); });
let fails = 0; const ok = (n, c, got) => { if (!c) fails++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(got))); };
(async () => {
  await new Promise(go => srv.listen(0, go)); const BASE = `http://localhost:${srv.address().port}/`;
  const br = await chromium.launch({executablePath: process.env.CHROME || undefined, args: ["--no-sandbox"]}), c = await br.newContext({viewport: {width: 1440, height: 900}}), p = await c.newPage(), errs = [];
  p.on("pageerror", e => errs.push(e.message));
  await c.route(u => !u.href.startsWith("http://localhost"), r => r.request().url().includes("/d3/") ? r.fulfill({path: process.env.D3, contentType: "text/javascript"}) : r.abort());
  const w = t => p.waitForTimeout(t || 500), ready = () => p.waitForFunction(() => document.querySelector("#hstats dd") && (document.body.dataset.view !== "map" || document.querySelector("canvas.on")), null, {timeout: 20000}).then(() => w(400));
  const st = () => p.evaluate(() => ({v: document.body.dataset.view, h: location.hash, t: document.title})), count = () => p.evaluate(() => document.querySelector("#pcount").textContent);
  const go = async h => { await p.goto("about:blank"); await p.goto(BASE + h); await ready(); }, tab = async t => { await p.click(`nav.views button:has-text("${t}")`); await w(); };

  await go(""); await p.waitForFunction(() => /rumours/.test(document.querySelector("#hstats").innerText)); const home = await p.evaluate(() => document.querySelector("#hstats").innerText.replace(/\s+/g, " "));
  for (const [t, v] of [["Players", "pro"], ["Market News", "market"], ["Team Builder", "team"], ["Scouting", "scouting"]]) {
    await tab(t); let x = await st(); ok(t + " has an address", x.v === v && x.h === "#view=" + v, x);
    await p.reload(); await ready(); x = await st(); ok(t + " survives a refresh, with its name in the tab", x.v === v && / · Playerpool$/.test(x.t), x); }
  for (const v of ["team", "market", "pro", "map"]) { await p.goBack(); await w(800); ok("Back to " + v, (await st()).v === v, await st()); }

  await go("#view=pro"); await p.selectOption("#prole", {label: "AWPer"}); await p.selectOption("#pend", "avail"); await p.click("#players [data-sort=val]"); await w();
  const n = await count(), h = (await st()).h; ok("filters and sorting in the address", h === "#view=pro&role=AWPer&available=avail&sort=-val", h);
  await p.reload(); await ready(); ok("filters survive a refresh", (await count()) === n && (await st()).h === h, [await count(), await st()]);
  await p.locator("#pbody [data-prof]").nth(3).click(); await w(700); ok("a profile opens", (await st()).v === "profile", await st());
  await p.click("[data-pfback]"); await w(700); ok("its Back button returns to the same list", (await count()) === n && (await st()).h === h, await st());
  await p.selectOption("#prole", ""); await p.selectOption("#pend", "free"); await w(); const free = (await count()).split(" ")[0]; ok("as many free agents as the home page says", home.includes("free agents now " + free + " ") || home.includes(free + " free agents now"), [free, home]);
  await p.click("#preset"); await w(); ok("Clear empties the address", (await st()).h === "#view=pro", await st()); ok("300 at a time", (await p.locator("#pbody tr").count()) === 300); await p.click("#pmore"); await w(); ok("show more", (await p.locator("#pbody tr").count()) === 600);

  await go("#view=market"); await p.click("[data-mn=rum]"); await w(); ok("rumours have an address", (await st()).h === "#view=market&tab=rum", await st()); await p.reload(); await ready(); await w();
  const names = await p.evaluate(() => [...document.querySelectorAll("#news tbody .mp")].map(e => e.innerText.trim())); ok("a player in rumours is listed once", names.length > 0 && new Set(names).size === names.length, names);
  ok("as many as the home page says", home.includes("players in rumours " + names.length) || home.includes(names.length + " players in rumours"), [names.length, home]);
  await go("#view=upcoming&region=EU&elo=3500"); await p.waitForFunction(() => /players/.test(document.querySelector("#rcount").textContent)); await w(); ok("talent filters from a link", (await p.evaluate(() => document.querySelector("#rreg").value + document.querySelector("#rlvl").value)) === "EU3500" && (await st()).h === "#view=upcoming&region=EU&elo=3500", await st());
  ok("no empty columns", await p.evaluate(() => ![...document.querySelectorAll("#rhr th")].some((t, i) => [...document.querySelectorAll("#rbody tr")].every(r => !(r.cells[i] && r.cells[i].innerHTML.trim())) && /Climb|Consistency|K\/D/.test(t.innerText))));

  await go("#team=X&p=ZywOo~Donk~~~&c="); await p.click("[data-rm=p1]"); await w(); await tab("Players"); await p.goBack(); await w(800);
  ok("Back doesn't undo a change in a shared lineup", /1\/5/.test(await p.locator(".views [data-view=team]").innerText()) && (await st()).v === "team", await st());
  for (const [x, v] of [["list", "pro"], ["radar", "upcoming"], ["news", "market"], ["shortlist", "scouting"], ["avail", "pro"], ["find", "pro"], ["map", "map"]]) { await go("#view=" + x); ok("old link: " + x, (await st()).v === v, await st()); }
  await go("#player=ZywOo"); ok("link to a player", (await st()).v === "profile", await st());
  await go("#teampage=FaZe%20Clan"); await p.waitForSelector("#teamprof .trr"); const tp = await p.locator("#teamprof").innerText();
  ok("team page: one chance per player, no long texts", /May leave, 6 mo/.test(tp) && !/12 mo\b/.test(tp) && !/HLTV is the place|An estimate, not a contract date/.test(tp), tp.slice(0, 300));
  await p.click("#teamprof details.menu summary"); await p.click("#teamprof [data-tmap]"); await w(800); ok("and Show on the map still works from its menu", (await st()).v === "map", await st());
  await go("#view=map"); const b = await p.locator("#cv").boundingBox(); let seen = ""; for (let i = 0; i < 80; i++) { await p.mouse.move(b.x + b.width * (.15 + .01 * i), b.y + b.height * .45); seen = seen || await p.evaluate(() => +document.querySelector("#tip").style.opacity ? document.querySelector("#tip").textContent : ""); } ok("pointing at the map names the player or pair", !!seen);
  // the pages were in /map until 23 Dec 2026
  await go("map/#player=Donk"); let o = await st(); ok("an old player link still opens the player", o.v === "profile" && o.h === "#player=Donk" && p.url() === BASE + "#player=Donk", [p.url(), o]);
  await p.goto(BASE + "map/privacy.html#removal"); await p.waitForURL(BASE + "privacy.html#removal"); ok("and the old privacy page", /Privacy/.test(await p.title()), await p.title());
  ok("no script errors", !errs.length, errs.slice(0, 3));
  await br.close(); srv.close(); console.log(fails ? fails + " FAILED" : "all passed"); process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
