from typing import Literal
from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select
from .auth import Register, audit, current, limiter, lock, ph
from .db import AuditLog, Session, User, UserSession, now

def require_admin(user=Depends(current)):
    if user.role != "admin":
        raise HTTPException(403, "Administrator access required")
    return user

router = APIRouter(prefix="/api/admin")
Admin = Depends(require_admin)

class Change(BaseModel):
    role: Literal["admin", "user"] | None = None
    active: bool | None = None

class Reset(BaseModel):
    password: str = Field(min_length=10, max_length=128)

def view(u):
    return {"id": u.id, "username": u.username, "email": u.email, "display_name": u.display_name,
            "role": u.role, "active": u.active, "created_at": u.created_at}

def find(db, uid):
    if not (u := db.get(User, uid)):
        raise HTTPException(404, "User not found")
    return u

def keep_an_admin(db, u):
    others = db.scalar(select(func.count(User.id)).where(User.role == "admin", User.active, User.id != u.id))
    if u.role == "admin" and not others:
        raise HTTPException(409, "This is the last active administrator")

@router.get("/users")
def users(q: str = "", role: str = "", active: bool | None = None, admin=Admin):
    query = select(User).order_by(User.id)
    if q:
        query = query.where(or_(User.username.contains(q, autoescape=True), User.email.contains(q, autoescape=True)))
    if role:
        query = query.where(User.role == role)
    if active is not None:
        query = query.where(User.active == active)
    with Session() as db:
        return [view(u) for u in db.scalars(query)]

@router.post("/users", status_code=201)
def create(body: Register, admin=Admin):
    limiter.check(f"create|{admin.id}")
    name, email = body.username.lower(), body.email.lower()
    with lock, Session.begin() as db:
        if db.scalar(select(User.id).where(or_(User.username == name, User.email == email))):
            raise HTTPException(409, "Username or email is already in use")
        u = User(username=name, email=email, display_name=body.display_name, password_hash=ph.hash(body.password))
        db.add(u)
        db.flush()
        audit(db, admin.username, "account_created", name)
        return view(u)

@router.patch("/users/{uid}")
def update(uid: int, body: Change, admin=Admin):
    with lock, Session.begin() as db:
        u = find(db, uid)
        if body.role == "user" or body.active is False:
            keep_an_admin(db, u)
        if body.role and body.role != u.role:
            u.role = body.role
            audit(db, admin.username, f"role_{body.role}", u.username)
        if body.active is not None and body.active != u.active:
            u.active = body.active
            audit(db, admin.username, "activated" if body.active else "deactivated", u.username)
            if not body.active:
                db.execute(delete(UserSession).where(UserSession.user_id == uid))
        return view(u)

@router.delete("/users/{uid}", status_code=204)
def remove(uid: int, confirm: str = "", admin=Admin):
    with lock, Session.begin() as db:
        u = find(db, uid)
        keep_an_admin(db, u)
        if confirm != u.username:
            raise HTTPException(400, "Confirm deletion with the username")
        audit(db, admin.username, "account_deleted", u.username)
        db.execute(delete(User).where(User.id == uid))  # cascades to conversations, messages, sessions

@router.post("/users/{uid}/reset-password", status_code=204)
def reset(uid: int, body: Reset, request: Request, admin=Admin):
    limiter.check(f"reset|{admin.id}")
    with Session.begin() as db:
        u = find(db, uid)
        u.password_hash = ph.hash(body.password)
        db.execute(delete(UserSession).where(UserSession.user_id == uid))
        audit(db, admin.username, "password_reset", u.username)

@router.get("/audit-logs")
def logs(admin=Admin):
    with Session() as db:
        rows = db.scalars(select(AuditLog).order_by(AuditLog.id.desc()).limit(200))
        return [{"at": r.at, "actor": r.actor, "action": r.action, "target": r.target} for r in rows]

@router.get("/sessions")
def all_sessions(admin=Admin):
    with Session() as db:
        rows = db.execute(select(UserSession, User.username).join(User, User.id == UserSession.user_id)
                          .where(UserSession.expires_at > now()))
        return [{"username": n, "ip": s.ip, "agent": s.agent, "created_at": s.created_at} for s, n in rows]
