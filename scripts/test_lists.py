"""Checks of the three player lists: python3 scripts/test_lists.py (part of it reads the real files in map/)"""
import json
import tempfile
from pathlib import Path

from build_lists import FIRST, PRO_ANY, PRO_MIN, PRO_RANK, ROOT, LOW_RANK, first_prospects, kin, matches_of, namesakes, same_people, same_team, strangers, together, valve_only, without

ran = 0


def check(name, got, want=True):
    global ran
    ran += 1
    assert got == want, f"{name}: got {got}, wanted {want}"


check("same team under a longer name", same_team("Vitality", "Team Vitality"))
check("short names have to be the same", same_team("33", "33 Gaming"), False)
check("countries that share teams", kin("ua") == kin("kz") and kin("no") != kin("fr"))

# nbl, an Argentine coach, and a Russian nbl on Enjoy (Tim, 26 Dec 2026)
nbl, sp = ["nbl", "ar"], [["Enjoy", "2026-02-09", "2026-11-21", 58], ["R2", "2025-02-26", "2025-10-25", 21]]
crew, land = [{"reyoz", "kurosa", "sh1geo"}, {"maaxg1", "tutehen"}], {"reyoz": "ru", "kurosa": "ru", "sh1geo": "ua", "maaxg1": "ar", "tutehen": "ar"}
check("another part of the world, and an account from there", strangers(nbl, sp, [["Isurus", "2017-04", "2018-12"]], crew, land, [("x", "ru"), ("y", "ar")]), ({0}, "x"))
check("no such account: a real move abroad", strangers(nbl, sp, [], crew, land, [("y", "ar")]), (set(), ""))
check("Liquipedia has him there", strangers(nbl, sp, [["Enjoy", "2026-01", ""]], crew, land, [("x", "ru")]), (set(), ""))
check("someone followed him from his other team", strangers(nbl, sp, [], [crew[0] | {"tutehen"}, crew[1]], {**land, "tutehen": "xx"}, [("x", "ru")]), (set(), ""))

# motya on Young TigeRES, and motya- with China's flag among the prospects
def node(nick, cc, team="", acc="", src="lp"):
    return [nick, cc, 0, 0, 0, "", "", "signed" if team else "free", team, ""] + [""] * 8 + [src, "", "", [], [acc] if acc else []]
def row(pid, nick, cc, region="EU"):
    return [nick, cc, None, "none", -1, "", "", "", "", pid, nick, 3000, 10, region]
PARTS = {"kz": 0, "cz": 0, "ru": 0, "us": 1}
who = lambda nodes, rows, league=None: same_people(nodes, rows, league or {}, lambda n: n[0], PARTS)
A = [node("motya", "kz", "Young TigeRES"), node("m1", "kz", "Young TigeRES", "a1"), node("m2", "kz", "Young TigeRES", "a2"), node("m3", "kz", "Young TigeRES", "a3")]
check("a flag that says nothing: joined, not confirmed", who(A, [row("x", "motya-", "cn")]), ({"x": ["motya", "name"]}, {}))
check("the same country: joined", who(A, [row("x", "motya-", "kz")]), ({"x": ["motya", "name"]}, {}))
check("a common nickname from another country is somebody else", who(A, [row("x", "motya-", "ru")]), ({}, {}))
check("another part of the world too", who([node("Kenny77", "us", "KODEX")], [row("x", "Kenny77", "cz")]), ({}, {}))
check("two accounts with the nickname: neither", who(A, [row("x", "motya-", "kz"), row("y", "motya_", "ru")]), ({}, {}))
check("someone who asked to be left out is never joined", same_people(A, [row("x", "motya-", "kz")], {}, lambda n: n[0], PARTS, {"motya"}), ({}, {}))
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "map").mkdir()
    put = lambda f, d: (Path(tmp) / "map" / f).write_text(json.dumps(d), encoding="utf-8")
    put("radar.json", {"updated": "today", "rows": [row("x", "motya-", "kz"), row("y", "abc", "de")]})
    put("opponents.json", {"keys": ["k"], "rows": {"x": [1], "y": [2]}})
    put("samples.json", {"keys": ["k"], "rows": {"x": {"30": [1]}, "y": {"30": [2]}}})
    put("queue.json", {"ids": ["w", "x", "y"], "rows": [[0, 1, 30, 20], [0, 2, 25, 12]]})
    without(Path(tmp), {"x"})
    got = [json.loads((Path(tmp) / "map" / f).read_text(encoding="utf-8")) for f in ("radar.json", "opponents.json", "samples.json")]
    check("and the account leaves the prospects", ([r[9] for r in got[0]["rows"]], got[0]["updated"], got[1], got[2]["rows"]), (["y"], "today", {"keys": ["k"], "rows": {"y": [2]}}, {"y": {"30": [2]}}))
    check("and the FACEIT duos", json.loads((Path(tmp) / "map" / "queue.json").read_text()), {"ids": ["w", "y"], "rows": [[0, 1, 25, 12]]})
day = "2026-12-10"
lg = lambda t, name="Young TigeRES", n=9: {"teams": [[name, day], ["Other", day]], "p": {**{a: ["", 9, 0, day, [], 0, [], [], 0] for a in ("a1", "a2", "a3")}, "x": ["", n, 0, day, [], 0, [], [], t]}}
check("plays with the teammates: proven, whatever the flag", who(A, [row("x", "motya-", "ru")], lg(0)), ({"x": ["motya", "league"]}, {}))
check("also when the team is called something else there", who(A, [row("x", "motya-", "ru")], lg(0, "YTG")), ({"x": ["motya", "league"]}, {}))
check("a short nickname with something after it, on the same team", who([node("oli", "kz", "Young TigeRES")] + A[1:], [row("x", "olibossu", "de"), row("y", "abc", "de")], {**lg(0), "p": {**lg(0)["p"], "y": lg(0)["p"]["x"]}})[0], {"x": ["oli", "league"]})
check("on another team: someone else", who(A, [row("x", "motya-", "kz")], lg(1)), ({}, {}))
check("the only one missing on both sides: joined, not confirmed", who(A, [row("x", "chronic", "cn")], lg(0)), ({"x": ["motya", "name"]}, {}))
check("both accounts on the same team: two people, and the other one is on the team", who([node("motya", "kz", "Young TigeRES", "a0")] + A[1:], [row("x", "motya-", "cn")], lg(0)), ({}, {"x": "Young TigeRES"}))
check("too few matches to be on it", who([node("motya", "kz", "Young TigeRES", "a0")] + A[1:], [row("x", "abc", "cn")], lg(0, n=2)), ({}, {}))
two = {"teams": [["REVENIX", day]], "p": {k: ["", 9, 0, day, [], 0, [], [], 0] for k in "xy"}}
check("two of a team, both found on another name: they prove each other", who([node("petro", "xx", "SNITKO"), node("fortuna", "xx", "SNITKO")], [row("x", "petro-", "ua"), row("y", "-fortuna", "ua")], two), ({"x": ["petro", "league"], "y": ["fortuna", "league"]}, {}))

# MaLLiC of TTG isn't on the map; Tim confirmed the FACEIT account (29 Dec 2026)
vr = {"snapshots": ["2026-10-01"], "standings": {"2026-10-01": [[300, 500, "TTG", ["MaLLiC"]]]}, "matches": [["2026-10-31", "TTG", "X", 1, ["MaLLiC", "a", "b", "c", "d"], 20], ["2026-10-30", "TTG", "Y", 0, ["MaLLiC", "a", "b", "c", "d"], 0]]}
hand = {"valve:MaLLiC": {"faceit_id": "x", "hltv": "1/mallic"}, "Other": {"faceit_id": "y", "hltv": ""}}
only = lambda nodes, who={"x": 1, "y": 1}: valve_only(hand, nodes, who, vr, lambda n: n[0])
got = only([])
check("confirmed by hand: the results from Valve's lineups", (list(got[0]), got[0]["x"][0], got[0]["x"][1][:4], got[0]["x"][2], got[1]), (["x"], "mallic", [2, 1, 1, 1], "1/mallic", {}))
check("on the map since: the account is that player's", only([node("MaLLiC", "ru")]), ({}, {"x": ["MaLLiC", "hand"]}))
check("on the map with another account: nothing", only([node("MaLLiC", "ru", "", "z")]), ({}, {}))
check("the account isn't among the prospects", only([], {}), ({}, {}))

# rain (Norway) on 100 Thieves, while a French rain plays for aAa
spells = [["100 Thieves", "2026-02-20", "2026-12-01", 106], ["aAa", "2026-04-23", "2026-06-12", 23], ["FaZe", "2024-02-09", "2025-10-12", 143]]
career = [["FaZe", "2018-01", "2025-10"], ["100 Thieves", "2025-11", ""]]
check("a namesake's matches", namesakes(spells, career), {1})
check("not when a countryman or old teammate is there", namesakes(spells, career, own=lambda i: i == 1), set())
check("a short overlap is a move", namesakes([["A Team", "2026-01-01", "2026-05-01", 50], ["B Team", "2026-04-20", "2026-08-01", 20]], [["A Team", "", ""]]), set())
check("nor when Liquipedia has him on both", namesakes(spells, career + [["aAa", "2026-04", "2026-06"]]), set())

L = {"ateam": [("2026-01-02", "X", 1, 20, {"device", "a", "b", "c", "d"}), ("2026-01-03", "Y", 0, 90, {"device", "a", "b", "c", "e"})]}
ms, used = matches_of([["A Team", "2026-01-02", "2026-01-03", 2]], L, ["dev1ce", "device_(player)"])
check("found under the name in Valve's lineups", (len(ms), used), (2, {("ateam", "device")}))

# matches together: a and b moved from X to Y, c came to Y, z is on the bench alone and w on another team
sq = [["a", "se"] + [None] * 5 + ["signed", "Y"], ["b", "se"] + [None] * 5 + ["signed", "Y"], ["c", "se"] + [None] * 5 + ["benched", "Y"], ["w", "se"] + [None] * 5 + ["signed", "W"], ["f", "se"] + [None] * 5 + ["free", "Y"]]
m1, m2, m3 = ("2025-01-01", "X", "O", 1, 5), ("2026-06-01", "Y", "O", 1, 5), ("2026-06-02", "Y", "O", 0, 50)
check("matches together: once each, under everyone who played, old teams too", together(sq, {"a": [m1, m2, m3], "b": [m1, m2], "c": [m2, m3], "w": [m2], "f": [m2]}, lambda n: n[0], "2026-01-01"),
      {"Y": [["a", "b", "c"], [[3, 1, 0, 0, 0, 0], [5, 1, 1, 0, 0, 0], [7, 1, 1, 1, 1, 1]], []]})
tb = [[9, 900, "X", ["A", "b", "c", "q", "r"]], [80, 500, "Y", ["a", "b", "q", "r", "s"]]]
check("the points a trio has: a roster with all three", together(sq, {}, lambda n: n[0], "2026-01-01", (), {k: {k} for k in "abc"}, tb)["Y"][2], [[7, 9, 900]])
st = [[9, 900, "X", ["a", "b", "q", "r", "s"]], [80, 500, "Y", ["a", "b", "d", "standin", "s"]]]
sq5 = [*sq, ["d", *sq[0][1:]], ["e", *sq[0][1:]]]     # keys a b c d e; c is benched, and a stand-in played for e
check("the player a stand-in played for counts, not one who's benched since", together(sq5, {}, lambda n: n[0], "2026-01-01", (), {k: {k} for k in "abcde"}, st, [["a", "b", "c", "d", "e"], ["c", "x", "y", "z", "s"]])["Y"][2], [[0b11011, 80, 500]])
check("not with someone who asked to be left out", together(sq, {}, lambda n: n[0], "2026-01-01", {"c"})["Y"][0], ["a", "b"])

d = json.loads((ROOT / "map" / "lists.json").read_text(encoding="utf-8"))
nodes = {n[14] or f"{n[0]}|{n[1]}": n for n in json.loads((ROOT / "map" / "data.json").read_text(encoding="utf-8"))["nodes"]}
rank = {k: v[0] for k, v in json.loads((ROOT / "map" / "extra.json").read_text(encoding="utf-8"))["p"].items()}
check("the rules the page describes", d["rules"][:4], [PRO_RANK, PRO_MIN, PRO_ANY, LOW_RANK])
known = {k: v for k, v in d["p"].items() if k in nodes}
check("everyone is in a list", all(v[0] in (1, 2, 3) for v in known.values()))
check("nearly everyone on the map is here", len(known) > 0.95 * len(nodes))
check("nobody has more matches in six months than in a year", all(v[1] <= (nodes[k][23][4] if nodes[k][23] else 0) + 5 for k, v in known.items()))
check("some are in both", sum(v[0] == 3 for v in known.values()) > 100)
check("nothing from FACEIT but ids", set(d) == {"to", "rules", "p", "fix", "maybe", "split", "same", "on"} and all(len(v) == 4 for v in d["maybe"].values()))

# the first prospects: by Elo, last season's last, without those who are on a team or someone we have
row = lambda pid, elo, where="none", old=0: [pid, "se", None, where, -1, "", "", "", "", pid, pid, elo] + [None] * 15 + [old]
radar = {"rows": [row("a", 3000), row("b", 3500), row("old", 3900, old=1), row("pro", 4000, "pool"), row("team", 3600), row("we", 3700), row("own", 3400)] + [row(f"x{i}", 2000 + i) for i in range(200)]}
L = {"split": {}, "on": {"team": []}, "same": {"we": ["We", "name"], "own": ["Own", "name"]}}
f = first_prospects(radar, {"divs": ["Pro"], "p": {"b": [1], "x0": [2]}}, L, {"Own"})
check("the first prospects", ([r[0] for r in f["rows"][:4]], len(f["rows"]), f["n"]), (["b", "own", "a", "x199"], FIRST, 204))
check("with only their own league figures", f["league"], {"divs": ["Pro"], "p": {"b": [1]}})
check("none without FACEIT data", first_prospects({"rows": [row("pro", 4000, "pool")]}, {}, L, set()), None)
print(ran, "checks passed")
