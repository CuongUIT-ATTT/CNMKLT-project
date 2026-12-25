# HƯỚNG DẪN CHẠY THỰC NGHIỆM VÀ ĐỌC KẾT QUẢ LAB P4/SDN LOAD BALANCER

Tài liệu này hướng dẫn quy trình biên dịch, kiểm thử đơn vị, chạy thật toàn bộ **5 kịch bản thực nghiệm (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`)** từ kho mã nguồn hợp nhất `/home/cuong/CNMKLT-project` (nhánh `main` — `https://github.com/CuongUIT-ATTT/CNMKLT-project`) trên máy chủ lab `ubuntu-dell` (`192.168.1.12`), đồng thời hướng dẫn cách đọc, đối chiếu và kiểm chứng số liệu từ các tệp `result.json` và `PCAP`.

---

## 1. Tổng quan 5 kịch bản và quy tắc an toàn bắt buộc

### 1.1. Bản đồ kịch bản trong kho hợp nhất (`/home/cuong/CNMKLT-project`)

Toàn bộ mã nguồn P4, bộ điều khiển, công cụ đo tải C `epoll`, kịch bản thực nghiệm, kiểm thử đơn vị, tài liệu, bằng chứng `final-report-evidence/v2/` và web dashboard `demo/` đều đã được hợp nhất trên cùng nhánh `main` tại `/home/cuong/CNMKLT-project`:

| Kịch bản | Script thực thi (từ `/home/cuong/CNMKLT-project`) | Pipeline P4 sử dụng | Mục tiêu kiểm chứng |
| :---: | :--- | :--- | :--- |
| **`TC01`** | `tools/run_g2_runtime_acceptance.py --exercise-rps-ladder` | `build/load_balancer.json` (4 bảng, `205` mục) | Tải bậc thang `1.000 → 10.000 RPS` bằng harness Python + BMv2 mặc định (`86 MB`) |
| **`TC01b`** | `tools/run_tc1b_runtime_acceptance.py` (kèm `bmv2-opt`) | **Cùng bit-for-bit** `build/load_balancer.json` (`SHA-256: 559cf063...`) | Cô lập nút cổ chai `TC01` bằng harness C `epoll` + `bmv2-opt` (`3,8 MB`), dải `200 → 10.000 RPS` |
| **`TC02`** | `tools/run_g2_runtime_acceptance.py --protect-failback` | `build/case2-recovery.json` (5 bảng có `flow_pin` từ `p4src/load_balancer_case2.p4`) | Hạ `s2` (`64/128` bucket), rồi phục hồi `s2` không làm đứt 2 kết nối TCP mẫu trên `s1`/`s3` |
| **`TC03`** | `tools/run_g2_runtime_acceptance.py --exercise-tc03` | `build/load_balancer.json` (4 bảng) | Hạ toàn bộ `s1`, `s2`, `s3` (`fail-closed`), xác nhận `192/192` luật `drop_default` và PCAP 4 cổng |
| **`TC04`** | `tools/run_tc04_runtime_acceptance.py` | `build/load_balancer.json` (4 bảng, topology 8 cổng) | Mở rộng ngang thêm `s4` (cổng 8), đổi `48`/giữ `144` bucket (`48×4`) và xác minh NAT 2 chiều |

### 1.2. Quy tắc an toàn bắt buộc

1. **Chỉ phát lưu lượng vào VIP `10.0.0.100:80`** từ các namespace client Mininet (`c1`, `c2`, `c3`). Tuyệt đối **không** phát tải vào web dashboard `:8090` hay bất kỳ cổng dịch vụ ngoài lab nào.
2. **Không dừng các dịch vụ nền ngoài lab** trên `ubuntu-dell` (như `cnmklt-demo.service`, `9router.service`, `ai-quota-hub.service`, `service-hub.service`).
3. **Không bỏ qua pha kiểm tra tiền điều kiện (`--preflight-only`):** Mỗi lần chạy runtime bắt buộc phải có một tệp preflight mới tương ứng đúng bộ cờ; sau khi chạy xong, runner sẽ tự chuyển biên nhận preflight đó vào thư mục `*-preflight-consumed` để tránh dùng lại chứng thực cũ.
4. **Chạy tuần tự từng kịch bản và xác minh dọn sạch sau mỗi lần chạy:** Chỉ chuyển sang kịch bản tiếp theo khi không còn tiến trình `simple_switch_grpc`, `mininet`, `tcpdump`, `tc1b-fast-*` và không còn giao diện ảo `lb-eth*`, `s*-eth*`, `h*-eth*`.

---

## 2. Chuẩn bị phiên SSH, biên dịch và kiểm thử ngoại tuyến

### 2.1. Nạp toolchain và kiểm tra trạng thái lab sạch

```bash
ssh ubuntu-dell
cd /home/cuong/CNMKLT-project
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh

echo "=== KIỂM TRA LAB SẠCH TRƯỚC KHI CHẠY ==="
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
ss -tlnp | grep -E ':50051|:9090' || echo "OK_LAB_PORTS_CLEAN"
```

Kỳ vọng cả 3 dòng đều in `OK_PROCS_CLEAN`, `OK_LINKS_CLEAN`, `OK_LAB_PORTS_CLEAN`.

### 2.2. Biên dịch toàn bộ artifact và chạy kiểm thử đơn vị (không cần `sudo`)

```bash
cd /home/cuong/CNMKLT-project
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh

# 1. Kiểm tra tĩnh cấu hình và mã nguồn P4
"$PYTHON" -I tools/validate_config.py
"$PYTHON" -I tools/check_p4_source.py

# 2. Biên dịch pipeline 4 bảng chuẩn (TC01, TC01b, TC03, TC04)
P4C=p4c-bm2-ss sh tools/compile_p4.sh

# 3. Biên dịch pipeline 5 bảng có flow_pin (TC02)
P4C=p4c-bm2-ss PYTHON="$PYTHON" bash tools/compile-case2-recovery.sh

# 4. Biên dịch bộ đo tải C epoll (TC01b)
bash tools/compile-tc1b.sh

# 5. Chạy trọn bộ 181 kiểm thử đơn vị (168 pytest + 7 TC01 + 6 demo)
.venv/bin/pytest -q tests/unit
python3 tools/testcases-v2/test_tc01.py -v
(cd demo && python3 -m unittest test_demo.py -v)
```

### 2.3. Ý nghĩa các thành phần trong mỗi khối lệnh chạy runtime

| Thành phần lệnh | Ý nghĩa kỹ thuật |
| :--- | :--- |
| `source .../env.sh` | Nạp đúng `PATH`, `LD_LIBRARY_PATH` và biến `$PYTHON` trỏ tới môi trường Python có sẵn `p4runtime`/gRPC và `mininet`. |
| `sudo -v` | Xác thực mật khẩu `sudo` một lần ở đầu khối để chuỗi `preflight && runtime` chạy liền mạch. |
| `sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH"` | Giữ nguyên biến môi trường toolchain khi nâng quyền `root` (do `sudo` mặc định reset `PATH`). |
| `"$PYTHON" -I` | Chạy Python ở chế độ cô lập (`isolated mode`), tránh lẫn gói Python ngoài dự án. |
| `--preflight-only` | Pha 1 (chỉ đọc): kiểm tra hợp đồng `P4Info`, `SHA-256` pipeline, cổng gRPC/Thrift rảnh, trạng thái OVS nền rồi xuất biên nhận preflight. |
| `--operator-approved-runtime` | Pha 2 (chạy thật): nạp biên nhận preflight, dựng Mininet/BMv2, phát lưu lượng tới VIP `10.0.0.100:80`, thu PCAP/telemetry, dọn sạch lab và xuất `result.json`. |

---

## 3. Lệnh chạy từng Kịch bản (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`)

> **Lưu ý:** Chạy lần lượt từng khối lệnh trong cùng phiên SSH tại `/home/cuong/CNMKLT-project` sau khi đã chạy `source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh` và bước biên dịch ở Mục 2.2.

### 3.1. `TC01` — Tải bậc thang `1.000 → 10.000 RPS` (Python harness + BMv2 mặc định)

```bash
cd /home/cuong/CNMKLT-project
sudo -v

sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py \
  --exercise-rps-ladder \
  --preflight artifacts/tc01-preflight.json \
  --artifact-dir artifacts/tc01-runtime \
  --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py \
  --exercise-rps-ladder \
  --preflight artifacts/tc01-preflight.json \
  --artifact-dir artifacts/tc01-runtime \
  --operator-approved-runtime

echo "=== CHECK CLEANUP SAU TC01 ==="
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

- **Điểm cần chú ý:** Cờ `--exercise-rps-ladder` phải giống nhau ở cả hai pha preflight và runtime. Trên CPU 2 lõi với harness Python + BMv2 mặc định, kết quả dự kiến là `NOT_ALL_STAGES_PASS` (`0/10` nấc đạt ngưỡng phát — `NOT_REACHED`, đỉnh HTTP 200 `~326 RPS`).

---

### 3.2. `TC01b` — Cô lập nút cổ chai bằng C `epoll` + `bmv2-opt` (`200 → 10.000 RPS`)

```bash
cd /home/cuong/CNMKLT-project
# Recommended: use the checked wrapper so preflight and runtime select the same binary.
# bash tools/run_tc1b_opt.sh
OPT_PATH="/opt/p4-lab/toolchains/bmv2-opt/bin:$PATH"
OPT_LD="/opt/p4-lab/toolchains/bmv2-opt/lib:$LD_LIBRARY_PATH"
sudo -v

sudo env PATH="$OPT_PATH" LD_LIBRARY_PATH="$OPT_LD" "$PYTHON" -I \
  tools/run_tc1b_runtime_acceptance.py \
  --bmv2-prefix /opt/p4-lab/toolchains/bmv2-opt \
  --preflight artifacts/tc1b-opt-preflight.json \
  --artifact-dir artifacts/tc1b-opt-runtime \
  --preflight-only && \
sudo env PATH="$OPT_PATH" LD_LIBRARY_PATH="$OPT_LD" "$PYTHON" -I \
  tools/run_tc1b_runtime_acceptance.py \
  --bmv2-prefix /opt/p4-lab/toolchains/bmv2-opt \
  --preflight artifacts/tc1b-opt-preflight.json \
  --artifact-dir artifacts/tc1b-opt-runtime \
  --operator-approved-runtime

echo "=== CHECK CLEANUP SAU TC01b ==="
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

- **Điểm cần chú ý:**
  - `OPT_PATH` đặt `/opt/p4-lab/toolchains/bmv2-opt/bin` đứng trước `$PATH` để runner gọi bản `simple_switch_grpc` tối ưu (`3,8 MB`, `-O3 -march=native --disable-logging-macros --disable-elogger`) mà vẫn dùng **y nguyên bit-for-bit `build/load_balancer.json` (`SHA-256: 559cf063...`)**.
  - Nếu chạy không có `OPT_PATH` (dùng BMv2 gốc `86 MB`, lượt đối chứng trung gian), hệ thống chỉ đạt `PASS` 2 nấc (`200`, `400 RPS`). Với `bmv2-opt`, kết quả dự kiến là `PARTIAL_PASS_SATURATION_PROVEN` (`PASS` 8 nấc `200 → 2.000 RPS`, đỉnh `2.942,67 RPS` ở `3.000 RPS`).

---

### 3.3. `TC02` — Hạ `s2` và phục hồi `s2` có bảo vệ 2 kết nối TCP mẫu (`flow_pin`)

```bash
cd /home/cuong/CNMKLT-project
sudo -v

sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py \
  --protect-failback \
  --p4info build/case2-recovery.p4info.txt \
  --pipeline-json build/case2-recovery.json \
  --manifest build/case2-recovery.manifest.json \
  --preflight artifacts/tc02-preflight.json \
  --artifact-dir artifacts/tc02-runtime \
  --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py \
  --protect-failback \
  --p4info build/case2-recovery.p4info.txt \
  --pipeline-json build/case2-recovery.json \
  --manifest build/case2-recovery.manifest.json \
  --preflight artifacts/tc02-preflight.json \
  --artifact-dir artifacts/tc02-runtime \
  --operator-approved-runtime

echo "=== CHECK CLEANUP SAU TC02 ==="
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

- **Điểm cần chú ý:** Sử dụng bộ 3 tệp biên dịch `build/case2-recovery.*` (từ `p4src/load_balancer_case2.p4` có bảng thứ 5 `MyIngress.flow_pin`) cùng cờ `--protect-failback`. Kết quả dự kiến: `PASS`.

---

### 3.4. `TC03` — Hạ toàn bộ 3 backend (`fail-closed` + PCAP 4 cổng)

```bash
cd /home/cuong/CNMKLT-project
sudo -v

sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py \
  --exercise-tc03 \
  --preflight artifacts/tc03-preflight.json \
  --artifact-dir artifacts/tc03-runtime \
  --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py \
  --exercise-tc03 \
  --preflight artifacts/tc03-preflight.json \
  --artifact-dir artifacts/tc03-runtime \
  --operator-approved-runtime

echo "=== CHECK CLEANUP SAU TC03 ==="
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

- **Điểm cần chú ý:** Dùng đúng `--exercise-tc03` ở cả preflight và runtime (không dùng cờ cũ `--exercise-all-down`). Kết quả dự kiến: `PASS` (`192/192` luật `drop_default`, `3` gói ingress, `0/0/0` gói egress).

---

### 3.5. `TC04` — Mở rộng ngang thêm máy chủ `s4` (topology 8 cổng)

```bash
cd /home/cuong/CNMKLT-project
sudo -v

sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_tc04_runtime_acceptance.py \
  --preflight artifacts/tc04-preflight.json \
  --artifact-dir artifacts/tc04-runtime \
  --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_tc04_runtime_acceptance.py \
  --preflight artifacts/tc04-preflight.json \
  --artifact-dir artifacts/tc04-runtime \
  --operator-approved-runtime

echo "=== CHECK CLEANUP SAU TC04 ==="
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

- **Điểm cần chú ý:** Runner tự dựng topology 8 cổng có sẵn `s4` (`10.0.0.14:8080`, cổng 8), nạp `208` mục tiên quyết, xác minh health `3/3` + drain kết nối cũ rồi mới chuyển đúng `48` bucket sang `s4`. Kết quả dự kiến: `PASS`.

---

## 4. Hướng dẫn đọc và thẩm định kết quả (`result.json` và `PCAP`)

Các tệp `result.json` chốt của đợt chạy thực nghiệm đã được lưu trực tiếp trong kho tại `final-report-evidence/v2/` kèm mã kiểm tra toàn vẹn `manifest.sha256` (các lần chạy mới sẽ xuất thêm vào `artifacts/<case>-runtime/<run_id>/result.json`). Kiểm tra nhanh toàn vẹn 6 tệp bằng chứng:

```bash
cd /home/cuong/CNMKLT-project/final-report-evidence/v2
sha256sum -c manifest.sha256
```

### 4.1. Checklist 6 trường gốc bắt buộc trong mọi `result.json`

| Đường dẫn JSON | Giá trị hợp lệ | Ý nghĩa kiểm chứng |
| :--- | :--- | :--- |
| `status` | `PASS` (hoặc `NOT_ALL_STAGES_PASS` ở `TC01` / `PARTIAL_PASS_SATURATION_PROVEN` ở `TC01b`) | Kết luận tổng của runner |
| `pipeline.bmv2_json_sha256` | `559cf063...` (`TC01`, `TC01b`, `TC03`, `TC04`) hoặc `972241cb...` (bản chạy `TC02` `a0ec2d6c` trước khi đổi tên tệp nguồn) / `d41ba529...` (biên dịch mới từ `p4src/load_balancer_case2.p4` trên `main`, cùng `p4info_sha256: 324547e9...`) | Xác nhận chạy đúng pipeline P4 đã biên dịch |
| `switch.command[0]` | `.../p4-2025-jun-01/.../simple_switch_grpc` hoặc `.../bmv2-opt/bin/simple_switch_grpc` (`TC01b`) | Xác nhận đúng binary BMv2 đã chạy |
| `initial_bucket_snapshot` | `entries: 205`, `allocation_by_dip: {10.0.0.11: 64, 10.0.0.12: 64, 10.0.0.13: 64}` | Bảng nền cân bằng tuyệt đối `64/64/64` |
| `protected_ovs_comparison.status` | `"PASS"` (`before_digest == after_digest`) | Không làm thay đổi cấu hình mạng ngoài lab |
| `cleanup` | Mọi danh sách (`cleanup_errors`, `lingering_*`) đều rỗng `[]` | Lab được dọn sạch hoàn toàn sau khi kết thúc |

Lệnh kiểm tra nhanh 6 trường gốc:

```bash
python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
print("status       :", d["status"])
print("switch_bin   :", d["switch"]["command"][0])
print("pipeline_sha :", d["pipeline"]["bmv2_json_sha256"])
print("init_buckets :", d["initial_bucket_snapshot"]["allocation_by_dip"], "entries=", d["initial_bucket_snapshot"]["entries"])
print("post_readback:", d.get("post_traffic_readback_entries"))
print("ovs_check    :", d["protected_ovs_comparison"]["status"])
print("cleanup_clean:", all(not v for v in d["cleanup"].values()), d["cleanup"])
' /home/cuong/CNMKLT-project/final-report-evidence/v2/tc01-4d526ef9-result.json
```

---

### 4.2. Cách đọc chi tiết từng Kịch bản

#### A. Đọc kết quả `TC01` (`cases.TC01.stages[]`)

```bash
python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
for s in d["cases"]["TC01"]["stages"]:
    print(f"""target={s["target_rps"]:5d} | att={s["attempted_rps"]:7.2f} | sent={s["http_sent_rps"]:7.2f} | ok={s["successful_per_stage_second"]:7.2f} | p95={s["p95_ms"]:7.2f} | p99={s["p99_ms"]:7.2f} | dev={s["max_share_deviation_pp"]:4.2f}pp | fails={s["failure_counts"]} | {s["status"]}""")
' /home/cuong/CNMKLT-project/final-report-evidence/v2/tc01-4d526ef9-result.json
```

- **Tiêu chí `PASS` của một nấc:** Đạt đồng thời `attempted >= 98% planned`, `successful / attempted >= 99,9%` và `max_share_deviation_pp <= 10,0 pp`. Nếu không đạt ngưỡng phát `98%`, nấc được đánh `NOT_REACHED` (không suy diễn thành `PASS`).

#### B. Đọc kết quả `TC01b` (`cases.TC1b.ablation_summary` & `stages[]`)

```bash
python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
c = d["cases"]["TC1b"]
print("SUMMARY:", json.dumps(c["ablation_summary"], indent=2))
for s in c["stages"]:
    t = s["telemetry"]
    ld = t["backend_netstat_delta"]["ListenDrops"]
    sr = t["client_netstat_delta"]["TCPSynRetrans"]
    print(f"""target={s["target_rps"]:5d} | att={s["attempted_rps"]:7.2f} | ok={s["successful_per_stage_second"]:7.2f} | p50={s["p50_ms"]:6.2f} p99={s["p99_ms"]:7.2f} | dev={s["max_share_deviation_pp"]:4.2f}pp | bmv2={t["bmv2_cpu_pct"]:5.1f}% be={t["backends_cpu_pct"]:4.1f}% | LD={ld} SYNret={sr:4d} | {s["status"]}""")
' /home/cuong/CNMKLT-project/final-report-evidence/v2/tc1b-opt-5e5051ce-result.json
```

*(Thay tệp cuối bằng `tc1b-default-551b6e7f-result.json` để xem lượt đối chứng trung gian với BMv2 mặc định `86 MB`: `PASS` 2 nấc `200`/`400 RPS`, BMv2 CPU đạt `135,8%`.)*

#### C. Đọc kết quả `TC02` (Pha `s2` DOWN và Pha phục hồi `flow_pin`)

```bash
python3 -c '
import json, pathlib, sys
d = json.load(open(sys.argv[1]))
p_down = d["cases"]["G2-02"]
p_rec  = d["cases"]["G2-03"]
print("=== PHA s2 DOWN (FAILOVER) ===")
print("status      :", p_down["status"])
print("bucket_diff :", p_down["bucket_diff"])
print("flows       :", p_down["flows"]["distribution"])
print("pcap_counts :", [(pathlib.Path(c["pcap"]).name, c.get("checksum_validated_packets")) for c in p_down["captures"]])
print("\n=== PHA s2 PHỤC HỒI (PROTECTED FAILBACK) ===")
print("status      :", p_rec["status"])
print("reint_diff  :", p_rec["reintegration_diff"])
print("flows_new   :", p_rec["flows"]["distribution"])
print("protection  :", json.dumps(p_rec["protection"], indent=2))
' /home/cuong/CNMKLT-project/final-report-evidence/v2/tc02-a0ec2d6c-result.json
```

- **Tiêu chí đối chiếu:** Pha failover đổi `64` / giữ `128` bucket và `0` gói tới `lb-eth6` (`s2`); pha phục hồi giữ `6/6` HTTP 200 trên 2 socket mẫu `c1:34001` (`s1`) và `c1:34006` (`s3`) với `socket_reconnects == 0`, `client_tcp_retransmissions == 0`, đồng thời luồng mới quay lại được `s2` (`13/48`).

#### D. Đọc kết quả `TC03` (`cases.TC03` + PCAP 4 cổng)

```bash
python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
c = d["cases"]["TC03"]
print("status          :", c["status"])
print("baseline_health :", c["baseline_health"])
print("explicit_drops  :", c["explicit_drop_actions"], "/ 192")
print("ingress_pkts    :", c["matching_client_ingress_packets"], c["matching_client_ingress_by_source_port"])
print("backend_egress  :", c["matching_backend_egress_packets"])
print("vip_attempts    :", c["vip_attempts"])
' /home/cuong/CNMKLT-project/final-report-evidence/v2/tc03-05f945ce-result.json
```

- **Tiêu chí đối chiếu:** `explicit_drop_actions == 192`, `matching_client_ingress_packets == 3`, `matching_backend_egress_packets == {s1: 0, s2: 0, s3: 0}`, `0` HTTP 200 (`3/3` timeout `curl exit 28`).

#### E. Đọc kết quả `TC04` (`cases.TC04` + PCAP NAT 2 chiều)

```bash
python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
c = d["cases"]["TC04"]
print("status               :", c["status"])
print("prereq_readback      :", c["prerequisites_readback_entries"])
print("s4_health_codes      :", c["s4_health_codes"])
print("s4_data              :", c["s4_data"])
print("drained_before_switch:", c["drained_sockets_before_switch"])
print("changed / unchanged  :", c["changed_buckets"], "/", c["unchanged_buckets"], "moved_by_owner=", c["moved_by_owner"])
print("final_readback       :", c["final_readback_entries"])
print("fresh_vip_flows      :", c["fresh_vip_flows_by_backend"])
print("same_flow_nat_proof  :", json.dumps(c["same_flow_nat_proof"], indent=2))
' /home/cuong/CNMKLT-project/final-report-evidence/v2/tc04-9693ed06-result.json
```

- **Tiêu chí đối chiếu:** `prerequisites_readback_entries == 208`, `s4_health_codes == [200, 200, 200]`, `drained_sockets_before_switch == 0`, `changed_buckets == 48` (`16` từ mỗi `s1/s2/s3`), `unchanged_buckets == 144`, `fresh_vip_flows_by_backend["s4"] > 0` (`12/48`), và `same_flow_nat_proof` đạt `4/4`.

---

### 4.3. Tự soi gói tin PCAP bằng `tcpdump` (trên máy lab `ubuntu-dell`)

```bash
# Soi PCAP ingress của TC03 (3 gói SYN tới 10.0.0.100.80)
tcpdump -nn -vv -e -r /home/cuong/CNMKLT-project/artifacts/tc03-runtime/05f945cef0b24690a0cc4b1200e738a4/tc03-all-down/capture-lb-eth1.pcap

# Soi PCAP egress của TC03 (0 packets)
tcpdump -nn -r /home/cuong/CNMKLT-project/artifacts/tc03-runtime/05f945cef0b24690a0cc4b1200e738a4/tc03-all-down/capture-lb-eth5.pcap
```

*(Các tệp `.pcap` nhị phân được giữ cục bộ tại `artifacts/` trên máy lab và không commit lên Git; mọi bằng chứng JSON đã trích xuất nằm trong `final-report-evidence/v2/`.)*

---

## 5. Bảng chuẩn đối chiếu bằng chứng trong kho (`final-report-evidence/v2/`)

| Kịch bản | Trạng thái học thuật (trạng thái runner) | Tệp bằng chứng trong kho | `SHA-256` (12 ký tự đầu) |
| :---: | :---: | :--- | :---: |
| **`TC01`** | `FAIL` (`NOT_ALL_STAGES_PASS`, `0/10` nấc) | `final-report-evidence/v2/tc01-4d526ef9-result.json` | `4fa4811624f4` |
| **`TC01b` (BMv2 gốc)** | `PARTIAL` (`PASS` `200`/`400 RPS`) | `final-report-evidence/v2/tc1b-default-551b6e7f-result.json` | `6e0bca96dddf` |
| **`TC01b` (`bmv2-opt`)** | `PARTIAL` (`PASS 200→2.000 RPS`, đỉnh `2.942,67`) | `final-report-evidence/v2/tc1b-opt-5e5051ce-result.json` | `456a1f99f78a` |
| **`TC02`** | `PASS` | `final-report-evidence/v2/tc02-a0ec2d6c-result.json` | `493179229a9e` |
| **`TC03`** | `PASS` | `final-report-evidence/v2/tc03-05f945ce-result.json` | `d565539cf94d` |
| **`TC04`** | `PASS` | `final-report-evidence/v2/tc04-9693ed06-result.json` | `79f79b219e9e` |

---

## 6. Xử lý nhanh các lỗi thường gặp

1. **Thiếu/hết hạn biên nhận preflight (`preflight not found` / `already consumed`):** Chạy lại đủ cặp `--preflight-only && --operator-approved-runtime`.
2. **Thiếu file biên dịch `build/load_balancer.*`, `build/case2-recovery.*` hoặc `build/tc1b-fast-*`:** Chạy lại 3 script biên dịch ở Mục 2.2 (`compile_p4.sh`, `compile-case2-recovery.sh`, `compile-tc1b.sh`).
3. **`TC01b` chỉ đạt `~400 RPS`:** Quên truyền `OPT_PATH="/opt/p4-lab/toolchains/bmv2-opt/bin:$PATH"` và `OPT_LD="/opt/p4-lab/toolchains/bmv2-opt/lib:$LD_LIBRARY_PATH"` vào `sudo env`, khiến runner gọi bản `simple_switch_grpc` mặc định `86 MB`.
4. **Đụng cổng `:50051`/`:9090` hoặc sót giao diện `lb-eth*` sau khi ngắt đột ngột:**
   ```bash
   sudo pkill -f 'simple_switch_grpc.*load_balancer|simple_switch_grpc.*case2-recovery|tc1b-fast-' || true
   sudo mn -c
   ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
   ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
   ```
5. **Chạy web dashboard trực quan hóa:**
   ```bash
   cd /home/cuong/CNMKLT-project
   python3 demo/server.py --host 127.0.0.1 --port 8090
   ```
