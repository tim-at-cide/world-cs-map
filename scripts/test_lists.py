"""Checks of the three player lists: python3 scripts/test_lists.py (part of it reads the real files in map/)"""
import json

from build_lists import PRO_ANY, PRO_MIN, PRO_RANK, ROOT, LOW_RANK, kin, matches_of, namesakes, same_team

ran = 0


def check(name, got, want=True):
    global ran
    ran += 1
    assert got == want, f"{name}: got {got}, wanted {want}"


check("same team under a longer name", same_team("Vitality", "Team Vitality"))
check("short names have to be the same", same_team("33", "33 Gaming"), False)
check("countries that share teams", kin("ua") == kin("kz") and kin("no") != kin("fr"))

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

d = json.loads((ROOT / "map" / "lists.json").read_text(encoding="utf-8"))
nodes = {n[14] or f"{n[0]}|{n[1]}": n for n in json.loads((ROOT / "map" / "data.json").read_text(encoding="utf-8"))["nodes"]}
rank = {k: v[0] for k, v in json.loads((ROOT / "map" / "extra.json").read_text(encoding="utf-8"))["p"].items()}
check("the rules the page describes", d["rules"][:4], [PRO_RANK, PRO_MIN, PRO_ANY, LOW_RANK])
known = {k: v for k, v in d["p"].items() if k in nodes}
check("everyone is in a list", all(v[0] in (1, 2, 3) for v in known.values()))
check("nearly everyone on the map is here", len(known) > 0.95 * len(nodes))
check("nobody has more matches in six months than in a year", all(v[1] <= (nodes[k][23][4] if nodes[k][23] else 0) + 5 for k, v in known.items()))
check("some are in both", sum(v[0] == 3 for v in known.values()) > 100)
check("nothing from FACEIT but ids", set(d) == {"to", "rules", "p", "fix", "maybe"} and all(len(v) == 4 for v in d["maybe"].values()))
print(ran, "checks passed")
