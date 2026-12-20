#!/usr/bin/env python3
"""PF strategy test v2: ladder-VWAP execution + settlement-basis curve.

Same data/settlement/fees as v1 (PM recorded books, PF point-to-point settlement
proxied by Binance spot, PF taker fee). Execution now walks the recorded top-10
ask ladder for a $5 stake (skip if ladder depth < $5).
Also prints the basis curve: at T-30, by |spot dist| bucket, the lagging side's
$5-VWAP and its realized PF-rule win rate.
"""
import json, glob, gzip, bisect

DAYS = ['2026-11-25', '2026-11-26', '2026-11-27', '2026-11-28']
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
    targets[w] = (w + 240, w + 270)
    w += 300

# snap[(ws, tau, outcome)] = (recv, asks_ladder)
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
                    for tau, tdec in ((60, targets[ws][0]), (30, targets[ws][1])):
                        if tdec - 6 <= recv <= tdec:
                            key = (ws, tau, oc)
                            if key not in snap or recv > snap[key][0]:
                                snap[key] = (recv, r['asks'])
            break
        except FileNotFoundError:
            continue
    print(f'clob day {d} done, snaps={len(snap)}', flush=True)

def vwap_fill(ladder, usd=5.0):
    """Walk ask ladder; return (shares, avg_price) or None if depth < usd."""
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

def trade(ws, tau, side_up, win_up):
    got = snap.get((ws, tau, 'Up' if side_up else 'Down'))
    if not got:
        return None
    fill = vwap_fill(got[1], 5.0)
    if not fill:
        return None
    shares, avg = fill
    # $5 all-in: fee per share is charged on top of price
    shares = 5.0 / (avg + pf_fee(avg))
    won = (side_up == win_up)
    return (shares * 1.0 - 5.0) if won else -5.0, avg, won

RULES = {
    'R1_rev_T60_dist<25_vwap<=0.20': (60, lambda dist, leader: (not leader) and abs(dist) < 25, 0.20),
    'R2_rev_T30_dist<25_vwap<=0.15': (30, lambda dist, leader: (not leader) and abs(dist) < 25, 0.15),
    'R3_tail_T30_dist>=50_vwap<=0.98': (30, lambda dist, leader: leader and abs(dist) >= 50, 0.98),
    'R4_cheap_T30_vwap<=0.10_anydist': (30, lambda dist, leader: (not leader), 0.10),
    'R5_basis_T30_dist25-100_vwap<=0.02': (30, lambda dist, leader: (not leader) and 25 <= abs(dist) <= 100, 0.02),
    'R6_basis_T30_dist25-100_vwap<=0.05': (30, lambda dist, leader: (not leader) and 25 <= abs(dist) <= 100, 0.05),
}
res = {k: {'n': 0, 'wins': 0, 'pnl': 0.0, 'px': 0.0} for k in RULES}
basis = {}  # |dist| bucket -> [n, wins, vwap_sum]
edges = [10, 25, 50, 100, 200]
nwin = 0
for ws, (t60, t30) in targets.items():
    strike = price_at(ws + 2)
    final = price_at(ws + 298)
    if not strike or not final:
        continue
    nwin += 1
    win_up = final > strike
    # basis curve at T-30 for the lagging side
    p30 = price_at(ws + 270)
    if p30 and p30 != strike:
        dist = p30 - strike
        lag_up = dist < 0
        t = trade(ws, 30, lag_up, win_up)
        if t:
            pnl, avg, won = t
            b = sum(1 for e in edges if abs(dist) >= e)
            s = basis.setdefault(b, [0, 0, 0.0])
            s[0] += 1; s[1] += won; s[2] += avg
    for name, (tau, cond, cap) in RULES.items():
        pt = price_at(ws + 300 - tau)
        if not pt:
            continue
        dist = pt - strike
        if dist == 0:
            continue
        leader_up = dist > 0
        for side_up in (True, False):
            is_leader = (side_up == leader_up)
            if not cond(dist, is_leader):
                continue
            t = trade(ws, tau, side_up, win_up)
            if not t:
                continue
            pnl, avg, won = t
            if avg > cap:
                continue
            r = res[name]
            r['n'] += 1; r['wins'] += won; r['pnl'] += pnl; r['px'] += avg
            break

print(f'windows settled (PF rule): {nwin}')
print('--- basis curve @T-30, lagging side, $5 VWAP vs realized win%')
labels = ['<$10', '$10-25', '$25-50', '$50-100', '$100-200', '>=$200']
for b in sorted(basis):
    n, wn, pxs = basis[b]
    if n >= 15:
        print(f'   dist {labels[b]}: n={n} win%={100*wn/n:.1f} avg_vwap={pxs/n:.4f}')
print('--- rules (ladder VWAP execution)')
for name, r in res.items():
    if r['n']:
        print(f"{name}: n={r['n']} win%={100*r['wins']/r['n']:.1f} avg_vwap={r['px']/r['n']:.4f} PnL=${r['pnl']:+.2f} per_trade=${r['pnl']/r['n']:+.2f}")
    else:
        print(f'{name}: n=0')
print('DONE')
