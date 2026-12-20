#!/usr/bin/env python3
"""Debug 4: full ask ladders for the lagging side at T-30 in decided windows."""
import json, gzip, bisect

BASE = '/root/polymarket-recorder/data'
prints = []
with gzip.open(f'{BASE}/binance-2026-11-25.jsonl.gz', 'rt') as fh:
    for l in fh:
        r = json.loads(l)
        prints.append((r['ts'], r['p']))
prints.sort()
ts = [p[0] for p in prints]; px = [p[1] for p in prints]
def price_at(t):
    i = bisect.bisect_right(ts, t) - 1
    return px[i] if i >= 0 else None

day0 = 1795564800
shown = 0
want = {}
for k in range(2, 60):
    ws = day0 + 300 * k
    strike = price_at(ws + 2); p30 = price_at(ws + 270)
    if strike and p30 and abs(p30 - strike) >= 40:
        want[ws] = ('Down' if p30 > strike else 'Up')  # lagging side
    if len(want) >= 5:
        break
print('target windows (lagging side):', want)
best = {}
with gzip.open(f'{BASE}/clob-2026-11-25.jsonl.gz', 'rt') as fh:
    for l in fh:
        r = json.loads(l)
        slug = r.get('slug', '')
        if not slug.startswith('btc-updown-5m-'):
            continue
        ws = int(slug.rsplit('-', 1)[1])
        if ws in want and r['outcome'] == want[ws] and ws + 262 <= r['_recv'] <= ws + 270:
            if ws not in best or r['_recv'] > best[ws]['_recv']:
                best[ws] = r
for ws, r in sorted(best.items()):
    print(f"--- {ws} lagging={want[ws]} recv+{r['_recv']-ws:.1f}s ask={r.get('ask')} bid={r.get('bid')}")
    print('    asks ladder (price,size):', r.get('asks'))
    print('    bids ladder (price,size):', r.get('bids'))
print('DONE', flush=True)
