"""Which FACEIT and HLTV profile belongs to which pro (25 Dec 2026, Tim: "we need to map these players better").

data/accounts.csv is kept by hand and wins over everything else: Liquipedia page (or "nick:<nickname>|<country>"
for someone without one), nickname, FACEIT id, HLTV as "<id>/<name>" from the address of the profile, source, date,
note. Or "valve:<nickname in Valve's lineups>" for a prospect who plays ranked matches but isn't on the map (build_lists.valve_only()).
Never fill it by reading HLTV with a script: its terms forbid that. Links people send are fine.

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


def asked_out(root=ROOT) -> set[str]:
    """Those who asked to be left out: data/faceit/exclude.txt, one FACEIT id, FACEIT nickname or Liquipedia page per line."""
    path = Path(root) / "data" / "faceit" / "exclude.txt"
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    return {x.strip().lower() for x in lines if x.strip() and not x.startswith("#")}


def left_out(asked, names, steam, profiles, links, hand):
    """Everything that is known to belong to those who asked, whichever way they gave their name: (FACEIT ids, players' keys),
    all in lower case. A key is the Liquipedia page, or "<nickname>|<country>" for someone without one.

    One of a player's accounts or pages is enough: a second account with their Steam ID goes too, so nothing brings them back.

    asked: asked_out(). names: FACEIT id -> the nicknames it has had. steam: FACEIT id -> Steam ID. profiles: Liquipedia page ->
    (FACEIT id, [Steam IDs]). links: key -> {"pid": FACEIT id}. hand: by_hand()."""
    if not asked:
        return set(), set()
    asked = asked | {x.replace(" ", "_") for x in asked}
    key_of = lambda k: k.removeprefix("nick:").lower()
    accounts_of, keys_of, by_sid = defaultdict(set), defaultdict(set), defaultdict(set)
    for pid, sid in steam.items():
        if sid:
            by_sid[sid].add(pid.lower())

    def belongs(key, pid):
        if pid:
            accounts_of[key_of(key)].add(pid.lower())
            keys_of[pid.lower()].add(key_of(key))

    for page, (fid, sids) in profiles.items():
        belongs(page, fid)
        for sid in sids:
            for pid in by_sid.get(sid, ()):
                belongs(page, pid)
    for key, lk in links.items():
        belongs(key, lk.get("pid"))
    for key, row in hand.items():
        belongs(key, row.get("faceit_id"))
    pids = {pid.lower() for pid, ns in names.items() if pid.lower() in asked or any((n or "").lower() in asked for n in ns)}
    pids |= asked & set(keys_of)
    keys = set(asked)
    while True:
        more_keys = {k for pid in pids for k in keys_of.get(pid, ())} - keys
        more_pids = {pid for k in keys for pid in accounts_of.get(k, ())} - pids
        if not more_keys and not more_pids:
            return pids, keys
        keys |= more_keys
        pids |= more_pids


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


def plain(nick: str) -> str:
    """-Matusik_ -> matusik: FACEIT names often have signs in front or behind because the bare one was taken."""
    return "".join(c for c in nick.lower() if c.isalnum())


def by_teammates(pros, accounts, taken, people, lands):
    """Index -> FACEIT id for pros whose nickname fits one account once signs are ignored, when the account's flag is
    also that of two or more teammates (25 Dec 2026, Tim said yes: XEPT's four missing players all led to Swedish
    accounts, DNK's three to Kazakh ones).

    pros: [(index, nickname, country or "" when it's a guess, team)] without an account. people: plain nickname -> how
    many have it. lands: team -> countries of the players on it whose nationality is known. A teammate counts by that,
    or by the flag of the only account with their nickname, when they have no account either."""
    named, same, found = defaultdict(list), defaultdict(int), {}
    for pid, a in accounts.items():
        named[plain(a[0])].append(pid)
    for _, nick, *_ in pros:
        same[plain(nick)] += 1
    for i, nick, cc, team in pros:
        k = plain(nick)
        pids = named.get(k, [])
        if team and len(k) >= 5 and same[k] == 1 and len(pids) == 1 and pids[0] not in taken and people.get(k, 0) <= 1 and cc in ("", accounts[pids[0]][1]):
            found[i] = (pids[0], accounts[pids[0]][1], team, cc)
    out = {}
    for i, (pid, flag, team, cc) in found.items():
        mates = sum(c == flag for c in lands.get(team, [])) - (cc == flag)      # lands has the player too
        mates += sum(j != i and t == team and f == flag and not c for j, (_, f, t, c) in found.items())
        if mates >= 2:
            out[i] = pid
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


def parse_teams(o, game="cs2"):
    """/players/{id}/teams -> [[team id, name, [[id, nickname, country], ...]], ...], this game's only."""
    out = []
    for t in (o or {}).get("items") or [] if isinstance(o, dict) else []:
        if isinstance(t, dict) and t.get("team_id") and (t.get("game") or game) == game:
            who = [[m.get("user_id"), m.get("nickname") or "", (m.get("country") or "").lower()] for m in t.get("members") or [] if isinstance(m, dict) and m.get("user_id")]
            out.append([t["team_id"], t.get("name") or "", who])
    return out


def by_team(missing, mates, teams, taken):
    """Accounts of pros without one, from the FACEIT teams their teammates are in (25 Dec 2026, Tim said yes to a small trial).

    missing: key -> (nickname, team). mates: team -> FACEIT ids of its players who have an account. teams: id -> parse_teams().
    taken: ids that are someone else's. Only a FACEIT team with two or more of the mates counts as the same team.
    Returns (key -> id when a member has the player's nickname, [(key, id, nickname, FACEIT team, why)] for a person to
    check: a nickname that contains the other, or the only one left on both sides with three or more mates there)."""
    plain = lambda x: "".join(c for c in x.lower() if c.isalnum())
    lone = defaultdict(list)
    for key, (_, team) in missing.items():
        lone[team].append(key)
    sure, maybe = defaultdict(set), {}
    for team, keys in lone.items():
        rosters = {t[0]: t for pid in mates.get(team, ()) for t in teams.get(pid) or []}
        for tid, name, who in rosters.values():
            here = {m[0] for m in who} & set(mates[team])
            if len(here) < 2:
                continue
            left = [m for m in who if m[0] not in taken and m[0] not in mates[team]]
            for key in keys:
                nick = plain(missing[key][0])
                same = [m for m in left if nick and plain(m[1]) == nick]
                near = [m for m in left if min(len(nick), len(plain(m[1]))) >= 4 and (nick in plain(m[1]) or plain(m[1]) in nick)]
                if len(same) == 1:
                    sure[key].add(same[0][0])
                elif len(near) == 1:
                    maybe.setdefault(key, (key, near[0][0], near[0][1], name, "similar nickname"))
                elif len(keys) == 1 and len(left) == 1 and len(here) >= 3:
                    maybe.setdefault(key, (key, left[0][0], left[0][1], name, "the only one left"))
    found = {k: next(iter(v)) for k, v in sure.items() if len(v) == 1}
    twice = {pid for pid in found.values() if list(found.values()).count(pid) > 1}
    found = {k: pid for k, pid in found.items() if pid not in twice}
    return found, [m for k, m in maybe.items() if k not in found]
