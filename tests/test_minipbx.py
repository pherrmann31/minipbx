import base64
import io
import struct
import tempfile
import unittest
import wave
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import ValidationError

from minipbx.api import create_app
from minipbx.asterisk import did_key, render
from minipbx.models import Config, Prompt
from tests.fixtures import demo_config, seed_full_configuration
from minipbx.store import Configuration, Store

ADMIN = "Nur-fuer-die-Testumgebung!"
HEADER = {"X-MiniPBX": "1"}
RENDER = dict(sip_bind="127.0.0.1", sip_port=5060, phone_networks=["127.0.0.0/8"],
              external_ip=None, local_networks=[])


class FakeAsterisk:
    """API test double. No SIP sockets, calls or provider access."""

    def __init__(self, path):
        self.runtime = path
        self.runtime.mkdir()
        self.target = self.runtime / "initial"
        self.target.mkdir()
        self.fail_once = False
        self.fail_always = False
        self.apply_count = 0

    def active(self):
        return self.target

    def stage(self, config):
        return Path(tempfile.mkdtemp(dir=self.runtime))

    def point(self, target):
        self.target = target

    def reload(self):
        self.apply_count += 1
        if self.fail_once or self.fail_always:
            self.fail_once = False
            raise RuntimeError("Simulierter Reload-Fehler")

    def verify(self, config):
        pass

    def cli(self, command):
        return "Asterisk (Testersatz)"

    def status(self):
        return {"version": self.cli("version"), "contacts": "", "registrations": "",
                "queues": "", "calls": "0 active calls"}


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.config = demo_config().model_dump()

    def test_ten_phones_and_ten_dids_with_no_telekom_contact(self):
        for i in range(4, 11):
            self.config["numbers"].append({
                "did": f"+4930000000{i:02d}", "name": f"Test {i}",
                "destination": "geschaeftszeiten", "test_number": str(8100+i),
            })
        parsed = Config.model_validate(self.config)
        files = render(parsed, Path("/data/runtime"), **RENDER)
        self.assertEqual(len(parsed.phones), 10)
        self.assertEqual(len(parsed.numbers), 10)
        self.assertNotIn("tel.t-online.de", files["pjsip.conf"])
        self.assertIn("exten => 8110,1,", files["extensions.conf"])
        self.assertIn("exten => 8999,1,Answer()", files["extensions.conf"])
        self.assertIn("201 => -", files["voicemail.conf"])

    def test_all_seeded_routes_emit_dialplan(self):
        files = render(Config.model_validate(self.config), Path("/data/runtime"), **RENDER)
        plan = files["extensions.conf"]
        for line in [
            "Dial(PJSIP/201&PJSIP/202,15)", "Queue(q-service,,,,45)",
            "GotoIfTime(08:00-16:59,fri,*,*,Europe/Berlin?route-menu,s,1)",
            "Background(/data/runtime/current/sounds/testton)",
            "Playback(/data/runtime/current/sounds/testton)",
            "exten => 1,1,Goto(route-team,s,1)", "exten => i,1,Goto(route-mailbox,s,1)",
            "exten => t,1,Goto(route-mailbox,s,1)", "VoiceMail(201@local,u)",
            "VoiceMailMain(201@local)",
        ]:
            with self.subTest(line=line):
                self.assertIn(line, plan)
        self.assertIn("member => PJSIP/202", files["queues.conf"])

    def test_provider_is_explicit_and_outbound_is_isolated(self):
        number = self.config["numbers"][0]
        number["telekom_register"] = True
        self.config["outbound"] = [
            {"id": "berlin", "name": "Berlin", "prefix": "030",
             "did": number["did"], "phones": ["201"]},
            {"id": "national", "name": "Deutschland", "prefix": "0",
             "did": number["did"], "phones": ["201"]},
            {"id": "international", "name": "Deutschland +49", "prefix": "+49",
             "did": number["did"], "phones": ["201"]},
        ]
        config = Config.model_validate(self.config)
        disabled = render(config, Path("/data/runtime"), **RENDER)
        self.assertNotIn("type=registration", disabled["pjsip.conf"])
        self.assertNotIn("_030XXX", disabled["extensions.conf"])
        self.config["provider"] = {"enabled": True, "mode": "login",
                                   "username": "demo@example.org", "password": "Fake-Provider123"}
        enabled = render(Config.model_validate(self.config), Path("/data/runtime"), **RENDER)
        sip = enabled["pjsip.conf"]
        key = did_key(number["did"])
        self.assertEqual(sip.count("type=registration"), 1)
        self.assertIn(f"contact_user={key}", sip)
        self.assertIn(f"outbound_auth={key}-auth", sip)
        registration = sip.split(f"[{key}-reg]\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("\nretry_interval=90\nmax_retries=960\n", registration)
        phone_201, after = enabled["extensions.conf"].split("[phone-201]", 1)[1].split("[phone-202]", 1)
        phone_202 = after.split("[phone-203]", 1)[0]
        self.assertIn("_030XXX", phone_201)
        self.assertNotIn("_030XXX", phone_202)
        self.assertIn("exten => _0ZXXXX,1,", phone_201)
        self.assertIn("exten => _+49ZXXXX,1,", phone_201)
        self.assertNotIn("exten => _0X", phone_201)
        self.assertNotIn("exten => _0Z", phone_202)
        self.assertNotIn("exten => _+49Z", phone_202)
        self.assertIn("Dial(PJSIP/${EXTEN}@" + key + ",60)", phone_201)
        self.assertIn("exten => 112,1,Hangup(21)", phone_201)
        self.assertIn("exten => 110,1,Hangup(21)", phone_201)
        self.assertNotIn("local-tests", enabled["extensions.conf"].split("[in-" + key + "]", 1)[1])

    def test_telekom_tcp_uses_keepalives_and_keeps_lan_on_udp(self):
        self.config["numbers"][0]["telekom_register"] = True
        self.config["provider"] = {"enabled": True, "mode": "anonymous", "inbound_ips": ["192.0.2.1"]}
        config = Config.model_validate(self.config)
        key = did_key(config.numbers[0].did)
        udp = render(config, Path("/data/runtime"), **RENDER)["pjsip.conf"]
        tcp = render(config, Path("/data/runtime"), telekom_transport="tcp", **RENDER)["pjsip.conf"]
        sections = {section.split("\n", 1)[0]: section for section in tcp.split("\n\n")}

        self.assertNotIn("keep_alive_interval", udp)
        self.assertNotIn("transport-telekom-tcp", udp)
        self.assertIn("keep_alive_interval=25", sections["[global]"])
        self.assertIn("protocol=tcp", sections["[transport-telekom-tcp]"])
        self.assertIn("tcp_keepalive_enable=yes", sections["[transport-telekom-tcp]"])
        phone = tcp.split("[201]\ntype=endpoint\n", 1)[1].split("\n\n", 1)[0]
        self.assertIn("transport=transport-udp", phone)
        self.assertIn("transport=transport-telekom-tcp", sections[f"[{key}]"])
        self.assertIn("transport=transport-telekom-tcp", sections["[tk-in]"])
        self.assertIn(r"contact=sip:tel.t-online.de\;transport=tcp", sections[f"[{key}-aor]"])
        registration = sections[f"[{key}-reg]"]
        self.assertIn("transport=transport-telekom-tcp", registration)
        self.assertIn(r"server_uri=sip:tel.t-online.de\;transport=tcp", registration)
        self.assertIn(rf"client_uri=sip:{config.numbers[0].did}@tel.t-online.de\;transport=tcp", registration)
        self.assertIn("line=yes", registration)

    def test_invalid_phone_and_reserved_extension(self):
        self.config["phones"][0]["password"] = "ValidChars123456\n[malicious]"
        with self.assertRaises(ValidationError):
            Config.model_validate(self.config)
        self.config["phones"][0]["password"] = "FourteenReallyLongChars"
        self.config["numbers"][0]["test_number"] = "8999"
        with self.assertRaisesRegex(ValidationError, "reserviert"):
            Config.model_validate(self.config)

    def test_invalid_audio_and_duplicate_did(self):
        self.config["prompts"][0]["wav"] = "ABCD" * 50
        with self.assertRaisesRegex(ValidationError, "Mono-WAV"):
            Config.model_validate(self.config)
        self.config["prompts"] = demo_config().model_dump()["prompts"]
        self.config["numbers"][1]["did"] = self.config["numbers"][0]["did"]
        with self.assertRaisesRegex(ValidationError, "eindeutig"):
            Config.model_validate(self.config)

    def test_wave_metadata_is_removed_and_overlength_has_its_own_error(self):
        pcm = io.BytesIO()
        with wave.open(pcm, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(b"\0\0" * (120 * 8000))
        canonical = pcm.getvalue()
        metadata = b"JUNK" + struct.pack("<I", 3) + b"abc\0"
        body = canonical[8:12] + metadata + canonical[12:]
        tagged = b"RIFF" + struct.pack("<I", len(body)) + body
        prompt = Prompt(id="test", name="Test", wav=base64.b64encode(tagged).decode("ascii"))
        self.assertEqual(prompt.audio(), canonical)

        with wave.open(pcm := io.BytesIO(), "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(b"\0\0" * (121 * 8000))
        self.config["prompts"][0]["wav"] = base64.b64encode(pcm.getvalue()).decode("ascii")
        with self.assertRaisesRegex(ValidationError, "länger als 120 Sekunden"):
            Config.model_validate(self.config)

    def test_cycle_via_queue_fallback_is_rejected(self):
        self.config["queues"][0]["fallback"] = "menu"
        with self.assertRaisesRegex(ValidationError, "Zyklisches Rufrouting"):
            Config.model_validate(self.config)

    def test_deleted_references_fail(self):
        self.config["phones"].pop(0)
        with self.assertRaisesRegex(ValidationError, "Nebenstelle fehlt"):
            Config.model_validate(self.config)

    def test_time_window_can_end_at_midnight(self):
        rule = next(row for row in self.config["routes"] if row["kind"] == "schedule")
        rule["windows"] = [{"days": ["sun"], "start": "00:00", "end": "24:00"}]
        parsed = Config.model_validate(self.config)
        self.assertIn("00:00-23:59,sun", render(parsed, Path("/data/runtime"), **RENDER)["extensions.conf"])


class ApiTests(unittest.TestCase):
    def setUp(self):
        fixture = tempfile.TemporaryDirectory()
        self.addCleanup(fixture.cleanup)
        root = Path(fixture.name)
        self.store = Store(root / "test.sqlite")
        seed_full_configuration(self.store)
        self.store.set_admin(ADMIN)
        self.engine = FakeAsterisk(root / "asterisk")
        self.service = Configuration(self.store, self.engine)
        self.client = TestClient(create_app(self.service, root))
        self.addCleanup(self.client.close)

    def login(self):
        response = self.client.post("/api/login", json={"password": ADMIN}, headers=HEADER)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("HttpOnly", response.headers["Set-Cookie"])
        self.assertIn("SameSite=strict", response.headers["Set-Cookie"])

    def read(self):
        return self.client.get("/api/config").json()

    def put(self, payload):
        return self.client.put("/api/config", json=payload, headers=HEADER)

    def test_no_default_access_and_mutation_header(self):
        self.assertEqual(self.client.get("/api/config").status_code, 401)
        self.assertEqual(self.client.get("/api/backup").status_code, 401)
        self.assertEqual(self.client.post("/api/login", json={"password": ADMIN}).status_code, 403)
        self.login()
        self.assertEqual(self.client.put("/api/config", json=self.read()).status_code, 403)
        self.assertEqual(self.client.get("/api/config").headers["Cache-Control"], "no-store")
        self.assertEqual(self.client.post("/api/logout", headers=HEADER).status_code, 200)
        self.assertEqual(self.client.get("/api/config").status_code, 401)

    def test_reset_revokes_existing_session(self):
        self.login()
        self.store.set_admin("Ein-anderes-langes-Passwort!")
        self.assertEqual(self.client.get("/api/config").status_code, 401)

    def test_rate_limit(self):
        for _ in range(7):
            response = self.client.post("/api/login", json={"password": "falsch"}, headers=HEADER)
            self.assertEqual(response.status_code, 401)
        self.assertEqual(self.client.post("/api/login", json={"password": ADMIN},
                                          headers=HEADER).status_code, 429)

    def test_save_optimistic_conflict_and_noop(self):
        self.login()
        data = self.read()
        data["config"]["phones"][0]["name"] = "Empfang"
        self.assertEqual(self.put(data).json()["revision"], 2)
        self.assertEqual(self.read()["config"]["phones"][0]["name"], "Empfang")
        self.assertEqual(self.put(data).status_code, 409)
        self.assertEqual(self.put(self.read()).json()["revision"], 2)
        self.assertEqual(self.engine.apply_count, 1)

    def test_invalid_request_does_not_echo_password(self):
        self.login()
        data = self.read()
        value = "SECRET-test;[nasty-section]"
        data["config"]["phones"][0]["password"] = value
        response = self.put(data)
        self.assertEqual(response.status_code, 422)
        self.assertNotIn(value, response.text)
        self.assertEqual(self.engine.apply_count, 0)
        self.assertEqual(self.read()["revision"], 1)

    def test_apply_rolls_back_if_asterisk_rejects_configuration(self):
        self.login()
        data = self.read()
        old = self.engine.active()
        self.engine.fail_once = True
        data["config"]["phones"][0]["name"] = "Empfang"
        self.assertEqual(self.put(data).status_code, 503)
        self.assertEqual(self.read()["revision"], 1)
        self.assertEqual(self.engine.active(), old)
        self.assertTrue(self.service.consistent)
        self.assertEqual(self.put(data).status_code, 200)

    def test_health_reports_failed_rollback(self):
        self.login()
        data = self.read()
        data["config"]["phones"][0]["name"] = "Empfang"
        self.engine.fail_always = True
        self.assertEqual(self.put(data).status_code, 503)
        self.assertEqual(self.client.get("/api/health").status_code, 503)
        self.assertEqual(self.read()["revision"], 1)

    def test_backup_restore_and_journal(self):
        self.login()
        download = self.client.get("/api/backup")
        self.assertIn("attachment", download.headers["Content-Disposition"])
        saved = download.json()
        changed = self.read()
        changed["config"]["phones"][0]["name"] = "Umbenannt"
        self.assertEqual(self.put(changed).status_code, 200)
        saved["revision"] = 2
        response = self.client.post("/api/restore", json=saved, headers=HEADER)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["config"]["phones"][0]["name"], "Nebenstelle 201")
        folder = self.engine.runtime / "log" / "cdr-custom"
        folder.mkdir(parents=True)
        (folder / "Master.csv").write_text('"2026-01-01 12:00:00","201","8999","ANSWERED","4","1",""\n')
        rows = self.client.get("/api/journal").json()["records"]
        self.assertEqual(rows[0]["destination"], "8999")
        self.assertEqual(rows[0]["seconds"], "4")

    def test_body_limit(self):
        response = self.client.post("/api/login", content="a" * 5000, headers=HEADER)
        self.assertEqual(response.status_code, 413)


if __name__ == "__main__":
    unittest.main()
