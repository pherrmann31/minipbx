from __future__ import annotations

import ipaddress
import re
import secrets
from dataclasses import dataclass
from os import getenv
from urllib.parse import urlsplit
from xml.etree import ElementTree as xml

from fastapi import HTTPException, Request, Response

CFG_HEADER = "#!version:1.0.0.1\n"
TOKEN = re.compile(r"[A-Za-z0-9_-]{32,64}\Z")
COMMON = re.compile(r"y[0-9]{12}\.cfg\Z")
W70B_COMMON = "y000000000146.cfg"


@dataclass(frozen=True)
class Provisioning:
    base: str
    server: str
    port: int
    networks: tuple
    allow_http: bool

    @classmethod
    def from_env(cls):
        base = getenv("PBX_PUBLIC_URL", "http://127.0.0.1:8080").rstrip("/")
        url = urlsplit(base)
        if (url.scheme not in ("http", "https") or not url.hostname
                or url.path or url.query or url.fragment or url.username
                or not re.fullmatch(r"https?://[A-Za-z0-9.-]+(?::[0-9]{1,5})?", base)):
            raise ValueError("PBX_PUBLIC_URL benötigt eine HTTP(S)-Adresse ohne Pfad.")
        port = int(getenv("PBX_SIP_PORT", "5060"))
        server = str(ipaddress.IPv4Address(getenv("PBX_SIP_BIND", "127.0.0.1")))
        if server == "0.0.0.0":
            server = url.hostname
        raw = getenv("PBX_PROVISION_NETWORKS", getenv("PBX_PHONE_NETWORKS", "127.0.0.0/8"))
        networks = tuple(ipaddress.IPv4Network(part.strip()) for part in raw.split(",") if part.strip())
        if any(network.prefixlen == 0 for network in networks):
            raise ValueError("Provisionierung darf kein /0-Netz verwenden.")
        return cls(base, server, port, networks, getenv("PBX_PROVISION_HTTP") == "1")

    def get(self, request: Request, config, token, filename):
        missing = HTTPException(404, "Datei nicht verfügbar.")
        try:
            host = ipaddress.IPv4Address(request.client.host if request.client else "")
        except ValueError:
            raise missing from None
        if not any(host in network for network in self.networks):
            raise missing
        if not self.allow_http and (request.url.scheme != "https" or not self.base.startswith("https://")):
            raise missing
        if TOKEN.fullmatch(token) is None:
            raise missing
        device = next((item for item in config.devices if secrets.compare_digest(item.token, token)), None)
        if device is None:
            raise missing
        file = filename.lower()
        headers = {"Cache-Control": "no-store, private"}
        if file == "phonebook.xml" and device.phonebook:
            return Response(directory(config.contacts), media_type="application/xml", headers=headers)
        if file == device.mac + ".cfg":
            return Response(self.config_file(device, config.phones), media_type="text/plain", headers=headers)
        if COMMON.fullmatch(file):
            content = CFG_HEADER
            if file == W70B_COMMON:
                content += ''.join(f"handset.{handset.number}.name = {handset.name}\n"
                                   for handset in device.handsets if handset.name)
            return Response(content, media_type="text/plain", headers=headers)
        raise missing

    def config_file(self, device, phones):
        accounts = {phone.number: phone for phone in phones}
        fields = []
        for line in sorted(device.lines, key=lambda row: row.slot):
            phone = accounts[line.phone]
            name = ''.join(char for char in phone.name if char.isprintable()).strip()
            if not name or name.startswith("%") or any(char in name for char in "#;="):
                name = phone.number
            fields.extend(
                (f"account.{line.slot}.{key}", value) for key, value in {
                    "enable": "1", "label": name, "display_name": name,
                    "auth_name": phone.number, "user_name": phone.number, "password": phone.password,
                    "sip_server.1.address": self.server, "sip_server.1.port": str(self.port),
                    "sip_server.1.transport_type": "0",
                }.items()
            )
        for handset in sorted(device.handsets, key=lambda row: row.number):
            prefix = f"handset.{handset.number}."
            fields.extend((prefix + key, str(handset.slot)) for key in
                          ("incoming_lines", "dial_out_lines", "dial_out_default_line"))
        if device.phonebook:
            fields.extend([
                ('features.remote_phonebook.enable', '1'),
                ('features.remote_phonebook.enter_update_enable', '1'),
                ('features.remote_phonebook.flash_time', '3600'),
                ("remote_phonebook.data.1.name", "MiniPBX"),
                ("remote_phonebook.data.1.url", f"{self.base}/provision/{device.token}/phonebook.xml"),
            ])
        return CFG_HEADER + ''.join(f"{key} = {value}\n" for key, value in fields)


def directory(contacts):
    root = xml.Element("YealinkIPPhoneDirectory")
    xml.SubElement(root, "Title").text = "MiniPBX"
    xml.SubElement(root, "Prompt").text = "Telefonbuch"
    for contact in sorted(contacts, key=lambda row: row.name.casefold()):
        entry = xml.SubElement(root, "DirectoryEntry")
        name = f"{contact.name} · {contact.company}" if contact.company else contact.name
        xml.SubElement(entry, "Name").text = ''.join(char for char in name if char.isprintable())
        xml.SubElement(entry, "Telephone").text = contact.number
    return xml.tostring(root, encoding="utf-8", xml_declaration=True)
