"""A trial (25 Dec 2026, Tim: "yes try all of it"): can FACEIT tell league matches from pugs, and how much is there?
Reads about 110 players' last 180 days, prints totals only (the log is public): no names, no player's own figures. Saves nothing."""
import collections, gzip, json, os, random, statistics as st, sys, time
from datetime import datetime, timezone, timedelta
sys.path.insert(0, "scripts")
import fetch_faceit as F

random.seed(25)
C = F.Client(os.environ["FACEIT_API_KEY"].strip(), 4000)
D, R, X = (json.load(open(f"map/{n}.json")) for n in ("data", "radar", "extra"))
V = json.load(gzip.open("data/valve/vrs.json.gz"))
NOW = datetime.now(timezone.utc); SINCE = NOW - timedelta(days=180); S0 = int(SINCE.timestamp())
since = SINCE.date().isoformat()
ranked = collections.defaultdict(list)
for m in V["matches"]:
    if m[0] >= since:
        for p in m[4]: ranked[p].append(m[0])
nick = collections.Counter(n[0] for n in D["nodes"])
t3, top = [], []
for n in D["nodes"]:
    if nick[n[0]] > 1 or not n[22]: continue
    rk = (X["p"].get(n[14]) or [None])[0]
    if rk and rk <= 50 and len(ranked[n[0]]) >= 5: top.append((n[22][0], n[0]))
    elif (not rk or rk > 100) and len(ranked[n[0]]) >= 5: t3.append((n[22][0], n[0]))
tal = sorted((r for r in R["rows"] if r[3] not in ("pool", "lp") and r[11] and r[24]), key=lambda r: -r[11])[:3000]
tal = [(r[9], None) for r in tal]
print("to choose from: tier 3", len(t3), "top 50", len(top), "talents", len(tal))
G = {"tier3": random.sample(t3, 45), "talent": random.sample(tal, 45), "top50": random.sample(top, 20)}

def stream(t):
    t = (t or "").lower()
    return "pug" if t == "matchmaking" else "hub" if t == "hub" else "league" if t in ("championship", "tournament") else "other:" + t

P, types, names, keys, shape = [], collections.Counter(), collections.Counter(), set(), collections.Counter()
who = collections.defaultdict(set); ex = {"pug": [], "league": [], "hub": []}
for g, L in G.items():
    for pid, nk in L:
        H = {}
        for off in range(0, 1000, 100):
            r = C.get(f"/players/{pid}/history", {"game": "cs2", "from": S0, "to": int(NOW.timestamp()), "offset": off, "limit": 100})
            it = (r or {}).get("items") or []
            for m in it:
                H[m["match_id"]] = (stream(m.get("competition_type")), m.get("competition_name") or "", m.get("finished_at") or 0, m.get("game_mode") or "", m.get("organizer_id") or "")
            if len(it) < 100: break
        rows, to = {}, int(NOW.timestamp() * 1000)
        for _ in range(12):
            r = C.get(f"/players/{pid}/games/cs2/stats", {"offset": 0, "limit": 100, "from": S0 * 1000, "to": to})
            it = (r or {}).get("items") or []
            low = to
            for i in it:
                s = i.get("stats") or {}; keys |= set(s)
                f = F.num(s.get("Match Finished At")) or 0
                low = min(low, f or low)
                if "5v5" in str(s.get("Game Mode") or "5v5").lower() and F.num(s.get("Rounds")):
                    rows[(s.get("Match Id"), s.get("Match Round"), s.get("Map"))] = s
            if len(it) < 100 or low >= to: break
            to = low - 1
        for mid, h in H.items():
            types[h[0]] += 1
            if h[0] != "pug": names[h[1]] += 1; who[h[1]].add(pid)
            if h[0] in ex and len(ex[h[0]]) < 400 and h[2] > time.time() - 14 * 86400: ex[h[0]].append(mid)
        M = []
        for (mid, *_), s in rows.items():
            h = H.get(mid); shape["stats in history" if h else "stats not in history"] += 1
            if h: M.append((F.num(s.get("Match Finished At")) or 0, h[0], F.num(s.get("ADR")), F.num(s.get("Kills")) or 0, F.num(s.get("Deaths")) or 0, F.num(s["Rounds"]), str(s.get("Result")) == "1", h[1]))
        shape["matches without stats"] += len(set(H) - {k[0] for k in rows})
        M.sort(reverse=True)
        days = {datetime.fromtimestamp(m[0] / 1000 if m[0] > 1e11 else m[0], timezone.utc).date().isoformat() for m in M if m[1] == "league"}
        P.append({"g": g, "M": M, "rk": len(ranked[nk]) if nk else None, "ld": len(days), "both": len(days & set(ranked[nk])) if nk else 0})
print("calls", C.calls, "errors", dict(C.errors)); print("types", dict(types)); print("shape", dict(shape)); print("stat keys", sorted(keys))
print("not pugs, 3+ players:")
for n in sorted((n for n in names if len(who[n]) >= 3), key=lambda n: -names[n])[:60]: print(f"   {names[n]:4} matches {len(who[n]):3} players | {n}")
fam = collections.Counter()
for n, c in names.items(): fam[next((k for k in ("ESEA", "FPL", "ESL", "CCT", "Qualifier") if k.lower() in n.lower()), "other")] += c
print("families", dict(fam))

n_ = lambda p, s: sum(m[1] == s for m in p["M"])
def q(x): x = sorted(x); return [round(x[int(len(x) * k)], 1) for k in (.1, .25, .5, .75, .9)] if x else None
for g in G:
    A = [p for p in P if p["g"] == g]; print(f"\n== {g}: {len(A)} players, maps in 180 days")
    for s in ("pug", "hub", "league"):
        x = [n_(p, s) for p in A]; print(f"  {s}: 10/25/50/75/90% {q(x)}; players with 1+ {sum(v>=1 for v in x)}, 10+ {sum(v>=10 for v in x)}, 20+ {sum(v>=20 for v in x)}, 30+ {sum(v>=30 for v in x)}")
    l50 = [sum(m[1] == "league" for m in p["M"][:50]) for p in A if len(p["M"]) >= 20]
    print("  league maps inside the last 50:", q(l50), "players with 5+", sum(v >= 5 for v in l50), "of", len(l50))
    print("  not even 20 of pugs+hubs:", sum(n_(p, "pug") + n_(p, "hub") < 20 for p in A), "| of these with 20+ league:", sum(n_(p, "pug") + n_(p, "hub") < 20 <= n_(p, "league") for p in A))
    if g != "talent":
        print("  ranked matches:", q([p["rk"] for p in A]), "| under 20 ranked", sum(p["rk"] < 20 for p in A), ", of these 20+ league maps", sum(p["rk"] < 20 <= n_(p, "league") for p in A))
        print("  league days", sum(p["ld"] for p in A), "also a ranked match that day", sum(p["both"] for p in A))

def agg(ms):
    r = sum(m[5] for m in ms); return {"adr": sum((m[2] or 0) * m[5] for m in ms) / r, "kd": sum(m[3] for m in ms) / max(1, sum(m[4] for m in ms)), "kr": sum(m[3] for m in ms) / r, "wr": 100 * sum(m[6] for m in ms) / len(ms)}
def corr(a, b):
    try: return round(st.correlation(a, b, method="ranked"), 2) if len(a) > 5 else None
    except st.StatisticsError: return None
print("\n== same player, league against pugs (15+ maps of each)")
B = [p for p in P if n_(p, "league") >= 15 and n_(p, "pug") + n_(p, "hub") >= 15]
print("players", len(B), collections.Counter(p["g"] for p in B))
for k in ("adr", "kd", "kr", "wr"):
    a = [agg([m for m in p["M"] if m[1] == "league"])[k] for p in B]; b = [agg([m for m in p["M"] if m[1] in ("pug", "hub")])[k] for p in B]
    if B:
        d = [x - y for x, y in zip(a, b)]
        print(f"  {k}: league {st.median(a):.2f} pugs {st.median(b):.2f} | difference 10/25/50/75/90% {[round(v,2) for v in (sorted(d)[int(len(d)*z)] for z in (.1,.25,.5,.75,.9))]} | rank agreement {corr(a,b)}")
print("== halves (every other map), players with 30+ maps")
for s in (("league",), ("pug", "hub")):
    Z = [[m for m in p["M"] if m[1] in s][:60] for p in P]; Z = [z for z in Z if len(z) >= 30]
    print(" ", s, len(Z), {k: corr([agg(z[::2])[k] for z in Z], [agg(z[1::2])[k] for z in Z]) for k in ("adr", "kd", "wr")} if len(Z) > 5 else "")
print("== match details: rating there?")
for s, ids in ex.items():
    ids = random.sample(ids, min(40, len(ids))); c = collections.Counter(); rat = []
    for mid in ids:
        m = C.get(f"/matches/{mid}") or {}
        v = [F.num(((t or {}).get("stats") or {}).get("rating")) for t in (m.get("teams") or {}).values()]
        c["both ratings"] += len(v) == 2 and all(v); c["same type"] += stream(m.get("competition_type")) == s; c["calculate_elo"] += bool(m.get("calculate_elo")); rat += [x for x in v if x]
    print(f"  {s}: {len(ids)} matches {dict(c)} rating 10/25/50/75/90% {q(rat)}")
print("calls", C.calls)
