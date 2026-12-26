#!/usr/bin/env python3
"""Fetch Counter-Strike data from the LiquipediaDB (LPDB) v3 API.

Data from Liquipedia (https://liquipedia.net/counterstrike/), licensed CC-BY-SA 3.0.

Modes
  sample  A few rows from each table, saved to data/sample/, plus a check of which
          columns each table can be sorted by. Use it to check the key and the fields.
  full    Whole tables, saved gzipped to data/liquipedia/<table>.json.gz. Resumable:
          each run makes at most MAX_REQUESTS calls and the next run picks up where
          the last one stopped, so a low rate limit just means more runs.

Settings (environment variables)
  LIQUIPEDIA_API_KEY  required
  REQUEST_DELAY       seconds between calls (default 2)
  MAX_REQUESTS        calls per run (default 200); a run also stops early, keeping its
                      progress, if Liquipedia's rate limit is reached
  PAGE_SIZE           rows per call (default 500, API maximum 1000)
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

# Sort orders to try, best first. A page name plus object name identifies a row, so
# that sort has no ties and offset paging can't skip or repeat rows. "pageid" alone
# uses keyset paging instead. Tables differ in which columns they can sort by.
ORDER_CANDIDATES = [
    "pagename, objectname",
    "objectname, pagename",
    "pageid",
    "objectname",
    "pagename",
]

ROOT = Path(__file__).resolve().parent.parent
SAMPLE_DIR = ROOT / "data" / "sample"
DATA_DIR = ROOT / "data" / "liquipedia"
PARTIAL_DIR = DATA_DIR / "_partial"
STATE_FILE = DATA_DIR / "_state.json"

REQUEST_DELAY = float(os.environ.get("REQUEST_DELAY", "2"))
try:
    MAX_REQUESTS = max(1, int(str(os.environ.get("MAX_REQUESTS", "200")).strip()))
except ValueError:
    MAX_REQUESTS = 200
PAGE_SIZE = int(os.environ.get("PAGE_SIZE", "500"))
REFRESH_DAYS = float(os.environ.get("REFRESH_DAYS", "6"))

repo = os.environ.get("GITHUB_REPOSITORY", "")
USER_AGENT = "WorldCSMap/0.1" + (f" (https://github.com/{repo})" if repo else "")


class BudgetSpent(Exception):
    """Raised when this run has used its MAX_REQUESTS."""


class RateLimited(Exception):
    """Raised when Liquipedia still says "too many requests" after one wait."""


class ApiError(Exception):
    def __init__(self, table: str, status: int, message: str):
        super().__init__(f"HTTP {status} from {table}: {message}")
        self.status = status
        self.message = message

    @property
    def bad_order(self) -> bool:
        return "order" in self.message.lower() and "column" in self.message.lower()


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
                    raw = _decode(resp.read(), resp.headers)
                    if self.calls == 1:
                        limits = {k: v for k, v in resp.headers.items() if "limit" in k.lower() or "retry" in k.lower()}
                        print(f"  Rate-limit headers: {limits or 'none sent'}", flush=True)
            except urllib.error.HTTPError as err:
                body = _decode(err.read(), err.headers)
                if err.code == 429:
                    # Respect the limit: wait once (as long as asked, up to 2 minutes),
                    # then stop the run and keep the progress rather than keep trying.
                    if attempt == 0:
                        try:
                            pause = min(120, max(10, int(err.headers.get("Retry-After") or 60)))
                        except ValueError:
                            pause = 60
                        print(f"  Rate limited on {table} after {self.calls} calls, waiting {pause}s once", flush=True)
                        time.sleep(pause)
                        continue
                    raise RateLimited()
                if err.code in (500, 502, 503, 504) and attempt < 4:
                    pause = 30 * (attempt + 1)
                    print(f"  HTTP {err.code} on {table}, waiting {pause}s and retrying", flush=True)
                    time.sleep(pause)
                    continue
                raise ApiError(table, err.code, _error_text(body)) from None
            except urllib.error.URLError as err:
                if attempt < 4:
                    time.sleep(15 * (attempt + 1))
                    continue
                sys.exit(f"Could not reach the API: {err.reason}")

            data = json.loads(raw)
            errors = data.get("error") or []
            if errors:
                raise ApiError(table, 200, "; ".join(map(str, errors)))
            warnings = data.get("warning") or []
            if warnings:
                print(f"  API warning from {table}: {warnings}", flush=True)
            return data.get("result") or []
        sys.exit(f"Gave up on {table} after repeated errors")


def _decode(raw: bytes, headers) -> bytes:
    if headers is not None and headers.get("Content-Encoding") == "gzip":
        try:
            return gzip.decompress(raw)
        except OSError:
            pass
    return raw


def _error_text(body: bytes) -> str:
    try:
        errors = json.loads(body).get("error") or []
        if errors:
            return "; ".join(map(str, errors))
    except (ValueError, AttributeError):
        pass
    return body[:500].decode("utf-8", "replace")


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


def write_gz(path: Path, obj) -> None:
    """Compact JSON, gzipped. Whole tables are too big for plain JSON in git."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    data = json.dumps(obj, ensure_ascii=False, separators=(",", ":"), sort_keys=True).encode("utf-8")
    with gzip.GzipFile(tmp, "wb", mtime=0) as fh:
        fh.write(data)
    tmp.replace(path)


def read_gz(path: Path, default):
    if not path.exists():
        return default
    with gzip.open(path, "rt", encoding="utf-8") as fh:
        return json.load(fh)


def order_param(columns: str) -> str:
    return ", ".join(f"{c.strip()} ASC" for c in columns.split(","))


def find_order(client: Client, table: str, verbose: bool = False) -> str | None:
    """Return the first column in ORDER_CANDIDATES the table can be sorted by."""
    for column in ORDER_CANDIDATES:
        try:
            client.get(table, {"order": order_param(column), "limit": 1})
        except ApiError as err:
            if err.bad_order:
                if verbose:
                    print(f"  {table}: can't sort by {column}", flush=True)
                continue
            raise
        if verbose:
            print(f"  {table}: sorts by {column}", flush=True)
        return column
    return None


# ---------------------------------------------------------------- sample mode

def run_sample(client: Client) -> None:
    summary = {"fetched_at": now_iso(), "tables": {}}
    for table in TABLES:
        rows = client.get(table, {"limit": 5})
        write_json(SAMPLE_DIR / f"{table}.json", rows)
        fields = sorted({k for row in rows for k in row})
        print(f"{table}: {len(rows)} rows. Fields: {', '.join(fields) or '(none)'}", flush=True)
        order = find_order(client, table, verbose=True)
        summary["tables"][table] = {"fields": fields, "order": order}

    rows = client.get("player", {"limit": 5, "conditions": "[[nationality::Sweden]] AND [[status::Active]]"})
    write_json(SAMPLE_DIR / "player_sweden_active.json", rows)
    print(f"player (Sweden, active): {len(rows)} rows", flush=True)

    summary["calls"] = client.calls
    write_json(SAMPLE_DIR / "_fetched.json", summary)


# ------------------------------------------------------------------ full mode
#
# Tables that can sort by pageid are paged by walking pageid upwards ("keyset"
# paging): each call asks for pageid >= the last pageid seen, so rows can't be
# skipped if the database returns ties in a different order between calls. Other
# tables are paged with offset, sorted by the best column they accept. Either way,
# rows already stored are recognised by their key and ignored.

def row_key(row: dict) -> str:
    if row.get("objectname"):
        return f"{row.get('pageid')}|{row.get('pagename')}|{row['objectname']}"
    return json.dumps(row, sort_keys=True, ensure_ascii=False)


def fetch_table(client: Client, table: str, state: dict) -> None:
    st = state.setdefault(table, {})
    if st.get("done"):
        return
    st.setdefault("started_at", now_iso())
    if "order" not in st:
        st["order"] = find_order(client, table)
        print(f"{table}: sorting by {st['order'] or '(nothing; no column worked)'}", flush=True)
    order = st["order"]
    keyset = order == "pageid"
    st.setdefault("last_pageid", 0)
    st.setdefault("offset", 0)

    partial_path = PARTIAL_DIR / f"{table}.json.gz"
    rows: dict[str, dict] = read_gz(partial_path, {})
    # The place and the rows must belong together: going on at row 59,000 without the first 59,000
    # would save the rest as the whole table. When they don't match, this table starts over.
    started = st["offset"] > 0 or st["last_pageid"] > 0
    if len(rows) != (st.get("stored", 0) if started else 0) or (started and not rows):
        print(f"{table}: {len(rows)} rows stored but {st.get('stored', 0)} expected, so it starts over", flush=True)
        st.update(offset=0, last_pageid=0)
        rows = {}
    where = f"pageid {st['last_pageid']}" if keyset else f"offset {st['offset']}"
    print(f"{table}: resuming at {where} with {len(rows)} rows stored", flush=True)

    try:
        while True:
            params: dict = {"limit": PAGE_SIZE}
            if order:
                params["order"] = order_param(order)
            if keyset:
                last = int(st["last_pageid"])
                if last > 0:
                    params["conditions"] = f"[[pageid::>{last - 1}]]"
            else:
                params["offset"] = st["offset"]
            batch = client.get(table, params)

            new = 0
            for row in batch:
                key = row_key(row)
                if key not in rows:
                    rows[key] = row
                    new += 1

            if keyset:
                max_pageid = max((int(r.get("pageid") or 0) for r in batch), default=int(st["last_pageid"]))
                print(f"  {table}: +{new} rows (total {len(rows)}), up to pageid {max_pageid}", flush=True)
            else:
                print(f"  {table}: +{new} rows (total {len(rows)}), offset {st['offset']}", flush=True)

            # The API may return fewer rows per call than asked for, so a short batch
            # doesn't mean the end. The end is an empty batch (offset paging) or a
            # call that brings nothing new (keyset paging).
            if keyset:
                at_end = not batch or (new == 0 and max_pageid == int(st["last_pageid"]))
                if at_end and batch and len(batch) >= PAGE_SIZE:
                    sys.exit(f"{table}: a single page has more than {PAGE_SIZE} rows; raise PAGE_SIZE")
            else:
                at_end = not batch
            if at_end:
                finished = sorted(rows.values(), key=lambda r: (str(r.get("pagename")), str(r.get("objectname"))))
                write_gz(DATA_DIR / f"{table}.json.gz", finished)
                partial_path.unlink(missing_ok=True)
                st.update(done=True, finished_at=now_iso(), rows=len(finished))
                print(f"{table}: done, {len(finished)} rows", flush=True)
                return

            if keyset:
                st["last_pageid"] = max_pageid
            else:
                st["offset"] += len(batch)
    finally:
        if not st.get("done"):
            write_gz(partial_path, rows)
            st["stored"] = len(rows)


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
    except RateLimited:
        print(f"Liquipedia's rate limit was reached after {client.calls} calls. Progress is saved; "
              "start the next run a bit later, or with fewer calls.")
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

    try:
        if args.mode == "sample":
            run_sample(Client(api_key, max_requests=None))
        else:
            run_full(Client(api_key, max_requests=MAX_REQUESTS))
    except ApiError as err:
        sys.exit(str(err))
    except RateLimited:
        sys.exit("Liquipedia's rate limit was reached. Try again a bit later.")


if __name__ == "__main__":
    main()
