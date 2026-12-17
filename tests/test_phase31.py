"""Runs the real backend against a stand-in Ollama, using a temporary database."""
import json, os, sqlite3, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import httpx

class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_GET(self):
        self.send_response(200); self.end_headers()
        self.wfile.write(b'{"models":[{"name":"m"}]}')
    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        if self.path == "/api/embed":  # crude word-overlap vectors; "boom" simulates a failure
            words = body["input"].split(":", 1)[1].lower().replace("?", "").split()
            vector = [float(w in words) for w in ("tea", "python", "drink", "code")]
            self.send_response(500 if "boom" in words else 200); self.end_headers()
            self.wfile.write(json.dumps({"embeddings": [vector]}).encode())
            return
        asked = body["messages"]
        if body.get("format") == "json":
            said = json.loads(asked[1]["content"])
            text, known = said["message"], list(said["existing"])
            found = []
            if "prefer" in text:
                found = [{"content": text, "category": "profile", "quote": text, "explicit": "maybe" not in text,
                          "conflicts_with": int(known[0]) if "instead" in text else None},
                         {"content": "invented", "category": "profile", "quote": "never said this", "explicit": True}]
            self.send_response(200); self.end_headers()
            self.wfile.write(json.dumps({"message": {"content": json.dumps({"memories": found})}}).encode())
            return
        self.send_response(200); self.end_headers()
        slow = asked[-1]["content"] == "slow"
        try:
            for i in range(100 if slow else 1):
                text = "tick " if slow else "seen:" + "|".join(m["content"] for m in asked[1:])
                self.wfile.write((json.dumps({"message": {"content": text}}) + "\n").encode()); self.wfile.flush()
                if slow: time.sleep(0.1)
        except OSError: pass

fake = ThreadingHTTPServer(("127.0.0.1", 0), Fake)
threading.Thread(target=fake.serve_forever, daemon=True).start()
db = Path(tempfile.mkdtemp()) / "jarvis.db"
env = {**os.environ, "APP_PASSWORD": "t", "REGISTRATION": "open", "COOKIE_SECURE": "false", "RATE_LIMIT_ATTEMPTS": "30", "DATABASE_PATH": str(db), "OLLAMA_URL": f"http://127.0.0.1:{fake.server_port}"}
URL, H = "http://127.0.0.1:8765", {"X-Requested-With": "jarvis"}
old = sqlite3.connect(db)  # a Phase 2 database with one conversation
old.executescript("""
create table conversations(id varchar(32) primary key, title varchar(120), model varchar(200), created_at float, updated_at float);
create table messages(id integer primary key autoincrement, conversation_id varchar(32) references conversations(id) on delete cascade,
  role varchar(10), content text, partial boolean, created_at float);
insert into conversations values('old','Legacy','m',1,1);
insert into messages values(1,'old','user','keep me',0,1);
""")
old.commit(); old.close()

def signup(name, **extra):
    client = httpx.Client(base_url=URL, headers=H, timeout=20)
    r = client.post("/api/auth/register", json={"username": name, "email": name + "@x.io", "display_name": name, "password": "long-password-1", **extra})
    if r.status_code == 201:
        client.headers["X-CSRF-Token"] = r.json()["csrf"]
    return client, r

def start():
    p = subprocess.Popen([sys.executable, "-m", "uvicorn", "app.main:app", "--app-dir", str(Path(__file__).parents[1] / "backend"),
                          "--port", "8765", "--log-level", "warning"], env=env)
    for _ in range(100):
        try: httpx.get(URL + "/api/health"); return p
        except httpx.HTTPError: time.sleep(0.1)
    raise SystemExit("server did not start")

def check(name, ok):
    print("PASS" if ok else "FAIL", name)
    if not ok: check.failed = True
check.failed = False

server = start()
try:
    check("first account needs the setup code", signup("eve")[1].status_code == 403)
    c, r = signup("admin", setup_code="t")
    check("first account is admin, cookie is HttpOnly", r.json()["role"] == "admin" and "HttpOnly" in r.headers["set-cookie"])
    check("Phase 2 data migrated to admin", c.get("/api/conversations/old").json()["messages"][0]["content"] == "keep me")
    check("backup written", len(list(db.parent.glob("backups/*.pre-3.3.1-*.db"))) == 1)
    other, r = signup("bob")
    check("later accounts are normal users", r.json()["role"] == "user")
    check("duplicate rejected", signup("bob")[1].status_code == 409)
    check("password stored as Argon2id", sqlite3.connect(db).execute("select password_hash from users").fetchone()[0].startswith("$argon2id$"))
    check("other user cannot read, rename, delete or chat", other.get("/api/conversations").json() == [] and
          [other.get("/api/conversations/old").status_code, other.patch("/api/conversations/old", json={"title": "x"}).status_code,
           other.delete("/api/conversations/old").status_code,
           other.post("/api/chat", json={"conversation_id": "old", "model": "m", "content": "hi"}).status_code] == [404] * 4)
    check("CSRF token required", httpx.post(URL + "/api/conversations", cookies=c.cookies).status_code == 403)
    c.patch("/api/auth/me", json={"assistant_name": "FRIDAY"})
    check("assistant name is per user", c.get("/api/auth/me").json()["assistant_name"] == "FRIDAY" and other.get("/api/auth/me").json()["assistant_name"] is None)
    other.post("/api/auth/logout")
    check("logout ends the session", other.get("/api/auth/me").status_code == 401)
    c.delete("/api/conversations/old")
    check("authentication on every conversation route", all(httpx.request(m, URL + p).status_code == 401 for m, p in
          [("GET", "/api/conversations"), ("POST", "/api/conversations"), ("GET", "/api/conversations/x"),
           ("PATCH", "/api/conversations/x"), ("DELETE", "/api/conversations/x"), ("POST", "/api/chat")]))
    a, b = (c.post("/api/conversations").json()["id"] for _ in range(2))
    check("create with unique ids", a != b)
    say = lambda cid, **kw: c.post("/api/chat", json={"conversation_id": cid, "model": "m", **kw})
    get = lambda cid: c.get(f"/api/conversations/{cid}").json()
    say(a, content="alpha"); say(b, content="beta")
    check("messages persisted", [m["role"] for m in get(a)["messages"]] == ["user", "assistant"])
    check("automatic title", get(a)["title"] == "alpha")
    check("no leakage between conversations", get(b)["messages"][1]["content"] == "seen:beta")
    say(a, regenerate=True)
    check("regenerate replaces the reply", len(get(a)["messages"]) == 2)
    c.patch(f"/api/conversations/{a}", json={"title": "Renamed"})
    check("rename", get(a)["title"] == "Renamed")
    with c.stream("POST", "/api/chat", json={"conversation_id": b, "model": "m", "content": "slow"}) as r:
        for n, _ in enumerate(r.iter_lines()):
            if n > 5: break
    time.sleep(1)
    last = get(b)["messages"][-1]
    check("interrupted reply kept as partial", last["partial"] and 0 < last["content"].count("tick") < 100)
    server.terminate(); server.wait(); server = start()
    check("history survives restart", get(a)["title"] == "Renamed" and len(get(b)["messages"]) == 4)
    c.delete(f"/api/conversations/{b}")
    left = sqlite3.connect(db).execute("select count(*) from messages where conversation_id=?", (b,)).fetchone()[0]
    check("delete removes its messages", left == 0 and c.get(f"/api/conversations/{b}").status_code == 404)
    used = lambda client, cid, text: client.post("/api/chat", json={"conversation_id": cid, "model": "m", "content": text})
    check("remember command saves and is retrieved", 'Saved to memory' in used(c, a, "remember that I drink tea").text and len(c.get("/api/memories").json()) == 1)
    used(c, a, "Remember that I drink tea")
    check("exact duplicate not saved twice", len(c.get("/api/memories").json()) == 1)
    check("unrelated message gets no memory", '"memories"' not in used(c, a, "python code").text)
    mallory = signup("mallory")[0]
    mid = c.get("/api/memories").json()[0]["id"]
    mc = mallory.post("/api/conversations").json()["id"]
    check("memories isolated between users", mallory.get("/api/memories").json() == [] and '"memories"' not in used(mallory, mc, "what do I drink tea").text
          and mallory.patch(f"/api/memories/{mid}", json={"content": "x"}).status_code == 404 and mallory.delete(f"/api/memories/{mid}").status_code == 404)
    c.patch(f"/api/memories/{mid}", json={"content": "I write python code"})
    check("edited memory is re-indexed", "I write python code" in used(c, a, "python code").text)
    r = used(c, a, "boom python")
    check("embedding failure does not break chat", r.status_code == 200 and '"done"' in r.text)
    c.delete(f"/api/memories/{mid}")
    check("deleted memory not retrieved", '"memories"' not in used(c, a, "python code").text)
    mems = lambda: c.get("/api/memories").json()
    def auto(text):
        used(c, a, text); time.sleep(0.6)
    for x in mems(): c.delete(f"/api/memories/{x['id']}")
    auto("I prefer dark themes in my editor")
    first = mems()
    check("automatic extraction, no unsupported facts", len(first) == 1 and first[0]["confidence"] == 0.85)
    auto("I prefer dark themes in my editor")
    check("duplicate raises confidence only", len(mems()) == 1 and mems()[0]["confidence"] == 0.95)
    auto("I prefer light themes instead now")
    clash = [x for x in mems() if x["conflicts_with"]]
    check("contradiction held as unconfirmed", len(clash) == 1 and clash[0]["confidence"] == 0.5 and len(mems()) == 2)
    auto("haha I prefer being paid in biscuits")
    check("jokes ignored", len(mems()) == 2)
    used(c, a, "don't remember this")
    used(c, a, "remember that my editor theme is dark")
    ask = used(c, a, "forget about themes").text
    check("ambiguous forget changes nothing", "Which one" in ask and len(mems()) == 3)
    target = mems()[0]["id"]
    used(c, a, f"update memory #{target}: my editor theme is solarized")
    check("update by command", any("solarized" in x["content"] for x in mems()))
    used(c, a, f"forget #{target}")
    check("forget by command", len(mems()) == 2)
    used(c, a, "remember that my keyboard is mechanical"); used(c, a, "forget that")
    check("forget that after remember that", len(mems()) == 2)
    check("remembered list", "dark themes" in used(c, a, "what do you remember about me?").text)
    c.patch("/api/auth/me", json={"memory_auto": False, "memory_recall": False})
    auto("I prefer tabs over spaces always")
    check("preferences enforced", len(mems()) == 2 and '"memories"' not in used(c, a, "python code tea").text)
    used(c, a, "remember that I drink tea")
    check("explicit command works with auto off", len(mems()) == 3)
    check("reindex endpoint", c.post("/api/memories/reindex").json() == {"indexed": 0, "failed": 0})
    ent = lambda n: c.post("/api/graph/entities", json={"name": n, "type": "thing", "source_conversation_id": a}).json()["id"]
    one, two = ent("JARVIS"), ent("FastAPI")
    link = c.post("/api/graph/relationships", json={"source_id": one, "type": "uses", "target_id": two}).json()["id"]
    c.patch(f"/api/graph/relationships/{link}", json={"source_id": one, "type": "built_with", "target_id": two})
    check("graph create and update", c.get("/api/graph").json()["relationships"][0]["type"] == "built_with")
    check("graph isolation", mallory.get("/api/graph").json()["entities"] == [] and mallory.delete(f"/api/graph/entities/{one}").status_code == 404
          and mallory.post("/api/graph/relationships", json={"source_id": one, "type": "x", "target_id": two}).status_code == 404)
    c.delete(f"/api/graph/entities/{two}")
    check("no orphan relationships", c.get("/api/graph").json()["relationships"] == [])
    raw = sqlite3.connect(db)
    try:
        raw.execute("update users set role='user' where username='admin'"); blocked = False
    except sqlite3.IntegrityError:
        blocked = True
    raw.close()
    check("database itself protects last admin", blocked)
    check("liveness", httpx.get(URL + "/api/health/live").status_code == 200)
    check("unknown model rejected", say(a, content="x") .status_code == 200 and
          c.post("/api/chat", json={"conversation_id": a, "model": "nope", "content": "x"}).status_code == 400)
    check("health reports dependencies", c.get("/api/health").json() == {"backend": True, "database": True, "ollama": True})
    def login(name, pw="long-password-1"):
        x = httpx.Client(base_url=URL, headers=H, timeout=20)
        r = x.post("/api/auth/login", json={"username": name, "password": pw})
        if r.status_code == 200: x.headers["X-CSRF-Token"] = r.json()["csrf"]
        return x, r
    check("invalid credentials", login("bob", "wrong")[1].status_code == 401)
    bob, bob2 = login("bob")[0], login("bob")[0]
    check("non-admin and anonymous blocked", bob.get("/api/admin/users").status_code == 403 and httpx.get(URL + "/api/admin/users").status_code == 401)
    users = {u["username"]: u["id"] for u in c.get("/api/admin/users").json()}
    admin_url, bob_url = f"/api/admin/users/{users['admin']}", f"/api/admin/users/{users['bob']}"
    check("last admin protected", [c.patch(admin_url, json={"role": "user"}).status_code, c.patch(admin_url, json={"active": False}).status_code,
          c.delete(admin_url + "?confirm=admin").status_code] == [409] * 3)
    sid = [s["id"] for s in bob.get("/api/auth/sessions").json() if s["current"]][0]
    check("cannot revoke another user's session", c.delete(f"/api/auth/sessions/{sid}").status_code == 404)
    bob.delete("/api/auth/sessions/others")
    check("revoke other sessions", bob2.get("/api/auth/me").status_code == 401 and bob.get("/api/auth/me").status_code == 200)
    bob2 = login("bob")[0]
    bob.post("/api/auth/change-password", json={"current": "long-password-1", "new": "long-password-2"})
    check("password change ends other sessions", bob2.get("/api/auth/me").status_code == 401)
    c.patch(bob_url, json={"active": False})
    check("deactivation ends sessions and blocks login", bob.get("/api/auth/me").status_code == 401 and login("bob", "long-password-2")[1].status_code == 401)
    c.patch(bob_url, json={"active": True}); c.post(bob_url + "/reset-password", json={"password": "long-password-3"})
    bob, r = login("bob", "long-password-3")
    check("reactivation and password reset", r.status_code == 200)
    made = c.post("/api/admin/users", json={"username": "carol", "email": "c@x.io", "display_name": "C", "password": "long-password-1"})
    bob.post("/api/conversations")
    check("deletion needs confirmation", c.delete(bob_url).status_code == 400)
    c.delete(bob_url + "?confirm=bob")
    check("create and delete accounts, no orphans", made.status_code == 201 and bob.get("/api/auth/me").status_code == 401 and
          sqlite3.connect(db).execute("select count(*) from conversations where user_id=?", (users["bob"],)).fetchone()[0] == 0)
    login("admin")
    check("audit log written", {"account_deleted", "password_reset", "admin_login"} <= {x["action"] for x in c.get("/api/admin/audit-logs").json()})
    raw = sqlite3.connect(db); raw.execute("update sessions set expires_at=0"); raw.commit(); raw.close()
    check("expired session rejected", c.get("/api/auth/me").status_code == 401)
    check("rate limit with Retry-After", any(r.status_code == 429 and "retry-after" in r.headers for r in (login("zed")[1] for _ in range(35))))
    fake.shutdown(); fake.server_close()
    check("Ollama down: not ready but alive", httpx.get(URL + "/api/health/ready").status_code == 503 and httpx.get(URL + "/api/health/live").status_code == 200)
    root = Path(tempfile.mkdtemp()); (root / "old/models").mkdir(parents=True); (root / "old/models/blob").write_text("x")
    script = str(Path(__file__).parents[1] / "scripts/migrate_to_srv.sh")
    move = lambda: subprocess.run([script, str(db.parent), str(root / "old")], env={**os.environ, "SRV": str(root / "srv")}, capture_output=True, text=True)
    first, again = move(), move()
    check("/srv migration copies and verifies", first.returncode == 0 and (root / "srv/ollama/models/blob").exists() and (db.parent / "jarvis.db").exists())
    check("/srv migration refuses to overwrite", again.returncode != 0)
finally:
    server.terminate()
sys.exit(check.failed)
