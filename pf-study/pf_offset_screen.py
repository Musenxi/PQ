#!/usr/bin/env python3
"""Frozen offset screen (spec pf_offset_screen_spec.md). Exploratory entry-offset sweep for PF 15m/BNB recorded data.

NOT part of the frozen forward test (which stays T+180). In-sample,
small-n, for lizi's question 2026-12-22: are other offsets better?
Same filters/fees/official settlement as pf_15m_bnb_forward.py.

2026-12-24 freshness amendment (see spec): snapshot within MAX_LATE seconds
of start+T and spot at most MAX_SPOT_AGE seconds old, sample restarted.
Before it, only ~30% of 15m samples were taken at their nominal offset and
neighbouring offsets mostly shared one snapshot.
"""
import json, bisect, gzip, glob, math, sys
sys.path.insert(0, "/home/hatch/workspace/pf-study")
from pf_official import official_prices

FREEZE_START = 1798099200  # 2026-12-24 08:00 UTC (was 1797870937)
MAX_LATE = 5.0
MAX_SPOT_AGE = 5.0
MARKETS = {
    "btc-updown-15m-": dict(dur=900, sym=(None, "BTCUSDT"), dist=lambda s: 10.0,
                            offsets=list(range(30, 871, 30))),
    "eth-updown-15m-": dict(dur=900, sym=("ETHUSDT",), dist=lambda s: 0.00021 * s,
                            offsets=list(range(30, 871, 30))),
    "bnb-updown-5m-": dict(dur=300, sym=("BNBUSDT",), dist=lambda s: 0.00021 * s,
                           offsets=list(range(15, 286, 15))),
}
FILES = sorted(glob.glob("/home/hatch/workspace/pf-recorder/data/pfbook-*.jsonl*"))
FILES = [p for p in FILES if p.rsplit("pfbook-", 1)[1][:10] >= "2026-12-19"]
FILES = [p for p in FILES if not (p.endswith(".gz") and p[:-3] in FILES)]  # dedupe .jsonl+.gz

spots = {k: [] for k in MARKETS}
books = {}  # slug -> list of (recv, asks, bids)
last_spot_t = 0.0
_decoder = json.JSONDecoder()

def line_objects(l):
    try:
        yield json.loads(l)
        return
    except Exception:
        pass
    i = l.find('{"_recv"')
    while i != -1:
        try:
            obj, _ = _decoder.raw_decode(l[i:])
            yield obj
        except Exception:
            pass
        i = l.find('{"_recv"', i + 1)

for p in FILES:
    op = gzip.open if p.endswith(".gz") else open
    with op(p, "rt", errors="replace") as f:
        for l in f:
            for r in line_objects(l):
                if not isinstance(r, dict):
                    continue
                if r.get("type") == "spot":
                    t = float(r["_recv"])
                    last_spot_t = max(last_spot_t, t)
                    if t < FREEZE_START - 600:
                        continue
                    for pref, cfg in MARKETS.items():
                        if r.get("sym") in cfg["sym"]:
                            spots[pref].append((t, float(r["p"])))
                elif r.get("type") == "book":
                    slug = r.get("slug") or ""
                    pref = next((k for k in MARKETS if slug.startswith(k)), None)
                    if pref is None:
                        continue
                    try:
                        w = int(slug.rsplit("-", 1)[1])
                    except ValueError:
                        continue
                    if w < MARKETS[pref].get("start", FREEZE_START):
                        continue
                    recv = float(r["_recv"])
                    # keep only snapshots that can serve an offset (within MAX_LATE after w+T)
                    if any(0 <= recv - (w + T) <= MAX_LATE for T in MARKETS[pref]["offsets"]):
                        books.setdefault(slug, []).append(
                            (recv, r.get("asks"), r.get("bids")))

for slug in books:
    books[slug].sort(key=lambda x: x[0])

def fee(p):
    return 0.02 * min(p, 1 - p)

def buy_vwap(ladder, usd):
    spent = shares = 0.0
    for lvl in ladder or []:
        if not isinstance(lvl,(list,tuple)) or len(lvl)<2: continue
        p, sz = lvl[0], lvl[1]
        if p is None or sz is None or p <= 0:
            continue
        take = min(usd - spent, p * sz)
        if take <= 0:
            break
        shares += take / p
        spent += take
        if spent >= usd - 1e-9:
            return spent / shares
    return None

now = last_spot_t
all_slugs = [s for s in books
             if int(s.rsplit("-", 1)[1]) + MARKETS[
                 next(k for k in MARKETS if s.startswith(k))]["dur"] <= now - 5]
off_map = official_prices(all_slugs)

for pref, cfg in MARKETS.items():
    sp_list = sorted(spots[pref])
    st = [s[0] for s in sp_list]
    sp = [s[1] for s in sp_list]
    def spot_le(t, st=st, sp=sp):
        i = bisect.bisect_right(st, t) - 1
        return sp[i] if i >= 0 and t - st[i] <= MAX_SPOT_AGE else None
    slugs = [s for s in all_slugs if s.startswith(pref)]
    print(f"== {pref.rstrip('-')} completed windows: {len(slugs)}")
    for T in cfg["offsets"]:
        n = wins = 0
        px = pnl = 0.0
        for slug in slugs:
            w = int(slug.rsplit("-", 1)[1])
            if slug not in off_map:
                continue
            off_s, off_e = off_map[slug]
            win_pay = 1.0 if off_e > off_s else (0.0 if off_e < off_s else 0.5)
            win_up = off_e > off_s
            snap = next((b for b in books[slug] if b[0] >= w + T), None)
            if snap is not None and snap[0] - (w + T) > MAX_LATE:
                snap = None
            if snap is None:
                continue
            recv, asks, bids = snap
            spot_now = spot_le(recv)
            if spot_now is None:
                continue
            dist = spot_now - off_s
            if abs(dist) < cfg["dist"](off_s):
                continue
            up = dist > 0
            ladder = asks if up else [[1 - lvl[0], lvl[1]] for lvl in (bids or []) if isinstance(lvl,(list,tuple)) and len(lvl)>=2]
            avg = buy_vwap(ladder, 5.0)
            if avg is None or avg > 0.85 or avg < 0.10:
                continue
            shares = 5.0 / (avg + fee(avg))
            pnl += shares * (win_pay if up else 1.0 - win_pay) - 5.0
            n += 1
            wins += 1 if up == win_up else 0
            px += avg
        if n == 0:
            print(f"  T+{T}: trades 0")
        else:
            wr, av = wins / n, px / n
            wa = wr - av
            se = math.sqrt(wr * (1 - wr) / n)
            flag = " *** SCREENED" if (n>=600 and wa>=0.028 and pnl>0 and se and wa/se>=2.5) else ""
            print(f"  T+{T}: n={n} win%={wr:.3f} avg={av:.4f} "
                  f"win-ask={wa:+.4f} (SE {se:.4f}, z {wa/se if se else 0:+.2f}) PnL={pnl:+.2f}{flag}")
print("DONE")
