# Khung Báo cáo Phần Thành viên 3 (TV3) & Checklist Minh chứng

> **Nguyên tắc trung thực số liệu:** Chỉ điền số liệu đo thực tế từ log/CSV (đính kèm ngày đo và đường dẫn file trong `tests/results/`). Mọi hạng mục chưa kiểm thử với CoreIOT thật hoặc phần cứng TV1/TV2 phải giữ nguyên nhãn `NOT TESTED`.

---

## Phần 1 — Khung Mục 3 Báo cáo (Hiện thực phần TV3)

### 3.x Cầu nối MQTT/RPC hai chiều PC Gateway (T08)
- **Kiến trúc:** Dịch vụ Python nền (`gateway/bridge/mqtt_adapter.py` + `gateway/bridge/rpc_handler.py`), chạy độc lập không cần trình duyệt.
- **Chiều lên (Telemetry):** Worker chạy định kỳ 1000ms đọc SQLite `events WHERE synced_coreiot = 0 ORDER BY id ASC LIMIT 20`, lọc bỏ hoàn toàn trường nhạy cảm (`numbers[]`, token), publish QoS 1 lên `v1/devices/me/telemetry` kèm timestamp gốc `{"ts": epoch_ms, "values": {...}}`. Chỉ cập nhật `synced_coreiot = 1` bên trong callback `on_publish` sau khi nhận PUBACK.
- **Chiều xuống (Server-side RPC):** Subscribe `v1/devices/me/rpc/request/+` (QoS 1). Callback `on_message` chỉ đưa payload vào `queue.Queue` (không block vòng lặp mạng MQTT). Worker thread xác thực lệnh (`START`, `PAUSE`, `RESUME`, `RESET`, `SET_DIFFICULTY` với `N ∈ [3, 6]`), kiểm tra trùng `cmd_id`, gọi Gateway Core API, đo độ trễ bằng `time.perf_counter()`, ghi bảng `commands` và trả JSON `COMMAND_RESULT` về `v1/devices/me/rpc/response/{request_id}`.

### 3.x Giao diện Local Operator Panel (T10)
- **Đường dẫn riêng:** `http://localhost:8080/` (`gateway/web/app.py` + `gateway/web/static/operator.*`).
- **Tách biệt với CoreIOT & N06:** Chạy 100% cục bộ không dùng CDN ngoài, vẫn điều khiển thiết bị bình thường khi rút Internet. Gồm 4 khối: Thanh trạng thái kết nối (USB Serial, ESP-NOW Node A, MQTT + số event chờ sync), Bảng điều khiển độ khó & 4 nút có khóa trạng thái, Giám sát tiến độ Hộp A/B (không lộ `numbers[]`), Nhật ký 20 lệnh gần nhất kèm `latency_ms`.

### 3.x Dashboard Event Analytics (N06)
- **Đường dẫn riêng:** `http://localhost:8080/analytics` (`gateway/web/event_detector.py` + `gateway/web/static/analytics.*`).
- **Event Detector tự động:** Phát hiện 6 sự kiện cấp ứng dụng (`WRONG_STREAK_WARNING`, `SESSION_COMPLETED`, `SESSION_FAILED`, `NODE_A_DISCONNECTED`, `NODE_A_RECOVERED`, `RPC_EXECUTION_ERROR`), ghi bền SQLite với `UNIQUE(event_id)` định dạng `DET-<session>-<seq>-...` (không tạo trùng khi reload/retry).
- **Truy vấn & trực quan:** API `GET /api/analytics/events`, `GET /api/analytics/summary`, `GET /api/analytics/export` (CSV) dùng SQL có tham số; 3 biểu đồ Canvas cục bộ (sự kiện theo loại, Thắng/Thua theo độ khó N=3..6, thời gian TB Hộp A vs Hộp B).

### 3.x Nền tảng CoreIOT (ThingsBoard CE): Dashboard (T11), RuleChain (T12), Notification (T13)
- **Nền tảng & ràng buộc ThingsBoard Community Edition (CE):** Không sử dụng `Device Group`, không dùng node `Add to group` và không dùng `Entity type filter - Is entity group`.
- **Phần kế thừa Template CoreIOT CE:** Bố cục lưới Dashboard mẫu, Device Profile `Assignment - IoT project - DeviceProfile` và Entity Alias `IoT Assignment Alias` (`Filter type: Device type`).
- **Phần nhóm tự cấu hình:** Gắn thiết bị `PuzzleNet-Gateway-01` vào `Assignment - IoT project - DeviceProfile`, bộ widget trạng thái/tiến độ/biểu đồ/Alarms Table và 5 nút RPC hai chiều tương thích `rpc_handler.py`; RuleChain `PuzzleNet-RuleChain` cô lập theo `metadata.deviceName === 'PuzzleNet-Gateway-01'` (chỉ gắn sau khi xác minh phạm vi ảnh hưởng của profile dùng chung) với 3 nhánh cảnh báo (`WRONG_LIMIT_EXCEEDED`, `SESSION_TIMEOUT`, `NODE_A_OFFLINE` + cơ chế clear an toàn chỉ khi `node_a_online === true`) và quy tắc Notification Center (Web/Email).

---

## Phần 2 — Khung Mục 4 Báo cáo (Đo đạc, Thử nghiệm & Giới hạn)

### Bảng tổng hợp Testcase TV3 phụ trách

| Testcase | Chế độ MOCK/Local (Đo thực tế 2026-12-14) | Chế độ CoreIOT thật + Phần cứng TV1/TV2 | File minh chứng / Log |
|---|---|---|---|
| **TC08** (Gửi trùng `event_id`) | **PASS (MOCK)**: 25 gói cùng `A-00018` → lưu 1, chặn 24 (**tỷ lệ trùng DB = 0.0%**) | `NOT TESTED` | `tests/results/tc08_dedup_mock.csv` |
| **TC09** (RPC 2 chiều + `rpc_latency_ms`) | **PASS (MOCK)**: 25/25 lệnh ACK (`n=25`): **min=20ms, mean=36.32ms, p95=59ms, max=77ms** | `NOT TESTED` | `tests/results/tc09_rpc_latency_mock.csv` |
| **TC10** (RuleChain Alarm + Notification) | **PASS (Payload local check)**: kiểm chứng đủ 3 điều kiện telemetry & không bịa `node_a_online` khi thiếu trường | `NOT TESTED` (cần CoreIOT thật) | `demo/evidence/T12/`, `demo/evidence/T13/` |
| **TC11** (Offline Queue & Reconnect Sync) | **PASS (MOCK/Stub MQTT)**: 10/10 event tạo khi offline → chỉ mark `synced_coreiot=1` sau PUBACK (**100% phục hồi, giữ nguyên `ts` gốc**) | `NOT TESTED` (cần ngắt mạng thật + CoreIOT thật) | `tests/results/tc11_offline_sync_mock.csv` |
| **TC12** (Node A mất kết nối 6000ms & phục hồi) | **PASS (MOCK)**: thread monitor phát hiện timeout heartbeat → phát `OFFLINE` + `NODE_A_DISCONNECTED` → phục hồi `NODE_A_RECOVERED` | `NOT TESTED` (cần rút nguồn Hộp A thật) | `demo/evidence/T12/` |
| **TC13** (N06 lọc, F5 reload & restart server) | **PASS (MOCK)**: giữ nguyên 100% dữ liệu & thống kê sau khởi tạo lại server SQLite, lọc & xuất CSV hợp lệ | `NOT TESTED` (cần quay video trên máy demo) | `demo/evidence/N06/` |

### Giới hạn hiện tại cần nêu trung thực trong báo cáo
1. Các kết quả đo tự động hiện tại được thực hiện trên **Mock Gateway + SQLite cục bộ** (chưa nối phần cứng YoloUNO/ESP32-S3 thật của TV1/TV2 và chưa nối broker CoreIOT thật nếu chưa điền Access Token).
2. Độ trễ RPC trong chế độ MOCK chỉ phản ánh thời gian xử lý nội bộ PC Gateway + HTTP loopback, **chưa bao gồm** độ trễ mạng Internet tới CoreIOT, độ trễ USB Serial và độ trễ ESP-NOW tới Hộp A.
3. Chức năng AI dự phòng **T09\*** chưa triển khai ở giai đoạn MVP này (chỉ làm sau Gate G3).

---

## Phần 3 — Checklist Minh chứng (`demo/evidence/`)

| Mã điểm | Thư mục | Minh chứng bắt buộc cần thu trước khi nộp | Trạng thái |
|---|---|---|---|
| **T08 (1.0đ)** | `demo/evidence/T08/` | Sơ đồ Gateway, ảnh/log terminal MQTT/RPC 2 chiều thật, video TC09, CSV `rpc_latency_ms` thật | `[ ]` Chưa thu trên phần cứng thật |
| **T10 (1.0đ)** | `demo/evidence/T10/` | Ảnh chụp `http://localhost:8080/`, clip bấm START/PAUSE/RESET khi rút Internet, chứng minh không lộ `numbers[]` | `[ ]` Chờ quay demo |
| **T11 (1.0đ)** | `demo/evidence/T11/` | File thật `coreiot/dashboard/puzzlenet_t11_dashboard.json`, ảnh Dashboard kế thừa `IoT Assignment Alias` (`Device type` → `Assignment - IoT project - DeviceProfile`) có biểu đồ & nút RPC thật | `[ ]` Chờ export từ CoreIOT CE |
| **T12 (1.0đ)** | `demo/evidence/T12/` | File thật `coreiot/rulechain/puzzlenet_rulechain.json` (không `Add to group`, không `Is entity group`, đã xác minh phạm vi profile dùng chung), ảnh Debug mode 3 nhánh, clip tạo & clear Alarm thật | `[ ]` Chờ xác minh phạm vi & cấu hình trên CoreIOT CE |
| **T13 (0.5đ)** | `demo/evidence/T13/` | Ảnh/clip chuông Notification Center (hoặc Email) có timestamp khớp Alarm | `[ ]` Chờ test trên CoreIOT |
| **N06 (1.0đ)** | `demo/evidence/N06/` | Ảnh trang `/analytics`, file CSV xuất từ giao diện, ảnh SQLite DB, video TC13 (lọc → F5 → restart vẫn còn) | `[ ]` Chờ quay demo |
