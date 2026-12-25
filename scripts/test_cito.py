"""A trial (25 Dec 2026): how many tier 3 players does Cito's free plan know, and how full are their numbers?
50 players, 2 calls each (the plan allows 500 a month, 10 a minute). Prints totals only, saves nothing."""
import collections, gzip, json, os, random, sys, time, urllib.error, urllib.parse, urllib.request
from datetime import datetime, timezone, timedelta
KEY = os.environ.get("CITO_API_KEY", "").strip()
if not KEY: print("No CITO_API_KEY secret yet, so the Cito test is skipped."); sys.exit()
WAIT = float(os.environ.get("CITO_WAIT", "6.6")); random.seed(25)
errors = collections.Counter(); calls = 0
def get(path, **q):
    global calls
    calls += 1; time.sleep(WAIT)
    req = urllib.request.Request("https://api.citoapi.com/api/v1/cs2" + path + ("?" + urllib.parse.urlencode(q) if q else ""), headers={"x-api-key": KEY, "Accept": "application/json", "User-Agent": "Playerpool/0.2"})
    try:
        with urllib.request.urlopen(req, timeout=40) as r: return json.load(r)
    except urllib.error.HTTPError as e:
        errors[e.code] += 1
        if e.code in (401, 402, 403, 429): print(f"Cito said {e.code} after {calls} calls, stopping"); report(); sys.exit()
    except (urllib.error.URLError, TimeoutError): errors["network"] += 1
D, X = (json.load(open(f"map/{n}.json")) for n in ("data", "extra"))
V = json.load(gzip.open("data/valve/vrs.json.gz"))
NOW = datetime.now(timezone.utc); half = (NOW - timedelta(days=180)).date().isoformat(); month = (NOW - timedelta(days=29)).date().isoformat()
ranked = collections.defaultdict(list)
for m in V["matches"]:
    if m[0] >= half:
        for p in m[4]: ranked[p].append(m[0])
nick = collections.Counter(n[0] for n in D["nodes"]); t3 = []
for n in D["nodes"]:
    rk = (X["p"].get(n[14]) or [None])[0]
    if nick[n[0]] == 1 and (not rk or rk > 100) and len(ranked[n[0]]) >= 5: t3.append((n[0], n[1]))
S = collections.Counter(); rows_n = []; filled = collections.Counter(); all_rows = 0; days = hit = 0
def report():
    print("calls", calls, "errors", dict(errors)); print(dict(S))
    r = sorted(rows_n)
    if r: print("maps in the last 30 days, per player found: middle", r[len(r)//2], "lowest", r[0], "highest", r[-1], "| none:", sum(v == 0 for v in r))
    print("map lines", all_rows, "with", {k: f"{100*v//max(1,all_rows)}%" for k, v in filled.items()})
    print(f"days with a Valve ranked match since {month} (Valve's data ends {max(m[0] for m in V['matches'])}): {days}, Cito has one within a day for {hit}")
print("to choose from", len(t3))
for name, cc in random.sample(t3, 50):
    S["asked"] += 1
    r = (get("/players/search", q=name) or {}).get("data") or []
    same = [p for p in r if str(p.get("nickname", "")).lower() == name.lower()]
    ok = [p for p in same if str(p.get("countryCode", "")).lower() == cc.lower()] or (same if len(same) == 1 else [])
    if not ok: S["same name but unclear who" if same else "not found"] += 1; continue
    S["found"] += 1; S["country agrees"] += str(ok[0].get("countryCode", "")).lower() == cc.lower()
    s = (get(f"/players/{ok[0]['id']}/stats", limit=100) or {}).get("data") or {}
    L = [x for x in s.get("rows") or [] if str(x.get("startsAt") or "")[:10] >= month]
    if not s.get("rows"): S["found but no map lines"] += 1
    rows_n.append(len(L)); all_rows += len(L)
    for x in L:
        for k in ("adr", "kast", "rating", "firstKills", "headshots"): filled[k] += x.get(k) is not None
    d0 = {datetime.fromisoformat(x["startsAt"][:10]).date() for x in L}
    for d in {d for d in ranked[name] if d >= month}:
        d = datetime.fromisoformat(d).date(); days += 1; hit += any(abs((d - y).days) <= 1 for y in d0)
report()
