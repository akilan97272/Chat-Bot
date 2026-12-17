import json
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from .auth import current
from .db import Conversation, Session

router = APIRouter(prefix="/api/conversations")

class Title(BaseModel):
    title: str = Field(min_length=1, max_length=120, pattern=r"\S")

def summary(c):
    return {"id": c.id, "title": c.title, "model": c.model, "updated_at": c.updated_at}

def find(db, cid, user):
    if not (c := db.get(Conversation, cid)) or c.user_id != user.id:
        raise HTTPException(404, "Conversation not found")
    return c

@router.get("")
def list_all(user=Depends(current)):
    with Session() as db:
        return [summary(c) for c in db.scalars(select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()))]

@router.post("", status_code=201)
def create(user=Depends(current)):
    with Session.begin() as db:
        c = Conversation(user_id=user.id)
        db.add(c)
        db.flush()
        return summary(c)

@router.get("/{cid}")
def get(cid: str, user=Depends(current)):
    with Session() as db:
        c = find(db, cid, user)
        return {**summary(c), "messages": [
            {"id": m.id, "role": m.role, "content": m.content, "partial": m.partial, "sources": json.loads(m.sources or "null"), "time": m.created_at * 1000}
            for m in c.messages if m.content]}

@router.patch("/{cid}")
def rename(cid: str, body: Title, user=Depends(current)):
    with Session.begin() as db:
        c = find(db, cid, user)
        c.title = body.title.strip()
        return summary(c)

@router.delete("/{cid}", status_code=204)
def delete(cid: str, user=Depends(current)):
    with Session.begin() as db:
        db.delete(find(db, cid, user))
