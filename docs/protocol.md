# PuzzleNet Protocol v1 & SQLite Schema Contract

> Đặc tả giao tiếp hộp A, hộp B, Gateway Core và bộ MQTT/RPC. Thay đổi không tương thích với JSON v1 cần tăng phiên bản giao thức. Hướng dẫn lắp đặt và vận hành chung nằm trong [README](../README.md).

### Phiên chơi ba lượt

ESP-NOW giữa hai hộp dùng gói nhị phân v3. Serial B → PC vẫn dùng JSON Lines v1. B giữ nguyên `session_id` trong cả ba lượt. `difficulty` là N ban đầu (3–6), `round` là lượt 1–3 (0 khi IDLE), `seq_len` là N + round − 1 trong lượt đang chơi. `step_a` đếm màu đúng của lượt hiện tại; `step_b` đếm số lượt đã được B xác nhận (0–3). `retries_left = 3 - wrong_a - wrong_b` dùng chung cho cả phiên. Bản ghi từ firmware cũ có thể thiếu các trường mới.

API lõi LIVE ở cổng 8000 trả trạng thái Serial gốc tại `/api/status`. Bảng T10 ở cổng 8080 và sự kiện trong SQLite dùng tên TV3: A_INPUT → AINPUT, B_ACTIVE → BACTIVE, COMPLETED → DONE, FAILED → FAIL. Ví dụ bên dưới thể hiện dữ liệu sau khi chuẩn hóa.

## 1. JSON Sự kiện (B → PC Gateway → SQLite / N06 / CoreIOT)
```json
{
  "v": 1,
  "session_id": "S001",
  "event_id": "A-00018",
  "src": "A",
  "type": "A_SOLVED",
  "seq": 18,
  "t_ms": 15940,
  "data": {
    "state": "BACTIVE",
    "difficulty": 4,
    "round": 1,
    "seq_len": 4,
    "retries_left": 2,
    "step_a": 4,
    "step_b": 0,
    "wrong_a": 1,
    "wrong_b": 0,
    "node_a_online": true,
    "node_b_online": true
  }
}
```
- **Quy tắc bảo mật bắt buộc:** Không đưa `numbers[]` (chuỗi số bí mật) vào `data`, telemetry hay UI khi phiên đang chạy.
- **Chống trùng:** `event_id` là khóa duy nhất (`UNIQUE(event_id)` trong SQLite).

## 2. Hợp đồng HTTP Gateway Core API (TV2 cung cấp / Mock Gateway mô phỏng)

### `GET /api/status`
Trả trạng thái tức thời của thiết bị và phiên chơi (không chứa `numbers[]`):
```json
{
  "serial_connected": true,
  "node_a_online": true,
  "node_b_online": true,
  "session_id": "S001",
  "state": "AINPUT",
  "difficulty": 4,
  "round": 1,
  "seq_len": 4,
  "retries_left": 2,
  "step_a": 2,
  "step_b": 0,
  "wrong_a": 1,
  "wrong_b": 0,
  "wrong_attempts": 1
}
```

### `POST /api/command`
Request:
```json
{
  "cmd_id": "RPC-20261214-001",
  "source": "COREIOT_RPC",
  "method": "START",
  "params": { "difficulty": 4 }
}
```
Response (`COMMAND_RESULT`):
```json
{
  "cmd_id": "RPC-20261214-001",
  "ok": true,
  "session_id": "S001",
  "state": "SHOWING",
  "error": null,
  "latency_ms": 142
}
```
- `method` hợp lệ: `START`, `PAUSE`, `RESUME`, `RESET`, `SET_DIFFICULTY` (`difficulty` nguyên trong `[3, 6]`).
- `START` khi state không thuộc `{IDLE, DONE, FAIL}` → trả `ok: false`, `error: "SESSION_ALREADY_RUNNING"`.
- Trùng `cmd_id` đã thực thi → từ chối `error: "DUPLICATE_CMD_ID"`, không thực thi lặp.

### `GET /api/events`
Query parameters: `event_type`, `session_id`, `from_utc`, `to_utc`, `limit`.

## 3. SQLite Schema (`gateway/db/puzzlenet.db`)
Gồm đúng 3 bảng:
- `sessions(session_id PRIMARY KEY, difficulty, status, wrong_a, wrong_b, reset_count, started_at_utc, ended_at_utc, duration_a_ms, duration_b_ms)`
- `events(id AUTOINCREMENT, event_id UNIQUE, session_id, src, event_type, seq, t_ms, received_at_utc, payload_json, synced_coreiot DEFAULT 0)`
- `commands(cmd_id PRIMARY KEY, source, method, params_json, status, response_json, latency_ms, created_at_utc)`
