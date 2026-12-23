"""Named MCP tools backed by existing authorized read operations."""
import re

TOOLS = {
    "tool.expression": ("Python expression",("text",)),
    "media.view": ("Verify returned image",("request_id",)),
    "logs.explain": ("Explain error",("request_id",)),
    "status": ("Router health",()),
    "models.list": ("Saved models",()),
    "logs.detail": ("Request log",("request_id",)),
    "media.get": ("Retained image",("request_id","filename")),
    "keys.usage": ("API key usage",("key_id",)),
}


TOOL_TEMPLATES = {
    "tool.expression": ("prepare_text","Clean up text before passing it to a selected chat model."),
    "media.view": ("view_image","Read actual image pixels by Tank result ID. Compare with the prompt and report mismatches. Never regenerate."),
    "logs.explain": ("explain_error","Read the request log, explain the failure and suggest a correction without resubmitting."),
    "status": ("router_health", "Check the router when a client cannot connect or a service seems unavailable."),
    "models.list": ("list_saved_models", "Find a saved model and its capabilities before choosing a route."),
    "logs.detail": ("inspect_request", "Look up a completed or failed request by its Tank request ID."),
    "media.get": ("inspect_retained_image", "Retrieve a saved image by its Tank request ID and retained filename to inspect the actual output."),
    "keys.usage": ("check_key_usage", "Check reported usage and limits for a specific Tank API key ID."),
}


class ToolLibrary:
    def __init__(self, database):
        self.db = database
        with database.connect() as conn:
            conn.execute("""CREATE TABLE IF NOT EXISTS named_tools (
                owner_id INTEGER NOT NULL, name TEXT NOT NULL COLLATE NOCASE,
                operation TEXT NOT NULL, description TEXT NOT NULL,
                PRIMARY KEY(owner_id,name),
                FOREIGN KEY(owner_id) REFERENCES users(id) ON DELETE CASCADE
            )""")

            conn.execute("""CREATE TABLE IF NOT EXISTS tool_programs(owner INTEGER,name TEXT COLLATE NOCASE,expression TEXT,model TEXT,PRIMARY KEY(owner,name))""")

    def list(self, owner):
        with self.db.connect() as conn:
            rows = conn.execute("SELECT n.name,n.operation,n.description,p.expression,p.model AS llm_model FROM named_tools n LEFT JOIN tool_programs p ON n.name=p.name AND n.owner_id=p.owner WHERE n.owner_id=? ORDER BY n.name",(owner,)).fetchall()
        return [dict(row) for row in rows if row["operation"] in TOOLS]

    @staticmethod
    def validate(name, operation, description):
        if not re.fullmatch(r"[a-z][a-z0-9_]{1,39}",name):
            raise ValueError("Use 2–40 lowercase letters, numbers or underscores for the tool name.")
        if operation not in TOOLS:
            raise ValueError("Choose an available Tank operation.")
        if not description.strip() or len(description)>1000:
            raise ValueError("Describe when the tool should be called in up to 1000 characters.")
    def save(self, owner, name, operation, description,expression="",model=""):
        if operation=="tool.expression":
            from tool_program import evaluate
            evaluate(expression,"test")
            if not isinstance(model,str) or len(model)>240:raise ValueError("Choose a valid model.")
        self.validate(name, operation, description)
        with self.db.connect() as conn:
            conn.execute("DELETE FROM tool_programs WHERE owner=? AND name=?",(owner,name))
            if operation=="tool.expression":
                conn.execute("INSERT INTO tool_programs VALUES(?,?,?,?)",(owner,name,expression,model))
            conn.execute("INSERT OR REPLACE INTO named_tools VALUES (?,?,?,?)",
                         (owner,name,operation,description.strip()))

    def remove(self, owner, name):
        with self.db.connect() as conn:
            conn.execute("DELETE FROM tool_programs WHERE owner=? AND name=?",(owner,name))
            conn.execute("DELETE FROM named_tools WHERE owner_id=? AND name=?",(owner,name))

    def definitions(self, owner):
        rows = []
        for item in self.list(owner):
            title, fields = TOOLS[item["operation"]]
            schema = {"type":"object","additionalProperties":False,"required":list(fields),
                      "properties":{field:{"type":"string"} for field in fields}}
            if item.get("llm_model"):schema["properties"]["confirm_paid"]={"type":"boolean"}
            rows.append({"name":"tank_"+item["name"],"description":title+". "+item["description"],"inputSchema":schema})
        return rows

    def resolve(self, owner, name, args):
        if not isinstance(name,str) or not name.startswith("tank_"):
            return None
        for item in self.list(owner):
            if name != "tank_"+item["name"]:
                continue
            if item["operation"]=="tool.expression":
                return "tool.expression",{"item":item,"arguments":args}
            fields = TOOLS[item["operation"]][1]
            if set(args) != set(fields) or any(not isinstance(args[key],str) for key in fields):
                raise ValueError("Supply the declared tool inputs.")
            return ("logs.detail" if item["operation"]=="logs.explain" else item["operation"]),{"path":{key:args[key] for key in fields}}
        return None
