# HƯỚNG DẪN CHẠY THỰC NGHIỆM VÀ ĐỌC KẾT QUẢ LAB P4/SDN LOAD BALANCER

Tài liệu này hướng dẫn quy trình chạy thật toàn bộ 5 kịch bản thực nghiệm (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`) trên lab cô lập `Mininet/BMv2` tại máy chủ `ubuntu-dell` (`192.168.1.12`), đồng thời hướng dẫn cách đọc, đối chiếu và kiểm chứng số liệu từ các tệp `result.json` và `PCAP`.

---

## 1. Tổng quan 5 kịch bản và quy tắc an toàn bắt buộc

### 1.1. Bản đồ thư mục và kịch bản

| Kịch bản | Thư mục checkout trên `ubuntu-dell` | Script thực thi | Pipeline P4 (`load_balancer` / riêng) | Mục tiêu kiểm chứng |
| :--- | :--- | :--- | :--- | :--- |
| **TC01** | `/home/cuong/CNMKLT-project` | `tools/run_g2_runtime_acceptance.py --exercise-rps-ladder` | `build/load_balancer.json` (4 bảng, `205` mục) | Tải bậc thang `1.000 → 10.000 RPS` bằng harness Python + BMv2 mặc định (`86 MB`) |
| **TC01b** | `/home/cuong/CNMKLT-case1b-bottleneck` | `tools/run_tc1b_runtime_acceptance.py` (kèm `bmv2-opt`) | **Cùng bit-for-bit** `build/load_balancer.json` (`sha256 559cf063...`) | Cô lập nút cổ chai TC01 bằng harness C `epoll` + `bmv2-opt` (`3,8 MB`), dải `200 → 10.000 RPS` |
| **TC02** | `/home/cuong/CNMKLT-case2-recovery` | `tools/run_g2_runtime_acceptance.py --protect-failback` | `build/case2-recovery.json` (5 bảng có `flow_pin`) | Hạ `s2` (`64/128` bucket), rồi phục hồi `s2` không làm đứt 2 kết nối TCP mẫu trên `s1`/`s3` |
| **TC03** | `/home/cuong/CNMKLT-project` | `tools/run_g2_runtime_acceptance.py --exercise-tc03` | `build/load_balancer.json` (4 bảng) | Hạ toàn bộ `s1`, `s2`, `s3` (fail-closed), xác nhận `192/192` luật `drop` và PCAP 4 cổng |
| **TC04** | `/home/cuong/CNMKLT-case4-scaleout` | `tools/run_tc04_runtime_acceptance.py` | `build/load_balancer.json` (4 bảng, topology 8 cổng) | Mở rộng ngang thêm `s4` (cổng 8), đổi `48`/giữ `144` bucket (`48×4`) và xác minh NAT 2 chiều |

### 1.2. Quy tắc an toàn bắt buộc

1. **Chỉ phát lưu lượng vào VIP `10.0.0.100:80`** từ các namespace client Mininet (`c1`, `c2`, `c3`). Tuyệt đối **không** phát tải vào dashboard `192.168.1.12:8090` hay bất kỳ cổng dịch vụ ngoài lab nào.
2. **Không dừng các dịch vụ nền ngoài lab** trên `ubuntu-dell`: `cnmklt-demo.service` (`:8090`), `cnmklt-backend-data.service` (`:8081`), `cnmklt-health-endpoint.service` (`:8082`), `9router.service` (`:20128`), `ai-quota-hub.service` (`:8790`), `service-hub.service` (`:8888`).
3. **Không bỏ qua pha preflight (`--preflight-only`):** Mỗi lần chạy runtime bắt buộc phải có một tệp preflight mới tương ứng đúng bộ cờ; sau khi chạy xong, runner sẽ tự chuyển preflight đó vào thư mục `*-preflight-consumed` để tránh dùng lại chứng thực cũ.
4. **Chạy tuần tự từng testcase và xác minh cleanup sau mỗi case:** Chỉ chuyển sang testcase tiếp theo khi không còn tiến trình `simple_switch_grpc`, `mininet`, `tcpdump`, `tc1b-fast-*` và không còn giao diện ảo `lb-eth*`, `s*-eth*`, `h*-eth*`.

---

## 2. Chuẩn bị phiên SSH và giải thích cấu trúc câu lệnh chung

### 2.1. Bước khởi đầu phiên làm việc

Mở terminal SSH vào máy lab Ubuntu, nạp biến môi trường toolchain P4 và kiểm tra trạng thái lab sạch trước khi bắt đầu:

```bash
ssh ubuntu-dell
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh

echo "=== KIỂM TRA LAB SẠCH TRƯỚC KHI CHẠY ==="
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
ss -tlnp | grep -E ':50051|:9090' || echo "OK_LAB_PORTS_CLEAN"
```

Kỳ vọng cả 3 dòng đều in `OK_PROCS_CLEAN`, `OK_LINKS_CLEAN`, `OK_LAB_PORTS_CLEAN`.

### 2.2. Ý nghĩa các thành phần trong mỗi khối lệnh chạy

| Thành phần lệnh | Ý nghĩa kỹ thuật |
| :--- | :--- |
| `source .../env.sh` | Nạp đúng `PATH`, `LD_LIBRARY_PATH` và biến `$PYTHON` trỏ tới môi trường Python có sẵn `p4runtime`/gRPC và `mininet`. |
| `sudo -v` | Xác thực mật khẩu `sudo` một lần ở đầu khối để lệnh `preflight && runtime` chạy liền mạch không bị ngắt giữa chừng. |
| `sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH"` | `sudo` mặc định reset biến môi trường (`secure_path`); bọc `env ...` để tiến trình root vẫn tìm đúng `simple_switch_grpc`, `p4c` và thư viện `.so` của toolchain. |
| `"$PYTHON" -I` | Chạy Python ở chế độ **isolated mode** (`-I`), bỏ qua `PYTHONPATH` và thư mục site của user để tránh lẫn thư viện bên ngoài. |
| `--preflight-only` | **Pha 1 (chỉ đọc/kiểm tra an toàn):** Kiểm tra hợp đồng P4Info, SHA-256 pipeline, cổng gRPC/Thrift rảnh, OVS baseline, không có tiến trình lab đụng độ, rồi xuất tệp `*-preflight.json`. |
| `&&` | Chỉ chạy pha 2 nếu pha 1 kết thúc với mã thoát `0` (`preflight status: PASS`). |
| `--operator-approved-runtime` | **Pha 2 (chạy thật Mininet/BMv2):** Nạp preflight vừa tạo, dựng topology Mininet, chạy switch BMv2 thật, phát lưu lượng vào VIP `10.0.0.100:80`, thu PCAP/telemetry, dọn sạch lab và xuất `result.json`. |

---

## 3. Lệnh chạy từng Testcase (`TC01` → `TC04` và `TC01b`)

> **Lưu ý:** Chạy lần lượt từng khối lệnh trong cùng một phiên SSH đã chạy `source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh`.

### 3.1. TC01 — Tải bậc thang `1.000 → 10.000 RPS` (baseline Python + BMv2 mặc định)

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

- **Điểm cần chú ý:** Cờ `--exercise-rps-ladder` bắt buộc phải truyền giống nhau ở **cả hai lệnh** (preflight và runtime). Trên CPU 2 lõi với BMv2 mặc định, kết quả màn hình dự kiến là `G2 preflight status: PASS` và `G2 runtime status: NOT_ALL_STAGES_PASS` (cả 10 nấc `NOT_REACHED`).

---

### 3.2. TC01b — Cô lập nút cổ chai bằng C `epoll` + `bmv2-opt` (`200 → 10.000 RPS`)

```bash
cd /home/cuong/CNMKLT-case1b-bottleneck
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh
OPT_PATH="/opt/p4-lab/toolchains/bmv2-opt/bin:$PATH"
OPT_LD="/opt/p4-lab/toolchains/bmv2-opt/lib:$LD_LIBRARY_PATH"
sudo -v

sudo env PATH="$OPT_PATH" LD_LIBRARY_PATH="$OPT_LD" "$PYTHON" -I \
  tools/run_tc1b_runtime_acceptance.py \
  --preflight artifacts/tc1b-opt-preflight.json \
  --artifact-dir artifacts/tc1b-opt-runtime \
  --preflight-only && \
sudo env PATH="$OPT_PATH" LD_LIBRARY_PATH="$OPT_LD" "$PYTHON" -I \
  tools/run_tc1b_runtime_acceptance.py \
  --preflight artifacts/tc1b-opt-preflight.json \
  --artifact-dir artifacts/tc1b-opt-runtime \
  --operator-approved-runtime

echo "=== CHECK CLEANUP SAU TC01b ==="
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

- **Điểm cần chú ý:**
  - `OPT_PATH` đặt `/opt/p4-lab/toolchains/bmv2-opt/bin` đứng **trước** `$PATH` để runner gọi đúng bản `simple_switch_grpc` tối ưu (`3,8 MB`, `-O3 -march=native --disable-logging-macros --disable-elogger`) mà không đụng vào bản gốc `86 MB`.
  - Tệp `build/load_balancer.json` giữ nguyên 100% SHA-256 (`559cf063...`) giống hệt `TC01`.
  - Kết quả dự kiến: `TC1b preflight status: PASS` và `TC1b runtime status: PARTIAL_PASS_SATURATION_PROVEN` (`PASS` 8 nấc `200 → 2.000 RPS`, `FAIL` ở `3.000 RPS` với đỉnh `2.942,67 RPS`, `NOT_REACHED` ở `4.000 → 10.000 RPS`).

---

### 3.3. TC02 — Hạ `s2` và phục hồi `s2` có bảo vệ 2 kết nối TCP mẫu trên `s1`/`s3`

```bash
cd /home/cuong/CNMKLT-case2-recovery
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

- **Điểm cần chú ý:** Dùng đúng checkout `/home/cuong/CNMKLT-case2-recovery`, bộ 3 tệp pipeline riêng `build/case2-recovery.*` (có bảng thứ 5 `MyIngress.flow_pin`) và cờ `--protect-failback`. Kết quả dự kiến: `G2 runtime status: PASS`.

---

### 3.4. TC03 — Hạ cả 3 backend (Fail-Closed + PCAP 4 cổng)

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

- **Điểm cần chú ý:** Dùng đúng `--exercise-tc03` ở cả preflight và runtime (tuyệt đối **không** dùng cờ cũ `--exercise-all-down`). Kết quả dự kiến: `G2 runtime status: PASS`.

---

### 3.5. TC04 — Mở rộng ngang thêm `s4` qua cổng 8 nối sẵn

```bash
cd /home/cuong/CNMKLT-case4-scaleout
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

- **Điểm cần chú ý:** Runner tự dựng topology 8 cổng có sẵn `s4` (`10.0.0.14:8080`, cổng `8`), nạp `208` luật tiên quyết, kiểm tra health `3/3` + drain kết nối cũ rồi mới chuyển đúng `48` bucket sang `s4`. Kết quả dự kiến: `TC04 runtime status: PASS`.

---

## 4. Hướng dẫn đọc và thẩm định kết quả (`result.json` và `PCAP`)

Sau mỗi lần chạy, runner in ra đường dẫn tệp `result.json` cùng `artifact_sha256`. Để thẩm định đúng chuẩn kỹ thuật, **luôn kiểm tra 6 trường gốc trước**, sau đó mới đọc chi tiết theo từng case.

### 4.1. Checklist 6 trường gốc bắt buộc trong mọi `result.json`

| Đường dẫn JSON | Giá trị hợp lệ | Ý nghĩa kiểm chứng |
| :--- | :--- | :--- |
| `status` | `PASS` (hoặc `NOT_ALL_STAGES_PASS` ở TC01 / `PARTIAL_PASS_SATURATION_PROVEN` ở TC01b) | Kết luận tổng của runner |
| `pipeline.bmv2_json_sha256` | `559cf063...` (TC01, TC01b, TC03, TC04) hoặc hash `case2-recovery.json` (TC02) | Xác nhận chạy đúng pipeline P4 đã biên dịch |
| `switch.command[0]` | `.../p4-2025-jun-01/.../simple_switch_grpc` hoặc `.../bmv2-opt/bin/simple_switch_grpc` (TC01b) | Xác nhận đúng binary BMv2 đã chạy |
| `initial_bucket_snapshot` | `entries: 205`, `allocation_by_dip: {10.0.0.11: 64, 10.0.0.12: 64, 10.0.0.13: 64}` | Bảng nền trước khi chạy cân bằng tuyệt đối `64/64/64` |
| `protected_ovs_comparison.status` | `"PASS"` (`before_digest == after_digest`) | Chứng minh không làm thay đổi cấu hình OVS/mạng ngoài lab |
| `cleanup` | Mọi danh sách (`cleanup_errors`, `lingering_*`) đều rỗng `[]` | Xác nhận lab được dọn sạch hoàn toàn sau khi kết thúc |

Lệnh kiểm tra nhanh 6 trường gốc cho bất kỳ `result.json` nào:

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
' /đường/dẫn/tới/result.json
```

---

### 4.2. Cách đọc chi tiết từng Testcase

#### A. Đọc kết quả `TC01` (`cases.TC01.stages[]`)

Chạy lệnh tóm tắt toàn bộ 10 nấc từ `result.json`:

```bash
python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
for s in d["cases"]["TC01"]["stages"]:
    print(f"target={s[\"target_rps\"]:5d} | att={s[\"attempted_rps\"]:7.2f} | sent={s[\"http_sent_rps\"]:7.2f} | ok={s[\"successful_per_stage_second\"]:7.2f} | p95={s[\"p95_ms\"]:7.2f} | p99={s[\"p99_ms\"]:7.2f} | dev={s[\"max_share_deviation_pp\"]:4.2f}pp | fails={s[\"failure_counts\"]} | {s[\"status\"]}")
' /home/cuong/CNMKLT-project/artifacts/tc01-runtime/4d526ef93efd4757b3a1a0d6b3853876/result.json
```

**Cách hiểu đúng các chỉ số:**
- `target_rps`: **Tải mục tiêu**, KHÔNG phải số đo thực tế.
- `attempted_rps` (`attempted / 3s`): Tốc độ thực sự mở được kết nối TCP vào switch. Nếu `< 98%` `target_rps`, nấc bị đánh **`NOT_REACHED`** (bộ phát chưa đưa đủ tải tới switch).
- `http_sent_rps`: Tốc độ đã hoàn tất bắt tay TCP và gửi xong request HTTP.
- `successful_per_stage_second` (`successful / 3s`): Tốc độ nhận được phản hồi `HTTP 200` hợp lệ (tính đúng theo cửa sổ 3 giây).
- `failure_counts.generator_miss`: Số request không kịp mở kết nối do hết slot `WORKER_LIMIT` hoặc bị trễ lịch phát.
- `failure_counts.timeout`: Số kết nối mở ra nhưng không nhận xong phản hồi trong `1.500 ms`.
- `max_share_deviation_pp`: Độ lệch lớn nhất (tính theo điểm phần trăm — `pp`) giữa tỷ trọng thực tế của `s1/s2/s3` so với mức lý tưởng `33,33%`. Ngưỡng đạt: `≤ 10,0 pp`.
- **Tiêu chí `PASS` của một nấc:** Đạt đồng thời 3 điều kiện: `attempted ≥ 98% planned`, `successful / attempted ≥ 99,9%`, và `max_share_deviation_pp ≤ 10 pp`.

---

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
    print(f"target={s[\"target_rps\"]:5d} | att={s[\"attempted_rps\"]:7.2f} | ok={s[\"successful_per_stage_second\"]:7.2f} | p50={s[\"p50_ms\"]:6.2f} p99={s[\"p99_ms\"]:7.2f} | dev={s[\"max_share_deviation_pp\"]:4.2f}pp | bmv2={t[\"bmv2_cpu_pct\"]:5.1f}% be={t[\"backends_cpu_pct\"]:4.1f}% | LD={ld} SYNret={sr:4d} | {s[\"status\"]}")
' /home/cuong/CNMKLT-case1b-bottleneck/artifacts/tc1b-opt-runtime/5e5051ce1e194e54a93d87b5c2db22d5/result.json
```

**Cách đọc chứng cứ cô lập nút cổ chai:**
1. **Chứng minh thuật toán P4 không lỗi & cân bằng đều:** `pipeline.bmv2_json_sha256` khớp tuyệt đối `559cf063...` của `TC01`, `post_traffic_readback_entries == 205`, và `max_share_deviation_pp` ở dải `1.000–10.000 RPS` chỉ `0,30–1,62 pp`.
2. **Chứng minh backend không bị nghẽn:** `telemetry.backends_cpu_pct ≤ 11,8%` và `backend_netstat_delta.ListenDrops == 0`, `ListenOverflows == 0` ở toàn bộ 16 nấc.
3. **Chứng minh điểm bão hòa thực sự là CPU của BMv2 userspace:**
   - Từ `200 → 2.000 RPS`: `bmv2_cpu_pct` tăng tuyến tính `14,1% → 116,0%`, `p99 < 1 ms` (`0,55–0,95 ms`), `SYNret = 0`, `0` lỗi → **8 nấc liên tiếp `PASS`**.
   - Tại `3.000 RPS`: `bmv2_cpu_pct = 133,4%`, đạt đỉnh `2.942,67` HTTP 200/s nhưng xuất hiện `172` timeout và `587` client `TCPSynRetrans` → **`FAIL`** (đã phát đủ 100% tải nhưng tỷ lệ 200 chỉ `98,09% < 99,9%`).
   - Từ `4.000 → 10.000 RPS`: `bmv2_cpu_pct` chạm trần `147,4–157,7%` (CPU 2 lõi vật lý), `TCPSynRetrans` vọt từ `2.031 → 5.938` → **`NOT_REACHED`**.

---

#### C. Đọc kết quả `TC02` (`cases.G2-01`, `G2-02`, `G2-03`)

```bash
python3 -c '
import json, sys
d = json.load(open(sys.argv[1]))
g2 = d["cases"]["G2-02"]
g3 = d["cases"]["G2-03"]
print("=== PHA s2 DOWN (G2-02) ===")
print("status      :", g2["status"])
print("bucket_diff :", g2["bucket_diff"])
print("flows       :", g2["flows"])
print("timestamps  :", g2["timestamps"])
print("pcap_counts :", {k: v.get("packet_count") for k, v in g2["captures"].items()})
print("\n=== PHA s2 PHỤC HỒI (G2-03) ===")
print("status      :", g3["status"])
print("reint_diff  :", g3["reintegration_diff"])
print("flows_new   :", g3["flows"])
print("protection  :", json.dumps(g3["protection"], indent=2))
' /home/cuong/CNMKLT-case2-recovery/artifacts/tc02-runtime/a0ec2d6c17c14c6284ff436bef7eff7d/result.json
```

**Tiêu chí cần đối chiếu tách riêng 2 pha:**
- **Pha `s2` DOWN (`G2-02`):**
  - `bucket_diff`: đúng **`64` bucket đổi**, **`128` bucket giữ nguyên** (phân bổ thành `96/0/96`).
  - `flows`: `48/48` HTTP 200 chỉ vào `s1` và `s3` (`s2 = 0`).
  - `captures.s2` (`lb-eth6`): **`0` gói tin** đi về `s2`.
- **Pha `s2` phục hồi (`G2-03`):**
  - `protection`: hai kết nối TCP mẫu ghim trên `s1` và `s3` (`c1:34001 → s1`, `c1:34006 → s3`) phải hoàn tất cả 3 request `before` / `crossing` (gửi dở qua lúc đổi bảng) / `after` trên **cùng socket**, đúng backend, `reconnect_count == 0`, và độ tăng `TCP_INFO` retransmission phía client `== 0`.
  - `flows`: `48/48` luồng mới không ghim có luồng quay lại được `s2` (`s2 > 0`, thực đo `13/48`).
  - **Giới hạn diễn giải:** Chỉ kết luận 2 kết nối mẫu đã đăng ký trong `flow_pin` sống sót không tăng retrans phía client; không suy rộng thành mọi kết nối tùy ý đều sống sót.

---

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
' /home/cuong/CNMKLT-project/artifacts/tc03-runtime/05f945cef0b24690a0cc4b1200e738a4/result.json
```

**Tiêu chí bắt buộc:**
- `explicit_drop_actions == 192` (đọc lại từ P4Runtime đủ `192/192` luật `drop_default`).
- `matching_client_ingress_packets == 3` (PCAP `lb-eth1` bắt được đủ 3 gói TCP SYN gửi tới VIP từ 3 cổng nguồn).
- `matching_backend_egress_packets`: **`s1 = 0`, `s2 = 0`, `s3 = 0`** (3 tệp PCAP `lb-eth5/6/7` đều rỗng `24 bytes` — chỉ có header PCAP).
- `vip_attempts`: `0` phản hồi `HTTP 200`, cả `3/3` lần gọi `curl` hết hạn (`exit 28`). Trong `TC03`, **timeout kèm bằng chứng ingress=3 & egress=0/0/0 chính là `PASS`**.

---

#### E. Đọc kết quả `TC04` (`cases.TC04` + PCAP 2 chiều)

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
' /home/cuong/CNMKLT-case4-scaleout/artifacts/tc04-runtime/9693ed06283b49ecbad8f81ebc2f2213/result.json
```

**Tiêu chí bắt buộc:**
- `prerequisites_readback_entries == 208` (đã nạp luật cho `s4` trước khi đổi bucket).
- `s4_health_codes == [200, 200, 200]` và `s4_data` trả `HTTP 200` từ `s4`.
- `drained_sockets_before_switch == 0` (kết nối cũ đã đóng hết trước cutover).
- `changed_buckets == 48` (`16` từ mỗi `s1/s2/s3`), `unchanged_buckets == 144`, phân bổ cuối `48/48/48/48` (`final_readback_entries == 208`).
- `fresh_vip_flows_by_backend`: cả 4 máy chủ đều phục vụ luồng mới qua VIP cũ (`s4 > 0`, thực đo `12/48`).
- `same_flow_nat_proof`: đạt `4/4` bằng chứng NAT hai chiều trên cùng 5-tuple qua PCAP `lb-eth1` (client) và `lb-eth8` (`s4`).

---

### 4.3. Tự soi gói tin PCAP bằng `tcpdump`

Có thể tự kiểm chứng trực tiếp các tệp `.pcap` trong thư mục artifact của `TC02`, `TC03`, `TC04`:

```bash
# Ví dụ soi PCAP ingress của TC03 (phải thấy 3 gói SYN tới 10.0.0.100.80, checksum correct)
tcpdump -nn -vv -e -r /home/cuong/CNMKLT-project/artifacts/tc03-runtime/05f945cef0b24690a0cc4b1200e738a4/tc03-all-down/capture-lb-eth1.pcap

# Ví dụ soi PCAP egress s1/s2/s3 của TC03 (phải in 0 packets)
tcpdump -nn -r /home/cuong/CNMKLT-project/artifacts/tc03-runtime/05f945cef0b24690a0cc4b1200e738a4/tc03-all-down/capture-lb-eth5.pcap

# Ví dụ soi NAT 2 chiều cho s4 ở TC04 (thấy DNAT → 10.0.0.14.8080, dmac 02:00:00:00:00:14)
tcpdump -nn -e -r /home/cuong/CNMKLT-case4-scaleout/artifacts/tc04-runtime/9693ed06283b49ecbad8f81ebc2f2213/tc04-scaleout/capture-lb-eth8.pcap | head -n 10
```

---

## 5. Giải thích ý nghĩa các nhãn kết luận và bảng chuẩn đối chiếu

### 5.1. Ý nghĩa 5 trạng thái kết luận

| Trạng thái | Ý nghĩa chính xác |
| :--- | :--- |
| **`PASS`** | Đáp ứng 100% điều kiện nghiệm thu (bảng P4Runtime, lưu lượng, PCAP, OVS và cleanup). |
| **`FAIL`** | Đã phát đủ tải/kịch bản nhưng vi phạm ngưỡng nghiệm thu (ví dụ nấc `3.000 RPS` ở `TC01b`: phát đủ `100%`, nhưng chỉ `98,09%` HTTP 200 < `99,9%`). |
| **`NOT_REACHED`** | Bộ phát chưa đưa được `≥ 98%` tải mục tiêu vào TCP (trần CPU switch/harness); **tuyệt đối không đổi thành `PASS`** và không báo `target_rps` như kết quả đo được. |
| **`PARTIAL_PASS_SATURATION_PROVEN`** | Trạng thái riêng của `TC01b`: đã có nhóm nấc đạt `PASS` trọn vẹn (`200 → 2.000 RPS`), đồng thời chứng minh được bằng telemetry (`bmv2_cpu_pct`, `ListenDrops=0`) rằng các nấc cao hơn bị chặn do bão hòa CPU của BMv2 userspace. |
| **`BLOCKED`** | Phiên không thể chạy do lỗi môi trường, đụng cổng/tiến trình, thiếu preflight hoặc lỗi control-plane trước khi hoàn tất kiểm chứng. |

### 5.2. Bảng đối chiếu kết quả chuẩn đã xác minh (17/12/2026)

| Case | Trạng thái | Đường dẫn `result.json` chuẩn | `artifact_sha256` (12 ký tự đầu) |
| :---: | :---: | :--- | :--- |
| **TC01** | `NOT_REACHED` (`0/10` nấc) | `/home/cuong/CNMKLT-project/artifacts/tc01-runtime/4d526ef93efd4757b3a1a0d6b3853876/result.json` | `4fa4811624f4` |
| **TC01b** | `PARTIAL_PASS_SATURATION_PROVEN` (`PASS ≤ 2.000 RPS`, đỉnh `2.942,67`) | `/home/cuong/CNMKLT-case1b-bottleneck/artifacts/tc1b-opt-runtime/5e5051ce1e194e54a93d87b5c2db22d5/result.json` | `456a1f99f78a` |
| **TC02** | `PASS` | `/home/cuong/CNMKLT-case2-recovery/artifacts/tc02-runtime/a0ec2d6c17c14c6284ff436bef7eff7d/result.json` | `493179229a9e` |
| **TC03** | `PASS` | `/home/cuong/CNMKLT-project/artifacts/tc03-runtime/05f945cef0b24690a0cc4b1200e738a4/result.json` | `d565539cf94d` |
| **TC04** | `PASS` | `/home/cuong/CNMKLT-case4-scaleout/artifacts/tc04-runtime/9693ed06283b49ecbad8f81ebc2f2213/result.json` | `79f79b219e9e` |

---

## 6. Xử lý nhanh các lỗi thường gặp

1. **Lỗi thiếu/hết hạn preflight (`preflight not found` hoặc `already consumed`):** Luôn chạy lại cả cặp `--preflight-only && --operator-approved-runtime`; không chạy lẻ pha runtime với tệp preflight đã dùng.
2. **Lỗi `TC01b` vẫn chạy chậm ở `~400 RPS`:** Do quên gắn `OPT_PATH="/opt/p4-lab/toolchains/bmv2-opt/bin:$PATH"` và `LD_LIBRARY_PATH="/opt/p4-lab/toolchains/bmv2-opt/lib:$LD_LIBRARY_PATH"` vào lệnh `sudo env`, khiến runner gọi nhầm bản `simple_switch_grpc` gốc `86 MB`. Kiểm tra nhanh bằng trường `switch.command[0]` trong `result.json`.
3. **Lỗi đụng cổng `:50051` / `:9090` hoặc còn sót interface `lb-eth*` sau một lần bấm `Ctrl+C`:** Dọn chỉ các tài nguyên của lab (không chạm OVS/dịch vụ ngoài lab) rồi kiểm tra lại:
   ```bash
   sudo pkill -f 'simple_switch_grpc.*load_balancer|simple_switch_grpc.*case2-recovery|tc1b-fast-' || true
   sudo mn -c
   ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
   ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
   ```
4. **Lỗi `$PYTHON` rỗng (`command not found`):** Chưa chạy `source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh` trong phiên shell hiện tại.
