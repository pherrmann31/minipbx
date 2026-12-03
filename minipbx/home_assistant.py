import re

from .asterisk import did_key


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
        "waiting_calls": sum(int(count) for count in re.findall(
            r"^\s*q-\S+\s+has\s+(\d+)\s+calls?\b", status["queues"], re.M)),
        "extensions_registered": sum(value != "offline" for value in extensions.values()),
        "extensions_total": len(extensions),
        "extensions": extensions,
        "telekom_registered": len(registered & expected),
        "telekom_total": len(expected),
    }
