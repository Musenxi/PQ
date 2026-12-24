#!/bin/bash
# Daily backup of PF data + study code/results to Musenxi/PQ (public repo).
# Only public market data and code; never secrets. Set up 2026-12-20 at lizi's instruction.
set -euo pipefail
export GIT_SSH_COMMAND="ssh -i /home/hatch/.ssh/id_ed25519 -o IdentitiesOnly=yes -o UserKnownHostsFile=/home/hatch/.ssh/known_hosts"
REPO=~/workspace/PQ-push
cd "$REPO"
git pull --rebase -q || true

mkdir -p data/pf-recorder pf-study pf-recorder-src
# completed recorder days: since the Tokyo move, synced days arrive as .jsonl and
# are never gzipped locally, so gzip any completed day (not today UTC) missing .gz
TODAY=$(date -u +%F)
for f in ~/workspace/pf-recorder/data/pfbook-*.jsonl; do
  d=$(basename "$f" .jsonl); d=${d#pfbook-}
  if [ "$d" != "$TODAY" ] && [ ! -f "$f.gz" ]; then gzip -k -f "$f"; fi
done
cp -n ~/workspace/pf-recorder/data/pfbook-*.jsonl.gz data/pf-recorder/ 2>/dev/null || true
# The recorder gzips finished days on the host it runs on. Days synced from Tokyo
# may exist here only as .jsonl, so compress those into the repo. The source stays
# as it is: a .gz next to it would make the evaluators read the day twice.
TODAY=$(date -u +%F)
for f in ~/workspace/pf-recorder/data/pfbook-*.jsonl; do
  [ -s "$f" ] || continue
  d=$(basename "$f" .jsonl); d=${d#pfbook-}
  out="data/pf-recorder/pfbook-$d.jsonl.gz"
  if [[ "$d" < "$TODAY" && ! -e "$out" ]]; then
    if gzip -c "$f" > "$out.tmp"; then mv "$out.tmp" "$out"; else rm -f "$out.tmp"; fi
  fi
done
YDAY=$(date -u -d yesterday +%F)
[ -e "data/pf-recorder/pfbook-$YDAY.jsonl.gz" ] || echo "WARNING: no recorder data for $YDAY"
# study code, specs, results (exclude big raw binance dumps and caches)
rsync -a --exclude '__pycache__' --exclude 'binance-*.jsonl' \
  --include '*/' --include '*.py' --include '*.md' --include '*.txt' --include '*.json' \
  --exclude '*' ~/workspace/pf-study/ pf-study/
# recorder source + watchdog (no binary, no keys)
rsync -a --exclude 'target' ~/workspace/pf-recorder-rust/src pf-recorder-src/ 2>/dev/null || true
cp ~/workspace/pf-recorder-rust/Cargo.toml pf-recorder-src/ 2>/dev/null || true
cp ~/workspace/pf-recorder/watchdog.sh pf-recorder-src/ 2>/dev/null || true
cp ~/workspace/pf-recorder/backup_to_pq.sh pf-recorder-src/ 2>/dev/null || true

git add data/pf-recorder pf-study pf-recorder-src
if git diff --cached --quiet; then
  echo "nothing new to back up"
  exit 0
fi
git -c user.name=Musenxi -c user.email=Musenxi@users.noreply.github.com \
  commit -q -m "PF data backup $(date -u +%F)" \
  -m "Co-authored-by: Musenxi <Musenxi@users.noreply.github.com>"
git pull --rebase -q || true
git push -q
echo "backup pushed $(date -u +%FT%TZ)"
