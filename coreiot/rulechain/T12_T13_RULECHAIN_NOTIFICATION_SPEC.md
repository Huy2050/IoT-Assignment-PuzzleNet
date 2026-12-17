# CoreIOT RuleChain (T12) & Notification (T13) Specification — ThingsBoard CE

> **QUY TẮC BẮT BUỘC (ThingsBoard Community Edition mã nguồn mở):**
> 1. **KHÔNG sử dụng `Device Group`** (tính năng này không tồn tại trên ThingsBoard CE).
> 2. **KHÔNG sử dụng node `Add to group`** trong RuleChain.
> 3. **KHÔNG sử dụng `Entity type filter - Is entity group`** trong RuleChain.
> 4. **KHÔNG thay đổi RuleChain của Device Profile dùng chung (`Assignment - IoT project - DeviceProfile`) nếu chưa xác minh phạm vi ảnh hưởng!**

> **Trạng thái JSON export:** Chưa có file template RuleChain export thật từ server CoreIOT CE của lớp trong repo, nên **không bịa JSON import**. Thực hiện theo hướng dẫn dưới đây sau khi xác minh phạm vi ảnh hưởng, rồi nhấn **Export** lưu vào `coreiot/rulechain/puzzlenet_rulechain.json`.

---

## 1. Bước kiểm tra phạm vi ảnh hưởng BẮT BUỘC trước khi đụng vào RuleChain
Device `PuzzleNet-Gateway-01` đang sử dụng Device Profile **`Assignment - IoT project - DeviceProfile`** để khớp với `IoT Assignment Alias` (`Filter type: Device type`). Trước khi chỉnh bất kỳ RuleChain nào, bắt buộc kiểm tra 2 mục sau:

1. Mở **Entities → Devices**, lọc theo Profile **`Assignment - IoT project - DeviceProfile`**:
   - Có thiết bị nào khác ngoài thiết bị của nhóm PuzzleNet đang dùng profile này không?
2. Mở **Profiles → Device profiles → `Assignment - IoT project - DeviceProfile`**:
   - Ghi lại chính xác **Default rule chain** hiện tại (ví dụ: `Root Rule Chain` hoặc RuleChain mặc định của môn học).

### Chọn phương án gắn RuleChain an toàn theo kết quả xác minh:

| Tình huống sau khi xác minh | Hành động an toàn (ThingsBoard CE) |
|---|---|
| **Chưa xác minh được** profile có dùng chung cho nhóm/thiết bị khác hay không | **DỪNG — KHÔNG đổi `Default rule chain` của `Assignment - IoT project - DeviceProfile` và KHÔNG sửa RuleChain dùng chung.** Chỉ tạo trước RuleChain riêng tên `PuzzleNet-RuleChain` ở trạng thái chưa gắn (hoặc hỏi giảng viên xác nhận phạm vi trước khi gắn). |
| **Đã xác minh** tài khoản/tenant là độc lập, `Assignment - IoT project - DeviceProfile` chỉ chứa thiết bị của nhóm | Tạo RuleChain `PuzzleNet-RuleChain` (bảo toàn đầy đủ nhánh `Message Type Switch → Save Timeseries` như mặc định), sau đó gắn `Default rule chain = PuzzleNet-RuleChain` cho `Assignment - IoT project - DeviceProfile` — **vẫn đặt node lọc `metadata.deviceName === 'PuzzleNet-Gateway-01'`** ở đầu nhánh Alarm để cô lập hoàn toàn. |
| **Đã xác minh** `Assignment - IoT project - DeviceProfile` (hoặc `Root Rule Chain`) dùng chung cho nhiều thiết bị và được phép mở rộng | **KHÔNG thay đổi `Default rule chain` của profile và KHÔNG xóa/sửa nhánh có sẵn.** Tạo RuleChain con `PuzzleNet-RuleChain` riêng; từ output `Success` của `Save Timeseries` trên RuleChain hiện hữu, nối thêm 1 nhánh song song đi qua node **Filter → Script** lọc đúng `metadata.deviceName === 'PuzzleNet-Gateway-01'` rồi chuyển sang node **Flow → Rule Chain** (`PuzzleNet-RuleChain`). Các thiết bị khác không bị ảnh hưởng. |

---

## 2. Node cô lập thiết bị trong `PuzzleNet-RuleChain` (Thay thế hoàn toàn cho `Is entity group`)
Từ đầu vào (hoặc sau output `Success` của `Save Timeseries`), đặt **node Filter → Script** (`Filter PuzzleNet Gateway`) dùng chuẩn metadata của ThingsBoard CE (**KHÔNG dùng `Is entity group`**):

```javascript
// Chi xu ly cho thiet bi PuzzleNet-Gateway-01, tranh anh huong thiet bi khac cung Device Profile
return metadata.deviceName === 'PuzzleNet-Gateway-01';
```
- Nhánh `True` → nối đồng thời tới 3 nhánh cảnh báo bên dưới.
- Nhánh `False` → không nối đi đâu (kết thúc an toàn).

---

## 3. Cấu hình 3 nhánh cảnh báo (sau `Filter PuzzleNet Gateway` → `True`)

### Nhánh 1 — Sai quá ngưỡng (`wrong_attempts >= 3`)
- Node **Filter → Script** (`Check Wrong Limit`), ngôn ngữ TBEL hoặc JS:
  ```javascript
  return msg.wrong_attempts != null && Number(msg.wrong_attempts) >= 3;
  ```
- Output `True` → nối sang node **Action → Create Alarm**:
  - **Alarm type:** `WRONG_LIMIT_EXCEEDED`
  - **Alarm severity:** `CRITICAL`
  - **Alarm details builder (tùy chọn):**
    ```javascript
    return {
      session_id: msg.session_id || "UNKNOWN",
      wrong_attempts: msg.wrong_attempts,
      state: msg.state
    };
    ```

### Nhánh 2 — Quá giờ phiên (`event_type == 'TIMEOUT'`)
- Node **Filter → Script** (`Check Session Timeout`):
  ```javascript
  return msg.event_type != null && String(msg.event_type) === 'TIMEOUT';
  ```
- Output `True` → nối sang node **Action → Create Alarm**:
  - **Alarm type:** `SESSION_TIMEOUT`
  - **Alarm severity:** `MAJOR`

### Nhánh 3 — Mất kết nối & Phục hồi Node A (`node_a_online`)
> **QUAN TRỌNG (Không clear alarm khi telemetry thiếu trường `node_a_online`):**
> **KHÔNG** nối nhánh `False` của node `msg.node_a_online === false` thẳng sang `Clear Alarm`. Khi một bản tin telemetry (ví dụ bản tin `rpc_latency_ms`) không chứa trường `node_a_online`, biểu thức `=== false` trả về `False` và sẽ xóa nhầm cảnh báo `NODE_A_OFFLINE`!

Dùng **1 node Filter → Switch** (`Check Node A Online`) chuẩn ThingsBoard CE với 2 đường ra tường minh:
```javascript
if (msg.node_a_online === false) {
    return ['node_offline'];
}
if (msg.node_a_online === true) {
    return ['node_online'];
}
return [];
```
- Relation `node_offline` → nối sang **Action → Create Alarm** (`Type: NODE_A_OFFLINE`, `Severity: CRITICAL`).
- Relation `node_online` → nối sang **Action → Clear Alarm** (`Type: NODE_A_OFFLINE`).

*(Hoặc dùng 2 node `Filter - Script` song song: Filter 3a `return msg.node_a_online === false;` → `Create Alarm(NODE_A_OFFLINE)` và Filter 3b `return msg.node_a_online === true;` → `Clear Alarm(NODE_A_OFFLINE)`.)*

Khi gói telemetry thiếu trường `node_a_online` (`undefined` / `null`), cả hai nhánh đều không kích hoạt → **KHÔNG clear alarm sai.**

---

## 4. Bật Debug Mode để lấy minh chứng T12
- Bật **Debug mode** trên `Filter PuzzleNet Gateway`, 3 node kiểm tra điều kiện và 3 node `Create Alarm` / `Clear Alarm`.
- Kích hoạt từ T10 (`http://localhost:8080/`): `Nhập sai 3 lần`, `SESSION TIMEOUT`, `Node A mất kết nối (6000ms)` rồi `Node A kết nối lại` → chụp ảnh tab **Events / Debug** lưu vào `demo/evidence/T12/`.
- **Kiểm tra lại toàn bộ RuleChain:** xác nhận không hề có node `Add to group` hay `Is entity group` nào trong sơ đồ.

---

## 5. Cấu hình Notification thật trên ThingsBoard CE (T13)
1. Vào **Notification center → Rules → `+ Add notification rule`**:
   - **Rule name:** `PuzzleNet-Alarm-Alert`
   - **Trigger:** `Alarm`
   - **Alarm types:** `WRONG_LIMIT_EXCEEDED`, `SESSION_TIMEOUT`, `NODE_A_OFFLINE`
   - **Alarm severities:** `CRITICAL`, `MAJOR`
   - **Notify on:** `Created` (và `Updated` nếu cần)
   - *(Lưu ý trên CE: chọn Recipient theo Users/Tenant Administrators có sẵn — không dùng Entity Group.)*
2. **Delivery methods**:
   - Bật **Web** (chuông thông báo trên thanh trên cùng của CoreIOT CE — luôn hoạt động mà không cần SMTP).
   - Bật thêm **Email** nếu server CoreIOT lớp đã cấu hình SMTP.
3. **Template nội dung**:
   - **Subject:** `[PuzzleNet] Cảnh báo ${alarmType} (${alarmSeverity})`
   - **Message:** `[PuzzleNet] Phát hiện ${alarmType} (${alarmSeverity}) trên thiết bị ${alarmOriginatorName} lúc ${alarmCreatedTime}.`
4. Kích hoạt lỗi từ T10, chụp ảnh **Notification Center (chuông)** có timestamp khớp với **Alarms Table**, lưu vào `demo/evidence/T13/`.

> **Muốn sinh file JSON import tự động cho RuleChain?** Export 1 RuleChain thật (ví dụ `Root Rule Chain` hoặc một RuleChain trống) từ server CoreIOT CE của lớp thành file mẫu để bám sát đúng phiên bản schema của server lớp.
