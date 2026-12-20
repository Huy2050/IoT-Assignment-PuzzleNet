"""Bidirectional RPC & Command Handler (T08 / T10) for PuzzleNet PC Gateway.

Routes commands from CoreIOT RPC (`COREIOT_RPC`) or Local Operator Panel (`LOCAL_T10`)
to either:
- Real TV2 Gateway Core HTTP API (`GATEWAY_API_URL/api/command`) when MOCK_MODE=false
  (NEVER fabricates ACK when TV2 API or hardware is offline/unavailable);
- Mock Gateway API / engine when MOCK_MODE=true.

Measures actual `rpc_latency_ms` using `time.perf_counter()`, prevents duplicate cmd_id
execution, logs all commands in SQLite `commands`, and triggers `RPC_EXECUTION_ERROR`
in EventDetector on REJECTED / TIMEOUT.
"""

from __future__ import annotations

import logging
import time
import uuid
from typing import Any

import requests

from gateway.bridge.protocol import normalize_rpc_request, sanitize_payload
from gateway.core.live_store import tv3_state
from gateway.db.sqlite_store import SQLiteStore
from gateway.web.event_detector import EventDetector

logger = logging.getLogger("puzzlenet.rpc_handler")


class RPCHandler:
    """Validates, routes, times, and logs bidirectional commands."""

    def __init__(
        self,
        store: SQLiteStore,
        detector: EventDetector,
        gateway_api_url: str = "http://127.0.0.1:8000",
        mock_mode: bool = True,
        rpc_timeout_ms: int = 3000,
        mock_engine: Any = None,
    ) -> None:
        self.store = store
        self.detector = detector
        self.gateway_api_url = gateway_api_url.rstrip("/")
        self.mock_mode = bool(mock_mode)
        self.rpc_timeout_s = max(0.2, float(rpc_timeout_ms) / 1000.0)
        # Only allowed when mock_mode=True! Never use mock_engine in live mode.
        self._mock_engine = mock_engine if self.mock_mode else None

    def fetch_gateway_status(self) -> dict[str, Any]:
        """Query live status from Mock Gateway (MOCK_MODE=true) or TV2 Gateway Core (MOCK_MODE=false)."""
        if self.mock_mode and self._mock_engine is not None:
            return self._mock_engine.get_status()

        url = f"{self.gateway_api_url}/api/status"
        try:
            resp = requests.get(url, timeout=min(2.0, self.rpc_timeout_s))
            if resp.status_code == 200:
                data = sanitize_payload(resp.json())
                if not self.mock_mode and "state" in data:
                    data["state"] = tv3_state(data["state"])
                data.setdefault("gateway_reachable", True)
                data["mock_mode"] = self.mock_mode
                return data
            return self._unreachable_status(f"HTTP_{resp.status_code}")
        except requests.Timeout:
            return self._unreachable_status("GATEWAY_STATUS_TIMEOUT")
        except requests.RequestException as exc:
            return self._unreachable_status(f"GATEWAY_UNREACHABLE: {type(exc).__name__}")

    def _unreachable_status(self, error_msg: str) -> dict[str, Any]:
        return {
            "mock_mode": self.mock_mode,
            "mode_label": "LIVE MODE (TV2 GATEWAY)" if not self.mock_mode else "MOCK GATEWAY (DISCONNECTED)",
            "gateway_reachable": False,
            "gateway_error": error_msg,
            "serial_connected": False,
            "node_a_online": None,
            "node_b_online": False,
            "session_id": None,
            "state": "OFFLINE",
            "difficulty": 3,
            "step_a": 0,
            "step_b": 0,
            "wrong_a": 0,
            "wrong_b": 0,
            "wrong_attempts": 0,
            "pending_sync_count": self.store.count_unsynced_events(),
        }

    def handle_command(
        self,
        method: Any,
        params: Any = None,
        source: str = "COREIOT_RPC",
        cmd_id: str | None = None,
        t0_perf: float | None = None,
    ) -> dict[str, Any]:
        """Validate, route, measure perf_counter latency, and persist command result."""
        start_perf = t0_perf if t0_perf is not None else time.perf_counter()
        eff_source = (source or "COREIOT_RPC").strip().upper()
        prefix = "RPC" if eff_source == "COREIOT_RPC" else "T10"
        eff_cmd_id = (cmd_id or f"{prefix}-{uuid.uuid4().hex[:10].upper()}").strip()

        # 1. Duplicate cmd_id protection
        existing = self.store.get_command(eff_cmd_id)
        if existing and existing.get("status") != "PENDING":
            latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
            logger.warning("[T08-RPC] Blocked duplicate cmd_id=%s (source=%s)", eff_cmd_id, eff_source)
            return {
                "cmd_id": eff_cmd_id,
                "ok": False,
                "duplicate": True,
                "session_id": existing.get("response", {}).get("session_id"),
                "state": existing.get("response", {}).get("state", "UNKNOWN"),
                "error": "DUPLICATE_CMD_ID",
                "latency_ms": latency_ms,
                "rpc_latency_ms": latency_ms,
                "mock_mode": self.mock_mode,
            }

        # 2. Method & Params validation
        norm_method, norm_params, err = normalize_rpc_request(method, params)
        if err:
            latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
            return self._record_error(
                cmd_id=eff_cmd_id,
                source=eff_source,
                method=str(method or "UNKNOWN").upper(),
                params=norm_params,
                status="REJECTED",
                error=err,
                latency_ms=latency_ms,
            )

        assert norm_method is not None

        # Mark command PENDING before transport call
        self.store.record_command(
            cmd_id=eff_cmd_id,
            source=eff_source,
            method=norm_method,
            params=norm_params,
            status="PENDING",
            response=None,
            latency_ms=None,
        )

        # 3. Dispatch to Mock Engine (ONLY if MOCK_MODE=true & wired) or Gateway HTTP API
        if self.mock_mode and self._mock_engine is not None:
            raw_result = self._mock_engine.execute_command(
                cmd_id=eff_cmd_id,
                source=eff_source,
                method=norm_method,
                params=norm_params,
            )
            latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
            result = sanitize_payload(raw_result)
            result["latency_ms"] = latency_ms
            result["rpc_latency_ms"] = latency_ms
            result["mock_mode"] = True
            status = "ACK" if result.get("ok") else "REJECTED"
            self.store.update_command_result(eff_cmd_id, status, result, latency_ms)
            if not result.get("ok"):
                self.detector.on_rpc_command_result(
                    cmd_id=eff_cmd_id,
                    source=eff_source,
                    method=norm_method,
                    status=status,
                    error=result.get("error"),
                    session_id=result.get("session_id"),
                    latency_ms=latency_ms,
                    state=result.get("state"),
                )
            return result

        # HTTP call to Gateway Core API (real TV2 in MOCK_MODE=false, or standalone Mock HTTP in MOCK_MODE=true)
        payload = {
            "cmd_id": eff_cmd_id,
            "source": eff_source,
            "method": norm_method,
            "params": norm_params,
        }
        url = f"{self.gateway_api_url}/api/command"
        try:
            resp = requests.post(url, json=payload, timeout=self.rpc_timeout_s)
            latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)

            if resp.status_code != 200:
                return self._record_error(
                    cmd_id=eff_cmd_id,
                    source=eff_source,
                    method=norm_method,
                    params=norm_params,
                    status="REJECTED",
                    error=f"GATEWAY_HTTP_{resp.status_code}",
                    latency_ms=latency_ms,
                )

            data = sanitize_payload(resp.json())
            ok = bool(data.get("ok", False))
            status = "ACK" if ok else "REJECTED"
            data["cmd_id"] = eff_cmd_id
            data["latency_ms"] = latency_ms
            data["rpc_latency_ms"] = latency_ms
            data["mock_mode"] = self.mock_mode

            self.store.update_command_result(eff_cmd_id, status, data, latency_ms)
            if not ok:
                self.detector.on_rpc_command_result(
                    cmd_id=eff_cmd_id,
                    source=eff_source,
                    method=norm_method,
                    status=status,
                    error=data.get("error") or "COMMAND_REJECTED",
                    session_id=data.get("session_id"),
                    latency_ms=latency_ms,
                    state=data.get("state"),
                )
            logger.info(
                "[T08-RPC] %s %s via %s -> %s (latency=%.2fms, mock=%s)",
                norm_method,
                eff_cmd_id,
                eff_source,
                status,
                latency_ms,
                self.mock_mode,
            )
            return data

        except requests.Timeout:
            latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
            logger.error(
                "[T08-RPC] %s (%s) DEVICE_TIMEOUT after %.2fms (url=%s)",
                norm_method,
                eff_cmd_id,
                latency_ms,
                url,
            )
            return self._record_error(
                cmd_id=eff_cmd_id,
                source=eff_source,
                method=norm_method,
                params=norm_params,
                status="TIMEOUT",
                error="DEVICE_TIMEOUT",
                latency_ms=latency_ms,
            )
        except requests.RequestException as exc:
            latency_ms = round((time.perf_counter() - start_perf) * 1000.0, 2)
            logger.error(
                "[T08-RPC] %s (%s) GATEWAY_UNREACHABLE (%s) after %.2fms",
                norm_method,
                eff_cmd_id,
                type(exc).__name__,
                latency_ms,
            )
            return self._record_error(
                cmd_id=eff_cmd_id,
                source=eff_source,
                method=norm_method,
                params=norm_params,
                status="REJECTED",
                error="GATEWAY_UNREACHABLE",
                latency_ms=latency_ms,
            )

    def _record_error(
        self,
        cmd_id: str,
        source: str,
        method: str,
        params: dict[str, Any],
        status: str,
        error: str,
        latency_ms: float,
    ) -> dict[str, Any]:
        resp = {
            "cmd_id": cmd_id,
            "ok": False,
            "session_id": None,
            "state": "UNKNOWN",
            "error": error,
            "latency_ms": latency_ms,
            "rpc_latency_ms": latency_ms,
            "mock_mode": self.mock_mode,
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

        self.detector.on_rpc_command_result(
            cmd_id=cmd_id,
            source=source,
            method=method,
            status=status,
            error=error,
            session_id=None,
            latency_ms=latency_ms,
            state="UNKNOWN",
        )
        return resp
