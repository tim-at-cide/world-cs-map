"""Which FACEIT Elo numbers can be compared with each other. Used by fetch_faceit.py and the map build.

FACEIT resets everyone's Elo when a season starts. A player keeps showing last season's number until they
have played 10 placement matches, and isn't in the ranking until then. On 20 Dec 2026 that made tired73
(5,653, from Season 9) look better than Europe's #1 (4,424, Season 10)."""
from datetime import date, datetime, timezone

# Day each season started. A reading from that day can be from before or after the reset, so only later
# ones count. Add new seasons here; one that's forgotten is found from the ranking (see find_reset).
SEASONS = [("2026-08-05", 9), ("2026-12-09", 10)]
PLACEMENTS = 10      # matches before a player gets an Elo for the season
RESET_DROP = 0.08    # the top of Europe's ranking fell 25% between Season 9 and 10; in a season it climbs
RESET_ROWS = 100
ELO_SLACK = 50       # how far above the end of a ranking someone outside it can be (it's read once a night)


def season_start(rankings: dict | None, today: date) -> str:
    known = max((d for d, _ in SEASONS if d <= today.isoformat()), default="")
    return max(known, (rankings or {}).get("reset") or "")


def season_no(start: str):
    """The season's number, or None for one that was found from the ranking."""
    return next((n for d, n in SEASONS if d == start), None)


def epoch(day: str) -> int:
    return int(datetime.fromisoformat(day).replace(tzinfo=timezone.utc).timestamp())


def find_reset(rankings: dict, items: list, today: str) -> bool:
    """Europe's ranking as it is now: has the top fallen since last time? Then a season has started."""
    top = sorted((it[4] for it in items[:RESET_ROWS] if it[4]), reverse=True)
    if len(top) < RESET_ROWS:
        return False           # hardly anyone is ranked yet, the first days of a season
    mid, was = top[len(top) // 2], rankings.get("top") or {}
    reset = bool(was.get("elo")) and mid < was["elo"] * (1 - RESET_DROP)
    if reset:
        rankings["reset"] = max(was["t"], rankings.get("reset") or "")
    rankings["top"] = {"t": today, "elo": mid}
    return reset


def listed(rankings: dict, start: str) -> set:
    """Everyone in a region's or country's ranking that was read this season: their Elo is this season's."""
    return {it[1] for kind in ("regions", "countries") for b in (rankings.get(kind) or {}).values()
            if (b.get("t") or "") > start for it in b.get("items") or []}


def list_end(rankings: dict, region: str, start: str):
    """(last place, the Elo around there) in what we have of a region's ranking this season, or None."""
    b = (rankings.get("regions") or {}).get(region) or {}
    rows = [it for it in b.get("items") or [] if it[0] and it[4]]
    if (b.get("t") or "") <= start or not rows:
        return None
    rows = sorted(rows, key=lambda it: it[0])[-21:]
    return rows[-1][0], sorted(it[4] for it in rows)[len(rows) // 2]


def elo_is_old(pid: str, elo, region: str, read: str, rankings: dict, ranks: dict, start: str, inlist: set):
    """False = this season's Elo, True = an earlier season's, None = can't tell yet."""
    if not start:
        return None
    if pid in inlist:
        return False
    rk = ranks.get(pid) or {}
    if (rk.get("t") or "") > start:
        return not rk.get("pos")
    if read and read <= start:
        return True
    end = list_end(rankings, region, start)
    if end and elo is not None and elo > end[1] + ELO_SLACK:
        return True            # would be in the ranking if the number were this season's
    return None
