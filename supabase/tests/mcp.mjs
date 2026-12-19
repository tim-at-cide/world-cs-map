// The AI connection, with the site's files: node supabase/tests/mcp.mjs
import fs from "fs"; import path from "path"; import {fileURLToPath, pathToFileURL} from "url";
const R = path.join(path.dirname(fileURLToPath(import.meta.url)), "../../"), tmp = path.join(fs.mkdtempSync("/tmp/mcp-"), "f.mjs"); fs.copyFileSync(R + "supabase/functions/mcp/index.ts", tmp);
const {make, call, answer, handle, rumours, TOOLS} = await import(pathToFileURL(tmp)), J = f => JSON.parse(fs.readFileSync(R + "map/" + f)), d = J("data.json"), x = J("extra.json"), m = J("market.json"), D = make(d, x, m);
let bad = 0; const ok = (n, c, i = "") => { if (!c) bad++; console.log((c ? "ok    " : "FAIL  ") + n + (c ? "" : " " + JSON.stringify(i).slice(0, 400))); };
// against avail() on the page
const src = fs.readFileSync(R + "map/index.html", "utf8"), cut = (a, b) => src.slice(src.indexOf(a), src.indexOf(b, src.indexOf(a)));
const av = new Function("D", "R", "mon", "pctTxt", cut("const in6 =", "\n") + "\n" + cut("const thisMonth =", "\n") + "\n" + cut("const repLow =", "\n") + "\n" + cut("const dayN =", "// Who could be had") + "\n" + cut("const LIKELY =","\n")+"\n"+cut("function avail(n)", "\nconst AVK") + "\nreturn avail;")(d, null, s => s, s => s);
let diff = 0; d.nodes.forEach((a, i) => { const p = D.ps[i], r = av({status: a[7], ct: a[21] || [], last: a[9], rep: p.rep, repQ: "", p6: p.p6, fc: []}); if ((r ? r.k : null) !== p.av) diff++; }); ok("says the same as the page about who's available", !diff, diff);
const s = call(D, "search_players", {role: "awp", region: "Europe", max_age: 22, max_value_eur: 200000}); ok("search", s.found > 3 && s.players.every(p => p.age <= 22 && /awp/i.test(p.roles)), s);
const z = call(D, "get_player", {name: "zywoo"}); ok("player", z.players[0].team === "Team Vitality" && z.players[0].played_most_with.length === 8, z); ok("close name", call(D, "get_player", {name: "zywo"}).did_you_mean.includes("ZywOo"));
ok("team", call(D, "get_team", {name: "vitality"}).players.length >= 5); ok("news", call(D, "market_news", {kind: "rumours", days: 60}).found > 5 && call(D, "market_news", {kind: "moves", days: 60}).shown === 30);
const RU = call(D, "market_news", {kind: "rumours", days: 120, limit: 60}).rumours, ids = RU.map(r => [r.player, r.kind, r.from, r.to].join("|")); ok("each rumour once", new Set(ids).size === ids.length, ids);
const sr = RU.find(r => r.player === "Staehr" && r.to === "Team Falcons"); ok("with everyone who reported it, most certain first", !sr || (sr.reports.length >= 3 && sr.certainty === "medium"), sr);
const two = [{nick: "A", key: "A", kind: "move", fr: "X", to: "Y", said: "2026-01-01", state: "open", q: "high", stage: "reported", who: "a", src: ""}, {nick: "A", key: "A", kind: "move", fr: "X", to: "Y", said: "2026-01-02", state: "dead", q: "low", stage: "dead", who: "b", src: ""}]; ok("a rumour called off since isn't open", rumours(two).length === 0 && rumours([two[0]]).length === 1);
ok("no FACEIT figures", !/faceit|"elo"/i.test(JSON.stringify([s, z, TOOLS])));
const A = (method, params) => answer({jsonrpc: "2.0", id: 1, method, params}, async () => D);
ok("initialize", (await A("initialize", {protocolVersion: "2025-06-18"})).result.protocolVersion === "2025-06-18"); ok("unknown tool", (await A("tools/call", {name: "x"})).error); ok("odd input", (await A("tools/call", {name: "search_players", arguments: {limit: "lots", max_age: "x", region: "Mars"}})).result); ok("notification gets no answer", (await answer({jsonrpc: "2.0", method: "notifications/initialized"})) === null);
const post = b => handle(new Request("http://x/mcp", {method: "POST", body: b})); ok("not JSON", (await post("{")).status === 400); ok("GET", (await handle(new Request("http://x/mcp"))).status === 405); ok("largest answer is small", JSON.stringify(call(D, "search_players", {available_only: false, limit: 50})).length < 30000);
console.log(bad ? bad + " FAILED" : "all passed"); process.exit(bad ? 1 : 0);
