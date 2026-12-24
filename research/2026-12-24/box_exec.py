#!/usr/bin/env python3
"""PF 15m x last-5m box, replayed with one-leg risk. Verdict: rejected.

The 15m window W and the 5m window W+600 settle on the same endPrice with
different, already known strikes. K5 > K15: buy 15m Up + 5m Down (mirror
otherwise); every outcome pays at least 1 per pair. Nothing is ordered here.

Both legs are sent as limit orders at the signal's marginal prices and filled
on the next snapshots (~1.3 s later). A leg left alone is closed the cheaper
way: buy the missing leg late, or sell back into the bids.

Usage: box_exec.py <data_glob> [sample_start]
"""
import bisect, glob, gzip, json, sys
from datetime import datetime, timezone

SYNC = 1.5        # s, max gap between the two books of one decision
GAP = (0.3, 4.0)  # s after the signal in which the fill snapshot must arrive
MIN_SHARES = 5.0
WINDOW_CAP = 1000.0  # USD spent per 15m window
PAIRS = {"btc": ("btc-updown-15m-", "btc-updown-5m-"),
         "eth": ("eth-updown-15m-", "eth-updown-5m-")}
GLOB = sys.argv[1]
START = int(sys.argv[2]) if len(sys.argv) > 2 else 1797687240  # first 15m recording
_dec = json.JSONDecoder()


def line_objects(l):
    try:
        yield json.loads(l)
        return
    except Exception:
        pass
    i = l.find('{"_recv"')
    while i != -1:
        try:
            yield _dec.raw_decode(l[i:])[0]
        except Exception:
            pass
        i = l.find('{"_recv"', i + 1)


def valid(r):
    """Reject ladders corrupted by spliced lines (wrong shape or order)."""
    for k, sign in (("asks", 1), ("bids", -1)):
        x = r.get(k) or []
        if any(not isinstance(e, list) or len(e) != 2 for e in x):
            return False
        ps = [sign * e[0] for e in x]
        if any(b <= a for a, b in zip(ps, ps[1:])):
            return False
    return True


def fee(p):
    return 0.02 * min(p, 1 - p)


def buy_ladder(book, up):
    """Asks for buying Up; for Down, the mirrored Up bids."""
    _, asks, bids = book
    lad = asks if up else [[1 - p, s] for p, s in bids or []]
    return sorted((float(p), float(s)) for p, s in lad or [] if p and s and 0 < p < 1)


def box_walk(a, b, usd):
    """Pairs whose marginal cost incl. fees is < 1. -> shares, last price per leg"""
    i = j = 0
    sh = spent = 0.0
    la = lb = None
    ra, rb = (a[0][1] if a else 0), (b[0][1] if b else 0)
    while i < len(a) and j < len(b) and spent < usd - 1e-9:
        c = a[i][0] + b[j][0] + fee(a[i][0]) + fee(b[j][0])
        if c >= 1:
            break
        q = min(ra, rb, (usd - spent) / c)
        sh, spent, la, lb = sh + q, spent + q * c, a[i][0], b[j][0]
        ra, rb = ra - q, rb - q
        if ra <= 1e-9:
            i += 1
            ra = a[i][1] if i < len(a) else 0
        if rb <= 1e-9:
            j += 1
            rb = b[j][1] if j < len(b) else 0
    return sh, la, lb


def fill(lad, want, limit):
    got = cost = 0.0
    for p, s in lad:
        if p > limit + 1e-9 or got >= want - 1e-9:
            break
        q = min(s, want - got)
        got, cost = got + q, cost + q * (p + fee(p))
    return got, cost


def unwind(book, up, qty):
    """Sell qty of a side into its bids now; unsold shares are written to 0."""
    got = 0.0
    for p, s in buy_ladder(book, not up):  # selling Up hits Up bids = 1 - Down asks
        q = min(s, qty)
        got += q * (1 - p - fee(p))
        qty -= q
        if qty <= 1e-9:
            break
    return got


def complete(lad, skip, qty):
    """Finish the box late: buy qty of the missing leg at any price."""
    val = 0.0
    for p, s in lad:
        used = min(skip, s)
        skip -= used
        q = min(s - used, qty)
        val += q * (1 - p - fee(p))
        qty -= q
        if qty <= 1e-9:
            return val
    return float("-inf")


def main():
    start_px, books = {}, {}
    prefs = [p for v in PAIRS.values() for p in v]
    first_day = datetime.fromtimestamp(START, timezone.utc).strftime("%Y-%m-%d")
    for path in sorted(glob.glob(GLOB)):
        if path.rsplit("pfbook-", 1)[1][:10] < first_day:
            continue
        with (gzip.open if path.endswith(".gz") else open)(path, "rt", errors="replace") as f:
            for l in f:
                if '"book"' not in l and '"cat"' not in l:
                    continue
                for r in line_objects(l):
                    slug = r.get("slug") or "" if isinstance(r, dict) else ""
                    pref = next((p for p in prefs if slug.startswith(p)), None)
                    if pref is None:
                        continue
                    tail = slug[len(pref):]
                    if not tail.isdigit() or len(tail) != 10 or int(tail) < START:
                        continue  # spliced line or before the sample
                    w = int(tail)
                    if r.get("type") == "cat":
                        vd = ((r.get("markets") or [{}])[0].get("variantData")) or {}
                        if vd.get("startPrice"):
                            start_px[slug] = float(vd["startPrice"])
                    elif r.get("type") == "book":
                        t = float(r["_recv"])
                        lo, end = (w + 600, w + 900) if "15m" in pref else (w, w + 300)
                        if lo <= t < end and ("15m" in pref or w % 900 == 600) and valid(r):
                            books.setdefault(slug, []).append((t, r.get("asks"), r.get("bids")))
    for v in books.values():
        v.sort(key=lambda x: x[0])
    total = []
    for name, (p15, p5) in PAIRS.items():
        seen = secs = attempts = legged = 0
        res = []
        for s15 in sorted(k for k in books if k.startswith(p15)):
            w = int(s15.rsplit("-", 1)[1])
            s5 = f"{p5}{w + 600}"
            k15, k5 = start_px.get(s15), start_px.get(s5)
            if s5 not in books or not k15 or not k5 or k15 == k5:
                continue
            A, B = books[s15], books[s5]
            tb = [x[0] for x in B]
            seen += 1
            synced, busy, spent, locked, legpnl, n = set(), 0.0, 0.0, 0.0, 0.0, 0
            up15 = k5 > k15
            for ia, a in enumerate(A):
                j = bisect.bisect_left(tb, a[0])
                j = min((x for x in (j - 1, j) if 0 <= x < len(B)), key=lambda x: abs(tb[x] - a[0]))
                if abs(tb[j] - a[0]) > SYNC:
                    continue
                synced.add(int(a[0]))
                if a[0] <= busy or spent >= WINDOW_CAP:
                    continue
                want, la, lb = box_walk(buy_ladder(a, up15), buy_ladder(B[j], not up15), WINDOW_CAP - spent)
                if want < MIN_SHARES:
                    continue
                t0 = max(a[0], tb[j])
                fa = next((x for x in A[ia + 1:] if x[0] >= t0 + GAP[0]), None)
                fb = next((x for x in B[j + 1:] if x[0] >= t0 + GAP[0]), None)
                if not fa or not fb or max(fa[0], fb[0]) > t0 + GAP[1]:
                    continue  # recorder gap: outcome unknown, not an attempt
                n += 1
                busy = max(fa[0], fb[0])
                qa, ca = fill(buy_ladder(fa, up15), want, la)
                qb, cb = fill(buy_ladder(fb, not up15), want, lb)
                m = min(qa, qb)
                pa, pb = (ca / qa if qa else 0), (cb / qb if qb else 0)
                locked += m * (1 - pa - pb)
                spent += m * (pa + pb)
                for q, px, bk, side, other in ((qa - m, pa, fa, up15, fb), (qb - m, pb, fb, not up15, fa)):
                    if q > 1e-9:  # one leg only: take the cheaper way out
                        legged += 1
                        legpnl += max(unwind(bk, side, q),
                                      complete(buy_ladder(other, not side), m, q)) - q * px
            secs += len(synced)
            attempts += n
            if n:
                res.append((w, n, locked, legpnl, locked + legpnl))
        cov = secs / (299 * seen) if seen else 0
        print(f"{name}: 15m windows {seen}  synced coverage {cov:.0%}  attempts {attempts} "
              f"in {len(res)} windows  legged {legged}")
        for w, n, lk, lg, tot in res:
            print(f"   {w}: attempts {n}  locked ${lk:+.2f}  one-leg cost ${lg:+.2f}  net ${tot:+.2f}")
        print(f"{name}: net ${sum(r[4] for r in res):+.2f}")
        total += [r[4] for r in res]
    pos = [x for x in total if x > 0]
    ex = sum(total) - max(total, default=0.0)
    print(f"total: net ${sum(total):+.2f}  windows with profit {len(pos)}  net without best window ${ex:+.2f}")


if __name__ == "__main__":
    main()
