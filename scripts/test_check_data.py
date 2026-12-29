"""Checks of the check: is a build with much of the data gone held back? python scripts/test_check_data.py"""
import contextlib
import gzip
import io
import json
import re
import tempfile
from pathlib import Path

from check_data import LIMITS, ROOT, count, fallen, main

fails = 0


def ok(name, good, extra=""):
    global fails
    fails += not good
    print(("ok    " if good else "FAIL  ") + name + ("" if good else f"  {extra}"))


def write(root: Path, n=1000, transfers=1000, faceit=True):
    """A small Playerpool with n players."""
    for d in ("data/liquipedia", "data/build", "map"):
        (root / d).mkdir(parents=True, exist_ok=True)
    for name, rows in (("player", n), ("squadplayer", n), ("transfer", transfers)):
        with gzip.open(root / "data" / "liquipedia" / f"{name}.json.gz", "wt") as fh:
            json.dump([{}] * rows, fh)
    keys = [f"p{i}" for i in range(n)]
    node = lambda k: [k, "se", "", "", "", "", "", "signed", "Team", *[""] * 5, k, *[""] * 6, ["", "", 0, 0, 0, 0, 0, "", "https://x"], ["id"] if faceit else []]
    row = lambda k: [k, *[""] * 23, {"n": 50} if faceit else None]
    for name, d in {"data": {"nodes": [node(k) for k in keys], "edges": [[0, 1]] * n}, "careers": {"p": {k: {"s": [["Team"]]} for k in keys}},
                    "extra": {"val": {k: [1, 2] for k in keys}}, "teams": {"t": {k: [] for k in keys}}, "lists": {"p": {k: [1] for k in keys}}, "groups": {"t": {k: [[k], [[3, 1, 1, 1, 0, 0]]] for k in keys}},
                    "market": {"transfers": [{}] * n, "fees": [{}] * n}, "radar": {"rows": [row(k) for k in keys]},
                    "opponents": {"rows": {k: [] for k in keys} if faceit else {}}, "queue": {"ids": [], "rows": [[]] * n if faceit else []}}.items():
        (root / "map" / f"{name}.json").write_text(json.dumps(d))


def run(root, **k):
    out = io.StringIO()
    with contextlib.redirect_stdout(out):
        code = main(root, **k)
    return code, out.getvalue(), json.loads((root / "data" / "build" / "counts.json").read_text())


with tempfile.TemporaryDirectory() as tmp:
    root = Path(tmp)
    write(root)
    code, _, saved = run(root)
    ok("the first time there's nothing to compare with", code == 0 and set(saved) == set(LIMITS) and set(saved.values()) == {1000}, saved)
    write(root, 970)
    ok("a few fewer is a normal day", run(root)[0] == 0)
    write(root, 1000, transfers=206)          # 22 to 26 December 2026: 79% of the transfers were lost, and nobody saw it
    code, said, saved = run(root)
    ok("most transfers gone: held back, and it says so", code == 1 and "Liquipedia transfers: 206, was 1,000" in said and "::error" in said, said)
    ok("and the counts of what's live stay", saved["Liquipedia transfers"] == 1000, saved)
    ok("the next run is held back too", run(root)[0] == 1)
    write(root, 1000, faceit=False)
    code, said, _ = run(root)
    ok("a build without FACEIT data is held back", code == 1 and "players with FACEIT: 0" in said and "recent form: 0" in said, said)
    write(root, 1010)
    ok("whole again: it goes through by itself", run(root)[0] == 0)
    write(root, 500)
    ok("a drop that's meant can be accepted", run(root)[0] == 1 and run(root, accept=True)[0] == 0 and run(root)[0] == 0)

ok("exactly the limit passes, more doesn't", not fallen({"players": 100}, {"players": 95}) and fallen({"players": 100}, {"players": 94}))

# every workflow that builds the map checks it, and saves nothing when a step has failed
for f in ("fetch-liquipedia", "fetch-valve", "fetch-faceit"):
    y = (ROOT / ".github" / "workflows" / f"{f}.yml").read_text(encoding="utf-8")
    ok(f"{f}: checked right after the build", len(re.findall(r"build_map\.py\n(?: *#.*\n)*? *python scripts/check_data\.py", y)) == y.count("python scripts/build_map.py") == 1)
    ok(f"{f}: nothing saved after a failed step", not re.search(r"always\(\)", re.search(r"- name: Save data and map to the repo\n(.*?)run: \|", y, re.S)[1]))

live = json.loads((ROOT / "data" / "build" / "counts.json").read_text(encoding="utf-8"))
ok("the counts in the repo are of everything", set(live) == set(LIMITS) and all(v for k, v in live.items() if k != "FACEIT duos"), live)   # those are counted by the night's run
print(f"{fails} FAILED" if fails else "all passed")
raise SystemExit(bool(fails))
