#!/usr/bin/env python3
"""The before and after of FACEIT's matchmaking, on a made-up FACEIT."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
import lobby_check as L

fails = 0


def ok(name, got, want):
    global fails
    fails += got != want
    print(("ok    " if got == want else "FAIL  ") + name + ("" if got == want else f"  got {got}, want {want}"))


L.SINCE, L.UNTIL, L.SPLITS, L.MIN_N, L.WHO = "2026-12-20", "2026-12-30", ["2026-12-29T00"], 5, set()   # whatever the run itself asks for
row = lambda nick, pid, elo, how, kind="pool", old=0, last="2026-12-29": [nick, "se", 20, kind, 0, "", "", "", "", pid, nick, elo, 10] + [None] * 7 + [last, None, "", how, [], [], [], old]
R = [row("a", "A", 4000, "liquipedia"), row("b", "B", 4500, "name"), row("c", "C", 4400, "hand", "none"), row("d", "D", 5000, "hand", old=1), row("e", "E", 4100, "steam"), row("f", "F", 4200, "hand", last="2026-12-01")]
ok("confirmed pros with this season's Elo, best first", list(L.who(R, 5).values()), ["e", "a"])
L.WHO = {"a"}
ok("only the ones asked for", list(L.who(R, 5).values()), ["a"])
L.WHO = set()
ok("time in milliseconds", L.when("1798500000000"), 1798500000.0)
ok("time as text", L.when("2026-12-29T00:00:00Z"), L.at("2026-12-29T01"))


class Client:
    calls = 0

    def get(self, path, params=None):
        self.calls += 1
        k = path.split("/")
        if k[1] == "matches":
            new = k[2].startswith("new")
            r = lambda x, v: {"stats": {"rating": v}, "roster": [{"player_id": x + str(i)} for i in range(5)]}
            return {"competition_type": "hub" if "hub" in k[2] else "matchmaking", "competition_name": "Q",
                    "teams": {"faction1": {"stats": {"rating": 3300}, "roster": [{"player_id": "A"}] + [{"player_id": f"x{i}"} for i in range(4)]},
                              "faction2": r("hi" if new else "lo", 3600 if new else 3000)}}
        if path.endswith("/stats"):
            s = lambda mid, day, res: {"stats": {"Match Id": mid, "Match Finished At": int(L.at(day) * 1000), "Result": res, "Kills": "20", "Deaths": "10", "ADR": "90", "Rounds": "17" if res == "0" else "26"}}
            return {"items": [s(f"new{i}", "2026-12-29T10", "1") for i in range(6)] + [s(f"old{i}", "2026-12-27T10", "0") for i in range(5)]
                    + [s("hub", "2026-12-27T10", "1"), s("early", "2026-12-01T10", "1"), s("late", "2026-12-30T10", "1")]}
        return {"player_id": k[2], "games": {"cs2": {"faceit_elo": {"A": 4000, "h": 3500, "l": 2700, "x": 3200}[k[2][0]]}}}


c = Client()
played, matches = L.read(c, {"A": "a"})
rows = L.table(played, matches, L.lobby_elos(c, matches))
rep = L.report(rows, {"A": "a"})
ok("only matchmaking, only in the period", len(rows), 11)
ok("at most so many matches of each", len(L.read(c, {"A": "a"}, 4)[0]), 4)
b, a = rep["splits"]["2026-12-29T00"]["players"]["a"]
ok("before", (b["n"], b["opp"], b["low"], b["gap"], b["win"], b["kd"]), (5, 3000, 2700, 1300, 0, 2.0))
ok("after", (a["n"], a["opp"], a["low"], a["gap"], a["win"]), (6, 3600, 3200, 800, 100))
ok("one-sided matches and overtime", (b["stomp"], b["long"], a["stomp"], a["long"]), (100, 0, 0, 100))
ok("per day", [x["n"] for x in rep["days"].values()], [5, 6])
L.MIN_N = 6
ok("too few matches on one side aren't shown", L.report(rows, {"A": "a"})["splits"]["2026-12-29T00"]["players"], {})
E = [row(str(i), f"r{i}", 3000, "none", "none") for i in range(40)]
for x in E:
    x[13] = "EU"
ok("the second group: the same players every time", (L.rest(E + R, 30) == L.rest(E + R, 30), len(L.rest(E + R, 30)), "A" in L.rest(E + R, 40)), (True, 30, False))


class Long:
    asked = 0

    def get(self, path, params=None):
        self.asked += 1
        return {"items": [{"stats": {"Match Finished At": L.at("2026-12-25" if params["offset"] < 200 else "2026-12-10") * 1000}}] * 100}


lc = Long()
ok("more than a hundred matches: goes on until the start", (len(L.history(lc, "A")), lc.asked), (300, 3))
sys.exit(1 if fails else 0)
