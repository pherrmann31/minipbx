# MiniPBX-API für Home Assistant und lokale Clients

Basisadresse `https://pbx.intern.example/api/integrations/home-assistant`. Ersetze den Beispielnamen durch den DNS-Namen der Anlage. Er muss zum Serverzertifikat passen. Für curl nutze die öffentliche lokale CA im PEM-Format.

Öffne in MiniPBX **Anlage → Home Assistant**. Dort gibt es einen **Leseschlüssel** und einen separaten **Anrufschlüssel**. Jeder Schlüssel ist einzeln widerrufbar und auf die bei der Einrichtung angegebene Quell-IPv4-Adresse begrenzt. Verwende den Header `Authorization: Bearer <Schlüssel>`. Home Assistant muss die Anlage aus seiner tatsächlichen Quell-IP über TCP 443 erreichen.

## Status lesen

| Methode und Pfad relativ zur Basisadresse | Antwort |
| --- | --- |
| `GET` direkt auf die Basisadresse | Bestehende Statusantwort mit Anruf- und Registrierungszählern sowie der Zuordnung `extensions` als Objekt von Nebenstelle zu Registrierungszustand. Die Antwort bestehender Integrationen bleibt kompatibel. |
| `GET /details` | `summary` mit der bisherigen Antwort, `active_channels`, `calls_processed_since_start` sowie je Nebenstelle Nummer, Anzeigename, Registrierungszustand und Zahl aktiver SIP-Kanäle. Je Warteschlange liefert `queues` Kennung, Namen und Anzahl wartender Anrufe. |

`available` bedeutet, dass Asterisk den SIP-Kontakt als erreichbar meldet. Bei `registered` ist ein SIP-Kontakt vorhanden und seine Erreichbarkeit nicht bestätigt. Bei `offline` fehlt der Kontakt. Aktive Kanäle können auch klingelnde oder wartende Verbindungen sein. Der Anrufzähler seit Start beginnt nach einem Asterisk-Neustart erneut. `null` bedeutet, dass der Detailwert derzeit fehlt. Die Antwort enthält keine SIP-Zugangsdaten, IP-Adressen der Geräte, übermittelten Anrufernummern oder Journal-Einträge.

```bash
url='https://pbx.intern.example/api/integrations/home-assistant'
read -rsp 'Leseschlüssel: ' token
printf '\n'
printf 'Authorization: Bearer %s\n' "$token" |
  curl -fsS --cacert ./minipbx-ca.pem -H @- "$url/details"
unset token
```

## Internen Anruf starten

Aktiviere **Interne Anrufe starten** mit der IP des API-Clients und einer fest ausgewählten Startnebenstelle. Der Anrufschlüssel darf diese Nebenstelle klingeln lassen. Nach dem Abheben wählt MiniPBX die gewünschte interne Zielnebenstelle. Beide Nebenstellen müssen eingerichtet, angemeldet und frei sein. Die API nimmt ausschließlich interne Nebenstellen als Ziele an.

```bash
url='https://pbx.intern.example/api/integrations/home-assistant'
read -rsp 'Anrufschlüssel: ' token
printf '\n'
printf 'Authorization: Bearer %s\n' "$token" |
  curl -sS --cacert ./minipbx-ca.pem -H @- \
    -H 'Content-Type: application/json' -H 'X-MiniPBX: 1' \
    --data '{"target":"21","request_id":"beispiel-anruf-0001"}' "$url/calls"
unset token
```

`target` ist die Zielnebenstelle als Zeichenfolge. `request_id` ist eine eindeutige Zeichenfolge aus 16–64 Buchstaben, Ziffern, Bindestrichen oder Unterstrichen. Nutze bei einer erneuten Übertragung derselben Anforderung dieselbe ID. MiniPBX startet die Anforderung innerhalb von 24 Stunden höchstens einmal. Nutze für einen neuen Anruf eine neue ID. Warte mindestens 30 Sekunden zwischen neuen Anrufstarts.

```json
{"request_id":"beispiel-anruf-0001","status":"submitted","duplicate":false}
```

HTTP `202` und `submitted` bedeuten, dass der Anrufstart an Asterisk übergeben wurde. Klingeln, Abheben und Verbindungsaufbau sind zu diesem Zeitpunkt nicht bestätigt. Bei `uncertain` konnte die Übergabe nicht sicher geprüft werden. Prüfe das Telefon vor einem neuen Versuch. `duplicate: true` kennzeichnet die wiederholte Übertragung derselben Anforderung.

| HTTP | Bedeutung |
| --- | --- |
| `401` | Falscher, widerrufener oder für diesen Zugriff ungeeigneter Schlüssel oder falsche Client-IP |
| `403` | Beim Anrufstart fehlt der Header `X-MiniPBX: 1` |
| `404` | Die API wurde ohne HTTPS angesprochen |
| `409` | Nebenstelle nicht verfügbar oder Anfragenummer für ein anderes Ziel verwendet |
| `422` | Ungültige Eingabe oder ungeeignetes Ziel |
| `429` | Zeitlimit zwischen neuen Anrufstarts |
| `503` | Anlage oder Asterisk-Status derzeit nicht verfügbar |

Für den ersten Praxistest wähle zwei freie interne Telefone. Das erste soll klingeln, und erst nach dessen Abheben soll das zweite klingeln. [Asterisk-Dokumentation zum Anrufstart](https://docs.asterisk.org/Operation/Asterisk-Command-Line-Interface/Creating-and-Manipulating-Channels-from-the-CLI/)
