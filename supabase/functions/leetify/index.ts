// Leetify stats for one player on Playerpool, asked for when someone opens a profile: ?p=<FACEIT player id>.
// Leetify's rules: nothing is kept longer than 8 hours, no history, numbers as Leetify gives them. So answers live in this
// function's memory only, never in the database or the repo, and the browser may keep one for what is left of the 8 hours.
// Secrets in Supabase: LEETIFY_API_KEY, and FACEIT_API_KEY to find the player's Steam ID.
const SITE = "https://tim-at-cide.github.io/world-cs-map/map/", ORIGIN = "https://tim-at-cide.github.io";
const KEEP = 7.5 * 36e5, PER_MINUTE = 50, MAX = 2000;   // Leetify allows 8 hours and 60 calls a minute
const UUID = /^[0-9a-f]{8}(-[0-9a-f]{4}){3}-[0-9a-f]{12}$/;

const num = (v: unknown) => typeof v === "number" && Number.isFinite(v) ? v : null;
const RATING = ["positioning", "opening", "clutch", "ct_leetify", "t_leetify"];
const STATS = ["accuracy_enemy_spotted", "accuracy_head", "counter_strafing_good_shots_ratio", "ct_opening_aggression_success_rate", "ct_opening_duel_success_percentage",
  "flashbang_hit_foe_avg_duration", "flashbang_hit_foe_per_flashbang", "flashbang_hit_friend_per_flashbang", "flashbang_leading_to_kill", "flashbang_thrown", "he_foes_damage_avg", "he_friends_damage_avg",
  "preaim", "reaction_time_ms", "spray_accuracy", "t_opening_aggression_success_rate", "t_opening_duel_success_percentage", "traded_deaths_success_percentage", "trade_kill_opportunities_per_round",
  "trade_kills_success_percentage", "utility_on_death_avg"];
const MATCHES = 10;
// what the card shows, as Leetify gives it; null when the player has hidden the profile or there is nothing to show
export function pick(d: any, steam: string) {
  if (!d || (d.privacy_mode && d.privacy_mode !== "public")) return null;
  const k = d.ranks || {}, some = (o: any, ks: string[]) => Object.fromEntries(ks.map(x => [x, num((o || {})[x])]).filter(x => x[1] != null));
  const main = {rating: num(k.leetify), aim: num((d.rating || {}).aim), utility: num((d.rating || {}).utility)}, r = some(d.rating, RATING), s = some(d.stats, STATS);
  if (Object.values(main).every(v => v == null) && !Object.keys(r).length && !Object.keys(s).length) return null;
  const matches = (Array.isArray(d.recent_matches) ? d.recent_matches : []).slice(0, MATCHES).map((m: any) => ({at: String(m.finished_at || "").slice(0, 10), map: String(m.map_name || ""), from: String(m.data_source || ""),
    outcome: String(m.outcome || ""), score: Array.isArray(m.score) ? m.score.map(num) : null, rating: num(m.leetify_rating)}));
  return {...main, steam, r, s, winrate: num(d.winrate), matches: num(d.total_matches), premier: num(k.premier), recent: matches};
}

type Env = {get: (k: string) => string | undefined, fetch: typeof fetch, now: () => number};
export function make(env: Env) {
  const kept = new Map<string, {at: number, v: unknown}>(), open = new Map<string, Promise<unknown>>();
  let listed: Set<string> | null = null, listedAt = 0, calls: number[] = [];

  // only players on the site, so this can't be used as a free way into Leetify, and anyone taken off the site is gone here too
  async function onSite(p: string) {
    if (!listed || env.now() - listedAt > 36e5) {
      const r = await env.fetch(SITE + "radar.json"); if (!r.ok) throw new Error("site " + r.status);
      listed = new Set((await r.json()).rows.map((a: any[]) => a[9]).filter(Boolean)); listedAt = env.now();
    }
    return listed.has(p);
  }
  async function ask(p: string) {
    const f = await env.fetch("https://open.faceit.com/data/v4/players/" + p, {headers: {Authorization: "Bearer " + env.get("FACEIT_API_KEY")}});
    if (f.status === 404) return null;
    if (!f.ok) throw new Error("faceit " + f.status);
    const j = await f.json(), steam = String(j.steam_id_64 || (j.games && j.games.cs2 && j.games.cs2.game_player_id) || "");
    if (!/^\d{17}$/.test(steam)) return null;
    const l = await env.fetch("https://api-public.cs-prod.leetify.com/v3/profile?steam64_id=" + steam, {headers: {_leetify_key: env.get("LEETIFY_API_KEY")!}});
    if (l.status === 404) return null;   // not registered on Leetify
    if (!l.ok) throw new Error("leetify " + l.status);
    return pick(await l.json(), steam);
  }
  return async (q: Request): Promise<Response> => {
    const out = (status: number, body: unknown, age = 0) => new Response(JSON.stringify(body), {status, headers: {"content-type": "application/json", "access-control-allow-origin": ORIGIN,
      "cache-control": age > 0 ? "private, max-age=" + Math.floor(age / 1000) : "no-store"}});
    if (q.method !== "GET") return out(405, {error: "GET only"});
    const p = new URL(q.url).searchParams.get("p") || "";
    if (!UUID.test(p)) return out(400, {error: "unknown player"});
    if (!env.get("LEETIFY_API_KEY") || !env.get("FACEIT_API_KEY")) return out(503, {error: "not set up"});
    try {
      const t = env.now();
      for (const [k, e] of kept) if (t - e.at >= KEEP) kept.delete(k);   // expired answers are deleted, not only ignored
      if (!await onSite(p)) { kept.delete(p); return out(404, {error: "unknown player"}); }
      const e = kept.get(p); if (e) return out(200, {leetify: e.v}, KEEP - (t - e.at));
      if (!open.has(p)) {
        calls = calls.filter(c => t - c < 6e4); if (calls.length >= PER_MINUTE) return out(429, {error: "busy, try again in a minute"});
        calls.push(t); open.set(p, ask(p).finally(() => open.delete(p)));
      }
      const v = await open.get(p);
      if (kept.size >= MAX) kept.delete(kept.keys().next().value!);
      kept.set(p, {at: t, v}); return out(200, {leetify: v}, KEEP - (env.now() - t));
    } catch (e) {
      console.error(String((e as Error).message)); return out(502, {error: "Leetify can't be reached right now"});
    }
  };
}
const G = globalThis as any;
if (G.Deno) G.Deno.serve(make({get: (k: string) => G.Deno.env.get(k), fetch: (...a: Parameters<typeof fetch>) => fetch(...a), now: () => Date.now()}));
