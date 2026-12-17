"""CoreIOT Bidirectional MQTT / Server-side RPC Adapter (T08) for PuzzleNet.

Key guarantees:
- Publish telemetry to `v1/devices/me/telemetry` with QoS 1 and original event `ts` (epoch ms).
- Subscribe to `v1/devices/me/rpc/request/+` (QoS 1) and reply to `v1/devices/me/rpc/response/{request_id}`.
- MQTT callbacks NEVER block the network loop: `on_message` enqueues into `queue.Queue` for worker thread.
- Durable SQLite offline queue (`synced_coreiot = 0`): ONLY marks `synced_coreiot = 1` inside `on_publish`
  after QoS 1 PUBACK is confirmed.
- Auto-reconnect via `reconnect_delay_set(min_delay=1, max_delay=15)`.
- Never exposes `numbers[]` or Access Token in payloads or logs.
"""

from __future__ import annotations

import json
import logging
import os
import queue
import threading
import time
from typing import Any, Callable

import paho.mqtt.client as mqtt
from dotenv import load_dotenv

from gateway.bridge.protocol import (
    build_coreiot_telemetry,
    iso_to_epoch_ms,
    sanitize_payload,
    utc_now_iso,
)
from gateway.bridge.rpc_handler import RPCHandler
from gateway.db.sqlite_store import SQLiteStore
from gateway.web.event_detector import EventDetector

logger = logging.getLogger("puzzlenet.mqtt_adapter")

TELEMETRY_TOPIC = "v1/devices/me/telemetry"
RPC_REQUEST_SUB_TOPIC = "v1/devices/me/rpc/request/+"
RPC_RESPONSE_TOPIC_FMT = "v1/devices/me/rpc/response/{request_id}"

PLACEHOLDER_TOKENS = {"", "YOUR_DEVICE_ACCESS_TOKEN_HERE", "CHANGEME"}


class MQTTAdapter:
    """Background MQTT/RPC service bridging local SQLite/Gateway API <-> CoreIOT."""

    def __init__(
        self,
        store: SQLiteStore,
        rpc_handler: RPCHandler,
        host: str | None = None,
        port: int | None = None,
        access_token: str | None = None,
        sync_interval_ms: int = 1000,
        mock_mode: bool = True,
        client_factory: Callable[[], Any] | None = None,
    ) -> None:
        self.store = store
        self.rpc_handler = rpc_handler
        self.host = (host or os.getenv("COREIOT_HOST", "app.coreiot.io")).strip()
        self.port = int(port or os.getenv("COREIOT_MQTT_PORT", "1883"))
        self.access_token = (
            access_token if access_token is not None else os.getenv("COREIOT_ACCESS_TOKEN", "")
        ).strip()
        self.sync_interval_s = max(0.1, float(sync_interval_ms) / 1000.0)
        self.mock_mode = bool(mock_mode)
        self._client_factory = client_factory

        self._rpc_queue: queue.Queue[tuple[str, bytes, float]] = queue.Queue()
        self._stop_event = threading.Event()
        self._inflight_lock = threading.Lock()
        # Maps paho message id (mid) -> (sqlite_row_id, sent_monotonic_ts)
        self._inflight_mids: dict[int, tuple[int, float]] = {}
        # Handles fast brokers where on_publish fires before publish() returns
        self._early_acked_mids: set[int] = set()

        self._connected: bool = False
        self._configured: bool = bool(self.host and self.access_token not in PLACEHOLDER_TOKENS)
        self._simulated_offline: bool = False
        self._last_error: str | None = None
        self._last_sync_utc: str | None = None
        self.total_synced_events: int = 0
        self.total_rpc_handled: int = 0

        self.client: Any = None
        self._rpc_thread: threading.Thread | None = None
        self._sync_thread: threading.Thread | None = None

    def get_status(self) -> dict[str, Any]:
        return {
            "configured": self._configured,
            "connected": self._connected and not self._simulated_offline,
            "simulated_offline": self._simulated_offline,
            "host": self.host,
            "port": self.port,
            "pending_sync_count": self.store.count_unsynced_events(),
            "inflight_count": len(self._inflight_mids),
            "total_synced_events": self.total_synced_events,
            "total_rpc_handled": self.total_rpc_handled,
            "last_sync_utc": self._last_sync_utc,
            "last_error": self._last_error,
            "mock_mode": self.mock_mode,
        }

    def start(self) -> None:
        self._stop_event.clear()

        self._rpc_thread = threading.Thread(
            target=self._rpc_worker_loop, name="t08-rpc-worker", daemon=True
        )
        self._rpc_thread.start()

        self._sync_thread = threading.Thread(
            target=self._sync_worker_loop, name="t08-sync-worker", daemon=True
        )
        self._sync_thread.start()

        if not self._configured and self._client_factory is None:
            self._last_error = "COREIOT_ACCESS_TOKEN chua duoc dien trong .env (che do offline)"
            logger.warning("[T08-MQTT] %s", self._last_error)
            return

        self._setup_mqtt_client()
        try:
            self.client.connect_async(self.host, self.port, keepalive=60)
            self.client.loop_start()
            logger.info(
                "[T08-MQTT] Starting MQTT loop -> %s:%s (QoS=1, mock_mode=%s)",
                self.host,
                self.port,
                self.mock_mode,
            )
        except Exception as exc:
            self._last_error = f"MQTT_START_ERROR: {exc}"
            logger.error("[T08-MQTT] Failed to start MQTT client: %s", exc)

    def stop(self) -> None:
        self._stop_event.set()
        if self.client is not None:
            try:
                self.client.loop_stop()
                self.client.disconnect()
            except Exception:
                pass
        if self._rpc_thread and self._rpc_thread.is_alive():
            self._rpc_thread.join(timeout=2.0)
        if self._sync_thread and self._sync_thread.is_alive():
            self._sync_thread.join(timeout=2.0)
        self._connected = False
        logger.info("[T08-MQTT] Stopped cleanly.")

    def set_simulated_offline(self, offline: bool) -> dict[str, Any]:
        """Helper to simulate MQTT disconnect/reconnect during MOCK demo (TC11)."""
        self._simulated_offline = bool(offline)
        if self._simulated_offline:
            with self._inflight_lock:
                self._inflight_mids.clear()
            logger.warning("[T08-MQTT] [SIMULATED OFFLINE] Queueing events in SQLite (synced_coreiot=0)")
        else:
            logger.info("[T08-MQTT] [SIMULATED ONLINE] Resuming SQLite offline queue sync")
        return self.get_status()

    def _setup_mqtt_client(self) -> None:
        if self._client_factory is not None:
            client = self._client_factory()
        else:
            client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
            client.username_pw_set(self.access_token)
            if hasattr(client, "reconnect_delay_set"):
                client.reconnect_delay_set(min_delay=1, max_delay=15)

        client.on_connect = self._on_connect
        client.on_disconnect = self._on_disconnect
        client.on_message = self._on_message
        client.on_publish = self._on_publish
        self.client = client

    # ------------------------------------------------------------------
    # Paho-MQTT Non-blocking Callbacks
    # ------------------------------------------------------------------
    def _on_connect(self, client: Any, userdata: Any, flags: Any, reason_code: Any, properties: Any = None) -> None:
        rc_val = getattr(reason_code, "value", reason_code)
        if rc_val == 0 or str(reason_code).lower() == "success":
            self._connected = True
            self._last_error = None
            with self._inflight_lock:
                self._inflight_mids.clear()
                self._early_acked_mids.clear()
            client.subscribe(RPC_REQUEST_SUB_TOPIC, qos=1)
            logger.info("[T08-MQTT] Connected to CoreIOT (%s:%s) & subscribed %s", self.host, self.port, RPC_REQUEST_SUB_TOPIC)
        else:
            self._connected = False
            self._last_error = f"MQTT_CONNECT_REFUSED:{reason_code}"
            logger.error("[T08-MQTT] Connection refused: %s", reason_code)

    def _on_disconnect(
        self,
        client: Any,
        userdata: Any,
        disconnect_flags: Any = None,
        reason_code: Any = None,
        properties: Any = None,
    ) -> None:
        self._connected = False
        with self._inflight_lock:
            self._inflight_mids.clear()
        logger.warning("[T08-MQTT] Disconnected from CoreIOT (reason=%s). Offline queue active.", reason_code)

    def _on_message(self, client: Any, userdata: Any, msg: Any) -> None:
        """Strictly non-blocking: enqueue RPC payload immediately to worker queue."""
        received_perf = time.perf_counter()
        topic = str(getattr(msg, "topic", ""))
        if not topic.startswith("v1/devices/me/rpc/request/"):
            return
        request_id = topic.split("/")[-1]
        payload_bytes = bytes(getattr(msg, "payload", b""))
        self._rpc_queue.put((request_id, payload_bytes, received_perf))

    def _on_publish(
        self,
        client: Any,
        userdata: Any,
        mid: int,
        reason_code: Any = None,
        properties: Any = None,
    ) -> None:
        """QoS 1 PUBACK confirmed -> mark SQLite event synced_coreiot = 1."""
        row_id: int | None = None
        with self._inflight_lock:
            entry = self._inflight_mids.pop(mid, None)
            if entry is not None:
                row_id = entry[0]
            else:
                self._early_acked_mids.add(mid)

        if row_id is not None:
            self._mark_row_synced(row_id, mid)

    def _mark_row_synced(self, row_id: int, mid: int) -> None:
        self.store.mark_event_synced(row_id)
        self.total_synced_events += 1
        self._last_sync_utc = utc_now_iso()
        logger.info("[T08-MQTT] PUBACK mid=%s -> SQLite event id=%s marked synced_coreiot=1", mid, row_id)

    # ------------------------------------------------------------------
    # Worker 1: Server-side RPC Executor (off MQTT network thread)
    # ------------------------------------------------------------------
    def _rpc_worker_loop(self) -> None:
        while not self._stop_event.is_set():
            try:
                request_id, payload_bytes, received_perf = self._rpc_queue.get(timeout=0.25)
            except queue.Empty:
                continue

            try:
                self._process_single_rpc(request_id, payload_bytes, received_perf)
            except Exception as exc:
                logger.exception("[T08-RPC] Unexpected error processing request_id=%s: %s", request_id, exc)
            finally:
                self._rpc_queue.task_done()

    def _process_single_rpc(self, request_id: str, payload_bytes: bytes, received_perf: float) -> None:
        try:
            body = json.loads(payload_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            err_resp = {
                "cmd_id": f"RPC-{request_id}",
                "ok": False,
                "error": f"INVALID_JSON:{exc}",
                "latency_ms": round((time.perf_counter() - received_perf) * 1000.0, 2),
            }
            self._publish_rpc_response(request_id, err_resp)
            return

        method = body.get("method")
        params = body.get("params")
        explicit_cmd_id = None
        if isinstance(params, dict) and params.get("cmd_id"):
            explicit_cmd_id = str(params["cmd_id"])
        cmd_id = explicit_cmd_id or f"RPC-{int(time.time() * 1000) % 1000000}-{request_id}"

        result = self.rpc_handler.handle_command(
            method=method,
            params=params,
            source="COREIOT_RPC",
            cmd_id=cmd_id,
            t0_perf=received_perf,
        )
        self.total_rpc_handled += 1
        self._publish_rpc_response(request_id, result)

        # Publish rpc_latency_ms telemetry point (without touching node_a_online!)
        if self._connected and not self._simulated_offline and self.client is not None:
            telem = {
                "ts": int(time.time() * 1000),
                "values": sanitize_payload(
                    {
                        "rpc_latency_ms": result.get("rpc_latency_ms", result.get("latency_ms")),
                        "event_type": "COMMAND_RESULT",
                        "state": result.get("state", "UNKNOWN"),
                        "session_id": result.get("session_id") or "NONE",
                    }
                ),
            }
            try:
                self.client.publish(TELEMETRY_TOPIC, json.dumps(telem, ensure_ascii=False), qos=1)
            except Exception as exc:
                logger.warning("[T08-MQTT] Failed to publish rpc_latency_ms telemetry: %s", exc)

    def _publish_rpc_response(self, request_id: str, response: dict[str, Any]) -> None:
        topic = RPC_RESPONSE_TOPIC_FMT.format(request_id=request_id)
        safe_resp = sanitize_payload(response)
        if self.client is not None and self._connected and not self._simulated_offline:
            info = self.client.publish(topic, json.dumps(safe_resp, ensure_ascii=False), qos=1)
            logger.info(
                "[T08-MQTT] RPC response published -> %s (ok=%s, latency=%.2fms, rc=%s)",
                topic,
                safe_resp.get("ok"),
                float(safe_resp.get("latency_ms") or 0.0),
                getattr(info, "rc", "ok"),
            )
        else:
            logger.warning("[T08-MQTT] Cannot publish RPC response %s while disconnected", topic)

    # ------------------------------------------------------------------
    # Worker 2: Durable SQLite Offline Queue Sync (every 1000ms)
    # ------------------------------------------------------------------
    def _sync_worker_loop(self) -> None:
        while not self._stop_event.is_set():
            self.sync_once()
            self._stop_event.wait(self.sync_interval_s)

    def sync_once(self, batch_limit: int = 20) -> int:
        """
        Publish up to `batch_limit` unsynced SQLite events to CoreIOT with QoS 1.
        Preserves each event's original `received_at_utc` as `ts` (epoch ms).
        Does NOT mark `synced_coreiot=1` until PUBACK arrives in `_on_publish`.
        """
        if not self._connected or self._simulated_offline or self.client is None:
            return 0

        now_mono = time.monotonic()
        with self._inflight_lock:
            # Expire stale unacked messages older than 15s so they can be retried
            stale_mids = [m for m, (_, sent_ts) in self._inflight_mids.items() if (now_mono - sent_ts) > 15.0]
            for m in stale_mids:
                self._inflight_mids.pop(m, None)
            inflight_row_ids = {row_id for row_id, _ in self._inflight_mids.values()}

        unsynced = self.store.get_unsynced_events(limit=batch_limit)
        sent_count = 0
        for row in unsynced:
            if not self._connected or self._simulated_offline:
                break
            row_id = int(row["id"])
            if row_id in inflight_row_ids:
                continue

            ts_epoch_ms = iso_to_epoch_ms(row.get("received_at_utc"))
            values = build_coreiot_telemetry(row)
            envelope = {"ts": ts_epoch_ms, "values": values}
            payload_str = json.dumps(envelope, ensure_ascii=False)

            try:
                info = self.client.publish(TELEMETRY_TOPIC, payload_str, qos=1)
                rc = getattr(info, "rc", mqtt.MQTT_ERR_SUCCESS)
                if rc != mqtt.MQTT_ERR_SUCCESS:
                    self._last_error = f"PUBLISH_RC_{rc}"
                    logger.warning("[T08-MQTT] Publish failed rc=%s for event id=%s", rc, row_id)
                    break

                mid = int(info.mid)
                already_acked = False
                with self._inflight_lock:
                    if mid in self._early_acked_mids:
                        self._early_acked_mids.discard(mid)
                        already_acked = True
                    else:
                        self._inflight_mids[mid] = (row_id, time.monotonic())

                if already_acked:
                    self._mark_row_synced(row_id, mid)

                sent_count += 1
            except Exception as exc:
                self._last_error = f"PUBLISH_EXCEPTION:{exc}"
                logger.warning("[T08-MQTT] Publish exception for event id=%s: %s", row_id, exc)
                break

        return sent_count


def run_standalone() -> None:
    """Run T08 MQTT/RPC Adapter as an independent background service (no browser needed)."""
    load_dotenv()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")

    db_path = os.getenv("SQLITE_DB_PATH", "./gateway/db/puzzlenet.db")
    gateway_api_url = os.getenv("GATEWAY_API_URL", "http://127.0.0.1:8000")
    mock_mode = os.getenv("MOCK_MODE", "true").strip().lower() == "true"
    rpc_timeout_ms = int(os.getenv("RPC_TIMEOUT_MS", "3000"))
    sync_interval_ms = int(os.getenv("MQTT_SYNC_INTERVAL_MS", "1000"))

    store = SQLiteStore(db_path)
    detector = EventDetector(store)
    rpc_handler = RPCHandler(
        store=store,
        detector=detector,
        gateway_api_url=gateway_api_url,
        mock_mode=mock_mode,
        rpc_timeout_ms=rpc_timeout_ms,
    )
    adapter = MQTTAdapter(
        store=store,
        rpc_handler=rpc_handler,
        sync_interval_ms=sync_interval_ms,
        mock_mode=mock_mode,
    )
    adapter.start()
    logger.info("[T08-MQTT] Standalone service running (MOCK_MODE=%s). Press Ctrl+C to stop.", mock_mode)
    try:
        while True:
            time.sleep(1.0)
    except KeyboardInterrupt:
        adapter.stop()


if __name__ == "__main__":
    run_standalone()
