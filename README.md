# P4/SDN L4 Load Balancer

Bộ cân bằng tải TCP lớp 4 (Layer-4 Load Balancer) xây dựng trên nền tảng `P4_16`, `BMv2` (`simple_switch_grpc`), `P4Runtime` và `Mininet`. Hệ thống thực hiện phân tải `CRC16-ARC mod 192`, DNAT/Reverse SNAT với cập nhật checksum TCP tăng dần theo RFC 1624, chặn truy cập vượt mặt backend `:8080`, chịu lỗi chọn lọc, bảo vệ phiên TCP mẫu khi khôi phục (`flow_pin`), đóng an toàn (`fail-closed`) và mở rộng ngang thêm máy chủ `s4`.

## Kiến trúc và hợp đồng dữ liệu

- **VIP:** `10.0.0.100:80` (`MAC 02:00:00:00:00:64`); **Backend data:** `10.0.0.11–14:8080`; **Health check:** `GET /health` cổng `80` từ `probe` (`10.0.0.50`).
- **Pipeline tiêu chuẩn 4 bảng (`p4src/load_balancer.p4`):** `backend_ips`, `ipv4_forward_tbl`, `reverse_nat`, `bucket_to_server` (`205` mục cho 3 backend, `208` mục cho 4 backend). Dùng cho `TC01`, `TC01b`, `TC03`, `TC04`.
- **Pipeline bảo vệ khôi phục 5 bảng (`p4src/load_balancer_case2.p4`):** bổ sung bảng khớp chính xác 5-tuple TCP `MyIngress.flow_pin` (chế độ `recovery_pins=True` trong `controller/p4info.py` và `controller/recovery_pin.py`). Dùng cho `TC02`.
- **Lưu ý mạng lab:** topology yêu cầu cấu hình ARP tĩnh; gói ARP đi vào switch bị loại bỏ có chủ ý vì pipeline chỉ xử lý IPv4.

## Cấu trúc thư mục chính

- `p4src/` — Mã nguồn `P4_16` (`load_balancer.p4` 4 bảng và `load_balancer_case2.p4` 5 bảng có `flow_pin`).
- `controller/` — Bộ điều khiển `P4Runtime` (giám sát sức khỏe, lập kế hoạch 192 bucket, `recovery_pin.py`, đồng bộ `reconciler.py` kèm exact readback).
- `services/` — Dịch vụ HTTP mẫu (`backend_data` `:8080`, `health_endpoint` `:80`).
- `topology/` — Cấu hình Mininet (7 cổng chuẩn; 8 cổng cho `TC04`), thiết lập ARP tĩnh và khởi chạy `simple_switch_grpc`.
- `tools/` — Script kiểm tra tĩnh/môi trường, bootstrap toolchain, biên dịch (`compile_p4.sh`, `compile-case2-recovery.sh`, `compile-tc1b.sh`), bộ đo C `epoll` (`tools/tc1b/`) và các runner thực nghiệm `TC01`–`TC04`.
- `tests/` — Kiểm thử đơn vị (`tests/unit/`, 168 test) và kiểm thử hợp đồng `P4Info` (`tests/contract/`, 1 test).
- `demo/` — Giao diện web trực quan hóa topology, bảng 192 bucket và kết quả thực nghiệm (`demo/server.py`).
- `docs/` — Báo cáo đầy đủ ([Bao_cao_du_an_P4_SDN_Load_Balancer.md](docs/Bao_cao_du_an_P4_SDN_Load_Balancer.md)), hướng dẫn đọc kết quả/PCAP ([Huong_dan_chay_va_doc_ket_qua_P4_SDN.md](docs/Huong_dan_chay_va_doc_ket_qua_P4_SDN.md)) và đặc tả kỹ thuật.
- `final-report-evidence/v2/` — 6 tệp `result.json` thực nghiệm đã xác minh kèm `manifest.sha256` ([README](final-report-evidence/v2/README.md)).
- *Hồ sơ lưu trữ giai đoạn đầu (chỉ để đối chiếu lịch sử):* `final-report-evidence/*.md` (khóa hash bởi `final-report-evidence/manifest.sha256`), `report-evidence/`, `docs/g*.md`, `docs/ubuntu-p4-vm-runbook.md`, `Ke_hoach_14_ngay_P4_SDN_updated.md`.

---

## 1. Khởi tạo môi trường

Dự án sử dụng **hai môi trường Python tách biệt** để không trộn gói hệ thống và công cụ dev:

| Môi trường | Đường dẫn | Có sẵn | Dùng cho |
| :--- | :--- | :--- | :--- |
| **Toolchain venv** (`$PYTHON`) | `/opt/p4-lab/toolchains/p4-2025-jun-01/venv/bin/python` | `p4.v1.p4runtime_pb2`, `mininet`, `grpc`, `protobuf`, `scapy`, `PyYAML`, `requests` | Biên dịch/kiểm tra `P4Info`, `tests/contract/`, `controller/cli.py`, chạy runtime `TC01`–`TC04` |
| **Project venv** (`.venv`) | `./.venv/bin/python` | `pytest`, `ruff`, `mininet`, `grpc`, `scapy`, `PyYAML`, `requests` *(không có `p4` bindings)* | Chạy bộ test đơn vị `tests/unit/` và lint `ruff` |

### 1.1. Tải mã nguồn và tạo `.venv` cho kiểm thử

```bash
git clone https://github.com/CuongUIT-ATTT/CNMKLT-project.git
cd CNMKLT-project

python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
```

### 1.2. Cài đặt hoặc nạp toolchain P4/BMv2/Mininet

- **Trên máy đã cài sẵn toolchain** (ví dụ máy lab `ubuntu-dell`): chỉ cần nạp biến môi trường cho phiên shell hiện tại:

```bash
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh
```

- **Trên máy Ubuntu mới chưa có `/opt/p4-lab`:** xem mô phỏng gói APT ở chế độ chỉ đọc trước, rồi mới chạy cài đặt thật (tham số pin nằm ở `config/p4-toolchain.lock.yaml` và `requirements-p4-toolchain.txt`):

```bash
# Bước chỉ đọc (mô phỏng APT, không thay đổi hệ thống)
bash tools/bootstrap_ubuntu_p4_toolchain.sh --apt-simulate

# Chỉ chạy khi đã rà soát output mô phỏng ở trên
sudo bash tools/bootstrap_ubuntu_p4_toolchain.sh --bootstrap --approve-install
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh
```

> **Lưu ý về `bmv2-opt` cho `TC01b`:** trên máy lab `ubuntu-dell`, bản `simple_switch_grpc` tối ưu (`3,8 MB`, `-O3 -march=native -DNDEBUG --disable-logging-macros --disable-elogger`) được đặt riêng tại `/opt/p4-lab/toolchains/bmv2-opt/bin/simple_switch_grpc` để tách biệt với bản gốc `86 MB`. Hiện kho chưa kèm script build tự động cho `bmv2-opt`; trên máy chưa có `bmv2-opt`, vẫn chạy được `TC01b` ở chế độ đối chứng với BMv2 gốc.

### 1.3. Biên dịch toàn bộ artifact (bắt buộc trước khi chạy test)

Chạy trong cùng shell đã `source .../env.sh` (không cần `sudo`). Thư mục `build/` nằm trong `.gitignore` nên phải biên dịch sau khi clone:

```bash
# 1. Pipeline 4 bảng chuẩn (TC01, TC01b, TC03, TC04)
P4C=p4c-bm2-ss sh tools/compile_p4.sh

# 2. Pipeline 5 bảng có flow_pin (TC02)
P4C=p4c-bm2-ss PYTHON="$PYTHON" bash tools/compile-case2-recovery.sh

# 3. Hai binary C epoll cho bộ đo tải TC01b (cần gcc)
bash tools/compile-tc1b.sh
```

Kết quả mong đợi trong `build/`:
- `load_balancer.json`, `load_balancer.p4info.txt`, `pipeline-manifest.json`
- `case2-recovery.json`, `case2-recovery.p4info.txt`, `case2-recovery.manifest.json`
- `tc1b-fast-backend`, `tc1b-fast-client`

---

## 2. Kiểm tra trạng thái

### 2.1. Kiểm tra kho Git, artifact và mã băm toàn vẹn

```bash
cd CNMKLT-project
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh

git status -sb
git log -n 3 --oneline --decorate

ls -lh build/load_balancer.json build/load_balancer.p4info.txt \
       build/case2-recovery.json build/case2-recovery.p4info.txt \
       build/tc1b-fast-backend build/tc1b-fast-client
sha256sum build/load_balancer.json build/load_balancer.p4info.txt \
          build/case2-recovery.json build/case2-recovery.p4info.txt

# Xác thực toàn vẹn gói bằng chứng đã lưu trong kho
(cd final-report-evidence/v2 && sha256sum -c manifest.sha256)
(cd final-report-evidence && sha256sum -c manifest.sha256)
```

Mã băm tham chiếu của artifact biên dịch trên `main`:
- `build/load_balancer.json`: `559cf0631a5c1ee558ba0fc70d51e7774d43f81682b243c2c7066dcb51bf05e3`
- `build/load_balancer.p4info.txt`: `d40505bcb17dba2d7c2a8d7fd3c082872ba53423c0bc252319c742827ff73b17`
- `build/case2-recovery.p4info.txt`: `324547e9880886da5d65cebce23ddae78a3eb1d58a9093ba8bb4e08420c37a1c`
- `build/case2-recovery.json`: `d41ba5290135e04b128031ac3cbe591c24f202121ccb3516bc8c0f007dd79c52` *(bản chạy `TC02` `a0ec2d6c` có `972241cb...` do tên tệp nguồn trước khi đổi sang `load_balancer_case2.p4`; `P4Info` giống hệt từng bit)*

### 2.2. Kiểm tra cấu hình, hợp đồng P4 và môi trường

```bash
"$PYTHON" -I tools/validate_config.py
"$PYTHON" -I tools/check_p4_source.py
"$PYTHON" -I tools/check_p4info_contract.py build/load_balancer.p4info.txt
"$PYTHON" -I controller/cli.py validate
"$PYTHON" -I tools/check_environment.py --output artifacts/environment.json --pipeline-json build/load_balancer.json
"$PYTHON" -I tools/verify_p4_toolchain.py --root /opt/p4-lab --output artifacts/toolchain-verification.json
```

*(Lưu ý: `check_environment.py` chỉ cho phép ghi `--output` bên trong thư mục dự án, ví dụ `artifacts/`.)*

### 2.3. Kiểm tra lab sạch và dịch vụ nền trước/sau khi chạy thực nghiệm

```bash
# Không được còn tiến trình / giao diện lab hoặc cổng gRPC/Thrift bị chiếm
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
ss -tlnp | grep -E ':50051|:9090' || echo "OK_LAB_PORTS_CLEAN"

# Kiểm tra các dịch vụ mẫu / dashboard ngoài lab (nếu có dùng systemd --user trên ubuntu-dell)
systemctl --user is-active cnmklt-demo.service cnmklt-backend-data.service cnmklt-health-endpoint.service || true
ss -tlnp | grep -E ':8081|:8082|:8090' || echo "NO_DEMO_PORTS_LISTENING"
```

### 2.4. Chạy bộ kiểm thử ngoại tuyến (không cần `sudo`, không dựng Mininet)

Phải hoàn tất Mục 1.3 trước để `test_tc1b.py` và `test_tc04_standalone.py` có đủ tệp trong `build/`:

```bash
# 1. 168 unit test (gồm lõi, reconciler, TC01b, TC02, TC03, TC04)
.venv/bin/pytest -q tests/unit

# 2. 7 unit test của bộ phát tải TC01
python3 tools/testcases-v2/test_tc01.py -v

# 3. 6 unit test của web dashboard demo/
(cd demo && python3 -m unittest test_demo.py -v)

# 4. 1 contract test P4Info (chạy bằng $PYTHON của toolchain để có p4 bindings)
"$PYTHON" -I -m unittest discover -s tests/contract -t . -p 'test_*.py' -v

# 5. Dry-run ngoại tuyến kế hoạch bảng TC03/TC04 (không phát gói tin thật)
"$PYTHON" -I tools/acceptance_v2/cases34.py
```

Tổng kiểm thử đơn vị mong đợi: **`181 / 181 PASS`** (`168` `tests/unit` + `7` `test_tc01.py` + `6` `demo/test_demo.py`) và **`1 / 1 PASS`** cho `tests/contract`.

---

## 3. Chạy các test case thực nghiệm (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`)

### 3.1. Quy tắc an toàn bắt buộc

1. Chỉ phát lưu lượng tới VIP `10.0.0.100:80` từ các namespace client Mininet (`c1`, `c2`, `c3`); **không** phát tải vào dashboard `:8090` hay dịch vụ LAN.
2. Mọi kịch bản đều chạy qua **2 pha bắt buộc**: `--preflight-only` (chỉ đọc/kiểm tra điều kiện an toàn) rồi mới tới `--operator-approved-runtime` (dựng Mininet/BMv2, đo thật và dọn dẹp). Biên nhận preflight sẽ tự chuyển vào `*-preflight-consumed` sau khi dùng.
3. **Chạy tuần tự từng kịch bản**; chỉ chuyển sang kịch bản kế tiếp khi kiểm tra cleanup in đủ `OK_PROCS_CLEAN` và `OK_LINKS_CLEAN`.
4. Chạy trong cùng shell đã thực hiện `cd CNMKLT-project` và `source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh`.

```bash
# Hàm kiểm tra dọn sạch nhanh (chạy sau mỗi test case)
check_clean() {
  ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
  ip -o link show | grep -E 'lb-eth|s[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
}
```

### 3.2. `TC01` — Tải bậc thang `1.000 → 10.000 RPS` (Python harness + BMv2 gốc)

```bash
sudo -v
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --exercise-rps-ladder \
  --preflight artifacts/tc01-preflight.json \
  --artifact-dir artifacts/tc01-runtime \
  --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --exercise-rps-ladder \
  --preflight artifacts/tc01-preflight.json \
  --artifact-dir artifacts/tc01-runtime \
  --operator-approved-runtime
check_clean
```

- Kỳ vọng trên CPU 2 lõi (`i5-6200U`): `NOT_ALL_STAGES_PASS` (`0/10` nấc `NOT_REACHED`, đỉnh HTTP 200 `~326 RPS`, lệch tải `≤ 4,32 pp`).

### 3.3. `TC01b` — Cô lập nút cổ chai (`C epoll`, cùng `build/load_balancer.json`)

- **Chế độ A — Tối ưu `bmv2-opt` (yêu cầu `/opt/p4-lab/toolchains/bmv2-opt/bin/simple_switch_grpc`):**

```bash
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
check_clean
```

- **Chế độ B — Đối chứng với BMv2 mặc định (`86 MB`, không cần `bmv2-opt`):** thay `OPT_PATH`/`OPT_LD` bằng `"$PATH"`/`"$LD_LIBRARY_PATH"` và đổi tên `--preflight artifacts/tc1b-preflight.json --artifact-dir artifacts/tc1b-runtime`.
- Kỳ vọng trên CPU 2 lõi: `PARTIAL_PASS_SATURATION_PROVEN` — bản `bmv2-opt` đạt **`PASS` `8/16` nấc (`200 → 2.000 RPS`, đỉnh `2.942,67 RPS`, `0` `ListenDrops`)**; bản BMv2 gốc đạt `PASS` `2/14` nấc (`200`, `400 RPS`).

### 3.4. `TC02` — Hạ `s2` và phục hồi có bảo vệ 2 kết nối TCP mẫu (`flow_pin`)

```bash
sudo -v
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --protect-failback \
  --p4info build/case2-recovery.p4info.txt \
  --pipeline-json build/case2-recovery.json \
  --manifest build/case2-recovery.manifest.json \
  --preflight artifacts/tc02-preflight.json \
  --artifact-dir artifacts/tc02-runtime \
  --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --protect-failback \
  --p4info build/case2-recovery.p4info.txt \
  --pipeline-json build/case2-recovery.json \
  --manifest build/case2-recovery.manifest.json \
  --preflight artifacts/tc02-preflight.json \
  --artifact-dir artifacts/tc02-runtime \
  --operator-approved-runtime
check_clean
```

- Kỳ vọng: **`PASS`** — failover đổi `64`/giữ `128` bucket (`0` gói về `lb-eth6`); phục hồi giữ `6/6` HTTP 200 trên 2 socket mẫu (`0` reconnect, `0` `TCP_INFO` retrans phía client), luồng mới quay lại được `s2`.

### 3.5. `TC03` — Hạ toàn bộ 3 backend (`fail-closed` + PCAP 4 cổng)

```bash
sudo -v
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --exercise-tc03 \
  --preflight artifacts/tc03-preflight.json \
  --artifact-dir artifacts/tc03-runtime \
  --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --exercise-tc03 \
  --preflight artifacts/tc03-preflight.json \
  --artifact-dir artifacts/tc03-runtime \
  --operator-approved-runtime
check_clean
```

- Kỳ vọng: **`PASS`** — `192/192` luật `drop_default`, PCAP `3` gói vào `lb-eth1`, `0/0/0` gói ra `lb-eth5/6/7`, `0` HTTP 200 (`3/3` timeout `curl exit 28`). Luôn truyền `--exercise-tc03` (không dùng cờ cũ `--exercise-all-down`).

### 3.6. `TC04` — Mở rộng ngang thêm máy chủ `s4` (topology 8 cổng)

```bash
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
check_clean
```

- Kỳ vọng: **`PASS`** — nạp `208` mục tiên quyết + health `3/3` + drain `0` socket cũ; đổi đúng `48`/giữ `144` bucket (`48×4`); `s4` nhận luồng mới qua VIP và NAT 2 chiều đạt `4/4` qua PCAP `lb-eth1`/`lb-eth8`.

### 3.7. Đọc nhanh kết quả `result.json`

Kiểm tra 6 trường gốc bắt buộc trên bất kỳ tệp `result.json` nào (ví dụ từ bằng chứng đã lưu hoặc tệp mới xuất trong `artifacts/<case>-runtime/<run_id>/result.json`):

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
' final-report-evidence/v2/tc01-4d526ef9-result.json
```

Xem lệnh đọc chi tiết từng kịch bản và cách soi `.pcap` bằng `tcpdump` tại [docs/Huong_dan_chay_va_doc_ket_qua_P4_SDN.md](docs/Huong_dan_chay_va_doc_ket_qua_P4_SDN.md).

---

## 4. Chạy giao diện web trực quan hóa (`demo/`)

```bash
# Chạy độc lập cục bộ (bỏ kiểm tra Hub SSO nếu không có service-hub :8888)
HUB_SSO_DISABLE=1 python3 demo/server.py --host 127.0.0.1 --port 8090
```

Mặc định `demo/server.py` bind `0.0.0.0:8090`, tự trỏ `REPO_ROOT` về thư mục gốc của kho (có thể ghi đè qua biến môi trường `CNMKLT_REPO`). Giao diện chỉ đọc bằng chứng trong `final-report-evidence/v2/` và mô phỏng ánh xạ 192 bucket từ `controller/`; tuyệt đối không dùng làm công cụ phát tải.

---

## 5. Tóm tắt kết quả thực nghiệm đã xác minh

| Kịch bản | Kết quả | Tệp bằng chứng (`final-report-evidence/v2/`) | Tóm tắt số đo chính |
| :---: | :---: | :--- | :--- |
| **`TC01`** | **`FAIL`** *(NOT_REACHED)* | `tc01-4d526ef9-result.json` | Thực phát `610–645 RPS`, đỉnh HTTP 200 `326,33 RPS`, lệch tải `0,28–4,32 pp`. |
| **`TC01b`** | **`PARTIAL`** | `tc1b-default-551b6e7f-result.json`, `tc1b-opt-5e5051ce-result.json` | Loopback `10.000 RPS` (`0` lỗi). BMv2 gốc `PASS 2/14` (`200–400 RPS`). `bmv2-opt`: **PASS `8/16` (`200→2.000 RPS`)**, `p99@1k = 0,63 ms`, đỉnh **`2.942,67 RPS` (`×9,02`)**, lệch `1k–10k` `0,30–1,62 pp`, `0` `ListenDrops`, bão hòa CPU BMv2 `157,7%` từ `3.000 RPS`. |
| **`TC02`** | **`PASS`** | `tc02-a0ec2d6c-result.json` | Failover đổi `64`/giữ `128` bucket trong `38,96 ms` (`0` gói về `s2`); phục hồi giữ `6/6` HTTP 200 (`0` reconnect, `0` retrans) và `s2` nhận `13/48` luồng mới. |
| **`TC03`** | **`PASS`** | `tc03-05f945ce-result.json` | Readback `192/192` luật `drop_default`; PCAP 4 cổng: `3` gói ingress, `0/0/0` gói egress, `0` HTTP 200. |
| **`TC04`** | **`PASS`** | `tc04-9693ed06-result.json` | Nạp `208` mục tiên quyết + health `3/3`; đổi `48`/giữ `144` bucket (`48×4`); `s4` nhận `12/48` luồng mới và NAT 2 chiều đúng `4/4` qua PCAP. |

---

## 6. Xử lý nhanh các lỗi thường gặp

1. **`$PYTHON` rỗng hoặc `p4c-bm2-ss` không tìm thấy:** chạy lại `source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh` trong phiên shell hiện tại.
2. **`test_tc1b.py` hoặc `test_tc04_standalone.py` báo thiếu tệp trong `build/`:** chạy đủ 3 lệnh biên dịch ở Mục 1.3 trước khi chạy `pytest`.
3. **`test_p4info_contract.py` bị `SKIPPED` khi chạy bằng `.venv/bin/pytest`:** đây là hành vi bình thường vì `.venv` không chứa `p4.v1.p4runtime_pb2`; chạy lại bằng `"$PYTHON" -I -m unittest discover -s tests/contract -t . -p 'test_*.py' -v` (Mục 2.4).
4. **Preflight báo không tồn tại hoặc đã dùng (`already consumed`):** chạy lại cả cặp `--preflight-only && --operator-approved-runtime`.
5. **`TC01b` chỉ đạt `~400 RPS`:** quên đặt `OPT_PATH`/`OPT_LD` trỏ tới `/opt/p4-lab/toolchains/bmv2-opt` trước `$PATH`/`$LD_LIBRARY_PATH` nên runner gọi nhầm bản `simple_switch_grpc` gốc `86 MB`. Kiểm tra bằng trường `switch.command[0]` trong `result.json`.
6. **Còn sót tiến trình hoặc giao diện `lb-eth*` sau khi bấm `Ctrl+C`:**
   ```bash
   sudo pkill -f 'simple_switch_grpc.*load_balancer|simple_switch_grpc.*case2-recovery|tc1b-fast-' || true
   sudo mn -c
   check_clean
   ```
