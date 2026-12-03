import http.client
import json
import ssl
import sys
from pathlib import Path
from urllib.parse import urlsplit


def read_status(url, ca_file, token_file):
    endpoint = urlsplit(url)
    if endpoint.scheme != "https" or not endpoint.hostname or endpoint.username is not None:
        raise ValueError("Eine HTTPS-Status-URL ist erforderlich.")
    certificate = Path(ca_file).read_bytes()
    if b"-----BEGIN CERTIFICATE-----" in certificate:
        certificate = certificate.decode("ascii")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.load_verify_locations(cadata=certificate)
    token = Path(token_file).read_text(encoding="utf-8-sig").strip()
    if not token:
        raise ValueError("Der Zugriffsschlüssel fehlt.")
    connection = http.client.HTTPSConnection(endpoint.hostname, endpoint.port, context=context, timeout=5)
    try:
        connection.request("GET", endpoint.path, headers={"Authorization": "Bearer " + token})
        response = connection.getresponse()
        if response.status != 200:
            return {"online": False, "error": f"HTTP {response.status}"}
        return json.load(response)
    finally:
        connection.close()


if __name__ == "__main__":
    try:
        output = read_status(*sys.argv[1:])
    except ssl.SSLCertVerificationError:
        output = {"online": False, "error": "HTTPS-Zertifikat konnte nicht geprüft werden."}
    except FileNotFoundError:
        output = {"online": False, "error": "CA-Zertifikat oder Schlüsseldatei fehlt."}
    except (OSError, ValueError, http.client.HTTPException):
        output = {"online": False, "error": "MiniPBX-Status konnte nicht abgerufen werden."}
    print(json.dumps(output))
