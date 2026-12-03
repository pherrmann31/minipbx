"""Local-only Asterisk smoke test. Run on a fresh instance with Telecom disabled."""

import hashlib
import os
import re
import secrets
import socket
import struct
import time
from pathlib import Path

from minipbx.asterisk import Asterisk
from minipbx.store import Configuration, Store


def token():
    return secrets.token_hex(10)


class SipPhone:
    def __init__(self, address, number, password):
        self.address = address
        self.number = number
        self.password = password
        self.sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.sock.connect(address)
        self.host, self.port = self.sock.getsockname()
        self.registrar = "sip:" + address[0]
        self.account = "sip:" + number + "@" + address[0]
        self.contact = f"sip:{number}@{self.host}:{self.port}"
        self.tag = token()

    def request(self, method, uri, call, cseq, *, branch=None, to=None, auth="", body="", extra=()):
        branch = branch or "z9hG4bK" + token()
        message = [
            f"{method} {uri} SIP/2.0",
            f"Via: SIP/2.0/UDP {self.host}:{self.port};branch={branch};rport",
            "Max-Forwards: 70",
            f"From: <{self.account}>;tag={self.tag}",
            f"To: {to or '<' + self.account + '>'}",
            f"Call-ID: {call}", f"CSeq: {cseq} {method}", f"Contact: <{self.contact}>",
            *extra,
        ]
        if auth:
            message.append(auth)
        if body:
            message.append("Content-Type: application/sdp")
        message.append(f"Content-Length: {len(body.encode())}")
        self.sock.send(("\r\n".join(message) + "\r\n\r\n" + body).encode())
        return branch

    def response(self, call, method, cseq):
        deadline = time.monotonic() + 10
        while time.monotonic() < deadline:
            self.sock.settimeout(max(0.01, deadline - time.monotonic()))
            text = self.sock.recv(16384).decode(errors="replace")
            header, _, body = text.partition("\r\n\r\n")
            lines = header.split("\r\n")
            fields = {}
            for line in lines[1:]:
                key, _, value = line.partition(":")
                fields.setdefault(key.lower(), value.lstrip())
            if lines[0].startswith("OPTIONS "):
                keys = ("via", "from", "to", "call-id", "cseq")
                if all(key in fields for key in keys):
                    answer = ["SIP/2.0 200 OK", *(f"{key}: {fields[key]}" for key in keys),
                              "Content-Length: 0", "", ""]
                    self.sock.send("\r\n".join(answer).encode())
                continue
            if (not lines[0].startswith("SIP/2.0 ") or fields.get("call-id") != call
                    or fields.get("cseq") != f"{cseq} {method}"):
                continue
            code = int(lines[0].split()[1])
            if code >= 200:
                return code, fields, body
        raise RuntimeError(f"Keine finale SIP-Antwort für {method}.")

    def auth(self, method, uri, headers):
        proxy = "proxy-authenticate" in headers
        raw = headers["proxy-authenticate" if proxy else "www-authenticate"]
        values = {key.lower(): quoted or plain for key, quoted, plain in re.findall(
            r'([a-zA-Z0-9_-]+)\s*=\s*(?:"([^"]*)"|([^,\s]+))', raw)}
        scheme = values.get("algorithm", "MD5").upper()
        if scheme not in ("MD5", "SHA-256", "SHA-512-256"):
            raise RuntimeError("Nicht unterstütztes Digest-Verfahren im lokalen SIP-Test.")
        realm, nonce = values["realm"], values["nonce"]
        hash_name = {"MD5": "md5", "SHA-256": "sha256", "SHA-512-256": "sha512_256"}[scheme]

        def digest(value):
            return hashlib.new(hash_name, value.encode()).hexdigest()

        first = digest(f"{self.number}:{realm}:{self.password}")
        second = digest(f"{method}:{uri}")
        parts = [f'username="{self.number}"', f'realm="{realm}"', f'nonce="{nonce}"',
                 f'uri="{uri}"', f"algorithm={scheme}"]
        if "auth" in [option.strip() for option in values.get("qop", "").split(",")]:
            cnonce = token()
            response = digest(f"{first}:{nonce}:00000001:{cnonce}:auth:{second}")
            parts.extend(["qop=auth", "nc=00000001", f'cnonce="{cnonce}"'])
        else:
            response = digest(f"{first}:{nonce}:{second}")
        if "opaque" in values:
            parts.append('opaque="' + values["opaque"] + '"')
        parts.append(f'response="{response}"')
        return ("Proxy-Authorization" if proxy else "Authorization") + ": Digest " + ", ".join(parts)

    def register(self, expires):
        method, uri, call = "REGISTER", self.registrar, token()
        extra = (f"Expires: {expires}",)
        self.request(method, uri, call, 1, extra=extra)
        code, fields, _ = self.response(call, method, 1)
        if code not in (401, 407):
            raise RuntimeError(f"Erwartete Digest-Anforderung beim REGISTER, erhielt {code}.")
        self.request(method, uri, call, 2, extra=extra, auth=self.auth(method, uri, fields))
        code, _, _ = self.response(call, method, 2)
        if code != 200:
            raise RuntimeError(f"REGISTER fehlgeschlagen: {code}.")

    def echo(self):
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as rtp:
            rtp.bind((self.host, 0))
            rtp.settimeout(0.07)
            port = rtp.getsockname()[1]
            offer = "\r\n".join([
                "v=0", f"o=test 1 1 IN IP4 {self.host}", "s=MiniPBX-Test",
                f"c=IN IP4 {self.host}", "t=0 0", f"m=audio {port} RTP/AVP 8",
                "a=rtpmap:8 PCMA/8000", "a=sendrecv", "",
            ])
            uri = "sip:8999@" + self.address[0]
            to, call = "<" + uri + ">", token()
            branch = self.request("INVITE", uri, call, 1, to=to, body=offer)
            code, headers, _ = self.response(call, "INVITE", 1)
            if code not in (401, 407):
                raise RuntimeError(f"Erwartete Digest-Anforderung beim INVITE, erhielt {code}.")
            self.request("ACK", uri, call, 1, to=headers["to"], branch=branch)
            self.request("INVITE", uri, call, 2, to=to, body=offer,
                         auth=self.auth("INVITE", uri, headers))
            code, headers, body = self.response(call, "INVITE", 2)
            if code != 200:
                raise RuntimeError(f"Echo-Wahl fehlgeschlagen: {code}.")
            remote = re.search(r"<([^>]+)>", headers["contact"])[1]
            self.request("ACK", remote, call, 2, to=headers["to"])
            try:
                host = re.search(r"^c=IN IP4 ([0-9.]+)", body, re.M)[1]
                target_port = int(re.search(r"^m=audio ([0-9]+) ", body, re.M)[1])
                time.sleep(1.15)
                test_payload = bytes([0xD5, 0x55] * 80)
                for seq in range(1, 100):
                    packet = struct.pack("!BBHII", 0x80, 8, seq, seq * 160, 0x12ABCDEF) + test_payload
                    rtp.sendto(packet, (host, target_port))
                    try:
                        reply, _ = rtp.recvfrom(1024)
                        if len(reply) >= 172 and reply[1] & 127 == 8 and reply[-160:] == test_payload:
                            break
                    except TimeoutError:
                        pass
                    time.sleep(0.02)
                else:
                    raise RuntimeError("Das RTP-Echo ist nicht am lokalen Testtelefon angekommen.")
            finally:
                self.request("BYE", remote, call, 3, to=headers["to"])
                self.response(call, "BYE", 3)


def main():
    data = Path(os.getenv("PBX_DATA", "/data"))
    store = Store(data / "minipbx.sqlite")
    engine = Asterisk(data)
    service = Configuration(store, engine)
    _, config = store.config()
    if config.provider.enabled:
        raise SystemExit("Den Test nur auf einer lokalen Instanz mit deaktivierter Telekom-Verbindung ausführen.")
    active = set(re.findall(r"^\s*Contact:\s+([0-9]+)/", engine.cli("pjsip show contacts"), re.M))
    phone = next((phone for phone in config.phones if phone.number not in active), None)
    if not phone:
        raise SystemExit("Für den Test wird eine unbenutzte Nebenstelle benötigt.")
    address = (str(engine.options["sip_bind"]), engine.options["sip_port"])
    if address[0] == "0.0.0.0":
        address = ("127.0.0.1", address[1])
    probe = SipPhone(address, phone.number, phone.password)
    before = {row["linked_id"] for row in service.journal()}
    try:
        probe.register(90)
        probe.echo()
        print("OK: Digest-Registrierung, SIP-Anruf und RTP-Echo")
    finally:
        try:
            probe.register(0)
        finally:
            probe.sock.close()

    for _ in range(30):
        if any(row["linked_id"] not in before and row["source"] == phone.number
               and row["destination"] == "8999" and row["result"] == "ANSWERED"
               for row in service.journal()):
            print("OK: Asterisk-CDR im Anrufjournal")
            return
        time.sleep(0.3)
    raise RuntimeError("Der Echo-Anruf wurde im Anrufjournal nicht gefunden.")


if __name__ == "__main__":
    main()
