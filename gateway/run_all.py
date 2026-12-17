"""Single-command launcher for PuzzleNet PC Gateway (used by start.bat).

- When MOCK_MODE=true: starts Mock Gateway Core API on GATEWAY_API_URL (default :8000)
  AND Web UI (T10 `/` + N06 `/analytics`) + T08 MQTT/RPC Adapter on :8080.
- When MOCK_MODE=false: does NOT start Mock Gateway; connects directly to TV2's
  real Gateway Core API at GATEWAY_API_URL.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from urllib.parse import urlparse

import uvicorn
from dotenv import load_dotenv

from gateway.bridge.mock_gateway import MockGatewayEngine, create_mock_gateway_app
from gateway.db.sqlite_store import SQLiteStore
from gateway.web.app import create_web_app
from gateway.web.event_detector import EventDetector


class _BackgroundUvicornServer(uvicorn.Server):
    """Uvicorn server variant safe to run inside a background thread."""

    def install_signal_handlers(self) -> None:
        return


def _parse_host_port(url: str, default_host: str = "127.0.0.1", default_port: int = 8000) -> tuple[str, int]:
    parsed = urlparse(url)
    host = parsed.hostname or default_host
    port = parsed.port or default_port
    return host, port


def main() -> None:
    load_dotenv()
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    logger = logging.getLogger("puzzlenet.launcher")

    mock_mode = os.getenv("MOCK_MODE", "true").strip().lower() == "true"
    gateway_api_url = os.getenv("GATEWAY_API_URL", "http://127.0.0.1:8000").rstrip("/")
    web_host = os.getenv("GATEWAY_WEB_HOST", "0.0.0.0")
    web_port = int(os.getenv("GATEWAY_WEB_PORT", "8080"))
    db_path = os.getenv("SQLITE_DB_PATH", "./gateway/db/puzzlenet.db")
    coreiot_host = os.getenv("COREIOT_HOST", "app.coreiot.io")
    peer_timeout_ms = int(os.getenv("ESPNOW_PEER_TIMEOUT_MS", "6000"))

    store = SQLiteStore(db_path)
    detector = EventDetector(store)

    mock_server: uvicorn.Server | None = None
    mock_thread: threading.Thread | None = None

    if mock_mode:
        mock_host, mock_port = _parse_host_port(gateway_api_url)
        mock_engine = MockGatewayEngine(
            store=store,
            detector=detector,
            peer_timeout_ms=peer_timeout_ms,
            start_heartbeat_thread=True,
        )
        mock_api = create_mock_gateway_app(mock_engine)
        mock_config = uvicorn.Config(
            mock_api,
            host=mock_host,
            port=mock_port,
            log_level="warning",
        )
        mock_server = _BackgroundUvicornServer(mock_config)
        mock_thread = threading.Thread(target=mock_server.run, name="mock-gateway-http", daemon=True)
        mock_thread.start()
        # Give Mock Gateway HTTP server a brief moment to bind
        time.sleep(0.6)
        logger.info("[MOCK] Mock Gateway Core API listening on http://%s:%s", mock_host, mock_port)
    else:
        logger.info("[LIVE] MOCK_MODE=false -> Expecting real TV2 Gateway Core API at %s", gateway_api_url)

    web_app = create_web_app(
        store=store,
        detector=detector,
        mock_mode=mock_mode,
        gateway_api_url=gateway_api_url,
        mock_engine=None,  # Always go through HTTP GATEWAY_API_URL so T08/T10 path matches TV2 integration!
        start_mqtt=True,
    )

    banner_mode = "MOCK MODE (GIA LAP — KHONG CAN PHAN CUNG)" if mock_mode else "LIVE MODE (KET NOI TV2 GATEWAY THAT)"
    print("=" * 72)
    print(f"  PUZZLENET PC GATEWAY (TV3 - T08 / T10 / N06)")
    print(f"  Mode              : {banner_mode}")
    print(f"  T10 Operator Panel: http://localhost:{web_port}/")
    print(f"  N06 Event Analytics: http://localhost:{web_port}/analytics")
    print(f"  Gateway Core API  : {gateway_api_url}")
    print(f"  CoreIOT MQTT Host : {coreiot_host}")
    print(f"  SQLite Database   : {store.db_path.resolve()}")
    print("  Nhan Ctrl+C de dung toan bo Gateway.")
    print("=" * 72)

    try:
        uvicorn.run(web_app, host=web_host, port=web_port, log_level="info")
    finally:
        if mock_server is not None:
            mock_server.should_exit = True
        if mock_thread is not None and mock_thread.is_alive():
            mock_thread.join(timeout=2.0)


if __name__ == "__main__":
    main()
