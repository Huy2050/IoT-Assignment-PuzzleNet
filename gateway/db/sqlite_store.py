"""SQLite persistence layer adhering strictly to PuzzleNet Protocol v1 Schema."""

from __future__ import annotations

import json
import math
import sqlite3
import threading
from contextlib import closing
from pathlib import Path
from typing import Any

from gateway.bridge.protocol import (
    DETECTOR_EVENT_TYPES,
    sanitize_payload,
    utc_now_iso,
)


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS sessions (
    session_id TEXT PRIMARY KEY,
    difficulty INTEGER NOT NULL,
    status TEXT NOT NULL,
    wrong_a INTEGER DEFAULT 0,
    wrong_b INTEGER DEFAULT 0,
    reset_count INTEGER DEFAULT 0,
    started_at_utc TEXT NOT NULL,
    ended_at_utc TEXT,
    duration_a_ms INTEGER,
    duration_b_ms INTEGER
);

CREATE TABLE IF NOT EXISTS events (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id TEXT UNIQUE NOT NULL,
    session_id TEXT,
    src TEXT NOT NULL,
    event_type TEXT NOT NULL,
    seq INTEGER,
    t_ms INTEGER,
    received_at_utc TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    synced_coreiot INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS commands (
    cmd_id TEXT PRIMARY KEY,
    source TEXT NOT NULL,
    method TEXT NOT NULL,
    params_json TEXT,
    status TEXT NOT NULL,
    response_json TEXT,
    latency_ms INTEGER,
    created_at_utc TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_events_session_id ON events(session_id);
CREATE INDEX IF NOT EXISTS idx_events_event_type ON events(event_type);
CREATE INDEX IF NOT EXISTS idx_events_received_at ON events(received_at_utc);
CREATE INDEX IF NOT EXISTS idx_events_synced ON events(synced_coreiot);
CREATE INDEX IF NOT EXISTS idx_commands_created_at ON commands(created_at_utc);
"""


class SQLiteStore:
    """Thread-safe SQLite repository shared by Mock Gateway, MQTT Adapter, T10, and N06."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self.duplicate_events_blocked = 0
        self.total_event_ingest_attempts = 0
        self.init_db()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA busy_timeout=5000;")
        return conn

    def init_db(self) -> None:
        with self._lock:
            with closing(self._connect()) as conn:
                conn.execute("PRAGMA journal_mode=WAL;")
                conn.execute("PRAGMA synchronous=NORMAL;")
                with conn:
                    conn.executescript(SCHEMA_SQL)

    # ------------------------------------------------------------------
    # Sessions
    # ------------------------------------------------------------------
    def upsert_session(
        self,
        session_id: str,
        difficulty: int,
        status: str,
        wrong_a: int = 0,
        wrong_b: int = 0,
        reset_count: int = 0,
        started_at_utc: str | None = None,
        ended_at_utc: str | None = None,
        duration_a_ms: int | None = None,
        duration_b_ms: int | None = None,
    ) -> None:
        now_utc = started_at_utc or utc_now_iso()
        with self._lock:
            with closing(self._connect()) as conn:
                with conn:
                    conn.execute(
                        """
                        INSERT INTO sessions (
                        session_id, difficulty, status, wrong_a, wrong_b,
                        reset_count, started_at_utc, ended_at_utc,
                        duration_a_ms, duration_b_ms
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(session_id) DO UPDATE SET
                        difficulty = excluded.difficulty,
                        status = excluded.status,
                        wrong_a = excluded.wrong_a,
                        wrong_b = excluded.wrong_b,
                        reset_count = excluded.reset_count,
                        ended_at_utc = COALESCE(excluded.ended_at_utc, sessions.ended_at_utc),
                        duration_a_ms = COALESCE(excluded.duration_a_ms, sessions.duration_a_ms),
                        duration_b_ms = COALESCE(excluded.duration_b_ms, sessions.duration_b_ms)
                    """,
                    (
                        session_id,
                        int(difficulty),
                        str(status),
                        int(wrong_a),
                        int(wrong_b),
                        int(reset_count),
                        now_utc,
                        ended_at_utc,
                        duration_a_ms,
                        duration_b_ms,
                    ),
                )

    def get_session(self, session_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM sessions WHERE session_id = ?", (session_id,)
            ).fetchone()
            return dict(row) if row else None

    def list_sessions(self, limit: int = 50) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT * FROM sessions ORDER BY started_at_utc DESC LIMIT ?",
                (int(limit),),
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Events (with UNIQUE(event_id) deduplication & CoreIOT sync flag)
    # ------------------------------------------------------------------
    def insert_event(
        self,
        event_id: str,
        session_id: str | None,
        src: str,
        event_type: str,
        seq: int | None,
        t_ms: int | None,
        payload: dict[str, Any],
        received_at_utc: str | None = None,
        synced_coreiot: int = 0,
    ) -> tuple[bool, int | None]:
        """
        Insert event with strict UNIQUE(event_id) deduplication and payload sanitization.
        Returns (inserted: bool, row_id: int | None).
        """
        safe_payload = sanitize_payload(payload)
        payload_json = json.dumps(safe_payload, ensure_ascii=False)
        ts_utc = received_at_utc or utc_now_iso()

        with self._lock:
            self.total_event_ingest_attempts += 1
            with closing(self._connect()) as conn:
                with conn:
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO events (
                            event_id, session_id, src, event_type, seq, t_ms,
                            received_at_utc, payload_json, synced_coreiot
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(event_id),
                            session_id,
                            str(src),
                            str(event_type),
                            seq,
                            t_ms,
                            ts_utc,
                            payload_json,
                            int(synced_coreiot),
                        ),
                    )
                    if cur.rowcount == 0:
                        self.duplicate_events_blocked += 1
                        return False, None
                    return True, int(cur.lastrowid)

    def has_event_id(self, event_id: str) -> bool:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT 1 FROM events WHERE event_id = ? LIMIT 1", (event_id,)
            ).fetchone()
            return row is not None

    def has_event_for_session(self, session_id: str, event_type: str) -> bool:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT 1 FROM events WHERE session_id = ? AND event_type = ? LIMIT 1",
                (session_id, event_type),
            ).fetchone()
            return row is not None

    def get_unsynced_events(self, limit: int = 20) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT * FROM events
                WHERE synced_coreiot = 0
                ORDER BY id ASC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
            return [self._row_to_event(r) for r in rows]

    def mark_event_synced(self, row_id: int) -> None:
        with self._lock:
            with closing(self._connect()) as conn:
                with conn:
                    conn.execute(
                        "UPDATE events SET synced_coreiot = 1 WHERE id = ?",
                        (int(row_id),),
                    )

    def count_unsynced_events(self) -> int:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM events WHERE synced_coreiot = 0"
            ).fetchone()
            return int(row["cnt"]) if row else 0

    def query_events(
        self,
        event_type: str | None = None,
        session_id: str | None = None,
        src: str | None = None,
        from_utc: str | None = None,
        to_utc: str | None = None,
        limit: int = 100,
        offset: int = 0,
        order_asc: bool = False,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []

        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        if session_id:
            clauses.append("session_id LIKE ?")
            params.append(f"%{session_id}%")
        if src:
            clauses.append("src = ?")
            params.append(src)
        if from_utc:
            clauses.append("received_at_utc >= ?")
            params.append(from_utc)
        if to_utc:
            clauses.append("received_at_utc <= ?")
            params.append(to_utc)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        direction = "ASC" if order_asc else "DESC"
        sql = f"""
            SELECT * FROM events
            {where_sql}
            ORDER BY id {direction}
            LIMIT ? OFFSET ?
        """
        params.extend([max(1, min(int(limit), 5000)), max(0, int(offset))])

        with closing(self._connect()) as conn:
            rows = conn.execute(sql, params).fetchall()
            return [self._row_to_event(r) for r in rows]

    def get_distinct_event_types(self) -> list[str]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                "SELECT DISTINCT event_type FROM events ORDER BY event_type ASC"
            ).fetchall()
            return [str(r["event_type"]) for r in rows]

    def get_distinct_sessions(self) -> list[str]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT DISTINCT session_id FROM events
                WHERE session_id IS NOT NULL AND session_id != ''
                ORDER BY session_id DESC
                """
            ).fetchall()
            return [str(r["session_id"]) for r in rows]

    def _row_to_event(self, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        try:
            item["payload"] = sanitize_payload(json.loads(item["payload_json"]))
        except (ValueError, TypeError):
            item["payload"] = {}
        return item

    # ------------------------------------------------------------------
    # Commands (RPC & T10 Command Log + Latency)
    # ------------------------------------------------------------------
    def record_command(
        self,
        cmd_id: str,
        source: str,
        method: str,
        params: dict[str, Any] | None,
        status: str,
        response: dict[str, Any] | None = None,
        latency_ms: int | float | None = None,
        created_at_utc: str | None = None,
    ) -> bool:
        """Insert command row; returns False if cmd_id already exists (duplicate protection)."""
        safe_params = sanitize_payload(params or {})
        safe_resp = sanitize_payload(response) if response is not None else None
        lat_int = int(round(latency_ms)) if latency_ms is not None else None
        ts_utc = created_at_utc or utc_now_iso()

        with self._lock:
            with closing(self._connect()) as conn:
                with conn:
                    cur = conn.execute(
                        """
                        INSERT OR IGNORE INTO commands (
                            cmd_id, source, method, params_json, status,
                            response_json, latency_ms, created_at_utc
                        )
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(cmd_id),
                            str(source),
                            str(method),
                            json.dumps(safe_params, ensure_ascii=False),
                            str(status),
                            json.dumps(safe_resp, ensure_ascii=False) if safe_resp is not None else None,
                            lat_int,
                            ts_utc,
                        ),
                    )
                    return cur.rowcount > 0

    def update_command_result(
        self,
        cmd_id: str,
        status: str,
        response: dict[str, Any] | None,
        latency_ms: int | float | None,
    ) -> None:
        safe_resp = sanitize_payload(response) if response is not None else None
        lat_int = int(round(latency_ms)) if latency_ms is not None else None
        with self._lock:
            with closing(self._connect()) as conn:
                with conn:
                    conn.execute(
                        """
                        UPDATE commands
                        SET status = ?, response_json = ?, latency_ms = ?
                        WHERE cmd_id = ?
                        """,
                        (
                            str(status),
                            json.dumps(safe_resp, ensure_ascii=False) if safe_resp is not None else None,
                            lat_int,
                            str(cmd_id),
                        ),
                    )

    def get_command(self, cmd_id: str) -> dict[str, Any] | None:
        with closing(self._connect()) as conn:
            row = conn.execute(
                "SELECT * FROM commands WHERE cmd_id = ?", (str(cmd_id),)
            ).fetchone()
            return self._row_to_command(row) if row else None

    def list_recent_commands(self, limit: int = 20) -> list[dict[str, Any]]:
        with closing(self._connect()) as conn:
            rows = conn.execute(
                """
                SELECT * FROM commands
                ORDER BY created_at_utc DESC, rowid DESC
                LIMIT ?
                """,
                (int(limit),),
            ).fetchall()
            return [self._row_to_command(r) for r in rows]

    def _row_to_command(self, row: sqlite3.Row) -> dict[str, Any]:
        item = dict(row)
        try:
            item["params"] = sanitize_payload(json.loads(item["params_json"])) if item["params_json"] else {}
        except (ValueError, TypeError):
            item["params"] = {}
        try:
            item["response"] = sanitize_payload(json.loads(item["response_json"])) if item["response_json"] else {}
        except (ValueError, TypeError):
            item["response"] = {}
        return item

    # ------------------------------------------------------------------
    # Analytics Summary (N06)
    # ------------------------------------------------------------------
    def get_analytics_summary(
        self,
        event_type: str | None = None,
        session_id: str | None = None,
        from_utc: str | None = None,
        to_utc: str | None = None,
    ) -> dict[str, Any]:
        clauses: list[str] = []
        params: list[Any] = []
        if event_type:
            clauses.append("event_type = ?")
            params.append(event_type)
        if session_id:
            clauses.append("session_id LIKE ?")
            params.append(f"%{session_id}%")
        if from_utc:
            clauses.append("received_at_utc >= ?")
            params.append(from_utc)
        if to_utc:
            clauses.append("received_at_utc <= ?")
            params.append(to_utc)

        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""

        with closing(self._connect()) as conn:
            # 1. Event counts by event_type
            type_rows = conn.execute(
                f"""
                SELECT event_type, COUNT(*) AS cnt
                FROM events
                {where_sql}
                GROUP BY event_type
                ORDER BY cnt DESC, event_type ASC
                """,
                params,
            ).fetchall()
            events_by_type = {str(r["event_type"]): int(r["cnt"]) for r in type_rows}
            total_events = sum(events_by_type.values())
            detected_events = sum(
                cnt for et, cnt in events_by_type.items() if et in DETECTOR_EVENT_TYPES
            )

            # 2. Sessions summary (filtered by session_id / time range if supplied)
            sess_clauses: list[str] = []
            sess_params: list[Any] = []
            if session_id:
                sess_clauses.append("session_id LIKE ?")
                sess_params.append(f"%{session_id}%")
            if from_utc:
                sess_clauses.append("started_at_utc >= ?")
                sess_params.append(from_utc)
            if to_utc:
                sess_clauses.append("started_at_utc <= ?")
                sess_params.append(to_utc)
            sess_where = f"WHERE {' AND '.join(sess_clauses)}" if sess_clauses else ""

            sess_rows = conn.execute(
                f"SELECT * FROM sessions {sess_where} ORDER BY started_at_utc DESC",
                sess_params,
            ).fetchall()

            win_loss_by_difficulty: dict[str, dict[str, int]] = {
                str(n): {"win": 0, "loss": 0, "other": 0} for n in range(3, 7)
            }
            dur_a_list: list[float] = []
            dur_b_list: list[float] = []
            recent_session_durations: list[dict[str, Any]] = []
            total_wins = 0
            total_losses = 0

            for r in sess_rows:
                diff_key = str(r["difficulty"])
                if diff_key not in win_loss_by_difficulty:
                    win_loss_by_difficulty[diff_key] = {"win": 0, "loss": 0, "other": 0}

                st = str(r["status"]).upper()
                if st == "DONE":
                    win_loss_by_difficulty[diff_key]["win"] += 1
                    total_wins += 1
                elif st == "FAIL":
                    win_loss_by_difficulty[diff_key]["loss"] += 1
                    total_losses += 1
                else:
                    win_loss_by_difficulty[diff_key]["other"] += 1

                da_s = round(r["duration_a_ms"] / 1000.0, 2) if r["duration_a_ms"] is not None else None
                db_s = round(r["duration_b_ms"] / 1000.0, 2) if r["duration_b_ms"] is not None else None
                if da_s is not None:
                    dur_a_list.append(da_s)
                if db_s is not None:
                    dur_b_list.append(db_s)

                if len(recent_session_durations) < 12 and (da_s is not None or db_s is not None):
                    recent_session_durations.append(
                        {
                            "session_id": r["session_id"],
                            "difficulty": r["difficulty"],
                            "status": st,
                            "duration_a_s": da_s or 0.0,
                            "duration_b_s": db_s or 0.0,
                        }
                    )

            recent_session_durations.reverse()

            avg_duration_a_s = round(sum(dur_a_list) / len(dur_a_list), 2) if dur_a_list else 0.0
            avg_duration_b_s = round(sum(dur_b_list) / len(dur_b_list), 2) if dur_b_list else 0.0

            # 3. RPC latency stats
            lat_rows = conn.execute(
                "SELECT latency_ms FROM commands WHERE latency_ms IS NOT NULL ORDER BY latency_ms ASC"
            ).fetchall()
            latencies = [int(r["latency_ms"]) for r in lat_rows]
            rpc_stats = self._compute_latency_stats(latencies)

            unsynced_count = conn.execute(
                "SELECT COUNT(*) AS cnt FROM events WHERE synced_coreiot = 0"
            ).fetchone()["cnt"]

            # Verify zero duplicate event_ids exist in SQLite
            dup_in_db = conn.execute(
                "SELECT COUNT(*) AS cnt FROM (SELECT event_id FROM events GROUP BY event_id HAVING COUNT(*) > 1)"
            ).fetchone()["cnt"]

        finished_sessions = total_wins + total_losses
        win_rate_pct = round((total_wins / finished_sessions) * 100.0, 1) if finished_sessions else 0.0

        return {
            "total_events": total_events,
            "detected_events": detected_events,
            "total_sessions": len(sess_rows),
            "total_wins": total_wins,
            "total_losses": total_losses,
            "win_rate_pct": win_rate_pct,
            "unsynced_events": int(unsynced_count),
            "duplicate_rows_in_db": int(dup_in_db),
            "duplicate_events_blocked": self.duplicate_events_blocked,
            "events_by_type": events_by_type,
            "win_loss_by_difficulty": win_loss_by_difficulty,
            "avg_duration_a_s": avg_duration_a_s,
            "avg_duration_b_s": avg_duration_b_s,
            "recent_session_durations": recent_session_durations,
            "rpc_latency_stats": rpc_stats,
            "available_event_types": self.get_distinct_event_types(),
            "available_sessions": self.get_distinct_sessions(),
        }

    @staticmethod
    def _compute_latency_stats(values: list[int]) -> dict[str, Any]:
        if not values:
            return {"count": 0, "min_ms": None, "mean_ms": None, "p95_ms": None, "max_ms": None}
        sorted_vals = sorted(values)
        n = len(sorted_vals)
        p95_idx = min(n - 1, max(0, math.ceil(0.95 * n) - 1))
        return {
            "count": n,
            "min_ms": sorted_vals[0],
            "mean_ms": round(sum(sorted_vals) / n, 2),
            "p95_ms": sorted_vals[p95_idx],
            "max_ms": sorted_vals[-1],
        }
