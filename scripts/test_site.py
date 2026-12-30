"""Is what GitHub Pages publishes what the site needs, and nothing else?

    python scripts/test_site.py <folder GitHub's builder wrote>

Compares that folder with SITE below, file by file, and checks that the pages' own files are all in it.
"""
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
PAGES = ["index.html", "about.html", "privacy.html"]
ICONS = ["favicon.ico", "favicon.svg", "apple-touch-icon.png"]
SITE = {"CNAME", *PAGES, "connect.html", "numbers.html", "404.html", "robots.txt", "sitemap.xml", *ICONS, *("map/" + f for f in [
    *PAGES, "careers.json", "data.json", "extra.json", "groups.json", "league.json", "lists.json", "market.json", "opponents.json",
    "prospects.json", "queue.json", "radar.json", "samples.json", "teams.json", "og.jpg", "flags.png", "leetify-on-dark.png", "leetify-on-light.png"])}

out = Path(sys.argv[1]).resolve()
BUILDER = {"assets/css/style.css"}   # the builder's own theme, which it always adds; no page uses it
there = {p.relative_to(out).as_posix() for p in out.rglob("*") if p.is_file()} - BUILDER
bad = [f"published but shouldn't be: {f}" for f in sorted(there - SITE)] + [f"missing on the site: {f}" for f in sorted(SITE - there)]
bad += [f"changed by the builder: {f}" for f in sorted(SITE & there) if (ROOT / f).read_bytes() != (out / f).read_bytes()]

page = (ROOT / "index.html").read_text(encoding="utf-8")
used = {"map/" + f for f in re.findall(r"dataUrl\(\s*[\"'`]([\w.-]+)", page)} | set(re.findall(r"\bmap/[\w-]+\.(?:png|jpg|json|svg)", page))
bad += [f"index.html uses {f}, which isn't on the site" for f in sorted(used - there)]
for p in [*PAGES, "404.html"]:
    bad += [f"{p} doesn't link to {i}" for i in ICONS if f'{"/" if p == "404.html" else ""}{i}"' not in (ROOT / p).read_text(encoding="utf-8")]
lost = re.findall(r'(?:href|src)="(?!/|https?:)([^"]*)', (ROOT / "404.html").read_text(encoding="utf-8"))
bad += [f"404.html links to {x}: start it with /, the page is shown at any depth" for x in lost]
listed = set(re.findall(r"<loc>https://playerpool\.app/([^<]*)</loc>", (ROOT / "sitemap.xml").read_text(encoding="utf-8")))
if listed != {"", *PAGES} - {"index.html"}:
    bad.append(f"sitemap.xml lists {sorted(listed)}, not the pages")
if len(used) < 10:
    bad.append(f"only found {len(used)} files in index.html: has the way it loads them changed?")

print("\n".join(bad) if bad else f"{len(there)} files on the site, all of them meant to be there; index.html uses {len(used)} of them")
sys.exit(1 if bad else 0)
