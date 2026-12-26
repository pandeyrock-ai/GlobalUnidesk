#!/usr/bin/env bash
# Updates a running bot to a branch or commit, and puts the old version back if the new one does not start.
#   sudo bash update.sh <branch>        update
#   sudo bash update.sh --undo <dir>    go back to a backup made by an earlier update
# Keeps .env and the customer data. Touches only the bot, never the website.
set -euo pipefail

APP="${APP:-/opt/whatsapp-ai-agent}"
BACKUPS="${BACKUPS:-/root/whatsapp-agent-backups}"
PORT="${PORT:-8000}"
SERVICE=whatsapp-agent
say() { printf '\n==> %s\n' "$*"; }
die() { printf '\nERROR: %s\n' "$*" >&2; exit 1; }
repo() { git -c safe.directory="$APP" -C "$APP" "$@"; }

healthy() {
  for _ in $(seq 1 15); do
    curl -fsS --max-time 3 "http://127.0.0.1:$PORT/health" >/dev/null 2>&1 && return 0
    sleep 1
  done
  return 1
}

# The data is left as it is: older versions can read it, and restoring a copy would lose newer messages.
undo() {
  repo checkout -q --detach "$(cat "$1/commit")"
  "$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
  chown -R --reference="$1/owner" "$APP"
  systemctl restart "$SERVICE"
  healthy || die "the old version did not start either. See: journalctl -u $SERVICE -n 50"
}

[ "$(id -u)" = 0 ] || die "run as root"
[ -d "$APP/.git" ] || die "$APP is not a git copy of the bot"

if [ "${1:-}" = --undo ]; then
  [ -f "${2:-}/commit" ] || die "usage: update.sh --undo <backup folder>"
  undo "$2"
  say "Old version is running again"
  exit 0
fi

REF="${1:?usage: update.sh <branch>}"
CHANGED=$(repo status --porcelain --untracked-files=no)
[ -z "$CHANGED" ] || die "files were edited on the server; save those edits first:
$CHANGED"

say "Downloading $REF"
repo fetch -q origin "$REF"
NEW=$(repo rev-parse FETCH_HEAD)

DIR="$BACKUPS/$(date +%Y%m%d-%H%M%S)"
say "Backing up to $DIR"
umask 077
mkdir -p "$DIR"
repo rev-parse HEAD > "$DIR/commit"
cp -p "$APP/.env" "$DIR/env"
touch "$DIR/owner" && chown --reference="$APP" "$DIR/owner"
DB=$(sed -n 's/^DB_PATH=//p' "$APP/.env" | tail -1)
DB="$APP/${DB:-data/agent.db}"
if [ -f "$DB" ]; then
  python3 -I -c 'import sqlite3,sys; sqlite3.connect(sys.argv[1]).backup(sqlite3.connect(sys.argv[2]))' "$DB" "$DIR/agent.db"
fi
umask 022

say "Installing $NEW"
trap 'say "Update failed, putting the old version back"; trap - ERR; undo "$DIR"; exit 1' ERR
repo checkout -q --detach "$NEW"
"$APP/.venv/bin/pip" install -q -r "$APP/requirements.txt"
chown -R --reference="$DIR/owner" "$APP"
systemctl restart "$SERVICE"
healthy
trap - ERR

say "Updated and running. To go back: bash $APP/deploy/update.sh --undo $DIR"
grep -q '^OWNER_WHATSAPP_NUMBER=[0-9+]' "$APP/.env" || echo "WARNING: OWNER_WHATSAPP_NUMBER is empty, so staff get no handoff alerts."
