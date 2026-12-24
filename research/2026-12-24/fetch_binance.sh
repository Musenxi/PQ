#!/bin/bash
# Public Binance history used by this study. Run inside $PQ_WORK.
set -eu
U=https://data.binance.vision/data/spot/daily
mkdir -p bn ag tr
get(){ [ -s "$2" ] || curl -sf -m 100 -o "$2" "$1" || echo "miss $1"; }
for s in BTCUSDT ETHUSDT BNBUSDT; do
  for d in $(seq -w 3 23); do get $U/klines/$s/1s/$s-1s-2026-12-$d.zip bn/$s-1s-2026-12-$d.zip; done
  for d in $(seq -w 3 22); do get $U/aggTrades/$s/$s-aggTrades-2026-12-$d.zip ag/$s-$d.zip; done
  for x in 10-{01..31} 11-{01..30} 12-01 12-02; do get $U/klines/$s/1s/$s-1s-2026-$x.zip tr/$s-2026-$x.zip; done
done
