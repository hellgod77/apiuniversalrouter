"""Bounded encrypted response cache and cheap status snapshots."""
import asyncio
from contextlib import closing
import json
import logging
import os
import sqlite3
import tempfile
import time

import anyio
from cryptography.fernet import InvalidToken


class DiskResponseCache:
    max_payload = 2 * 1024 * 1024
    max_bytes = 64 * 1024 * 1024
    max_items = 128

    def __init__(self, path, secret_box):
        self.path = path
        self.secret_box = secret_box

    def _connect(self):
        fd = os.open(self.path, os.O_CREAT | os.O_RDWR, 0o600)
        os.close(fd)
        connection = sqlite3.connect(self.path, timeout=.5)
        connection.execute("""
            CREATE TABLE IF NOT EXISTS entries (
                key TEXT PRIMARY KEY, stamp REAL NOT NULL, expires REAL NOT NULL,
                mime TEXT NOT NULL, body BLOB NOT NULL
            )
        """)
        return connection

    def get(self, key):
        if not key or not self.path.exists():
            return None
        try:
            with closing(self._connect()) as connection, connection:
                row = connection.execute(
                    "SELECT body,mime FROM entries WHERE key=? AND expires>?", (key,time.time())
                ).fetchone()
            if row:
                return self.secret_box.decrypt_bytes(row[0]), row[1]
        except (ValueError, OSError, sqlite3.Error, InvalidToken):
            return None
        return None

    def put(self, key, ttl, body, mime):
        if not key or not body or len(body) > self.max_payload:
            return
        now = time.time()
        try:
            encoded = self.secret_box.encrypt_bytes(body)
            with closing(self._connect()) as connection, connection:
                connection.execute("BEGIN IMMEDIATE")
                connection.execute("DELETE FROM entries WHERE expires<=?", (now,))
                connection.execute("INSERT OR REPLACE INTO entries VALUES (?,?,?,?,?)",
                                   (key,now,now+ttl,mime,encoded))
                for old_key, in connection.execute("""
                    SELECT key FROM (
                        SELECT key, ROW_NUMBER() OVER (ORDER BY stamp DESC,key) AS n,
                            SUM(length(body)) OVER (ORDER BY stamp DESC,key) AS bytes FROM entries
                    ) WHERE n>? OR bytes>?
                """, (self.max_items,self.max_bytes)).fetchall():
                    connection.execute("DELETE FROM entries WHERE key=?", (old_key,))
        except (ValueError, OSError, sqlite3.Error):
            logging.getLogger(__name__).warning("Response cache write unavailable")

class StatusSnapshot:
    ttl = 15

    def __init__(self, path, calculate):
        self.path = path
        self.calculate = calculate
        self.current = {}
        self.updated = 0.0
        self.refresh_task = None

    def _refresh(self):
        if not self.current:
            try:
                saved = json.loads(self.path.read_text(encoding="utf-8"))
                self.current = saved["status"]
                self.updated = float(saved["updated"])
            except (OSError, ValueError, KeyError, TypeError):
                pass
        result = self.calculate()
        now = time.time()
        self.current = result
        self.updated = now
        temp = None
        try:
            with tempfile.NamedTemporaryFile(mode="w",encoding="utf-8",dir=self.path.parent,delete=False) as file:
                temp = file.name
                json.dump({"updated":now,"status":result},file, separators=(",",":"))
            os.replace(temp,self.path)
        except OSError:
            if temp:
                try:
                    os.unlink(temp)
                except OSError:
                    pass

    async def _refresh_once(self):
        try:
            await anyio.to_thread.run_sync(self._refresh)
        except Exception:
            logging.getLogger(__name__).exception("Status snapshot refresh failed")
            self.updated = time.time()

    def refresh(self):
        if (time.time()-self.updated >= self.ttl
                and (self.refresh_task is None or self.refresh_task.done())):
            self.refresh_task = asyncio.create_task(self._refresh_once())
        return self.refresh_task
