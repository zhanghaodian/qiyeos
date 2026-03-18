"""
Memory Store — SQLite-backed persistent storage for the entire Agent OS.

Tables:
  - memories: agent knowledge (private/shared/global)
  - task_logs: full task execution history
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

    # ── Conversation History ──

    def save_message(self, agent_id: str, role: str, content: str,
                     task_id: str | None = None) -> None:
        self._conn.execute("""
            INSERT INTO conversations (agent_id, role, content, task_id, created_at)
            VALUES (?, ?, ?, ?, ?)
        """, (agent_id, role, content, task_id, time.time()))
        self._conn.commit()

    def get_conversation(self, agent_id: str, task_id: str | None = None,
                          limit: int = 20) -> list[dict]:
        if task_id:
            rows = self._conn.execute(
                "SELECT role, content FROM conversations WHERE agent_id=? AND task_id=? ORDER BY created_at DESC LIMIT ?",
                (agent_id, task_id, limit)
            ).fetchall()
        else:
            rows = self._conn.execute(
                "SELECT role, content FROM conversations WHERE agent_id=? ORDER BY created_at DESC LIMIT ?",
                (agent_id, limit)
            ).fetchall()
        # Reverse to chronological order
        return [{"role": r["role"], "content": r["content"]} for r in reversed(rows)]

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
