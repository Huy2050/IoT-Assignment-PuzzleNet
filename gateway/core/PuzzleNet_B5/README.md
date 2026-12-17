# PuzzleNet TV2 · B5-01, B5-04, B5-05

Dùng firmware `yolo_uno_mock` và Gateway B4 của gói TV2. Chạy lệnh từ thư mục gốc, nơi có `requirements-tv2.txt`. Bắt đầu khi board ở IDLE và chỉ một chương trình được dùng COM3. Xem hướng dẫn cài Python và nạp firmware tại [README của TV2](../../../docs/tv2/README.md).

## 1. B5-01 qua HTTP

Đóng Serial Monitor và client B3. Nếu Gateway đã chạy ở 8000 thì dùng luôn. Nếu chưa chạy, mở PowerShell thứ nhất:

```powershell
$env:PUZZLENET_PORT="COM3"
.\.venv\Scripts\python.exe -m uvicorn gateway.core.app:app --host 127.0.0.1 --port 8000
```

PowerShell thứ hai:

```powershell
.\.venv\Scripts\python.exe .\gateway\core\PuzzleNet_B5\b5.py B5-01
```

Script tạo phiên độ khó 3, vào B_ACTIVE và gửi KNOB 0 (chắc chắn sai). Sau khoảng 1 giây, script PAUSE, đọc event đúng session suốt ít nhất 5 giây rồi RESUME. Một B_WRONG với value 0, step_b 0 phải xuất hiện khoảng 2 giây sau RESUME. Các lệnh và event của ca này được lưu trong DB của Gateway đang chạy.

**Cách đọc số đo.** Log `timing` ghi khoảng thời gian sau RESUME và tổng thời gian giữ chủ động. Hai đầu khoảng phản ánh độ trễ HTTP. Thời điểm event dùng chênh lệch `t_ms` trên board kể từ A_SOLVED, được quy về đồng hồ monotonic của PC qua thời điểm gửi/nhận A_SOLVED. Điều này tránh lấy thời điểm polling thấy event làm thời điểm hold hoàn tất. Ngưỡng nghiệm thu cho phép 1,5–2,5 s sau RESUME và 2,65–3,35 s tổng thời gian chủ động. Khoảng đo phải nằm trọn trong cả hai ngưỡng. Nếu HTTP mất hơn 250 ms ở một lệnh đo, script báo chưa đủ độ chính xác và trả mã lỗi. Kiểm tra log trước khi quy lỗi cho firmware.

## 2. B5-04 qua Serial

Sau B5-01, đợi PASS rồi nhấn Ctrl+C **ở cửa sổ Uvicorn**. Giữ USB cắm và đóng Serial Monitor. Trong PowerShell thứ hai:

```powershell
.\.venv\Scripts\python.exe .\gateway\core\PuzzleNet_B5\b5.py B5-04 --port COM3
```

Script gửi RESET và START, lưu hai reply, rồi chuyển phiên sang A_INPUT. Nó phát lại từng gói START và RESET với nguyên command_id và payload. Reply phải giống toàn bộ reply cũ. STATUS dùng ID mới phải vẫn trả A_INPUT, cùng session và step_b=0 sau mỗi lần phát lại. Đây là điểm phân biệt thực thi lại với trả cache, đặc biệt vì RESET luôn có thể trả accepted=true. Trong phiên chỉ có một event SHOWING với ID riêng. Các lần truyền lại cùng event_id được đối chiếu payload và ACK. Cuối bài dùng RESET với ID mới để trở về IDLE.

## 3. B5-05 khi Gateway ngắt COM

Giữ Uvicorn tắt, board vẫn được cấp nguồn:

```powershell
.\.venv\Scripts\python.exe .\gateway\core\PuzzleNet_B5\b5.py B5-05 --port COM3 --gateway .\gateway\core
```

`--gateway` trỏ đến thư mục có `bridge.py` và `storage.py`. Bài này khởi tạo SerialBridge và Storage thật của B4 với DB riêng trong thư mục bằng chứng. Bridge cũ được shutdown và đóng COM sau KNOB 0, trước ngưỡng 3 giây. Sau 7 giây không có client, một bridge mới mở lại COM. Script so sánh `boot_id` và `session_id` trước và sau khi mở lại cổng. Nếu board reboot hoặc mất phiên, ca sẽ báo lỗi. Rút cáp USB khi USB cũng là nguồn sẽ kiểm tra một tình huống khác.

Để PASS, STATUS phải còn B_ACTIVE với session ban đầu. B_WRONG phải có timestamp nằm trọn trong khoảng đóng COM, phù hợp hold 3 giây, được ghi SQLite một lần và bridge gửi EVENT_ACK đúng ID. Sau 0,5 giây xả dữ liệu đệm, script quan sát thêm 3,5 giây rồi kiểm tra không có ACK lặp cho event đó và board vẫn trả lời. Khoảng quan sát dựa trên retry 1,5 giây của firmware. Nếu board đổi chu kỳ retry, cần đối chiếu cửa sổ này với firmware đang nạp. Test xác nhận khả năng nhận lại event sau gián đoạn, không xác định gói đầu tiên sau reconnect là gói còn trong bộ đệm USB hay gói retransmit. Firmware có 16 slot pending trong RAM và bỏ event mới nếu đầy. Ca này chỉ tạo một B_WRONG khi offline, không chứng nhận khả năng chịu đầy queue hoặc mất nguồn.

## Bằng chứng và chạy lại

Mỗi lần chạy tạo `b5-evidence\<mã-ca>-<id>\trace.jsonl` với thời gian monotonic (giây), request/reply hoặc Serial TX/RX, cùng PASS/FAIL. B5-05 lưu thêm `b5.sqlite3`. Chỉ dùng PASS từ lần chạy với Yolo UNO thật để nghiệm thu. Nếu lỗi, giữ log. Nếu bài đã tạo phiên, đưa board về IDLE bằng RESET qua Gateway trước khi chạy lại. Nếu báo cổng bận, kiểm tra tiến trình Uvicorn/Serial Monitor và tên COM thực tế. Khi kiểm thử xong, khởi động lại Uvicorn bằng lệnh ở phần 1.
