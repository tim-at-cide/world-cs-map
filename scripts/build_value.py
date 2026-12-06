"""A rough estimated market value (buyout) for every signed player, for build_profiles.py.

Concept version (6 Dec 2026, Tim: "keep ranges rough, I want to show the concept now").
Real buyout fees are rarely published in Counter-Strike, so this is a rule of thumb, not a
model learned from data: a price band from the current team's Valve rank, moved by age,
role, being benched and a contract end that was announced publicly. The bands are set so
that the reported fees in data/transfers/ mostly land in them; `check()` scores that and the
page shows the result next to the estimate, misses included.

Free agents have no buyout ("free"); staff, retired and unclear players get no value.
When there are enough reported fees, replace the bands with a fitted model and keep check().
"""
from __future__ import annotations

from datetime import date

# Price band (EUR) by the current team's place in Valve's global ranking
BANDS = [
    (5, 1_000_000, 2_500_000),
    (10, 600_000, 1_500_000),
    (20, 400_000, 1_250_000),
    (30, 200_000, 700_000),
    (50, 100_000, 500_000),
    (100, 25_000, 150_000),
    (10**9, 10_000, 75_000),   # ranked below 100
]
UNRANKED = (5_000, 50_000)      # a team that isn't in Valve's ranking

# Rough numbers the ranges snap to, so the page never shows false precision
LADDER = [5e3, 10e3, 25e3, 50e3, 75e3, 100e3, 150e3, 200e3, 250e3, 300e3, 400e3, 500e3, 600e3,
          750e3, 1e6, 1.25e6, 1.5e6, 2e6, 2.5e6, 3e6, 4e6, 5e6, 6e6]


def age_factor(age: int | None) -> tuple[float, str]:
    if age is None:
        return 1.0, ""
    if age <= 20:
        return 1.4, "young"
    if age <= 23:
        return 1.15, "young"
    if age <= 27:
        return 1.0, ""
    if age <= 30:
        return 0.75, "older"
    return 0.5, "older"


def snap_down(v: float) -> int:
    return int(max([x for x in LADDER if x <= v] or [LADDER[0]]))


def snap_up(v: float) -> int:
    return int(min([x for x in LADDER if x >= v] or [LADDER[-1]]))


def band(rank: int | None, age: int | None, roles: str, benched: bool = False, months_left: int | None = None):
    """(low, high, reasons) in EUR. reasons: short codes the page puts into words."""
    lo, hi = UNRANKED if rank is None else next((a, b) for top, a, b in BANDS if rank <= top)
    why = ["rank"]
    f, tag = age_factor(age)
    if tag:
        why.append(tag)
    if "awp" in (roles or "").lower():
        f *= 1.15
        why.append("awp")
    if benched:
        f *= 0.5
        why.append("bench")
    if months_left is not None and months_left <= 12:
        f *= 0.4 if months_left <= 6 else 0.7
        why.append("end6" if months_left <= 6 else "end12")
    return snap_down(lo * f), snap_up(hi * f), why


def age_on(birth: str, when: date) -> int | None:
    try:
        b = date.fromisoformat(birth)
    except (TypeError, ValueError):
        return None
    return when.year - b.year - ((when.month, when.day) < (b.month, b.day))


def months_until(ym: str, today: date) -> int | None:
    try:
        y, m = int(ym[:4]), int(ym[5:7])
    except (TypeError, ValueError):
        return None
    return (y - today.year) * 12 + m - today.month


def check(moves, nodes_by_key: dict, rank_before) -> dict:
    """Score the bands against reported fees: for each deal with an amount, the band the
    player would have had just before the move (selling team's Valve rank then, age then).
    rank_before(team, date) -> rank or None (None when Valve's data doesn't reach back)."""
    rows = []
    for m in moves:
        c = m["c"][m["b"]] if m.get("b") is not None else None
        n = nodes_by_key.get(m.get("key"))
        if not c or c.get("lo") is None or not n or m.get("k") == "free":
            continue
        try:
            d = date.fromisoformat(m["d"][:10] if len(m["d"]) >= 10 else m["d"] + "-15")
        except ValueError:
            continue
        r = rank_before(m["fr"], d)
        if r is None:
            continue
        lo, hi, _ = band(r[0], age_on(n["birth"], d), n["roles"])
        # a fee paid for several players together is split evenly between them
        per = 1 + len(m.get("sh") or [])
        f_lo, f_hi = round(c["lo"] / per), round((c["hi"] if c.get("hi") is not None else c["lo"]) / per)
        where = "in" if f_hi >= lo and f_lo <= hi else "above" if f_lo > hi else "below"
        # [player key, nick, date, from, Valve rank then, band low, band high, fee low, fee high (per player),
        #  status, in/above/below]
        rows.append([m["key"], n["nick"], m["d"], m["fr"], r[0], lo, hi, f_lo, f_hi, c["st"], where])
    rows.sort(key=lambda x: x[2], reverse=True)
    return {"n": len(rows), "in": sum(r[-1] == "in" for r in rows), "deals": rows}
