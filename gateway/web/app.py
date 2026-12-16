"""Local Web Server for PuzzleNet TV3:
- Route `/`          : T10 Local Operator Panel (real-time control & monitoring, works offline)
- Route `/analytics` : N06 Event Analytics Dashboard (Event Detector, SQLite persistence, filters, charts, CSV)
- Background service : T08 MQTT/RPC Adapter (CoreIOT bidirectional sync & offline queue)
"""

from __future__ import annotations

import csv
import io
import logging
import os
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import requests
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from gateway.bridge.mqtt_adapter import MQTTAdapter
from gateway.bridge.protocol import sanitize_payload, utc_now_iso
from gateway.bridge.rpc_handler import RPCHandler
from gateway.db.sqlite_store import SQLiteStore
from gateway.web.event_detector import EventDetector

logger = logging.getLogger("puzzlenet.web")

WEB_DIR = Path(__file__).resolve().parent
STATIC_DIR = WEB_DIR / "static"


class WebCommandRequest(BaseModel):
    cmd_id: str | None = None
    source: str = "LOCAL_T10"
    method: str
    params: Any = Field(default_factory=dict)


class WebScenarioRequest(BaseModel):
    scenario: str
    options: dict[str, Any] = Field(default_factory=dict)


class MqttOfflineToggleRequest(BaseModel):
    offline: bool


def create_web_app(
    store: SQLiteStore | None = None,
    detector: EventDetector | None = None,
    rpc_handler: RPCHandler | None = None,
    mqtt_adapter: MQTTAdapter | None = None,
    mock_mode: bool | None = None,
    gateway_api_url: str | None = None,
    mock_engine: Any = None,
    start_mqtt: bool = True,
) -> FastAPI:
    load_dotenv()

    eff_mock_mode = (
        mock_mode
        if mock_mode is not None
        else os.getenv("MOCK_MODE", "true").strip().lower() == "true"
    )
    eff_gateway_url = (gateway_api_url or os.getenv("GATEWAY_API_URL", "http://127.0.0.1:8000")).rstrip("/")
    db_path = os.getenv("SQLITE_DB_PATH", "./gateway/db/puzzlenet.db")
    rpc_timeout_ms = int(os.getenv("RPC_TIMEOUT_MS", "3000"))
    sync_interval_ms = int(os.getenv("MQTT_SYNC_INTERVAL_MS", "1000"))

    eff_store = store or SQLiteStore(db_path)
    eff_detector = detector or EventDetector(eff_store)
    eff_rpc = rpc_handler or RPCHandler(
        store=eff_store,
        detector=eff_detector,
        gateway_api_url=eff_gateway_url,
        mock_mode=eff_mock_mode,
        rpc_timeout_ms=rpc_timeout_ms,
        mock_engine=mock_engine if eff_mock_mode else None,
    )
    eff_mqtt = mqtt_adapter or MQTTAdapter(
        store=eff_store,
        rpc_handler=eff_rpc,
        sync_interval_ms=sync_interval_ms,
        mock_mode=eff_mock_mode,
    )

    stop_detector_scan = threading.Event()

    def _detector_scan_loop() -> None:
        # Periodically scans SQLite in case TV2 Gateway Core writes raw events directly.
        while not stop_detector_scan.is_set():
            try:
                eff_detector.scan_existing_events(limit=200)
            except Exception as exc:
                logger.debug("Detector scan skipped: %s", exc)
            stop_detector_scan.wait(2.0)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        eff_detector.scan_existing_events(limit=500)
        if start_mqtt:
            eff_mqtt.start()
        scan_thread = threading.Thread(
            target=_detector_scan_loop, name="n06-detector-scanner", daemon=True
        )
        scan_thread.start()
        logger.info(
            "[WEB] PuzzleNet Gateway UI ready (MOCK_MODE=%s, GATEWAY_API_URL=%s, DB=%s)",
            eff_mock_mode,
            eff_gateway_url,
            eff_store.db_path,
        )
        yield
        stop_detector_scan.set()
        if start_mqtt:
            eff_mqtt.stop()

    app = FastAPI(title="PuzzleNet PC Gateway (T08 / T10 / N06)", lifespan=lifespan)
    app.state.store = eff_store
    app.state.detector = eff_detector
    app.state.rpc_handler = eff_rpc
    app.state.mqtt_adapter = eff_mqtt
    app.state.mock_mode = eff_mock_mode
    app.state.mock_engine = mock_engine if eff_mock_mode else None

    if STATIC_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

    # ------------------------------------------------------------------
    # HTML Routes (Strict Separation: / = T10, /analytics = N06)
    # ------------------------------------------------------------------
    @app.get("/", include_in_schema=False)
    @app.get("/operator", include_in_schema=False)
    def page_operator():
        html_path = STATIC_DIR / "operator.html"
        if not html_path.exists():
            return JSONResponse({"error": "operator.html not found"}, status_code=404)
        return FileResponse(str(html_path), media_type="text/html; charset=utf-8")

    @app.get("/analytics", include_in_schema=False)
    def page_analytics():
        html_path = STATIC_DIR / "analytics.html"
        if not html_path.exists():
            return JSONResponse({"error": "analytics.html not found"}, status_code=404)
        return FileResponse(str(html_path), media_type="text/html; charset=utf-8")

    # ------------------------------------------------------------------
    # Core Status & Command APIs (T10 + T08)
    # ------------------------------------------------------------------
    @app.get("/api/health")
    def api_health() -> dict[str, Any]:
        return {
            "ok": True,
            "mock_mode": eff_mock_mode,
            "timestamp_utc": utc_now_iso(),
        }

    @app.get("/api/status")
    def api_status() -> dict[str, Any]:
        gw_status = sanitize_payload(eff_rpc.fetch_gateway_status())
        mqtt_status = eff_mqtt.get_status()
        gw_status["mock_mode"] = eff_mock_mode
        gw_status["mqtt"] = mqtt_status
        gw_status["mqtt_connected"] = mqtt_status["connected"]
        gw_status["pending_sync_count"] = mqtt_status["pending_sync_count"]
        gw_status["gateway_api_url"] = eff_gateway_url
        gw_status["timestamp_utc"] = utc_now_iso()
        return gw_status

    @app.post("/api/command")
    def api_command(req: WebCommandRequest) -> dict[str, Any]:
        return eff_rpc.handle_command(
            method=req.method,
            params=req.params,
            source=req.source or "LOCAL_T10",
            cmd_id=req.cmd_id,
        )

    @app.get("/api/commands")
    def api_commands(limit: int = Query(default=20, ge=1, le=200)) -> dict[str, Any]:
        items = eff_store.list_recent_commands(limit=limit)
        return {"count": len(items), "commands": items}

    @app.get("/api/events")
    def api_events(
        event_type: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        from_utc: str | None = Query(default=None),
        to_utc: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=2000),
    ) -> dict[str, Any]:
        items = eff_store.query_events(
            event_type=event_type,
            session_id=session_id,
            from_utc=from_utc,
            to_utc=to_utc,
            limit=limit,
        )
        return {"mock_mode": eff_mock_mode, "count": len(items), "events": items}

    # ------------------------------------------------------------------
    # N06 Event Analytics APIs (SQLite persistent queries + CSV export)
    # ------------------------------------------------------------------
    @app.get("/api/analytics/events")
    def api_analytics_events(
        event_type: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        src: str | None = Query(default=None),
        from_utc: str | None = Query(default=None),
        to_utc: str | None = Query(default=None),
        limit: int = Query(default=100, ge=1, le=2000),
        offset: int = Query(default=0, ge=0),
    ) -> dict[str, Any]:
        items = eff_store.query_events(
            event_type=event_type or None,
            session_id=session_id or None,
            src=src or None,
            from_utc=from_utc or None,
            to_utc=to_utc or None,
            limit=limit,
            offset=offset,
        )
        return {
            "mock_mode": eff_mock_mode,
            "count": len(items),
            "events": items,
        }

    @app.get("/api/analytics/summary")
    def api_analytics_summary(
        event_type: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        from_utc: str | None = Query(default=None),
        to_utc: str | None = Query(default=None),
    ) -> dict[str, Any]:
        summary = eff_store.get_analytics_summary(
            event_type=event_type or None,
            session_id=session_id or None,
            from_utc=from_utc or None,
            to_utc=to_utc or None,
        )
        summary["mock_mode"] = eff_mock_mode
        return summary

    @app.get("/api/analytics/export")
    def api_analytics_export(
        event_type: str | None = Query(default=None),
        session_id: str | None = Query(default=None),
        from_utc: str | None = Query(default=None),
        to_utc: str | None = Query(default=None),
        limit: int = Query(default=2000, ge=1, le=5000),
    ):
        items = eff_store.query_events(
            event_type=event_type or None,
            session_id=session_id or None,
            from_utc=from_utc or None,
            to_utc=to_utc or None,
            limit=limit,
        )
        buf = io.StringIO()
        # UTF-8 BOM for clean Excel viewing on Windows
        buf.write("\ufeff")
        writer = csv.writer(buf)
        writer.writerow(
            [
                "id",
                "received_at_utc",
                "event_id",
                "session_id",
                "src",
                "event_type",
                "seq",
                "t_ms",
                "synced_coreiot",
                "payload_json",
            ]
        )
        for ev in items:
            writer.writerow(
                [
                    ev.get("id"),
                    ev.get("received_at_utc"),
                    ev.get("event_id"),
                    ev.get("session_id") or "",
                    ev.get("src"),
                    ev.get("event_type"),
                    ev.get("seq") if ev.get("seq") is not None else "",
                    ev.get("t_ms") if ev.get("t_ms") is not None else "",
                    ev.get("synced_coreiot"),
                    ev.get("payload_json"),
                ]
            )
        buf.seek(0)
        headers = {"Content-Disposition": 'attachment; filename="puzzlenet_analytics_events.csv"'}
        return StreamingResponse(
            iter([buf.getvalue()]),
            media_type="text/csv; charset=utf-8",
            headers=headers,
        )

    # ------------------------------------------------------------------
    # Mock-only Demo Scenario Endpoints (strictly disabled in MOCK_MODE=false)
    # ------------------------------------------------------------------
    @app.post("/api/mock/scenario")
    def api_mock_scenario(req: WebScenarioRequest) -> dict[str, Any]:
        if not eff_mock_mode:
            raise HTTPException(
                status_code=403,
                detail="MOCK_MODE=false: Kich ban gia lap bi khoa trong che do phan cung that.",
            )
        if app.state.mock_engine is not None:
            return app.state.mock_engine.run_scenario(req.scenario, req.options)

        url = f"{eff_gateway_url}/api/mock/scenario"
        try:
            resp = requests.post(
                url,
                json={"scenario": req.scenario, "options": req.options},
                timeout=5.0,
            )
            if resp.status_code == 200:
                return sanitize_payload(resp.json())
            return {"ok": False, "error": f"MOCK_GATEWAY_HTTP_{resp.status_code}"}
        except requests.RequestException as exc:
            return {"ok": False, "error": f"MOCK_GATEWAY_UNREACHABLE: {type(exc).__name__}"}

    @app.post("/api/mock/mqtt_offline")
    def api_mock_mqtt_offline(req: MqttOfflineToggleRequest) -> dict[str, Any]:
        if not eff_mock_mode:
            raise HTTPException(
                status_code=403,
                detail="MOCK_MODE=false: Chi ho tro gia lap ngat MQTT trong MOCK_MODE=true.",
            )
        status = eff_mqtt.set_simulated_offline(req.offline)
        return {"ok": True, "mqtt": status}

    return app


app = create_web_app()
