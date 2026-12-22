// Playerpool for AI assistants (MCP over plain HTTP): read-only, no sign-in. It answers from the same files the site
// publishes: Liquipedia (CC-BY-SA 3.0), Valve's standings and news reports with their sources. No FACEIT figures (their
// terms) and nothing from anyone's workspace.
const SITE = "https://tim-at-cide.github.io/world-cs-map/map/";
const CREDIT = "Playerpool (" + SITE + "). Player and roster data from Liquipedia, CC-BY-SA 3.0; team ranks from Valve's Regional Standings. Values and chances of leaving are Playerpool's rough estimates.";
const REGION = ["Europe", "Americas", "Asia"], WORD = {free: "free agent", benched: "benched", ending: "contract ending", trial: "on trial or standing in", likely: "likely to move"};
const ROLE = {awp: "awp", awper: "awp", rifle: "rifle", rifler: "rifle", entry: "entry", entryfragger: "entry", "entry fragger": "entry", lurk: "lurk", lurker: "lurk"};
let cache = null, cachedAt = 0;

// the same rule as avail() in map/index.html
const days = s => s ? Date.parse(s.slice(0, 10) + "T00:00:00Z") / 864e5 : null;
export function read(d, x, now = new Date()) {
  const ref = days((d.valve && d.valve.to) || now.toISOString()), half = new Date(now); half.setMonth(half.getMonth() + 6); const in6 = half.toISOString().slice(0, 7);
  const ps = d.nodes.map((a, i) => {
    const key = a[14] || a[0] + "|" + a[1], e = x.p[key] || [], ct = a[21] || [], fresh = ct.length > 9, nw = (x.nw || {})[key], v = (x.val || {})[key], status = a[7];
    const rep = (e.length > 8 ? e[5] : fresh ? ct[12] : e[5]) || "", low = (e.length > 8 ? e[8] : ct[14]) === "low"; let p6 = (fresh ? ct[9] : e[2]) ?? null; if (nw && p6 != null) p6 = nw[0];
    const av = status === "free" ? (a[9] && ref - days(a[9]) <= 270) || (ct[0] && ref - days(ct[0]) <= 183) ? "free" : null : status === "benched" || ct[1] === "benched" ? "benched"
      : status === "signed" && rep && rep.slice(0, 7) <= in6 ? "ending" : status === "signed" && ct[1] === "trial" ? "trial" : status === "signed" && p6 >= 65 ? "likely" : null;
    const r = (x.vrs || {})[a[1]], free = status === "free" || v === "free", b = a[16] || "", had = b && (now.getUTCMonth() + 1) * 100 + now.getUTCDate() >= +b.slice(5, 7) * 100 + +b.slice(8, 10);
    return {i, key, nick: a[0], name: a[15] || "", cc: a[1], country: d.countries[a[1]] || a[1], status, team: a[8] || "", kind: ct[1] || "", since: ct[0] || "", av, p6, rep, low, rank: e[0] ?? null,
      region: r == null || r < 0 ? null : r, age: b ? now.getUTCFullYear() - +b.slice(0, 4) - (had ? 0 : 1) : null, rawRoles: a[17] || "", roles: [...new Set((a[17] || "").toLowerCase().split(", ").filter(Boolean).map(y => ROLE[y] || y))],
      lo: free ? 0 : v ? v[0] : null, hi: free ? 0 : v ? v[1] : null, worth: free && Array.isArray(v) ? [v[0], v[1]] : null};
  });
  return ps;
}
async function load() {
  if (cache && Date.now() - cachedAt < 36e5) return cache;
  const [d, x, m] = await Promise.all(["data.json", "extra.json", "market.json"].map(async f => { const r = await fetch(SITE + f); if (!r.ok) throw new Error("Playerpool's data couldn't be read right now"); return r.json(); }));
  cache = make(d, x, m); cachedAt = Date.now(); return cache;
}
export const make = (d, x, m, now) => ({ps: read(d, x, now), edges: d.edges, m, updated: d.updated_at || d.updated});

const eur = p => p.status === "free" ? p.worth ? `EUR ${p.worth[0]}-${p.worth[1]} (free agent: no buyout to pay)` : "no buyout (free agent)" : p.lo == null ? "no estimate" : p.hi == null ? `EUR ${p.lo} or more` : `EUR ${p.lo}-${p.hi}`;
const link = k => SITE + "#player=" + encodeURIComponent(k);
const brief = p => ({player: p.nick, real_name: p.name || undefined, country: p.country, age: p.age ?? undefined, roles: p.rawRoles || undefined, status: p.status, team: p.team || undefined, team_valve_rank: p.rank ?? undefined,
  availability: p.av ? WORD[p.av] : "not known to be available", estimated_value: eur(p), page: link(p.key)});
const same = (a, b) => a.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "") === b.toLowerCase().replace(/[^\p{L}\p{N}]/gu, "");
const num = (v, lo, hi, def) => Number.isFinite(+v) && v !== null && v !== "" ? Math.min(hi, Math.max(lo, Math.round(+v))) : def;
// one rumour per player, kind and teams, however many outlets repeat it, like rumRows() in map/index.html: the newest word
// decides where it stands, and the certainty is the highest among the reports that agree with it
const SURE = {low: 0, medium: 1, high: 2};
export function rumours(list, keep = () => true) {
  const g = new Map();
  for (const r of list || []) { const k = [r.key || r.nick, r.kind, r.fr, r.to].join("|"); if (!g.has(k)) g.set(k, []); g.get(k).push(r); }
  return [...g.values()].map(rs => rs.slice().sort((a, b) => a.said < b.said ? 1 : a.said > b.said ? -1 : SURE[b.q] - SURE[a.q])).filter(rs => rs[0].state === "open" && keep(rs[0])).sort((a, b) => a[0].said < b[0].said ? 1 : a[0].said > b[0].said ? -1 : 0)
    .map(rs => { const r = rs[0], agree = rs.filter(x => x.state === r.state); return {player: r.nick, kind: r.kind, from: r.fr || undefined, to: r.to || undefined, stage: r.stage, certainty: agree.reduce((a, b) => SURE[b.q] > SURE[a.q] ? b : a).q, latest_report: r.said,
      reports: rs.slice(0, 6).map(x => ({by: x.who, date: x.said, certainty: x.q, says: x.state === "dead" ? "off" : x.stage, note: x.note || undefined, source: x.src}))}; });
}
const move = t => ({date: t[0], player: t[2], from: t[4] || undefined, to: t[5] || (t[4] && !t[5] ? "no team" : undefined), as: t[7] || undefined, source: t[8] || undefined});

export const TOOLS = [
  {name: "search_players", description: "Find professional Counter-Strike 2 players by role, region, age, estimated value, team level and availability. Covers about 1,900 pros and active free agents.",
    inputSchema: {type: "object", properties: {role: {type: "string", enum: ["igl", "awp", "rifle", "entry", "lurk", "support"], description: "igl = in-game leader"}, region: {type: "string", enum: REGION, description: "Valve's competition region of the player's country"}, country: {type: "string", description: "Country name in English"},
      max_age: {type: "integer"}, min_age: {type: "integer"}, max_value_eur: {type: "integer", description: "Budget. A player fits when the low end of the rough estimate is within it; free agents count as 0"}, max_team_rank: {type: "integer", description: "Only players on a team ranked this high or better by Valve"},
      available_only: {type: "boolean", description: "Free agents, benched, contract ending within 6 months, on trial, or 65%+ estimated chance of leaving within 6 months. Default true"}, limit: {type: "integer", description: "1 to 50, default 20"}}, additionalProperties: false}},
  {name: "get_player", description: "One player: team, role, availability, chance of leaving, reported contract end, estimated value, closest former and current teammates, and open rumours with sources.",
    inputSchema: {type: "object", properties: {name: {type: "string", description: "Nickname, e.g. ZywOo"}}, required: ["name"], additionalProperties: false}},
  {name: "get_team", description: "A team's players now, with availability and estimated value, and its recent moves and rumours.",
    inputSchema: {type: "object", properties: {name: {type: "string"}}, required: ["name"], additionalProperties: false}},
  {name: "market_news", description: "Recent confirmed moves and benchings, or open transfer rumours with their certainty and everyone who reported them.",
    inputSchema: {type: "object", properties: {kind: {type: "string", enum: ["moves", "rumours"]}, days: {type: "integer", description: "How far back, 1 to 120, default 14"}, limit: {type: "integer", description: "1 to 60, default 30"}}, required: ["kind"], additionalProperties: false}}]
  .map(t => ({...t, annotations: {readOnlyHint: true, openWorldHint: false}}));

export function call(D, name, a = {}) {
  if (name === "search_players") {
    const reg = a.region ? REGION.indexOf(a.region) : null, n = num(a.limit, 1, 50, 20);
    const L = D.ps.filter(p => ["signed", "benched", "free"].includes(p.status) && (!a.role || p.roles.includes(a.role)) && (reg == null || p.region === reg) && (!a.country || same(p.country, String(a.country)))
      && (a.max_age == null || (p.age != null && p.age <= a.max_age)) && (a.min_age == null || (p.age != null && p.age >= a.min_age)) && (a.max_value_eur == null || (p.lo != null && p.lo <= a.max_value_eur))
      && (a.max_team_rank == null || (p.rank != null && p.rank <= a.max_team_rank && p.status !== "free")) && (a.available_only === false || p.av)).sort((x, y) => (x.rank ?? 999) - (y.rank ?? 999));
    return {found: L.length, shown: Math.min(n, L.length), sorted_by: "team rank", players: L.slice(0, n).map(brief)};
  }
  if (name === "get_player") {
    const L = D.ps.filter(p => same(p.nick, String(a.name || ""))); if (!L.length) { const q = String(a.name || "").toLowerCase(), near = q.length > 1 ? D.ps.filter(p => p.nick.toLowerCase().includes(q) || p.name.toLowerCase().includes(q)).slice(0, 8).map(p => p.nick) : []; return {error: "No player by that name.", did_you_mean: near}; }
    return {players: L.slice(0, 4).map(p => ({...brief(p), on_team_since: p.since || undefined, chance_of_leaving_within_6_months: p.p6 != null ? p.p6 + "% (estimate)" : undefined, contract_end: p.rep ? `${p.rep} (${p.low ? "mentioned in the news, low confidence" : "announced or reported"})` : "not public",
      played_most_with: D.edges.filter(e => e[0] === p.i || e[1] === p.i).sort((x, y) => y[3] - x[3]).slice(0, 8).map(e => ({player: D.ps[e[0] === p.i ? e[1] : e[0]].nick, months_together: e[3], together_now: !!e[6]})),
      rumours: rumours(D.m.rumours, r => r.key === p.key).slice(0, 8)}))};
  }
  if (name === "get_team") {
    const q = String(a.name || ""), names = [...new Set(D.ps.map(p => p.team).filter(Boolean))], t = names.find(n => same(n, q)) || names.find(n => same(n.replace(/^team /i, ""), q.replace(/^team /i, "")));
    if (!t) return {error: "No team by that name has players in Playerpool.", did_you_mean: q.length > 1 ? names.filter(n => n.toLowerCase().includes(q.toLowerCase())).slice(0, 8) : []};
    return {team: t, players: D.ps.filter(p => p.team === t && ["signed", "benched"].includes(p.status)).map(brief), recent_moves: (D.m.transfers || []).filter(x => x[4] === t || x[5] === t).slice(0, 15).map(move), open_rumours: rumours(D.m.rumours, r => r.fr === t || r.to === t).slice(0, 15)};
  }
  if (name === "market_news") {
    const since = new Date(Date.now() - num(a.days, 1, 120, 14) * 864e5).toISOString().slice(0, 10), n = num(a.limit, 1, 60, 30);
    const L = a.kind === "rumours" ? rumours(D.m.rumours, r => r.said >= since) : (D.m.transfers || []).filter(t => t[0] >= since).map(move);
    return {found: L.length, shown: Math.min(n, L.length), [a.kind === "rumours" ? "rumours" : "moves"]: L.slice(0, n)};
  }
  return null;
}

const VERSIONS = ["2025-11-25", "2025-06-18", "2025-03-26", "2024-11-05"];
export async function answer(q, get) {
  const ok = result => ({jsonrpc: "2.0", id: q.id, result}), no = (code, message) => ({jsonrpc: "2.0", id: q && q.id !== undefined ? q.id : null, error: {code, message}});
  if (!q || q.jsonrpc !== "2.0" || typeof q.method !== "string") return no(-32600, "Invalid request");
  if (q.id === undefined) return null;     // a notification
  const p = q.params || {};
  if (q.method === "initialize") return ok({protocolVersion: VERSIONS.includes(p.protocolVersion) ? p.protocolVersion : VERSIONS[0], capabilities: {tools: {}}, serverInfo: {name: "playerpool", title: "Playerpool", version: "1.0.2"},
    instructions: "Look up professional Counter-Strike 2 players, teams, availability and transfer news. Say that values and chances of leaving are rough estimates, say who reported a rumour and how certain it is, and credit Liquipedia."});
  if (q.method === "ping") return ok({});
  if (q.method === "tools/list") return ok({tools: TOOLS});
  if (q.method === "tools/call") {
    if (!TOOLS.some(t => t.name === p.name)) return no(-32602, "Unknown tool");
    try { const D = await get(), r = call(D, p.name, p.arguments || {}); return ok({content: [{type: "text", text: JSON.stringify({...r, data_updated: D.updated, credit: CREDIT})}], isError: !!r.error}); }
    catch (e) { return ok({content: [{type: "text", text: "Playerpool's data couldn't be read right now. Try again in a minute."}], isError: true}); }
  }
  return no(-32601, "Method not found");
}

const CORS = {"Access-Control-Allow-Origin": "*", "Access-Control-Allow-Headers": "content-type, accept, authorization, mcp-protocol-version, mcp-session-id", "Access-Control-Allow-Methods": "POST, OPTIONS"};
const send = (b, status = 200) => new Response(b === null ? null : JSON.stringify(b), {status, headers: {...CORS, ...(b === null ? {} : {"Content-Type": "application/json"})}});
export async function handle(req) {
  if (req.method === "OPTIONS") return send(null, 204);
  if (req.method !== "POST") return new Response("Playerpool's MCP server. Add this address as a custom connector in an AI assistant.", {status: 405, headers: {...CORS, Allow: "POST, OPTIONS"}});
  const text = await req.text(); if (text.length > 20000) return send({jsonrpc: "2.0", id: null, error: {code: -32600, message: "Too large"}}, 413);
  let q; try { q = JSON.parse(text); } catch (e) { return send({jsonrpc: "2.0", id: null, error: {code: -32700, message: "Not JSON"}}, 400); }
  if (Array.isArray(q)) { const r = (await Promise.all(q.slice(0, 10).map(x => answer(x, load)))).filter(Boolean); return r.length ? send(r) : send(null, 202); }
  const r = await answer(q, load); return r ? send(r) : send(null, 202);
}
if (typeof Deno !== "undefined") Deno.serve(handle);
