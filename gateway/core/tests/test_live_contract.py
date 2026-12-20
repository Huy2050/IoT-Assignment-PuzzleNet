import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from gateway.core.live_store import LiveStorage


def test_event_projects_to_tv3_and_keeps_sync_flag(tmp_path):
    pytest.importorskip("gateway.db.sqlite_store")
    store = LiveStorage(tmp_path / "b4.sqlite3", tmp_path / "tv3.db")
    event = {
        "v": 1,
        "event_id": "B-45335CAA-00000001",
        "seq": 1,
        "t_ms": 11,
        "session_id": "S-45335CAA-00000001",
        "src": "B",
        "type": "COMPLETE",
        "data": {"state": "COMPLETED", "difficulty": 6, "numbers": [30, 20, 50]},
    }
    assert store.save_event(event)
    [row] = store.shared.get_unsynced_events()
    assert store.shared.get_session(event["session_id"])["status"] == "DONE"
    data = json.loads(row["payload_json"])["data"]
    assert data == {"state": "DONE", "difficulty": 6}
    store.shared.mark_event_synced(row["id"])
    assert not store.save_event(event)
    assert not store.shared.get_unsynced_events()


def test_live_rpc_http_contract(tmp_path):
    runner = """
from fastapi.testclient import TestClient
from gateway.core import app as mod

def reply(packet, waiter):
    assert packet["type"] == "START"
    assert packet["data"] == {"difficulty": 6}
    assert packet["command_id"] == "command-1"
    waiter.put({"data": {"accepted": True, "state": "SHOWING", "session_id": "S1"}})

mod.bridge.connected = True
mod.bridge.snapshot["configured_difficulty"] = 6
mod.bridge.queue_command = reply
client = TestClient(mod.app)
payload = {"cmd_id": "command-1", "source": "LOCAL_T10", "method": "START", "params": {}}
response = client.post("/api/command", json=payload)
assert response.status_code == 200, response.text
assert response.json()["ok"] is True, response.text
assert response.json()["session_id"] == "S1"
assert client.post("/api/command", json=payload).json()["error"] == "duplicate_command_id"
"""
    env = dict(os.environ, PUZZLENET_DB=str(tmp_path / "b4.db"),
               SQLITE_DB_PATH=str(tmp_path / "tv3.db"))
    subprocess.run([sys.executable, "-c", runner], check=True, env=env,
                   cwd=Path(__file__).resolve().parents[3])

def test_round_progress_from_serial_to_outbox(tmp_path):
    from gateway.core.bridge import SerialBridge
    from gateway.bridge.protocol import build_coreiot_telemetry
    from gateway.web.event_detector import EventDetector
    import io

    store = LiveStorage(tmp_path / "b4.db", tmp_path / "tv3.db")
    bridge = SerialBridge(store)
    link = io.BytesIO()
    detector = EventDetector(store.shared)
    for seq, state in enumerate(("SHOWING", "A_INPUT", "B_ACTIVE", "COMPLETED"), 1):
        data = dict(state=state, difficulty=6, round=3, seq_len=8, retries_left=1,
                    wrong_a=1, wrong_b=1, step_a=8, step_b=3 if seq == 4 else 2)
        frame = dict(v=1, event_id=f"B-{seq}", session_id="S1", src="B",
                     type="COMPLETE" if seq == 4 else "GAME_STATE", seq=seq, data=data)
        bridge._on_message(link, frame)
    bridge._on_message(link, frame)
    assert len(link.getvalue().splitlines()) == 5
    assert len(store.shared.get_unsynced_events()) == 4
    assert bridge.status()["round"] == 3 and bridge.status()["seq_len"] == 8
    assert bridge.status()["retries_left"] == 1
    assert store.list_sessions()[0]["difficulty"] == 6
    for _ in range(4):
        detector.scan_existing_events(limit=1)
    [terminal] = store.shared.query_events(event_type="SESSION_COMPLETED")
    values = build_coreiot_telemetry(terminal)
    assert (values["state"], values["round"], values["step_b"], values["seq_len"],
            values["retries_left"]) == ("DONE", 3, 3, 8, 1)
