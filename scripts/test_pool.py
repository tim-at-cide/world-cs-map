"""Who joins the pro pool from Valve's standings (scripts/valve_pool.py) and which FACEIT account is whose
(scripts/accounts.py), on made-up players."""
from datetime import date

import accounts
import valve_pool as vp

fails = 0


def ok(what, got, want):
    global fails
    if got != want:
        fails += 1
        print("FAIL ", what, "got", got, "want", want)


norm = lambda s: "".join(c for c in s.lower() if c.isalnum())
day = lambda s: date.fromisoformat(s[:10]) if s else None
page = lambda t: t.replace(" ", "_")
CC = {"Ukraine": "ua", "Russia": "ru", "Lithuania": "lt", "Norway": "no", "Brazil": "br"}
code = lambda n: CC.get(n, "")
PART = {"ua": 0, "ru": 0, "lt": 0, "no": 0, "br": 1}


def move(player, nat, frm, to, when, role=""):
    return {"player": player, "nationality": nat, "fromteam": frm, "toteam": to, "date": when, "role2": role, "extradata": {}, "namespace": 0}


OLD = {"nick": "oldie", "cc": "ua", "tier": 900, "r": 5, "teams": {"Verse"}}
A = ["oldie", "wink", "kirx", "santa", "nobody"]
B = ["seb", "ali", "lar", "mero", "des"]
match = lambda d, team, five: [d, team, "Opp", 1, five, 100]
vrs = {"snapshots": ["2026-12-07"],
       "standings": {"2026-12-07": [[131, 880, "Verse", A], [306, 540, "Y27", B], [340, 500, "Gone", ["quit"]], [341, 500, "Few", ["twice"]], [342, 500, "LFO 3", ["mixer"]]]},
       "matches": [match(d, "Verse", A) for d in ("2026-10-01", "2026-10-20", "2026-12-05")] + [match(d, "Y27", B) for d in ("2026-09-14", "2026-09-15", "2026-10-16")]
       + [match(d, "Gone", ["quit"]) for d in ("2026-05-01", "2026-05-02", "2026-05-03")] + [match(d, "Few", ["twice"]) for d in ("2026-12-01", "2026-12-02")]
       + [match(d, "LFO 3", ["mixer"]) for d in ("2026-12-01", "2026-12-02", "2026-12-03")]}
new, links = vp.newcomers(vrs, {"v:0": OLD})
ok("who's new", sorted(v["nick"] for v in new.values()), sorted(["wink", "kirx", "santa", "nobody", "mixer"] + B))
ok("best place and team", (new["vrs:wink"]["best"], new["vrs:wink"]["now"], new["vrs:wink"]["m"]), (131, "Verse", 3))
ok("a team looking for an org is a mix", (new["vrs:mixer"]["status"], new["vrs:mixer"]["now"]), ("free", "Playing in mixes (LFO 3)"))
ok("linked with who was there already", links[frozenset(("v:0", "vrs:wink"))]["n"], 3)

# times together that only Valve's lineups know: 4+ days with a match over two weeks or more, and none Liquipedia has already
five = lambda team, who, *days: [(d, team, set(who)) for d in days]
L = five("Verse", (1, 2, 3), "2026-01-01", "2026-01-05", "2026-01-10", "2026-01-20") + five("Verse", (1, 2), "2026-06-01", "2026-06-05", "2026-06-10", "2026-06-20", "2026-06-21")
L += five("Short", (4, 5), "2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04") + five("Few", (6, 7), "2026-01-01", "2026-01-20", "2026-02-10") + five("undefined", (8, 9), "2026-01-01", "2026-01-05", "2026-01-10", "2026-01-20")
got = vp.played_together(L, {(1, 3): [(day("2026-01-25"), day("2026-09-01"))]})
ok("only times that are long enough and not on Liquipedia", sorted(got), [(1, 2), (2, 3)])
ok("a long break starts a new time", [(t, str(a), str(b), n) for t, a, b, n in got[1, 2]], [("Verse", "2026-01-01", "2026-01-20", 4), ("Verse", "2026-06-01", "2026-06-21", 5)])
ok("a namesake's matches don't count", sorted(vp.played_together(L, {}, lambda i, team, d: i == 2)), [(1, 3)])

T = [move("Wink", "Ukraine", "", "Verse", "2026-09-09"), move("Kirx", "Ukraine", "", "Earlier", "2025-08-17"), move("Santa", "Lithuania", "Galaxy", "", "2026-05-06"),
     move("Nobody", "Brazil", "", "Rio", "2026-05-06")] + [move(n.title(), "Russia", "", "Young27", "2026-09-01") for n in B]
PEOPLE = {"Mero": {"id": "mero", "nationality": "Norway", "roster_only": True}}
also = vp.same_teams(vrs, T, {}, norm, norm, lambda p: p.replace("_", " "), day)
ok("Y27 is Young27", also, {"Y27": "Young27"})
for v in new.values():
    v["lp_team"] = also.get(v["team"], "")
    v["teams"] |= {also[t] for t in v["teams"] if t in also}
mates = vp.mates_of(new, vrs)
found, people, stints = vp.transfer_people(new, T, PEOPLE, norm, norm, page, day, date(2026, 12, 25), mates, {"v:0": OLD}, code, PART)
ok("found by a move to the team", (found["vrs:wink"], found["vrs:seb"]), ("Wink", "Seb"))
ok("found by nickname and a teammate's nationality", found.get("vrs:kirx"), "Kirx")
ok("found by nickname, same part of the world, recent move", found.get("vrs:santa"), "Santa")
ok("not someone from another part of the world", found.get("vrs:nobody"), None)
ok("two people with one page name", (found.get("vrs:mero"), new["vrs:mero"]["cc"]), (None, "ru"))
ok("still on the team under its other name", [(s["team"], s["current"]) for s in stints["Seb"]], [("Young27", True)])
ok("the old team ends when they play for the new one", [(s["team"], s["current"], str(s["end"])) for s in stints["Kirx"]], [("Earlier", False, "2026-10-01")])
who = vp.who_they_are(new, {"v:0": OLD}, mates, found, {**PEOPLE, **people}, code, {}, PART)
ok("nationality", {n: new["vrs:" + n]["cc"] for n in ("wink", "santa", "nobody", "seb")}, {"wink": "ua", "santa": "lt", "nobody": "ua", "seb": "ru"})
ok("a guess is marked as one", (new["vrs:nobody"]["est"], new["vrs:wink"]["est"]), (1, 0))

acc = {"1": ("k0gaz", "sj", 3800, 10, "EU"), "2": ("Netty", "cn", 3500, 10, "EU"), "3": ("Lewis", "ru", 3300, 10, "EU"), "4": ("same", "ua", 3000, 10, "EU"),
       "5": ("w0rld", "br", 3000, 10, "SA"), "6": ("Taken1", "ua", 3000, 10, "EU"), "7": ("tw1ns", "lt", 3000, 10, "EU"), "8": ("tw1ns", "no", 3000, 10, "EU"), "9": ("B1gCap", "lt", 3000, 10, "EU")}
P = {"ru": 0, "ua": 0, "cn": 2, "br": 1, "lt": 0, "no": 0}
pros = [(0, "k0gaz", "ru", 0), (1, "Netty", "ru", 0), (2, "Lewis", "ua", 0), (3, "Same", "ua", 0), (4, "w0rld", "ru", 0), (5, "Taken1", "ua", 0), (6, "tw1ns", "ru", 0), (7, "b1gcap", "ru", 0)]
ok("accounts by nickname", accounts.by_nickname(pros, acc, {"6"}, {}, P), {0: "1", 1: "2", 3: "4"})
ok("not when two people have the nickname", accounts.by_nickname(pros[:1], acc, set(), {"k0gaz": 2}, P), {})
# signs ignored, when two teammates are from the account's country
sw = {"1": ("-Aaaaa", "se", 3000, 10, "EU"), "2": ("bbbbb_", "se", 3000, 10, "EU"), "3": ("Ccccc", "se", 3000, 10, "EU"), "4": ("ddddd", "no", 3000, 10, "EU"), "5": ("-eeeee-", "ua", 3000, 10, "EU"), "6": ("fffff", "ua", 3000, 10, "EU"), "7": ("ab-", "ua", 3000, 10, "EU")}
lone = [(0, "aaaaa", "", "X"), (1, "bbbbb", "", "X"), (2, "ccccc", "", "X"), (3, "ddddd", "", "X"), (4, "eeeee", "ua", "Y"), (5, "fffff", "ru", "Y"), (6, "ab", "", "Y")]
ok("by teammates", accounts.by_teammates(lone, sw, set(), {}, {"Y": ["ua", "ua", "ua", "ru"]}), {0: "1", 1: "2", 2: "3", 4: "5"})
ok("not with one teammate, or a namesake", accounts.by_teammates(lone, sw, {"3"}, {"eeeee": 2}, {"Y": ["ua", "ua", "ua", "ru"]}), {})
ok("the player's own country isn't a teammate's", accounts.by_teammates(lone[4:5], sw, set(), {}, {"Y": ["ua", "ua"]}), {})
# by Steam ID: a = the account on the profile, b = the other one with their Steam ID
on = {"b1": 3400, "b2": 3300, "a2": 3200, "b3": 1900, "b4": 3100, "b5": 3000, "b6": 3500, "a7": 3000, "c1": 3600, "b8": 2900, "c8": 3000}
steam = {pid: {"steam": "s" + pid[1]} for pid in on if pid != "c1" and pid[0] != "a"} | {"c1": {"steam": ""}, "a7": {"steam": "s7"}}
own = {"Unused": "a1", "Both": "a2", "Low": "a3", "Newer": "a4", "ByHand": "a6", "Same": "a7", "Two": "a8"}
pages = {"s1": "Unused", "s2": "Both", "s3": "Low", "s4": "Newer", "s5": "None_yet", "s6": "ByHand", "s7": "Same", "s8": "Two"}
played = {"a1": "2026-09-01", "b1": "2026-12-20", "a4": "2026-12-22", "b4": "2026-12-01"}
ok("accounts by Steam ID", accounts.by_steam(on, steam, pages, own, lambda p: played.get(p, "2026-12-10" if p[0] in "bc" else ""), {"ByHand"}),
   ({"Unused": "b1", "None_yet": "b5", "Two": "c8"}, 9, 4))
# by the FACEIT teams of their teammates
team = lambda tid, name, *who: [tid, name, [[w, n, "ua"] for w, n in who]]
api = {"items": [{"team_id": "T", "name": "Org", "game": "cs2", "members": [{"user_id": "m1", "nickname": "Mate", "country": "UA"}, {"nickname": "no id"}]}, {"team_id": "O", "game": "dota2"}, "odd"]}
ok("FACEIT's answer", (accounts.parse_teams(api), accounts.parse_teams(None), accounts.parse_teams({"items": None})), ([["T", "Org", [["m1", "Mate", "ua"]]]], [], []))
org = team("T", "Org", ("m1", "a"), ("m2", "b"), ("m3", "c"), ("x1", "-Hidden-"), ("x2", "xSimilar99"), ("x3", "someone"))
lone = {"H": ("hidden", "Org"), "S": ("similar", "Org"), "Z": ("zzz", "Org"), "Q": ("solo", "Two"), "W": ("wolf", "One")}
mates = {"Org": {"m1", "m2", "m3"}, "Two": {"n1", "n2", "n3"}, "One": {"o1", "o2"}}
seen = {"m1": [org], "n1": [team("U", "Two", ("n1", "a"), ("n2", "b"), ("n3", "c"), ("y1", "other"))], "o1": [team("V", "Friends", ("o1", "a"), ("w1", "wolf"))]}
got, check = accounts.by_team(lone, mates, seen, set())
ok("found with the same nickname in a teammate's team, not in a team with one mate", got, {"H": "x1"})
ok("to check by hand", sorted((k, pid, why) for k, pid, _, _, why in check), [("Q", "y1", "the only one left"), ("S", "x2", "similar nickname")])
ok("not someone else's account", accounts.by_team(lone, mates, seen, {"x1", "x2", "y1"}), ({}, []))
hand = accounts.by_hand()
ok("every row by hand has something to say", [k for k, r in hand.items() if not (r["faceit_id"] or r["hltv"]) or not r["source"]], [])
ok("no FACEIT account twice", len({r["faceit_id"] for r in hand.values() if r["faceit_id"]}), sum(1 for r in hand.values() if r["faceit_id"]))
# someone who asked to be left out is gone with every account known to be theirs, whichever way they gave their name
P = {"Ann_(player)": ("f1", ["s1"]), "Bo": ("", []), "Cy": ("f4", [])}
out = lambda *asked: accounts.left_out(set(asked), {"f1": ["ann", "ann-old"], "f2": ["second"], "f3": ["bo-"], "f4": ["cy"], "f5": ["loner"]}, {"f1": "s1", "f2": "s1", "f3": ""},
                                       P, {"Bo": {"pid": "f3"}, "nick:Dee|se": {"pid": "f6"}}, {"Cy": {"faceit_id": "f7"}})
ann = ({"f1", "f2"}, True)
for how, x in {"the Liquipedia page": "ann_(player)", "the page with a space": "ann (player)", "the FACEIT id": "f1", "the FACEIT nickname": "ann", "the nickname in the rankings": "ann-old", "the second account": "second"}.items():
    pids, keys = out(x)
    ok(f"left out by {how}: both accounts and the page", (pids, "ann_(player)" in keys), ann)
ok("an account found by a lookup", out("bo")[0], {"f3"})
ok("one confirmed by hand, and the one on the profile", out("cy")[0], {"f4", "f7"})
ok("someone without a Liquipedia page", (out("f6")[0], "dee|se" in out("f6")[1]), ({"f6"}, True))
ok("a prospect nobody knows more about", out("loner")[0], {"f5"})
ok("nobody asked", out(), (set(), set()))

print(f"{fails} FAILED" if fails else "Pool and accounts: all passed")
raise SystemExit(1 if fails else 0)
