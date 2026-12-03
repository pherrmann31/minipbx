#!/usr/bin/env bash
set -Eeuo pipefail

src=$(cd -- "$(dirname -- "$0")" && pwd)
# shellcheck source=scripts/common.sh
. "$src/scripts/common.sh"
if [[ ${1:-} = --help || ${1:-} = -h ]]; then
    echo 'Nutzung: bash configure-https.sh DNS-NAME ZERTIFIKAT-MIT-KETTE PEM-SCHLÜSSEL'
    exit
fi
[[ $# = 3 ]] || die 'Erwartet: DNS-Name, Zertifikat mit Zwischenzertifikaten und privater Schlüssel.'
require_target
[[ -x "$PBX_ROOT/current/venv/bin/python" && -f $PBX_NGINX ]] || die 'MiniPBX ist noch nicht installiert.'
host=$1
[[ $host =~ ^[[:alnum:]][[:alnum:].-]*[.][[:alnum:]]+$ ]] || die 'Gib einen lokalen DNS-Namen wie pbx.intern.example ein.'
env_file="$PBX_ETC/minipbx.env"
ip=$(sed -n 's/^PBX_SIP_BIND=//p' "$env_file")
[[ $ip =~ ^[0-9.]+$ && $ip != 0.0.0.0 ]] || die 'Das Skript benötigt die IPv4-Bindung aus der Installation.'
openssl x509 -in "$2" -noout -checkend 0 >/dev/null || die 'Das Zertifikat ist abgelaufen oder ungültig.'
openssl x509 -in "$2" -noout -checkhost "$host" | grep -q 'does match certificate' \
    || die 'Der DNS-Name muss im Zertifikat enthalten sein.'
cert_key=$(openssl x509 -in "$2" -pubkey -noout | openssl pkey -pubin -outform DER | sha256sum)
private_key=$(openssl pkey -in "$3" -passin pass: -pubout -outform DER | sha256sum)
[[ $cert_key = "$private_key" ]] || die 'Privater Schlüssel und Zertifikat passen nicht zusammen.'

cert_dir=$(mktemp -d "$PBX_ETC/tls-XXXXXXXX")
install -m 0644 "$2" "$cert_dir/cert.pem"
install -m 0600 "$3" "$cert_dir/key.pem"
cp -a -- "$PBX_NGINX" "$cert_dir/previous.nginx"
cp -a -- "$env_file" "$cert_dir/previous.env"
rollback() {
    local rc=$?
    if ((rc)); then
        cp -a -- "$cert_dir/previous.nginx" "$PBX_NGINX"
        cp -a -- "$cert_dir/previous.env" "$env_file"
        nginx -t >/dev/null 2>&1 && systemctl reload nginx || true
        systemctl restart "$PBX_SERVICE" || true
    fi
}
trap rollback EXIT
cat > "$PBX_NGINX" <<EOF
server {
    listen $ip:80;
    server_name $host $ip;
    include $PBX_ETC/admin-allow.conf;
    location / { return 308 https://$host\$request_uri; }
}
server {
    listen $ip:443 ssl;
    server_name $host;
    ssl_certificate $cert_dir/cert.pem;
    ssl_certificate_key $cert_dir/key.pem;
    ssl_protocols TLSv1.2 TLSv1.3;
    ssl_session_tickets off;
    client_max_body_size 64m;
    include $PBX_ETC/nginx-locations.conf;
}
EOF
nginx -t
sed -i -e "s|^PBX_PUBLIC_URL=.*|PBX_PUBLIC_URL=https://$host|" \
    -e 's/^PBX_PROVISION_HTTP=.*/PBX_PROVISION_HTTP=0/' "$env_file"
systemctl restart "$PBX_SERVICE"
health || die 'Die Anwendung ist nach dem Neustart nicht erreichbar.'
systemctl reload nginx
trap - EXIT
printf 'HTTPS aktiviert: https://%s\n' "$host"
