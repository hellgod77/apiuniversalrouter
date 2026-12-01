"""Cross-worker rolling media output limits by resolved client IP."""
import logging
import math
import time
from fastapi import HTTPException

def quantity(*payloads):
    counts = [1]
    for payload in payloads:
        for key in ('n', 'num_images', 'num_outputs', 'num_images_per_prompt', 'num_videos', 'num_audio', 'num_return_sequences'):
            if key in (payload or {}):
                try:
                    value = int(str(payload[key]))
                    if not 1 <= value <= 10000:
                        raise ValueError()
                except ValueError:
                    raise HTTPException(422, 'Invalid output count for '+key)
                counts.append(value)
    return max(counts)



class ImageBudget:
    def __init__(self, db):
        self.db = db
        with db.connect() as con:
            con.execute("CREATE TABLE IF NOT EXISTS media_events(ip TEXT, stamp REAL, amount INTEGER)")
            con.execute("CREATE INDEX IF NOT EXISTS media_window ON media_events(ip,stamp)")
            con.execute("CREATE INDEX IF NOT EXISTS media_expiration ON media_events(stamp)")
            con.execute("CREATE TABLE IF NOT EXISTS media_pauses(ip TEXT PRIMARY KEY, until REAL)")

    def reserve(self, request, settings, amount):
        limit = int(settings["image_rate_limit_count"])
        if not limit:
            return
        ip = request.client.host if request.client else "internal"
        window = 60 * int(settings["media_window_minutes"])
        triggered = False
        with self.db.connect() as con:
            con.execute("BEGIN IMMEDIATE")
            now = time.time()
            con.execute("DELETE FROM media_pauses WHERE until <= ?", (now,))
            con.execute("DELETE FROM media_events WHERE stamp <= ?", (now-86400,))
            pause = con.execute("SELECT until FROM media_pauses WHERE ip=?", (ip,)).fetchone()
            if pause:
                until = pause[0]
            else:
                used = con.execute("SELECT COALESCE(SUM(amount),0) FROM media_events WHERE ip=? AND stamp>?", (ip,now-window)).fetchone()[0]
                if used + amount <= limit:
                    con.execute("INSERT INTO media_events VALUES (?,?,?)", (ip,now,amount))
                    return
                until = now + int(settings["provider_timeout_seconds"])
                con.execute("INSERT INTO media_pauses VALUES (?,?)", (ip,until))
                con.execute("DELETE FROM media_events WHERE ip=?", (ip,))
                triggered = True
        if triggered:
            logging.getLogger("tank-allinone").warning("Media guard triggered ip=%s route=%s used=%s requested=%s limit=%s window_seconds=%s reset_epoch=%s", ip,request.url.path,used,amount,limit,window,until)
        retry = max(1, math.ceil(until - now))
        raise HTTPException(429, detail={"error":{"code":"media_rate_limit","type":"rate_limit_error",
            "message":f"Media generation paused. Retry after {retry} seconds.", "retry_after_seconds":retry}},
            headers={"Retry-After":str(retry),"Cache-Control":"no-store"})
