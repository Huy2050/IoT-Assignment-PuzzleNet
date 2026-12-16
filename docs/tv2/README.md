# PuzzleNet IoT · TV2

| Đường dẫn | Nội dung |
|---|---|
| `YoloUno-Node` | Firmware hộp B. Có hai môi trường PlatformIO cho thiết bị thật và kiểm thử với một board. |
| `gateway/core` | Gateway B4, USB Serial JSON Lines, API điều khiển, SQLite và các bài B5. |
| `docs/tv2/evidence` | Ảnh kết quả kiểm thử Yolo UNO. |
| `requirements-tv2.txt` | Thư viện Python của Gateway B4 và bộ test. |

## Nạp firmware

Mở PowerShell tại thư mục gốc. Đóng Gateway và Serial Monitor rồi xác nhận cổng bằng `pio device list`. Ví dụ với COM3:

```powershell
pio run -d .\YoloUno-Node -e yolo_uno_mock -t upload --upload-port COM3
```

`yolo_uno_mock` dùng lệnh `SHOW_DONE`, `A_SOLVED` và `KNOB` qua USB để thử với một Yolo UNO. Khi lắp đủ phần cứng, cấu hình MAC Station của A, ADC, chân LCD và servo trong `YoloUno-Node/include/box_b_config.h` rồi nạp môi trường `yolo_uno`. GPIO để `-1` sẽ tắt thiết bị tương ứng. Kiểm tra nguồn và mức tín hiệu I²C theo module màn hình, hiệu chỉnh hai đầu ADC và góc khóa/mở servo trước khi lắp chốt.

Hộp B chạy live cần hộp A dùng định dạng ESP-NOW **v2, 56 byte, kênh 1**. Cấu trúc gói nằm trong `YoloUno-Node/include/puzzlenet_wire.h`. Bản A dùng gói v1 48 byte cần được TV1 cập nhật trước khi ghép. Thư viện LCD được khai báo trong PlatformIO cho môi trường live.

## Chạy Gateway B4 trên Windows

```powershell
py -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-tv2.txt
$env:PUZZLENET_PORT = "COM3"
.\.venv\Scripts\python.exe -m uvicorn gateway.core.app:app --host 127.0.0.1 --port 8000
```

Mở http://127.0.0.1:8000/docs. Dùng `POST /api/commands` với `{"type":"STATUS","data":{}}` để kiểm tra kết nối USB. `POST /api/command` nhận dạng lệnh cho TV3. Khi chạy độc lập, B4 dùng `gateway/core/data/puzzlenet.sqlite3`. Khi chép phần TV2 vào repo đã có `gateway/db/sqlite_store.py` và `gateway/bridge/protocol.py` của TV3, B4 chuyển bản sao sự kiện sang `SQLITE_DB_PATH`. Giữ `PUZZLENET_DB` và `SQLITE_DB_PATH` ở hai đường dẫn khác nhau.

## Kiểm thử

```powershell
.\.venv\Scripts\python.exe -m pytest gateway/core/tests -q
```

Hướng dẫn chạy thiết bị ở [B5](../../gateway/core/PuzzleNet_B5/README.md). B5-01 cần Gateway HTTP đang chạy. Tắt Gateway trước B5-04 và B5-05. Giữ cáp USB trong cả ba ca.

| Hạng mục | Bằng chứng trên Yolo UNO |
|---|---|
| B5-01 | Có ảnh PASS trước bản vá USB cuối. TV2 báo đã chạy lại PASS sau bản vá. |
| B5-04 | Có ảnh PASS trước bản vá USB cuối. Chạy lại nếu cần đủ ba ca trên cùng bản firmware. |
| B5-05 | Có ảnh PASS sau bản vá USB cuối. |

Ảnh nằm trong `docs/tv2/evidence`. Các file `trace.jsonl` và DB thực nghiệm nằm trên máy chạy board. Nếu nhóm cần commit log minh chứng, chọn riêng các trace PASS và chép vào thư mục bằng chứng. Việc kiểm thử radio trên hai board, ngoại vi hộp B và CoreIOT cần chạy trên bộ thật.

## Đưa phần TV2 vào Git

Chép nội dung gói vào thư mục gốc repo nhóm. Giữ nguyên bố cục `YoloUno-Node`, `gateway/core` và `docs/tv2`. Chạy từ repo đã clone:

```powershell
git add -- YoloUno-Node gateway/core docs/tv2 requirements-tv2.txt
git diff --cached --stat
git commit -m "Integrate PuzzleNet TV2 firmware, gateway and B5 checks"
git push
```
