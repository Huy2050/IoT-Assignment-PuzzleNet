# Nguồn dữ liệu telemetry PuzzleNet

## Đường đi lên CoreIOT

Ngoại vi A/B → trạng thái phiên trong B → sự kiện Serial JSON → Gateway Core lưu SQLite → bản sao chuẩn hóa trong DB dùng chung → adapter MQTT publish QoS 1 → CoreIOT lưu telemetry → widget dashboard đọc khóa đã cấu hình.

Telemetry được gửi theo sự kiện. Trong lúc phiên giữ nguyên trạng thái, firmware không phát liên tục mọi giá trị theo chu kỳ. HTTP /status đọc trạng thái trực tiếp ở B; T10 đọc ảnh chụp trạng thái gateway nhận được qua Serial.

| Khóa | Nơi tạo và cách tính | Lúc cập nhật |
|---|---|---|
| session_id | B tạo mã phiên khi START, giữ qua ba lượt | Sự kiện của phiên; RESET và phản hồi lệnh |
| state | FSM tại B; gateway chuẩn hóa A_INPUT→AINPUT, B_ACTIVE→BACTIVE, COMPLETED→DONE, FAILED→FAIL | Sự kiện chuyển pha, lỗi, hoàn tất, kết nối; telemetry phản hồi RPC có thể cập nhật state |
| difficulty | configuredDifficulty ở B, giá trị N ban đầu | Đặt độ khó, START và sự kiện trạng thái tiếp theo |
| round | B, từ 1 đến 3 khi chơi | Khi bắt đầu lượt mới |
| seq_len | B tính N + round − 1 | Cấu hình của mỗi lượt |
| step_a | B cập nhật từ sự kiện nhập màu của A | Nhập đúng màu, nhập sai hoặc chuẩn bị lượt mới |
| step_b | B đếm số lượt đã xác nhận đúng | B_STEP_OK, từ 0 đến 3 |
| wrong_a | B nhận tổng lỗi từ A, quy về số lỗi A | A_WRONG; giữ qua các lượt |
| wrong_b | B tăng khi giữ mức sai đủ thời gian | B_WRONG; giữ qua các lượt |
| wrong_attempts | Adapter tính wrong_a + wrong_b | Mỗi sự kiện gốc được chuyển thành telemetry |
| retries_left | B tính 3 − wrong_a − wrong_b | Sự kiện trạng thái/lỗi |
| node_a_online | B theo dõi peer ESP-NOW | ONLINE/OFFLINE và các sự kiện kèm trạng thái |
| node_b_online | B ghi true trong sự kiện mình phát | Theo dữ liệu sự kiện; tình trạng USB hiện tại xem serial_connected trên PC |
| event_type | Loại sự kiện gốc hoặc COMMAND_RESULT của adapter RPC | Từng sự kiện hoặc kết quả RPC |
| rpc_latency_ms | Adapter RPC đo đoạn xử lý lệnh; lấy kết quả trả về | Khi xử lý RPC từ cloud |

## Những giá trị chỉ có trên giao diện/API local

configured_difficulty, wifi_mac và knob_adc có trong phản hồi hoặc ảnh chụp trạng thái tương ứng của B/gateway; hàm tạo telemetry hiện không chuyển tiếp toàn bộ các trường này. mqtt_connected, pending_sync_count, inflight_count và total_synced_events thuộc trạng thái gateway/adapter tại PC. LCD B đọc mức núm trực tiếp. Các số bí mật phục vụ trò chơi được hiển thị trên LCD A.

## Lỗi đổi độ khó qua web và cách kiểm tra bản sửa

Trước bản sửa, gcSetDifficulty chỉ cập nhật biến trong B và trả HTTP. Đường Serial SET_DIFFICULTY cũng chỉ trả COMMAND_RESULT. Adapter gửi sự kiện gốc trong SQLite nên có thể chưa nhận dữ liệu mới để cập nhật difficulty trên cloud.

Bản sửa phát GAME_STATE sau khi đặt độ khó thành công ở cả hai đường. Sau khi nạp lại B, đặt N ở web B khi IDLE, xem sự kiện GAME_STATE mới trên PC, đợi nhận PUBACK rồi kiểm tra Latest telemetry. Đối chiếu đúng thiết bị dùng token trong .env, thời gian cập nhật và khóa difficulty. Widget phải đọc đúng khóa và alias đó. Khi đặt N từ 3 đến 6, seq_len của lượt chỉ thay đổi khi phiên/lượt mới được chuẩn bị.

Để kiểm tra trạng thái kết nối và độ khó gateway đang thấy:

```powershell
Invoke-RestMethod 'http://127.0.0.1:8080/api/status' |
    Select-Object state,difficulty,configured_difficulty,mqtt_connected,pending_sync_count
```

Các tệp cần đối chiếu là [API game](../YoloUno-Node/src/game_controller_api.cpp), [Serial B](../YoloUno-Node/src/serial_protocol.cpp), [hàm tạo telemetry](../gateway/bridge/protocol.py) và [adapter](../gateway/bridge/mqtt_adapter.py).
