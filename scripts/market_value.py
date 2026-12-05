"""Estimated market value: what it would cost to sign a player today, in euros, as a range.

Fees in Counter-Strike are rarely public, and the ones that are (data/transfers/fees.csv) are
too few to learn prices from directly. So the value is built in two steps:

1. Level: the prize money a player is expected to win over the next 12 months. Learned from
   every Liquipedia player-year since 2016 (yearly prize money from the player table), using
   only what was known at the start of the year: prize money in the last year and the year
   before, the team's level (prize money its players won last year), age, whether they were
   on a team or benched, and role (AWPer, IGL). Checked on 2024–2025, learning only from
   earlier years.
2. Fee: fee = A × level^B, fitted on the reported fees (one point per player and move: the
   most trusted claim, a shared fee split evenly, weighted by status: official 1, reported
   0.7, rumour 0.4). The range comes from leave-one-out errors: each fee is predicted from
   the others, and the range is set so about 70% of real fees fall inside it.

Then today's contract situation: a free agent costs no fee (the page shows what he'd be
worth under contract); a reported contract end within two years lowers the fee; benched
players go for less. scripts/build_profiles.py calls value_all(); the check is written to
docs/market-value-backtest.md.
"""
from __future__ import annotations

import math
from collections import defaultdict
from datetime import date, timedelta
from pathlib import Path

import numpy as np

from contract_model import TEMP_ROLE, player_roles, team_money

FIRST_YEAR = 2016              # first year predicted (features from the two years before)
TEST_YEARS = (2024, 2025)      # held out when checking the level model
STATUS_W = {"official": 1.0, "reported": 0.7, "rumour": 0.4}
AGE_EDGES = [(0, "a_u20"), (20, "a_20"), (23, ""), (26, "a_26"), (29, "a_29"), (32, "a_32")]
FEATS = ["le1", "le2", "lteam", "bench", "a_u20", "a_20", "a_26", "a_29", "a_32", "a_x", "awp", "igl"]
BENCH_FACTOR = 0.7             # benched players are sold for less
COVER = (0.15, 0.85)           # the range: 15th to 85th percentile of the leave-one-out errors
MIN_HALF_WIDTH = math.log(1.4) # never narrower than ÷1.4 … ×1.4
ROUGH_BELOW = 30               # fewer fee points than this: the page says "rough"
AGE_PEAK, AGE_DECAY = 25, 0.10   # fees fall ~10% a year after 25 (a prior; few fees above 27)
PRIOR_POINTS = 8               # how hard B is pulled toward 1 in the comparison, in fee points


def eby(p: dict) -> dict[int, float]:
    out = {}
    raw = (p or {}).get("earningsbyyear")
    if isinstance(raw, dict):
        for k, v in raw.items():
            try:
                out[int(k)] = float(v or 0)
            except (TypeError, ValueError):
                pass
    return out


def age_on(birth: str | None, d: date) -> float | None:
    try:
        b = date.fromisoformat((birth or "")[:10])
    except ValueError:
        return None
    return (d - b).days / 365.25


def age_feat(age: float | None) -> str:
    if age is None:
        return "a_x"
    name = ""
    for lo, f in AGE_EDGES:
        if age >= lo:
            name = f
    return name


class Level:
    """Expected prize money (USD) over the next 12 months."""

    def __init__(self, P: dict, stints_by_player: dict, today: date):
        self.P, self.S, self.today = P, stints_by_player, today
        teams = {s["team"] for sts in stints_by_player.values() for s in sts}
        self.tm = team_money(stints_by_player, P, teams)
        self.E = {page: eby(p) for page, p in P.items()}
        self.roles = {page: player_roles(p) for page, p in P.items()}

    def team_at(self, page: str, d: date):
        """(team, benched?) of the player's roster stint on day d, or (None, False)."""
        best = None
        for s in self.S.get(page, []):
            if s["type"] != "player" or not s["start"] or TEMP_ROLE.search(s["role"] or ""):
                continue
            end = s["leave"] or s["end"] or (self.today if s["current"] else None)
            if s["start"] <= d and (end is None or d < end):
                if best is None or s["start"] > best["start"]:
                    best = s
        if not best:
            return None, False
        return best["team"], bool(best.get("inactive") and best["inactive"] <= d)

    @staticmethod
    def _last12(by_year, d: date, today: date) -> tuple[float, float]:
        """Prize money in the 12 months before d and the 12 before that, from yearly totals:
        the part of d's year so far (spread evenly over the year; the data's own year is only
        so far anyway) plus the rest of the year before."""
        f = (d - date(d.year, 1, 1)).days / 365.25
        f_data = max((today - date(today.year, 1, 1)).days / 365.25, 1e-3)
        y = d.year
        # the data's own year only runs to `today`: its total so far covers f_data of the year
        sofar = lambda yy: by_year(yy) * min(1.0, f / f_data) if yy == today.year else f * by_year(yy)
        last = sofar(y) + (1 - f) * by_year(y - 1)
        prev = f * by_year(y - 1) + (1 - f) * by_year(y - 2)
        return last, prev

    def feats(self, page: str, d: date, birth: str | None) -> dict:
        """What was known on day d: prize money in the last 12 months and the 12 before, the
        team's level (its players' prize money in the last 12 months), benched, age, role."""
        team, benched = self.team_at(page, d)
        E = self.E.get(page, {})
        e1, e2 = self._last12(lambda yy: E.get(yy, 0.0), d, self.today)
        t1, _ = self._last12(lambda yy: self.tm.get((team, yy), 0.0) if team else 0.0, d, self.today)
        f = {"le1": math.log1p(e1), "le2": math.log1p(e2), "lteam": math.log1p(t1), "bench": float(benched)}
        a = age_feat(age_on(birth, d))
        if a:
            f[a] = 1.0
        for r in ("awp", "igl"):
            if r in self.roles.get(page, set()):
                f[r] = 1.0
        return f

    def rows(self, years):
        """One row per player and year: features on 1 January, the year's prize money."""
        X, yv, meta = [], [], []
        for page, E in self.E.items():
            if (self.P[page].get("type") or "player").lower() != "player" or page not in self.S:
                continue        # no roster history: the team can't be known
            birth = self.P[page].get("birthdate")
            for y in years:
                f = self.feats(page, date(y, 1, 1), birth)
                if f["le1"] == 0 and f["le2"] == 0 and f["lteam"] == 0:
                    continue        # not playing then
                X.append([f.get(k, 0.0) for k in FEATS])
                yv.append(E.get(y, 0.0))
                meta.append((page, y))
        return np.array(X), np.array(yv), meta

    def fit(self, years, lam: float = 1.0):
        """Poisson regression on dollars (log link): predicts the mean, not a shrunk middle,
        so the scale between stars and tier-2 players is kept."""
        X, y, _ = self.rows(years)
        A = np.hstack([np.ones((len(X), 1)), X])
        yk = y / 1000.0
        w = np.zeros(A.shape[1]); w[0] = math.log(max(yk.mean(), 1e-6))
        reg = lam * np.eye(A.shape[1]); reg[0, 0] = 0
        for _ in range(100):
            mu = np.exp(np.clip(A @ w, -30, 30))
            g = A.T @ (yk - mu) - reg @ w
            H = (A * mu[:, None]).T @ A + reg
            step = np.linalg.solve(H, g)
            w += step
            if np.abs(step).max() < 1e-8:
                break
        self.w, self.n = w, len(y)
        return self

    def predict(self, f: dict) -> float:
        z = self.w[0] + sum(self.w[i + 1] * f.get(k, 0.0) for i, k in enumerate(FEATS))
        return max(1000.0 * math.exp(min(z, 30)), 100.0)

    def at(self, page: str, d: date, birth: str | None) -> float:
        return self.predict(self.feats(page, d, birth))


def check_level(P, S, today) -> dict:
    """Learn from years before 2024, score 2024–2025."""
    L = Level(P, S, today).fit(range(FIRST_YEAR, TEST_YEARS[0]))
    X, y, meta = L.rows(TEST_YEARS)
    A = np.hstack([np.ones((len(X), 1)), X])
    pred = 1000.0 * np.exp(A @ L.w)
    rk = lambda v: np.argsort(np.argsort(v))
    sp = float(np.corrcoef(rk(pred), rk(y))[0, 1])
    base = np.expm1(X[:, FEATS.index("le1")])
    sp0 = float(np.corrcoef(rk(base), rk(y))[0, 1])
    earners = y >= 1000
    med = float(np.median(np.abs(np.log(pred[earners]) - np.log(y[earners]))))
    # the 100 players expected to win most: how much did they really win, against the prediction?
    top = np.argsort(-pred)[:100]
    return {"rows": len(y), "train_rows": L.n, "spearman": sp, "spearman_last_year": sp0,
            "median_factor": math.exp(med), "top100_pred": float(pred[top].sum()), "top100_real": float(y[top].sum()),
            "total_pred": float(pred.sum()), "total_real": float(y.sum()),
            "w": dict(zip(["const"] + FEATS, map(float, L.w)))}


def wquantile(v, w, q):
    o = np.argsort(v)
    v, w = np.asarray(v)[o], np.asarray(w)[o]
    c = np.cumsum(w) / w.sum()
    return float(np.interp(q, c, v))


def fit_fee(pts, prior: float | None):
    """pts: [(log level, log fee, weight)] -> (a, b) for log fee = a + b log level.
    prior None: b = 1 (fee proportional to level); else b is fitted, pulled toward 1 with the
    weight of `prior` fee points (0 = no pull)."""
    x = np.array([p[0] for p in pts]); y = np.array([p[1] for p in pts]); w = np.array([p[2] for p in pts])
    if prior is None or len(pts) < 4:
        return float(np.average(y - x, weights=w)), 1.0
    xc = x - np.average(x, weights=w)
    # b minimises sum w (y - a - b x)^2 + prior * spread * (b - 1)^2 ; a follows
    spread = float(np.average(xc ** 2, weights=w)) * w.sum() / len(w)
    num = float((w * xc * y).sum()) + prior * spread
    den = float((w * xc * xc).sum()) + prior * spread
    b = num / den
    a = float(np.average(y - b * x, weights=w))
    return a, float(b)


def fee_points(moves: list[dict], L: Level, P: dict, people: dict, eur_rate) -> list[dict]:
    """One point per player and move with a usable fee."""
    pts = []
    for m in moves:
        if m["k"] != "buyout" or m["b"] is None:
            continue
        c = m["c"][m["b"]]
        if c["lo"] is None or c["st"] not in STATUS_W:
            continue
        fee = math.sqrt(c["lo"] * c["hi"]) if c["hi"] else c["lo"] * (1.25 if c["plus"] else 1.0)
        n = 1 + len(m["sh"])
        d = date.fromisoformat(m["d"])
        birth = (P.get(m["page"]) or people.get(m["page"]) or {}).get("birthdate")
        lvl = L.at(m["page"], d - timedelta(days=1), birth)        # the day before the move
        pts.append({"page": m["page"], "nick": m["nick"], "d": m["d"], "fr": m["fr"], "to": m["to"],
                    "fee": fee / n, "n": n, "st": c["st"], "w": STATUS_W[c["st"]] / math.sqrt(n), "lvl": lvl,
                    "age": age_on(birth, d), "amt": c["amt"]})
    return pts


def loo(pts, prior, age: bool):
    """Each fee predicted from all the others: log errors."""
    errs = []
    for i, p in enumerate(pts):
        rest = [(math.log(q["lvl"]), math.log(q["fee"]) - age_off(q["age"], age), q["w"]) for j, q in enumerate(pts) if j != i]
        a, b = fit_fee(rest, prior)
        errs.append(math.log(p["fee"]) - (a + b * math.log(p["lvl"]) + age_off(p["age"], age)))
    return errs


def age_off(age: float | None, on: bool = True) -> float:
    """log of the age factor on the fee: 1 up to AGE_PEAK, then AGE_DECAY less a year."""
    if not on or age is None:
        return 0.0
    return -AGE_DECAY * max(0.0, age - AGE_PEAK)


def months_until(s: str, today: date) -> int | None:
    try:
        y, m = int(s[:4]), int(s[5:7])
    except (ValueError, IndexError):
        return None
    return (y - today.year) * 12 + (m - today.month)


def value_all(root: Path, today: date, nodes: list[dict], keys: list[str], P: dict, people: dict,
              stints_by_player: dict, moves: list[dict]) -> dict:
    """key -> [low €, high €, kind, mid €]; kind: fee (signed), free (free agent: the range is what
    he'd be worth under contract), none (not enough data). Also writes the backtest."""
    L = Level(P, stints_by_player, today).fit(range(FIRST_YEAR, today.year))   # every complete year
    check = check_level(P, stints_by_player, today)
    pts = fee_points(moves, L, P, people, None)
    variants = {}
    for name, prior, age in (("fee ∝ level (B = 1)", None, False), ("fee ∝ level, less after 25 (used if not worse)", None, True),
                             ("B fitted, pulled toward 1", PRIOR_POINTS, True), ("B fitted freely", 0.0, True)):
        e = loo(pts, prior, age) if len(pts) >= 3 else []
        w = [p["w"] for p in pts]
        variants[name] = {"prior": prior, "age": age, "errs": e,
                          "mad": wquantile(np.abs(e), w, 0.5) if e else float("inf")}
    # Nearly all reported fees are top-tier deals, so a fitted B only learns how fees vary among
    # them and says little about tier-2 and tier-3 players (a B well under 1 prices a tier-3
    # player at six figures). So the fee stays proportional to the level unless a fitted B
    # predicts the known fees clearly better: a typical miss more than 15% smaller. The age
    # factor is a prior (few reported fees for players over 27); kept unless it does worse.
    names = list(variants)
    best = min(names, key=lambda k: math.exp(variants[k]["mad"]) * (1.0 if variants[k]["prior"] is None else 1.15)
               - (1e-9 if variants[k]["age"] else 0.0))
    if variants[best]["prior"] is None and not variants[best]["age"]:
        aged = names[1]
        if math.exp(variants[aged]["mad"]) <= math.exp(variants[best]["mad"]) * 1.05:
            best = aged
    V = variants[best]
    a, b = fit_fee([(math.log(p["lvl"]), math.log(p["fee"]) - age_off(p["age"], V["age"]), p["w"]) for p in pts], V["prior"]) if pts else (0.0, 1.0)
    w = [p["w"] for p in pts]
    q_lo = min(wquantile(V["errs"], w, COVER[0]), -MIN_HALF_WIDTH) if pts else -1.0
    q_hi = max(wquantile(V["errs"], w, COVER[1]), MIN_HALF_WIDTH) if pts else 1.0
    inside = float(np.average([q_lo <= e <= q_hi for e in V["errs"]], weights=w)) if pts else 0.0

    def fee_of(lvl: float, age: float | None) -> float:
        return math.exp(a + b * math.log(lvl) + age_off(age, V["age"]))

    # players who asked not to have a value shown: Liquipedia page names, one per line
    nf = root / "data" / "transfers" / "no_value.txt"
    no_value = {x.strip().replace(" ", "_").lower() for x in nf.read_text(encoding="utf-8").splitlines()
                if x.strip() and not x.startswith("#")} if nf.exists() else set()
    out, by_kind = {}, defaultdict(int)
    for i, n in enumerate(nodes):
        page = n["page"]
        if n["status"] not in ("signed", "benched", "free") or (page or "").lower() in no_value:
            continue
        lvl = L.at(page, today, n.get("birth")) if page else None
        if lvl is None or (n["status"] == "free" and lvl < 500):
            out[keys[i]] = [None, None, "none", None]; by_kind["none"] += 1
            continue
        mid = fee_of(lvl, age_on(n.get("birth"), today))
        kind = "free" if n["status"] == "free" else "fee"
        if kind == "fee":
            c = n["contract"] or []
            if n["status"] == "benched":
                mid *= BENCH_FACTOR
            end = c[12] if len(c) > 12 else ""
            ml = months_until(end, today) if end else None
            if ml is not None and ml >= 0:
                mid *= min(1.0, 0.3 + 0.7 * ml / 24)   # fewer months left, lower fee
        r = lambda v: int(round(v, -3)) if v >= 10_000 else int(round(v, -2))
        out[keys[i]] = [r(mid * math.exp(q_lo)), r(mid * math.exp(q_hi)), kind, r(mid)]
        by_kind[kind] += 1

    write_backtest(root, today, check, pts, variants, best, a, b, q_lo, q_hi, inside, nodes, keys, out)
    stats = {"points": len(pts), "moves": len({(p["d"], p["to"], p["fr"]) for p in pts}), "model": best,
             "b": round(b, 3), "within": round(inside, 2), "median_x": round(math.exp(V["mad"]), 2) if pts else None,
             "range": [round(math.exp(q_lo), 2), round(math.exp(q_hi), 2)], "rough": len(pts) < ROUGH_BELOW,
             "level_spearman": round(check["spearman"], 2)}
    print(f"Market value: {dict(by_kind)}; fees: {len(pts)} points, model {best} (B={b:.2f}), "
          f"leave-one-out median error ×{stats['median_x']}, {inside:.0%} inside the range ×{stats['range'][0]}–×{stats['range'][1]}; "
          f"level model rank agreement {check['spearman']:.2f} (last year's prize money alone {check['spearman_last_year']:.2f})")
    return {"p": out, "stats": stats}


def eur(v: float) -> str:
    if v >= 1e6:
        return f"€{v / 1e6:.1f}M".replace(".0M", "M")
    return f"€{max(1, round(v / 1e3)):.0f}k"


def write_backtest(root, today, check, pts, variants, best, a, b, q_lo, q_hi, inside, nodes, keys, out):
    V = variants[best]
    lines = [
        "# Market value: how it's estimated and how well it does",
        "",
        f"Written by `scripts/market_value.py` on {today.isoformat()} (Liquipedia data of that day). "
        "The value is what it would cost to sign a player today, in euros, shown as a range. It's an estimate: "
        "fees in Counter-Strike are rarely confirmed and only a few are reported.",
        "",
        "## 1. Level: expected prize money over the next 12 months",
        "",
        f"A Poisson regression on dollars (so it predicts the mean, keeping the gap between stars and tier-2 players), "
        f"learned from {check['train_rows']:,} Liquipedia player-years ({FIRST_YEAR}–{TEST_YEARS[0] - 1}) and scored on "
        f"{check['rows']:,} player-years in {TEST_YEARS[0]}–{TEST_YEARS[1]} it hadn't seen. Inputs known on the day: "
        "prize money in the last 12 months and the 12 before (from yearly totals, spread evenly over the year), the "
        "team's level (its players' prize money in the last 12 months), on a team or not, benched, age group, AWPer, IGL.",
        "",
        "| Check on 2024–2025 | Result |",
        "| --- | --- |",
        f"| Rank agreement with real prize money (Spearman) | {check['spearman']:.2f} |",
        f"| Same, using last year's prize money alone | {check['spearman_last_year']:.2f} |",
        f"| Total predicted / total real | ${check['total_pred']/1e6:.1f}M / ${check['total_real']/1e6:.1f}M |",
        f"| The 100 players it expected to win most: predicted / real | ${check['top100_pred']/1e6:.1f}M / ${check['top100_real']/1e6:.1f}M |",
        f"| Typical miss for players who won $1,000+ | ×{check['median_factor']:.1f} |",
        "",
        "Weights (log scale per unit of each input; positive = more prize money): "
        + ", ".join(f"{k} {v:+.2f}" for k, v in check["w"].items() if k != "const") + ".",
        "",
        "## 2. From level to a fee",
        "",
        f"Fitted on {len(pts)} points from `data/transfers/fees.csv`: one per player and move, using the most trusted "
        "claim (a range's middle; a shared fee split evenly), weighted official 1, reported 0.7, rumour 0.4 "
        "(and less for shared fees). Each fee is predicted from all the others (leave-one-out):",
        "",
        "| Model | Typical miss (weighted median) |",
        "| --- | --- |",
    ]
    for k, v in variants.items():
        lines.append(f"| {k}{' (used)' if k == best else ''} | ×{math.exp(v['mad']):.2f} |" if v["errs"] else f"| {k} | not enough fees |")
    lines += [
        "",
        f"Used: fee = {math.exp(a):.3g} × level^{b:.2f}"
        + (f" × {math.exp(-AGE_DECAY):.2f} per year over {AGE_PEAK}" if V["age"] else "")
        + " (euros; level in dollars of prize money). "
        f"The range is ×{math.exp(q_lo):.2f} to ×{math.exp(q_hi):.2f} of the estimate; {inside:.0%} of the fees "
        "fall inside it when each is predicted from the others.",
        "",
        "| Move | Reported | Per player | Level at the move | Predicted from the others | Inside the range |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for p, e in sorted(zip(pts, V["errs"]), key=lambda t: t[0]["d"]):
        pred = p["fee"] / math.exp(e)
        lines.append(f"| {p['nick']}, {p['fr']} → {p['to']} ({p['d'][:7]}) | {p['amt']} ({p['st']}"
                     f"{', for ' + str(p['n']) if p['n'] > 1 else ''}) | {eur(p['fee'])} | ${p['lvl']:,.0f} | {eur(pred)} | "
                     f"{'yes' if q_lo <= e <= q_hi else 'no'} |")
    lines += [
        "",
        "## 3. Today",
        "",
        f"Free agents cost no fee; the page shows what they'd be worth under contract. Benched players: ×{BENCH_FACTOR}. "
        "A reported contract end lowers the fee (0.3 + 0.7 × months left / 24, at most 1); an unknown end counts "
        "as a typical contract. Staff, retired and unknown-status players get no value.",
        "",
        "Top 25 today (signed and benched players):",
        "",
        "| Player | Team | Estimate | Range |",
        "| --- | --- | --- | --- |",
    ]
    top = sorted(((out[keys[i]], n) for i, n in enumerate(nodes) if keys[i] in out and out[keys[i]][2] == "fee"),
                 key=lambda t: -t[0][3])[:25]
    for v, n in top:
        lines.append(f"| {n['nick']} | {n['now']} | {eur(v[3])} | {eur(v[0])}–{eur(v[1])} |")
    lines += [
        "",
        "## Known weak spots",
        "",
        "- Few fees, nearly all top-tier deals: lower-tier values are an extrapolation and probably too high. "
        "Every fee added to `data/transfers/fees.csv` improves it, small ones and free transfers most.",
        "- Prize money follows the team, so a strong player on a weak team is undervalued. Individual stats would help.",
        "- Contract ends are mostly unknown; asking prices, buyout clauses and salaries aren't used.",
        "- Ages and roles are today's Liquipedia values. Prize money is only known per year, so \"the last 12 months\" "
        "spreads each year's total evenly; for past moves that lets a little of the prize money won after the move in.",
    ]
    (root / "docs" / "market-value-backtest.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
