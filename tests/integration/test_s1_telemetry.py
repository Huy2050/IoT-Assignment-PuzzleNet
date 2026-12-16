"""Sprint 1 (Bước 1.2): Manual telemetry publish test to real CoreIOT server.

Run manually AFTER filling COREIOT_HOST and COREIOT_ACCESS_TOKEN in .env:
    .\\.venv\\Scripts\\python.exe tests/integration/test_s1_telemetry.py
"""

from __future__ import annotations

import json
import os
import sys

import paho.mqtt.client as mqtt
from dotenv import load_dotenv


def main() -> int:
    load_dotenv()
    host = os.getenv("COREIOT_HOST", "").strip()
    port = int(os.getenv("COREIOT_MQTT_PORT", "1883"))
    token = os.getenv("COREIOT_ACCESS_TOKEN", "").strip()

    if not host or not token or token == "YOUR_DEVICE_ACCESS_TOKEN_HERE":
        print("[ERROR] Vui long dien COREIOT_HOST va COREIOT_ACCESS_TOKEN that vao file .env truoc khi chay!")
        return 1

    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
    client.username_pw_set(token)
    client.connect(host, port, keepalive=60)
    client.loop_start()

    payload = {
        "session_id": "S000-TEST",
        "state": "IDLE",
        "difficulty": 3,
        "step_a": 0,
        "step_b": 0,
        "wrong_a": 0,
        "wrong_b": 0,
        "wrong_attempts": 0,
        "node_a_online": True,
        "node_b_online": True,
        "event_type": "S1_TELEMETRY_TEST",
    }

    info = client.publish("v1/devices/me/telemetry", json.dumps(payload), qos=1)
    info.wait_for_publish(timeout=10.0)
    print("[OK] Published telemetry to CoreIOT:", payload)

    client.loop_stop()
    client.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(main())
