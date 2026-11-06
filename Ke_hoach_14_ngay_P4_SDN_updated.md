# Kế hoạch 14 ngày: Load Balancer L4 trên P4/SDN

Đề tài: hệ thống cân bằng tải tầng 4 chạy trên switch P4 (bmv2), có Control Plane Python quản lý bảng và health check, mô phỏng bằng Mininet.

Thời gian: 14 ngày. Ngày 1 là ngày bắt đầu làm.

## 1. Mục tiêu và phạm vi

### Bắt buộc (phải xong)

- Data Plane P4\_16: parser Ethernet/IPv4/TCP, hash 5-tuple, bảng bucket, DNAT (chiều đi) và SNAT (chiều về), tính lại checksum.
- Control Plane Python dùng P4Runtime: nạp pipeline, chia bucket cho server, health check, failover.
- Topology Mininet: 1 switch bmv2, 2 đến 3 client, 3 server HTTP, ARP tĩnh.
- Đo đạc: phân phối tải, per-flow consistency, throughput, latency, RPS, thời gian failover.
- Báo cáo kỹ thuật và demo live.

### Làm nếu còn thời gian

- Connection table (register) để giữ nguyên luồng đang chạy khi bucket đổi.
- Weighted Round Robin bằng cách chia bucket theo trọng số.
- So sánh với một LB phần mềm (HAProxy hoặc IPVS) trên cùng topology.

### Không làm (ghi vào hướng phát triển)

- DSR, bản OpenFlow/Ryu đối chứng, NetFPGA-SUME.

## 2. Quyết định kỹ thuật đã chốt

| Hạng mục | Quyết định |
| --- | --- |
| Chế độ chuyển gói | DNAT/SNAT |
| Thuật toán | Hash 5-tuple vào bảng bucket cố định (192 bucket, chia đều 64/64/64), bảng bucket ánh xạ sang server |
| Failover | Controller phát hiện server chết, chỉ ghi lại các bucket của server đó sang server còn sống; khi server sống lại, không tự lấy bucket từ server đang khỏe |
| Control plane | Python + P4Runtime (dùng p4runtime\_lib của p4lang/tutorials) |
| Health check | HTTP GET `DIP:80/health` từ host probe; chỉ HTTP 200 là thành công. Endpoint `/health` phải gọi HTTP GET `127.0.0.1:8080/` với timeout và chỉ trả 200 khi backend data thực sự sẵn sàng; nếu không trả 503. Chu kỳ 500 ms, timeout 300 ms, K=3 lỗi → DOWN, M=3 thành công → UP; tối thiểu 2 giây giữa các lần chuyển trạng thái |
| Môi trường | Ubuntu VM có p4c, Mininet và `simple_switch_grpc`; khóa phiên bản thực tế vào manifest |
| Phân biệt NAT | VIP:80 → DIP:8080; không cho phép truy cập DIP:8080 trực tiếp; HTTP GET DIP:80/health không bị NAT |

### Bảng địa chỉ (có thể đổi, nhưng phải thống nhất từ đầu)

| Node | IP | Ghi chú |
| --- | --- | --- |
| VIP | 10.0.0.100 | Địa chỉ ảo client truy cập |
| Client 1, 2, 3 | 10.0.0.1, 10.0.0.2, 10.0.0.3 |  |
| Server 1, 2, 3 | 10.0.0.11, 10.0.0.12, 10.0.0.13 | DIP; dịch vụ data HTTP cổng 8080, health check HTTP cổng 80 |
| Health-probe host | 10.0.0.50 | Gửi TCP probe trực tiếp đến DIP:80 |

Tất cả node và VIP chung subnet 10.0.0.0/24: cấu hình ARP tĩnh cho các IP đích và VIP (VIP ánh xạ đến MAC logic của switch). Mỗi host chỉ có một cổng nối trực tiếp tới switch P4; không tạo đường L2 hoặc IP khác né switch. Gán cổng BMv2 cố định cho từng host và lưu mapping interface ↔ cổng vật lý vào manifest. Phản hồi TCP phải đi qua switch ở cả hai chiều.

**Bắt buộc:** chặn mọi kết nối trực tiếp tới DIP:8080 tại switch, kể cả các client khác. Backend chỉ được dùng cổng 8080 cho dịch vụ đứng sau VIP, không sử dụng cổng đó để phục vụ kết nối TCP trực tiếp. Cổng 80 ở DIP chỉ phục vụ health check, không được quảng bá là cổng data qua VIP.

### Cam kết per-flow consistency và phạm vi NAT

- Khi bảng bucket không đổi, mọi gói cùng 5-tuple luôn tới cùng một server.
- Khi một server chết, chỉ các luồng của server đó bị ảnh hưởng; luồng của các server còn lại giữ nguyên.
- Khi server sống lại, controller không tự lấy bucket từ server đang khỏe. Rebalance chủ động có thể làm đứt luồng đang chạy; connection table là hướng giải quyết triệt để (phần mở rộng).
- Chỉ TCP tới VIP, một cổng dịch vụ (80), được cân bằng tải. ICMP chỉ được forward, các gói khác bị bỏ.
- Chiều đi chỉ NAT `VIP:80 → DIP:8080`, dựa trên hash 5-tuple trước DNAT. Chiều về nhận diện **backend source ingress_port + DIP + TCP srcPort 8080** bằng bảng `reverse_nat`, sau đó SNAT `DIP:8080 → VIP:80`. Không sử dụng register `via_vip` hoặc CRC16 làm kết luận về sự tồn tại của connection.
- P4Runtime nạp đúng **4 bảng**: `bucket_to_server`, `reverse_nat`, `backend_ips`, `ipv4_forward_tbl`; không còn bảng `backend_sources`. Chỉ sử dụng `reverse_nat` trên gói có TCP source port 8080; miss được forward bình thường (trừ truy cập trực tiếp tới DIP:8080 bị chặn).
- TCP checksum: P4 cập nhật gia số one's-complement theo IP/port thay đổi ngay trong action NAT, **chỉ với gói bị NAT**; gói không NAT giữ nguyên TCP checksum; IPv4 checksum vẫn tính lại khi TTL thay đổi. Phương án không tính lại toàn bộ TCP payload, vì vậy không bị padding Ethernet tác động. Gói TCP có checksum sai ban đầu vẫn sai sau NAT, **không** đồng nghĩa switch đã xác minh và drop mọi TCP checksum sai.
- Kiểm tra `IPv4 totalLen + 14 <= packet_length` để phát hiện khung bị thiếu dữ liệu; nếu khung có padding Ethernet thì phép so sánh có thể vẫn đúng, nên cần xác minh pcap với gói ngắn có padding, SYN/SYN-ACK và dữ liệu thực tế.
- Phản hồi probe từ `DIP:80` và TCP trực tiếp tới DIP ở các cổng được phép không bị SNAT. Bảng `backend_ips` dùng chặn client truy cập trực tiếp `DIP:8080`.
- Cam kết này phụ thuộc chính sách isolation: nếu gói backend:8080 được sinh ngoài các kết nối qua VIP hoặc có đường đi né switch, không thể suy ra trạng thái kết nối chỉ từ cổng dịch vụ. Đây là giới hạn có chủ đích của MVP, không phải NAT/conntrack tổng quát.

## 3. Kế hoạch theo ngày

### Tuần 1: làm ra hệ thống chạy được

#### Ngày 1: Môi trường và nền tảng

- Dựng VM p4lang/tutorials, chạy thành công bài basic và load\_balance mẫu với `simple_switch_grpc`.
- Đọc nhanh tài liệu P4\_16: header, parser, control, table, action, register, hash.
- Chốt cổng Mininet, MAC, VIP và cặp port 80/8080; ghi phiên bản p4c, BMv2, Mininet và Python.
- Kết quả: chạy được ví dụ mẫu, có sơ đồ topology.

#### Ngày 2: Topology và forwarding cơ bản

- Viết script Mininet: 1 switch bmv2, 3 client, 3 server, ARP tĩnh, tắt checksum offload trên host (ethtool -K tx off rx off).
- Chạy HTTP data trên mỗi server ở **8080**. Cố định phương án health: một HTTP endpoint `DIP:80/health` kiểm tra **HTTP GET `127.0.0.1:8080/`** trên chính server, timeout 200 ms, phản hồi **200** khi data đáp ứng hợp lệ và **503** khi data không đáp ứng; không chỉ dùng TCP connect/port 80 đang mở. Probe từ host riêng phải đọc mã HTTP và không xem 503 là thành công. Health service và data service được quản lý riêng để kiểm thử tình huống data down trong khi health còn sống.
- Viết parser P4 và forwarding cơ bản (chưa LB), xử lý parser_error, checksum_error, TTL, IHL, fragmentation, totalLen/TCP dataOffset. Chặn gói không hợp lệ.
- Kết quả: ping và curl thông qua switch.

#### Ngày 3: Hash và chọn server

- Thêm hash 5-tuple vào meta.bucket.
- Thêm bảng bucket\_to\_server và action set\_server (DNAT dst IP, dst TCP port **80→8080**, MAC đích và cổng egress).
- IPv4 checksum cập nhật trong `MyComputeChecksum` cho gói được forward (TTL đổi); TCP checksum cập nhật **gia số** trong action DNAT/SNAT (không dùng `update_checksum_with_payload` để tránh Ethernet padding và không sửa hợp lệ hóa gói TCP hỏng). Cần so sánh với phép tính checksum chuẩn của Scapy/Wireshark.
- Biên dịch `p4c-bm2-ss --p4v 16 --p4runtime-files build/load_balancer.p4info.txt -o build/load_balancer.json p4src/load_balancer.p4`; từ đầu chạy `simple_switch_grpc` + P4Runtime, tránh trộn CLI và controller.
- Kết quả: gói tới VIP đến đúng một server.

#### Ngày 4: Chiều về (SNAT)

- Nạp `reverse_nat` match `(ingress_port, src DIP, TCP srcPort=8080)` và action SNAT `src IP → VIP`, `src TCP port → 80`; nạp `backend_ips`, `ipv4_forward_tbl`. **Không sử dụng register `via_vip` hoặc bảng `backend_sources`**.
- Chặn kết nối client → DIP:8080; cho phép probe → DIP:80. Kiểm thử kết nối trực tiếp tới DIP:80 không bị đổi địa chỉ nguồn.
- Debug bằng Wireshark ở cả hai phía switch.
- Kết quả: `curl VIP:80` hoạt động, tải file vài MB có checksum hợp lệ (xác minh bằng pcap và tcpdump/Wireshark); `curl DIP:8080` thất bại theo chính sách; `GET DIP:80/health` trả HTTP 200 khi data lên, 503 khi data ngừng và không bị SNAT. Kiểm tra SYN/SYN-ACK ngắn có padding Ethernet, TCP options, dữ liệu, FIN; so sánh TCP checksum trước/sau NAT với gói host có checksum cố ý sai để bảo đảm không biến thành hợp lệ.

#### Ngày 5: Controller nạp bảng

- Script Python dùng P4Runtime: kết nối switch, nạp pipeline, ghi đủ **4 bảng**: `bucket_to_server`, `reverse_nat`, `backend_ips`, `ipv4_forward_tbl`; khởi tạo default deny, kiểm tra response Write/Read. `reverse_nat` phải match đúng ingress_port, DIP và srcPort 8080; `backend_ips` chứa ba DIP. Đối chiếu tên bảng/action và khóa qua P4Info; không nạp `backend_sources`.
- Chia bucket đều cho 3 server.
- Chạy nhiều kết nối (Scapy hoặc vòng lặp curl), đếm kết quả theo server.
- Kết quả: phân phối tương đối đều giữa 3 server.

#### Ngày 6: Health check và failover

- Module health check từ host `10.0.0.50` gọi HTTP `GET http://DIP:80/health` mỗi 500 ms, timeout 300 ms, K=3 lần không nhận HTTP 200 liên tiếp → DOWN, M=3 lần HTTP 200 liên tiếp → UP; tối thiểu 2 giây giữa các lần đổi trạng thái. Endpoint 80 tự kiểm tra HTTP data `127.0.0.1:8080/` (timeout 200 ms) và trả 503 nếu data hỏng. Ghi một log có wall-clock và thời gian đơn điệu, trạng thái, lý do lỗi HTTP/timeout và kết quả Write/Read.
- Khi DOWN: chỉ cập nhật bucket trỏ đến server đó, không chạm bucket khỏe; xác nhận từng Write và đọc lại bảng. Nếu ghi một phần thất bại, báo DEGRADED và retry/reconcile trạng thái thực tế; không tuyên bố đã failover thành công. Khi UP: chưa lấy lại bucket; chỉ rebalance thủ công, có cảnh báo rủi ro ngắt kết nối.
- Kết quả: tắt một server thì lưu lượng mới tự chuyển sang server khác.

#### Ngày 7: Ngày đệm

- Sửa lỗi còn tồn, dọn code, viết README chạy hệ thống.
- Commit và gắn tag v1.
- Nếu trượt tiến độ, ngày này dùng để hoàn thành ngày 4 đến 6 còn dang dở, không làm việc mới.

### Tuần 2: đo đạc, viết báo cáo, demo

#### Ngày 8: Script đo tự động

- Viết script sinh nhiều luồng với 5-tuple khác nhau và thu kết quả.
- Kiểm tra per-flow consistency khi mapping ổn định bằng 5-tuple và log backend; làm thêm test khi bucket DOWN, bảo đảm các bucket backend khỏe không đổi. Counter theo bucket không chứng minh riêng một flow.
- Kết quả: số liệu phân phối tải và consistency.

#### Ngày 9: Đo hiệu năng

- Đo baseline cùng service 8080 và VIP:80; iPerf3 phải có service TCP riêng cho throughput, không gửi iPerf3 vào `python -m http.server`. Với mã P4 hiện tại chỉ NAT VIP:80 → DIP:8080, muốn benchmark iPerf3 qua VIP cần đổi workload backend trong run đo hoặc mở rộng port dịch vụ có chủ đích. Dùng TCP RTT (`hping3`/Scapy) để đo latency của LB; ICMP ping không đo latency NAT TCP. Đo RPS bằng wrk.
- Lặp ít nhất 5 lần; lưu median, p95 (nếu có đủ mẫu), min/max, CPU BMv2 và mức tải để hạn chế diễn giải sai.
- Vẽ biểu đồ bằng matplotlib.
- Kết quả: bảng số liệu và biểu đồ.

#### Ngày 10: Đo failover

- Chạy tải liên tục bằng wrk, tắt một server giữa chừng.
- Ghi `t0` (backend bị dừng), `t1` (controller đánh dấu DOWN), `t2` (P4Runtime Write và Read xác nhận), `t3` (client thấy request mới phục hồi); báo `t1-t0`, `t2-t1`, `t3-t0`, số HTTP lỗi. `t0/t3` không được suy ra duy nhất từ controller log.
- Lặp 5 đến 10 lần, lấy trung bình và giá trị lớn nhất.
- Kết quả: số liệu failover.

#### Ngày 11: Mở rộng (tùy chọn)

- Chỉ mở rộng khi tất cả nghiệm thu đã PASS; ưu tiên kiểm thử bổ sung thay vì triển khai register connection table gấp. Weighted bucket là tùy chọn, không gọi là Weighted Round Robin.
- Nếu sau nửa ngày chưa chạy ổn thì dừng, chuyển sang viết báo cáo. Ghi phần chưa làm vào hướng phát triển.

#### Ngày 12: Viết báo cáo, phần 1

- Cơ sở lý thuyết: mô hình OSI và header, nguyên lý load balancing (VIP/DIP, NAT/DSR), SDN và OpenFlow, P4 và kiến trúc PISA, thuật toán cân bằng tải.
- Thiết kế: sơ đồ kiến trúc, dataflow, cấu trúc Match-Action Tables.

#### Ngày 13: Viết báo cáo, phần 2 và quay video

- Cài đặt: Data Plane, Control Plane, health check.
- Thực nghiệm: đưa số liệu và biểu đồ ngày 8 đến 10, phân tích và đánh giá, nêu hạn chế.
- Quay video demo dự phòng.

#### Ngày 14: Hoàn thiện và tập demo

- Rà soát báo cáo, thống nhất thuật ngữ và số liệu.
- Đóng gói mã nguồn và README.
- Tập demo ít nhất 2 đến 3 lần theo kịch bản ở mục 6.

## 4. Kiểm thử và đánh giá

| Chỉ số | Cách kiểm | Công cụ |
| --- | --- | --- |
| Per-flow consistency | Gửi nhiều luồng, kiểm tra mọi gói của một 5-tuple đến đúng một server | Scapy, Wireshark, counter P4 |
| Phân phối tải | Gửi ít nhất 1.000 kết nối độc lập; đo cả tỷ lệ flow lẫn tỷ lệ byte và request theo server | Scapy, wrk |
| Throughput | So sánh băng thông qua VIP với đường trực tiếp | iPerf3 |
| Latency | So sánh RTT **TCP SYN** qua VIP với baseline; không dùng ICMP ping để kết luận latency NAT TCP | hping3 (TCP SYN), Scapy |
| RPS | Tải HTTP nhiều kết nối đồng thời | wrk |
| Failover | Tắt server giữa lúc có tải, đo thời gian phát hiện, thời gian cập nhật, thời gian khôi phục quan sát từ phía client và số request lỗi | Log controller, wrk |

Lưu ý khi viết báo cáo: bmv2 là switch phần mềm nên không đạt line-rate thật. Hãy trình bày số liệu throughput và latency như so sánh tương đối, và nêu rõ giới hạn này.

### Kiểm thử bắt buộc

1. NAT hai chiều: VIP:80 → DIP:8080, chiều về DIP:8080 → VIP:80; xác minh checksum với HTTP payload và TCP options.
2. Flow consistency: nhiều gói cùng 5-tuple không đổi backend khi cấu hình ổn định.
3. Phân phối tải: ít nhất 1.000 kết nối độc lập.
4. Backend failure: tắt một server khi có tải, luồng mới tránh server DOWN.
5. Backend recovery: bật lại server, health check đánh dấu UP nhưng không tự rebalance; luồng qua server khỏe tiếp tục hoạt động.
6. Truy cập trực tiếp DIP:8080 bị chặn, trực tiếp DIP:80 không bị SNAT.
7. Gói IPv4 checksum lỗi, IPv4 options, fragmentation, TTL, `totalLen`/`dataOffset` sai, parser error bị loại đúng lý do; **TCP checksum sai** phải được giữ nguyên tình trạng lỗi sau NAT (không tự sửa thành đúng). Switch MVP **chưa thực thi drop theo TCP checksum đầu vào**; nếu yêu cầu drop phải thiết kế bộ xác minh độc lập và kiểm chứng với padding.
8. Controller Write/Read reconciliation, partial update failure, restart và trạng thái DEGRADED được kiểm tra.
9. TCP source port 8080 từ host không phải backend không bị SNAT; tránh phân loại nhầm chỉ dựa trên port.
10. ICMP tới VIP bị drop khi **không có route VIP** trong `ipv4_forward_tbl`; nếu route VIP được cấu hình thì hành vi thay đổi, nên phải xác minh bảng thực tế.
11. ARP đến switch P4 bị drop vì parser không tạo IPv4 hợp lệ; các host vẫn gửi TCP tới VIP nhờ **ARP tĩnh**, không phải cơ chế ARP responder.
12. Health check trả HTTP 503 khi data process 8080 chết dù endpoint cổng 80 vẫn sống; controller chỉ xác nhận UP trên HTTP 200.
13. TCP checksum: pcap các gói SYN ngắn có Ethernet padding, TCP options và payload vài MB; xác nhận incremental update đúng, gói cố ý sai checksum không bị biến thành đúng.
14. IPv4 `totalLen+14 > packet_length` bị drop; Ethernet padding dư là hợp lệ và không được làm sai checksum TCP.

## 5. Cấu trúc mã nguồn và báo cáo

### Mã nguồn

- p4src/: load\_balancer.p4
- controller/: controller.py, health\_check.py, p4runtime\_lib/
- topo/: topology.py, start\_servers.sh, static_arp.sh (data:8080, health:80, probe host)
- tests/: scapy\_tests.py, consistency\_test.py, nat_isolation_test.py, malformed_test.py, failover_test.py
- bench/: run\_iperf.sh, run\_wrk.sh, plot.py
- docs/: báo cáo và sơ đồ

### Mục lục báo cáo

1. Giới thiệu và mục tiêu
2. Cơ sở lý thuyết
3. Thiết kế hệ thống (kiến trúc, dataflow, match-action tables, thuật toán)
4. Cài đặt (Data Plane, Control Plane, health check)
5. Thực nghiệm và đánh giá
6. Hạn chế và hướng phát triển

## 6. Kịch bản demo (5 đến 7 phút)

1. Giới thiệu sơ đồ topology và VIP.
2. Chạy nhiều client truy cập HTTP tới VIP, hiển thị counter phân phối giữa các server.
3. Mở Wireshark ở hai phía switch để cho thấy IP/MAC bị ghi đè đúng.
4. Chứng minh per-flow consistency bằng một kết nối kéo dài luôn về cùng một server.
5. Failover: tắt một server, controller ghi log phát hiện lỗi, bucket được chia lại, lưu lượng mới chuyển sang server còn sống, kết nối của các server khác không đứt.
6. Bật lại server, cho thấy health check đánh dấu UP; bucket chỉ được trả lại khi rebalance chủ động.

## 7. Rủi ro và cách phòng

| Rủi ro | Cách phòng |
| --- | --- |
| Sai checksum IP/TCP sau khi ghi đè | IPv4 checksum tính lại do TTL; TCP dùng incremental update chỉ với NAT; pcap SYN có padding và payload; tắt checksum offload trên host |
| TCP checksum đầu vào sai | Không được âm thầm sửa thành hợp lệ; test gói lỗi trước/sau NAT; ghi rõ MVP chưa drop TCP checksum sai |
| Health cổng 80 còn sống khi data 8080 chết | `/health` phải kiểm tra HTTP thật tại `127.0.0.1:8080/`; chỉ trả 200 khi data sẵn sàng, ngược lại 503 |
| Thiếu ARP hoặc sai MAC | Dùng ARP tĩnh, kiểm tra bảng ARP trước khi chạy |
| Chiều về SNAT sai hoặc bỏ sót | Match ingress_port + DIP + TCP source 8080; chặn direct DIP:8080; pcap 2 chiều |
| bmv2 chậm, số liệu không đạt line-rate | Đo ở mức tải vừa phải, nêu rõ giới hạn trong báo cáo |
| Failover làm đứt kết nối của server chết | Ghi nhận là hạn chế; connection table là hướng cải tiến |
| Trượt tiến độ | Thứ tự ưu tiên: NAT, hash, failover, đo đạc, báo cáo. Phần mở rộng làm sau cùng |

## 7.1. Tiêu chí nghiệm thu theo mốc (go/no-go)

| Mốc | Bằng chứng phải có | Quyết định |
| --- | --- | --- |
| Ngày 2 | Trace hai chiều, ARP, port map cố định, không có đường bypass switch | Chưa PASS thì chưa làm NAT |
| Ngày 4 | Biên dịch p4c thành công, HTTP VIP payload lớn, DIP:8080 bị chặn, DIP:80 không SNAT, health trả 503 khi data chết, pcap SYN padding/TCP options/checksum; không sửa gói TCP checksum sai thành đúng | Chưa PASS thì chưa làm Controller failover |
| Ngày 5 | P4Runtime nạp đủ 4 bảng, read-back đối chiếu, counters đọc được | Chưa PASS thì chưa chạy benchmark |
| Ngày 7 | Regression tests PASS, manifest và README tái lập được | Chỉ khi PASS mới chuyển sang đo |
| Ngày 10 | 5–10 lần failover với 4 timestamp, lỗi HTTP và thống kê | Chỉ kết luận dựa trên log/pcap thực tế |

Các lệnh `p4c`, BMv2, P4Runtime, Mininet và công cụ đo phải được chạy trong VM thực nghiệm. Tài liệu này là thiết kế, không phải biên bản chứng minh đã chạy thành công.

## 8. Tiêu chí hoàn thành

- curl tới VIP luôn nhận phản hồi từ một trong ba server, phân phối tương đối đều.
- Với mapping không đổi, cùng 5-tuple được chuyển tới cùng backend. Khi backend DOWN hoặc rebalance, kết nối bị ảnh hưởng có thể đứt; không cam kết giữ TCP session xuyên failover.
- Tắt một server, lưu lượng mới không còn vào server đó sau thời gian phát hiện (đo được).
- Có bảng số liệu và biểu đồ cho mọi chỉ số ở mục 4.
- Báo cáo đủ các mục ở mục 5 và có đánh giá hạn chế.
- Demo chạy trọn vẹn ít nhất một lần tập thử trước ngày nộp.


## Phụ lục: Lưu ý triển khai sau chỉnh sửa

- Mã tham chiếu đồng bộ: `load_balancer_updated.p4` (4 bảng, không có `backend_sources`, không có `via_vip`).
- Điều kiện `std.packet_length` gồm Ethernet header 14 byte trong topology **không VLAN**. Không mặc nhiên dùng kiểm tra này cho VLAN, jumbo frame hoặc target khác khi chưa điều chỉnh.
- `reverse_nat` được coi là match tin cậy chỉ khi gói đến đúng cổng vật lý của backend được cấu hình và backend không phát sinh lưu lượng ngoài chính sách từ TCP source port 8080. Không phải stateful NAT tổng quát.
- Incremental TCP checksum bảo toàn trạng thái lỗi của checksum cũ về mặt toán học, nhưng **không thay thế bộ kiểm tra TCP checksum độc lập**. Không tuyên bố đã xác thực TCP checksum đầu vào.
- `p4c`, BMv2, P4Runtime, Mininet và thực nghiệm pcap hiện **chưa chạy trong phiên chỉnh sửa này**; tất cả các mốc PASS là yêu cầu nghiệm thu, không phải kết quả đã có.
