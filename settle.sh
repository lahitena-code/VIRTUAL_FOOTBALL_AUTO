#!/usr/bin/env bash
set -Eeuo pipefail

ROOT="/teamspace/studios/this_studio/VIRTUAL_FOOTBALL_AUTO"
cd "$ROOT"

RESULT="raw_data/results/VFA_results_exact50_2026-09-20T17-53-10-270Z.json"
DB="database/virtual_football_auto.db"
BACKUP="database/backups/pre_settlement_$(date -u +%Y%m%dT%H%M%SZ).db"

if [ ! -f "$RESULT" ]; then
  echo "RESULT FILE NOT FOUND: $RESULT"
  exit 1
fi

echo "===== DRY RUN ====="
python -m ingestion.results.import_live_results "$RESULT" --dry-run

echo
echo "===== BACKUP ====="
mkdir -p database/backups
sqlite3 "$DB" ".backup '$BACKUP'"
CHECK="$(sqlite3 "$BACKUP" "PRAGMA integrity_check;")"
echo "Backup integrity: $CHECK"
if [ "$CHECK" != "ok" ]; then
  echo "BACKUP INTEGRITY FAILED"
  exit 1
fi
echo "BACKUP: $BACKUP"

echo
echo "===== SETTLE ====="
python -m ingestion.results.import_live_results "$RESULT"

echo
echo "===== LATEST RESULT BATCH ====="
sqlite3 -header -column "$DB" "
SELECT
 batch_id,
 status,
 rows_seen,
 rows_accepted,
 rows_rejected,
 parser_version,
 imported_at_utc
FROM import_batches
WHERE batch_type='RESULTS_HAR'
ORDER BY imported_at_utc DESC
LIMIT 1;
"

echo
echo "===== DATABASE INTEGRITY ====="
sqlite3 "$DB" "PRAGMA integrity_check;"

echo
echo "===== FOREIGN KEY CHECK ====="
sqlite3 "$DB" "PRAGMA foreign_key_check;"

echo
echo "===== SETTLEMENT COMPLETE ====="
