"""Runs questions through the graph for a given user and conversation, and records the outcome."""
import logging
import sqlite3
import threading
from collections import defaultdict
from collections.abc import Iterator

from langgraph.checkpoint.sqlite import SqliteSaver

from app.agents.graph import build_graph, fresh_turn, payload
from app.config import get_settings
from app.db.appdb import AppDB
from app.llm.client import LLM

log = logging.getLogger(__name__)


class Copilot:
    def __init__(self, db: AppDB, llm: LLM | None = None):
        self.db = db
        self.llm = llm or LLM(recorder=db.record_llm)
        conn = sqlite3.connect(get_settings().var_dir / "checkpoints.db", check_same_thread=False)
        self.memory = SqliteSaver(conn)
        self.memory.setup()
        self.graph = build_graph(self.llm, self.memory)
        self._locks: dict[str, threading.Lock] = defaultdict(threading.Lock)

    def stream(self, user_id: str, conversation_id: str, question: str, want_report: bool = False) -> Iterator[dict]:
        """Yield {"type": "step"} events while agents work, then one {"type": "result"}."""
        # The thread id carries the user id, so one user's memory can never load under another's
        cfg = {"configurable": {"thread_id": f"{user_id}:{conversation_id}"}, "recursion_limit": 40}
        with self._locks[conversation_id]:
            try:
                for ev in self.graph.stream(fresh_turn(question, user_id, want_report), cfg, stream_mode="custom", durability="exit"):
                    yield {"type": "step", **ev}
                result = payload(self.graph.get_state(cfg).values)
            except Exception:
                log.exception("Workflow failed")
                result = {"question": question, "status": "error", "answer": "Something went wrong while answering. The error was logged; please try again.", "trace": [], "limitations": [], "suggestions": []}
            mid = self.db.add_message(user_id, conversation_id, question, result, result["status"])
            if result.get("report_pdf"):
                f = get_settings().var_dir / "reports" / result["report_pdf"]
                self.db.add_report(user_id=user_id, title=question[:200], kind="question", format="pdf", filename=f.name, size_bytes=f.stat().st_size, message_id=mid)
            v = result.get("validation") or {}
            self.db.log(user_id, "question", result["status"], question=question, sql=result.get("sql"), detail="; ".join(v.get("errors") or []) or None, row_count=result.get("row_count"), elapsed_ms=result.get("elapsed_ms"))
        yield {"type": "result", "message": {"id": mid, "conversation_id": conversation_id, "question": question, "status": result["status"], "payload": result}}

    def ask(self, user_id: str, conversation_id: str, question: str, want_report: bool = False) -> dict:
        return [e for e in self.stream(user_id, conversation_id, question, want_report)][-1]["message"]

    def forget(self, user_id: str, conversation_id: str) -> None:
        self.memory.delete_thread(f"{user_id}:{conversation_id}")
        self._locks.pop(conversation_id, None)
