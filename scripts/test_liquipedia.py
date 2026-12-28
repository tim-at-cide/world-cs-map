"""Checks that a Liquipedia pull stopped by the rate limit continues without losing rows: python scripts/test_liquipedia.py"""
import re
import tempfile
from pathlib import Path

import fetch_liquipedia as fl

fails = 0


def ok(what: str, good: bool) -> None:
    global fails
    fails += not good
    print(("ok   " if good else "FAIL ") + what)


ROWS = [{"pageid": i, "pagename": f"p{i:04}", "objectname": f"o{i}"} for i in range(95)]


class Fake:
    """Liquipedia with 95 rows, ten at a time, that says stop after `calls` calls."""
    def __init__(self, calls: int):
        self.calls, self.asked = calls, []

    def get(self, table: str, params: dict) -> list:
        if not self.calls:
            raise fl.RateLimited()
        self.calls -= 1
        self.asked.append(params["offset"])
        return ROWS[params["offset"]:params["offset"] + 10]


def pull(state: dict, calls: int) -> Fake:
    client = Fake(calls)
    try:
        fl.fetch_table(client, "transfer", state)
    except fl.RateLimited:
        pass
    return client


def fresh() -> dict:
    return {"transfer": {"order": "pagename, objectname"}}


with tempfile.TemporaryDirectory() as tmp:
    fl.DATA_DIR = Path(tmp)
    fl.PARTIAL_DIR = fl.DATA_DIR / "_partial"
    part, full = fl.PARTIAL_DIR / "transfer.json.gz", fl.DATA_DIR / "transfer.json.gz"

    st = fresh()
    pull(st, 6)
    ok("a stopped pull keeps its rows and isn't done", len(fl.read_gz(part, {})) == 60 and not st["transfer"].get("done") and not full.exists())
    c = pull(st, 99)
    ok("the next run goes on from there", c.asked[0] == 60)
    ok("and saves the whole table", fl.read_gz(full, []) == ROWS and st["transfer"]["rows"] == 95)
    ok("the unfinished table is gone afterwards", not part.exists())

    full.unlink()
    st = fresh()
    pull(st, 6)
    part.unlink()
    c = pull(st, 99)
    ok("without the stored rows it starts over", c.asked[0] == 0 and fl.read_gz(full, []) == ROWS)

    full.unlink()
    st = fresh()
    pull(st, 6)
    del st["transfer"]["stored"]   # a place saved before the rows were counted
    part.unlink()
    pull(st, 99)
    ok("also with a place saved by the older script", fl.read_gz(full, []) == ROWS)

    st = fresh()
    fl.write_gz(part, {"old": {"pagename": "old", "objectname": "old"}})
    pull(st, 99)
    ok("a new pull doesn't mix in rows from an earlier one", fl.read_gz(full, []) == ROWS)

# The Actions cache is only found with exactly the paths it was saved with
found = []
for f in sorted((fl.ROOT / ".github" / "workflows").glob("*.yml")):
    for m in re.finditer(r"path: \|\n((?: +\S+\n)+) +key: liquipedia-", f.read_text(encoding="utf-8")):
        found.append((f.name, tuple(m.group(1).split())))
ok("four places use the Liquipedia cache", len(found) == 4)
ok("all with the same paths", len({p for _, p in found}) == 1)
ok("and the unfinished table is one of them", all("data/liquipedia/_partial/*.json.gz" in p for _, p in found))

# the morning's run (06:30 UTC) fetches also after a day when the backup run did it at 13, and the backup doesn't fetch what the morning did
hours = 24 * float(re.search(r'REFRESH_DAYS: "([\d.]+)"', (Path(__file__).resolve().parent.parent / ".github/workflows/fetch-liquipedia.yml").read_text(encoding="utf-8"))[1])
ok("the morning after a late day fetches, the backup the same day doesn't", 8 < hours < 16)

print("all passed" if not fails else f"{fails} failed")
raise SystemExit(bool(fails))
