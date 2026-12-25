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
  await p.selectOption("#prole", ""); await p.selectOption("#pend", "free"); await w(); const free = (await count()).split(" ")[0]; ok("free agents", +free.replace(",", "") > 50, free); const fa = await p.evaluate(() => listNow().all.filter(x => !x.n.out && x.av && x.av.k === "free").length.toLocaleString("en")); ok("as many in the lists together as the home page says", home.includes("free agents now " + fa + " ") || home.includes(fa + " free agents now"), [fa, home]);
  await p.click("#fbtn"); await p.click("#preset"); await w(); ok("Clear empties the address", (await st()).h === "#view=pro", await st()); ok("300 at a time", (await p.locator("#pbody tr").count()) === 300); await p.click("#pmore"); await w(); ok("show more", (await p.locator("#pbody tr").count()) === 600);

  // three lists over one database
  await p.click('[data-find="tier3"]'); await w(1500); ok("Tier 3 has an address", (await st()).h === "#view=tier3" && /tier 3 players/.test(await count()), [await st(), await count()]);
  const land = v => p.evaluate(v => { const s = document.querySelector("#pcc"); s.value = v; s.dispatchEvent(new Event("input", {bubbles: true})); }, v); await land("se"); await w(); await p.click('[data-find="upcoming"]'); await w(); ok("the country stays when you change list", (await st()).h === "#view=upcoming&country=se", await st()); await p.selectOption("#rlvl", "3000"); await w(); await p.click('[data-find="pro"]'); await w();
  ok("the FACEIT filters stay behind", (await st()).h === "#view=pro&country=se", await st()); await p.goBack(); await w(); ok("and are there again with Back", (await st()).h === "#view=upcoming&country=se&elo=3000" && (await p.inputValue("#rlvl")) === "3000", await st());
  await land("g:nordic"); await w(); ok("the Nordics together", await p.evaluate(() => { const c = new Set(listNow().rows.map(x => x.n.cc)); return c.size >= 4 && [...c].every(x => ["dk", "fi", "is", "no", "se"].includes(x)); }));
  await p.fill("#pq", "adr"); await w(); const found = await p.evaluate(() => [...document.querySelectorAll("#pqres h4")].map(h => h.firstChild.textContent.trim())); ok("the search looks in all three lists, whatever is filtered", found.join() === "Pros,Tier 3,Prospects", found); await p.keyboard.press("ArrowDown"); await p.keyboard.press("Enter"); await w(); ok("and opens the player", (await st()).v === "profile", await st());
  await go("#view=pro"); await p.click("#fbtn"); await p.click("#rsfadd"); await p.fill('#rsf [data-sf="min"]', "60"); await w(); const won = await p.evaluate(() => [listNow().rows.length, listNow().rows.every(x => listNow().col("win").sort(x) >= 60)]); ok("a range on the team's results", won[0] > 5 && won[1], won); await p.selectOption('#rsf select', "val"); await w(); await p.fill('#rsf [data-sf="max"]', "50"); await w(); ok("and on the value, in thousands", await p.evaluate(() => listNow().rows.length > 5 && listNow().rows.every(x => listNow().col("val").sort(x) <= 50000)));
  await p.selectOption("#rmixadd", "win"); await p.selectOption("#rmixadd", "adr"); await w(1500); ok("a mix of team and FACEIT", await p.evaluate(() => { const m = listNow().rows.map(listNow().mix).filter(x => x != null); return m.length > 5 && m.every((x, i) => !i || m[i - 1] >= x); })); await p.click("#preset"); await w();
  // who is where, by the rules on the page
  const rule = await p.evaluate(() => { const P = listNow().all.filter(x => x.in & 1), T = listNow().all.filter(x => x.in & 2), F = listNow().all.filter(x => x.in & 4); return [P.every(x => x.n.rank && x.n.rank <= 150 || x.l[2] >= 5 || x.l[1] >= 20), T.every(x => x.n.out || !(listNow().rank(x) <= 100 && listNow().rank(x)) || !(x.in & 1)), F.every(x => x.n.out && !x.n.now), P.filter(x => x.in & 2).length > 100, listNow().all.every(x => x.in)]; }); ok("everyone is in a list, by its rule, and some in two", rule.every(Boolean), rule);
  await go("#view=tier3&account=name"); await p.waitForSelector("#pbody .unv"); await w(); ok("accounts found by nickname are marked", await p.evaluate(() => listNow().rows.length > 50 && listNow().rows.every(x => listNow().link(x) === "name")) && (await p.locator("#pbody tr").count()) === (await p.locator("#pbody tr:has(.unv)").count()), [await p.locator("#pbody tr").count(), await p.locator("#pbody tr:has(.unv)").count()]);
  await go("#view=upcoming&account=maybe"); await p.waitForSelector("#pbody .mb"); await p.locator("#pbody .pn [data-prof]").first().click(); await w(700); ok("a prospect with a pro's nickname: said on the profile, not joined", /Might be a pro/.test(await p.locator("#profile").innerText()));

  await go("#view=market"); await p.click("[data-mn=rum]"); await w(); ok("rumours have an address", (await st()).h === "#view=market&tab=rum", await st()); await p.reload(); await ready(); await w();
  const names = await p.evaluate(() => [...document.querySelectorAll("#news tbody .mp")].map(e => e.innerText.trim())); ok("a player in rumours is listed once", names.length > 0 && new Set(names).size === names.length, names);
  ok("as many as the home page says", home.includes("players in rumours " + names.length) || home.includes(names.length + " players in rumours"), [names.length, home]);
  await go("#view=upcoming&region=EU&elo=3500"); await p.waitForFunction(() => /prospects/.test(document.querySelector("#pcount").textContent)); await w(); ok("talent filters from a link", (await p.evaluate(() => document.querySelector("#rreg").value + document.querySelector("#rlvl").value)) === "EU3500" && (await st()).h === "#view=upcoming&region=EU&elo=3500", await st());
  ok("no empty columns", await p.evaluate(() => ![...document.querySelectorAll("#phr th")].some((t, i) => [...document.querySelectorAll("#pbody tr")].every(r => !(r.cells[i] && r.cells[i].innerHTML.trim())) && /Climb|Consistency|K\/D/.test(t.innerText))));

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
