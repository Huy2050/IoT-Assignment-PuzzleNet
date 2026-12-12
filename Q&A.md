# Đây là nơi các thành viên update tiến trình mình thực hiện

## Bá Huy (TV1 – Node A: ESP32-S3 N16R8 & ESP-NOW)
- Tạo cấu trúc repository Assignment và đưa lên GitHub.
- Cấu hình PlatformIO (`ESP-Node/platformio.ini`) cho board **ESP32-S3 N16R8** (16MB Flash, 8MB OPI PSRAM) với 2 môi trường build:
  - `esp32-s3-devkitc-1`: chạy thật với ESP-NOW giao tiếp Hộp B (YoloUNO).
  - `esp32-s3-mock`: chạy giả lập Hộp B qua Serial Monitor (`mock/mock_node_b_serial.cpp`) để kiểm thử độc lập Node A.
- Hiện thực các module phần cứng cho Hộp A (chạy song song bằng FreeRTOS task):
  - `button.h / button.cpp`: đọc 4 nút màu + 1 nút Reset chu kỳ `10ms`, chống dội 3 trạng thái liên tiếp, hỗ trợ nhận diện nhấn (`press`) và nhấn giữ (`hold`).
  - `led.h / led.cpp`: điều khiển 4 LED màu tương ứng.
  - `lcd_display.h / lcd_display.cpp`: điều khiển LCD 16x2 I2C (dựa trên thư viện `LiquidCrystal_I2C`).
- Hiện thực FSM trò chơi cho Node A (`node_a_fsm.h / node_a_fsm.cpp`):
  - Đầy đủ trạng thái `IDLE` -> `SHOWING` -> `INPUT` -> `PAUSED` / `SOLVED` / `FAILED` (non-blocking).
  - Nháy chuỗi màu (`600ms` sáng / `300ms` tắt), hiển thị số bí mật trên LCD `1500ms` sau mỗi lần bấm đúng, sai tối đa `3` lần -> `FAILED` và phát lại chuỗi cũ khi bấm sai.
- Hiện thực giao thức ESP-NOW hai chiều (`espnow_comm.h / espnow_comm.cpp`, Protocol v1):
  - Gói tin `EspNowPacket` (48 bytes), đầy đủ bản tin **B -> A** (`CONFIG_SESSION`, `SHOW_COLORS`, `START_A`, `PAUSE`, `RESUME`, `RESET`) và **A -> B** (`HELLO`, `ACK`, `A_INPUT_OK`, `A_WRONG`, `A_SOLVED`, `HEARTBEAT`).
  - Tách transport và business logic (Wi-Fi callback chỉ enqueue vào FreeRTOS Queue), chốt kênh Wi-Fi (mặc định kênh `1`), hỗ trợ ACK + Retry (tối đa `3` lần, timeout `300ms`), chống trùng (idempotent), heartbeat (`2000ms`), phát hiện mất kết nối (`6000ms`) và thống kê đo đạc.
- **Đang chờ đồng bộ với TV2 (Hộp B - YoloUNO):**
  - Chốt địa chỉ MAC thật của YoloUNO để cập nhật vào `NODE_B_PEER_MAC` trong `ESP-Node/src/main.cpp`.
  - Xác nhận kênh Wi-Fi dùng chung (`ESPNOW_DEFAULT_CHANNEL = 1`) và đồng bộ schema `EspNowPacket` trong `ESP-Node/include/espnow_comm.h`.

---

## Sơ đồ nối chân Node A – ESP32-S3 N16R8 (Bá Huy)

> **Lưu ý chọn chân:** Toàn bộ chân sử dụng đã tránh các chân strapping (`GPIO 0, 3, 45, 46`), USB (`GPIO 19, 20`) và Flash/OPI PSRAM (`GPIO 26–37`).

### 1. Bảng phân chân chi tiết

| Nhóm linh kiện | Tên tín hiệu / Macro | Chân ESP32-S3 | Cách nối & Ghi chú |
| :--- | :--- | :---: | :--- |
| **Nút nhấn** | `BTN_RED_PIN` (Nút Đỏ) | `GPIO 4` | `INPUT_PULLUP`: 1 chân nối GPIO, 1 chân nối `GND` (nhấn = `LOW`) |
| **Nút nhấn** | `BTN_BLUE_PIN` (Nút Xanh dương) | `GPIO 5` | `INPUT_PULLUP`: 1 chân nối GPIO, 1 chân nối `GND` |
| **Nút nhấn** | `BTN_YELLOW_PIN` (Nút Vàng) | `GPIO 6` | `INPUT_PULLUP`: 1 chân nối GPIO, 1 chân nối `GND` |
| **Nút nhấn** | `BTN_GREEN_PIN` (Nút Xanh lá) | `GPIO 7` | `INPUT_PULLUP`: 1 chân nối GPIO, 1 chân nối `GND` |
| **Nút nhấn** | `BTN_RESET_PIN` (Nút Reset) | `GPIO 15` | `INPUT_PULLUP`: 1 chân nối GPIO, 1 chân nối `GND` |
| **LED màu** | `LED_RED_PIN` (LED Đỏ) | `GPIO 10` | Nối qua điện trở hạn dòng (`220Ω–330Ω`) -> Anode LED, Cathode -> `GND` |
| **LED màu** | `LED_BLUE_PIN` (LED Xanh dương) | `GPIO 11` | Nối qua điện trở hạn dòng (`220Ω–330Ω`) -> Anode LED, Cathode -> `GND` |
| **LED màu** | `LED_YELLOW_PIN` (LED Vàng) | `GPIO 12` | Nối qua điện trở hạn dòng (`220Ω–330Ω`) -> Anode LED, Cathode -> `GND` |
| **LED màu** | `LED_GREEN_PIN` (LED Xanh lá) | `GPIO 13` | Nối qua điện trở hạn dòng (`220Ω–330Ω`) -> Anode LED, Cathode -> `GND` |
| **LCD 16x2 I2C** | `I2C_SDA_PIN` (SDA) | `GPIO 8` | Địa chỉ I2C: `0x27` (`16x2`) |
| **LCD 16x2 I2C** | `I2C_SCL_PIN` (SCL) | `GPIO 9` | Địa chỉ I2C: `0x27` (`16x2`) |
| **LCD 16x2 I2C** | `VCC` / `GND` | `5V` / `GND` | Cấp nguồn `5V` (hoặc `3.3V` tùy module I2C), nối chung `GND` |

### 2. Sơ đồ khối kết nối nhanh

```text
                    +-----------------------+
BTN_RED    (GND) ---| GPIO 4        GPIO 10 |---[R]---> LED_RED    (GND)
BTN_BLUE   (GND) ---| GPIO 5        GPIO 11 |---[R]---> LED_BLUE   (GND)
BTN_YELLOW (GND) ---| GPIO 6        GPIO 12 |---[R]---> LED_YELLOW (GND)
BTN_GREEN  (GND) ---| GPIO 7        GPIO 13 |---[R]---> LED_GREEN  (GND)
BTN_RESET  (GND) ---| GPIO 15               |
                    |     ESP32-S3 N16R8    |
LCD SDA  (0x27)  ---| GPIO 8             5V |---> LCD VCC
LCD SCL  (0x27)  ---| GPIO 9            GND |---> Chung GND (LCD, LED, BTN)
                    +-----------------------+
```

---

# Đây là phần Q&A - các thành viên có thắc mắc gì về phần người khác vui lòng ghi vào đây để người nhận kiểm tra và phản hồi 
## Bình 
## Quốc Huy
## Bá Huy 
