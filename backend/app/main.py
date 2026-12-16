import json, os, secrets
from pathlib import Path
from typing import Literal
import httpx
from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import conversations
from .db import Conversation, Message, Session, now

OLLAMA = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.getenv("DEFAULT_MODEL", "qwen3.5:2b")
PASSWORD = os.getenv("APP_PASSWORD", "")
NUM_CTX = int(os.getenv("NUM_CTX", "4096"))
SYSTEM = ("You are JARVIS, a personal AI companion. Be articulate, warm, calm and a little witty "
          "when it fits. Keep answers short unless depth is needed. Don't reintroduce yourself. "
          "You have no long-term memory yet; never claim to remember past conversations.")
if not PASSWORD:
    raise SystemExit("Set APP_PASSWORD before starting.")

app = FastAPI(title="JARVIS")
if origin := os.getenv("FRONTEND_ORIGIN"):
    app.add_middleware(CORSMiddleware, allow_origins=[origin], allow_methods=["*"], allow_headers=["*"])

def auth(authorization: str = Header("")):
    if not secrets.compare_digest(authorization.encode(), f"Bearer {PASSWORD}".encode()):
        raise HTTPException(401, "Wrong password")

class ChatRequest(BaseModel):
    conversation_id: str = Field(max_length=32)
    model: str = Field(min_length=1, max_length=200)
    content: str = Field("", max_length=20000)
    regenerate: bool = False  # answer the last user message again

def trim(messages):
    # Rough budget: about 3 characters per token, leaving room for the reply.
    budget, kept = NUM_CTX * 2, []
    for m in reversed(messages):
        budget -= len(m["content"])
        if budget < 0 and kept:
            break
        kept.append(m)
    return [{"role": "system", "content": SYSTEM}, *reversed(kept)]

app.include_router(conversations.router, dependencies=[Depends(auth)])

@app.get("/api/health")
async def health():
    try:
        async with httpx.AsyncClient(timeout=3) as c:
            (await c.get(f"{OLLAMA}/api/version")).raise_for_status()
        return {"backend": True, "ollama": True}
    except httpx.HTTPError:
        return {"backend": True, "ollama": False}

@app.get("/api/models", dependencies=[Depends(auth)])
async def models():
    try:
        async with httpx.AsyncClient(timeout=10) as c:
            r = await c.get(f"{OLLAMA}/api/tags")
            r.raise_for_status()
    except httpx.HTTPError:
        raise HTTPException(503, "Ollama is unreachable. Run `ollama serve`.")
    names = [m["name"] for m in r.json()["models"] if "embed" not in m["name"]]
    return {"models": names, "default": MODEL}

def prepare(req):
    """Save the user message and pick the row that will hold the reply."""
    with Session.begin() as db:
        c = conversations.find(db, req.conversation_id)
        rows = [r for r in c.messages if r.content]
        old = None
        if req.regenerate:
            if rows and rows[-1].role == "assistant":
                old = rows.pop()
            if not rows:
                raise HTTPException(400, "Nothing to regenerate")
        else:
            if not req.content.strip():
                raise HTTPException(422, "Message is empty")
            if not rows:
                c.title = " ".join(req.content.split())[:50]
                if c.title and len(req.content.strip()) > 50:
                    c.title += "…"
            rows.append(Message(conversation_id=c.id, role="user", content=req.content))
            db.add(rows[-1])
            db.flush()
        c.model, c.updated_at = req.model, now()
        if not old:
            old = Message(conversation_id=c.id, role="assistant", partial=True)
            db.add(old)
            db.flush()
        return [{"role": r.role, "content": r.content} for r in rows], old.id

def save(reply_id, content, partial):
    with Session.begin() as db:
        row = db.get(Message, reply_id)
        if not row:  # conversation was deleted mid-reply
            return
        if content:
            row.content, row.partial = content, partial
        elif not row.content:
            db.delete(row)

@app.post("/api/chat", dependencies=[Depends(auth)])
async def chat(req: ChatRequest):
    history, reply_id = prepare(req)
    def sse(data):
        return f"data: {json.dumps(data)}\n\n"
    async def generate():
        body = {"model": req.model, "messages": trim(history), "stream": True,
                "think": False, "options": {"num_ctx": NUM_CTX}}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(300, connect=5)) as c:
                async with c.stream("POST", f"{OLLAMA}/api/chat", json=body) as r:
                    if r.status_code != 200:
                        detail = (await r.aread()).decode(errors="replace")
                        yield sse({"error": f"Ollama error: {detail}"})
                        return
                    async for line in r.aiter_lines():
                        if not line:
                            continue
                        chunk = json.loads(line)
                        if "error" in chunk:
                            yield sse({"error": chunk["error"]})
                            return
                        if text := chunk.get("message", {}).get("content"):
                            yield sse({"text": text})
            yield sse({"done": True})
        except httpx.HTTPError as e:
            yield sse({"error": f"Lost connection to Ollama ({type(e).__name__})."})
    async def stream():
        parts, complete = [], False
        try:
            async for event in generate():
                data = json.loads(event[6:])
                parts.append(data.get("text", ""))
                if data.get("done"):
                    complete = True
                    save(reply_id, "".join(parts), False)  # saved before the client hears "done"
                yield event
        finally:  # also runs on stop, disconnect or error
            if not complete:
                save(reply_id, "".join(parts), True)
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

dist = Path(__file__).resolve().parents[2] / "frontend" / "dist"
if dist.is_dir():
    app.mount("/", StaticFiles(directory=dist, html=True))
