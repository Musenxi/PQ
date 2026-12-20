#!/usr/bin/env python3
"""Fetch Gamma winners for each 5m window of a UTC day -> labels_<date>.csv (slug,winner)."""
import csv
import json
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor

DAY_BASE = {"2026-11-27": 1795737600, "2026-11-28": 1795824000, "2026-11-29": 1795910400, "2026-11-30": 1795996800,
            "2026-12-01": 1796083200, "2026-12-02": 1796169600}


def winner(slug):
    url = f"https://gamma-api.polymarket.com/events?slug={slug}"
    for attempt in range(4):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            with urllib.request.urlopen(req, timeout=20) as r:
                evs = json.loads(r.read())
            if not evs:
                return slug, None
            m = evs[0]["markets"][0]
            raw = m["outcomePrices"]
            # Gamma returns outcomePrices as a JSON string on older markets
            # and as a plain list on newer ones (seen from 2026-12-01 19:00 UTC).
            prices = json.loads(raw) if isinstance(raw, str) else raw
            prices = [float(p) for p in prices]
            status = m.get("umaResolutionStatus")
            if status == "resolved" or (m.get("closed") and sorted(prices) == [0.0, 1.0]):
                return slug, ("Up" if prices[0] == 1.0 else "Down")
            return slug, None
        except Exception:
            time.sleep(1.5 * (attempt + 1))
    return slug, None


def main(date):
    base = DAY_BASE[date]
    slugs = [f"btc-updown-5m-{base + 300 * i}" for i in range(288)]
    with ThreadPoolExecutor(max_workers=12) as ex:
        results = list(ex.map(winner, slugs))
    ok = [(s, w) for s, w in results if w]
    missing = [s for s, w in results if not w]
    out = f"/home/hatch/workspace/PQ-push/commander/pipeline/labels/labels_{date}.csv"
    with open(out, "w", newline="") as f:
        wcsv = csv.writer(f)
        wcsv.writerow(["slug", "winner"])
        wcsv.writerows(ok)
    print(f"{date}: {len(ok)}/288 labeled, missing {len(missing)}", flush=True)
    if missing:
        print("missing:", missing[:10], flush=True)


if __name__ == "__main__":
    main(sys.argv[1])
