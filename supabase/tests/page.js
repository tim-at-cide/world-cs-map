// Browser test of sign-in and team lists, with real SQL behind a stand-in for Supabase. Needs Playwright, a local Postgres on /tmp/pg:5544 and D3=<path to d3.min.js>.
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const {spawnSync} = require("child_process"), http = require("http"), fs = require("fs"), path = require("path"), crypto = require("crypto");
const ROOT = path.join(__dirname, "../.."), D3 = process.env.D3;
const psql = (sql, db = "ppui") => { const r = spawnSync("psql", [`host=/tmp/pg port=5544 user=postgres dbname=${db}`, "-XqAt", "-v", "ON_ERROR_STOP=1"], {input: sql, encoding: "utf8"}); if (r.status) throw new Error(r.stderr.trim()); return r.stdout.trim(); };
psql("drop database if exists ppui with (force)", "postgres"); psql("create database ppui", "postgres");
psql(fs.readFileSync(ROOT + "/supabase/tests/stub.sql", "utf8")); for (const f of fs.readdirSync(ROOT + "/supabase/migrations").sort()) psql(fs.readFileSync(ROOT + "/supabase/migrations/" + f, "utf8"));
const lit = v => v == null ? "null" : "'" + (typeof v === "object" ? JSON.stringify(v) : String(v)).replace(/'/g, "''") + "'";
const offline = new Set();
function api(uid, q) {   // what PostgREST would do, as the signed-in person
  const as = `set request.jwt.claim.sub = '${uid}'; set role authenticated; `, w = (q.eq || []).map(([c, v]) => `${c} = ${lit(v)}`).join(" and ") || "true";
  try {
    if (offline.has(uid)) throw new Error("ERROR:  Failed to fetch");
    let s;
    if (q.rpc) { const a = Object.entries(q.args || {}); const out = psql(as + `select to_json(${q.rpc}(${a.map(([k, v]) => `${k} => ${lit(v)}`).join(",")}))`); return {data: out ? JSON.parse(out) : null, error: null}; }
    if (q.op === "select") { const cols = q.cols.replace("teams(name,personal_of)", "(select json_build_object('name', t.name, 'personal_of', t.personal_of) from teams t where t.id = team_id) as teams"); s = `select coalesce(json_agg(x), '[]') from (select ${cols} from ${q.t} where ${w} ${q.order.length ? "order by " + q.order.join(",") : ""} ${q.range ? `offset ${q.range[0]} limit ${q.range[1] - q.range[0] + 1}` : ""}) x`; return {data: JSON.parse(psql(as + s)), error: null}; }
    if (q.op === "insert") { const rows = [].concat(q.v), ks = Object.keys(rows[0]); s = `insert into ${q.t} (${ks}) values ${rows.map(r => "(" + ks.map(k => lit(r[k])) + ")").join(",")} ${q.ignore ? "on conflict (team_id, player_key) do nothing" : ""}`; }
    if (q.op === "update") s = `update ${q.t} set ${Object.entries(q.v).map(([k, v]) => `${k} = ${lit(v)}`)} where ${w}`;
    if (q.op === "delete") s = `delete from ${q.t} where ${w}`;
    psql(as + s); return {data: null, error: null};
  } catch (e) { return {data: null, error: {message: (/ERROR:\s+(.*)/.exec(e.message) || [, e.message])[1]}}; }
}
const FAKE = `window.supabase = {createClient: (u, k, o) => { const key = o.auth.storageKey, cbs = []; let user = JSON.parse(localStorage.getItem(key) || "null");
  const init = new Promise(ok => setTimeout(() => { const c = new URLSearchParams(location.search).get('code'); if (c) { user = {id: c}; localStorage.setItem(key, JSON.stringify(user)); history.replaceState(null, '', location.pathname + location.hash); } ok(); }, 30));
  const fire = ev => cbs.forEach(f => f(ev, user && {user}));
  const q0 = t => { const q = {t, eq: [], order: []}; const o = {select: c => (q.op = "select", q.cols = c, o), insert: v => (q.op = "insert", q.v = v, o), upsert: (v, p) => (q.op = "insert", q.v = v, q.ignore = p.ignoreDuplicates, o), update: v => (q.op = "update", q.v = v, o), delete: () => (q.op = "delete", o), eq: (c, v) => (q.eq.push([c, v]), o), order: c => (q.order.push(c), o), range: (a, b) => (q.range = [a, b], o), then: (a, b) => window.__api(user && user.id, q).then(a, b)}; return o; };
  return {from: q0, rpc: (rpc, args) => ({then: (a, b) => window.__api(user && user.id, {rpc, args}).then(a, b)}), auth: {
    onAuthStateChange: f => { cbs.push(f); init.then(() => f("INITIAL_SESSION", user && {user})); },
    getSession: async () => (await init, {data: {session: user && {user}}, error: null}), signOut: async () => { user = null; localStorage.removeItem(key); fire("SIGNED_OUT"); return {data: {}, error: null}; },
    signInWithOAuth: async p => { window.__oauth = p; location.href = p.options.redirectTo + "?code=" + window.name; return {data: {}, error: null}; }}}; }};`;
let fails = 0; const ok = (n, c, x = "") => { if (!c) fails++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : "  " + x)); };
(async () => {
  const srv = http.createServer((q, r) => { const f = path.join(ROOT, decodeURIComponent(q.url.split("?")[0])).replace(/\/$/, "/index.html"); fs.readFile(f, (e, b) => { if (e) { r.writeHead(404); return r.end(); } r.writeHead(200, {"content-type": {".html": "text/html", ".js": "text/javascript", ".json": "application/json"}[path.extname(f)] || "application/octet-stream"}); r.end(b); }); }).listen(8123);
  const br = await chromium.launch(), BASE = "http://localhost:8123/map/", mk = async (nm, vp) => {
    const uid = nm ? psql(`insert into auth.users (raw_user_meta_data) values ('{"full_name": ${JSON.stringify(nm).replace(/'/g, "''")}}') returning id`) : "";
    const c = await br.newContext({viewport: vp || {width: 1280, height: 900}, permissions: ["clipboard-read", "clipboard-write"]}), p = await c.newPage(); p.uid = uid; p.errs = []; p.ext = [];
    p.on("pageerror", e => { if (/Access is denied for this doc/.test(e.message)) return; p.errs.push(e.message); console.log("  pageerror:", e.message.slice(0, 300)); }); p.on("requestfailed", r => r.url().startsWith("http://localhost") && console.log("  failed:", r.url())); p.on("request", r => { if (!r.url().startsWith("http://localhost")) p.ext.push(r.url()); });
    await c.exposeFunction("__api", async (u, q) => api(u, q)); await c.addInitScript(n => { if (n) window.name = n; }, uid);
    await c.route(u => !u.href.startsWith("http://localhost"), r => { const u = r.request().url(); return u.includes("/d3/") ? r.fulfill({path: D3, contentType: "text/javascript"}) : u.includes("supabase-js@2.120.1/dist/umd/supabase.js") ? r.fulfill({body: FAKE, contentType: "text/javascript", headers: {"access-control-allow-origin": "*"}}) : r.abort(); });
    await c.route(u => u.pathname === "/map/", r => r.fulfill({body: fs.readFileSync(ROOT + "/map/index.html", "utf8").replace(/LIBHASH = "[^"]+"/, 'LIBHASH = ""'), contentType: "text/html; charset=utf-8"}));
    return p; };
  const go = async (p, h = "") => { await p.goto("about:blank"); await p.goto(BASE + h); await p.waitForFunction(() => !!document.querySelector("canvas.on"), null, {timeout: 15000}); }, idle = p => p.waitForTimeout(900), txt = (p, s) => p.locator(s).first().innerText();
  // a visitor: nothing about Supabase is loaded, and the browser list works as before
  const v = await mk(""); await v.addInitScript(() => { if (!localStorage.getItem("pp-shortlist")) localStorage.setItem("pp-shortlist", JSON.stringify([{k: "ZywOo", t: "2026-12-01", l: "target"}, {k: "Aleksib", t: "2026-12-01"}])); });
  await go(v, "#view=scouting"); ok("visitor: list from before is still there", (await v.locator("#sbody tr.sl").count()) === 2);
  await v.fill("textarea[data-note]", "mine"); await v.waitForTimeout(400); ok("visitor: note saved in browser", (await v.evaluate(() => localStorage.getItem("pp-notes"))).includes("mine"));
  ok("visitor: Supabase never contacted", !v.ext.some(u => /supabase/.test(u)), v.ext.join()); ok("visitor: no script errors", !v.errs.length, v.errs.join()); await v.screenshot({path: "/tmp/pp-1-visitor.png"});
  // Anna signs in with things already saved in her browser
  const shot = (p, n) => p.screenshot({path: `/tmp/pp-${n}.png`}), ready = p => p.waitForFunction(() => !!document.querySelector("canvas.on")), n1 = q => psql(q), view = (p, x) => p.evaluate(y => setView(y), x);
  const login = async p => { await p.click("dialog [data-acc=discord]"); await p.waitForTimeout(500); await ready(p); await idle(p); };
  const a = await mk("Anna <b>"); await a.addInitScript(() => { if (!localStorage.getItem("pp-shortlist")) { localStorage.setItem("pp-shortlist", JSON.stringify([{k: "Aleksib", t: "2026-12-01", l: "backup"}])); localStorage.setItem("pp-notes", JSON.stringify({Aleksib: "great caller", "team:Team Vitality": "strong bench"})); } });
  await go(a, "#view=scouting"); await a.click("#acct"); await shot(a, "signin"); ok("can go on without an account", await a.getByText("Continue without an account").isVisible()); ok("says Discord with its logo", await a.locator(".dcb svg").isVisible() && (await txt(a, ".dcb")) === "Continue with Discord");
  await login(a); ok("welcome: private workspace ready, sharing optional", /Welcome, Anna <b>/.test(await txt(a, "dialog")) && await a.getByText("Start looking around").isVisible()); await shot(a, "welcome");
  await a.click("dialog .btn.pri"); ok("skip closes it", !(await a.locator("dialog[open]").count())); await view(a, "scouting"); await idle(a);
  ok("starts in the private workspace", (await txt(a, ".wseg [aria-pressed=true]")) === "Private"); ok("nothing sent by itself", n1("select (select count(*) from tracked_players) + (select count(*) from player_notes)") === "0"); ok("offer to bring things in", (await txt(a, "[data-acc=bring]")) === "Bring in 1 player and 2 notes from this browser", await txt(a, "[data-acc=bring]"));
  await a.click("[data-acc=bring]"); await idle(a); ok("brought in", n1("select count(*) from tracked_players") + n1("select count(*) from player_notes") === "12"); ok("offered only once", !(await a.locator("[data-acc=bring]").count())); ok("note shown", (await txt(a, "#sbody")).includes("great caller"));
  await a.evaluate(() => openTeam("Team Vitality", true)); await idle(a); ok("team notes too", (await txt(a, "#teamprof")).includes("strong bench"));
  await a.evaluate(() => openProfile("ZywOo", true)); await a.click(".pfacts [data-star]"); await idle(a); ok("star goes to the private list", (await txt(a, ".pfacts [data-star]")).includes("your private list") && n1("select count(*) from tracked_players") === "2");
  // a lineup
  await view(a, "team"); await a.click("[data-acc=lsave]"); ok("empty lineup isn't saved", /Pick at least/.test(await txt(a, "#bmsg")));
  await a.evaluate(() => { location.hash = "#team=Dream&p=ZywOo~~~~&c="; }); await idle(a); await a.click("[data-acc=lsave]"); await idle(a); ok("lineup saved privately", n1("select l.name || (t.personal_of is not null) from lineups l join teams t on t.id = l.team_id") === "Dreamtrue", await txt(a, "#bmsg"));
  await a.fill("#tname", "Dream v2"); await a.locator("#tname").blur(); await a.click("[data-acc=lsave]"); await idle(a); ok("saving again changes the same one", n1("select string_agg(name, ',') from lineups") === "Dream v2", n1("select string_agg(name, ',') from lineups"));
  // her page, and a shared workspace
  await a.click("#acct"); await idle(a); await idle(a); const me1 = await txt(a, "#me"); ok("page: private workspace, lineup, notes", /Your private workspace/.test(me1) && /Dream v2/.test(me1) && /great caller/.test(me1) && /Team Vitality/.test(me1), me1);
  await a.click("#me [data-acc=new]"); await a.fill("form[data-f=team] input", "Nordic Five"); await a.click("form[data-f=team] button"); await idle(a); await idle(a); ok("shared workspace on the page", (await txt(a, "#me")).includes("Nordic Five"));
  await a.click("[data-acc=invite]"); await idle(a); const link = await a.inputValue("#me input[readonly]"); ok("invite link", /#invite=[0-9a-f]{64}$/.test(link), link); await a.screenshot({path: "/tmp/pp-me.png", fullPage: true});
  await view(a, "scouting"); await a.click(".wseg button:first-child"); await idle(a); await a.selectOption("[data-copyto]", {label: "Nordic Five"}); await idle(a); ok("copied the list, not the notes", n1("select count(*) from tracked_players t join teams w on w.id = t.team_id where w.personal_of is null") === "2" && n1("select count(*) from player_notes n join teams w on w.id = n.team_id where w.personal_of is null") === "0");
  await a.click(".wseg button:last-child"); await idle(a); await a.evaluate(() => openProfile("ZywOo", true)); await a.fill("#profile [data-tdraft]", "calm <img src=x onerror=alert(1)>\nsecond line"); await a.click("#profile [data-nadd]"); await idle(a); ok("note saved and shown as text", (await txt(a, "#profile .tn1 p")).includes("<img src=x") && (await a.locator(".tn1 img").count()) === 0);
  await view(a, "team"); await a.selectOption("#lws", {label: "Nordic Five"}); await a.click("[data-acc=lsave]"); await idle(a); ok("same lineup saved in the shared one too", n1("select count(*) from lineups") === "2");
  ok("browser's own list untouched", (await a.evaluate(() => localStorage.getItem("pp-shortlist"))) === JSON.stringify([{k: "Aleksib", t: "2026-12-01", l: "backup"}]));
  // Bo follows the invite without an account, on a phone
  const b = await mk("Bo", {width: 390, height: 844}); await go(b, link.slice(link.indexOf("#"))); await idle(b); ok("invite: asked to sign in", (await txt(b, "dialog")).includes("invited")); ok("invite gone from the address", !b.url().includes("invite"));
  await login(b); ok("invite survives signing in", (await txt(b, "dialog")).includes("Join Nordic Five?"), await txt(b, "dialog")); await shot(b, "join-phone");
  await b.click("dialog [data-acc=join]"); await idle(b); await idle(b); ok("joined: sees both players", (await b.locator("#sbody tr.sl").count()) === 2); ok("sees who added and wrote", /added by Anna/.test(await txt(b, "#sbody")) && /Anna <b>, /.test(await txt(b, "#sbody"))); await shot(b, "list-phone");
  ok("nothing private of Anna's", !/great caller|strong bench/.test(await b.content())); ok("phone: no sideways scroll", await b.evaluate(() => document.documentElement.scrollWidth <= innerWidth)); ok("can't delete Anna's note", (await b.locator("[data-ndel]").count()) === 0);
  await b.selectOption('[data-slab="ZywOo"]', "target"); await idle(b); ok("label saved", n1("select count(*) from tracked_players where player_key = 'ZywOo' and label = 'target'") === "1");
  await b.click("#acct"); await idle(b); await idle(b); await b.screenshot({path: "/tmp/pp-me-phone.png", fullPage: true}); ok("phone page: no sideways scroll", await b.evaluate(() => document.documentElement.scrollWidth <= innerWidth)); await b.click("#me [data-acc=lopen]"); await idle(b); ok("opens Anna's lineup", (await b.inputValue("#tname")) === "Dream v2" && (await txt(b, "#slots")).includes("ZywOo")); await shot(b, "builder-phone"); ok("phone builder: no sideways scroll", await b.evaluate(() => document.documentElement.scrollWidth <= innerWidth));
  await a.reload(); await ready(a); await idle(a); await view(a, "scouting"); await idle(a); ok("after reload: same workspace, with Bo's label", (await a.inputValue('[data-slab="ZywOo"]')) === "target"); await shot(a, "list"); await view(a, "team"); await idle(a); await shot(a, "builder"); await view(a, "scouting");
  // a change that fails goes back, with a message
  offline.add(a.uid); await a.click('#sbody [data-star="ZywOo"]'); await idle(a); ok("offline: told it wasn't saved", /wasn't saved|No connection/.test(await txt(a, "#sscope")), await txt(a, "#sscope")); offline.delete(a.uid);
  await a.reload(); await ready(a); await idle(a); await view(a, "scouting"); await idle(a); ok("back online: both players", (await a.locator("#sbody tr.sl").count()) === 2);
  // joining by pasting a link; a bad one
  const c = await mk("Cia"); await go(c); await c.click("#acct"); await login(c); await c.fill("form[data-f=join] input", "hello"); await c.click("form[data-f=join] button"); await idle(c); ok("bad link explained", /doesn't look like/.test(await txt(c, "dialog"))); await c.fill("form[data-f=join] input", "join us: " + link); await c.click("form[data-f=join] button"); await idle(c); ok("pasted link works", (await txt(c, "dialog")).includes("Join Nordic Five?")); await c.click("dialog [data-acc=nojoin]"); await idle(c); ok("not now", n1("select count(*) from team_members m join teams w on w.id = m.team_id where w.personal_of is null") === "2");
  // Anna removes Bo, then deletes her account
  await a.click("#acct"); await idle(a); await idle(a); await a.click("[data-acc=kick]"); await a.click("[data-acc=kick]"); await idle(a); ok("Bo removed", n1("select count(*) from team_members m join teams w on w.id = m.team_id where w.personal_of is null") === "1"); await b.reload(); await ready(b); await idle(b); await view(b, "scouting"); await idle(b); ok("Bo is back in his private one, empty", (await b.locator("#sbody tr.sl").count()) === 0 && !(await txt(b, "#sscope")).includes("Nordic"));
  await a.click("[data-acc=out]"); await idle(a); ok("signed out: page asks to sign in", (await txt(a, "#me")).includes("Sign in to see")); await view(a, "scouting"); ok("signed out: browser list is back", (await a.locator("#sbody tr.sl").count()) === 1 && (await a.inputValue("textarea[data-note]")) === "great caller");
  await a.click("#acct"); await login(a); ok("no welcome the second time", !(await a.locator("dialog[open]").count())); await a.click("#acct"); await idle(a); await idle(a); await a.click("[data-acc=gone]"); await a.click("[data-acc=gone]"); await idle(a); ok("account deleted with its workspaces", n1(`select count(*) from auth.users where id = '${a.uid}'`) === "0" && n1("select count(*) from teams") === "2" && n1("select count(*) from lineups") === "0"); ok("signed out", (await txt(a, "#acct")) === "Sign in");
  await go(b, "#invite=" + "a".repeat(64)); await idle(b); ok("dead invite explained", (await txt(b, "dialog")).includes("expired"));
  await go(b, "#view=me"); await idle(b); ok("page has its own address", (await txt(b, "#me")).includes("Your private workspace"));
  const e = await mk(""); await e.goto(BASE + "?error=access_denied&error_description=x"); await e.waitForTimeout(800); ok("cancelled on Discord", (await txt(e, "dialog")).includes("cancelled"));
  for (const [n, p] of [["anna", a], ["bo", b], ["cia", c]]) ok("no script errors: " + n, !p.errs.length, p.errs.join(" | "));
  await br.close(); srv.close(); console.log(fails ? fails + " FAILED" : "all passed"); process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
