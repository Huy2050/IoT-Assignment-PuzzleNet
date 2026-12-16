"""Mock Gateway Engine & Standalone HTTP API (Protocol v1) for PuzzleNet TV3.

Replaces TV2 Gateway Core + YoloUNO/Box A when MOCK_MODE=true so TV3 can develop
and demo T08, T10, T11, T12, T13, and N06 without hardware.
"""

from __future__ import annotations

import logging
import os
import random
import re
import threading
import time
import uuid
from contextlib import asynccontextmanager
from typing import Any

from dotenv import load_dotenv
from fastapi import FastAPI, Query
from pydantic import BaseModel, Field

from gateway.bridge.protocol import (
    DEFAULT_PEER_TIMEOUT_MS,
    MAX_WRONG_ATTEMPTS,
    PAUSABLE_STATES,
    PROTOCOL_VERSION,
    STARTABLE_STATES,
    normalize_rpc_request,
    sanitize_payload,
    utc_now_iso,
)
from gateway.db.sqlite_store import SQLiteStore
from gateway.web.event_detector import EventDetector

logger = logging.getLogger("puzzlenet.mock_gateway")

COLORS = ("RED", "BLUE", "YELLOW", "GREEN")


class MockGatewayEngine:
    """Protocol v1 compliant Mock Gateway + Scenario Simulator."""

    def __init__(
        self,
        store: SQLiteStore,
        detector: EventDetector | None = None,
        peer_timeout_ms: int = DEFAULT_PEER_TIMEOUT_MS,
        start_heartbeat_thread: bool = True,
    ) -> None:
        self.store = store
        self.detector = detector or EventDetector(store)
        self.peer_timeout_ms = int(peer_timeout_ms)
        self._lock = threading.RLock()
        self._stop_event = threading.Event()

        # Runtime state (Hộp B is Source of Truth; mock simulates Hộp B + Hộp A)
        self._boot_mono = time.monotonic()
        self.session_counter = self._init_session_counter()
        self.seq_counter = self._init_seq_counter()

        self.session_id: str | None = None
        self.state: str = "IDLE"
        self._prev_state: str = "IDLE"
        self.difficulty: int = 3
        self.step_a: int = 0
        self.step_b: int = 0
        self.wrong_a: int = 0
        self.wrong_b: int = 0
        self.reset_count: int = 0
        self.duration_a_ms: int | None = None
        self.duration_b_ms: int | None = None
        self.session_started_utc: str | None = None
        self._session_start_mono: float | None = None
        self._b_start_mono: float | None = None

        # Secret numbers kept strictly in-memory on simulated Box B (NEVER exposed!)
        self._secret_colors: list[str] = []
        self._secret_numbers: list[int] = []

        # Connectivity flags
        self.serial_connected: bool = True
        self.node_a_online: bool = True
        self.node_b_online: bool = True
        self._heartbeat_enabled: bool = True
        self._last_heartbeat_mono: float = time.monotonic()
        self._pending_offline_timeout_ms: int = self.peer_timeout_ms
        self._last_rpc_latency_ms: float | None = None

        self._hb_thread: threading.Thread | None = None
        if start_heartbeat_thread:
            self.start_monitor()

    def _init_session_counter(self) -> int:
        max_num = 0
        for s in self.store.list_sessions(limit=500):
            m = re.match(r"^S(\d+)$", str(s.get("session_id", "")))
            if m:
                max_num = max(max_num, int(m.group(1)))
        return max_num

    def _init_seq_counter(self) -> int:
        rows = self.store.query_events(limit=100, order_asc=False)
        max_seq = 0
        for r in rows:
            if isinstance(r.get("seq"), int):
                max_seq = max(max_seq, r["seq"])
        return max_seq

    def start_monitor(self) -> None:
        if self._hb_thread and self._hb_thread.is_alive():
            return
        self._stop_event.clear()
        self._hb_thread = threading.Thread(
            target=self._heartbeat_monitor_loop,
            name="mock-heartbeat-monitor",
            daemon=True,
        )
        self._hb_thread.start()

    def stop_monitor(self) -> None:
        self._stop_event.set()
        if self._hb_thread and self._hb_thread.is_alive():
            self._hb_thread.join(timeout=2.0)

    def _heartbeat_monitor_loop(self) -> None:
        while not self._stop_event.is_set():
            time.sleep(0.2)
            with self._lock:
                now = time.monotonic()
                if self._heartbeat_enabled:
                    # Simulate TV1 ESP-NOW HEARTBEAT every 2000ms
                    if (now - self._last_heartbeat_mono) >= 2.0:
                        self._last_heartbeat_mono = now
                else:
                    elapsed_ms = int((now - self._last_heartbeat_mono) * 1000)
                    if self.node_a_online and elapsed_ms >= self._pending_offline_timeout_ms:
                        self._transition_node_a_offline(elapsed_ms)

    def _next_seq(self) -> int:
        self.seq_counter += 1
        return self.seq_counter

    def _device_t_ms(self) -> int:
        return int((time.monotonic() - self._boot_mono) * 1000)

    def _generate_secret_sequence(self, n: int) -> tuple[list[str], list[int]]:
        """Generate N colors and N secret numbers in {10..90} with no adjacent repeats."""
        colors = [random.choice(COLORS) for _ in range(n)]
        pool = [10, 20, 30, 40, 50, 60, 70, 80, 90]
        numbers: list[int] = []
        for _ in range(n):
            choices = [x for x in pool if not numbers or x != numbers[-1]]
            numbers.append(random.choice(choices))
        return colors, numbers

    def _make_event_id(self, src: str, seq: int) -> str:
        sess = self.session_id or "SYS"
        return f"{src}-{sess}-{seq:05d}"

    def _current_data_snapshot(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        snap: dict[str, Any] = {
            "state": self.state,
            "difficulty": self.difficulty,
            "step_a": self.step_a,
            "step_b": self.step_b,
            "wrong_a": self.wrong_a,
            "wrong_b": self.wrong_b,
            "wrong_attempts": self.wrong_a + self.wrong_b,
            "node_a_online": self.node_a_online,
            "node_b_online": self.node_b_online,
        }
        if self.duration_a_ms is not None:
            snap["duration_a_ms"] = self.duration_a_ms
            snap["duration_a_s"] = round(self.duration_a_ms / 1000.0, 2)
        if self.duration_b_ms is not None:
            snap["duration_b_ms"] = self.duration_b_ms
            snap["duration_b_s"] = round(self.duration_b_ms / 1000.0, 2)
        if self._last_rpc_latency_ms is not None:
            snap["rpc_latency_ms"] = round(self._last_rpc_latency_ms, 2)
        if extra:
            snap.update(extra)
        return sanitize_payload(snap)

    def _persist_session(self, ended: bool = False) -> None:
        if not self.session_id:
            return
        self.store.upsert_session(
            session_id=self.session_id,
            difficulty=self.difficulty,
            status=self.state,
            wrong_a=self.wrong_a,
            wrong_b=self.wrong_b,
            reset_count=self.reset_count,
            started_at_utc=self.session_started_utc or utc_now_iso(),
            ended_at_utc=utc_now_iso() if ended else None,
            duration_a_ms=self.duration_a_ms,
            duration_b_ms=self.duration_b_ms,
        )

    def ingest_raw_event(
        self,
        event: dict[str, Any],
        received_at_utc: str | None = None,
    ) -> dict[str, Any]:
        """
        Ingest a Protocol v1 event with strict UNIQUE(event_id) deduplication
        and automatic EventDetector processing.
        """
        safe_event = sanitize_payload(event)
        event_id = str(safe_event.get("event_id") or f"GW-{uuid.uuid4().hex[:10]}")
        session_id = safe_event.get("session_id")
        src = str(safe_event.get("src") or "B").upper()
        event_type = str(safe_event.get("type") or safe_event.get("event_type") or "GAME_STATE").upper()
        seq = safe_event.get("seq")
        t_ms = safe_event.get("t_ms")
        ts_utc = received_at_utc or utc_now_iso()

        inserted, row_id = self.store.insert_event(
            event_id=event_id,
            session_id=session_id,
            src=src,
            event_type=event_type,
            seq=seq,
            t_ms=t_ms,
            payload=safe_event,
            received_at_utc=ts_utc,
            synced_coreiot=0,
        )

        detected: list[dict[str, Any]] = []
        if inserted:
            detected = self.detector.process_raw_event(safe_event, received_at_utc=ts_utc)
            logger.info(
                "[MOCK] Stored event %s (type=%s, session=%s, detected=%d)",
                event_id,
                event_type,
                session_id,
                len(detected),
            )
        else:
            logger.info("[MOCK] Duplicate event_id=%s blocked by UNIQUE constraint (idempotent ACK)", event_id)

        return {
            "event_id": event_id,
            "inserted": inserted,
            "duplicate": not inserted,
            "row_id": row_id,
            "detected_events": detected,
        }

    def _emit_event(
        self,
        src: str,
        event_type: str,
        extra_data: dict[str, Any] | None = None,
        event_id: str | None = None,
    ) -> dict[str, Any]:
        seq = self._next_seq()
        ev_id = event_id or self._make_event_id(src, seq)
        payload = {
            "v": PROTOCOL_VERSION,
            "session_id": self.session_id,
            "event_id": ev_id,
            "src": src,
            "type": event_type,
            "seq": seq,
            "t_ms": self._device_t_ms(),
            "data": self._current_data_snapshot(extra_data),
        }
        return self.ingest_raw_event(payload)

    # ------------------------------------------------------------------
    # Public API Operations (Protocol v1)
    # ------------------------------------------------------------------
    def get_status(self) -> dict[str, Any]:
        with self._lock:
            now = time.monotonic()
            hb_age_ms = int((now - self._last_heartbeat_mono) * 1000)
            elapsed_s = 0.0
            if self._session_start_mono is not None and self.state in {
                "SHOWING",
                "AINPUT",
                "BACTIVE",
                "PAUSED",
            }:
                elapsed_s = round(now - self._session_start_mono, 1)

            # NEVER expose _secret_numbers or _secret_colors!
            return {
                "mock_mode": True,
                "mode_label": "MOCK GATEWAY (SIMULATED)",
                "gateway_reachable": True,
                "serial_connected": self.serial_connected,
                "node_a_online": self.node_a_online,
                "node_b_online": self.node_b_online,
                "heartbeat_age_ms": hb_age_ms,
                "heartbeat_enabled": self._heartbeat_enabled,
                "peer_timeout_ms": self._pending_offline_timeout_ms,
                "session_id": self.session_id,
                "state": self.state,
                "prev_state": self._prev_state,
                "difficulty": self.difficulty,
                "step_a": self.step_a,
                "step_b": self.step_b,
                "wrong_a": self.wrong_a,
                "wrong_b": self.wrong_b,
                "wrong_attempts": self.wrong_a + self.wrong_b,
                "reset_count": self.reset_count,
                "duration_a_s": round(self.duration_a_ms / 1000.0, 2) if self.duration_a_ms is not None else None,
                "duration_b_s": round(self.duration_b_ms / 1000.0, 2) if self.duration_b_ms is not None else None,
                "elapsed_s": elapsed_s,
                "pending_sync_count": self.store.count_unsynced_events(),
                "timestamp_utc": utc_now_iso(),
            }

    def execute_command(
        self,
        cmd_id: str | None,
        source: str,
        method: Any,
        params: Any = None,
    ) -> dict[str, Any]:
        """Execute START/PAUSE/RESUME/RESET/SET_DIFFICULTY with validation & dedup."""
        t0 = time.perf_counter()
        eff_cmd_id = (cmd_id or f"CMD-{uuid.uuid4().hex[:10].upper()}").strip()
        eff_source = (source or "LOCAL_T10").strip().upper()

        with self._lock:
            # 1. Duplicate command execution guard (allow PENDING row created by rpc_handler)
            existing = self.store.get_command(eff_cmd_id)
            if existing and existing.get("status") != "PENDING":
                lat_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
                resp = {
                    "cmd_id": eff_cmd_id,
                    "ok": False,
                    "duplicate": True,
                    "session_id": self.session_id,
                    "state": self.state,
                    "error": "DUPLICATE_CMD_ID",
                    "latency_ms": lat_ms,
                    "mock_mode": True,
                }
                logger.warning("[MOCK] Rejected duplicate cmd_id=%s", eff_cmd_id)
                return resp

            # 2. Validate method and params
            norm_method, norm_params, err = normalize_rpc_request(method, params)
            if err:
                lat_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
                return self._finalize_command(
                    cmd_id=eff_cmd_id,
                    source=eff_source,
                    method=str(method or "UNKNOWN").upper(),
                    params=norm_params,
                    ok=False,
                    error=err,
                    latency_ms=lat_ms,
                )

            assert norm_method is not None

            # 3. Validate state transitions & apply command
            if norm_method == "SET_DIFFICULTY":
                if self.state not in STARTABLE_STATES:
                    return self._reject(eff_cmd_id, eff_source, norm_method, norm_params, "SESSION_ALREADY_RUNNING", t0)
                self.difficulty = int(norm_params["difficulty"])
                self._emit_event("B", "GAME_STATE", {"action": "SET_DIFFICULTY", "mock": True})

            elif norm_method == "START":
                if self.state not in STARTABLE_STATES:
                    return self._reject(eff_cmd_id, eff_source, norm_method, norm_params, "SESSION_ALREADY_RUNNING", t0)
                if not self.node_a_online:
                    return self._reject(eff_cmd_id, eff_source, norm_method, norm_params, "NODE_A_OFFLINE", t0)
                if "difficulty" in norm_params:
                    self.difficulty = int(norm_params["difficulty"])
                self._start_new_session()

            elif norm_method == "PAUSE":
                if self.state not in PAUSABLE_STATES:
                    return self._reject(eff_cmd_id, eff_source, norm_method, norm_params, "INVALID_STATE_FOR_PAUSE", t0)
                self._prev_state = self.state
                self.state = "PAUSED"
                self._persist_session(ended=False)
                self._emit_event("B", "GAME_STATE", {"action": "PAUSE", "prev_state": self._prev_state, "mock": True})

            elif norm_method == "RESUME":
                if self.state != "PAUSED":
                    return self._reject(eff_cmd_id, eff_source, norm_method, norm_params, "NOT_PAUSED", t0)
                self.state = self._prev_state if self._prev_state in PAUSABLE_STATES else "AINPUT"
                self._persist_session(ended=False)
                self._emit_event("B", "GAME_STATE", {"action": "RESUME", "mock": True})

            elif norm_method == "RESET":
                self.reset_count += 1
                if self.session_id and self.state not in {"IDLE", "DONE", "FAIL"}:
                    self._persist_session(ended=True)
                self.state = "IDLE"
                self._prev_state = "IDLE"
                self.step_a = 0
                self.step_b = 0
                self.wrong_a = 0
                self.wrong_b = 0
                self.duration_a_ms = None
                self.duration_b_ms = None
                self._session_start_mono = None
                self._b_start_mono = None
                self._secret_colors = []
                self._secret_numbers = []
                self._emit_event("B", "GAME_STATE", {"action": "RESET", "reset_count": self.reset_count, "mock": True})

            lat_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
            self._last_rpc_latency_ms = float(lat_ms)
            return self._finalize_command(
                cmd_id=eff_cmd_id,
                source=eff_source,
                method=norm_method,
                params=norm_params,
                ok=True,
                error=None,
                latency_ms=lat_ms,
            )

    def _reject(
        self,
        cmd_id: str,
        source: str,
        method: str,
        params: dict[str, Any],
        error: str,
        t0: float,
    ) -> dict[str, Any]:
        lat_ms = max(1, int(round((time.perf_counter() - t0) * 1000)))
        return self._finalize_command(
            cmd_id=cmd_id,
            source=source,
            method=method,
            params=params,
            ok=False,
            error=error,
            latency_ms=lat_ms,
        )

    def _finalize_command(
        self,
        cmd_id: str,
        source: str,
        method: str,
        params: dict[str, Any],
        ok: bool,
        error: str | None,
        latency_ms: int,
    ) -> dict[str, Any]:
        status = "ACK" if ok else "REJECTED"
        resp = {
            "cmd_id": cmd_id,
            "ok": ok,
            "session_id": self.session_id,
            "state": self.state,
            "difficulty": self.difficulty,
            "error": error,
            "latency_ms": latency_ms,
            "mock_mode": True,
        }
        inserted = self.store.record_command(
            cmd_id=cmd_id,
            source=source,
            method=method,
            params=params,
            status=status,
            response=resp,
            latency_ms=latency_ms,
        )
        if not inserted:
            self.store.update_command_result(cmd_id, status, resp, latency_ms)

        if not ok:
            self.detector.on_rpc_command_result(
                cmd_id=cmd_id,
                source=source,
                method=method,
                status=status,
                error=error,
                session_id=self.session_id,
                latency_ms=latency_ms,
                state=self.state,
            )

        logger.info(
            "[MOCK] Command %s (%s) via %s -> %s (state=%s, latency=%dms, err=%s)",
            method,
            cmd_id,
            source,
            status,
            self.state,
            latency_ms,
            error,
        )
        return resp

    def _start_new_session(self) -> None:
        self.session_counter += 1
        self.session_id = f"S{self.session_counter:03d}"
        self.state = "SHOWING"
        self._prev_state = "SHOWING"
        self.step_a = 0
        self.step_b = 0
        self.wrong_a = 0
        self.wrong_b = 0
        self.duration_a_ms = None
        self.duration_b_ms = None
        self.session_started_utc = utc_now_iso()
        self._session_start_mono = time.monotonic()
        self._b_start_mono = None
        self._secret_colors, self._secret_numbers = self._generate_secret_sequence(self.difficulty)
        self._persist_session(ended=False)
        self._emit_event("B", "GAME_STATE", {"action": "START", "mock": True})

    def _transition_node_a_offline(self, elapsed_ms: int) -> dict[str, Any]:
        self.node_a_online = False
        if self.state in {"SHOWING", "AINPUT", "BACTIVE", "PAUSED"}:
            self.state = "FAIL"
            self._persist_session(ended=True)
        res = self._emit_event(
            "A",
            "OFFLINE",
            {
                "node_a_online": False,
                "heartbeat_gap_ms": elapsed_ms,
                "reason": "ESPNOW_PEER_TIMEOUT_MS",
                "mock": True,
            },
        )
        logger.warning("[MOCK] Node A OFFLINE after %dms without heartbeat!", elapsed_ms)
        return res

    # ------------------------------------------------------------------
    # Demo Scenario Simulator (MOCK_MODE=true)
    # ------------------------------------------------------------------
    def run_scenario(self, scenario: str, options: dict[str, Any] | None = None) -> dict[str, Any]:
        """Trigger one of the 6 demo scenarios for TV3 presentation & testing."""
        opts = options or {}
        name = scenario.strip().lower()

        with self._lock:
            if name in {"win_n3", "win_n6", "win"}:
                n = 3 if name == "win_n3" else (6 if name == "win_n6" else int(opts.get("difficulty", 3)))
                return self._scenario_win(n)

            if name in {"wrong_3", "wrong3", "wrong_limit"}:
                return self._scenario_wrong_3()

            if name in {"timeout", "session_timeout"}:
                return self._scenario_timeout()

            if name in {"node_a_offline", "offline"}:
                immediate = bool(opts.get("immediate", False))
                timeout_ms = int(opts.get("timeout_ms", self.peer_timeout_ms))
                return self._scenario_node_a_offline(timeout_ms=timeout_ms, immediate=immediate)

            if name in {"node_a_recover", "node_a_online", "recover"}:
                return self._scenario_node_a_recover()

            if name in {"duplicate_event", "duplicate", "dedup"}:
                ev_id = str(opts.get("event_id") or "A-00018")
                repeat_count = max(2, int(opts.get("repeat_count", 2)))
                return self._scenario_duplicate_event(event_id=ev_id, repeat_count=repeat_count)

            return {
                "ok": False,
                "scenario": scenario,
                "error": f"UNKNOWN_SCENARIO:{scenario}",
                "mock_mode": True,
            }

    def _ensure_ready_for_scenario(self) -> None:
        if not self.node_a_online:
            self._scenario_node_a_recover()
        if self.state not in STARTABLE_STATES:
            self.state = "IDLE"
            self.step_a = 0
            self.step_b = 0
            self.wrong_a = 0
            self.wrong_b = 0

    def _scenario_win(self, difficulty: int) -> dict[str, Any]:
        self._ensure_ready_for_scenario()
        self.difficulty = max(3, min(6, int(difficulty)))
        self._start_new_session()

        events_emitted: list[str] = []
        self.state = "AINPUT"
        self._emit_event("A", "GAME_STATE", {"phase": "AINPUT_READY", "mock": True})

        for step in range(1, self.difficulty + 1):
            self.step_a = step
            res = self._emit_event("A", "A_INPUT_OK", {"mock": True})
            events_emitted.append(res["event_id"])

        # Realistic Box A duration (e.g. 6.5s - 18.5s scaled by N)
        self.duration_a_ms = int(self.difficulty * random.randint(2200, 3100))
        self.state = "BACTIVE"
        res_solved = self._emit_event("A", "A_SOLVED", {"mock": True})
        events_emitted.append(res_solved["event_id"])

        for step in range(1, self.difficulty + 1):
            self.step_b = step
            res = self._emit_event("B", "B_STEP_OK", {"hold_ms": 3000, "mock": True})
            events_emitted.append(res["event_id"])

        # Realistic Box B duration (at least 3s per step + dialing time)
        self.duration_b_ms = int(self.difficulty * random.randint(3600, 4800))
        self.state = "DONE"
        self._persist_session(ended=True)
        res_done = self._emit_event("B", "COMPLETE", {"servo_unlocked": True, "mock": True})
        events_emitted.append(res_done["event_id"])

        return {
            "ok": True,
            "scenario": f"win_n{self.difficulty}",
            "session_id": self.session_id,
            "state": self.state,
            "difficulty": self.difficulty,
            "duration_a_s": round(self.duration_a_ms / 1000.0, 2),
            "duration_b_s": round(self.duration_b_ms / 1000.0, 2),
            "events_count": len(events_emitted),
            "message": f"[MOCK] Mo phong thang chuan N={self.difficulty} thanh cong ({self.session_id})",
            "mock_mode": True,
        }

    def _scenario_wrong_3(self) -> dict[str, Any]:
        self._ensure_ready_for_scenario()
        self._start_new_session()
        self.state = "AINPUT"

        emitted: list[str] = []
        for attempt in range(1, MAX_WRONG_ATTEMPTS + 1):
            self.wrong_a = attempt
            if attempt >= MAX_WRONG_ATTEMPTS:
                self.duration_a_ms = random.randint(4500, 9000)
                self.state = "FAIL"
                self._persist_session(ended=True)
            res = self._emit_event(
                "A",
                "A_WRONG",
                {
                    "attempt": attempt,
                    "reason": "WRONG_LIMIT_EXCEEDED" if attempt >= MAX_WRONG_ATTEMPTS else None,
                    "mock": True,
                },
            )
            emitted.append(res["event_id"])

        return {
            "ok": True,
            "scenario": "wrong_3",
            "session_id": self.session_id,
            "state": self.state,
            "wrong_attempts": self.wrong_a + self.wrong_b,
            "events_emitted": emitted,
            "message": f"[MOCK] Da phat 3 lan sai -> FAIL & kich hoat canh bao WRONG_LIMIT_EXCEEDED ({self.session_id})",
            "mock_mode": True,
        }

    def _scenario_timeout(self) -> dict[str, Any]:
        self._ensure_ready_for_scenario()
        self._start_new_session()
        self.state = "BACTIVE"
        self.step_a = self.difficulty
        self.duration_a_ms = random.randint(7000, 12000)
        self.duration_b_ms = 60000
        self.state = "FAIL"
        self._persist_session(ended=True)

        res = self._emit_event(
            "B",
            "TIMEOUT",
            {
                "reason": "SESSION_TIMEOUT",
                "mock": True,
            },
        )
        return {
            "ok": True,
            "scenario": "session_timeout",
            "session_id": self.session_id,
            "state": self.state,
            "event_id": res["event_id"],
            "message": f"[MOCK] Da kich hoat SESSION TIMEOUT -> FAIL ({self.session_id})",
            "mock_mode": True,
        }

    def _scenario_node_a_offline(self, timeout_ms: int = DEFAULT_PEER_TIMEOUT_MS, immediate: bool = False) -> dict[str, Any]:
        self._heartbeat_enabled = False
        self._pending_offline_timeout_ms = max(100, int(timeout_ms))
        if immediate:
            self._last_heartbeat_mono = time.monotonic() - (self._pending_offline_timeout_ms / 1000.0) - 0.1
            res = self._transition_node_a_offline(self._pending_offline_timeout_ms + 100)
            return {
                "ok": True,
                "scenario": "node_a_offline",
                "immediate": True,
                "node_a_online": self.node_a_online,
                "event_id": res["event_id"],
                "message": f"[MOCK] Node A OFFLINE ngay lap tuc (gap={self._pending_offline_timeout_ms + 100}ms)",
                "mock_mode": True,
            }

        # Real timer countdown from now until 6000ms elapses in heartbeat monitor thread
        self._last_heartbeat_mono = time.monotonic()
        logger.info("[MOCK] Stopped Node A heartbeat; will emit OFFLINE after %dms", self._pending_offline_timeout_ms)
        return {
            "ok": True,
            "scenario": "node_a_offline",
            "immediate": False,
            "timeout_ms": self._pending_offline_timeout_ms,
            "node_a_online": self.node_a_online,
            "message": f"[MOCK] Da ngat heartbeat Node A — he thong se bao OFFLINE sau {self._pending_offline_timeout_ms}ms!",
            "mock_mode": True,
        }

    def _scenario_node_a_recover(self) -> dict[str, Any]:
        was_offline = not self.node_a_online
        self._heartbeat_enabled = True
        self._last_heartbeat_mono = time.monotonic()
        self.node_a_online = True
        res = self._emit_event(
            "A",
            "ONLINE",
            {
                "node_a_online": True,
                "recovered_from_offline": was_offline,
                "mock": True,
            },
        )
        logger.info("[MOCK] Node A RECOVERED (online=True)")
        return {
            "ok": True,
            "scenario": "node_a_recover",
            "node_a_online": True,
            "event_id": res["event_id"],
            "message": "[MOCK] Node A da ket noi lai (node_a_online=true -> clear alarm CoreIOT)",
            "mock_mode": True,
        }

    def _scenario_duplicate_event(self, event_id: str = "A-00018", repeat_count: int = 2) -> dict[str, Any]:
        sess = self.session_id or "S000-DEDUP"
        seq = self._next_seq()
        sample_event = {
            "v": PROTOCOL_VERSION,
            "session_id": sess,
            "event_id": event_id,
            "src": "A",
            "type": "A_SOLVED",
            "seq": seq,
            "t_ms": self._device_t_ms(),
            "data": self._current_data_snapshot({"dedup_test": True, "mock": True}),
        }

        inserted_count = 0
        duplicate_count = 0
        for _ in range(repeat_count):
            res = self.ingest_raw_event(sample_event)
            if res["inserted"]:
                inserted_count += 1
            else:
                duplicate_count += 1

        return {
            "ok": True,
            "scenario": "duplicate_event",
            "event_id": event_id,
            "sent_count": repeat_count,
            "inserted_count": inserted_count,
            "duplicates_blocked": duplicate_count,
            "duplicate_rate_pct": 0.0,
            "message": (
                f"[MOCK] Gui {repeat_count} goi cung event_id='{event_id}': "
                f"ghi {inserted_count} ban ghi, chan trung {duplicate_count} goi (ty le trung DB = 0%)."
            ),
            "mock_mode": True,
        }


# ------------------------------------------------------------------
# Standalone FastAPI App for Mock Gateway Core API (port 8000)
# ------------------------------------------------------------------
class CommandRequest(BaseModel):
    cmd_id: str | None = None
    source: str = "LOCAL_T10"
    method: str
    params: Any = Field(default_factory=dict)


class ScenarioRequest(BaseModel):
    scenario: str
    options: dict[str, Any] = Field(default_factory=dict)


def create_mock_gateway_app(engine: MockGatewayEngine | None = None) -> FastAPI:
    load_dotenv()
    db_path = os.getenv("SQLITE_DB_PATH", "./gateway/db/puzzlenet.db")
    timeout_ms = int(os.getenv("ESPNOW_PEER_TIMEOUT_MS", str(DEFAULT_PEER_TIMEOUT_MS)))
    gw_engine = engine or MockGatewayEngine(
        store=SQLiteStore(db_path),
        peer_timeout_ms=timeout_ms,
        start_heartbeat_thread=True,
    )

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        gw_engine.start_monitor()
        logger.info("[MOCK-GATEWAY] API ready (Protocol v1) -> DB=%s", gw_engine.store.db_path)
        yield
        gw_engine.stop_monitor()

    api = FastAPI(title="PuzzleNet Mock Gateway Core API (Protocol v1)", lifespan=lifespan)
    api.state.engine = gw_engine

    @api.get("/api/status")
    def api_status() -> dict[str, Any]:
        return gw_engine.get_status()

    @api.post("/api/command")
    def api_command(req: CommandRequest) -> dict[str, Any]:
        return gw_engine.execute_command(
            cmd_id=req.cmd_id,
            source=req.source,
            method=req.method,
            params=req.params,
        )

    @api.get("/api/events")
    def api_events(
        event_type: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        from_utc: str | None = Query(default=None),
        to_utc: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=2000),
    ) -> dict[str, Any]:
        items = gw_engine.store.query_events(
            event_type=event_type,
            session_id=session_id,
            from_utc=from_utc,
            to_utc=to_utc,
            limit=limit,
        )
        return {"mock_mode": True, "count": len(items), "events": items}

    @api.post("/api/mock/scenario")
    def api_scenario(req: ScenarioRequest) -> dict[str, Any]:
        return gw_engine.run_scenario(req.scenario, req.options)

    @api.post("/api/mock/ingest_event")
    def api_ingest_event(event: dict[str, Any]) -> dict[str, Any]:
        return gw_engine.ingest_raw_event(event)

    return api


app = create_mock_gateway_app()

if __name__ == "__main__":
    import uvicorn

    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
    uvicorn.run(app, host="127.0.0.1", port=8000, log_level="info")
