import os, sqlite3, uuid
from datetime import datetime, timezone
from pathlib import Path
from sqlalchemy import ForeignKey, String, Text, create_engine, event
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship, sessionmaker

# Defaults to <project>/data/jarvis.db, i.e. /data/workspace/jarvis/data/jarvis.db on the VM.
PATH = Path(os.getenv("DATABASE_PATH", Path(__file__).resolve().parents[2] / "data" / "jarvis.db"))
PATH.parent.mkdir(parents=True, exist_ok=True)
engine = create_engine(f"sqlite:///{PATH}", connect_args={"check_same_thread": False, "timeout": 10})

@event.listens_for(engine, "connect")
def _pragmas(conn, _):
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA journal_mode=WAL")

Session = sessionmaker(engine, expire_on_commit=False)
now = lambda: datetime.now(timezone.utc).timestamp()

class Base(DeclarativeBase):
    pass

class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(40), unique=True)
    email: Mapped[str] = mapped_column(String(200), unique=True)
    display_name: Mapped[str] = mapped_column(String(60))
    password_hash: Mapped[str] = mapped_column(String(200))
    role: Mapped[str] = mapped_column(String(10), default="user")
    assistant_name: Mapped[str | None] = mapped_column(String(30), default=None)
    created_at: Mapped[float] = mapped_column(default=now)
    active: Mapped[bool] = mapped_column(default=True)
    timezone: Mapped[str] = mapped_column(String(64), default="Asia/Kolkata")
    memory_auto: Mapped[bool] = mapped_column(default=True)
    memory_recall: Mapped[bool] = mapped_column(default=True)

class Memory(Base):
    __tablename__ = "memories"
    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    content: Mapped[str] = mapped_column(Text)
    category: Mapped[str] = mapped_column(String(10))
    importance: Mapped[int] = mapped_column(default=3)
    confidence: Mapped[float] = mapped_column(default=1.0)
    source_conversation_id: Mapped[str | None] = mapped_column(ForeignKey("conversations.id", ondelete="SET NULL"))
    vector: Mapped[str | None] = mapped_column(Text)
    embed_model: Mapped[str | None] = mapped_column(String(100))
    conflicts_with: Mapped[int | None]
    source_message_id: Mapped[int | None]
    created_at: Mapped[float] = mapped_column(default=now)
    updated_at: Mapped[float] = mapped_column(default=now)

class AuditLog(Base):
    __tablename__ = "audit_logs"
    id: Mapped[int] = mapped_column(primary_key=True)
    at: Mapped[float] = mapped_column(default=now)
    actor: Mapped[str] = mapped_column(String(40))
    action: Mapped[str] = mapped_column(String(40))
    target: Mapped[str] = mapped_column(String(40))

class UserSession(Base):
    __tablename__ = "sessions"
    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    csrf: Mapped[str] = mapped_column(String(64))
    expires_at: Mapped[float]
    created_at: Mapped[float] = mapped_column(default=now)
    ip: Mapped[str] = mapped_column(String(64), default="")
    agent: Mapped[str] = mapped_column(String(200), default="")

class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    title: Mapped[str] = mapped_column(String(120), default="New conversation")
    model: Mapped[str] = mapped_column(String(200), default="")
    created_at: Mapped[float] = mapped_column(default=now)
    updated_at: Mapped[float] = mapped_column(default=now, index=True)
    messages: Mapped[list["Message"]] = relationship(cascade="all, delete-orphan", order_by="Message.id", passive_deletes=True)

class Message(Base):
    __tablename__ = "messages"
    __table_args__ = {"sqlite_autoincrement": True}  # never reuse a deleted id
    id: Mapped[int] = mapped_column(primary_key=True)
    conversation_id: Mapped[str] = mapped_column(ForeignKey("conversations.id", ondelete="CASCADE"), index=True)
    role: Mapped[str] = mapped_column(String(10))
    content: Mapped[str] = mapped_column(Text, default="")
    partial: Mapped[bool] = mapped_column(default=False)
    sources: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[float] = mapped_column(default=now)

ADDED = {
    "messages": {"sources": "TEXT"},
    "conversations": {"user_id": "INTEGER REFERENCES users(id) ON DELETE CASCADE"},
    "users": {"active": "BOOLEAN NOT NULL DEFAULT 1", "timezone": "VARCHAR(64) NOT NULL DEFAULT 'Asia/Kolkata'",
              "memory_auto": "BOOLEAN NOT NULL DEFAULT 1", "memory_recall": "BOOLEAN NOT NULL DEFAULT 1"},
    "memories": {"conflicts_with": "INTEGER", "source_message_id": "INTEGER"},
    "sessions": {"created_at": "FLOAT NOT NULL DEFAULT 0", "ip": "VARCHAR(64) NOT NULL DEFAULT ''",
                 "agent": "VARCHAR(200) NOT NULL DEFAULT ''"},
}

def migrate():
    """Back up, then add any missing columns in one transaction."""
    if not PATH.exists():
        return
    src = sqlite3.connect(PATH, isolation_level=None)
    try:
        todo = []
        for table, columns in ADDED.items():
            have = [r[1] for r in src.execute(f"PRAGMA table_info({table})")]
            todo += [(table, c, sql) for c, sql in columns.items() if have and c not in have]
        tables = {r[0] for r in src.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if not todo and not ("users" in tables and "memories" not in tables):
            return
        (PATH.parent / "backups").mkdir(exist_ok=True)
        dst = sqlite3.connect(PATH.parent / "backups" / f"{PATH.stem}.pre-3.4-{int(now())}.db")
        src.backup(dst)
        ok = dst.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        dst.close()
        if not ok:
            raise SystemExit("Backup failed verification; database left untouched.")
        src.execute("BEGIN")
        for table, column, sql in todo:
            src.execute(f"ALTER TABLE {table} ADD COLUMN {column} {sql}")
            if column == "user_id":
                src.execute("CREATE INDEX ix_conversations_user_id ON conversations(user_id)")
        src.execute("COMMIT")
    finally:
        src.close()

migrate()
# create_all only adds missing tables; it never drops or overwrites data.
Base.metadata.create_all(engine)

# Enforced by SQLite itself, so it holds across threads, workers and processes.
_LAST = "OLD.role='admin' AND OLD.active AND NOT EXISTS(SELECT 1 FROM users WHERE role='admin' AND active AND id!=OLD.id)"
with engine.begin() as _c:
    _c.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS last_admin_update BEFORE UPDATE OF role, active ON users WHEN {_LAST} "
                       "AND (NEW.role!='admin' OR NOT NEW.active) BEGIN SELECT RAISE(ABORT, 'last admin'); END")
    _c.exec_driver_sql(f"CREATE TRIGGER IF NOT EXISTS last_admin_delete BEFORE DELETE ON users WHEN {_LAST} "
                       "BEGIN SELECT RAISE(ABORT, 'last admin'); END")
