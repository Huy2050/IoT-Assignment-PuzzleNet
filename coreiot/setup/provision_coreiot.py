"""Automated CoreIOT (ThingsBoard Community Edition) Provisioning Script for PuzzleNet TV3.

Provisions T12 RuleChain, Device Profile & Device (`PuzzleNet-Gateway-01`), local `.env`
Access Token, T11 Dashboard (`PuzzleNet-Dashboard-T11`), T13 Notification Rule, and runs
a live MQTT telemetry check.

Security guarantees:
- NEVER stores email, password, or JWT token in code, `.env`, or exported JSON files.
- Prompts interactively via `input()` and `getpass.getpass()`.
- NEVER modifies `Root Rule Chain` or any shared Device Profile used by other devices.
- NEVER uses ThingsBoard PE-only features (Device Group, Add to group, Is entity group).
- NEVER exposes `numbers[]` on Dashboard or telemetry.
"""

from __future__ import annotations

import copy
import getpass
import json
import re
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import paho.mqtt.client as mqtt
import requests

REPO_ROOT = Path(__file__).resolve().parents[2]
ENV_FILE = REPO_ROOT / ".env"
ENV_EXAMPLE_FILE = REPO_ROOT / ".env.example"
RULECHAIN_EXPORT_PATH = REPO_ROOT / "coreiot" / "rulechain" / "puzzlenet_rulechain.json"
DASHBOARD_EXPORT_PATH = REPO_ROOT / "coreiot" / "dashboard" / "puzzlenet_t11_dashboard.json"

ASSIGNMENT_PROFILE_NAME = "Assignment - IoT project - DeviceProfile"
FALLBACK_PROFILE_NAME = "PuzzleNet-Profile"
TARGET_DEVICE_NAME = "PuzzleNet-Gateway-01"
MISTAKEN_DEVICE_NAME = "PuzzleNet-Profile"
TARGET_RULECHAIN_NAME = "PuzzleNet-RuleChain"
TARGET_DASHBOARD_NAME = "PuzzleNet-Dashboard-T11"
SAMPLE_ALIAS_NAME = "IoT Assignment Alias"

ALARM_TYPES = ["WRONG_LIMIT_EXCEEDED", "SESSION_TIMEOUT", "NODE_A_OFFLINE"]


class CoreIOTClient:
    """Thin REST API wrapper for ThingsBoard Community Edition (CoreIOT)."""

    def __init__(self, base_url: str, timeout: float = 20.0) -> None:
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.session = requests.Session()
        self.session.headers.update({"Content-Type": "application/json", "Accept": "application/json"})

    def login_with_jwt(self, raw_jwt_token: str) -> dict[str, Any]:
        token = _clean_jwt_token(raw_jwt_token)
        if not token:
            raise RuntimeError("JWT token rong sau khi lam sach.")
        self.session.headers["X-Authorization"] = f"Bearer {token}"
        resp = self.request("GET", "/api/auth/user")
        if resp.status_code != 200:
            raise RuntimeError(
                f"JWT token khong hop le hoac da het han (HTTP {resp.status_code}): {resp.text[:300]}"
            )
        return resp.json()

    def login(self, email: str, password: str) -> dict[str, Any]:
        resp = self.session.post(
            f"{self.base_url}/api/auth/login",
            json={"username": email, "password": password},
            timeout=self.timeout,
        )
        if resp.status_code != 200:
            raise RuntimeError(f"Dang nhap that bai (HTTP {resp.status_code}): {resp.text[:300]}")
        data = resp.json()
        token = data.get("token")
        if not token:
            raise RuntimeError("Phan hoi dang nhap khong co JWT token.")
        return self.login_with_jwt(str(token))

    def request(self, method: str, path: str, **kwargs: Any) -> requests.Response:
        url = f"{self.base_url}{path}"
        return self.session.request(method, url, timeout=self.timeout, **kwargs)

    def get(self, path: str, params: dict[str, Any] | None = None) -> Any:
        resp = self.request("GET", path, params=params)
        if resp.status_code != 200:
            raise RuntimeError(f"GET {path} that bai (HTTP {resp.status_code}): {resp.text[:400]}")
        return resp.json() if resp.text else None

    def post(self, path: str, payload: Any) -> Any:
        resp = self.request("POST", path, json=payload)
        if resp.status_code not in (200, 201):
            raise RuntimeError(f"POST {path} that bai (HTTP {resp.status_code}): {resp.text[:500]}")
        return resp.json() if resp.text else None


def _entity_id(obj: dict[str, Any] | None) -> str | None:
    if not isinstance(obj, dict):
        return None
    eid = obj.get("id")
    if isinstance(eid, dict):
        return eid.get("id")
    if isinstance(eid, str):
        return eid
    return None


def _mask_secret(val: str) -> str:
    if not val:
        return "<empty>"
    if len(val) <= 6:
        return "***"
    return f"{val[:3]}***{val[-3:]}"


def _normalize_url(raw: str) -> str:
    url = raw.strip() or "https://app.coreiot.io"
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    return url.rstrip("/")


def _clean_jwt_token(raw: str) -> str:
    """Clean pasted/clipboard JWT token: remove whitespace, newlines, quotes, and 'Bearer ' prefix."""
    text = (raw or "").strip()
    if not text:
        return ""
    # Handle JSON snippet if user copied an object containing token/jwt_token
    if text.startswith("{") and text.endswith("}"):
        try:
            obj = json.loads(text)
            if isinstance(obj, dict):
                text = str(obj.get("jwt_token") or obj.get("token") or text).strip()
        except Exception:
            pass
    # Strip surrounding quotes repeatedly
    while len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        text = text[1:-1].strip()
    # Strip leading "Bearer " prefix (case-insensitive)
    text = re.sub(r"^\s*bearer\s+", "", text, flags=re.IGNORECASE).strip()
    # Strip quotes again in case of Bearer "eyJ..."
    while len(text) >= 2 and text[0] == text[-1] and text[0] in ("'", '"'):
        text = text[1:-1].strip()
    # Remove any embedded CR/LF/spaces from terminal or DevTools wrapping
    text = re.sub(r"\s+", "", text)
    return text


def _read_clipboard() -> str:
    """Read full text from Windows clipboard (avoids cmd/terminal paste truncation on long JWTs)."""
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard -Raw"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout
    except Exception:
        pass
    try:
        res = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-Clipboard"],
            capture_output=True,
            text=True,
            timeout=5,
            check=False,
        )
        if res.returncode == 0 and res.stdout.strip():
            return res.stdout
    except Exception:
        pass
    try:
        import tkinter as tk

        root = tk.Tk()
        root.withdraw()
        try:
            return str(root.clipboard_get())
        finally:
            root.destroy()
    except Exception:
        return ""


# ---------------------------------------------------------------------------
# Step 2: Read Existing State
# ---------------------------------------------------------------------------
def inspect_server_state(client: CoreIOTClient, user_info: dict[str, Any]) -> dict[str, Any]:
    profiles_page = client.get("/api/deviceProfiles", params={"pageSize": 100, "page": 0}) or {}
    profiles = profiles_page.get("data", [])

    rulechains_page = client.get("/api/ruleChains", params={"pageSize": 100, "page": 0}) or {}
    rulechains = rulechains_page.get("data", [])

    dashboards: list[dict[str, Any]] = []
    try:
        dash_page = client.get("/api/tenant/dashboards", params={"pageSize": 100, "page": 0}) or {}
        dashboards = dash_page.get("data", [])
    except RuntimeError:
        cust_id = _entity_id(user_info.get("customerId"))
        if cust_id:
            dash_page = client.get(f"/api/customer/{cust_id}/dashboards", params={"pageSize": 100, "page": 0}) or {}
            dashboards = dash_page.get("data", [])

    devices: list[dict[str, Any]] = []
    try:
        dev_page = client.get("/api/tenant/devices", params={"pageSize": 200, "page": 0}) or {}
        devices = dev_page.get("data", [])
    except RuntimeError:
        cust_id = _entity_id(user_info.get("customerId"))
        if cust_id:
            dev_page = client.get(f"/api/customer/{cust_id}/devices", params={"pageSize": 200, "page": 0}) or {}
            devices = dev_page.get("data", [])

    assignment_profile = next((p for p in profiles if p.get("name") == ASSIGNMENT_PROFILE_NAME), None)
    puzzlenet_profile = next((p for p in profiles if p.get("name") == FALLBACK_PROFILE_NAME), None)

    root_rc = next((r for r in rulechains if r.get("root") is True), None)
    if root_rc is None:
        root_rc = next((r for r in rulechains if r.get("name") == "Root Rule Chain"), None)
    existing_pn_rc = next((r for r in rulechains if r.get("name") == TARGET_RULECHAIN_NAME), None)

    existing_gw_device = next((d for d in devices if d.get("name") == TARGET_DEVICE_NAME), None)
    mistaken_device = next((d for d in devices if d.get("name") == MISTAKEN_DEVICE_NAME), None)

    # Check dashboards for IoT Assignment Alias sample & existing PuzzleNet-Dashboard-T11
    sample_dashboard_full = None
    existing_t11_dashboard_full = None
    for d in dashboards:
        did = _entity_id(d)
        if not did:
            continue
        title = d.get("title") or d.get("name") or ""
        try:
            full_d = client.get(f"/api/dashboard/{did}")
        except RuntimeError:
            continue
        if title == TARGET_DASHBOARD_NAME:
            existing_t11_dashboard_full = full_d
        aliases = (full_d.get("configuration") or {}).get("entityAliases") or {}
        if sample_dashboard_full is None and title != TARGET_DASHBOARD_NAME:
            for alias_obj in aliases.values():
                if isinstance(alias_obj, dict) and alias_obj.get("alias") == SAMPLE_ALIAS_NAME:
                    sample_dashboard_full = full_d
                    break

    # Count other devices on Assignment - IoT project - DeviceProfile
    other_devices_on_assignment: list[dict[str, Any]] = []
    if assignment_profile:
        ap_id = _entity_id(assignment_profile)
        for dev in devices:
            dev_pid = _entity_id(dev.get("deviceProfileId"))
            if dev_pid == ap_id and dev.get("name") not in {TARGET_DEVICE_NAME, MISTAKEN_DEVICE_NAME}:
                other_devices_on_assignment.append(dev)

    return {
        "profiles": profiles,
        "rulechains": rulechains,
        "dashboards": dashboards,
        "devices": devices,
        "assignment_profile": assignment_profile,
        "puzzlenet_profile": puzzlenet_profile,
        "other_devices_on_assignment": other_devices_on_assignment,
        "root_rulechain": root_rc,
        "existing_puzzlenet_rulechain": existing_pn_rc,
        "existing_gw_device": existing_gw_device,
        "mistaken_device": mistaken_device,
        "sample_dashboard": sample_dashboard_full,
        "existing_t11_dashboard": existing_t11_dashboard_full,
    }


# ---------------------------------------------------------------------------
# Step 3: RuleChain T12 (Clone Root Rule Chain -> PuzzleNet-RuleChain)
# ---------------------------------------------------------------------------
def _fetch_component_defaults(client: CoreIOTClient) -> dict[str, dict[str, Any]]:
    """Query server's own RuleNode descriptors to match exact configurationVersion & keys."""
    defaults: dict[str, dict[str, Any]] = {}
    try:
        comps = client.get("/api/components", params={"componentTypes": "FILTER,ACTION"}) or []
        for comp in comps:
            clazz = comp.get("clazz")
            if not clazz:
                continue
            cfg_desc = comp.get("configurationDescriptor") or {}
            node_def = cfg_desc.get("nodeDefinition") or {}
            defaults[clazz] = {
                "configurationVersion": comp.get("configurationVersion", 0),
                "defaultConfiguration": copy.deepcopy(node_def.get("defaultConfiguration") or {}),
            }
    except RuntimeError:
        pass
    return defaults


def _detect_script_lang(root_nodes: list[dict[str, Any]]) -> str:
    for node in root_nodes:
        cfg = node.get("configuration") or {}
        if cfg.get("scriptLang") in ("TBEL", "JS"):
            return str(cfg["scriptLang"])
    return "TBEL"


def _detect_debug_style(root_nodes: list[dict[str, Any]]) -> bool:
    """Return True if server uses TB 3.8+/4.x `debugSettings` field on rule nodes."""
    return any("debugSettings" in n for n in root_nodes)


def _make_rule_node(
    name: str,
    node_type: str,
    config: dict[str, Any],
    layout_x: int,
    layout_y: int,
    comp_defaults: dict[str, dict[str, Any]],
    use_debug_settings: bool,
    fallback_version: int = 0,
) -> dict[str, Any]:
    meta = comp_defaults.get(node_type) or {}
    merged_cfg = copy.deepcopy(meta.get("defaultConfiguration") or {})
    merged_cfg.update(config)
    node: dict[str, Any] = {
        "type": node_type,
        "name": name,
        "debugMode": True,
        "singletonMode": False,
        "configurationVersion": meta.get("configurationVersion", fallback_version),
        "configuration": merged_cfg,
        "additionalInfo": {
            "description": f"PuzzleNet T12 auto-provisioned node ({name})",
            "layoutX": int(layout_x),
            "layoutY": int(layout_y),
        },
    }
    if use_debug_settings:
        node["debugSettings"] = {"allEnabled": True, "failuresEnabled": True}
    return node


def provision_rulechain(client: CoreIOTClient, state: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    root_rc = state["root_rulechain"]
    if not root_rc:
        raise RuntimeError("Khong tim thay Root Rule Chain tren server CoreIOT.")
    root_id = _entity_id(root_rc)
    assert root_id is not None

    root_meta = client.get(f"/api/ruleChain/{root_id}/metadata")
    orig_nodes = copy.deepcopy(root_meta.get("nodes") or [])
    orig_conns = copy.deepcopy(root_meta.get("connections") or [])

    # Clean cloned nodes so ThingsBoard assigns fresh node IDs inside PuzzleNet-RuleChain
    cloned_nodes: list[dict[str, Any]] = []
    for n in orig_nodes:
        clean_n = copy.deepcopy(n)
        clean_n.pop("id", None)
        clean_n.pop("ruleChainId", None)
        clean_n.pop("createdTime", None)
        cloned_nodes.append(clean_n)

    # Locate Save Timeseries node
    save_ts_idx = None
    for idx, n in enumerate(cloned_nodes):
        if n.get("type") == "org.thingsboard.rule.engine.telemetry.TbMsgTimeseriesNode":
            save_ts_idx = idx
            break
    if save_ts_idx is None:
        for idx, n in enumerate(cloned_nodes):
            if "save timeseries" in str(n.get("name", "")).lower():
                save_ts_idx = idx
                break
    if save_ts_idx is None:
        raise RuntimeError("Khong tim thay node 'Save Timeseries' trong Root Rule Chain.")

    save_node = cloned_nodes[save_ts_idx]
    save_info = save_node.get("additionalInfo") or {}
    base_x = int(save_info.get("layoutX", 820))
    base_y = int(save_info.get("layoutY", 150))

    comp_defaults = _fetch_component_defaults(client)
    script_lang = _detect_script_lang(cloned_nodes)
    use_debug_settings = _detect_debug_style(cloned_nodes)

    wrong_script = "return msg.wrong_attempts != null && msg.wrong_attempts >= 3;"
    timeout_script = "return msg.event_type != null && msg.event_type == 'TIMEOUT';"
    node_a_switch_script = (
        "if (msg.node_a_online != null && msg.node_a_online == false) {\n"
        "    return ['OFFLINE'];\n"
        "}\n"
        "if (msg.node_a_online != null && msg.node_a_online == true) {\n"
        "    return ['ONLINE'];\n"
        "}\n"
        "return [];"
    )
    alarm_details_script = (
        "var details = {};\n"
        "if (msg.session_id != null) { details.session_id = msg.session_id; }\n"
        "if (msg.state != null) { details.state = msg.state; }\n"
        "if (msg.wrong_attempts != null) { details.wrong_attempts = msg.wrong_attempts; }\n"
        "if (msg.event_type != null) { details.event_type = msg.event_type; }\n"
        "if (msg.node_a_online != null) { details.node_a_online = msg.node_a_online; }\n"
        "return details;"
    )

    filter_cls = "org.thingsboard.rule.engine.filter.TbJsFilterNode"
    switch_cls = "org.thingsboard.rule.engine.filter.TbJsSwitchNode"
    create_alarm_cls = "org.thingsboard.rule.engine.action.TbCreateAlarmNode"
    clear_alarm_cls = "org.thingsboard.rule.engine.action.TbClearAlarmNode"

    def alarm_create_cfg(alarm_type: str, severity: str) -> dict[str, Any]:
        return {
            "scriptLang": script_lang,
            "alarmDetailsBuildJs": alarm_details_script,
            "alarmDetailsBuildTbel": alarm_details_script,
            "alarmType": alarm_type,
            "severity": severity,
            "propagate": False,
            "propagateToOwner": False,
            "propagateToTenant": False,
            "useMessageAlarmData": False,
            "overwriteAlarmDetails": True,
            "dynamicSeverity": False,
        }

    def alarm_clear_cfg(alarm_type: str) -> dict[str, Any]:
        return {
            "scriptLang": script_lang,
            "alarmDetailsBuildJs": alarm_details_script,
            "alarmDetailsBuildTbel": alarm_details_script,
            "alarmType": alarm_type,
        }

    col1_x = base_x + 320
    col2_x = base_x + 650

    idx_filter_wrong = len(cloned_nodes)
    cloned_nodes.append(
        _make_rule_node(
            name="Check Wrong Limit (>=3)",
            node_type=filter_cls,
            config={"scriptLang": script_lang, "tbelScript": wrong_script, "jsScript": wrong_script},
            layout_x=col1_x,
            layout_y=base_y - 110,
            comp_defaults=comp_defaults,
            use_debug_settings=use_debug_settings,
        )
    )

    idx_create_wrong = len(cloned_nodes)
    cloned_nodes.append(
        _make_rule_node(
            name="Alarm: WRONG_LIMIT_EXCEEDED",
            node_type=create_alarm_cls,
            config=alarm_create_cfg("WRONG_LIMIT_EXCEEDED", "CRITICAL"),
            layout_x=col2_x,
            layout_y=base_y - 110,
            comp_defaults=comp_defaults,
            use_debug_settings=use_debug_settings,
        )
    )

    idx_filter_timeout = len(cloned_nodes)
    cloned_nodes.append(
        _make_rule_node(
            name="Check Session Timeout",
            node_type=filter_cls,
            config={"scriptLang": script_lang, "tbelScript": timeout_script, "jsScript": timeout_script},
            layout_x=col1_x,
            layout_y=base_y + 20,
            comp_defaults=comp_defaults,
            use_debug_settings=use_debug_settings,
        )
    )

    idx_create_timeout = len(cloned_nodes)
    cloned_nodes.append(
        _make_rule_node(
            name="Alarm: SESSION_TIMEOUT",
            node_type=create_alarm_cls,
            config=alarm_create_cfg("SESSION_TIMEOUT", "MAJOR"),
            layout_x=col2_x,
            layout_y=base_y + 20,
            comp_defaults=comp_defaults,
            use_debug_settings=use_debug_settings,
        )
    )

    idx_switch_node_a = len(cloned_nodes)
    cloned_nodes.append(
        _make_rule_node(
            name="Switch Node A Online",
            node_type=switch_cls,
            config={
                "scriptLang": script_lang,
                "tbelScript": node_a_switch_script,
                "jsScript": node_a_switch_script,
            },
            layout_x=col1_x,
            layout_y=base_y + 180,
            comp_defaults=comp_defaults,
            use_debug_settings=use_debug_settings,
        )
    )

    idx_create_offline = len(cloned_nodes)
    cloned_nodes.append(
        _make_rule_node(
            name="Alarm: NODE_A_OFFLINE",
            node_type=create_alarm_cls,
            config=alarm_create_cfg("NODE_A_OFFLINE", "CRITICAL"),
            layout_x=col2_x,
            layout_y=base_y + 135,
            comp_defaults=comp_defaults,
            use_debug_settings=use_debug_settings,
        )
    )

    idx_clear_offline = len(cloned_nodes)
    cloned_nodes.append(
        _make_rule_node(
            name="Clear: NODE_A_OFFLINE",
            node_type=clear_alarm_cls,
            config=alarm_clear_cfg("NODE_A_OFFLINE"),
            layout_x=col2_x,
            layout_y=base_y + 245,
            comp_defaults=comp_defaults,
            use_debug_settings=use_debug_settings,
        )
    )

    new_conns = orig_conns + [
        {"fromIndex": save_ts_idx, "toIndex": idx_filter_wrong, "type": "Success"},
        {"fromIndex": idx_filter_wrong, "toIndex": idx_create_wrong, "type": "True"},
        {"fromIndex": save_ts_idx, "toIndex": idx_filter_timeout, "type": "Success"},
        {"fromIndex": idx_filter_timeout, "toIndex": idx_create_timeout, "type": "True"},
        {"fromIndex": save_ts_idx, "toIndex": idx_switch_node_a, "type": "Success"},
        {"fromIndex": idx_switch_node_a, "toIndex": idx_create_offline, "type": "OFFLINE"},
        {"fromIndex": idx_switch_node_a, "toIndex": idx_clear_offline, "type": "ONLINE"},
    ]

    # Create or reuse PuzzleNet-RuleChain
    pn_rc = state["existing_puzzlenet_rulechain"]
    if pn_rc is None:
        pn_rc = client.post(
            "/api/ruleChain",
            {
                "name": TARGET_RULECHAIN_NAME,
                "type": "CORE",
                "root": False,
                "debugMode": False,
                "configuration": None,
                "additionalInfo": {
                    "description": "Cloned from Root Rule Chain + PuzzleNet T12 Alarm rules (ThingsBoard CE)"
                },
            },
        )
        print(f"    -> Da tao RuleChain moi: {TARGET_RULECHAIN_NAME} (id={_entity_id(pn_rc)})")
    else:
        print(f"    -> Tai su dung RuleChain hien co: {TARGET_RULECHAIN_NAME} (id={_entity_id(pn_rc)})")

    pn_rc_id = _entity_id(pn_rc)
    assert pn_rc_id is not None

    # Fetch current metadata version if updating an existing RuleChain
    existing_meta = client.get(f"/api/ruleChain/{pn_rc_id}/metadata") or {}
    meta_payload: dict[str, Any] = {
        "ruleChainId": pn_rc["id"],
        "firstNodeIndex": root_meta.get("firstNodeIndex", 0),
        "nodes": cloned_nodes,
        "connections": new_conns,
        "ruleChainConnections": copy.deepcopy(root_meta.get("ruleChainConnections")),
    }
    if existing_meta.get("version") is not None:
        meta_payload["version"] = existing_meta["version"]

    saved_meta = client.post("/api/ruleChain/metadata", meta_payload)
    saved_rc = client.get(f"/api/ruleChain/{pn_rc_id}")

    # Export official ThingsBoard JSON format
    RULECHAIN_EXPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    export_obj = {
        "ruleChain": {
            "name": saved_rc.get("name"),
            "type": saved_rc.get("type", "CORE"),
            "firstRuleNodeId": saved_rc.get("firstRuleNodeId"),
            "root": False,
            "debugMode": saved_rc.get("debugMode", False),
            "configuration": saved_rc.get("configuration"),
            "additionalInfo": saved_rc.get("additionalInfo"),
        },
        "metadata": {
            "version": saved_meta.get("version", 1),
            "firstNodeIndex": saved_meta.get("firstNodeIndex", 0),
            "nodes": saved_meta.get("nodes", []),
            "connections": saved_meta.get("connections", []),
            "ruleChainConnections": saved_meta.get("ruleChainConnections"),
        },
    }
    RULECHAIN_EXPORT_PATH.write_text(json.dumps(export_obj, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"    -> Da export JSON RuleChain chuan: {RULECHAIN_EXPORT_PATH}")
    return saved_rc, saved_meta


# ---------------------------------------------------------------------------
# Step 4: Device Profile, Device (`PuzzleNet-Gateway-01`), & `.env` update
# ---------------------------------------------------------------------------
def provision_profile_and_device(
    client: CoreIOTClient,
    state: dict[str, Any],
    rulechain: dict[str, Any],
    base_url: str,
) -> tuple[dict[str, Any], dict[str, Any], str]:
    rc_id_obj = rulechain["id"]
    assignment_profile = state["assignment_profile"]
    other_devs = state["other_devices_on_assignment"]
    puzzlenet_profile = state["puzzlenet_profile"]

    target_profile: dict[str, Any] | None = None

    # Safe policy: only attach RuleChain to Assignment - IoT project - DeviceProfile if NO other devices
    # use it AND it does not already carry a different custom (non-root) RuleChain.
    root_rc_id = _entity_id(state.get("root_rulechain"))
    current_ap_rc_id = _entity_id(assignment_profile.get("defaultRuleChainId")) if assignment_profile else None
    ap_has_custom_rc = (
        current_ap_rc_id is not None
        and current_ap_rc_id not in {root_rc_id, _entity_id(rulechain)}
    )

    if assignment_profile is not None and len(other_devs) == 0 and not ap_has_custom_rc:
        print(
            f"    -> Xac minh: '{ASSIGNMENT_PROFILE_NAME}' khong co thiet bi khac dung chung "
            "(0 thiet bi khac, khong ghi de RuleChain tuy chinh)."
        )
        updated_profile = copy.deepcopy(assignment_profile)
        updated_profile["defaultRuleChainId"] = rc_id_obj
        try:
            target_profile = client.post("/api/deviceProfile", updated_profile)
            print(f"    -> Da gan {TARGET_RULECHAIN_NAME} vao '{ASSIGNMENT_PROFILE_NAME}'.")
        except RuntimeError as exc:
            print(f"    [CANH BAO] Khong cap nhat duoc '{ASSIGNMENT_PROFILE_NAME}': {exc}")
            print(f"    -> Chuyen sang tao Device Profile rieng '{FALLBACK_PROFILE_NAME}'...")
            target_profile = None
    elif assignment_profile is not None and (len(other_devs) > 0 or ap_has_custom_rc):
        reason = (
            f"phat hien {len(other_devs)} thiet bi khac dung chung"
            if len(other_devs) > 0
            else f"profile dang gan RuleChain rieng (id={current_ap_rc_id})"
        )
        print(f"    -> BAO TOAN PROFILE CHUNG '{ASSIGNMENT_PROFILE_NAME}' ({reason}).")
        print(f"    -> Khong sua profile chung; dung Device Profile rieng '{FALLBACK_PROFILE_NAME}'.")

    if target_profile is None:
        if puzzlenet_profile is not None:
            updated_pn = copy.deepcopy(puzzlenet_profile)
            updated_pn["defaultRuleChainId"] = rc_id_obj
            target_profile = client.post("/api/deviceProfile", updated_pn)
            print(f"    -> Da cap nhat Device Profile rieng '{FALLBACK_PROFILE_NAME}' gan {TARGET_RULECHAIN_NAME}.")
        else:
            new_profile_payload = {
                "name": FALLBACK_PROFILE_NAME,
                "type": "DEFAULT",
                "transportType": "DEFAULT",
                "provisionType": "DISABLED",
                "defaultRuleChainId": rc_id_obj,
                "description": "PuzzleNet TV3 Device Profile (ThingsBoard CE, isolated RuleChain)",
                "profileData": {
                    "configuration": {"type": "DEFAULT"},
                    "transportConfiguration": {"type": "DEFAULT"},
                    "provisionConfiguration": {"type": "DISABLED"},
                    "alarms": None,
                },
            }
            target_profile = client.post("/api/deviceProfile", new_profile_payload)
            print(f"    -> Da tao Device Profile moi '{FALLBACK_PROFILE_NAME}' gan {TARGET_RULECHAIN_NAME}.")

    assert target_profile is not None
    profile_id_obj = target_profile["id"]
    profile_name = target_profile["name"]

    # Device: rename mistaken `PuzzleNet-Profile` -> `PuzzleNet-Gateway-01`, or reuse/create
    gw_dev = state["existing_gw_device"]
    mistaken_dev = state["mistaken_device"]

    if gw_dev is not None:
        dev_payload = copy.deepcopy(gw_dev)
        dev_payload["deviceProfileId"] = profile_id_obj
        dev_payload["type"] = profile_name
        saved_dev = client.post("/api/device", dev_payload)
        print(f"    -> Da cap nhat device '{TARGET_DEVICE_NAME}' -> profile '{profile_name}'.")
        if mistaken_dev is not None:
            print(
                f"    [LUU Y] Van con 1 device cu ten '{MISTAKEN_DEVICE_NAME}' tren server "
                "(khong tu y xoa de tranh mat du lieu cu)."
            )
    elif mistaken_dev is not None:
        dev_payload = copy.deepcopy(mistaken_dev)
        dev_payload["name"] = TARGET_DEVICE_NAME
        dev_payload["label"] = "PuzzleNet PC Gateway (TV3)"
        dev_payload["deviceProfileId"] = profile_id_obj
        dev_payload["type"] = profile_name
        saved_dev = client.post("/api/device", dev_payload)
        print(
            f"    -> Da doi ten device '{MISTAKEN_DEVICE_NAME}' thanh '{TARGET_DEVICE_NAME}' "
            f"va gan profile '{profile_name}'."
        )
    else:
        saved_dev = client.post(
            "/api/device",
            {
                "name": TARGET_DEVICE_NAME,
                "label": "PuzzleNet PC Gateway (TV3)",
                "type": profile_name,
                "deviceProfileId": profile_id_obj,
            },
        )
        print(f"    -> Da tao device moi '{TARGET_DEVICE_NAME}' thuoc profile '{profile_name}'.")

    dev_id = _entity_id(saved_dev)
    assert dev_id is not None
    creds = client.get(f"/api/device/{dev_id}/credentials")
    access_token = str(creds.get("credentialsId") or "").strip()
    if not access_token:
        raise RuntimeError("Khong doc duoc Access Token tu /api/device/{id}/credentials.")

    # Auto-update local .env (COREIOT_HOST + COREIOT_ACCESS_TOKEN ONLY — never email/password/JWT)
    host = urlparse(base_url).hostname or "app.coreiot.io"
    update_local_env(host=host, access_token=access_token)
    print(f"    -> Da cap nhat .env cuc bo: COREIOT_HOST={host}, COREIOT_ACCESS_TOKEN={_mask_secret(access_token)}")
    return target_profile, saved_dev, access_token


def update_local_env(host: str, access_token: str) -> None:
    if not ENV_FILE.exists():
        if ENV_EXAMPLE_FILE.exists():
            ENV_FILE.write_text(ENV_EXAMPLE_FILE.read_text(encoding="utf-8"), encoding="utf-8")
        else:
            ENV_FILE.write_text("", encoding="utf-8")

    lines = ENV_FILE.read_text(encoding="utf-8").splitlines()
    found_host = False
    found_token = False
    out_lines: list[str] = []

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("COREIOT_HOST="):
            out_lines.append(f"COREIOT_HOST={host}")
            found_host = True
        elif stripped.startswith("COREIOT_ACCESS_TOKEN="):
            out_lines.append(f"COREIOT_ACCESS_TOKEN={access_token}")
            found_token = True
        else:
            out_lines.append(line)

    if not found_host:
        out_lines.insert(0, f"COREIOT_HOST={host}")
    if not found_token:
        out_lines.insert(1 if found_host else 1, f"COREIOT_ACCESS_TOKEN={access_token}")

    ENV_FILE.write_text("\n".join(out_lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Step 5: Dashboard T11 (ThingsBoard CE, `deviceType` alias, NO Device Group)
# ---------------------------------------------------------------------------
def _discover_widget_catalog(client: CoreIOTClient) -> dict[str, dict[str, Any]]:
    """Fetch installed widgetTypesInfos from live CoreIOT CE server so FQNs match 100%."""
    catalog: dict[str, dict[str, Any]] = {}
    try:
        page = client.get("/api/widgetTypesInfos", params={"pageSize": 500, "page": 0, "tenantOnly": "false"})
        for item in (page or {}).get("data", []):
            fqn = item.get("fqn")
            if fqn:
                catalog[fqn] = item
    except RuntimeError:
        pass
    return catalog


def _get_widget_default_config(client: CoreIOTClient, widget_info: dict[str, Any] | None) -> dict[str, Any]:
    if not widget_info:
        return {}
    wid = _entity_id(widget_info)
    if not wid:
        return {}
    try:
        wt = client.get(f"/api/widgetType/{wid}") or {}
        desc = wt.get("descriptor") or {}
        raw_cfg = desc.get("defaultConfig")
        if isinstance(raw_cfg, str) and raw_cfg.strip():
            return json.loads(raw_cfg)
        if isinstance(raw_cfg, dict):
            return copy.deepcopy(raw_cfg)
    except Exception:
        pass
    return {}


def _pick_widget(catalog: dict[str, dict[str, Any]], candidates: list[str]) -> tuple[str, dict[str, Any] | None]:
    for fqn in candidates:
        if fqn in catalog:
            return fqn, catalog[fqn]
    # Suffix fallback (in case bundle prefix differs)
    for fqn in candidates:
        suffix = "." + fqn.split(".")[-1]
        for k, v in catalog.items():
            if k.endswith(suffix):
                return k, v
    return candidates[0], None


def _make_data_key(name: str, label: str, color: str, decimals: int | None = None) -> dict[str, Any]:
    dk: dict[str, Any] = {
        "name": name,
        "type": "timeseries",
        "label": label,
        "color": color,
        "settings": {},
        "_hash": abs(hash(f"{name}-{label}")) % 1000000 / 1000000.0,
    }
    if decimals is not None:
        dk["decimals"] = decimals
    return dk


def _build_rpc_button_widget(
    client: CoreIOTClient,
    catalog: dict[str, dict[str, Any]],
    alias_id: str,
    title: str,
    method: str,
    params_value: Any,
    btn_color: str,
    row: int,
    col: int,
    size_x: int,
    size_y: int,
) -> tuple[str, dict[str, Any], dict[str, Any]]:
    """Build a Two-way RPC button compatible with gateway/bridge/rpc_handler.py & CoreIOT CE."""
    fqn, info = _pick_widget(
        catalog,
        [
            "system.control_widgets.command_button",
            "system.control_widgets.rpc_button",
            "system.cards.html_card",
        ],
    )
    default_cfg = _get_widget_default_config(client, info)
    settings = copy.deepcopy(default_cfg.get("settings") or {})

    # Determine if TB 3.7+ command_button (`onClickState`) or classic rpc_button (`methodName`)
    if "command_button" in fqn or "onClickState" in settings:
        existing_on_click = copy.deepcopy(settings.get("onClickState") or {})
        existing_exec = copy.deepcopy(existing_on_click.get("executeRpc") or {})

        # Adapt executeRpc.value to the server's exact schema (ValueToData vs valueType/value)
        if isinstance(existing_exec.get("value"), dict) and "type" in existing_exec["value"]:
            rpc_value_field: Any = copy.deepcopy(existing_exec["value"])
            rpc_value_field["type"] = "CONSTANT"
            rpc_value_field["constantValue"] = params_value
            existing_exec["value"] = rpc_value_field
        else:
            is_int_params = isinstance(params_value, int) and not isinstance(params_value, bool)
            existing_exec["valueType"] = "INTEGER" if is_int_params else "JSON"
            existing_exec["value"] = params_value if (is_int_params or isinstance(params_value, dict)) else {}

        existing_exec["method"] = method
        existing_exec["requestTimeout"] = 5000
        existing_exec.setdefault("requestPersistent", False)
        existing_exec.setdefault("persistentPollingInterval", 1000)
        existing_exec["oneWay"] = False

        existing_on_click["action"] = "executeRpc"
        existing_on_click["executeRpc"] = existing_exec

        settings["appearance"] = settings.get("appearance") or {}
        if isinstance(settings["appearance"], dict):
            settings["appearance"]["type"] = settings["appearance"].get("type", "raised")
            settings["appearance"]["label"] = title
            settings["appearance"]["showLabel"] = True
            settings["appearance"]["mainColor"] = btn_color
            settings["appearance"]["backgroundColor"] = btn_color
        settings["label"] = title
        settings["onClickState"] = existing_on_click

        config: dict[str, Any] = copy.deepcopy(default_cfg)
        config.update(
            {
                "title": title,
                "showTitle": False,
                "dropShadow": True,
                "enableFullscreen": False,
                "targetDevice": {
                    "type": "entity",
                    "entityAliasId": alias_id,
                },
                "targetDeviceAliasIds": [alias_id],
                "datasources": [],
                "settings": settings,
            }
        )
    else:
        # Classic ThingsBoard RPC Button fallback
        settings.update(
            {
                "buttonText": title,
                "methodName": method,
                "params": json.dumps(params_value) if isinstance(params_value, dict) else params_value,
                "oneWayElseTwoWay": False,
                "requestTimeout": 5000,
                "showError": True,
                "retrieveError": True,
                "buttonColor": btn_color,
            }
        )
        config = {
            "title": title,
            "showTitle": False,
            "dropShadow": True,
            "enableFullscreen": False,
            "targetDevice": {
                "type": "entity",
                "entityAliasId": alias_id,
            },
            "targetDeviceAliasIds": [alias_id],
            "datasources": [],
            "settings": settings,
        }

    wid = str(uuid.uuid4())
    widget_def = {
        "id": wid,
        "typeFullFqn": fqn,
        "type": "rpc",
        "sizeX": size_x,
        "sizeY": size_y,
        "row": row,
        "col": col,
        "config": config,
    }
    layout_entry = {"sizeX": size_x, "sizeY": size_y, "row": row, "col": col}
    return wid, widget_def, layout_entry


def provision_dashboard(
    client: CoreIOTClient,
    state: dict[str, Any],
    profile: dict[str, Any],
) -> dict[str, Any]:
    profile_name = profile["name"]
    catalog = _discover_widget_catalog(client)
    sample_dash = state["sample_dashboard"]

    # Inherit alias style from sample dashboard if present, always using deviceType (NO Device Group!)
    alias_id = str(uuid.uuid4())
    alias_filter: dict[str, Any] = {
        "type": "deviceType",
        "resolveMultiple": False,
        "deviceType": profile_name,
        "deviceTypes": [profile_name],
        "deviceNameFilter": TARGET_DEVICE_NAME,
    }

    if sample_dash:
        sample_aliases = (sample_dash.get("configuration") or {}).get("entityAliases") or {}
        for aid, aobj in sample_aliases.items():
            if isinstance(aobj, dict) and aobj.get("alias") == SAMPLE_ALIAS_NAME:
                # Mirror exact filter structure (deviceType vs deviceTypes) from server's sample dashboard
                sample_filter = copy.deepcopy(aobj.get("filter") or {})
                if sample_filter.get("type") == "deviceType":
                    sample_filter["resolveMultiple"] = False
                    sample_filter["deviceNameFilter"] = TARGET_DEVICE_NAME
                    if "deviceType" in sample_filter:
                        sample_filter["deviceType"] = profile_name
                    if "deviceTypes" in sample_filter:
                        sample_filter["deviceTypes"] = [profile_name]
                    alias_filter = sample_filter
                alias_id = aid
                print(
                    f"    -> Ke thua cau truc Entity Alias '{SAMPLE_ALIAS_NAME}' (deviceType='{profile_name}') "
                    f"tu Dashboard mau '{sample_dash.get('title')}'."
                )
                break

    entity_aliases = {
        alias_id: {
            "id": alias_id,
            "alias": SAMPLE_ALIAS_NAME,
            "filter": alias_filter,
        }
    }

    widgets: dict[str, Any] = {}
    layout_widgets: dict[str, Any] = {}

    def add_widget(wid: str, wdef: dict[str, Any], row: int, col: int, sx: int, sy: int) -> None:
        widgets[wid] = wdef
        layout_widgets[wid] = {"sizeX": sx, "sizeY": sy, "row": row, "col": col}

    # Pick exact widget FQNs available on this CoreIOT CE server
    table_fqn, table_info = _pick_widget(
        catalog,
        ["system.cards.entities_table", "system.cards.attributes_card", "system.cards.value_card"],
    )
    card_fqn, card_info = _pick_widget(
        catalog,
        ["system.cards.value_card", "system.cards.simple_card", "system.cards.entities_table"],
    )
    chart_fqn, chart_info = _pick_widget(
        catalog,
        ["system.charts.timeseries", "system.charts.basic_timeseries", "system.charts.flot_line"],
    )
    alarm_fqn, alarm_info = _pick_widget(
        catalog,
        ["system.alarm_widgets.alarms_table"],
    )

    table_default = _get_widget_default_config(client, table_info)
    card_default = _get_widget_default_config(client, card_info)
    chart_default = _get_widget_default_config(client, chart_info)
    alarm_default = _get_widget_default_config(client, alarm_info)

    # Row 0 (height 3): 5 Status Cards (`session_id`, `state`, `difficulty`, `node_a_online`, `node_b_online`)
    status_cards = [
        ("Session ID", "session_id", "#38bdf8", 0, 5),
        ("Game State", "state", "#a855f7", 5, 5),
        ("Difficulty (N)", "difficulty", "#f59e0b", 10, 4),
        ("Node A Online", "node_a_online", "#10b981", 14, 5),
        ("Node B Online", "node_b_online", "#10b981", 19, 5),
    ]
    for title, key, color, col, sx in status_cards:
        wid = str(uuid.uuid4())
        cfg = copy.deepcopy(card_default)
        cfg.update(
            {
                "title": title,
                "showTitle": True,
                "dropShadow": True,
                "datasources": [
                    {
                        "type": "entity",
                        "entityAliasId": alias_id,
                        "dataKeys": [_make_data_key(key, title, color)],
                    }
                ],
                "timewindow": {"realtime": {"timewindowMs": 3600000}},
            }
        )
        add_widget(
            wid,
            {
                "id": wid,
                "typeFullFqn": card_fqn,
                "type": "latest",
                "sizeX": sx,
                "sizeY": 3,
                "row": 0,
                "col": col,
                "config": cfg,
            },
            row=0,
            col=col,
            sx=sx,
            sy=3,
        )

    # Row 3 (height 4): Progress A/B & Wrong Attempts table (`step_a`, `step_b`, `wrong_a`, `wrong_b`, `wrong_attempts`)
    wid_prog = str(uuid.uuid4())
    prog_cfg = copy.deepcopy(table_default)
    prog_cfg.update(
        {
            "title": "Tien do Hop A / Hop B & So lan sai (Khong lo numbers[])",
            "showTitle": True,
            "dropShadow": True,
            "datasources": [
                {
                    "type": "entity",
                    "entityAliasId": alias_id,
                    "dataKeys": [
                        _make_data_key("session_id", "Session", "#38bdf8"),
                        _make_data_key("state", "State", "#a855f7"),
                        _make_data_key("difficulty", "N", "#f59e0b", 0),
                        _make_data_key("step_a", "Step A", "#06b6d4", 0),
                        _make_data_key("step_b", "Step B", "#10b981", 0),
                        _make_data_key("wrong_a", "Wrong A", "#f97316", 0),
                        _make_data_key("wrong_b", "Wrong B", "#f97316", 0),
                        _make_data_key("wrong_attempts", "Total Wrong", "#ef4444", 0),
                    ],
                }
            ],
        }
    )
    add_widget(
        wid_prog,
        {
            "id": wid_prog,
            "typeFullFqn": table_fqn,
            "type": "latest",
            "sizeX": 14,
            "sizeY": 4,
            "row": 3,
            "col": 0,
            "config": prog_cfg,
        },
        row=3,
        col=0,
        sx=14,
        sy=4,
    )

    # Row 3 (col 14..24, height 4): Two-way RPC Control Buttons (START, PAUSE, RESUME, RESET, SET_DIFFICULTY 3..6)
    rpc_specs = [
        ("START", "START", {}, "#059669", 3, 14, 5, 2),
        ("PAUSE", "PAUSE", {}, "#d97706", 3, 19, 5, 2),
        ("RESUME", "RESUME", {}, "#2563eb", 5, 14, 5, 2),
        ("RESET", "RESET", {}, "#dc2626", 5, 19, 5, 2),
        ("SET N=3", "SET_DIFFICULTY", {"difficulty": 3}, "#475569", 7, 14, 2, 2),
        ("SET N=4", "SET_DIFFICULTY", {"difficulty": 4}, "#475569", 7, 16, 3, 2),
        ("SET N=5", "SET_DIFFICULTY", {"difficulty": 5}, "#475569", 7, 19, 2, 2),
        ("SET N=6", "SET_DIFFICULTY", {"difficulty": 6}, "#475569", 7, 21, 3, 2),
    ]
    for title, method, params_val, color, r, c, sx, sy in rpc_specs:
        wid_rpc, wdef_rpc, _ = _build_rpc_button_widget(
            client=client,
            catalog=catalog,
            alias_id=alias_id,
            title=title,
            method=method,
            params_value=params_val,
            btn_color=color,
            row=r,
            col=c,
            size_x=sx,
            size_y=sy,
        )
        add_widget(wid_rpc, wdef_rpc, row=r, col=c, sx=sx, sy=sy)

    # Row 7 (col 0..14, height 7): Time-series Chart (`wrong_attempts`, `rpc_latency_ms`, `duration_a_s`, `duration_b_s`)
    wid_chart = str(uuid.uuid4())
    chart_cfg = copy.deepcopy(chart_default)
    chart_cfg.update(
        {
            "title": "Bieu do Telemetry (wrong_attempts, rpc_latency_ms, duration_a_s, duration_b_s)",
            "showTitle": True,
            "dropShadow": True,
            "useDashboardTimewindow": True,
            "datasources": [
                {
                    "type": "entity",
                    "entityAliasId": alias_id,
                    "dataKeys": [
                        _make_data_key("wrong_attempts", "Wrong Attempts", "#ef4444", 0),
                        _make_data_key("rpc_latency_ms", "RPC Latency (ms)", "#a855f7", 1),
                        _make_data_key("duration_a_s", "Duration A (s)", "#06b6d4", 2),
                        _make_data_key("duration_b_s", "Duration B (s)", "#10b981", 2),
                    ],
                }
            ],
        }
    )
    add_widget(
        wid_chart,
        {
            "id": wid_chart,
            "typeFullFqn": chart_fqn,
            "type": "timeseries",
            "sizeX": 14,
            "sizeY": 7,
            "row": 7,
            "col": 0,
            "config": chart_cfg,
        },
        row=7,
        col=0,
        sx=14,
        sy=7,
    )

    # Row 9 (col 14..24, height 5): Alarms Table (T12)
    wid_alarm = str(uuid.uuid4())
    alarm_cfg = copy.deepcopy(alarm_default)
    default_alarm_keys = (alarm_cfg.get("alarmSource") or {}).get("dataKeys") or [
        {"name": "createdTime", "type": "alarm", "label": "Created Time"},
        {"name": "originator", "type": "alarm", "label": "Originator"},
        {"name": "type", "type": "alarm", "label": "Type"},
        {"name": "severity", "type": "alarm", "label": "Severity"},
        {"name": "status", "type": "alarm", "label": "Status"},
    ]
    alarm_cfg.update(
        {
            "title": "Alarms Table (T12 RuleChain: WRONG_LIMIT / TIMEOUT / NODE_A_OFFLINE)",
            "showTitle": True,
            "dropShadow": True,
            "useDashboardTimewindow": True,
            "alarmSource": {
                "type": "entity",
                "entityAliasId": alias_id,
                "dataKeys": default_alarm_keys,
            },
            "alarmStatusList": ["ACTIVE", "CLEARED"],
            "alarmSeverityList": ["CRITICAL", "MAJOR", "MINOR", "WARNING"],
        }
    )
    add_widget(
        wid_alarm,
        {
            "id": wid_alarm,
            "typeFullFqn": alarm_fqn,
            "type": "alarm",
            "sizeX": 10,
            "sizeY": 5,
            "row": 9,
            "col": 14,
            "config": alarm_cfg,
        },
        row=9,
        col=14,
        sx=10,
        sy=5,
    )

    dashboard_config: dict[str, Any] = {
        "description": "PuzzleNet TV3 Dashboard T11 (ThingsBoard CE, IoT Assignment Alias, no numbers[] exposed)",
        "widgets": widgets,
        "states": {
            "default": {
                "name": TARGET_DASHBOARD_NAME,
                "root": True,
                "layouts": {
                    "main": {
                        "widgets": layout_widgets,
                        "gridSettings": {
                            "backgroundColor": "#eeeeee",
                            "columns": 24,
                            "margin": 10,
                            "backgroundSizeMode": "100%",
                        },
                    }
                },
            }
        },
        "entityAliases": entity_aliases,
        "filters": {},
        "timewindow": {
            "displayValue": "",
            "selectedTab": 0,
            "realtime": {
                "realtimeType": 0,
                "interval": 1000,
                "timewindowMs": 900000,
            },
            "aggregation": {"type": "NONE", "limit": 2500},
        },
        "settings": {
            "stateControllerId": "entity",
            "showTitle": True,
            "showDashboardsSelect": True,
            "showEntitiesSelect": True,
            "showDashboardTimewindow": True,
            "showDashboardExport": True,
            "toolbarAlwaysOpen": False,
        },
    }

    # Security sanity check: never expose numbers[]
    serialized_check = json.dumps(dashboard_config)
    if '"numbers"' in serialized_check:
        raise RuntimeError("VI PHAM BAO MAT: Dashboard JSON chua truong 'numbers'!")

    existing_dash = state["existing_t11_dashboard"]
    if existing_dash is not None:
        dash_payload = copy.deepcopy(existing_dash)
        dash_payload["title"] = TARGET_DASHBOARD_NAME
        dash_payload["configuration"] = dashboard_config
        saved_dash = client.post("/api/dashboard", dash_payload)
        print(f"    -> Da cap nhat Dashboard '{TARGET_DASHBOARD_NAME}' (id={_entity_id(saved_dash)}).")
    else:
        saved_dash = client.post(
            "/api/dashboard",
            {
                "title": TARGET_DASHBOARD_NAME,
                "configuration": dashboard_config,
            },
        )
        print(f"    -> Da tao Dashboard moi '{TARGET_DASHBOARD_NAME}' (id={_entity_id(saved_dash)}).")

    # Export clean ThingsBoard JSON
    DASHBOARD_EXPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    export_dash = {
        "title": saved_dash.get("title", TARGET_DASHBOARD_NAME),
        "image": saved_dash.get("image"),
        "mobileHide": saved_dash.get("mobileHide", False),
        "mobileOrder": saved_dash.get("mobileOrder"),
        "configuration": saved_dash.get("configuration", dashboard_config),
        "name": saved_dash.get("name", TARGET_DASHBOARD_NAME),
    }
    DASHBOARD_EXPORT_PATH.write_text(json.dumps(export_dash, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"    -> Da export JSON Dashboard T11: {DASHBOARD_EXPORT_PATH}")
    return saved_dash


# ---------------------------------------------------------------------------
# Step 6: Notification T13 (Template + Rule, graceful non-fatal fallback)
# ---------------------------------------------------------------------------
def _print_manual_notification_fallback() -> None:
    print("    --- Huong dan bam tay nhanh 4 buoc cho Notification (T13) ---")
    print("    1. Vao Notification center -> Rules -> bam '+ Add notification rule'.")
    print("    2. Trigger: Alarm | Alarm types: WRONG_LIMIT_EXCEEDED, SESSION_TIMEOUT, NODE_A_OFFLINE | Notify on: Created.")
    print("    3. Recipients: chon 'Tenant administrators' (hoac 'All users'); Delivery: bat WEB (va EMAIL neu co).")
    print("    4. Subject: '[PuzzleNet] Canh bao ${alarmType} (${alarmSeverity})' -> bam Save.")


def provision_notification(client: CoreIOTClient) -> bool:
    try:
        targets_page = client.get("/api/notification/targets", params={"pageSize": 50, "page": 0}) or {}
        targets = targets_page.get("data", [])

        # Prefer Tenant administrators or All users target (never Entity Group)
        selected_target = None
        for t in targets:
            name_l = str(t.get("name", "")).lower()
            if "tenant" in name_l or "admin" in name_l or "all users" in name_l:
                selected_target = t
                break
        if selected_target is None and targets:
            selected_target = targets[0]

        if selected_target is None:
            selected_target = client.post(
                "/api/notification/target",
                {
                    "name": "PuzzleNet Tenant Admins",
                    "configuration": {
                        "type": "PLATFORM_USERS",
                        "usersFilter": {"type": "TENANT_ADMINISTRATORS"},
                        "description": "PuzzleNet T13 alarm notification recipients",
                    },
                },
            )
            print(f"    -> Da tao Notification Target: {selected_target.get('name')}")
        else:
            print(f"    -> Su dung Notification Target san co: {selected_target.get('name')}")

        target_id = _entity_id(selected_target)
        assert target_id is not None

        # Check existing templates to avoid duplicates
        templates_page = client.get(
            "/api/notification/templates",
            params={"pageSize": 100, "page": 0},
        ) or {}
        existing_tpl = next(
            (t for t in templates_page.get("data", []) if t.get("name") == "PuzzleNet-Alarm-Template"),
            None,
        )

        web_tpl = {
            "enabled": True,
            "method": "WEB",
            "subject": "[PuzzleNet] Canh bao ${alarmType} (${alarmSeverity})",
            "body": "[PuzzleNet] Thiet bi ${alarmOriginatorName} phat sinh ${alarmType} (${alarmSeverity}).",
            "additionalConfig": {
                "icon": {"enabled": True, "icon": "warning", "color": "#ef4444"},
                "actionButtonConfig": {"enabled": False},
            },
        }
        email_tpl = {
            "enabled": True,
            "method": "EMAIL",
            "subject": "[PuzzleNet] Canh bao ${alarmType} (${alarmSeverity})",
            "body": "[PuzzleNet] Thiet bi ${alarmOriginatorName} phat sinh ${alarmType} (${alarmSeverity}).",
        }

        def save_template(include_email: bool) -> dict[str, Any]:
            methods: dict[str, Any] = {"WEB": web_tpl}
            if include_email:
                methods["EMAIL"] = email_tpl
            tpl_payload: dict[str, Any] = {
                "name": "PuzzleNet-Alarm-Template",
                "notificationType": "ALARM",
                "configuration": {"deliveryMethodsTemplates": methods},
            }
            if existing_tpl is not None:
                tpl_payload["id"] = existing_tpl["id"]
                if existing_tpl.get("tenantId"):
                    tpl_payload["tenantId"] = existing_tpl["tenantId"]
            return client.post("/api/notification/template", tpl_payload)

        try:
            saved_tpl = save_template(include_email=True)
            enabled_channels = "WEB + EMAIL"
        except RuntimeError:
            saved_tpl = save_template(include_email=False)
            enabled_channels = "WEB"

        print(f"    -> Da luu Notification Template 'PuzzleNet-Alarm-Template' ({enabled_channels}).")

        # Check existing rules to stay idempotent
        rules_page = client.get("/api/notification/rules", params={"pageSize": 50, "page": 0}) or {}
        existing_rule = next(
            (r for r in rules_page.get("data", []) if r.get("name") == "PuzzleNet-Alarm-Rule"),
            None,
        )

        rule_payload: dict[str, Any] = {
            "name": "PuzzleNet-Alarm-Rule",
            "enabled": True,
            "templateId": saved_tpl["id"],
            "triggerType": "ALARM",
            "triggerConfig": {
                "triggerType": "ALARM",
                "alarmTypes": ALARM_TYPES,
                "alarmSeverities": ["CRITICAL", "MAJOR"],
                "notifyOn": ["CREATED"],
            },
            "recipientsConfig": {
                "triggerType": "ALARM",
                "escalationTable": {"0": [target_id]},
            },
            "additionalConfig": {"description": "PuzzleNet T13 auto-provisioned alarm notification rule"},
        }
        if existing_rule is not None:
            rule_payload["id"] = existing_rule["id"]
            if existing_rule.get("tenantId"):
                rule_payload["tenantId"] = existing_rule["tenantId"]

        saved_rule = client.post("/api/notification/rule", rule_payload)
        print(f"    -> Da luu Notification Rule '{saved_rule.get('name')}' (id={_entity_id(saved_rule)}).")
        return True
    except Exception as exc:
        print(f"    [CANH BAO - KHONG DUNG SCRIPT] API Notification T13 bao loi: {exc}")
        _print_manual_notification_fallback()
        return False


# ---------------------------------------------------------------------------
# Step 7: Live MQTT Telemetry Smoke Check
# ---------------------------------------------------------------------------
def send_test_telemetry_mqtt(host: str, port: int, access_token: str) -> bool:
    payload = {
        "session_id": "S000-PROVISION",
        "state": "IDLE",
        "difficulty": 3,
        "step_a": 0,
        "step_b": 0,
        "wrong_a": 0,
        "wrong_b": 0,
        "wrong_attempts": 0,
        "node_a_online": True,
        "node_b_online": True,
        "event_type": "PROVISION_TEST",
        "rpc_latency_ms": 0,
        "duration_a_s": 0,
        "duration_b_s": 0,
    }
    try:
        mclient = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)
        mclient.username_pw_set(access_token)
        mclient.connect(host, port, keepalive=30)
        mclient.loop_start()
        try:
            info = mclient.publish("v1/devices/me/telemetry", json.dumps(payload), qos=1)
            info.wait_for_publish(timeout=8.0)
        finally:
            mclient.loop_stop()
            mclient.disconnect()
        print(f"    -> Gui telemetry MQTT (QoS 1) thanh cong toi {host}:{port}!")
        return True
    except Exception as exc:
        print(f"    [CANH BAO] Khong gui duoc MQTT qua cong {port} ({exc}). Kiem tra firewall/mang.")
        return False


def main() -> int:
    print("=" * 72)
    print("  PUZZLENET TV3 — TU DONG CAU HINH COREIOT (THINGSBOARD CE)")
    print("  Bao mat: Email/Mat khau/JWT chi dung trong RAM, KHONG luu ra file.")
    print("=" * 72)

    raw_url = input("CoreIOT URL [https://app.coreiot.io]: ")
    base_url = _normalize_url(raw_url)

    print("\nChon phuong thuc dang nhap:")
    print("  [1] Dung jwt_token tu trinh duyet (Mac dinh — danh cho dang nhap Google)")
    print("  [2] Email va Mat khau (POST /api/auth/login)")
    auth_choice = (input("Lua chon [1]: ").strip() or "1")

    client = CoreIOTClient(base_url)

    if auth_choice == "2":
        email = input("Email dang nhap CoreIOT: ").strip()
        if not email:
            print("[LOI] Email khong duoc de trong.")
            return 1
        password = getpass.getpass("Mat khau CoreIOT (an khi nhap): ")
        if not password:
            print("[LOI] Mat khau khong duoc de trong.")
            return 1

        print("\n[1/7] Dang nhap CoreIOT qua POST /api/auth/login ...")
        try:
            user_info = client.login(email, password)
        except Exception as exc:
            print(f"[LOI] {exc}")
            return 1
        finally:
            password = ""
    else:
        print("\nMeo lay jwt_token tren trinh duyet da dang nhap CoreIOT:")
        print("  Nhan F12 -> tab Application -> Local Storage -> app.coreiot.io -> copy gia tri 'jwt_token'.")
        raw_jwt = input("Dan jwt_token (hoac copy san vao Clipboard roi nhan Enter): ")
        if not raw_jwt.strip():
            raw_jwt = _read_clipboard()
            if not raw_jwt.strip():
                print("[LOI] Clipboard dang trong. Hay copy 'jwt_token' truoc roi thu lai.")
                return 1
            print(f"    -> Da doc {len(raw_jwt.strip())} ky tu tu Clipboard.")

        print("\n[1/7] Xac thuc jwt_token qua GET /api/auth/user ...")
        try:
            user_info = client.login_with_jwt(raw_jwt)
        except Exception as exc:
            print(f"[LOI] {exc}")
            print("    -> Hay kiem tra da copy dung 'jwt_token' (khong phai refreshToken) va token chua het han.")
            return 1
        finally:
            raw_jwt = ""

    print(f"    -> Dang nhap OK: {user_info.get('email')} (authority={user_info.get('authority')})")

    print("\n[2/7] Doc hien trang Device Profiles, RuleChains, Dashboards, Devices ...")
    state = inspect_server_state(client, user_info)
    print(
        f"    -> Tim thay: {len(state['profiles'])} DeviceProfiles, {len(state['rulechains'])} RuleChains, "
        f"{len(state['dashboards'])} Dashboards, {len(state['devices'])} Devices."
    )
    print(f"    -> Profile '{ASSIGNMENT_PROFILE_NAME}': {'CO' if state['assignment_profile'] else 'KHONG'}")
    print(f"    -> Dashboard mau co '{SAMPLE_ALIAS_NAME}': {'CO (' + str(state['sample_dashboard'].get('title')) + ')' if state['sample_dashboard'] else 'KHONG'}")
    print(f"    -> Device '{TARGET_DEVICE_NAME}': {'CO' if state['existing_gw_device'] else 'CHUA CO'}")
    if state["mistaken_device"]:
        print(f"    -> Phat hien device nham ten '{MISTAKEN_DEVICE_NAME}' -> se doi ten thanh '{TARGET_DEVICE_NAME}'.")

    print("\n[3/7] Clone Root Rule Chain -> PuzzleNet-RuleChain (T12) + Export JSON ...")
    saved_rc, _ = provision_rulechain(client, state)

    print("\n[4/7] Cau hinh Device Profile, Device PuzzleNet-Gateway-01 & cap nhat .env ...")
    target_profile, saved_dev, access_token = provision_profile_and_device(client, state, saved_rc, base_url)

    print("\n[5/7] Tao Dashboard PuzzleNet-Dashboard-T11 (T11) + Export JSON ...")
    saved_dash = provision_dashboard(client, state, target_profile)

    print("\n[6/7] Cau hinh Notification Template & Rule (T13) ...")
    notif_ok = provision_notification(client)

    print("\n[7/7] Kiem tra gui 1 ban tin telemetry MQTT that toi PuzzleNet-Gateway-01 ...")
    mqtt_host = urlparse(base_url).hostname or "app.coreiot.io"
    mqtt_ok = send_test_telemetry_mqtt(mqtt_host, 1883, access_token)

    dash_id = _entity_id(saved_dash)
    rc_id = _entity_id(saved_rc)
    dev_id = _entity_id(saved_dev)

    print("\n" + "=" * 72)
    print("  HOAN TAT PROVISIONING COREIOT (TV3 - T11 / T12 / T13)")
    print("=" * 72)
    print(f"  Device           : {saved_dev.get('name')} (id={dev_id})")
    print(f"  Device Profile   : {target_profile.get('name')}")
    print(f"  RuleChain (T12)  : {base_url}/ruleChains/{rc_id}")
    print(f"  Dashboard (T11)  : {base_url}/dashboards/{dash_id}")
    print(f"  Export RuleChain : {RULECHAIN_EXPORT_PATH}")
    print(f"  Export Dashboard : {DASHBOARD_EXPORT_PATH}")
    print(f"  Notification T13 : {'OK (da tao qua API)' if notif_ok else 'Can thao tac tay 4 buoc o tren'}")
    print(f"  MQTT Test (1883) : {'OK' if mqtt_ok else 'Can kiem tra cong 1883 / mang'}")
    print("  Buoc tiep theo   : Chay start.bat va mo http://localhost:8080/ de demo!")
    print("=" * 72)
    return 0


if __name__ == "__main__":
    sys.exit(main())
