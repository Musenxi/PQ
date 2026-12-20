#!/usr/bin/env python3
"""Debug v2 (streaming, bounded memory): what do recorder clob Up/Down rows contain?"""
import json, gzip, collections, statistics

BASE = '/root/polymarket-recorder/data'
last = {}          # (slug, outcome) -> row
order = collections.deque()  # keys in arrival order for eviction
sums = []
n_pair = 0
mirror_hits = 0
copy_hits = 0
outcomes = collections.Counter()
samples = []
total = 0
with gzip.open(f'{BASE}/clob-2026-11-25.jsonl.gz', 'rt') as fh:
    for l in fh:
        r = json.loads(l)
        total += 1
        oc = r.get('outcome')
        outcomes[oc] += 1
        key = (r['slug'], oc)
        other = last.get((r['slug'], 'Down' if oc == 'Up' else 'Up'))
        if other is not None and abs(other['_recv'] - r['_recv']) <= 1.5:
            u = r if oc == 'Up' else other
            dn = other if oc == 'Up' else r
            if u.get('ask') is not None and dn.get('ask') is not None and u.get('bid') is not None:
                n_pair += 1
                sums.append(u['ask'] + dn['ask'])
                if abs(dn['ask'] - (1 - u['bid'])) < 0.011:
                    mirror_hits += 1
                if abs(dn['ask'] - u['ask']) < 0.001:
                    copy_hits += 1
                if len(samples) < 6:
                    samples.append((r['slug'], u['_recv'], u.get('bid'), u.get('ask'), dn.get('bid'), dn.get('ask')))
        last[key] = r
        order.append(key)
        if len(order) > 4000:
            old = order.popleft()
            if last.get(old) is not None and order.count(old) == 0:
                last.pop(old, None)
        if total >= 400000:
            break
print('rows read:', total)
print('outcome values:', dict(outcomes))
for s in samples:
    print('sample', s[0], 'recv', s[1], 'UP bid/ask:', s[2], s[3], '| DOWN bid/ask:', s[4], s[5])
print('pairs checked:', n_pair)
if sums:
    print('up_ask+down_ask: mean', round(statistics.mean(sums), 4), 'min', min(sums), 'max', max(sums))
print('down_ask == 1-up_bid (mirror):', mirror_hits, '| down_ask == up_ask (copy):', copy_hits)
print('DONE', flush=True)
