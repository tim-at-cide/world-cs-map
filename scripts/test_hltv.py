"""Who gets an HLTV link (scripts/hltv.py), on made-up players."""
from hltv import hltv_names


def row(nick, where="none", region="EU", pid=None):
    r = [""] * 29
    r[0], r[3], r[9], r[10], r[13] = nick, where, pid or nick, nick, region
    return r


def game(*five):
    return ["2026-12-01", "A", "B", 1, list(five), 50]


rows = [row("pro1", "pool"), row("ana"), row("bo"), row("once"), row("pro1", pid="copycat"), row("far", region="SA"),
        row("Caps"), row("CAPS2"), row("page", "lp"), row("nobody"), row("hidden"), row("handmade"), row("alone")]
games = [game("pro1", "ana", "bo", "far", "caps")] * 2 + [game("pro1", "once")] + [game("hidden", "ana")] * 2 + [game("caps2", "x"), game("caps2", "x"), game("alone", "y"), game("alone", "y")]
got = hltv_names(rows, {"pro1"}, games, {"hidden": "", "handmade": "HandMade"})
want = ["", "ana", "bo", "", "", "", "caps", "", "page", "", "", "HandMade", "alone"]
assert got == want, list(zip([r[9] for r in rows], got, want))
print("HLTV links: all passed")
