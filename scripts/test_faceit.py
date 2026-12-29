#!/usr/bin/env python3
"""Does the FACEIT fetch reach every talent, and spend its calls where they're due? Runs against a made-up FACEIT."""
import collections
import contextlib
import gzip
import io
import json
import re
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import faceit_season as S
import fetch_faceit as F
from build_extras import OPP_KEYS, SAMPLE_KEYS, elo_change, pack_detail, pack_opponents, pack_queue, pack_read, pack_samples, queue_for

ago = lambda n: date.fromordinal(date.today().toordinal() - n).isoformat()
S.SEASONS = [(ago(200), 1)]

fails = 0


def ok(name, cond, extra=""):
    global fails
    fails += not cond
    print(("ok    " if cond else "FAIL  ") + name + ("" if cond else f"  {extra}"))


tmp = Path(tempfile.mkdtemp())
F.LP_DIR, F.OUT_DIR, F.MAP_DATA = tmp / "lp", tmp / "faceit", tmp / "data.json"
F.LP_DIR.mkdir()
with gzip.open(F.LP_DIR / "player.json.gz", "wt") as fh:
    json.dump([{"pagename": "Pro", "type": "player", "status": "Active", "nationality": "Sweden", "region": "Europe", "birthdate": "2000-01-01",
                "links": {"faceitdb": "https://faceitdb.com/profile/00000000-0000-0000-0000-000000000999"}}], fh)
PRO = "00000000-0000-0000-0000-000000000999"
node = ["Pro", "se"] + [""] * 12 + ["Pro"] + [""] * 8
F.MAP_DATA.write_text(json.dumps({"nodes": [node]}))
F.REGION_TOP, F.DETAIL_TOP, F.DETAIL_N, F.OPP_CHECK = "EU:60", 10, 25, 8
T = [f"t{i:02d}" for i in range(40)]            # t00 has the highest Elo; every tenth one has stopped playing
IDLE = {p for p in T if int(p[1:]) % 10 == 9}
DAY = 86400
at = lambda pid: int(pid[1:]) if pid in T else 0   # the pro is as good as t00, and first in the ranking


class Api:
    """Answers like FACEIT. Counts what was asked."""
    def __init__(self, budget=None, bump=0, played=0, cap=None):
        if cap:
            self.max_requests = cap
        self.calls, self.budget, self.bump, self.errors, self.asked = 0, budget, bump, {}, collections.Counter()
        self.played, self.matches = played, []

    def ratings(self, n, i):      # (own team's, the opponents')
        return 2950 - 10 * n, 3150 if i % 2 == 0 else 2650

    def get(self, path, params=None):
        if self.budget is not None and self.calls >= self.budget:
            raise F.BudgetSpent()
        self.calls += 1
        a = path.strip("/").split("/")
        if a[0] == "rankings":
            self.asked["ranking"] += 1
            rows = [PRO] + T if params["offset"] == 0 else []
            return {"items": [{"player_id": p, "position": i + 1, "nickname": p, "country": "se", "faceit_elo": 3000 - 10 * i + self.bump, "game_skill_level": 10} for i, p in enumerate(rows)]}
        if a[0] == "matches" and len(a) == 2:      # the match itself: each team's rating
            self.asked["rating"] += 1
            pid, i = a[1].split(":")
            own, them = self.ratings(at(pid), int(i))
            return {"teams": {"faction1": {"roster": [{"player_id": "x"}], "stats": {"rating": them}}, "faction2": {"roster": [{"player_id": pid}], "stats": {"rating": own}}}}
        if a[0] == "matches":
            self.asked["match"] += 1
            self.matches.append(a[1])
            strong = int(a[1].split(":")[1]) % 2 == 0     # every other match is against a strong team, and lost
            st = {"Kills": "10" if strong else "20", "Deaths": "20", "ADR": "60.0" if strong else "100.0", "Result": "0" if strong else "1", "Double Kills": "2", "Triple Kills": "1", "Entry Count": "4", "Entry Wins": "2"}
            return {"rounds": [{"round_stats": {"Rounds": "20"}, "teams": [{"players": [{"player_id": a[1].split(":")[0], "player_stats": st}]}]}]}
        pid = a[1]
        if a[2:] == ["games", "cs2", "stats"]:
            self.asked["form"] += 1
            first = time.time() - (100 if pid in IDLE else 1) * DAY
            return {"items": [{"stats": {"Rounds": "20", "Result": str(i % 2), "ADR": str(100 - at(pid) + i % 5), "Kills": str(15 + i % 4), "Deaths": "14", "Headshots": "7",
                                         "Double Kills": str(1 + i % 3), "Map": "de_nuke", "Match Finished At": str(int((first - i * DAY / 2) * 1000)), "Match Id": f"{pid}:{i - self.played}"}} for i in range(40)]}
        if a[2:3] == ["stats"]:
            self.asked["lifetime " + ("pro" if pid == PRO else "talent")] += 1
            return {"lifetime": {"Matches": "900", "Average K/D Ratio": "1.2", "Win Rate %": "55"}}
        if a[2:3] == ["history"]:
            self.asked["history " + ("pro" if pid == PRO else "talent")] += 1
            return {"items": [{"finished_at": time.time()}]}
        self.asked["account"] += 1
        return {"player_id": pid, "nickname": pid, "country": "se", "games": {"cs2": {"faceit_elo": 3000 + self.bump - (0 if pid == PRO else 10 + 10 * at(pid)), "skill_level": 10, "region": "EU"}}, "activated_at": "2019-01-01"}


def run(**k):
    api = Api(**k)
    with contextlib.redirect_stdout(io.StringIO()):
        s = F.run_full(api)
    return api, s, F.load("form", {}), F.load("detail", {}), F.load("details", {})


def older(name, days, only=None):
    """Pretend that what was saved is this many days old."""
    d = F.load(name, {})
    for b in ([*d["regions"].values(), *d["countries"].values()] if name == "rankings" else [v for k, v in d.items() if not only or k in only]):
        if b.get("t"):
            b["t"] = date.fromordinal(date.today().toordinal() - days).isoformat()
    if d.get("flags") and name == "rankings":
        d["flags"] = date.fromordinal(date.today().toordinal() - days).isoformat()
    F.save(name, d)


# a short first night: it stops, keeps what it has, and goes on the next
a, s, form, det, life = run(budget=30)
ok("stops at its budget and keeps its progress", "budget" in s["stopped"] and 20 < len(form) < 40, (s["stopped"], len(form)))
before = set(form)
a, s, form, det, life = run()
ok("the next night goes on where it stopped", a.asked["form"] == 41 - len(before) and not s["stopped"], a.asked)
ok("a team's rating is taken for its Elo when it's near the players'", s["opponents"]["ok"] is True, s["opponents"])
ok("the opponents' Elo, once a match", a.asked["rating"] == a.asked["match"], a.asked)
ok("every talent has been looked at", set(form) == {PRO, *T}, {PRO, *T} - set(form))
ok("recent form only for those who play", {p for p in T if form[p]["n"]} == set(T) - IDLE, "")
ok("their last match is known without asking again", all(life[p]["last"] for p in T) and not a.asked["history talent"], a.asked)
ok("pros too, in the same queue (Tim, 23 Dec 2026)", form[PRO]["n"] == 30 and form[PRO]["samples"]["50"]["n"] == 40 and det[PRO]["maps"] == 25 and pack_opponents(det[PRO], S.season_start({}, date.today())), form.get(PRO))
ok("match details for the best recent form", set(det) == set([PRO] + [p for p in T if p not in IDLE][:9]) and all(d["maps"] == 25 and d["rounds"] == 500 and d["op"] == 20 and d["opw"] == 50 for d in det.values()), sorted(det))
vs = [dict(zip(OPP_KEYS, r)) for r in pack_opponents(det["t00"], S.season_start({}, date.today()))]
ok("stats split by the opponents' Elo", [v["from"] for v in vs] == [2600, 3100] and vs[0]["n"] == 25 and vs[1]["n"] == 13 and vs[1]["opp"] == 3150, vs)
ok("only the strong ones: their own figures", (vs[1]["wr"], vs[1]["adr"], vs[1]["kd"], vs[1]["kr"], vs[1]["mk"], vs[1]["opw"], vs[1]["adrl"]) == (0, 61, .5, .5, 15, 50, 61), vs[1])
ok("everyone: all of them together", (vs[0]["wr"], vs[0]["adr"], vs[0]["adrl"], vs[0]["opp"]) == (48, 61.9, 61, 2910), vs[0])
ok("bad games and best games too", (vs[0]["lo"], vs[0]["hi"]) == (60.4, 101.5) and 60 <= vs[1]["lo"] <= vs[1]["adr"] <= vs[1]["hi"] <= 62, (vs[0], vs[1]))
ok("consistency: no swing in the same match again and again, a lot between strong and weak", vs[1]["cv"] == 0 and vs[0]["cv"] > .2, (vs[0]["cv"], vs[1]["cv"]))
import random
random.seed(1)
pid, real = "r1", []
for _ in range(50):       # one made-up player: the figures must be those of the form step, from the same matches
    n, k, de, mk = random.randint(16, 30), random.randint(6, 30), random.randint(5, 24), random.randint(0, 8)
    real.append({"Rounds": n, "Kills": k, "Deaths": de, "Double Kills": mk, "ADR": round(random.gauss(85, 20), 1), "Result": random.randint(0, 1), "Match Finished At": ago(1) + "T10:00:00", "Match Id": "x"})
f = F.parse_form({"items": [{"stats": {"Game Mode": "5v5", **{k: str(v) for k, v in m.items()}}} for m in real]})
thirty, f = f, f["samples"]["50"]
sums = [F.match_sums({"rounds": [{"round_stats": {"Rounds": str(m["Rounds"])}, "teams": [{"players": [{"player_id": pid, "player_stats": {k: str(v) for k, v in m.items()}}]}]}]}, {pid})[pid] for m in real]
o = dict(zip(OPP_KEYS, pack_opponents({"c": [{"from": "s", "b": F.split_by_opponent([(3050, x) for x in sums[i:i + 10]])} for i in range(0, 50, 10)]}, "s")[0]))
ok("exactly the form step's figures", all(o[k] == f[k] for k in ("n", "wr", "kd", "kr", "mk", "avk")) and abs(o["cv"] - f["cv"]) < .002, (o, f))
ok("and ADR within a step", all(abs(o[k] - f[k]) <= 2 for k in ("adr", "lo", "hi", "adrl")), (o, f))
many = [{**m, "Match Id": str(i)} for i, m in enumerate(real + [{**m, "ADR": 10, "Kills": 1, "Result": 0} for m in real])]      # 50 good ones, then 50 bad ones before that
g = F.parse_form({"items": [{"stats": {"Game Mode": "5v5", **{k: str(v) for k, v in m.items()}}} for m in many]})
ok("the form figures are from the last 30, the ADR trend from 50 and Impact from 50", g["n"] == 30 and thirty["tr"] is not None and all(g[k] == thirty[k] for k in ("adr", "lo", "wr", "kd", "cv", "avk", "tr")) and g["ids"] == [str(i) for i in range(F.DETAIL_N)], (g, f))
ok("kills per match", f["avk"] == round(sum(m["Kills"] for m in real) / 50, 1), f["avk"])
few = lambda n: F.parse_form({"items": [{"stats": {"Game Mode": "5v5", **{k: str(v) for k, v in m.items()}}} for m in many[:n]]})
ok("the same from the last 20, 50 and 100 matches", all(all(g["samples"][str(n)][k] == few(n)[k] for k in ("wr", "adr", "avk", "kr", "kd", "mk", "cv")) for n in (20,)) and g["samples"]["20"]["n"] == 20 and all(g["samples"]["50"][k] == f[k] for k in f) and g["samples"]["100"]["n"] == 100 and g["samples"]["100"]["avk"] == round((sum(m["Kills"] for m in real) + 50) / 100, 1), g["samples"])
ok("someone with fewer matches has all of theirs", few(35)["samples"]["100"]["n"] == 35 and pack_samples(few(35))["100"][0] == 35)
ok("under 20 matches, and before they've been read: nothing", pack_samples(few(19)) == {} and pack_samples({k: v for k, v in thirty.items() if k != "samples"}) == {} and dict(zip(SAMPLE_KEYS, pack_samples(g)["50"]))["avk"] == g["samples"]["50"]["avk"])
ok("matches in 30 days still count them all", g["n30"] == 100, g["n30"])
ok("nothing from another season", pack_opponents(det["t00"], ago(-1)) == [])
ok("no match fetched twice", len(set(a.matches)) == len(a.matches) == 250, len(a.matches))
ok("lifetime stats for every talent", all(life[p].get("m") == 900 for p in T))

a, s, *_ = run()
ok("nothing to do the same day", a.calls == 0, a.asked)
old = F.load("form", {})
for x in old.values():
    x.pop("w", None)
F.save("form", old)
a, s, *_ = run()
ok("figures from another stretch of matches are redone at once, and nothing else", a.asked["form"] == 37 and a.calls == 37, a.asked)
old = F.load("form", {})
for x in old.values():
    x.pop("samples", None)
F.save("form", old)
a, s, *_ = run()
ok("and so are those without the other numbers of matches", a.asked["form"] == 37 and a.calls == 37, a.asked)

# the next night: form and pros' Elo again (Tim, 27 Dec 2026: daily), lifetime stats aren't due
for f in ("rankings", "players", "details", "form", "detail"):
    older(f, 1)
a, s, *_ = run()
ok("form every night, for those who play", a.asked["form"] == 37 and F.load("form", {})["t00"]["t"] == F.TODAY, a.asked)
ok("and pros' Elo", F.load("players", {})[PRO]["t"] == F.TODAY)
ok("but no lifetime stats, and no match twice", not a.asked["lifetime talent"] and not a.asked["lifetime pro"] and not a.asked["match"], a.asked)

# a week later: form and details again, the rest is left alone
for f in ("rankings", "players", "details", "form", "detail"):
    older(f, 7)
a, s, form, det, life = run(bump=50, played=4)
ok("a week later: recent form again for those who play", a.asked["form"] == 37, a.asked)
ok("and only the matches that are new", a.asked["match"] == 40 and all(":-" in m for m in a.matches), a.asked)
ok("added to the ones before", all(d["maps"] == 29 and d["op"] == 20 for d in det.values()), [d["maps"] for d in det.values()])
ok("but not talents' lifetime stats", not a.asked["lifetime talent"] and a.asked["lifetime pro"] == 1, a.asked)
ok("Elo is still this week's", F.load("players", {})["t00"]["elo"] == 3040, F.load("players", {})["t00"])
ok("and goes into the history", F.load("elo", {})["t00"][-1][1] == 3040)
for f in ("rankings", "players", "details", "form", "detail"):
    older(f, 30)
a, s, form, det, life = run(played=30)
ok("old matches fall away", all(25 <= d["maps"] < 35 for d in det.values()) and a.asked["match"] == 250, ([d["maps"] for d in det.values()], a.asked))
ok("a month later: everything", a.asked["lifetime talent"] == 40 and a.asked["form"] == 41, a.asked)

# FACEIT doesn't answer for two of them: they keep what they had and are asked again the next night
class Silent(Api):
    down, gone = ("t00", PRO), ()

    def get(self, path, params=None):
        a = path.strip("/").split("/")
        if a[0] == "players" and a[1] in self.gone and a[2:] == ["games", "cs2", "stats"]:
            self.calls += 1
            self.errors[404] = self.errors.get(404, 0) + 1
            return None
        if a[0] == "players" and a[1] in self.down and len(a) > 2:
            self.calls += 1
            self.errors[503] = self.errors.get(503, 0) + 1
            return None
        return super().get(path, params)


for f in ("form", "details"):
    older(f, 30)
was, Api, form0, life0 = Api, Silent, F.load("form", {}), F.load("details", {})
a, s, form, det, life = run(played=30)
ok("no answer: the figures stay as they were", all(form[p] == form0[p] and form[p]["n"] and life[p] == life0[p] and life[p]["m"] == 900 for p in Silent.down), (form["t00"], life["t00"], life[PRO]))
ok("the others get theirs, and the log says how many didn't", form["t01"]["t"] == life["t01"]["t"] == F.TODAY and s["done"]["no answer"] == 4, s["done"])
Silent.down = ()
a, s, form, det, life = run(played=30)
ok("asked again the next time, and only them", a.asked["form"] == 2 and all(form[p]["t"] == life[p]["t"] == F.TODAY for p in ("t00", PRO)), a.asked)
kept = F.load("form", {})
older("form", 30, only=["t02"])
Silent.gone = ("t02",)
a, s, form, det, life = run(played=30)
ok("FACEIT says there's nothing: that is an answer", form["t02"]["n"] == 0 and form["t02"]["t"] == F.TODAY, form["t02"])
F.save("form", kept)
Api = was

# figures from before the opponents' Elo was kept are redone, and nothing is counted twice
d = F.load("detail", {})
for c in d["t00"]["c"]:
    c.pop("b"); c.pop("from"); c["s"] = c["s"][:14]
F.save("detail", d)
was = d["t00"]["maps"]
a, s, form, det, life = run(played=30)
ids = [i for c in det["t00"]["c"] for i in c["ids"]]
ok("older sums are redone with the opponents' Elo", all("b" in c for c in det["t00"]["c"]) and len(ids) == len(set(ids)) == det["t00"]["maps"] == 25, (was, det["t00"]["maps"]))
ok("and only those", a.asked["match"] == 25 and not a.asked["form"], a.asked)


class NotElo(Api):
    def ratings(self, n, i):
        return 10, 10


# a rating that isn't an Elo: nothing is split, everything else goes on
F.save("detail", {})
was, Api = Api, NotElo
a, s, form, det, life = run(played=30)
Api = was
ok("a rating that isn't an Elo isn't used", s["opponents"]["ok"] is False and not any("b" in c for d in det.values() for c in d["c"]) and all(d["maps"] == 25 for d in det.values()), s["opponents"])
ok("and costs next to nothing", a.asked["rating"] <= 40, a.asked)
a, s, form, det, life = run(played=30)
ok("once it is, it fills in", s["opponents"]["ok"] and all("b" in c for d in det.values() for c in d["c"]) and all(d["maps"] == 25 for d in det.values()), s["opponents"])
ok("close to an Elo is an Elo", F.ratings_are_elo([(2900, 3000)] * 30) and not F.ratings_are_elo([(1500, 3000)] * 30) and not F.ratings_are_elo([(2900, 3000)] * 10 + [(None, 3000)] * 20))
# the best meet teams far below their own Elo, more so as the season goes on; the rest meet their own
gap = [(e - max(0, (e - 3200) * 0.6), e) for e in range(4600, 2200, -2)]
ok("the check looks at players from the whole list", len(F.spread(gap, 40)) == 40 and F.spread(gap, 40)[0] == gap[0] and F.spread(gap, 40)[-1][1] < 2300 and F.spread([1, 2], 40) == [1, 2])
ok("a big gap at the very top doesn't stop the opponents' Elo", not F.ratings_are_elo(gap[:40]) and F.ratings_are_elo(F.spread(gap, 40)))

# everyone gets ten matches before anyone gets twenty; figures from before this way of counting are replaced
F.save("detail", {"t00": {"maps": 10, "rounds": 200, "op": 1, "t": F.TODAY}})
a, s, form, det, life = run(budget=200)
ok("ten each first", sorted(d["maps"] for d in det.values()) == [10] * 10, [d["maps"] for d in det.values()])
a, s, form, det, life = run(budget=110)
ok("then the next ten, and stops in the middle", sorted(d["maps"] for d in det.values()) == [10] * 5 + [20] * 5, [d["maps"] for d in det.values()])

# the highest Elo first, whatever their ADR; ten more wait behind the first ten of those a bit further down
class Weak(Api):          # the lower the Elo, the higher the ADR, as when you meet weaker opponents
    none = ()             # matches FACEIT gives no team Elo for

    def get(self, path, params=None):
        r = super().get(path, params)
        a = path.strip("/").split("/")
        if a[0] == "players" and a[2:] == ["games", "cs2", "stats"]:
            for it in r["items"]:
                it["stats"]["ADR"] = str(50 + at(a[1]))
        if a[0] == "matches" and len(a) == 2 and a[1] in self.none:
            r["teams"]["faction1"]["stats"] = {}
        return r


was, Api, F.DETAIL_TOP = Api, Weak, 100
F.save("form", {}); F.save("detail", {})
run(budget=60)                                       # the form figures, and a few details
F.save("detail", {})
a, s, form, det, life = run(budget=100)
got = sorted(det)
ok("highest Elo first, not highest ADR", got and got == [p for p in [PRO] + T if p not in IDLE][:len(got)] and form["t38"]["adr"] > form["t00"]["adr"], got)
F.save("detail", {})
F.NEXT_TEN, F.FULL_TOP = 3, 0
a, s, form, det, life = run(budget=150)
ok("the best get more, and the next ones aren't left out", [det[p]["maps"] for p in sorted(det)] == sorted((d["maps"] for d in det.values()), reverse=True) and det[PRO]["maps"] == 20 and det["t02"]["maps"] == 10, {p: d["maps"] for p, d in det.items()})
# the FULL_TOP with the highest Elo get all their matches before anyone else gets a first ten (Tim, 23 Dec 2026: "I think we need more data")
F.save("detail", {})
F.NEXT_TEN, F.FULL_TOP = 3000, 3
a, s, form, det, life = run(budget=11 * 20 + 10)
maps = {p: d["maps"] for p, d in sorted(det.items())}
ok("the very best get all of theirs first, then ten each for the others", [maps.get(p) for p in (PRO, "t00", "t01")] == [25] * 3 and len(maps) > 4 and set(list(maps.values())[3:]) == {10}, maps)
F.save("detail", {})
a, s, form, det, life = run(budget=120)
maps = {p: d["maps"] for p, d in sorted(det.items())}
ok("ten each among the best too, before twenty", set(maps) == {PRO, "t00", "t01"} and max(maps.values()) - min(maps.values()) <= 10, maps)
# the calls kept for lifetime stats go to more matches when those don't need them
F.save("detail", {})
F.FULL_TOP, reserve = 1000, F.RESERVE
F.RESERVE = 300
a, s, form, det, life = run(cap=400)
ok("no calls left lying: what lifetime stats don't need goes to more matches", 340 <= a.calls <= 400 and s["stopped"] == "" and all(len(set(i for c in d["c"] for i in c["ids"])) in (10, 20, 25) for d in det.values()), (a.calls, s["stopped"]))
F.RESERVE = reserve
F.DETAIL_TOP = 10
F.save("detail", {})
Weak.none = {"t05:3"}                                # one of the ten doesn't say how strong the opponents were
a, s, form, det, life = run(budget=11 * 20 + 10)
ok("one unknown opponent: ten more at once, so there's something to show", det["t05"]["maps"] == 20 and all(d["maps"] == 10 for p, d in det.items() if p != "t05") and all(pack_opponents(d, S.season_start({}, date.today())) for d in det.values()), {p: d["maps"] for p, d in det.items()})
Api = was

# someone new comes before those who have had figures
older("form", 7)
d = F.load("form", {}); del d["t38"]; F.save("form", d)
a, s, form, *_ = run(budget=1)
ok("never looked at comes first", form.get("t38", {}).get("t") == F.TODAY)

# ---- a new season: whose Elo is from the last one, and everyone's place (20 Dec 2026: tired73 had 5,653 and no rank, Europe's #1 4,424)
S.SEASONS = [(ago(200), 1), (ago(11), 2)]
START = ago(11)
uid = lambda n: f"00000000-0000-0000-0000-{n:012d}"
NEW, OLD, FEW, LOW = uid(1), uid(2), uid(3), uid(4)   # ranked far down / last season's Elo / six matches so far, with a place / never plays
top, rest = [f"a{i:03d}" for i in range(100)], [f"b{i:02d}" for i in range(40)]
for f in F.OUT_DIR.glob("*"):
    f.unlink()
with gzip.open(F.LP_DIR / "player.json.gz", "wt") as fh:
    json.dump([{"pagename": p, "type": "player", "status": "Active", "nationality": "Sweden", "region": "Europe", "birthdate": "1995-01-01",
                "links": {"faceitdb": "https://faceitdb.com/profile/" + p}} for p in (NEW, OLD, FEW, LOW)], fh)
F.MAP_DATA.write_text(json.dumps({"nodes": [[p, "se"] + [""] * 12 + [p] + [""] * 8 for p in (NEW, OLD, FEW, LOW)]}))
F.REGION_TOP = "EU:100"


class Season(Api):
    """100 in the region's list, 100 in the country's (40 of them below the region's), and the four pros in neither."""
    broken = False        # the lookup gives nothing for anyone
    placed = False        # OLD has finished the placement matches
    elos = {NEW: 2700, OLD: 5653, FEW: 2900, LOW: 2600}
    place = {NEW: 5000, FEW: 3500}

    def get(self, path, params=None):
        a = path.strip("/").split("/")
        row = lambda p, i: {"player_id": p, "position": i + 1, "nickname": p, "country": "se", "faceit_elo": 4400 - 10 * i, "game_skill_level": 10}
        if a[0] == "rankings" and "players" in a:
            self.calls += 1
            self.asked["place"] += 1
            p = a[-1]
            at = 101 + rest.index(p) if p in rest else self.place.get(p)
            if self.broken or not at:
                self.errors[404] = self.errors.get(404, 0) + 1
                return None
            return {"position": at, "items": [{"player_id": "x", "position": at - 1}, {"player_id": p, "position": at, **({"faceit_elo": self.elos[p]} if p in self.elos else {})}]}
        if a[0] == "rankings":
            self.calls += 1
            rows = ([OLD] if self.placed else []) + top + rest
            rows = [row(p, i) for i, p in enumerate(rows)]
            return {"items": (rows[60:] if params.get("country") else rows)[:100] if params["offset"] == 0 else []}
        if a[0] == "players" and a[1] in self.elos:
            self.calls += 1
            if a[2:] == ["history"]:
                return {"items": [{"finished_at": time.time()}] * ({NEW: 20, FEW: 6}.get(a[1], 0))}
            if len(a) == 2:
                return {"player_id": a[1], "nickname": a[1], "country": "se", "games": {"cs2": {"faceit_elo": self.elos[a[1]], "skill_level": 10, "region": "EU"}}}
            return {"lifetime": {}}
        self.calls += 1
        return {"items": []}


def season(**k):
    api = Season()
    for n, v in k.items():
        setattr(api, n, v)
    with contextlib.redirect_stdout(io.StringIO()):
        F.run_full(api)
    R, P, K = F.load("rankings", {}), F.load("players", {}), F.load("ranks", {})
    st = S.season_start(R, date.today())
    li = S.listed(R, st)
    return api, K, lambda p: S.elo_is_old(p, (P.get(p) or {}).get("elo"), "EU", (P.get(p) or {}).get("t") or "", R, K, st, li)


F.save("elo", {OLD: [[ago(30), 5408], [ago(11), 5653], [ago(4), 5653]], "a000": [[ago(30), 5100], [ago(4), 4300]]})
a, K, old = season(broken=True)
ok("a lookup that gives nothing for ranked players isn't believed", not K, K)
ok("an Elo that would top the ranking is still seen as old without it", old(OLD) is True and old(NEW) is None and old("a000") is False, (old(OLD), old(NEW)))
a, K, old = season()
ok("everyone outside the list gets a place", all(K[p]["pos"] == 101 + i for i, p in enumerate(rest)) and K[NEW]["pos"] == 5000, K)
ok("no place: last season's Elo", K[OLD]["pos"] is None and old(OLD) is True and old(LOW) is True)
ok("a place with fewer than ten matches this season isn't one", K[FEW]["pos"] is None and old(FEW) is True, K[FEW])
ok("and the ones with a place have this season's", old(NEW) is False and old("b39") is False)
E = F.load("elo", {})
ok("last season's number read this season leaves the history", E[OLD] == [[ago(30), 5408], [ago(11), 5653]], E[OLD])
ok("no climb across the reset", elo_change(E["a000"], date.today(), start=START) is None and elo_change([[ago(30), 5100], [ago(0), 4400]], date.today()) == -700)
a, *_ = season()
ok("not asked again the same day", a.asked["place"] == 0, a.asked)
older("rankings", 1)
a, K, old = season(placed=True)
ok("placement matches done: current the next night", old(OLD) is False and OLD not in K)
d = F.load("ranks", {})
for p in d:
    d[p]["t"] = ago(3)
F.save("ranks", d)
a, K, old = season(placed=True)
ok("those without a place are asked again sooner", {p for p in K if K[p]["t"] == F.TODAY} >= {FEW, LOW} and K[NEW]["t"] == ago(3), K)

# the next season, if nobody adds it to the list: the top of the ranking falls
R = {"top": {"t": ago(1), "elo": 5100}}
fell = [[i + 1, str(i), "", "", 4400 - 5 * i, 10] for i in range(100)]
ok("a reset shows in the ranking", S.find_reset(R, fell, ago(0)) and S.season_start(R, date.today()) == ago(1), R)
ok("a normal night doesn't", not S.find_reset(R, fell, ago(0)) and not S.find_reset(R, fell[:5], ago(0)))

# the history: one reading a week, and always the newest
F.save("elo", {"a001": [[ago(9), 1], [ago(3), 2], [ago(1), 3]]})
older("rankings", 1)
season()
ok("a reading a night doesn't fill the history", [h[0] for h in F.load("elo", {})["a001"]] == [ago(9), ago(3), ago(0)], F.load("elo", {})["a001"])

# how deep each country is read: as many as it has at the Elo of one place in the region (23 Dec 2026)
F.OUT_DIR = tmp / "countries"
F.COUNTRY_TO, F.REGION_TOP = "EU:1000", "EU:100"
F.MAP_DATA.write_text(json.dumps({"nodes": [[f"P{cc}", cc] + [""] * 12 + [f"P{cc}"] + [""] * 8 for cc in ("ru", "se", "iq")]}))


class Countries(Api):
    """1,500 in Europe, an Elo point apart: ru has 1,200 and se 280 spread evenly, and iq the last 20."""
    down = False
    everyone = [(f"{'iq' if i >= 1480 else 'se' if i % 5 == 0 else 'ru'}{i}", 4000 - i) for i in range(1500)]

    def get(self, path, params=None):
        self.calls += 1
        if "/players/" in path and "/rankings/" in path:
            i = next(i for i, x in enumerate(self.everyone) if x[0] == path.split("/")[-1])
            return {"position": i + 1, "items": []}
        if "/rankings/" not in path:
            return {"items": []}
        if params["offset"] == 990 and self.down:
            self.errors[503] = self.errors.get(503, 0) + 1
            return None
        cc = params.get("country")
        self.asked[cc or "region"] += 1
        rows = [x for x in self.everyone if not cc or x[0].startswith(cc)]
        at = params["offset"]
        return {"items": [{"player_id": p, "position": at + i + 1, "nickname": p, "country": p[:2], "faceit_elo": e, "game_skill_level": 10} for i, (p, e) in enumerate(rows[at:at + params["limit"]])]}


def countries(down=False):
    api = Countries()
    api.down = down
    with contextlib.redirect_stdout(io.StringIO()):
        F.run_full(api)
    return api, {cc: len(b["items"]) for cc, b in F.load("rankings", {})["countries"].items() if "/" not in cc}


a, n = countries()
ok("a big country stops at the most, a middling one at the bar, a small one keeps its best ten", n == {"ru": 500, "se": 200, "iq": 10}, n)
ok("and no more pages than that takes", (a.asked["ru"], a.asked["se"], a.asked["iq"]) == (5, 3, 1), a.asked)
older("rankings", 1)
a, n = countries(down=True)
ok("no answer about the bar: from the places we know", n["ru"] == 500 and 190 <= n["se"] <= 210 and n["iq"] == 10, n)
for _ in range(8):        # and it doesn't creep when it stays that way
    older("rankings", 1)
    a, n = countries(down=True)
ok("the same after more nights like that", 190 <= n["se"] <= 210, n)
F.COUNTRY_TO = "EU:5000"
older("rankings", 1)
a, n = countries()
ok("a ranking that doesn't go that far yet: 100 from each", n == {"ru": 100, "se": 100, "iq": 20} and a.asked["ru"] == 1, (n, a.asked))

# someone in Europe with a flag nobody on the map has, or whose country is read in another region (26 Dec 2026)
F.OUT_DIR = tmp / "flags"
F.COUNTRY_TO, F.REGION_TOP = "EU:1000,SEA:1000", "EU:100"


class Flags(Countries):
    """The same Europe, but the players at 700 and 1,400 have Japan's flag and the one at 800 Mongolia's; Asia has its own."""
    everyone = [(f"{'jp' if i in (700, 1400) else 'mn' if i == 800 else p[:2]}{i}", e) for i, (p, e) in enumerate(Countries.everyone)]
    asia = [(f"mn9{i:03d}", 3500 - i) for i in range(30)]

    def get(self, path, params=None):
        if "/regions/SEA" in path and "/players/" not in path:
            here = Flags()
            here.everyone = self.asia
            return Countries.get(here, path.replace("SEA", "EU"), params)
        if "/rankings/" in path and "/players/mn9" in path:
            return {"position": int(path[-3:]) + 1, "items": []}
        return super().get(path, params)


def flags(down=False):
    api = Flags()
    api.down = down
    with contextlib.redirect_stdout(io.StringIO()):
        F.run_full(api)
    return api, {k: [it[1] for it in b["items"]] for k, b in F.load("rankings", {})["countries"].items()}


def on_map(*ccs):
    F.MAP_DATA.write_text(json.dumps({"nodes": [[f"P{cc}{i}", cc] + [""] * 12 + [f"P{cc}{i}"] + [""] * 8 for cc in ccs for i in range(3)]}))


with gzip.open(F.LP_DIR / "player.json.gz", "rt") as fh:
    lp_was = json.load(fh)
with gzip.open(F.LP_DIR / "player.json.gz", "wt") as fh:
    json.dump(lp_was + [{"pagename": f"Pmn{i}", "type": "player", "status": "Active", "nationality": "Mongolia", "region": "East Asia", "birthdate": "2000-01-01", "links": {}} for i in range(3)], fh)
on_map("ru", "mn")
a, n = flags()
ok("a flag nobody on the map has: those above the bar, and no best ten", n.get("jp/EU") == ["jp700"], n.get("jp/EU"))
ok("a country read in Asia is read in Europe too", len(n["mn"]) == 30 and n.get("mn/EU") == ["mn800"], (len(n["mn"]), n.get("mn/EU")))
ok("a country already read in Europe isn't read twice", "ru/EU" not in n and a.asked["ru"] == 5, a.asked)
ok("they get their figures like everyone else", "jp700" in F.load("form", {}) and "mn800" in F.load("form", {}))
on_map("ru", "mn", "jp")
older("rankings", 1)
a, n = flags()
ok("once someone on the map has the flag, it moves", "jp/EU" not in n and "jp700" in n["jp"], [k for k in n if k.startswith("jp")])
with gzip.open(F.LP_DIR / "player.json.gz", "wt") as fh:
    json.dump(lp_was, fh)

# pros without an account, found in their teammates' FACEIT teams; and when FACEIT refuses, the night goes on
F.OUT_DIR = tmp / "faceit-teams"
F.OUT_DIR.mkdir()
F.COUNTRY_TO, F.REGION_TOP = "EU:12000", "EU:60"
def pro(nick, team, pid=""):
    return [nick, "", "", "", "", "", "", "signed", team] + [""] * 5 + [nick, *[""] * 7, [pid, nick, 3000, 10, "name"] if pid else []]
F.MAP_DATA.write_text(json.dumps({"nodes": [pro("one", "Org", "t01"), pro("two", "Org", "t02"), pro("Lost.One", "Org"), pro("alone", "Small", "t03"), pro("noone", "Small")]}))


class Teams(Api):
    def get(self, path, params=None):
        if path.endswith("/teams"):
            self.asked["teams"] += 1
            if self.refuse:
                sys.exit("FACEIT refused the key (HTTP 403)")
            return {"items": [{"team_id": "T", "name": "Org", "game": "cs2", "members": [{"user_id": u, "nickname": n, "country": "se"} for u, n in (("t01", "one"), ("t02", "two"), ("t30", "lost_one"))]}]}
        return super().get(path, params)


for refuse in (True, False):
    a = Teams()
    a.refuse = refuse
    with contextlib.redirect_stdout(io.StringIO()):
        s = F.run_full(a)
    if refuse:
        ok("teams refused: the rest of the night goes on", s["gem_forms"] > 20 and not F.load("links", {}).get("Lost.One", {}).get("pid"), s)
    else:
        lk = F.load("links", {})
        ok("found in a teammate's team", (lk["Lost.One"]["pid"], lk["Lost.One"]["how"]) == ("t30", "team") and not lk.get("noone", {}).get("pid"), lk)
        ok("one call per teammate, and only where two have an account", a.asked["teams"] == 2, a.asked)

# the days shown on a profile: Impact is as new as the form when no match is missing, else from when matches were last added
fm, dt = {"n": 50, "t": ago(0), "ids": ["a", "b"]}, {"maps": 50, "t": ago(3), "c": [{"ids": ["a"]}, {"ids": ["b", "c"]}]}
ok("nothing missing: as new as the form", pack_read(fm, dt) == [ago(0), ago(0)], pack_read(fm, dt))
ok("matches missing: when some were last added", pack_read({**fm, "ids": ["d", "a"]}, dt) == [ago(0), ago(3)])
ok("no figures, no day", pack_read(fm, None) == [ago(0), ""] and pack_read(None, None) == [] and pack_read({"n": 3, "t": ago(0)}, None) == [])

# who queues together (29 Dec 2026): a and b win 15 of 24 on the same side, a and c meet by chance, a and d stopped long ago
def answer(ms):
    return {"items": [{"stats": {"Game Mode": "5v5", "Rounds": "20", "Result": str(int(w)), "ADR": str(adr), "Kills": str(k), "Deaths": "10", "Map": "de_nuke", "Match Id": mid,
                                 "Match Finished At": str(int((time.time() - day * DAY) * 1000))}} for mid, w, adr, k, day in ms]}
met = {}
for who, ms in {"a": [(f"m{i}", i < 15, 90 + i, 20, 1) for i in range(24)] + [(f"x{i}", i % 2, 60, 5, 2) for i in range(60)] + [(f"o{i}", 1, 80, 9, 50) for i in range(30)],
                "b": [(f"m{i}", i < 15, 70, 12, 1) for i in range(24)] + [(f"y{i}", 1, 200, 40, 1) for i in range(9)],
                "c": [(f"x{i}", i % 2 if i < 25 else not i % 2, 80, 15, 2) for i in range(60)], "d": [(f"o{i}", 1, 80, 9, 50) for i in range(30)]}.items():
    F.add_matches(met, who, F.matches_of(answer(ms)))
q = F.queue_pairs(met, {"a", "b", "c", "d"}, {})
ok("two who queue together, not those who meet by chance or stopped", set(q) == {"a b"}, q)
ok("with what each did in those matches only", (q["a b"]["n"], q["a b"]["w"], q["a b"]["a"], q["a b"]["b"]) == (24, 15, [101.5, 2.0], [70, 1.2]), q)
ok("on the site only when both are shown there", pack_queue(q, {"a", "b"}) == {"ids": ["a", "b"], "rows": [[0, 1, 24, 15, 101.5, 2.0, 70, 1.2]]} and not pack_queue(q, {"a"})["rows"], pack_queue(q, {"a", "b"}))
had = pack_queue(q, {"a", "b"})
ok("a build without a night's duos keeps the ones there", queue_for({}, {"a", "b", "c"}, had) == had and not queue_for({}, {"a"}, had)["rows"] and queue_for(q, {"a", "b"}, {"ids": [], "rows": []}) == had and queue_for({}, {"a"}, None) == {"ids": [], "rows": []})
ok("no match is kept", not re.search(r'"[mxyo]\d', json.dumps(q)))
ok("someone who asked to be left out isn't in any pair", not F.queue_pairs(met, {"a", "b"}, {"b z": {"n": 30, "t": ago(1)}}, {"b"}))
old = {"a c": {"n": 30, "t": ago(1)}, "a z": {"n": 30, "t": ago(3)}, "a y": {"n": 30, "t": ago(61)}}
ok("both read again: counted anew. One not read: kept for 60 days", set(F.queue_pairs(met, {"a", "b", "c", "d"}, old)) == {"a b", "a z"})
F.save("pairs", {"t00 t01": {"n": 30, "t": ago(1)}, "t00 zz": {"n": 30, "t": ago(1)}})
older("form", 2)
run()
F.save("pairs", {f"{a} {b}": {"n": 30, "t": ago(1)} for i, a in enumerate(T) for b in T[i + 1:]})
older("form", 2)
run(budget=30)
ok("also when the calls run out halfway: the pairs it got to", 0 < len(F.load("pairs", {})) < 780, len(F.load("pairs", {})))
F.save("pairs", {"t00 t01": {"n": 30, "t": ago(1)}, "t00 zz": {"n": 30, "t": ago(1)}})
older("form", 2)
run()
ok("a night's run does it", set(F.load("pairs", {})) == {"t00 zz"}, F.load("pairs", {}))

print(f"{fails} FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
