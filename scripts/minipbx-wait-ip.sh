#!/usr/bin/env bash
set -Eeuo pipefail

address=${PBX_SIP_BIND:?PBX_SIP_BIND fehlt}
for ((attempt=0; attempt<45; attempt++)); do
    result=$(ip -o -4 addr show to "$address/32")
    if [[ -n $result ]]; then
        exit 0
    fi
    sleep 1
done
printf 'MiniPBX: IPv4-Adresse %s ist nach 45 Sekunden noch nicht verfügbar.\n' "$address" >&2
exit 1
