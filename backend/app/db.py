import os, uuid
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

class Conversation(Base):
    __tablename__ = "conversations"
    id: Mapped[str] = mapped_column(String(32), primary_key=True, default=lambda: uuid.uuid4().hex)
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
    created_at: Mapped[float] = mapped_column(default=now)

# create_all only adds missing tables; it never drops or overwrites data.
Base.metadata.create_all(engine)
