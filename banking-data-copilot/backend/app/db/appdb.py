"""Application state: conversations, messages, audit trail, reports and LLM usage.
Kept in its own SQLite file so the API never needs write access to the banking data."""
import json
import threading
import uuid
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import (
    Boolean,
    Column,
    Float,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Text,
    create_engine,
    delete,
    event,
    func,
    insert,
    select,
    update,
)

md = MetaData()
conversations = Table("conversations", md, Column("id", String(36), primary_key=True), Column("user_id", String(36), nullable=False, index=True),
                      Column("title", String(200), nullable=False), Column("created_at", String(32), nullable=False), Column("updated_at", String(32), nullable=False))
messages = Table("messages", md, Column("id", String(36), primary_key=True), Column("conversation_id", String(36), nullable=False, index=True), Column("user_id", String(36), nullable=False),
                 Column("question", Text, nullable=False), Column("payload", Text, nullable=False), Column("status", String(12), nullable=False), Column("created_at", String(32), nullable=False),
                 Index("ix_messages_user_time", "user_id", "created_at"))
audit = Table("audit_log", md, Column("id", Integer, primary_key=True, autoincrement=True), Column("created_at", String(32), nullable=False), Column("user_id", String(36), nullable=False, index=True),
              Column("event", String(40), nullable=False), Column("question", Text), Column("sql", Text), Column("status", String(20), nullable=False), Column("detail", Text), Column("row_count", Integer), Column("elapsed_ms", Float))
reports = Table("reports", md, Column("id", String(36), primary_key=True), Column("user_id", String(36), nullable=False, index=True), Column("title", String(200), nullable=False), Column("kind", String(20), nullable=False),
                Column("format", String(8), nullable=False), Column("filename", String(120), nullable=False), Column("size_bytes", Integer, nullable=False), Column("message_id", String(36)), Column("created_at", String(32), nullable=False))
llm_usage = Table("llm_usage", md, Column("id", Integer, primary_key=True, autoincrement=True), Column("created_at", String(32), nullable=False), Column("user_id", String(36), nullable=False), Column("provider", String(20)), Column("model", String(80)),
                  Column("purpose", String(30)), Column("input_tokens", Integer), Column("output_tokens", Integer), Column("cost_usd", Float), Column("ok", Boolean))


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="milliseconds")


class AppDB:
    def __init__(self, path: Path):
        self.engine = create_engine(f"sqlite:///{path}", connect_args={"timeout": 10})
        event.listen(self.engine, "connect", lambda c, _: c.execute("PRAGMA journal_mode=WAL"))
        md.create_all(self.engine)
        self._lock = threading.Lock()

    def _write(self, *stmts):
        with self._lock, self.engine.begin() as c:
            return [c.execute(s) for s in stmts]

    def _all(self, stmt) -> list[dict]:
        with self.engine.connect() as c:
            return [dict(r._mapping) for r in c.execute(stmt)]

    # Conversations: every read and write is scoped by user_id
    def create_conversation(self, user_id: str, title: str = "New conversation") -> dict:
        row = dict(id=str(uuid.uuid4()), user_id=user_id, title=title[:200], created_at=now(), updated_at=now())
        self._write(insert(conversations).values(**row))
        return row

    def conversation(self, user_id: str, cid: str) -> dict | None:
        return next(iter(self._all(select(conversations).where(conversations.c.id == cid, conversations.c.user_id == user_id))), None)

    def list_conversations(self, user_id: str) -> list[dict]:
        return self._all(select(conversations).where(conversations.c.user_id == user_id).order_by(conversations.c.updated_at.desc()).limit(100))

    def delete_conversation(self, user_id: str, cid: str) -> bool:
        if not self.conversation(user_id, cid):
            return False
        self._write(delete(messages).where(messages.c.conversation_id == cid), delete(conversations).where(conversations.c.id == cid))
        return True

    def add_message(self, user_id: str, cid: str, question: str, payload: dict, status: str) -> str:
        mid = str(uuid.uuid4())
        first = not self._all(select(messages.c.id).where(messages.c.conversation_id == cid).limit(1))
        change = {"updated_at": now()} | ({"title": question[:200]} if first else {})
        self._write(insert(messages).values(id=mid, conversation_id=cid, user_id=user_id, question=question, payload=json.dumps(payload), status=status, created_at=now()),
                    update(conversations).where(conversations.c.id == cid).values(**change))
        return mid

    @staticmethod
    def _load(r: dict) -> dict:
        return {**r, "payload": json.loads(r["payload"])}

    def messages(self, user_id: str, cid: str) -> list[dict]:
        return [self._load(r) for r in self._all(select(messages).where(messages.c.conversation_id == cid, messages.c.user_id == user_id).order_by(messages.c.created_at))]

    def message(self, user_id: str, mid: str) -> dict | None:
        return next((self._load(r) for r in self._all(select(messages).where(messages.c.id == mid, messages.c.user_id == user_id))), None)

    def history(self, user_id: str, limit: int = 100) -> list[dict]:
        out = []
        for r in self._all(select(messages).where(messages.c.user_id == user_id).order_by(messages.c.created_at.desc()).limit(limit)):
            p = json.loads(r.pop("payload"))
            out.append({**r, "sql": p.get("sql"), "sql_source": p.get("sql_source"), "row_count": p.get("row_count"), "elapsed_ms": p.get("elapsed_ms")})
        return out

    # Audit, usage, reports
    def log(self, user_id: str, event: str, status: str, **kw):
        self._write(insert(audit).values(created_at=now(), user_id=user_id, event=event, status=status, **kw))

    def audit_trail(self, user_id: str, limit: int = 200) -> list[dict]:
        return self._all(select(audit).where(audit.c.user_id == user_id).order_by(audit.c.id.desc()).limit(limit))

    def record_llm(self, **kw):
        self._write(insert(llm_usage).values(created_at=now(), **kw))

    def usage(self, user_id: str) -> dict:
        c = llm_usage.c
        return self._all(select(func.count().label("calls"), func.coalesce(func.sum(c.input_tokens), 0).label("input_tokens"), func.coalesce(func.sum(c.output_tokens), 0).label("output_tokens"),
                                func.sum(c.cost_usd).label("cost_usd")).where(c.user_id == user_id))[0]

    def add_report(self, **kw) -> dict:
        row = dict(id=str(uuid.uuid4()), created_at=now(), **kw)
        self._write(insert(reports).values(**row))
        return row

    def list_reports(self, user_id: str) -> list[dict]:
        return self._all(select(reports).where(reports.c.user_id == user_id).order_by(reports.c.created_at.desc()).limit(200))

    def report(self, user_id: str, rid: str) -> dict | None:
        return next(iter(self._all(select(reports).where(reports.c.id == rid, reports.c.user_id == user_id))), None)

    def delete_report(self, user_id: str, rid: str) -> dict | None:
        r = self.report(user_id, rid)
        if r:
            self._write(delete(reports).where(reports.c.id == rid))
        return r
