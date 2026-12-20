"""Automated local tests for Mock Gateway, Protocol v1 validation, Event Detector N06,
secret non-leakage, offline UI zero-CDN guarantee, and MOCK_MODE=false honesty.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from fastapi.testclient import TestClient

from gateway.bridge.mock_gateway import MockGatewayEngine, create_mock_gateway_app
from gateway.bridge.protocol import build_coreiot_telemetry
from gateway.db.sqlite_store import SQLiteStore
from gateway.web.app import STATIC_DIR, create_web_app
from gateway.web.event_detector import EventDetector


def _make_mock_env(tmp_path: Path):
    db_file = tmp_path / "test_puzzlenet.db"
    store = SQLiteStore(db_file)
    detector = EventDetector(store)
    engine = MockGatewayEngine(store=store, detector=detector, peer_timeout_ms=6000, start_heartbeat_thread=False)
    web_app = create_web_app(
        store=store,
        detector=detector,
        mock_mode=True,
        mock_engine=engine,
        start_mqtt=False,
    )
    return store, detector, engine, TestClient(web_app)


def test_command_state_validation_and_duplicate_guard(tmp_path: Path):
    store, _, engine, client = _make_mock_env(tmp_path)

    # Invalid difficulty out of 3..6
    for bad in (2, 7, 0, True, 3.5, "invalid"):
        r = client.post("/api/command", json={"source": "LOCAL_T10", "method": "SET_DIFFICULTY", "params": {"difficulty": bad}})
        assert r.status_code == 200
        body = r.json()
        assert body["ok"] is False

    # Valid difficulty 5
    r = client.post("/api/command", json={"cmd_id": "CMD-DIFF-5", "source": "LOCAL_T10", "method": "SET_DIFFICULTY", "params": {"difficulty": 5}})
    assert r.json()["ok"] is True
    assert engine.difficulty == 5

    # Duplicate cmd_id must be blocked without re-executing
    r_dup = client.post("/api/command", json={"cmd_id": "CMD-DIFF-5", "source": "LOCAL_T10", "method": "SET_DIFFICULTY", "params": {"difficulty": 3}})
    assert r_dup.json()["ok"] is False
    assert r_dup.json()["error"] == "DUPLICATE_CMD_ID"
    assert engine.difficulty == 5

    # PAUSE while IDLE -> rejected
    r = client.post("/api/command", json={"source": "LOCAL_T10", "method": "PAUSE"})
    assert r.json()["ok"] is False
    assert r.json()["error"] == "INVALID_STATE_FOR_PAUSE"

    # RESUME while IDLE -> rejected
    r = client.post("/api/command", json={"source": "LOCAL_T10", "method": "RESUME"})
    assert r.json()["ok"] is False
    assert r.json()["error"] == "NOT_PAUSED"

    # START while IDLE -> SHOWING
    r = client.post("/api/command", json={"cmd_id": "CMD-START-1", "source": "LOCAL_T10", "method": "START"})
    assert r.json()["ok"] is True
    assert r.json()["state"] == "SHOWING"

    # START while already running -> SESSION_ALREADY_RUNNING
    r = client.post("/api/command", json={"source": "LOCAL_T10", "method": "START"})
    assert r.json()["ok"] is False
    assert r.json()["error"] == "SESSION_ALREADY_RUNNING"

    # PAUSE -> PAUSED, RESUME -> restores SHOWING
    r = client.post("/api/command", json={"source": "LOCAL_T10", "method": "PAUSE"})
    assert r.json()["ok"] is True
    assert r.json()["state"] == "PAUSED"

    r = client.post("/api/command", json={"source": "LOCAL_T10", "method": "RESUME"})
    assert r.json()["ok"] is True
    assert r.json()["state"] == "SHOWING"

    # RESET -> IDLE
    r = client.post("/api/command", json={"source": "LOCAL_T10", "method": "RESET"})
    assert r.json()["ok"] is True
    assert r.json()["state"] == "IDLE"

    # Rejected commands must trigger RPC_EXECUTION_ERROR in EventDetector
    err_events = store.query_events(event_type="RPC_EXECUTION_ERROR")
    assert len(err_events) >= 3


def test_secret_numbers_never_leaked_anywhere(tmp_path: Path):
    store, _, engine, client = _make_mock_env(tmp_path)

    # Start a session so internal _secret_numbers is populated
    r = client.post("/api/command", json={"source": "LOCAL_T10", "method": "START", "params": {"difficulty": 4}})
    assert r.json()["ok"] is True
    assert len(engine._secret_colors) == 4 and engine._secret in range(10, 100, 10)

    # Try injecting an event that illegally contains `numbers` and `access_token`
    engine.ingest_raw_event(
        {
            "v": 1,
            "session_id": engine.session_id,
            "event_id": "A-SECRET-TEST-01",
            "src": "A",
            "type": "A_INPUT_OK",
            "seq": 999,
            "t_ms": 1234,
            "data": {
                "state": "AINPUT",
                "difficulty": 4,
                "step_a": 1,
                "numbers": [10, 40, 70, 90],
                "secret_numbers": [10, 40, 70, 90],
                "access_token": "SUPER_SECRET_TOKEN",
            },
        }
    )

    # Check status, events, analytics, CSV export, and telemetry builder
    status_str = json.dumps(client.get("/api/status").json())
    assert "numbers" not in status_str
    assert "secret_numbers" not in status_str

    events_str = json.dumps(client.get("/api/events").json())
    assert "secret_numbers" not in events_str
    assert "SUPER_SECRET_TOKEN" not in events_str
    assert '"numbers"' not in events_str

    analytics_str = json.dumps(client.get("/api/analytics/events").json())
    assert '"numbers"' not in analytics_str
    assert "SUPER_SECRET_TOKEN" not in analytics_str

    csv_text = client.get("/api/analytics/export").text
    assert '"numbers"' not in csv_text
    assert "SUPER_SECRET_TOKEN" not in csv_text

    row = store.query_events(event_type="A_INPUT_OK")[0]
    telem = build_coreiot_telemetry(row)
    assert "numbers" not in telem
    assert "secret_numbers" not in telem
    assert "access_token" not in telem


def test_event_detector_all_six_types_and_no_duplicates_on_rescan(tmp_path: Path):
    store, detector, _, client = _make_mock_env(tmp_path)

    # 1. Win N=3 -> SESSION_COMPLETED
    assert client.post("/api/mock/scenario", json={"scenario": "win_n3"}).json()["ok"] is True
    # 2. Wrong 3 -> WRONG_STREAK_WARNING + SESSION_FAILED
    assert client.post("/api/mock/scenario", json={"scenario": "wrong_3"}).json()["ok"] is True
    # 3. Node A offline (immediate for unit test) -> NODE_A_DISCONNECTED
    assert client.post("/api/mock/scenario", json={"scenario": "node_a_offline", "options": {"immediate": True}}).json()["ok"] is True
    # 4. Node A recover -> NODE_A_RECOVERED
    assert client.post("/api/mock/scenario", json={"scenario": "node_a_recover"}).json()["ok"] is True
    # 5. Rejected RPC -> RPC_EXECUTION_ERROR
    assert client.post("/api/command", json={"source": "COREIOT_RPC", "method": "PAUSE"}).json()["ok"] is False

    expected_types = {
        "WRONG_STREAK_WARNING",
        "SESSION_COMPLETED",
        "SESSION_FAILED",
        "NODE_A_DISCONNECTED",
        "NODE_A_RECOVERED",
        "RPC_EXECUTION_ERROR",
    }
    stored_types = set(store.get_distinct_event_types())
    assert expected_types.issubset(stored_types)

    count_before = len(store.query_events(limit=1000))
    # Rescan multiple times (simulating reloads/restarts) -> ZERO new duplicate detector events
    assert detector.scan_existing_events(limit=1000) == []
    assert detector.scan_existing_events(limit=1000) == []
    assert len(store.query_events(limit=1000)) == count_before


def test_mock_mode_false_never_fakes_ack(tmp_path: Path):
    db_file = tmp_path / "live_mode.db"
    store = SQLiteStore(db_file)
    detector = EventDetector(store)
    # Point to an unused local port where no TV2 Gateway Core is running
    web_app = create_web_app(
        store=store,
        detector=detector,
        mock_mode=False,
        gateway_api_url="http://127.0.0.1:59991",
        start_mqtt=False,
    )
    client = TestClient(web_app)

    # Status must honestly report gateway_reachable=False and serial_connected=False
    st = client.get("/api/status").json()
    assert st["mock_mode"] is False
    assert st["gateway_reachable"] is False
    assert st["serial_connected"] is False

    # Command must NOT return fake ACK!
    res = client.post("/api/command", json={"source": "COREIOT_RPC", "method": "START", "params": {"difficulty": 4}}).json()
    assert res["ok"] is False
    assert res["error"] in {"GATEWAY_UNREACHABLE", "DEVICE_TIMEOUT"}

    # Mock scenario endpoint must be forbidden (HTTP 403) in MOCK_MODE=false
    sc_resp = client.post("/api/mock/scenario", json={"scenario": "win_n3"})
    assert sc_resp.status_code == 403

    # RPC_EXECUTION_ERROR must be recorded in SQLite
    errs = store.query_events(event_type="RPC_EXECUTION_ERROR")
    assert len(errs) == 1


def test_standalone_mock_gateway_http_api(tmp_path: Path):
    store = SQLiteStore(tmp_path / "standalone_mock.db")
    engine = MockGatewayEngine(store=store, start_heartbeat_thread=False)
    mock_app = create_mock_gateway_app(engine)
    client = TestClient(mock_app)

    st = client.get("/api/status").json()
    assert st["mock_mode"] is True
    assert st["state"] == "IDLE"

    cmd = client.post("/api/command", json={"source": "COREIOT_RPC", "method": "START", "params": {"difficulty": 3}}).json()
    assert cmd["ok"] is True
    assert cmd["state"] == "SHOWING"

    evs = client.get("/api/events").json()
    assert evs["count"] >= 1


def test_web_ui_has_zero_external_cdn_links():
    for filename in ("operator.html", "analytics.html"):
        html = (STATIC_DIR / filename).read_text(encoding="utf-8")
        assert not re.search(r'(src|href)\s*=\s*["\']https?://', html, re.IGNORECASE), (
            f"{filename} must not depend on external HTTP/HTTPS CDN resources"
        )

def test_three_round_demo_through_operator_api(tmp_path):
    store, _, _, client = _make_mock_env(tmp_path)
    for difficulty in (3, 6):
        win = client.post("/api/mock/scenario", json={"scenario": f"win_n{difficulty}"}).json()
        events = store.query_events(session_id=win["session_id"], order_asc=True)
        transitions = [build_coreiot_telemetry(row) for row in events
                       if row["event_type"] in {"A_SOLVED", "B_STEP_OK"}]
        assert [(v["event_type"], v["round"], v["seq_len"], v["step_a"], v["step_b"])
                for v in transitions] == [
            (kind, r, difficulty + r - 1, difficulty + r - 1, completed)
            for r in (1, 2, 3) for kind, completed in (("A_SOLVED", r - 1), ("B_STEP_OK", r))
        ]
        assert client.get("/api/status").json()["state"] == "DONE"
        assert len([e for e in events if e["event_type"] == "SESSION_COMPLETED"]) == 1

    client.post("/api/mock/scenario", json={"scenario": "wrong_3"}).raise_for_status()
    status = client.get("/api/status").json()
    assert (status["state"], status["round"], status["wrong_a"], status["wrong_b"],
            status["retries_left"]) == ("FAIL", 2, 2, 1, 0)
