import json, logging, math, os, re
from concurrent.futures import ThreadPoolExecutor
from typing import Literal
import httpx
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from .auth import current
from .db import Memory, Message, Session, User, now

OLLAMA = os.getenv("OLLAMA_URL", "http://127.0.0.1:11434")
MODEL = os.getenv("EMBED_MODEL", "nomic-embed-text")
MIN_SCORE = float(os.getenv("MEMORY_MIN_SCORE", "0.55"))
Category = Literal["profile", "episodic", "knowledge"]
log = logging.getLogger("jarvis.memory")
router = APIRouter(prefix="/api/memories")

class Create(BaseModel):
    content: str = Field(min_length=1, max_length=1000, pattern=r"\S")
    category: Category = "profile"
    importance: int = Field(3, ge=1, le=5)

class Edit(BaseModel):
    content: str | None = Field(None, min_length=1, max_length=1000, pattern=r"\S")
    category: Category | None = None
    importance: int | None = Field(None, ge=1, le=5)
    confidence: float | None = Field(None, ge=0, le=1)

def embed(text):
    """Returns None on any failure, so memory never breaks chat."""
    try:
        r = httpx.post(f"{OLLAMA}/api/embed", json={"model": MODEL, "input": text}, timeout=30)
        r.raise_for_status()
        return r.json()["embeddings"][0]
    except Exception as e:
        log.warning("Embedding failed: %s", type(e).__name__)

TRUSTED = 0.7  # below this a memory is shown to the user but never to the model
HEDGE = re.compile(r"\b(maybe|might|perhaps|probably|i think|not sure)\b", re.I)
SKIP = re.compile(r"\b(lol|haha|jk|just kidding|hypothetically|imagine|suppose|pretend|what if|if i|today|right now|tonight)\b", re.I)
NO_SAVE = re.compile(r"\b(don'?t|do not) remember (this|that)\b", re.I)
worker, blocked = ThreadPoolExecutor(max_workers=1), set()

def cosine(a, b):
    return sum(x * y for x, y in zip(a, b)) / (math.hypot(*a) * math.hypot(*b) or 1)

def vector_for(content):
    v = embed("search_document: " + content)
    return (json.dumps(v), MODEL) if v else (None, None)

def view(m):
    return {k: getattr(m, k) for k in ("id", "content", "category", "importance", "confidence", "conflicts_with",
                                       "source_conversation_id", "created_at", "updated_at")}

def mine(user_id, limit=500):
    with Session() as db:
        return list(db.scalars(select(Memory).where(Memory.user_id == user_id).order_by(Memory.updated_at.desc()).limit(limit)))

norm = lambda s: " ".join(s.lower().split()).rstrip(".!")

def save(user_id, body, source=None, message_id=None, confidence=0.95, conflicts=None):
    vector, model = vector_for(body.content)  # network call stays outside the transaction
    with Session.begin() as db:
        for m in db.scalars(select(Memory).where(Memory.user_id == user_id)):
            if norm(m.content) == norm(body.content):  # repeated evidence raises confidence
                m.confidence = max(confidence, min(0.95, m.confidence + 0.1))
                return view(m)
        m = Memory(user_id=user_id, content=body.content.strip(), category=body.category, importance=body.importance,
                   confidence=confidence, conflicts_with=conflicts, source_conversation_id=source,
                   source_message_id=message_id, vector=vector, embed_model=model)
        db.add(m)
        db.flush()
        return view(m)

def command(user_id, cid, message, previous, current_id):
    """Memory commands get a fixed reply from the app, not from the model."""
    text = message.strip().rstrip(".!?")
    last = previous.id if previous else None
    if found := re.match(r"(?:please )?remember(?: this| that)?(?:\s*:| that\b| (?=my |i ))\s*(.{3,1000})", text, re.I | re.S):
        save(user_id, Create(content=found[1].strip()), cid, current_id)
        return "Saved to memory."
    if re.fullmatch(r"(?:please )?remember (?:this|that)", text, re.I):
        if not previous:
            return "Tell me what to remember, for example “remember that …”."
        save(user_id, Create(content=previous.content[:1000]), cid, previous.id)
        return f"Saved to memory: {previous.content[:200]}"
    if NO_SAVE.search(text):
        blocked.add(last)
        with Session.begin() as db:
            for m in db.scalars(select(Memory).where(Memory.user_id == user_id, Memory.source_message_id == last)):
                db.delete(m)
        return "Understood. I won’t keep that."
    if re.search(r"what do you (remember|know) about me", text, re.I):
        rows = sorted(mine(user_id), key=lambda m: -m.importance)[:20]
        return "\n".join(f"- #{m.id} {m.content}" + ("" if m.confidence >= TRUSTED else " (unconfirmed)") for m in rows) or "I have nothing stored about you."
    forget = re.fullmatch(r"(?:please )?forget (this|that|#\d+|(?:about|that|my) .+)", text, re.I)
    change = re.match(r"(?:please )?update (?:this |that )?memory(?: #(\d+))?\s*:\s*(.{3,1000})", text, re.I | re.S)
    if not forget and not change:
        return None
    rows = mine(user_id)
    target = forget[1] if forget else (f"#{change[1]}" if change[1] else "this")
    if target.startswith("#"):
        hits = [m for m in rows if m.id == int(target[1:])]
    elif target.lower() in ("this", "that"):
        hits = [m for m in rows if last and m.source_message_id == last]
    else:
        words = set(re.findall(r"\w{3,}", target.lower())) - {"about", "that", "the"}
        hits = [m for m in rows if words and words <= set(re.findall(r"\w{3,}", m.content.lower()))]
    if len(hits) != 1:
        options = "\n".join(f"- #{m.id} {m.content[:100]}" for m in (hits or rows)[:8])
        how = "forget #<number>" if forget else "update memory #<number>: new text"
        return f"Which one? Nothing was changed. Say “{how}”.\n{options}" if options else "I have no matching memory."
    if forget:
        with Session.begin() as db:
            db.delete(db.get(Memory, hits[0].id))
        return f"Forgotten: {hits[0].content[:200]}"
    vector, model = vector_for(change[2])
    with Session.begin() as db:
        m = db.get(Memory, hits[0].id)
        m.content, m.vector, m.embed_model, m.confidence, m.conflicts_with, m.updated_at = change[2].strip(), vector, model, 0.95, None, now()
    return "Memory updated."

def recall(user, cid, message, regenerate):
    """Returns (memories for the model, fixed reply or None)."""
    with Session() as db:
        said = list(db.scalars(select(Message).where(Message.conversation_id == cid, Message.role == "user")
                               .order_by(Message.id.desc()).limit(2)))
    if not regenerate and (reply := command(user.id, cid, message, said[1] if len(said) > 1 else None, said[0].id)):
        return [], reply
    if not user.memory_recall:
        return [], None
    rows = [m for m in mine(user.id) if m.confidence >= TRUSTED and m.vector and m.embed_model == MODEL]
    if not rows or not (query := embed("search_query: " + message[:2000])):
        return [], None
    scored = []
    for m in rows:
        v = json.loads(m.vector)
        if len(v) == len(query) and (score := cosine(query, v)) >= MIN_SCORE:
            scored.append((score + 0.02 * m.importance, m.content))
    return [c for _, c in sorted(scored, reverse=True)[:5]], None

PROMPT = """Extract lasting facts about the user from their message: preferences, project decisions, milestones, long-term goals.
Ignore jokes, hypotheticals, passing states and questions. Never add anything the message does not say.
Reply as JSON: {"memories":[{"content":"...","category":"profile|episodic|knowledge","quote":"exact words from the message",
"explicit":true if stated outright else false,"importance":1-5,"conflicts_with":id of a contradicted existing memory or null}]}"""

def extract(user_id, model, cid):
    try:
        with Session() as db:
            user = db.get(User, user_id)
            said = db.scalar(select(Message).where(Message.conversation_id == cid, Message.role == "user").order_by(Message.id.desc()))
        if not user or not user.memory_auto or not said:
            return
        text = said.content
        if len(text) < 15 or text.rstrip().endswith("?") or SKIP.search(text) or NO_SAVE.search(text) or re.match(r"\s*(please )?(remember|forget|update)\b", text, re.I):
            return
        known = {m.id: m.content for m in mine(user_id, 20)}
        r = httpx.post(f"{OLLAMA}/api/chat", timeout=180, json={"model": model, "stream": False, "think": False, "format": "json",
                       "messages": [{"role": "system", "content": PROMPT},
                                    {"role": "user", "content": json.dumps({"existing": known, "message": text[:4000]})}]})
        r.raise_for_status()
        for item in json.loads(r.json()["message"]["content"])["memories"][:3]:
            quote = str(item.get("quote", ""))
            if not quote or norm(quote) not in norm(text) or said.id in blocked:  # no evidence, no memory
                continue
            conflict = item.get("conflicts_with") if item.get("conflicts_with") in known else None
            sure = 0.85 if item.get("explicit") is True and not HEDGE.search(text) else 0.5
            body = Create(content=str(item["content"])[:1000], category=item["category"], importance=item.get("importance", 3))
            save(user_id, body, cid, said.id, min(sure, 0.5) if conflict else sure, conflict)
    except Exception as e:
        log.warning("Extraction failed: %s", type(e).__name__)

def find(db, mid, user):
    if not (m := db.get(Memory, mid)) or m.user_id != user.id:
        raise HTTPException(404, "Memory not found")
    return m

@router.get("")
def list_all(q: str = "", category: str = "", user=Depends(current)):
    query = select(Memory).where(Memory.user_id == user.id).order_by(Memory.updated_at.desc())
    if q:
        query = query.where(Memory.content.contains(q, autoescape=True))
    if category:
        query = query.where(Memory.category == category)
    with Session() as db:
        return [view(m) for m in db.scalars(query)]

@router.post("", status_code=201)
def create(body: Create, user=Depends(current)):
    return save(user.id, body)

@router.post("/reindex")
def reindex(user=Depends(current)):
    """Re-embed rows that have no vector or were made with another model."""
    done = failed = 0
    for row in [m for m in mine(user.id) if m.embed_model != MODEL][:100]:
        vector, model = vector_for(row.content)
        if not vector:
            failed += 1
            break
        with Session.begin() as db:
            if (m := db.get(Memory, row.id)) and m.content == row.content:
                m.vector, m.embed_model = vector, model
                done += 1
    return {"indexed": done, "failed": failed}

@router.patch("/{mid}")
def edit(mid: int, body: Edit, user=Depends(current)):
    with Session() as db:
        old = find(db, mid, user).content
    changed = body.content is not None and body.content != old
    vectors = vector_for(body.content) if changed else None
    with Session.begin() as db:
        m = find(db, mid, user)
        for key, value in body.model_dump(exclude_none=True).items():
            setattr(m, key, value)
        if vectors:
            m.vector, m.embed_model = vectors
        if body.confidence is not None and body.confidence >= TRUSTED:
            m.conflicts_with = None
        m.updated_at = now()
        return view(m)

@router.delete("/{mid}", status_code=204)
def remove(mid: int, user=Depends(current)):
    with Session.begin() as db:
        db.delete(find(db, mid, user))
