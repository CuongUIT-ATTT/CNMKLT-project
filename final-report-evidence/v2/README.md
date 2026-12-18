# Gói bằng chứng thực nghiệm (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`)

Thư mục này lưu 6 tệp `result.json` trích trực tiếp từ các phiên chạy thực nghiệm thật trên môi trường `Mininet/BMv2` cô lập (`Ubuntu 26.04.1 LTS`, `Linux 7.0.0-48-generic`, `Intel i5-6200U`, `p4c-bm2-ss 1.2.5.6`, `simple_switch_grpc 1.15.0-c0ff3aba`).

| Tệp bằng chứng | Kịch bản | Trạng thái | Tóm tắt số đo chính |
| :--- | :---: | :---: | :--- |
| `tc01-4d526ef9-result.json` | **`TC01`** | `FAIL` *(NOT_REACHED)* | Python harness + BMv2 gốc (`86 MB`), `0/10` nấc đạt, đỉnh `326,33 RPS`, lệch `0,28–4,32 pp`. |
| `tc1b-default-551b6e7f-result.json` | **`TC01b` (trung gian)** | `PARTIAL` | C `epoll` + BMv2 gốc (`86 MB`), `PASS` 2 nấc (`200`, `400 RPS`), BMv2 CPU `135,8%`, `0` `ListenDrops`. |
| `tc1b-opt-5e5051ce-result.json` | **`TC01b` (tối ưu)** | `PARTIAL` | C `epoll` + `bmv2-opt` (`3,8 MB`), **PASS `8/16` nấc (`200→2.000 RPS`)**, `p99@1k = 0,63 ms`, đỉnh `2.942,67 RPS`, lệch `1k–10k` `0,30–1,62 pp`, BMv2 CPU `157,7%`, `0` `ListenDrops`. |
| `tc02-a0ec2d6c-result.json` | **`TC02`** | `PASS` | Failover `64/128` (`38,96 ms`, `0` gói `s2`); phục hồi `flow_pin` giữ `6/6` HTTP 200 trên 2 socket mẫu (`0` reconnect, `0` retrans) và `s2` nhận `13/48` luồng mới. |
| `tc03-05f945ce-result.json` | **`TC03`** | `PASS` | `192/192` luật `drop_default`, PCAP `3` gói ingress (`lb-eth1`), `0/0/0` gói egress (`lb-eth5/6/7`), `0` HTTP 200. |
| `tc04-9693ed06-result.json` | **`TC04`** | `PASS` | Nạp `208` mục tiên quyết + health `3/3` + drain `0` socket; đổi `48`/giữ `144` bucket (`48×4`); `s4` nhận `12/48` luồng và NAT 2 chiều đúng `4/4` qua PCAP. |

## Kiểm tra toàn vẹn SHA-256

```bash
cd final-report-evidence/v2
sha256sum -c manifest.sha256
```
