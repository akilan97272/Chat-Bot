from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select
from .db import Conversation, Session

router = APIRouter(prefix="/api/conversations")

class Title(BaseModel):
    title: str = Field(min_length=1, max_length=120, pattern=r"\S")

def summary(c):
    return {"id": c.id, "title": c.title, "model": c.model, "updated_at": c.updated_at}

def find(db, cid):
    if not (c := db.get(Conversation, cid)):
        raise HTTPException(404, "Conversation not found")
    return c

@router.get("")
def list_all():
    with Session() as db:
        return [summary(c) for c in db.scalars(select(Conversation).order_by(Conversation.updated_at.desc()))]

@router.post("", status_code=201)
def create():
    with Session.begin() as db:
        c = Conversation()
        db.add(c)
        db.flush()
        return summary(c)

@router.get("/{cid}")
def get(cid: str):
    with Session() as db:
        c = find(db, cid)
        return {**summary(c), "messages": [
            {"id": m.id, "role": m.role, "content": m.content, "partial": m.partial, "time": m.created_at * 1000}
            for m in c.messages if m.content]}

@router.patch("/{cid}")
def rename(cid: str, body: Title):
    with Session.begin() as db:
        c = find(db, cid)
        c.title = body.title.strip()
        return summary(c)

@router.delete("/{cid}", status_code=204)
def delete(cid: str):
    with Session.begin() as db:
        db.delete(find(db, cid))
