# Thư mục `mock/` — Kiểm thử độc lập Node A (Hộp A)

Thư mục này cho phép thành viên 1 (TV1) kiểm thử toàn bộ phần cứng (4 nút màu, 4 LED màu, LCD 16x2 I2C) và máy trạng thái (`node_a_fsm.cpp`) của **Node A** trước khi ghép nối với **Hộp B (YoloUNO)** của TV2.

---

## 1. Cách 1: Test bằng 1 board Node A qua Serial Monitor (Khuyên dùng)

Không cần board thứ 2. Bộ giả lập `mock_node_b_serial.cpp` chạy ngay trên ESP32-S3 Node A, nhận lệnh từ Serial Monitor để giả lập Hộp B gửi gói tin và in log toàn bộ bản tin Node A phát ngược lại.

### Biên dịch và nạp chế độ Mock
```powershell
pio run -e esp32-s3-mock -t upload
pio device monitor -b 115200
```

### Các lệnh gõ trên Serial Monitor
| Lệnh | Mô tả |
| :--- | :--- |
| `start` hoặc `start 4` | Giả lập Hộp B gửi `CONFIG_SESSION` ngẫu nhiên với độ khó `N = 3..6` (mặc định `3`), in đáp án màu và số bí mật ra Serial để đối chiếu |
| `start_fixed` | Giả lập phiên cố định `N=3` (`RED -> BLUE -> GREEN`, số `20, 50, 80`) |
| `show` | Giả lập Hộp B gửi `SHOW_COLORS` để phát lại chuỗi đèn |
| `start_a` | Giả lập Hộp B gửi `START_A` để vào thẳng trạng thái nhập |
| `pause` / `resume` | Kiểm thử đóng băng trạng thái và tiếp tục phiên chơi |
| `reset` | Giả lập Hộp B gửi `RESET` (hoặc bấm nút `BTN_RESET` vật lý trên bo ở chế độ Mock) |
| `offline` / `online` | Giả lập Hộp B mất kết nối / kết nối lại để kiểm thử chính sách hủy phiên an toàn |
| `status` | In trạng thái hiện tại của FSM Node A |
| `help` | Hiển thị lại danh sách lệnh |

---

## 2. Kịch bản kiểm thử theo bộ Testcase PuzzleNet

1. **TC01 (Trình diễn chuỗi màu):** Gõ `start 3` → kiểm tra 3 LED sáng đúng thứ tự màu đã in trên Serial, có khoảng nghỉ tắt giữa 2 đèn, sau đó tắt hết và LCD hiện `Step 1/3 / Press color...`.
2. **TC02 (Nhấn đúng & hiện số 1,5 giây):** Nhấn lần lượt đúng từng màu → mỗi lần nhấn đúng, LCD hiện `Step k/3: OK / Secret: XX` đúng **1,5 giây** rồi tự ẩn; Serial in `[MOCK-B RX] ... "type":"A_INPUT_OK"`.
3. **TC03 (Nhấn sai & phát lại chuỗi cũ):** Nhấn sai 1 nút màu → Serial in `"type":"A_WRONG"`, LCD hiện `WRONG! Retry... / Err: 1/3`, sau 1 giây LED tự phát lại chuỗi màu **CŨ** và giữ nguyên các số bí mật. Nhấn sai đủ **3 lần** → LCD hiện `FAILED (3/3) / Wait RESET` và khóa nút nhấn.
4. **TC04 (Hoàn thành Hộp A):** Nhập đúng đủ `N` màu → số bí mật cuối cùng vẫn hiển thị đủ **1,5 giây**, Serial in `"type":"A_SOLVED"` **đúng 1 lần**, sau đó LCD đổi sang `A SOLVED! / Go to Box B`.
5. **TC12 (Mất kết nối Hộp B):** Khi đang ở `SHOWING` hoặc `INPUT`, gõ `offline` → phiên bị hủy về `IDLE`, tắt toàn bộ LED, LCD báo `Box B OFFLINE / Session aborted`.

---

## 3. Cách 2: Test ESP-NOW không dây thật bằng board ESP32 thứ 2 (Tùy chọn)

Nếu bạn có sẵn thêm 1 board ESP32 phụ, sử dụng sketch `mock/mock_node_b_espnow/mock_node_b_espnow.ino`:
1. Nạp Node A bằng môi trường thật (`pio run -e esp32-s3-devkitc-1 -t upload`), xem địa chỉ MAC của Node A trên Serial Monitor.
2. Điền MAC đó vào `NODE_A_MAC` trong `mock_node_b_espnow.ino` rồi nạp lên board phụ.
3. Lấy MAC của board phụ điền vào `NODE_B_PEER_MAC` trong `src/main.cpp` của Node A và nạp lại.
4. Mở Serial Monitor của board phụ và gõ `start 3`, `pause`, `resume`, `reset` để kiểm thử giao tiếp ESP-NOW 2 chiều + ACK + RTT thật.
