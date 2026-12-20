"""Update only difficulty RPC buttons on an existing CoreIOT dashboard."""
import copy
import json
import os
from pathlib import Path
import uuid

from dotenv import dotenv_values
import requests

ROOT = Path(__file__).resolve().parents[2]


def main():
    settings = {**dotenv_values(ROOT / ".env"), **dotenv_values(ROOT / ".env.local")}
    token = settings.get("COREIOT_JWT_TOKEN") or os.getenv("COREIOT_JWT_TOKEN")
    if not token:
        raise SystemExit("Set COREIOT_JWT_TOKEN in .env.local using the logged-in browser jwt_token.")
    host = settings.get("COREIOT_HOST", "app.coreiot.io")
    base = host.rstrip("/") if host.startswith("http") else "https://" + host
    session = requests.Session()
    session.headers["X-Authorization"] = "Bearer " + token.removeprefix("Bearer ").strip()

    def api(method, path, **kwargs):
        response = session.request(method, base + path, timeout=30, **kwargs)
        response.raise_for_status()
        return response.json()

    api("GET", "/api/auth/user")
    dashboard_id = settings.get("COREIOT_DASHBOARD_ID")
    if not dashboard_id:
        candidates = []
        page = 0
        while True:
            result = api("GET", "/api/tenant/dashboards",
                         params={"pageSize": 100, "page": page})
            candidates.extend(d for d in result.get("data", [])
                              if d.get("title") == "PuzzleNet - Giám sát trò chơi")
            if not result.get("hasNext"):
                break
            page += 1
        if len(candidates) != 1:
            raise SystemExit("Set COREIOT_DASHBOARD_ID in .env.local to the ID from the dashboard URL.")
        dashboard_id = candidates[0]["id"]["id"]

    dashboard = api("GET", "/api/dashboard/" + dashboard_id)
    config = dashboard["configuration"]
    widgets = config["widgets"]

    def is_difficulty(widget):
        return (widget.get("config", {}).get("settings", {})
                .get("onClickState", {}).get("executeRpc", {})
                .get("method") == "SET_DIFFICULTY")

    matches = [(key, value) for key, value in widgets.items() if is_difficulty(value)]
    if len(matches) != 1:
        raise SystemExit("Expected one difficulty button. Found " + str(len(matches)) +
                         ". Dashboard requires inspection before editing.")
    original_id, original = matches[0]
    layouts = [layout["widgets"] for state in config.get("states", {}).values()
               for layout in state.get("layouts", {}).values()
               if original_id in layout.get("widgets", {})]
    if not layouts or any(int(grid[original_id]["sizeX"]) < 4 for grid in layouts):
        raise SystemExit("Difficulty button layout is missing or too narrow.")
    backup_dir = ROOT / "gateway/core/data/dashboard_backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    backup = backup_dir / (dashboard_id + "-" + uuid.uuid4().hex[:8] + ".json")
    backup.write_text(json.dumps(dashboard, ensure_ascii=False, indent=2), encoding="utf8")
    del widgets[original_id]
    new_ids = [original_id] + [str(uuid.uuid4()) for _ in range(3)]
    width = int(original.get("sizeX", 10))
    sizes = [width // 4] * 4
    for index in range(width % 4):
        sizes[index] += 1
    col = int(original.get("col", 0))
    for index, difficulty in enumerate(range(3, 7)):
        widget = copy.deepcopy(original)
        widget.update(id=new_ids[index], col=col, sizeX=sizes[index])
        widget["config"]["title"] = f"SET N={difficulty}"
        widget["config"]["settings"]["appearance"]["label"] = f"SET N={difficulty}"
        widget["config"]["settings"]["onClickState"]["valueToData"].update(
            type="CONSTANT", constantValue={"difficulty": difficulty})
        widgets[new_ids[index]] = widget
        col += sizes[index]
    for grid in layouts:
        position = grid.pop(original_id)
        total = int(position["sizeX"])
        widths = [total // 4] * 4
        for index in range(total % 4):
            widths[index] += 1
        col = position["col"]
        for index, wid in enumerate(new_ids):
            grid[wid] = {**position, "col": col, "sizeX": widths[index]}
            col += widths[index]
    api("POST", "/api/dashboard", json=dashboard)
    saved = api("GET", "/api/dashboard/" + dashboard_id)
    values = sorted(w["config"]["settings"]["onClickState"]["valueToData"]["constantValue"]["difficulty"]
                    for w in saved["configuration"]["widgets"].values() if is_difficulty(w))
    if values != [3, 4, 5, 6]:
        raise RuntimeError("Server verification failed. Backup available at " + str(backup))
    print("Updated dashboard:", saved.get("title"), dashboard_id)
    print("Verified difficulty buttons:", values)
    print("Backup:", backup)


if __name__ == "__main__":
    main()
