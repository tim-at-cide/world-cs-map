"""A rough estimated market value for every signed player and free agent, for build_profiles.py.

Concept version (6 Dec 2026, Tim: "keep ranges rough, I want to show the concept now").
Real buyout fees are rarely published in Counter-Strike, so this is a rule of thumb, not a
model learned from data: a price band from the current team's Valve rank, moved by age,
role, being benched and a contract end that was announced publicly. The bands are set so
that the reported fees in data/transfers/ mostly land in them; `check()` scores that and the
page shows the result next to the estimate, misses included.

Free agents cost no buyout, but since 22 Dec 2026 they have a value too (Tim: "maybe they should still have an estimate
value but be label free agent"): free_agent(), from the last ranked team they were on, less the longer ago that is.
Staff, retired and unclear players get no value.

Learning from reported fees (18 Dec 2026, Tim: "can't this be trained over time based on official transfer sums"):
  own_fee()  a player who was sold for a known amount: his range moves towards that fee
  learn()    every deal nudges the bands near the selling team's, but only once that predicts deals it
             hasn't seen better than the hand-set bands do (see GATE_*); until then the bands stay as they are

Changed 28 Dec 2026: the bands outside the top 10 are about half of what they were (low end x0.4, high end x0.6, and a
step of its own for 11-15 so there's no sudden drop at 10). Single fees that get reported are mostly the expensive ones,
and what teams say they paid in total is far lower: 100 Thieves about $400k for a roster, CYBERSHOKE $181,700 for every
buyout in 2.5 years. The bands are the usual price; a player many teams want can cost more.

Changed 19 Dec 2026 (review: donk cost the same as PR, and Twistzz EUR 100k-500k because FaZe had dropped to #31):
  held_rank()  the level the team has held with the player in the last 12 months, not only today's place
  open_top()   no upper end on a top-10 team: nothing here says how good the player is, so the top can't be known
  claims()     offers that were turned down and asking prices (data/transfers/prices.csv, and rumours.csv)
At 40-50 separate deals, try a fitted model (age, role, rank) against both and keep check().
"""
from __future__ import annotations

import math
from datetime import date

# Price band (EUR) by the current team's place in Valve's global ranking
BANDS = [
    (5, 1_000_000, 2_500_000),
    (10, 600_000, 1_500_000),
    (15, 300_000, 1_000_000),
    (20, 160_000, 750_000),
    (30, 80_000, 420_000),
    (50, 40_000, 300_000),
    (100, 10_000, 90_000),
    (10**9, 5_000, 45_000),    # ranked below 100
]
UNRANKED = (5_000, 25_000)      # a team that isn't in Valve's ranking

# Rough numbers the ranges snap to, so the page never shows false precision
LADDER = [5e3, 10e3, 25e3, 50e3, 75e3, 100e3, 150e3, 200e3, 250e3, 300e3, 400e3, 500e3, 600e3,
          750e3, 1e6, 1.25e6, 1.5e6, 2e6, 2.5e6, 3e6, 4e6, 5e6, 6e6, 8e6, 10e6, 15e6]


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


def band_no(rank: int | None) -> int:
    """Which band a rank falls in; an unranked team comes after the last one."""
    return len(BANDS) if rank is None else next(i for i, b in enumerate(BANDS) if rank <= b[0])


HELD_MONTHS = 3         # a place counts once the team has had it, or better, in this many monthly tables
OPEN_RANK = 10          # on teams this high the range has no upper end


def held_rank(now: int | None, past: list[int]) -> int | None:
    """The rank the price band goes by. past: the team's places in the monthly tables of the last 12 months with the
    player in the lineup. One good month isn't enough, and one bad month doesn't make the player cheap."""
    best = sorted(past)[HELD_MONTHS - 1] if len(past) >= HELD_MONTHS else None
    return min((r for r in (now, best) if r is not None), default=None)


def open_top(rank: int | None, why: list[str]) -> bool:
    """No upper end: a top team, and nothing that pulls the price down (age, bench, contract ending)."""
    return rank is not None and rank <= OPEN_RANK and not {"older", "bench", "end6", "end12"} & set(why)


CLAIM_MONTHS = 24       # how long an offer or an asking price counts


def claims(lo: int, hi: int | None, rows: list[dict]) -> tuple[int, int | None]:
    """The range with what has been said about the price (EUR), without denied claims. An offer the team turned down
    is the least it would take. An asking price is the most, unless it's "more than"."""
    offers = [r["lo"] for r in rows if r["kind"] == "offer"]
    asks = [r["hi"] or r["lo"] for r in rows if r["kind"] != "offer" and not r["plus"]]
    if any(r["kind"] != "offer" and r["plus"] for r in rows):
        hi = None
    elif asks:
        hi = snap_up(max(asks))
        lo = min(lo, snap_down(hi / 2))
    if offers:
        lo = max(lo, snap_down(max(offers)))
        if hi is not None and hi <= lo:
            hi = None
    return lo, hi


def band(rank: int | None, age: int | None, roles: str, benched: bool = False, months_left: int | None = None):
    """(low, high, reasons) in EUR. reasons: short codes the page puts into words."""
    lo, hi = UNRANKED if rank is None else BANDS[band_no(rank)][1:]
    f, why = factors(age, roles, benched, months_left)
    return snap_down(lo * f), snap_up(hi * f), ["rank"] + why


FREE_FADE = [(6, 0.5, "free"), (12, 0.35, "free6"), (10**9, 0.2, "free12")]   # months without a team like that: like the bench, then less
STANDIN_MONTHS = 3      # this many monthly tables or fewer with a team that never had the player on its roster: a stand-in
FREE_MONTHS = 24        # a ranked team longer ago than this says nothing any more


def free_agent(past: list[int], gap: int | None, idle: int | None, age: int | None, roles: str):
    """(low, high, reasons, rank used or None) in EUR: what a free agent would be worth under contract. Signing them
    costs no buyout. past: the last ranked team's places with the player in the 12 months up to the last table they
    were in, oldest first. gap: months since that table. idle: months since the last match or team, for the unranked.
    Always with an upper end: nobody is paying to keep them."""
    ranked = bool(past) and gap is not None and gap <= FREE_MONTHS
    rank = held_rank(past[-1], past) if ranked else None
    months = gap if ranked else idle
    fade, tag = next((f, t) for m, f, t in FREE_FADE if (10**9 if months is None else months) <= m)
    lo, hi = UNRANKED if rank is None else BANDS[band_no(rank)][1:]
    f, why = factors(age, roles)
    lo, hi = snap_down(lo * f * fade), snap_up(hi * f * fade)
    return lo, hi if hi > lo else int(LADDER[LADDER.index(lo) + 1]), ["rank"] + why + [tag], rank


def factors(age: int | None, roles: str, benched: bool = False, months_left: int | None = None):
    """(multiplier, reasons) for everything but the team."""
    why = []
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
    return f, why


# ---- a player's own fee
# How much his own fee counts against the band, by how sure the amount is, the day he's bought. Halves every
# OWN_HALF months, halves again once he has left the team that paid it, and is dropped under OWN_MIN.
OWN_W = {"high": 0.9, "medium": 0.6, "low": 0.35}
OWN_HALF, OWN_MIN = 24, 0.1


def snap_near(v: float) -> int:
    return int(min(LADDER, key=lambda x: abs(math.log(x / v))))


def shift(lo: float, hi: float, f: float) -> tuple[int, int]:
    """A range moved by a factor, on the round numbers; a small factor can leave it where it is."""
    a, b = snap_near(lo * f), snap_near(hi * f)
    return a, b if b > a else min([x for x in map(int, LADDER) if x > a] or [a])


def fee_of(m: dict):
    """(low, high, certainty, players it covers) of the claim shown for a move, per player; None without an amount (0 counts as none)."""
    c = m["c"][m["b"]] if m.get("b") is not None else None
    if not c or not c.get("lo") or m.get("k") != "buyout":
        return None
    per = 1 + len(m.get("sh") or [])
    return round(c["lo"] / per), round((c.get("hi") or c["lo"]) / per), c["q"], per


def day(s: str) -> date | None:
    try:
        return date.fromisoformat(s if len(s) >= 10 else s + "-15")
    except ValueError:
        return None


def own_fee(moves: list[dict], birth: str, roles: str, rng: tuple, f_now: float, today: date, still):
    """His newest known fee pulls his range towards it: (low, high, [fee low, fee high, YYYY-MM, certainty, buyer,
    low and high without it]) or None. The fee is first brought to today's age, bench and contract with the same
    multipliers as the band. still(team) -> whether he plays for that team now.
    A fee under the range is left out: it is what a smaller team got before he moved up (tN1R went from
    GUN5 for ~EUR 290k and from HEROIC for ~EUR 1.3M eight months later)."""
    best = None
    for m in moves or []:
        f, d = fee_of(m), day(m.get("d") or "")
        if f and d and d <= today and (best is None or d > best[0]):
            best = (d, f, m)
    if not best:
        return None
    d, (f_lo, f_hi, q, _), m = best
    w = OWN_W[q] * 0.5 ** ((today - d).days / 30.4 / OWN_HALF) * (1 if still(m["to"]) else 0.5)
    if w < OWN_MIN:
        return None
    worth = math.sqrt(f_lo * f_hi) * f_now / factors(age_on(birth, d), roles)[0]
    mid = math.sqrt(rng[0] * rng[1])
    if worth <= mid:
        return None
    lo, hi = shift(rng[0], rng[1], (worth / mid) ** w)
    return lo, hi, [f_lo, f_hi, d.strftime("%Y-%m"), q, m["to"], rng[0], rng[1]]


# ---- the bands, learned
LEARN_W = {"high": 1.0, "medium": 0.6, "low": 0.3}   # what a deal counts for, by how sure the amount is
LEARN_PRIOR = 4.0      # the hand-set bands count as much as this many official fees
LEARN_NEAR = 0.5       # a deal counts half for the next band, a quarter for the one after
LEARN_CAP = math.log(2.5)   # one odd deal can't pull more than this
GATE_DEALS = 40        # separate deals needed (several players for one fee = one deal). Until 28 Dec 2026 it was 12, but
                       # reported fees are mostly the expensive ones, so a handful would only pull the bands up
GATE_GAIN = 0.05       # the typical miss on unseen deals must shrink by this share


def band_factor(i: int, obs: list[dict]) -> float:
    """What the deals say band i should be multiplied by, pulled towards 1."""
    ws = [(o["w"] * LEARN_NEAR ** abs(o["b"] - i), max(-LEARN_CAP, min(LEARN_CAP, o["x"]))) for o in obs]
    return math.exp(sum(w * x for w, x in ws) / (sum(w for w, _ in ws) + LEARN_PRIOR))


def learn(obs: list[dict]) -> dict:
    """obs: per player sold {g: the deal, b: band, w: weight, x: log(fee / middle of the range before the move)}.
    Each deal is predicted from the others. on: whether the bands move; miss0 / miss1: the typical miss on unseen
    deals (1.5 = half as much again, either way) as the bands are and with the factors."""
    n, tot = len({o["g"] for o in obs}), sum(o["w"] for o in obs)
    if not tot:
        return {"on": False, "deals": 0, "need": GATE_DEALS, "miss0": None, "miss1": None, "f": [1.0] * (len(BANDS) + 1)}
    e0 = sum(o["w"] * abs(o["x"]) for o in obs) / tot
    e1 = sum(o["w"] * abs(o["x"] - math.log(band_factor(o["b"], [z for z in obs if z["g"] != o["g"]]))) for o in obs) / tot
    on = n >= GATE_DEALS and e1 <= e0 * (1 - GATE_GAIN)
    return {"on": on, "deals": n, "need": GATE_DEALS, "miss0": round(math.exp(e0), 2), "miss1": round(math.exp(e1), 2),
            "f": [round(band_factor(i, obs), 3) for i in range(len(BANDS) + 1)]}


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


def check(moves, nodes_by_key: dict, rank_before, past_ranks=lambda key, team, when: []) -> dict:
    """Score the bands against reported fees: for each deal with an amount, the range the player would have had
    just before the move (selling team's Valve rank then, age then), without his own fee and, once learn() is
    on, without this deal in the learning.
    rank_before(team, date) -> rank or None (None when Valve's data doesn't reach back).
    past_ranks(key, Valve's team name, date) -> the places for held_rank()."""
    rows, obs, tops = [], [], []
    for m in moves:
        n, fee, d = nodes_by_key.get(m.get("key")), fee_of(m), day(m.get("d") or "")
        if not n or not fee or not d:
            continue
        r = rank_before(m["fr"], d)
        if r is None:
            continue
        rank = held_rank(r[0], past_ranks(m["key"], r[1], d))
        lo, hi, why = band(rank, age_on(n["birth"], d), n["roles"])
        f_lo, f_hi, q, per = fee     # a fee paid for several players together is split evenly between them
        obs.append({"g": (m["d"], m["fr"], m["to"]), "b": band_no(rank), "w": LEARN_W[q] / per,
                    "x": math.log(math.sqrt(f_lo * f_hi) / math.sqrt(lo * hi))})
        rows.append([m["key"], n["nick"], m["d"], m["fr"], rank, lo, hi, f_lo, f_hi, m["c"][m["b"]]["st"], ""])
        tops.append(open_top(rank, why))
    fit = learn(obs)
    for row, o, top in zip(rows, obs, tops):
        if fit["on"]:
            row[5], row[6] = shift(row[5], row[6], band_factor(o["b"], [z for z in obs if z["g"] != o["g"]]))
        lo, hi, f_lo, f_hi = row[5:9]
        # [player key, nick, date, from, Valve rank held then, range low, high (null = no upper end), fee low, fee high (per player),
        #  status, in/above/below]
        if top:
            hi = row[6] = None
        row[10] = "below" if f_hi < lo else "in" if hi is None or f_lo <= hi else "above"
    rows.sort(key=lambda x: x[2], reverse=True)
    return {"n": len(rows), "in": sum(r[-1] == "in" for r in rows), "deals": rows, "fit": fit}
