#!/usr/bin/env sh
# Signal360 SQLite backup — safe hot-copy using SQLite's .backup command.
# Works whether Signal360 is running or stopped.
#
# Usage:
#   ./deploy/backup.sh                         # backs up to ./backups/
#   BACKUP_DIR=/mnt/nas ./deploy/backup.sh     # custom destination
#   docker exec signal360 sh deploy/backup.sh  # run inside container
#
# Add to crontab for nightly backups:
#   0 2 * * * docker exec signal360 sh /app/deploy/backup.sh >> /var/log/signal360-backup.log 2>&1
set -e

DB_FILE="${SIGNAL360_DB_PATH:-/data/signal360.sqlite3}"
BACKUP_DIR="${BACKUP_DIR:-/data/backups}"
TIMESTAMP=$(date -u +"%Y%m%dT%H%M%SZ")
DEST="$BACKUP_DIR/signal360_$TIMESTAMP.sqlite3"
KEEP_DAYS="${BACKUP_KEEP_DAYS:-7}"

mkdir -p "$BACKUP_DIR"

if [ ! -f "$DB_FILE" ]; then
    echo "[backup] ERROR: database not found at $DB_FILE"
    exit 1
fi

# SQLite .backup is a safe online backup — consistent even while writes happen
python3 -c "
import sqlite3, sys
src = sqlite3.connect('$DB_FILE')
dst = sqlite3.connect('$DEST')
src.backup(dst)
dst.close()
src.close()
rows = sqlite3.connect('$DEST').execute('SELECT COUNT(*) FROM stories').fetchone()[0]
print(f'[backup] Backed up {rows} stories to $DEST')
"

# Prune backups older than KEEP_DAYS
find "$BACKUP_DIR" -name "signal360_*.sqlite3" -mtime "+$KEEP_DAYS" -delete 2>/dev/null || true
echo "[backup] Pruned backups older than ${KEEP_DAYS} days."
