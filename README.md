# PuzzleNet — Trò chơi giải đố hai trạm IoT

PuzzleNet kết hợp bài chơi ghi nhớ màu và xác nhận số bí mật trên hai hộp vật lý. Hộp A trình diễn chuỗi LED và nhận câu trả lời bằng nút nhấn; hộp B điều phối ba lượt, đọc núm xoay và điều khiển servo mở chốt. Máy tính lưu lịch sử, cung cấp giao diện vận hành cục bộ và kết nối CoreIOT để giám sát, điều khiển, cảnh báo từ xa.

README này là hướng dẫn chung để lắp phần cứng, cấu hình, nạp chương trình và chạy toàn bộ dự án. Các lệnh bên dưới dành cho **PowerShell tại thư mục gốc dự án**.

## 1. Luật chơi

1. Khi hệ thống sẵn sàng, chọn độ khó ban đầu **N = 3, 4, 5 hoặc 6**, rồi bấm **Bắt đầu**.
2. Mỗi phiên gồm **ba lượt A → B**. Độ dài chuỗi của ba lượt lần lượt là **N, N+1, N+2**; đây là số bước màu trong chuỗi, không phải số LED bật đồng thời. Bốn màu có thể xuất hiện lặp lại.
3. Hộp A trình diễn chuỗi; người chơi ghi nhớ rồi nhấn đúng các nút theo thứ tự. Thao tác nhấn trong lúc trình diễn không được tính là câu trả lời.
4. Khi nhập đúng toàn bộ chuỗi, LCD hộp A hiển thị **một số bí mật của lượt hiện tại**, thuộc các mức 10, 20, …, 90. Người chơi xoay núm trên hộp B đến số đó và giữ ổn định **3 giây**.
5. **Chỉ xác nhận đúng số hiện tại mới được chuyển lượt.** Sau lượt ba, hệ thống hoàn tất phiên và servo mở chốt. Số bí mật của lượt mới không lặp số của lượt liền trước.
6. Cả phiên dùng chung **giới hạn ba lỗi**, cộng lỗi nhập màu ở A và lỗi giữ sai số ở B. Lỗi thứ ba làm phiên thất bại; chuyển lượt không cấp lại số lần thử. Nếu sai ở A nhưng còn lần thử, A trình diễn lại chuỗi. Nếu sai ở B, cần xoay rời mức vừa thử trước khi xác nhận lại.

Ví dụ N=3: lần lượt ghi nhớ **3 → 4 → 5 màu**. Thời gian sáng/nghỉ ở lượt đầu là 600/300 ms; mỗi lượt sau nhân thời gian với 5/6, tương ứng tốc độ chớp tăng xấp xỉ 20%. Các mức núm được lượng tử hóa theo bước 10 trong khoảng 0–100.

**Tạm dừng/Tiếp tục** giữ tiến độ; thời gian tạm dừng không tính vào thời gian giữ núm. **Đặt lại** hủy phiên hiện tại, đưa hệ thống về trạng thái chờ và đóng chốt. Chọn độ khó trước khi bắt đầu phiên mới. Mất liên kết giữa hai hộp quá ngưỡng khi đang chơi có thể làm phiên thất bại.

## 2. Kiến trúc và tính năng

```mermaid
flowchart LR
    A["Hộp A: ESP32-S3\nLED, nút nhấn, LCD"] <-->|ESP-NOW, kênh 1| B["Hộp B: Yolo UNO\nNúm xoay, LCD, servo"]
    B <-->|USB Serial, 115200 baud| C["Gateway Core\nHTTP API :8000"]
    C <--> D[(SQLite)]
    C <-->|HTTP| W["Web PC :8080\nĐiều khiển và phân tích"]
    D <--> W
    W <-->|MQTT telemetry / RPC| I["CoreIOT\nDashboard, RuleChain, thông báo"]
    P["Điện thoại / trình duyệt"] <-->|Wi-Fi SoftAP, HTTP| B
```

| Thành phần | Chức năng |
|---|---|
| Hộp A | Trình diễn LED, chống dội nút, so khớp từng bước, báo lỗi/tiến độ, hiển thị số bí mật trên LCD. |
| Hộp B | Quản lý mã phiên và ba lượt, sinh chuỗi/số, tính tổng lỗi, xác nhận núm giữ 3 giây, điều khiển servo, phối hợp A qua ESP-NOW. |
| Web trên hộp B (T07) | Xem trạng thái và điều khiển phiên trực tiếp qua Wi-Fi của B. |
| Gateway PC (T08) | Nhận sự kiện Serial, xác nhận và chống ghi trùng, lưu SQLite, gửi telemetry MQTT QoS 1, nhận và phản hồi RPC. |
| Web vận hành PC (T10) | Chọn N, bắt đầu/tạm dừng/tiếp tục/đặt lại; xem ba tuyến kết nối, tiến độ và lịch sử lệnh. |
| CoreIOT (T11–T13) | Dashboard từ xa, nút RPC, RuleChain tạo alarm và quy tắc chuyển thông báo đến nhóm nhận. |
| Lịch sử và thống kê (N06) | Lọc theo phiên/loại/thời gian, phát hiện sự kiện, thống kê thắng/thua, biểu đồ và xuất CSV. |

Trạng thái quyết định kết quả nằm ở hộp B. PC giữ lịch sử theo mã phiên; các sự kiện đã ghi SQLite có thể chờ gửi bù khi mất Internet. ESP-NOW có xác nhận, truyền lại và nhận diện bản trùng. Nhịp heartbeat là 2 giây, ngưỡng mất liên kết là 6 giây.

## 3. Phần cứng và đấu nối

### 3.1. Thiết bị cần chuẩn bị

- Hộp A: ESP32-S3 N16R8, bốn LED màu, điện trở hạn dòng từng LED, bốn nút màu, một nút đặt lại, LCD 16×2 I²C.
- Hộp B: Yolo UNO ESP32-S3, biến trở 10 kΩ, LCD 16×2 I²C, LED báo sai kèm điện trở, servo và chốt mô hình.
- PC, cáp USB có truyền dữ liệu, dây nối và nguồn phù hợp cho các ngoại vi; kết nối Internet nếu dùng CoreIOT.

**Ngắt nguồn trước khi đấu dây.** GPIO/ADC dùng mức logic 3,3 V. Các ngoại vi phải chung GND với bo điều khiển. Nếu module LCD cấp 5 V có điện trở kéo SDA/SCL lên 5 V, cần chuyển mức hoặc cách cấp nguồn tương thích 3,3 V; không đưa tín hiệu 5 V trực tiếp vào ESP32-S3.

### 3.2. Hộp A — ESP32-S3 N16R8

| Ngoại vi | GPIO | Cách nối |
|---|---|---|
| Nút đỏ | 4 | Một đầu nút vào GPIO, đầu còn lại vào GND. |
| Nút xanh dương | 5 | Như trên. |
| Nút vàng | 6 | Như trên. |
| Nút xanh lá | 7 | Như trên. |
| Nút đặt lại | 15 | Như trên; chức năng nhấn/giữ được xử lý bởi firmware. |
| LED đỏ | 10 | GPIO → điện trở hạn dòng → anode LED; cathode → GND. |
| LED xanh dương | 11 | Như trên. |
| LED vàng | 12 | Như trên. |
| LED xanh lá | 13 | Như trên. |
| LCD SDA / SCL | 8 / 9 | Nối SDA/SCL tương ứng; địa chỉ I²C cấu hình **0x27**. |
| LCD VCC / GND | Theo module / GND | Cấp nguồn tương thích module và mức tín hiệu của bo. |

Các nút dùng `INPUT_PULLUP`: thả là HIGH, nhấn là LOW. Thứ tự màu trong bảng phải khớp nút và LED. Thông số nằm trong [cấu hình hộp A](ESP-Node/include/global.h).

### 3.3. Hộp B — Yolo UNO

| Ngoại vi | GPIO / cổng | Cách nối |
|---|---|---|
| Biến trở 10 kΩ | GPIO 1 — A0 | Đầu trượt → A0; hai đầu ngoài → 3V3 và GND. Không cấp biến trở bằng 5 V. |
| Servo | GPIO 5 — D2 | Dây tín hiệu → D2; dây nguồn → nguồn 5 V phù hợp servo; dây GND chung với Yolo UNO. |
| LCD SDA | GPIO 11 — I²C1 | Nối SDA của LCD; cổng Grove đỏ theo cấu hình hiện tại. |
| LCD SCL | GPIO 12 — I²C1 | Nối SCL của LCD. |
| LCD VCC / GND | Theo module / GND | Bảo đảm tương thích nguồn và logic; địa chỉ cấu hình **0x21**. |
| LED báo sai | GPIO 7 — D4 | GPIO → điện trở → LED → GND. |
| LED trạng thái chốt | GPIO 48 | Được firmware sử dụng làm chỉ báo trạng thái. |

PWM servo là **50 Hz**; độ rộng xung khóa/mở hiện tại là **1500/1600 µs**. Kiểm tra cơ cấu thực tế trước khi gắn chốt vì vị trí phụ thuộc servo và cách lắp. Không lấy dòng cấp servo từ chân GPIO.

Nguồn cấu hình: [phần cứng hộp B](YoloUno-Node/include/box_b_config.h). Hai hộp **không cần dây tín hiệu nối trực tiếp**; PC nối USB với B để vận hành. USB của A dùng cấp nguồn/nạp chương trình.

### 3.4. Ghép hai hộp bằng MAC

Hai hộp dùng **Wi-Fi Station MAC**, không dùng MAC Bluetooth hoặc mặc định lấy MAC SoftAP.

1. Đọc MAC Wi-Fi Station của từng bo qua thông tin chẩn đoán Serial; B cũng cung cấp thông tin MAC trong trạng thái thiết bị. Serial Monitor đặt 115200 baud.
2. Điền MAC của B vào `NODE_B_PEER_MAC` trong [khởi tạo hộp A](ESP-Node/src/main.cpp).
3. Điền MAC của A vào `NODE_A_MAC` trong [cấu hình hộp B](YoloUno-Node/include/box_b_config.h).
4. Giữ `ESPNOW_DEFAULT_CHANNEL=1` đồng nhất giữa hai hộp; SoftAP của B sử dụng cùng kênh. Biên dịch và nạp lại bo có thay đổi.

MAC đã có trong mã dành cho cặp bo đang dùng; phải cập nhật nếu thay bo. Đóng Serial Monitor trước khi mở gateway vì chỉ một chương trình được giữ cổng USB Serial của B.

## 4. Cài đặt môi trường PC

Cần Python **3.10 trở lên** có trong PATH, trình duyệt và PlatformIO CLI hoặc extension PlatformIO trong VS Code để nạp ESP32. Các phụ thuộc Python được khai báo trong [requirements.txt](requirements.txt).

```powershell
# Chạy ở thư mục gốc dự án.
.\setup.bat
```

Lệnh tạo `.venv`, cài thư viện và tạo `.env` nếu chưa có; cấu hình hiện tại được giữ nguyên. Có thể cài thủ công:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
# Chỉ sao chép mẫu khi chưa có .env, tránh ghi đè token/cấu hình đang dùng.
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

PlatformIO cần được cài riêng nếu chưa có. Các lệnh `pio` bên dưới chạy từ terminal đã nhận PlatformIO trong PATH; có thể dùng **Build/Upload** trong extension tương ứng nếu không có `pio` trong PowerShell thường.

## 5. Cấu hình `.env`

Mở `.env` và chỉnh theo hệ thống thực. Không đưa `.env`, `.env.local` hoặc token thật vào Git.

```dotenv
COREIOT_HOST=app.coreiot.io
COREIOT_MQTT_PORT=1883
COREIOT_ACCESS_TOKEN=YOUR_DEVICE_ACCESS_TOKEN_HERE

# Cổng USB Serial của hộp B; thay bằng cổng PC đang nhận.
PUZZLENET_PORT=COM15
GATEWAY_API_URL=http://127.0.0.1:8000
GATEWAY_WEB_HOST=127.0.0.1
GATEWAY_WEB_PORT=8080

PUZZLENET_DB=./gateway/core/data/puzzlenet.sqlite3
SQLITE_DB_PATH=./gateway/db/puzzlenet.db
MOCK_MODE=false
RPC_TIMEOUT_MS=3000
MQTT_SYNC_INTERVAL_MS=1000
ESPNOW_PEER_TIMEOUT_MS=6000
```

| Biến | Ý nghĩa |
|---|---|
| `PUZZLENET_PORT` | Cổng của **hộp B**, không phải A. COM15 là ví dụ cho cặp bo đã dùng. |
| `MOCK_MODE=false` | Chạy với hai bo thật; cần khởi động Gateway Core riêng. |
| `PUZZLENET_DB` | SQLite của Gateway Core: lưu dữ liệu Serial và xử lý lệnh thiết bị. |
| `SQLITE_DB_PATH` | SQLite dùng chung cho lịch sử, thống kê và đồng bộ MQTT. Hai dịch vụ PC phải dùng cùng giá trị này. |
| `GATEWAY_API_URL` | API lõi mà web và bộ xử lý RPC gọi đến. |
| `GATEWAY_WEB_HOST` | `127.0.0.1` cho truy cập trên PC; `0.0.0.0` để lắng nghe các giao diện mạng khi cần truy cập qua LAN. |
| `COREIOT_HOST`, `COREIOT_MQTT_PORT` | Địa chỉ broker và cổng MQTT, không thêm `https://` vào hostname broker. |
| `COREIOT_ACCESS_TOKEN` | Access token **của thiết bị** để gateway kết nối MQTT. |
| `RPC_TIMEOUT_MS` | Thời gian chờ tuyến RPC/API, đơn vị ms. |
| `MQTT_SYNC_INTERVAL_MS` | Chu kỳ kiểm tra hàng chờ đồng bộ. |
| `ESPNOW_PEER_TIMEOUT_MS` | Ngưỡng giám sát peer trong phần mô phỏng PC; ngưỡng của bo thật được cấu hình trong firmware. |

`PUZZLENET_DB` và `SQLITE_DB_PATH` **phải là hai tệp khác nhau**. Chạy các lệnh từ thư mục gốc để các đường dẫn tương đối cùng trỏ tới dữ liệu dự kiến. Khởi động lại cả hai dịch vụ sau khi sửa `.env`; biến môi trường đã đặt trong terminal có thể ưu tiên hơn giá trị trong tệp.

## 6. Biên dịch và nạp firmware

Liệt kê cổng đang có:

```powershell
pio device list
# Có thể dùng Python nếu chưa có pio trong PATH:
.\.venv\Scripts\python.exe -m serial.tools.list_ports
```

**COM11 cho A và COM15 cho B chỉ là ví dụ; kiểm tra lại trên máy hiện tại.** Dừng gateway/Serial Monitor trước khi nạp B.

```powershell
# Hộp A — bản thật (LIVE).
pio run -d ESP-Node -e esp32-s3-devkitc-1
pio run -d ESP-Node -e esp32-s3-devkitc-1 -t upload --upload-port COM11

# Hộp B — bản thật (LIVE).
pio run -d YoloUno-Node -e yolo_uno
pio run -d YoloUno-Node -e yolo_uno -t upload --upload-port COM15
```

Nếu đã nạp đúng phiên bản và không đổi cấu hình, có thể bỏ qua bước này. Có sẵn các môi trường `esp32-s3-mock` và `yolo_uno_mock` phục vụ kiểm thử riêng; không dùng chúng thay cho môi trường LIVE khi trình diễn hai hộp thật.

## 7. Chạy toàn bộ hệ thống với hai bo thật

### Bước 1 — Chuẩn bị thiết bị

Cấp nguồn hai hộp, nối USB dữ liệu từ B đến PC, kiểm tra cổng trong `.env` và đặt `MOCK_MODE=false`. Đóng các Serial Monitor đang dùng cổng của B.

### Bước 2 — Mở Gateway Core trong PowerShell thứ nhất

```powershell
.\.venv\Scripts\python.exe -m uvicorn gateway.core.app:app --host 127.0.0.1 --port 8000
```

Tiến trình này giữ cổng Serial của B, lưu sự kiện và cung cấp API lõi. Giữ terminal chạy.

### Bước 3 — Mở web, phân tích và kết nối MQTT trong PowerShell thứ hai

```powershell
.\start.bat
# Tương đương:
# .\.venv\Scripts\python.exe -m gateway.run_all
```

**`start.bat` không tự mở Gateway Core trong chế độ LIVE.** Cần cả hai terminal. Không khởi chạy thêm một bản gateway dùng cùng COM hoặc cùng cổng HTTP.

### Bước 4 — Kiểm tra và chơi

| Địa chỉ | Vai trò |
|---|---|
| <http://127.0.0.1:8080/> | Giao diện điều khiển và giám sát trên PC. |
| <http://127.0.0.1:8080/analytics> | Thống kê, lọc lịch sử và xuất CSV. |
| <http://127.0.0.1:8080/api/status> | Trạng thái tổng hợp thiết bị và MQTT. |
| <http://127.0.0.1:8000/api/health> | Kiểm tra Gateway Core và Serial. |
| <http://127.0.0.1:8000/docs> | Tài liệu API lõi tự sinh. |

```powershell
Invoke-RestMethod 'http://127.0.0.1:8080/api/status' |
    Select-Object mock_mode,serial_connected,node_a_online,state,difficulty,mqtt_connected,pending_sync_count
```

Trước khi chơi, kiểm tra `mock_mode=false`, `serial_connected=true` và `node_a_online=true`. Nếu cần giám sát từ xa, kiểm tra thêm `mqtt_connected=true`. Chọn N và bắt đầu; ghi mã phiên để tra cứu lại.

Ba tuyến kết nối độc lập: **trang web mở được không có nghĩa bo đang online**. Tương tự, MQTT online không xác nhận ESP-NOW đã kết nối. Khi mất Internet, web PC vẫn phục vụ điều khiển tại chỗ nếu PC–B và A–B còn hoạt động; dữ liệu lưu cục bộ chờ đồng bộ lại.

Để truy cập PC từ điện thoại trong LAN, đặt `GATEWAY_WEB_HOST=0.0.0.0`, khởi động lại web và mở `http://<IP-LAN-của-PC>:8080/`; hai thiết bị phải cùng mạng và firewall cho phép cổng 8080.

### Bước 5 — Dừng hệ thống

Đặt lại nếu cần kết thúc phiên. Nhấn **Ctrl+C ở cả hai terminal** để đóng web/MQTT và Gateway Core, giải phóng cổng Serial. Lịch sử SQLite được giữ cho lần chạy sau.

## 8. Dùng web trực tiếp trên hộp B

1. Giữ hộp B có nguồn và firmware LIVE đang chạy.
2. Kết nối điện thoại/PC vào Wi-Fi **`PuzzleNet-BoxB`**, mật khẩu mặc định **`puzzlenet123`** trong cấu hình firmware.
3. Mở <http://192.168.4.1/>; nếu điện thoại báo Wi-Fi không có Internet, chọn giữ kết nối.
4. Xem trạng thái phiên và dùng các nút bắt đầu/tạm dừng/tiếp tục/đặt lại, đặt N trước phiên mới.

Web này chạy trên B, không cần dịch vụ web PC. Để chơi trọn phiên vẫn cần hộp A hoạt động; để ghi lịch sử trên PC và đồng bộ cloud vẫn cần gateway. Nếu PC chuyển sang Wi-Fi SoftAP không có Internet, MQTT có thể mất kết nối; có thể dùng điện thoại truy cập B và giữ PC ở mạng Internet khác.

## 9. CoreIOT: thiết bị, dashboard và cảnh báo

### 9.1. Lấy access token và cấu hình kết nối

Đăng nhập CoreIOT của nhóm, chọn thiết bị **`PuzzleNet-Gateway-01`** hoặc thiết bị được cấp cho dự án. Trong **Devices → thiết bị → Manage credentials**, lấy **Access token** và điền `COREIOT_ACCESS_TOKEN` trong `.env`, rồi khởi động lại web/MQTT.

Access token thiết bị dùng cho MQTT. **JWT của tài khoản đăng nhập là token khác**, chỉ cần cho các script quản trị qua HTTP; không điền JWT vào `COREIOT_ACCESS_TOKEN`. Token thật không cần xuất hiện trong README, ảnh hay báo cáo.

### 9.2. Thiết lập dashboard và RuleChain

Có hai tệp cấu hình để đối chiếu hoặc import vào tenant phù hợp:

- [Dashboard PuzzleNet](coreiot/dashboard/puzzlenet_t11_dashboard.json).
- [RuleChain PuzzleNet](coreiot/rulechain/puzzlenet_rulechain.json).

Sau import, gắn entity alias/datasource của dashboard vào đúng thiết bị. Kiểm tra Device Profile sử dụng đúng RuleChain và nhánh lưu timeseries còn hoạt động. Với profile dùng chung, chỉ thay đổi trong phạm vi thiết bị của nhóm; điều kiện lọc của PuzzleNet nhận diện thiết bị theo tên. Các ID phụ thuộc tenant cần được gắn lại khi chuyển sang tài khoản/môi trường khác.

Nếu muốn dùng công cụ thiết lập có sẵn:

```powershell
.\setup_coreiot.bat
```

Script đăng nhập bằng JWT hoặc email/mật khẩu theo hướng dẫn tương tác, tạo/cập nhật các tài nguyên CoreIOT và có thể cập nhật host/token trong `.env`. Đây là bước cấu hình tenant, **không cần chạy mỗi lần mở hệ thống**. Với dashboard đã hoàn chỉnh, chỉ chạy khi thực sự cần cấu hình lại. Công cụ sửa dashboard có sẵn tại `fix_dashboard.bat`.

Dashboard điều khiển qua RPC:

| Thao tác | Method | Params |
|---|---|---|
| Chọn N=3 / 4 / 5 / 6 | `SET_DIFFICULTY` | `{"difficulty":3}`, `{"difficulty":4}`, `{"difficulty":5}`, `{"difficulty":6}` tương ứng. |
| Bắt đầu | `START` | `{}` để dùng N đã đặt, hoặc `{"difficulty":3}`. |
| Tạm dừng | `PAUSE` | `{}` |
| Tiếp tục | `RESUME` | `{}` |
| Đặt lại | `RESET` | `{}` |

Script `coreiot/setup/update_difficulty_buttons.py` là công cụ chuyển **một nút chọn N cũ** thành bốn nút trên dashboard đang có. Nó dùng `COREIOT_JWT_TOKEN` và tùy chọn `COREIOT_DASHBOARD_ID` trong `.env.local`, tạo bản sao lưu trước khi cập nhật. Không chạy lại công cụ này khi dashboard đã có bốn nút.

### 9.3. Telemetry và nguồn dữ liệu

Telemetry đi theo tuyến: **A/B → trạng thái ở B → sự kiện Serial → SQLite → MQTT → CoreIOT**. Dữ liệu được gửi theo sự kiện, không phải tất cả giá trị đều phát liên tục theo chu kỳ.

| Khóa | Nguồn / ý nghĩa |
|---|---|
| `session_id`, `difficulty`, `round`, `seq_len`, `state` | B cấp mã phiên, lưu N, lượt, độ dài chuỗi và trạng thái. |
| `step_a`, `wrong_a` | Kết quả A báo về B; tiến độ màu và số lỗi A. |
| `step_b`, `wrong_b` | B xác nhận lượt và đếm lỗi núm. |
| `wrong_attempts` | Tổng lỗi A+B trong ảnh chụp sự kiện. |
| `retries_left` | Số lần còn lại: 3 − lỗi A − lỗi B. |
| `node_a_online`, `node_b_online` | Trạng thái liên kết ở thời điểm sự kiện; không thay thế kiểm tra Serial hiện tại. |
| `event_type` | Loại sự kiện hoặc phản hồi lệnh. |
| `rpc_latency_ms` | Thời gian xử lý RPC đo tại gateway. |

`mqtt_connected`, `pending_sync_count` và `inflight_count` là trạng thái gateway tại PC, không phải các khóa telemetry thiết bị mặc định. Số bí mật chỉ hiển thị trên LCD A, không đưa vào dashboard hoặc telemetry. Danh sách chi tiết: [nguồn dữ liệu telemetry](docs/TELEMETRY_MAPPING.md).

Sau khi đặt độ khó thành công, B phát `GAME_STATE`; nếu CoreIOT chưa đổi N, kiểm tra sự kiện mới ở PC, hàng chờ MQTT, đúng thiết bị/token và khóa `difficulty` của widget. `seq_len` được xác định khi chuẩn bị lượt, không đồng nghĩa với N trong mọi lượt.

### 9.4. RuleChain và người nhận thông báo

Các nhánh trong cấu hình xử lý:

- `wrong_attempts >= 3` → alarm **`WRONG_LIMIT_EXCEEDED`**.
- `node_a_online=false` → alarm **`NODE_A_OFFLINE`**; chỉ xóa alarm khi nhận rõ `node_a_online=true`. Bản tin thiếu khóa này không được coi là online.
- `event_type=TIMEOUT` → alarm **`SESSION_TIMEOUT`** nếu có sự kiện đầu vào tương ứng. Nhánh này không có nghĩa luật chơi hiện tại đặt một giới hạn thời gian toàn phiên.

RuleChain tạo alarm; **Notification Center** quyết định chuyển thông báo tới ai và qua Web/Email. Kiểm tra **Notification Center → Rules → quy tắc PuzzleNet → nhóm người nhận**. Trong tenant nhóm đã cấu hình, nhóm nhận được xác nhận là **Tenant administrators**; danh sách tài khoản cụ thể phụ thuộc thành viên hiện tại của nhóm và kênh thông báo.

Để kiểm chứng, đối chiếu cùng tình huống qua sự kiện nguồn, alarm và notification/email ở tài khoản nhận. MQTT nhận PUBACK chỉ chứng minh xác nhận ở tầng MQTT, chưa chứng minh người dùng đã nhận email.

## 10. Lịch sử, hàng chờ và kiểm tra thực tế

- Trang điều khiển hiển thị tiến độ **A = số màu đúng/độ dài chuỗi hiện tại**, **B = số lượt đã xác nhận/3**. Nhật ký lệnh ghi nguồn, phản hồi và thời gian xử lý.
- Trang `/analytics` lọc theo loại sự kiện, mã phiên, thời gian; xem biểu đồ và xuất CSV. Dữ liệu vẫn tồn tại sau khi tải lại trang hoặc khởi động lại gateway.
- Thắng/thua được lưu theo **mã phiên trong bảng `sessions`**, không tách thành hai cơ sở dữ liệu. Chi tiết diễn tiến nằm trong `events`, lệnh trong `commands`.
- Một `COMPLETE` gốc và một `SESSION_COMPLETED` do bộ phát hiện tạo ra của cùng phiên chỉ là **một phiên thắng**.
- Các sự kiện đã lưu PC chờ gửi bù khi mất MQTT; chỉ đánh dấu sự kiện gốc đã đồng bộ sau PUBACK. Sự kiện phân tích cục bộ có quy ước cờ lưu riêng, nên không dùng toàn bộ số dòng `synced_coreiot=1` để suy rằng tất cả đã xuất hiện trên cloud.
- Hàng chờ B–PC nằm trong RAM B, tối đa 16 sự kiện. Nếu B mất nguồn trước khi PC lưu, không bảo đảm khôi phục các sự kiện đó.

```powershell
# Xem đầy đủ trạng thái MQTT: connected, pending_sync_count, inflight_count,
# total_synced_events, last_sync_utc và last_error.
(Invoke-RestMethod 'http://127.0.0.1:8080/api/status').mqtt
```

Một phiên thử N=3 nên kiểm tra: chuỗi 3/4/5 màu; ba lần `A_SOLVED` đi trước ba lần `B_STEP_OK`; `COMPLETE` sau xác nhận cuối. Thử sai cộng dồn ở cả hai hộp để kiểm tra lỗi thứ ba làm thất bại. Nếu thử mất Internet, ghi hàng chờ trước/sau và xác nhận dữ liệu được gửi bù sau kết nối lại. Dữ liệu N=3 hiện có: [CSV thực nghiệm](puzzlenet_analytics_events_N3.csv).

## 11. Kiểm thử tự động và mô phỏng

Chạy bộ kiểm thử cục bộ không yêu cầu hai bo hoặc gửi dữ liệu lên CoreIOT:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/integration/test_mock_and_api.py tests/integration/test_tc09_to_tc13.py gateway/core/tests -q
```

Hai script `test_s1_telemetry.py` và `test_s1_rpc_mock.py` dùng để kiểm tra kết nối **CoreIOT thật**, không phải bộ kiểm thử cục bộ ở trên. Script telemetry có phát dữ liệu kiểm tra, vì vậy không chạy chúng trong phiên thu số liệu thực nghiệm nếu chưa tách thiết bị/dữ liệu thử.

Để xem giao diện khi chưa có phần cứng: đặt `MOCK_MODE=true`, không khởi chạy Gateway Core thật ở cổng 8000, rồi chạy `start.bat`. Launcher tạo API mô phỏng và web. Muốn giữ dữ liệu thử tách biệt, dùng một `SQLITE_DB_PATH` riêng. Khi quay lại hai bo thật, trả `MOCK_MODE=false` và chạy đủ hai tiến trình theo Mục 7.

Các ca kiểm tra trực tiếp trên B bằng firmware mock còn ở `gateway/core/PuzzleNet_B5/b5.py`; xem `--help` trước khi chạy. Kết quả mô phỏng không thay thế số liệu đo trên phần cứng thật.

## 12. Xử lý sự cố

| Hiện tượng | Kiểm tra và xử lý |
|---|---|
| Web mở nhưng báo offline/UNKNOWN | Kiểm tra cả hai tiến trình, `MOCK_MODE`, `GATEWAY_API_URL`, cáp USB và COM của B. Trạng thái web và trạng thái bo độc lập. |
| Không mở được COM / access denied | Đóng Serial Monitor và gateway trùng; kiểm tra bo, driver và cáp dữ liệu. Chạy lại lệnh liệt kê cổng. |
| Không có COM11/COM15 | Cổng có thể đổi; chọn cổng thực tế. Không dùng các COM Bluetooth thay cho USB của bo. |
| A không online | Kiểm tra nguồn, Station MAC của hai đầu, kênh 1 và đúng firmware LIVE. |
| `Address already in use` | Tiến trình khác đang giữ cổng 8000 hoặc 8080; dừng đúng tiến trình đó hoặc thống nhất cấu hình cổng mới. |
| MQTT chưa kết nối | Kiểm tra device access token, host/port, Internet và `mqtt.last_error`; khởi động lại sau khi sửa cấu hình. |
| Hàng chờ tăng | Kiểm tra MQTT/PUBACK; sau khi kết nối lại, theo dõi hàng chờ giảm và thời điểm đồng bộ. Không xóa SQLite để xử lý tình trạng này. |
| Dashboard không đổi N | Chọn N trước phiên; kiểm tra `GAME_STATE`, khóa telemetry `difficulty`, token/alias đúng thiết bị và kết quả RPC. |
| Không có `wrong_attempts` | Tạo một sự kiện thật, kiểm tra đúng thiết bị và thời gian cập nhật; tổng lỗi được gateway tạo từ `wrong_a + wrong_b`. |
| Không nhận notification/email | Kiểm tra alarm đã tạo, quy tắc Notification Center, nhóm nhận và kênh của tài khoản; RuleChain và chuyển thông báo là hai bước riêng. |
| LCD không hiện | Kiểm tra SDA/SCL, nguồn và địa chỉ: A **0x27**, B **0x21** theo cấu hình hiện tại. |
| Servo không mở hoặc lệch | Kiểm tra nguồn ngoài/chung GND, dây tín hiệu và cơ cấu; hiệu chỉnh xung theo servo thực tế. |
| Script quản trị trả 401 | JWT đăng nhập hết hạn; cập nhật token quản trị. Không thay device access token bằng JWT. |

## 13. Cấu trúc dự án và tài liệu

| Đường dẫn | Nội dung |
|---|---|
| `ESP-Node/` | Firmware hộp A, cấu hình chân, tác vụ LED/nút/LCD và ESP-NOW. |
| `YoloUno-Node/` | Firmware hộp B, luật chơi, ADC/servo, Serial, LCD và webserver. |
| `gateway/core/` | Gateway Serial, API lõi, lưu trữ và kiểm thử lõi. |
| `gateway/bridge/` | MQTT, RPC, giao thức và mô phỏng phục vụ kiểm thử. |
| `gateway/db/`, `gateway/web/` | SQLite dùng chung, phát hiện sự kiện, giao diện điều khiển và phân tích. |
| `coreiot/` | Cấu hình dashboard/RuleChain và công cụ thiết lập. |
| `tests/` | Kiểm thử tích hợp và dữ liệu kết quả kiểm thử. |
| `docs/` | Đặc tả kỹ thuật, bản báo cáo Markdown và ảnh minh họa. |

- [Giao thức và hợp đồng SQLite/API](docs/protocol.md).
- [Nguồn dữ liệu telemetry](docs/TELEMETRY_MAPPING.md).
- [Báo cáo Markdown](docs/BAO_CAO_BTL_PUZZLENET.md).
- [Báo cáo Word đã rà soát](BaoCaoMau_BaiTapLon_IoT.da_ra_soat.docx).

Giữ `.venv`, `.pio`, cấu hình riêng và SQLite nếu tiếp tục vận hành trên máy hiện tại. Các thư mục môi trường/build và dữ liệu runtime không phải mã nguồn để commit. Báo cáo, CSV thực nghiệm và ảnh minh chứng được giữ lại phục vụ đối chiếu.
