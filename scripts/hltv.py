"""Which talents have an HLTV profile, and under which nickname (22 Dec 2026, Tim: "add hltv link to
the profiles that has a hltv profile").

HLTV has no free data feed and its terms (3.7) forbid automated access, so nothing here reads HLTV.
It's worked out from what Playerpool already has. A talent gets the link when:
  - they're on Liquipedia, or
  - their nickname has played 2+ Valve-ranked matches, which HLTV covers. Not when a pro has the same
    nickname, or when most teammates known here play in another part of the world (then it's likely
    someone else). A nickname that only differs in capitals needs teammates from the same part.
Checked by web search on 22 Dec 2026: 12 of 12 players who fit had a profile;
one with a single ranked match didn't show up.

data/hltv.csv overrides it by hand: FACEIT id, nickname, "yes" (with the nickname HLTV uses) or "no".

    python scripts/hltv.py      marks the players in map/radar.json, without a full build
"""
import csv
import gzip
import json
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
FIELD = 29          # in a radar.json row: the nickname to look for on HLTV, or ""
MIN_MATCHES = 2
PART = {"EU": "Europe", "NA": "Americas", "SA": "Americas", "SEA": "Asia", "OCE": "Asia"}


def by_hand(path=ROOT / "data" / "hltv.csv"):
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {r["faceit_id"]: r["nickname"] if r["hltv"] == "yes" else "" for r in csv.DictReader(fh)}


def hltv_names(rows, pros, matches, hand):
    """The nickname on HLTV for each radar row, "" when there's no sign of a profile."""
    pros = {p.lower() for p in pros if p}
    part = {}
    for r in rows:
        for nick in (r[0], r[10]):
            if nick and PART.get(r[13]):
                part.setdefault(nick, PART[r[13]])
    played, mates, spelled = Counter(), defaultdict(Counter), defaultdict(list)
    for m in matches:
        for nick in m[4]:
            played[nick] += 1
            mates[nick].update(part[x] for x in m[4] if x != nick and x in part)
    for nick in played:
        spelled[nick.lower()].append(nick)

    def ranked_name(r):
        own = [x for x in dict.fromkeys((r[0], r[10])) if x]
        same = [x for x in own if x in played]
        near = [y for x in own for y in sorted(spelled.get(x.lower(), [])) if y not in own]
        for nick in same + near:
            if nick.lower() in pros or played[nick] < MIN_MATCHES:
                continue
            top = mates[nick].most_common(1)
            if top and top[0][0] != PART.get(r[13]):
                continue
            if top or nick in own:
                return nick
        return ""

    out = []
    for r in rows:
        if r[3] == "pool":
            out.append("")      # pros have the link already
        elif r[9] in hand:
            out.append(hand[r[9]])
        else:
            out.append(ranked_name(r) or (r[0] if r[3] == "lp" else ""))
    return out


def mark(rows, pros):
    with gzip.open(ROOT / "data" / "valve" / "vrs.json.gz", "rt", encoding="utf-8") as fh:
        matches = json.load(fh)["matches"]
    for r, nick in zip(rows, hltv_names(rows, pros, matches, by_hand())):
        r[FIELD:] = [nick]
    return sum(1 for r in rows if r[FIELD])


if __name__ == "__main__":
    path = ROOT / "map" / "radar.json"
    radar = json.loads(path.read_text(encoding="utf-8"))
    nodes = json.loads((ROOT / "map" / "data.json").read_text(encoding="utf-8"))["nodes"]
    n = mark(radar["rows"], {x for node in nodes for x in (node[0], node[14])})
    path.write_text(json.dumps(radar, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"HLTV link: {n:,} talents")
