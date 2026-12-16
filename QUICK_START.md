# PuzzleNet TV3 — Quick Start (Chạy trong 2 phút)

## 5 bước chạy ngay trên Windows

1. **Cài môi trường**: Double-click `setup.bat` (tạo `.venv`, cài thư viện, tự tạo `.env` từ `.env.example`).
2. **Điền thông tin CoreIOT**: Mở file `.env` và điền 2 dòng:
   ```env
   COREIOT_HOST=app.coreiot.io
   COREIOT_ACCESS_TOKEN=<dán Access Token của PuzzleNet-Gateway-01>
   ```
   *(Giữ `MOCK_MODE=true` để demo không cần phần cứng; đổi `MOCK_MODE=false` khi đã có Gateway Core TV2 ở `http://127.0.0.1:8000`.)*
3. **Khởi động Gateway**: Double-click `start.bat`.
4. **Mở giao diện**:
   - **T10 Local Operator Panel**: `http://localhost:8080/`
   - **N06 Event Analytics**: `http://localhost:8080/analytics`
   - **CoreIOT Dashboard**: Mở trình duyệt vào server CoreIOT của lớp.
5. **Chạy demo bằng nút**: Tại khu vực **Bộ Kích hoạt Kịch bản Demo** trên `http://localhost:8080/`, bấm lần lượt:
   - `Chơi thắng chuẩn N=3` / `N=6`
   - `Nhập sai 3 lần (FAIL / T12)` → kiểm tra Alarm `WRONG_LIMIT_EXCEEDED` + Notification trên CoreIOT
   - `SESSION TIMEOUT (T12)` → kiểm tra Alarm `SESSION_TIMEOUT`
   - `Node A mất kết nối (6000ms)` → chờ đủ 6s đèn đỏ + Alarm `NODE_A_OFFLINE`
   - `Node A kết nối lại` → đèn xanh + tự Clear Alarm `NODE_A_OFFLINE`
   - `Gửi trùng event_id (TC08 Dedup)` → kiểm tra tỷ lệ ghi trùng = 0%
   - Chuyển sang `/analytics`, lọc theo sự kiện/phiên, nhấn **F5** (và thử tắt/bật lại `start.bat`) để chứng minh dữ liệu lưu bền SQLite (TC13).

## Chạy kiểm thử tự động local
```powershell
.\.venv\Scripts\python.exe -m pytest tests/integration -v
```
*(Kết quả đo RPC latency mock lưu tại `tests/results/tc09_rpc_latency_mock.csv`.)*
