# MiniPBX auf Proxmox installieren

Diese Anleitung führt vom Download bis zum ersten internen Testanruf. Du brauchst einen Proxmox-Knoten mit einem AMD64-Prozessor, Internetzugriff für den Download und eine für MiniPBX vorgesehene IPv4-Adresse. Der mitgelieferte Helper kann Debian 13 und MiniPBX in einem Durchgang installieren.

## 1. Proxmox-Shell öffnen und Werte festlegen

Öffne in der Proxmox-Weboberfläche links **deinen Knoten → Shell**. Die folgenden Befehle laufen als `root` auf dem **Proxmox-Knoten**. Das erkennst du daran, dass `pct list` die Container des Knotens anzeigt.

```bash
pct list
pvesm status
ip -br addr
```

Lege die Werte für deine Anlage fest. **Ersetze die Beispiele in diesem Block, bevor du ihn ausführst.** Bei einem neuen Container müssen die ID und die IP frei sein. Reserviere die IP im DHCP-Server oder wähle sie außerhalb seines Vergabebereichs. Bei einem vorhandenen Container verwende dessen ID und bereits aktive IP.

```bash
ct=105
pbx_ip=192.168.50.135
gateway=192.168.50.1
bridge=vmbr0
disk_storage=local-lvm
template_storage=local
admin_netz=192.168.50.0/24
telefon_netz=192.168.50.0/24
```

Der Storage `disk_storage` muss Container-Datenträger aufnehmen können. `template_storage` muss Container-Templates aufnehmen können und darf ein anderer Storage sein. `admin_netz` ist das Netz deines Verwaltungs-PCs. `telefon_netz` ist das Netz deiner SIP-Telefone und DECT-Basen. Für die Beispiele ist die Netzmaske `/24`. Gib beim Helper bei Bedarf `--prefix` mit der tatsächlichen Netzmaske an. Lass dieselbe Shell geöffnet, damit die Variablen für die folgenden Befehle verfügbar bleiben.

## 2. MiniPBX auf den Proxmox-Knoten herunterladen

Dieser Block lädt das veröffentlichte Installationsarchiv von **v0.1.2** herunter, prüft die SHA-256-Prüfsumme und wechselt in den entpackten Ordner.

```bash
arbeitsordner=$(mktemp -d /root/minipbx-download.XXXXXX) &&
paket="$arbeitsordner/MiniPBX-LXC.tar.gz" &&
curl -fL 'https://github.com/pherrmann31/minipbx/releases/download/v0.1.2/MiniPBX-LXC.tar.gz' -o "$paket" &&
printf '%s  %s\n' '743d836b2b52cce1fa81aafd2c922610ea61c6a0beb74b234dfaa1d4f6e700bd' "$paket" | sha256sum -c - &&
tar -xzf "$paket" -C "$arbeitsordner" &&
cd "$arbeitsordner/MiniPBX-LXC"
```

Fahre fort, wenn die Prüfsumme mit `OK` bestätigt wurde. Das Archiv heißt unter **Assets** `MiniPBX-LXC.tar.gz`. Für eine andere Version verwende deren Download und zugehörige Prüfsumme. [MiniPBX-Releases](https://github.com/pherrmann31/minipbx/releases)

## 3. Debian und MiniPBX installieren

Führe **einen** der folgenden Wege aus. Bleibe dabei in der Proxmox-Shell und im gerade entpackten Ordner.

### A. Neuer Container mit dem MiniPBX-Helper

Dieser Befehl lädt bei Bedarf das Debian-13-Template, erstellt einen unprivilegierten Container und installiert MiniPBX. Der Helper setzt 2 CPU-Kerne, 4 GB RAM, 32 GB Festplatte und Autostart.

```bash
bash proxmox-helper.sh install --create --id "$ct" --ip "$pbx_ip" \
  --gateway "$gateway" --bridge "$bridge" \
  --storage "$disk_storage" --template-storage "$template_storage" \
  --admin-networks "$admin_netz" --phone-networks "$telefon_netz"
```

Bei einer getaggten Verbindung ergänze `--vlan` mit deiner VLAN-ID. Der Helper startet den Container, prüft Debian-Version und IP und führt `install.sh` darin aus.

### B. Debian-13-Container ist schon vorhanden

Prüfe zuerst den Container und seine IP. Ist er gestoppt, kannst du ihn mit `pct start "$ct"` starten.

```bash
pct config "$ct"
pct exec "$ct" -- cat /etc/os-release
pct exec "$ct" -- ip -br -4 addr show
```

Installiere MiniPBX in diesem Container:

```bash
bash proxmox-helper.sh install --id "$ct" --ip "$pbx_ip" \
  --admin-networks "$admin_netz" --phone-networks "$telefon_netz"
```

### C. Debian zuerst mit dem Community-Helper anlegen

Wenn du Debian lieber über den Einrichtungsdialog der Proxmox VE Community Scripts anlegst, lade und starte dessen Debian-Helper auf dem Proxmox-Knoten. [Debian-Helper der Proxmox VE Community Scripts](https://github.com/community-scripts/ProxmoxVE/blob/main/ct/debian.sh)

```bash
debian_helper=$(mktemp /root/debian-lxc.XXXXXX) &&
curl -fL 'https://raw.githubusercontent.com/community-scripts/ProxmoxVE/main/ct/debian.sh' -o "$debian_helper" &&
bash "$debian_helper"
```

Wähle im erweiterten Dialog **Debian 13, unprivilegiert, 2 CPU-Kerne, 4096 MB RAM und 32 GB Festplatte** sowie deine freie Container-ID und eine feste oder reservierte IPv4-Adresse. Verwende anschließend **Weg B** mit der tatsächlich gewählten ID und IP. Der Community-Helper erstellt nur Debian. Der Befehl in Weg B installiert MiniPBX.

### Direkt im Container installieren

Falls du den MiniPBX-Helper nicht nutzen kannst, öffne **in Proxmox den Container → Konsole** und melde dich dort als `root` an. Prüfe mit `ip -br -4 addr show` die Container-IP. Setze dort die Werte erneut, weil diese Konsole eine eigene Shell hat, und führe den Downloadblock aus Schritt 2 auch dort aus. Für einen frischen Debian-Container kannst du curl vorher so installieren:

```bash
apt-get update && apt-get install -y curl ca-certificates
pbx_ip=192.168.50.135
admin_netz=192.168.50.0/24
telefon_netz=192.168.50.0/24
```

Führe **nach dem Downloadblock** im entpackten Ordner diesen Befehl aus:

```bash
bash install.sh --ip "$pbx_ip" \
  --admin-networks "$admin_netz" --phone-networks "$telefon_netz"
```

## 4. Weboberfläche öffnen und Telefonie testen

Der erste Asterisk-Build kann mehrere Minuten dauern. Prüfe nach erfolgreicher Installation den Webzugriff und rufe den Einrichtungscode auf dem **Proxmox-Knoten** ab:

```bash
curl -fsS "http://$pbx_ip/api/health"
pct exec "$ct" -- cat /root/minipbx-setup-code.txt
```

Der erste Befehl gibt bei Zugriff aus dem freigegebenen Verwaltungsnetz `{"ok":true}` aus. Ist der Proxmox-Knoten außerhalb dieses Netzes, prüfe die Webadresse vom Verwaltungs-PC aus. In der **Container-Konsole** kannst du den Code auch direkt mit `cat /root/minipbx-setup-code.txt` lesen.

1. Öffne am Verwaltungs-PC die IPv4-Adresse unter HTTP, zum Beispiel `http://192.168.50.135`.
2. Gib den einmaligen Einrichtungscode ein und vergib dein Web-Admin-Passwort mit mindestens 14 Zeichen.
3. Öffne **Nebenstellen → 10 → Bearbeiten** und lies das SIP-Passwort des Beispiels ab. Registriere ein Telefon mit der Container-IP als SIP-Server, Port `5060`, UDP, Benutzer und Registrierungsname `10`.
4. Lege eine zweite Nebenstelle an, melde ein zweites Telefon an und rufe von dort die `10` an. Die interne Testwahl `8101` führt ebenfalls zur Beispielnebenstelle. Richte anschließend die öffentliche Telefonie für deinen Anschluss ein. [Telekom-Konfiguration und weitere Schritte](../README.md#5-telekom-magentazuhause)

## 5. HTTPS und Updates

Für Yealink-Autoprovisionierung und die Home-Assistant-API richte HTTPS ein. Lege im lokalen DNS zuerst einen A-Eintrag für den gewünschten Namen an, der auf die Container-IP zeigt. Verwende einen Namen, den auch die Telefone und Home Assistant auflösen können. Auf dem **Proxmox-Knoten**, im entpackten Ordner:

```bash
pbx_name=pbx.intern.example
bash minipbx-https-node.sh "$ct" "$pbx_name" --ip "$pbx_ip"
```

Verwende deinen tatsächlichen DNS-Namen. Der Helper legt bei Bedarf eine lokale CA an und installiert das Serverzertifikat. Importiere das öffentliche Stammzertifikat `/root/minipbx-ca/minipbx-ca.cer` vom Proxmox-Knoten auf den Geräten, die MiniPBX per HTTPS abrufen. Das CA-Passwort und der private CA-Schlüssel bleiben auf dem Knoten. [HTTPS mit einem vorhandenen Zertifikat einrichten](../README.md#2-https-einschalten)

Für installierte Anlagen ab **v0.1.1** findest du neue Releases unter **Anlage → Updates**. Für ein manuelles Update lade das neuere Release auf den Proxmox-Knoten herunter, wechsle in seinen entpackten Ordner und führe dort aus:

```bash
bash proxmox-helper.sh update --id "$ct" --ip "$pbx_ip"
```

Das Update erstellt vor der Umschaltung eine Sicherung und startet MiniPBX neu. Führe es aus, wenn gerade niemand telefoniert.

## Wenn die Installation abbricht

Führe auf dem Proxmox-Knoten diese Befehle mit der tatsächlichen Container-ID aus:

```bash
pct exec "$ct" -- systemctl status minipbx nginx --no-pager
pct exec "$ct" -- journalctl -u minipbx -u nginx -n 100 --no-pager
pct exec "$ct" -- nginx -t
```

Erscheint `MiniPBX ist installiert`, verwende den Update-Weg. Meldet der Helper eine falsche IP oder Debian-Version, prüfe Schritt 3B. Wenn das Webinterface nur vom Verwaltungs-PC aus nicht erreichbar ist, prüfe seine IPv4-Adresse und das bei der Installation angegebene Verwaltungsnetz.
