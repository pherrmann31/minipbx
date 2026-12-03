#!/usr/bin/env bash
# shellcheck shell=bash
set -Eeuo pipefail

PBX_ROOT=/opt/minipbx
PBX_ETC=/etc/minipbx
PBX_DATA=/var/lib/minipbx
PBX_BACKUPS=/var/backups/minipbx
# shellcheck disable=SC2034 # Referenced by the maintenance entry points.
PBX_SERVICE=minipbx.service
# shellcheck disable=SC2034 # Referenced by the maintenance entry points.
PBX_NGINX=/etc/nginx/conf.d/minipbx.conf

die() { printf '%s\n' "$*" >&2; exit 1; }

require_target() {
    [[ $EUID -eq 0 ]] || die 'Führe das Skript als root in Debian 13 aus.'
    # shellcheck disable=SC1091
    . /etc/os-release
    [[ $ID = debian && $VERSION_ID = 13 ]] || die 'Erwartet wird Debian 13.'
    [[ $(dpkg --print-architecture) = amd64 ]] || die 'Erwartet wird AMD64.'
    [[ -d /run/systemd/system ]] || die 'systemd muss im Debian-Container laufen.'
    umask 077
    exec 9>/run/lock/minipbx-deploy.lock
    flock -n 9 || die 'Eine andere MiniPBX-Wartung läuft bereits.'
}

ensure_layout() {
    getent group minipbx >/dev/null || groupadd --system minipbx
    id minipbx >/dev/null 2>&1 || useradd --system --gid minipbx --home-dir "$PBX_DATA" --shell /usr/sbin/nologin minipbx
    id minipbx-build >/dev/null 2>&1 || useradd --system --user-group --no-create-home --shell /usr/sbin/nologin minipbx-build
    install -d -m 0755 "$PBX_ROOT" "$PBX_ROOT/releases" "$PBX_ROOT/asterisk"
    install -d -m 0700 "$PBX_ETC" "$PBX_BACKUPS" /var/cache/minipbx
    install -d -m 0700 -o minipbx -g minipbx "$PBX_DATA"
}

install_dependencies() {
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y --no-install-recommends \
        nginx openssl ca-certificates curl iproute2 python3 python3-dev python3-venv \
        nodejs npm build-essential pkg-config patch bzip2 xz-utils unzip \
        libedit-dev libncurses-dev libjansson-dev libsqlite3-dev libssl-dev libxml2-dev \
        libgsm1-dev libpopt-dev liburiparser-dev uuid-dev libcurl4-openssl-dev \
        libspeexdsp-dev zlib1g-dev asterisk-prompt-de
}

install_nginx_boot_wait() {
    local source=$1
    install -d -m 0755 "$PBX_ROOT/scripts" /etc/systemd/system/nginx.service.d
    install -m 0755 "$source/scripts/minipbx-wait-ip.sh" "$PBX_ROOT/scripts/"
    install -m 0644 "$source/scripts/minipbx-network.service" /etc/systemd/system/
    install -m 0644 "$source/scripts/nginx-minipbx.conf" /etc/systemd/system/nginx.service.d/20-minipbx-network.conf
    systemctl daemon-reload
}

install_web_updater() {
    local source=$1
    install -d -m 0755 "$PBX_ROOT/scripts"
    install -m 0644 "$source/minipbx/github_update.py" "$PBX_ROOT/scripts/"
    install -m 0644 "$source/scripts/minipbx-update.socket" "$source/scripts/minipbx-update@.service" /etc/systemd/system/
    systemctl daemon-reload
    systemctl enable --now minipbx-update.socket
}

create_release() {
    local source=$1
    RELEASE=$(mktemp -d "$PBX_ROOT/releases/release-XXXXXXXX")
    chmod 0755 "$RELEASE"
    cp -R "$source/minipbx" "$RELEASE/"
    install -m 0644 "$source/VERSION" "$RELEASE/VERSION"
    install -m 0644 "$source/requirements.txt" "$RELEASE/"
    install -d -m 0755 "$RELEASE/tests" "$RELEASE/tools" "$RELEASE/frontend"
    install -m 0644 "$source/tests/__init__.py" "$source/tests/pbx_smoke.py" "$RELEASE/tests/"
    install -m 0644 "$source/scripts/backup_tool.py" "$RELEASE/tools/"
    for file in package.json package-lock.json build.mjs index.html; do
        install -m 0644 "$source/frontend/$file" "$RELEASE/frontend/"
    done
    cp -R "$source/frontend/src" "$RELEASE/frontend/"
    chown -R minipbx-build:minipbx-build "$RELEASE/frontend"
    chmod 0755 "$RELEASE/frontend" "$RELEASE/frontend/src"
    find "$RELEASE/frontend/src" -type f -exec chmod 0644 {} +
    (
        cd "$RELEASE/frontend"
        runuser -u minipbx-build -- env HOME="$PWD" npm ci --no-audit --no-fund >&2
        runuser -u minipbx-build -- env HOME="$PWD" npm run build >&2
    )
    install -d -m 0755 "$RELEASE/web"
    cp -R "$RELEASE/frontend/dist/." "$RELEASE/web/"
    chmod -R a+rX "$RELEASE/web" "$RELEASE/minipbx"
    rm -rf -- "$RELEASE/frontend"
    python3 -m venv "$RELEASE/venv"
    "$RELEASE/venv/bin/pip" install --disable-pip-version-check --no-cache-dir -r "$RELEASE/requirements.txt" >&2
    chmod -R a+rX "$RELEASE/venv"
}

switch_link() {
    local link=$1 target=$2
    ln -sfn -- "$target" "$link.next"
    mv -Tf -- "$link.next" "$link"
}

health() {
    for ((attempt=0; attempt<55; attempt++)); do
        if curl -fsS --noproxy '*' --max-time 2 http://127.0.0.1:8080/api/health >/dev/null 2>&1; then
            return 0
        fi
        sleep 1
    done
    return 1
}

run_app() (
    local release=$1
    shift
    cd "$release"
    set -a
    # shellcheck disable=SC1091
    . "$PBX_ETC/minipbx.env"
    set +a
    runuser -u minipbx -- "$release/venv/bin/python" -m minipbx "$@"
)

snapshot() {
    local file=$1
    "$PBX_ROOT/current/venv/bin/python" "$PBX_ROOT/current/tools/backup_tool.py" create "$PBX_DATA" "$file"
}
