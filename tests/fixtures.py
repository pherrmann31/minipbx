import base64
import math
import secrets
import struct

from minipbx.models import (Calendar, Config, Dial, Group, Hangup, Mailbox, Menu, Number,
                            Phone, Play, Prompt, Queue, Schedule, Team, ToGroup, ToQueue, Window)


def demo_audio():
    size = 8000
    samples = b"".join(struct.pack("<h", round(
        1600 * math.sin(2 * math.pi * 440 * i / 8000) * min(i, size - i, 400) / 400
    )) for i in range(size))
    return (b"RIFF" + struct.pack("<I", len(samples) + 36) + b"WAVEfmt "
            + struct.pack("<IHHIIHH", 16, 1, 1, 8000, 16000, 2, 16)
            + b"data" + struct.pack("<I", len(samples)) + samples)


def demo_config():
    phones = [
        Phone(number=str(n), name=f"Nebenstelle {n}", password=secrets.token_urlsafe(24),
              pin=f"{secrets.randbelow(900000) + 100000}")
        for n in range(201, 211)
    ]
    return Config(
        phones=phones,
        routes=[
            Hangup(id="ende", name="Auflegen", kind="hangup"),
            Mailbox(id="mailbox", name="Mailbox 201", kind="voicemail", phone="201"),
            Dial(id="zentrale", name="Zentrale 201", kind="dial", phone="201", seconds=15,
                 fallback="mailbox"),
            ToGroup(id="team", name="Team klingeln", kind="group", target="team"),
            ToQueue(id="service", name="Service einreihen", kind="queue", target="service"),
            Menu(id="menu", name="Beispielmenü", kind="ivr", prompt="testton",
                 digits={"1": "team", "2": "service"}, invalid="mailbox", timeout="mailbox"),
            Play(id="ansage", name="Beispielansage", kind="play", prompt="testton", next="mailbox"),
            Schedule(id="geschaeftszeiten", name="Geschäftszeiten", kind="schedule",
                     windows=[Window(days=["mon", "tue", "wed", "thu", "fri"],
                                     start="08:00", end="17:00")], open="menu", closed="ansage"),
        ],
        groups=[Group(id="team", name="Team", members=["201", "202"], fallback="mailbox")],
        queues=[Queue(id="service", name="Service", members=["201", "202"], fallback="mailbox")],
        teams=[Team(id="empfang", name="Empfang", members=["201", "202"])],
        calendars=[Calendar(id="beispiel", name="Feiertagsbeispiele", dates=["01-01", "12-25", "12-26"])],
        prompts=[Prompt(id="testton", name="Testton (1 Sekunde)",
                        wav=base64.b64encode(demo_audio()).decode("ascii"))],
        numbers=[
            Number(did=f"+4930000000{i:02d}", name=f"Testnummer {i}", destination=target,
                   test_number=str(8100+i))
            for i, target in enumerate(["zentrale", "team", "service"], 1)
        ],
    )


def seed_full_configuration(store):
    with store.connect() as db:
        db.execute("UPDATE config SET data=? WHERE id=1", (demo_config().model_dump_json(),))
