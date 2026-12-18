# P4/SDN L4 Load Balancer

Bộ cân bằng tải TCP lớp 4 (Layer-4 Load Balancer) xây dựng trên nền tảng `P4_16`, `BMv2` (`simple_switch_grpc`), `P4Runtime` và `Mininet`, tích hợp đầy đủ cơ chế cân bằng tải `CRC16-ARC mod 192`, DNAT/Reverse SNAT cập nhật checksum theo RFC 1624, chặn truy cập vượt mặt backend `:8080`, chịu lỗi chọn lọc, bảo vệ luồng TCP khi khôi phục (`flow_pin`), đóng an toàn (`fail-closed`) và mở rộng ngang thêm `s4`.

## Kiến trúc và hợp đồng dữ liệu

- **VIP:** `10.0.0.100:80` (`MAC 02:00:00:00:00:64`); **Backend data:** `10.0.0.11–14:8080`; **Health check:** `GET /health` trên cổng `80` từ `probe` (`10.0.0.50`).
- **Pipeline tiêu chuẩn 4 bảng (`p4src/load_balancer.p4`):** `backend_ips`, `ipv4_forward_tbl`, `reverse_nat`, `bucket_to_server` (`205` mục cho 3 backend, `208` mục cho 4 backend). Dùng cho `TC01`, `TC01b`, `TC03`, `TC04`.
- **Pipeline bảo vệ khôi phục 5 bảng (`p4src/load_balancer_case2.p4`):** mở rộng thêm bảng khớp 5-tuple chính xác `MyIngress.flow_pin` (chế độ `recovery_pins=True` trong `controller/p4info.py` và `controller/recovery_pin.py`). Dùng cho `TC02`.
- **Mạng phòng thí nghiệm:** yêu cầu cấu hình ARP tĩnh; gói ARP đi vào switch bị loại bỏ có chủ ý vì pipeline chỉ xử lý IPv4.

## Cấu trúc thư mục chính

- `p4src/` — Mã nguồn `P4_16` (`load_balancer.p4` 4 bảng và `load_balancer_case2.p4` 5 bảng).
- `controller/` — Bộ điều khiển `P4Runtime` (giám sát sức khỏe, lập kế hoạch 192 bucket, `recovery_pin.py`, đồng bộ `reconciler.py` có exact readback).
- `services/` — Dịch vụ HTTP mẫu cho backend (`backend_data` `:8080`, `health_endpoint` `:80`).
- `topology/` — Cấu hình Mininet, thiết lập ARP tĩnh và bộ khởi chạy `simple_switch_grpc`.
- `tools/` — Script kiểm tra tĩnh, biên dịch (`compile_p4.sh`, `compile-case2-recovery.sh`, `compile-tc1b.sh`), bộ đo C `epoll` (`tools/tc1b/`) và các runner thực nghiệm `TC01`–`TC04`.
- `tests/unit/` — Bộ kiểm thử đơn vị toàn hệ thống.
- `demo/` — Giao diện web trực quan hóa topology, bảng băm 192 bucket và kết quả thực nghiệm (`python3 demo/server.py`).
- `docs/` — Báo cáo hoàn chỉnh ([Bao_cao_du_an_P4_SDN_Load_Balancer.md](docs/Bao_cao_du_an_P4_SDN_Load_Balancer.md)), hướng dẫn chạy ([Huong_dan_chay_va_doc_ket_qua_P4_SDN.md](docs/Huong_dan_chay_va_doc_ket_qua_P4_SDN.md)) và đặc tả kỹ thuật.
- `final-report-evidence/v2/` — 6 tệp `result.json` bằng chứng thực nghiệm đã kiểm chứng kèm `manifest.sha256`.

## Biên dịch và kiểm thử ngoại tuyến (không cần `sudo`)

```bash
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh

# 1. Kiểm tra tĩnh cấu hình và mã nguồn P4
"$PYTHON" -I tools/validate_config.py
"$PYTHON" -I tools/check_p4_source.py

# 2. Biên dịch 2 pipeline P4 và bộ đo tải C epoll
P4C=p4c-bm2-ss sh tools/compile_p4.sh
P4C=p4c-bm2-ss PYTHON="$PYTHON" bash tools/compile-case2-recovery.sh
bash tools/compile-tc1b.sh

# 3. Chạy toàn bộ 181 kiểm thử đơn vị (168 pytest + 7 TC01 + 6 demo)
.venv/bin/pytest -q tests/unit
python3 tools/testcases-v2/test_tc01.py -v
(cd demo && python3 -m unittest test_demo.py -v)

# 4. Kiểm tra toàn vẹn gói bằng chứng thực nghiệm
(cd final-report-evidence/v2 && sha256sum -c manifest.sha256)
```

## Tóm tắt kết quả 5 kịch bản thực nghiệm

Chi tiết lệnh chạy từng kịch bản xem tại [docs/Huong_dan_chay_va_doc_ket_qua_P4_SDN.md](docs/Huong_dan_chay_va_doc_ket_qua_P4_SDN.md) và báo cáo đầy đủ tại [docs/Bao_cao_du_an_P4_SDN_Load_Balancer.md](docs/Bao_cao_du_an_P4_SDN_Load_Balancer.md):

| Kịch bản | Mục tiêu | Kết quả | Tóm tắt số đo xác minh |
| :---: | :--- | :---: | :--- |
| **`TC01`** | Tải bậc thang `1k → 10k RPS` (Python + BMv2 gốc) | **`FAIL`** *(NOT_REACHED)* | Thực phát `610–645 RPS`, đỉnh HTTP 200 `326,33 RPS`, lệch tải `0,28–4,32 pp`. |
| **`TC01b`** | Cô lập nút cổ chai trên cùng `load_balancer.json` (C `epoll` + `bmv2-opt`) | **`PARTIAL`** | Loopback `10.000 RPS` (`0` lỗi). **PASS `8/16` nấc (`200→2.000 RPS`)**, `p99@1k = 0,63 ms`, đỉnh **`2.942,67 RPS`** (`×9,02`), lệch `1k–10k` `0,30–1,62 pp`, `0` `ListenDrops`, bão hòa CPU BMv2 `157,7%` từ `3.000 RPS`. |
| **`TC02`** | Hạ `s2` và phục hồi bảo vệ 2 kết nối TCP mẫu (`flow_pin`) | **`PASS`** | Failover đổi `64`/giữ `128` bucket trong `38,96 ms` (`0` gói về `s2`); phục hồi giữ `6/6` HTTP 200 (`0` reconnect, `0` retrans) và `s2` nhận `13/48` luồng mới. |
| **`TC03`** | Hạ toàn bộ 3 backend (`fail-closed`) | **`PASS`** | Readback `192/192` luật `drop_default`; PCAP 4 cổng: `3` gói ingress, `0/0/0` gói egress, `0` HTTP 200. |
| **`TC04`** | Mở rộng ngang thêm `s4` (8 cổng) | **`PASS`** | Nạp `208` mục tiên quyết + health `3/3`; đổi `48`/giữ `144` bucket (`48×4`); `s4` nhận `12/48` luồng mới và NAT 2 chiều đúng `4/4` qua PCAP. |

## Chạy giao diện web trực quan hóa

```bash
python3 demo/server.py --host 127.0.0.1 --port 8090
```
