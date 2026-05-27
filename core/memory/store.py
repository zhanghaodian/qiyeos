"""
Memory Store — SQLite-backed persistent storage for the entire Agent OS.

Tables:
  - memories: agent knowledge (private/shared/global)
  - task_logs: full task execution history
  - sessions: short-term conversation sessions
  - conversations: LLM conversation history per agent
"""

import sqlite3
import json
import time
from dataclasses import dataclass, field
from typing import Optional
from pathlib import Path


@dataclass
class MemoryEntry:
    key: str
    value: str
    agent_id: str
    scope: str = "private"  # "private" | "shared" | "global"
    tags: list[str] = field(default_factory=list)
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    ttl: Optional[float] = None  # seconds, None = permanent
    embedding: Optional[bytes] = None  # numpy float32 array as bytes

    def is_expired(self) -> bool:
        if self.ttl is None:
            return False
        return time.time() - self.created_at > self.ttl


class MemoryStore:
    """SQLite-backed memory store with full persistence."""

    def __init__(self, db_path: str = "qiyeos.db"):
        self.db_path = db_path
        self._conn = sqlite3.connect(db_path)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._init_db()

    def _init_db(self):
        self._conn.executescript("""
            -- Agent memories
            CREATE TABLE IF NOT EXISTS memories (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                key TEXT NOT NULL,
                value TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                scope TEXT NOT NULL DEFAULT 'private',
                tags TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                ttl REAL,
                embedding BLOB
            );
            CREATE INDEX IF NOT EXISTS idx_memories_agent ON memories(agent_id);
            CREATE INDEX IF NOT EXISTS idx_memories_scope ON memories(scope);
            CREATE INDEX IF NOT EXISTS idx_memories_key ON memories(key);
            CREATE UNIQUE INDEX IF NOT EXISTS idx_memories_agent_key ON memories(agent_id, key);

            -- Task execution logs (persistent across restarts)
            CREATE TABLE IF NOT EXISTS task_logs (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                task_id TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                description TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'pending',
                result TEXT,
                error TEXT,
                started_at REAL NOT NULL,
                completed_at REAL,
                parent_task_id TEXT
            );
            CREATE INDEX IF NOT EXISTS idx_task_agent ON task_logs(agent_id);
            CREATE INDEX IF NOT EXISTS idx_task_status ON task_logs(status);

            -- Short-term conversation sessions per agent
            CREATE TABLE IF NOT EXISTS sessions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                session_id TEXT NOT NULL,
                agent_id TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                metadata TEXT NOT NULL DEFAULT '{}',
                message_count INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                UNIQUE(agent_id, session_id)
            );
            CREATE INDEX IF NOT EXISTS idx_sessions_agent ON sessions(agent_id);
            CREATE INDEX IF NOT EXISTS idx_sessions_updated ON sessions(updated_at);

            -- LLM conversation history per agent
            CREATE TABLE IF NOT EXISTS conversations (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                agent_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL,
                task_id TEXT,
                created_at REAL NOT NULL
            );
            CREATE INDEX IF NOT EXISTS idx_conv_agent ON conversations(agent_id);
            CREATE INDEX IF NOT EXISTS idx_conv_task ON conversations(task_id);

            -- Custom agent definitions (user-created agents)
            CREATE TABLE IF NOT EXISTS custom_agents (
                agent_id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                role_name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                system_prompt TEXT NOT NULL,
                system_role TEXT NOT NULL DEFAULT 'worker',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
        """)
        self._conn.commit()
        # Migration: add system_role column if missing
        try:
            self._conn.execute("SELECT system_role FROM custom_agents LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE custom_agents ADD COLUMN system_role TEXT NOT NULL DEFAULT 'worker'")
            self._conn.commit()
        # Migration: add embedding column if missing
        try:
            self._conn.execute("SELECT embedding FROM memories LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE memories ADD COLUMN embedding BLOB")
            self._conn.commit()
        # Migration: add session_id column to conversations if missing
        try:
            self._conn.execute("SELECT session_id FROM conversations LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute("ALTER TABLE conversations ADD COLUMN session_id TEXT")
            self._conn.execute("CREATE INDEX IF NOT EXISTS idx_conv_session ON conversations(session_id)")
            self._conn.commit()
        # Migration: add is_summary column to conversations if missing
        try:
            self._conn.execute("SELECT is_summary FROM conversations LIMIT 1")
        except sqlite3.OperationalError:
            self._conn.execute(
                "ALTER TABLE conversations ADD COLUMN is_summary INTEGER NOT NULL DEFAULT 0"
            )
            self._conn.commit()
        self._backfill_sessions()

    # ── Memory CRUD ──

    def put(self, entry: MemoryEntry) -> None:
        self._conn.execute("""
            INSERT INTO memories (key, value, agent_id, scope, tags, created_at, updated_at, ttl, embedding)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(agent_id, key) DO UPDATE SET
                value=excluded.value,
                scope=excluded.scope,
                tags=excluded.tags,
                updated_at=excluded.updated_at,
                ttl=excluded.ttl,
                embedding=excluded.embedding
        """, (
            entry.key, entry.value, entry.agent_id, entry.scope,
            json.dumps(entry.tags), entry.created_at, entry.updated_at, entry.ttl,
            entry.embedding,
        ))
        self._conn.commit()

    def get(self, agent_id: str, key: str) -> Optional[MemoryEntry]:
        row = self._conn.execute(
            "SELECT * FROM memories WHERE agent_id = ? AND key = ?",
            (agent_id, key)
        ).fetchone()
        if row is None:
            return None
        entry = self._row_to_entry(row)
        if entry.is_expired():
            self.delete(agent_id, key)
            return None
        return entry

    def query(self, agent_id: str, scope: Optional[str] = None,
              tags: Optional[list[str]] = None) -> list[MemoryEntry]:
        sql = "SELECT * FROM memories WHERE agent_id = ?"
        params: list = [agent_id]
        if scope:
            sql += " AND scope = ?"
            params.append(scope)
        rows = self._conn.execute(sql, params).fetchall()
        entries = [self._row_to_entry(r) for r in rows]
        if tags:
            entries = [e for e in entries if set(tags) & set(e.tags)]
        return [e for e in entries if not e.is_expired()]

    def query_shared(self, tags: Optional[list[str]] = None) -> list[MemoryEntry]:
        rows = self._conn.execute(
            "SELECT * FROM memories WHERE scope IN ('shared', 'global')"
        ).fetchall()
        entries = [self._row_to_entry(r) for r in rows]
        if tags:
            entries = [e for e in entries if set(tags) & set(e.tags)]
        return [e for e in entries if not e.is_expired()]

    def delete(self, agent_id: str, key: str) -> None:
        self._conn.execute(
            "DELETE FROM memories WHERE agent_id = ? AND key = ?", (agent_id, key)
        )
        self._conn.commit()

    def clear_agent(self, agent_id: str) -> None:
        self._conn.execute("DELETE FROM memories WHERE agent_id = ?", (agent_id,))
        self._conn.commit()

    def _row_to_entry(self, row) -> MemoryEntry:
        return MemoryEntry(
            key=row["key"], value=row["value"], agent_id=row["agent_id"],
            scope=row["scope"], tags=json.loads(row["tags"]),
            created_at=row["created_at"], updated_at=row["updated_at"], ttl=row["ttl"],
            embedding=row["embedding"],
        )

    # ── Task Logs ──

    def log_task_start(self, task_id: str, agent_id: str, description: str,
                       parent_task_id: str | None = None) -> None:
        self._conn.execute("""
            INSERT INTO task_logs (task_id, agent_id, description, status, started_at, parent_task_id)
            VALUES (?, ?, ?, 'running', ?, ?)
        """, (task_id, agent_id, description, time.time(), parent_task_id))
        self._conn.commit()

    def log_task_complete(self, task_id: str, result: str) -> None:
        self._conn.execute("""
            UPDATE task_logs SET status='completed', result=?, completed_at=? WHERE task_id=?
        """, (result, time.time(), task_id))
        self._conn.commit()

    def log_task_fail(self, task_id: str, error: str) -> None:
        self._conn.execute("""
            UPDATE task_logs SET status='failed', error=?, completed_at=? WHERE task_id=?
        """, (error, time.time(), task_id))
        self._conn.commit()

    def get_task_history(self, agent_id: str | None = None,
                         limit: int = 50) -> list[dict]:
        if agent_id:
            rows = self._conn.execute(
                "SELECT * FROM task_logs WHERE agent_id=? ORDER BY started_at DESC LIMIT ?",
                (agent_id, limit)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT * FROM task_logs ORDER BY started_at DESC LIMIT ?", (limit,)
            ).fetchall()
        return [dict(r) for r in rows]

    # ── Short-Term Sessions ──

    def _backfill_sessions(self) -> None:
        rows = self._conn.execute("""
            SELECT
                agent_id,
                session_id,
                MIN(created_at) AS created_at,
                MAX(created_at) AS updated_at,
                COUNT(*) AS message_count
            FROM conversations
            WHERE session_id IS NOT NULL AND session_id != ''
            GROUP BY agent_id, session_id
        """).fetchall()
        for row in rows:
            first_user = self._conn.execute("""
                SELECT content FROM conversations
                WHERE agent_id=? AND session_id=? AND role='user'
                ORDER BY created_at ASC LIMIT 1
            """, (row["agent_id"], row["session_id"])).fetchone()
            title = self._make_session_title(first_user["content"] if first_user else "")
            self._conn.execute("""
                INSERT INTO sessions (
                    agent_id, session_id, title, metadata, message_count, created_at, updated_at
                )
                VALUES (?, ?, ?, '{}', ?, ?, ?)
                ON CONFLICT(agent_id, session_id) DO NOTHING
            """, (
                row["agent_id"], row["session_id"], title, row["message_count"],
                row["created_at"], row["updated_at"],
            ))
        self._conn.commit()

    def touch_session(self, agent_id: str, session_id: str, role: str = "",
                      content: str = "") -> None:
        now = time.time()
        title = self._make_session_title(content) if role == "user" else ""
        self._conn.execute("""
            INSERT INTO sessions (
                agent_id, session_id, title, metadata, message_count, created_at, updated_at
            )
            VALUES (?, ?, ?, '{}', 1, ?, ?)
            ON CONFLICT(agent_id, session_id) DO UPDATE SET
                title=CASE
                    WHEN sessions.title='' AND excluded.title!='' THEN excluded.title
                    ELSE sessions.title
                END,
                message_count=sessions.message_count + 1,
                updated_at=excluded.updated_at
        """, (agent_id, session_id, title, now, now))
        self._conn.commit()

    def create_session(self, agent_id: str, session_id: str, title: str = "",
                       metadata: dict | None = None) -> dict:
        now = time.time()
        self._conn.execute("""
            INSERT INTO sessions (
                agent_id, session_id, title, metadata, message_count, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, 0, ?, ?)
            ON CONFLICT(agent_id, session_id) DO NOTHING
        """, (
            agent_id,
            session_id,
            self._make_session_title(title),
            json.dumps(metadata or {}, ensure_ascii=False),
            now,
            now,
        ))
        self._conn.commit()
        row = self._conn.execute("""
            SELECT * FROM sessions WHERE agent_id=? AND session_id=?
        """, (agent_id, session_id)).fetchone()
        return self._row_to_session(row)

    def list_sessions(self, agent_id: str | None = None,
                      limit: int = 100) -> list[dict]:
        limit = max(1, min(limit, 500))
        if agent_id:
            rows = self._conn.execute("""
                SELECT * FROM sessions
                WHERE agent_id=?
                ORDER BY updated_at DESC
                LIMIT ?
            """, (agent_id, limit)).fetchall()
        else:
            rows = self._conn.execute("""
                SELECT * FROM sessions
                ORDER BY updated_at DESC
                LIMIT ?
            """, (limit,)).fetchall()
        return [self._row_to_session(r) for r in rows]

    def get_session_messages(self, agent_id: str, session_id: str,
                             limit: int = 100) -> list[dict]:
        limit = max(1, min(limit, 1000))
        rows = self._conn.execute("""
            SELECT role, content, created_at FROM conversations
            WHERE agent_id=? AND session_id=?
            ORDER BY created_at DESC
            LIMIT ?
        """, (agent_id, session_id, limit)).fetchall()
        return [dict(r) for r in reversed(rows)]

    def delete_session(self, agent_id: str, session_id: str) -> bool:
        cur = self._conn.execute(
            "DELETE FROM sessions WHERE agent_id=? AND session_id=?",
            (agent_id, session_id),
        )
        self._conn.execute(
            "DELETE FROM conversations WHERE agent_id=? AND session_id=?",
            (agent_id, session_id),
        )
        self._conn.commit()
        return cur.rowcount > 0

    @staticmethod
    def _row_to_session(row) -> dict:
        data = dict(row)
        try:
            data["metadata"] = json.loads(data.get("metadata") or "{}")
        except json.JSONDecodeError:
            data["metadata"] = {}
        return data

    # ── Conversation History ──

    def save_message(self, agent_id: str, role: str, content: str,
                     task_id: str | None = None,
                     session_id: str | None = None) -> None:
        if session_id:
            self.touch_session(agent_id, session_id, role=role, content=content)
        self._conn.execute("""
            INSERT INTO conversations (agent_id, role, content, task_id, session_id, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
        """, (agent_id, role, content, task_id, session_id, time.time()))
        self._conn.commit()

    def get_conversation(self, agent_id: str, session_id: str | None = None,
                          task_id: str | None = None,
                          limit: int = 20) -> list[dict]:
        if session_id:
            rows = self._conn.execute(
                "SELECT role, content, COALESCE(is_summary, 0) as is_summary "
                "FROM conversations WHERE agent_id=? AND session_id=? "
                "ORDER BY created_at DESC LIMIT ?",
                (agent_id, session_id, limit)
            ).fetchall()
        elif task_id:
            rows = self._conn.execute(
                "SELECT role, content, 0 as is_summary FROM conversations "
                "WHERE agent_id=? AND task_id=? ORDER BY created_at DESC LIMIT ?",
                (agent_id, task_id, limit)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT role, content, 0 as is_summary FROM conversations "
                "WHERE agent_id=? ORDER BY created_at DESC LIMIT ?",
                (agent_id, limit)
            ).fetchall()

        result = []
        for r in reversed(rows):
            if r["is_summary"]:
                result.append({"role": "user", "content": "【历史对话摘要】\n" + r["content"]})
                result.append({"role": "assistant", "content": "已了解，我会基于以上历史背景继续协助你。"})
            else:
                result.append({"role": r["role"], "content": r["content"]})
        return result

    # ── Context Compression Helpers ──

    def get_all_session_messages(self, agent_id: str, session_id: str) -> list[dict]:
        """Return all messages for a session ordered oldest-first (used for token estimation)."""
        rows = self._conn.execute(
            "SELECT id, role, content, created_at, COALESCE(is_summary, 0) as is_summary "
            "FROM conversations WHERE agent_id=? AND session_id=? "
            "ORDER BY created_at ASC",
            (agent_id, session_id),
        ).fetchall()
        return [dict(r) for r in rows]

    def get_compressible_messages(self, agent_id: str, session_id: str,
                                   limit: int) -> list[dict]:
        """Return the oldest `limit` messages for compression (real + summary rows)."""
        rows = self._conn.execute(
            "SELECT id, role, content, created_at, COALESCE(is_summary, 0) as is_summary "
            "FROM conversations WHERE agent_id=? AND session_id=? "
            "ORDER BY created_at ASC LIMIT ?",
            (agent_id, session_id, limit),
        ).fetchall()
        return [dict(r) for r in rows]

    def replace_with_summary(self, agent_id: str, session_id: str,
                              ids: list[int], summary: str,
                              summary_ts: float) -> None:
        """Atomically delete compressed messages and insert a summary row."""
        if not ids:
            return
        placeholders = ",".join("?" * len(ids))
        with self._conn:
            self._conn.execute(
                f"DELETE FROM conversations WHERE id IN ({placeholders})", ids
            )
            self._conn.execute(
                "INSERT INTO conversations "
                "(agent_id, role, content, task_id, session_id, is_summary, created_at) "
                "VALUES (?, 'system', ?, NULL, ?, 1, ?)",
                (agent_id, summary, session_id, summary_ts),
            )

    @staticmethod
    def _make_session_title(content: str, max_len: int = 60) -> str:
        title = " ".join((content or "").strip().split())
        if len(title) > max_len:
            title = title[:max_len - 1] + "…"
        return title

    # ── Custom Agents ──

    def save_custom_agent(self, agent_id: str, name: str, role_name: str,
                          description: str, system_prompt: str,
                          system_role: str = "worker") -> None:
        now = time.time()
        self._conn.execute("""
            INSERT INTO custom_agents (agent_id, name, role_name, description, system_prompt, system_role, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(agent_id) DO UPDATE SET
                name=excluded.name,
                role_name=excluded.role_name,
                description=excluded.description,
                system_prompt=excluded.system_prompt,
                system_role=excluded.system_role,
                updated_at=excluded.updated_at
        """, (agent_id, name, role_name, description, system_prompt, system_role, now, now))
        self._conn.commit()

    def get_custom_agents(self) -> list[dict]:
        rows = self._conn.execute(
            "SELECT * FROM custom_agents ORDER BY created_at"
        ).fetchall()
        return [dict(r) for r in rows]

    def delete_custom_agent(self, agent_id: str) -> None:
        self._conn.execute("DELETE FROM custom_agents WHERE agent_id = ?", (agent_id,))
        self._conn.commit()

    def close(self):
        self._conn.close()
