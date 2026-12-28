"""Checks of the estimated value's rules: python3 scripts/test_value.py"""
from build_profiles import one_place
from build_value import BANDS, band, check as score, claims, free_agent, held_rank, learn, open_top

ran = 0


def check(name, got, want):
    global ran
    ran += 1
    assert got == want, f"{name}: got {got}, wanted {want}"


check("one bad month doesn't count", held_rank(31, [17, 7, 8, 12, 26, 22, 22, 23, 13, 10, 26, 20, 31]), 10)
check("one good month doesn't either", held_rank(60, [58, 4, 61, 70]), 60)
check("two months of history: today's place", held_rank(40, [5, 5]), 40)
check("a team on the way up", held_rank(4, [23, 26, 19]), 4)
check("not ranked", held_rank(None, []), None)

check("top 5", band(3, 26, "rifle"), (1_000_000, 2_500_000, ["rank"]))
check("the usual price further down", [band(r, 26, "rifle")[:2] for r in (11, 18, 25, 40, 80, 150, None)],
      [(300_000, 1_000_000), (150_000, 750_000), (75_000, 500_000), (25_000, 300_000), (10_000, 100_000), (5_000, 50_000), (5_000, 25_000)])
for a, b in zip(BANDS, BANDS[1:]):
    assert b[1] >= a[1] * 0.2 and b[2] >= a[2] * 0.15 and b[1] < a[1] and b[2] < a[2], (a, b)
check("a few reported fees don't move the bands", learn([{"g": i, "b": 4, "w": 1, "x": 1.0} for i in range(39)])["on"], False)
check("top team: no upper end", open_top(3, ["rank", "young"]), True)
check("but not for an older player", open_top(3, ["rank", "older"]), False)
check("nor on the bench", open_top(3, ["rank", "bench"]), False)
check("nor further down", open_top(11, ["rank"]), False)
check("nor unranked", open_top(None, ["rank"]), False)

check("free agent from a top 10 team", free_agent([12, 9, 8, 7], 1, 1, 25, "rifle"), (300_000, 750_000, ["rank", "free"], 7))
check("same as on the bench", free_agent([40, 40, 40], 2, 2, 22, "awp")[:2], band(40, 22, "awp", benched=True)[:2])
check("a short stay counts by its last place", free_agent([18], 0, 0, 25, "")[3], 18)
check("worth less the longer it's been", [free_agent([18], g, g, 25, "")[1] for g in (6, 7, 13)], [400_000, 300_000, 150_000])
check("too long ago: as unranked", free_agent([3, 3, 3], 25, 25, 25, "")[3], None)
for a in (None, 18, 35):
    for g in (None, 0, 9, 99):
        lo, hi, _, _ = free_agent([], None, g, a, "")
        assert lo < hi, (a, g, lo, hi)

say = lambda kind, lo, hi=None, plus=False: {"kind": kind, "lo": lo, "hi": hi, "plus": plus}
check("nothing said", claims(1_000_000, None, []), (1_000_000, None))
check("an offer turned down lifts the low end", claims(1_250_000, None, [say("offer", 2_700_000)]), (2_500_000, None))
check("a low offer doesn't pull it down", claims(1_000_000, 2_500_000, [say("offer", 200_000)]), (1_000_000, 2_500_000))
check("an asking price is the high end", claims(400_000, 1_250_000, [say("asking", 270_000)]), (150_000, 300_000))
check("'more than' leaves it open", claims(1_000_000, 2_500_000, [say("asking", 8_900_000, None, True)]), (1_000_000, None))
check("offer above the range", claims(100_000, 500_000, [say("offer", 1_000_000)]), (1_000_000, None))
for lo, hi in (claims(a, b, r) for a, b in ((5_000, 50_000), (600_000, None)) for r in
               ([say("asking", 20_000)], [say("offer", 30_000), say("asking", 25_000)], [say("offer", 9e9)], [say("asking", 9e9)])):
    assert hi is None or lo < hi, (lo, hi)

# reported fees against the ranges: any amount the daily task can add has to get through
sold = lambda lo, hi=None: {"key": "a", "d": "2026-12-01", "fr": "Top", "to": "New", "k": "buyout", "b": 0, "c": [{"lo": lo, "hi": hi, "q": "low", "st": "reported"}]}
scored = lambda rank, *fee: [(d[6], d[10]) for d in score([sold(*fee)], {"a": {"nick": "a", "birth": "", "roles": ""}}, lambda t, d: (rank, t))["deals"]]
check("sold by a top team for less than the range", scored(3, 200_000), [(None, "below")])
check("no fee is too high for a top team", scored(3, 9_000_000), [(None, "in")])
top = band(40, None, "")[1]
check("further down there is an upper end", [scored(40, f) for f in (1, top, 9_000_000)], [[(top, "below")], [(top, "in")], [(top, "above")]])
check("0 is no amount", (scored(3, 0), scored(3, 1_000_000, 0)), ([], [(None, "in")]))
# who stands under two teams in one of Valve's tables: the team Liquipedia has the player on, else the highest ranked
two = [(22, "BC.Game"), (121, "the old five")]
assert one_place(two, lambda t: False) == two[0] and one_place(two, lambda t: True) == two[0]
assert one_place(two, lambda t: t == "the old five") == two[1] and one_place(two[1:], lambda t: False) == two[1]

print(f"{ran} checks passed")
