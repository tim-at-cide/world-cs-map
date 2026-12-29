#!/usr/bin/env python3
"""Stops new data from going live when much of it is suddenly gone.

    python scripts/check_data.py            after build_map.py: compare with the last data that went live
    python scripts/check_data.py --accept   the drop is meant: write it down as the new normal

The counts of what's live are in data/build/counts.json, which is saved in the same commit as the map. When something
in LIMITS has fallen by more than its share, this says what and exits with 1; the workflow then saves nothing, so the
site keeps the data it has, and GitHub emails about the failed run. The next run compares with the same counts, so it
goes through by itself once the data is whole again. Counts may always rise.
"""
import gzip
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# what's counted: how much of it may go from one build to the next. The small ones hardly move from day to day; news,
# prospects and their figures do (the market is a window of time, the rankings are read anew)
LIMITS = {
    "Liquipedia players": .05, "Liquipedia roster spells": .05, "Liquipedia transfers": .05,
    "players": .05, "players with a Liquipedia page": .05, "players with a country": .05, "players on a team": .05,
    "links between players": .05, "spells in careers": .05, "sources for contracts": .15, "estimated values": .05,
    "teams with others' spells": .10, "players in a list": .05, "teams with matches together": .10,
    "transfers in the news": .25, "reported fees": .25,
    "players with FACEIT": .05, "prospects": .30, "prospects with recent form": .30, "players with opponents' Elo": .30, "FACEIT duos": .50,
}


def count(root: Path) -> dict:
    """Everything in LIMITS, from the raw tables and the files the pages read."""
    def raw(name):
        with gzip.open(root / "data" / "liquipedia" / f"{name}.json.gz", "rt", encoding="utf-8") as fh:
            return len(json.load(fh))
    read = lambda name: json.loads((root / "map" / f"{name}.json").read_text(encoding="utf-8"))
    at = lambda row, i: row[i] if len(row) > i else None
    data, market, radar = read("data"), read("market"), read("radar")["rows"]
    nodes = data["nodes"]
    return {
        "Liquipedia players": raw("player"), "Liquipedia roster spells": raw("squadplayer"), "Liquipedia transfers": raw("transfer"),
        "players": len(nodes), "players with a Liquipedia page": sum(bool(n[14]) for n in nodes),
        "players with a country": sum(n[1] != "xx" for n in nodes), "players on a team": sum(bool(n[8]) for n in nodes),
        "links between players": len(data["edges"]), "spells in careers": sum(len(c.get("s") or []) for c in read("careers")["p"].values()),
        "sources for contracts": sum(bool(at(n[21] or [], 8)) for n in nodes), "estimated values": len(read("extra")["val"]),
        "teams with others' spells": len(read("teams")["t"]), "players in a list": len(read("lists")["p"]),
        "teams with matches together": sum(bool(t[1]) for t in read("groups")["t"].values()),
        "transfers in the news": len(market["transfers"]), "reported fees": len(market["fees"]),
        "players with FACEIT": sum(bool(at(n, 22)) for n in nodes), "prospects": len(radar),
        "prospects with recent form": sum(bool(at(r, 24)) for r in radar), "players with opponents' Elo": len(read("opponents")["rows"]), "FACEIT duos": len(read("queue")["rows"]),
    }


def fallen(was: dict, now: dict) -> list[str]:
    """What has fallen too much, in words. Something that wasn't counted before has nothing to compare with."""
    return [f"{k}: {now[k]:,}, was {was[k]:,} ({now[k] / was[k] - 1:+.0%}, at most -{most:.0%})"
            for k, most in LIMITS.items() if was.get(k) and now[k] < was[k] * (1 - most)]


def main(root: Path = ROOT, accept: bool = False) -> int:
    file = root / "data" / "build" / "counts.json"
    was = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
    now = count(root)
    for k in LIMITS:
        print(f"  {k}: {now[k]:,}" + (f" ({now[k] - was[k]:+,})" if was.get(k) and now[k] != was[k] else ""))
    bad = fallen(was, now)
    if bad:
        print("Much of the data is gone since the last time:\n  " + "\n  ".join(bad))
        if not accept:
            # the line GitHub shows at the top of the run
            print("::error title=The new data was not published::" + "; ".join(bad) + ". The site keeps the data it has. If the drop is right, "
                  "run Fetch Liquipedia data by hand and tick the box for it.")
            return 1
        print("Accepted by hand.")
    file.write_text(json.dumps(now, indent=1) + "\n", encoding="utf-8")
    print("The new data can go live.")
    return 0


if __name__ == "__main__":
    sys.exit(main(accept="--accept" in sys.argv[1:]))
