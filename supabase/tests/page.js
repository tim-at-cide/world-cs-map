// Browser test of sign-in and team lists, with real SQL behind a stand-in for Supabase. Needs Playwright, a local Postgres on /tmp/pg:5544 and D3=<path to d3.min.js>.
const {chromium} = require(require("child_process").execSync("npm root -g").toString().trim() + "/playwright");
const {spawnSync} = require("child_process"), http = require("http"), fs = require("fs"), path = require("path"), crypto = require("crypto");
const ROOT = path.join(__dirname, "../.."), D3 = process.env.D3;
const psql = (sql, db = "ppui") => { const r = spawnSync("psql", [`host=/tmp/pg port=5544 user=postgres dbname=${db}`, "-XqAt", "-v", "ON_ERROR_STOP=1"], {input: sql, encoding: "utf8"}); if (r.status) throw new Error(r.stderr.trim()); return r.stdout.trim(); };
psql("drop database if exists ppui with (force)", "postgres"); psql("create database ppui", "postgres");
psql(fs.readFileSync(ROOT + "/supabase/tests/stub.sql", "utf8")); psql(fs.readFileSync(ROOT + "/supabase/migrations/20261219103959_accounts_and_teams.sql", "utf8"));
const lit = v => v == null ? "null" : "'" + String(v).replace(/'/g, "''") + "'";
const offline = new Set();
function api(uid, q) {   // what PostgREST would do, as the signed-in person
  const as = `set request.jwt.claim.sub = '${uid}'; set role authenticated; `, w = (q.eq || []).map(([c, v]) => `${c} = ${lit(v)}`).join(" and ") || "true";
  try {
    if (offline.has(uid)) throw new Error("ERROR:  Failed to fetch");
    let s;
    if (q.rpc) { const a = Object.entries(q.args || {}); const out = psql(as + `select to_json(${q.rpc}(${a.map(([k, v]) => `${k} => ${lit(v)}`).join(",")}))`); return {data: out ? JSON.parse(out) : null, error: null}; }
    if (q.op === "select") { const cols = q.cols.replace("teams(name)", "(select json_build_object('name', t.name) from teams t where t.id = team_id) as teams"); s = `select coalesce(json_agg(x), '[]') from (select ${cols} from ${q.t} where ${w} ${q.order.length ? "order by " + q.order.join(",") : ""} ${q.range ? `offset ${q.range[0]} limit ${q.range[1] - q.range[0] + 1}` : ""}) x`; return {data: JSON.parse(psql(as + s)), error: null}; }
    if (q.op === "insert") { const rows = [].concat(q.v), ks = Object.keys(rows[0]); s = `insert into ${q.t} (${ks}) values ${rows.map(r => "(" + ks.map(k => lit(r[k])) + ")").join(",")} ${q.ignore ? "on conflict (team_id, player_key) do nothing" : ""}`; }
    if (q.op === "update") s = `update ${q.t} set ${Object.entries(q.v).map(([k, v]) => `${k} = ${lit(v)}`)} where ${w}`;
    if (q.op === "delete") s = `delete from ${q.t} where ${w}`;
    psql(as + s); return {data: null, error: null};
  } catch (e) { return {data: null, error: {message: (/ERROR:\s+(.*)/.exec(e.message) || [, e.message])[1]}}; }
}
const FAKE = `window.supabase = {createClient: (u, k, o) => { const key = o.auth.storageKey, cbs = []; let user = JSON.parse(localStorage.getItem(key) || "null");
  const fire = ev => cbs.forEach(f => f(ev, user && {user}));
  const q0 = t => { const q = {t, eq: [], order: []}; const o = {select: c => (q.op = "select", q.cols = c, o), insert: v => (q.op = "insert", q.v = v, o), upsert: (v, p) => (q.op = "insert", q.v = v, q.ignore = p.ignoreDuplicates, o), update: v => (q.op = "update", q.v = v, o), delete: () => (q.op = "delete", o), eq: (c, v) => (q.eq.push([c, v]), o), order: c => (q.order.push(c), o), range: (a, b) => (q.range = [a, b], o), then: (a, b) => window.__api(user && user.id, q).then(a, b)}; return o; };
  return {from: q0, rpc: (rpc, args) => ({then: (a, b) => window.__api(user && user.id, {rpc, args}).then(a, b)}), auth: {
    onAuthStateChange: f => { cbs.push(f); setTimeout(async () => { const c = new URLSearchParams(location.search).get("code"); if (c) { user = {id: c}; localStorage.setItem(key, JSON.stringify(user)); history.replaceState(null, "", location.pathname + location.hash); fire("SIGNED_IN"); } else f("INITIAL_SESSION", user && {user}); }, 30); },
    getSession: async () => ({data: {session: user && {user}}, error: null}), signOut: async () => { user = null; localStorage.removeItem(key); fire("SIGNED_OUT"); return {data: {}, error: null}; },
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
  // Anna signs in, makes a team, adds players
  const a = await mk("Anna <b>"); await a.addInitScript(() => { if (!localStorage.getItem("pp-shortlist")) localStorage.setItem("pp-shortlist", JSON.stringify([{k: "Aleksib", t: "2026-12-01", l: "backup"}])); });
  await go(a, "#view=scouting"); await a.click("#acct"); await a.screenshot({path: "/tmp/pp-2-signin.png"});
  await a.click("[data-acc=discord]"); await a.waitForURL(u => !u.search.includes("code"), {timeout: 9000}); await a.waitForFunction(() => !!document.querySelector("canvas.on")); await idle(a);
  ok("after sign-in: name shown, escaped", (await txt(a, "#acct")) === "Anna <b>"); ok("after sign-in: told how to make a team", await a.locator("dialog[open] form[data-f=team]").count() === 1);
  await a.fill("form[data-f=team] input", "Nordic Five"); await a.click("form[data-f=team] button"); await idle(a); ok("team created", (await txt(a, "dialog")).includes("Nordic Five"));
  await a.click("[data-acc=invite]"); await idle(a); const link = await a.inputValue("dialog input[readonly]"); ok("invite link", /#invite=[0-9a-f]{64}$/.test(link), link); await a.screenshot({path: "/tmp/pp-3-team.png"});
  await a.click("[data-acc=show]"); await idle(a); ok("team list starts empty", (await txt(a, "#sbody")).includes("team's list is empty"), await txt(a, "#sbody"));
  await a.click("[data-acc=copy]"); await idle(a); ok("copied from own list", psql("select player_key || label from tracked_players") === "Aleksibbackup");
  await a.evaluate(() => openProfile("ZywOo", true)); await a.click(".pfacts [data-star]"); await idle(a); ok("star on a profile goes to the team", psql("select count(*) from tracked_players") === "2"); ok("button names the team", (await txt(a, ".pfacts [data-star]")).includes("Nordic Five's list"));
  await a.fill("#profile [data-tdraft]", "calm <img src=x onerror=alert(1)>\nsecond line"); await a.click("#profile [data-nadd]"); await idle(a); ok("note saved and shown as text", (await txt(a, "#profile .tn1 p")).includes("<img src=x") && (await a.locator(".tn1 img").count()) === 0); await a.screenshot({path: "/tmp/pp-4-profile.png"});
  ok("own list untouched", await a.evaluate(() => localStorage.getItem("pp-shortlist")) === JSON.stringify([{k: "Aleksib", t: "2026-12-01", l: "backup"}]));
  // Bo follows the invite without an account
  const b = await mk("Bo", {width: 390, height: 844}); await go(b, link.slice(link.indexOf("#"))); await idle(b); ok("invite: asked to sign in", (await txt(b, "dialog")).includes("invited")); ok("invite gone from the address", !b.url().includes("invite"));
  await b.click("[data-acc=discord]"); await b.waitForTimeout(500); await b.waitForFunction(() => !!document.querySelector("canvas.on")); await idle(b); ok("invite survives signing in", (await txt(b, "dialog")).includes("Join Nordic Five?"), await txt(b, "dialog")); await b.screenshot({path: "/tmp/pp-5-join-phone.png"});
  await b.click("[data-acc=join]"); await idle(b); ok("joined: sees both players", (await b.locator("#sbody tr.sl").count()) === 2); ok("sees who added and wrote", /added by Anna/.test(await txt(b, "#sbody")) && /Anna <b>, /.test(await txt(b, "#sbody"))); await b.screenshot({path: "/tmp/pp-6-list-phone.png", fullPage: false});
  ok("phone: no sideways scroll", await b.evaluate(() => document.documentElement.scrollWidth <= innerWidth)); ok("can't delete Anna's note", (await b.locator("[data-ndel]").count()) === 0); ok("can't clear the team's list", !(await b.locator("#sclear").isVisible()));
  await b.selectOption('[data-slab="ZywOo"]', "target"); await idle(b); ok("label saved", psql("select label from tracked_players where player_key = 'ZywOo'") === "target");
  await a.evaluate(() => setView("scouting")); await a.evaluate(() => { window.dispatchEvent(new Event("focus")); }); await a.reload(); await a.waitForFunction(() => !!document.querySelector("canvas.on")); await a.evaluate(() => setView("scouting")); await idle(a); ok("after reload: still the team's list, with Bo's label", (await a.inputValue('[data-slab="ZywOo"]')) === "target"); await a.screenshot({path: "/tmp/pp-7-list.png"});
  // a change that fails goes back, with a message
  offline.add(a.uid); await a.click('#sbody [data-star="ZywOo"]'); await idle(a); ok("offline: told it wasn't saved", /wasn't saved|No connection/.test(await txt(a, "#sscope")), await txt(a, "#sscope")); offline.delete(a.uid); await a.evaluate(() => setView("scouting")); ok("offline: nothing lost in the database", psql("select count(*) from tracked_players") === "2");
  await a.reload(); await a.waitForFunction(() => !!document.querySelector("canvas.on")); await a.evaluate(() => setView("scouting")); await idle(a); ok("back online: both players", (await a.locator("#sbody tr.sl").count()) === 2);
  await a.click('[data-acc=list]:not([data-v])'); await idle(a); ok("switch to own list", (await a.locator("#sbody tr.sl").count()) === 1 && await a.locator("textarea[data-note]").count() === 1);
  // Anna removes Bo
  await a.click("#acct"); await idle(a); await a.click("[data-acc=kick]"); await a.click("[data-acc=kick]"); await idle(a); ok("Bo removed", psql("select count(*) from team_members") === "1"); await b.reload(); await b.waitForFunction(() => !!document.querySelector("canvas.on")); await idle(b); await b.evaluate(() => setView("scouting")); ok("Bo is back on his own list", (await b.locator("#sbody tr.sl").count()) === 0 && !(await txt(b, "#sscope")).includes("Nordic"));
  await a.click("[data-acc=gone]"); await a.click("[data-acc=gone]"); await idle(a); ok("account deleted", psql(`select count(*) from auth.users where id = '${a.uid}'`) === "0" && psql("select count(*) from teams") === "0"); ok("signed out, own list kept", (await txt(a, "#acct")) === "Sign in" && (await a.locator("#sbody tr.sl").count()) === 1);
  await go(b, "#invite=" + "a".repeat(64)); await idle(b); ok("dead invite explained", (await txt(b, "dialog")).includes("expired"));
  const e = await mk(""); await e.goto(BASE + "?error=access_denied&error_description=x"); await e.waitForTimeout(800); ok("cancelled on Discord", (await txt(e, "dialog")).includes("cancelled")); 
  for (const [n, p] of [["anna", a], ["bo", b]]) ok("no script errors: " + n, !p.errs.length, p.errs.join(" | "));
  await br.close(); srv.close(); console.log(fails ? fails + " FAILED" : "all passed"); process.exit(fails ? 1 : 0);
})().catch(e => { console.error(e); process.exit(1); });
