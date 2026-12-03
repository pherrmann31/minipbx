from __future__ import annotations

import hashlib
import ipaddress
import math
import os
import re
import subprocess
import struct
import wave
import tempfile
from pathlib import Path

from .models import Dial, Hangup, Mailbox, Menu, Play, Schedule, ToGroup, ToQueue, did_aliases, members_for

TELEKOM = "tel.t-online.de"
MANAGED = ("pjsip.conf", "extensions.conf", "voicemail.conf", "queues.conf", "musiconhold.conf")
RELOAD = (
    "dialplan reload", "module reload app_voicemail.so", "moh reload", "queue reload all",
    "module reload res_pjsip.so", "module reload res_pjsip_endpoint_identifier_ip.so",
    "module reload res_pjsip_outbound_registration.so",
)


def did_key(did):
    return "tk-" + did[1:]


class Dialplan:
    def __init__(self):
        self.lines = []

    def context(self, name):
        self.lines.extend(["", f"[{name}]"])

    def entry(self, extension, *actions):
        self.lines.append(f"exten => {extension},1,{actions[0]}")
        self.lines.extend(f" same => n,{action}" for action in actions[1:])

    def text(self):
        return "\n".join(self.lines) + "\n"


def goto(route):
    return f"Goto(route-{route},s,1)"


def telekom_auth(provider):
    if provider.mode == "line":
        return ""
    if provider.mode == "anonymous":
        username, password = "anonymous@t-online.de", ""
    else:
        username, password = provider.username, provider.password

    algorithms = (("MD5", "md5"), ("SHA-256", "sha256"), ("SHA-512-256", "sha512_256"))
    credential = f"{username}:{TELEKOM}:{password}".encode("utf-8")
    digests = ",".join(
        f"{sip_name}:{hashlib.new(hash_name, credential).hexdigest()}"
        for sip_name, hash_name in algorithms
    )
    accepted = ",".join(sip_name for sip_name, _ in algorithms)
    return (
        f"type=auth\nauth_type=digest\nusername={username}\nrealm={TELEKOM}"
        f"\npassword_digest={digests}\nsupported_algorithms_uac={accepted}"
    )


def write_hold_music(path):
    notes = (261.63, 329.63, 392.00, 440.00, 392.00, 329.63, 293.66, 261.63,
             293.66, 349.23, 440.00, 523.25, 493.88, 392.00, 329.63, 261.63)
    rate = 8000
    frames = bytearray()
    for note in notes:
        for i in range(rate):
            t = i / rate
            envelope = min(1.0, t * 20, (1 - t) * 4) * math.exp(-2 * t)
            value = (math.sin(math.tau * note * t) + 0.22 * math.sin(math.tau * 2 * note * t))
            frames.extend(struct.pack("<h", round(2300 * envelope * value)))
    with wave.open(str(path), "wb") as stream:
        stream.setparams((1, 2, rate, 0, "NONE", "not compressed"))
        stream.writeframes(frames)


def render(config, runtime, *, sip_bind, sip_port, phone_networks, external_ip, local_networks,
           telekom_transport="udp"):
    nat = ""
    if external_ip:
        nat = (f"\nexternal_signaling_address={external_ip}\nexternal_media_address={external_ip}"
               + "".join(f"\nlocal_net={net}" for net in local_networks))
    global_options = "[global]\nendpoint_identifier_order=ip,username"
    transports = [f"[transport-udp]\ntype=transport\nprotocol=udp\nbind={sip_bind}:{sip_port}{nat}"]
    provider_transport = "transport-udp"
    provider_uri_suffix = ""
    if telekom_transport == "tcp":
        global_options += "\nkeep_alive_interval=25"
        provider_transport = "transport-telekom-tcp"
        provider_uri_suffix = r"\;transport=tcp"
        transports.append(
            f"[{provider_transport}]\ntype=transport\nprotocol=tcp\nbind={sip_bind}:{sip_port}"
            f"\ntcp_keepalive_enable=yes\ntcp_keepalive_idle_time=30{nat}"
        )
    pjsip = [global_options, *transports]
    endpoint = ("type=endpoint\ndisallow=all\nallow=alaw,ulaw"
                "\ndirect_media=no\ndtmf_mode=rfc4733\nlanguage=de")
    voicemail = ["[general]\nformat=wav\nmaxmsg=50\nmaxsecs=180\nminsecs=2"
                 "\nmaxlogins=3\nmailcmd=/bin/false\n[local]"]
    queues = ["[general]\npersistentmembers=no"]
    moh = [f"[default]\nmode=files\ndirectory={(runtime / 'moh').as_posix()}"]
    plan = Dialplan()
    mailboxes = {phone.number: phone.mailbox for phone in config.phones}
    plan.context("local-dial")
    for phone in config.phones:
        n = phone.number
        acl = "\ndeny=0.0.0.0/0" + "".join(f"\npermit={network}" for network in phone_networks)
        pjsip += [
            (f"[{n}]\n{endpoint}\ntransport=transport-udp\ncontext=phone-{n}\naors={n}\nauth=auth-{n}"
             f"\ncallerid={n} <{n}>\nmailboxes={phone.mailbox}@local\nidentify_by=username"
             f"\nforce_rport=yes\nrewrite_contact=yes\nrtp_symmetric=yes{acl}"),
            f"[auth-{n}]\ntype=auth\nauth_type=userpass\nusername={n}\npassword={phone.password}",
            f"[{n}]\ntype=aor\nmax_contacts=1\nremove_existing=yes\nqualify_frequency=30"
            f"\nmailboxes={phone.mailbox}@local",
        ]
        voicemail.append(f"{phone.mailbox} => -{phone.pin},{n}")
        plan.entry(n, f"Dial(PJSIP/{n},25)", "Hangup()")
    plan.entry("8999", "Answer()", "Wait(1)", "Echo()", "Hangup()")
    plan.context("local-tests")
    for number in config.numbers:
        plan.entry(number.test_number, f"Set(CDR(userfield)=test:{number.test_number})",
                   goto(number.destination))

    for phone in config.phones:
        n = phone.number
        plan.context(f"phone-{n}")
        plan.lines += ["include => local-dial", "include => local-tests"]
        plan.entry("*97", "Answer()", f"VoiceMailMain({phone.mailbox}@local)", "Hangup()")
        plan.entry("110", "Hangup(21)")
        plan.entry("112", "Hangup(21)")
        if not config.provider.enabled:
            continue
        for rule in config.outbound:
            if n not in rule.phones:
                continue
            # Fixed-length numeric patterns exclude arbitrary suffixes and short codes.
            prefix = rule.prefix
            national = prefix.startswith("0")
            if prefix in ("0", "+49"):
                prefix += "Z"  # The first digit of the national number must be 1–9.
            minimum = max(6 if national else 8, len(prefix))
            for length in range(minimum, 17):
                suffix = length - len(prefix)
                dialed = "_" + prefix + "X" * suffix if suffix else prefix
                plan.entry(dialed, f"Set(CALLERID(num)={rule.did})",
                           f"Set(CDR(userfield)=out:{rule.id})",
                           "Dial(PJSIP/${EXTEN}@" + did_key(rule.did) + ",60)", "Hangup()")

    registered = [n for n in config.numbers if n.telekom_register and config.provider.enabled]
    credentials = telekom_auth(config.provider) if registered else ""
    for number in registered:
        key = did_key(number.did)
        auth = f"\noutbound_auth={key}-auth" if credentials else ""
        pjsip += [
            (f"[{key}]\n{endpoint}\ntransport={provider_transport}\ncontext=in-{key}\naors={key}-aor{auth}\nidentify_by=ip"
             f"\nfrom_user={number.did}\nfrom_domain={TELEKOM}\nsend_pai=yes"),
            f"[{key}-aor]\ntype=aor\ncontact=sip:{TELEKOM}{provider_uri_suffix}",
            (f"[{key}-reg]\ntype=registration\ntransport={provider_transport}\n"
             f"server_uri=sip:{TELEKOM}{provider_uri_suffix}\nclient_uri=sip:{number.did}@{TELEKOM}{provider_uri_suffix}"
             f"\nline=yes\nendpoint={key}\ncontact_user={key}{auth}"
             # Keep retrying temporary outages for about a day.
             "\nretry_interval=90\nmax_retries=960\nforbidden_retry_interval=300"),
        ]
        if credentials:
            pjsip.append(f"[{key}-auth]\n{credentials}")
        plan.context(f"in-{key}")
        for alias in (*did_aliases(number.did), key):
            plan.entry(alias, f"Set(CDR(userfield)=in:{number.did})", goto(number.destination))

    if registered and config.provider.inbound_ips:
        pjsip += [
            f"[tk-in]\n{endpoint}\ntransport={provider_transport}\ncontext=in-telekom\nidentify_by=ip",
            "[tk-identify]\ntype=identify\nendpoint=tk-in\nmatch="
            + ",".join(config.provider.inbound_ips),
        ]
        plan.context("in-telekom")
        for number in registered:
            for alias in (*did_aliases(number.did), did_key(number.did)):
                plan.entry(alias, f"Set(CDR(userfield)=in:{number.did})", goto(number.destination))

    groups = {item.id: item for item in config.groups}
    queue_map = {item.id: item for item in config.queues}
    teams = {item.id: item for item in config.teams}
    calendars = {item.id: item for item in config.calendars}
    for item in config.queues:
        music = f"hold-{item.music}" if item.music else "default"
        queues.append(
            f"[q-{item.id}]\nstrategy={item.strategy}\nmusicclass={music}"
            f"\ntimeout={item.ring_seconds}\nretry=1\nmaxlen={item.max_waiting}"
            "\ntimeoutpriority=app\njoinempty=no\nleavewhenempty=yes\nringinuse=no"
        )
        queues.extend(f"member => PJSIP/{n}" for n in members_for(item, teams))
    for music in sorted({item.music for item in config.queues if item.music}):
        directory = (runtime / "current" / "music" / music).as_posix()
        moh.append(f"[hold-{music}]\nmode=files\ndirectory={directory}")
    for route in config.routes:
        plan.context("route-" + route.id)
        prompt_path = (runtime / "current" / "sounds").as_posix()
        if isinstance(route, Hangup):
            plan.entry("s", "Hangup()")
        elif isinstance(route, Dial):
            next_step = goto(route.fallback) if route.fallback else "Hangup()"
            plan.entry("s", f"Dial(PJSIP/{route.phone},{route.seconds})", next_step)
        elif isinstance(route, Mailbox):
            plan.entry("s", f"VoiceMail({mailboxes[route.phone]}@local,u)", "Hangup()")
        elif isinstance(route, Play):
            plan.entry("s", "Answer()", f"Playback({prompt_path}/{route.prompt})", goto(route.next))
        elif isinstance(route, Menu):
            plan.entry("s", "Answer()", f"Set(TIMEOUT(response)={route.seconds})",
                       "Set(TIMEOUT(digit)=2)", f"Background({prompt_path}/{route.prompt})",
                       f"WaitExten({route.seconds})", goto(route.timeout))
            for digit, target in sorted(route.digits.items()):
                plan.entry(digit, goto(target))
            plan.entry("i", goto(route.invalid))
            plan.entry("t", goto(route.timeout))
        elif isinstance(route, Schedule):
            actions = []
            if route.calendar:
                actions.append("Set(PBX_DAY=${STRFTIME(${EPOCH},Europe/Berlin,%Y-%m-%d)})")
                for day in calendars[route.calendar].dates:
                    variable = "${PBX_DAY}" if len(day) == 10 else "${PBX_DAY:5}"
                    actions.append(f'GotoIf($["{variable}" = "{day}"]?route-{route.closed},s,1)')
            for window in route.windows:
                for day in window.days:
                    hour, minute = map(int, window.end.split(":"))
                    end = hour * 60 + minute - 1
                    end_inclusive = f"{end // 60:02d}:{end % 60:02d}"
                    actions.append(
                        f"GotoIfTime({window.start}-{end_inclusive},{day},*,*,Europe/Berlin"
                        f"?route-{route.open},s,1)"
                    )
            plan.entry("s", *actions, goto(route.closed))
        elif isinstance(route, ToGroup):
            group = groups[route.target]
            if group.strategy == "parallel":
                channels = "&".join("PJSIP/" + member for member in members_for(group, teams))
                actions = [f"Dial({channels},{group.seconds})"]
            else:
                actions = [f"Dial(PJSIP/{member},{group.seconds})" for member in members_for(group, teams)]
            plan.entry("s", *actions, goto(group.fallback))
        elif isinstance(route, ToQueue):
            queue = queue_map[route.target]
            actions = ["Answer()"]
            if queue.prompt:
                actions.append(f"Playback({prompt_path}/{queue.prompt})")
            plan.entry("s", *actions, f"Queue(q-{queue.id},,,,{queue.wait_seconds})",
                       goto(queue.fallback))
    return {
        "pjsip.conf": "\n\n".join(pjsip) + "\n",
        "extensions.conf": "[general]\nstatic=yes\nwriteprotect=yes\n" + plan.text(),
        "voicemail.conf": "\n".join(voicemail) + "\n",
        "queues.conf": "\n".join(queues) + "\n",
        "musiconhold.conf": "\n\n".join(moh) + "\n",
    }


class Asterisk:
    def __init__(self, data):
        self.runtime = data / "runtime"
        if not re.fullmatch(r"/[A-Za-z0-9_/.-]+", self.runtime.as_posix()):
            raise ValueError("PBX_DATA muss ein einfacher absoluter Linux-Pfad sein.")
        self.control = self.runtime / "asterisk.conf"
        self.binary = os.getenv("PBX_ASTERISK_BIN", "/usr/sbin/asterisk")
        self.data_dir = os.getenv("PBX_ASTERISK_DATA", "/usr/share/asterisk")
        self.module_dir = os.getenv("PBX_ASTERISK_MODULES", "/usr/lib/asterisk/modules")
        sip_bind = ipaddress.IPv4Address(os.getenv("PBX_SIP_BIND", "127.0.0.1"))
        sip_port = int(os.getenv("PBX_SIP_PORT", "5060"))
        telekom_transport = os.getenv("PBX_TELEKOM_TRANSPORT", "udp").lower()
        if telekom_transport not in ("udp", "tcp"):
            raise ValueError("PBX_TELEKOM_TRANSPORT muss udp oder tcp sein.")
        self.rtp_start = int(os.getenv("PBX_RTP_START", "20000"))
        self.rtp_end = int(os.getenv("PBX_RTP_END", "20199"))
        if not 1024 <= sip_port <= 65535 or not 1024 <= self.rtp_start < self.rtp_end <= 65535:
            raise ValueError("Ungültige SIP-/RTP-Ports.")
        if self.rtp_end - self.rtp_start < 39 or self.rtp_start % 2:
            raise ValueError("RTP benötigt einen geraden Startport und mindestens 40 Ports.")

        def networks(name, default=""):
            result = [str(ipaddress.IPv4Network(net.strip())) for net in
                      os.getenv(name, default).split(",") if net.strip()]
            if any(net.endswith("/0") for net in result):
                raise ValueError(f"{name} darf kein /0 enthalten.")
            return result

        external_ip = os.getenv("PBX_EXTERNAL_IPV4", "")
        local_networks = networks("PBX_LOCAL_NETWORKS")
        phone_networks = networks("PBX_PHONE_NETWORKS", "127.0.0.0/8")
        if not phone_networks or (external_ip and not local_networks):
            raise ValueError("Telefon- und NAT-Netze in .env prüfen.")
        self.options = dict(
            sip_bind=sip_bind, sip_port=sip_port, phone_networks=phone_networks,
            external_ip=ipaddress.IPv4Address(external_ip) if external_ip else None,
            local_networks=local_networks, telekom_transport=telekom_transport,
        )

    def prepare(self):
        p = self.runtime
        for sub in ("run", "log/cdr-custom", "moh", "astdb", "spool/voicemail"):
            (p / sub).mkdir(parents=True, exist_ok=True)
        for file in MANAGED:
            (p / file).write_text(f'#include "current/{file}"\n')
        (p / "asterisk.conf").write_text(
            f"[directories]\nastetcdir => {p}\nastmoddir => {self.module_dir}\n"
            f"astvarlibdir => {self.data_dir}\nastdatadir => {self.data_dir}\n"
            f"astdbdir => {p}/astdb\nastspooldir => {p}/spool\n"
            f"astlogdir => {p}/log\nastrundir => {p}/run\n"
            "[files]\nastctlpermissions = 0600\n"
        )
        fixed = {
            "modules.conf": ("[modules]\nautoload=yes\nnoload=chan_sip.so\n"
                             "noload=chan_iax2.so\nnoload=res_ari.so\n"
                             "noload=cdr_csv.so\nnoload=cel_custom.so\n"),
            "http.conf": "[general]\nenabled=no\n",
            "manager.conf": "[general]\nenabled=no\n",
            "logger.conf": "[general]\nqueue_log=no\n[logfiles]\nconsole => warning,error,notice\n",
            "rtp.conf": f"[general]\nrtpstart={self.rtp_start}\nrtpend={self.rtp_end}\nstrictrtp=yes\n",
            "indications.conf": "[general]\ncountry=de\n[de]\ndescription=Deutschland\n"
                                "ringcadence=1000,4000\ndial=425\nbusy=425/480,0/480\n"
                                "ring=425/1000,0/4000\ncongestion=425/240,0/240\n",
            "cdr.conf": "[general]\nenable=yes\nunanswered=yes\n",
            "cdr_custom.conf": (
                "[mappings]\nMaster.csv => "
                "${CSV_QUOTE(${STRFTIME(${CDR(start,u)},UTC,%Y-%m-%d %H:%M:%S)})},"
                "${CSV_QUOTE(${CDR(src)})},"
                "${CSV_QUOTE(${CDR(dst)})},${CSV_QUOTE(${CDR(disposition)})},"
                "${CSV_QUOTE(${CDR(billsec)})},${CSV_QUOTE(${CDR(linkedid)})},"
                "${CSV_QUOTE(${CDR(userfield)})}\n"
            ),
            "features.conf": "[general]\n",
            "acl.conf": "[general]\n",
        }
        for file, value in fixed.items():
            (p / file).write_text(value)
        hold = p / "moh" / "minipbx.wav"
        if not hold.is_file():
            write_hold_music(hold)

    def stage(self, config):
        stage = Path(tempfile.mkdtemp(prefix="config-", dir=self.runtime))
        for filename, value in render(config, self.runtime, **self.options).items():
            (stage / filename).write_text(value, encoding="utf-8")
        sounds = stage / "sounds"
        sounds.mkdir()
        for prompt in config.prompts:
            (sounds / (prompt.id + ".wav")).write_bytes(prompt.audio())
        for music in sorted({item.music for item in config.queues if item.music}):
            folder = stage / "music" / music
            folder.mkdir(parents=True)
            os.link(sounds / (music + ".wav"), folder / "track.wav")
        return stage

    def point(self, target):
        link = self.runtime / ".next"
        link.unlink(missing_ok=True)
        link.symlink_to(target.name, target_is_directory=True)
        link.replace(self.runtime / "current")

    def active(self):
        return (self.runtime / "current").resolve(strict=True)

    def cli(self, command):
        result = subprocess.run(
            [self.binary, "-C", str(self.control), "-rx", command],
            capture_output=True, text=True, timeout=12, check=True,
        )
        output = result.stdout.strip()
        if result.stderr.strip() or re.search(
            r"no such command|unable to connect|failed to reload|does not support reload|"
            r"cannot be reloaded|no such module|error reloading", output, re.I
        ):
            raise RuntimeError(f"Asterisk-Befehl fehlgeschlagen: {command}")
        return output

    def reload(self):
        for command in RELOAD:
            self.cli(command)

    def verify(self, config):
        required = ("res_pjsip.so", "res_pjsip_outbound_registration.so", "chan_pjsip.so",
                    "app_queue.so", "app_voicemail.so", "app_echo.so", "func_strings.so", "func_cdr.so",
                    "pbx_config.so", "cdr_custom.so", "res_musiconhold.so",
                    "format_wav.so", "format_gsm.so", "codec_gsm.so")
        modules = self.cli("module show")
        if any(not re.search(rf"^{re.escape(name)}\s+.*\bRunning\b", modules, re.M)
               for name in required):
            raise RuntimeError("Ein benötigtes Asterisk-Modul läuft nicht.")
        address = f"{self.options['sip_bind']}:{self.options['sip_port']}"
        transports = self.cli("pjsip show transports")
        if not re.search(rf"Transport:\s+transport-udp\s+udp\s+.*{re.escape(address)}\s*$",
                         transports, re.M):
            raise RuntimeError("Asterisk lauscht nicht an der vorgesehenen SIP-Adresse.")
        if self.options["telekom_transport"] == "tcp" and not re.search(
            rf"Transport:\s+transport-telekom-tcp\s+tcp\s+.*{re.escape(address)}\s*$", transports, re.M
        ):
            raise RuntimeError("Der TCP-Transport für Telekom konnte nicht geladen werden.")
        endpoints = self.cli("pjsip show endpoints")
        if any(not re.search(rf"Endpoint:\s+{phone.number}(?:/|\s)", endpoints)
               for phone in config.phones):
            raise RuntimeError("Eine Nebenstelle wurde von Asterisk nicht geladen.")
        registrations = self.cli("pjsip show registrations")
        for number in config.numbers:
            key = did_key(number.did) + "-reg"
            if config.provider.enabled and number.telekom_register and not re.search(
                rf"^\s*{key}\s*/", registrations, re.M
            ):
                raise RuntimeError("Eine SIP-Registrierung wurde von Asterisk nicht geladen.")

    def status(self):
        return {
            "version": self.cli("core show version"),
            "contacts": self.cli("pjsip show contacts"),
            "registrations": self.cli("pjsip show registrations"),
            "queues": self.cli("queue show"),
            "calls": self.cli("core show channels count"),
            "channels": self.cli("core show channels concise"),
        }
