"""Player profiles and the Market, for build_map.py.

Called at the end of build_map.py with what it has already worked out, so every map
build writes these files too. Only Liquipedia and Valve data goes in (no FACEIT), so
the files can also be rebuilt locally without touching map/data.json.

Writes
  map/extra.json    loaded with the map: per player the current team's Valve rank and a
                    copy of the contract estimate (contract_model.py: chance of leaving
                    within 6 / 12 months, warning signs, reported end), so the page has
                    it even while map/data.json is from an older build; and Valve's
                    region for each country (VRS)
  map/careers.json  loaded with the first profile: every Liquipedia roster stint, and
                    the team's Valve rank in each monthly table the player was on
  map/teams.json    loaded with the map's team search: per team that a map player has played for,
                    everyone else (not on the map) on its Liquipedia rosters
  map/market.json   loaded with the Market tab: Liquipedia transfers of the last 120 days, the
                    reported fees and the rumours (build_fees.py, from data/transfers/)

Fees found for a player's moves also go into careers.json ("f"), and into the transfer feed.

Players are keyed like the page does: Liquipedia page, else "nickname|country".
"""
from __future__ import annotations

import gzip
import json
import re
import unicodedata
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from accounts import by_hand
from build_extras import LOAN_ROLE, TEMP_ROLE
from build_fees import build_fees, news_layer, page_key
from build_value import CLAIM_MONTHS, FREE_FADE, age_on, band, band_no, check, claims, factors, free_agent, held_rank, months_until, open_top, own_fee, shift, STANDIN_MONTHS

TRANSFER_DAYS = 120
# like build_map's norm_team, but academy and junior teams stay apart from the main team
NOISE = re.compile(r"\b(team|esports?|gaming|club|gg|org|cs|cs2|csgo)\b")


def strict_team_words(s: str) -> str:
    """strict_team() with the spaces kept."""
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", " ", s.replace("_", " "))
    return re.sub(r"[^a-z0-9 ]", "", NOISE.sub(" ", s))


def strict_team(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"\(.*?\)", " ", s.replace("_", " "))
    return re.sub(r"[^a-z0-9]", "", NOISE.sub(" ", s))


# a second or youth team (Vitality Academy, NAVI Junior, MOUZ NXT, Falcons Force) is not the main team
YOUTH = re.compile(r"academy|junior|junio|youth|young|nxt|next|rising|talent|force|prospects?|future|female|women|ladies")


def close_team(a: str, b: str) -> bool:
    """Two strict_team() names that are the same team, or one inside the other (Liquipedia and Valve
    spell some teams differently), unless the longer one is the shorter's academy or youth team."""
    if a == b:
        return True
    if len(a) < 5 or len(b) < 5 or not (a in b or b in a):
        return False
    short, long_ = sorted((a, b), key=len)
    return not YOUTH.fullmatch(long_.replace(short, "", 1))


def load_valve(root: Path):
    f = root / "data" / "complement" / "valve_standings.json.gz"
    if not f.exists():
        return None
    with gzip.open(f, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def ym(d) -> str:
    return d.strftime("%Y-%m") if d else ""


def key_of(n: dict) -> str:
    return n["page"] or f"{n['nick']}|{n['cc']}"


def one_place(places: list, played_for) -> tuple:
    """(rank, team) of a player who stands under several teams in one of Valve's tables: the team Liquipedia has the player on
    then, else the highest ranked (jkaem was on BC.Game at #22 and still under the old five at #121, 7 Apr 2025)."""
    return places[0] if len(places) == 1 else min([p for p in places if played_for(p[1])] or places)


def build_profiles(root: Path, today: date, nodes: list[dict], stints_by_player: dict, transfers: list[dict],
                   people: dict, country_code, norm, norm_team, team_name, parse_date, vrs_top: int = 150) -> None:
    V = load_valve(root)
    snaps = V["snapshots"] if V else {}
    dates = sorted(snaps)
    latest = dates[-1] if dates else ""
    keys = [key_of(n) for n in nodes]

    # ---- transfer fees and rumours, kept by hand in data/transfers/
    by_page = {page_key(n["page"]): i for i, n in enumerate(nodes) if n["page"]}

    def who_of(page: str):
        i = by_page.get(page_key(page))
        return (keys[i], nodes[i]["nick"], nodes[i]["cc"]) if i is not None else None
    F = build_fees(root, today, transfers, who_of, strict_team, parse_date, team_name)
    # what the page needs of a move's fee: date, teams, kind, others it covers, claims, which claim to show
    fee_out = lambda m: {k: m[k] for k in ("d", "fr", "to", "k", "sh", "c", "b")}

    # ---- the team's Valve rank in every monthly table a player was on
    by_name = defaultdict(set)
    for i, n in enumerate(nodes):
        for x in {n["nick"], n.get("vnick") or "", (n["page"] or "").split("_(")[0]}:
            if norm(x):
                by_name[norm(x)].add(i)

    def on_team(i: int, team: str, when: date) -> bool:
        nt = strict_team(team)
        for s in stints_by_player.get(nodes[i]["page"], []) if nodes[i]["page"] else []:
            if s["type"] != "player" or not s["start"]:
                continue
            st = strict_team(s["team"])
            same = close_team(st, nt)
            if same and s["start"] - timedelta(days=45) <= when <= (s["end"] or today) + timedelta(days=45):
                return True
        return False

    series = defaultdict(dict)       # node index -> {YYYY-MM: (rank, team)}, from the month's last table
    peak = defaultdict(dict)         # the same, from the table that month where the rank was best (Valve had several a month until March 2025)
    for d in dates:
        when = date.fromisoformat(d)
        rows = defaultdict(list)     # someone who changed teams stands under both for a while
        for rank, _pts, team, roster in snaps[d]:
            for nick in roster:
                cands = sorted(by_name.get(norm(nick), ()))
                if len(cands) > 1:
                    cands = [i for i in cands if on_team(i, team, when)] or [i for i in cands if norm(nodes[i].get("vnick") or "") == norm(nick)]
                if len(cands) == 1:
                    rows[cands[0]].append((rank, team))
        for i, places in rows.items():
            hit = series[i][d[:7]] = one_place(places, lambda team: on_team(i, team, when))
            peak[i][d[:7]] = min(hit, peak[i].get(d[:7], hit))

    # the best rank on the profile, in the filters and in the database is the best one in the career, so the two never disagree.
    # Someone in none of the tables keeps the one from Valve's match data.
    for i, months in peak.items():
        rank, month, team = min((r, m, t) for m, (r, t) in months.items())
        nodes[i].update(best=rank, bteam=team, bdate=month)

    # ---- who played for a Liquipedia team when: strict team name -> [(nicknames, start, end)].
    # A loose name match to a Valve team (one name inside the other) only counts when someone in
    # Valve's ranked roster played for the Liquipedia team then: otherwise HYPERSPIRIT got Spirit's
    # rank, Team Quest FlyQuest's and Spartak SPARTA's (14 Dec 2026).
    EARLY = date(1990, 1, 1)
    page_nicks = defaultdict(set)
    for i, n in enumerate(nodes):
        for x in {n["nick"], n.get("vnick") or ""}:
            if norm(x) and n["page"]:
                page_nicks[n["page"]].add(norm(x))
    lineups = defaultdict(list)
    for page, sts in stints_by_player.items():
        nicks = page_nicks.get(page, set()) | ({norm(page.split("_(")[0])} - {""})
        for s in sts:
            if s["type"] == "player":       # some current stints have no join date
                lineups[strict_team(s["team"])].append((nicks, s["start"] or EARLY, s["end"] or today))
    # some teams keep no roster on Liquipedia: then the player's profile gives his team now
    for i, n in enumerate(nodes):
        if n["status"] in ("signed", "benched") and n["now"]:
            nicks = {norm(x) for x in (n["nick"], n.get("vnick") or "", (n["page"] or "").split("_(")[0])} - {""}
            since = parse_date((n["contract"] or [""])[0]) if n["contract"] else None
            lineups[strict_team(n["now"])].append((nicks, since or EARLY, today))

    def shared(nt: str, roster, when: date) -> int:
        """How many in a Valve roster played for the Liquipedia team nt within 45 days of `when`."""
        valve = {norm(x) for x in roster} - {""}
        pad = timedelta(days=45)
        hit = set()
        for nicks, start, end in lineups.get(nt, ()):
            if start - pad <= when <= end + pad:
                hit |= nicks & valve
        return len(hit)

    def abbrev(name: str) -> str:
        """Nice Try -> nt, Young27 -> y27: how Valve shortens some team names."""
        words = re.findall(r"[a-z]+|\d+", strict_team_words(name))
        return "".join(w if w.isdigit() else w[0] for w in words)

    def near_hit(nt: str, rows, when: date):
        """The Valve team in `rows` whose name is close to nt and that shares the most players with it
        (the higher-ranked one on a tie), or None when none shares a player."""
        if len(nt) < 5:
            return None
        near = [(shared(nt, ro, when), -r, t) for r, _p, t, ro in rows if close_team(nt, strict_team(t))]
        best = max((x for x in near if x[0] > 0), default=None)
        return (-best[1], best[2]) if best else None

    # ---- the current team's rank in Valve's latest table, by team name
    team_rank = {}
    for rank, _pts, team, _roster in snaps.get(latest, []):
        team_rank.setdefault(strict_team(team), (rank, team))
    latest_day = date.fromisoformat(latest) if latest else today

    def rank_of(name: str):
        """(rank, Valve's name) of a team in Valve's latest table, by name; or None."""
        nt = strict_team(name)
        if not nt:
            return None
        if nt in team_rank:
            return team_rank[nt]
        return near_hit(nt, snaps.get(latest, []), latest_day)

    def current_rank(i: int, n: dict):
        if n["status"] not in ("signed", "benched"):
            return None
        names = [n["now"]]                       # the team he plays for first, then the parent team on loan
        c = n["contract"]
        if c and c[1] == "loan" and c[5] and c[5] != n["now"]:
            names.append(c[5])
        for name in names:
            hit = rank_of(name)
            if hit:
                return hit
        # no team by that name in Valve's table: the Valve team he's on in the latest table, but only
        # when another of his Liquipedia teammates is on it too (Valve's roster lags a move: SHiNE was
        # still G2 Ares in Valve's 7 Dec table after joining HYPERSPIRIT on 2 Dec)
        last = series[i].get(latest[:7]) if latest else None
        if last:
            roster = next((ro for r, _p, t, ro in snaps[latest] if (r, t) == last), [])
            if not any(shared(strict_team(name), roster, latest_day) >= 2 or abbrev(name) == strict_team(last[1]) for name in names):
                return None
        return last

    # ---- per player: the current team's rank, and the contract estimate from data.json's
    # contract field ([9] 6-month %, [10] 12-month %, [11] signs, [12] reported end, [13] source,
    # [3] month by which it's even odds they've left, [14] the reported end's confidence: "" announced, "low"
    # from news or insiders)
    ranks = {i: current_rank(i, n) for i, n in enumerate(nodes)}
    # Valve spells some teams too differently to find by name (FaZe Clan / FaZe, 1w Team / 1win). Then the rank most
    # of the team's players have goes for all of them: without it benched players had none (broky, valued as if he
    # was on an unranked team) and new signings kept their old team's.
    mates = defaultdict(list)
    for i, n in enumerate(nodes):
        if n["status"] in ("signed", "benched") and n["now"]:
            mates[n["now"]].append(i)
    n_filled = 0
    for name, ids in mates.items():
        if rank_of(name):
            continue
        votes = Counter(ranks[i] for i in ids if ranks[i])
        if not votes:
            continue
        hit, k = votes.most_common(1)[0]
        if k >= 2 and k * 2 > sum(votes.values()):
            for i in ids:
                if ranks[i] != hit:
                    ranks[i], n_filled = hit, n_filled + 1
    print(f"Team rank from teammates: {n_filled} players")
    extra, n_rank = {}, 0
    for i, n in enumerate(nodes):
        c = n["contract"] or []
        cr = ranks[i]
        n_rank += cr is not None
        get = lambda k: c[k] if len(c) > k else None
        row = [cr[0] if cr else None, cr[1] if cr else "", get(9), get(10), get(11) or "", get(12) or "", get(13) or "", get(3) or "", get(14) or ""]
        if any(v not in (None, "") for v in row):
            extra[keys[i]] = row

    # ---- the news layer: an open rumour from his current team raises the chance of leaving (news_backtest.py)
    idx = {k: i for i, k in enumerate(keys)}

    def teams_of(k):
        n = nodes[idx[k]]
        c = n["contract"] or []
        if n["status"] not in ("signed", "benched"):
            return []
        return [t for t in (n["now"], c[5] if len(c) > 5 and c[1] == "loan" else "") if t]
    news = news_layer(root, F["rumours"], {k: (r[2], r[3]) for k, r in extra.items()}, teams_of, strict_team)
    print(f"News layer: {len(news)} players with an open rumour get a higher chance of leaving"
          + (" (" + ", ".join(f"{nodes[idx[k]]['nick']} {extra[k][2]}%→{v[0]}%" for k, v in sorted(news.items(), key=lambda x: -x[1][0])[:8]) + ")" if news else ""))

    # ---- a rough estimated value (buyout) per signed player: build_value.py
    def rank_before(team: str, when: date):
        """The team's Valve rank in the last table before a date (within 60 days), or None."""
        prev = [d for d in dates if when - timedelta(days=60) <= date.fromisoformat(d) < when]
        if not prev:
            return None
        nt = strict_team(team)
        rows = snaps[prev[-1]]
        hit = next(((r, t) for r, _p, t, _ro in rows if strict_team(t) == nt), None)
        return hit or near_hit(nt, rows, date.fromisoformat(prev[-1]))

    by_key = {keys[i]: n for i, n in enumerate(nodes)}

    def past_ranks(key: str, team: str, when: date) -> list[int]:
        """A team's places in the monthly tables of the 12 months before a date, with the player in the lineup."""
        t = strict_team(team)
        first, last = f"{when.year - 1}-{when.month:02d}", f"{when.year}-{when.month:02d}"
        return [r for m, (r, name) in series[idx[key]].items() if first < m <= last and strict_team(name) == t] if key in idx else []
    def own_team(i: int, team: str) -> bool:
        """Whether the player was in a Valve team as more than a stand-in or on trial. Without a roster spell there, it's no
        when the team has a roster on Liquipedia and the player was in at most STANDIN_MONTHS of Valve's monthly tables
        with it: jL had Vitality's level from 13 matches as a stand-in. Longer than that is a team Liquipedia missed."""
        page, nt = nodes[i]["page"], strict_team(team)
        spells = [s for s in stints_by_player.get(page, []) if s["type"] == "player"] if page else []
        there = [s for s in spells if close_team(strict_team(s["team"]), nt)]
        if there:
            return any(not TEMP_ROLE.search(s["role"] or "") for s in there)
        return not spells or nt not in lineups or sum(strict_team(t) == nt for _, t in series[i].values()) > STANDIN_MONTHS
    vcheck = check(F["fees"], by_key, rank_before, past_ranks)
    fit = vcheck["fit"]
    value, n_val, n_free, anchored, priced = {}, 0, 0, [], []
    for i, n in enumerate(nodes):
        if n["status"] == "free":
            past = sorted((m, v) for m, v in series[i].items() if own_team(i, v[1]))     # by the last ranked team they were on
            m, (_, vteam) = past[-1] if past else ("", (None, ""))
            ago = lambda s: -months_until(s, today) if s else None
            seen = max(n["last"] or "", (n["contract"] or [""])[0] or "")[:7]
            places = [r for k, (r, t) in past if strict_team(t) == strict_team(vteam) and ago(k) < ago(m) + 12]
            age = age_on(n["birth"], today)
            lo, hi, why, rank = free_agent(places, ago(m), ago(seen), age, n["roles"])
            if fit["on"]:
                lo, hi = shift(lo, hi, fit["f"][band_no(rank)])
            v = [lo, hi, ",".join(why)]
            f_free = next(f for _, f, t in FREE_FADE if t == why[-1])
            own = own_fee(F["moves"].get(page_key(n["page"])) if n["page"] else None, n["birth"], n["roles"], (lo, hi),
                          factors(age, n["roles"])[0] * f_free, today, lambda t: False)
            if own:
                v = [own[0], own[1], v[2] + ",fee"]
            if own or rank:
                v += [own[2] if own else None, rank]
            if rank:
                v += [None, vteam, m]
            value[keys[i]] = v
            n_free += 1
        elif n["status"] in ("signed", "benched"):
            row = extra.get(keys[i]) or []
            c = n["contract"] or []
            rep = c[12] if len(c) > 12 else ""
            state = dict(benched=n["status"] == "benched" or (len(c) > 1 and c[1] == "benched"),
                         months_left=months_until(rep, today) if rep else None)
            rank, age = row[0] if row else None, age_on(n["birth"], today)
            rank_now, rank = rank, held_rank(rank, past_ranks(keys[i], row[1], today) if rank else [])
            lo, hi, why = band(rank, age, n["roles"], **state)
            if fit["on"]:     # the bands as learned from reported fees
                lo, hi = shift(lo, hi, fit["f"][band_no(rank)])
            value[keys[i]] = [lo, hi, ",".join(why)]
            now = strict_team(n["now"])
            own = own_fee(F["moves"].get(page_key(n["page"])) if n["page"] else None, n["birth"], n["roles"], (lo, hi),
                          factors(age, n["roles"], **state)[0], today, lambda t: close_team(strict_team(t), now))
            if own:
                why.append("fee")
                anchored.append(f"{n['nick']} {lo:,}-{hi:,} -> {own[0]:,}-{own[1]:,}")
                lo, hi = own[0], own[1]
            elif open_top(rank, why):
                hi = None
            said = [c for c in F["prices"].get(keys[i]) or [] if close_team(strict_team(c["team"]), now)
                    and (today - date.fromisoformat(c["said"])).days <= CLAIM_MONTHS * 30.4]
            counts = [c for c in said if not c["denied"]]
            if counts:
                lo, hi = claims(lo, hi, counts)
                why.append("said")
                priced.append(f"{n['nick']} {lo:,}-{hi or 0:,}")
            v = [lo, hi, ",".join(why), own[2] if own else None, rank if rank != rank_now else None,
                 [[c["kind"], c["lo"], c["hi"], c["amt"], c["said"], c["who"], c["out"], c["src"], int(c["denied"]), c["note"]] for c in sorted(said, key=lambda c: c["said"], reverse=True)]]
            while len(v) > 3 and not v[-1]:
                v.pop()
            value[keys[i]] = v
            n_val += 1
    print(f"Value for free agents: {n_free} players")
    print(f"Value from own fee: {len(anchored)} players ({'; '.join(anchored)})")
    print(f"Value from offers and asking prices: {'; '.join(priced) or 'none'}")
    print(f"Value bands: {'learned from' if fit['on'] else 'as set by hand,'} {fit['deals']} deals (needs {fit['need']}); "
          f"typical miss on unseen deals {fit['miss0']}x by hand, {fit['miss1']}x learned")

    # ---- public X accounts that Liquipedia lists, so "who to ask" can say how to reach someone
    xh = {}
    lp_file = root / "data" / "liquipedia" / "player.json.gz"
    if lp_file.exists():
        with gzip.open(lp_file, "rt", encoding="utf-8") as fh:
            links = {r.get("pagename"): (r.get("links") or {}) for r in json.load(fh) if isinstance(r, dict)}
        for i, n in enumerate(nodes):
            u = (links.get(n["page"]) or {}).get("twitter") if n["page"] else None
            m = re.match(r"https?://(?:www\.|mobile\.)?(?:twitter|x)\.com/(?:#!/)?@?([A-Za-z0-9_]{1,15})/?$", (u or "").strip())
            if m:
                xh[keys[i]] = m.group(1)

    # ---- the players' own pages on HLTV, for the few we've been given (data/accounts.csv)
    hltv = {}
    hand = by_hand(root)
    for i, n in enumerate(nodes):
        row = hand.get(n["page"] or f"nick:{n['nick']}|{n['cc']}")
        if row and re.fullmatch(r"\d+/[^/\s]+", row["hltv"]):
            hltv[keys[i]] = row["hltv"]

    vrs = (V or {}).get("regions") or {}
    built = datetime.now(timezone.utc).isoformat(timespec="minutes")
    out = {
        "updated": today.strftime("%-d %b %Y"),
        "updated_at": built,
        "vrs_date": latest,
        # Valve's region for each country: 0 Europe, 1 Americas, 2 Asia, -1 Africa (counted
        # toward the lowest-priority region on the roster)
        "vrs": dict(sorted(vrs.items())),
        # key -> [current team's Valve rank, Valve's team name, % chance of leaving within 6
        # months, within 12 months, warning signs, reported contract end, its source, month by
        # which it's even odds they've left, the reported end's confidence ("" announced, "low" from news or
        # insiders)]
        "p": extra,
        # key -> [low, high (null = no upper end), reasons, own fee or null: [fee low, fee high, month, certainty,
        # buyer, low and high without it], the team rank the band goes by when it isn't today's, or null, what has been
        # said about the price: [offer / asking / worth, low, high, as said, date, who, outlet, source, 1 = denied, note]]
        # estimated value in EUR (build_value.py), cut after the last one that's there.
        # Free agents (status in data.json) have one too, though signing them costs no buyout: item 5 is then the rank of
        # the last ranked team, followed by that team's name in Valve's table and the last month they were in it
        "val": value,
        # the bands checked against reported fees: n deals, how many fell inside, and each deal
        "val_check": vcheck,
        # key -> the player's X handle, as listed on his Liquipedia page
        "x": xh,
        # key -> "<id>/<name>" of the player's own page on HLTV, where we've been given it (data/accounts.csv)
        "hl": hltv,
        # key -> [% chance of leaving within 6 months, within 12, with the news; kind of news (move / leave /
        # listed), its certainty, said, who, outlet, source]: players with an open rumour (build_fees.news_layer)
        "nw": news,
    }
    (root / "map" / "extra.json").write_text(json.dumps(out, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # ---- careers
    careers = {}
    for i, n in enumerate(nodes):
        sts = []
        for s in sorted(stints_by_player.get(n["page"], []) if n["page"] else [], key=lambda s: (s["start"] or date.min, s["team"])):
            if not s["start"]:
                continue
            if s["end"] and not s["current"] and (s["end"] - s["start"]).days < 7:
                continue
            flag = "loan" if (s.get("loanedto") or LOAN_ROLE.search(s["role"] or "")) else "temp" if TEMP_ROLE.search(s["role"] or "") else ""
            # [team, from, to ("" = now), "p" player / "s" staff, role, benched from, loan or temp]
            sts.append([team_name(s["team"]), ym(s["start"]), "" if s["current"] else ym(s["end"]),
                        "p" if s["type"] == "player" else "s", s["role"] or "",
                        ym(s["inactive"]) if s.get("inactive") and s["inactive"] >= s["start"] else "", flag])
        ser = peak.get(i) or {}
        teams = sorted({t for _, t in ser.values()})
        tix = {t: k for k, t in enumerate(teams)}
        fees = F["moves"].get(page_key(n["page"])) if n["page"] else None
        if sts or ser or fees:
            careers[keys[i]] = {"s": sts, "t": teams, "r": [[m, r, tix[t]] for m, (r, t) in sorted(ser.items())]}
            if fees:   # reported transfer fees for this player's moves (build_fees.py)
                careers[keys[i]]["f"] = [fee_out(m) for m in fees]
    (root / "map" / "careers.json").write_text(json.dumps({"updated": out["updated"], "vrs_date": latest, "p": careers},
                                                          ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # ---- teams: everyone not on the map who was on the roster of a team a map player has played for. The map's
    #      team search lists the pool players from careers.json and these under them, linked to Liquipedia.
    on_map = {n["page"] for n in nodes if n["page"]}
    pool_teams = {s[0] for c in careers.values() for s in c["s"]}
    rosters = defaultdict(list)
    for page, sts in stints_by_player.items():
        if page in on_map:
            continue
        person = people.get(page) or {}
        nick = person.get("id") or page.split("_(")[0].replace("_", " ")
        for s in sts:
            t = team_name(s["team"])
            if t not in pool_teams or not s["start"]:
                continue
            if s["end"] and not s["current"] and (s["end"] - s["start"]).days < 7:
                continue
            flag = "loan" if (s.get("loanedto") or LOAN_ROLE.search(s["role"] or "")) else "temp" if TEMP_ROLE.search(s["role"] or "") else ""
            cc = country_code(person.get("nationality") or s.get("nat") or "") or ""
            # [nickname, country, Liquipedia page ("" = the nickname), from, to ("" = now), "p" player / "s" staff, role, loan or temp]
            rosters[t].append([nick, cc, "" if page.replace("_", " ") == nick else page, ym(s["start"]), "" if s["current"] else ym(s["end"]),
                               "p" if s["type"] == "player" else "s", s["role"] or "", flag])
    (root / "map" / "teams.json").write_text(json.dumps({"updated": out["updated"], "t": dict(sorted(rosters.items()))},
                                                        ensure_ascii=False, separators=(",", ":")), encoding="utf-8")

    # ---- the Market: recent transfers of map players or into and out of Valve top-150 teams
    top = {strict_team(t) for r, _p, t, _ro in snaps.get(latest, []) if r <= vrs_top}
    node_of = {}
    for i, n in enumerate(nodes):
        if n["page"]:
            node_of[n["page"]] = i
            node_of.setdefault(norm(n["page"].split("_(")[0]), i)
    cutoff = today - timedelta(days=TRANSFER_DAYS)
    feed = []
    for t in transfers:
        if t.get("namespace", 0) != 0 or not t.get("player"):
            continue
        d = parse_date(t.get("date"))
        if not d or d < cutoff or d > today + timedelta(days=1):
            continue
        page = t["player"].replace(" ", "_")
        i = node_of.get(page)
        if i is None:
            i = node_of.get(norm(page.split("_(")[0])) if page not in people else None
        frm, to = team_name(t.get("fromteam") or ""), team_name(t.get("toteam") or "")
        big = strict_team(frm) in top or strict_team(to) in top
        if i is None and not big:
            continue
        ex = t.get("extradata") if isinstance(t.get("extradata"), dict) else {}
        ref = t.get("reference") if isinstance(t.get("reference"), dict) else {}
        url = next((v for k, v in sorted(ref.items()) if not k.endswith("type") and isinstance(v, str) and v.startswith("http")), "")
        nick = ex.get("displayname") or (nodes[i]["nick"] if i is not None else page.split("_(")[0].replace("_", " "))
        cc = nodes[i]["cc"] if i is not None else (country_code(t.get("nationality") or "") or "xx")
        rf, rt = rank_of(frm), rank_of(to)
        fee = F["feed"].get((page_key(page), d.isoformat(), strict_team(to) or strict_team(frm)))
        feed.append([d.isoformat(), keys[i] if i is not None else "", nick, cc, frm, to,
                     t.get("role1") or "", t.get("role2") or "", url, rf[0] if rf else None, rt[0] if rt else None,
                     fee_out(fee) if fee else None])
    feed.sort(key=lambda r: (r[0], r[4], r[5], r[2].lower()), reverse=True)
    fees = []
    for m in F["fees"]:
        row = fee_out(m)
        row.update(key=m["key"], nick=m["nick"], cc=m["cc"], ranks=[(rank_of(m["fr"]) or [None])[0], (rank_of(m["to"]) or [None])[0]])
        fees.append(row)
    market = {"updated": out["updated"], "updated_at": built, "since": cutoff.isoformat(), "vrs_date": latest,
              # [date, player key or "", nickname, country, from team, to team, role at the old
              # team, role at the new team, source link, Valve rank of the old team, of the new team,
              # the reported fee or null]
              "transfers": feed,
              # every move with a reported fee, newest first (build_fees.py)
              "fees": fees,
              # rumoured moves, newest first: state open / stale / happened / elsewhere / denied / dead
              "rumours": F["rumours"]}
    (root / "map" / "market.json").write_text(json.dumps(market, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(f"Teams: {sum(len(v) for v in rosters.values()):,} roster stints of people outside the pool on {len(rosters):,} teams")
    print(f"Profiles: {len(careers):,} careers, current team rank for {n_rank:,}; Market: {len(feed):,} transfers since {cutoff}")
    print(f"Value: estimate for {n_val:,} signed players; {vcheck['in']} of {vcheck['n']} reported fees inside their band")
    for d in vcheck["deals"]:
        print(f"  value check: {d[1]} {d[2]} from {d[3]} (#{d[4]}): band {d[5]:,}-{d[6] or 0:,}, fee {d[7]:,}-{d[8]:,} ({d[9]}) -> {d[10]}")
