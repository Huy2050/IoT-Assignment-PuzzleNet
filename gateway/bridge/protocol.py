"""Protocol v1 constants, payload sanitization, and RPC normalization for PuzzleNet."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

PROTOCOL_VERSION = 1

VALID_STATES = frozenset({"IDLE", "SHOWING", "AINPUT", "BACTIVE", "PAUSED", "DONE", "FAIL"})
STARTABLE_STATES = frozenset({"IDLE", "DONE", "FAIL"})
PAUSABLE_STATES = frozenset({"SHOWING", "AINPUT", "BACTIVE"})
ACTIVE_STATES = frozenset({"SHOWING", "AINPUT", "BACTIVE", "PAUSED"})

VALID_METHODS = frozenset({"START", "PAUSE", "RESUME", "RESET", "SET_DIFFICULTY"})
METHOD_ALIASES = {"DIFF": "SET_DIFFICULTY"}

VALID_SOURCES = frozenset({"COREIOT_RPC", "LOCAL_T10", "WEB_T07"})

MIN_DIFFICULTY = 3
MAX_DIFFICULTY = 6
MAX_WRONG_ATTEMPTS = 3
DEFAULT_PEER_TIMEOUT_MS = 6000

# Strictly forbidden on Dashboards (T10/T11/N06), SQLite event payloads, and CoreIOT telemetry.
SENSITIVE_KEYS = frozenset(
    {
        "numbers",
        "secret_numbers",
        "secret",
        "secrets",
        "answer",
        "answers",
        "secret_code",
        "access_token",
        "coreiot_access_token",
        "password",
        "wifi_password",
        "mqtt_password",
        "token",
    }
)

DETECTOR_EVENT_TYPES = frozenset(
    {
        "WRONG_STREAK_WARNING",
        "SESSION_COMPLETED",
        "SESSION_FAILED",
        "NODE_A_DISCONNECTED",
        "NODE_A_RECOVERED",
        "RPC_EXECUTION_ERROR",
    }
)

RAW_EVENT_TYPES = frozenset(
    {
        "GAME_STATE",
        "A_INPUT_OK",
        "A_WRONG",
        "A_SOLVED",
        "B_STEP_OK",
        "B_WRONG",
        "COMPLETE",
        "FAIL",
        "TIMEOUT",
        "OFFLINE",
        "ONLINE",
        "HEARTBEAT",
        "COMMAND_RESULT",
    }
)


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO-8601 format with millisecond precision."""
    return datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")


def iso_to_epoch_ms(iso_ts: str | None) -> int:
    """Convert ISO-8601 timestamp string to Unix epoch milliseconds."""
    if not iso_ts:
        return int(datetime.now(timezone.utc).timestamp() * 1000)
    try:
        normalized = iso_ts.replace("Z", "+00:00")
        dt = datetime.fromisoformat(normalized)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)
    except (ValueError, TypeError):
        return int(datetime.now(timezone.utc).timestamp() * 1000)


def sanitize_payload(obj: Any) -> Any:
    """Recursively strip forbidden secret fields (e.g. numbers[], tokens, passwords)."""
    if isinstance(obj, dict):
        cleaned: dict[str, Any] = {}
        for k, v in obj.items():
            if str(k).strip().lower() in SENSITIVE_KEYS:
                continue
            cleaned[k] = sanitize_payload(v)
        return cleaned
    if isinstance(obj, list):
        return [sanitize_payload(item) for item in obj]
    return obj


def parse_difficulty(raw_value: Any) -> tuple[int | None, str | None]:
    """Validate difficulty strictly as integer in [3, 6]. Rejects bools and non-int floats."""
    if raw_value is None:
        return None, "MISSING_DIFFICULTY"
    if isinstance(raw_value, bool):
        return None, "INVALID_DIFFICULTY"
    if isinstance(raw_value, float) and not raw_value.is_integer():
        return None, "INVALID_DIFFICULTY"
    try:
        val = int(raw_value)
    except (TypeError, ValueError):
        return None, "INVALID_DIFFICULTY"
    if val < MIN_DIFFICULTY or val > MAX_DIFFICULTY:
        return None, f"DIFFICULTY_OUT_OF_RANGE_{MIN_DIFFICULTY}_{MAX_DIFFICULTY}"
    return val, None


def normalize_rpc_request(
    method: Any,
    params: Any = None,
) -> tuple[str | None, dict[str, Any], str | None]:
    """
    Normalize RPC method and params from CoreIOT widgets or local T10 UI.
    Returns (normalized_method, normalized_params, error_code).
    """
    if not isinstance(method, str) or not method.strip():
        return None, {}, "INVALID_METHOD"

    norm_method = method.strip().upper()
    norm_method = METHOD_ALIASES.get(norm_method, norm_method)
    if norm_method not in VALID_METHODS:
        return None, {}, f"UNSUPPORTED_METHOD:{norm_method}"

    norm_params: dict[str, Any] = {}
    if params is None:
        norm_params = {}
    elif isinstance(params, dict):
        norm_params = sanitize_payload(dict(params))
    elif norm_method == "SET_DIFFICULTY":
        # CoreIOT slider/knob widgets may pass raw integer or string directly as params.
        norm_params = {"difficulty": params}
    elif isinstance(params, (int, float, str, bool)):
        norm_params = {"value": params}
    else:
        return norm_method, {}, "INVALID_PARAMS"

    if norm_method == "SET_DIFFICULTY":
        raw_diff = norm_params.get("difficulty")
        if raw_diff is None:
            raw_diff = norm_params.get("value")
        if raw_diff is None:
            raw_diff = norm_params.get("N")
        diff_val, err = parse_difficulty(raw_diff)
        if err:
            return norm_method, {}, err
        norm_params = {"difficulty": diff_val}

    if norm_method == "START" and "difficulty" in norm_params and norm_params["difficulty"] is not None:
        diff_val, err = parse_difficulty(norm_params["difficulty"])
        if err:
            return norm_method, {}, err
        norm_params["difficulty"] = diff_val

    return norm_method, norm_params, None


def build_coreiot_telemetry(
    event_record: dict[str, Any],
    fallback_status: dict[str, Any] | None = None,
    rpc_latency_ms: int | float | None = None,
) -> dict[str, Any]:
    """
    Build CoreIOT telemetry 'values' dictionary from a SQLite event row.
    Ensures required telemetry keys are present and sensitive keys (numbers[]) are stripped.
    Crucially: never fabricates node_a_online=True if unknown (prevents false alarm clear).
    """
    payload = event_record.get("payload") or {}
    if isinstance(payload, dict) and isinstance(payload.get("data"), dict):
        data = sanitize_payload(payload["data"])
    elif isinstance(payload, dict):
        data = sanitize_payload(payload)
    else:
        data = {}

    status = sanitize_payload(fallback_status or {})
    event_type = event_record.get("event_type") or payload.get("type") or "GAME_STATE"

    def pick(key: str, default: Any = None) -> Any:
        if key in data and data[key] is not None:
            return data[key]
        if isinstance(payload, dict) and key in payload and payload[key] is not None:
            return payload[key]
        if key in status and status[key] is not None:
            return status[key]
        return default

    wrong_a = int(pick("wrong_a", 0) or 0)
    wrong_b = int(pick("wrong_b", 0) or 0)
    wrong_attempts_raw = pick("wrong_attempts", None)
    wrong_attempts = int(wrong_attempts_raw) if wrong_attempts_raw is not None else (wrong_a + wrong_b)

    duration_a_s = pick("duration_a_s", None)
    if duration_a_s is None and pick("duration_a_ms", None) is not None:
        duration_a_s = round(float(pick("duration_a_ms")) / 1000.0, 2)

    duration_b_s = pick("duration_b_s", None)
    if duration_b_s is None and pick("duration_b_ms", None) is not None:
        duration_b_s = round(float(pick("duration_b_ms")) / 1000.0, 2)

    values: dict[str, Any] = {
        "session_id": event_record.get("session_id") or pick("session_id", "NONE"),
        "state": pick("state", "IDLE"),
        "difficulty": int(pick("difficulty", 3) or 3),
        "step_a": int(pick("step_a", 0) or 0),
        "step_b": int(pick("step_b", 0) or 0),
        "wrong_a": wrong_a,
        "wrong_b": wrong_b,
        "wrong_attempts": wrong_attempts,
        "event_type": event_type,
    }

    # Only include node_a_online when explicitly known as bool!
    # RuleChain clears NODE_A_OFFLINE only when node_a_online === true.
    node_a_val = data.get("node_a_online")
    if node_a_val is None and event_type in ("OFFLINE", "NODE_A_DISCONNECTED"):
        node_a_val = False
    elif node_a_val is None and event_type in ("ONLINE", "NODE_A_RECOVERED"):
        node_a_val = True
    elif node_a_val is None and isinstance(status.get("node_a_online"), bool):
        node_a_val = status["node_a_online"]

    if isinstance(node_a_val, bool):
        values["node_a_online"] = node_a_val

    node_b_val = data.get("node_b_online")
    if node_b_val is None and isinstance(status.get("node_b_online"), bool):
        node_b_val = status["node_b_online"]
    if isinstance(node_b_val, bool):
        values["node_b_online"] = node_b_val

    lat = data.get("rpc_latency_ms")
    if lat is None:
        lat = data.get("latency_ms")
    if lat is None:
        lat = rpc_latency_ms
    if lat is not None:
        values["rpc_latency_ms"] = round(float(lat), 2)

    if duration_a_s is not None:
        values["duration_a_s"] = round(float(duration_a_s), 2)
    if duration_b_s is not None:
        values["duration_b_s"] = round(float(duration_b_s), 2)

    return sanitize_payload(values)
