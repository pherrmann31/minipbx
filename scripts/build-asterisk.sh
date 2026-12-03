#!/usr/bin/env bash
set -Eeuo pipefail
version=22.12.0
checksum=f8b2ba98aac6c4ff3376bc0a2868bea6ed577ca684efb7ec739ae6e8ce6e35e2
prefix="/opt/minipbx/asterisk/$version"
if [[ -x "$prefix/sbin/asterisk" ]]; then
    printf '%s\n' "$prefix"
    exit
fi
cache=$(mktemp -d /var/cache/minipbx/build-XXXXXXXX)
case "$cache" in /var/cache/minipbx/build-*) ;; *) exit 1 ;; esac
trap 'rm -rf -- "$cache"' EXIT
file="asterisk-$version.tar.gz"
curl --fail --silent --show-error --location --retry 3 --proto '=https' \
    "https://downloads.asterisk.org/pub/telephony/asterisk/$file" -o "$cache/$file"
printf '%s  %s\n' "$checksum" "$cache/$file" | sha256sum --check --status
tar -xzf "$cache/$file" -C "$cache"
install -d -m 0755 "$cache/image"
chown -R minipbx-build:minipbx-build "$cache"
chmod 0711 /var/cache/minipbx
cd "$cache/asterisk-$version"
build() { runuser -u minipbx-build -- env HOME="$cache" "$@" >&2; }

build ./configure --prefix="$prefix" --libdir="$prefix/lib" --sbindir="$prefix/sbin" \
    --localstatedir="$prefix/var" --with-pjproject-bundled --with-jansson --with-ssl
build make menuselect.makeopts
build menuselect/menuselect --disable BUILD_NATIVE \
    --enable chan_pjsip --enable res_pjsip_outbound_registration --enable res_pjsip_endpoint_identifier_ip \
    --enable app_queue --enable app_voicemail --enable cdr_custom --enable res_clioriginate \
    --enable codec_gsm --enable format_gsm --enable format_wav \
    --enable CORE-SOUNDS-EN-WAV --disable CORE-SOUNDS-EN-GSM menuselect.makeopts
build make -j2
build make DESTDIR="$cache/image" install
image="$cache/image$prefix"
test -x "$image/sbin/asterisk"
for module in chan_pjsip res_pjsip app_queue app_voicemail cdr_custom res_clioriginate codec_gsm format_gsm format_wav; do
    test -f "$image/lib/asterisk/modules/$module.so"
done
test -f /usr/share/asterisk/sounds/de/vm-login.gsm
test -d "$image/var/lib/asterisk/sounds/en"
ln -s /usr/share/asterisk/sounds/de "$image/var/lib/asterisk/sounds/de"
chown -R root:root "$image"
chmod -R a+rX "$image"
mv -T -- "$image" "$prefix"
printf '%s\n' "$prefix"
