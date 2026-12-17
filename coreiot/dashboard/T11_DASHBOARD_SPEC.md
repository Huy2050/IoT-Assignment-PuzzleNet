# CoreIOT Dashboard Specification — T11 (ThingsBoard CE & `IoT Assignment Alias`)

> **Cập nhật theo ThingsBoard Community Edition (CE):**
> - Kế thừa trực tiếp Dashboard mẫu của giảng viên sử dụng **`IoT Assignment Alias`**.
> - **KHÔNG sử dụng** `Device Group` hay `Entity Group` (không tồn tại trên ThingsBoard CE).
> - **Trạng thái JSON export:** Chưa có file template JSON export thật từ server CoreIOT lớp trong repo nên chưa sinh `puzzlenet_t11_dashboard.json` giả. Sau khi hoàn tất trên CoreIOT thật, nhấn **Export dashboard** lưu vào `coreiot/dashboard/puzzlenet_t11_dashboard.json`.

## 1. Cấu hình Entity Alias chuẩn ThingsBoard CE

### Alias chính (Kế thừa từ Dashboard mẫu)
- **Alias name:** `IoT Assignment Alias`
- **Filter type:** `Device type`
- **Device type (Device Profile):** `Assignment - IoT project - DeviceProfile`
- **Device name starts with (tùy chọn an toàn):** Điền `PuzzleNet-Gateway-01` nếu trong cùng `Assignment - IoT project - DeviceProfile` có thêm thiết bị mẫu/thiết bị khác, để tránh lẫn dữ liệu trên biểu đồ và tránh gửi RPC nhầm thiết bị.

> **Lưu ý riêng cho Widget RPC Control trên ThingsBoard CE:**
> Widget Server-side RPC cần đích là **1 thiết bị duy nhất** (`PuzzleNet-Gateway-01`).
> - Nếu `IoT Assignment Alias` đã lọc tên `PuzzleNet-Gateway-01` (hoặc tài khoản chỉ có duy nhất 1 thiết bị thuộc profile này): gắn trực tiếp `IoT Assignment Alias` cho tất cả widget.
> - Nếu trong profile có nhiều hơn 1 thiết bị và muốn giữ nguyên `IoT Assignment Alias` không sửa bộ lọc tên: có thể thêm 1 alias phụ `PuzzleNet-Main-Gateway` (`Filter type: Single entity`, `Type: Device`, `Device: PuzzleNet-Gateway-01` — chuẩn ThingsBoard CE, **không** dùng Entity Group) chỉ dùng riêng cho nhóm nút RPC.

## 2. Cấu trúc Widget (Phân định rõ phần kế thừa Template vs phần tự cấu hình)
Ghi rõ trong báo cáo Mục 3:
- **Phần kế thừa từ Dashboard mẫu CoreIOT CE:** Bố cục lưới Dashboard mẫu và Entity Alias `IoT Assignment Alias` (`Filter type: Device type` → `Assignment - IoT project - DeviceProfile`).
- **Phần nhóm (TV3) tự cấu hình/phát triển:** Bộ thẻ trạng thái phiên PuzzleNet, tiến độ Hộp A/B, biểu đồ telemetry (`wrong_attempts`, `rpc_latency_ms`, `duration_a_s`, `duration_b_s`), bảng Alarms Table nối 3 cảnh báo T12 và bộ 5 điều khiển RPC hai chiều tương thích `rpc_handler.py`.

| Khu vực | Loại Widget ThingsBoard CE | Entity Alias | Telemetry Keys / Cấu hình |
|---|---|---|---|
| **1. Status Cards** | Value Card / Entity Table / Status Indicator | `IoT Assignment Alias` | `session_id`, `state`, `difficulty`, `node_a_online`, `node_b_online`. **KHÔNG hiển thị `numbers[]`!** |
| **2. Progress A & B** | Value Cards / Radial Gauge / Progress | `IoT Assignment Alias` | `step_a`, `step_b`, `difficulty`, `wrong_a`, `wrong_b`, `wrong_attempts` |
| **3. Time-series Chart** | Timeseries Line / Bar Chart | `IoT Assignment Alias` | `wrong_attempts`, `rpc_latency_ms`, `duration_a_s`, `duration_b_s` (15m / 1h / 24h) |
| **4. Alarms Table** | Alarms Table Widget | `IoT Assignment Alias` | Hiển thị `WRONG_LIMIT_EXCEEDED`, `SESSION_TIMEOUT`, `NODE_A_OFFLINE` (Severity, Status ACTIVE/CLEARED, nút Acknowledge) |
| **5. RPC Controls** | RPC Button / Knob / Slider / Custom RPC Control | `IoT Assignment Alias` *(đã lọc `PuzzleNet-Gateway-01`)* hoặc alias phụ `Single entity` | Gửi Server-side RPC hai chiều theo bảng Section 3 bên dưới |

## 3. Cấu hình RPC tương thích 100% với `gateway/bridge/rpc_handler.py`
Topic MQTT chuẩn ThingsBoard CE mà [mqtt_adapter.py](file:///c:/Users/ADMIN/Downloads/IOT/gateway/bridge/mqtt_adapter.py) đang dùng không thay đổi:
- Request: `v1/devices/me/rpc/request/{request_id}`
- Response: `v1/devices/me/rpc/response/{request_id}`

Các nút RPC cần cấu hình (**Two-way RPC**, timeout >= `5000 ms`):

| Nút / Widget | `method` | `params` gửi đi | Phản hồi kỳ vọng từ Gateway |
|---|---|---|---|
| **START** | `"START"` | `{}` hoặc `{"difficulty": 4}` | `{"cmd_id": "...", "ok": true, "session_id": "S001", "state": "SHOWING", "latency_ms": ...}` |
| **PAUSE** | `"PAUSE"` | `{}` | `{"ok": true, "state": "PAUSED", ...}` |
| **RESUME** | `"RESUME"` | `{}` | `{"ok": true, "state": "AINPUT", ...}` |
| **RESET** | `"RESET"` | `{}` | `{"ok": true, "state": "IDLE", ...}` |
| **SET_DIFFICULTY** (Slider/Buttons `3..6`) | `"SET_DIFFICULTY"` | `4` (số nguyên từ Slider) **HOẶC** `{"difficulty": 4}` (cả 2 dạng đều được `rpc_handler.py` chuẩn hóa tự động) | `{"ok": true, "difficulty": 4, "state": "IDLE", ...}` |

## 4. Telemetry Keys do `mqtt_adapter.py` publish lên `v1/devices/me/telemetry`
Định dạng giữ nguyên timestamp gốc:
```json
{
  "ts": 1765728000000,
  "values": {
    "session_id": "S001",
    "state": "BACTIVE",
    "difficulty": 4,
    "step_a": 4,
    "step_b": 2,
    "wrong_a": 1,
    "wrong_b": 0,
    "wrong_attempts": 1,
    "node_a_online": true,
    "node_b_online": true,
    "event_type": "B_STEP_OK",
    "rpc_latency_ms": 12.4,
    "duration_a_s": 10.5,
    "duration_b_s": 8.2
  }
}
```
> **Muốn sinh JSON import khớp 100% server lớp?** Mở Dashboard mẫu trên CoreIOT CE → bấm **Export dashboard** → lưu vào `coreiot/dashboard/template_raw.json` rồi yêu cầu cập nhật từ schema thật đó.
