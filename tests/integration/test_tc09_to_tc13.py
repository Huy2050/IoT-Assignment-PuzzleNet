"""Automated integration tests for TC08, TC09, TC10 (payload rules), TC11, TC12, TC13.

Clearly separates MOCK/LOCAL automated verification from real CoreIOT / hardware tests.
Exports real measured MOCK metrics to tests/results/*.csv (never fabricated values).
"""

from __future__ import annotations

import csv
import json
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from gateway.bridge.mock_gateway import MockGatewayEngine
from gateway.bridge.mqtt_adapter import MQTTAdapter, TELEMETRY_TOPIC
from gateway.bridge.protocol import build_coreiot_telemetry, iso_to_epoch_ms
from gateway.bridge.rpc_handler import RPCHandler
from gateway.db.sqlite_store import SQLiteStore
from gateway.web.app import create_web_app
from gateway.web.event_detector import EventDetector

RESULTS_DIR = Path(__file__).resolve().parent.parent / "results"


@dataclass
class _StubPublishInfo:
    mid: int
    rc: int = 0


@dataclass
class _StubMessage:
    topic: str
    payload: bytes


class StubMQTTClient:
    """In-memory deterministic MQTT broker/client stub for verifying T08 QoS1 PUBACK & RPC."""

    def __init__(self) -> None:
        self.on_connect = None
        self.on_disconnect = None
        self.on_message = None
        self.on_publish = None
        self.connected = False
        self.auto_puback = True
        self._mid_seq = 0
        self.subscriptions: list[tuple[str, int]] = []
        self.published: list[dict[str, Any]] = []
        self.pending_pubacks: list[int] = []

    def username_pw_set(self, username: str, password: str | None = None) -> None:
        pass

    def reconnect_delay_set(self, min_delay: int = 1, max_delay: int = 15) -> None:
        pass

    def connect_async(self, host: str, port: int, keepalive: int = 60) -> None:
        pass

    def loop_start(self) -> None:
        self.simulate_connect()

    def loop_stop(self) -> None:
        self.connected = False

    def disconnect(self) -> None:
        self.simulate_disconnect()

    def subscribe(self, topic: str, qos: int = 0):
        self.subscriptions.append((topic, qos))
        return (0, 1)

    def publish(self, topic: str, payload: str, qos: int = 0) -> _StubPublishInfo:
        if not self.connected:
            return _StubPublishInfo(mid=0, rc=4)
        self._mid_seq += 1
        mid = self._mid_seq
        self.published.append({"mid": mid, "topic": topic, "payload": payload, "qos": qos})
        if self.auto_puback:
            if self.on_publish:
                self.on_publish(self, None, mid, 0, None)
        else:
            self.pending_pubacks.append(mid)
        return _StubPublishInfo(mid=mid, rc=0)

    def flush_pubacks(self) -> None:
        mids = list(self.pending_pubacks)
        self.pending_pubacks.clear()
        for mid in mids:
            if self.on_publish:
                self.on_publish(self, None, mid, 0, None)

    def simulate_connect(self) -> None:
        self.connected = True
        if self.on_connect:
            self.on_connect(self, None, None, 0, None)

    def simulate_disconnect(self) -> None:
        self.connected = False
        if self.on_disconnect:
            self.on_disconnect(self, None, None, 1, None)

    def deliver_rpc(self, request_id: str, method: str, params: Any = None) -> None:
        body = json.dumps({"method": method, "params": params}).encode("utf-8")
        if self.on_message:
            self.on_message(self, None, _StubMessage(topic=f"v1/devices/me/rpc/request/{request_id}", payload=body))


def test_tc08_event_deduplication_25_duplicates(tmp_path: Path):
    """TC08 (MOCK/LOCAL): Send identical event_id 25 times -> SQLite stores exactly 1 row (0% duplicate rate)."""
    store = SQLiteStore(tmp_path / "tc08.db")
    engine = MockGatewayEngine(store=store, start_heartbeat_thread=False)

    res = engine.run_scenario("duplicate_event", {"event_id": "A-00018", "repeat_count": 25})
    assert res["ok"] is True
    assert res["inserted_count"] == 1
    assert res["duplicates_blocked"] == 24

    rows = [e for e in store.query_events(limit=100) if e["event_id"] == "A-00018"]
    assert len(rows) == 1
    summary = store.get_analytics_summary()
    assert summary["duplicate_rows_in_db"] == 0

    RESULTS_DIR.mkdir(parents=True, exist_ok=True)
    with (RESULTS_DIR / "tc08_dedup_mock.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["mode", "event_id", "sent_count", "stored_rows", "duplicates_blocked", "duplicate_rate_pct"])
        w.writerow(["MOCK_LOCAL", "A-00018", 25, len(rows), 24, 0.0])


def test_tc09_bidirectional_rpc_and_latency_measurement(tmp_path: Path):
    """TC09 (MOCK/LOCAL): Execute 25 RPC commands through MQTTAdapter queue worker & measure real perf_counter latency."""
    store = SQLiteStore(tmp_path / "tc09.db")
    detector = EventDetector(store)
    engine = MockGatewayEngine(store=store, detector=detector, start_heartbeat_thread=False)
    rpc_handler = RPCHandler(store=store, detector=detector, mock_mode=True, mock_engine=engine)
    stub_mqtt = StubMQTTClient()

    adapter = MQTTAdapter(
        store=store,
        rpc_handler=rpc_handler,
        host="mock.local",
        port=1883,
        access_token="MOCK_TOKEN_NOT_REAL",
        sync_interval_ms=200,
        mock_mode=True,
        client_factory=lambda: stub_mqtt,
    )
    adapter.start()
    try:
        # Verify subscription to v1/devices/me/rpc/request/+ with QoS 1
        assert ("v1/devices/me/rpc/request/+", 1) in stub_mqtt.subscriptions

        # Run 5 full cycles of 5 commands = 25 real measured RPC round-trips
        sequence = [
            ("SET_DIFFICULTY", 4),  # Test raw int from CoreIOT slider
            ("START", {"difficulty": 4}),
            ("PAUSE", {}),
            ("RESUME", {}),
            ("RESET", {}),
        ]
        req_num = 0
        for _ in range(5):
            for method, params in sequence:
                req_num += 1
                t_cb0 = time.perf_counter()
                stub_mqtt.deliver_rpc(str(req_num), method, params)
                # Ensure MQTT on_message callback is strictly non-blocking (<15ms)
                assert (time.perf_counter() - t_cb0) * 1000.0 < 15.0

                deadline = time.monotonic() + 3.0
                while adapter.total_rpc_handled < req_num and time.monotonic() < deadline:
                    time.sleep(0.005)

        assert adapter.total_rpc_handled == 25

        rpc_responses = [
            json.loads(p["payload"])
            for p in stub_mqtt.published
            if p["topic"].startswith("v1/devices/me/rpc/response/")
        ]
        assert len(rpc_responses) == 25
        assert all(r["ok"] is True for r in rpc_responses)
        assert all(isinstance(r["rpc_latency_ms"], (int, float)) and r["rpc_latency_ms"] >= 0 for r in rpc_responses)

        # Export actual measured MOCK RPC latency log to CSV
        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        cmds = store.list_recent_commands(limit=50)
        cmds.reverse()
        with (RESULTS_DIR / "tc09_rpc_latency_mock.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["mode", "created_at_utc", "cmd_id", "source", "method", "status", "latency_ms"])
            for c in cmds:
                w.writerow(["MOCK_LOCAL", c["created_at_utc"], c["cmd_id"], c["source"], c["method"], c["status"], c["latency_ms"]])
    finally:
        adapter.stop()


def test_tc10_telemetry_rulechain_conditions_and_missing_node_a_safety(tmp_path: Path):
    """TC10 (MOCK/LOCAL payload check): Verify telemetry matches all 3 CoreIOT RuleChain conditions."""
    store = SQLiteStore(tmp_path / "tc10.db")
    engine = MockGatewayEngine(store=store, start_heartbeat_thread=False)

    # Condition 1: wrong_attempts >= 3
    engine.run_scenario("wrong_3")
    wrong_rows = store.query_events(event_type="A_WRONG")
    telem_wrong = build_coreiot_telemetry(wrong_rows[0])
    assert telem_wrong["wrong_attempts"] >= 3
    assert telem_wrong["state"] == "FAIL"

    # Condition 2: event_type == 'TIMEOUT'
    engine.run_scenario("session_timeout")
    timeout_rows = store.query_events(event_type="TIMEOUT")
    telem_timeout = build_coreiot_telemetry(timeout_rows[0])
    assert telem_timeout["event_type"] == "TIMEOUT"
    assert telem_timeout["state"] == "FAIL"

    # Condition 3: node_a_online == False, then True, and omitted when unknown!
    engine.run_scenario("node_a_offline", {"immediate": True})
    off_row = store.query_events(event_type="OFFLINE")[0]
    assert build_coreiot_telemetry(off_row)["node_a_online"] is False

    engine.run_scenario("node_a_recover")
    on_row = store.query_events(event_type="ONLINE")[0]
    assert build_coreiot_telemetry(on_row)["node_a_online"] is True

    # Missing node_a_online in an arbitrary telemetry event must NOT be fabricated as True
    synthetic_unknown = {"event_type": "COMMAND_RESULT", "session_id": "S999", "payload": {"data": {"rpc_latency_ms": 15}}}
    telem_unknown = build_coreiot_telemetry(synthetic_unknown)
    assert "node_a_online" not in telem_unknown


def test_tc11_offline_queue_puback_and_original_timestamp_preservation(tmp_path: Path):
    """TC11 (MOCK/LOCAL): Disconnect MQTT -> generate events (synced_coreiot=0) -> wait for PUBACK -> 100% synced with original ts."""
    store = SQLiteStore(tmp_path / "tc11.db")
    detector = EventDetector(store)
    engine = MockGatewayEngine(store=store, detector=detector, start_heartbeat_thread=False)
    rpc_handler = RPCHandler(store=store, detector=detector, mock_mode=True, mock_engine=engine)
    stub_mqtt = StubMQTTClient()
    stub_mqtt.auto_puback = False  # Explicitly test that synced_coreiot stays 0 until PUBACK!

    adapter = MQTTAdapter(
        store=store,
        rpc_handler=rpc_handler,
        host="mock.local",
        port=1883,
        access_token="MOCK_TOKEN_NOT_REAL",
        sync_interval_ms=60_000,  # Trigger sync_once explicitly for deterministic test
        mock_mode=True,
        client_factory=lambda: stub_mqtt,
    )
    adapter.start()
    try:
        # 1. Simulate network drop
        stub_mqtt.simulate_disconnect()
        assert adapter.get_status()["connected"] is False

        # 2. Play a full N=3 win session while offline
        engine.run_scenario("win_n3")
        offline_rows = store.get_unsynced_events(limit=100)
        offline_created_count = len(offline_rows)
        assert offline_created_count >= 8
        expected_ts_by_event = [iso_to_epoch_ms(r["received_at_utc"]) for r in offline_rows]

        # Ensure nothing sent while offline
        assert adapter.sync_once() == 0
        assert store.count_unsynced_events() == offline_created_count

        # 3. Wait briefly so current time > original event timestamps, then reconnect
        time.sleep(0.05)
        stub_mqtt.simulate_connect()
        sent = adapter.sync_once(batch_limit=50)
        assert sent == offline_created_count

        # BEFORE PUBACK arrives, SQLite must STILL have synced_coreiot = 0!
        assert store.count_unsynced_events() == offline_created_count

        # 4. Now deliver QoS 1 PUBACKs -> all events must flip to synced_coreiot = 1!
        stub_mqtt.flush_pubacks()
        assert store.count_unsynced_events() == 0

        # Verify original event timestamps were preserved in published telemetry
        telem_msgs = [json.loads(p["payload"]) for p in stub_mqtt.published if p["topic"] == TELEMETRY_TOPIC]
        assert len(telem_msgs) == offline_created_count
        published_ts = [m["ts"] for m in telem_msgs]
        assert published_ts == expected_ts_by_event
        assert all("values" in m and "numbers" not in m["values"] for m in telem_msgs)

        RESULTS_DIR.mkdir(parents=True, exist_ok=True)
        with (RESULTS_DIR / "tc11_offline_sync_mock.csv").open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["mode", "events_created_offline", "events_synced_after_puback", "recovery_rate_pct", "original_ts_preserved"])
            w.writerow(["MOCK_LOCAL_STUB_MQTT", offline_created_count, len(telem_msgs), 100.0, True])
    finally:
        adapter.stop()


def test_tc12_node_a_timeout_detection_and_recovery(tmp_path: Path):
    """TC12 (MOCK/LOCAL): Stop Node A heartbeat -> heartbeat monitor emits OFFLINE after threshold -> recovery clears it."""
    store = SQLiteStore(tmp_path / "tc12.db")
    detector = EventDetector(store)
    # Use 300ms threshold in automated test to verify the real heartbeat monitor thread quickly
    # (production default is ESPNOW_PEER_TIMEOUT_MS=6000ms).
    engine = MockGatewayEngine(store=store, detector=detector, peer_timeout_ms=300, start_heartbeat_thread=True)
    try:
        assert engine.node_a_online is True
        engine.run_scenario("node_a_offline", {"timeout_ms": 300, "immediate": False})
        assert engine.node_a_online is True  # Not offline immediately

        deadline = time.monotonic() + 2.0
        while engine.node_a_online and time.monotonic() < deadline:
            time.sleep(0.05)

        assert engine.node_a_online is False
        assert len(store.query_events(event_type="OFFLINE")) == 1
        assert len(store.query_events(event_type="NODE_A_DISCONNECTED")) == 1

        engine.run_scenario("node_a_recover")
        assert engine.node_a_online is True
        assert len(store.query_events(event_type="NODE_A_RECOVERED")) == 1
    finally:
        engine.stop_monitor()


def test_tc13_n06_analytics_filters_and_persistence_across_restart(tmp_path: Path):
    """TC13 (MOCK/LOCAL): Run 2 sessions -> restart app instance on same SQLite DB -> filter/summary/CSV intact 100%."""
    db_file = tmp_path / "tc13_persist.db"

    # Server Run #1
    store1 = SQLiteStore(db_file)
    det1 = EventDetector(store1)
    eng1 = MockGatewayEngine(store=store1, detector=det1, start_heartbeat_thread=False)
    app1 = create_web_app(store=store1, detector=det1, mock_mode=True, mock_engine=eng1, start_mqtt=False)
    c1 = TestClient(app1)

    res_win = c1.post("/api/mock/scenario", json={"scenario": "win_n3"}).json()
    res_fail = c1.post("/api/mock/scenario", json={"scenario": "wrong_3"}).json()
    s_win = res_win["session_id"]
    s_fail = res_fail["session_id"]
    total_before = c1.get("/api/analytics/summary").json()["total_events"]
    assert total_before > 10

    # Simulate FULL server restart: brand new SQLiteStore, EventDetector, MockGatewayEngine, and FastAPI app
    store2 = SQLiteStore(db_file)
    det2 = EventDetector(store2)
    eng2 = MockGatewayEngine(store=store2, detector=det2, start_heartbeat_thread=False)
    app2 = create_web_app(store=store2, detector=det2, mock_mode=True, mock_engine=eng2, start_mqtt=False)
    c2 = TestClient(app2)

    # Verify total events and summary persist 100% after restart (and detector rescan creates 0 duplicates)
    det2.scan_existing_events(limit=500)
    sum_after = c2.get("/api/analytics/summary").json()
    assert sum_after["total_events"] == total_before
    assert sum_after["total_wins"] == 1
    assert sum_after["total_losses"] == 1
    assert sum_after["avg_duration_a_s"] > 0
    assert sum_after["avg_duration_b_s"] > 0

    # Verify filtering by session_id and event_type
    ev_win = c2.get(f"/api/analytics/events?session_id={s_win}&event_type=SESSION_COMPLETED").json()
    assert ev_win["count"] == 1
    assert ev_win["events"][0]["session_id"] == s_win

    ev_fail = c2.get(f"/api/analytics/events?session_id={s_fail}&event_type=WRONG_STREAK_WARNING").json()
    assert ev_fail["count"] == 1

    # Verify CSV export
    csv_resp = c2.get(f"/api/analytics/export?session_id={s_win}")
    assert csv_resp.status_code == 200
    assert "SESSION_COMPLETED" in csv_resp.text
    assert s_win in csv_resp.text

    # Verify next session after restart does NOT collide with old S001/S002
    res_next = c2.post("/api/mock/scenario", json={"scenario": "win_n6"}).json()
    assert res_next["session_id"] not in {s_win, s_fail}
