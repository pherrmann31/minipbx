#!/usr/bin/env bash
set -Eeuo pipefail

src=$(cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=scripts/common.sh
. "$src/scripts/common.sh"

ip=192.168.50.135
phone_networks=192.168.50.0/24
admin_networks=192.168.50.0/24
allow_http=0
while (($#)); do
    case "$1" in
        --ip) [[ $# -ge 2 ]] || die 'IPv4-Adresse fehlt.'; ip=$2; shift ;;
        --phone-networks) [[ $# -ge 2 ]] || die 'Telefonnetze fehlen.'; phone_networks=$2; shift ;;
        --admin-networks) [[ $# -ge 2 ]] || die 'Verwaltungsnetze fehlen.'; admin_networks=$2; shift ;;
        --allow-http-provisioning) allow_http=1 ;;
        --help|-h)
            echo 'Nutzung: bash install.sh [--ip IPv4] [--phone-networks CIDR[,CIDR]] [--admin-networks CIDR[,CIDR]] [--allow-http-provisioning]'
            exit ;;
        *) die "Unbekannte Option: $1" ;;
    esac
    shift
done
require_target
[[ ! -e "$PBX_ROOT/current" ]] || die 'MiniPBX ist installiert. Verwende update.sh.'
ensure_layout
install_dependencies
python3 - "$ip" "$phone_networks" "$admin_networks" <<'PY'
import ipaddress
import sys

ip = ipaddress.IPv4Address(sys.argv[1])
if ip.is_unspecified or ip.is_loopback or ip.is_multicast:
    raise SystemExit("Die Web- und SIP-Adresse muss eine lokale Unicast-IPv4 sein.")
for raw in sys.argv[2:]:
    for value in raw.split(","):
        network = ipaddress.IPv4Network(value)
        if network.prefixlen == 0:
            raise SystemExit("Verwaltungs- und Telefonnetze dürfen kein /0 enthalten.")
PY
ip -o -4 addr show | awk '{sub(/\/.*/, "", $4); print $4}' | grep -Fx "$ip" >/dev/null \
    || die "Die IPv4-Adresse $ip ist im Container nicht aktiv."
create_release "$src"
ast=$(bash "$src/scripts/build-asterisk.sh")
switch_link "$PBX_ROOT/asterisk/current" "$ast"

cat > "$PBX_ETC/minipbx.env" <<EOF
PBX_DATA=$PBX_DATA
PBX_WEB=$PBX_ROOT/current/web
PBX_WEB_PORT=8080
PBX_SIP_BIND=$ip
PBX_SIP_PORT=5060
PBX_TELEKOM_TRANSPORT=udp
PBX_PHONE_NETWORKS=$phone_networks,$ip/32
PBX_PROVISION_NETWORKS=$phone_networks
PBX_PROVISION_HTTP=$allow_http
PBX_PUBLIC_URL=http://$ip
PBX_EXTERNAL_IPV4=
PBX_LOCAL_NETWORKS=
PBX_RTP_START=20000
PBX_RTP_END=20199
PBX_ASTERISK_BIN=$PBX_ROOT/asterisk/current/sbin/asterisk
PBX_ASTERISK_MODULES=$PBX_ROOT/asterisk/current/lib/asterisk/modules
PBX_ASTERISK_DATA=$PBX_ROOT/asterisk/current/var/lib/asterisk
LD_LIBRARY_PATH=$PBX_ROOT/asterisk/current/lib
TZ=Europe/Berlin
EOF
chmod 0600 "$PBX_ETC/minipbx.env"
{
    printf 'allow %s;\n' "$ip"
    IFS=, read -r -a networks <<< "$admin_networks"
    for network in "${networks[@]}"; do printf 'allow %s;\n' "$network"; done
    printf 'deny all;\n'
} > "$PBX_ETC/admin-allow.conf"
install -m 0644 "$src/scripts/nginx-locations.conf" "$PBX_ETC/nginx-locations.conf"
install -m 0644 "$src/scripts/minipbx.service" /etc/systemd/system/minipbx.service
install -d -m 0755 "$PBX_ROOT/scripts"
install -m 0644 "$src/scripts/common.sh" "$PBX_ROOT/scripts/common.sh"
install -m 0750 "$src/backup.sh" "$src/configure-https.sh" "$PBX_ROOT/"
if [[ -f $PBX_NGINX ]]; then
    cp -a -- "$PBX_NGINX" "$PBX_ETC/nginx-before-install"
fi

rollback_install() {
    local rc=$?
    if ((rc)); then
        systemctl disable --now "$PBX_SERVICE" >/dev/null 2>&1 || true
        rm -f -- "$PBX_ROOT/current"
        if [[ -f "$PBX_ETC/nginx-before-install" ]]; then
            cp -a -- "$PBX_ETC/nginx-before-install" "$PBX_NGINX"
        else
            rm -f -- "$PBX_NGINX"
        fi
        nginx -t >/dev/null 2>&1 && systemctl reload nginx || true
    fi
}
trap rollback_install EXIT

cat > "$PBX_NGINX" <<EOF
server {
    listen $ip:80;
    server_name $ip;
    client_max_body_size 64m;
    include $PBX_ETC/nginx-locations.conf;
}
EOF
nginx -t
switch_link "$PBX_ROOT/current" "$RELEASE"
setup_code=$(run_app "$RELEASE" setup-code)
if [[ -n $setup_code ]]; then
    install -m 0600 /dev/null /root/minipbx-setup-code.txt
    printf '%s\n' "$setup_code" > /root/minipbx-setup-code.txt
fi
unset setup_code
systemctl daemon-reload
systemctl enable --now "$PBX_SERVICE"
health || die 'MiniPBX startet nicht. Prüfe journalctl -u minipbx -n 100.'
systemctl enable --now nginx
systemctl reload nginx
web_url="http://$ip/api/health"
# systemctl reload signals Nginx before a new worker starts serving requests.
if ! web_reply=$(curl -fsS --noproxy '*' --max-time 3 --retry 12 --retry-all-errors \
    --retry-delay 1 --retry-max-time 15 "$web_url" 2>/dev/null) \
    || [[ $web_reply != '{"ok":true}' ]]; then
    web_status=$(curl -sS --noproxy '*' --max-time 3 -o /dev/null -w '%{http_code}' "$web_url" || true)
    die "Webprüfung fehlgeschlagen (HTTP ${web_status:-unbekannt}). Prüfe journalctl -u nginx -n 40 --no-pager."
fi
install_nginx_boot_wait "$src"
install_web_updater "$src"
trap - EXIT
printf 'MiniPBX ist erreichbar unter http://%s\n' "$ip"
if [[ -f /root/minipbx-setup-code.txt ]]; then
    printf '%s\n' 'Lege im Browser dein Admin-Passwort fest. Einrichtungscode: /root/minipbx-setup-code.txt (nur root).'
fi
printf '%s\n' 'Eine interne SIP-Abnahme ist im README beschrieben.'
