#!/usr/bin/env python3
"""Valve's monthly team rankings (VRS), for team ranks on profiles and in the Market.

Reads Valve's public Counter-Strike Regional Standings repository
(https://github.com/ValveSoftware/counter-strike_regional_standings): every monthly
global standings table since 2024, and the country-to-region table Valve uses to
decide which region a roster plays in. Writes data/complement/valve_standings.json.gz:

  {"fetched": date, "snapshots": {"YYYY-MM-DD": [[rank, points, team, [five nicknames]], ...]},
   "regions": {country code: 0 Europe | 1 Americas | 2 Asia | -1 Africa}}

Africa (-1): Valve counts those players toward the lowest-priority region on the roster
(Asia, then Americas, then Europe), or Asia when the whole roster is African.

  python3 scripts/fetch_valve.py                 # clones the repo into a temporary folder
  python3 scripts/fetch_valve.py --repo PATH     # uses a clone you already have
"""
from __future__ import annotations

import argparse
import gzip
import json
import re
import subprocess
import sys
import tempfile
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "data" / "complement" / "valve_standings.json.gz"
REPO = "https://github.com/ValveSoftware/counter-strike_regional_standings"
FILE = re.compile(r"standings_global_(\d{4})_(\d{2})_(\d{2})\.md$")
ROW = re.compile(r"^\|\s*(\d+)\s*\|\s*(\d+)\s*\|\s*(.+?)\s*\|\s*(.+?)\s*\|")
REGION = re.compile(r"countrycode\s*:\s*'([a-z]{2})'\s*,\s*region\s*:\s*'([A-Z]+)'")
# Valve's getCountryRegion(): EU and MENA count as Europe, NA and SA as the Americas,
# Africa is placed by the rest of the roster, everything else is Asia
VRS = {"EU": 0, "MENA": 0, "NA": 1, "SA": 1, "AF": -1}


def clone(dest: Path) -> Path:
    subprocess.run(["git", "clone", "--depth", "1", "--filter=blob:none", "--sparse", REPO, str(dest)], check=True)
    subprocess.run(["git", "-C", str(dest), "sparse-checkout", "set", "--no-cone",
                    "/live/*/standings_global_*.md", "/model/util/region.js"], check=True)
    return dest


def parse(repo: Path) -> dict:
    snaps = {}
    for f in sorted(repo.glob("live/*/standings_global_*.md")):
        m = FILE.search(f.name)
        if not m:
            continue
        rows = []
        for line in f.read_text(encoding="utf-8").splitlines():
            r = ROW.match(line)
            if r:
                rank, pts, team, roster = int(r.group(1)), int(r.group(2)), r.group(3), r.group(4)
                rows.append([rank, pts, team, [x.strip() for x in roster.split(",") if x.strip()]])
        if rows:
            snaps["-".join(m.groups())] = rows
    regions = {}
    rj = repo / "model" / "util" / "region.js"
    if rj.exists():
        for cc, reg in REGION.findall(rj.read_text(encoding="utf-8")):
            regions[cc] = VRS.get(reg, 2)
    return {"fetched": date.today().isoformat(), "snapshots": snaps, "regions": regions}


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", help="an existing clone of Valve's standings repository")
    a = ap.parse_args()
    with tempfile.TemporaryDirectory() as tmp:
        repo = Path(a.repo) if a.repo else clone(Path(tmp) / "vrs")
        data = parse(repo)
    if not data["snapshots"] or not data["regions"]:
        sys.exit("Found no standings or no region table; kept the old file.")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    with gzip.open(OUT, "wt", encoding="utf-8") as fh:
        json.dump(data, fh, ensure_ascii=False, separators=(",", ":"))
    last = max(data["snapshots"])
    print(f"Valve standings: {len(data['snapshots'])} monthly tables, latest {last} ({len(data['snapshots'][last])} teams); "
          f"{len(data['regions'])} countries with a region")


if __name__ == "__main__":
    main()
