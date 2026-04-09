#!/bin/bash
# OpenClaw Rolling Backup Utility
BACKUP_DIR="/home/node/.openclaw/backups"
CONFIG_SRC="/home/node/.openclaw/openclaw.json"
MAX_BACKUPS=3

mkdir -p "$BACKUP_DIR"

# Create timestamped backup
TIMESTAMP=$(date +%Y%m%d%H%M%S)
cp "$CONFIG_SRC" "$BACKUP_DIR/openclaw_$TIMESTAMP.json"

# Enforce rolling limit (keep latest 3)
ls -1tr "$BACKUP_DIR"/openclaw_*.json | head -n -"$MAX_BACKUPS" | xargs -r rm

echo "Backup sequence complete: openclaw_$TIMESTAMP.json created. Rolling limit enforced."
