"""Sprint 1 (Bước 1.3): Manual Server-side RPC mock listener for real CoreIOT server.

Run manually AFTER filling COREIOT_HOST and COREIOT_ACCESS_TOKEN in .env:
    .\\.venv\\Scripts\\python.exe tests/integration/test_s1_rpc_mock.py
"""

from __future__ import annotations

import json
import os
import sys
import time

import paho.mqtt.client as mqtt
from dotenv import load_dotenv

VALID_METHODS = {"START", "PAUSE", "RESUME", "RESET", "SET_DIFFICULTY"}


def main() -> int:
    load_dotenv()
    host = os.getenv("COREIOT_HOST", "").strip()
    port = int(os.getenv("COREIOT_MQTT_PORT", "1883"))
    token = os.getenv("COREIOT_ACCESS_TOKEN", "").strip()

    if not host or not token or token == "YOUR_DEVICE_ACCESS_TOKEN_HERE":
        print("[ERROR] Vui long dien COREIOT_HOST va COREIOT_ACCESS_TOKEN that vao file .env truoc khi chay!")
        return 1

    def on_connect(client, userdata, flags, reason_code, properties=None):
        print(f"[S1-RPC] Connected to {host}:{port} (rc={reason_code})")
        client.subscribe("v1/devices/me/rpc/request/+", qos=1)
        print("[S1-RPC] Subscribed to v1/devices/me/rpc/request/+ — cho lenh tu CoreIOT...")

    def on_message(client, userdata, msg):
        req_id = msg.topic.split("/")[-1]
        try:
            data = json.loads(msg.payload.decode("utf-8"))
        except Exception as exc:
            resp = {"ok": False, "error": f"INVALID_JSON:{exc}", "ts": int(time.time() * 1000)}
        else:
            method = str(data.get("method", "")).upper()
            params = data.get("params")
            if method not in VALID_METHODS:
                resp = {"ok": False, "method": method, "error": "UNSUPPORTED_METHOD", "ts": int(time.time() * 1000)}
            else:
                next_state = {"START": "SHOWING", "PAUSE": "PAUSED", "RESUME": "AINPUT", "RESET": "IDLE"}.get(
                    method, "IDLE"
                )
                resp = {
                    "ok": True,
                    "method": method,
                    "params": params,
                    "state": next_state,
                    "mock_mode": True,
                    "ts": int(time.time() * 1000),
                }
        resp_topic = f"v1/devices/me/rpc/response/{req_id}"
        client.publish(resp_topic, json.dumps(resp), qos=1)
        print(f"[S1-RPC] req_id={req_id} -> {resp}")

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(token)
    client.on_connect = on_connect
    client.on_message = on_message
    client.connect(host, port, keepalive=60)
    try:
        client.loop_forever()
    except KeyboardInterrupt:
        print("\n[S1-RPC] Stopped.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
