#!/usr/bin/env python3
"""PF early-window momentum test (frozen spec, 2026-12-04).

Data/settlement/fees identical to pf_backtest_v2: PM recorded books, PF
point-to-point settlement proxied by Binance spot, PF taker fee, $5 stake,
ladder-VWAP execution. Decision early in the window: buy the LEADING side.
Rules (frozen before the run):
  E1 primary: T+60,  |dist| >= $10, VWAP <= 0.85
  E2:         T+60,  |dist| >= $25, VWAP <= 0.85
  E3:         T+60,  |dist| >= $10, VWAP in [0.50, 0.75]
  E4:         T+120, |dist| >= $10, VWAP <= 0.85
Usage: pf_backtest_early.py DAY...   (e.g. 2026-11-20 ... 2026-11-24)
"""
import json, glob, gzip, bisect, sys

DAYS = sys.argv[1:]
BASE = '/root/polymarket-recorder/data'

prints = []
for d in DAYS:
    for pat in (f'{BASE}/binance-{d}.jsonl.gz', f'{BASE}/binance-{d}.jsonl'):
        try:
            op = gzip.open(pat, 'rt') if pat.endswith('.gz') else open(pat)
            with op as fh:
                for l in fh:
                    r = json.loads(l)
                    prints.append((r['ts'], r['p']))
            break
        except FileNotFoundError:
            continue
prints.sort()
ts = [p[0] for p in prints]; px = [p[1] for p in prints]
print(f'spot prints: {len(prints)}', flush=True)

def price_at(t):
    i = bisect.bisect_right(ts, t) - 1
    return px[i] if i >= 0 else None

start = int(prints[0][0] // 300 * 300) + 300
end = int(prints[-1][0] // 300 * 300) - 300
targets = {}
w = start
while w < end:
    targets[w] = (w + 60, w + 120)
    w += 300

# snap[(ws, tdec, outcome)] = (recv, asks_ladder); latest snapshot in [tdec-6, tdec]
snap = {}
for d in DAYS:
    for pat in (f'{BASE}/clob-{d}.jsonl.gz', f'{BASE}/clob-{d}.jsonl'):
        try:
            op = gzip.open(pat, 'rt') if pat.endswith('.gz') else open(pat)
            with op as fh:
                for l in fh:
                    r = json.loads(l)
                    slug = r.get('slug', '')
                    if not slug.startswith('btc-updown-5m-'):
                        continue
                    try:
                        ws = int(slug.rsplit('-', 1)[1])
                    except ValueError:
                        continue
                    if ws not in targets or not r.get('asks'):
                        continue
                    recv = r['_recv']; oc = r.get('outcome')
                    for tdec in targets[ws]:
                        if tdec - 6 <= recv <= tdec:
                            key = (ws, tdec, oc)
                            if key not in snap or recv > snap[key][0]:
                                snap[key] = (recv, r['asks'])
            break
        except FileNotFoundError:
            continue
    print(f'clob day {d} done, snaps={len(snap)}', flush=True)

def vwap_fill(ladder, usd=5.0):
    spent = 0.0; shares = 0.0
    for price, size in ladder:
        if price is None or size is None or price <= 0:
            continue
        take_usd = min(usd - spent, price * size)
        if take_usd <= 0:
            break
        shares += take_usd / price
        spent += take_usd
        if spent >= usd - 1e-9:
            return shares, spent / shares
    return None

def pf_fee(p):
    return 0.02 * min(p, 1 - p)

def trade(ws, tdec, side_up, win_up):
    got = snap.get((ws, tdec, 'Up' if side_up else 'Down'))
    if not got:
        return None
    fill = vwap_fill(got[1], 5.0)
    if not fill:
        return None
    shares, avg = fill
    shares = 5.0 / (avg + pf_fee(avg))
    won = (side_up == win_up)
    return (shares * 1.0 - 5.0) if won else -5.0, avg, won

RULES = {
    'E1_T+60_dist>=10_cap0.85': (60, 10, None, 0.85),
    'E2_T+60_dist>=25_cap0.85': (60, 25, None, 0.85),
    'E3_T+60_dist>=10_band.50-.75': (60, 10, 0.50, 0.75),
    'E4_T+120_dist>=10_cap0.85': (120, 10, None, 0.85),
}
res = {k: {'n': 0, 'wins': 0, 'pnl': 0.0, 'px': 0.0} for k in RULES}
e1_buckets = {}
edges = [25, 50, 100, 200]
nwin = 0
for ws, (t60, t120) in targets.items():
    strike = price_at(ws + 2)
    final = price_at(ws + 298)
    if not strike or not final:
        continue
    nwin += 1
    win_up = final > strike
    for name, (off, dmin, lo, hi) in RULES.items():
        tdec = ws + off
        pt = price_at(tdec)
        if not pt:
            continue
        dist = pt - strike
        if abs(dist) < dmin:
            continue
        t = trade(ws, tdec, dist > 0, win_up)
        if not t:
            continue
        pnl, avg, won = t
        if avg > hi or (lo is not None and avg < lo):
            continue
        r = res[name]
        r['n'] += 1; r['wins'] += won; r['pnl'] += pnl; r['px'] += avg
        if name.startswith('E1'):
            b = sum(1 for e in edges if abs(dist) >= e)
            s = e1_buckets.setdefault(b, [0, 0, 0.0])
            s[0] += 1; s[1] += won; s[2] += avg

print(f'windows settled (PF rule): {nwin}')
print('--- rules (ladder VWAP execution, PF fees)')
for name, r in res.items():
    if r['n']:
        print(f"{name}: n={r['n']} win%={100*r['wins']/r['n']:.1f} avg_vwap={r['px']/r['n']:.4f} win-ask={(r['wins']/r['n'] - r['px']/r['n']):+.3f} PnL=${r['pnl']:+.2f} per_trade=${r['pnl']/r['n']:+.2f}")
    else:
        print(f'{name}: n=0')
print('--- E1 by |dist| bucket')
labels = ['$10-25', '$25-50', '$50-100', '$100-200', '>=$200']
for b in sorted(e1_buckets):
    n, wn, pxs = e1_buckets[b]
    print(f'   dist {labels[b]}: n={n} win%={100*wn/n:.1f} avg_vwap={pxs/n:.4f}')
print('DONE')
