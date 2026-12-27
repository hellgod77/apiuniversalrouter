"""Per-key usage, rolling allowances, and temporary inference locks."""
import json
import math
import time
import uuid

from fastapi import HTTPException


class KeyPolicy:
    def __init__(self, db, settings):
        self.db = db
        self.settings = settings
        with db.connect() as con:
            con.executescript("""
                CREATE TABLE IF NOT EXISTS key_policies (
                    key_id INTEGER PRIMARY KEY, config TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS key_usage (
                    event TEXT PRIMARY KEY, key_id INTEGER NOT NULL, ip TEXT NOT NULL, stamp REAL NOT NULL,
                    request_id TEXT, route TEXT, reserved INTEGER NOT NULL DEFAULT 0, media INTEGER NOT NULL DEFAULT 0,
                    generated INTEGER, tokens INTEGER, cost REAL, status INTEGER
                );
                CREATE INDEX IF NOT EXISTS key_usage_window ON key_usage(key_id,stamp);
                CREATE INDEX IF NOT EXISTS key_usage_retention ON key_usage(stamp);
                CREATE TABLE IF NOT EXISTS key_locks (
                    key_id INTEGER NOT NULL, bucket TEXT NOT NULL, until REAL NOT NULL,
                    PRIMARY KEY(key_id,bucket)
                );
            """)

    def config(self, key_id):
        with self.db.connect() as con:
            row = con.execute("SELECT config FROM key_policies WHERE key_id=?", (key_id,)).fetchone()
        return json.loads(row[0]) if row else None

    def save(self, key_id, data):
        limits = {}
        for name, default, low, high in (
            ("media", 4, 0, 10000), ("tokens", 0, 0, 1_000_000_000),
            ("window", 5, 1, 1440), ("lock", 6, 1, 60),
        ):
            value = data.get(name, default)
            if type(value) is not int or not low <= value <= high:
                raise ValueError(f"{name} must be an integer from {low} to {high}.")
            limits[name] = value
        limits["per_ip"] = data.get("per_ip") is True
        with self.db.connect() as con:
            con.execute("INSERT OR REPLACE INTO key_policies VALUES (?,?)", (key_id, json.dumps(limits)))
        return limits

    def usage(self, key_id, hours=168):
        with self.db.connect() as con:
            rows = con.execute("SELECT * FROM key_usage WHERE key_id=? AND stamp>=? ORDER BY stamp DESC LIMIT 250",
                               (key_id,time.time()-hours*3600)).fetchall()
        return [dict(row) for row in rows]

    def summary(self, key_id, hours):
        since = time.time()-max(1,min(168,hours))*3600
        with self.db.connect() as con:
            row = con.execute("""
                SELECT COUNT(*) AS requests, SUM(status>=400) AS errors,
                    SUM(generated) AS media, SUM(tokens) AS tokens, SUM(cost) AS cost,
                    COUNT(tokens) AS token_reports, COUNT(cost) AS cost_reports
                FROM key_usage WHERE key_id=? AND stamp>=?
            """,(key_id,since)).fetchone()
        return dict(row)

    def timeline(self, key_id, hours):
        now = time.time()
        since = now - hours * 3600
        with self.db.connect() as con:
            rows = con.execute("""
                SELECT CAST(stamp / 600 AS INTEGER) AS bucket, COUNT(*) AS requests,
                       COALESCE(SUM(generated),0) AS media, SUM(tokens) AS tokens,
                       SUM(status>=400) AS errors
                  FROM key_usage WHERE key_id=? AND stamp>=?
                 GROUP BY bucket ORDER BY bucket
            """, (key_id, since)).fetchall()
        by_time = {row["bucket"]: dict(row) for row in rows}
        return [{"start": b * 600, **(by_time.get(b) or {"requests":0,"media":0,"tokens":None,"errors":0})}
                for b in range(int(since // 600), int(now // 600) + 1)]

    @staticmethod
    def locked(until, now):
        retry = max(1, math.ceil(until - now))
        return HTTPException(401, detail={"error":{
            "code":"key_abuse_lock", "type":"authentication_error", "unlock_at":until,
            "message":f"Tank temporarily locked this key for exceeding its usage limit. Retry after {retry} seconds.",
        }}, headers={"Retry-After":str(retry), "Cache-Control":"no-store"})

    def check_lock(self, request, key_id):
        config = self.config(key_id)
        if not config or not self.settings()["values"]["key_usage_limits_enabled"]:
            return
        bucket = (request.client.host if request.client else "") if config["per_ip"] else ""
        now = time.time()
        with self.db.connect() as con:
            row = con.execute("SELECT until FROM key_locks WHERE key_id=? AND bucket=?", (key_id,bucket)).fetchone()
        if row and row[0] > now:
            raise self.locked(row[0],now)

    def begin(self, request, key_id, *, media=0, tokens=0, config=None):
        if getattr(request.state, "tank_usage_event", None):
            return
        ip = request.client.host if request.client else ""
        event = uuid.uuid4().hex
        enabled = (config is not None and self.settings()["values"]["key_usage_limits_enabled"])
        blocked = None
        locked_now = False
        with self.db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            now = time.time()
            con.execute("DELETE FROM key_usage WHERE stamp < ?", (now - 7*86400,))
            if enabled:
                bucket = ip if config["per_ip"] else ""
                row = con.execute("SELECT until FROM key_locks WHERE key_id=? AND bucket=?", (key_id,bucket)).fetchone()
                previous = row[0] if row else 0
                if previous > now:
                    blocked = previous
                else:
                    floor = max(now - 60 * config["window"], previous)
                    used = con.execute("""SELECT COALESCE(SUM(media),0), COALESCE(SUM(COALESCE(tokens,reserved)),0)
                        FROM key_usage WHERE key_id=? AND stamp>=? AND (?='' OR ip=?)""",
                        (key_id, floor, bucket, bucket)).fetchone()
                    if ((media and config["media"] and used[0]+media > config["media"])
                            or (tokens and config["tokens"] and used[1]+tokens > config["tokens"])):
                        blocked = now + 60 * config["lock"]
                        locked_now = True
                        con.execute("INSERT OR REPLACE INTO key_locks VALUES (?,?,?)", (key_id,bucket,blocked))
            con.execute("""INSERT INTO key_usage(event,key_id,ip,stamp,route,reserved,media,status)
                        VALUES (?,?,?,?,?,?,?,?)""",
                        (event,key_id,ip,now,request.url.path,0 if blocked else tokens,
                         0 if blocked else media,401 if blocked else None))
        request.state.tank_usage_event = event
        if locked_now:
            self.db.audit(None,"router_key.temporary_lock","router_key",str(key_id),detail={
                "unlock_at":blocked,"media_requested":media,"reserved_tokens":tokens},client_ip=ip)
        if blocked:
            raise self.locked(blocked, now)

    def finalize(self, request, status):
        event = getattr(request.state,"tank_usage_event",None)
        if not event:
            key_id = getattr(request.state,"tank_router_key_id",None)
            if not key_id:
                return
            self.begin(request,key_id)
            event = request.state.tank_usage_event
        token_count = getattr(request.state,"tank_usage_tokens",None)
        with self.db.connect() as con:
            con.execute("""UPDATE key_usage SET request_id=?,status=?,tokens=?,generated=?,cost=? WHERE event=?""",
                        (getattr(request.state,"tank_request_id",None),status,token_count,
                         getattr(request.state,"tank_generated_count",None),
                         getattr(request.state,"tank_usage_cost",None),event))
