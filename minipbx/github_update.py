from __future__ import annotations

import hashlib
import json
import os
import re
import socket
import subprocess
import sys
import tarfile
import tempfile
import time
from pathlib import Path, PurePosixPath
from urllib.error import HTTPError
from urllib.request import Request, urlopen

REPOSITORY = "pherrmann31/minipbx"
ASSET = "MiniPBX-LXC.tar.gz"
ENDPOINT = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
SOCKET = Path("/run/minipbx-update.sock")
STATE = Path("/var/lib/minipbx-update")
VERSION = Path("/opt/minipbx/current/VERSION")
TAG = re.compile(r"v(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\Z")
MAX_ARCHIVE = 8 * 1024**2


def version_key(tag):
    match = TAG.fullmatch(tag)
    if not match:
        raise ValueError("Versionsnummer muss dem Format vX.Y.Z entsprechen.")
    return tuple(map(int, match.groups()))


def installed():
    return VERSION.read_text(encoding="ascii").strip() if VERSION.is_file() else "v0.1.0"


def release_asset(data, current):
    tag = data["tag_name"]
    if data["draft"] or data["prerelease"] or version_key(tag) <= version_key(current):
        return None
    expected = f"https://github.com/{REPOSITORY}/releases/download/{tag}/{ASSET}"
    for asset in data["assets"]:
        digest = asset.get("digest") or ""
        if (asset["name"] == ASSET and asset["browser_download_url"] == expected
                and asset["state"] == "uploaded" and 0 < asset["size"] <= MAX_ARCHIVE
                and re.fullmatch(r"sha256:[0-9a-f]{64}", digest)):
            return {"version": tag, "url": expected, "sha256": digest[7:], "size": asset["size"]}
    raise ValueError("Das Release enthält kein prüfbares MiniPBX-Archiv.")


def latest(current):
    request = Request(ENDPOINT, headers={"Accept": "application/vnd.github+json",
                                       "User-Agent": "MiniPBX-release-check"})
    try:
        with urlopen(request, timeout=5) as response:
            return release_asset(json.loads(response.read(256 * 1024)), current)
    except HTTPError as error:
        if error.code == 404:
            return None
        raise


def status():
    try:
        state = json.loads((STATE / "status.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {"phase": "idle"}
    if state["phase"] == "running" and time.time() - state["time"] > 45 * 60:
        return {"phase": "failed", "version": state["version"]}
    return state


def request_update(tag):
    version_key(tag)
    with socket.socket(socket.AF_UNIX) as connection:
        connection.settimeout(4)
        connection.connect(str(SOCKET))
        connection.sendall((tag + "\n").encode("ascii"))
        with connection.makefile("rb") as reply:
            return reply.readline(12) == b"ok\n"


def unpack(archive, directory):
    with tarfile.open(archive, "r:gz") as source:
        size = 0
        paths = set()
        for member in source:
            name = PurePosixPath(member.name)
            size += member.size
            if (not name.parts or name.parts[0] != "MiniPBX-LXC" or ".." in name.parts
                    or name in paths or not (member.isfile() or member.isdir())
                    or len(paths) >= 500 or size > 32 * 1024**2):
                raise ValueError("Das Release-Archiv enthält unzulässige Einträge.")
            paths.add(name)
            source.extract(member, directory, filter="data")
    return directory / "MiniPBX-LXC"


def ensure_idle():
    output = subprocess.check_output(
        ["runuser", "-u", "minipbx", "--", "env", "LD_LIBRARY_PATH=/opt/minipbx/asterisk/current/lib",
         "/opt/minipbx/asterisk/current/sbin/asterisk", "-C", "/var/lib/minipbx/runtime/asterisk.conf",
         "-rx", "core show channels count"], text=True, timeout=10,
    )
    if not re.search(r"^\s*0 active channels?\s*$", output, re.M):
        raise RuntimeError("Es laufen Gespräche oder Asterisk ist nicht erreichbar.")


def apply(tag):
    release = latest(installed())
    if release is None or tag != release["version"]:
        raise ValueError("Das gewählte Release ist nicht mehr verfügbar. Erneut prüfen.")
    ensure_idle()
    with tempfile.TemporaryDirectory(prefix="minipbx-update-") as work:
        directory = Path(work)
        archive = directory / ASSET
        subprocess.run(["curl", "--fail", "--silent", "--show-error", "--location", "--proto", "=https",
                        "--proto-redir", "=https", "--max-time", "120", "--max-filesize", str(MAX_ARCHIVE),
                        "--output", str(archive), release["url"]], check=True, stdout=sys.stderr)
        with archive.open("rb") as stream:
            if archive.stat().st_size != release["size"] or hashlib.file_digest(stream, "sha256").hexdigest() != release["sha256"]:
                raise ValueError("Die SHA-256-Prüfung des Release-Archivs ist fehlgeschlagen.")
        project = unpack(archive, directory)
        if (project / "VERSION").read_text(encoding="ascii").strip() != tag:
            raise ValueError("Das Archiv gehört nicht zum gewählten Release.")
        subprocess.run(["bash", str(project / "update.sh")], cwd=project, check=True, stdout=sys.stderr,
                       env={**os.environ, "PBX_BROWSER_UPDATE": "1"})


def save_state(phase, tag, message=""):
    with tempfile.NamedTemporaryFile(mode="w", dir=STATE, delete=False, encoding="utf-8") as file:
        json.dump({"phase": phase, "version": tag, "time": time.time(), "message": message}, file)
    try:
        os.chmod(file.name, 0o644)
        os.replace(file.name, STATE / "status.json")
    finally:
        Path(file.name).unlink(missing_ok=True)


def worker():
    import fcntl

    with socket.socket(fileno=0) as connection:
        connection.settimeout(3)
        with connection.makefile("rb") as stream:
            tag = stream.readline(32).decode("ascii").strip()
        version_key(tag)
        with (STATE / "lock").open("a") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                connection.sendall(b"busy\n")
                return
            save_state("running", tag)
            try:
                connection.sendall(b"ok\n")
                apply(tag)
            except Exception as error:
                print(f"MiniPBX-Update {tag}: {error}", file=sys.stderr)
                save_state("failed", tag, "Update fehlgeschlagen. Details stehen im Systemjournal.")
                raise
            else:
                save_state("done", tag)


if __name__ == "__main__":
    if sys.argv[1:] == ["--idle"]:
        ensure_idle()
    else:
        worker()
