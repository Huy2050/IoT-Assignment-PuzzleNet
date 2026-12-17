# Tài liệu Kiểm tra & Tích hợp TV2 ↔ TV3

## 1. Hiện trạng mã nguồn TV1 / TV2 trong repository hiện tại
Tại thời điểm triển khai (`c:\Users\ADMIN\Downloads\IOT`), workspace khởi đầu **trống hoàn toàn**:
- **Không tìm thấy** thư mục `ESP-Node/` (TV1).
- **Không tìm thấy** thư mục `YoloUno-Node/` hoặc `gateway/api/` / `gateway/core/` (TV2).
- **Không tìm thấy** file `docs/protocol.md` cũ hay JSON export mẫu từ CoreIOT.

Do đó, toàn bộ phần TV3 được triển khai độc lập theo đúng **Protocol v1 & SQLite Schema** trong `Huong_Dan_Chi_Tiet_Thanh_Vien_3_PuzzleNet.pdf` (và `Ke_hoach_trien_khai_PuzzleNet_IoT_nhom_3.pdf`), hỗ trợ chuyển đổi `MOCK_MODE=true` ↔ `MOCK_MODE=false` bằng 1 dòng trong `.env`.

## 2. Danh sách những gì TV2 cần cung cấp để ghép thật (`MOCK_MODE=false`)
Khi TV2 hoàn thiện Gateway Core + YoloUNO Serial Bridge, cần đảm bảo đúng 3 hợp đồng sau:

1. **HTTP Gateway Core API** chạy tại `GATEWAY_API_URL` (mặc định `http://127.0.0.1:8000`):
   - `GET /api/status`: trả JSON có `serial_connected`, `node_a_online` (boolean `true`/`false`), `node_b_online`, `session_id`, `state`, `difficulty`, `step_a`, `step_b`, `wrong_a`, `wrong_b` (**KHÔNG trả `numbers[]`**).
   - `POST /api/command`: nhận `{cmd_id, source, method, params}` cho 5 lệnh `START`, `PAUSE`, `RESUME`, `RESET`, `SET_DIFFICULTY`; chuyển tiếp xuống YoloUNO qua USB Serial JSON Lines; chờ `COMMAND_RESULT` thật từ YoloUNO rồi trả `{cmd_id, ok, session_id, state, error, latency_ms}`.
   - `GET /api/events` (tùy chọn vì N06 đọc trực tiếp từ SQLite chung).
2. **USB Serial JSON Lines (YoloUNO ↔ Gateway Core TV2)**:
   - Mỗi sự kiện phát ra từ YoloUNO (`GAME_STATE`, `A_INPUT_OK`, `A_WRONG`, `A_SOLVED`, `B_STEP_OK`, `B_WRONG`, `COMPLETE`, `FAIL`, `TIMEOUT`, `OFFLINE`, `ONLINE`) phải có `event_id` duy nhất và `data` không chứa `numbers[]`.
   - Khi Hộp A mất heartbeat quá `6000ms` (`ESPNOW_PEER_TIMEOUT_MS`), TV2 phải ghi sự kiện `OFFLINE` với `src="A"` và `data.node_a_online=false`; khi Hộp A kết nối lại phải ghi sự kiện `ONLINE` với `data.node_a_online=true`.
3. **Ghi chung file SQLite** (`SQLITE_DB_PATH=./gateway/db/puzzlenet.db`):
   - Dùng đúng schema 3 bảng `sessions`, `events`, `commands` trong `gateway/db/sqlite_store.py` (WAL mode đã bật sẵn để nhiều tiến trình đọc/ghi an toàn).
   - Mọi sự kiện mới TV2 chèn vào bảng `events` phải để `synced_coreiot = 0` để `MQTTAdapter` (T08) tự động đẩy lên CoreIOT và `EventDetector` (N06) tự động quét & phân tích.

## 3. Chính xác các vị trí nối Adapter trong code TV3 khi chuyển sang TV2 thật
1. **`.env`**:
   - Đổi `MOCK_MODE=false`.
   - Đặt `GATEWAY_API_URL=http://127.0.0.1:8000` (hoặc port thực tế của TV2).
   - Đặt `SQLITE_DB_PATH` trỏ tới đúng file `.db` của TV2.
2. **`gateway/bridge/rpc_handler.py`** (`RPCHandler.fetch_gateway_status` & `RPCHandler.handle_command`):
   - Khi `MOCK_MODE=false`, module tự động gọi HTTP thật tới `{GATEWAY_API_URL}/api/status` và `{GATEWAY_API_URL}/api/command` với timeout `RPC_TIMEOUT_MS` (3000ms). Không bao giờ trả ACK giả nếu TV2 chưa bật hoặc thiết bị timeout (`DEVICE_TIMEOUT` / `GATEWAY_UNREACHABLE`).
   - Nếu TV2 đặt path khác (ví dụ `/command` thay vì `/api/command`), chỉ cần chỉnh 2 URL tại `rpc_handler.py`.
3. **`gateway/bridge/mqtt_adapter.py`** (`MQTTAdapter._sync_worker_loop` & `_process_single_rpc`):
   - Tự đọc bảng `events WHERE synced_coreiot = 0` trong SQLite chung → publish lên CoreIOT → chỉ set `synced_coreiot = 1` sau PUBACK.
   - Nhận RPC từ CoreIOT → gọi `RPCHandler.handle_command(...)` → trả response về CoreIOT kèm `rpc_latency_ms`.
4. **`gateway/web/app.py`** (`_detector_scan_loop`):
   - Đã có vòng lặp nền mỗi 2 giây gọi `EventDetector.scan_existing_events()` (idempotent) để tự động phát hiện 6 loại sự kiện N06 từ các dòng raw event do TV2 ghi trực tiếp vào SQLite.
5. **`gateway/run_all.py`**:
   - Khi `MOCK_MODE=false`, launcher tự động **tắt** Mock Gateway trên port `8000`, chỉ chạy Web UI (T10/N06 trên `:8080`) và MQTT/RPC Adapter (T08).
