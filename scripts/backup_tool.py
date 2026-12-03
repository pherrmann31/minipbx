from __future__ import annotations

import argparse
import json
import os
import shutil
import sqlite3
import tarfile
import tempfile
from contextlib import closing
from itertools import chain
from pathlib import Path, PurePosixPath

DB = PurePosixPath("minipbx.sqlite")
TREES = tuple(map(PurePosixPath, (
    "runtime/astdb", "runtime/spool/voicemail", "runtime/log/cdr-custom",
)))


def valid_name(name):
    parts = PurePosixPath(name)
    return (not parts.is_absolute() and ".." not in parts.parts and (
        parts == DB or any(parts == tree or parts.is_relative_to(tree) for tree in TREES)))


def create(data, archive):
    root = data.resolve(strict=True)
    file = tempfile.NamedTemporaryFile(dir=archive.parent, delete=False)
    temporary = Path(file.name)
    try:
        with file, tempfile.TemporaryDirectory(dir=archive.parent) as temp_db:
            snapshot = Path(temp_db) / DB
            database = root / DB
            if database.is_symlink() or not database.is_file():
                raise ValueError("MiniPBX-Datenbank fehlt oder hat den falschen Dateityp.")
            with (closing(sqlite3.connect(database)) as source, closing(sqlite3.connect(snapshot)) as copy):
                source.backup(copy)
            with tarfile.open(fileobj=file, mode="w:gz", dereference=True) as target:
                target.add(snapshot, arcname=str(DB), recursive=False)
                for relative in TREES:
                    start = root / relative
                    if start.is_symlink() or not start.is_dir() or not start.resolve().is_relative_to(root):
                        continue
                    for child in chain([start], start.rglob("*")):
                        name = child.relative_to(root).as_posix()
                        if (child.is_symlink() or not child.resolve().is_relative_to(root)
                                or not (child.is_file() or child.is_dir())):
                            continue
                        entry = target.gettarinfo(str(child), arcname=name)
                        if entry.isfile():
                            with child.open("rb") as stream:
                                target.addfile(entry, stream)
                        elif entry.isdir():
                            target.addfile(entry)
        os.link(temporary, archive)
    finally:
        temporary.unlink(missing_ok=True)


def restore(archive, directory):
    if any(directory.iterdir()):
        raise ValueError("Wiederherstellungsordner ist nicht leer.")
    with tarfile.open(archive, "r:gz") as source:
        entries = source.getmembers()
        names = {PurePosixPath(item.name) for item in entries}
        if DB not in names or len(names) != len(entries):
            raise ValueError("Datenbank fehlt oder Archiv enthält doppelte Einträge.")
        if any(not valid_name(item.name) or not (item.isdir() or item.isfile()) for item in entries):
            raise ValueError("Das Backup enthält unzulässige Pfade oder Dateitypen.")
        total = sum(item.size for item in entries)
        if total > shutil.disk_usage(directory).free:
            raise ValueError("Zu wenig Speicherplatz für die Wiederherstellung.")
        source.extractall(directory, members=entries, filter="data")
    with closing(sqlite3.connect(directory / DB)) as db, db:
        if db.execute("PRAGMA quick_check").fetchone()[0] != "ok":
            raise ValueError("SQLite-Datenbank im Backup ist beschädigt.")
        revision, raw = db.execute("SELECT revision, data FROM config WHERE id=1").fetchone()
        config = json.loads(raw)
        config["provider"]["enabled"] = False
        db.execute("UPDATE config SET revision=?, data=? WHERE id=1",
                   (revision + 1, json.dumps(config, ensure_ascii=False)))
        db.execute("DELETE FROM sessions")
        db.execute("DELETE FROM login_attempts")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("command", choices=["create", "restore"])
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    args = parser.parse_args()
    action = create if args.command == "create" else restore
    try:
        action(args.first, args.second)
    except (OSError, sqlite3.Error, tarfile.TarError, ValueError, KeyError, TypeError) as error:
        parser.exit(1, f"Backup: {error}\n")


if __name__ == "__main__":
    main()
