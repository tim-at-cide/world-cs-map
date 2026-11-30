#!/usr/bin/env python3
"""Fetch Counter-Strike data from the LiquipediaDB (LPDB) v3 API.

Data from Liquipedia (https://liquipedia.net/counterstrike/), licensed CC-BY-SA 3.0.

Modes
  sample  A few rows from each table, saved to data/sample/. Use it to check that
          the key works and to see which fields come back.
  full    Whole tables, saved to data/liquipedia/<table>.json. Runs are resumable:
          each run makes at most MAX_REQUESTS calls and the next run picks up where
          the last one stopped, so a low rate limit just means more runs.

Settings (environment variables)
  LIQUIPEDIA_API_KEY  required
  REQUEST_DELAY       seconds between calls (default 2)
  MAX_REQUESTS        calls per run (default 200)
  PAGE_SIZE           rows per call (default 500)
  REFRESH_DAYS        start a fresh full pull when the last one is older than this (default 6)
  LPDB_API_BASE       override the API address (used for local testing only)
"""
from __future__ import annotations

import argparse
import gzip
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

API_BASE = os.environ.get("LPDB_API_BASE", "https://api.liquipedia.net/api/v3")
WIKI = "counterstrike"
TABLES = ["player", "squadplayer", "transfer"]

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "data" / "sample"
DATA_DIR = ROOT / "data" / "liquipedia"
PARTIAL_DIR = DATA_DIR / "_partial"
STATE_FILE = DATA_DIR / "_state.json"

REQUEST_DELAY = float(os.environ.get("REQUEST_DELAY", "2"))
MAX_REQUESTS = int(os.environ.get("MAX_REQUESTS", "200"))
PAGE_SIZE = int(os.environ.get("PAGE_SIZE", "500"))
REFRESH_DAYS = float(os.environ.get("REFRESH_DAYS", "6"))

repo = os.environ.get("GITHUB_REPOSITORY", "")
USER_AGENT = "WorldCSMap/0.1" + (f" (https://github.com/{repo})" if repo else "")


class BudgetSpent(Exception):
    """Raised when this run has used its MAX_REQUESTS."""


class Client:
    def __init__(self, api_key: str, max_requests: int | None):
        self.api_key = api_key
        self.max_requests = max_requests
        self.calls = 0
        self.last_call = 0.0

    def get(self, table: str, params: dict) -> list[dict]:
        if self.max_requests is not None and self.calls >= self.max_requests:
            raise BudgetSpent()
        query = {"wiki": WIKI, **params}
        url = f"{API_BASE}/{table}?{urllib.parse.urlencode(query)}"
        for attempt in range(5):
            wait = REQUEST_DELAY - (time.monotonic() - self.last_call)
            if wait > 0:
                time.sleep(wait)
            self.last_call = time.monotonic()
            self.calls += 1
            req = urllib.request.Request(url, headers={
                "Authorization": f"Apikey {self.api_key}",
                "User-Agent": USER_AGENT,
                "Accept": "application/json",
                "Accept-Encoding": "gzip",
            })
            try:
                with urllib.request.urlopen(req, timeout=60) as resp:
                    raw = resp.read()
                    if resp.headers.get("Content-Encoding") == "gzip":
                        raw = gzip.decompress(raw)
            except urllib.error.HTTPError as err:
                raw_err = err.read()
                if err.headers.get("Content-Encoding") == "gzip":
                    try:
                        raw_err = gzip.decompress(raw_err)
                    except OSError:
                        pass
                body = raw_err[:500].decode("utf-8", "replace")
                if err.code in (429, 500, 502, 503, 504) and attempt < 4:
                    pause = 30 * (attempt + 1)
                    print(f"  HTTP {err.code} on {table}, waiting {pause}s and retrying", flush=True)
                    time.sleep(pause)
                    continue
                sys.exit(f"HTTP {err.code} from {table}: {body}")
            except urllib.error.URLError as err:
                if attempt < 4:
                    time.sleep(15 * (attempt + 1))
                    continue
                sys.exit(f"Could not reach the API: {err.reason}")

            data = json.loads(raw)
            errors = data.get("error") or []
            if errors:
                sys.exit(f"API error from {table}: {errors}")
            warnings = data.get("warning") or []
            if warnings:
                print(f"  API warning from {table}: {warnings}", flush=True)
            return data.get("result") or []
        sys.exit(f"Gave up on {table} after repeated errors")


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def write_json(path: Path, obj, compact: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with tmp.open("w", encoding="utf-8") as fh:
        if compact:
            json.dump(obj, fh, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
        else:
            json.dump(obj, fh, ensure_ascii=False, indent=2, sort_keys=True)
        fh.write("\n")
    tmp.replace(path)


def read_json(path: Path, default):
    if not path.exists():
        return default
    with path.open(encoding="utf-8") as fh:
        return json.load(fh)


# ---------------------------------------------------------------- sample mode

def run_sample(client: Client) -> None:
    samples = {
        "player": {"limit": 5, "order": "pageid DESC"},
        "player_sweden_active": {
            "limit": 5,
            "conditions": "[[nationality::Sweden]] AND [[status::Active]]",
        },
        "squadplayer": {"limit": 5, "order": "pageid DESC"},
        "transfer": {"limit": 5, "order": "date DESC"},
    }
    for name, params in samples.items():
        table = name.split("_")[0]
        rows = client.get(table, params)
        write_json(SAMPLE_DIR / f"{name}.json", rows)
        fields = sorted({k for row in rows for k in row})
        print(f"{name}: {len(rows)} rows. Fields: {', '.join(fields) or '(none)'}", flush=True)
    write_json(SAMPLE_DIR / "_fetched.json", {"fetched_at": now_iso(), "calls": client.calls})


# ------------------------------------------------------------------ full mode
#
# Paging walks pageid upwards ("keyset" paging) instead of using offset, so rows
# can't be skipped if the database returns ties in a different order between
# calls. Each call asks for pageid >= the last pageid seen; rows already stored
# are recognised by (pageid, objectname) and ignored.

def row_key(row: dict) -> str:
    return f"{row.get('pageid')}|{row.get('objectname')}"


def fetch_table(client: Client, table: str, state: dict) -> None:
    st = state.setdefault(table, {})
    if st.get("done"):
        return
    st.setdefault("started_at", now_iso())
    st.setdefault("last_pageid", 0)

    partial_path = PARTIAL_DIR / f"{table}.json"
    rows: dict[str, dict] = read_json(partial_path, {})
    print(f"{table}: resuming at pageid {st['last_pageid']} with {len(rows)} rows stored", flush=True)

    try:
        while True:
            last = int(st["last_pageid"])
            params = {"order": "pageid ASC", "limit": PAGE_SIZE}
            if last > 0:
                params["conditions"] = f"[[pageid::>{last - 1}]]"
            batch = client.get(table, params)
            new = 0
            for row in batch:
                key = row_key(row)
                if key not in rows:
                    rows[key] = row
                    new += 1
            max_pageid = max((int(r.get("pageid") or 0) for r in batch), default=last)
            print(f"  {table}: +{new} rows (total {len(rows)}), up to pageid {max_pageid}", flush=True)

            if len(batch) < PAGE_SIZE:
                finished = sorted(rows.values(), key=lambda r: (int(r.get("pageid") or 0), str(r.get("objectname"))))
                write_json(DATA_DIR / f"{table}.json", finished, compact=True)
                partial_path.unlink(missing_ok=True)
                st.update(done=True, finished_at=now_iso(), rows=len(finished))
                print(f"{table}: done, {len(finished)} rows", flush=True)
                return
            if max_pageid == last and new == 0:
                sys.exit(f"{table}: a single page has more than {PAGE_SIZE} rows; raise PAGE_SIZE")
            st["last_pageid"] = max_pageid
    finally:
        if not st.get("done"):
            write_json(partial_path, rows, compact=True)


def run_full(client: Client) -> None:
    state = read_json(STATE_FILE, {})
    if all(state.get(t, {}).get("done") for t in TABLES):
        finished = [state[t].get("finished_at") for t in TABLES]
        oldest = min(datetime.fromisoformat(f) for f in finished if f) if all(finished) else None
        if oldest and datetime.now(timezone.utc) - oldest < timedelta(days=REFRESH_DAYS):
            print("All tables are fresh; nothing to do.")
            return
        print("Starting a new full pull.")
        state = {}

    try:
        for table in TABLES:
            fetch_table(client, table, state)
    except BudgetSpent:
        print(f"Used this run's {client.max_requests} calls; the next run continues from here.")
    finally:
        state["_last_run"] = {"at": now_iso(), "calls": client.calls}
        write_json(STATE_FILE, state)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--mode", choices=["sample", "full"], default="sample")
    args = parser.parse_args()

    api_key = os.environ.get("LIQUIPEDIA_API_KEY", "").strip()
    if not api_key:
        sys.exit("LIQUIPEDIA_API_KEY is not set. Add it as a repository secret.")

    if args.mode == "sample":
        run_sample(Client(api_key, max_requests=None))
    else:
        run_full(Client(api_key, max_requests=MAX_REQUESTS))


if __name__ == "__main__":
    main()
