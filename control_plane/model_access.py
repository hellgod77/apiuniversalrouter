"""Model allowances for Tank-issued keys and shared router aliases."""
import json


class ModelAccess:
    def __init__(self, database):
        self.db = database
        with database.connect() as conn:
            conn.executescript("""
                CREATE TABLE IF NOT EXISTS key_model_access (
                    key_id INTEGER PRIMARY KEY, selection TEXT NOT NULL, include_global INTEGER NOT NULL,
                    FOREIGN KEY(key_id) REFERENCES router_keys(id) ON DELETE CASCADE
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

    def inference_allowed(self,key_id):
        with self.db.connect() as conn:
            return conn.execute("SELECT 1 FROM key_inference_permissions WHERE key_id=?",(key_id,)).fetchone() is not None

    def access(self, key_id):
        with self.db.connect() as conn:
            row = conn.execute("SELECT selection,include_global FROM key_model_access WHERE key_id=?", (key_id,)).fetchone()
        if row is None:
            return {"models": None, "include_global": True}
        return {"models":json.loads(row["selection"]), "include_global":bool(row["include_global"])}

    def save(self, key_id, selection, include_global, choices):
        if type(include_global) is not bool:
            raise ValueError("Include global models must be on or off.")
        if selection is not None:
            if not isinstance(selection,list) or any(not isinstance(entry,str) for entry in selection):
                raise ValueError("Select all models or a list of models.")
            allowed = {item.casefold() for item in choices}
            selection = sorted({item.casefold() for item in selection})
            if not set(selection) <= allowed:
                raise ValueError("One of the selected models is no longer available.")
        with self.db.connect() as conn:
            conn.execute("INSERT OR REPLACE INTO key_model_access VALUES (?,?,?)",
                         (key_id,json.dumps(selection),int(include_global)))
        return self.access(key_id)

    def allow_model_for_active_keys(self, owner_id, model_id):
        model = model_id.casefold()
        with self.db.connect() as conn:
            conn.execute("BEGIN IMMEDIATE")
            rows = conn.execute("""SELECT a.key_id,a.selection FROM key_model_access a
                JOIN router_keys k ON a.key_id=k.id WHERE k.user_id=? AND k.active=1""",(owner_id,)).fetchall()
            updated = 0
            for row in rows:
                selection = json.loads(row["selection"])
                if selection is not None and model not in selection:
                    conn.execute("UPDATE key_model_access SET selection=? WHERE key_id=?",
                                 (json.dumps(sorted([*selection,model])),row["key_id"]))
                    updated += 1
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
