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
- `tests/` — Kiểm thử đơn vị (`tests/unit/`, xem mục 2.4) và kiểm thử hợp đồng `P4Info` (`tests/contract/`, 1 test).
- `demo/` — Giao diện web trực quan hóa topology, bảng 192 bucket và kết quả thực nghiệm (`demo/server.py`).
- `docs/` — Báo cáo đầy đủ ([Bao_cao_du_an_P4_SDN_Load_Balancer.md](docs/Bao_cao_du_an_P4_SDN_Load_Balancer.md)), hướng dẫn đọc kết quả/PCAP ([Huong_dan_chay_va_doc_ket_qua_P4_SDN.md](docs/Huong_dan_chay_va_doc_ket_qua_P4_SDN.md)) và đặc tả kỹ thuật.
- `final-report-evidence/v2/` — 6 tệp `result.json` thực nghiệm đã xác minh kèm `manifest.sha256` ([README](final-report-evidence/v2/README.md)).
- *Hồ sơ lưu trữ giai đoạn đầu (chỉ để đối chiếu lịch sử):* `final-report-evidence/*.md` (khóa hash bởi `final-report-evidence/manifest.sha256`), `report-evidence/`, `docs/g*.md`, `docs/ubuntu-p4-vm-runbook.md`, `Ke_hoach_14_ngay_P4_SDN_updated.md`.

---

## 1. Chuẩn bị môi trường

Hướng dẫn bắt đầu trên máy đã chạy Linux. [Bộ cài tự động](tools/bootstrap_ubuntu_p4_toolchain.sh) hiện chỉ nhận **Ubuntu 26.04** với **Python 3.14**. Cấu hình này vẫn ở mức thử nghiệm. Không cần SSH đến Dell hay truy cập dịch vụ LAN.

### 1.1. Máy mới

Nếu đã giải nén mã nguồn, mở thư mục chứa `README.md` và `tools/`. Nếu dùng Git, lấy mã nguồn bằng hai lệnh sau.

```bash
git clone https://github.com/CuongUIT-ATTT/CNMKLT-project.git
cd CNMKLT-project
```

Chạy các lệnh tiếp theo từ thư mục gốc repo bằng tài khoản thường có quyền sudo. Dùng shell mới để bộ cài nhận đúng Python hệ thống.

#### Phụ thuộc của lab

| Thành phần | Cách chuẩn bị |
| --- | --- |
| Open vSwitch (OVS) | Lab cần đọc được trạng thái OVS trước khi tạo topology. Bộ cài không thay đổi cấu hình OVS. |
| Mininet và tcpdump | Bootstrap cài khi được duyệt. Mininet dùng network namespace và cần `CAP_NET_ADMIN` khi chạy thực nghiệm. |
| P4Runtime, PI, BMv2 và p4c | Bootstrap dùng Git của Ubuntu 26.04 (hỗ trợ `git clone --revision`) để tải từng commit trong [lock](config/p4-toolchain.lock.yaml), lấy `p4runtime_lib` từ tutorials rồi dựng PI, BMv2 và p4c. |
| Thư viện Python của lab | Bootstrap tạo venv riêng theo [requirements-p4-toolchain.txt](requirements-p4-toolchain.txt) gồm `PyYAML==6.0.3`, `requests==2.32.5`, `grpcio==1.85.1`, `protobuf==6.33.6` và `scapy==2.8.0`. |

#### Kiểm tra Open vSwitch trước khi cài toolchain

Trên máy lab mới, cập nhật chỉ mục APT để tìm được Mininet và các công cụ biên dịch, kể cả khi đã có OVS. Dừng nếu kho gói không phản hồi.

```bash
sudo apt-get update
command -v ovs-vsctl
```

Nếu đã có đường dẫn, chuyển đến bước kiểm tra dịch vụ bên dưới. Nếu thiếu, chuẩn bị riêng Open vSwitch trên máy lab. Bootstrap bảo vệ OVS nên sẽ dừng nếu giao dịch cài Mininet kéo theo thay đổi OVS.

```bash
apt-get -s --no-remove install openvswitch-switch
```

Xem danh sách thay đổi và chỉ chạy lệnh sau nếu đồng ý cài và khởi động OVS trên máy lab. Dừng nếu APT báo xung đột hoặc đề nghị gỡ gói.

```bash
sudo apt-get --no-remove install openvswitch-switch
```

Kiểm tra dịch vụ trước khi tiếp tục. Lệnh phải trả về cấu hình OVS, kể cả khi chưa có bridge. Nếu gặp lỗi, xem `systemctl status openvswitch-switch`. Không cần tạo hay xóa bridge.

```bash
sudo ovs-vsctl --timeout=5 show
```

#### Kiểm tra và cài toolchain

Cần 35 GiB trống nếu `/` và `/opt` chung hệ thống tệp, hoặc 5 GiB ở `/` và 30 GiB ở `/opt` nếu tách riêng. Bộ cài tự tạo thư mục `/opt/p4-lab` trên ổ hiện có. Nếu đã có toolchain, xem mục 1.2.

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --check-host
bash tools/bootstrap_ubuntu_p4_toolchain.sh --apt-simulate
cat artifacts/apt-review/apt-simulate-summary.txt
```

Chỉ tiếp tục khi `--check-host` và `--apt-simulate` báo PASS, OVS phản hồi và bạn đồng ý với các thay đổi trong báo cáo. Nếu kiểm tra thất bại, xử lý lỗi được báo trước khi chạy lại. Mô phỏng không cần `/opt/p4-lab` và không cài đặt gì.

```bash
bash tools/bootstrap_ubuntu_p4_toolchain.sh --bootstrap --approve-install
```

Script tự gọi sudo khi cần và chỉ tạo `env.sh` sau khi xác minh toolchain thành công. Nếu quá trình dựng bị ngắt, xem log ở `/opt/p4-lab/logs/p4-2025-jun-01/`. Bộ cài mặc định từ chối ghi đè thư mục đã tồn tại.

### 1.2. Máy đã có toolchain và cấu hình Dell cũ

Nếu đã có toolchain được xác minh, bỏ qua 1.1 và nạp môi trường ở 1.3. Chỉ profile Dell cũ dùng `--dell-mount` để kiểm tra mount ext4 riêng trên `/dev/sda3`. Máy mới không cần chọn thiết bị hay thay đổi phân vùng. Bản `bmv2-opt` riêng của Dell chỉ dùng cho TC01b chế độ A. Trên máy mới dùng chế độ B.

### 1.3. Môi trường Python và công cụ kiểm thử

**Tùy chọn cho unit test và lint.** Tạo venv dev một lần. [requirements-dev.txt](requirements-dev.txt) gồm pytest và ruff cùng các gói trong [requirements.txt](requirements.txt) là PyYAML, requests, grpcio, protobuf và scapy. Giữ riêng venv này vì nó yêu cầu protobuf <6 và không có P4 bindings.

```bash
/usr/bin/python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-dev.txt
```

**Bắt buộc cho lab.** Nạp môi trường runtime trong mỗi shell. Chỉ dùng repo và toolchain tin cậy vì các lệnh chạy thực nghiệm cần quyền root.

```bash
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh
"$PYTHON" -I -c 'import mininet, grpc, yaml, scapy, p4.v1.p4runtime_pb2, p4runtime_lib'
mkdir -p artifacts
```

## 2. Biên dịch và kiểm tra môi trường

### 2.1. Biên dịch và kiểm tra nhanh

Chạy lệnh dưới đây bằng tài khoản thường. Script xác minh toolchain, biên dịch cả hai pipeline P4 và hai chương trình C, kiểm tra cấu hình, chạy thử kế hoạch TC03/TC04 ngoại tuyến rồi kiểm tra môi trường theo mục 2.2. Không tạo topology hay phát tải.

```bash
bash tools/prepare_lab.sh
```

Khi thấy `PASS: compilation, offline checks and environment audit`, có thể đọc 3.1 rồi chạy TC04 ở 3.6 để kiểm tra VIP và NAT hai chiều trong lab. Nếu bị chặn, xem mục 2.2–2.3 trước khi thử lại.

<details>
<summary>Lệnh biên dịch riêng để kiểm tra từng bước</summary>

```bash
# 1. Pipeline 4 bảng chuẩn (TC01, TC01b, TC03, TC04)
P4C=p4c-bm2-ss sh tools/compile_p4.sh

# 2. Pipeline 5 bảng có flow_pin (TC02)
P4C=p4c-bm2-ss PYTHON="$PYTHON" bash tools/compile-case2-recovery.sh

# 3. Hai binary C epoll cho bộ đo tải TC01b
bash tools/compile-tc1b.sh
```

Kết quả mong đợi trong `build/`:
- `load_balancer.json`, `load_balancer.p4info.txt`, `pipeline-manifest.json`
- `case2-recovery.json`, `case2-recovery.p4info.txt`, `case2-recovery.manifest.json`
- `tc1b-fast-backend`, `tc1b-fast-client`

</details>

<details>
<summary>Kiểm tra mã băm và đối chiếu bằng chứng đã lưu</summary>

```bash
if git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
  git status -sb
  git log -n 3 --oneline --decorate
fi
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

</details>

### 2.2. Kiểm tra cấu hình, hợp đồng P4 và môi trường

Khi cần chẩn đoán, chạy riêng các lệnh dưới đây bằng tài khoản thường. `check_environment.py` kiểm tra công cụ, quyền và các xung đột có thể ảnh hưởng đến lab mà không khởi động Mininet hay BMv2. Kết quả được ghi vào `artifacts/environment.json`.

```bash
"$PYTHON" -I tools/validate_config.py
"$PYTHON" -I tools/check_p4_source.py
"$PYTHON" -I tools/check_p4info_contract.py build/load_balancer.p4info.txt
"$PYTHON" -I controller/cli.py validate
"$PYTHON" -I tools/check_environment.py --output artifacts/environment.json --pipeline-json build/load_balancer.json
"$PYTHON" -I tools/verify_p4_toolchain.py --root /opt/p4-lab --output artifacts/toolchain-verification.json
```

Chỉ tiếp tục khi các lệnh đều thành công và trường `status` ở cấp cao nhất trong `artifacts/environment.json` là `PASS`. Nếu thấy `BLOCKED`, xem `safety_audit` và danh sách công cụ còn thiếu trong tệp này. Đường dẫn `--output` phải nằm trong thư mục dự án.

### 2.3. Kiểm tra tài nguyên lab trước/sau khi chạy thực nghiệm

```bash
# Không được còn tiến trình / giao diện lab hoặc cổng gRPC/Thrift bị chiếm
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|c[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
ss -tlnp | grep -E ':50051|:9090' || echo "OK_LAB_PORTS_CLEAN"
```

#### Hiển thị topology bằng Mininet CLI (tùy chọn)

Lệnh dưới đây dựng topology lab tạm thời và giữ phiên Mininet mở để trình bày topology trực tiếp. Chỉ chạy khi lab đang sạch và không có testcase runtime khác đang chạy:

```bash
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  topology/mininet_topology.py \
  --interactive \
  --pipeline-json build/load_balancer.json \
  --log-dir artifacts/topology-demo
```

Tại prompt `mininet>` dùng các lệnh sau để hiển thị topology:

```text
nodes
net
links
dump
```

Thoát bằng `exit`. Script sẽ tự dọn Mininet/BMv2 trong khối `finally`; không chạy lệnh này đồng thời với một testcase thực nghiệm. Đây là phiên topology tương tác tạm thời, không thay thế cho các runner `TC01`–`TC04`.

### 2.4. Chạy bộ kiểm thử ngoại tuyến (không cần `sudo`, không dựng Mininet)

Chuẩn bị venv dev ở 1.3 và hoàn tất mục 2.1 trước để `test_tc1b.py` và `test_tc04_standalone.py` có đủ tệp trong `build/`:

```bash
# 1. Unit test (gồm lõi, reconciler, TC01b, TC02, TC03, TC04)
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

Test dashboard `test_crc16_matches_live_g2_flows` đọc kết quả thực nghiệm cũ trong `artifacts/` qua [load_runtime_evidence](demo/server.py). Trên bản clone mới, thiếu dữ liệu này có thể gây lỗi `NoneType`. Ghi nhận riêng lỗi này khi báo cáo. TC01–TC04 không phụ thuộc vào dữ liệu đó.

---

## 3. Chạy các test case thực nghiệm (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`)

### 3.1. Quy tắc an toàn bắt buộc

1. Chỉ phát lưu lượng tới VIP `10.0.0.100:80` từ các namespace client Mininet (`c1`, `c2`, `c3`); **không** phát tải vào dashboard `:8090` hay dịch vụ LAN.
2. Mọi kịch bản đều chạy qua **2 pha bắt buộc**: `--preflight-only` (kiểm tra đặc quyền, tạo và xóa namespace tạm, ghi biên nhận) rồi mới tới `--operator-approved-runtime` (dựng Mininet/BMv2, đo thật và dọn dẹp). Mỗi biên nhận chỉ dùng một lần. Runtime ghi dấu đã sử dụng trong `*-preflight-consumed`.
3. **Chạy tuần tự từng kịch bản**; chỉ chuyển sang kịch bản kế tiếp khi kiểm tra cleanup in đủ `OK_PROCS_CLEAN` và `OK_LINKS_CLEAN`.
4. Để **chạy lab**, mở terminal ở thư mục gốc repo và nạp `source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh`. Sau mỗi bài, kiểm tra hai dòng OK ở trên và các cổng ở mục 2.3.

**Để đọc kết quả**, mở terminal bất kỳ ở thư mục gốc repo và sao chép trọn khối **Đọc kết quả vừa chạy** của bài tương ứng, từ `python3` đến hết dòng `PY`. Chỉ cần Python 3. Không cần nạp toolchain, khai báo hàm, dùng sudo hay chạy lại bài.

Mỗi khối lấy `run_id` từ biên nhận preflight của chính bài đó, rồi mở `artifacts/<bài>-runtime/<run_id>/result.json`. Kiểm tra đường dẫn và thời điểm in ra, nhất là khi vừa chạy lại preflight. Nếu lần thử mới dừng trước khi ghi tệp, biên nhận trước đó có thể vẫn còn. Nếu chỉ còn tệp kết quả, dùng `python3 -m json.tool` kèm đường dẫn sau dòng `Wrote …/result.json` của lượt đó. Nếu runtime báo `unstarted/result.json`, xem `error` trong tệp này.

**Đọc `status` toàn bài trước.** Preflight đạt chỉ cho phép bắt đầu chạy. Khi gặp `FAIL` hoặc `BLOCKED`, xem `error` và `cleanup`. Thiếu kết quả thì chưa thể kết luận. Chỉ chuyển sang bài tiếp theo khi OVS báo `PASS`, các danh sách trong `cleanup` đều rỗng và đã kiểm tra tài nguyên lab theo mục 2.3.

### 3.2. `TC01` — Tải bậc thang `1.000 → 10.000 RPS` (Python harness + BMv2 gốc)

```bash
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
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|c[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

**Đọc kết quả vừa chạy**

```bash
python3 -I - <<'PY'
import json, re, sys
from datetime import datetime
from pathlib import Path

root = Path("artifacts/tc01-runtime")
try:
    receipt = json.loads(Path("artifacts/tc01-preflight.json").read_text())
    rid = receipt.get("run_id", "")
    if receipt.get("status") != "PASS" or not re.fullmatch("[0-9a-f]{32}", rid):
        sys.exit("Biên nhận preflight không hợp lệ.")
    path = root / rid / "result.json"
    d = json.loads(path.read_text()) if path.is_file() else {}
    failed = root / "unstarted/result.json"
    if failed.is_file():
        err = json.loads(failed.read_text())
        stamp = d.get("finished_at") or receipt["generated_at"]
        if datetime.fromisoformat(err["finished_at"]) >= datetime.fromisoformat(stamp):
            sys.exit(f"Lỗi khởi động tại {failed}: {err.get('error')}")
    if not d:
        sys.exit(f"Chưa có kết quả cho lượt này. Kiểm tra {path}")
    if d.get("run_id") != rid:
        sys.exit("run_id của kết quả không khớp biên nhận.")
except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
    sys.exit(f"Không đọc được kết quả tc01. Kiểm tra preflight và runtime. {e}")

print(path, "|", d.get("finished_at"))
print("status =", d.get("status"), "| OVS =", d.get("protected_ovs_comparison", {}).get("status"))
print("cleanup =", d.get("cleanup"))
if d.get("error"):
    print("error =", d["error"])
cases = d.get("cases", {})
c = cases.get("TC01", {})
print("BMv2 =", (d.get("switch", {}).get("command") or [None])[0])
print("RPS mục tiêu | planned | http_sent | successful | lệch (điểm %) | p99 (ms) | status")
for s in c.get("stages", []):
    keys = ("target_rps", "planned", "http_sent", "successful", "max_share_deviation_pp", "p99_ms", "status")
    print(*(s.get(k) for k in keys), sep=" | ")
    if s.get("reason"):
        print("  reason =", s["reason"])
PY
```

Mỗi dòng là một nấc tải. So sánh hai cột `http_sent` và `successful` với **cùng một mẫu số** là `planned`.

| Trạng thái nấc | Cách đọc |
| --- | --- |
| `BLOCKED` | Không đo xong nấc này. Đọc dòng `reason` ngay bên dưới. |
| `NOT_REACHED` | Đã gửi dưới 98% kế hoạch. Chưa tạo đủ tải để kết luận hệ thống chịu được nấc này. |
| `PASS` | Đã gửi ít nhất 98%, thành công ít nhất 99,9% kế hoạch và tỷ lệ tải của mỗi backend lệch tối đa 10 điểm phần trăm so với 1/3. |
| `FAIL` | Đã gửi đủ 98% nhưng thiếu phản hồi thành công hoặc lệch tải quá ngưỡng. |

**Toàn bài** chỉ `PASS` khi cả 10 nấc đều đạt và kiểm tra cuối đạt. `NOT_ALL_STAGES_PASS` nghĩa là ít nhất một nấc chưa đạt. Xem cột cuối để phân biệt `FAIL` với `NOT_REACHED`.

**Tham khảo lần đo cũ** trên CPU 2 lõi (`i5-6200U`): `NOT_ALL_STAGES_PASS` (`0/10` nấc đạt, đỉnh HTTP 200 `~326 RPS`, lệch tải `≤ 4,32 pp`).

### 3.3. `TC01b` — Cô lập nút cổ chai (`C epoll`, cùng `build/load_balancer.json`)

**Chế độ B trên máy mới** dùng BMv2 mặc định.

```bash
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_tc1b_runtime_acceptance.py \
  --preflight artifacts/tc1b-preflight.json \
  --artifact-dir artifacts/tc1b-runtime \
  --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_tc1b_runtime_acceptance.py \
  --preflight artifacts/tc1b-preflight.json \
  --artifact-dir artifacts/tc1b-runtime \
  --operator-approved-runtime
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|c[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

**Đọc kết quả vừa chạy ở chế độ B**

```bash
python3 -I - <<'PY'
import json, re, sys
from datetime import datetime
from pathlib import Path

root = Path("artifacts/tc1b-runtime")
try:
    receipt = json.loads(Path("artifacts/tc1b-preflight.json").read_text())
    rid = receipt.get("run_id", "")
    if receipt.get("status") != "PASS" or not re.fullmatch("[0-9a-f]{32}", rid):
        sys.exit("Biên nhận preflight không hợp lệ.")
    path = root / rid / "result.json"
    d = json.loads(path.read_text()) if path.is_file() else {}
    failed = root / "unstarted/result.json"
    if failed.is_file():
        err = json.loads(failed.read_text())
        stamp = d.get("finished_at") or receipt["generated_at"]
        if datetime.fromisoformat(err["finished_at"]) >= datetime.fromisoformat(stamp):
            sys.exit(f"Lỗi khởi động tại {failed}: {err.get('error')}")
    if not d:
        sys.exit(f"Chưa có kết quả cho lượt này. Kiểm tra {path}")
    if d.get("run_id") != rid:
        sys.exit("run_id của kết quả không khớp biên nhận.")
except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
    sys.exit(f"Không đọc được kết quả tc1b. Kiểm tra preflight và runtime. {e}")

print(path, "|", d.get("finished_at"))
print("status =", d.get("status"), "| OVS =", d.get("protected_ovs_comparison", {}).get("status"))
print("cleanup =", d.get("cleanup"))
if d.get("error"):
    print("error =", d["error"])
cases = d.get("cases", {})
c = cases.get("TC1b", {})
print("BMv2 =", (d.get("switch", {}).get("command") or [None])[0])
print("RPS mục tiêu | planned | http_sent | successful | lệch (điểm %) | p99 (ms) | status")
for s in c.get("stages", []):
    keys = ("target_rps", "planned", "http_sent", "successful", "max_share_deviation_pp", "p99_ms", "status")
    print(*(s.get(k) for k in keys), sep=" | ")
    if s.get("reason"):
        print("  reason =", s["reason"])
if "ablation_summary" in c:
    print("Tổng hợp =", c["ablation_summary"])
PY
```

Kiểm tra đường dẫn BMv2, số nấc đạt `passed_rungs` trên `total_rungs` và nấc cao nhất đạt `highest_passed_rps`. `peak_successful_rps` là tốc độ thành công cao nhất đo được, có thể xuất hiện ở một nấc chưa đạt.

**Tiêu chí cho cả hai chế độ** dùng cùng quy tắc từng nấc với TC01. Nếu gửi dưới 98% kế hoạch, nấc đó là `NOT_REACHED`. Nếu nấc bị `BLOCKED`, xem `reason`. Khi gửi đủ, phải thành công ít nhất 99,9% kế hoạch và lệch tải tối đa 10 điểm phần trăm mới đạt.

- **`PASS`** khi mọi nấc đều đạt và kiểm tra cuối đạt.
- **`PARTIAL_PASS_SATURATION_PROVEN`** khi chỉ một phần số nấc đạt. Chương trình có thể trả mã thoát 0 trong trường hợp này.
- **`NOT_ALL_STAGES_PASS`** khi không có nấc nào đạt. Nếu thấy **`FAIL`** ở cấp toàn bài, kiểm tra lỗi runtime và dọn dẹp.

<details>
<summary>Chế độ A trên Dell có BMv2 tối ưu</summary>

- **Chế độ A — Tối ưu `bmv2-opt` (yêu cầu `/opt/p4-lab/toolchains/bmv2-opt/bin/simple_switch_grpc`):**

```bash
# Recommended: use the checked wrapper so preflight and runtime select the same binary.
# bash tools/run_tc1b_opt.sh
OPT_PATH="/opt/p4-lab/toolchains/bmv2-opt/bin:$PATH"
OPT_LD="/opt/p4-lab/toolchains/bmv2-opt/lib:$LD_LIBRARY_PATH"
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
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|c[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

**Đọc kết quả vừa chạy ở chế độ A**

```bash
python3 -I - <<'PY'
import json, re, sys
from datetime import datetime
from pathlib import Path

root = Path("artifacts/tc1b-opt-runtime")
try:
    receipt = json.loads(Path("artifacts/tc1b-opt-preflight.json").read_text())
    rid = receipt.get("run_id", "")
    if receipt.get("status") != "PASS" or not re.fullmatch("[0-9a-f]{32}", rid):
        sys.exit("Biên nhận preflight không hợp lệ.")
    path = root / rid / "result.json"
    d = json.loads(path.read_text()) if path.is_file() else {}
    failed = root / "unstarted/result.json"
    if failed.is_file():
        err = json.loads(failed.read_text())
        stamp = d.get("finished_at") or receipt["generated_at"]
        if datetime.fromisoformat(err["finished_at"]) >= datetime.fromisoformat(stamp):
            sys.exit(f"Lỗi khởi động tại {failed}: {err.get('error')}")
    if not d:
        sys.exit(f"Chưa có kết quả cho lượt này. Kiểm tra {path}")
    if d.get("run_id") != rid:
        sys.exit("run_id của kết quả không khớp biên nhận.")
except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
    sys.exit(f"Không đọc được kết quả tc1b-opt. Kiểm tra preflight và runtime. {e}")

print(path, "|", d.get("finished_at"))
print("status =", d.get("status"), "| OVS =", d.get("protected_ovs_comparison", {}).get("status"))
print("cleanup =", d.get("cleanup"))
if d.get("error"):
    print("error =", d["error"])
cases = d.get("cases", {})
c = cases.get("TC1b", {})
print("BMv2 =", (d.get("switch", {}).get("command") or [None])[0])
print("RPS mục tiêu | planned | http_sent | successful | lệch (điểm %) | p99 (ms) | status")
for s in c.get("stages", []):
    keys = ("target_rps", "planned", "http_sent", "successful", "max_share_deviation_pp", "p99_ms", "status")
    print(*(s.get(k) for k in keys), sep=" | ")
    if s.get("reason"):
        print("  reason =", s["reason"])
if "ablation_summary" in c:
    print("Tổng hợp =", c["ablation_summary"])
PY
```

Kiểm tra lệnh BMv2 có đường dẫn `bmv2-opt/bin/simple_switch_grpc` rồi áp dụng tiêu chí ở chế độ B. Khi so sánh hai chế độ, đối chiếu các nấc cùng `target_rps` vì tổng số nấc có thể khác nhau.

</details>

**Tham khảo lần đo cũ** trên CPU 2 lõi: `PARTIAL_PASS_SATURATION_PROVEN` — bản `bmv2-opt` đạt **`PASS` `8/16` nấc (`200 → 2.000 RPS`, đỉnh `2.942,67 RPS`, `0` `ListenDrops`)**; bản BMv2 gốc đạt `PASS` `2/14` nấc (`200`, `400 RPS`).

### 3.4. `TC02` — Hạ `s2` và phục hồi có bảo vệ 2 kết nối TCP mẫu (`flow_pin`)

```bash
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
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|c[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

**Đọc kết quả vừa chạy**

```bash
python3 -I - <<'PY'
import json, re, sys
from datetime import datetime
from pathlib import Path

root = Path("artifacts/tc02-runtime")
try:
    receipt = json.loads(Path("artifacts/tc02-preflight.json").read_text())
    rid = receipt.get("run_id", "")
    if receipt.get("status") != "PASS" or not re.fullmatch("[0-9a-f]{32}", rid):
        sys.exit("Biên nhận preflight không hợp lệ.")
    path = root / rid / "result.json"
    d = json.loads(path.read_text()) if path.is_file() else {}
    failed = root / "unstarted/result.json"
    if failed.is_file():
        err = json.loads(failed.read_text())
        stamp = d.get("finished_at") or receipt["generated_at"]
        if datetime.fromisoformat(err["finished_at"]) >= datetime.fromisoformat(stamp):
            sys.exit(f"Lỗi khởi động tại {failed}: {err.get('error')}")
    if not d:
        sys.exit(f"Chưa có kết quả cho lượt này. Kiểm tra {path}")
    if d.get("run_id") != rid:
        sys.exit("run_id của kết quả không khớp biên nhận.")
except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
    sys.exit(f"Không đọc được kết quả tc02. Kiểm tra preflight và runtime. {e}")

print(path, "|", d.get("finished_at"))
print("status =", d.get("status"), "| OVS =", d.get("protected_ovs_comparison", {}).get("status"))
print("cleanup =", d.get("cleanup"))
if d.get("error"):
    print("error =", d["error"])
cases = d.get("cases", {})
down, up = cases.get("G2-02", {}), cases.get("G2-03", {})
for phase, data, key in [("Hạ s2", down, "bucket_diff"), ("Phục hồi", up, "reintegration_diff")]:
    diff = {k: len(v) for k, v in data.get(key, {}).items()}
    print(phase, data.get("status"), diff, data.get("flows", {}).get("distribution"))
for record in down.get("captures", []):
    print(Path(record["pcap"]).name, record.get("checksum_validated_packets"))
print("Bảo vệ TCP =", {k: v for k, v in up.get("protection", {}).items() if k != "registered_flows"})
PY
```

- **PASS** khi `status` toàn bài và cả hai pha đều `PASS`. Lúc hạ `s2`, đúng 64 bucket của nó đổi đích, 128 bucket còn lại giữ nguyên. Luồng mới chỉ tới `s1` và `s3`, không có lưu lượng thử tới cổng dịch vụ `s2` trên `lb-eth6`.
- Khi phục hồi, 64 bucket cũ trở về `s2` và có luồng mới tới `s2`. Trong **Bảo vệ TCP**, kiểm tra `connections_held = 2`, `requests_ok = 6`, còn `request_failures`, `socket_reconnects` và `client_tcp_retransmissions` đều bằng 0.
- **FAIL** nếu đổi nhầm bucket, luồng thử vẫn tới `s2` lúc hạ, `s2` không nhận lại luồng mới hoặc một trong hai kết nối mẫu mất bảo vệ. `G2-04` có thể là `DEFERRED` vì bài hạ toàn bộ backend chạy riêng ở TC03.

### 3.5. `TC03` — Hạ toàn bộ 3 backend (`fail-closed` + PCAP 4 cổng)

```bash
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
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|c[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

**Đọc kết quả vừa chạy**

```bash
python3 -I - <<'PY'
import json, re, sys
from datetime import datetime
from pathlib import Path

root = Path("artifacts/tc03-runtime")
try:
    receipt = json.loads(Path("artifacts/tc03-preflight.json").read_text())
    rid = receipt.get("run_id", "")
    if receipt.get("status") != "PASS" or not re.fullmatch("[0-9a-f]{32}", rid):
        sys.exit("Biên nhận preflight không hợp lệ.")
    path = root / rid / "result.json"
    d = json.loads(path.read_text()) if path.is_file() else {}
    failed = root / "unstarted/result.json"
    if failed.is_file():
        err = json.loads(failed.read_text())
        stamp = d.get("finished_at") or receipt["generated_at"]
        if datetime.fromisoformat(err["finished_at"]) >= datetime.fromisoformat(stamp):
            sys.exit(f"Lỗi khởi động tại {failed}: {err.get('error')}")
    if not d:
        sys.exit(f"Chưa có kết quả cho lượt này. Kiểm tra {path}")
    if d.get("run_id") != rid:
        sys.exit("run_id của kết quả không khớp biên nhận.")
except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
    sys.exit(f"Không đọc được kết quả tc03. Kiểm tra preflight và runtime. {e}")

print(path, "|", d.get("finished_at"))
print("status =", d.get("status"), "| OVS =", d.get("protected_ovs_comparison", {}).get("status"))
print("cleanup =", d.get("cleanup"))
if d.get("error"):
    print("error =", d["error"])
cases = d.get("cases", {})
c = cases.get("TC03", {})
for k in ("baseline_health", "explicit_drop_actions", "matching_client_ingress_by_source_port",
          "matching_backend_egress_packets", "vip_attempts"):
    print(k, "=", c.get(k))
PY
```

- **PASS** khi `status = PASS`, có đủ 192 luật `drop_default` và bắt được lưu lượng vào từ cả ba cổng nguồn thử. `matching_backend_egress_packets` phải bằng 0 cho từng máy `s1`, `s2`, `s3`. Cả ba phần tử `vip_attempts` phải hết thời gian chờ với `curl_exit = 28`, không nhận phản hồi HTTP.
- **FAIL** nếu thiếu luật chặn, thiếu bằng chứng gói vào, có gói thử thoát tới backend hoặc VIP trả lời. **Timeout là kết quả mong muốn** ở bài này, nhưng chỉ timeout thì chưa đủ chứng minh switch đã chặn gói.

### 3.6. `TC04` — Mở rộng ngang thêm máy chủ `s4` (topology 8 cổng)

Dùng TC04 làm lần chạy thử nội bộ trước khi đo tải. Đây là toàn bộ TC04. Cần root với `CAP_NET_ADMIN` và trạng thái OVS đọc được. Chạy từng khối, kiểm tra `TC04 preflight status: PASS` và xem biên nhận trước khi cho phép runtime. Đọc `artifacts/tc04-runtime/<run_id>/result.json` của lần vừa chạy và kiểm tra cleanup ở 2.3.

```bash
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_tc04_runtime_acceptance.py \
  --preflight artifacts/tc04-preflight.json \
  --artifact-dir artifacts/tc04-runtime \
  --preflight-only && \
  cat artifacts/tc04-preflight.json
```

```bash
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_tc04_runtime_acceptance.py \
  --preflight artifacts/tc04-preflight.json \
  --artifact-dir artifacts/tc04-runtime \
  --operator-approved-runtime
ps -ef | grep -E 'simple_switch_grpc|mininet|tcpdump|tc1b-fast' | grep -v grep || echo "OK_PROCS_CLEAN"
ip -o link show | grep -E 'lb-eth|s[0-9]-eth|c[0-9]-eth|h[0-9]-eth' || echo "OK_LINKS_CLEAN"
```

**Đọc kết quả vừa chạy**

```bash
python3 -I - <<'PY'
import json, re, sys
from datetime import datetime
from pathlib import Path

root = Path("artifacts/tc04-runtime")
try:
    receipt = json.loads(Path("artifacts/tc04-preflight.json").read_text())
    rid = receipt.get("run_id", "")
    if receipt.get("status") != "PASS" or not re.fullmatch("[0-9a-f]{32}", rid):
        sys.exit("Biên nhận preflight không hợp lệ.")
    path = root / rid / "result.json"
    d = json.loads(path.read_text()) if path.is_file() else {}
    failed = root / "unstarted/result.json"
    if failed.is_file():
        err = json.loads(failed.read_text())
        stamp = d.get("finished_at") or receipt["generated_at"]
        if datetime.fromisoformat(err["finished_at"]) >= datetime.fromisoformat(stamp):
            sys.exit(f"Lỗi khởi động tại {failed}: {err.get('error')}")
    if not d:
        sys.exit(f"Chưa có kết quả cho lượt này. Kiểm tra {path}")
    if d.get("run_id") != rid:
        sys.exit("run_id của kết quả không khớp biên nhận.")
except (OSError, ValueError, KeyError, TypeError, AttributeError) as e:
    sys.exit(f"Không đọc được kết quả tc04. Kiểm tra preflight và runtime. {e}")

print(path, "|", d.get("finished_at"))
print("status =", d.get("status"), "| OVS =", d.get("protected_ovs_comparison", {}).get("status"))
print("cleanup =", d.get("cleanup"))
if d.get("error"):
    print("error =", d["error"])
cases = d.get("cases", {})
c = cases.get("TC04", {})
for k in ("prerequisites_readback_entries", "s4_data", "s4_health_codes", "drained_sockets_before_switch",
          "changed_buckets", "unchanged_buckets", "fresh_vip_flows_by_backend", "final_readback_entries"):
    print(k, "=", c.get(k))
print("Bucket chuyển từ mỗi máy =", {k: len(v) for k, v in c.get("moved_by_owner", {}).items()})
print("NAT =", c.get("same_flow_nat_proof", {}).get("checks"))
PY
```

- **PASS** khi `status = PASS`, bảng có 208 mục trước khi chuyển và khi đọc lại cuối bài, `s4_health_codes = [200, 200, 200]` và dịch vụ `s4_data` trả HTTP 200 từ `s4`. Trường `drained_sockets_before_switch = {}` nghĩa là không còn kết nối cũ khi chuyển.
- Kiểm tra 48 bucket chuyển sang `s4` (16 từ mỗi máy cũ), 144 giữ nguyên. `fresh_vip_flows_by_backend` phải có ít nhất một luồng tới `s4`. Cả bốn giá trị **NAT** của cùng một luồng phải là `True`.
- **FAIL** nếu thêm `s4` sai phân bổ, chưa rút hết kết nối cũ, không có luồng mới tới `s4`, bảng đọc lại sai hoặc thiếu bằng chứng NAT hai chiều. Không bắt buộc `s4` nhận đúng số luồng như lần đo cũ ở mục 5.

### 3.7. Đọc thử `result.json` bằng dữ liệu có sẵn

Để xem kết quả trên máy của bạn, chạy khối Python ngay dưới testcase tương ứng. **Ví dụ dưới đây đọc bằng chứng TC01 đã lưu trong repo** để đối chiếu các trường chung của một lượt chạy đầy đủ. Có thể dùng ví dụ này khi chưa cài toolchain.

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
2. **`test_tc1b.py` hoặc `test_tc04_standalone.py` báo thiếu tệp trong `build/`:** chạy đủ 3 lệnh biên dịch ở Mục 2.1 trước khi chạy `pytest`.
3. **`test_p4info_contract.py` bị `SKIPPED` khi chạy bằng `.venv/bin/pytest`:** đây là hành vi bình thường vì `.venv` không chứa `p4.v1.p4runtime_pb2`; chạy lại bằng `"$PYTHON" -I -m unittest discover -s tests/contract -t . -p 'test_*.py' -v` (Mục 2.4).
4. **Preflight báo không tồn tại hoặc đã dùng (`already consumed`):** chạy lại cả cặp `--preflight-only && --operator-approved-runtime`.
5. **TC01b đạt tốc độ thấp hơn kết quả Dell.** Kiểm tra `switch.command[0]` trong `result.json`, chế độ A/B và CPU trước khi so sánh.
6. **Còn tiến trình hoặc giao diện sau khi ngắt.** Dừng các lần chạy tiếp theo. Xác định đúng tài nguyên của lần chạy theo log và PID rồi nhờ quản trị viên lab xử lý nếu chưa rõ chủ sở hữu. Tránh dọn toàn bộ Mininet hoặc giết tiến trình theo mẫu.
