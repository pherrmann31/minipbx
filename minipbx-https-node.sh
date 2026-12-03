#!/usr/bin/env bash
set -Eeuo pipefail

fail() { printf '%s\n' "$*" >&2; exit 1; }

if [[ ${1:-} = --help || ${1:-} = -h ]]; then
    cat <<'HELP'
Auf dem Proxmox-Knoten ausführen:
  bash minipbx-https-node.sh CONTAINER-ID [DNS-NAME] [--ip IPv4] [--static-ip] [--dns-server IPv4]

--ip prüft die bereits konfigurierte MiniPBX-IP.
--static-ip übernimmt die aktive IPv4-Adresse samt Netzmaske und Gateway dauerhaft in Proxmox.
  Vorher dieselbe Adresse für den Container im DHCP-Server reservieren oder aus dessen Pool nehmen.
--dns-server legt optional den DNS-Server des Containers fest.
Das Skript prüft den DNS-Namen und aktiviert HTTPS. Den Host-(A)-Eintrag verwaltest du im LAN-DNS.
HELP
    exit 0
fi

[[ $# -ge 1 ]] || fail 'Gib die Container-ID an. Hilfe: --help'
[[ $EUID = 0 ]] && command -v pct >/dev/null || fail 'Starte dieses Skript als root in der Shell des Proxmox-Knotens.'
ct=$1
shift
name=pbx.intern.example
if [[ -n ${1:-} && $1 != --* ]]; then
    name=$1
    shift
fi
expected=
resolver=
static=0
while (($#)); do
    case "$1" in
        --static-ip) static=1; shift ;;
        --ip|--dns-server)
            [[ $# -ge 2 && -n $2 && $2 != --* ]] || fail "Wert fehlt für $1."
            case "$1" in
                --ip) expected=$2 ;;
                --dns-server) resolver=$2 ;;
            esac
            shift 2 ;;
        *) fail "Unbekannte Option: $1" ;;
    esac
done
[[ $ct =~ ^[1-9][0-9]{2,8}$ ]] || fail 'Ungültige Container-ID.'
[[ $name =~ ^[a-zA-Z0-9][a-zA-Z0-9.-]*\.[a-zA-Z0-9]+$ ]] || fail 'Gib einen gültigen DNS-Namen an.'

printf 'Prüfe MiniPBX in Container %s …\n' "$ct"
pct exec "$ct" -- test -x /opt/minipbx/configure-https.sh ||
    fail "Container $ct muss auf diesem Knoten laufen und MiniPBX muss vollständig installiert sein."
pct exec "$ct" -- test -s /etc/minipbx/minipbx.env ||
    fail "In Container $ct fehlt die MiniPBX-Konfiguration."
ip=$(pct exec "$ct" -- sed -n 's/^PBX_SIP_BIND=//p' /etc/minipbx/minipbx.env)
python3 - "$ip" "$resolver" <<'PY' || fail 'Die MiniPBX-Adresse oder der DNS-Server ist ungültig.'
import ipaddress
import sys

for value in [sys.argv[1]] + list(filter(None, sys.argv[2:])):
    address = ipaddress.IPv4Address(value)
    if address.is_unspecified or address.is_loopback or address.is_multicast:
        sys.exit(1)
PY
[[ -z $expected || $expected = "$ip" ]] || fail "MiniPBX ist für $ip eingerichtet. Erwartet wurde $expected."
address=$(pct exec "$ct" -- ip -o -4 addr show to "$ip/32")
[[ -n $address ]] || fail "Die für MiniPBX konfigurierte Adresse $ip ist im Container nicht aktiv."
printf 'Aktive MiniPBX-IP: %s\n' "$ip"

network_args=()
if ((static)); then
    net0=$(pct config "$ct" | sed -n 's/^net0: //p')
    interface=$(tr ',' '\n' <<< "$net0" | sed -n 's/^name=//p')
    [[ -n $net0 && -n $interface ]] || fail 'Der Container hat keine auswertbare Netzwerkkarte net0.'
    cidr=$(awk -v dev="$interface" '$2 == dev {print $4}' <<< "$address")
    [[ -n $cidr && $cidr != *$'\n'* ]] || fail "Die Adresse $ip ist nicht eindeutig auf $interface aktiv."
    gateway=$(pct exec "$ct" -- ip -4 route show default dev "$interface" |
        awk '$1 == "default" && $2 == "via" {print $3}')
    [[ -n $gateway && $gateway != *$'\n'* ]] || fail "Für $interface wurde kein eindeutiges IPv4-Gateway gefunden."
    updated=$(python3 - "$net0" "$cidr" "$gateway" <<'PY'
import ipaddress
import sys

net0, cidr, gateway = sys.argv[1:]
address = ipaddress.IPv4Interface(cidr)
if ipaddress.IPv4Address(gateway) not in address.network:
    sys.exit("Das laufende Gateway liegt außerhalb des IPv4-Subnetzes.")
fields = dict(item.split("=", 1) for item in net0.split(","))
fields.update(ip=str(address), gw=gateway)
print(",".join(f"{key}={value}" for key, value in fields.items()))
PY
)
    [[ $updated = "$net0" ]] || network_args+=(--net0 "$updated")
fi
if [[ -n $resolver ]]; then
    network_args+=(--nameserver "$resolver")
fi
if ((${#network_args[@]})); then
    pct set "$ct" "${network_args[@]}"
    printf '%s\n' 'Netzeinstellungen in Proxmox gespeichert. Ausstehende Änderungen greifen beim nächsten Containerstart.'
fi

dns_addresses=$(timeout 8 pct exec "$ct" -- getent -s dns ahostsv4 "$name" |
    awk '{print $1}' | sort -u) || dns_addresses=
if [[ $dns_addresses = "$ip" ]]; then
    printf 'DNS geprüft: %s → %s\n' "$name" "$ip"
else
    printf 'Setze im LAN-DNS den Host-(A)-Eintrag %s → %s. Aktuelle DNS-Antwort im Container: %s\n' \
        "$name" "$ip" "${dns_addresses:-keine}" >&2
fi

umask 077
ca=/root/minipbx-ca
install -d -m 0700 "$ca"
exec 9>"$ca/.https.lock"
flock -n 9 || fail 'Die HTTPS-Einrichtung läuft bereits.'

work=$(mktemp -d "$ca/.https.XXXXXXXX")
cleanup() {
    rm -f -- "$work/ca.key" "$work/ca.pem" "$work/server.key" "$work/server.pem" "$work/minipbx-ca.cer"
    rmdir -- "$work"
}
trap cleanup EXIT

if [[ ! -e $ca/ca.pem && ! -e $ca/ca.key ]]; then
    printf '%s\n' 'Erstelle eine neue lokale CA. Vergib jetzt ein Passwort für den privaten CA-Schlüssel.'
    openssl req -x509 -newkey rsa:3072 -sha256 -days 3650 -batch \
        -keyout "$work/ca.key" -out "$work/ca.pem" -subj '/CN=MiniPBX LAN CA' \
        -addext 'basicConstraints=critical,CA:TRUE,pathlen:0' \
        -addext 'keyUsage=critical,keyCertSign,cRLSign'
    mv -- "$work/ca.key" "$work/ca.pem" "$ca/"
else
    [[ -s $ca/ca.pem && -s $ca/ca.key ]] || fail "Die CA unter $ca ist unvollständig. Stelle ca.pem und ca.key aus der Sicherung wieder her."
    printf '%s\n' 'Verwende die vorhandene lokale CA.'
fi

openssl x509 -in "$ca/ca.pem" -noout -checkend 0 >/dev/null || fail 'Die lokale CA ist abgelaufen oder ungültig.'
printf 'Stelle das Zertifikat für %s aus. Gib beim Signieren das CA-Passwort ein.\n' "$name"
openssl req -new -x509 -CA "$ca/ca.pem" -CAkey "$ca/ca.key" \
    -newkey rsa:2048 -noenc -sha256 -days 365 \
    -keyout "$work/server.key" -out "$work/server.pem" -subj "/CN=$name" \
    -addext "subjectAltName=DNS:$name" \
    -addext 'basicConstraints=critical,CA:FALSE' \
    -addext 'keyUsage=critical,digitalSignature,keyEncipherment' \
    -addext 'extendedKeyUsage=serverAuth'
openssl verify -CAfile "$ca/ca.pem" -purpose sslserver -verify_hostname "$name" "$work/server.pem"
openssl x509 -in "$ca/ca.pem" -outform DER -out "$work/minipbx-ca.cer"
install -m 0644 "$work/minipbx-ca.cer" "$ca/minipbx-ca.cer"

remote_work=$(pct exec "$ct" -- mktemp -d /root/minipbx-https.XXXXXXXX)
[[ $remote_work =~ ^/root/minipbx-https\.[A-Za-z0-9]{8}$ ]] || fail 'Unerwarteter temporärer Pfad im Container.'
pct push "$ct" "$work/server.pem" "$remote_work/server.pem"
pct push "$ct" "$work/server.key" "$remote_work/server.key"
pct exec "$ct" -- bash /opt/minipbx/configure-https.sh "$name" "$remote_work/server.pem" "$remote_work/server.key"
pct exec "$ct" -- rm -f -- "$remote_work/server.pem" "$remote_work/server.key"
pct exec "$ct" -- rmdir -- "$remote_work"

if home=$(pct exec "$ct" -- getent passwd pbxadmin | cut -d: -f6) && [[ $home = /home/pbxadmin ]]; then
    pct push "$ct" "$ca/minipbx-ca.cer" /root/minipbx-ca.cer
    pct exec "$ct" -- install -m 0644 -o pbxadmin /root/minipbx-ca.cer "$home/minipbx-ca.cer"
    printf '%s\n' 'Das öffentliche Stammzertifikat liegt für pbxadmin im Home-Ordner bereit.'
fi
printf 'Öffentliches Stammzertifikat auf dem Proxmox-Knoten: %s/minipbx-ca.cer\n' "$ca"
