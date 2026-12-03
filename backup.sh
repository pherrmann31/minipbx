#!/usr/bin/env bash
set -Eeuo pipefail

src=$(cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=scripts/common.sh
. "$src/scripts/common.sh"

case "$*" in
    --help|-h)
        echo 'Nutzung: bash backup.sh create [DATEI] | restore DATEI --yes'
        exit ;;
esac
require_target
[[ -x "$PBX_ROOT/current/venv/bin/python" ]] || die 'MiniPBX ist noch nicht installiert.'
mode=${1:-create}
active=0
temporary=
if systemctl is-active --quiet "$PBX_SERVICE"; then active=1; fi
cleanup() {
    local rc=$?
    if [[ -n $temporary ]]; then
        case "$temporary" in /var/lib/minipbx-restore-*) rm -rf -- "$temporary" ;; esac
    fi
    if ((active)); then systemctl start "$PBX_SERVICE" || true; fi
    return "$rc"
}
trap cleanup EXIT
case "$mode" in
    create)
        [[ $# -le 2 ]] || die 'Zu viele Argumente.'
        archive=${2:-"$PBX_BACKUPS/minipbx-$(date -u +%Y%m%dT%H%M%S%N).tar.gz"}
        systemctl stop "$PBX_SERVICE"
        snapshot "$archive"
        if ((active)); then systemctl start "$PBX_SERVICE"; health; active=0; fi
        printf 'Backup gespeichert: %s\n' "$archive"
        ;;
    restore)
        [[ $# = 3 && $3 = --yes && -f $2 ]] || die 'Wiederherstellung: backup.sh restore DATEI --yes'
        temporary=$(mktemp -d /var/lib/minipbx-restore-XXXXXXXX)
        "$PBX_ROOT/current/venv/bin/python" "$PBX_ROOT/current/tools/backup_tool.py" restore "$2" "$temporary"
        chown -R minipbx:minipbx "$temporary"
        find "$temporary" -type d -exec chmod 0700 {} +
        find "$temporary" -type f -exec chmod 0600 {} +
        systemctl stop "$PBX_SERVICE"
        previous="$PBX_DATA-before-$(date -u +%Y%m%dT%H%M%S%N)"
        mv -T -- "$PBX_DATA" "$previous"
        if ! mv -T -- "$temporary" "$PBX_DATA"; then
            mv -T -- "$previous" "$PBX_DATA"
            die 'Wiederherstellung konnte nicht verschoben werden.'
        fi
        if ! systemctl start "$PBX_SERVICE" || ! health; then
            systemctl stop "$PBX_SERVICE"
            mv -T -- "$PBX_DATA" "$temporary"
            mv -T -- "$previous" "$PBX_DATA"
            die 'Gesicherter Stand startete nicht. Die bisherigen Daten wurden zurückgeschoben.'
        fi
        active=0
        printf 'Wiederhergestellt. Telekom ist deaktiviert. Bisheriger Stand: %s\n' "$previous"
        ;;
    *) die 'Nutzung: backup.sh create [DATEI] | restore DATEI --yes' ;;
esac
