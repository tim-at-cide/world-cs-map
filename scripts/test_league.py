"""Checks of the league fetcher, against a made-up FACEIT: python3 scripts/test_league.py"""
import json, os, subprocess, sys, tempfile, threading, shutil
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from fetch_league import division, kind, sort_of, total

ran = 0


def check(name, got, want=True):
    global ran
    ran += 1
    assert got == want, f"{name}: got {got}, wanted {want}"


check("ESEA", division("S59 EU Advanced Central - Regular Season"), ("EU", "Advanced"))
check("ESEA in another part of the world", division("S58 NA Main - Playoffs"), ("NA", "Main"))
check("a cup isn't ESEA", division("EU ECL S52 Cup 12 - Group 3"), None)
check("nor a qualifier with Open in it", division("Moscow Cyber Games 2026 - Europe Open Qualifier 1"), None)
check("the lowest divisions say which levels", [division(x) for x in ("S59 NA Open9-10 East B - Regular Season", "S58 EU Open10 A - Playoffs")], [("NA", "Open"), ("EU", "Open")])
check("what a match is part of", [sort_of(x) for x in ("S59 EU Finals Central - Season Finals", "SA ECL S52 Cup 1", "EWC26 CS2 LCQ - Playoffs", "Elisa Open Suomi 14 | Avoin karsinta 2", "UKIC Masters | Season 12")], ["ESEA", "ECL", "Qualifiers", "Qualifiers", "Cups"])
check("cups anyone can join any night don't count", [kind("championship", x) for x in ("Late Night Anubis", "CS2 5x5", "Daddyskins 5v5 CUP 500 dollars prize pool")], ["casual"] * 3)
check("pugs", kind("matchmaking", "Europe 5v5 Queue"), "pug")
check("a qualifier counts as league", kind("championship", "CCT 2026 Contenders Europe 7 - Open Qualifier 1"), "league")
check("a cup for low levels doesn't", kind("championship", "Claws Out Hellcase 5x5(1-10LVL)"), "casual")
check("hubs", kind("hub", "FPL Europe"), "hub")
check("typical ADR is the median", total([{"s": [3, 2, 60, 45, 40, 9, 20], "a": {"70": 1, "90": 1, "80": 1}, "d": ""}])["adr"], 80)

# a whole run: two players, one with 130 pugs and 24 league maps, one with nothing but pugs
now = datetime.now(timezone.utc)
ms = lambda d, i: int((now - timedelta(days=d, minutes=i)).timestamp() * 1000)
stat = lambda d, i, cid, adr: {"stats": {"Match Id": f"{cid}-{i}", "Match Round": "1", "Map": "de_nuke", "Match Finished At": ms(d, i), "Competition Id": cid, "Game Mode": "5v5",
                                         "Rounds": "20", "ADR": str(adr), "Kills": "15", "Deaths": "12", "Double Kills": "3", "Triple Kills": "1", "Headshots": "7", "Result": "1" if i % 2 else "0"}}
A = [stat(1 + i, i, "q", 90) for i in range(130)] + [stat(3 + i, 50 + i, "adv", 75) for i in range(20)] + [stat(40, i, "main", 80) for i in range(4)] + [stat(50, i, "cct", 99) for i in range(12)]
DATA = {"a": A, "b": [stat(2, i, "q", 85) for i in range(12)], "c": [stat(9, i, "adv", 70) for i in range(4)] + [stat(12, i, "cct", 90) for i in range(15)]}
COMP = {"q": ("matchmaking", "Queue"), "adv": ("championship", "S59 EU Advanced Central - Regular Season"), "main": ("championship", "S59 EU Main A - Regular Season"), "cct": ("championship", "CCT 2026 Contenders Europe 7 - Open Qualifier 1")}
calls = []


class API(BaseHTTPRequestHandler):
    def do_GET(self):
        u = urlparse(self.path); q = {k: int(v[0]) for k, v in parse_qs(u.query).items()}; calls.append(u.path)
        if u.path.startswith("/matches/"):
            t, n = COMP[u.path.split("/")[2].split("-")[0]]; o = {"competition_type": t, "competition_name": n, "teams": {"faction1": {"faction_id": "T1", "name": "Young TigeRES", "roster": [{"player_id": "a"}, {"player_id": "c"}, {"player_id": "zz"}]}, "faction2": {"faction_id": "T2", "name": "Other", "roster": [{"player_id": "yy"}]}}}
        else:
            L = sorted(DATA[u.path.split("/")[2]], key=lambda x: -x["stats"]["Match Finished At"])
            o = {"items": [x for x in L if q["from"] <= x["stats"]["Match Finished At"] <= q["to"]][:q["limit"]]}
        b = json.dumps(o).encode(); self.send_response(200); self.send_header("Content-Length", str(len(b))); self.end_headers(); self.wfile.write(b)

    def log_message(self, *a):
        pass


srv = HTTPServer(("127.0.0.1", 0), API); threading.Thread(target=srv.serve_forever, daemon=True).start()
with tempfile.TemporaryDirectory() as tmp:
    t = Path(tmp); here = Path(__file__).resolve().parent
    (t / "scripts").mkdir(); (t / "map").mkdir()
    for f in here.glob("*.py"):
        shutil.copy(f, t / "scripts")
    row = lambda pid, elo: ["n", "se", None, "none", -1, "", "", "", "", pid, pid, elo] + [None] * 18
    (t / "map" / "radar.json").write_text(json.dumps({"rows": [row("b", 3000), row("a", 3500), row("c", 2500)]})); (t / "map" / "data.json").write_text(json.dumps({"nodes": []}))
    env = {**os.environ, "FACEIT_API_KEY": "x", "FACEIT_API_BASE": f"http://127.0.0.1:{srv.server_port}", "REQUEST_DELAY": "0"}
    run = lambda: subprocess.run([sys.executable, str(t / "scripts" / "fetch_league.py")], env=env, capture_output=True, text=True, cwd=t)
    r = run(); assert r.returncode == 0, r.stderr
    d = json.loads((t / "map" / "league.json").read_text())
    check("best Elo first", calls[0], "/players/a/games/cs2/stats")
    check("each competition looked up once, and one match for the team", sorted(c.split("-")[0] for c in calls if c.startswith("/matches/")), ["/matches/adv", "/matches/adv", "/matches/cct", "/matches/main", "/matches/q"])
    check("all team matches together, pugs apart, highest division", d["p"]["a"][:3] + [d["p"]["a"][4][1], d["p"]["a"][5], d["p"]["a"][6][1]], ["EU Advanced", 36, 24, 75, 130, 90])
    check("which team, from one match for both", (d["teams"], d["p"]["a"][8], d["p"]["c"][8]), ([["Young TigeRES", datetime.fromtimestamp(ms(3, 50) / 1000, timezone.utc).date().isoformat()]], 0, 0))
    check("what the maps outside ESEA were", d["p"]["a"][7], [["Qualifiers", 12]])
    check("the typical ADR is over all of them", d["p"]["c"][:3] + [d["p"]["c"][4][1]], ["EU Advanced", 19, 4, 90])
    old = json.loads((t / "map" / "league.json").read_text()); (t / "map" / "league.json").write_text(json.dumps({**old, "read": 50}))
    r = subprocess.run([sys.executable, str(t / "scripts" / "fetch_league.py"), "--build"], env=env, capture_output=True, text=True, cwd=t)
    check("half the players never replace a whole file", (r.returncode, json.loads((t / "map" / "league.json").read_text())["read"]), (0, 50)); (t / "map" / "league.json").write_text(json.dumps(old))
    n = len(calls); r = subprocess.run([sys.executable, str(t / "scripts" / "fetch_league.py"), "--build"], env=env, capture_output=True, text=True, cwd=t)
    check("a rebuild asks FACEIT nothing and gives the same", (r.returncode, len(calls) - n, json.loads((t / "map" / "league.json").read_text())["p"] == d["p"]), (0, 0, True))
    check("only pugs: not in the file", "b" not in d["p"])
    check("nobody's id or name in the log", not any(f" {x} " in r.stdout for x in ("a", "b")))
    n = len(calls); DATA["a"].append(stat(0, 1, "adv", 99)); r = run(); d = json.loads((t / "map" / "league.json").read_text())
    check("the next run only adds what's new", (d["p"]["a"][1], len(calls) - n), (37, 4))
print(ran, "checks passed")
