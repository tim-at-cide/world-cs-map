"""Which FACEIT and HLTV profile belongs to which pro (25 Dec 2026, Tim: "we need to map these players better").

data/accounts.csv is kept by hand and wins over everything else: Liquipedia page (or "nick:<nickname>|<country>"
for someone without one), nickname, FACEIT id, HLTV as "<id>/<name>" from the address of the profile, source, date,
note. Never fill it by reading HLTV with a script: its terms forbid that. Links people send are fine.

by_nickname() finds the rest among the accounts in FACEIT's rankings. The fetch only looks for a nickname in the
player's own country, but many fly another flag on FACEIT (China, South Korea, Svalbard), and those showed up twice:
as a pro without FACEIT and as a talent without a team.
"""
import csv
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PART = {"EU": 0, "NA": 1, "SA": 1, "SEA": 2, "OCE": 2}     # FACEIT region -> Valve's (vrs in extra.json)


def by_hand(root=ROOT):
    """Liquipedia page or "nick:..." -> the row."""
    path = Path(root) / "data" / "accounts.csv"
    if not path.exists():
        return {}
    with path.open(encoding="utf-8", newline="") as fh:
        return {r["page"].replace(" ", "_"): r for r in csv.DictReader(fh) if r["page"]}


def own_word(nick: str) -> bool:
    """A nickname two people are unlikely to have come up with: a digit, a capital inside, or a long one."""
    return len(nick) >= 8 or len(nick) >= 5 and (any(c.isdigit() for c in nick) or any(c.isupper() for c in nick[1:]) and not nick.isupper())


def by_nickname(pros, accounts, taken, people, part_of):
    """Index -> FACEIT id. pros: [(index, nickname, country or "" when it's a guess, part of the world)] without an
    account. accounts: FACEIT id -> (nickname, country, Elo, level, region). taken: ids that are someone else's.
    people: lower nickname -> how many have it, on Liquipedia or in the pool. part_of: country -> 0 Europe,
    1 Americas, 2 Asia.

    Same country: enough if it's the only such account. Otherwise it has to be the only account and the only person
    known with exactly that nickname, playing in the player's part of the world, and either the flag is one nobody
    in that FACEIT region has (China in Europe: it says nothing) or the nickname is no ordinary word."""
    named, same_nick = defaultdict(list), defaultdict(int)
    for pid, a in accounts.items():
        named[a[0].lower()].append(pid)
    for _, nick, *_ in pros:
        same_nick[nick.lower()] += 1
    out = {}
    for i, nick, cc, part in pros:
        pids = named.get(nick.lower(), [])
        if same_nick[nick.lower()] > 1 or not pids:
            continue
        home = [p for p in pids if cc and accounts[p][1] == cc]
        if len(home) == 1 and home[0] not in taken:
            out[i] = home[0]
        elif len(pids) == 1 and pids[0] not in taken and people.get(nick.lower(), 0) <= 1:
            fnick, flag, _, _, region = accounts[pids[0]]
            plays = PART.get(region)
            if fnick == nick and part is not None and plays == part and (part_of.get(flag, plays) != plays or own_word(nick)):
                out[i] = pids[0]
    return out


def by_steam(ranked, players, page_of_steam, linked, last, by_hand_pages=(), level10=2001):
    """Which ranked FACEIT account a person on Liquipedia plays on, going by the Steam ID on their profile
    (25 Dec 2026, Tim: "Do this"). Every FACEIT account has exactly one Steam ID, so it's proof, unlike a nickname.

    ranked: ids in the rankings -> Elo. players: id -> {"steam": ...}. linked: page -> the account on the profile.
    last: id -> last match, "" when not known. Returns (page -> id, how many were seen, how many are a second account).

    The account on the profile stays, unless it isn't ranked, and the one with their Steam ID is level 10 and has been
    played since. A second account next to one in use is only counted: it's nobody's business, and not a talent."""
    out, seen, second = {}, 0, 0
    for pid, elo in ranked.items():
        page = page_of_steam.get((players.get(pid) or {}).get("steam") or "")
        if not page:
            continue
        seen += 1
        own = linked.get(page)
        if own == pid or page in by_hand_pages:
            continue
        if not own or own not in ranked and (elo or 0) >= level10 and last(pid) > last(own):
            if page not in out or (elo or 0) > (ranked.get(out[page]) or 0):
                second += page in out
                out[page] = pid
            else:
                second += 1
        else:
            second += 1
    return out, seen, second
