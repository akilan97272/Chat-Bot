import hashlib, os, secrets, threading, time
from zoneinfo import ZoneInfo
from argon2 import PasswordHasher
from argon2.exceptions import Argon2Error
from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from pydantic import BaseModel, Field
from sqlalchemy import delete, func, or_, select, update
from .db import AuditLog, Conversation, Session, User, UserSession, now

router = APIRouter(prefix="/api/auth")
ph = PasswordHasher()  # Argon2id
TTL = int(os.getenv("SESSION_MAX_AGE", "604800"))
SECURE = os.getenv("COOKIE_SECURE", "true").lower() != "false"
SAMESITE = os.getenv("COOKIE_SAMESITE", "lax").lower()
if SAMESITE not in ("lax", "strict", "none") or (SAMESITE == "none" and not SECURE):
    raise SystemExit("Invalid COOKIE_SAMESITE / COOKIE_SECURE combination")
if not SECURE:
    print("WARNING: COOKIE_SECURE=false. Sessions travel unencrypted over HTTP.")
LIMIT = int(os.getenv("RATE_LIMIT_ATTEMPTS", "10"))
WINDOW = int(os.getenv("RATE_LIMIT_WINDOW", "60"))
OPEN = os.getenv("REGISTRATION", "closed").lower() == "open"
SETUP = os.getenv("APP_PASSWORD", "")  # one-time code for creating the first admin
DUMMY = ph.hash("timing-equaliser")
NAME = r"^[\w .'-]{1,30}$"
lock = threading.Lock()

class Limiter:  # in-process; swap for Redis if you ever run more than one instance
    def __init__(self):
        self.hits, self.lock = {}, threading.Lock()

    def check(self, key):
        with self.lock:
            t = time.time()
            self.hits = {k: v for k, v in self.hits.items() if t - v[-1] < WINDOW}
            recent = [h for h in self.hits.get(key, []) if t - h < WINDOW]
            if len(recent) >= LIMIT:
                wait = int(WINDOW - (t - recent[0])) + 1
                raise HTTPException(429, f"Too many attempts. Retry in {wait}s.", {"Retry-After": str(wait)})
            self.hits[key] = [*recent, t]

limiter = Limiter()

class Login(BaseModel):
    username: str = Field(max_length=40)
    password: str = Field(max_length=128)

class Register(BaseModel):
    username: str = Field(pattern=r"^[A-Za-z0-9_.-]{3,40}$")
    email: str = Field(max_length=200, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
    display_name: str = Field(min_length=1, max_length=60)
    password: str = Field(min_length=10, max_length=128)
    setup_code: str = Field("", max_length=200)

class Passwords(BaseModel):
    current: str = Field(max_length=128)
    new: str = Field(min_length=10, max_length=128)

class Profile(BaseModel):
    assistant_name: str | None = Field(None, pattern=NAME)
    display_name: str | None = Field(None, min_length=1, max_length=60)
    timezone: str | None = Field(None, max_length=64)
    memory_auto: bool | None = None
    memory_recall: bool | None = None

def throttle(request: Request, x_requested_with: str = Header("")):
    if x_requested_with != "jarvis":  # cross-site forms cannot set this header
        raise HTTPException(403, "Missing request header")
    limiter.check(f"{request.url.path}|{request.client.host}")

def audit(db, actor, action, target):
    db.add(AuditLog(actor=actor, action=action, target=target))

def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()

def current(request: Request, x_csrf_token: str = Header("")):
    with Session() as db:
        s = db.get(UserSession, digest(request.cookies.get("session", "")))
        if not s or s.expires_at < now():
            raise HTTPException(401, "Please sign in")
        if request.method not in ("GET", "HEAD") and not secrets.compare_digest(x_csrf_token.encode(), s.csrf.encode()):
            raise HTTPException(403, "Invalid CSRF token. Reload the page.")
        user = db.get(User, s.user_id)
        if not user.active:
            raise HTTPException(401, "Account is deactivated")
        user.csrf, user.token_hash = s.csrf, s.token_hash
        return user

def public(u, csrf):
    return {"id": u.id, "username": u.username, "display_name": u.display_name, "role": u.role,
            "assistant_name": u.assistant_name, "csrf": csrf, "timezone": u.timezone,
            "memory_auto": u.memory_auto, "memory_recall": u.memory_recall}

def start(db, user, response, request):
    token, csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    db.execute(delete(UserSession).where(UserSession.expires_at < now()))
    db.add(UserSession(token_hash=digest(token), user_id=user.id, csrf=csrf, expires_at=now() + TTL,
                       ip=request.client.host, agent=request.headers.get("user-agent", "")[:200]))
    response.set_cookie("session", token, max_age=TTL, httponly=True, secure=SECURE, samesite=SAMESITE)
    return public(user, csrf)

@router.get("/status")
def status():
    with Session() as db:
        first = not db.scalar(select(func.count(User.id)))
    return {"needs_setup": first, "open": OPEN}

@router.post("/register", status_code=201, dependencies=[Depends(throttle)])
def register(body: Register, response: Response, request: Request):
    with lock, Session.begin() as db:
        first = not db.scalar(select(func.count(User.id)))
        if first and not (SETUP and secrets.compare_digest(body.setup_code.encode(), SETUP.encode())):
            raise HTTPException(403, "Wrong setup code (it is APP_PASSWORD)")
        if not first and not OPEN:
            raise HTTPException(403, "Registration is closed")
        name, email = body.username.lower(), body.email.lower()
        if db.scalar(select(User.id).where(or_(User.username == name, User.email == email))):
            raise HTTPException(409, "Username or email is already in use")
        user = User(username=name, email=email, display_name=body.display_name,
                    password_hash=ph.hash(body.password), role="admin" if first else "user")
        db.add(user)
        db.flush()
        audit(db, name, "registered", name)
        if first:  # Phase 2 conversations become the administrator's
            db.execute(update(Conversation).where(Conversation.user_id.is_(None)).values(user_id=user.id))
        return start(db, user, response, request)

@router.post("/login", dependencies=[Depends(throttle)])
def login(body: Login, response: Response, request: Request):
    limiter.check(f"user|{body.username.lower()}")
    with Session.begin() as db:
        user = db.scalar(select(User).where(User.username == body.username.lower()))
        try:
            ph.verify(user.password_hash if user else DUMMY, body.password)
        except Argon2Error:
            user = None
        if not user or not user.active:
            with Session.begin() as log_db:
                audit(log_db, body.username.lower()[:40], "login_failed", body.username.lower()[:40])
            raise HTTPException(401, "Wrong username or password")
        audit(db, user.username, "admin_login" if user.role == "admin" else "login", user.username)
        return start(db, user, response, request)

@router.get("/me")
def me(user=Depends(current)):
    return public(user, user.csrf)

@router.patch("/me")
def profile(body: Profile, user=Depends(current)):
    with Session.begin() as db:
        row = db.get(User, user.id)
        if body.assistant_name is not None:
            row.assistant_name = body.assistant_name.strip() or "JARVIS"
        for flag in ("memory_auto", "memory_recall"):
            if getattr(body, flag) is not None:
                setattr(row, flag, getattr(body, flag))
        if body.display_name:
            row.display_name = body.display_name
        if body.timezone:
            try:
                ZoneInfo(body.timezone)
            except Exception:
                raise HTTPException(422, "Unknown timezone")
            row.timezone = body.timezone
        return public(row, user.csrf)

@router.post("/logout", status_code=204)
def logout(response: Response, user=Depends(current)):
    with Session.begin() as db:
        db.execute(delete(UserSession).where(UserSession.token_hash == user.token_hash))
    response.delete_cookie("session")

@router.post("/change-password", status_code=204)
def change(body: Passwords, user=Depends(current)):
    limiter.check(f"password|{user.id}")
    try:
        ph.verify(user.password_hash, body.current)
    except Argon2Error:
        raise HTTPException(403, "Current password is wrong")
    with Session.begin() as db:
        db.get(User, user.id).password_hash = ph.hash(body.new)
        audit(db, user.username, "password_changed", user.username)
        # Sign out every other device.
        db.execute(delete(UserSession).where(UserSession.user_id == user.id, UserSession.token_hash != user.token_hash))

@router.get("/sessions")
def sessions(user=Depends(current)):
    with Session() as db:
        rows = db.scalars(select(UserSession).where(UserSession.user_id == user.id, UserSession.expires_at > now()))
        return [{"id": s.token_hash[:16], "ip": s.ip, "agent": s.agent, "created_at": s.created_at,
                 "current": s.token_hash == user.token_hash} for s in rows]

@router.delete("/sessions/{sid}", status_code=204)
def revoke(sid: str, user=Depends(current)):
    """sid is a session id from the list, or 'others'."""
    mine = UserSession.user_id == user.id
    which = (UserSession.token_hash != user.token_hash if sid == "others"
             else func.substr(UserSession.token_hash, 1, 16) == sid)
    with Session.begin() as db:
        if not db.execute(delete(UserSession).where(mine, which)).rowcount and sid != "others":
            raise HTTPException(404, "Session not found")
        audit(db, user.username, "session_revoked", user.username)
