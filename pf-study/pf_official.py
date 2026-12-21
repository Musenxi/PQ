#!/usr/bin/env python3
"""Official PF settlement prices (variantData start/end) with disk cache.

Added 2026-12-20: recorder cat rows almost never contain endPrice (the
recorder polls current+next windows only, so a window drops out of polling
before its endPrice is published). Evaluators were grading on the spot
fallback, which for 15m windows was often the spot 200-560s BEFORE window
end (recorder asleep) -- that inflated win rates badly (BTC 15m reported
34/38 wins, official record gives 27/38). Settlement must come from the
official record; this helper fetches it per slug and caches it.
"""
import json, os, sys, time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, "/home/hatch/workspace/custom-connectors/custom.predictfun/bin")
CACHE_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)),
                          "pf_official_cache.json")

def _load():
    try:
        with open(CACHE_PATH) as f:
            return json.load(f)
    except Exception:
        return {}

def _save(cache):
    tmp = CACHE_PATH + ".tmp"
    with open(tmp, "w") as f:
        json.dump(cache, f)
    os.replace(tmp, CACHE_PATH)

def _fetch_one(slug):
    from pf_client import get
    for attempt in range(3):
        try:
            st, body = get(f"/v1/categories/{slug}")
            if st == 200 and isinstance(body, dict):
                vd = (body.get("data") or body).get("markets", [{}])[0].get("variantData") or {}
                s0, e0 = vd.get("startPrice"), vd.get("endPrice")
                if s0 is not None and e0 is not None:
                    return slug, [s0, e0]
                return slug, None
        except Exception:
            pass
        time.sleep(1.0 * (attempt + 1))
    return slug, None

def official_prices(slugs):
    """Return {slug: (startPrice, endPrice)} for slugs with official record."""
    cache = _load()
    want = [s for s in dict.fromkeys(slugs) if s not in cache]
    if want:
        with ThreadPoolExecutor(max_workers=4) as ex:
            for slug, val in ex.map(_fetch_one, want):
                if val is not None:
                    cache[slug] = val
        _save(cache)
    return {s: tuple(cache[s]) for s in slugs if s in cache}
