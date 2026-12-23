"""Model allowances for Tank-issued keys and shared router aliases."""
import json
import time


class ModelAccess:
    def __init__(self, database):
        self.db = database
        with database.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS key_model_access (
                    key_id INTEGER PRIMARY KEY, selection TEXT NOT NULL, include_global INTEGER NOT NULL,
                    FOREIGN KEY(key_id) REFERENCES router_keys(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS model_groups (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    name TEXT NOT NULL COLLATE NOCASE, models TEXT NOT NULL,
                    UNIQUE(user_id,name)
                );
                CREATE TABLE IF NOT EXISTS key_model_groups (
                    key_id INTEGER NOT NULL REFERENCES router_keys(id) ON DELETE CASCADE,
                    group_id INTEGER NOT NULL REFERENCES model_groups(id) ON DELETE CASCADE,
                    PRIMARY KEY(key_id,group_id)
                );
                CREATE INDEX IF NOT EXISTS group_keys ON key_model_groups(group_id);
                CREATE TABLE IF NOT EXISTS key_access_upgrades (
                    version INTEGER PRIMARY KEY
                );
                CREATE TABLE IF NOT EXISTS legacy_model_keys (
                    key_id INTEGER PRIMARY KEY REFERENCES router_keys(id) ON DELETE CASCADE,
                    shared INTEGER NOT NULL
                );
                CREATE TABLE IF NOT EXISTS key_inference_permissions (
                    key_id INTEGER PRIMARY KEY REFERENCES router_keys(id) ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS global_model_routes (
                    public_id TEXT PRIMARY KEY COLLATE NOCASE, owner_id INTEGER NOT NULL, router_id INTEGER NOT NULL UNIQUE,
                    FOREIGN KEY(router_id) REFERENCES model_routers(id) ON DELETE CASCADE
                );
                CREATE TRIGGER IF NOT EXISTS sync_global_route_name AFTER UPDATE OF public_id ON model_routers
                WHEN NEW.public_id <> OLD.public_id
                BEGIN
                    UPDATE global_model_routes SET public_id=NEW.public_id WHERE router_id=NEW.id;
                END;
            """)

            # Freeze the set of pre-upgrade keys once. Never treat a new, empty
            # key as an old key, including after a failed or interrupted restart.
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("INSERT OR IGNORE INTO key_access_upgrades VALUES(22)").rowcount:
                conn.execute("""INSERT INTO legacy_model_keys
                    SELECT k.id,COALESCE(a.include_global,1) FROM router_keys k
                    LEFT JOIN key_model_access a ON k.id=a.key_id
                    WHERE k.active=1 AND (k.expires_at IS NULL OR k.expires_at>?)
                    AND (a.key_id IS NULL OR a.selection='null')""",(time.time(),))

    def pending(self):
        with self.db.connect() as conn:
            return conn.execute("SELECT 1 FROM legacy_model_keys LIMIT 1").fetchone() is not None

    def migrate(self, catalog):
        """Take one immutable snapshot per owner and old visibility setting."""
        with self.db.connect() as conn:
            owners = conn.execute("""SELECT DISTINCT k.user_id,p.shared FROM legacy_model_keys p
                JOIN router_keys k ON k.id=p.key_id""").fetchall()
        for owner,shared in owners:
            models=sorted({str(m["id"]).casefold() for m in catalog(owner, bool(shared))})
            with self.db.connect() as conn:
                conn.execute("BEGIN IMMEDIATE")
                ids=[r[0] for r in conn.execute("""SELECT p.key_id FROM legacy_model_keys p
                    JOIN router_keys k ON k.id=p.key_id WHERE k.user_id=? AND p.shared=?""",(owner,shared))]
                if not ids:
                    continue
                title = "Existing models" if shared else "Existing private models"
                group = conn.execute("INSERT INTO model_groups(user_id,name,models) VALUES(?,?,?)",
                                     (owner,title,json.dumps(models))).lastrowid
                for key in ids:
                    self.assign(conn,owner,key,[group])
                    conn.execute("INSERT OR REPLACE INTO key_model_access VALUES(?,?,?)",(key,"[]",shared))
                    conn.execute("DELETE FROM legacy_model_keys WHERE key_id=?",(key,))
                self.db._audit_in_connection(conn,owner,"model_group.migrate","model_group",str(group),
                        {"keys":ids,"model_count":len(models),"version":22},"")

    def inference_allowed(self,key_id):
        with self.db.connect() as conn:
            return conn.execute("SELECT 1 FROM key_inference_permissions WHERE key_id=?",(key_id,)).fetchone() is not None

    @staticmethod
    def assign(conn,owner,key_id,groups):
        if not isinstance(groups,list) or any(type(g) is not int or g<=0 for g in groups):
            raise ValueError("Select groups from this account.")
        groups=set(groups)
        if not conn.execute("SELECT 1 FROM router_keys WHERE user_id=? AND id=?",(owner,key_id)).fetchone():
            raise ValueError("Key does not belong to this account.")
        allowed={r[0] for r in conn.execute("SELECT id FROM model_groups WHERE user_id=?",(owner,))}
        if not groups <= allowed:
            raise ValueError("One of these groups is unavailable for this account.")
        conn.execute("DELETE FROM key_model_groups WHERE key_id=?",(key_id,))
        conn.executemany("INSERT INTO key_model_groups VALUES(?,?)",[(key_id,g) for g in groups])

    @staticmethod
    def checked(selection, choices):
        if not isinstance(selection,list) or any(not isinstance(entry,str) for entry in selection):
            raise ValueError("Choose a list of models.")
        allowed = {item.casefold() for item in choices}
        chosen = {item.casefold() for item in selection}
        if not chosen <= allowed:
            raise ValueError("A selected model is no longer available. Refresh the list.")
        return sorted(chosen)

    def annotate_keys(self,owner,keys):
        by_id = {k["id"]:k for k in keys}
        with self.db.connect() as conn:
            rows = conn.execute("""SELECT k.id,a.selection,p.key_id,g.name
                FROM router_keys k LEFT JOIN key_model_access a ON a.key_id=k.id
                LEFT JOIN key_inference_permissions p ON p.key_id=k.id
                LEFT JOIN key_model_groups x ON x.key_id=k.id
                LEFT JOIN model_groups g ON x.group_id=g.id AND g.user_id=k.user_id
                WHERE k.user_id=? ORDER BY k.id,g.name""",(owner,)).fetchall()
        for key, selection, enabled, name in rows:
            item = by_id.get(key)
            if item is None:
                continue
            if "model_groups" not in item:
                item.update(inference_enabled=enabled is not None, model_groups=[],
                            individual_count=len(json.loads(selection or "[]") or []))
            if name is not None:
                item["model_groups"].append(name)

    def groups(self,owner):
        with self.db.connect() as conn:
            rows=conn.execute("""SELECT g.id,g.name,g.models,count(k.id) AS key_count
                FROM model_groups g LEFT JOIN key_model_groups a ON g.id=a.group_id
                LEFT JOIN router_keys k ON a.key_id=k.id AND k.user_id=g.user_id
                AND k.active=1 AND (k.expires_at IS NULL OR k.expires_at>?)
                WHERE g.user_id=? GROUP BY g.id ORDER BY g.name""",(time.time(),owner)).fetchall()
        return [dict(row,models=json.loads(row["models"])) for row in rows]

    def update_group(self,owner,actor,group_id,body,choices):
        name=body.get("name")
        if not isinstance(name,str) or not 1<=len(name.strip())<=80:
            raise ValueError("Enter a group name of up to 80 characters.")
        name=name.strip()
        models=self.checked(body.get("models"),choices)
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if conn.execute("SELECT 1 FROM model_groups WHERE user_id=? AND name=? AND id<>?",
                            (owner,name,group_id or 0)).fetchone():
                raise ValueError("This group name is already in use.")
            if group_id is None:
                group_id=conn.execute("INSERT INTO model_groups(user_id,name,models) VALUES(?,?,?)",
                                      (owner,name,json.dumps(models))).lastrowid
            elif not conn.execute("UPDATE model_groups SET name=?,models=? WHERE user_id=? AND id=?",
                                  (name,json.dumps(models),owner,group_id)).rowcount:
                raise KeyError("Group not found.")
            self.db._audit_in_connection(conn,actor,"model_group.save","model_group",str(group_id),
                                        {"owner":owner,"name":name,"models":models},"")
        return group_id

    def delete_group(self,owner,actor,group_id):
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if not conn.execute("DELETE FROM model_groups WHERE id=? AND user_id=?",(group_id,owner)).rowcount:
                raise KeyError("Group not found.")
            conn.execute("DELETE FROM key_model_groups WHERE group_id=?",(group_id,))
            self.db._audit_in_connection(conn,actor,"model_group.delete","model_group",str(group_id),{"owner":owner},"")

    def access(self, key_id):
        with self.db.connect() as conn:
            rows=conn.execute("""SELECT a.selection,a.include_global,g.id,g.models
                FROM router_keys k LEFT JOIN key_model_access a ON a.key_id=k.id
                LEFT JOIN key_model_groups x ON x.key_id=k.id
                LEFT JOIN model_groups g ON x.group_id=g.id AND g.user_id=k.user_id
                WHERE k.id=? ORDER BY g.id""",(key_id,)).fetchall()
        direct=(json.loads(rows[0][0] or "[]") or []) if rows else []
        effective=set(direct)
        groups=[]
        for row in rows:
            if row[2] is not None:
                groups.append(row[2])
                effective.update(json.loads(row[3]))
        return {"models":sorted(effective),"direct":direct,"group_ids":groups,
                "include_global":bool(rows and rows[0][1])}

    def save(self,key_id,selection,include_global,choices,groups=None):
        if type(include_global) is not bool:
            raise ValueError("Include shared models must be on or off.")
        # Older clients can explicitly select all current entries. Do not
        # grant future models as a side effect.
        selected=self.checked(choices if selection is None else selection,choices)
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            if groups is not None:
                owner=conn.execute("SELECT user_id FROM router_keys WHERE id=?",(key_id,)).fetchone()[0]
                self.assign(conn,owner,key_id,groups)
            conn.execute("INSERT OR REPLACE INTO key_model_access VALUES (?,?,?)",
                         (key_id,json.dumps(selected),int(include_global)))
            conn.execute("DELETE FROM legacy_model_keys WHERE key_id=?",(key_id,))
        return self.access(key_id)

    def link_model(self, owner, key_id, model, enabled):
        """Edit one direct grant without overwriting concurrent grants or groups."""
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            row=conn.execute("""SELECT a.selection,COALESCE(a.include_global,0)
                FROM router_keys k LEFT JOIN key_model_access a ON k.id=a.key_id
                WHERE k.user_id=? AND k.id=? AND k.active=1 AND (k.expires_at IS NULL OR k.expires_at>?)
                AND NOT EXISTS(SELECT 1 FROM removed_router_keys WHERE key_id=k.id)""",
                (owner,key_id,time.time())).fetchone()
            if not row:
                raise ValueError("Choose an active key on this account.")
            direct=set(json.loads(row[0] or "[]") or [])
            (direct.add if enabled else direct.discard)(model.casefold())
            conn.execute("INSERT OR REPLACE INTO key_model_access VALUES (?,?,?)",
                         (key_id,json.dumps(sorted(direct)),row[1]))
            conn.execute("DELETE FROM legacy_model_keys WHERE key_id=?",(key_id,))
        return self.access(key_id)

    def playground_credentials(self, owner, model, selected=None):
        for item in self.db.list_router_keys(owner):
            if selected is not None and str(item["id"]) != selected:
                continue
            if not item["active"] or not item["recoverable"]:
                continue
            if item["access_scope"] != "full" and not self.inference_allowed(item["id"]):
                continue
            if str(model).casefold() in self.access(item["id"])["models"]:
                return self.db.reveal_router_key(owner,item["id"])["router_key"]
        raise ValueError("Choose an active inference key with access to this model.")

    def allow_model_for_active_keys(self,owner_id,model_id):
        model=model_id.casefold()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows=conn.execute("""SELECT k.id,a.selection,COALESCE(a.include_global,0)
                FROM router_keys k LEFT JOIN key_model_access a ON k.id=a.key_id
                WHERE k.user_id=? AND k.active=1 AND (k.expires_at IS NULL OR k.expires_at>?)""",
                (owner_id,time.time())).fetchall()
            updated=0
            for key,selection,shared in rows:
                direct=json.loads(selection or "[]") or []
                if model not in direct:
                    conn.execute("INSERT OR REPLACE INTO key_model_access VALUES(?,?,?)",
                                (key,json.dumps(sorted(direct+[model])),shared))
                    updated+=1
        return updated

    def global_rows(self):
        with self.db.connect() as conn:
            rows = conn.execute("""SELECT g.public_id,g.owner_id,g.router_id,r.display_name,r.bindings_json,r.cloud_exposed
                FROM global_model_routes g JOIN model_routers r ON g.router_id=r.id AND g.owner_id=r.user_id
                JOIN users u ON u.id=r.user_id WHERE r.enabled=1 AND u.active=1 ORDER BY g.public_id""").fetchall()
        return [dict(row) for row in rows]

    def publish(self, owner_id, router_id, publish):
        with self.db.connect() as conn:
            row = conn.execute("SELECT public_id,enabled FROM model_routers WHERE id=? AND user_id=?",(router_id,owner_id)).fetchone()
            if not row:
                raise KeyError("Saved router model not found.")
            if publish:
                if not row["enabled"]:
                    raise ValueError("Enable this router model before sharing it.")
                previous = conn.execute("SELECT router_id FROM global_model_routes WHERE public_id=?", (row["public_id"],)).fetchone()
                if previous and previous[0] != router_id:
                    raise ValueError("That global model name is in use.")
            conn.execute("DELETE FROM global_model_routes WHERE router_id=?",(router_id,))
            if publish:
                conn.execute("INSERT INTO global_model_routes VALUES (?,?,?)",(row["public_id"],owner_id,router_id))
