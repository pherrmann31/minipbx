#!/usr/bin/env bash
set -Eeuo pipefail

usage() {
    cat <<'EOF'
Auf dem Proxmox-Knoten als root ausführen.
  bash proxmox-helper.sh install --id ID --ip IPv4 [--admin-networks CIDR] [--phone-networks CIDR]
  bash proxmox-helper.sh install --id ID --ip IPv4 --create --gateway IPv4 --bridge vmbr0 [--storage DATA] [--template-storage local] [--vlan 123] [--prefix 24]
  bash proxmox-helper.sh update --id ID --ip IPv4

--create legt einen unprivilegierten Debian-13-Container namens minipbx an
mit 2 Kernen, 4096 MB RAM, 32 GB Festplatte und Autostart. Die ID muss frei sein.
Ohne --create wird ein vorhandener Container auf diesem Knoten verwendet.
Bei install lassen sich die Netzfreigaben als kommagetrennte CIDRs angeben.
Ohne Angabe gilt für beide Netze das IPv4-Subnetz zu --prefix (Standard 24).
EOF
}

die() { printf '%s\n' "$*" >&2; exit 1; }

case ${1:-} in
    -h|--help) usage; exit ;;
    install|update) action=$1; shift ;;
    *) usage >&2; exit 2 ;;
esac
id=
ip=
prefix=24
create=0
gateway=
bridge=
vlan=
storage=DATA
template_storage=local
admin_networks=
phone_networks=
while (($#)); do
    case "$1" in
        --create) create=1; shift; continue ;;
        -h|--help) usage; exit ;;
    esac
    [[ $# -ge 2 && -n $2 && $2 != --* ]] || die "Wert fehlt für $1."
    case "$1" in
        --id) id=$2 ;;
        --ip) ip=$2 ;;
        --prefix) prefix=$2 ;;
        --gateway) gateway=$2 ;;
        --bridge) bridge=$2 ;;
        --vlan) vlan=$2 ;;
        --storage) storage=$2 ;;
        --template-storage) template_storage=$2 ;;
        --admin-networks) admin_networks=$2 ;;
        --phone-networks) phone_networks=$2 ;;
        *) die "Unbekannte Option: $1" ;;
    esac
    shift 2
done

[[ $id =~ ^[1-9][0-9]{2,8}$ ]] || die 'Gib eine gültige Container-ID mit --id an.'
[[ $EUID -eq 0 ]] && command -v pct >/dev/null || die 'Starte dieses Skript als root in der Shell des Proxmox-Knotens.'
[[ $action = install || $create = 0 ]] || die '--create ist nur bei install möglich.'
subnet=$(python3 - "$ip" "$prefix" "$gateway" "$admin_networks" "$phone_networks" <<'PY'
from ipaddress import IPv4Address, IPv4Network
import sys

ip, prefix, gateway, *networks = sys.argv[1:]
try:
    target = IPv4Address(ip)
    if target.is_unspecified or target.is_loopback or target.is_multicast:
        raise ValueError()
    subnet = IPv4Network(f"{ip}/{int(prefix)}", strict=False)
    if subnet.prefixlen == 0:
        raise ValueError()
    if gateway:
        IPv4Address(gateway)
    for entries in filter(None, networks):
        for entry in entries.split(","):
            if IPv4Network(entry).prefixlen == 0:
                raise ValueError()
except ValueError:
    sys.exit("Ungültige IPv4-Adresse, Netzmaske oder Netzfreigabe.")
print(subnet)
PY
)
src=$(cd -- "$(dirname -- "$0")" && pwd)
if ((create)); then
    [[ -n $gateway && $bridge =~ ^[a-zA-Z0-9_.-]+$ ]] || die 'Für --create sind --gateway und --bridge erforderlich.'
    [[ $storage =~ ^[a-zA-Z][a-zA-Z0-9_.-]*$ && $template_storage =~ ^[a-zA-Z][a-zA-Z0-9_.-]*$ ]] || die 'Ungültiger Proxmox-Storage.'
    [[ -z $vlan || $vlan =~ ^[1-9][0-9]{0,3}$ && $vlan -le 4094 ]] || die 'Das VLAN muss zwischen 1 und 4094 liegen.'
    if pct config "$id" >/dev/null 2>&1; then
        die "Container $id existiert bereits. Verwende ihn ohne --create oder wähle eine freie ID."
    fi
else
    pct config "$id" >/dev/null || die "Container $id wurde auf diesem Knoten nicht gefunden."
fi

archive=$(mktemp)
guest_dir=
cleanup() {
    if [[ $guest_dir =~ ^/root/minipbx-deploy\.[[:alnum:]]{8}$ ]]; then
        pct exec "$id" -- rm -rf -- "$guest_dir" >/dev/null 2>&1 || true
    fi
    rm -f -- "$archive"
}
trap cleanup EXIT
tar --exclude=__pycache__ --exclude='*.pyc' -czf "$archive" -C "$src" VERSION \
    install.sh update.sh backup.sh configure-https.sh requirements.txt minipbx scripts \
    tests/__init__.py tests/pbx_smoke.py frontend/package.json frontend/package-lock.json \
    frontend/build.mjs frontend/index.html frontend/src

if ((create)); then
    pattern='^debian-13-standard_[^ ]+_amd64[.]tar[.](zst|gz|xz)$'
    volume=$(pveam list "$template_storage" | awk -v pattern="$pattern" '
        { split($1, parts, "/"); if (parts[2] ~ pattern) print $1 }
    ' | sort -V | tail -n 1)
    if [[ -z $volume ]]; then
        pveam update
        template=$(pveam available --section system | awk -v pattern="$pattern" '
            $2 ~ pattern { print $2 }
        ' | sort -V | tail -n 1)
        [[ -n $template ]] || die 'Kein Standard-Template für Debian 13 AMD64 gefunden.'
        pveam download "$template_storage" "$template"
        volume="$template_storage:vztmpl/$template"
    fi
    net="name=eth0,bridge=$bridge,ip=$ip/$prefix,gw=$gateway"
    if [[ -n $vlan ]]; then
        net+=",tag=$vlan"
    fi
    pct create "$id" "$volume" --hostname minipbx --ostype debian \
        --unprivileged 1 --cores 2 --memory 4096 --rootfs "$storage:32" \
        --net0 "$net" --onboot 1
fi

if [[ $(pct status "$id") = 'status: stopped' ]]; then
    pct start "$id"
fi
guest_ready() {
    pct exec "$id" -- bash -c '
        . /etc/os-release
        [[ $ID = debian && $VERSION_ID = 13 && $(dpkg --print-architecture) = amd64 ]] || exit 2
        [[ -d /run/systemd/system ]] || exit 1
        ip -o -4 addr show to "$1/32" | grep -q .
    ' bash "$ip"
}
for ((attempt=1; ; attempt++)); do
    if guest_ready; then
        break
    else
        status=$?
    fi
    [[ $status != 2 ]] || die "Container $id benötigt Debian 13 AMD64."
    ((attempt < 20)) || die "Prüfe, ob Debian in Container $id läuft und die Adresse $ip aktiv ist."
    sleep 2
done

guest_dir=$(pct exec "$id" -- mktemp -d /root/minipbx-deploy.XXXXXXXX)
[[ $guest_dir =~ ^/root/minipbx-deploy\.[[:alnum:]]{8}$ ]] || die 'Unerwarteter temporärer Pfad im Container.'
pct push "$id" "$archive" "$guest_dir/source.tar.gz"
pct exec "$id" -- tar -xzf "$guest_dir/source.tar.gz" --no-same-owner -C "$guest_dir"
if [[ $action = install ]]; then
    pct exec "$id" -- bash "$guest_dir/install.sh" --ip "$ip" \
        --admin-networks "${admin_networks:-$subnet}" --phone-networks "${phone_networks:-$subnet}"
    printf '\nEinrichtungscode privat vom Proxmox-Knoten abrufen:\n  pct exec %s -- cat /root/minipbx-setup-code.txt\n' "$id"
else
    pct exec "$id" -- bash "$guest_dir/update.sh"
fi
