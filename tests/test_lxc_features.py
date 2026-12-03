from __future__ import annotations

import hashlib
import io
import tarfile
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from xml.etree import ElementTree

from fastapi.testclient import TestClient
from pydantic import ValidationError

from minipbx.api import create_app
from minipbx.asterisk import Asterisk, render
from minipbx.models import Config, demo_config as starter_config
from tests.fixtures import demo_config, seed_full_configuration
from minipbx.store import Configuration, Store
from scripts import backup_tool
from tests.test_minipbx import ADMIN, HEADER, RENDER, FakeAsterisk

TOKEN = "ABCDE_0123456789-abcdefghijk_lmnopqrst"
CONTACT = {"id": "firma", "name": "Anna & Lisa", "number": "+4930123456", "company": "A < B"}


class ReloadTests(unittest.TestCase):
    def test_native_reload_uses_module_commands_without_optional_cli_aliases(self):
        engine = Asterisk.__new__(Asterisk)
        calls = []

        def run(command):
            if command == "pjsip reload":
                self.fail("Der native Asterisk-Build installiert keine CLI-Aliase.")
            calls.append(command)

        engine.cli = run
        engine.reload()
        self.assertEqual(calls[-3:], ["module reload res_pjsip.so",
                                     "module reload res_pjsip_endpoint_identifier_ip.so",
                                     "module reload res_pjsip_outbound_registration.so"])


class TelecomAuthTests(unittest.TestCase):
    def config(self, provider):
        raw = demo_config().model_dump()
        raw["numbers"][0]["telekom_register"] = True
        raw["provider"] = {"enabled": True, **provider}
        return render(Config.model_validate(raw), Path("/data/runtime"), **RENDER)["pjsip.conf"]

    def test_password_with_special_characters_is_preserved_in_digests(self):
        username = "demo@example.org"
        password = " Ä;#[$]!'\"\\,:= 🔑 "
        sip = self.config({"mode": "login", "username": username, "password": password})
        self.assertIn("auth_type=digest", sip)
        self.assertIn("realm=tel.t-online.de", sip)
        self.assertIn("username=demo@example.org", sip)
        credential = f"{username}:tel.t-online.de:{password}".encode("utf-8")
        for sip_alg, algorithm in [("MD5", "md5"), ("SHA-256", "sha256"), ("SHA-512-256", "sha512_256")]:
            self.assertIn(f"{sip_alg}:{hashlib.new(algorithm, credential).hexdigest()}", sip)
        self.assertIn("supported_algorithms_uac=MD5,SHA-256,SHA-512-256", sip)
        self.assertNotIn(password, sip)

    def test_anonymous_mode_responds_using_empty_password(self):
        sip = self.config({"mode": "anonymous"})
        self.assertIn("username=anonymous@t-online.de", sip)
        digest = hashlib.md5(b"anonymous@t-online.de:tel.t-online.de:").hexdigest()
        self.assertIn("password_digest=MD5:" + digest, sip)
        self.assertEqual(sip.count("outbound_auth="), 2)

    def test_previous_line_mode_keeps_registration_without_auth(self):
        sip = self.config({"mode": "line"})
        self.assertIn("type=registration", sip)
        self.assertNotIn("outbound_auth=", sip)


class StarterAndNumberingTests(unittest.TestCase):
    def test_fresh_database_has_one_complete_example(self):
        with tempfile.TemporaryDirectory() as folder:
            _, config = Store(Path(folder) / "new.sqlite").config()
        self.assertEqual([phone.number for phone in config.phones], ["10"])
        self.assertEqual([row.test_number for row in config.numbers], ["8101"])
        self.assertEqual(len(config.routes), 1)
        self.assertFalse(any((config.groups, config.queues, config.teams, config.prompts,
                              config.calendars, config.provider.enabled)))
        self.assertFalse(config.numbers[0].telekom_register)
        plan = render(config, Path("/data/runtime"), **RENDER)["extensions.conf"]
        self.assertIn("Dial(PJSIP/10,20)\n same => n,Hangup()", plan)

    def test_local_numbers_are_unique_and_reserved_numbers_are_blocked(self):
        raw = starter_config().model_dump()
        raw["numbers"][0]["test_number"] = "11"
        self.assertEqual(Config.model_validate(raw).numbers[0].test_number, "11")
        raw["numbers"][0]["test_number"] = "10"
        with self.assertRaisesRegex(ValidationError, "Nebenstelle und Testwahl"):
            Config.model_validate(raw)
        raw["numbers"][0]["test_number"] = "112"
        with self.assertRaisesRegex(ValidationError, "reserviert"):
            Config.model_validate(raw)

    def test_renamed_extension_can_keep_existing_voicemail(self):
        raw = starter_config().model_dump()
        raw["phones"][0].update(number="42", mailbox_id="10")
        raw["routes"][0]["phone"] = "42"
        raw["routes"].append({"id": "mailbox", "name": "Mailbox", "kind": "voicemail", "phone": "42"})
        compiled = render(Config.model_validate(raw), Path("/data/runtime"), **RENDER)
        self.assertIn("Dial(PJSIP/42,", compiled["extensions.conf"])
        self.assertIn("VoiceMailMain(10@local)", compiled["extensions.conf"])
        self.assertIn("VoiceMail(10@local,u)", compiled["extensions.conf"])
        self.assertIn("mailboxes=10@local", compiled["pjsip.conf"])
        self.assertIn("10 => -", compiled["voicemail.conf"])

class IdentifierTests(unittest.TestCase):
    def test_existing_draft_with_uppercase_route_ids_and_links_can_be_saved(self):
        raw = demo_config().model_dump()
        route = next(item for item in raw["routes"] if item["id"] == "zentrale")
        route.update(id=" Zentrale ", fallback="MAILBOX")
        raw["numbers"][0]["destination"] = " ZENTRALE"
        raw["groups"][0]["fallback"] = "Mailbox"
        parsed = Config.model_validate(raw)
        self.assertEqual(parsed.numbers[0].destination, "zentrale")
        self.assertEqual(parsed.groups[0].fallback, "mailbox")
        self.assertEqual(next(row for row in parsed.routes if row.id == "zentrale").fallback, "mailbox")

    def test_identifiers_that_differ_only_in_case_are_duplicates(self):
        raw = demo_config().model_dump()
        raw["routes"].append({"id": "ZENTRALE", "kind": "hangup", "name": "Doppelt"})
        with self.assertRaisesRegex(ValidationError, "eindeutig"):
            Config.model_validate(raw)


class RoutingTests(unittest.TestCase):
    def test_calendar_precedes_weekday_and_queue_has_individual_wartemusik(self):
        raw = demo_config().model_dump()
        schedule = next(row for row in raw["routes"] if row["kind"] == "schedule")
        schedule["calendar"] = "beispiel"
        raw["calendars"][0]["dates"].append("2027-04-02")
        raw["groups"][0].update(members=[], teams=["empfang"])
        raw["queues"][0].update(members=["202", "203"], teams=["empfang"], music="testton")
        compiled = render(Config.model_validate(raw), Path("/data/runtime"), **RENDER)
        plan = compiled["extensions.conf"]
        self.assertIn('[route-geschaeftszeiten]\nexten => s,1,Set(PBX_DAY=', plan)
        self.assertIn('${PBX_DAY}" = "2027-04-02"]?route-ansage,s,1)', plan)
        self.assertLess(plan.index('${PBX_DAY:5}" = "12-25"'), plan.index("GotoIfTime("))
        self.assertIn("Dial(PJSIP/201&PJSIP/202,15)", plan)
        queue = compiled["queues.conf"]
        self.assertEqual(queue.count("member => PJSIP/202"), 1)
        self.assertIn("member => PJSIP/203", queue)
        self.assertIn("musicclass=hold-testton", queue)
        self.assertIn("/data/runtime/current/music/testton", compiled["musiconhold.conf"])

    def test_unlicensed_sizes_are_not_capped_at_previous_limits(self):
        raw = demo_config().model_dump()
        seed = raw["phones"][0]
        raw["phones"] = [{**seed, "number": str(number)} for number in range(201, 321)]
        raw["teams"][0]["members"] = [str(n) for n in range(201, 321)]
        raw["numbers"] = [{"did": f"+493000002{n:02d}", "name": "Test",
                           "destination": "ende", "test_number": str(8100 + n)} for n in range(60)]
        parsed = Config.model_validate(raw)
        self.assertEqual(len(parsed.phones), 120)
        self.assertEqual(len(parsed.numbers), 60)
        self.assertEqual(len(parsed.teams[0].members), 120)

    def test_invalid_leap_day_or_device_line(self):
        raw = demo_config().model_dump()
        raw["calendars"][0]["dates"] = ["2027-02-29"]
        with self.assertRaisesRegex(ValidationError, "Feiertagsdatum"):
            Config.model_validate(raw)
        raw["calendars"][0]["dates"] = ["02-29"]
        raw["devices"] = [{"name": "Basis", "mac": "001565123abc", "token": TOKEN,
                           "lines": [{"slot": 1, "phone": "201"}, {"slot": 1, "phone": "202"}]}]
        with self.assertRaises(ValidationError):
            Config.model_validate(raw)


class ProvisionTests(unittest.TestCase):
    def test_dect_handsets_use_sip_slot_and_validate_mapping(self):
        config = demo_config().model_dump()
        device = {"name": "W70B", "mac": "001565123abc", "token": TOKEN,
                  "lines": [{"slot": 1, "phone": "201"}, {"slot": 3, "phone": "202"}],
                  "handsets": [{"number": 2, "slot": 3, "name": "Telefon OG"}, {"number": 4, "slot": 3}]}
        config["devices"] = [device]
        for invalid in ([{"number": 2, "slot": 2}],
                        [{"number": 2, "slot": 1}, {"number": 2, "slot": 3}],
                        [{"number": 11, "slot": 3}],
                        [{"number": 2, "slot": 3, "name": "OG\naccount.1.enable=0"}]):
            with self.subTest(invalid=invalid), self.assertRaises(ValidationError):
                Config.model_validate({**config, "devices": [{**device, "handsets": invalid}]})
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            store = Store(root / "test.sqlite")
            service = Configuration(store, FakeAsterisk(root / "runtime"))
            service.apply(store.config()[0], Config.model_validate(config))
            env = {"PBX_PUBLIC_URL": "https://pbx.example.test", "PBX_PROVISION_NETWORKS": "192.168.50.0/24"}
            with patch.dict("os.environ", env):
                app = create_app(service, root)
            with TestClient(app, base_url="https://pbx.example.test", client=("192.168.50.42", 1234)) as tls:
                url = "/provision/" + TOKEN + "/001565123abc.cfg"
                response = tls.get(url).raise_for_status().text
                self.assertIn("account.3.user_name = 202\n", response)
                for number in (2, 4):
                    for key in ("incoming_lines", "dial_out_lines", "dial_out_default_line"):
                        self.assertIn(f"handset.{number}.{key} = 3\n", response)
                base_url = "/provision/" + TOKEN + "/"
                common = tls.get(base_url + "y000000000146.cfg").raise_for_status().text
                self.assertEqual(common, "#!version:1.0.0.1\nhandset.2.name = Telefon OG\n")
                self.assertEqual(tls.get(base_url + "y000000000066.cfg").text, "#!version:1.0.0.1\n")
                device.pop("handsets")
                service.apply(store.config()[0], Config.model_validate(config))
                self.assertNotIn("handset.", tls.get(url).raise_for_status().text)

    def test_gated_yealink_file_and_xml(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            store = Store(root / "test.sqlite")
            seed_full_configuration(store)
            store.set_admin(ADMIN)
            engine = FakeAsterisk(root / "runtime")
            service = Configuration(store, engine)
            revision, config = store.config()
            data = config.model_dump()
            data["contacts"] = [CONTACT]
            data["devices"] = [{"name": "Basis", "mac": "001565123abc", "token": TOKEN,
                                "lines": [{"slot": 1, "phone": "201"}, {"slot": 2, "phone": "202"}]}]
            service.apply(revision, Config.model_validate(data))
            self.assertEqual(engine.apply_count, 0)
            env = {"PBX_PUBLIC_URL": "https://pbx.example.test", "PBX_SIP_BIND": "192.168.50.135",
                   "PBX_PROVISION_HTTP": "0", "PBX_PROVISION_NETWORKS": "192.168.50.0/24"}
            with patch.dict("os.environ", env):
                app = create_app(service, root)
            route = "/provision/" + TOKEN + "/"
            with TestClient(app, base_url="https://pbx.example.test", client=("192.168.50.42", 1234)) as tls:
                self.assertEqual(tls.get("/api/provisioning").status_code, 401)
                self.assertEqual(tls.get(route + "ffffffffffff.cfg").status_code, 404)
                self.assertEqual(tls.get(route.replace(TOKEN, "A" * 32) + "001565123ABC.cfg").status_code, 404)
                self.assertEqual(tls.get(route + "y000000000066.cfg").text.strip(), "#!version:1.0.0.1")
                response = tls.get(route + "001565123ABC.cfg")
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.text.startswith("#!version:1.0.0.1"))
                self.assertIn("Cache-Control", response.headers)
                self.assertIn("account.2.user_name = 202", response.text)
                self.assertIn("account.1.sip_server.1.address = 192.168.50.135", response.text)
                self.assertIn("account.1.password = " + config.phones[0].password, response.text)
                self.assertIn("features.remote_phonebook.enter_update_enable = 1", response.text)
                self.assertIn("features.remote_phonebook.flash_time = 3600", response.text)
                self.assertEqual(ElementTree.fromstring(tls.get(route + "phonebook.xml").content)
                                 .findtext("DirectoryEntry/Name"), "Anna & Lisa · A < B")
                data["contacts"][0] = {**CONTACT, "name": "Empfang"}
                service.apply(store.config()[0], Config.model_validate(data))
                self.assertEqual(ElementTree.fromstring(tls.get(route + "phonebook.xml").content)
                                 .findtext("DirectoryEntry/Name"), "Empfang · A < B")
                self.assertEqual(tls.post("/api/login", json={"password": ADMIN}, headers=HEADER).status_code, 200)
                self.assertTrue(tls.get("/api/provisioning").json()["https"])
            for scheme, sender in [("http", "192.168.50.42"), ("https", "192.168.5.42")]:
                with TestClient(app, base_url=scheme + "://pbx.example.test", client=(sender, 1234)) as client:
                    self.assertEqual(client.get(route + "001565123abc.cfg").status_code, 404)

    def test_setup_requires_current_one_time_code_and_cannot_overwrite_admin(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            store = Store(root / "db.sqlite")
            app = create_app(Configuration(store, FakeAsterisk(root / "runtime")), root)
            obsolete = store.issue_setup_code()
            code = store.issue_setup_code()
            with TestClient(app) as client:
                self.assertEqual(client.get("/api/setup").json(), {"required": True})
                self.assertEqual(client.post("/api/setup", json={"code": code, "password": ADMIN}).status_code, 403)
                self.assertEqual(client.post("/api/setup", json={"code": obsolete, "password": ADMIN},
                                             headers=HEADER).status_code, 403)
                self.assertEqual(client.post("/api/setup", json={"code": code, "password": ADMIN},
                                             headers=HEADER).status_code, 200)
                self.assertEqual(client.get("/api/setup").json(), {"required": False})
                self.assertEqual(client.post("/api/setup", json={"code": code, "password": ADMIN},
                                             headers=HEADER).status_code, 409)
            self.assertIsNone(store.issue_setup_code())
            self.assertEqual(store.login(ADMIN, "test")[1], 200)

    def test_password_change_checks_current_password_and_revokes_sessions(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            store = Store(root / "db.sqlite")
            store.set_admin(ADMIN)
            another_session, _ = store.login(ADMIN, "another-client")
            app = create_app(Configuration(store, FakeAsterisk(root / "runtime")), root)
            new_password = "Anderes Testpasswort!"
            with TestClient(app) as client:
                data = {"password": "unrichtig", "new_password": new_password}
                self.assertEqual(client.post("/api/password", json=data, headers=HEADER).status_code, 401)
                self.assertEqual(client.post("/api/login", json={"password": ADMIN}, headers=HEADER).status_code, 200)
                self.assertEqual(client.post("/api/password", json=data, headers=HEADER).status_code, 400)
                self.assertTrue(store.authenticated(another_session))
                data["password"] = ADMIN
                self.assertEqual(client.post("/api/password", json=data, headers=HEADER).status_code, 200)
                self.assertFalse(store.authenticated(another_session))
                self.assertEqual(client.get("/api/config").status_code, 401)
                self.assertEqual(client.post("/api/login", json={"password": ADMIN}, headers=HEADER).status_code, 401)
                self.assertEqual(client.post("/api/login", json={"password": new_password}, headers=HEADER).status_code, 200)


class HomeAssistantTests(unittest.TestCase):
    def test_https_read_access_ip_binding_rotation_and_revoke(self):
        url = "/api/integrations/home-assistant"
        settings = url + "/settings"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            store = Store(root / "test.sqlite")
            seed_full_configuration(store)
            store.set_admin(ADMIN)
            engine = FakeAsterisk(root / "runtime")
            service = Configuration(store, engine)
            revision, config = store.config()
            data = config.model_dump()
            data["provider"]["enabled"] = True
            data["numbers"][0]["telekom_register"] = True
            data["numbers"][1]["telekom_register"] = True
            service.apply(revision, Config.model_validate(data))
            engine.status = lambda: {
                "calls": "3 active channels\n2 active calls\n5 calls processed",
                "contacts": ("  Contact:  201/sip:201@192.168.50.101 hash Avail 0.455\n"
                             "  Contact:  202/sip:202@192.168.50.102 hash Unavail nan"),
                "registrations": ("  tk-493000000001-reg/sip:tel.t-online.de key Registered (exp. 20s)\n"
                                  "  tk-493000000002-reg/sip:tel.t-online.de key Unregistered\n"
                                  "  tk-493000000003-reg/sip:tel.t-online.de key Registered"),
                "queues": "q-service has 2 calls (max unlimited)\nq-support has 1 call",
                "channels": "PJSIP/201-00000001!phone-201!493000000001!1!Up",
            }
            app = create_app(service, root)
            site = "https://pbx.example.test"
            with (TestClient(app, base_url=site, client=("192.168.50.9", 1)) as admin,
                  TestClient(app, base_url=site, client=("192.168.50.42", 1)) as ha,
                  TestClient(app, base_url="http://pbx.example.test", client=("192.168.50.42", 1)) as plain):
                payload = {"client_ip": "192.168.50.42"}
                self.assertEqual(ha.get(url).status_code, 401)
                self.assertEqual(ha.post(settings, json=payload, headers=HEADER).status_code, 401)
                admin.post("/api/login", json={"password": ADMIN}, headers=HEADER).raise_for_status()
                self.assertEqual(admin.get(settings).json(), {"client_ip": None, "https": True})
                auth = admin.post(settings, json=payload, headers=HEADER).raise_for_status().json()
                headers = {"Authorization": "Bearer " + auth["token"]}
                self.assertEqual(admin.get(settings).json(), {"client_ip": "192.168.50.42", "https": True})
                self.assertEqual(admin.get(url, headers=headers).status_code, 401)
                self.assertEqual(plain.get(url, headers=headers).status_code, 404)
                self.assertEqual(ha.get("/api/config", headers=headers).status_code, 401)
                self.assertEqual(ha.get("/api/journal", headers=headers).status_code, 401)
                state = ha.get(url, headers=headers).raise_for_status().json()
                self.assertTrue(state["online"])
                self.assertEqual(state["active_calls"], 2)
                self.assertEqual(state["waiting_calls"], 3)
                self.assertEqual(state["extensions_registered"], 2)
                self.assertEqual(state["extensions"]["201"], "available")
                self.assertEqual(state["extensions"]["202"], "registered")
                self.assertEqual(state["extensions"]["203"], "offline")
                self.assertEqual(state["telekom_registered"], 1)
                self.assertEqual(state["telekom_total"], 2)
                self.assertNotIn("192.168.50.101", str(state))
                self.assertNotIn("493000000001", str(state))
                details = ha.get(url + "/details", headers=headers).raise_for_status().json()
                self.assertEqual(details["active_channels"], 3)
                self.assertEqual(details["calls_processed_since_start"], 5)
                self.assertEqual(details["extensions"][0], {"number": "201", "name": "Nebenstelle 201",
                                                           "registration": "available", "active_channels": 1})
                self.assertEqual(details["queues"], [{"id": "service", "name": "Service", "waiting_calls": 2}])
                self.assertNotIn("493000000001", str(details))
                new_token = admin.post(settings, json=payload, headers=HEADER).json()["token"]
                self.assertEqual(ha.get(url, headers=headers).status_code, 401)
                headers["Authorization"] = "Bearer " + new_token
                self.assertEqual(ha.get(url, headers=headers).status_code, 200)
                admin.delete(settings, headers=HEADER).raise_for_status()
                self.assertEqual(ha.get(url, headers=headers).status_code, 401)

    def test_internal_call_has_own_key_source_scope_and_idempotency(self):
        base = "/api/integrations/home-assistant"
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            store = Store(root / "test.sqlite")
            seed_full_configuration(store)
            store.set_admin(ADMIN)
            engine = FakeAsterisk(root / "runtime")
            commands = []

            def cli(command):
                if command == "pjsip show contacts":
                    return "Contact: 201/sip:201@192.168.50.10 hash Avail 0.1\nContact: 202/sip:202@192.168.50.11 hash Avail 0.1"
                if command == "core show channels concise":
                    return ""
                commands.append(command)
                return ""

            engine.cli = cli
            app = create_app(Configuration(store, engine), root)
            site = "https://pbx.example.test"
            sender = "192.168.50.42"
            start = {"request_id": "test-internal-call-001", "target": "202"}
            with (TestClient(app, base_url=site, client=("192.168.50.9", 1)) as admin,
                  TestClient(app, base_url=site, client=(sender, 1)) as ha,
                  TestClient(app, base_url="http://pbx.example.test", client=(sender, 1)) as plain):
                admin.post("/api/login", json={"password": ADMIN}, headers=HEADER).raise_for_status()
                reader = store.issue_home_assistant_token(sender)
                token = admin.post(base + "/call-settings", json={"client_ip": sender, "source": "201"},
                                   headers=HEADER).raise_for_status().json()["token"]
                headers = {**HEADER, "Authorization": "Bearer " + token}
                self.assertEqual(ha.get(base, headers=headers).status_code, 401)
                self.assertEqual(ha.post(base + "/calls", json=start,
                                         headers={**HEADER, "Authorization": "Bearer " + reader}).status_code, 401)
                self.assertEqual(admin.post(base + "/calls", json=start, headers=headers).status_code, 401)
                self.assertEqual(plain.post(base + "/calls", json=start, headers=headers).status_code, 404)
                for target in ("201", "8999", "112", "+4930123456", "202@default"):
                    self.assertEqual(ha.post(base + "/calls", json={**start, "target": target},
                                             headers=headers).status_code, 422)
                response = ha.post(base + "/calls", json=start, headers=headers)
                self.assertEqual(response.status_code, 202)
                self.assertEqual(response.json()["status"], "submitted")
                self.assertFalse(response.json()["duplicate"])
                self.assertTrue(ha.post(base + "/calls", json=start, headers=headers).json()["duplicate"])
                self.assertEqual(ha.post(base + "/calls", json={**start, "target": "203"}, headers=headers).status_code, 409)
                self.assertEqual(ha.post(base + "/calls", json={**start, "request_id": "test-internal-call-002"},
                                         headers=headers).status_code, 429)
                self.assertEqual(commands, ["channel originate PJSIP/201 extension 202@local-dial"])
                admin.delete(base + "/call-settings", headers=HEADER).raise_for_status()
                self.assertEqual(ha.post(base + "/calls", json=start, headers=headers).status_code, 401)


class ArchiveTests(unittest.TestCase):
    def test_snapshot_and_restore_preserve_audio_and_disable_provider(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            data = root / "data"
            data.mkdir()
            store = Store(data / "minipbx.sqlite")
            config = demo_config()
            config.provider.enabled = True
            Configuration(store, FakeAsterisk(root / "fake")).save(1, config)
            voicemail = data / "runtime" / "spool" / "voicemail" / "local" / "201"
            voicemail.mkdir(parents=True)
            (voicemail / "greet.wav").write_bytes(b"sample")
            archive = root / "backup.tar.gz"
            backup_tool.create(data, archive)
            with self.assertRaises(FileExistsError):
                backup_tool.create(data, archive)
            restored = root / "restored"
            restored.mkdir()
            backup_tool.restore(archive, restored)
            new_revision, new_config = Store(restored / "minipbx.sqlite").config()
            self.assertEqual(new_revision, 3)
            self.assertFalse(new_config.provider.enabled)
            self.assertEqual((restored / voicemail.relative_to(data) / "greet.wav").read_bytes(), b"sample")

    def test_archive_rejects_traversal_and_links(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            archive = root / "unsafe.tgz"
            for name in ("../outside", "runtime/astdb/not-a-regular-file"):
                with tarfile.open(archive, "w:gz") as file:
                    db = tarfile.TarInfo("minipbx.sqlite")
                    db.size = 1
                    file.addfile(db, io.BytesIO(b"x"))
                    link = tarfile.TarInfo(name)
                    link.type = tarfile.SYMTYPE
                    link.linkname = "/etc/passwd"
                    file.addfile(link)
                with self.assertRaisesRegex(ValueError, "unzulässige Pfade"):
                    output = root / "staging"
                    output.mkdir(exist_ok=True)
                    backup_tool.restore(archive, output)
                self.assertFalse(any(output.iterdir()))
