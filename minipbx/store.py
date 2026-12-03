from __future__ import annotations

import csv
import hashlib
import hmac
import io
import logging
import os
import secrets
import shutil
import sqlite3
import time
from contextlib import contextmanager
from threading import RLock

from .models import Config, demo_config

SESSION_TTL = 8 * 60 * 60
LOG = logging.getLogger(__name__)


def hash_password(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2**15, r=8, p=1, maxmem=64*1024**2)


def token_digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class Store:
    def __init__(self, path):
        self.path = path
        with self.connect() as db:
            db.executescript("""
                PRAGMA journal_mode=WAL;
                CREATE TABLE IF NOT EXISTS config(
                  id INTEGER PRIMARY KEY CHECK(id=1), revision INTEGER NOT NULL, data TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS admin(
                  id INTEGER PRIMARY KEY CHECK(id=1), salt BLOB NOT NULL, digest BLOB NOT NULL);
                CREATE TABLE IF NOT EXISTS admin_setup(
                  id INTEGER PRIMARY KEY CHECK(id=1), digest TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS home_assistant(
                  id INTEGER PRIMARY KEY CHECK(id=1), client_ip TEXT NOT NULL, digest TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS integration_call_access(
                  id INTEGER PRIMARY KEY CHECK(id=1), client_ip TEXT NOT NULL,
                  digest TEXT NOT NULL, source TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS integration_call_requests(
                  id TEXT PRIMARY KEY, source TEXT NOT NULL, target TEXT NOT NULL,
                  created INTEGER NOT NULL, status TEXT NOT NULL);
                CREATE TABLE IF NOT EXISTS sessions(
                  token TEXT PRIMARY KEY, expires INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS login_attempts(
                  client TEXT NOT NULL, tried INTEGER NOT NULL);
                CREATE INDEX IF NOT EXISTS login_attempts_client ON login_attempts(client, tried);
            """)
        if os.name == "posix":
            path.chmod(0o600)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT id FROM config WHERE id=1").fetchone() is None:
                db.execute("INSERT INTO config VALUES(1,1,?)", (demo_config().model_dump_json(),))

    @contextmanager
    def connect(self):
        db = sqlite3.connect(self.path, timeout=10)
        try:
            with db:
                yield db
        finally:
            db.close()

    def config(self):
        with self.connect() as db:
            revision, raw = db.execute("SELECT revision, data FROM config WHERE id=1").fetchone()
        return revision, Config.model_validate_json(raw)

    def setup_required(self):
        with self.connect() as db:
            return db.execute("SELECT id FROM admin WHERE id=1").fetchone() is None

    def issue_setup_code(self):
        code = secrets.token_urlsafe(24)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT id FROM admin WHERE id=1").fetchone() is not None:
                return None
            db.execute("INSERT OR REPLACE INTO admin_setup VALUES(1,?)", (token_digest(code),))
        return code

    def complete_setup(self, code, password):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            if db.execute("SELECT id FROM admin WHERE id=1").fetchone() is not None:
                return 409
            row = db.execute("SELECT digest FROM admin_setup WHERE id=1").fetchone()
            if row is None or not hmac.compare_digest(token_digest(code), row[0]):
                return 403
            self.write_admin(db, password)
        return 200

    @staticmethod
    def write_admin(db, password):
        if not 14 <= len(password) <= 128:
            raise ValueError("Das Admin-Passwort muss 14 bis 128 Zeichen lang sein.")
        salt = secrets.token_bytes(16)
        digest = hash_password(password, salt)
        db.execute("INSERT OR REPLACE INTO admin VALUES(1,?,?)", (salt, digest))
        db.execute("DELETE FROM admin_setup")
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM login_attempts")

    def set_admin(self, password):
        with self.connect() as db:
            self.write_admin(db, password)

    def change_admin(self, current, password):
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            row = db.execute("SELECT salt,digest FROM admin WHERE id=1").fetchone()
            if row is None or not hmac.compare_digest(hash_password(current, row[0]), row[1]):
                return False
            self.write_admin(db, password)
        return True

    def login(self, password, client):
        now = int(time.time())
        with self.connect() as db:
            db.execute("DELETE FROM login_attempts WHERE tried <= ?", (now - 300,))
            attempts = db.execute("SELECT count(*) FROM login_attempts WHERE client=?", (client,))
            if attempts.fetchone()[0] >= 7:
                return None, 429
            db.execute("INSERT INTO login_attempts VALUES(?,?)", (client, now))
            row = db.execute("SELECT salt,digest FROM admin WHERE id=1").fetchone()
        salt, expected = row or (b"\0" * 16, b"\0" * 64)
        if not hmac.compare_digest(hash_password(password, salt), expected):
            return None, 401
        token = secrets.token_urlsafe(32)
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            current = db.execute("SELECT salt FROM admin WHERE id=1").fetchone()
            if current is None or current[0] != salt:
                return None, 401
            db.execute("DELETE FROM sessions WHERE expires <= ?", (now,))
            db.execute("DELETE FROM login_attempts WHERE client=?", (client,))
            db.execute("INSERT INTO sessions VALUES(?,?)", (token_digest(token), now + SESSION_TTL))
        return token, 200

    def authenticated(self, token):
        if not token or len(token) != 43:
            return False
        with self.connect() as db:
            row = db.execute("SELECT expires FROM sessions WHERE token=?",
                             (token_digest(token),)).fetchone()
        return row is not None and row[0] > time.time()

    def logout(self, token):
        with self.connect() as db:
            db.execute("DELETE FROM sessions WHERE token=?", (token_digest(token),))

    def home_assistant_client(self):
        with self.connect() as db:
            row = db.execute("SELECT client_ip FROM home_assistant WHERE id=1").fetchone()
        return row[0] if row else None

    def issue_home_assistant_token(self, client_ip):
        token = secrets.token_urlsafe(32)
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO home_assistant VALUES(1,?,?)",
                       (client_ip, token_digest(token)))
        return token

    def revoke_home_assistant_token(self):
        with self.connect() as db:
            db.execute("DELETE FROM home_assistant")

    def home_assistant_authenticated(self, client_ip, token):
        if len(token) != 43:
            return False
        with self.connect() as db:
            row = db.execute("SELECT digest FROM home_assistant WHERE client_ip=?", (client_ip,)).fetchone()
        return row is not None and hmac.compare_digest(token_digest(token), row[0])

    def call_access(self):
        with self.connect() as db:
            row = db.execute("SELECT client_ip, source FROM integration_call_access WHERE id=1").fetchone()
        return {"client_ip": row[0], "source": row[1]} if row else None

    def issue_call_token(self, client_ip, source):
        token = secrets.token_urlsafe(32)
        with self.connect() as db:
            db.execute("INSERT OR REPLACE INTO integration_call_access VALUES(1,?,?,?)",
                       (client_ip, token_digest(token), source))
        return token

    def revoke_call_token(self):
        with self.connect() as db:
            db.execute("DELETE FROM integration_call_access")

    def call_source(self, client_ip, token):
        if len(token) != 43:
            return None
        with self.connect() as db:
            row = db.execute("SELECT digest, source FROM integration_call_access WHERE client_ip=?",
                             (client_ip,)).fetchone()
        return row[1] if row and hmac.compare_digest(token_digest(token), row[0]) else None

    def call_request(self, identifier, source, target):
        with self.connect() as db:
            row = db.execute("SELECT source, target, status FROM integration_call_requests "
                             "WHERE id=? AND created>?", (identifier, int(time.time()) - 86400)).fetchone()
        if row and row[:2] != (source, target):
            raise Conflict
        return row[2] if row else None

    def record_call_request(self, identifier, source, target):
        now = int(time.time())
        with self.connect() as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("DELETE FROM integration_call_requests WHERE created<=?", (now - 86400,))
            if db.execute("SELECT 1 FROM integration_call_requests WHERE created>?", (now - 30,)).fetchone():
                return False
            db.execute("INSERT INTO integration_call_requests VALUES(?,?,?,?,'submitted')",
                       (identifier, source, target, now))
        return True

    def uncertain_call_request(self, identifier):
        with self.connect() as db:
            db.execute("UPDATE integration_call_requests SET status='uncertain' WHERE id=?", (identifier,))


class Conflict(Exception):
    pass


class ApplyError(Exception):
    pass


class Configuration:
    def __init__(self, store, engine):
        self.store = store
        self.engine = engine
        self.lock = RLock()
        self.consistent = True

    def current(self):
        with self.lock:
            return self.store.config()

    def apply(self, revision, config):
        with self.lock:
            if not self.consistent:
                raise ApplyError("Asterisk-Zustand unbekannt. Die Anlage muss neu gestartet werden.")
            current, previous = self.store.config()
            if revision != current:
                raise Conflict
            if config == previous:
                return current
            phone_config = {"contacts", "devices"}
            if config.model_dump(exclude=phone_config) == previous.model_dump(exclude=phone_config):
                self.save(revision, config)
                return revision + 1
            engine = self.engine
            try:
                old = engine.active()
                staged = engine.stage(config)
            except OSError:
                raise ApplyError("Die Asterisk-Dateien konnten nicht geschrieben werden.") from None
            try:
                engine.point(staged)
                engine.reload()
                engine.verify(config)
                self.save(revision, config)
            except Exception as error:
                LOG.error("Asterisk-Konfiguration konnte nicht übernommen werden: %s", error)
                try:
                    engine.point(old)
                    engine.reload()
                    engine.verify(previous)
                except Exception as error:
                    LOG.error("Asterisk-Konfiguration konnte nicht zurückgenommen werden: %s", error)
                    self.consistent = False
                    raise ApplyError("Rücknahme fehlgeschlagen. Die Anlage muss neu gestartet werden.") from None
                shutil.rmtree(staged, ignore_errors=True)
                raise ApplyError("Asterisk hat die Konfiguration abgelehnt. Die vorige Version ist aktiv.") from None
            shutil.rmtree(old, ignore_errors=True)
            return revision + 1

    def save(self, revision, config):
        with self.store.connect() as db:
            db.execute("UPDATE config SET revision=?, data=? WHERE id=1",
                       (revision + 1, config.model_dump_json()))
            row = db.execute("SELECT source FROM integration_call_access WHERE id=1").fetchone()
            if row and not any(phone.number == row[0] for phone in config.phones):
                db.execute("DELETE FROM integration_call_access")

    def journal(self):
        file = self.engine.runtime / "log" / "cdr-custom" / "Master.csv"
        try:
            with file.open("rb") as stream:
                start = max(0, stream.seek(0, 2) - 384 * 1024)
                stream.seek(start)
                if start:
                    stream.readline()
                data = stream.read(400 * 1024)
        except FileNotFoundError:
            return []
        rows = csv.reader(io.StringIO(data.decode("utf-8", errors="replace")))
        fields = ("start", "source", "destination", "result", "seconds", "linked_id", "route")
        return [dict(zip(fields, row)) for row in rows if len(row) == len(fields)][-200:][::-1]
