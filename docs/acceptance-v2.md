# Bộ kiểm thử thực nghiệm P4/SDN (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`)

**Trạng thái hiện tại (18/12/2026):** Toàn bộ 5 kịch bản đã được hợp nhất trên nhánh `main` của `/home/cuong/CNMKLT-project`, đã thực thi trong môi trường `Mininet/BMv2` cô lập và lưu bằng chứng xác minh tại `final-report-evidence/v2/` (kèm `manifest.sha256`).

Phạm vi áp dụng: chỉ topology `Mininet/BMv2` của đồ án, chỉ phát lưu lượng tới VIP `10.0.0.100:80` từ các client Mininet (`c1`, `c2`, `c3`). Tuyệt đối không nhắm dashboard `:8090`, dịch vụ LAN hoặc máy sản xuất.

## Danh sách 5 kịch bản và kết quả đã xác minh

| Kịch bản | Bài kiểm thử | Pipeline & công cụ (từ `/home/cuong/CNMKLT-project`) | Kết quả thực tế | Bằng chứng (`final-report-evidence/v2/`) |
| :---: | :--- | :--- | :---: | :--- |
| **`TC01`** | Tải bậc thang `1.000 → 10.000 RPS` (`Connection: close`, không retry) | `build/load_balancer.json` (4 bảng), `tools/run_g2_runtime_acceptance.py --exercise-rps-ladder` | **`FAIL`** *(0/10 nấc `NOT_REACHED`, đỉnh `326,33 RPS`, lệch `0,28–4,32 pp`)* | `tc01-4d526ef9-result.json` |
| **`TC01b`** | Cô lập nút cổ chai trên cùng `load_balancer.json` (`200 → 10.000 RPS`) | `build/load_balancer.json` (4 bảng), `tools/run_tc1b_runtime_acceptance.py` + C `epoll` + `bmv2-opt` | **`PARTIAL`** *(PASS `8/16` nấc `200→2.000 RPS`, `p99@1k = 0,63 ms`, đỉnh `2.942,67 RPS`, bão hòa CPU BMv2 `157,7%` từ `3.000 RPS`)* | `tc1b-default-551b6e7f-result.json`, `tc1b-opt-5e5051ce-result.json` |
| **`TC02`** | Hạ `s2`, giữ 2 kết nối TCP mẫu xuyên qua lúc phục hồi `s2` | `build/case2-recovery.json` (5 bảng có `flow_pin`), `tools/run_g2_runtime_acceptance.py --protect-failback` | **`PASS`** *(failover `64` đổi/`128` giữ trong `38,96 ms`, `0` gói tới `s2`; 2 socket mẫu `6/6` HTTP 200, `0` reconnect, `0` retrans; `s2` nhận `13/48` luồng mới)* | `tc02-a0ec2d6c-result.json` |
| **`TC03`** | Hạ toàn bộ `s1`, `s2`, `s3` (`fail-closed`) | `build/load_balancer.json` (4 bảng), `tools/run_g2_runtime_acceptance.py --exercise-tc03` | **`PASS`** *(`192/192` luật `drop_default`, PCAP `3` gói ingress, `0/0/0` gói egress, `0` HTTP 200)* | `tc03-05f945ce-result.json` |
| **`TC04`** | Mở rộng ngang từ 3 lên 4 backend (`s4`, cổng 8) | `build/load_balancer.json` (4 bảng), `tools/run_tc04_runtime_acceptance.py` | **`PASS`** *(nạp `208` mục tiên quyết + health `3/3`; đổi `48`/giữ `144` bucket; `s4` nhận `12/48` luồng mới, NAT 2 chiều đúng `4/4` qua PCAP)* | `tc04-9693ed06-result.json` |

## Các ràng buộc diễn giải số liệu

- **TC01 / TC01b:** RPS đo yêu cầu HTTP mới trên giây (`Connection: close`, không retry), cửa sổ `3 giây/nấc`. Nấc nào ghi dưới `98%` tải mục tiêu vào TCP là `NOT_REACHED`; đạt ngưỡng phát nhưng HTTP 200 `< 99,9%` hoặc độ lệch backend `> 10 pp` là `FAIL`. Không suy diễn đạt `10.000 RPS` từ các nấc thấp hơn.
- **TC02:** Kết luận không đứt kết nối chỉ áp dụng cho 2 kết nối TCP mẫu đã đăng ký trong `flow_pin` đi qua cửa sổ failback và bộ đếm `TCP_INFO` retransmission phía client, không suy rộng thành conntrack tổng quát cho mọi kết nối bất kỳ.
- **TC03:** Timeout (`curl exit 28`) kèm bằng chứng PCAP `ingress = 3` và `egress = 0/0/0` là hành vi `fail-closed` mong đợi.
- **TC04:** Phân bổ `48/48/48/48` bucket không đảm bảo tỷ lệ request mẫu nhỏ bằng chính xác `25%` và áp dụng cho quy trình chuyển bảng sau khi rút kết nối cũ (`drained cutover`).

Xem chi tiết quy trình chạy lại tại [Huong_dan_chay_va_doc_ket_qua_P4_SDN.md](Huong_dan_chay_va_doc_ket_qua_P4_SDN.md), chi tiết `TC02` tại [case2-protected-reintegration.md](case2-protected-reintegration.md), chi tiết `TC03`/`TC04` tại [acceptance-v2-tc03-tc04.md](acceptance-v2-tc03-tc04.md) và báo cáo đầy đủ tại [Bao_cao_du_an_P4_SDN_Load_Balancer.md](Bao_cao_du_an_P4_SDN_Load_Balancer.md).
