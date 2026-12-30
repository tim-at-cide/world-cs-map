#!/usr/bin/env python3
"""Fetch FACEIT data for Playerpool from the FACEIT Data API (v4, game cs2).

What it collects
  links     which FACEIT account belongs to which player. Most come straight from the
            FACEIT link on the player's Liquipedia profile and need no call. Otherwise
            the Steam ID on the profile is looked up, and for map players with no links
            at all, an exact nickname match in the same country (marked as weaker).
  players   level, Elo, region, country and Steam ID of every linked map player
  ranks     the place in the region for everyone outside those lists, and who isn't ranked this season
  rankings  the top of FACEIT's ranking for each region and each country: the pool
            the talent radar looks for players outside the pro pool in
  details   lifetime stats (every DETAILS_DAYS for talents, since they change slowly) and
            the date of the last match, for radar players first
  elo       one Elo reading per account per day it was seen, to show who is rising;
            readings older than ELO_KEEP_DAYS are deleted on every run
  form      summary figures from the last FORM_N matches of every level 10 player in the
            rankings outside the pro pool who played in the last 45 days: win %, ADR and its spread,
            ADR in losses, recent trend, kills per match, kills and multi-kills per round, activity,
            and the main ones from the last SAMPLES matches too (same answer, no extra call). Only
            the figures are kept; dropped after 60 days without a refresh
  detail    for the top DETAIL_TOP of them by Elo: opening duels, clutches,
            utility and AWP share from about their last DETAIL_N matches, one call per match.
            A match is fetched once: sums of ten are kept, and only new matches are added.
            For this season's matches also the opposing team's Elo (one more call a match),
            with the sums split by it, so the stats can be shown against strong teams only

Modes
  sample  one call of each kind; prints the field names and what the parser reads,
          to check the key. Saves nothing: raw FACEIT responses hold personal data
  full    a refresh: each run updates whatever is older than REFRESH_DAYS, most
          important first, and stops after MAX_REQUESTS calls (or early, keeping its
          progress, if FACEIT says "too many requests"). The next run continues. It runs
          every night (since 19 Dec 2026): a full round takes a few nights, then each
          night only does what has become due.

Settings (environment variables)
  FACEIT_API_KEY   required: a server-side key from the FACEIT Developer Portal
  REQUEST_DELAY    seconds between calls (default 0.25)
  MAX_REQUESTS     calls per run (default 80000)
  GEM_MAX          of them at most this many for talents' last 100 matches (default 12000: all of them)
  DETAIL_TOP       talents who get single-match details, highest Elo first (default 12000: all of them)
  DETAIL_N         ... from this many of their latest matches (default 50)
  DAILY_DAYS       how old the form, and the Elo of pros outside the rankings, may get (default 1: every night)
  REFRESH_DAYS     the same for everything else (default 6)
  DETAILS_DAYS     the same for talents' lifetime stats and for talents who don't play now (default 28)
  REGION_TOP       ranking depth per region (default "EU:2000,NA:600,SA:600,OCE:200,SEA:400")
  COUNTRY_TO       a country gives everyone who'd be this high in its region (default "EU:12000,NA:2000,SA:2000,OCE:400,SEA:2000")
  COUNTRY_MIN      ... but always its best this many (default 10)
  COUNTRY_MAX      ... and never more than this (default 500)
                   Every other flag is read in Europe's ranking too, down to the same Elo
  FACEIT_API_BASE  override the API address (local testing only)

FACEIT data is FACEIT's, not Liquipedia's, so it lives in data/faceit/ and is not
covered by the CC-BY-SA licence of data/liquipedia/.
"""
from __future__ import annotations

import argparse
import gzip
import heapq
import json
import math
import os
import re
import statistics
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from datetime import date, datetime, timezone
from pathlib import Path

from accounts import asked_out, by_hand, by_team, left_out, parse_teams
from faceit_season import ELO_SLACK, PLACEMENTS, elo_is_old, epoch, find_reset, list_end, listed, season_start

API_BASE = os.environ.get("FACEIT_API_BASE", "https://open.faceit.com/data/v4").rstrip("/")
GAME = "cs2"
ROOT = Path(__file__).resolve().parent.parent
LP_DIR = ROOT / "data" / "liquipedia"
OUT_DIR = ROOT / "data" / "faceit"
SAMPLE_DIR = OUT_DIR / "_sample"
MAP_DATA = ROOT / "map" / "data.json"


def _int_env(name: str, default: int) -> int:
    try:
        return max(1, int(str(os.environ.get(name, default)).strip()))
    except ValueError:
        return default


REQUEST_DELAY = float(os.environ.get("REQUEST_DELAY", "0.25") or 0.25)
MAX_REQUESTS = _int_env("MAX_REQUESTS", 80000)
GEM_MAX = _int_env("GEM_MAX", 12000)   # calls a run for talents' last 100 matches (form)
DETAIL_TOP = _int_env("DETAIL_TOP", 12000)   # talents a run who get single-match details, highest Elo first: all of them
DETAIL_N = _int_env("DETAIL_N", 50)        # ... of their last this many matches (one call each, once)
RANK_DAYS = 1     # the rankings are about 150 calls, so every night: they give everyone in them a fresh Elo and place
RANK_TRY = 30     # this many players who are ranked must get a place before "no place" is believed
RESERVE = 4000   # calls a run kept for lifetime stats and the pro pool while match details are still being filled in
FORM_N = _int_env("FORM_N", 30)          # matches the form figures are from: as many as FACEIT's own averages (29 Dec 2026; 50 before, like DETAIL_N)
TREND_N = 50   # the ADR trend compares the last 20 with the ones before them, up to this many
SAMPLES = (20, 50, 100)   # the form figures are kept for the last this many matches too, to choose from on the page
NEXT_TEN = _int_env("NEXT_TEN", 3000)      # ten more matches for a talent wait behind the first ten for those up to this many places lower
FULL_TOP = _int_env("FULL_TOP", 1400)      # this many with the highest Elo (about 1,000 talents and 400 pros) get all of DETAIL_N before anyone else gets more
OPP_NEED = 10   # matches with the opponents' Elo known before any of it shows (OPP_MIN in build_extras.py)
CHUNK = 10   # matches summed up together; a sum is dropped when all of them are older than the last DETAIL_N
ELO_KEEP_DAYS = 400   # Elo history kept per account (privacy.html states this number)
REFRESH_DAYS = float(os.environ.get("REFRESH_DAYS", "6") or 6)
DAILY_DAYS = float(os.environ.get("DAILY_DAYS", "1") or 1)   # form for about 10,500 players and Elo for at most 1,800 pros: a call each
DETAILS_DAYS = float(os.environ.get("DETAILS_DAYS", "28") or 28)
ACTIVE_DAYS = 45   # a talent who hasn't played for longer gets no recent form
REGION_TOP = os.environ.get("REGION_TOP", "EU:2000,NA:600,SA:600,OCE:200,SEA:400")
# How deep to read each country (23 Dec 2026, Tim: "weight it so country that has more players we do more than
# top 100 ranks but for country with few player maybe top 10 is enough"; 100 for everyone before): everyone at least
# as good as this place in their region, so a country gets as many as it has at that level.
COUNTRY_TO = os.environ.get("COUNTRY_TO", "EU:12000,NA:2000,SA:2000,OCE:400,SEA:2000")
COUNTRY_MIN = _int_env("COUNTRY_MIN", 10)
COUNTRY_MAX = _int_env("COUNTRY_MAX", 500)
COUNTRY_ANY = 100   # for each country while the Elo at that place isn't known (the first days of a season)
# Every country code there is (ISO 3166). Someone who plays in Europe can have any flag on FACEIT
# (26 Dec 2026: 53 flags were missed), and a country is otherwise only read when someone on the map is from there, in one region.
FLAGS = """ad ae af ag ai al am ao aq ar as at au aw ax az ba bb bd be bf bg bh bi bj bl bm bn bo bq br bs bt bv bw by bz
ca cc cd cf cg ch ci ck cl cm cn co cr cu cv cw cx cy cz de dj dk dm do dz ec ee eg eh er es et fi fj fk fm fo fr ga gb gd
ge gf gg gh gi gl gm gn gp gq gr gs gt gu gw gy hk hm hn hr ht hu id ie il im in io iq ir is it je jm jo jp ke kg kh ki km
kn kp kr kw ky kz la lb lc li lk lr ls lt lu lv ly ma mc md me mf mg mh mk ml mm mn mo mp mq mr ms mt mu mv mw mx my mz na
nc ne nf ng ni nl no np nr nu nz om pa pe pf pg ph pk pl pm pn pr ps pt pw py qa re ro rs ru rw sa sb sc sd se sg sh si sj
sk sl sm sn so sr ss st sv sx sy sz tc td tf tg th tj tk tl tm tn to tr tt tv tw tz ua ug um us uy uz va vc ve vg vi vn vu
wf ws xk ye yt za zm zw""".split()
PAGE = 100   # most rows FACEIT returns per call
TEAM_TRY = _int_env("TEAM_TRY", 400)   # calls a night for the FACEIT teams of pros whose teammate has no account (a trial)
LEVEL10 = 2001   # FACEIT CS2 level 10 starts at this Elo

# Liquipedia's region for a country -> the FACEIT region to ask for its ranking, used
# until enough linked players from that country show which region they play in
LP_TO_FACEIT = {"Europe": "EU", "CIS": "EU", "Middle East": "EU", "Africa": "EU",
                "North America": "NA", "South America": "SA", "Oceania": "OCE",
                "East Asia": "SEA", "Southeast Asia": "SEA", "South Asia": "SEA"}

repo = os.environ.get("GITHUB_REPOSITORY", "")
USER_AGENT = "Playerpool/0.2" + (f" (https://github.com/{repo})" if repo else "")
TODAY = date.today().isoformat()
UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")
STEAM = re.compile(r"/profiles/(\d{17})")


class BudgetSpent(Exception):
    """This run has used its MAX_REQUESTS."""


class RateLimited(Exception):
    """FACEIT still says "too many requests" after one wait."""


class Client:
    def __init__(self, key: str, max_requests: int | None):
        self.key, self.max_requests = key, max_requests
        self.calls, self.last = 0, 0.0
        self.errors = Counter()

    def get(self, path: str, params: dict | None = None):
        """GET a path; returns the JSON, or None when FACEIT has nothing (404) or
        rejects this one request (400), so one bad item doesn't stop the run."""
        if self.max_requests is not None and self.calls >= self.max_requests:
            raise BudgetSpent()
        url = f"{API_BASE}{path}" + (f"?{urllib.parse.urlencode(params)}" if params else "")
        for attempt in range(4):
            wait = REQUEST_DELAY - (time.monotonic() - self.last)
            if wait > 0:
                time.sleep(wait)
            self.last = time.monotonic()
            self.calls += 1
            req = urllib.request.Request(url, headers={
                "Authorization": f"Bearer {self.key}", "Accept": "application/json",
                "Accept-Encoding": "gzip", "User-Agent": USER_AGENT})
            try:
                with urllib.request.urlopen(req, timeout=40) as resp:
                    body = resp.read()
                    if resp.headers.get("Content-Encoding") == "gzip":
                        body = gzip.decompress(body)
                    if self.calls == 1:
                        lim = {k: v for k, v in resp.headers.items() if any(w in k.lower() for w in ("limit", "retry", "cache", "expires", "age"))}
                        print(f"  Rate-limit and cache headers: {lim or 'none sent'}", flush=True)
                    return json.loads(body or b"null")
            except urllib.error.HTTPError as err:
                if err.code == 429:
                    if attempt == 0:
                        try:
                            pause = min(120, max(5, int(err.headers.get("Retry-After") or 30)))
                        except ValueError:
                            pause = 30
                        print(f"  Too many requests after {self.calls} calls, waiting {pause}s once", flush=True)
                        time.sleep(pause)
                        continue
                    raise RateLimited()
                if err.code in (401, 403):
                    sys.exit(f"FACEIT refused the key (HTTP {err.code}). Check the FACEIT_API_KEY secret: it must be a server-side key.")
                if err.code in (404, 400):
                    self.errors[err.code] += 1
                    return None
                if err.code >= 500 and attempt < 3:
                    time.sleep(10 * (attempt + 1))
                    continue
                self.errors[err.code] += 1
                return None
            except (urllib.error.URLError, TimeoutError):
                if attempt < 3:
                    time.sleep(10 * (attempt + 1))
                    continue
                self.errors["network"] += 1
                return None
        return None


# ------------------------------------------------------------------- files

def load(name: str, default):
    f = OUT_DIR / f"{name}.json.gz"
    if f.exists():
        with gzip.open(f, "rt", encoding="utf-8") as fh:
            return json.load(fh)
    return default


def save(name: str, obj) -> None:
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    tmp = OUT_DIR / f"{name}.json.gz.tmp"
    # mtime=0 keeps the file identical when the data is, so git sees no change
    with open(tmp, "wb") as raw, gzip.GzipFile(fileobj=raw, mode="wb", mtime=0) as fh:
        fh.write(json.dumps(obj, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8"))
    tmp.replace(OUT_DIR / f"{name}.json.gz")


def stale(t: str | None, days: float = REFRESH_DAYS) -> bool:
    if not t:
        return True
    try:
        return (date.today() - date.fromisoformat(t)).days >= days
    except ValueError:
        return True


def num(v):
    try:
        f = float(str(v).replace("%", "").strip())
        return int(f) if f.is_integer() else round(f, 2)
    except (TypeError, ValueError):
        return None


# ------------------------------------------------------------- parsing

def parse_player(o: dict | None) -> dict | None:
    if not o or not o.get("player_id"):
        return None
    g = (o.get("games") or {}).get(GAME) or {}
    act = o.get("activated_at") or ""
    return {"nick": o.get("nickname") or "", "cc": (o.get("country") or "").lower(),
            "elo": num(g.get("faceit_elo")), "lvl": num(g.get("skill_level")), "region": g.get("region") or "",
            "steam": str(o.get("steam_id_64") or g.get("game_player_id") or ""),
            "since": act[:7], "verified": bool(o.get("verified")), "t": TODAY}


def parse_rank(it: dict) -> list | None:
    pid = it.get("player_id")
    if not pid:
        return None
    return [num(it.get("position")), pid, it.get("nickname") or "", (it.get("country") or "").lower(),
            num(it.get("faceit_elo")), num(it.get("game_skill_level") or it.get("skill_level"))]


def depths(setting: str) -> dict:
    """"EU:2000,NA:600" -> {"EU": 2000, "NA": 600}"""
    return {a.strip().upper(): int(b) for a, b in (x.split(":") for x in setting.split(",") if ":" in x)}


def around(place: int) -> dict:
    """The page of a region's ranking with this place in the middle."""
    return {"offset": max(0, place - 10), "limit": 20}


def elo_at(r: dict | None):
    """The Elo on that page (the middle one), or None when the ranking doesn't go that far."""
    e = sorted(x[4] for x in (parse_rank(it) for it in (r or {}).get("items") or []) if x and x[4])
    return e[len(e) // 2] if e else None


def elo_from_places(known: list, place: int):
    """The same from [(place, Elo)] of players around there: a straight line through them. Not their middle one,
    since hardly anyone just below the place is on our lists, and it would creep up night after night."""
    near = [(math.log(p), e) for p, e in known if p and e and 0.7 * place <= p <= 1.3 * place]
    if len(near) < 10 or len({x for x, _ in near}) < 2:
        return None
    line = statistics.linear_regression(*zip(*near))
    return round(line.intercept + line.slope * math.log(place))


def country_rows(rows: list, bar) -> list:
    """The part of a country's ranking that's kept: everyone at the bar or above, at least COUNTRY_MIN."""
    if bar is None:
        return rows[:COUNTRY_ANY]
    return rows[:min(COUNTRY_MAX, max(COUNTRY_MIN, sum((x[4] or 0) >= bar for x in rows)))]


def parse_place(r: dict | None, pid: str):
    """(place, Elo) from one player's row in a region's ranking; either can be None."""
    if not isinstance(r, dict):
        return None, None
    me = next((it for it in r.get("items") or [] if isinstance(it, dict) and it.get("player_id") == pid), {})
    return num(me.get("position")) or num(r.get("position")) or None, num(me.get("faceit_elo"))


def parse_stats(o: dict | None) -> dict:
    lt = (o or {}).get("lifetime") or {}
    pick = lambda *ks: next((num(lt[k]) for k in ks if k in lt and num(lt[k]) is not None), None)
    return {"m": pick("Matches", "Total Matches"), "wr": pick("Win Rate %", "Win Rate"),
            "kd": pick("Average K/D Ratio", "K/D Ratio"), "hs": pick("Average Headshots %", "Headshots %"),
            "adr": pick("ADR", "Average ADR")}


def _pct(xs: list, q: float):
    """q-th percentile (0..1) of a list of numbers, linear between points."""
    xs = sorted(x for x in xs if x is not None)
    if not xs:
        return None
    i = (len(xs) - 1) * q
    lo, hi = int(i), min(int(i) + 1, len(xs) - 1)
    return round(xs[lo] + (xs[hi] - xs[lo]) * (i - lo), 1)


def day_back(n: int) -> str:
    return date.fromordinal(date.today().toordinal() - n).isoformat()


def _when(v) -> str:
    """'Match Finished At' / 'Created At' (epoch seconds or ms, or ISO text) -> YYYY-MM-DD."""
    n = num(v)
    if n:
        n = n / 1000 if n > 1e11 else n
        return datetime.fromtimestamp(n, timezone.utc).date().isoformat()
    return str(v or "")[:10]


def figures(ms: list) -> dict:
    """The form figures that can be shown for any number of matches (SAMPLES), from those matches."""
    adr, lost = [m["adr"] for m in ms if m["adr"] is not None], [m["adr"] for m in ms if not m["w"] and m["adr"] is not None]
    rounds, kills, deaths = sum(m["r"] for m in ms), sum(m["k"] for m in ms), sum(m["de"] for m in ms)

    def cv(xs):   # how much a stat swings between matches: standard deviation / mean
        xs = [x for x in xs if x is not None]
        mu = sum(xs) / len(xs) if xs else 0
        if len(xs) < 10 or not mu:
            return None
        return (sum((x - mu) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5 / mu
    cvs = [c for c in (cv(adr), cv([m["k"] / m["r"] for m in ms]), cv([m["k"] / max(m["de"], 1) for m in ms]),
                       cv([m["mk"] / m["r"] for m in ms])) if c is not None]
    return {
        "n": len(ms),                                            # 5v5 matches looked at
        "wr": round(100 * sum(m["w"] for m in ms) / len(ms)),    # win %
        "adr": _pct(adr, 0.5), "lo": _pct(adr, 0.1), "hi": _pct(adr, 0.9),   # median, worst 10%, best 10%
        "adrl": _pct(lost, 0.5) if len(lost) >= 10 else None,    # median ADR in lost matches
        "avk": round(kills / len(ms), 1),                        # kills per match, as FACEIT's own average
        "kr": round(kills / rounds, 2) if rounds else None,      # kills per round
        "kd": round(kills / deaths, 2) if deaths else None,      # kills per death
        "mk": round(100 * sum(m["mk"] for m in ms) / rounds, 1) if rounds else None,   # multi-kill rounds per 100
        # consistency (18 Dec 2026): average swing (stdev / mean) of ADR, K/R, K/D and
        # multi-kill rounds between matches; lower = steadier
        "cv": round(sum(cvs) / len(cvs), 3) if len(cvs) == 4 else None,
    }


def matches_of(o: dict | None) -> list:
    """The 5v5 matches in the answer from /players/{id}/games/cs2/stats, with what the figures need."""
    ms = []
    for it in (o or {}).get("items") or []:
        s = it.get("stats") if isinstance(it, dict) and isinstance(it.get("stats"), dict) else {}
        mode = str(s.get("Game Mode") or "5v5").lower()
        if "5v5" not in mode:
            continue
        rounds = num(s.get("Rounds"))
        if not rounds:
            continue
        mk = sum(num(s.get(k)) or 0 for k in ("Double Kills", "Triple Kills", "Quadro Kills", "Penta Kills"))
        ms.append({"d": _when(s.get("Match Finished At") or s.get("Created At")), "w": str(s.get("Result")) == "1",
                   "adr": num(s.get("ADR")), "k": num(s.get("Kills")) or 0, "de": num(s.get("Deaths")) or 0, "hs": num(s.get("Headshots")) or 0,
                   "r": rounds, "mk": mk, "map": s.get("Map") or "", "id": s.get("Match Id") or ""})
    return ms


# Who queues together (29 Dec 2026, asked for by a user of the site): from the answers the form is read from, so no calls of its own.
# Two players in the same match with the same result were on the same side. At this level the same names also meet by chance, about as
# often against each other as together, while those who queue together never meet: so together has to be PAIR_ODDS times against.
PAIR_MIN, PAIR_ODDS, PAIR_DAYS = 20, 4, 45      # matches together of the last 100 each; the last one within so many days


def add_matches(met: dict, pid: str, ms: list) -> None:
    """Remembers for this run who was in which match (a best of three is one match id with several maps)."""
    for m in ms:
        if m["id"]:
            met.setdefault((m["id"], m["map"]), []).append((pid, m["w"], m["adr"], m["k"], m["de"], m["d"]))


def queue_pairs(met: dict, read: set, old: dict, excl=frozenset()) -> dict:
    """"pid pid" -> {n: matches together, w: won, last, a and b: [median ADR, K/D] of each in those matches, t}.
    Only these sums are kept, never the matches (FACEIT terms 5.4). Pairs where both were read now are counted anew, the others stay
    for 60 days."""
    side, against = defaultdict(int), defaultdict(int)
    for L in met.values():
        for i, x in enumerate(L):
            for y in L[i + 1:]:
                (side if x[1] == y[1] else against)[(x[0], y[0]) if x[0] < y[0] else (y[0], x[0])] += 1
    keep = {k: [] for k, n in side.items() if n >= PAIR_MIN and n >= PAIR_ODDS * against.get(k, 0) and not excl & set(k)}
    for L in met.values():
        for i, x in enumerate(L):
            for y in L[i + 1:]:
                a, b = (x, y) if x[0] < y[0] else (y, x)
                if x[1] == y[1] and (a[0], b[0]) in keep:
                    keep[a[0], b[0]].append((a, b))

    def own(ms):
        adr, deaths = [m[2] for m in ms if m[2] is not None], sum(m[4] for m in ms)
        return [_pct(adr, .5), round(sum(m[3] for m in ms) / deaths, 2) if deaths else None]
    out = {}
    for k, ps in old.items():
        two = set(k.split())
        if not two <= read and not two & excl and (ps.get("t") or "") >= day_back(60):
            out[k] = ps
    for (a, b), ms in keep.items():
        last = max(x[5] for x, _ in ms)
        if last >= day_back(PAIR_DAYS):
            out[f"{a} {b}"] = {"n": len(ms), "w": sum(x[1] for x, _ in ms), "last": last, "a": own([x for x, _ in ms]), "b": own([y for _, y in ms]), "t": TODAY}
    return out


def parse_form(o: dict | None) -> dict:
    """Summary figures from a player's last FORM_N matches (/players/{id}/games/cs2/stats gives 100;
    the rest only count towards how many there were in 30 days). 50 since 23 Dec 2026 (Tim: "align the stats and
    how many matches they are determined on"), 30 since 29 Dec 2026, like FACEIT's own averages. Impact and opponents stay at 50:
    opening duels won say little from fewer.
    Only these figures are kept, never the matches themselves (FACEIT terms 5.4).
    Fields confirmed by the sample run of 18 Dec 2026."""
    ms = matches_of(o)
    if not ms:
        return {"n": 0, "last": "", "t": TODAY}
    ms.sort(key=lambda m: m["d"], reverse=True)          # newest first
    if ms[0]["d"] < day_back(ACTIVE_DAYS):               # not playing now: no figures, only when it was
        return {"n": 0, "last": ms[0]["d"], "t": TODAY}
    since30 = date.fromordinal(date.today().toordinal() - 30).isoformat()
    n30, ids = sum(1 for m in ms if m["d"] >= since30), [m for m in ms if m["id"]][:DETAIL_N]
    samples = {str(k): figures(ms[:k]) for k in SAMPLES}
    adr = [m["adr"] for m in ms[:TREND_N] if m["adr"] is not None]
    ms = ms[:FORM_N]
    recent, before = adr[:20], adr[20:]
    kills = sum(m["k"] for m in ms)
    maps = Counter(m["map"] for m in ms if m["map"])
    mean = lambda xs: sum(xs) / len(xs) if xs else None
    trend = round(mean(recent) - mean(before), 1) if len(recent) >= 15 and len(before) >= 20 else None
    return {
        **figures(ms),                                           # from up to FORM_N matches
        "samples": samples,                                      # the same from the last SAMPLES matches
        "w": FORM_N,                                             # so older figures from another stretch are redone
        "n30": n30,                                              # matches in the last 30 days (100 = 100 or more)
        "tr": trend,                                             # ADR last 20 minus the matches before
        "hs": round(100 * sum(m["hs"] for m in ms) / kills) if kills else None,
        "maps": sum(1 for c in maps.values() if c >= 5),         # maps played 5+ times
        "first": ms[-1]["d"], "last": ms[0]["d"], "t": TODAY,
        "ids": [m["id"] for m in ids],                           # for the detail step; not shown
        "idd": [m["d"] for m in ids],                            # and the day of each
    }


DETAIL_SUMS = ("Kills", "Entry Count", "Entry Wins", "1v1Count", "1v1Wins", "1v2Count", "1v2Wins",
               "Utility Damage", "Enemies Flashed", "Flash Count", "Flash Successes", "Sniper Kills")


# after those, from the same answer (20 Dec 2026): maps won, deaths, rounds with 2+ kills, damage, and
# rounds and damage in lost maps. Only used split by the opponents' Elo: the form step has them for all matches
# The last eight are for consistency: ADR, kills a round, K/D and multi-kills a round added up, and their squares
EXTRA_SUMS = ("won", "deaths", "multi", "damage", "lost_rounds", "lost_damage", "adr", "kr", "kd", "mr", "adr2", "kr2", "kd2", "mr2")
MULTI = ("Double Kills", "Triple Kills", "Quadro Kills", "Penta Kills")


def match_sums(m: dict | None, pids) -> dict:
    """What the wanted players did in one match (/matches/{id}/stats, fields confirmed
    18 Dec 2026): {player: [maps, rounds, *DETAIL_SUMS, *EXTRA_SUMS]}. The match itself isn't kept."""
    out = {}
    for rd in (m or {}).get("rounds") or []:
        for tm in rd.get("teams") or []:
            for pl in tm.get("players") or []:
                if pl.get("player_id") not in pids:
                    continue
                st = pl.get("player_stats") or {}
                n = num((rd.get("round_stats") or {}).get("Rounds")) or 0
                res = st.get("Result") if st.get("Result") is not None else (tm.get("team_stats") or {}).get("Team Win")
                adr, k, de, mk = num(st.get("ADR")) or 0, num(st.get("Kills")) or 0, num(st.get("Deaths")) or 0, sum(num(st.get(x)) or 0 for x in MULTI)
                won, dmg, each = int(str(res) == "1"), round(adr * n), [adr, k / n if n else 0, k / max(de, 1), mk / n if n else 0]
                row = [1, n] + [num(st.get(k)) or 0 for k in DETAIL_SUMS] + [
                    won, de, mk, dmg, 0 if won else n, 0 if won else dmg] + each + [x * x for x in each]
                out[pl["player_id"]] = add_up([out.get(pl["player_id"]), row])
    return out


# The strength of the opponents (20 Dec 2026, Tim: "add opponent elo and ADR vs. strong opponents", "choose only
# against above x elo and that adjusts the stats"). /matches/{id} has a "rating" for each team. FACEIT's
# documentation doesn't say what it is, so ratings_are_elo() compares it with what's known before any is used.
OPP_STEP = 100                # the sums are split by the opponents' average Elo, in steps of this
ADR_STEP = 2                  # how many matches at which ADR, in steps of this: for the typical match and the bad games
OPP_SEEN = (500, 8000)        # a team rating outside this isn't an Elo
OPP_CHECK = 20                # fewer matches than this can't tell whether it's an Elo


def match_ratings(m: dict | None, pids) -> dict:
    """{wanted player: (own team's rating, the opponents')} from /matches/{id}; None when there isn't one."""
    teams = [t for t in ((m or {}).get("teams") or {}).values() if isinstance(t, dict)]
    if len(teams) != 2:
        return {}
    rate = []
    for t in teams:
        v = num((t.get("stats") or {}).get("rating"))
        rate.append(v if v is not None and OPP_SEEN[0] <= v <= OPP_SEEN[1] else None)
    return {pl["player_id"]: (rate[i], rate[1 - i]) for i, t in enumerate(teams) for pl in t.get("roster") or []
            if isinstance(pl, dict) and pl.get("player_id") in pids}


def spread(xs: list, n: int) -> list:
    """n of them, evenly from first to last; all of them when there aren't more."""
    return xs if len(xs) <= n else [xs[i * len(xs) // n] for i in range(n)]


def ratings_are_elo(pairs: list) -> bool:
    """pairs: (own team's rating, the player's own Elo). Matchmaking puts players of about the same Elo
    together, so an average Elo lies near the player's. Most matches must have a rating, too."""
    have = sorted(r - e for r, e in pairs if r is not None and e)
    return len(pairs) >= OPP_CHECK and len(have) >= 0.7 * len(pairs) and abs(have[len(have) // 2]) <= 700


def split_by_opponent(rows: list) -> dict:
    """[(opponents' Elo or None, sums of one match)] -> {Elo step: {"s": [*sums, opponents' Elo added up],
    "w" and "l": {ADR step: how many won and lost matches}}}"""
    out, at = {}, 2 + len(DETAIL_SUMS) + EXTRA_SUMS.index("adr")
    for e, s in rows:
        if e is not None and s:
            b = out.setdefault(str(int(e // OPP_STEP) * OPP_STEP), {"s": None, "w": {}, "l": {}})
            b["s"] = [round(x, 4) for x in add_up([b["s"], list(s) + [round(e) * s[0]]])]
            h, a = b["w" if 2 * s[2 + len(DETAIL_SUMS)] > s[0] else "l"], str(int(s[at] / s[0] // ADR_STEP) * ADR_STEP)
            h[a] = h.get(a, 0) + s[0]
    return out


def add_up(rows: list) -> list:
    return [sum(x) for x in zip(*(r for r in rows if r))] or [0] * (2 + len(DETAIL_SUMS))


def sum_detail(chunks: list) -> dict:
    """The figures shown, from the sums of a player's matches. Only sums are kept, never the matches."""
    t = dict(zip(("maps", "rounds") + DETAIL_SUMS, add_up([c["s"] for c in chunks])))
    r, pct = t["rounds"], lambda a, b: round(100 * a / b) if b else None
    if not t["maps"] or not r:
        return {"maps": 0, "t": TODAY, "c": chunks}
    cn = t["1v1Count"] + t["1v2Count"]
    return {
        "maps": t["maps"], "rounds": r,
        "op": round(100 * t["Entry Count"] / r, 1),               # opening duels taken per 100 rounds
        "opw": pct(t["Entry Wins"], t["Entry Count"]),             # opening duels won %
        "cl": pct(t["1v1Wins"] + t["1v2Wins"], cn), "cln": cn,     # 1v1 + 1v2 clutches won %, how many
        "ud": round(t["Utility Damage"] / r, 1),                   # utility damage per round
        "ef": round(t["Enemies Flashed"] / r, 2),                  # enemies flashed per round
        "fs": pct(t["Flash Successes"], t["Flash Count"]),         # flashes that blinded someone %
        "awp": pct(t["Sniper Kills"], t["Kills"]),                 # share of kills with a sniper %
        "t": TODAY, "c": chunks,
    }


def parse_last(o: dict | None) -> str:
    items = (o or {}).get("items") or []
    if not items:
        return ""
    ts = items[0].get("finished_at") or items[0].get("started_at")
    try:
        ts = float(ts)
        if ts > 1e12:   # milliseconds
            ts /= 1000
        return datetime.fromtimestamp(ts, tz=timezone.utc).date().isoformat()
    except (TypeError, ValueError):
        return ""


# --------------------------------------------------------------- inputs

def liquipedia_people():
    """Liquipedia profiles with their FACEIT id, Steam ID or FACEIT nickname links."""
    f = LP_DIR / "player.json.gz"
    if not f.exists():
        sys.exit("No Liquipedia player table yet (data/liquipedia/player.json.gz). Run the Liquipedia fetch first.")
    with gzip.open(f, "rt", encoding="utf-8") as fh:
        rows = json.load(fh)
    people = {}
    for p in rows:
        if p.get("namespace", 0) != 0:
            continue
        links = p.get("links") if isinstance(p.get("links"), dict) else {}
        fid = UUID.search(links.get("faceitdb") or "")
        steam = [m.group(1) for m in (STEAM.search(links.get(k) or "") for k in ("steam64ID", "steam64ID2")) if m]
        fnick = (links.get("faceit") or "").rstrip("/").split("/players/")[-1] if "/players/" in (links.get("faceit") or "") else ""
        people[p["pagename"]] = {"fid": fid.group(0) if fid else "", "steam": steam, "fnick": fnick,
                                 "active": (p.get("status") or "").lower() == "active",
                                 "player": (p.get("type") or "").lower() == "player",
                                 "region": p.get("region") or "", "nat": p.get("nationality") or "",
                                 "birth": p.get("birthdate") or ""}
    return people


def map_players():
    """[(key, nick, cc, page)] for every player on the map."""
    if not MAP_DATA.exists():
        return []
    d = json.loads(MAP_DATA.read_text(encoding="utf-8"))
    return [(n[14] or f"nick:{n[0]}|{n[1]}", n[0], n[1], n[14]) for n in d["nodes"]]


def young(birth: str, max_age: int = 23) -> bool:
    try:
        b = date.fromisoformat(birth[:10])
    except ValueError:
        return False
    return b.year > 1900 and (date.today() - b).days / 365.25 <= max_age


# ----------------------------------------------------------------- runs

def run_full(client: Client) -> dict:
    people = liquipedia_people()
    mp = map_players()
    links = load("links", {})          # key -> {"pid", "how", "t"} for links that needed a call
    players = load("players", {})      # pid -> parsed player
    rankings = load("rankings", {"regions": {}, "countries": {}})
    details = load("details", {})      # pid -> stats + last match
    elo = load("elo", {})              # pid -> [[date, elo], ...]
    form = load("form", {})            # pid -> summary of the last FORM_N matches (talents' form)
    ranks = load("ranks", {})          # pid -> place in the region for those outside the lists {"pos", "t"}; pos None = not ranked this season
    queues = load("pairs", {})          # who queues together often, and how they do (queue_pairs)
    detail = load("detail", {})        # pid -> opening duels, clutches, utility, AWP from single matches
    teams = load("teams", {})          # pid -> the FACEIT teams they're in, only for pros whose teammate has no account
    done = Counter()
    # Every account is trimmed here, also those that dropped out of the rankings and aren't read again.
    elo_from = date.fromordinal(date.today().toordinal() - ELO_KEEP_DAYS).isoformat()
    elo = {pid: kept for pid, hist in elo.items() if (kept := [h for h in hist if h[0] >= elo_from])}

    # Elo from an earlier season can't be compared with this one's (see faceit_season.py). A player
    # who isn't ranked this season still shows last season's number, so drop readings like that.
    start = season_start(rankings, date.today())
    inlist = listed(rankings, start)
    for pid in [p for p in elo if p not in inlist and not (ranks.get(p, {}).get("t", "") > start and ranks[p].get("pos"))]:
        elo[pid] = [h for h in elo[pid] if h[0] <= start]
        if not elo[pid]:
            del elo[pid]

    def note_elo(pid, value):
        """Only for Elo we know is this season's. The rankings are read every night, but one reading
        a week is enough: the newest replaces the one before until that one is a week old."""
        if value is None:
            return
        hist = elo.setdefault(pid, [])
        if hist and (hist[-1][0] == TODAY or len(hist) > 1 and hist[-2][0] > max(day_back(int(REFRESH_DAYS)), start)):
            hist[-1] = [TODAY, value]
        else:
            hist.append([TODAY, value])

    def note_rank(items):
        """A ranking row is as fresh as the player's own page: keep Elo and level from it."""
        for _, pid, _, _, value, lvl in items:
            note_elo(pid, value)
            if pid in players and value is not None:
                players[pid]["elo"] = value
                players[pid]["lvl"] = lvl if lvl is not None else players[pid].get("lvl")

    def flush():
        save("links", links); save("players", players); save("rankings", rankings)
        save("details", details); save("elo", elo); save("form", form); save("detail", detail); save("ranks", ranks); save("teams", teams); save("pairs", queues)

    def keep(raw):
        p = parse_player(raw)
        if p:
            players[raw["player_id"]] = p
            done["players"] += 1
        return p

    def fetch_player(pid):
        return keep(client.get(f"/players/{pid}"))

    hand = by_hand()       # data/accounts.csv, confirmed by a person

    def resolved(key):
        """FACEIT id for a map player or Liquipedia page, from links needing no call first."""
        if hand.get(key, {}).get("faceit_id"):
            return hand[key]["faceit_id"]
        page = key if not key.startswith("nick:") else ""
        if page and people.get(page, {}).get("fid"):
            return people[page]["fid"]
        return (links.get(key) or {}).get("pid")

    stopped, opp_check = "", None
    def down() -> int:
        """Answers that failed on FACEIT's side (not "there is no such thing")."""
        return sum(n for k, n in client.errors.items() if k not in (400, 404))

    try:
        # 1. Rankings: cheap, and they are the radar's pool of players
        for region, depth in depths(REGION_TOP).items():
            cur = rankings["regions"].get(region) or {}
            if not stale(cur.get("t"), RANK_DAYS):
                continue
            items, was = [], down()
            for off in range(0, depth, PAGE):
                r = client.get(f"/rankings/games/{GAME}/regions/{region}", {"offset": off, "limit": PAGE})
                rows = [x for x in (parse_rank(it) for it in (r or {}).get("items") or []) if x]
                items += rows
                if len(rows) < PAGE:
                    break
            if down() > was:
                continue   # a page is missing: keep the last ranking, or those on it would look unranked
            if region == "EU" and find_reset(rankings, items, TODAY):
                start = season_start(rankings, date.today())
                print(f"  The top of the ranking has fallen: a new season started after {start}", flush=True)
            rankings["regions"][region] = {"t": TODAY, "items": items}
            note_rank(items)
            done["ranking pages"] += 1
            print(f"  Ranking {region}: {len(items)} players", flush=True)
        save("rankings", rankings); save("elo", elo)

        # The Elo a country's players need, per region. If FACEIT won't give that page of the ranking, it's worked out
        # from the players whose place we know (3b asks for it weekly)
        bars, began = {}, season_start(rankings, date.today())
        def bar(region):
            if region not in bars:
                to = depths(COUNTRY_TO).get(region)
                e = elo_at(client.get(f"/rankings/games/{GAME}/regions/{region}", around(to))) if to else None
                if e is None and to:
                    e = elo_from_places([(ranks[it[1]].get("pos"), it[4]) for b in rankings["countries"].values()
                                         if b.get("region") == region and (b.get("t") or "") > began for it in b.get("items") or []
                                         if (ranks.get(it[1], {}).get("t") or "") > began], to)
                bars[region] = e
                print(f"  Countries in {region}: " + (f"everyone from {e} Elo, about place {to}" if e is not None else f"the top {COUNTRY_ANY} of each"), flush=True)
            return bars[region]

        # which FACEIT region each country plays in: linked players first, Liquipedia next
        seen = {}
        for k, nick, cc, page in mp:
            pid = resolved(k)
            if pid and players.get(pid, {}).get("region"):
                seen.setdefault(cc, Counter())[players[pid]["region"]] += 1
        lp_region = {}
        countries = sorted({cc for _, _, cc, _ in mp if cc and cc != "xx"})
        nat_region = Counter()
        for k, nick, cc, page in mp:
            if page in people and people[page]["region"]:
                lp_region.setdefault(cc, Counter())[people[page]["region"]] += 1
        for cc in countries:
            cur = rankings["countries"].get(cc) or {}
            if not stale(cur.get("t"), RANK_DAYS):
                continue
            if cc in seen and sum(seen[cc].values()) >= 3:
                tries = [seen[cc].most_common(1)[0][0]]
            else:
                lpr = lp_region.get(cc, Counter()).most_common(1)
                tries = [LP_TO_FACEIT.get(lpr[0][0], "EU") if lpr else "EU"]
            tries += [r for r in ("EU", "NA", "SA", "SEA", "OCE") if r not in tries][:1]
            bar(tries[0])        # first, so that no answer here isn't taken for a missing page of the country's
            items, used, was = [], "", down()
            for region in tries:
                items = []
                for off in range(0, COUNTRY_MAX, PAGE):
                    r = client.get(f"/rankings/games/{GAME}/regions/{region}", {"country": cc, "offset": off, "limit": PAGE})
                    rows = [x for x in (parse_rank(it) for it in (r or {}).get("items") or []) if x]
                    items += rows
                    if len(rows) < PAGE or bar(region) is None or len(country_rows(items, bar(region))) < len(items):
                        break
                if items:
                    used = region
                    break
            if down() > was:
                continue
            note_rank(items)       # also those who aren't kept: a pro's Elo is as fresh from here as from their page
            rankings["countries"][cc] = {"t": TODAY, "region": used, "items": country_rows(items, bar(used) if used else None)}
            done["country rankings"] += 1

        # 1b. Europe's ranking for every flag that wasn't read there above, down to the same Elo. No best ten here:
        # these are players in Europe with an unusual flag, not a country's own. Kept beside the country's own as "jp/EU"
        own = {cc for cc in countries if (rankings["countries"].get(cc) or {}).get("region") == "EU"}
        for cc in own:
            rankings["countries"].pop(f"{cc}/EU", None)     # it's read as a country's own now
        flags = {it[3] for it in (rankings["regions"].get("EU") or {}).get("items") or [] if it[3]}
        if stale(rankings.get("flags"), RANK_DAYS):
            for cc in sorted((set(FLAGS) | flags | set(countries)) - own - {"xx"}):
                key = f"{cc}/EU"
                if bar("EU") is None:
                    break              # the first days of a season: 100 from each of 200 flags would mostly be beginners
                items, was = [], down()
                for off in range(0, COUNTRY_MAX, PAGE):
                    r = client.get(f"/rankings/games/{GAME}/regions/EU", {"country": cc, "offset": off, "limit": PAGE})
                    rows = [x for x in (parse_rank(it) for it in (r or {}).get("items") or []) if x]
                    items += [x for x in rows if (x[4] or 0) >= bar("EU")]
                    if len(rows) < PAGE or (rows[-1][4] or 0) < bar("EU"):
                        break
                if down() > was:
                    continue
                note_rank(items)
                rankings["countries"][key] = {"t": TODAY, "region": "EU", "items": items}
                done["other flags in Europe"] += len(items)
            rankings["flags"] = TODAY
        save("rankings", rankings); save("elo", elo)

        # 2. Links that need a call: Steam ID, FACEIT nickname, then name search
        targets = {}   # key -> (nick, cc, page) for map players and active Liquipedia players
        for k, nick, cc, page in mp:
            targets[k] = (nick, cc, page)
        for page, pg in people.items():
            if pg["active"] and pg["player"] and page not in targets:
                targets[page] = (page.split("_(")[0].replace("_", " "), "", page)
        on_map = {k for k, *_ in mp}
        for k, (nick, cc, page) in targets.items():
            if resolved(k):
                continue
            old = links.get(k)
            if old and not stale(old.get("t")):
                continue   # looked up recently without a match
            pg = people.get(page) if page else None
            pid, how = None, ""
            if pg:
                for sid in pg["steam"]:
                    r = client.get("/players", {"game": GAME, "game_player_id": sid})
                    if r and r.get("player_id"):
                        pid, how = r["player_id"], "steam"
                        keep(r)
                        break
                if not pid and pg["fnick"]:
                    r = client.get("/players", {"nickname": pg["fnick"]})
                    if r and r.get("player_id"):
                        pid, how = r["player_id"], "nickname"
                        keep(r)
            if not pid and k in on_map and cc and cc != "xx":
                # weakest link: one account with exactly this nickname in the same country
                r = client.get("/search/players", {"nickname": nick, "game": GAME, "country": cc, "offset": 0, "limit": 20})
                exact = [it for it in (r or {}).get("items") or []
                         if (it.get("nickname") or "").lower() == nick.lower() and (it.get("country") or "").lower() == cc]
                if len(exact) == 1:
                    pid, how = exact[0].get("player_id"), "name"
            links[k] = {"pid": pid, "how": how, "t": TODAY}
            done["link lookups"] += 1
            if done["link lookups"] % 100 == 0:
                flush()
        flush()

        # 2b. Pros still without an account: look in the FACEIT teams of their teammates (accounts.by_team). A trial
        # since 25 Dec 2026. One call per teammate, at most TEAM_TRY a night, and whatever goes wrong here, the run goes on
        try:
            nodes = json.loads(MAP_DATA.read_text(encoding="utf-8"))["nodes"] if MAP_DATA.exists() else []
            mates, lone = {}, {}
            for n in nodes:
                if len(n) < 23 or n[7] not in ("signed", "benched") or not n[8]:
                    continue
                k = n[14] or f"nick:{n[0]}|{n[1]}"
                pid = resolved(k) or (n[22][0] if n[22] else None)
                if pid:
                    mates.setdefault(n[8], set()).add(pid)
                else:
                    lone[k] = (n[0], n[8])
            lone = {k: v for k, v in lone.items() if len(mates.get(v[1], ())) >= 2}
            ask = sorted({pid for _, t in lone.values() for pid in mates[t]}, key=lambda pid: (teams.get(pid, {}).get("t") or "", pid))
            tried = 0
            for pid in ask:
                if tried >= TEAM_TRY or not stale(teams.get(pid, {}).get("t"), 14):
                    continue
                was = down()
                got_t = client.get(f"/players/{pid}/teams", {"offset": 0, "limit": 20})
                tried += 1
                if down() == was:
                    teams[pid] = {"t": TODAY, "in": parse_teams(got_t, GAME)}
            for pid in [p for p in teams if p != "_maybe" and p not in ask]:
                del teams[pid]
            taken = {n[22][0] for n in nodes if len(n) > 22 and n[22]} | {pg["fid"] for pg in people.values() if pg["fid"]} | {lk["pid"] for lk in links.values() if lk.get("pid")}
            found, maybe = by_team(lone, mates, {p: v["in"] for p, v in teams.items() if p != "_maybe"}, taken)
            for k, pid in found.items():
                links[k] = {"pid": pid, "how": "team", "t": TODAY}
                done["found by team"] += 1
            teams["_maybe"] = [list(x) for x in maybe]
            print(f"  FACEIT teams: {len(lone)} pros without an account have two teammates with one; {tried} teammates asked, "
                  f"{sum(bool(v['in']) for p, v in teams.items() if p != '_maybe')} of {len(ask)} are in a team; {len(found)} found, {len(maybe)} to check by hand", flush=True)
        except (BudgetSpent, RateLimited):
            raise
        except (Exception, SystemExit) as err:
            print(f"  FACEIT teams didn't work, going on without: {type(err).__name__}", flush=True)
        flush()

        # 3. Player details for everyone on the map (level, Elo, region)
        for k, *_ in mp:
            pid = resolved(k)
            if pid and stale(players.get(pid, {}).get("t"), DAILY_DAYS):
                fetch_player(pid)
                if done["players"] % 200 == 0:
                    flush()
        flush()

        map_pids = {resolved(k) for k, *_ in mp} - {None}
        ranked = {}
        for block in list(rankings["regions"].values()) + list(rankings["countries"].values()):
            for it in block.get("items") or []:
                ranked[it[1]] = max(ranked.get(it[1], 0), it[4] or 0)

        # 3b. The place in the region for everyone outside the top lists (20 Dec 2026, Tim: "we should be
        # able to update the ranking for all players"), longest ago first. It also tells whose Elo is from
        # an earlier season: a place that fits the ranking and enough matches this season means it's current.
        start = season_start(rankings, date.today())
        inlist = listed(rankings, start)
        intop = {it[1] for b in rankings["regions"].values() for it in b.get("items") or []}
        where = {it[1]: b["region"] for b in rankings["countries"].values() if b.get("region") for it in b.get("items") or [] if it[1] not in intop}
        sure = [pid for pid in where if pid in inlist]          # ranked, we just don't know where
        for pid in list(map_pids) + [pg["fid"] or (links.get(page) or {}).get("pid") for page, pg in people.items()
                                     if pg["active"] and pg["player"] and young(pg["birth"])]:
            if pid and pid not in intop and players.get(pid, {}).get("region"):
                where.setdefault(pid, players[pid]["region"])
        asked = lambda pid: ranks.get(pid, {}).get("t") or ""

        def place_due(pid):   # those without a place may finish their placement matches any day
            rk = ranks.get(pid) or {}
            return asked(pid) <= start or stale(rk.get("t"), REFRESH_DAYS if rk.get("pos") else 3)

        def ask_place(pid):
            """Their place, 0 = not ranked this season, None = no answer this time."""
            was, region = down(), where[pid]
            pos, e = parse_place(client.get(f"/rankings/games/{GAME}/regions/{region}/players/{pid}"), pid)
            if down() > was:
                return None
            end = list_end(rankings, region, start)
            e = e if e is not None else players.get(pid, {}).get("elo")
            # a place among those we have the whole list of, or an Elo that would be on it, isn't this season's
            if not pos or end and (pos < end[0] * 0.95 or e is not None and e > end[1] + ELO_SLACK):
                return 0
            if pid not in inlist:
                h = client.get(f"/players/{pid}/history", {"game": GAME, "from": epoch(start), "offset": 0, "limit": 20}) if start else None
                if down() > was:
                    return None
                if start and len((h or {}).get("items") or []) < PLACEMENTS:
                    return 0
                if pid in players and e is not None:
                    players[pid]["elo"] = e
                note_elo(pid, e)
            return int(pos)

        due = sorted((pid for pid in where if place_due(pid)), key=asked)
        tests = sorted(sure, key=lambda pid: (not place_due(pid), asked(pid)))[:RANK_TRY]
        got_place = {pid: ask_place(pid) for pid in tests} if due else {}
        trust = sum(bool(x) for x in got_place.values()) * 2 >= max(1, len(got_place))
        for pid in tests if trust else []:
            if got_place.get(pid):
                ranks[pid] = {"pos": got_place[pid], "t": TODAY}
                done["places"] += 1
        if due and not trust:
            print("  No places: players who are ranked didn't get one either, so the answers can't be used", flush=True)
        for pid in due if trust else []:
            if pid in got_place:
                continue
            at = ask_place(pid)
            if at is None or at == 0 and pid in inlist:
                continue                       # no answer, or it moved since the list was read
            ranks[pid] = {"pos": at or None, "t": TODAY}
            done["places"] += 1
            done["not ranked this season"] += not at
            if done["places"] % 500 == 0:
                flush()
                print(f"  {done['places']} places so far ({client.calls} calls)", flush=True)
        for pid in [p for p, rk in ranks.items() if (rk.get("t") or "") < day_back(60) or p in intop]:
            del ranks[pid]
        flush()

        # 4. Recent form: the last FORM_N matches of every level 10 player, pros too since 23 Dec 2026
        # (Tim: "include the pros so they get stats as well, just include them in the queue in the same way")
        # (since 19 Dec 2026; before that only 1,500, so the lower half never had any).
        # Never looked at first, then longest ago (20 Dec 2026, Tim: all players should get their turn),
        # then fastest climbers, then by Elo. One call each; it also
        # says when they last played. Only summary figures are kept.
        # Nothing more is asked for about those who asked to be left out
        excl = left_out(asked_out(), {p: [a.get("nick") or ""] for p, a in players.items()}, {p: a.get("steam") or "" for p, a in players.items()},
                        {page: (pg["fid"], pg["steam"]) for page, pg in people.items()}, links, hand)[0]

        def climb(pid):
            h = elo.get(pid) or []
            old = [x for x in h if x[0] > start and x[0] <= date.fromordinal(date.today().toordinal() - 21).isoformat() and x[1] is not None]
            return (h[-1][1] - old[0][1]) if old and h[-1][1] is not None and h[-1][0] > start else 0

        def form_due(pid):   # also when the figures are from before 20 Dec 2026, without the day of each match or SAMPLES, or from another stretch than FORM_N
            f = form.get(pid) or {}
            if f and not f.get("n"):                  # hadn't played for a while: look again now and then
                return stale(f.get("t"), DETAILS_DAYS)
            return stale(f.get("t"), DAILY_DAYS) or bool(f.get("n") and ("last" not in f or "idd" not in f or "samples" not in f or f.get("w") != FORM_N))

        cands = []
        for pid, rk_elo in ranked.items():
            if pid in excl:
                continue
            e = players.get(pid, {}).get("elo") or rk_elo
            if (e or 0) < LEVEL10:
                continue
            if form_due(pid):
                cands.append(((form.get(pid) or {}).get("t") or "", -climb(pid), -(e or 0), pid))
        for pid in map_pids - set(ranked):   # pros who aren't in any of the ranking lists we read
            pl = players.get(pid) or {}
            if pid not in excl and (pl.get("elo") or 0) >= LEVEL10 and form_due(pid):
                cands.append(((form.get(pid) or {}).get("t") or "", -climb(pid), -pl["elo"], pid))
        for page, pg in people.items():   # young Liquipedia players outside the pool
            pid = pg["fid"] or (links.get(page) or {}).get("pid")
            if (pid and pid not in map_pids and pid not in excl and pg["active"] and pg["player"] and young(pg["birth"])
                    and (players.get(pid, {}).get("lvl") or 0) >= 10 and form_due(pid)):
                cands.append(((form.get(pid) or {}).get("t") or "", -climb(pid), -(players[pid].get("elo") or 0), pid))
        gem_calls, seen_g, met, read = 0, set(), {}, set()
        try:
            for _, _, _, pid in sorted(cands):
                if pid in seen_g or gem_calls >= GEM_MAX:
                    continue
                seen_g.add(pid)
                gem_calls += 1
                was, got_f = down(), client.get(f"/players/{pid}/games/{GAME}/stats", {"offset": 0, "limit": 100})
                if down() > was:
                    done["no answer"] += 1
                    continue                       # keep the figures there are, and ask again next night
                form[pid] = parse_form(got_f)
                add_matches(met, pid, matches_of(got_f))
                read.add(pid)
                if form[pid].get("last"):
                    details.setdefault(pid, {})["last"] = form[pid]["last"]
                done["gem forms"] += 1
                if done["gem forms"] % 200 == 0:
                    flush()
                    print(f"  {done['gem forms']} gem forms so far ({client.calls} calls)", flush=True)
        finally:                               # also when the calls run out halfway
            queues = queue_pairs(met, read, queues, excl)
            met.clear()
        # forget figures for players who left the candidates long ago (no permanent copies)
        cutoff = date.fromordinal(date.today().toordinal() - 60).isoformat()
        for pid in [p for p, f in form.items() if (f.get("t") or "") < cutoff]:
            del form[pid]
        flush()

        # 4b. Single-match details (18 Dec 2026: last 10 matches of the top 300 talents; since 19 Dec
        # the last 50): every talent and pro who plays (20+ matches, 5+ in the last 30 days), one call per
        # match. Each match is fetched once and added to what's kept, so the long window costs no
        # more a week than a short one. Newest first, ten at a time. A match two of them played is one call.
        # Highest Elo first since 23 Dec 2026 (Tim: "you want the highest elo players to have stats first"); by ADR
        # before, which put those who meet weak opponents first. Ten more count as NEXT_TEN places further down,
        # so the best get theirs sooner and more of them, and the others aren't left without. Later the same day the
        # FULL_TOP highest get all DETAIL_N before the others get more (Tim: "it says 10 on most of them ... I think we need
        # more data"): with 20,000 calls a night there would never be 50 for everyone, and ten say little (80,000 since that evening).
        # For this season's matches a second call gives the opponents' Elo; older ones were played on another
        # scale. Sums from before 20 Dec 2026 don't have it ("b"): those with a match from this season are redone.
        def elo_now(pid):   # last season's number can't be compared: those come last
            pl = players.get(pid) or {}
            e = pl.get("elo") or ranked.get(pid) or 0
            return 0 if elo_is_old(pid, e, pl.get("region") or "", pl.get("t") or "", rankings, ranks, start, now_listed) else e

        now_listed = listed(rankings, start)
        top = sorted((p for p, f in form.items() if (f.get("n") or 0) >= 20 and (f.get("n30") or 0) >= 5 and f.get("ids")),
                     key=lambda p: (-elo_now(p), p))[:DETAIL_TOP]
        want, got, rated, todo = set(top), {}, {}, []
        this_season = {pid: {i for i, d in zip(form[pid]["ids"], form[pid].get("idd") or []) if d > start} for pid in top}

        def rating(mid):
            if mid not in rated:
                rated[mid] = match_ratings(client.get(f"/matches/{mid}"), want)
            return rated[mid]

        opp = True

        def counted(pid):
            return [c for c in (detail.get(pid) or {}).get("c") or [] if not opp or "b" in c or not this_season[pid] & set(c["ids"])]

        def missing(pid):
            """(matches of the last DETAIL_N already counted, the ones that aren't, newest first)"""
            ids = form[pid]["ids"][:DETAIL_N]
            have = {i for c in counted(pid) for i in c["ids"]}
            return sum(i in have for i in ids), [i for i in ids if i not in have]

        def place(pid, rank):
            """Where in the queue the next ten are. Matches that don't say how strong the opponents were (or from last
            season) don't count while there are newer ones to get: someone with nine that do shows nothing."""
            have, new = missing(pid)
            if opp and this_season[pid] & set(new):
                known = sum(b["s"][0] for c in counted(pid) if c.get("from") == start for b in c["b"].values())
                have = min(have, known) if known < OPP_NEED else have
            tens = have // CHUNK
            if rank < FULL_TOP and elo_now(pid):   # all of theirs first, ten each at a time (nobody has a known Elo right after a reset)
                return rank + FULL_TOP * tens
            return FULL_TOP * (DETAIL_N // CHUNK + 1) + rank + NEXT_TEN * tens

        # is a team's rating really its Elo? One match each of 40 spread over the whole list, every night there's something
        # to fetch. Not the first 40: the very best have nobody near their own Elo to meet, and the gap grows with the season
        if any(missing(pid)[1] for pid in top):
            pairs = []
            for pid in spread([p for p in top if this_season[p] and ranked.get(p)], 40):
                mid = next(i for i in form[pid]["ids"] if i in this_season[pid])
                pairs.append((rating(mid).get(pid, (None, None))[0], ranked[pid]))
            opp, off = ratings_are_elo(pairs), sorted(r - e for r, e in pairs if r is not None)
            opp_check = {"ok": opp, "matches": len(pairs), "with_rating": len(off), "middle_difference": off[len(off) // 2] if off else None}
            print(f"  Is a team's rating its Elo? {opp_check}", flush=True)

        for rank, pid in enumerate(top):
            if missing(pid)[1]:
                heapq.heappush(todo, (place(pid, rank), rank, pid))
        cap = getattr(client, "max_requests", None)

        def fill(keep):
            """Ten matches at a time, in turn, until only `keep` calls are left."""
            while todo and not (cap and client.calls >= cap - keep):
                _, rank, pid = heapq.heappop(todo)
                new = missing(pid)[1][:CHUNK]
                for mid in new:
                    if mid not in got:
                        got[mid] = match_sums(client.get(f"/matches/{mid}/stats"), want)
                last, now = set(form[pid]["ids"][:DETAIL_N]), set(new)
                chunks = [c for c in (detail.get(pid) or {}).get("c") or [] if last & set(c["ids"]) and not now & set(c["ids"])]
                add = {"ids": new, "s": add_up([got[m].get(pid) for m in new])}
                if opp:
                    add["b"] = split_by_opponent([(rating(m).get(pid, (None, None))[1], got[m].get(pid)) for m in new if m in this_season[pid]])
                    add["from"] = start
                detail[pid] = sum_detail(chunks + [add])
                done["talent details"] += 1
                if missing(pid)[1]:
                    heapq.heappush(todo, (place(pid, rank), rank, pid))
                if done["talent details"] % 300 == 0:
                    flush()
                    print(f"  {done['talent details']} times ten matches so far ({client.calls} calls)", flush=True)

        fill(RESERVE)
        for pid in [p for p, d in detail.items() if (d.get("t") or "") < cutoff]:
            del detail[pid]
        flush()

        # 5. Lifetime stats and last match, pros and talents alike: never fetched first, then the one
        # that's most overdue, so everyone gets their turn even when the calls run out (pros used to be
        # last and fell behind). Only level 10 accounts: the radar shows no one else
        queue = [pid for pid, elo in sorted(ranked.items(), key=lambda kv: -kv[1]) if pid not in map_pids and elo >= LEVEL10]
        for page, pg in people.items():
            pid = pg["fid"] or (links.get(page) or {}).get("pid")
            if pid and pid not in map_pids and pg["active"] and pg["player"] and young(pg["birth"]):
                queue.append(pid)
        queue += sorted(map_pids, key=lambda pid: -(players.get(pid, {}).get("elo") or 0))

        def is_slow(pid):
            return pid in ranked and pid in form and pid not in map_pids

        def due_on(pid):
            t = details.get(pid, {}).get("t")
            return date.fromisoformat(t).toordinal() + (DETAILS_DAYS if is_slow(pid) else REFRESH_DAYS) if t else 0

        queue.sort(key=due_on)   # stable: the order above holds between equals
        seen_q = set()
        for pid in queue:
            if pid in seen_q:
                continue
            seen_q.add(pid)
            # Elo, level and last match of a ranked talent come from the steps above, so
            # the account and its lifetime stats only need a look now and then
            slow = is_slow(pid)
            days = DETAILS_DAYS if slow else REFRESH_DAYS
            if not stale(details.get(pid, {}).get("t"), days):
                continue
            if stale(players.get(pid, {}).get("t"), days):
                fetch_player(pid)
            if (players.get(pid, {}).get("lvl") or 0) < 10 and (ranked.get(pid) or 0) < LEVEL10:
                continue
            was, st = down(), parse_stats(client.get(f"/players/{pid}/stats/{GAME}"))
            st["last"] = (form[pid].get("last") or details.get(pid, {}).get("last") or "") if slow \
                else parse_last(client.get(f"/players/{pid}/history", {"game": GAME, "offset": 0, "limit": 1}))
            if down() > was:
                done["no answer"] += 1
                continue                       # as with the form above
            st["t"] = TODAY
            details[pid] = st
            done["details"] += 1
            if done["details"] % 100 == 0:
                flush()
                print(f"  {done['details']} radar details so far ({client.calls} calls)", flush=True)

        # 6. What's left of the calls goes to more match details. Until 23 Dec 2026 a night stopped at about
        # 16,000 of its 20,000, because step 5 often has next to nothing due
        fill(2 * CHUNK + 10)   # ten matches take at most twice as many calls, so none are left half done
    except BudgetSpent:
        stopped = f"call budget of {MAX_REQUESTS} used"
    except RateLimited:
        stopped = "FACEIT said too many requests twice"
    finally:
        flush()

    linked = sum(1 for k, *_ in mp if resolved(k))
    how = Counter()
    for k, *_ in mp:
        if not k.startswith("nick:") and people.get(k, {}).get("fid"):
            how["liquipedia"] += 1
        elif (links.get(k) or {}).get("pid"):
            how[links[k].get("how") or "lookup"] += 1
    left = sum(1 for k, *_ in mp if not resolved(k) and stale((links.get(k) or {}).get("t")))
    summary = {
        "opponents": opp_check,
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "calls": client.calls, "stopped": stopped, "errors": dict(client.errors),
        "done": dict(done), "map_players": len(mp), "map_linked": linked, "linked_by": dict(how),
        "map_links_left_to_try": left, "ranked_accounts": len({it[1] for b in list(rankings["regions"].values()) + list(rankings["countries"].values()) for it in b.get("items") or []}),
        "places": sum(1 for r in ranks.values() if r.get("pos")), "not_ranked_this_season": sum(1 for r in ranks.values() if not r.get("pos")),
        "details": sum(1 for d in details.values() if d.get("t")), "gem_forms": sum(1 for f in form.values() if f.get("n")), "talent_details": sum(1 for d in detail.values() if d.get("maps")), "queue_pairs": len(queues),
    }
    (OUT_DIR / "_state.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    return summary


def run_sample(client: Client) -> None:
    people = liquipedia_people()
    pg = next((p for p in people.values() if p["fid"] and p["steam"] and p["active"]), None)
    if not pg:
        sys.exit("No Liquipedia player with both a FACEIT and a Steam link to test with.")
    pid, sid = pg["fid"], pg["steam"][0]
    calls = {
        "player": (f"/players/{pid}", None, parse_player),
        "player_by_steam": ("/players", {"game": GAME, "game_player_id": sid}, parse_player),
        "stats": (f"/players/{pid}/stats/{GAME}", None, parse_stats),
        "history": (f"/players/{pid}/history", {"game": GAME, "offset": 0, "limit": 1}, parse_last),
        "ranking_eu": (f"/rankings/games/{GAME}/regions/EU", {"offset": 0, "limit": 3}, lambda r: [parse_rank(i) is not None for i in (r or {}).get("items") or []]),
        "ranking_se": (f"/rankings/games/{GAME}/regions/EU", {"country": "se", "offset": 0, "limit": 3}, lambda r: [parse_rank(i) is not None for i in (r or {}).get("items") or []]),
        **{f"ranking_{k.lower()}_deep": (f"/rankings/games/{GAME}/regions/{k}", around(v), lambda r, v=v: f"{elo_at(r)} Elo around place {v}") for k, v in depths(COUNTRY_TO).items()},
        "place": (f"/rankings/games/{GAME}/regions/EU/players/{pid}", None, lambda r: [x is not None for x in parse_place(r, pid)]),
        "search": ("/search/players", {"nickname": "s1mple", "game": GAME, "offset": 0, "limit": 3}, lambda r: len((r or {}).get("items") or [])),
    }
    # field names and whether the parser finds what it needs; no values, so nothing
    # personal ends up in the public log
    for name, (path, params, parse) in calls.items():
        r = client.get(path, params)
        keys = sorted(r.keys()) if isinstance(r, dict) else type(r).__name__
        got = parse(r)
        if isinstance(got, dict):
            got = {k: v is not None and v != "" for k, v in got.items()}
        elif isinstance(got, str) and not name.endswith("_deep"):   # those are no one's in particular
            got = bool(got)
        print(f"  {name}: fields {keys}; parser finds {got}")

    # Per-match stats, for the hidden-gems plan (18 Dec 2026): which numbers FACEIT
    # gives per match (ADR, opening duels, utility, sniper kills...). Field names and
    # how many matches came back only, never values.
    r = client.get(f"/players/{pid}/games/{GAME}/stats", {"offset": 0, "limit": 100})
    items = (r or {}).get("items") or [] if isinstance(r, dict) else []
    print(f"  match_stats_list: fields {sorted(r.keys()) if isinstance(r, dict) else type(r).__name__}; "
          f"{len(items)} matches back (asked for 100)")
    if items:
        it = items[0] if isinstance(items[0], dict) else {}
        st = it.get("stats") if isinstance(it.get("stats"), dict) else it
        print(f"  match_stats_list item: fields {sorted(it.keys())}")
        print(f"  match_stats_list item stats: fields {sorted(st.keys())}")
    f = parse_form(r)
    got = {k: v is not None for k, v in f.items()}
    print(f"  form summary: finds {got}")
    # detailed stats of single matches (opening duels, utility, AWP?): up to 3 tries
    mids = [((it.get("stats") or {}).get("Match Id")) for it in items[:3] if isinstance(it, dict)]
    h = client.get(f"/players/{pid}/history", {"game": GAME, "offset": 0, "limit": 1})
    mids += [m.get("match_id") for m in (h or {}).get("items") or [] if isinstance(m, dict)]
    r = None
    for mid in [m for m in mids if m]:
        r = client.get(f"/matches/{mid}/stats")
        if isinstance(r, dict):
            break
    print(f"  match_stats_one: tried {len([m for m in mids if m])} match ids; errors so far {dict(client.errors)}")
    if not isinstance(r, dict):
        return
    # the match itself (18 Dec 2026): does it say how strong the opponents were (Elo or level)?
    m = client.get(f"/matches/{mid}")
    if isinstance(m, dict):
        fac = (m.get("teams") or {}).get("faction1") or {}
        roster = (fac.get("roster") or [{}])[0] if isinstance(fac.get("roster"), list) else {}
        print(f"  match: fields {sorted(m.keys())}")
        print(f"  match team: fields {sorted(fac.keys())}; stats {sorted((fac.get('stats') or {}).keys()) if isinstance(fac.get('stats'), dict) else type(fac.get('stats')).__name__}")
        print(f"  match player: fields {sorted(roster.keys()) if isinstance(roster, dict) else type(roster).__name__}")
        # is the rating the team's average Elo? Against what its players have now, rounded, for both teams
        for i, t in enumerate(list((m.get("teams") or {}).values())[:2]):
            now = [parse_player(client.get(f"/players/{pl.get('player_id')}")) for pl in (t.get("roster") or [])[:5]]
            now = [x["elo"] for x in now if x and x["elo"]]
            v = num((t.get("stats") or {}).get("rating"))
            print(f"  team {i + 1}: rating {v}, its players' average Elo today {round(sum(now) / len(now), -1) if now else None} ({len(now)} players)")
    rounds = r.get("rounds") or []
    print(f"  match_stats_one: fields {sorted(r.keys()) if isinstance(r, dict) else type(r).__name__}; {len(rounds)} map(s)")
    if rounds:
        rd = rounds[0]
        print(f"  match_stats_one round: fields {sorted(rd.keys())}; round_stats {sorted((rd.get('round_stats') or {}).keys())}")
        teams = rd.get("teams") or []
        if teams:
            print(f"  match_stats_one team: fields {sorted(teams[0].keys())}; team_stats {sorted((teams[0].get('team_stats') or {}).keys())}")
            pl = (teams[0].get("players") or [{}])[0]
            print(f"  match_stats_one player: fields {sorted(pl.keys())}")
            print(f"  match_stats_one player_stats: fields {sorted((pl.get('player_stats') or {}).keys())}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--mode", choices=["sample", "full"], default="full")
    mode = ap.parse_args().mode
    key = os.environ.get("FACEIT_API_KEY", "").strip()
    if not key:
        sys.exit("FACEIT_API_KEY is not set. Add it as a repository secret (Settings > Secrets and variables > Actions).")
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    client = Client(key, 50 if mode == "sample" else MAX_REQUESTS)
    print(f"FACEIT {mode} run: up to {client.max_requests} calls, {REQUEST_DELAY}s apart", flush=True)
    if mode == "sample":
        run_sample(client)
        return
    s = run_full(client)
    print(json.dumps(s, indent=2))


if __name__ == "__main__":
    main()
