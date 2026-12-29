// Counting visits: what the page sends, that it's once per visit, who isn't counted, and numbers.html. The database is made up here; who may
// read it is tested in run.py. Needs Playwright and D3=<path to d3.min.js>. SHOTS=<folder> saves pictures.
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const fs = require("fs"), path = require("path"), ROOT = path.join(__dirname, "../..");
const TYPE = {".html": "text/html; charset=utf-8", ".json": "application/json", ".png": "image/png", ".svg": "image/svg+xml"}, CORS = {"access-control-allow-origin": "*", "access-control-allow-headers": "*"};
const sql = fs.readdirSync(ROOT + "/supabase/migrations").filter(f => /visit/.test(f)).map(f => fs.readFileSync(ROOT + "/supabase/migrations/" + f, "utf8")).join(), KNOWN = new Set(sql.match(/'(visit|(stay|start|page|do):[a-z0-9]+)'/g).map(x => x.slice(1, -1)));
let fails = 0; const ok = (n, c, got) => { if (!c) fails++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(got))); };
const day = i => new Date(Date.UTC(2026, 11, 28 + i)).toISOString().slice(0, 10);
const MADE = {since: "2026-12-29", days: Array.from({length: 7}, (_, i) => [day(i), [0, 12, 48, 31, 9, 14, 22][i], [0, 8, 36, 20, 5, 9, 13][i], 4, i === 2 ? 3 : 0]), what: {
  x: {visit: 30, "stay:30s": 12, "page:profile": 9, "do:star": 1, "start:profile": 30}, "x-awp": {visit: 61, "stay:30s": 40, "page:profile": 33, "page:home": 61, "start:home": 61, "do:lineup": 12, "do:search": 22, "do:signin": 4}, direct: {visit: 45, "stay:30s": 20, "start:home": 45, "page:pro": 25, "page:upcoming": 31}, "<b>.example": {visit: 1}, again: {visit: 28, "do:signedin": 3}}};
(async () => {
  const br = await chromium.launch({executablePath: process.env.CHROME || undefined, args: ["--no-sandbox"]}), errs = [];
  const mk = async (o = {}, init) => {
    const c = await br.newContext({viewport: {width: 1280, height: 900}, permissions: ["clipboard-read", "clipboard-write"], ...o}), p = await c.newPage(); p.sent = []; p.on("pageerror", e => errs.push(e.message));
    await c.addInitScript(() => Object.defineProperty(Navigator.prototype, "webdriver", {get: () => false})); if (init) await c.addInitScript(init);
    await c.route(() => true, r => {
      const q = r.request(), u = new URL(q.url());
      if (u.hostname === "playerpool.app") { const f = path.join(ROOT, u.pathname.replace(/\/$/, "/index.html")); return fs.existsSync(f) ? r.fulfill({body: fs.readFileSync(f, path.extname(f) === ".html" ? "utf8" : null).toString().includes("LIBHASH") ? fs.readFileSync(f, "utf8").replace(/ s\.integrity = LIBHASH;/, "") : fs.readFileSync(f), contentType: TYPE[path.extname(f)] || "text/plain"}) : r.fulfill({status: 404}); }
      if (u.pathname.endsWith("/count_visit")) { if (q.method() === "POST") p.sent.push({...JSON.parse(q.postData()), ref: q.headers().referer || ""}); return r.fulfill({status: q.method() === "POST" ? 204 : 200, headers: CORS}); }
      if (u.pathname.includes("/d3/")) return r.fulfill({path: process.env.D3, contentType: "text/javascript"});
      if (u.pathname.endsWith("/supabase.js")) return r.fulfill({contentType: "text/javascript", headers: CORS, body: `window.supabase = {createClient: () => ({auth: {getSession: async () => ({data: {session: window.WHO ? {} : null}})}, rpc: async (f, a) => window.WHO === "admin" ? {data: (window.ASK = a, ${JSON.stringify(MADE)})} : {error: {code: "42501"}}})}`});
      return r.abort();
    });
    return p; };
  const ready = async p => { await p.waitForFunction(() => document.querySelector("#hstats dd")); await p.waitForTimeout(400); }, what = p => p.sent.map(x => x.what), n = (p, w) => what(p).filter(x => x === w).length;
  const B = "https://playerpool.app/";

  const p = await mk(); p.setDefaultTimeout(25000); await p.goto(B + "?from=X-AWP&utm_medium=post&code2=1#view=upcoming", {referer: "https://t.co/abc"}); await ready(p);
  ok("a visit with a tagged link: the tag, the page it starts on, not a phone", ["visit", "start:upcoming", "page:upcoming"].every(w => n(p, w) === 1) && p.sent.every(x => x.src === "x-awp" && x.phone === false), p.sent);
  ok("the tag is out of the address, the rest stays", p.url() === B + "?code2=1#view=upcoming", p.url());
  ok("only the three things are sent, and not the page's address", p.sent.every(x => Object.keys(x).sort().join() === "phone,ref,src,what" && !x.ref), p.sent);
  ok("nothing is saved in the browser for it", !/count|visit|x-awp/i.test(await p.evaluate(() => JSON.stringify({...localStorage}) + JSON.stringify({...sessionStorage}) + document.cookie)));
  await p.fill("#pq", "donk"); await p.fill("#pq", ""); await p.waitForSelector("#pbody [data-star]"); await p.evaluate(() => { const s = document.querySelector("#pcc"); s.value = s.options[1].value; s.dispatchEvent(new Event("change", {bubbles: true})); }); await p.waitForTimeout(500);
  ok("search and filter, never the words", n(p, "do:search") === 1 && n(p, "do:filter") === 1 && !/donk/.test(JSON.stringify(p.sent)), p.sent);
  await p.evaluate(() => openProfile("Donk", true)); await p.click(".pfacts [data-star]"); await p.click("#profile [data-pfadd]"); await p.evaluate(() => document.querySelector("[data-pfcopy]").click()); await p.evaluate(() => { setView("team"); setView("pro"); setView("team"); }); await p.waitForTimeout(300);
  ok("a profile, saved, in a lineup, link copied: once each, and not who", ["page:profile", "do:star", "do:lineup", "do:link", "page:team", "page:pro"].every(w => n(p, w) === 1) && !/donk/i.test(JSON.stringify(p.sent)), what(p));
  await p.evaluate(() => setView("map")); await p.waitForTimeout(300); ok("the start page, without the map", n(p, "page:home") === 1 && !n(p, "page:map"), what(p)); await p.click("#explore"); await p.waitForTimeout(300); ok("the map", n(p, "page:map") === 1, what(p));
  ok("everything the page sent is on the database's list", what(p).every(w => KNOWN.has(w)), what(p).filter(w => !KNOWN.has(w)));
  const src = fs.readFileSync(ROOT + "/index.html", "utf8"), named = [...src.matchAll(/(?:COUNT|count)\("([a-z0-9:]+)"\)/g)].map(m => m[1]); ok("and everything it could send", named.length > 10 && named.every(w => KNOWN.has(w)) && [...src.match(/VIEWS = \[([^\]]+)\]/)[1].matchAll(/"(\w+)"/g)].every(m => m[1] === "map" || KNOWN.has("page:" + m[1]) && KNOWN.has("start:" + m[1])), named.filter(w => !KNOWN.has(w)));
  p.sent.length = 0; await p.reload(); await ready(p); ok("refreshed: marked as opened again", p.sent.length > 1 && p.sent.every(x => x.src === "again"), p.sent);

  for (const [ref, want] of [["https://t.co/abc", "x"], ["https://www.google.se/", "google"], ["https://www.reddit.com/r/x", "reddit.com"], [undefined, "direct"], [B + "about.html", "again"]]) { const q = await mk({viewport: {width: 390, height: 844}}); await q.goto(B, {referer: ref}); await ready(q); ok(`from ${ref || "nowhere"}: ${want}, on a phone, the start page`, q.sent.length === 3 && q.sent.every(x => x.src === want && x.phone) && n(q, "start:home") === 1, q.sent); await q.context().close(); }
  const s = await mk(); await s.goto(B + "?code=abc", {referer: "https://discord.com/"}); await ready(s); ok("back from Discord: signed in, not a new visit from there", n(s, "do:signedin") === 1 && s.sent.every(x => x.src === "again"), s.sent);
  const nav = k => `Object.defineProperty(Navigator.prototype, "${k}", {get: () => ${k === "doNotTrack" ? '"1"' : "true"}})`;
  for (const k of ["globalPrivacyControl", "doNotTrack", "webdriver"]) { const q = await mk({}, nav(k)); await q.goto(B + "?from=x-a"); await ready(q); ok(`${k}: not counted, and the site works`, !q.sent.length && q.url() === B, q.sent); await q.context().close(); }

  const v = await mk({viewport: {width: 390, height: 844}, deviceScaleFactor: 2}); await v.goto(B + "privacy.html"); await v.click("#nocount"); ok("privacy page: turned off", /aren't counted/.test(await v.innerText("#ncmsg"))); if (process.env.SHOTS) await v.locator("#counting").screenshot({path: process.env.SHOTS + "/privacy-phone.png"});
  await v.goto(B); await ready(v); ok("and then nothing is sent", !v.sent.length, v.sent); await v.goto(B + "privacy.html"); await v.click("#nocount"); await v.goto(B); await ready(v); ok("and on again", n(v, "visit") === 1, v.sent);

  for (const [who, re] of [["", /Sign in on Playerpool first/], ["bo", /only for the person who runs the site/]]) { const q = await mk({}, `window.WHO = "${who}"`); await q.goto(B + "numbers.html"); await q.waitForFunction(() => !/Loading/.test(document.querySelector("#out").textContent)); ok(`numbers, ${who || "signed out"}: nothing shown`, re.test(await q.innerText("#out")), await q.innerText("#out")); }
  for (const [nm, o] of [["computer", {}], ["phone", {viewport: {width: 360, height: 780}}], ["dark", {}]]) {
    const q = await mk({...o, deviceScaleFactor: 2}, `window.WHO = "admin"; ${nm === "dark" ? 'localStorage.setItem("pp-theme", "dark")' : ""}`); await q.goto(B + "numbers.html"); await q.waitForSelector(".tiles");
    const t = await q.innerText("#out"); ok(`numbers on ${nm}: visits without those opened again, by source, nothing from outside becomes HTML`, /137\s+visits/.test(t) && /x-awp\s+61\s+66%/.test(t) && t.includes("<b>.example"), t);
    ok(`and it fits on ${nm}`, await q.evaluate(() => document.documentElement.scrollWidth <= innerWidth)); if (process.env.SHOTS) await q.screenshot({path: `${process.env.SHOTS}/numbers-${nm}.png`, fullPage: true});
    await q.click("[data-n='30']"); await q.waitForFunction(() => window.ASK.days === 30); ok("another period", true); await q.context().close(); }
  ok("no errors on the pages", !errs.length, errs);
  await br.close(); console.log(fails ? `${fails} failed` : "all passed"); process.exit(fails ? 1 : 0);
})();
