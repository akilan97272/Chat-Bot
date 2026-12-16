"""Runs the real backend against a stand-in Ollama, using a temporary database."""
import json, os, sqlite3, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import httpx

class Fake(BaseHTTPRequestHandler):
    def log_message(self, *a): pass
    def do_POST(self):
        asked = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["messages"]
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
env = {**os.environ, "APP_PASSWORD": "t", "DATABASE_PATH": str(db), "OLLAMA_URL": f"http://127.0.0.1:{fake.server_port}"}
URL, AUTH = "http://127.0.0.1:8765", {"Authorization": "Bearer t"}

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
    c = httpx.Client(base_url=URL, headers=AUTH, timeout=20)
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
    c = httpx.Client(base_url=URL, headers=AUTH, timeout=20)
    check("history survives restart", get(a)["title"] == "Renamed" and len(get(b)["messages"]) == 4)
    c.delete(f"/api/conversations/{b}")
    left = sqlite3.connect(db).execute("select count(*) from messages where conversation_id=?", (b,)).fetchone()[0]
    check("delete removes its messages", left == 0 and c.get(f"/api/conversations/{b}").status_code == 404)
finally:
    server.terminate()
sys.exit(check.failed)
