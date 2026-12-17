# CoreIOT Setup Guide — ThingsBoard Community Edition (Bước 0.2 & Bước 1.1)

> **Cập nhật nền tảng từ giảng viên:** CoreIOT phiên bản mới sử dụng **ThingsBoard Community Edition (CE)** mã nguồn mở.
> - **KHÔNG còn** tính năng `Device Group` (chỉ có trên bản PE).
> - **KHÔNG sử dụng** node RuleChain `Add to group`.
> - **KHÔNG sử dụng** bộ lọc `Entity type filter - Is entity group`.
> - **Device Profile chuẩn của môn học:** `Assignment - IoT project - DeviceProfile`.
> - **Entity Alias của Dashboard mẫu:** `IoT Assignment Alias` (`Filter type: Device type`).
> - **KHÔNG thay đổi RuleChain của profile dùng chung nếu chưa xác minh phạm vi ảnh hưởng.**

> **Lưu ý trung thực:** Repository hiện tại chưa có file JSON template export từ server CoreIOT của lớp học, nên TV3 **không tự bịa JSON import**. Thực hiện đúng các bước dưới đây trên giao diện Web CoreIOT (ThingsBoard CE), sau đó nhấn **Export** để lưu JSON thật vào `coreiot/dashboard/` và `coreiot/rulechain/`.

## 1. Xác minh quyền & phạm vi ảnh hưởng trên CoreIOT CE (Bước 0.2)
Đăng nhập CoreIOT (ThingsBoard CE) và kiểm tra:
- [ ] **Device & Profile mẫu**: Xác nhận đã có sẵn Device Profile `Assignment - IoT project - DeviceProfile`, tạo được thiết bị và lấy được **Access Token**.
- [ ] **Phạm vi dùng chung của Profile (BẮT BUỘC kiểm tra trước khi làm T12)**:
  - Vào **Entities → Devices** lọc theo Device Profile `Assignment - IoT project - DeviceProfile`: xem profile này chỉ có thiết bị của nhóm mình hay đang dùng chung cho nhiều thiết bị/nhóm khác.
  - Vào **Profiles → Device profiles → `Assignment - IoT project - DeviceProfile`**: ghi lại **Default rule chain** hiện tại và **KHÔNG tự ý sửa/thay đổi** cho tới khi xác minh xong phạm vi ảnh hưởng.
- [ ] **MQTT Port**: Cổng `1883` (TCP) mở từ Wi-Fi trường/nhà.
- [ ] **Dashboard mẫu**: Có thể nhân bản/chỉnh sửa Dashboard mẫu đang dùng `IoT Assignment Alias` (`Filter type: Device type`) và thêm Widget RPC Control.
- [ ] **RuleChain & Notification (CE)**: Có quyền xem/tạo Rule Chain riêng (không dùng `Add to group`, không dùng `Is entity group`) và kiểm tra kênh Notification hoạt động thật (Web Bell / Email).

## 2. Tạo Device chuẩn theo Profile môn học
1. Vào **Entities → Devices → `+ Add new device`**:
   - **Name:** `PuzzleNet-Gateway-01`
   - **Device profile:** chọn **`Assignment - IoT project - DeviceProfile`** *(để thiết bị tự động khớp với `IoT Assignment Alias` có `Filter type: Device type` trên Dashboard mẫu)*.
   - **KHÔNG** tạo hay gắn vào `Device Group` (không tồn tại trên ThingsBoard CE).
2. Mở thiết bị `PuzzleNet-Gateway-01` → **Manage credentials** → **Access token** → sao chép chuỗi token dán vào file `.env` cục bộ (`COREIOT_ACCESS_TOKEN=...`).
   - **CẤM** commit `.env` lên Git. Khi chụp ảnh minh chứng lưu vào `demo/evidence/`, hãy che/làm mờ Access Token.

## 3. Kiểm chứng thông luồng Gate G1 (Telemetry & RPC Mock)
Chạy kiểm thử publish telemetry thật lên CoreIOT:
```powershell
.\.venv\Scripts\python.exe tests/integration/test_s1_telemetry.py
```
Kiểm tra tab **Latest telemetry** của `PuzzleNet-Gateway-01` phải thấy đủ các trường telemetry vừa gửi.

Sau đó chạy listener RPC:
```powershell
.\.venv\Scripts\python.exe tests/integration/test_s1_rpc_mock.py
```
Gửi thử RPC `{"method": "START", "params": {"difficulty": 4}}` từ widget RPC Debug Terminal trên CoreIOT và xác nhận nhận phản hồi JSON không timeout.
