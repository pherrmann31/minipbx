import re
from collections import Counter

from .asterisk import did_key

CHANNEL = re.compile(r"^PJSIP/([0-9]+)-[0-9a-f]+!")
QUEUE = re.compile(r"^\s*q-([a-z0-9-]+)\s+has\s+(\d+)\s+calls?\b", re.M)


def channels_by_extension(output):
    return Counter(match[1] for row in output.splitlines() if (match := CHANNEL.match(row)))


def snapshot(config, status):
    calls = re.search(r"^\s*(\d+)\s+active calls?\s*$", status["calls"], re.M)
    if calls is None:
        raise ValueError("Asterisk liefert keinen Anrufzähler.")
    contacts = set(re.findall(r"^\s*Contact:\s+([0-9]+)/", status["contacts"], re.M))
    available = set(re.findall(r"^\s*Contact:\s+([0-9]+)/\S+\s+\S+\s+Avail\b", status["contacts"], re.M))
    registered = set(re.findall(r"^\s*(tk-[0-9]+-reg)/\S+\s+\S+\s+Registered\b",
                                status["registrations"], re.M))
    expected = {did_key(number.did) + "-reg" for number in config.numbers
                if number.telekom_register and config.provider.enabled}
    extensions = {phone.number: ("available" if phone.number in available else
                                 "registered" if phone.number in contacts else "offline")
                  for phone in config.phones}
    return {
        "online": True,
        "active_calls": int(calls[1]),
        "waiting_calls": sum(int(count) for _, count in QUEUE.findall(status["queues"])),
        "extensions_registered": sum(value != "offline" for value in extensions.values()),
        "extensions_total": len(extensions),
        "extensions": extensions,
        "telekom_registered": len(registered & expected),
        "telekom_total": len(expected),
    }


def detailed_snapshot(config, status):
    summary = snapshot(config, status)
    channels = channels_by_extension(status["channels"])
    queues = dict(QUEUE.findall(status["queues"]))
    totals = re.search(r"^\s*(\d+)\s+active channels?\s*$", status["calls"], re.M)
    processed = re.search(r"^\s*(\d+)\s+calls? processed\s*$", status["calls"], re.M)
    return {
        "summary": summary,
        "active_channels": int(totals[1]) if totals else None,
        "calls_processed_since_start": int(processed[1]) if processed else None,
        "extensions": [{"number": phone.number, "name": phone.name,
                        "registration": summary["extensions"][phone.number],
                        "active_channels": channels[phone.number]} for phone in config.phones],
        "queues": [{"id": queue.id, "name": queue.name,
                    "waiting_calls": int(queues[queue.id]) if queue.id in queues else None}
                   for queue in config.queues],
    }
