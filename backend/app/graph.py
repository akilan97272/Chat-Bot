from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import ForeignKey, String, UniqueConstraint, select
from sqlalchemy.orm import Mapped, mapped_column
from .auth import current
from .conversations import find as own_conversation
from .db import Base, Session, engine, now

class Entity(Base):
    __tablename__ = "entities"
    __table_args__ = (UniqueConstraint("user_id", "name", "type"),)
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str] = mapped_column(String(100))
    type: Mapped[str] = mapped_column(String(40))
    source_conversation_id: Mapped[str | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    created_at: Mapped[float] = mapped_column(default=now)

class Relationship(Base):
    __tablename__ = "relationships"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    source_id: Mapped[int] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(40))
    target_id: Mapped[int] = mapped_column(ForeignKey("entities.id", ondelete="CASCADE"), index=True)
    source_conversation_id: Mapped[str | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    created_at: Mapped[float] = mapped_column(default=now)

Base.metadata.create_all(engine)
router = APIRouter(prefix="/api/graph")

class NewEntity(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    type: str = Field(min_length=1, max_length=40)
    source_conversation_id: str | None = None

class Link(BaseModel):
    source_id: int
    type: str = Field(min_length=1, max_length=40)
    target_id: int
    source_conversation_id: str | None = None

def owned(db, model, key, user):
    if not (row := db.get(model, key)) or row.user_id != user.id:
        raise HTTPException(404, "Not found")
    return row

def add(model, body, user):
    with Session.begin() as db:
        if body.source_conversation_id:
            own_conversation(db, body.source_conversation_id, user)
        if model is Relationship:
            owned(db, Entity, body.source_id, user), owned(db, Entity, body.target_id, user)
        row = model(user_id=user.id, **body.model_dump())
        db.add(row)
        db.flush()
        return {c.name: getattr(row, c.name) for c in model.__table__.columns}

@router.get("")
def read(user=Depends(current)):
    with Session() as db:
        dump = lambda model: [{c.name: getattr(r, c.name) for c in model.__table__.columns}
                              for r in db.scalars(select(model).where(model.user_id == user.id).limit(1000))]
        return {"entities": dump(Entity), "relationships": dump(Relationship)}

@router.post("/entities", status_code=201)
def new_entity(body: NewEntity, user=Depends(current)):
    return add(Entity, body, user)

@router.post("/relationships", status_code=201)
def new_link(body: Link, user=Depends(current)):
    return add(Relationship, body, user)

@router.patch("/relationships/{key}")
def change(key: int, body: Link, user=Depends(current)):
    with Session.begin() as db:
        row = owned(db, Relationship, key, user)
        owned(db, Entity, body.source_id, user), owned(db, Entity, body.target_id, user)
        row.source_id, row.type, row.target_id = body.source_id, body.type, body.target_id

@router.delete("/entities/{key}", status_code=204)
def drop_entity(key: int, user=Depends(current)):
    with Session.begin() as db:
        db.delete(owned(db, Entity, key, user))

@router.delete("/relationships/{key}", status_code=204)
def drop_link(key: int, user=Depends(current)):
    with Session.begin() as db:
        db.delete(owned(db, Relationship, key, user))
