"""Repair PuzzleNet - Giám sát trò chơi on Core IoT v4.3.1.9 (ThingsBoard 4.3 CE).

Strictly uses ONLY real widgets returned by the live server (zero guessed/fallback FQNs):
1. Reads working reference dashboard `LAB1_2310297_1` and prints its sample widget schema.
2. Fetches live widget catalog from `/api/widgetTypesInfos` (fallback `/api/widgetTypesDetails`).
3. Fetches each selected widget's full `GET /api/widgetType/{id.id}` and parses `descriptor.defaultConfig`.
4. Computes exact ThingsBoard 4.3 `typeFullFqn` (`system.<fqn>` / `tenant.<fqn>`), removing legacy
   `bundleAlias`, `typeAlias`, `isSystemType` fields to prevent conflicts.
5. Prints `widget_title -> typeFullFqn (type)` table, updates `PuzzleNet - Giám sát trò chơi` in-place,
   and overwrites `coreiot/dashboard/puzzlenet_t11_dashboard.json`.

Strictly untouched: Device, Device Profile, RuleChain, Notification, gateway/, tests/.
"""

from __future__ import annotations

import copy
import getpass
import json
import sys
import uuid
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from coreiot.setup.provision_coreiot import (  # noqa: E402
    CoreIOTClient,
    _entity_id,
    _normalize_url,
    _read_clipboard,
)

DASHBOARD_EXPORT_PATH = REPO_ROOT / "coreiot" / "dashboard" / "puzzlenet_t11_dashboard.json"
REF_DASHBOARD_TITLE = "LAB1_2310297_1"
TARGET_DASHBOARD_TITLE = "PuzzleNet - Giám sát trò chơi"
TARGET_ALIAS_NAME = "PuzzleNet-Main-Gateway"
DEFAULT_PROFILE_NAME = "PuzzleNet-Profile"
TARGET_DEVICE_NAME = "PuzzleNet-Gateway-01"
SYSTEM_TENANT_ID = "13814000-1dd2-11b2-8080-808080808080"


# ---------------------------------------------------------------------------
# Step 1: Fetch Dashboards & Print Working Reference Widget Convention
# ---------------------------------------------------------------------------
def fetch_dashboards(client: CoreIOTClient, user_info: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    dashboards: list[dict[str, Any]] = []
    try:
        page = 0
        while True:
            res = client.get("/api/tenant/dashboards", params={"pageSize": 50, "page": page}) or {}
            dashboards.extend(res.get("data") or [])
            if not res.get("hasNext"):
                break
            page += 1
    except RuntimeError:
        cust_id = _entity_id(user_info.get("customerId"))
        if not cust_id:
            raise
        res = client.get(f"/api/customer/{cust_id}/dashboards", params={"pageSize": 50, "page": 0}) or {}
        dashboards = res.get("data") or []

    print(f"    -> Tim thay {len(dashboards)} dashboard tren tai khoan:")
    for d in dashboards:
        print(f"       - {d.get('title') or d.get('name')} (id={_entity_id(d)})")

    ref_summary = next(
        (d for d in dashboards if (d.get("title") or d.get("name")) == REF_DASHBOARD_TITLE),
        None,
    )
    if ref_summary is None:
        ref_summary = next(
            (d for d in dashboards if REF_DASHBOARD_TITLE.lower() in str(d.get("title") or "").lower()),
            None,
        )
    if ref_summary is None:
        ref_summary = next(
            (d for d in dashboards if (d.get("title") or d.get("name")) != TARGET_DASHBOARD_TITLE),
            None,
        )
    if ref_summary is None:
        raise RuntimeError(f"Khong tim thay dashboard mau '{REF_DASHBOARD_TITLE}' de doi chieu schema.")

    t11_summary = next(
        (d for d in dashboards if (d.get("title") or d.get("name")) == TARGET_DASHBOARD_TITLE),
        None,
    )
    if t11_summary is None:
        raise RuntimeError(f"Khong tim thay dashboard '{TARGET_DASHBOARD_TITLE}' de cap nhat.")

    ref_full = client.get(f"/api/dashboard/{_entity_id(ref_summary)}")
    t11_full = client.get(f"/api/dashboard/{_entity_id(t11_summary)}")

    # Print working reference widget convention (typeFullFqn, type, top-level keys)
    ref_cfg = ref_full.get("configuration") or {}
    ref_widgets = ref_cfg.get("widgets") or {}
    print(f"    -> Quy uoc widget mau tu '{ref_full.get('title')}' (tong {len(ref_widgets)} widget):")
    for idx, (wid, w) in enumerate(ref_widgets.items()):
        if not isinstance(w, dict):
            continue
        if idx < 3:
            print(
                f"       * sample[{idx + 1}] id={wid[:8]}.. | typeFullFqn={w.get('typeFullFqn')} "
                f"| type={w.get('type')} | top_keys={sorted(list(w.keys()))}"
            )
    ref_aliases = ref_cfg.get("entityAliases") or {}
    for a in list(ref_aliases.values())[:3]:
        if isinstance(a, dict):
            print(f"       * alias '{a.get('alias')}' | filter={json.dumps(a.get('filter') or {}, ensure_ascii=False)}")

    return ref_full, t11_full


def detect_gateway_profile_name(client: CoreIOTClient) -> str:
    try:
        res = client.get("/api/tenant/devices", params={"pageSize": 200, "page": 0}) or {}
        for dev in res.get("data") or []:
            if dev.get("name") == TARGET_DEVICE_NAME and dev.get("type"):
                return str(dev["type"])
    except Exception:
        pass
    return DEFAULT_PROFILE_NAME


# ---------------------------------------------------------------------------
# Step 2: Fetch Full Live Widget Catalog via /api/widgetsBundles + widgetTypesDetails
# ---------------------------------------------------------------------------
def _fetch_all_bundles(client: CoreIOTClient) -> list[dict[str, Any]]:
    """Fetch all widget bundles via GET /api/widgetsBundles (no params, fallback paginated)."""
    try:
        res = client.get("/api/widgetsBundles")
        if isinstance(res, list) and res:
            return res
        if isinstance(res, dict) and isinstance(res.get("data"), list) and res["data"]:
            return res["data"]
    except RuntimeError as exc:
        print(f"    [CANH BAO] GET /api/widgetsBundles (khong tham so) loi: {exc}")

    collected: list[dict[str, Any]] = []
    page = 0
    while True:
        res = client.get("/api/widgetsBundles", params={"pageSize": 100, "page": page})
        if isinstance(res, list):
            collected.extend(res)
            break
        if isinstance(res, dict) and isinstance(res.get("data"), list):
            collected.extend(res["data"])
            if not res.get("hasNext"):
                break
            page += 1
        else:
            break
    return collected


def _resolve_type_full_fqn(
    widget_obj: dict[str, Any],
    bundle_alias: str | None = None,
) -> str:
    """
    Build ThingsBoard 4.3 `typeFullFqn` matching LAB1_2310297_1 (`system.cards.value_card`):
    - prefix = 'system' if tenantId.id == SYSTEM_TENANT_ID else 'tenant'
    - If fqn already starts with system./tenant. -> keep as-is
    - If fqn already contains '.' (e.g. 'cards.value_card') -> f'{prefix}.{fqn}'
    - Else (no dot, e.g. 'value_card') -> f'{prefix}.{bundle_alias}.{fqn_or_alias}' if bundle_alias else f'{prefix}.{fqn_or_alias}'
    """
    raw_fqn = str(widget_obj.get("fqn") or widget_obj.get("alias") or "").strip()
    if not raw_fqn:
        raise RuntimeError("Widget khong co truong 'fqn' hoac 'alias' tu server.")
    if raw_fqn.startswith(("system.", "tenant.")):
        return raw_fqn

    tid = _entity_id(widget_obj.get("tenantId")) or ""
    prefix = "system" if (tid == SYSTEM_TENANT_ID or not tid) else "tenant"

    if "." in raw_fqn:
        return f"{prefix}.{raw_fqn}"

    eff_bundle = (bundle_alias or widget_obj.get("_bundleAlias") or widget_obj.get("bundleAlias") or "").strip()
    if eff_bundle:
        return f"{prefix}.{eff_bundle}.{raw_fqn}"
    return f"{prefix}.{raw_fqn}"


def _verify_live_type_full_fqn(client: CoreIOTClient, widget_obj: dict[str, Any]) -> str:
    """
    Verify candidate `typeFullFqn` directly against CoreIOT v4.3.1.9 via `GET /api/widgetType?fqn=...`
    (the exact lookup performed by ThingsBoard 4.3 UI when rendering a dashboard widget).
    Prevents 2-part vs 3-part mismatch on widgets whose DB `fqn` has no dot (e.g. `line_chart`, `command_button`).
    """
    default_fqn = _resolve_type_full_fqn(widget_obj)
    raw_fqn = str(widget_obj.get("fqn") or widget_obj.get("alias") or "").strip()
    tid = _entity_id(widget_obj.get("tenantId")) or ""
    prefix = "system" if (tid == SYSTEM_TENANT_ID or not tid) else "tenant"

    candidates: list[str] = [default_fqn]
    if raw_fqn and "." not in raw_fqn and not raw_fqn.startswith(("system.", "tenant.")):
        two_part = f"{prefix}.{raw_fqn}"
        if two_part not in candidates:
            candidates.append(two_part)

    for cand in candidates:
        try:
            resp = client.request("GET", "/api/widgetType", params={"fqn": cand})
            if resp.status_code == 200:
                if cand != default_fqn:
                    print(f"       [VERIFY FQN] Server xac nhan '{cand}' (HTTP 200) thay vi '{default_fqn}'.")
                return cand
        except Exception:
            break

    return default_fqn


def discover_live_widgets(client: CoreIOTClient) -> list[dict[str, Any]]:
    """
    Scan ALL widget bundles on CoreIOT v4.3.1.9 via:
      1. GET /api/widgetsBundles
      2. GET /api/widgetTypesDetails?widgetsBundleId={bundle_id}
         (fallback: GET /api/widgetTypesDetails?isSystem={true/false}&bundleAlias={bundle_alias})
    Each returned item already includes `descriptor` (`type` and `defaultConfig`).
    """
    bundles = _fetch_all_bundles(client)
    if not bundles:
        raise RuntimeError("DUNG SCRIPT: GET /api/widgetsBundles khong tra ve bundle nao.")

    print(f"    -> Lay duoc {len(bundles)} widget bundles tu server CoreIOT.")

    by_fqn: dict[str, dict[str, Any]] = {}
    bundles_ok = 0

    for b in bundles:
        bid = _entity_id(b)
        b_alias = str(b.get("alias") or "").strip()
        b_tid = _entity_id(b.get("tenantId")) or ""
        is_sys = "true" if (b_tid == SYSTEM_TENANT_ID or not b_tid) else "false"

        details: list[dict[str, Any]] = []
        fetched = False

        if bid:
            try:
                res = client.get("/api/widgetTypesDetails", params={"widgetsBundleId": bid})
                if isinstance(res, list):
                    details = res
                    fetched = True
                elif isinstance(res, dict) and isinstance(res.get("data"), list):
                    details = res["data"]
                    fetched = True
            except RuntimeError:
                fetched = False

        if not fetched and b_alias:
            try:
                res = client.get(
                    "/api/widgetTypesDetails",
                    params={"isSystem": is_sys, "bundleAlias": b_alias},
                )
                if isinstance(res, list):
                    details = res
                    fetched = True
                elif isinstance(res, dict) and isinstance(res.get("data"), list):
                    details = res["data"]
                    fetched = True
            except RuntimeError:
                fetched = False

        if fetched:
            bundles_ok += 1

        for item in details:
            if not isinstance(item, dict):
                continue
            if not (item.get("fqn") or item.get("alias")):
                continue
            rec = copy.deepcopy(item)
            rec["_bundleAlias"] = b_alias
            full_fqn = _resolve_type_full_fqn(rec, bundle_alias=b_alias)
            rec["_typeFullFqn"] = full_fqn
            if full_fqn not in by_fqn or (by_fqn[full_fqn].get("deprecated") and not rec.get("deprecated")):
                by_fqn[full_fqn] = rec

    if not by_fqn:
        raise RuntimeError(
            "DUNG SCRIPT: Khong lay duoc widget nao tu /api/widgetTypesDetails (khong dung FQN doan)."
        )

    widgets_list = sorted(by_fqn.values(), key=lambda x: str(x.get("_typeFullFqn", "")))
    print(f"    -> Quet thanh cong {bundles_ok}/{len(bundles)} bundles -> tong {len(widgets_list)} widget THAT.")

    # Self-check: verify exact LAB1 reference widget `system.cards.value_card` exists in catalog
    has_vc = "system.cards.value_card" in by_fqn
    print(f"    -> Self-check 'system.cards.value_card' trong catalog: {'CO (KHOP LAB1)' if has_vc else 'KHONG TIM THAY!'}")
    if not has_vc:
        cards_sample = [k for k in by_fqn if "value_card" in k or "cards." in k][:10]
        print(f"       [CANH BAO] Cac widget cards/value_card tim thay: {cards_sample}")

    # Print key categories + ALL RPC widgets (`descriptor.type == "rpc"`)
    rpc_all = [w for w in widgets_list if _wtype(w) == "rpc"]
    print(f"       [ALL RPC Widgets (descriptor.type == 'rpc')] ({len(rpc_all)}):")
    for m in rpc_all:
        dep = " [deprecated]" if m.get("deprecated") else ""
        print(
            f"         - {m.get('_typeFullFqn')} | raw_fqn={m.get('fqn')} "
            f"| bundle={m.get('_bundleAlias')} | name={m.get('name')}{dep}"
        )

    for label, pred in (
        ("Cards / Tables (latest)", lambda w: _wtype(w) == "latest" and any(k in _search_str(w) for k in ("value_card", "entities_table"))),
        ("Charts (timeseries)", lambda w: _wtype(w) == "timeseries" and (w.get("_bundleAlias") == "charts" or any(k in _search_str(w) for k in ("time_series_chart", "timeseries_line_chart", "line_chart")))),
        ("Alarms (alarm)", lambda w: _wtype(w) == "alarm"),
    ):
        matches = [w for w in widgets_list if pred(w)]
        print(f"       [{label}] ({len(matches)}):")
        for m in matches[:15]:
            dep = " [deprecated]" if m.get("deprecated") else ""
            print(
                f"         - {m.get('_typeFullFqn')} | raw_fqn={m.get('fqn')} "
                f"| bundle={m.get('_bundleAlias')} | name={m.get('name')}{dep}"
            )

    return widgets_list


def _wtype(w: dict[str, Any]) -> str:
    desc = w.get("descriptor") or {}
    if isinstance(desc, dict) and desc.get("type"):
        return str(desc["type"]).lower()
    t = w.get("widgetType")
    if t:
        return str(t).lower()
    return ""


def _search_str(w: dict[str, Any]) -> str:
    return " ".join(str(w.get(k) or "") for k in ("_typeFullFqn", "fqn", "name", "alias", "_bundleAlias")).lower()


def _find_real_widget(
    catalog: list[dict[str, Any]],
    required_wtype: str,
    preferred_tokens: list[str],
    preferred_bundle: str | None = None,
    exclude_tokens: tuple[str, ...] = (),
) -> dict[str, Any] | None:
    """Strictly select ONLY a real widget from `catalog`; returns None if not found (never guesses)."""
    bundle_passes = [preferred_bundle, None] if preferred_bundle else [None]
    for allow_deprecated in (False, True):
        for req_bundle in bundle_passes:
            pool = [
                w for w in catalog
                if (allow_deprecated or not w.get("deprecated"))
                and _wtype(w) == required_wtype
                and (req_bundle is None or str(w.get("_bundleAlias") or "").lower() == req_bundle.lower())
                and not any(ex in _search_str(w) for ex in exclude_tokens)
            ]
            # Pass 1: exact full_fqn / raw_fqn / suffix match
            for tok in preferred_tokens:
                tl = tok.lower()
                for w in pool:
                    full_fqn = str(w.get("_typeFullFqn") or "").lower()
                    raw_fqn = str(w.get("fqn") or "").lower()
                    if full_fqn == tl or raw_fqn == tl or full_fqn.endswith("." + tl) or raw_fqn.endswith("." + tl):
                        return w
            # Pass 2: substring match in fqn or name
            for tok in preferred_tokens:
                tl = tok.lower()
                for w in pool:
                    if tl in _search_str(w):
                        return w
    return None


def _load_full_widget_type(
    client: CoreIOTClient,
    detail_wt: dict[str, Any],
) -> tuple[dict[str, Any], str, str, dict[str, Any]]:
    """
    Extract `descriptor.type` and parsed `descriptor.defaultConfig` directly from
    `widgetTypesDetails` item (already returned by server, avoiding extra `/api/widgetType/{id}` calls),
    and verify exact `typeFullFqn` against CoreIOT v4.3.1.9.
    """
    full_wt = detail_wt
    desc = full_wt.get("descriptor")
    if not isinstance(desc, dict) or not desc.get("defaultConfig"):
        wid = _entity_id(detail_wt)
        if wid:
            fetched = client.get(f"/api/widgetType/{wid}")
            if isinstance(fetched, dict):
                full_wt = fetched
                full_wt["_bundleAlias"] = detail_wt.get("_bundleAlias", "")
                desc = full_wt.get("descriptor") or {}

    desc = desc if isinstance(desc, dict) else {}
    desc_type = str(desc.get("type") or full_wt.get("widgetType") or "").strip()
    if not desc_type:
        raise RuntimeError(f"Widget '{full_wt.get('fqn')}' khong co descriptor.type.")

    raw_cfg = desc.get("defaultConfig")
    if isinstance(raw_cfg, str) and raw_cfg.strip():
        default_cfg = json.loads(raw_cfg)
    elif isinstance(raw_cfg, dict):
        default_cfg = copy.deepcopy(raw_cfg)
    else:
        default_cfg = {}

    type_full_fqn = _verify_live_type_full_fqn(client, full_wt)
    return full_wt, type_full_fqn, desc_type, default_cfg


# ---------------------------------------------------------------------------
# Step 3–5: Build Widgets Strictly From Server Default Config + TB 4.3 FQN
# ---------------------------------------------------------------------------
def _make_datakey_from_template(
    template_dk: dict[str, Any] | None,
    name: str,
    label: str,
    color: str,
    decimals: int | None = None,
) -> dict[str, Any]:
    dk = copy.deepcopy(template_dk) if isinstance(template_dk, dict) else {}
    dk["name"] = name
    dk["type"] = "timeseries"
    dk["label"] = label
    dk["color"] = color
    dk.setdefault("settings", {})
    dk["_hash"] = (abs(hash(f"{name}:{label}")) % 999999) / 1000000.0
    if decimals is not None:
        dk["decimals"] = decimals
    else:
        dk.pop("decimals", None)
    dk.pop("funcBody", None)
    dk.pop("units", None)
    dk.pop("usePostProcessing", None)
    dk.pop("postFuncBody", None)
    return dk


def _make_entity_datasource(
    default_cfg: dict[str, Any],
    alias_id: str,
    key_specs: list[tuple[str, str, str, int | None]],
) -> list[dict[str, Any]]:
    orig_ds_list = default_cfg.get("datasources") or []
    orig_ds = copy.deepcopy(orig_ds_list[0]) if orig_ds_list and isinstance(orig_ds_list[0], dict) else {}
    orig_dks = orig_ds.get("dataKeys") or []
    tpl_dk = orig_dks[0] if orig_dks and isinstance(orig_dks[0], dict) else None

    ds: dict[str, Any] = {
        "type": "entity",
        "name": "",
        "entityAliasId": alias_id,
        "dataKeys": [
            _make_datakey_from_template(tpl_dk, name, label, color, dec)
            for name, label, color, dec in key_specs
        ],
    }
    if "filterId" in orig_ds:
        ds["filterId"] = None
    return [ds]


def _build_tb43_widget(
    type_full_fqn: str,
    desc_type: str,
    config: dict[str, Any],
    row: int,
    col: int,
    size_x: int,
    size_y: int,
) -> tuple[str, dict[str, Any]]:
    """Construct clean ThingsBoard 4.3 widget object (NO legacy bundleAlias/typeAlias/isSystemType)."""
    wid = str(uuid.uuid4())
    widget_def: dict[str, Any] = {
        "id": wid,
        "typeFullFqn": type_full_fqn,
        "type": desc_type,
        "sizeX": int(size_x),
        "sizeY": int(size_y),
        "row": int(row),
        "col": int(col),
        "config": config,
    }
    # Explicitly ensure zero conflicting legacy keys
    for legacy_key in ("bundleAlias", "typeAlias", "isSystemType"):
        widget_def.pop(legacy_key, None)
    return wid, widget_def


def _apply_rpc_target_device(config: dict[str, Any], alias_id: str) -> None:
    config["targetDevice"] = {
        "type": "entity",
        "entityAliasId": alias_id,
    }
    config["targetDeviceAliasIds"] = [alias_id]


def _configure_rpc_button(
    type_full_fqn: str,
    base_cfg: dict[str, Any],
    alias_id: str,
    title: str,
    method: str,
    params_value: Any,
    btn_color: str,
) -> dict[str, Any]:
    """Configure TB 4.3 `system.command_button` (filled appearance + EXECUTE_RPC) or classic `rpc_button`."""
    cfg = copy.deepcopy(base_cfg)
    _apply_rpc_target_device(cfg, alias_id)
    cfg["title"] = title
    cfg["showTitle"] = False

    settings = cfg.get("settings")
    if not isinstance(settings, dict):
        settings = {}
        cfg["settings"] = settings

    is_command_btn = "command_button" in type_full_fqn.lower() or "onClickState" in settings or "appearance" in settings
    if is_command_btn:
        # Visible white card wrapper with clean padding around filled button
        cfg["backgroundColor"] = "#ffffff"
        cfg["padding"] = "6px"
        cfg["dropShadow"] = True
        cfg["borderRadius"] = "6px"

        # ThingsBoard 4.x ActionButtonAppearance: valid types are 'filled' | 'outlined' | 'underlined' | 'basic'
        appearance = copy.deepcopy(settings.get("appearance") or {})
        appearance.update(
            {
                "type": "filled",
                "showLabel": True,
                "label": title,
                "labelFont": {
                    "family": "Roboto",
                    "size": 14,
                    "sizeUnit": "px",
                    "style": "normal",
                    "weight": "500",
                    "lineHeight": "20px",
                },
                "showIcon": False,
                "icon": "",
                "iconSize": 18,
                "iconSizeUnit": "px",
                "mainColor": btn_color,
                "backgroundColor": "#ffffff",
                "borderRadius": "6px",
                "customStyle": {
                    "enabled": {
                        "main": "#ffffff",
                        "background": btn_color,
                    },
                    "hovered": {},
                    "pressed": {},
                    "activated": {},
                    "disabled": {},
                },
            }
        )
        settings["appearance"] = appearance

        # ThingsBoard 4.x SetValueSettings (`EXECUTE_RPC` + sibling `valueToData`)
        settings["onClickState"] = {
            "action": "EXECUTE_RPC",
            "executeRpc": {
                "method": method,
                "requestTimeout": 5000,
                "requestPersistent": False,
                "persistentPollingInterval": 1000,
            },
            "valueToData": {
                "type": "CONSTANT",
                "constantValue": params_value,
                "valueToDataFunction": "/* Convert input value to RPC parameters */\nreturn value;",
            },
        }

        # ThingsBoard 4.x GetValueSettings (`DO_NOTHING` -> button always enabled)
        settings["disabledState"] = {
            "action": "DO_NOTHING",
            "defaultValue": False,
            "dataToValue": {
                "type": "NONE",
                "compareToValue": True,
                "dataToValueFunction": "/* Convert data to boolean value */\nreturn data;",
            },
        }
        return cfg

    # Classic RPC button fallback (only when server widget itself is classic rpc_button)
    cfg["backgroundColor"] = "#ffffff"
    cfg["dropShadow"] = True
    settings["buttonText"] = title
    settings["methodName"] = method
    settings["params"] = json.dumps(params_value) if isinstance(settings.get("params"), str) else params_value
    settings["oneWayElseTwoWay"] = False
    settings["requestTimeout"] = 5000
    settings["buttonColor"] = btn_color
    return cfg


def build_repaired_dashboard_config(
    client: CoreIOTClient,
    ref_dashboard: dict[str, Any],
    catalog: list[dict[str, Any]],
    profile_name: str,
) -> tuple[dict[str, Any], list[tuple[str, str, str]]]:
    ref_cfg = copy.deepcopy(ref_dashboard.get("configuration") or {})
    ref_widgets = ref_cfg.get("widgets") or {}

    # Mirror entityAlias structure from server reference dashboard (deviceType, NO Device Group)
    alias_id = str(uuid.uuid4())
    alias_filter: dict[str, Any] = {
        "type": "deviceType",
        "resolveMultiple": False,
        "deviceTypes": [profile_name],
        "deviceNameFilter": TARGET_DEVICE_NAME,
    }
    for aobj in (ref_cfg.get("entityAliases") or {}).values():
        f = (aobj or {}).get("filter") or {}
        if f.get("type") == "deviceType":
            cloned_f = copy.deepcopy(f)
            cloned_f["resolveMultiple"] = False
            cloned_f["deviceNameFilter"] = TARGET_DEVICE_NAME
            if "deviceTypes" in cloned_f:
                cloned_f["deviceTypes"] = [profile_name]
            if "deviceType" in cloned_f:
                cloned_f["deviceType"] = profile_name
            alias_filter = cloned_f
            break

    entity_aliases = {
        alias_id: {
            "id": alias_id,
            "alias": TARGET_ALIAS_NAME,
            "filter": alias_filter,
        }
    }

    # Prefer reference dashboard's working chart/card FQNs if they exist in catalog
    ref_chart_fqns = [
        str(w.get("typeFullFqn"))
        for w in ref_widgets.values()
        if isinstance(w, dict) and w.get("type") == "timeseries" and w.get("typeFullFqn")
    ]
    ref_card_fqns = [
        str(w.get("typeFullFqn"))
        for w in ref_widgets.values()
        if isinstance(w, dict) and w.get("type") == "latest" and w.get("typeFullFqn")
    ]

    # Step 3: Strict selection from live catalog (preferring exact bundles, zero guessed FQNs)
    wt_card_info = _find_real_widget(
        catalog,
        required_wtype="latest",
        preferred_tokens=["system.cards.value_card", "cards.value_card", "value_card", "simple_card"] + ref_card_fqns,
        preferred_bundle="cards",
        exclude_tokens=("html", "markdown", "map", "qr", "battery", "signal", "progress", "led", "label", "count"),
    )
    wt_table_info = _find_real_widget(
        catalog,
        required_wtype="latest",
        preferred_tokens=["system.cards.entities_table", "cards.entities_table", "entities_table", "entity_table"],
        preferred_bundle="cards",
        exclude_tokens=("alarm", "map", "admin"),
    )
    wt_chart_info = _find_real_widget(
        catalog,
        required_wtype="timeseries",
        preferred_tokens=["time_series_chart", "timeseries_line_chart", "line_chart"] + ref_chart_fqns + ["basic_timeseries", "timeseries"],
        preferred_bundle="charts",
        exclude_tokens=("pie", "polar", "radar", "table", "state_chart", "map", "histogram", "bar_chart_with_labels"),
    )
    wt_alarm_info = _find_real_widget(
        catalog,
        required_wtype="alarm",
        preferred_tokens=["system.alarm_widgets.alarms_table", "alarm_widgets.alarms_table", "alarms_table", "alarm_table"],
        preferred_bundle="alarm_widgets",
    )
    wt_rpc_btn_info = _find_real_widget(
        catalog,
        required_wtype="rpc",
        preferred_tokens=["command_button", "rpc_button", "send_rpc_button"],
        preferred_bundle="control_widgets",
        exclude_tokens=("switch", "slider", "knob", "led", "terminal", "power", "round_switch"),
    )
    wt_rpc_term_info = _find_real_widget(
        catalog,
        required_wtype="rpc",
        preferred_tokens=["rpc_terminal", "rpc_debug_terminal", "terminal"],
        preferred_bundle="control_widgets",
    )

    if not wt_card_info and not wt_table_info:
        raise RuntimeError("Khong tim thay widget Value Card / Entities Table nao trong danh sach that.")
    if not wt_chart_info:
        raise RuntimeError("Khong tim thay widget Time-series Chart nao trong danh sach that.")
    if not wt_alarm_info:
        raise RuntimeError("Khong tim thay widget Alarms Table nao trong danh sach that.")
    if not wt_rpc_btn_info and not wt_rpc_term_info:
        raise RuntimeError("Khong tim thay widget RPC Control / RPC Terminal nao trong danh sach that.")

    widgets: dict[str, Any] = {}
    layout_widgets: dict[str, Any] = {}
    summary_rows: list[tuple[str, str, str]] = []

    def register(wid: str, wdef: dict[str, Any]) -> None:
        widgets[wid] = wdef
        layout_widgets[wid] = {
            "col": int(wdef["col"]),
            "row": int(wdef["row"]),
            "sizeX": int(wdef["sizeX"]),
            "sizeY": int(wdef["sizeY"]),
        }
        summary_rows.append(
            (str(wdef["config"].get("title") or "(untitled)"), str(wdef["typeFullFqn"]), str(wdef["type"]))
        )

    # --- Group 1a: 5 Status Value Cards (Row 0, height 3) ---
    current_left_row = 0
    if wt_card_info and "entities_table" not in str(wt_card_info.get("fqn", "")).lower():
        _, card_fqn, card_type, card_def_cfg = _load_full_widget_type(client, wt_card_info)
        status_specs = [
            ("Mã phiên", "session_id", "#38bdf8", None, 0, 5),
            ("Trạng thái", "state", "#a855f7", None, 5, 5),
            ("Độ khó ban đầu", "difficulty", "#f59e0b", 0, 10, 4),
            ("Kết nối hộp A", "node_a_online", "#10b981", None, 14, 5),
            ("Kết nối hộp B", "node_b_online", "#10b981", None, 19, 5),
        ]
        for title, key, color, dec, col, sx in status_specs:
            cfg = copy.deepcopy(card_def_cfg)
            cfg["title"] = title
            cfg["showTitle"] = True
            cfg["units"] = ""  # Remove default '°C' from value_card template
            if dec is None:
                cfg.pop("decimals", None)
            else:
                cfg["decimals"] = dec
            if isinstance(cfg.get("settings"), dict):
                cfg["settings"]["showIcon"] = False
                if isinstance(cfg["settings"].get("valueFont"), dict):
                    cfg["settings"]["valueFont"]["size"] = 28
            cfg["datasources"] = _make_entity_datasource(
                card_def_cfg, alias_id, [(key, title, color, dec)]
            )
            wid, wdef = _build_tb43_widget(card_fqn, card_type, cfg, 0, col, sx, 3)
            register(wid, wdef)
        current_left_row = 3

    # --- Group 1b: Status & Progress Entities Table ---
    # If RPC buttons exist -> 14 cols beside 5 RPC buttons; otherwise full 24 cols so zero empty grey space!
    has_rpc_buttons = wt_rpc_btn_info is not None
    table_cols = 14 if has_rpc_buttons else 24

    if wt_table_info:
        _, tbl_fqn, tbl_type, tbl_def_cfg = _load_full_widget_type(client, wt_table_info)
        cfg = copy.deepcopy(tbl_def_cfg)
        cfg["title"] = "Trạng thái và tiến độ hai hộp"
        cfg["showTitle"] = True
        cfg["datasources"] = _make_entity_datasource(
            tbl_def_cfg,
            alias_id,
            [
                ("session_id", "Session", "#38bdf8", None),
                ("state", "Trạng thái", "#a855f7", None),
                ("difficulty", "N", "#f59e0b", 0),
                ("node_a_online", "Node A", "#10b981", None),
                ("node_b_online", "Node B", "#10b981", None),
                ("step_a", "Step A", "#06b6d4", 0),
                ("step_b", "Step B", "#10b981", 0),
                ("wrong_a", "Wrong A", "#f97316", 0),
                ("wrong_b", "Wrong B", "#f97316", 0),
                ("wrong_attempts", "Total Wrong", "#ef4444", 0),
            ],
        )
        wid, wdef = _build_tb43_widget(tbl_fqn, tbl_type, cfg, current_left_row, 0, table_cols, 4)
        register(wid, wdef)
        current_left_row += 4

    # --- Group 3: RPC Control Buttons + RPC Debug Terminal (Right column, col 14..24) ---
    right_start_row = 3 if (has_rpc_buttons and wt_card_info) else (0 if has_rpc_buttons else current_left_row)
    right_row = right_start_row
    if wt_rpc_btn_info:
        _, btn_fqn, btn_type, btn_def_cfg = _load_full_widget_type(client, wt_rpc_btn_info)
        rpc_buttons = [
            ("Bắt đầu", "START", {}, "#059669", right_row, 14, 5, 2),
            ("Tạm dừng", "PAUSE", {}, "#d97706", right_row, 19, 5, 2),
            ("Tiếp tục", "RESUME", {}, "#2563eb", right_row + 2, 14, 5, 2),
            ("Đặt lại", "RESET", {}, "#dc2626", right_row + 2, 19, 5, 2),
            ("Độ khó N=3", "SET_DIFFICULTY", {"difficulty": 3}, "#475569", right_row + 4, 14, 2, 2),
            ("Độ khó N=4", "SET_DIFFICULTY", {"difficulty": 4}, "#475569", right_row + 4, 16, 3, 2),
            ("Độ khó N=5", "SET_DIFFICULTY", {"difficulty": 5}, "#475569", right_row + 4, 19, 2, 2),
            ("Độ khó N=6", "SET_DIFFICULTY", {"difficulty": 6}, "#475569", right_row + 4, 21, 3, 2),
        ]
        for title, method, params_val, color, r, c, sx, sy in rpc_buttons:
            btn_cfg = _configure_rpc_button(btn_fqn, btn_def_cfg, alias_id, title, method, params_val, color)
            wid, wdef = _build_tb43_widget(btn_fqn, btn_type, btn_cfg, r, c, sx, sy)
            register(wid, wdef)
        right_row += 6

    if wt_rpc_term_info:
        _, term_fqn, term_type, term_def_cfg = _load_full_widget_type(client, wt_rpc_term_info)
        term_cfg = copy.deepcopy(term_def_cfg)
        _apply_rpc_target_device(term_cfg, alias_id)
        term_cfg["title"] = "Điều khiển nâng cao"
        term_cfg["showTitle"] = True
        if isinstance(term_cfg.get("settings"), dict):
            term_cfg["settings"]["requestTimeout"] = 5000
        term_h = 4 if has_rpc_buttons else 5
        wid, wdef = _build_tb43_widget(term_fqn, term_type, term_cfg, right_row, 14, 10, term_h)
        register(wid, wdef)
        right_row += term_h

    # --- Group 4: Alarms Table (Right column, below RPC) ---
    _, alarm_fqn, alarm_type, alarm_def_cfg = _load_full_widget_type(client, wt_alarm_info)
    alarm_cfg = copy.deepcopy(alarm_def_cfg)
    alarm_cfg["title"] = "Cảnh báo hệ thống"
    alarm_cfg["showTitle"] = True
    alarm_cfg["useDashboardTimewindow"] = True
    alarm_src = copy.deepcopy(alarm_cfg.get("alarmSource") or {})
    alarm_src["type"] = "entity"
    alarm_src["entityAliasId"] = alias_id
    if not alarm_src.get("dataKeys"):
        alarm_src["dataKeys"] = [
            {"name": "createdTime", "type": "alarm", "label": "Created time"},
            {"name": "originator", "type": "alarm", "label": "Originator"},
            {"name": "type", "type": "alarm", "label": "Type"},
            {"name": "severity", "type": "alarm", "label": "Severity"},
            {"name": "status", "type": "alarm", "label": "Status"},
        ]
    alarm_cfg["alarmSource"] = alarm_src
    alarm_h = 5
    wid, wdef = _build_tb43_widget(alarm_fqn, alarm_type, alarm_cfg, right_row, 14, 10, alarm_h)
    register(wid, wdef)
    right_bottom_row = right_row + alarm_h

    # --- Group 2: Time-series Chart (Left column, aligned flush to bottom of right column) ---
    chart_h = max(7, right_bottom_row - current_left_row)
    _, chart_fqn, chart_type, chart_def_cfg = _load_full_widget_type(client, wt_chart_info)
    chart_cfg = copy.deepcopy(chart_def_cfg)
    chart_cfg["title"] = "Số lần sai và thời gian phản hồi"
    chart_cfg["showTitle"] = True
    chart_cfg["useDashboardTimewindow"] = True
    chart_cfg["datasources"] = _make_entity_datasource(
        chart_def_cfg,
        alias_id,
        [
            ("wrong_attempts", "Wrong Attempts", "#ef4444", 0),
            ("rpc_latency_ms", "RPC Latency (ms)", "#a855f7", 1),
        ],
    )
    wid, wdef = _build_tb43_widget(chart_fqn, chart_type, chart_cfg, current_left_row, 0, 14, chart_h)
    register(wid, wdef)

    # Copy proven configuration blocks from working reference LAB1_2310297_1
    ref_grid_settings = (
        (((ref_cfg.get("states") or {}).get("default") or {}).get("layouts") or {})
        .get("main", {})
        .get("gridSettings")
    )
    grid_settings = copy.deepcopy(ref_grid_settings) if isinstance(ref_grid_settings, dict) else {
        "backgroundColor": "#eeeeee",
        "columns": 24,
        "margin": 10,
        "backgroundSizeMode": "100%",
    }
    grid_settings["columns"] = 24

    timewindow = copy.deepcopy(ref_cfg.get("timewindow")) if isinstance(ref_cfg.get("timewindow"), dict) else {
        "displayValue": "",
        "selectedTab": 0,
        "realtime": {"realtimeType": 0, "interval": 1000, "timewindowMs": 900000},
        "aggregation": {"type": "NONE", "limit": 2500},
    }
    # Force default demo window to 15 minutes (900000 ms) so chart keeps full session history
    if isinstance(timewindow.get("realtime"), dict):
        timewindow["realtime"]["realtimeType"] = 0
        timewindow["realtime"]["timewindowMs"] = 900000
    if isinstance(timewindow.get("history"), dict):
        timewindow["history"]["timewindowMs"] = 900000
    if isinstance(timewindow.get("aggregation"), dict):
        timewindow["aggregation"]["type"] = "NONE"

    dash_settings = copy.deepcopy(ref_cfg.get("settings")) if isinstance(ref_cfg.get("settings"), dict) else {
        "stateControllerId": "entity",
        "showTitle": True,
        "showDashboardsSelect": True,
        "showEntitiesSelect": True,
        "showDashboardTimewindow": True,
        "showDashboardExport": True,
        "toolbarAlwaysOpen": False,
    }

    repaired_cfg: dict[str, Any] = {
        "description": "PuzzleNet TV3 Dashboard T11 (Core IoT v4.3.1.9 / ThingsBoard 4.3 CE)",
        "widgets": widgets,
        "states": {
            "default": {
                "name": TARGET_DASHBOARD_TITLE,
                "root": True,
                "layouts": {
                    "main": {
                        "widgets": layout_widgets,
                        "gridSettings": grid_settings,
                    }
                },
            }
        },
        "entityAliases": entity_aliases,
        "filters": copy.deepcopy(ref_cfg.get("filters") or {}),
        "timewindow": timewindow,
        "settings": dash_settings,
    }

    validate_dashboard_config(repaired_cfg, profile_name)
    return repaired_cfg, summary_rows


def validate_dashboard_config(cfg: dict[str, Any], expected_profile: str) -> None:
    widgets = cfg.get("widgets") or {}
    layout_widgets = (((cfg.get("states") or {}).get("default") or {}).get("layouts") or {}).get("main", {}).get("widgets") or {}

    if not widgets:
        raise RuntimeError("Validation failed: configuration.widgets dang rong.")
    if set(widgets.keys()) != set(layout_widgets.keys()):
        raise RuntimeError("Validation failed: widget ID khong khop 1-1 giua widgets va layout.")

    for wid, litem in layout_widgets.items():
        for field in ("col", "row", "sizeX", "sizeY"):
            if not isinstance(litem.get(field), int):
                raise RuntimeError(f"Validation failed: layout widget {wid} thieu '{field}'.")
        if litem["sizeX"] <= 0 or litem["sizeY"] <= 0:
            raise RuntimeError(f"Validation failed: layout widget {wid} co sizeX/sizeY <= 0.")

        wobj = widgets[wid]
        fqn = str(wobj.get("typeFullFqn") or "")
        if not fqn.startswith(("system.", "tenant.")):
            raise RuntimeError(f"Validation failed: widget {wid} co typeFullFqn='{fqn}' thieu tien to system./tenant.!")
        for legacy_key in ("bundleAlias", "typeAlias", "isSystemType"):
            if legacy_key in wobj:
                raise RuntimeError(f"Validation failed: widget {wid} van con truong cu '{legacy_key}'.")

    aliases = cfg.get("entityAliases") or {}
    if not aliases:
        raise RuntimeError("Validation failed: entityAliases dang rong.")
    for aobj in aliases.values():
        f = aobj.get("filter") or {}
        if f.get("type") != "deviceType":
            raise RuntimeError(f"Validation failed: alias filter.type={f.get('type')} (bat buoc 'deviceType').")
        dt_list = f.get("deviceTypes") or ([f["deviceType"]] if f.get("deviceType") else [])
        if expected_profile not in dt_list:
            raise RuntimeError(f"Validation failed: alias khong tro toi Device Profile '{expected_profile}'.")

    raw_json = json.dumps(cfg, ensure_ascii=False)
    if '"numbers"' in raw_json:
        raise RuntimeError("VI PHAM BAO MAT: Dashboard JSON khong duoc chua truong 'numbers'!")
    if '"entityGroup"' in raw_json or '"deviceGroup"' in raw_json:
        raise RuntimeError("Validation failed: Khong duoc dung Device Group / Entity Group tren ThingsBoard CE!")


def main() -> int:
    print("=" * 76)
    print("  PUZZLENET TV3 — FIX DASHBOARD T11 (CORE IOT v4.3.1.9 / THINGSBOARD 4.3)")
    print("  Chi cap nhat PuzzleNet - Giám sát trò chơi; KHONG dung Device/RuleChain/Code.")
    print("=" * 76)

    raw_url = input("CoreIOT URL [https://app.coreiot.io]: ")
    base_url = _normalize_url(raw_url)

    print("\nChon phuong thuc dang nhap:")
    print("  [1] Dung jwt_token tu trinh duyet (Mac dinh — danh cho dang nhap Google)")
    print("  [2] Email va Mat khau (POST /api/auth/login)")
    auth_choice = input("Lua chon [1]: ").strip() or "1"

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
        print("\n[1/5] Dang nhap CoreIOT qua POST /api/auth/login ...")
        try:
            user_info = client.login(email, password)
        except Exception as exc:
            print(f"[LOI] {exc}")
            return 1
        finally:
            password = ""
    else:
        raw_jwt = input("Dan jwt_token (hoac copy san vao Clipboard roi nhan Enter): ")
        if not raw_jwt.strip():
            raw_jwt = _read_clipboard()
            if not raw_jwt.strip():
                print("[LOI] Clipboard dang trong. Hay copy 'jwt_token' truoc roi thu lai.")
                return 1
            print(f"    -> Da doc {len(raw_jwt.strip())} ky tu tu Clipboard.")
        print("\n[1/5] Xac thuc jwt_token qua GET /api/auth/user ...")
        try:
            user_info = client.login_with_jwt(raw_jwt)
        except Exception as exc:
            print(f"[LOI] {exc}")
            return 1
        finally:
            raw_jwt = ""

    print(f"    -> Dang nhap OK: {user_info.get('email')} (authority={user_info.get('authority')})")

    print(f"\n[2/5] Doc Dashboard mau '{REF_DASHBOARD_TITLE}' va '{TARGET_DASHBOARD_TITLE}' ...")
    ref_dash, t11_dash = fetch_dashboards(client, user_info)
    profile_name = detect_gateway_profile_name(client)
    print(f"    -> Device Profile cua '{TARGET_DEVICE_NAME}': '{profile_name}'")

    print("\n[3/5] Tai danh sach widget THAT tu CoreIOT v4.3.1.9 (khong dung FQN doan) ...")
    catalog = discover_live_widgets(client)

    print("\n[4/5] Dung lai Dashboard T11 tu GET /api/widgetType/{id} & kiem tra TB 4.3 FQN ...")
    repaired_cfg, summary_rows = build_repaired_dashboard_config(client, ref_dash, catalog, profile_name)

    print("\n    --- BANG WIDGET SE GHI LEN SERVER (widget_title -> typeFullFqn (type)) ---")
    for title, fqn, wtype in summary_rows:
        print(f"      * {title:<58s} -> {fqn} ({wtype})")
    print("    --------------------------------------------------------------------------")

    print("\n[5/5] POST /api/dashboard cap nhat PuzzleNet - Giám sát trò chơi & export JSON ...")
    update_payload = copy.deepcopy(t11_dash)
    update_payload["title"] = TARGET_DASHBOARD_TITLE
    update_payload["configuration"] = repaired_cfg
    saved_dash = client.post("/api/dashboard", update_payload)

    DASHBOARD_EXPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    export_obj = {
        "title": saved_dash.get("title", TARGET_DASHBOARD_TITLE),
        "image": saved_dash.get("image"),
        "mobileHide": saved_dash.get("mobileHide", False),
        "mobileOrder": saved_dash.get("mobileOrder"),
        "configuration": saved_dash.get("configuration", repaired_cfg),
        "name": saved_dash.get("name", TARGET_DASHBOARD_TITLE),
    }
    DASHBOARD_EXPORT_PATH.write_text(json.dumps(export_obj, indent=2, ensure_ascii=False), encoding="utf-8")

    dash_id = _entity_id(saved_dash)
    print("\n" + "=" * 76)
    print("  DA CAP NHAT THANH CONG PUZZLENET-DASHBOARD-T11 (CORE IOT v4.3.1.9)!")
    print("=" * 76)
    print(f"  Dashboard ID  : {dash_id}")
    print(f"  Link mo ngay  : {base_url}/dashboards/{dash_id}")
    print(f"  File export   : {DASHBOARD_EXPORT_PATH}")
    print("=" * 76)
    return 0


if __name__ == "__main__":
    sys.exit(main())
