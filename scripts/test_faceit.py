#!/usr/bin/env python3
"""Does the FACEIT fetch reach every talent, and spend its calls where they're due? Runs against a made-up FACEIT."""
import collections
import contextlib
import gzip
import io
import json
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import fetch_faceit as F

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
F.REGION_TOP, F.DETAIL_TOP, F.DETAIL_N = "EU:60", 10, 25
T = [f"t{i:02d}" for i in range(40)]            # t00 has the highest Elo; every tenth one has stopped playing
IDLE = {p for p in T if int(p[1:]) % 10 == 9}
DAY = 86400


class Api:
    """Answers like FACEIT. Counts what was asked."""
    def __init__(self, budget=None, bump=0, played=0):
        self.calls, self.budget, self.bump, self.errors, self.asked = 0, budget, bump, {}, collections.Counter()
        self.played, self.matches = played, []

    def get(self, path, params=None):
        if self.budget is not None and self.calls >= self.budget:
            raise F.BudgetSpent()
        self.calls += 1
        a = path.strip("/").split("/")
        if a[0] == "rankings":
            self.asked["ranking"] += 1
            rows = [PRO] + T if params["offset"] == 0 else []
            return {"items": [{"player_id": p, "position": i + 1, "nickname": p, "country": "se", "faceit_elo": 3000 - 10 * i + self.bump, "game_skill_level": 10} for i, p in enumerate(rows)]}
        if a[0] == "matches":
            self.asked["match"] += 1
            self.matches.append(a[1])
            return {"rounds": [{"round_stats": {"Rounds": "20"}, "teams": [{"players": [{"player_id": a[1].split(":")[0], "player_stats": {"Kills": "20", "Entry Count": "4", "Entry Wins": "2"}}]}]}]}
        pid = a[1]
        if a[2:] == ["games", "cs2", "stats"]:
            self.asked["form"] += 1
            first = time.time() - (100 if pid in IDLE else 1) * DAY
            return {"items": [{"stats": {"Rounds": "20", "Result": str(i % 2), "ADR": str(100 - int(pid[1:]) + i % 5), "Kills": str(15 + i % 4), "Deaths": "14", "Headshots": "7",
                                         "Double Kills": str(1 + i % 3), "Map": "de_nuke", "Match Finished At": str(int((first - i * DAY / 2) * 1000)), "Match Id": f"{pid}:{i - self.played}"}} for i in range(40)]}
        if a[2:3] == ["stats"]:
            self.asked["lifetime " + ("pro" if pid == PRO else "talent")] += 1
            return {"lifetime": {"Matches": "900", "Average K/D Ratio": "1.2", "Win Rate %": "55"}}
        if a[2:3] == ["history"]:
            self.asked["history " + ("pro" if pid == PRO else "talent")] += 1
            return {"items": [{"finished_at": time.time()}]}
        self.asked["account"] += 1
        return {"player_id": pid, "nickname": pid, "country": "se", "games": {"cs2": {"faceit_elo": 2500, "skill_level": 10, "region": "EU"}}, "activated_at": "2019-01-01"}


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
    F.save(name, d)


# a short first night: it stops, keeps what it has, and goes on the next
a, s, form, det, life = run(budget=30)
ok("stops at its budget and keeps its progress", "budget" in s["stopped"] and 20 < len(form) < 40, (s["stopped"], len(form)))
before = set(form)
a, s, form, det, life = run()
ok("the next night goes on where it stopped", a.asked["form"] == 40 - len(before) and not s["stopped"], a.asked)
ok("every talent has been looked at", set(form) == set(T), set(T) - set(form))
ok("recent form only for those who play", {p for p in T if form[p]["n"]} == set(T) - IDLE, "")
ok("their last match is known without asking again", all(life[p]["last"] for p in T) and not a.asked["history talent"], a.asked)
ok("no one from the pro pool among the talents", PRO not in form)
ok("match details for the best recent form", set(det) == set([p for p in T if p not in IDLE][:10]) and all(d["maps"] == 25 and d["rounds"] == 500 and d["op"] == 20 and d["opw"] == 50 for d in det.values()), sorted(det))
ok("no match fetched twice", len(set(a.matches)) == len(a.matches) == 250, len(a.matches))
ok("lifetime stats for every talent", all(life[p].get("m") == 900 for p in T))

a, s, *_ = run()
ok("nothing to do the same day", a.calls == 0, a.asked)

# a week later: form and details again, the rest is left alone
for f in ("rankings", "players", "details", "form", "detail"):
    older(f, 7)
a, s, form, det, life = run(bump=50, played=4)
ok("a week later: recent form again for those who play", a.asked["form"] == 36, a.asked)
ok("and only the matches that are new", a.asked["match"] == 40 and all(":-" in m for m in a.matches), a.asked)
ok("added to the ones before", all(d["maps"] == 29 and d["op"] == 20 for d in det.values()), [d["maps"] for d in det.values()])
ok("but not talents' lifetime stats", not a.asked["lifetime talent"] and a.asked["lifetime pro"] == 1, a.asked)
ok("Elo is still this week's", F.load("players", {})["t00"]["elo"] == 3040, F.load("players", {})["t00"])
ok("and goes into the history", F.load("elo", {})["t00"][-1][1] == 3040)
for f in ("rankings", "players", "details", "form", "detail"):
    older(f, 30)
a, s, form, det, life = run(played=30)
ok("old matches fall away", all(25 <= d["maps"] < 35 for d in det.values()) and a.asked["match"] == 250, ([d["maps"] for d in det.values()], a.asked))
ok("a month later: everything", a.asked["lifetime talent"] == 40 and a.asked["form"] == 40, a.asked)

# everyone gets ten matches before anyone gets twenty; figures from before this way of counting are replaced
F.save("detail", {"t00": {"maps": 10, "rounds": 200, "op": 1, "t": F.TODAY}})
a, s, form, det, life = run(budget=100)
ok("ten each first", sorted(d["maps"] for d in det.values()) == [10] * 10, [d["maps"] for d in det.values()])
a, s, form, det, life = run(budget=55)
ok("then the next ten, and stops in the middle", sorted(d["maps"] for d in det.values()) == [10] * 5 + [20] * 5, [d["maps"] for d in det.values()])

# someone new comes before those who have had figures
older("form", 7)
d = F.load("form", {}); del d["t38"]; F.save("form", d)
a, s, form, *_ = run(budget=1)
ok("never looked at comes first", form.get("t38", {}).get("t") == F.TODAY)

print(f"{fails} FAILED" if fails else "all passed")
sys.exit(1 if fails else 0)
