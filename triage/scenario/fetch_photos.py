"""Find CC0 and public-domain photos on Wikimedia Commons and record the licence of each one.

Run once by a person preparing the set. The result, photos.json, is committed; the build reads the
photos from the cache by SHA-256 and never searches again.

  python3 fetch_photos.py --cache /mnt/owl-data/triage/cache/photos --out candidates.json
"""
import argparse, hashlib, json, pathlib, time
import requests

API = "https://commons.wikimedia.org/w/api.php"
UA = {"User-Agent": "synthetic-test-set-builder/1.0 (automated client)"}
OK = {"CC0", "Public domain", "PDM", "CC0 1.0"}

# topic: (search words, how many). Topics avoid people, shop fronts and readable signs.
TOPICS = {
    "cake": ("birthday cake", 12), "party_table": ("buffet food", 10),
    "balloons": ("balloons", 8), "bonfire": ("bonfire", 8),
    "living_room": ("living room", 8), "stadium": ("football stadium", 8),
    "night_road": ("night road", 8), "warehouse": ("warehouse", 12),
    "gate": ("gate fence", 8), "keys": ("door key", 8), "desk": ("desk", 6),
    "lake": ("lake forest", 16), "mountain": ("mountain", 20), "beach": ("beach", 16),
    "cat": ("cat", 18), "dog": ("dog", 18), "flower": ("garden flower", 20), "food": ("meal", 20),
    "tree": ("autumn forest", 16), "sky": ("sunset", 14), "snow": ("snow winter", 12),
    "bird": ("bird branch", 14), "river": ("river", 12), "bread": ("bread", 10),
    "bicycle": ("bicycle", 8), "garden": ("vegetable garden", 12), "tools": ("tools", 10),
    "coffee": ("coffee cup", 10), "road": ("country road", 10),
}


def get(session, **kw):
    """A busy or throttled service answers with an error, sometimes inside a normal reply: wait and ask again."""
    for wait in (0, 5, 15, 30, 60, 120, 120):
        time.sleep(wait)
        r = session.get(timeout=60, **kw)
        if r.status_code != 200:
            continue
        if "json" in r.headers.get("content-type", "") and "error" in r.json():
            continue
        return r
    raise SystemExit(f"no answer from {kw['url']}: {r.status_code} {r.text[:200]}")


def fetch_listed(cache, photos):
    """Fill the cache from photos.json. A photo whose bytes have changed at the source is refused."""
    s = requests.Session()
    s.headers.update(UA)
    for p in photos:
        path = cache / f"{p['sha256']}.jpg"
        if path.exists():
            continue
        data = get(s, url=p["url"]).content
        if hashlib.sha256(data).hexdigest() != p["sha256"]:
            raise SystemExit(f"{p['title']} has changed at the source. Copy the cache from an earlier build.")
        path.write_bytes(data)
        time.sleep(1.2)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--cache", required=True)
    ap.add_argument("--out", help="search, and write what was found here")
    ap.add_argument("--from", dest="listed", help="fetch the photos in this list instead of searching")
    ap.add_argument("--only")
    a = ap.parse_args()
    cache = pathlib.Path(a.cache)
    cache.mkdir(parents=True, exist_ok=True)
    if a.listed:
        return fetch_listed(cache, json.loads(pathlib.Path(a.listed).read_text()))
    out = pathlib.Path(a.out)
    found = json.loads(out.read_text()) if out.exists() else []
    have = {f["title"] for f in found}
    s = requests.Session()
    s.headers.update(UA)
    for topic, (words, want) in TOPICS.items():
        if a.only and topic not in a.only.split(","):
            continue
        n = sum(f["topic"] == topic for f in found)
        if n >= want:
            continue
        r = get(s, url=API, params={
            "action": "query", "format": "json", "generator": "search", "gsrnamespace": 6, "gsrlimit": 50,
            "gsrsearch": f"{words} filetype:bitmap haswbstatement:P275=Q6938433", "prop": "imageinfo",
            "iiprop": "url|extmetadata|mime|size", "iiurlwidth": 1280}).json()
        pages = sorted(r.get("query", {}).get("pages", {}).values(), key=lambda p: p["index"])
        for p in pages:
            if n >= want:
                break
            i = p["imageinfo"][0]
            lic = i["extmetadata"].get("LicenseShortName", {}).get("value", "")
            if p["title"] in have or lic not in OK or i["mime"] != "image/jpeg" or i["width"] < 1280:
                continue
            data = get(s, url=i["thumburl"]).content
            sha = hashlib.sha256(data).hexdigest()
            (cache / f"{sha}.jpg").write_bytes(data)
            found.append({"topic": topic, "sha256": sha, "title": p["title"], "licence": lic,
                          "page": i["descriptionurl"], "url": i["thumburl"]})
            have.add(p["title"])
            n += 1
            time.sleep(1.2)
        out.write_text(json.dumps(found, indent=1, ensure_ascii=False))
        print(topic, n, flush=True)


if __name__ == "__main__":
    main()
