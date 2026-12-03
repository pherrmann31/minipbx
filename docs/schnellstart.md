# MiniPBX in vier Schritten installieren

Für eine Erstinstallation auf Proxmox. Der mitgelieferte Helper erstellt einen neuen Debian-13-Container und installiert darin MiniPBX. Für einen vorhandenen Debian-Container verwende die [ausführliche Installationsanleitung](installation.md#b-debian-13-container-ist-schon-vorhanden).

## 1. Proxmox öffnen und Netzwerte prüfen

Öffne in der Proxmox-Weboberfläche links **Knoten → Shell**. Alle Befehle in diesem Schnellstart laufen dort als `root`. Lass dieselbe Shell geöffnet, damit die Variablen aus Schritt 1 verfügbar bleiben.

```bash
ip -br -4 addr show
ip -4 route show default
pct list
pvesm status
```

Passe die Beispielwerte an. Verwende eine freie Container-ID und eine freie, reservierte IPv4-Adresse aus dem Netz der gewünschten Bridge. Die IP des Proxmox-Knotens und die IP der Telefonanlage sind zwei verschiedene Adressen. Der Template-Storage muss `vztmpl` unterstützen, der Disk-Storage `rootdir`. [Proxmox-Speichertypen](https://pve.proxmox.com/pve-docs/pve-admin-guide.pdf#page=165)

```bash
ct=120
pbx_ip=192.168.50.135
gateway=192.168.50.1
bridge=vmbr0
prefix=24
disk_storage=local-lvm
template_storage=local
admin_netz=192.168.50.0/24
telefon_netz=192.168.50.0/24
```

Das Verwaltungsnetz ist das Netz des PCs, von dem du die Weboberfläche öffnest. Das Telefonnetz ist das Netz der SIP-Telefone und DECT-Basen. Im Beispiel liegen beide in demselben Netz.

## 2. Installationspaket herunterladen

Lade die geprüfte Version **v0.1.2** auf den Proxmox-Knoten. Der Block prüft die SHA-256-Prüfsumme und wechselt erst danach in den entpackten Ordner. [GitHub-Release v0.1.2](https://github.com/pherrmann31/minipbx/releases/tag/v0.1.2)

```bash
ordner=$(mktemp -d /root/minipbx-download.XXXXXX) &&
paket="$ordner/MiniPBX-LXC.tar.gz" &&
curl -fL 'https://github.com/pherrmann31/minipbx/releases/download/v0.1.2/MiniPBX-LXC.tar.gz' -o "$paket" &&
printf '%s  %s\n' '743d836b2b52cce1fa81aafd2c922610ea61c6a0beb74b234dfaa1d4f6e700bd' "$paket" | sha256sum -c - &&
tar -xzf "$paket" -C "$ordner" &&
cd "$ordner/MiniPBX-LXC"
```

## 3. Debian und MiniPBX installieren

Der Helper erstellt den unprivilegierten Debian-13-Container mit 2 CPU-Kernen, 4 GB RAM und 32 GB Festplatte. Anschließend installiert er MiniPBX. Die Ausgabe steht dabei im Terminal und im Installationslog.

```bash
(
  set -o pipefail
  bash proxmox-helper.sh install --create \
    --id "$ct" --ip "$pbx_ip" --prefix "$prefix" \
    --gateway "$gateway" --bridge "$bridge" \
    --storage "$disk_storage" --template-storage "$template_storage" \
    --admin-networks "$admin_netz" --phone-networks "$telefon_netz" \
    2>&1 | tee /root/minipbx-ersteinrichtung.log
)
```

Der erste Asterisk-Build kann mehrere Minuten dauern. Warte auf die Meldung **„MiniPBX ist erreichbar unter …“**. Falls der Helper vorher abbricht, zeigt `tail -n 60 /root/minipbx-ersteinrichtung.log` die letzten Zeilen. Teile bei einer Fehlermeldung den relevanten Ausschnitt ohne Zugangsdaten oder Einrichtungscode.

## 4. Anmelden und intern telefonieren

Prüfe die Dienste auf dem Proxmox-Knoten und rufe den Einrichtungscode ab:

```bash
pct exec "$ct" -- systemctl is-active minipbx nginx
curl -fsS "http://$pbx_ip/api/health"
pct exec "$ct" -- cat /root/minipbx-setup-code.txt
```

Erwartet werden zweimal `active`, die Antwort `{"ok":true}` und der Einrichtungscode. Liegt der Proxmox-Knoten außerhalb des freigegebenen Verwaltungsnetzes, prüfe die Webadresse vom Verwaltungs-PC.

1. Öffne am Verwaltungs-PC die MiniPBX-Adresse unter HTTP, im Beispiel `http://192.168.50.135`. Gib den Einrichtungscode ein und vergib dein Web-Admin-Passwort.
2. Unter **Nebenstellen** findest du die Beispielnebenstelle `10`. Lies beim Bearbeiten das SIP-Passwort ab. Trage am Telefon die IP der MiniPBX, UDP-Port `5060` sowie Benutzer und Registrierungsname `10` ein.
3. Lege eine zweite Nebenstelle an, übernimm die Änderungen und melde ein zweites Telefon an. Ruf von diesem Telefon die `10` an.

Danach kannst du [HTTPS einrichten](installation.md#5-https-und-updates), [Yealink-Geräte automatisch bereitstellen](../README.md#4-yealink-konfiguration) und die [Telekom-Telefonie konfigurieren](../README.md#5-telekom-magentazuhause).
