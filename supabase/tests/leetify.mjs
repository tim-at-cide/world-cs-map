// Leetify stats, with made-up answers from Leetify and FACEIT: node supabase/tests/leetify.mjs
import fs from "fs"; import path from "path"; import {fileURLToPath, pathToFileURL} from "url";
const R = path.join(path.dirname(fileURLToPath(import.meta.url)), "../../"), tmp = path.join(fs.mkdtempSync("/tmp/lt-"), "f.ts"); fs.copyFileSync(R + "supabase/functions/leetify/index.ts", tmp);
const {make, pick} = await import(pathToFileURL(tmp));
let bad = 0; const ok = (n, c, i = "") => { if (!c) bad++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(i).slice(0, 400))); };
const id = n => `00000000-0000-0000-0000-${String(n).padStart(12, "0")}`, steam = n => "7656119" + String(n).padStart(10, "0");
const rows = JSON.parse(fs.readFileSync(R + "map/radar.json")).rows; ok("the player id is where the function looks for it", rows.filter(a => /^[0-9a-f-]{36}$/.test(a[9])).length > 5000);
function setup(keys = {LEETIFY_API_KEY: "L", FACEIT_API_KEY: "F"}) {
  const s = {t: 1e12, log: [], lt: n => [200, {privacy_mode: "public", ranks: {leetify: 1.96, premier: 25000}, rating: {aim: 88.6, positioning: 60.5, utility: 70.2, clutch: 0.12}, stats: {preaim: 7.97, reaction_time_ms: 497.2, made_up: 1, spray_accuracy: "x"}, winrate: 0.47, recent_matches: Array(30).fill({id: "secret", finished_at: "2026-12-17T10:00:00Z", map_name: "de_ancient", data_source: "faceit", outcome: "loss", score: [5, 13], leetify_rating: -0.0587}), recent_teammates: [{steam64_id: "7"}], steam64_id: n}], on: 80};
  const j = (st, b) => new Response(JSON.stringify(b), {status: st});
  const f = async (u, o = {}) => { s.log.push(u);
    if (u.endsWith("radar.json")) return j(200, {rows: Array.from({length: s.on}, (_, i) => { const a = []; a[9] = id(i); return a; })});
    if (u.includes("faceit")) { if (o.headers.Authorization !== "Bearer F") return j(401, {}); const n = +u.slice(-12); return j(200, n === 5 ? {} : {steam_id_64: steam(n)}); }
    if (o.headers._leetify_key !== "L") return j(401, {}); return j(...s.lt(u.slice(-17))); };
  const h = make({get: k => keys[k], fetch: f, now: () => s.t}); s.get = async (p, m = "GET", from = "https://playerpool.app") => { const r = await h(new Request("https://x/leetify?p=" + p, {method: m, headers: {origin: from}})); return {st: r.status, b: await r.json(), cc: r.headers.get("cache-control"), o: r.headers.get("access-control-allow-origin")}; };
  s.asked = () => s.log.filter(u => u.includes("leetify.com")).length; return s;
}
let s = setup(), a = await s.get(id(1));
ok("numbers as Leetify gives them, and nothing else", JSON.stringify(a.b.leetify) === JSON.stringify({rating: 1.96, aim: 88.6, utility: 70.2, steam: steam(1), r: {aim: 88.6, utility: 70.2, positioning: 60.5, clutch: 0.12}, s: {reaction_time_ms: 497.2, preaim: 7.97}}), a);
ok("the site may read it", a.o === "https://playerpool.app", a); a = await s.get(id(1), "GET", "https://tim-at-cide.github.io"); ok("on its old address too", a.o === "https://tim-at-cide.github.io", a);
a = await s.get(id(1), "GET", "https://playerpool.app.example.com"); ok("nobody else may", a.o === "https://playerpool.app", a);
await s.get(id(1)); ok("asked once, then kept", s.asked() === 1);
s.t += 4 * 36e5; a = await s.get(id(1)); ok("the browser keeps it only for what is left of the 8 hours", a.cc === "private, max-age=" + 3.5 * 3600 && s.asked() === 1, a);
s.t += 3.6 * 36e5; await s.get(id(1)); ok("asked again before 8 hours", s.asked() === 2);
s = setup(); await Promise.all([1, 2, 3].map(() => s.get(id(1)))); ok("three at once ask Leetify once", s.asked() === 1, s.log);
ok("not on the site", (await s.get(id(999))).st === 404 && s.asked() === 1); ok("odd input", (await s.get("../x")).st === 400 && (await s.get("")).st === 400); ok("only GET", (await s.get(id(1), "POST")).st === 405);
s.on = 1; s.t += 2 * 36e5; ok("taken off the site: gone here too, though it was kept", (await s.get(id(1))).st === 404);
s = setup(); s.lt = () => [404, {}]; a = await s.get(id(2)); ok("not on Leetify", a.st === 200 && a.b.leetify === null); await s.get(id(2)); ok("and that is kept too", s.asked() === 1);
ok("no Steam ID", (await s.get(id(5))).b.leetify === null && s.asked() === 1);
s = setup(); s.lt = () => [500, {}]; a = await s.get(id(3)); ok("Leetify down: says so, not kept", a.st === 502 && a.cc === "no-store", a); s.lt = () => [200, {ranks: {leetify: 1}}]; ok("and works again after", (await s.get(id(3))).b.leetify.rating === 1);
ok("a hidden profile stays hidden", pick({privacy_mode: "private", ranks: {leetify: 1}}, "") === null); ok("an empty one too", pick({ranks: {}, rating: {}}, "") === null);
s = setup(); const many = []; for (let i = 0; i < 60; i++) many.push((await s.get(id(i))).st); ok("at most 50 a minute", many.filter(x => x === 429).length === 10 && s.asked() <= 50, many); s.t += 61e3; ok("and goes on the minute after", (await s.get(id(59))).st === 200);
s = setup({}); a = await s.get(id(1)); ok("without keys nothing is asked", a.st === 503 && !s.log.length && !/key/i.test(JSON.stringify(a.b)), a);
console.log(bad ? bad + " FAILED" : "all passed"); process.exit(bad ? 1 : 0);
