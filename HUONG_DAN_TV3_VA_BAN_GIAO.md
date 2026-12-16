# SỔ TAY HƯỚNG DẪN CHẠY, DEMO & BÀN GIAO — THÀNH VIÊN 3 (PUZZLENET)

> **Tài liệu dành cho:** Thành viên 3 (Cloud & Analytics), đồng đội TV1/TV2 và bất kỳ ai cần chạy lại hệ thống từ con số 0 trên máy Windows mới.  
> **Phạm vi thực tế trong repo:** Toàn bộ phần MVP lõi của TV3 (**T08, T10, T11, T12, T13, N06**) chạy sẵn ở chế độ `MOCK_MODE=true` và sẵn sàng chuyển sang `MOCK_MODE=false` khi ghép mạch TV1/TV2. *(Chưa triển khai AI dự phòng T09\*).*

---

## 1. TỔNG QUAN 1 PHÚT (TV3 ĐÃ LÀM GÌ?)

### Sơ đồ luồng dữ liệu tổng thể
```text
[Hộp A + Hộp B (TV1/TV2)]  ──(USB Serial / hoặc Mock Gateway :8000)──►  [PC Gateway - T08]
                                                                               │
                              ┌────────────────────────────────────────────────┼──────────────────────────────┐
                              ▼                                                ▼                              ▼
               [SQLite: puzzlenet.db]                          [Local Web :8080 (chạy offline)]     [CoreIOT Cloud (MQTT/RPC)]
               • Bảng sessions                                 • Trang "/"          -> T10          • T11: Dashboard biểu đồ + nút RPC
               • Bảng events (chống trùng, hàng đợi offline)   • Trang "/analytics" -> N06          • T12: RuleChain 3 cảnh báo Alarm
               • Bảng commands (nhật ký lệnh + latency)                                             • T13: Notification chuông/Email
```

### Phân biệt ranh giới 3 thành phần trên PC Gateway (tránh bị nhầm trùng chức năng)

| Mã điểm | Tên gọi | Đường dẫn / Cách chạy | Nhiệm vụ duy nhất |
|---|---|---|---|
| **T08** | **PC Gateway 2 chiều** | Dịch vụ Python chạy nền trong cửa sổ đen (`start.bat`, không cần mở trình duyệt) | Trung chuyển dữ liệu 2 chiều giữa Gateway Core/SQLite và CoreIOT qua MQTT QoS 1; tự lưu hàng đợi khi mất mạng và nhận lệnh RPC từ Cloud đẩy xuống thiết bị. |
| **T10** | **Local Operator Panel** | `http://localhost:8080/` | Bảng vận hành & điều khiển **tức thời tại chỗ** (đèn kết nối, nút START/PAUSE/RESUME/RESET, chọn độ khó N=3..6, tiến độ A/B, 20 lệnh gần nhất). Hoạt động 100% khi rút Internet. |
| **N06** | **Event Analytics** | `http://localhost:8080/analytics` | Trang **phân tích lịch sử độc lập**: có Event Detector tự phát hiện 6 loại sự kiện cấp ứng dụng, lưu bền SQLite chống trùng, lọc theo loại/phiên/giờ, vẽ 3 biểu đồ cục bộ và xuất CSV. |

### 2 nguyên tắc an toàn tuyệt đối của hệ thống
1. **Không bao giờ lộ đáp án bí mật (`numbers[]`):** Bộ lọc `sanitize_payload` tự động xóa bỏ `numbers[]` trước khi lưu SQLite, gửi telemetry lên CoreIOT hay hiển thị trên T10, T11, N06.
2. **Không bao giờ đưa bí mật lên GitHub:** File `.env` (chứa `COREIOT_ACCESS_TOKEN`) đã nằm trong `.gitignore`. Email, mật khẩu và `jwt_token` chỉ dùng tạm trong RAM khi chạy script, tuyệt đối không lưu ra file.

---

## 2. BẢN ĐỒ FILE (FILE NÀO LÀM VIỆC GÌ?)

| File / Thư mục | Vai trò (1 câu dễ hiểu) |
|---|---|
| `setup.bat` | Tạo môi trường Python `.venv`, cài toàn bộ thư viện và tạo sẵn `.env` từ `.env.example`. |
| `setup_coreiot.bat` | Chạy script tự động tạo Device, Device Profile, RuleChain (T12), Dashboard (T11), Notification (T13) trên CoreIOT và tự điền Token vào `.env`. |
| `fix_dashboard.bat` | Dựng lại `PuzzleNet-Dashboard-T11` khớp chính xác danh sách widget thật trên CoreIOT v4.3 (và đặt khung thời gian mặc định 15 phút). |
| `start.bat` | Khởi động toàn bộ PC Gateway (Mock Gateway `:8000` nếu `MOCK_MODE=true`, cầu nối MQTT/RPC T08 và Web Local `:8080`). |
| `.env.example` | File cấu hình mẫu an toàn (không chứa token thật) dùng để tạo file `.env`. |
| `gateway/run_all.py` | Bộ điều phối khởi chạy chung do `start.bat` gọi. |
| `gateway/bridge/` | Lõi tầng T08 gồm `mock_gateway.py` (mô phỏng Hộp A/B + 6 kịch bản demo), `mqtt_adapter.py` (MQTT QoS 1 + hàng đợi offline), `rpc_handler.py` (kiểm tra lệnh & đo latency), `protocol.py` (luật Protocol v1 & lọc `numbers[]`). |
| `gateway/db/sqlite_store.py` | Lớp lưu trữ SQLite với đúng 3 bảng `sessions`, `events` (`UNIQUE(event_id)`), `commands`. |
| `gateway/web/` | Máy chủ web FastAPI (`app.py`), bộ phát hiện 6 sự kiện (`event_detector.py`) và giao diện HTML/CSS/JS thuần trong `static/` (không dùng CDN ngoài, chạy được khi mất mạng). |
| `coreiot/` | Chứa script tự động hóa (`setup/provision_coreiot.py`, `setup/fix_dashboard.py`), file JSON đã export (`dashboard/puzzlenet_t11_dashboard.json`, `rulechain/puzzlenet_rulechain.json`) và tài liệu thao tác CoreIOT CE. |
| `tests/` | Script kiểm thử tích hợp (`integration/test_mock_and_api.py`, `test_tc09_to_tc13.py`, `test_s1_telemetry.py`, `test_s1_rpc_mock.py`) và kết quả CSV đo ở chế độ MOCK (`results/`). |
| `docs/` | Tài liệu chốt giao thức (`protocol.md`), hướng dẫn ghép TV2 (`TV2_INTEGRATION_GUIDE.md`) và khung báo cáo + checklist minh chứng (`TV3_REPORT_AND_EVIDENCE_CHECKLIST.md`). |
| `demo/evidence/` | Thư mục chia sẵn `T08/`, `T10/`, `T11/`, `T12/`, `T13/`, `N06/` để lưu ảnh chụp màn hình và video demo. |

---

## 3. HƯỚNG DẪN CÀI ĐẶT & CHẠY TỪ CON SỐ 0 (CHO BẤT KỲ MÁY MỚI NÀO)

> **Yêu cầu duy nhất trên máy mới:** Đã cài **Python 3.10+** (có tick *Add Python to PATH* khi cài).

### Bước 1: Cài môi trường Python
1. Mở thư mục dự án trên Windows Explorer.
2. Nhấp đúp chuột (double-click) vào **`setup.bat`**.
3. Chờ màn hình đen cài thư viện xong và hiện `[XONG] Cai dat thanh cong!`, nhấn phím bất kỳ để đóng.

### Bước 2: Cấu hình CoreIOT (chọn 1 trong 2 cách)

#### Cách 1 — Tự động hoàn toàn (Khuyên dùng, mất 1 phút)
1. Mở trình duyệt Chrome/Edge, đăng nhập sẵn vào tài khoản CoreIOT (`https://app.coreiot.io`).
2. Nếu bạn đăng nhập CoreIOT bằng **Google** (không có mật khẩu riêng), lấy `jwt_token` chỉ bằng 3 thao tác:
   - Nhấn phím **`F12`** trên trang CoreIOT → chuyển sang tab **`Console`**.
   - Gõ đúng lệnh sau rồi nhấn **Enter**:
     ```javascript
     copy(localStorage.jwt_token)
     ```
   - *(Nếu trình duyệt hỏi `allow pasting`, gõ `allow pasting` + Enter trước rồi gõ lại lệnh trên).* Token lúc này đã nằm gọn trong Clipboard.
3. Quay lại thư mục dự án, nhấp đúp **`setup_coreiot.bat`**:
   - Dòng hỏi `CoreIOT URL [https://app.coreiot.io]:` → nhấn **Enter**.
   - Dòng hỏi `Lua chon [1]:` → nhấn **Enter** *(chọn `[1]` dùng JWT token; nếu có email/mật khẩu riêng thì gõ `2` + Enter)*.
   - Dòng hỏi `Dan jwt_token (hoac copy san vao Clipboard roi nhan Enter):` → nhấn **Enter** để script tự đọc Clipboard.
4. Script sẽ tự tạo `PuzzleNet-RuleChain`, `PuzzleNet-Gateway-01`, tự điền `COREIOT_HOST` + `COREIOT_ACCESS_TOKEN` vào file `.env`, tạo Dashboard `PuzzleNet-Dashboard-T11`, tạo Notification Rule và gửi thử 1 bản tin MQTT thật.
5. Nếu mở Dashboard trên CoreIOT v4.3 thấy widget chưa chuẩn hoặc cần dựng lại khung 15 phút: copy lại `jwt_token` như bước 2 rồi nhấp đúp **`fix_dashboard.bat`** (nhấn Enter 3 lần).

#### Cách 2 — Cấu hình thủ công (khi không chạy script tự động)
1. Trong thư mục gốc, sao chép file `.env.example` thành `.env`.
2. Mở `.env` bằng Notepad, điền 2 dòng đầu (giữ nguyên `MOCK_MODE=true` để demo không cần mạch):
   ```env
   COREIOT_HOST=app.coreiot.io
   COREIOT_ACCESS_TOKEN=<dán Access Token của PuzzleNet-Gateway-01>
   ```
3. Trên giao diện Web CoreIOT:
   - Vào **Rule chains → `+` → Import rule chain** → chọn file `coreiot/rulechain/puzzlenet_rulechain.json`, sau đó gắn vào Device Profile của `PuzzleNet-Gateway-01` *(chú ý: chỉ gắn vào profile riêng `PuzzleNet-Profile`, không sửa profile dùng chung nếu có thiết bị khác)*.
   - Vào **Dashboards → `+` → Import dashboard** → chọn file `coreiot/dashboard/puzzlenet_t11_dashboard.json`.
   - Cấu hình Notification Rule (T13) theo 4 bước trong `coreiot/rulechain/T12_T13_RULECHAIN_NOTIFICATION_SPEC.md`.

### Bước 3: Khởi động Gateway và mở 3 màn hình làm việc
1. Nhấp đúp **`start.bat`**.
2. **Giữ nguyên cửa sổ đen này mở suốt quá trình chạy/demo** (đây chính là lớp dịch vụ nền **T08**).
3. Mở trình duyệt vào đủ 3 trang:
   - **T10 Local Operator Panel:** `http://localhost:8080/`
   - **N06 Event Analytics:** `http://localhost:8080/analytics`
   - **CoreIOT Dashboard (T11):** Link `https://app.coreiot.io/dashboards/...` đã in ở cuối cửa sổ `setup_coreiot.bat` / `fix_dashboard.bat`.

---

## 4. HƯỚNG DẪN BẤM DEMO & KIỂM THỬ TỪNG KỊCH BẢN (TC08 – TC13)

> Mẹo quay video/chấm điểm: Xếp 2 cửa sổ cạnh nhau — nửa trái mở `http://localhost:8080/`, nửa phải mở `PuzzleNet-Dashboard-T11` trên CoreIOT, góc dưới để lộ cửa sổ đen `start.bat`.

### Bảng kịch bản bấm demo trực tiếp

| Testcase | Bấm ở đâu | Nhìn ở đâu | Thấy gì là ĐẠT |
|---|---|---|---|
| **TC09** (RPC 2 chiều từ CoreIOT) | Trên **CoreIOT Dashboard (`PuzzleNet-Dashboard-T11`)**, bấm lần lượt các nút màu: `SET_DIFFICULTY (N=4)`, `START`, `PAUSE`, `RESUME`, `RESET` *(hoặc gõ lệnh trong `RPC Debug Terminal`)*. | Nhìn mục **3. Giám sát Hộp A & B**, mục **5. Nhật ký Lệnh & Lỗi RPC** trên `http://localhost:8080/` và cửa sổ đen `start.bat`. | Trạng thái `state` đổi tức thì (`IDLE → SHOWING → PAUSED → SHOWING → IDLE`); bảng nhật ký hiện nguồn `COREIOT_RPC`, trạng thái `ACK` và số đo `latency_ms` thực tế, không bị timeout. |
| **TC10** (Alarm Sai 3 lần & Timeout + Notification) | Trên `http://localhost:8080/`, mục **4. Bộ Kích hoạt Kịch bản Demo**, bấm **`Nhập sai 3 lần (FAIL / T12)`**, sau đó bấm **`SESSION TIMEOUT (T12)`**. | Nhìn bảng **`Alarms Table`** và biểu tượng **Chuông thông báo** (góc trên bên phải) trên CoreIOT. | Hiện 2 cảnh báo thật: `WRONG_LIMIT_EXCEEDED` (**CRITICAL**) và `SESSION_TIMEOUT` (**MAJOR**); chuông Notification bật số thông báo mới có mốc giờ khớp Alarm. |
| **TC12** (Node A mất kết nối >6000ms & phục hồi) | Trên `http://localhost:8080/`, bấm **`Node A mất kết nối (6000ms)`** và chờ đủ **6 giây**. Sau đó bấm **`Node A kết nối lại (Clear Alarm)`**. | Nhìn đèn **`ESP-NOW ↔ Node A`** trên `/` (đếm từ `0ms` lên `6000ms`) và **`Alarms Table`** trên CoreIOT. | Đủ 6000ms: đèn Node A chuyển **đỏ (`OFFLINE`)**, CoreIOT nổ Alarm `NODE_A_OFFLINE` (**CRITICAL**) + chuông Notification. Khi bấm kết nối lại: đèn Node A **xanh (`ONLINE`)** và Alarm `NODE_A_OFFLINE` tự chuyển **`CLEARED`**. |
| **TC11** (Mất mạng vẫn chơi local & tự đồng bộ lại) | **Ngắt Wi-Fi** trên laptop *(hoặc bấm nút **`Ngắt MQTT`** cạnh đèn MQTT trên `/` khi ở MOCK)*. Tiếp theo bấm `START`/`RESET` hoặc **`Chơi thắng chuẩn N=3`** trên `/`. Cuối cùng **bật lại Wi-Fi** *(hoặc bấm **`Nối lại MQTT`**)*. | Nhìn đèn **`MQTT ↔ CoreIOT`** và nhãn **`Queue: <số>`** trên `http://localhost:8080/`, cùng biểu đồ CoreIOT. | Lúc mất mạng: trang `/` vẫn bấm điều khiển mượt, đèn MQTT đỏ và `Queue` tăng lên (>0). Khi có mạng lại: đèn MQTT xanh, `Queue` tự xả về **`0`** và dữ liệu đẩy đủ lên CoreIOT đúng mốc giờ gốc. |
| **TC08** (Chống ghi trùng `event_id`) | Trên `http://localhost:8080/`, bấm **`Gửi trùng event_id (TC08 Dedup)`**. | Nhìn hộp thông báo kết quả kịch bản bên dưới và ô **`Ghi trùng trong DB`** trên `/analytics`. | Hộp kết quả báo gửi lặp cùng `event_id='A-00018'` nhưng chỉ ghi **1 bản ghi**, chặn gói trùng; ô `Ghi trùng trong DB` trên `/analytics` luôn bằng **`0`**. |
| **TC13** (N06 lọc, biểu đồ, CSV & lưu bền qua F5/restart) | Mở `http://localhost:8080/analytics` → chọn lọc **`Loại sự kiện`** (vd `SESSION_COMPLETED` hoặc `WRONG_STREAK_WARNING`) và **`Session ID`** → bấm **`Áp dụng lọc`** → bấm **`Xuất CSV`**. Sau đó nhấn **`F5`**, rồi **tắt hẳn `start.bat`**, mở lại `start.bat` và F5 lại `/analytics`. | Nhìn file CSV tải về, 3 biểu đồ Canvas và **Bảng Lịch sử Sự kiện Bền vững** sau khi khởi động lại. | File `puzzlenet_analytics_events.csv` mở ra đúng dữ liệu lọc (không có `numbers[]`); sau F5 và tắt/bật lại server, toàn bộ sự kiện, KPI và 3 biểu đồ vẫn còn nguyên **100%**. |

### Chạy bộ kiểm thử tự động `pytest` (local)
Mở PowerShell tại thư mục dự án và chạy:
```powershell
.\.venv\Scripts\python.exe -m pytest tests/integration -v
```

**Trạng thái kiểm thử trung thực hiện tại:**
- **Chế độ MOCK / Local (đã chạy thực tế):** **12/12 test PASSED**, sinh sẵn 3 file số liệu đo thực tế:
  - `tests/results/tc08_dedup_mock.csv`: gửi lặp 25 gói cùng `A-00018` → lưu `1`, chặn `24`, tỷ lệ trùng DB = `0.0%`.
  - `tests/results/tc09_rpc_latency_mock.csv`: 25/25 lệnh RPC `ACK` (`min=20ms`, `mean=36.32ms`, `p95=59ms`, `max=77ms` — đo bằng `time.perf_counter()` trên loopback local).
  - `tests/results/tc11_offline_sync_mock.csv`: 10/10 sự kiện tạo khi offline phục hồi `100%` sau PUBACK và giữ nguyên timestamp gốc.
- **Chế độ Phần cứng thật TV1/TV2 (`MOCK_MODE=false`):** **`NOT TESTED`** (chưa có mã nguồn & mạch Hộp A/Hộp B của TV1/TV2 trong repo hiện tại).

---

## 5. HƯỚNG DẪN GHÉP MẠCH THẬT CHO TV1 & TV2 (CHUYỂN SANG `MOCK_MODE=false`)

Khi TV2 hoàn tất Gateway Core + USB Serial nối với YoloUNO (Hộp B) và ESP32-S3 (Hộp A), TV3 không cần viết lại UI hay MQTT mà chỉ cần đối chiếu đúng hợp đồng sau:

### 1. Hợp đồng TV2 cần giữ đúng (chi tiết trong `docs/protocol.md`)
- **3 HTTP API** chạy tại `http://127.0.0.1:8000`:
  1. `GET /api/status`: trả JSON có `serial_connected`, `node_a_online` (`true`/`false`), `node_b_online`, `session_id`, `state`, `difficulty`, `step_a`, `step_b`, `wrong_a`, `wrong_b` (**tuyệt đối không trả `numbers[]`**).
  2. `POST /api/command`: nhận `{"cmd_id", "source", "method", "params"}` cho 5 lệnh `START`, `PAUSE`, `RESUME`, `RESET`, `SET_DIFFICULTY`; chuyển xuống YoloUNO và trả `{"cmd_id", "ok", "session_id", "state", "error", "latency_ms"}`.
  3. `GET /api/events`: truy vấn sự kiện đã lưu (hỗ trợ lọc `event_type`, `session_id`, `from_utc`, `to_utc`).
- **3 bảng SQLite dùng chung** trong file DB (đúng schema tại `gateway/db/sqlite_store.py`, WAL mode):
  1. `sessions` (`session_id`, `difficulty`, `status`, `wrong_a`, `wrong_b`, `reset_count`, `started_at_utc`, `ended_at_utc`, `duration_a_ms`, `duration_b_ms`).
  2. `events` (`id`, `event_id UNIQUE`, `session_id`, `src`, `event_type`, `seq`, `t_ms`, `received_at_utc`, `payload_json`, `synced_coreiot` — **TV2 chèn event mới để `synced_coreiot = 0`** để `mqtt_adapter.py` tự đẩy lên CoreIOT).
  3. `commands` (`cmd_id`, `source`, `method`, `params_json`, `status`, `response_json`, `latency_ms`, `created_at_utc`).

### 2. Chỉ cần sửa 3 dòng trong `.env` khi chuyển sang mạch thật
```env
MOCK_MODE=false
GATEWAY_API_URL=http://127.0.0.1:8000
SQLITE_DB_PATH=./gateway/db/puzzlenet.db
```
Khi đặt `MOCK_MODE=false` và chạy `start.bat`:
- `gateway/run_all.py` sẽ **tự tắt Mock Gateway** ở cổng `8000`, nhường cổng `8000` cho Gateway Core thật của TV2.
- Khu vực nút kịch bản giả lập trên `http://localhost:8080/` tự động ẩn đi, nhãn chuyển thành **`LIVE MODE (TV2 GATEWAY)`**.
- Nếu Gateway Core của TV2 chưa bật hoặc thiết bị không phản hồi, TV3 sẽ báo đúng lỗi `GATEWAY_UNREACHABLE` / `DEVICE_TIMEOUT` (không bao giờ trả `ACK` giả).

### 3. Vị trí file cần chỉnh nếu API thật của TV2 khác URL hoặc tên trường
- **`gateway/bridge/rpc_handler.py`:** Sửa đường dẫn `/api/status` hoặc `/api/command` trong `fetch_gateway_status()` và `handle_command()` nếu TV2 đặt endpoint khác.
- **`gateway/bridge/protocol.py`:** Chỉnh ánh xạ khóa telemetry trong `build_coreiot_telemetry()` nếu TV2 đặt tên khóa JSON hơi khác.
- **`gateway/web/app.py`:** Vòng lặp nền `_detector_scan_loop()` tự quét SQLite mỗi 2 giây gọi `EventDetector.scan_existing_events()` nên sự kiện mới TV2 ghi thẳng vào SQLite sẽ tự động xuất hiện trên N06 `/analytics` không bị trùng.

---

## 6. XỬ LÝ NHANH CÁC LỖI THƯỜNG GẶP

| Triệu chứng / Lỗi | Nguyên nhân | Cách xử lý ngay |
|---|---|---|
| Chạy `setup_coreiot.bat` báo **`HTTP 401`** khi đăng nhập Email/Mật khẩu | Tài khoản CoreIOT đăng nhập bằng **Google SSO**, không có mật khẩu nội bộ. | Chọn mặc định **`[1]`** (dùng `jwt_token`), mở CoreIOT trên Chrome → **F12 → Console** → gõ `copy(localStorage.jwt_token)` → quay lại terminal nhấn Enter. |
| Biểu đồ trên CoreIOT bị **trống** dù đã gửi dữ liệu trước đó | Thanh khung thời gian màu xanh trên đầu Dashboard đang để **"trong 1 phút"**. | Bấm vào đồng hồ trên thanh xanh trên cùng của Dashboard → đổi từ `1 phút` sang **`15 phút`** (hoặc chạy `fix_dashboard.bat` để đặt mặc định 15 phút). |
| Chạy `start.bat` báo lỗi **không mở được cổng `8080` hoặc `8000`** | Còn 1 cửa sổ `start.bat` cũ đang chạy ngầm hoặc phần mềm khác chiếm cổng. | Đóng tất cả cửa sổ đen `start.bat` cũ rồi mở lại; hoặc mở `.env` đổi `GATEWAY_WEB_PORT=8081` rồi vào `http://localhost:8081/`. |
| Báo **`[LOI] Chua co .venv`** khi chạy `start.bat` / `setup_coreiot.bat` | Chưa chạy bước cài môi trường ban đầu. | Chạy **`setup.bat`** trước cho tới khi báo `[XONG]`. |
| Mở chỉnh sửa Widget trên CoreIOT không thấy đủ mục `RPC / Nâng cao` | Giao diện CoreIOT mặc định mở ở chế độ *Cơ bản (Basic)*. | Trong cửa sổ chỉnh sửa Widget, gạt công tắc góc trên sang chế độ **`Nâng cao (Advanced)`** để xem toàn bộ cấu hình JSON/RPC. |
| Bấm nút lệnh khi `MOCK_MODE=false` báo **`GATEWAY_UNREACHABLE`** | Gateway Core của TV2 chưa chạy ở `GATEWAY_API_URL` (`:8000`). | Khởi động chương trình Gateway của TV2 trước; nếu muốn test lại không cần phần cứng thì đổi `.env` về `MOCK_MODE=true`. |

---

## 7. PHAO TRẢ LỜI NHANH KHI DEMO & VẤN ĐÁP (6 CÂU HỎI TRỌNG TÂM TV3)

### Câu 1: Vì sao Hộp B giữ đáp án chứ không đặt trên CoreIOT? Mất Internet thì sao?
- Đặt nguồn sự thật (đáp án, FSM, giữ biến trở 3s, mở servo) ở Hộp B giúp phản hồi phần cứng đạt mức **mili-giây**, không phụ thuộc độ trễ mạng.
- Khi mất Internet, Hộp A + Hộp B và trang **Local Operator Panel (`/` - T10)** vẫn chơi và điều khiển trọn vẹn.
- PC Gateway ghi tạm sự kiện vào SQLite với cờ `synced_coreiot = 0` và **tự động đồng bộ lại lên CoreIOT** kèm mốc giờ gốc ngay khi có mạng.

### Câu 2: T08 (PC Gateway 2 chiều) khác T06 (ESP-NOW) thế nào? Chứng minh 2 chiều ra sao?
- **T06** là giao tiếp không dây trực tiếp giữa 2 vi điều khiển (Hộp A ↔ Hộp B qua ESP-NOW); còn **T08** là cầu nối ở tầng PC Gateway giữa hệ thống cục bộ (Serial/API + SQLite) và đám mây CoreIOT (MQTT/RPC).
- Chứng minh **2 chiều** qua **TC09**: chiều lên publish telemetry/event lên `v1/devices/me/telemetry` (QoS 1); chiều xuống subscribe `v1/devices/me/rpc/request/+`, đẩy lệnh tới Gateway/thiết bị và trả `COMMAND_RESULT` kèm `rpc_latency_ms` về `v1/devices/me/rpc/response/{request_id}`.

### Câu 3: RuleChain (T12) xử lý điều gì mà Game Controller trên Hộp B không tự làm? Notification (T13) hiện ở đâu?
- Game Controller trên Hộp B chỉ điều khiển luật chơi tức thời của 1 phiên tại chỗ; **RuleChain (T12)** giám sát ở cấp hệ thống/Cloud: quản lý vòng đời Alarm (`Create / Clear / Acknowledge`) cho 3 sự cố (`wrong_attempts >= 3`, `TIMEOUT`, `node_a_online == false/true`) và lưu lịch sử tập trung từ xa.
- Đặc biệt nhánh `node_a_online` dùng Switch chỉ clear Alarm khi `node_a_online == true`, không bao giờ xóa nhầm Alarm khi bản tin telemetry thiếu trường này.
- **Notification (T13)** tự động nổ tại **Notification Center (biểu tượng chuông Web)** trên CoreIOT (và Email nếu server bật SMTP) ngay khi Alarm được tạo.

### Câu 4: T10 (`/`) và N06 (`/analytics`) khác nhau ở đâu? F5 hay tắt/bật server có mất dữ liệu không?
- **T10 (`/`)** là bảng điều khiển **thời gian thực tại chỗ** (xem đèn kết nối, bấm START/PAUSE/RESUME/RESET, chọn độ khó, xem tiến độ hiện tại và 20 lệnh gần nhất).
- **N06 (`/analytics`)** là dashboard **phân tích lịch sử riêng**: có Event Detector tự phát hiện 6 loại sự kiện cấp ứng dụng, bộ lọc SQL có tham số theo loại/phiên/giờ, 3 biểu đồ thống kê cục bộ và xuất CSV.
- Toàn bộ sự kiện được lưu bền vào **SQLite (`gateway/db/puzzlenet.db`)**, nên nhấn **F5** hoặc tắt hẳn `start.bat` rồi mở lại dữ liệu vẫn còn nguyên 100% (đã kiểm chứng **TC13**).

### Câu 5: Làm sao chống ghi trùng sự kiện khi retry và chống lộ đáp án bí mật?
- **Chống trùng:** Mọi sự kiện đều có khóa `event_id` duy nhất với ràng buộc `UNIQUE(event_id)` trong bảng SQLite `events` (và Event Detector sinh `event_id` định danh cố định theo phiên/lệnh), nên gói gửi lặp bị chặn hoàn toàn — tỷ lệ ghi trùng = `0%` (**TC08**).
- **Chống lộ đáp án:** Mảng số bí mật `numbers[]` chỉ nằm trong bộ nhớ Hộp B; hàm `sanitize_payload` tại Gateway chủ động lọc bỏ mọi khóa nhạy cảm trước khi lưu DB, gửi MQTT lên CoreIOT hay render trên T10/T11/N06.

### Câu 6: Vì sao hiện tại chưa làm AI T09\*?
- Tuân thủ nguyên tắc khóa **MVP Gate G3** trong kế hoạch nhóm: chỉ mở nhánh `feature/ai-gateway` làm mục dự phòng **T09\*** sau khi toàn bộ 7 điểm lõi (`T06, T07, T08, T10, T11, T12, T13`) và `N06` đã ghép thông trên phần cứng thật và thu đủ dữ liệu phiên chơi thật để huấn luyện `IsolationForest` (không tự bịa dữ liệu hay dùng `if/else` gọi là AI).
