# MiniPBX installieren und HTTPS einrichten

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

## 5. HTTPS einrichten und Stammzertifikat herunterladen

### 5.1 DNS-Namen eintragen

Lege im Router oder lokalen DNS-Server einen **A-Eintrag** an, zum Beispiel `minipbx-test.home.arpa` → `192.168.50.135`. Verwende die **IP der MiniPBX** aus Schritt 1. Der Name muss für den PC und, falls verwendet, für die Yealink-Basis und Home Assistant auflösbar sein.

Prüfe am Windows-PC in **PowerShell**, ob der DNS-Eintrag die richtige IP zurückgibt:

```powershell
Resolve-DnsName minipbx-test.home.arpa -Type A
```

### 5.2 HTTPS auf dem Proxmox-Knoten einschalten

Führe in **Proxmox → Knoten → Shell** im entpackten Ordner `MiniPBX-LXC` aus:

```bash
pbx_name=minipbx-test.home.arpa
bash minipbx-https-node.sh "$ct" "$pbx_name" --ip "$pbx_ip"
```

Wenn du eine neue Shell geöffnet hast, setze die Container-ID und IP aus Schritt 1 erneut und wechsle in den entpackten Ordner. Falls du ihn nicht mehr findest, lade das Archiv mit Schritt 2 erneut herunter.

Beim ersten Lauf vergibst du ein Passwort für den privaten Schlüssel der Zertifizierungsstelle (CA). Zum Ausstellen des Serverzertifikats fragt der Helper es erneut ab. Das öffentliche Stammzertifikat liegt danach **auf dem Proxmox-Knoten** unter `/root/minipbx-ca/minipbx-ca.cer`. Der private CA-Schlüssel bleibt auf dem Knoten. [MiniPBX-HTTPS-Helper](../minipbx-https-node.sh)

### 5.3 Stammzertifikat auf dem Windows-PC speichern

**Mit SSH-Zugang zum Proxmox-Knoten** führe in **Windows PowerShell** aus. Gib beim ersten Schritt die IP des **Proxmox-Knotens** ein:

```powershell
$knoten = Read-Host 'IPv4-Adresse des Proxmox-Knotens'
New-Item -ItemType Directory -Path 'C:\Service' -Force | Out-Null
scp "root@${knoten}:/root/minipbx-ca/minipbx-ca.cer" 'C:\Service\minipbx-test-ca.cer'
```

**Ohne SSH-Zugang** führe in der **Proxmox-Webkonsole** aus:

```bash
base64 -w 0 /root/minipbx-ca/minipbx-ca.cer
printf '\n'
```

Kopiere den gesamten ausgegebenen Zertifikatstext. Führe in **Windows PowerShell** den folgenden Block aus und füge bei der Abfrage den kopierten Text ein:

```powershell
New-Item -ItemType Directory -Path 'C:\Service' -Force | Out-Null
$code = Read-Host 'Kopierten Zertifikatstext hier einfuegen'
[IO.File]::WriteAllBytes('C:\Service\minipbx-test-ca.cer', [Convert]::FromBase64String($code))
```

### 5.4 Stammzertifikat importieren und HTTPS testen

Importiere in **Windows PowerShell** das Stammzertifikat für deinen aktuellen Benutzer:

```powershell
Import-Certificate -FilePath 'C:\Service\minipbx-test-ca.cer' -CertStoreLocation 'Cert:\CurrentUser\Root'
```

Öffne anschließend die MiniPBX unter dem Namen aus Schritt 5.1, im Beispiel `https://minipbx-test.home.arpa`. Die Anmeldeseite sollte ohne Zertifikatswarnung erscheinen. Unter **Sicherheit → Vertrauenswürdige Zertifikate** importierst du dieselbe `.cer`-Datei auf der Yealink-Basis. [Windows-Zertifikatimport](https://learn.microsoft.com/en-us/powershell/module/pki/import-certificate)

Danach kannst du [Yealink-Geräte automatisch bereitstellen](../README.md#4-yealink-konfiguration) und die [Telekom-Telefonie konfigurieren](../README.md#5-telekom-magentazuhause).
