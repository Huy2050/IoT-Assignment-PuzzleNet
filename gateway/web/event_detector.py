"""Application-level Event Detector for N06 Event Analytics Dashboard.

Detects high-level application events from raw device/gateway events and RPC errors,
and persists them into SQLite `events` table with deterministic `UNIQUE(event_id)` keys
so reloads, retries, and server restarts never produce duplicates.
"""

from __future__ import annotations

import logging
from typing import Any

from gateway.bridge.protocol import PROTOCOL_VERSION, sanitize_payload, utc_now_iso
from gateway.db.sqlite_store import SQLiteStore

logger = logging.getLogger("puzzlenet.event_detector")


class EventDetector:
    """Automatic application-level event detector for PuzzleNet (N06)."""

    def __init__(self, store: SQLiteStore) -> None:
        self.store = store
        self._last_node_a_online: bool | None = None

    def process_raw_event(
        self,
        raw_event: dict[str, Any],
        received_at_utc: str | None = None,
    ) -> list[dict[str, Any]]:
        """
        Analyze a raw Protocol v1 event and persist any derived high-level N06 events.
        Idempotent via deterministic event_id + UNIQUE(event_id) in SQLite.
        Returns list of newly inserted detected events.
        """
        detected: list[dict[str, Any]] = []
        event_type = str(raw_event.get("type") or raw_event.get("event_type") or "").upper()
        session_id = raw_event.get("session_id") or "SYS"
        src = str(raw_event.get("src") or "GW").upper()
        seq = raw_event.get("seq")
        seq_token = str(seq) if seq is not None else str(raw_event.get("event_id") or "0")
        t_ms = raw_event.get("t_ms")
        data = sanitize_payload(raw_event.get("data") if isinstance(raw_event.get("data"), dict) else {})
        ts_utc = received_at_utc or utc_now_iso()

        # Never re-analyze our own detected events
        if event_type in {
            "WRONG_STREAK_WARNING",
            "SESSION_COMPLETED",
            "SESSION_FAILED",
            "NODE_A_DISCONNECTED",
            "NODE_A_RECOVERED",
            "RPC_EXECUTION_ERROR",
        }:
            return detected

        wrong_a = int(data.get("wrong_a", 0) or 0)
        wrong_b = int(data.get("wrong_b", 0) or 0)
        wrong_attempts = int(
            data.get("wrong_attempts")
            if data.get("wrong_attempts") is not None
            else (wrong_a + wrong_b)
        )
        state = str(data.get("state") or "").upper()
        difficulty = data.get("difficulty")
        duration_a_s = self._extract_duration_s(data, "duration_a_s", "duration_a_ms")
        duration_b_s = self._extract_duration_s(data, "duration_b_s", "duration_b_ms")

        # 1. WRONG_STREAK_WARNING: >= 2 wrong attempts in the same session (early warning before 3-wrong fail)
        if wrong_attempts >= 2 and session_id != "SYS" and event_type in {
            "A_WRONG",
            "B_WRONG",
            "GAME_STATE",
            "FAIL",
        }:
            if not self.store.has_event_for_session(session_id, "WRONG_STREAK_WARNING"):
                det_id = f"DET-{session_id}-{seq_token}-WS"
                det_data = {
                    "state": state or "AINPUT",
                    "difficulty": difficulty,
                    "wrong_a": wrong_a,
                    "wrong_b": wrong_b,
                    "wrong_attempts": wrong_attempts,
                    "trigger_event_id": raw_event.get("event_id"),
                    "message": f"Canh bao sai lien tiep ({wrong_attempts} lan) tai phien {session_id}",
                }
                ev = self._record_detected(
                    det_id=det_id,
                    session_id=session_id,
                    event_type="WRONG_STREAK_WARNING",
                    seq=seq,
                    t_ms=t_ms,
                    data=det_data,
                    received_at_utc=ts_utc,
                )
                if ev:
                    detected.append(ev)

        # 2. SESSION_COMPLETED
        if (event_type == "COMPLETE" or state == "DONE") and session_id != "SYS":
            if not self.store.has_event_for_session(session_id, "SESSION_COMPLETED"):
                det_id = f"DET-{session_id}-{seq_token}-DONE"
                det_data = {
                    "state": "DONE",
                    "difficulty": difficulty,
                    "step_a": data.get("step_a"),
                    "step_b": data.get("step_b"),
                    "wrong_a": wrong_a,
                    "wrong_b": wrong_b,
                    "wrong_attempts": wrong_attempts,
                    "duration_a_s": duration_a_s,
                    "duration_b_s": duration_b_s,
                    "trigger_event_id": raw_event.get("event_id"),
                    "message": f"Phien {session_id} hoan thanh (N={difficulty}, A={duration_a_s}s, B={duration_b_s}s)",
                }
                ev = self._record_detected(
                    det_id=det_id,
                    session_id=session_id,
                    event_type="SESSION_COMPLETED",
                    seq=seq,
                    t_ms=t_ms,
                    data=det_data,
                    received_at_utc=ts_utc,
                )
                if ev:
                    detected.append(ev)

        # 3. SESSION_FAILED
        if (event_type in {"FAIL", "TIMEOUT"} or state == "FAIL") and session_id != "SYS":
            if not self.store.has_event_for_session(session_id, "SESSION_FAILED"):
                reason = data.get("reason")
                if not reason:
                    if event_type == "TIMEOUT":
                        reason = "SESSION_TIMEOUT"
                    elif wrong_attempts >= 3:
                        reason = "WRONG_LIMIT_EXCEEDED"
                    else:
                        reason = "SESSION_FAIL"
                det_id = f"DET-{session_id}-{seq_token}-FAIL"
                det_data = {
                    "state": "FAIL",
                    "reason": reason,
                    "difficulty": difficulty,
                    "step_a": data.get("step_a"),
                    "step_b": data.get("step_b"),
                    "wrong_a": wrong_a,
                    "wrong_b": wrong_b,
                    "wrong_attempts": wrong_attempts,
                    "duration_a_s": duration_a_s,
                    "duration_b_s": duration_b_s,
                    "trigger_event_id": raw_event.get("event_id"),
                    "message": f"Phien {session_id} that bai ({reason}, tong sai={wrong_attempts})",
                }
                ev = self._record_detected(
                    det_id=det_id,
                    session_id=session_id,
                    event_type="SESSION_FAILED",
                    seq=seq,
                    t_ms=t_ms,
                    data=det_data,
                    received_at_utc=ts_utc,
                )
                if ev:
                    detected.append(ev)

        # 4. NODE_A_DISCONNECTED
        node_a_flag = data.get("node_a_online")
        is_offline_ev = (event_type == "OFFLINE" and src in {"A", "B", "GW"}) or (
            node_a_flag is False and self._last_node_a_online is not False
        )
        if is_offline_ev:
            self._last_node_a_online = False
            det_id = f"DET-{session_id}-{seq_token}-OFF"
            det_data = {
                "state": state or "IDLE",
                "node_a_online": False,
                "heartbeat_gap_ms": data.get("heartbeat_gap_ms", 6000),
                "trigger_event_id": raw_event.get("event_id"),
                "message": f"Mat ket noi Node A (heartbeat timeout >= {data.get('heartbeat_gap_ms', 6000)}ms)",
            }
            ev = self._record_detected(
                det_id=det_id,
                session_id=session_id if session_id != "SYS" else None,
                event_type="NODE_A_DISCONNECTED",
                seq=seq,
                t_ms=t_ms,
                data=det_data,
                received_at_utc=ts_utc,
            )
            if ev:
                detected.append(ev)

        # 5. NODE_A_RECOVERED
        is_online_ev = (event_type in {"ONLINE", "NODE_A_ONLINE", "RECOVERED"} and src in {"A", "B", "GW"}) or (
            node_a_flag is True and self._last_node_a_online is False
        )
        if is_online_ev:
            self._last_node_a_online = True
            det_id = f"DET-{session_id}-{seq_token}-REC"
            det_data = {
                "state": state or "IDLE",
                "node_a_online": True,
                "trigger_event_id": raw_event.get("event_id"),
                "message": "Node A da ket noi lai (heartbeat phuc hoi)",
            }
            ev = self._record_detected(
                det_id=det_id,
                session_id=session_id if session_id != "SYS" else None,
                event_type="NODE_A_RECOVERED",
                seq=seq,
                t_ms=t_ms,
                data=det_data,
                received_at_utc=ts_utc,
            )
            if ev:
                detected.append(ev)
        elif isinstance(node_a_flag, bool) and self._last_node_a_online is None:
            self._last_node_a_online = node_a_flag

        return detected

    def on_rpc_command_result(
        self,
        cmd_id: str,
        source: str,
        method: str,
        status: str,
        error: str | None,
        session_id: str | None = None,
        latency_ms: int | float | None = None,
        state: str | None = None,
    ) -> dict[str, Any] | None:
        """Record RPC_EXECUTION_ERROR whenever an RPC/command is REJECTED or TIMEOUT."""
        if str(status).upper() not in {"REJECTED", "TIMEOUT"}:
            return None

        sess_token = session_id or "SYS"
        det_id = f"DET-{sess_token}-RPC-{cmd_id}"
        det_data = {
            "cmd_id": cmd_id,
            "source": source,
            "method": method,
            "status": status,
            "error": error or status,
            "state": state or "UNKNOWN",
            "rpc_latency_ms": round(float(latency_ms), 2) if latency_ms is not None else None,
            "message": f"Lenh {method} ({source}) that bai: {status} ({error or 'N/A'})",
        }
        return self._record_detected(
            det_id=det_id,
            session_id=session_id,
            event_type="RPC_EXECUTION_ERROR",
            seq=None,
            t_ms=None,
            data=det_data,
            received_at_utc=utc_now_iso(),
        )

    def scan_existing_events(self, limit: int = 500) -> list[dict[str, Any]]:
        """
        Idempotent catch-up scan over stored raw events (useful when TV2 Gateway Core
        writes directly into shared SQLite or after service restart).
        """
        rows = self.store.query_events(limit=limit, order_asc=True)
        newly_detected: list[dict[str, Any]] = []
        for row in rows:
            payload = row.get("payload") or {}
            raw = {
                "v": payload.get("v", PROTOCOL_VERSION),
                "session_id": row.get("session_id"),
                "event_id": row.get("event_id"),
                "src": row.get("src"),
                "type": row.get("event_type"),
                "seq": row.get("seq"),
                "t_ms": row.get("t_ms"),
                "data": payload.get("data") if isinstance(payload.get("data"), dict) else payload,
            }
            newly_detected.extend(
                self.process_raw_event(raw, received_at_utc=row.get("received_at_utc"))
            )
        return newly_detected

    def _record_detected(
        self,
        det_id: str,
        session_id: str | None,
        event_type: str,
        seq: int | None,
        t_ms: int | None,
        data: dict[str, Any],
        received_at_utc: str,
    ) -> dict[str, Any] | None:
        clean_data = sanitize_payload(data)
        envelope = {
            "v": PROTOCOL_VERSION,
            "session_id": session_id,
            "event_id": det_id,
            "src": "GW",
            "type": event_type,
            "seq": seq,
            "t_ms": t_ms,
            "data": clean_data,
        }
        # Detected analytics events are local N06 records; mark synced_coreiot=1
        # so they do not overwrite raw telemetry keys (e.g. event_type/node_a_online) on CoreIOT.
        inserted, row_id = self.store.insert_event(
            event_id=det_id,
            session_id=session_id,
            src="GW",
            event_type=event_type,
            seq=seq,
            t_ms=t_ms,
            payload=envelope,
            received_at_utc=received_at_utc,
            synced_coreiot=1,
        )
        if inserted:
            logger.info("[N06-DETECTOR] Detected %s (event_id=%s, session=%s)", event_type, det_id, session_id)
            return {
                "id": row_id,
                "event_id": det_id,
                "session_id": session_id,
                "src": "GW",
                "event_type": event_type,
                "received_at_utc": received_at_utc,
                "data": clean_data,
            }
        return None

    @staticmethod
    def _extract_duration_s(data: dict[str, Any], sec_key: str, ms_key: str) -> float | None:
        if data.get(sec_key) is not None:
            return round(float(data[sec_key]), 2)
        if data.get(ms_key) is not None:
            return round(float(data[ms_key]) / 1000.0, 2)
        return None
