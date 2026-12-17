#!/usr/bin/env bash
# Usage: sudo scripts/migrate_to_srv.sh <old data dir> <old ollama dir>. Copies only; originals stay.
set -euo pipefail
OLD_DATA=${1:?old data dir}; OLD_OLLAMA=${2:?old ollama dir}; SRV=${SRV:-/srv}
if command -v docker >/dev/null && docker ps --format '{{.Names}}' | grep -Eq 'jarvis|ollama'; then
  echo "Stop the jarvis and ollama containers first."; exit 1; fi
[ -f "$OLD_DATA/jarvis.db" ] || { echo "No database at $OLD_DATA/jarvis.db"; exit 1; }
[ -d "$OLD_OLLAMA/models" ] || { echo "No models folder in $OLD_OLLAMA"; exit 1; }
[ ! -e "$SRV/jarvis/data/jarvis.db" ] && [ ! -e "$SRV/ollama/models" ] || { echo "Destination already has data; not overwriting."; exit 1; }
mkdir -p "$SRV/jarvis/data/backups" "$SRV/jarvis/logs" "$SRV/ollama"
need=$(( $(du -sk "$OLD_OLLAMA" | cut -f1) + 3 * $(du -sk "$OLD_DATA" | cut -f1) ))
[ "$(df -Pk "$SRV" | awk 'NR==2{print $4}')" -gt "$need" ] || { echo "Not enough free space in $SRV (need ${need} KB)."; exit 1; }
rm -rf "$SRV/ollama/.partial" "$SRV/jarvis/data/jarvis.db.partial"  # leftovers of an interrupted run
python3 - "$OLD_DATA/jarvis.db" "$SRV/jarvis/data" <<'PY'
import sqlite3, sys, time
src = sqlite3.connect(sys.argv[1])
def counts(c):
    tables = [r[0] for r in c.execute("select name from sqlite_master where type='table' order by name")]
    return {t: c.execute(f'select count(*) from "{t}"').fetchone()[0] for t in tables}
for path in (f"{sys.argv[2]}/backups/pre-srv-{int(time.time())}.db", f"{sys.argv[2]}/jarvis.db.partial"):
    dst = sqlite3.connect(path)
    src.backup(dst)
    assert dst.execute("pragma integrity_check").fetchone()[0] == "ok", "integrity check failed"
    assert counts(dst) == counts(src), "row counts differ"
    dst.close()
print("Database verified:", counts(src))
PY
cp -a "$OLD_OLLAMA/." "$SRV/ollama/.partial"
diff -rq "$OLD_OLLAMA/models" "$SRV/ollama/.partial/models"
# Publish only after both copies verified.
find "$SRV/ollama/.partial" -mindepth 1 -maxdepth 1 -exec mv -t "$SRV/ollama" {} +
rmdir "$SRV/ollama/.partial"
mv "$SRV/jarvis/data/jarvis.db.partial" "$SRV/jarvis/data/jarvis.db"
chown -R 10001:10001 "$SRV/jarvis/data" "$SRV/jarvis/logs"
echo "Copied and verified. Keep the originals until you have signed in and chatted."
