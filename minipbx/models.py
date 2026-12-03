from __future__ import annotations

import base64
import io
import ipaddress
import secrets
import wave
from datetime import date
from graphlib import CycleError, TopologicalSorter
from typing import Annotated, Literal

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, StringConstraints, field_validator, model_validator


def pattern(value):
    return StringConstraints(pattern=value, max_length=128)


def normalize_id(value):
    return value.strip().lower() if isinstance(value, str) else value


Id = Annotated[str, pattern(r"^[a-z][a-z0-9-]{0,31}$"), BeforeValidator(normalize_id)]
Extension = Annotated[str, pattern(r"^[1-9][0-9]{1,5}$")]
MailboxId = Annotated[str, pattern(r"^[1-9][0-9]{1,15}$")]
RESERVED_DIAL_NUMBERS = {"110", "112", "8999"}
Did = Annotated[str, pattern(r"^\+49[1-9][0-9]{4,12}$")]
Secret = Annotated[str, pattern(r"^[A-Za-z0-9._~!@%+=-]{16,96}$")]
Pin = Annotated[str, pattern(r"^[0-9]{6,12}$")]
Label = Annotated[str, StringConstraints(min_length=1, max_length=80)]
Time = Annotated[str, pattern(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")]
EndTime = Annotated[str, pattern(r"^(?:(?:[01][0-9]|2[0-3]):[0-5][0-9]|24:00)$")]
Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
Prefix = Annotated[str, pattern(r"^(?:0|\+49)(?:[1-9][0-9]{0,12})?$")]
Digit = Annotated[str, pattern(r"^[0-9]$")]
Email = Annotated[str, pattern(r"^[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,}$")]
ProviderPassword = Annotated[str, StringConstraints(min_length=1, max_length=128)]


class Model(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Phone(Model):
    number: Extension
    name: Label
    password: Secret
    pin: Pin
    mailbox_id: MailboxId | None = None

    @property
    def mailbox(self):
        return self.mailbox_id or self.number


class Team(Model):
    id: Id
    name: Label
    members: list[Extension] = Field(min_length=1)


class Contact(Model):
    id: Id
    name: Label
    number: Annotated[str, pattern(r"^(?:\+?[0-9]{3,16}|\*[0-9]{2,8})$")]
    company: Annotated[str, StringConstraints(max_length=80)] = ""


class DeviceLine(Model):
    slot: int = Field(ge=1, le=32)
    phone: Extension


class DectHandset(Model):
    number: int = Field(ge=1, le=10)
    slot: int = Field(ge=1, le=10)
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=24)] = ""

    @field_validator("name")
    @classmethod
    def safe_name(cls, value):
        if value and (not value.isprintable() or value.startswith("%") or any(char in value for char in "#;=")):
            raise ValueError("Der Mobilteilname enthält ein für Yealink ungeeignetes Zeichen.")
        return value


class Device(Model):
    mac: Annotated[str, pattern(r"^[0-9a-f]{12}$")]
    name: Label
    token: Annotated[str, pattern(r"^[A-Za-z0-9_-]{32,64}$")]
    lines: list[DeviceLine] = Field(min_length=1)
    handsets: list[DectHandset] = Field(default_factory=list, max_length=10)
    phonebook: bool = True

    @model_validator(mode="after")
    def handset_lines(self):
        if self.handsets:
            slots = {line.slot for line in self.lines}
            if any(slot > 10 for slot in slots):
                raise ValueError("Für die DECT-Basis sind Leitungsnummern von 1 bis 10 möglich.")
            if len({handset.number for handset in self.handsets}) != len(self.handsets):
                raise ValueError("Jede Mobilteilnummer darf nur einmal zugeordnet werden.")
            for handset in self.handsets:
                if handset.slot not in slots:
                    raise ValueError(f"Wähle für Mobilteil {handset.number} eine vorhandene SIP-Leitung.")
        return self


class Calendar(Model):
    id: Id
    name: Label
    dates: list[Annotated[str, pattern(r"^(?:[0-9]{4}-)?[0-9]{2}-[0-9]{2}$")]] = Field(min_length=1)

    @model_validator(mode="after")
    def valid_dates(self):
        for day in self.dates:
            try:
                date.fromisoformat(day if len(day) == 10 else "2000-" + day)
            except ValueError as exc:
                raise ValueError(f"Ungültiges Feiertagsdatum: {day}") from exc
        if len(set(self.dates)) != len(self.dates):
            raise ValueError("Feiertage müssen innerhalb eines Kalenders eindeutig sein.")
        return self


class Group(Model):
    id: Id
    name: Label
    members: list[Extension] = Field(default_factory=list)
    teams: list[Id] = Field(default_factory=list)
    strategy: Literal["parallel", "sequential"] = "parallel"
    seconds: int = Field(default=15, ge=3, le=60)
    fallback: Id


class Queue(Model):
    id: Id
    name: Label
    members: list[Extension] = Field(default_factory=list)
    teams: list[Id] = Field(default_factory=list)
    strategy: Literal["ringall", "rrmemory", "leastrecent", "fewestcalls"] = "rrmemory"
    ring_seconds: int = Field(default=12, ge=3, le=45)
    wait_seconds: int = Field(default=45, ge=5, le=600)
    max_waiting: int = Field(default=0, ge=0, le=2_147_483_647)
    fallback: Id
    prompt: Id | None = None
    music: Id | None = None


class Window(Model):
    days: list[Day] = Field(min_length=1, max_length=7)
    start: Time
    end: EndTime

    @model_validator(mode="after")
    def ordered(self):
        if self.start >= self.end or len(set(self.days)) != len(self.days):
            raise ValueError("Zeitfenster müssen am selben Tag beginnen und enden.")
        return self


class Hangup(Model):
    id: Id
    name: Label
    kind: Literal["hangup"]


class Dial(Model):
    id: Id
    name: Label
    kind: Literal["dial"]
    phone: Extension
    seconds: int = Field(default=20, ge=3, le=120)
    fallback: Id | None = None


class Mailbox(Model):
    id: Id
    name: Label
    kind: Literal["voicemail"]
    phone: Extension


class Play(Model):
    id: Id
    name: Label
    kind: Literal["play"]
    prompt: Id
    next: Id


class Menu(Model):
    id: Id
    name: Label
    kind: Literal["ivr"]
    prompt: Id
    digits: dict[Digit, Id] = Field(min_length=1, max_length=10)
    seconds: int = Field(default=5, ge=2, le=30)
    invalid: Id
    timeout: Id


class Schedule(Model):
    id: Id
    name: Label
    kind: Literal["schedule"]
    windows: list[Window] = Field(min_length=1, max_length=28)
    open: Id
    closed: Id
    calendar: Id | None = None


class ToGroup(Model):
    id: Id
    name: Label
    kind: Literal["group"]
    target: Id


class ToQueue(Model):
    id: Id
    name: Label
    kind: Literal["queue"]
    target: Id


Route = Annotated[
    Hangup | Dial | Mailbox | Play | Menu | Schedule | ToGroup | ToQueue,
    Field(discriminator="kind"),
]


class Number(Model):
    did: Did
    name: Label
    destination: Id
    test_number: Extension
    telekom_register: bool = False


class Provider(Model):
    enabled: bool = False
    mode: Literal["line", "anonymous", "login"] = "line"
    username: Email | None = None
    password: ProviderPassword | None = None
    inbound_ips: list[str] = Field(default_factory=list, max_length=24)

    @model_validator(mode="after")
    def addresses(self):
        def network(value):
            if "/" in value:
                parsed = ipaddress.IPv4Network(value, strict=True)
                if parsed.prefixlen == 0:
                    raise ValueError("Ein /0-Netz ist ungültig.")
            else:
                ipaddress.IPv4Address(value)
        for value in self.inbound_ips:
            network(value)
        if self.enabled and self.mode == "login" and not (self.username and self.password):
            raise ValueError("Für die Anmeldung per E-Mail fehlen Zugangsdaten.")
        return self


class Outbound(Model):
    id: Id
    name: Label
    prefix: Prefix
    did: Did
    phones: list[Extension] = Field(min_length=1)


class Prompt(Model):
    id: Id
    name: Label
    wav: str

    @field_validator("wav")
    @classmethod
    def limit_wave_upload(cls, value):
        if len(value) > 4 * 1024**2:
            raise ValueError("Die WAV-Datei ist größer als 3 MiB. Kürze die Ansage auf höchstens 120 Sekunden.")
        return value

    def audio(self):
        try:
            raw = base64.b64decode(self.wav, validate=True)
        except ValueError as exc:
            raise ValueError("Ungültige WAV-Kodierung.") from exc
        try:
            with wave.open(io.BytesIO(raw), "rb") as source:
                if (source.getnchannels(), source.getsampwidth(), source.getframerate()) != (1, 2, 8000):
                    raise ValueError("Bitte eine Mono-WAV mit PCM16 und 8 kHz verwenden.")
                frames = source.getnframes()
                if frames > 120 * 8000:
                    raise ValueError("Die Ansage ist länger als 120 Sekunden. Bitte kürze die Datei.")
                samples = source.readframes(frames)
        except (wave.Error, EOFError) as exc:
            raise ValueError("Bitte eine gültige Mono-WAV mit PCM16 und 8 kHz verwenden.") from exc
        if not samples or len(samples) != frames * 2:
            raise ValueError("Die WAV-Datei ist leer oder der Audiobereich ist unvollständig.")
        # Asterisk receives a simple PCM header and samples without any metadata.
        output = io.BytesIO()
        with wave.open(output, "wb") as target:
            target.setparams((1, 2, 8000, 0, "NONE", "not compressed"))
            target.writeframes(samples)
        return output.getvalue()


class Config(Model):
    phones: list[Phone] = Field(default_factory=list)
    numbers: list[Number] = Field(default_factory=list)
    routes: list[Route] = Field(default_factory=list)
    groups: list[Group] = Field(default_factory=list)
    queues: list[Queue] = Field(default_factory=list)
    prompts: list[Prompt] = Field(default_factory=list)
    teams: list[Team] = Field(default_factory=list)
    calendars: list[Calendar] = Field(default_factory=list)
    contacts: list[Contact] = Field(default_factory=list)
    devices: list[Device] = Field(default_factory=list)
    provider: Provider = Field(default_factory=Provider)
    outbound: list[Outbound] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_references(self):
        def indexed(items, field):
            result = {getattr(item, field): item for item in items}
            if len(result) != len(items):
                raise ValueError("Kennungen und Rufnummern müssen eindeutig sein.")
            return result

        phones = indexed(self.phones, "number")
        numbers = indexed(self.numbers, "did")
        test_numbers = indexed(self.numbers, "test_number")
        indexed(self.phones, "mailbox")
        for number in sorted(phones.keys() | test_numbers.keys()):
            if number in RESERVED_DIAL_NUMBERS:
                raise ValueError(f"{number} ist reserviert.")
            if number in phones and number in test_numbers:
                raise ValueError(f"{number} ist bereits als Nebenstelle und Testwahl vergeben.")
        routes = indexed(self.routes, "id")
        groups = indexed(self.groups, "id")
        queues = indexed(self.queues, "id")
        prompts = indexed(self.prompts, "id")
        indexed(self.outbound, "id")
        teams = indexed(self.teams, "id")
        calendars = indexed(self.calendars, "id")
        indexed(self.contacts, "id")
        indexed(self.devices, "mac")
        indexed(self.devices, "token")

        def require(value, items, what):
            if value not in items:
                raise ValueError(f"{what} fehlt: {value}")

        def validate_members(members):
            if len(set(members)) != len(members):
                raise ValueError("Nebenstellen in einer Liste müssen eindeutig sein.")
            for member in members:
                require(member, phones, "Nebenstelle")

        for prompt in self.prompts:
            prompt.audio()
        aliases = set()
        for number in self.numbers:
            require(number.destination, routes, "Rufziel")
            for alias in did_aliases(number.did):
                if alias in aliases:
                    raise ValueError("Überschneidung bei eingehenden Rufnummern.")
                aliases.add(alias)
        for team in self.teams:
            validate_members(team.members)
        for device in self.devices:
            indexed(device.lines, "slot")
            validate_members([line.phone for line in device.lines])
        for item in self.groups + self.queues:
            validate_members(item.members)
            if len(set(item.teams)) != len(item.teams):
                raise ValueError("Teams in einer Rufgruppe oder Warteschlange müssen eindeutig sein.")
            for team in item.teams:
                require(team, teams, "Team")
            if not (item.teams or item.members):
                raise ValueError(f"{item.name} benötigt mindestens eine Nebenstelle oder ein Team.")
            require(item.fallback, routes, "Ausweichziel")
        for queue in self.queues:
            if queue.prompt:
                require(queue.prompt, prompts, "Warteschlangenansage")
            if queue.music:
                require(queue.music, prompts, "Wartemusik")
            if queue.ring_seconds > queue.wait_seconds:
                raise ValueError("Klingeldauer darf maximale Wartezeit nicht überschreiten.")
        outbound_keys = set()
        for rule in self.outbound:
            require(rule.did, numbers, "Absenderrufnummer")
            if not numbers[rule.did].telekom_register:
                raise ValueError("Absenderrufnummer muss für die Registrierung markiert sein.")
            validate_members(rule.phones)
            for phone in rule.phones:
                key = (phone, rule.prefix)
                if key in outbound_keys:
                    raise ValueError("Doppelter ausgehender Präfix für eine Nebenstelle.")
                outbound_keys.add(key)

        graph = {}
        for route in self.routes:
            targets = []
            if isinstance(route, (Dial, Mailbox)):
                require(route.phone, phones, "Nebenstelle")
            if isinstance(route, Dial) and route.fallback:
                targets = [route.fallback]
            if isinstance(route, (Play, Menu)):
                require(route.prompt, prompts, "Ansage")
            if isinstance(route, Play):
                targets = [route.next]
            if isinstance(route, Menu):
                targets = [*route.digits.values(), route.invalid, route.timeout]
            if isinstance(route, Schedule):
                targets = [route.open, route.closed]
                if route.calendar:
                    require(route.calendar, calendars, 'Feiertagskalender')
            if isinstance(route, ToGroup):
                require(route.target, groups, "Rufgruppe")
                targets = [groups[route.target].fallback]
            if isinstance(route, ToQueue):
                require(route.target, queues, "Warteschlange")
                targets = [queues[route.target].fallback]
            for target in targets:
                require(target, routes, "Rufziel")
            graph[route.id] = targets

        try:
            TopologicalSorter(graph).prepare()
        except CycleError as exc:
            raise ValueError("Zyklisches Rufrouting: " + " → ".join(exc.args[1])) from exc
        return self


def members_for(item, teams):
    return tuple(dict.fromkeys([*item.members, *(n for team in item.teams for n in teams[team].members)]))


def did_aliases(did):
    return did, did[1:], "00" + did[1:], "0" + did[3:]



def demo_config():
    return Config(
        phones=[Phone(number="10", name="Beispiel-Nebenstelle 10",
                      password=secrets.token_urlsafe(24),
                      pin=f"{secrets.randbelow(900000) + 100000}")],
        routes=[Dial(id="beispiel", name="Nebenstelle 10 klingeln", kind="dial", phone="10")],
        numbers=[Number(did="+493000000001", name="Beispielrufnummer", destination="beispiel",
                        test_number="8101")],
    )
