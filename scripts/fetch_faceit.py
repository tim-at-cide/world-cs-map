#!/usr/bin/env python3
"""Fetch FACEIT data for Player Pool from the FACEIT Data API (v4, game cs2).

What it collects
  links     which FACEIT account belongs to which player. Most come straight from the
            FACEIT link on the player's Liquipedia profile and need no call. Otherwise
            the Steam ID on the profile is looked up, and for map players with no links
            at all, an exact nickname match in the same country (marked as weaker).
  players   level, Elo, region, country and Steam ID of every linked map player
  rankings  the top of FACEIT's ranking for each region and each country: the pool
            the talent radar looks for players outside the pro pool in
  details   lifetime stats and the date of the last match, for radar players first
  elo       one Elo reading per account per day it was seen, to show who is rising;
            readings older than ELO_KEEP_DAYS are deleted on every run
  form      summary figures from the last 100 matches of hidden-gem candidates (level 10,
            outside the pro pool, active in the last 45 days): win %, ADR and its spread,
            ADR in losses, recent trend, kills and multi-kills per round, activity. Only
            the figures are kept; dropped after 60 days without a refresh
  detail    for the top DETAIL_TOP of them by typical ADR: opening duels, clutches,
            utility and AWP share from their last DETAIL_N matches, one call per match

Modes
  sample  one call of each kind; prints the field names and what the parser reads,
          to check the key. Saves nothing: raw FACEIT responses hold personal data
  full    a refresh: each run updates whatever is older than REFRESH_DAYS, most
          important first, and stops after MAX_REQUESTS calls (or early, keeping its
          progress, if FACEIT says "too many requests"). The next run continues.

Settings (environment variables)
  FACEIT_API_KEY   required: a server-side key from the FACEIT Developer Portal
  REQUEST_DELAY    seconds between calls (default 0.25)
  MAX_REQUESTS     calls per run (default 11000)
  GEM_MAX          of them at most this many for talents' last 100 matches (default 1500)
  DETAIL_TOP       talents who get single-match details (default 300)
  DETAIL_N         ... from this many of their latest matches (default 10)
  REFRESH_DAYS     how old data may get before it is fetched again (default 6)
  REGION_TOP       ranking depth per region (default "EU:2000,NA:600,SA:600,OCE:200,SEA:400")
  COUNTRY_TOP      ranking depth per country (default 100)
  FACEIT_API_BASE  override the API address (local testing only)

FACEIT data is FACEIT's, not Liquipedia's, so it lives in data/faceit/ and is not
covered by the CC-BY-SA licence of data/liquipedia/.
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path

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
MAX_REQUESTS = _int_env("MAX_REQUESTS", 11000)
GEM_MAX = _int_env("GEM_MAX", 1500)   # calls a run for talents' last 100 matches (form)
DETAIL_TOP = _int_env("DETAIL_TOP", 300)   # talents a run who get single-match details
DETAIL_N = _int_env("DETAIL_N", 10)        # ... of their last this many matches (one call each)
ELO_KEEP_DAYS = 400   # Elo history kept per account (map/privacy.html states this number)
REFRESH_DAYS = float(os.environ.get("REFRESH_DAYS", "6") or 6)
REGION_TOP = os.environ.get("REGION_TOP", "EU:2000,NA:600,SA:600,OCE:200,SEA:400")
COUNTRY_TOP = _int_env("COUNTRY_TOP", 100)
PAGE = 100   # most rows FACEIT returns per call
LEVEL10 = 2001   # FACEIT CS2 level 10 starts at this Elo

# Liquipedia's region for a country -> the FACEIT region to ask for its ranking, used
# until enough linked players from that country show which region they play in
LP_TO_FACEIT = {"Europe": "EU", "CIS": "EU", "Middle East": "EU", "Africa": "EU",
                "North America": "NA", "South America": "SA", "Oceania": "OCE",
                "East Asia": "SEA", "Southeast Asia": "SEA", "South Asia": "SEA"}

repo = os.environ.get("GITHUB_REPOSITORY", "")
USER_AGENT = "PlayerPool/0.2" + (f" (https://github.com/{repo})" if repo else "")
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


def stale(t: str | None) -> bool:
    if not t:
        return True
    try:
        return (date.today() - date.fromisoformat(t)).days >= REFRESH_DAYS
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


def _when(v) -> str:
    """'Match Finished At' / 'Created At' (epoch seconds or ms, or ISO text) -> YYYY-MM-DD."""
    n = num(v)
    if n:
        n = n / 1000 if n > 1e11 else n
        return datetime.fromtimestamp(n, timezone.utc).date().isoformat()
    return str(v or "")[:10]


def parse_form(o: dict | None) -> dict:
    """Summary figures from a player's last 100 matches (/players/{id}/games/cs2/stats).
    Only these figures are kept, never the matches themselves (FACEIT terms 5.4).
    Fields confirmed by the sample run of 18 Dec 2026."""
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
    if not ms:
        return {"n": 0, "t": TODAY}
    ms.sort(key=lambda m: m["d"], reverse=True)          # newest first
    since30 = date.fromordinal(date.today().toordinal() - 30).isoformat()
    adr = [m["adr"] for m in ms if m["adr"] is not None]
    lost = [m["adr"] for m in ms if not m["w"] and m["adr"] is not None]
    recent, before = adr[:20], adr[20:]
    rounds = sum(m["r"] for m in ms)
    kills, deaths = sum(m["k"] for m in ms), sum(m["de"] for m in ms)
    maps = Counter(m["map"] for m in ms if m["map"])
    mean = lambda xs: sum(xs) / len(xs) if xs else None
    trend = round(mean(recent) - mean(before), 1) if len(recent) >= 15 and len(before) >= 20 else None

    def cv(xs):   # how much a stat swings between matches: standard deviation / mean
        xs = [x for x in xs if x is not None]
        if len(xs) < 10 or not mean(xs):
            return None
        mu = mean(xs)
        return (sum((x - mu) ** 2 for x in xs) / (len(xs) - 1)) ** 0.5 / mu
    cvs = [c for c in (cv(adr), cv([m["k"] / m["r"] for m in ms]), cv([m["k"] / max(m["de"], 1) for m in ms]),
                       cv([m["mk"] / m["r"] for m in ms])) if c is not None]
    return {
        "n": len(ms),                                            # 5v5 matches looked at (up to 100)
        "n30": sum(1 for m in ms if m["d"] >= since30),          # of them in the last 30 days
        "wr": round(100 * sum(m["w"] for m in ms) / len(ms)),    # win %
        "adr": _pct(adr, 0.5), "lo": _pct(adr, 0.1), "hi": _pct(adr, 0.9),   # median, worst 10%, best 10%
        "adrl": _pct(lost, 0.5) if len(lost) >= 10 else None,    # median ADR in lost matches
        "tr": trend,                                             # ADR last 20 minus the matches before
        "kr": round(kills / rounds, 2) if rounds else None,      # kills per round
        "kd": round(kills / deaths, 2) if deaths else None,      # kills per death
        "mk": round(100 * sum(m["mk"] for m in ms) / rounds, 1) if rounds else None,   # multi-kill rounds per 100
        "hs": round(100 * sum(m["hs"] for m in ms) / kills) if kills else None,
        "maps": sum(1 for c in maps.values() if c >= 5),         # maps played 5+ times
        # consistency (18 Dec 2026): average swing (stdev / mean) of ADR, K/R, K/D and
        # multi-kill rounds between matches; lower = steadier
        "cv": round(sum(cvs) / len(cvs), 3) if len(cvs) == 4 else None,
        "first": ms[-1]["d"], "t": TODAY,
        "ids": [m["id"] for m in ms if m["id"]][:DETAIL_N],      # for the detail step; not shown
    }


def parse_detail(pid: str, matches: list) -> dict:
    """Opening duels, clutches, utility and AWP from single-match stats
    (/matches/{id}/stats, one call per match; fields confirmed 18 Dec 2026).
    Only these sums are kept, never the matches."""
    t = Counter()
    for m in matches:
        for rd in (m or {}).get("rounds") or []:
            for tm in rd.get("teams") or []:
                for pl in tm.get("players") or []:
                    if pl.get("player_id") != pid:
                        continue
                    st = pl.get("player_stats") or {}
                    t["maps"] += 1
                    t["rounds"] += num((rd.get("round_stats") or {}).get("Rounds")) or 0
                    for k in ("Kills", "Entry Count", "Entry Wins", "1v1Count", "1v1Wins", "1v2Count", "1v2Wins",
                              "Utility Damage", "Enemies Flashed", "Flash Count", "Flash Successes", "Sniper Kills"):
                        t[k] += num(st.get(k)) or 0
    r, pct = t["rounds"], lambda a, b: round(100 * a / b) if b else None
    if not t["maps"] or not r:
        return {"maps": 0, "t": TODAY}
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
        "t": TODAY,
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
    form = load("form", {})            # pid -> summary of the last 100 matches (talents' form)
    detail = load("detail", {})        # pid -> opening duels, clutches, utility, AWP from single matches
    done = Counter()
    # Every account is trimmed here, also those that dropped out of the rankings and aren't read again.
    elo_from = date.fromordinal(date.today().toordinal() - ELO_KEEP_DAYS).isoformat()
    elo = {pid: kept for pid, hist in elo.items() if (kept := [h for h in hist if h[0] >= elo_from])}

    def note_elo(pid, value):
        if value is None:
            return
        hist = elo.setdefault(pid, [])
        if hist and hist[-1][0] == TODAY:
            hist[-1][1] = value
        else:
            hist.append([TODAY, value])

    def flush():
        save("links", links); save("players", players); save("rankings", rankings)
        save("details", details); save("elo", elo); save("form", form); save("detail", detail)

    def keep(raw):
        p = parse_player(raw)
        if p:
            players[raw["player_id"]] = p
            note_elo(raw["player_id"], p["elo"])
            done["players"] += 1
        return p

    def fetch_player(pid):
        return keep(client.get(f"/players/{pid}"))

    def resolved(key):
        """FACEIT id for a map player or Liquipedia page, from links needing no call first."""
        page = key if not key.startswith("nick:") else ""
        if page and people.get(page, {}).get("fid"):
            return people[page]["fid"]
        return (links.get(key) or {}).get("pid")

    stopped = ""
    try:
        # 1. Rankings: cheap, and they are the radar's pool of players
        regions = [(r.split(":")[0].strip().upper(), int(r.split(":")[1])) for r in REGION_TOP.split(",") if ":" in r]
        for region, depth in regions:
            cur = rankings["regions"].get(region) or {}
            if not stale(cur.get("t")):
                continue
            items = []
            for off in range(0, depth, PAGE):
                r = client.get(f"/rankings/games/{GAME}/regions/{region}", {"offset": off, "limit": PAGE})
                rows = [x for x in (parse_rank(it) for it in (r or {}).get("items") or []) if x]
                items += rows
                if len(rows) < PAGE:
                    break
            rankings["regions"][region] = {"t": TODAY, "items": items}
            for it in items:
                note_elo(it[1], it[4])
            done["ranking pages"] += 1
            print(f"  Ranking {region}: {len(items)} players", flush=True)
        save("rankings", rankings); save("elo", elo)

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
            if not stale(cur.get("t")):
                continue
            if cc in seen and sum(seen[cc].values()) >= 3:
                tries = [seen[cc].most_common(1)[0][0]]
            else:
                lpr = lp_region.get(cc, Counter()).most_common(1)
                tries = [LP_TO_FACEIT.get(lpr[0][0], "EU") if lpr else "EU"]
            tries += [r for r in ("EU", "NA", "SA", "SEA", "OCE") if r not in tries][:1]
            items, used = [], ""
            for region in tries:
                items = []
                for off in range(0, COUNTRY_TOP, PAGE):
                    r = client.get(f"/rankings/games/{GAME}/regions/{region}", {"country": cc, "offset": off, "limit": min(PAGE, COUNTRY_TOP - off)})
                    rows = [x for x in (parse_rank(it) for it in (r or {}).get("items") or []) if x]
                    items += rows
                    if len(rows) < min(PAGE, COUNTRY_TOP - off):
                        break
                if items:
                    used = region
                    break
            rankings["countries"][cc] = {"t": TODAY, "region": used, "items": items}
            for it in items:
                note_elo(it[1], it[4])
            done["country rankings"] += 1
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

        # 3. Player details for everyone on the map (level, Elo, region)
        for k, *_ in mp:
            pid = resolved(k)
            if pid and stale(players.get(pid, {}).get("t")):
                fetch_player(pid)
                if done["players"] % 200 == 0:
                    flush()
        flush()

        map_pids = {resolved(k) for k, *_ in mp} - {None}
        ranked = {}
        for block in list(rankings["regions"].values()) + list(rankings["countries"].values()):
            for it in block.get("items") or []:
                ranked[it[1]] = max(ranked.get(it[1], 0), it[4] or 0)

        # 4. Hidden gems (18 Dec 2026): the last 100 matches of level 10 players outside
        # the pro pool who played in the last 45 days, fastest climbers first, then by
        # Elo. One call each, at most GEM_MAX a run; only summary figures are kept.
        excl = set()
        ef = OUT_DIR / "exclude.txt"
        if ef.exists():
            excl = {x.strip().lower() for x in ef.read_text(encoding="utf-8").splitlines() if x.strip() and not x.startswith("#")}
        active_from = date.fromordinal(date.today().toordinal() - 45).isoformat()

        def climb(pid):
            h = elo.get(pid) or []
            old = [x for x in h if x[0] <= date.fromordinal(date.today().toordinal() - 21).isoformat() and x[1] is not None]
            return (h[-1][1] - old[0][1]) if old and h[-1][1] is not None else 0

        def form_due(pid):   # also when the figures are from before K/D or consistency was kept (18 Dec 2026)
            f = form.get(pid) or {}
            return stale(f.get("t")) or bool(f.get("n") and ("kd" not in f or "cv" not in f))

        cands = []
        for pid, rk_elo in ranked.items():
            if pid in map_pids or pid in excl or (players.get(pid, {}).get("nick") or "").lower() in excl:
                continue
            e = players.get(pid, {}).get("elo") or rk_elo
            if (e or 0) < LEVEL10 or (details.get(pid, {}).get("last") or "") < active_from:
                continue
            if form_due(pid):
                cands.append((-climb(pid), -(e or 0), pid))
        for page, pg in people.items():   # young Liquipedia players outside the pool
            pid = pg["fid"] or (links.get(page) or {}).get("pid")
            if (pid and pid not in map_pids and pg["active"] and pg["player"] and young(pg["birth"])
                    and (players.get(pid, {}).get("lvl") or 0) >= 10 and form_due(pid)):
                cands.append((-climb(pid), -(players[pid].get("elo") or 0), pid))
        gem_calls, seen_g = 0, set()
        for _, _, pid in sorted(cands):
            if pid in seen_g or gem_calls >= GEM_MAX:
                continue
            seen_g.add(pid)
            gem_calls += 1
            form[pid] = parse_form(client.get(f"/players/{pid}/games/{GAME}/stats", {"offset": 0, "limit": 100}))
            done["gem forms"] += 1
            if done["gem forms"] % 200 == 0:
                flush()
                print(f"  {done['gem forms']} gem forms so far ({client.calls} calls)", flush=True)
        # forget figures for players who left the candidates long ago (no permanent copies)
        cutoff = date.fromordinal(date.today().toordinal() - 60).isoformat()
        for pid in [p for p, f in form.items() if (f.get("t") or "") < cutoff or p in map_pids]:
            del form[pid]
        flush()

        # 4b. Single-match details (18 Dec 2026, Tim: last 10 matches, top 300 talents): the
        # talents with the best recent form (typical ADR, 20+ matches, 5+ in the last 30
        # days), one call per match. A match two of them played is fetched once.
        top = sorted((p for p, f in form.items() if (f.get("n") or 0) >= 20 and (f.get("n30") or 0) >= 5 and f.get("ids")),
                     key=lambda p: -(form[p].get("adr") or 0))[:DETAIL_TOP]
        got = {}
        for pid in top:
            if not stale((detail.get(pid) or {}).get("t")):
                continue
            ms = []
            for mid in form[pid]["ids"][:DETAIL_N]:
                if mid not in got:
                    got[mid] = client.get(f"/matches/{mid}/stats")
                ms.append(got[mid])
            detail[pid] = parse_detail(pid, ms)
            done["talent details"] += 1
            if done["talent details"] % 50 == 0:
                flush()
                print(f"  {done['talent details']} talent details so far ({client.calls} calls)", flush=True)
        got.clear()
        for pid in [p for p, d in detail.items() if (d.get("t") or "") < cutoff or p in map_pids]:
            del detail[pid]
        flush()

        # 5. Radar details, most promising first: ranked accounts outside the map by
        # Elo, young Liquipedia players, then map players. Only level 10 accounts: the
        # radar shows no one else
        queue = [pid for pid, elo in sorted(ranked.items(), key=lambda kv: -kv[1]) if pid not in map_pids and elo >= LEVEL10]
        for page, pg in people.items():
            pid = pg["fid"] or (links.get(page) or {}).get("pid")
            if pid and pid not in map_pids and pg["active"] and pg["player"] and young(pg["birth"]):
                queue.append(pid)
        queue += sorted(map_pids, key=lambda pid: -(players.get(pid, {}).get("elo") or 0))
        seen_q = set()
        for pid in queue:
            if pid in seen_q:
                continue
            seen_q.add(pid)
            if not stale(details.get(pid, {}).get("t")):
                continue
            if stale(players.get(pid, {}).get("t")):
                fetch_player(pid)
            if (players.get(pid, {}).get("lvl") or 0) < 10 and (ranked.get(pid) or 0) < LEVEL10:
                continue
            st = parse_stats(client.get(f"/players/{pid}/stats/{GAME}"))
            st["last"] = parse_last(client.get(f"/players/{pid}/history", {"game": GAME, "offset": 0, "limit": 1}))
            st["t"] = TODAY
            details[pid] = st
            done["details"] += 1
            if done["details"] % 100 == 0:
                flush()
                print(f"  {done['details']} radar details so far ({client.calls} calls)", flush=True)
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
        "finished_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "calls": client.calls, "stopped": stopped, "errors": dict(client.errors),
        "done": dict(done), "map_players": len(mp), "map_linked": linked, "linked_by": dict(how),
        "map_links_left_to_try": left, "ranked_accounts": len({it[1] for b in list(rankings["regions"].values()) + list(rankings["countries"].values()) for it in b.get("items") or []}),
        "details": len(details), "gem_forms": len(form), "talent_details": len(detail),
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
        elif isinstance(got, str):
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
    client = Client(key, 20 if mode == "sample" else MAX_REQUESTS)
    print(f"FACEIT {mode} run: up to {client.max_requests} calls, {REQUEST_DELAY}s apart", flush=True)
    if mode == "sample":
        run_sample(client)
        return
    s = run_full(client)
    print(json.dumps(s, indent=2))


if __name__ == "__main__":
    main()
