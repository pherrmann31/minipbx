from __future__ import annotations

import argparse
import getpass
import logging
import os
import shutil
import signal
import subprocess
import threading
import time
from pathlib import Path
from urllib.request import urlopen

import uvicorn

from .api import create_app
from .asterisk import Asterisk
from .store import Configuration, Store

LOG = logging.getLogger("minipbx")


def web_port():
    port = int(os.getenv("PBX_WEB_PORT", "8080"))
    if not 1024 <= port <= 65535:
        raise ValueError("PBX_WEB_PORT muss zwischen 1024 und 65535 liegen.")
    return port


def serve(data, web):
    import fcntl

    with (data / "service.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        db = Store(data / "minipbx.sqlite")
        engine = Asterisk(data)
        engine.prepare()
        _, config = db.config()
        active = engine.stage(config)
        engine.point(active)
        for directory in engine.runtime.glob("config-*"):
            if directory != active:
                shutil.rmtree(directory, ignore_errors=True)

        with subprocess.Popen([engine.binary, "-f", "-C", str(engine.control)]) as process:
            try:
                for _ in range(60):
                    if process.poll() is not None:
                        raise RuntimeError("Asterisk wurde vorzeitig beendet.")
                    try:
                        engine.cli("core waitfullybooted")
                        engine.verify(config)
                        break
                    except (RuntimeError, subprocess.SubprocessError):
                        time.sleep(0.5)
                else:
                    raise RuntimeError("Asterisk wurde nicht betriebsbereit. Container-Protokoll prüfen.")

                api = create_app(Configuration(db, engine), web)
                server = uvicorn.Server(uvicorn.Config(
                    api, host="127.0.0.1", port=web_port(), access_log=False,
                    proxy_headers=True, forwarded_allow_ips="127.0.0.1",
                    timeout_graceful_shutdown=12,
                ))

                def monitor():
                    process.wait()
                    server.should_exit = True

                threading.Thread(target=monitor, daemon=True).start()
                server.run()
                if process.poll() is not None:
                    raise RuntimeError("Asterisk wurde unerwartet beendet.")
                if not server.started:
                    raise RuntimeError("Der Webserver konnte nicht starten.")
            finally:
                if process.poll() is None:
                    process.send_signal(signal.SIGTERM)
                    try:
                        process.wait(timeout=8)
                    except subprocess.TimeoutExpired:
                        process.kill()


def main():
    parser = argparse.ArgumentParser(description="MiniPBX")
    parser.add_argument("command", choices=["serve", "admin", "setup-code", "health", "cli"])
    parser.add_argument("asterisk_command", nargs="?")
    args = parser.parse_args()
    os.umask(0o077)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    data = Path(os.getenv("PBX_DATA", "/data"))
    web = Path(os.getenv("PBX_WEB", "/app/web"))
    try:
        if args.command == "health":
            with urlopen(f"http://127.0.0.1:{web_port()}/api/health", timeout=10) as response:
                return 0 if response.status == 200 else 1
        if args.command == "cli":
            if not args.asterisk_command:
                parser.error("cli benötigt einen Asterisk-Befehl.")
            print(Asterisk(data).cli(args.asterisk_command))
        elif args.command == "setup-code":
            data.mkdir(parents=True, exist_ok=True)
            code = Store(data / "minipbx.sqlite").issue_setup_code()
            if code:
                print(code)
        elif args.command == "admin":
            if not os.isatty(0):
                raise ValueError("Admin-Passwort über ein interaktives Terminal setzen.")
            password = getpass.getpass("Neues Admin-Passwort (mind. 14 Zeichen): ")
            if password != getpass.getpass("Passwort wiederholen: "):
                raise ValueError("Die Passwörter stimmen nicht überein.")
            data.mkdir(parents=True, exist_ok=True)
            Store(data / "minipbx.sqlite").set_admin(password)
            print("Admin-Passwort gespeichert. Alte Websitzungen wurden beendet.")
        else:
            data.mkdir(parents=True, exist_ok=True)
            serve(data, web)
    except (OSError, ValueError, RuntimeError, subprocess.SubprocessError) as exc:
        LOG.error("%s", exc)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
