#!/usr/bin/env bash
set -Eeuo pipefail

src=$(cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=scripts/common.sh
. "$src/scripts/common.sh"
if [[ ${1:-} = --help || ${1:-} = -h ]]; then
    echo 'Nutzung: bash update.sh aus der neu entpackten MiniPBX-Version.'
    exit
fi
[[ $# = 0 ]] || die 'update.sh erwartet keine Argumente.'
require_target
[[ -x "$PBX_ROOT/current/venv/bin/python" ]] || die 'MiniPBX ist noch nicht installiert.'
old_release=$(readlink -f "$PBX_ROOT/current")
old_ast=$(readlink -f "$PBX_ROOT/asterisk/current")
ensure_layout
install_dependencies
create_release "$src"
new_ast=$(bash "$src/scripts/build-asterisk.sh")
archive="$PBX_BACKUPS/vor-update-$(date -u +%Y%m%dT%H%M%S%N).tar.gz"
active=0
if systemctl is-active --quiet "$PBX_SERVICE"; then active=1; fi
locations="$PBX_ETC/nginx-locations.conf"
old_locations=$(mktemp "$PBX_ETC/.nginx-locations.XXXXXXXX")
cp -p "$locations" "$old_locations"
locations_changed=0

rollback_update() {
    local rc=$?
    if ((rc)); then
        if ((locations_changed)); then
            mv -f "$old_locations" "$locations"
            if systemctl is-active --quiet nginx; then systemctl reload nginx || true; fi
        fi
        systemctl stop "$PBX_SERVICE" || true
        switch_link "$PBX_ROOT/asterisk/current" "$old_ast"
        switch_link "$PBX_ROOT/current" "$old_release"
        if ((active)); then systemctl start "$PBX_SERVICE" || true; fi
        printf 'Alte Programme reaktiviert. Backup, falls erstellt: %s\n' "$archive" >&2
    fi
    rm -f "$old_locations"
}
if [[ ${PBX_BROWSER_UPDATE:-0} = 1 ]]; then
    /usr/bin/python3 -I "$PBX_ROOT/scripts/github_update.py" --idle
fi
trap rollback_update EXIT
systemctl stop "$PBX_SERVICE"
snapshot "$archive"
switch_link "$PBX_ROOT/asterisk/current" "$new_ast"
switch_link "$PBX_ROOT/current" "$RELEASE"
systemctl start "$PBX_SERVICE"
health || die 'Neue Version startet nicht. Prüfe das Systemjournal.'
install_nginx_boot_wait "$src"
locations_changed=1
install -m 0644 "$src/scripts/nginx-locations.conf" "$locations"
nginx -t
systemctl start nginx
systemctl reload nginx
install_web_updater "$src"
rm -f "$old_locations"
trap - EXIT
install -m 0644 "$src/scripts/common.sh" "$PBX_ROOT/scripts/common.sh"
install -m 0750 "$src/backup.sh" "$src/configure-https.sh" "$PBX_ROOT/"
printf 'MiniPBX aktualisiert. Sicherung: %s\n' "$archive"
