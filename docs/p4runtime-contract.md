# P4Runtime Control-Plane Contract

Bộ điều khiển `P4Runtime` chỉ quản lý các bảng đã định nghĩa trong lược đồ `P4Info` sinh ra bởi `p4c-bm2-ss` và tự động phân giải mọi ID bảng/hành động/trường khớp từ `P4Info` (không hard-code ID số).

## 1. Hợp đồng tiêu chuẩn 4 bảng (`p4src/load_balancer.p4`)

Dùng cho vận hành nền và các kịch bản `TC01`, `TC01b`, `TC03`, `TC04` (`recovery_pins=False`):

1. `MyIngress.backend_ips`: khớp `EXACT` trên `hdr.ipv4.dstAddr` (32-bit); hành động `mark_backend_ip()`.
2. `MyIngress.ipv4_forward_tbl`: khớp `LPM` trên `hdr.ipv4.dstAddr` (32-bit); hành động `forward_ipv4(dmac, port)`, `drop_default()`.
3. `MyIngress.reverse_nat`: khớp `EXACT` trên `(std.ingress_port, hdr.ipv4.srcAddr, hdr.tcp.srcPort)`; hành động `restore_vip(vip_mac)`.
4. `MyIngress.bucket_to_server`: khớp `EXACT` trên `meta.bucket` (`0..191`); hành động `set_server(dip, dmac, port)`, `drop_default()`.

- Cấu hình 3 backend gồm **205 mục**: `192` bucket (`64/64/64` theo thứ tự `s1`, `s2`, `s3`), `3` mục `reverse_nat`, `3` mục `backend_ips`, `7` tuyến `/32` trong `ipv4_forward_tbl`.
- Cấu hình mở rộng 4 backend (`TC04`) gồm **208 mục**: bổ sung `1` mục `backend_ips`, `1` tuyến `/32` và `1` mục `reverse_nat` cho `s4` trước khi chuyển `48` bucket thành `48/48/48/48`.
- Khi toàn bộ backend đều `DOWN` (`TC03`), toàn bộ `192/192` mục `bucket_to_server` được giữ lại với hành động tường minh `MyIngress.drop_default`.

## 2. Hợp đồng mở rộng 5 bảng có bảo vệ khôi phục (`p4src/load_balancer_case2.p4`)

Dùng cho kịch bản `TC02` (`recovery_pins=True` trong `P4InfoResolver` và `load_pipeline_identity`):

5. `MyIngress.flow_pin`: khớp `EXACT` trên đầy đủ 5-tuple TCP `(hdr.ipv4.srcAddr, hdr.ipv4.dstAddr, hdr.ipv4.protocol, hdr.tcp.srcPort, hdr.tcp.dstPort)`; hành động `record_flow_pin(dip, dmac, port)` (kích thước tối đa `4096`).

- `flow_pin` chạy ngay trước `bucket_to_server`: nếu `bucket_to_server` khớp `set_server`, đích đã ghim được ưu tiên; nếu `bucket_to_server` khớp `drop_default`, hành động thả gói vẫn thắng để bảo toàn chính sách `fail-closed`.

## 3. Quy tắc đồng bộ trạng thái và giới hạn

- Mọi thao tác ghi phải thiết lập quyền chủ (`Mastership Arbitration`, `election_id > 0`), nạp pipeline qua `SetForwardingPipelineConfig` và kiểm tra khớp `SHA-256` trước khi ghi bảng.
- `Reconciler` sắp xếp thứ tự ghi an toàn: `backend_ips → ipv4_forward_tbl → reverse_nat → flow_pin → bucket_to_server` khi thêm/sửa và đảo ngược khi xóa, sau đó thực hiện `Exact Readback` để xác nhận trạng thái `CONFIRMED`. Bất kỳ lỗi mastership, ghi thiếu hoặc sai khác readback nào đều đánh dấu `DEGRADED`.
- `reverse_nat` kiểm tra điều kiện nguồn trong topology có kiểm soát, không phải stateful NAT/conntrack tổng quát. `flow_pin` chỉ bảo vệ tập 5-tuple được đăng ký tường minh trong cửa sổ khôi phục.
