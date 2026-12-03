# MiniPBX für Proxmox LXC

Native Telefonanlage für **einen unprivilegierten Debian-13-AMD64-Container** auf Proxmox VE. 2 CPU-Kerne, 4 GB RAM und 32 GB Festplatte sind eine Beispielkonfiguration. MiniPBX setzt Asterisk 22 LTS/PJSIP, FastAPI, React, SQLite, systemd und Nginx ein. Der Installer verwendet weder Docker noch LXC-Nesting und ändert die Proxmox-Containerkonfiguration nicht.

Die deutschsprachige Oberfläche hat eine eigenständige Gestaltung und einen gespeicherten Hell-/Dunkelmodus. Der eigene Code ist MIT-lizenziert. Es gibt keine Lizenzkosten oder lizenzbedingten Teilnehmerlimits. Die Kapazität hängt von Nummernplan, Geräten, Anschluss, Ressourcen und Sprachkanälen ab. Internetzugriff wird für den Installations- und Update-Build benötigt. Betrieb, Daten und Provisionierung sind lokal.

Alle IP-Adressen, Container-IDs und Speichernamen in den Befehlen sind Beispiele. Ersetze sie durch die Werte deiner Anlage. Verwende für ein Update den Quellcode eines veröffentlichten Releases.

## Installation mit dem Proxmox-Helper

Der Helper läuft als **root auf dem Proxmox-Knoten**. Er kopiert den Quellcode mit Proxmox-Bordmitteln nach Debian und startet dort den nativen Installer. Für diesen Weg brauchst du keinen SSH-Benutzer und kein Root-SSH im Container. Das Paket oder der Git-Checkout muss auf dem Proxmox-Knoten liegen. [Proxmox-Dokumentation](https://pve.proxmox.com/pve-docs/pve-admin-guide.pdf#page=21)

**Frisches Debian im vorhandenen Container 105**

~~~bash
bash proxmox-helper.sh install --id 105 --ip 192.168.50.135
~~~

Der Helper nutzt für Verwaltung und Telefone standardmäßig das Subnetz der angegebenen IP mit Präfix /24. Für ein abweichendes Verwaltungs- oder Telefonnetz gib die tatsächlichen CIDRs mit `--admin-networks` und `--phone-networks` an. Bei Bedarf startet der Helper den Container und prüft Debian-Version, Architektur und die erwartete IPv4-Adresse, bevor er installiert.

**Optional einen neuen Container anlegen**

~~~bash
bash proxmox-helper.sh install --create --id 106 --ip 192.168.50.135 \
  --bridge vmbr0 --gateway 192.168.50.1 --storage DATA --template-storage local
~~~

Prüfe Bridge und Gateway der bisherigen Anlage mit `pct config 105 | grep '^net0:'`. Bei einem getaggten VLAN ergänze `--vlan` mit der tatsächlichen VLAN-ID. Der Helper lädt bei Bedarf das Debian-13-AMD64-Template auf den angegebenen Template-Storage und legt einen unprivilegierten LXC mit 2 CPU-Kernen, 4096 MB RAM, 32 GB Festplatte und aktiviertem Autostart an. Verwende eine freie Container-ID. Wenn du dieselbe IP wiederverwendest, sichere den alten Container, deaktiviere dessen Autostart und fahre ihn vor der Neuinstallation herunter.

**Alternative für einen Container mit Debian 13 ohne MiniPBX**

Das Debian-LXC-Skript der Proxmox VE Community Scripts läuft in der Shell des Proxmox-Knotens. Lade es zuerst herunter und starte es auf demselben Knoten. Wähle im erweiterten Modus dieselbe freie Container-ID, IP und die oben genannten Ressourcen. Installiere MiniPBX danach im frisch angelegten Container mit `bash proxmox-helper.sh install --id 106 --ip 192.168.50.135`. [Debian-Helper auf GitHub](https://github.com/community-scripts/ProxmoxVE/blob/main/ct/debian.sh)

~~~bash
debian_script=$(mktemp /root/debian-lxc.XXXXXX) &&
curl -fsSL https://raw.githubusercontent.com/community-scripts/ProxmoxVE/main/ct/debian.sh -o "$debian_script" &&
bash "$debian_script"
~~~

**Erste Anmeldung**

Lies den einmaligen Einrichtungscode in der Proxmox-Shell aus. Verwende die tatsächlich gewählte Container-ID. Rufe MiniPBX unter [http://192.168.50.135](http://192.168.50.135) auf oder richte vor der ersten Anmeldung HTTPS ein (Abschnitt 2).

~~~bash
pct exec 105 -- cat /root/minipbx-setup-code.txt
~~~

**Vorhandene MiniPBX aktualisieren**

~~~bash
bash proxmox-helper.sh update --id 105 --ip 192.168.50.135
~~~

Das bestehende Update-Skript sichert die Anlage vor dem Wechsel der laufenden Version. Die Container-Netzwerkeinstellungen und die Webzugangsdaten gelten weiter.

### Updates in der Weboberfläche

Installiere Version `v0.1.1` einmal mit dem bisherigen Update-Skript, wenn deine Anlage den Menüpunkt **Anlage → Updates** noch nicht hat. Danach kannst du **Auf Updates prüfen** und bei einer neueren Version **Update installieren** wählen. MiniPBX prüft die veröffentlichte Versionsnummer und die SHA-256-Prüfsumme des Archivs. Der lokale Update-Dienst prüft vor dem Wechsel, ob Asterisk noch aktive Kanäle meldet. Das Installationsskript erstellt eine Sicherung und startet die Anlage neu.

Ein normaler Push auf `main` ändert die installierbare Version nicht. Für ein Release passe `VERSION` an, committe die Änderung und pushe den gleichnamigen Tag, zum Beispiel `v0.1.2`. GitHub Actions testet den Stand und veröffentlicht das Installationsarchiv. Die Telefonanlage fragt GitHub nur beim manuellen Prüfen und Installieren ab.

Bei einem fehlgeschlagenen Update zeigt `journalctl -u 'minipbx-update@*' -n 60 --no-pager` im Debian-Container die Details.

## 1. In Container 105 installieren

Lege das Archiv `MiniPBX-LXC.tar.gz` auf dem Proxmox-Knoten ab, zum Beispiel unter `/root/`. Auf dem **Proxmox-Knoten** ausführen:

~~~bash
pct push 105 /root/MiniPBX-LXC.tar.gz /root/MiniPBX-LXC.tar.gz
pct enter 105
~~~

Die folgenden Befehle laufen **in Container 105**:

~~~bash
cd /root
tar -xzf MiniPBX-LXC.tar.gz
cd MiniPBX-LXC
bash install.sh
~~~

`install.sh` installiert per APT die Abhängigkeiten, prüft die IPv4-Adresse, baut Asterisk 22.12.0 aus dem offiziellen per SHA-256 geprüften Quellpaket, baut die Weboberfläche und installiert die Dienste. Der Asterisk-Build mit zwei parallelen Jobs kann einige Minuten dauern. Der Asterisk-Quellbuild ist für Trixie vorgesehen, da Debian 13 zwar Sprachdateien, derzeit aber kein passendes reguläres Asterisk-Serverpaket anbietet. [Offizieller Asterisk-Quellbuild](https://docs.asterisk.org/Getting-Started/Installing-Asterisk/Installing-Asterisk-From-Source/Building-and-Installing-Asterisk/) · [Debian-Trixie-Sprachpaket](https://packages.debian.org/trixie/asterisk-prompt-de)

| Einstellung | Standard |
| --- | --- |
| Web | `http://192.168.50.135` über Nginx, verfügbar im freigegebenen Verwaltungsnetz |
| Verwaltung | `192.168.50.0/24` |
| Telefonnetz und Provisionierung | `192.168.50.0/24`. Die eigene Container-IP ist zusätzlich für interne SIP-Tests zugelassen. |
| Lokales SIP | IPv4, UDP 5060, PCMA/PCMU, RFC 4733 |
| RTP zur PBX | UDP 20000–20199. In UniFi zwischen den autorisierten Telefonnetzen und dem Container freigeben. |
| Interne API | `127.0.0.1:8080` |
| Installierte Anwendung | `/opt/minipbx/current` |
| Konfiguration und Daten | `/etc/minipbx/minipbx.env` und `/var/lib/minipbx` |

Wenn deine VLANs abweichen, gib die tatsächlichen Netze an. Mehrere CIDRs werden mit Kommas getrennt. Beispiel für ein separates Telefon-VLAN:

~~~bash
bash install.sh --ip 192.168.50.135 \
  --admin-networks 192.168.50.0/24 --phone-networks 192.168.30.0/24
~~~

Öffne **[http://192.168.50.135](http://192.168.50.135)** aus dem freigegebenen Netz. Beim ersten Öffnen legst du im Browser dein eigenes Webpasswort mit mindestens 14 Zeichen fest. Den einmaligen Einrichtungscode liest du als Root mit `cat /root/minipbx-setup-code.txt`. Eine bestehende Installation behält ihren Webzugang. Das Passwort kannst du unter **Anlage → Admin-Konto** ändern. MiniPBX startet auf einer frischen Datenbank mit einem einzigen lokalen Beispiel. Die Testwahl **8101** klingelt an Nebenstelle **10**. SIP-Passwort und Mailbox-PIN werden lokal erzeugt. Die Beispielrufnummer ist für Telekom deaktiviert. Ein Update behält die vorhandene Konfiguration bei.

Der Installer wartet nach dem Neuladen von Nginx auf die Antwort der MiniPBX. Falls ein früherer Installationslauf direkt nach dem Neuladen mit HTTP 404 abgebrochen ist, entpacke ein aktuelles Archiv und starte `bash install.sh` erneut. Ein bereits fertig installierter Asterisk-Build wird wiederverwendet.

Bei Installation und Update richtet MiniPBX die Startreihenfolge für Nginx ein. Beim Containerstart wartet Nginx bis zu 45 Sekunden auf die konfigurierte Container-IP aus `/etc/minipbx/minipbx.env`. Schlägt der Nginx-Start fehl, versucht systemd den Start nach fünf Sekunden erneut. Wenn der Container auch nach einem Neustart des Proxmox-Knotens selbst starten soll, aktiviere für ihn in Proxmox **Optionen → Beim Booten starten**.

Bei einem Startfehler:

~~~bash
systemctl status minipbx nginx --no-pager
journalctl -u minipbx -n 120 --no-pager
journalctl -b -u minipbx-network -u nginx --no-pager
nginx -t
~~~

## 2. HTTPS einschalten

HTTP ist für den ersten Zugriff im freigegebenen Verwaltungsnetz gedacht. Logins sendest du später über HTTPS. Mit einem lokalen DNS-Namen, der auf `192.168.50.135` zeigt, und einem zum Namen passenden Zertifikat deiner internen CA kannst du HTTPS ohne Cloud einschalten:

~~~bash
bash /opt/minipbx/configure-https.sh pbx.intern.example \
  /root/pbx-vollkette.pem /root/pbx.key
~~~

Ersetze den Beispielnamen und die beiden Dateipfade. Verwende ein unverschlüsseltes PEM für den privaten Dienstschlüssel, damit Nginx unbeaufsichtigt neu starten kann. Das Skript legt eine nur für Root lesbare Kopie an, prüft Zertifikat und Schlüssel, aktiviert TLS 1.2/1.3, schaltet HTTP auf HTTPS um und setzt die Basisadresse für Geräte-Links. Installiere das Vertrauenszertifikat deiner CA auf Verwaltungsrechnern und, wo die Firmware es unterstützt, auf den Telefonen.

Alternativ führt `minipbx-https-node.sh` auf dem Proxmox-Knoten durch die HTTPS-Einrichtung mit einer lokalen CA. Lege vorher den DNS-Eintrag an und rufe `bash minipbx-https-node.sh --help` für die verfügbaren Optionen auf.

## 3. Funktionen und Bedienung

| Bereich | Implementierter Funktionsumfang |
| --- | --- |
| SIP und Rufnummern | Ein Beispielkonto mit zufälligem Passwort. Nebenstellen und interne Testwahlen sind mit 2 bis 6 Ziffern ohne führende Null frei konfigurierbar. Beide nutzen denselben Nummernraum. 110, 112 und 8999 sind reserviert. Keine produktseitige Teilnehmerobergrenze per Lizenz oder Tarif. Pro SIP-Konto wird ein aktiver Kontakt unterstützt. |
| Grafisches Rufrouting | Verbindungen zwischen Rufzielen, Eingänge anhand Testwahl/öffentlicher Rufnummer, Bearbeitung der Ausgangsverbindungen sowie grafische und tabellarische Ansicht. Geprüfte Referenzen und automatische Erkennung von Schleifen. |
| Teams und Rufgruppen | Wiederverwendbare Teams. Nebenstellen und Teams als Ziele von Gruppen und Warteschlangen, mit aufgelöster Reihenfolge und ohne doppelte Mitglieder. Gruppen klingeln parallel oder sequenziell. |
| Warteschlangen | Vier Verteilstrategien, Wartezeit, optionales Wartelimit, Ausweichziel, Begrüßung und Wartemusik. Das Standardstück wird lokal erzeugt. Je Queue kann eine eigene WAV-Datei gewählt werden. |
| Sprachmenü und Ansagen | DTMF-Tasten 0–9, ungültige Taste, keine Eingabe sowie WAV-Wiedergabe und Folgeziel. |
| Zeiten und Feiertage | Wochenzeitfenster in Europe/Berlin. Pro Zeitregel ein Kalender mit exakten Daten `YYYY-MM-DD` und jährlich wiederkehrenden Tagen `MM-DD`. Feiertage wählen das Geschlossen-Ziel vor der Wochentagsprüfung. |
| Anrufbeantworter | Lokale Voicemail und Abruf der eigenen Mailbox über `*97` mit PIN. |
| Telefonbuch | Kontakte verwalten und durchsuchen. XML-Telefonbuch je Yealink-Gerät freischaltbar. |
| Home Assistant | Lokale HTTPS-Statusabfrage mit einem widerrufbaren Leseschlüssel und Freigabe für eine IPv4-Adresse. |
| Yealink-Provisionierung | MAC-spezifische CFG-Dateien mit einzeln zugeordneten SIP-Leitungen und Geräteschlüsseln. Zugriff aus freigegebenen Netzen mit HTTPS als Standard. |
| Monitoring | SIP-Kontakte, Registrierungen, aktive Asterisk-Kanäle und Warteschlangenstatus mit Fünf-Sekunden-Aktualisierung. Journal abgeschlossener Verbindungen. |
| Verwaltung | Lokaler Admin-Login, Konfigurationsentwurf mit Übernahme und Revisionskontrolle, Web- und System-Backup. |

Konfigurationen über **In Entwurf übernehmen** vorbereiten und dann **Änderungen übernehmen** wählen. Beim Löschen einer verwendeten Nebenstelle zeigt MiniPBX die betroffenen Rufziele, Teams, Rufgruppen, Warteschlangen, ausgehenden Regeln und Yealink-Geräte an. Jeder Hinweis öffnet den passenden Eintrag. Entferne oder ersetze dort die Nebenstelle, bevor du sie löschst. Rufziel-Kennungen werden beim Speichern kleingeschrieben. Wenn du eine Kennung umbenennst, werden die Verknüpfungen in der Oberfläche mitgeführt. Beim Umnummerieren bleiben Verknüpfungen und Mailbox erhalten. Passe am SIP-Gerät den Benutzer- und Registrierungsnamen an. Änderungen an Rufverläufen möglichst in einem inaktiven Zeitfenster übernehmen. Für WAV-Uploads PCM16, Mono, 8 kHz, maximal zwei Minuten verwenden:

~~~bash
ffmpeg -i ansage.mp3 -map_metadata -1 -fflags +bitexact -flags:a +bitexact \
  -ac 1 -ar 8000 -c:a pcm_s16le ansage.wav
~~~

Als Wochentagsende ist `24:00` erlaubt. Ein Fenster über Mitternacht wird als zwei Fenster am jeweiligen Wochentag angelegt. Bewegliche Feiertage als konkrete Daten pflegen. Kalenderimport, grafisches Verschieben der Karten, dynamische Queue-Agentenanmeldung, E-Mail-Voicemail, Browsertelefonie, SIP-TLS/SRTP und Geräteverwaltung per Cloud sind in diesem Stand nicht enthalten.

## 4. Yealink-Konfiguration

**Manuell:** Benutzername und Registrierungsname entsprechen der Nebenstelle, zum Beispiel `10`. Das SIP-Passwort steht im jeweiligen Nebenstellen-Editor. Server `192.168.50.135`, Port `5060`, UDP. Bevorzugter Codec PCMA (G.711 A-law), DTMF RTP Event. Bei SIP-DECT registriert die IP-Basis das SIP-Konto. Die Mobilteile per DECT mit der Basis koppeln und die Leitungen an der Basis den gewünschten Mobilteilen zuweisen. [Yealink-Registrierung für W70B und verwandte Geräte](https://support.yealink.com/docs/w71p-w70b-w71h/account-registration/8452123072284d3eae2af319086664c6)

**Automatisch:** Unter **Yealink-Geräte** die MAC-Adresse und die SIP-Konten je Leitungsnummer eintragen. Die Karte für den Bereitstellungslink öffnet sich beim Speichern des Geräts in den Entwurf. Nach **Änderungen übernehmen** kannst du die Server-URL kopieren, sofern HTTPS oder die lokale HTTP-Bereitstellung eingerichtet ist. Trage die URL inklusive abschließendem Schrägstrich unter **Settings → Auto Provision → Server URL** ein und starte **Auto Provision Now**. Die URL enthält einen Geräteschlüssel. Nach einer Schlüsselrotation und Übernahme trägst du die neue URL am Gerät ein. Die Firmware muss MAC-CFGs und die gewählten Leitungsnummern unterstützen. Die Zuordnung zu den einzelnen DECT-Mobilteilen stellst du bei Bedarf an der Basis ein. Entfernte Konten können im Gerät zurückbleiben und müssen dort gelöscht werden. [Yealink-Auto-Provisionierung](https://support.yealink.com/docs/w70b/set-up-a-provisioning-server/8de3f904cb994abba32988c850a8d5b8) · [Yealink Remote Phone Book](https://support.yealink.com/docs/w70b/remote-phone-book/5e9db9ed764a484bacf047b5e80ef3d3)

Für den Dauerbetrieb richte HTTPS wie oben beschrieben ein. Auf einer HTTP-Installation kannst du die Bereitstellung für einen Test im vertrauenswürdigen Telefonnetz als Root in Debian mit den folgenden Befehlen vorübergehend aktivieren. Dabei werden die SIP-Zugangsdaten unverschlüsselt zum Gerät übertragen. Mit `PBX_PROVISION_HTTP=0` und einem weiteren Dienstneustart schaltest du den HTTP-Abruf wieder ab.

~~~bash
sed -i 's/^PBX_PROVISION_HTTP=.*/PBX_PROVISION_HTTP=1/' /etc/minipbx/minipbx.env
systemctl restart minipbx
~~~

Für einen isolierten Ersttest ohne CA ist auf ausdrücklichen Wunsch `bash install.sh --allow-http-provisioning` möglich. Das überträgt SIP-Passwörter unverschlüsselt im Telefonnetz. Das HTTPS-Skript deaktiviert diese Option automatisch. Admin- und Provisionierungsnetze können getrennt sein. UniFi-Firewall und Routing bleiben vor Ort zu prüfen.

### DECT-Mobilteile automatisch zuordnen

1. Melde die Mobilteile an der W70B an. Ihre tatsächliche Mobilteilnummer findest du in der Weboberfläche der Basis unter **Status → Handset & VoIP**.
2. Öffne in MiniPBX unter **Yealink-Geräte** den Eintrag mit der MAC-Adresse der Basis. Lege unter **SIP-Konten nach Leitung** die gewünschten Leitungen und Nebenstellen fest.
3. Klicke unter **DECT-Mobilteile** auf **Mobilteil zuordnen**. Gib die Mobilteilnummer der Basis an und wähle seine SIP-Leitung. Dieselbe Leitung kann mehreren Mobilteilen zugewiesen werden. Für jeden Eintrag setzt MiniPBX die eingehende und die ausgehende Leitung sowie die ausgehende Standardleitung.
   Im Feld **Mobilteilname** kannst du zusätzlich den Namen für das Display angeben, etwa `Telefon OG`. Ist das Feld leer, sendet MiniPBX keine Namensvorgabe an die Basis.
4. Übernimm den Entwurf und klicke **Änderungen übernehmen**. Starte an der Basis **Auto Provision Now**. Prüfe danach die **Nummernzuordnung** und teste intern einen Anruf zur zugeordneten Nebenstelle.

Die Anmeldung per DECT erfolgt weiterhin an der Basis. Bestehende Geräte ohne DECT-Einträge bekommen beim Update keine neuen Mobilteilvorgaben. Beim Entfernen eines Eintrags endet die Verwaltung dieses Mobilteils durch MiniPBX. Entferne eine alte Zuweisung bei Bedarf auch an der Basis. [Yealink-Parameter für W70B](https://support.yealink.com/docs/w79p-w70b-w59r/number-assignment/d899076b23bf470d8fb3a35f91b6118d)

### Gemeinsames Yealink-Telefonbuch

1. Pflege die Kontakte unter **Telefonbuch** und klicke **Änderungen übernehmen**.
2. Aktiviere unter **Yealink-Geräte** beim jeweiligen Telefon oder bei der DECT-Basis **Telefonbuch im Gerät bereitstellen** und übernimm die Änderung.
3. Starte am Gerät einmal **Auto Provision Now**. Alternativ kannst du die **Ferntelefonbuch-URL** aus der Gerätekarte in einen freien Ferntelefonbuch-Eintrag des Geräts übernehmen. Die URL enthält den Geräteschlüssel, der auch zur Bereitstellung dient.
4. Öffne am Gerät das Ferntelefonbuch **MiniPBX**. Es lädt die aktive Kontaktliste beim Abruf. Die automatische Bereitstellung konfiguriert auf unterstützter Firmware die Aktualisierung beim Öffnen und stündlich. Kontakte im lokalen Gerätespeicher bleiben auf dem jeweiligen Gerät.

### Home Assistant

Die [API-Dokumentation](docs/api.md) enthält den erweiterten Live-Status und den separat freischaltbaren internen Anrufstart. Sie beschreibt auch die Verwendung aus Home Assistant und anderen lokalen Clients.

1. Öffne MiniPBX per HTTPS und wähle **Anlage → Home Assistant**. Gib die IPv4-Adresse ein, mit der Home Assistant die Anlage erreicht, und erstelle einen Zugriffsschlüssel. Der Schlüssel wird einmal angezeigt. Erneuern oder Widerrufen macht den bisherigen Schlüssel ungültig.
2. Kopiere `integrations/home-assistant/minipbx_ha_read.py` und das öffentliche Stammzertifikat deiner MiniPBX-CA als `minipbx-ca.cer` in den Konfigurationsordner von Home Assistant. Speichere den Schlüssel als reinen Text in `minipbx-ha.token` im selben Ordner.
3. Ergänze `configuration.yaml` um den Eintrag aus `integrations/home-assistant/minipbx-ha.yaml`. Wenn `command_line` schon vorhanden ist, füge nur den Sensor zur vorhandenen Liste hinzu. Passe bei Bedarf den HTTPS-Namen an die in MiniPBX angezeigte Status-URL an. Prüfe die Konfiguration, starte Home Assistant neu und öffne unter **Entwicklerwerkzeuge → Zustände** den Sensor **MiniPBX Status**.

Der Sensor zeigt aktive Gespräche und liefert als Attribute wartende Anrufe, den Status interner Nebenstellen sowie die Anzahl der Registrierungen bei der Telekom. Der Dateiclient prüft den HTTPS-Namen gegen die lokale CA. Zwischen getrennten Netzen braucht Home Assistant Erreichbarkeit zur MiniPBX auf TCP 443. Bei einem Fehler zeigt der Sensor das Attribut `error` mit einem Hinweis an. Wenn die CA bereits im System von Home Assistant vertraut wird, lässt sich dieselbe Status-URL auch mit einem REST-Sensor und dem Header `Authorization: Bearer …` abfragen. [Home Assistant Command Line](https://www.home-assistant.io/integrations/command_line/) · [Home Assistant RESTful Sensor](https://www.home-assistant.io/integrations/sensor.rest/)

## 5. Telekom MagentaZuhause

Das Profil verwendet `tel.t-online.de`. Wenn die FRITZ!Box ihre Standardanmeldung mit `anonymous@t-online.de` verwendet, wähle zunächst **Telekom-Standardanmeldung (anonymous@t-online.de, ohne Passwort)**. MiniPBX kann dann auf eine Digest-Anforderung mit dieser Adresse und leerem Passwort antworten. Alternativ unterstützt MiniPBX **E-Mail und Passwort (Digest)**. Das Passwort kann Sonderzeichen enthalten und erscheint in der erzeugten Asterisk-Konfiguration nur als SIP-Digest. Der alte Modus **Anschlussbezogen ohne Digest-Zugangsdaten** bleibt verfügbar und beantwortet keine Digest-Anforderung. Pro Rufnummer muss die Registrierung freigegeben werden. Telekom nennt internationale SIP-IDs, SRV-basierte Anmeldung und derzeit bis zu fünf SIP-Clients. Die zehn oder mehr konfigurierbaren Einträge der PBX sagen daher nichts über die Anzahl gleichzeitiger Telekom-Registrierungen oder Gespräche aus. [Telekom-SIP-Parameter](https://www.telekom.de/hilfe/internet-telefonie/telefonie/voice-over-ip-sip-client) · [Telekom zur SRV-Anmeldung](https://www.telekom.de/hilfe/werksreset-speedport/werksreset-faq/einrichtung-sip-client)

1. Erst die lokalen Tests aus Abschnitt 7 durchführen. Die FRITZ!Box als Rückfallweg erhalten.
2. Einen Beispielrufnummerneintrag durch **eine eigene Testrufnummer im Format +49…** ersetzen, einem einfachen Rufziel zuordnen und für Telekom markieren. Die übrigen Einträge vorerst deaktiviert lassen.
3. Das Anschlussprofil mit den für deinen Anschluss gültigen Einstellungen aktivieren. Provider-IP-Netze für den optionalen eingehenden Identify-Fallback erst nach verifizierter Herkunft eintragen. Die Zuordnung setzt zunächst auf PJSIP-Registrierung mit `line=yes`.
4. Übernehmen. Unter **Telekom** die Registrierung prüfen. Eingehende Rufnummernzuordnung, Anruferkennung, DTMF und Audio in beiden Richtungen testen. Für ausgehende Gespräche eine enge Präfixregel mit genau der gewünschten Nebenstelle und Absenderrufnummer anlegen.
5. Wiederanmeldung nach Neustart und NAT testen. Statische NAT-Parameter stehen in `/etc/minipbx/minipbx.env`. SIP-ALG und Firewall anhand des tatsächlichen Anschlussverhaltens prüfen. Öffne keine pauschalen WAN-Weiterleitungen.

Für die direkte Wahl deutscher Rufnummern kannst du unter **Ausgehende Regeln** das Zielpräfix `0` für die nationale Schreibweise (z. B. `0171…`) und bei Bedarf eine zweite Regel mit `+49` für die internationale Schreibweise (z. B. `+49171…`) anlegen. Setze in jeder Regel die gewünschte Absenderrufnummer und die erlaubten Nebenstellen. MiniPBX verlangt keine zusätzliche Amtsnull. Eine bestehende spezifische Regel wie `030` greift für diesen Bereich vor der allgemeinen Regel. Ortsnummern ohne Vorwahl und Ziele mit `00` werden von diesen Regeln nicht erfasst. [Asterisk-Musterregeln](https://docs.asterisk.org/Configuration/Dialplan/Pattern-Matching/)

Das Profil wurde gegen keinen echten Telekom-Anschluss aktiviert oder getestet. **MiniPBX bietet keine Notruffunktion und blockiert 110 und 112.** Für Notrufe einen unabhängigen, funktionierenden Anschluss vorhalten.

**Eingehende Anrufe fallen nach Leerlauf aus:** Prüfe zuerst, ob eine alte MiniPBX oder ein anderer SIP-Client dieselbe Rufnummer parallel registriert. Während der Fehlersuche soll nur die gewünschte Anlage diese Nummer registrieren. Teste einen eingehenden Ruf nach der üblichen Ausfallzeit, bevor du ausgehend wählst oder den Dienst neu startest. Prüfe während des Ausfalls unter **Telekom** die SIP-Registrierung und unter **Übersicht** den Nebenstellenstatus. Eine aktive SIP-Registrierung allein belegt noch nicht, dass eingehende Pakete durch das NAT zum Container gelangen. Bei temporären Registrierungsfehlern versucht Asterisk die Anmeldung alle 90 Sekunden und gibt bei fortlaufenden Fehlern nach rund einem Tag auf. [Asterisk-Registrierungsoptionen](https://docs.asterisk.org/Asterisk_22_Documentation/API_Documentation/Module_Configuration/res_pjsip_outbound_registration/)

**Telekom-SIP über TCP mit Keepalive testen:** Wenn erneutes Registrieren die Erreichbarkeit nur vorübergehend wiederherstellt, kannst du in `/etc/minipbx/minipbx.env` die Zeile `PBX_TELEKOM_TRANSPORT=tcp` setzen. Starte MiniPBX in einem Zeitraum ohne Gespräche mit `systemctl restart minipbx` neu. Der zusätzliche TCP-Transport gilt für die Telekom-Signalisierung. PJSIP sendet auf aktiven TCP-Verbindungen SIP-Keepalives im Abstand von 25 Sekunden und aktiviert TCP-Keepalive. Die lokalen SIP-Telefone bleiben auf UDP. Prüfe die Registrierung, einen ausgehenden Anruf und nach ausreichend Leerlauf einen eingehenden Anruf ohne vorherigen ausgehenden Test. Mit `PBX_TELEKOM_TRANSPORT=udp` und einem weiteren Dienstneustart stellst du den bisherigen Transport wieder ein. Die TCP-Variante ist am Anschluss zu prüfen. [Asterisk-Transportoptionen](https://docs.asterisk.org/Asterisk_22_Documentation/API_Documentation/Module_Configuration/res_pjsip/) · [Telekom-SIP-Spezifikation](https://www.telekom.de/hilfe/downloads/1tr114.pdf#page=53)

## 6. Update, Backup und Wiederherstellung

Updates aus dem neu entpackten Projektordner:

~~~bash
bash update.sh
~~~

Das Skript baut die neue Anwendung vor der Umschaltung. Anschließend stoppt es die Telefonie kurz, schreibt eine Sicherung nach `/var/backups/minipbx/` und schaltet Anwendung und Asterisk-Version um. Schlägt die Bereitschaftsprüfung fehl, aktiviert es die bisherigen Programme. Netz- und HTTPS-Einstellungen liegen getrennt. Für Datenwiederherstellung kann das erzeugte Archiv verwendet werden.

~~~bash
bash /opt/minipbx/backup.sh create
bash /opt/minipbx/backup.sh restore /var/backups/minipbx/DATEI.tar.gz --yes
~~~

Das native Backup enthält SQLite, Admin-Hash, Zugangsdaten, Ansagen, Mailbox-Aufnahmen, Asterisk-Datenbank und Anrufjournal. Telefonie pausiert dafür kurz. Bei der Wiederherstellung werden Websitzungen beendet und die Telekom-Anbindung deaktiviert. Der vorherige Datenstand bleibt als Verzeichnis unter `/var/lib` erhalten. Die Skripte ersetzen keine vorhandene Archivdatei.

Der **JSON-Export in der Weboberfläche** enthält Einstellungen, Geräte-Links und Ansagen. Er eignet sich für Konfigurationsübernahme ohne Anrufjournal, Mailbox-Nachrichten und Admin-Konto. Beide Exportarten enthalten vertrauliche Daten. Kopiere sie verschlüsselt aus dem LXC. Sichere `/etc/minipbx` und Zertifikate separat oder nimm zusätzlich ein vollständiges Proxmox-Backup des Containers auf. Die Aufbewahrung des Asterisk-Journals und alter Releaseordner liegt beim Betreiber.

## 7. Abnahme

In Container 105 nach erfolgreicher Installation einen echten lokalen SIP/RTP-Test starten. Mindestens eine konfigurierte Nebenstelle muss unbenutzt sein. Telekom muss deaktiviert sein.

~~~bash
cd /opt/minipbx/current
sudo -u minipbx env \
  PBX_DATA=/var/lib/minipbx PBX_SIP_BIND=192.168.50.135 \
  PBX_PHONE_NETWORKS=192.168.50.135/32 \
  PBX_ASTERISK_BIN=/opt/minipbx/asterisk/current/sbin/asterisk \
  LD_LIBRARY_PATH=/opt/minipbx/asterisk/current/lib \
  ./venv/bin/python -m tests.pbx_smoke
~~~

In minimalen LXC-Images kann `sudo` fehlen. Verwende dann als Root an seiner Stelle `runuser -u minipbx --`. Der Test registriert sich per SIP-Digest, wählt das Echoziel `8999`, prüft RTP, meldet sich wieder ab und sucht den Datensatz im Journal.

| Test mit Telefonen | Erwartung |
| --- | --- |
| Eine zweite Nebenstelle anlegen, beide registrieren und gegenseitig anrufen | Anruf und Ton in beide Richtungen. Kontakte erscheinen im Monitoring. |
| Ausweichziel zur Mailbox konfigurieren, Testwahl `8101` unbeantwortet lassen und `*97` an 10 wählen | Voicemail aufzeichnen und nach PIN-Eingabe abhören. |
| Eine Gruppe und Warteschlange anlegen und als Rufziel einer Testwahl ausprobieren | Gruppe klingelt, Queue verteilt. Wartemusik und gegebenenfalls Ausweichziel hören. |
| Eine Testwahl im Grafikeditor einem IVR oder einer Zeitregel zuordnen | Tasten und Zeitüberschreitung erreichen ihre Ziele. Ein Feiertag mit Tagesdatum wählt unabhängig vom Wochenzeitfenster das Geschlossen-Ziel. |
| Ein Yealink-Gerät mit HTTPS-Link bereitstellen | Gerät lädt die zum MAC passende Konfiguration, Konten melden sich an und das freigegebene Telefonbuch öffnet sich. |

**Hier bestanden:** 42 Python-Tests, sechs Frontend-Tests, React-Produktionsbuild und Browser-Test unter anderem für Telefonbuch, DECT-Zuordnung und Home-Assistant-Einstellungen. Die Bash-Skripte wurden mit ShellCheck geprüft. **Vor Ort offen:** Installation und Web-Update im Ziel-LXC, Übernahme durch die Yealink-Basis, Abruf durch Home Assistant, Anrufstart mit echten SIP-Telefonen sowie der Betrieb am Telekom-Anschluss.

Für Entwickler:

~~~bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-test.txt
python -m unittest discover -s tests -v
npm --prefix frontend ci
npm --prefix frontend test
npm --prefix frontend run build
shellcheck -x -S warning install.sh update.sh backup.sh configure-https.sh scripts/*.sh
~~~

Optional mit installiertem Chromium/Chrome: `npm --prefix frontend install --no-save playwright-core` und dann `PBX_TEST_CHROME=/pfad/zu/chromium PBX_PYTHON="$PWD/.venv/bin/python" node tests/browser_smoke.cjs`. Die Browser-Test-API verwendet einen Asterisk-Testersatz und eine temporäre SQLite-Datenbank.
