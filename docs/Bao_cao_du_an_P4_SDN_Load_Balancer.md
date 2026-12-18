# ĐẠI HỌC QUỐC GIA THÀNH PHỐ HỒ CHÍ MINH
# TRƯỜNG ĐẠI HỌC CÔNG NGHỆ THÔNG TIN
## KHOA MẠNG MÁY TÍNH VÀ TRUYỀN THÔNG

---

# BÁO CÁO ĐỒ ÁN MÔN HỌC
# THIẾT KẾ, TRIỂN KHAI VÀ ĐÁNH GIÁ BỘ CÂN BẰNG TẢI LỚP 4 TRÊN NỀN TẢNG P4/SDN
## Cân bằng tải TCP lớp 4 bằng P4_16, BMv2 và P4Runtime trong môi trường Mininet

*Học phần: Công nghệ mạng khả lập trình*

### Thông tin sinh viên thực hiện

| Thông tin | Chi tiết |
| :--- | :--- |
| **Sinh viên thực hiện** | Phạm Hùng Cường |
| **MSSV** | 23520206 |
| **Email** | 23520206@gm.uit.edu.vn |
| **Khoa** | Mạng máy tính và Truyền thông |
| **Kho mã nguồn** | `https://github.com/CuongUIT-ATTT/CNMKLT-project` (nhánh `main`, commit `03966f1`) |
| **Ngày hoàn thành** | 18/12/2026 |

*Thành phố Hồ Chí Minh, tháng 12 năm 2026*

## MỤC LỤC

- **TÓM TẮT**
- **DANH MỤC TỪ VIẾT TẮT**
- **PHẦN 1. GIỚI THIỆU – ĐẶT VẤN ĐỀ**
  - 1.1. Bối cảnh và động lực nghiên cứu
  - 1.2. Phát biểu bài toán và yêu cầu kỹ thuật
  - 1.3. Mục tiêu, phạm vi và kỷ luật kiểm thử
  - 1.4. Cơ sở lý thuyết và công nghệ nền tảng
  - 1.5. Môi trường phần cứng, phần mềm và công cụ thực nghiệm
  - 1.6. Quy ước 6 trạng thái đánh giá và thiết kế 5 kịch bản kiểm thử (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`)
- **PHẦN 2. TRIỂN KHAI**
  - 2.1. Kiến trúc tổng thể và quy hoạch topology mạng thực nghiệm
  - 2.2. Quy trình triển khai chi tiết theo từng bước (Bước 1 đến Bước 5)
  - 2.3. Phân tích chuyên sâu các cơ chế và vấn đề kỹ thuật theo 6 chiều
- **PHẦN 3. KẾT QUẢ THỰC NGHIỆM**
  - 3.1. Ma trận kiểm chứng đa lớp
  - 3.2. Kết quả `TC01` — Cân bằng tải bậc thang `1.000 → 10.000 RPS`
  - 3.3. Kết quả `TC01b` — Thực nghiệm cô lập nút cổ chai (`C epoll + bmv2-opt`)
  - 3.4. Kết quả `TC02` — Chịu lỗi `s2` và phục hồi có bảo vệ kết nối mẫu
  - 3.5. Kết quả `TC03` — Hạ toàn bộ ba máy chủ backend (`fail-closed`)
  - 3.6. Kết quả `TC04` — Mở rộng ngang thêm máy chủ `s4`
  - 3.7. Bảng tổng hợp kết quả 5 kịch bản thực nghiệm
  - 3.8. Bảng đối chiếu mã băm toàn vẹn (`SHA-256`) các tệp biên dịch và bằng chứng
  - 3.9. Đối chiếu mục tiêu thực tế và danh mục hạng mục `NOT VERIFIED` / `NOT RUN`
- **PHẦN 4. KẾT LUẬN VÀ HƯỚNG PHÁT TRIỂN**
  - 4.1. Tổng kết kết quả và mức độ hoàn thành
  - 4.2. Hạn chế còn tồn tại
  - 4.3. Đề xuất hướng cải tiến và phát triển kiến trúc
- **TÀI LIỆU THAM KHẢO**
- **PHỤ LỤC: CHECKLIST 12 TIÊU CHUẨN NGHIỆM THU**

---

## TÓM TẮT

Báo cáo trình bày quá trình thiết kế, triển khai và đánh giá thực nghiệm một **bộ cân bằng tải lớp 4 (Layer-4 Load Balancer)** theo kiến trúc mạng định nghĩa bằng phần mềm (SDN) sử dụng ngôn ngữ mặt phẳng dữ liệu `P4_16`, bộ chuyển mạch phần mềm tham chiếu `BMv2` (`simple_switch_grpc`) và giao thức điều khiển `P4Runtime` trong môi trường mô phỏng `Mininet`. Hệ thống tiếp nhận lưu lượng TCP từ các máy khách tới địa chỉ dịch vụ ảo duy nhất (`VIP 10.0.0.100:80`), ánh xạ 5-tuple TCP qua hàm băm `CRC16-ARC mod 192` xuống bảng 192 bucket, thực hiện dịch địa chỉ đích (DNAT) sang cụm máy chủ thực (`10.0.0.11–14:8080`) kèm cập nhật checksum TCP tăng dần theo chuẩn RFC 1624, khôi phục địa chỉ VIP ở chiều phản hồi (Reverse SNAT) và ngăn chặn mọi kết nối đi trực tiếp vào cổng dữ liệu `:8080` của máy chủ thực.

Ở mặt phẳng điều khiển, bộ điều khiển Python thực hiện giám sát sức khỏe định kỳ (`GET /health`), lập kế hoạch phân bổ bucket chọn lọc để giảm tối đa số luồng bị ảnh hưởng khi có sự cố hoặc mở rộng ngang, đồng thời thực thi đồng bộ trạng thái đích (`desired-state reconciliation`) có xác nhận đọc lại chính xác (`exact readback`) qua `P4Runtime`. Toàn bộ hệ thống được kiểm chứng bằng 181 kiểm thử đơn vị (`181/181 PASS`) và 5 kịch bản thực nghiệm chạy thật trong Mininet/BMv2:

1. **`TC01` (Bậc tải `1.000`–`10.000 RPS`, cấu hình Python + BMv2 mặc định):** Hàm băm chia tải đều giữa `s1`, `s2`, `s3` (độ lệch tối đa `0,28`–`4,32` điểm phần trăm), nhưng toàn bộ `10/10` nấc không đạt ngưỡng phát mục tiêu (`FAIL` — trạng thái runner `NOT_REACHED`), tốc độ thực phát bị chặn ở `610`–`645 RPS` và đỉnh HTTP 200 đạt `326,33 RPS`.
2. **`TC01b` (Thực nghiệm cô lập nút cổ chai trên cùng tệp biên dịch `load_balancer.json` nguyên bản):** Giữ nguyên tuyệt đối mã P4 và `load_balancer.json` (`SHA-256: 559cf063...`), thay harness Python bằng C `epoll` (hiệu chuẩn loopback đạt `10.000,0 RPS`, `p99 = 0,34 ms`, `0` lỗi) và biên dịch BMv2 tối ưu tắt logging macros (`bmv2-opt`, `3,8 MB` so với `86 MB`). Hệ thống đạt **`PARTIAL`**: **`PASS` liên tiếp 8 nấc từ `200` đến `2.000 RPS`** (`0` lỗi, `p99 = 0,63 ms` tại `1.000 RPS` — giảm `2.388×`), đỉnh **`2.942,67` HTTP 200/giây** (`9,02×` so với `TC01`), độ lệch tỷ trọng `1k–10k` chỉ `0,30`–`1,62` điểm phần trăm, `0` `ListenDrops` trước khi CPU userspace BMv2 bão hòa ở `157,7%` từ mức `3.000 RPS`.
3. **`TC02` (Hạ `s2` và phục hồi có bảo vệ kết nối mẫu — `PASS`):** Khi `s2` dừng, phát hiện trong `1.040,97 ms` và chuyển đúng `64/192` bucket trong `38,96 ms` (giữ nguyên `128` bucket của `s1`/`s3`, `0` gói tới `s2`). Khi `s2` phục hồi, bảng ghim 5-tuple `flow_pin` bảo vệ trọn vẹn 2 kết nối TCP mẫu đang gửi dở yêu cầu trên `s1` và `s3` hoàn tất `6/6` HTTP 200 với `0` reconnect và `0` retransmit phía client, trong khi luồng mới quay lại `s2` (`13/48` luồng).
4. **`TC03` (Hạ toàn bộ 3 backend — `fail-closed`, `PASS`):** Bộ điều khiển nạp và xác nhận đọc lại đủ `192/192` luật `drop_default`; bắt gói PCAP đồng thời 4 cổng xác nhận `3/3` gói thử đi vào switch (`lb-eth1`), `0` gói thoát ra cả 3 cổng backend (`lb-eth5/6/7`) và `0` HTTP 200.
5. **`TC04` (Mở rộng ngang thêm `s4` — `PASS`):** Nạp trước 3 luật tiên quyết (`208` mục), xác minh health `3/3` và rút kết nối cũ trước cutover; chuyển đúng `48/192` bucket (`16` từ mỗi `s1`, `s2`, `s3`), giữ nguyên `144` bucket để đạt `48/48/48/48`; `48/48` luồng mới phân bố đủ 4 máy chủ (`s4` nhận `12/48`) và PCAP xác nhận NAT 2 chiều đúng trên cùng luồng (`c1:33203`).

**Từ khóa:** `P4_16`; `P4Runtime`; `BMv2`; `Mininet`; cân bằng tải lớp 4; `CRC16-ARC`; DNAT; Reverse SNAT; RFC 1624; `flow_pin`; `fail-closed`; `scale-out`.

---

## DANH MỤC TỪ VIẾT TẮT

| Ký hiệu | Thuật ngữ tiếng Anh | Diễn giải |
| :--- | :--- | :--- |
| **ARP** | Address Resolution Protocol | Giao thức phân giải địa chỉ IP sang địa chỉ MAC. |
| **BMv2** | Behavioral Model version 2 | Bộ chuyển mạch phần mềm tham chiếu thực thi chương trình `P4_16`. |
| **CRC16-ARC** | Cyclic Redundancy Check 16-bit (ARC) | Thuật toán băm 16-bit ánh xạ 5-tuple TCP vào không gian 192 bucket. |
| **DIP** | Direct IP | Địa chỉ IP thực của máy chủ backend. |
| **DNAT** | Destination Network Address Translation | Biến đổi địa chỉ/cổng đích từ VIP sang DIP theo chiều yêu cầu. |
| **L4** | Layer 4 (Transport Layer) | Tầng giao vận (TCP/UDP) trong mô hình OSI. |
| **LPM** | Longest Prefix Match | Cơ chế tra cứu bảng theo tiền tố địa chỉ dài nhất. |
| **P4Info** | P4 Control Plane Interface Metadata | Lược đồ mô tả bảng, khóa khớp và hành động giữa control plane và data plane. |
| **PCAP** | Packet Capture | Tệp lưu vết gói tin mạng thu thập bằng `tcpdump`. |
| **RPS** | Requests Per Second | Số yêu cầu HTTP trên mỗi giây. |
| **SDN** | Software-Defined Networking | Kiến trúc mạng tách biệt mặt phẳng điều khiển và mặt phẳng dữ liệu. |
| **SNAT** | Source Network Address Translation | Biến đổi địa chỉ/cổng nguồn từ DIP về VIP ở chiều phản hồi (Reverse SNAT). |
| **VIP** | Virtual IP | Địa chỉ dịch vụ ảo duy nhất mà máy khách kết nối tới. |

---

# PHẦN 1. GIỚI THIỆU – ĐẶT VẤN ĐỀ

## 1.1. Bối cảnh và động lực nghiên cứu

Trong các hệ thống dịch vụ mạng hiện đại, bộ cân bằng tải lớp 4 (Layer-4 Load Balancer) giữ vai trò trung tâm trong việc phân phối kết nối TCP từ một địa chỉ truy cập ảo duy nhất (Virtual IP — VIP) sang nhiều máy chủ thực (Direct IP — DIP), giúp tăng khả năng mở rộng theo chiều ngang và duy trì tính sẵn sàng khi có máy chủ gặp sự cố. Tuy nhiên, các bộ cân bằng tải phần mềm truyền thống chạy trên hệ điều hành đa dụng phải trả giá bằng chi phí chuyển ngữ cảnh và ngăn xếp mạng nhân hệ điều hành, trong khi các thiết bị cân bằng tải phần cứng chuyên dụng có chi phí đầu tư cao và khó tùy biến logic xử lý gói tin.

Sự ra đời của kiến trúc SDN thế hệ mới kết hợp ngôn ngữ lập trình mặt phẳng dữ liệu **`P4_16`** [1], [2] và giao thức **`P4Runtime`** [3] cho phép lập trình trực tiếp toàn bộ quy trình xử lý gói tin ngay tại switch: từ parser, kiểm tra hợp lệ tiêu đề, băm phân tải, dịch địa chỉ hai chiều cho tới thực thi chính sách an toàn và đếm thống kê [4]. Nghiên cứu, hiện thực và đánh giá định lượng một bộ cân bằng tải L4 hoàn chỉnh trên nền tảng P4/SDN giúp kiểm chứng trực tiếp nguyên lý phối hợp giữa data plane khả lập trình và control plane tập trung.

## 1.2. Phát biểu bài toán và yêu cầu kỹ thuật

Hệ thống cần xây dựng là một bộ cân bằng tải TCP lớp 4 đáp ứng đồng thời bốn yêu cầu cốt lõi:

1. **Phân phối tải nhất quán qua VIP và NAT hai chiều chuẩn RFC 1624:** Tiếp nhận kết nối TCP hướng tới `VIP 10.0.0.100:80`, tính hàm băm `CRC16-ARC(5-tuple) mod 192` để chọn backend, thực hiện DNAT sang `DIP:8080` ở chiều đi và Reverse SNAT khôi phục `VIP:80` ở chiều về, bảo đảm checksum IPv4 và TCP luôn chính xác mà không làm sai lệch gói tin lỗi nguyên bản.
2. **Ngăn chặn truy cập vượt mặt máy chủ thực:** Cưỡng chế mọi lưu lượng dữ liệu phải đi qua VIP; mọi gói TCP gửi trực tiếp từ client tới cổng dữ liệu `DIP:8080` phải bị switch loại bỏ tại cửa vào, trong khi lưu lượng kiểm tra sức khỏe tới `DIP:80` vẫn được chuyển tiếp bình thường.
3. **Chịu lỗi tối thiểu xáo trộn và bảo vệ phiên TCP khi khôi phục:** Định kỳ kiểm tra sức khỏe backend có chống dao động; khi một máy chủ ngừng hoạt động, chỉ tính lại đúng `64/192` bucket của máy chủ đó và giữ nguyên hoàn toàn `128` bucket của các máy chủ sống sót. Khi máy chủ phục hồi, hỗ trợ bảng ghim 5-tuple chính xác (`flow_pin`) để các kết nối TCP mẫu đang truyền dở trên máy chủ sống sót không bị ngắt kết nối khi trả bucket về máy chủ cũ.
4. **Đóng an toàn khi toàn cụm lỗi và hỗ trợ mở rộng ngang:** Khi toàn bộ backend ngừng hoạt động, switch phải thả toàn bộ lưu lượng tới VIP (`192/192` luật `drop_default`, hành vi `fail-closed`). Khi bổ sung backend thứ tư (`s4`), hệ thống phải kiểm tra sức khỏe, nạp trước luật định tuyến/NAT và chỉ dịch chuyển đúng `1/4` bảng (`48/192` bucket, giữ nguyên `144` bucket) để đạt tỷ lệ `48/48/48/48`.

## 1.3. Mục tiêu, phạm vi và kỷ luật kiểm thử

- **Mục tiêu thực hiện:**
  1. Thiết kế, biên dịch và xác thực pipeline `P4_16` (bản tiêu chuẩn 4 bảng `p4src/load_balancer.p4` và bản 5 bảng có `flow_pin` `p4src/load_balancer_case2.p4`).
  2. Hiện thực bộ điều khiển `P4Runtime` theo cơ chế đồng bộ trạng thái đích có xác nhận đọc lại chính xác, tích hợp giám sát sức khỏe, bảo vệ luồng khi phục hồi và mở rộng ngang.
  3. Tổ chức thực nghiệm khách quan trọn vẹn 5 kịch bản (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`) trong môi trường Mininet/BMv2, phân tách rõ ràng giữa tính đúng đắn của thuật toán P4 và giới hạn hiệu năng của switch phần mềm BMv2.
- **Phạm vi và kỷ luật kiểm thử:**
  - Mọi kịch bản chỉ phát lưu lượng từ các namespace client Mininet (`c1`, `c2`, `c3`) tới địa chỉ VIP cô lập `10.0.0.100:80`; tuyệt đối không phát tải vào bất kỳ dịch vụ mạng LAN hay máy chủ sản xuất nào.
  - Mỗi phiên thực nghiệm bắt buộc qua quy trình hai pha: kiểm tra tiền điều kiện (`--preflight-only`) rồi mới cho phép chạy runtime (`--operator-approved-runtime`), sau mỗi kịch bản bắt buộc dọn sạch và xác minh `0` tiến trình/giao diện mạng tồn dư.
  - Topology dùng ARP tĩnh (gói ARP tới switch bị loại bỏ có chủ ý vì pipeline chỉ xử lý IPv4). Không suy diễn hiệu năng trên phần cứng ASIC từ số đo trên BMv2 CPU 2 lõi, và không mở rộng kết luận bảo vệ 2 kết nối mẫu ở `TC02` thành bộ theo dõi trạng thái kết nối (conntrack) tổng quát.

## 1.4. Cơ sở lý thuyết và công nghệ nền tảng

### 1.4.1. Cân bằng tải L4 và bảng gián tiếp 192 bucket

Đối với giao thức TCP, toàn bộ gói tin của một phiên kết nối phải đi về cùng một backend (tính nhất quán luồng — *flow affinity*). Nếu dùng công thức trực tiếp `hash % N`, mỗi khi số backend `N` thay đổi sẽ gây xáo trộn phần lớn kết nối đang chạy. Đồ án sử dụng bảng gián tiếp kích thước cố định `NUM_BUCKETS = 192` lấy cảm hứng từ nguyên lý bảng tra cứu cố định của Maglev [5]:

```text
bucket = CRC16-ARC(srcIP, dstIP, protocol, srcPort, dstPort) mod 192
```

Vì `192` chia hết cho `2`, `3` và `4` (`192 = 64 x 3 = 96 x 2 = 48 x 4`):
- Trạng thái 3 backend chia đều tuyệt đối `64 / 64 / 64`.
- Khi 1 backend dừng, chỉ cập nhật `64` bucket (`32` sang mỗi máy chủ còn lại thành `96 / 0 / 96`), giữ nguyên `128` bucket.
- Khi mở rộng lên 4 backend, chỉ chuyển `16` bucket từ mỗi máy chủ cũ (`48` bucket đổi), giữ nguyên `144` bucket để đạt `48 / 48 / 48 / 48`.

### 1.4.2. Kiến trúc `P4_16` / `v1model` và giao thức `P4Runtime`

Trong mô hình `v1model` thực thi trên `BMv2` (`simple_switch_grpc`) [6], mỗi gói tin đi tuần tự qua 6 khối: `MyParser` (Ethernet → IPv4 → TCP), `MyVerifyChecksum` (kiểm tra checksum IPv4 đầu vào), `MyIngress` (kiểm tra hợp lệ, tra bảng match-action, băm, NAT, quyết định cổng ra hoặc thả gói), `MyEgress`, `MyComputeChecksum` (tính lại checksum IPv4) và `MyDeparser`.

Mặt phẳng điều khiển giao tiếp với switch qua `P4Runtime` gRPC [3] bằng hai cơ chế an toàn: (i) bầu chọn quyền chủ (`Mastership Arbitration` với `election_id > 0` trên `StreamChannel`) trước khi ghi bảng; và (ii) đồng bộ trạng thái đích (`Desired-State Reconciliation`): đọc trạng thái hiện có (`ReadRequest`), tính tập thay đổi tối thiểu (`INSERT`/`MODIFY`/`DELETE`), ghi theo thứ tự phụ thuộc an toàn, sau đó đọc lại (`Exact Readback`) để đối chiếu khớp từng mục.

### 1.4.3. Cập nhật checksum TCP tăng dần theo RFC 1624

Khi DNAT đổi `(VIP:80 → DIP:8080)` hoặc Reverse SNAT đổi `(DIP:8080 → VIP:80)`, tiêu đề giả và tiêu đề TCP thay đổi nên phải cập nhật `hdr.tcp.checksum`. Thay vì tính lại trên toàn bộ payload (tốn chi phí và có thể vô tình hợp lệ hóa gói bị hỏng checksum từ trước), đồ án hiện thực công thức cập nhật bù 1 tăng dần RFC 1624 [7]:

```text
HC' = ~(~HC + ~m_old_hi + ~m_old_lo + ~port_old + m_new_hi + m_new_lo + port_new)
```

Phép tính chỉ cộng 7 từ 16-bit kèm gập bit nhớ (end-around carry), chạy trong thời gian hằng số `O(1)` và bảo toàn nguyên trạng tính đúng/sai ban đầu của checksum gói tin.

## 1.5. Môi trường phần cứng, phần mềm và công cụ thực nghiệm

Toàn bộ quá trình biên dịch, kiểm thử đơn vị và thực nghiệm runtime được chạy trực tiếp trên máy chủ lab Ubuntu cô lập với cấu hình ghi nhận thực tế như sau:

| Thành phần | Thông số thực tế ghi nhận |
| :--- | :--- |
| **Bộ vi xử lý (CPU)** | `Intel(R) Core(TM) i5-6200U CPU @ 2.30GHz` (2 lõi vật lý, 4 luồng, `x86_64`) |
| **Bộ nhớ (RAM)** | `7,1 GiB` |
| **Hệ điều hành / Nhân Linux** | `Ubuntu 26.04.1 LTS` — nhân `Linux 7.0.0-48-generic x86_64` |
| **Trình biên dịch P4** | `p4c-bm2-ss` phiên bản `1.2.5.6` |
| **Bộ chuyển mạch BMv2** | `simple_switch_grpc` `1.15.0-c0ff3aba`: bản gốc `86 MB` (`-g -O2`, bật logging macros) dùng cho `TC01`, `TC02`, `TC03`, `TC04` và đối chứng trung gian `TC01b`; bản tối ưu `bmv2-opt` `3,8 MB` (`-O3 -march=native -DNDEBUG --disable-logging-macros --disable-elogger`) dùng cho đối chứng tối ưu `TC01b` |
| **Giả lập mạng & Python** | `Mininet 2.3.0`, `Python 3.14.4`, `pytest 8.4.2`, `gcc` (biên dịch `-O2 -Wall -Wextra`) |
| **Công cụ đo tải & phân tích gói** | `tcpdump`, `scapy`, `curl 8.18.0`, bộ đo C `epoll` (`tc1b-fast-client` `31 KB`, `tc1b-fast-backend` `17 KB`) |

## 1.6. Quy ước 6 trạng thái đánh giá và thiết kế 5 kịch bản kiểm thử

Báo cáo áp dụng nghiêm ngặt thang đánh giá học thuật 6 trạng thái:

| Trạng thái | Ý nghĩa đánh giá |
| :---: | :--- |
| **`PASS`** | Đã thực thi kiểm thử thật và có bằng chứng trực tiếp đạt đủ toàn bộ tiêu chí. |
| **`FAIL`** | Đã thực thi kiểm thử thật nhưng kết quả không đạt tiêu chí yêu cầu (bao gồm các mức tải `NOT_REACHED` không đạt ngưỡng phát). |
| **`PARTIAL`** | Chỉ hoàn thành một phần phạm vi kiểm thử; bắt buộc nêu rõ phần đạt và phần vượt ngưỡng. |
| **`NOT VERIFIED`** | Chưa đủ bằng chứng thực nghiệm trực tiếp để khẳng định thuộc tính được nêu. |
| **`BLOCKED`** | Không thể thực thi do rào cản kỹ thuật hoặc điều kiện tiên quyết khách quan. |
| **`NOT RUN`** | Chưa tiến hành thực thi kiểm thử. |

Hệ thống được đánh giá thông qua **5 kịch bản thực nghiệm độc lập** (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`):

| Kịch bản | Mục tiêu kiểm chứng | Điều kiện đạt (`PASS`) |
| :---: | :--- | :--- |
| **`TC01`** | Đo tải bậc thang `1.000 → 10.000 RPS` (`+1.000/nấc`, `3s/nấc`, `Connection: close`, không retry) với harness Python + BMv2 gốc. | Đạt ≥ `98%` tải mục tiêu ghi vào TCP, ≥ `99,9%` HTTP 200 thành công và độ lệch tỷ trọng mỗi backend ≤ `10 pp` so với `33,33%`. |
| **`TC01b`** | Cô lập nút cổ chai của `TC01` trên **cùng bit-for-bit `load_balancer.json`**, dùng harness C `epoll` (`listen(4096)`, `WORKER_LIMIT=2.048`/client) kết hợp BMv2 gốc và `bmv2-opt` trên dải `200 → 10.000 RPS`. | Hiệu chuẩn loopback đạt `10.000 RPS` (`0` lỗi); đo rõ ngưỡng `PASS`, đỉnh thông lượng, độ trễ `p99`, CPU BMv2/backend, `ListenDrops` và `SYN Retrans`. |
| **`TC02`** | Hạ riêng `s2` (failover), giữ 2 kết nối TCP mẫu đang gửi dở yêu cầu trên `s1`/`s3` đi xuyên qua thời điểm đưa `s2` quay lại (`flow_pin`). | Failover chỉ đổi `64` / giữ `128` bucket (`0` gói về `s2`); khi failback, cả 2 socket ghim hoàn tất `6/6` HTTP 200 (`0` reconnect, `0` tăng `TCP_INFO` retrans) và luồng mới đến được `s2`. |
| **`TC03`** | Hạ đồng thời cả 3 backend `s1`, `s2`, `s3` (kiểm chứng đóng an toàn `fail-closed`). | Health check chuyển `DOWN`, đọc lại `192/192` luật `drop_default`, PCAP xác nhận `3` gói vào `lb-eth1`, `0/0/0` gói ra `lb-eth5/6/7` và `0` HTTP 200. |
| **`TC04`** | Mở rộng ngang thêm máy chủ `s4` trên topology 8 cổng (`lb-eth8`). | Xác minh health `3/3`, nạp `208` mục tiên quyết và drain kết nối cũ trước cutover; đổi đúng `48` / giữ `144` bucket (`48×4`); `s4` nhận luồng qua VIP và PCAP chứng minh NAT 2 chiều đúng. |

---

# PHẦN 2. TRIỂN KHAI

## 2.1. Kiến trúc tổng thể và quy hoạch topology mạng thực nghiệm

Kiến trúc hệ thống tách biệt hoàn toàn giữa mặt phẳng điều khiển (`Python P4Runtime`) và mặt phẳng dữ liệu (`BMv2 simple_switch_grpc` chạy chương trình `P4_16`), giao tiếp qua kênh gRPC cục bộ `127.0.0.1:50051` (`device_id = 1`):

```text
+-----------------------------------------------------------------------------+
|                    MAT PHANG DIEU KHIEN (Python P4Runtime)                  |
|  [HealthStateMachine] ---> [DesiredState + RecoveryPin] ---> [Reconciler]   |
|  (500ms, 3x DOWN/UP)       (192 buckets + flow_pin)         (Mastership +   |
|                                                              Exact Readback)|
+--------------------------------------+--------------------------------------+
                                       | P4Runtime gRPC (127.0.0.1:50051)
                                       v
+------------------+     +-------------------------------------+     +------------------+
|  CLIENTS & PROBE |     |     P4 SWITCH BMv2 (lb · v1model)   |     | BACKEND SERVERS  |
|                  |     |         VIP: 10.0.0.100:80          |     | Data:8080 Hlth:80|
| c1 10.0.0.1 (p1) |---->| MyParser -> Hop le IPv4/TCP         |---->| s1 10.0.0.11 (p5)|
| c2 10.0.0.2 (p2) |---->|  1. backend_ips (chan :8080 thang)  |---->| s2 10.0.0.12 (p6)|
| c3 10.0.0.3 (p3) |---->|  2. flow_pin (ghim 5-tuple · TC02)  |---->| s3 10.0.0.13 (p7)|
|                  |     |  3. bucket_to_server (192 · DNAT)   |---->| s4 10.0.0.14 (p8)|
| probe .50   (p4) |---->|  4. reverse_nat (Reverse SNAT)      |     |    (mo rong TC04)|
|                  |<----|  5. ipv4_forward_tbl (LPM /32)      |<----|                  |
+------------------+     +-------------------------------------+     +------------------+
```

*Hình 2.1. Sơ đồ kiến trúc tổng thể hệ thống cân bằng tải lớp 4 trên nền tảng P4/SDN.*

**Bảng 2.1. Quy hoạch địa chỉ IP, MAC tĩnh, cổng switch và dịch vụ trong topology thực nghiệm**

| Nút mạng | Vai trò | Cổng switch `lb` | Địa chỉ IP | Địa chỉ MAC tĩnh | Dịch vụ đảm nhiệm |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `c1` | Client 1 | 1 (`lb-eth1`) | `10.0.0.1/24` | `02:00:00:00:00:01` | Phát lưu lượng kiểm thử tới VIP |
| `c2` | Client 2 | 2 (`lb-eth2`) | `10.0.0.2/24` | `02:00:00:00:00:02` | Phát lưu lượng kiểm thử tới VIP |
| `c3` | Client 3 | 3 (`lb-eth3`) | `10.0.0.3/24` | `02:00:00:00:00:03` | Phát lưu lượng kiểm thử tới VIP |
| `probe` | Health Probe | 4 (`lb-eth4`) | `10.0.0.50/24` | `02:00:00:00:00:50` | Gửi `GET /health` kiểm tra các backend |
| `s1` | Backend 1 | 5 (`lb-eth5`) | `10.0.0.11/24` | `02:00:00:00:00:11` | Data HTTP `:8080`, Health HTTP `:80` |
| `s2` | Backend 2 | 6 (`lb-eth6`) | `10.0.0.12/24` | `02:00:00:00:00:12` | Data HTTP `:8080`, Health HTTP `:80` |
| `s3` | Backend 3 | 7 (`lb-eth7`) | `10.0.0.13/24` | `02:00:00:00:00:13` | Data HTTP `:8080`, Health HTTP `:80` |
| `s4` | Backend 4 (`TC04`) | 8 (`lb-eth8`) | `10.0.0.14/24` | `02:00:00:00:00:14` | Data HTTP `:8080`, Health HTTP `:80` |
| **VIP** | Địa chỉ ảo | — | `10.0.0.100:80` | `02:00:00:00:00:64` | Điểm truy cập duy nhất của dịch vụ |

---

## 2.2. Quy trình triển khai chi tiết theo từng bước

Quá trình triển khai hệ thống được thực hiện tuần tự qua 5 bước kỹ thuật chuẩn từ mặt phẳng dữ liệu, mặt phẳng điều khiển, thực nghiệm tải và độ chịu lỗi cho đến trực quan hóa và đóng gói bằng chứng.

### Bước 1: Thiết kế, kiểm tra cấu hình và biên dịch chương trình mặt phẳng dữ liệu `P4_16`

- **Mục tiêu:** Hiện thực logic xử lý gói tin cân bằng tải L4 bằng `P4_16`, xác thực tính nhất quán của tệp cấu hình YAML/hằng số biên dịch, đồng thời biên dịch và kiểm tra lược đồ `P4Info` cho cả hai biến thể pipeline: bản tiêu chuẩn 4 bảng (`p4src/load_balancer.p4`) và bản 5 bảng có hỗ trợ ghim luồng khi khôi phục (`p4src/load_balancer_case2.p4`).
- **Công cụ:** Trình biên dịch `p4c-bm2-ss 1.2.5.6`, `Python 3.14.4`, `tools/validate_config.py`, `tools/check_p4_source.py`, `tools/compile_p4.sh`, `tools/compile-case2-recovery.sh`.
- **Thao tác:**
  1. Khai báo cố định các hằng số biên dịch `VIP = 0x0A000064`, `VIP_PORT = 80`, `BACKEND_DATA_PORT = 8080`, `NUM_BUCKETS = 192` cùng 11 bộ đếm lý do thả gói (`drop_counter` mã `0..10`) cho gói lỗi parser, sai checksum IPv4, không phải IPv4, `ttl <= 1`, có IP options/phân mảnh, sai cổng VIP hoặc truy cập thẳng `DIP:8080`.
  2. Xây dựng 4 bảng Match-Action lõi (`backend_ips`, `ipv4_forward_tbl`, `reverse_nat`, `bucket_to_server`) trong `p4src/load_balancer.p4` và mở rộng thêm bảng thứ 5 `flow_pin` (khớp chính xác 5-tuple TCP, kích thước tối đa 4096 mục) trong `p4src/load_balancer_case2.p4`.
  3. Nạp môi trường toolchain P4, chạy kiểm tra tĩnh cấu hình và mã nguồn, sau đó biên dịch cả hai tệp `.p4` sang JSON BMv2, `P4Info` và manifest mã băm `SHA-256`.
- **Câu lệnh:**

```bash
cd /home/cuong/CNMKLT-project
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh

"$PYTHON" -I tools/validate_config.py
"$PYTHON" -I tools/check_p4_source.py
P4C=p4c-bm2-ss sh tools/compile_p4.sh
P4C=p4c-bm2-ss PYTHON="$PYTHON" bash tools/compile-case2-recovery.sh
sha256sum build/load_balancer.json build/load_balancer.p4info.txt \
          build/case2-recovery.json build/case2-recovery.p4info.txt
```

- **Giải thích:** Tại `MyIngress`, mọi gói TCP hợp lệ đều qua `backend_ips` để gắn cờ `meta.check_backend_ip`. Nếu gói hướng tới VIP (`10.0.0.100:80`), switch tính `meta.bucket = crc16(5-tuple) % 192`, tra `flow_pin` (ở biến thể bảo vệ failback) rồi tra `bucket_to_server`: nếu khớp `set_server`, switch ưu tiên đích đã ghim khi `meta.pin_valid == 1` hoặc đích từ bucket khi không ghim, gọi `adjust_tcp_checksum` theo RFC 1624 rồi giảm TTL; nếu `bucket_to_server` khớp `drop_default`, lệnh thả gói luôn thắng quyền ghim để bảo đảm hành vi `fail-closed`. Ở chiều về, `reverse_nat` đối chiếu chặt `(ingress_port, srcAddr, tcp.srcPort)` để khôi phục `VIP:80`; mọi gói ngoài luồng gửi thẳng tới `DIP:8080` bị chặn với mã `DROP_DIRECT_BACKEND`.

**Bảng 2.2. Đặc tả cấu trúc các bảng Match-Action trong pipeline `P4_16`**

| Tên bảng (`MyIngress.*`) | Khóa khớp | Kiểu | Hành động chính | Số mục (3 / 4 BE) | Vai trò xử lý |
| :--- | :--- | :---: | :--- | :---: | :--- |
| `backend_ips` | `hdr.ipv4.dstAddr` (32b) | `EXACT` | `mark_backend_ip` | 3 / 4 | Đánh dấu DIP để chặn truy cập thẳng `:8080` |
| `ipv4_forward_tbl` | `hdr.ipv4.dstAddr` (32b) | `LPM` | `forward_ipv4`, `drop_default` | 7 / 8 | Chuyển tiếp IPv4 theo `/32` tới từng host |
| `reverse_nat` | `ingress_port` (9b), `srcAddr` (32b), `tcp.srcPort` (16b) | `EXACT` | `restore_vip` | 3 / 4 | Khôi phục `VIP:80` cho chiều phản hồi |
| `bucket_to_server` | `meta.bucket` (32b, `0..191`) | `EXACT` | `set_server`, `drop_default` | 192 / 192 | Phân phối tải 192 bucket hoặc thả khi all-down |
| `flow_pin` (`TC02`) | 5-tuple TCP đầy đủ | `EXACT` | `record_flow_pin` | 0–2 *(max 4096)* | Ghi đè đích cho phiên TCP mẫu đang giữ khi failback |

Trích đoạn mã `P4_16` thực thi cập nhật checksum RFC 1624 và ghi đè đích bằng `flow_pin` trong `p4src/load_balancer_case2.p4`:

```p4
action adjust_tcp_checksum(bit<32> old_ip, bit<32> new_ip,
                           bit<16> old_port, bit<16> new_port) {
    bit<32> sum;
    sum = (bit<32>)(~hdr.tcp.checksum)
        + (bit<32>)(~((bit<16>)(old_ip >> 16)))
        + (bit<32>)(~((bit<16>)old_ip))
        + (bit<32>)(~old_port)
        + (bit<32>)((bit<16>)(new_ip >> 16))
        + (bit<32>)((bit<16>)new_ip)
        + (bit<32>)new_port;
    sum = (sum & 32w0x0000ffff) + (sum >> 16);
    sum = (sum & 32w0x0000ffff) + (sum >> 16);
    hdr.tcp.checksum = ~((bit<16>)sum);
}

action set_server(bit<32> dip, bit<48> dmac, bit<9> port) {
    bit<32> selected_dip  = (meta.pin_valid == 1w1) ? meta.pin_dip  : dip;
    bit<48> selected_dmac = (meta.pin_valid == 1w1) ? meta.pin_dmac : dmac;
    bit<9>  selected_port = (meta.pin_valid == 1w1) ? meta.pin_port : port;
    adjust_tcp_checksum(hdr.ipv4.dstAddr, selected_dip,
                        hdr.tcp.dstPort, BACKEND_DATA_PORT);
    hdr.ipv4.dstAddr     = selected_dip;
    hdr.tcp.dstPort      = BACKEND_DATA_PORT;
    hdr.ethernet.dstAddr = selected_dmac;
    std.egress_spec      = selected_port;
    meta.rewritten       = 1w1;
}
```

- **Kết quả:**
  - `validate_config.py` và `check_p4_source.py` đều trả `PASS`.
  - `compile_p4.sh` xuất `build/load_balancer.json` (`SHA-256: 559cf0631a5c1ee558ba0fc70d51e7774d43f81682b243c2c7066dcb51bf05e3`) và `build/load_balancer.p4info.txt` (`SHA-256: d40505bcb17dba2d7c2a8d7fd3c082872ba53423c0bc252319c742827ff73b17`), xác thực khớp chính xác hợp đồng 4 bảng.
  - `compile-case2-recovery.sh` xuất `build/case2-recovery.json` (`SHA-256: d41ba5290135e04b128031ac3cbe591c24f202121ccb3516bc8c0f007dd79c52`) và `build/case2-recovery.p4info.txt` (`SHA-256: 324547e9880886da5d65cebce23ddae78a3eb1d58a9093ba8bb4e08420c37a1c`), xác thực khớp hợp đồng 5 bảng (`Case 2 variant: compiler output, five-table schema and artifact hashes verified`).
- **Minh chứng:** Output biên dịch thực tế, mã băm `SHA-256` hai bộ artifact ở Mục 3.8 và khung ảnh minh chứng Hình 2.2 bên dưới.
- **Nhận xét:** Bước 1 đạt **`PASS`**. Việc giữ đồng thời hai tệp `.p4` trong kho hợp nhất vừa cung cấp sẵn đầy đủ cơ chế `flow_pin` ngay trên nhánh chính, vừa bảo toàn toàn vẹn từng bit mã băm `559cf063...` cho các kịch bản dùng pipeline 4 bảng chuẩn (`TC01`, `TC01b`, `TC03`, `TC04`).

> **[KHUNG ĐỂ TRỐNG CHÈN ẢNH MINH CHỨNG GỐC — HÌNH 2.2]**
> - **Lệnh cần hiển thị trong terminal:** `P4C=p4c-bm2-ss sh tools/compile_p4.sh && P4C=p4c-bm2-ss PYTHON="$PYTHON" bash tools/compile-case2-recovery.sh && sha256sum build/load_balancer.json build/case2-recovery.json`
> - **Đối tượng cần thấy rõ:** Dòng `PASS: compiler-produced P4Info matches...`, dòng `Case 2 variant: compiler output, five-table schema and artifact hashes verified`, giá trị `SHA-256` đầy đủ và dấu thời gian hệ thống (`date -u`).
> - **Quy tắc che dữ liệu nhạy cảm:** Che tên máy chủ nội bộ hoặc thông tin đăng nhập nếu xuất hiện (`[REDACTED_HOST]`).

*Hình 2.2. Kết quả biên dịch và xác thực lược đồ P4Info cho hai pipeline `P4_16` (4 bảng chuẩn và 5 bảng `flow_pin`).*

**Nhận xét Hình 2.2:** Quá trình biên dịch không phát sinh lỗi cú pháp; cả hai tệp `P4Info` đều vượt qua trình kiểm tra hợp đồng bảng trước khi được phép nạp vào BMv2.

---

### Bước 2: Xây dựng mặt phẳng điều khiển `P4Runtime`, dịch vụ backend, bộ đo C `epoll` và kiểm thử đơn vị

- **Mục tiêu:** Hoàn thiện các mô-đun điều khiển Python (quản lý cấu hình, giám sát sức khỏe, lập kế hoạch 192 bucket, bảo vệ khôi phục `recovery_pin`, đối chiếu `Reconciler`), hai dịch vụ HTTP backend (`backend_data` :8080, `health_endpoint` :80), biên dịch hai tiến trình đo tải C `epoll` cho `TC01b` và chạy toàn bộ bộ kiểm thử đơn vị tự động trước khi khởi chạy Mininet.
- **Công cụ:** `Python 3.14.4`, `pytest 8.4.2`, `unittest`, `gcc` (`-O2 -Wall -Wextra`), `tools/compile-tc1b.sh`.
- **Thao tác:**
  1. Tổ chức bộ điều khiển thành các mô-đun tách biệt trong `controller/`: `config.py`, `p4info.py` (hỗ trợ cả chế độ 4 bảng và 5 bảng `recovery_pins=True`), `pipeline.py`, `health.py` (`interval = 500 ms`, `timeout = 300 ms`, `down_threshold = 3`, `up_threshold = 3`, `transition_cooldown_ms = 2000 ms`), `desired_state.py`, `recovery_pin.py`, `reconciler.py`, `p4runtime_transport.py` và `journal.py`.
  2. Xây dựng `services/backend_data/app.py` trả về `HTTP 200` kèm header `X-Backend-Id` và JSON định danh máy chủ (hỗ trợ bật `HTTP/1.1 keep-alive` qua biến `CASE2_KEEPALIVE=1` cho `TC02`) và `services/health_endpoint/app.py` kiểm tra thực chất cổng `127.0.0.1:8080` để trả `HTTP 200` hoặc `HTTP 503`.
  3. Biên dịch `tools/tc1b/fast_backend.c` và `tools/tc1b/fast_client.c` sang `build/tc1b-fast-backend` (`17 KB`) và `build/tc1b-fast-client` (`31 KB`).
  4. Thực thi toàn bộ bộ kiểm thử đơn vị trong `tests/unit`, `tools/testcases-v2/test_tc01.py` và `demo/test_demo.py`.
- **Câu lệnh:**

```bash
cd /home/cuong/CNMKLT-project
bash tools/compile-tc1b.sh
.venv/bin/pytest -q tests/unit
python3 tools/testcases-v2/test_tc01.py -v
(cd demo && python3 -m unittest test_demo.py -v)
```

- **Giải thích:** `Reconciler` sắp xếp bắt buộc thứ tự ghi bảng theo phụ thuộc an toàn (`backend_ips → ipv4_forward_tbl → reverse_nat → flow_pin → bucket_to_server` khi thêm/sửa và đảo ngược khi xóa) nhằm bảo đảm không bao giờ chuyển lưu lượng tới một máy chủ chưa có luật định tuyến hoặc Reverse NAT. Bộ kiểm thử đơn vị sử dụng giả lập `P4Runtime` tất định (deterministic fake transport) để xác minh logic `CRC16-ARC`, RFC 1624, chống dao động health check, khóa chặn failback khi thiếu readback `flow_pin`, và quy trình nạp 3 luật tiên quyết của `TC04` mà không cần quyền root.
- **Kết quả:**
  - `bash tools/compile-tc1b.sh`: biên dịch thành công `build/tc1b-fast-backend` và `build/tc1b-fast-client` với `0` cảnh báo.
  - `.venv/bin/pytest -q tests/unit`: **`168 passed in 17.14s`** (bao gồm kiểm thử lõi, `test_tc1b.py`, `test_case2_recovery_pin.py`, `test_acceptance_v2_cases34.py`, `test_tc03_runtime_worker.py`, `test_tc04_standalone.py`).
  - `python3 tools/testcases-v2/test_tc01.py -v`: **`7 passed in 0.569s`**.
  - `demo/test_demo.py`: **`6 passed in 0.647s`**.
  - Tổng cộng **`181 / 181`** kiểm thử đơn vị đạt **`PASS`**.
- **Minh chứng:** Nhật ký chạy `pytest`/`unittest` và mã băm `SHA-256` hai binary C `epoll` tại Mục 3.8.
- **Nhận xét:** Bước 2 đạt **`PASS`**. Lưu ý kiểm thử đơn vị chỉ xác minh tính đúng đắn logic ngoại tuyến và giao thức loopback cục bộ, không thay thế cho việc chạy thực nghiệm có gói tin thật qua `Mininet/BMv2` ở Bước 3 và Bước 4.

---

### Bước 3: Khởi dựng topology `Mininet/BMv2` và thực thi kiểm chứng hiệu năng cân bằng tải (`TC01`, `TC01b`)

- **Mục tiêu:** Đo thông lượng thực tế, độ trễ (`p50`/`p95`/`p99`) và độ cân bằng phân tải giữa `s1`, `s2`, `s3` trên dải `1.000 → 10.000 RPS` (`TC01`), sau đó thực hiện thực nghiệm đối chứng cô lập nút cổ chai (`TC01b`) trên đúng tệp `load_balancer.json` nguyên bản để tách biệt nút cổ chai harness Python, nút cổ chai logging của BMv2 mặc định và trần CPU userspace của `bmv2-opt`.
- **Công cụ:** `Mininet 2.3.0`, `simple_switch_grpc` (bản gốc `86 MB` và bản tối ưu `bmv2-opt` `3,8 MB`), `tools/run_g2_runtime_acceptance.py --exercise-rps-ladder`, `tools/run_tc1b_runtime_acceptance.py`, `build/tc1b-fast-backend`, `build/tc1b-fast-client`.
- **Thao tác:**
  1. Kiểm tra lab sạch (không có tiến trình `simple_switch_grpc`, `mininet`, `tcpdump`, `tc1b-fast-*` và giao diện `lb-eth*` tồn dư, cổng `50051`/`9090` rảnh).
  2. Chạy `TC01` qua hai pha `--preflight-only` rồi `--operator-approved-runtime` với cờ `--exercise-rps-ladder` qua 10 nấc `1.000 → 10.000 RPS` (`3s/nấc`, `Connection: close`).
  3. Hiệu chuẩn độc lập harness C `epoll` trên loopback (không qua BMv2) tại mức `10.000 RPS` trong 3 giây để loại trừ nút cổ chai phía client/backend.
  4. Chạy hai lượt đối chứng `TC01b` trên cùng tệp `build/load_balancer.json` (`SHA-256: 559cf063...`): lượt 1 với BMv2 mặc định `86 MB` (`run_id: 551b6e7f`), lượt 2 với `bmv2-opt` `3,8 MB` (`run_id: 5e5051ce`), thu thập đồng thời `CPU %` của BMv2/backends và bộ đếm `netstat` (`ListenDrops`, `ListenOverflows`, `TCPSynRetrans`).
  5. Kiểm tra readback sau tải (`205/205` mục không đổi) và xác minh dọn sạch tiến trình/giao diện.
- **Câu lệnh:**

```bash
cd /home/cuong/CNMKLT-project
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh

# Kich ban TC01 (Python harness + BMv2 mac dinh)
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --exercise-rps-ladder \
  --preflight artifacts/tc01-preflight.json \
  --artifact-dir artifacts/tc01-runtime --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --exercise-rps-ladder \
  --preflight artifacts/tc01-preflight.json \
  --artifact-dir artifacts/tc01-runtime --operator-approved-runtime

# Kich ban TC01b (C epoll + bmv2-opt tren cung build/load_balancer.json)
OPT_PATH="/opt/p4-lab/toolchains/bmv2-opt/bin:$PATH"
OPT_LD="/opt/p4-lab/toolchains/bmv2-opt/lib:$LD_LIBRARY_PATH"
sudo env PATH="$OPT_PATH" LD_LIBRARY_PATH="$OPT_LD" "$PYTHON" -I \
  tools/run_tc1b_runtime_acceptance.py \
  --preflight artifacts/tc1b-opt-preflight.json \
  --artifact-dir artifacts/tc1b-opt-runtime --preflight-only && \
sudo env PATH="$OPT_PATH" LD_LIBRARY_PATH="$OPT_LD" "$PYTHON" -I \
  tools/run_tc1b_runtime_acceptance.py \
  --preflight artifacts/tc1b-opt-preflight.json \
  --artifact-dir artifacts/tc1b-opt-runtime --operator-approved-runtime
```

- **Giải thích:** Mỗi kết nối TCP `Connection: close` phát sinh xấp xỉ 10 gói tin đi hai chiều qua giao diện ảo `veth` và switch userspace BMv2 (`SYN`, `SYN-ACK`, `ACK`, `HTTP GET`, `ACK`, `HTTP 200`, `FIN`/`ACK`). Việc cố định `load_balancer.json` giữa `TC01` và `TC01b` và thay lần lượt từng thành phần (trước hết chỉ thay harness sang C `epoll`, sau đó tiếp tục tắt logging macros trên BMv2) cho phép đo định lượng chính xác đóng góp của từng lớp nút cổ chai.
- **Kết quả:**
  - `TC01` (`4d526ef9`): `0/10` nấc đạt (`NOT_REACHED`), đỉnh HTTP 200 `326,33 RPS`, `p99@1k = 1.499,58 ms`, lệch phân tải `0,28–4,32 pp`.
  - Hiệu chuẩn loopback harness C `epoll` (không qua BMv2): **`30.000 / 30.000`** kết nối thành công (`10.000,0 RPS`), `0` lỗi, `p50 = 0,22 ms`, `p95 = 0,30 ms`, `p99 = 0,34 ms`.
  - `TC01b` đối chứng trung gian (`551b6e7f`, C `epoll` + BMv2 gốc `86 MB`): `PASS` `2/14` nấc (`200`, `400 RPS`), đỉnh `400,00 RPS`, BMv2 CPU chạm `135,8%`, backends CPU ≤ `2,4%`, `0` `ListenDrops`.
  - `TC01b` đối chứng tối ưu (`5e5051ce`, C `epoll` + `bmv2-opt` `3,8 MB`): **`PASS` `8/16` nấc liên tiếp (`200 → 2.000 RPS`)**, `p99@1k = 0,63 ms` (giảm `2.388×`), đỉnh **`2.942,67` HTTP 200/giây** (`9,02×` `TC01`), lệch tỷ trọng `1k–10k` chỉ `0,30–1,62 pp`, BMv2 CPU bão hòa ở `157,7%` (backends ≤ `11,8%`), `0` `ListenDrops`, readback sau tải giữ nguyên `205/205` mục, cleanup sạch.
- **Minh chứng:** Các tệp `final-report-evidence/v2/tc01-4d526ef9-result.json`, `tc1b-default-551b6e7f-result.json`, `tc1b-opt-5e5051ce-result.json`, Bảng 3.2–3.4 và Hình 2.3 bên dưới.
- **Nhận xét:** `TC01` xếp **`FAIL`** (do `NOT_REACHED` toàn bộ 10 nấc ở cấu hình mặc định), còn `TC01b` xếp **`PARTIAL`** (`PASS` đến `2.000 RPS`, bão hòa userspace BMv2 từ `3.000 RPS`). Bộ ba phép đo đã chứng minh chặt chẽ thuật toán P4 vận hành đúng và cân bằng; trần `~2.943 RPS` là giới hạn thực tế của switch phần mềm BMv2 trên CPU 2 lõi.

> **[KHUNG ĐỂ TRỐNG CHÈN ẢNH MINH CHỨNG GỐC — HÌNH 2.3]**
> - **Lệnh cần hiển thị trong terminal:** Tóm tắt kết quả chạy `TC01` (`4d526ef9`) và `TC01b` (`5e5051ce`) đọc từ `final-report-evidence/v2/tc1b-opt-5e5051ce-result.json` kèm kiểm tra cleanup `OK_PROCS_CLEAN` / `OK_LINKS_CLEAN`.
> - **Đối tượng cần thấy rõ:** `run_id`, trạng thái `PASS` của 8 nấc `200 → 2.000 RPS`, đỉnh `2.942,67 RPS`, `post_traffic_readback_entries = 205` và trạng thái dọn sạch tài nguyên.
> - **Quy tắc che dữ liệu nhạy cảm:** Không lộ mật khẩu `sudo` hoặc thông tin phiên SSH (`[REDACTED_SESSION]`).

*Hình 2.3. Kết quả thực nghiệm `TC01b` (`5e5051ce`) trên cùng pipeline `load_balancer.json` với harness C `epoll` và `bmv2-opt`.*

**Nhận xét Hình 2.3:** Thông lượng tăng gấp `9,02×` và độ trễ `p99` tại `1.000 RPS` giảm từ `1.499,58 ms` xuống `0,63 ms` trong khi bảng luật P4Runtime giữ nguyên tuyệt đối `205/205` mục.

---

### Bước 4: Thực thi kiểm chứng chịu lỗi, phục hồi có bảo vệ luồng, đóng an toàn và mở rộng ngang (`TC02`, `TC03`, `TC04`)

- **Mục tiêu:** Xác minh đầy đủ 3 nhóm tính năng vận hành trọng yếu trong môi trường Mininet/BMv2 thật có bắt gói `tcpdump` đa cổng: (i) chịu lỗi `s2` và phục hồi bảo vệ 2 kết nối TCP mẫu bằng `flow_pin` (`TC02`); (ii) đóng an toàn `192/192` luật thả gói khi cả 3 backend ngừng hoạt động (`TC03`); và (iii) mở rộng ngang thêm `s4` trên topology 8 cổng kèm kiểm chứng NAT hai chiều (`TC04`).
- **Công cụ:** `Mininet 2.3.0`, `simple_switch_grpc`, `tcpdump`, `curl 8.18.0`, `tools/run_g2_runtime_acceptance.py` (cờ `--protect-failback` cho `TC02`, `--exercise-tc03` cho `TC03`), `tools/run_tc04_runtime_acceptance.py` (`TC04`).
- **Thao tác:**
  1. **`TC02`:** Chạy với pipeline 5 bảng `build/case2-recovery.*` và cờ `--protect-failback`. Xác nhận baseline `64/64/64` (`48/48` luồng), dừng `s2` để kiểm chứng failover `64` đổi / `128` giữ (`0` gói trên `lb-eth6`), khởi động lại `s2`, ghim trước 2 kết nối TCP mẫu (`c1:34001` thuộc bucket `#79` trên `s1` và `c1:34006` thuộc bucket `#190` trên `s3`), gửi nửa đầu HTTP request và đợi TCP ACK, trả `64` bucket về `s2`, hoàn tất nửa sau + 1 request tiếp theo trên cùng socket, gửi `48` luồng mới kiểm chứng quay lại `s2`, rồi đóng socket và gỡ bỏ `flow_pin`.
  2. **`TC03`:** Chạy với pipeline 4 bảng và cờ `--exercise-tc03`. Dừng đồng thời `backend_data` trên `s1`, `s2`, `s3`; chờ health check xác nhận `3× HTTP 503` cho mỗi máy, đọc lại đủ `192/192` mục `drop_default`, bật `tcpdump` đồng thời trên 4 cổng (`lb-eth1`, `lb-eth5`, `lb-eth6`, `lb-eth7`) và gửi 3 probe TCP có cổng nguồn cố định (`32200`, `32201`, `32202`) tới VIP.
  3. **`TC04`:** Dựng topology 8 cổng có sẵn `s4` (`10.0.0.14:8080`, `lb-eth8`). Chạy 18 luồng nền (`64/64/64`), nạp 3 luật tiên quyết cho `s4` (`208` mục), xác minh health `s4` (`3/3` HTTP 200) và data `s4:8080`, xác nhận `0` kết nối cũ còn mở, thực hiện cutover chuyển `48` / giữ `144` bucket (`48/48/48/48`), phát `48` luồng mới qua VIP và bắt gói đồng thời `lb-eth1` + `lb-eth8` để chứng minh NAT 2 chiều trên cùng luồng.
- **Câu lệnh:**

```bash
cd /home/cuong/CNMKLT-project
source /opt/p4-lab/toolchains/p4-2025-jun-01/env.sh

# Kich ban TC02 (phuc hoi co bao ve ket noi mau bang flow_pin)
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --protect-failback \
  --p4info build/case2-recovery.p4info.txt \
  --pipeline-json build/case2-recovery.json \
  --manifest build/case2-recovery.manifest.json \
  --preflight artifacts/tc02-preflight.json \
  --artifact-dir artifacts/tc02-runtime --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --protect-failback \
  --p4info build/case2-recovery.p4info.txt \
  --pipeline-json build/case2-recovery.json \
  --manifest build/case2-recovery.manifest.json \
  --preflight artifacts/tc02-preflight.json \
  --artifact-dir artifacts/tc02-runtime --operator-approved-runtime

# Kich ban TC03 (ha toan bo 3 backend - fail-closed)
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --exercise-tc03 \
  --preflight artifacts/tc03-preflight.json \
  --artifact-dir artifacts/tc03-runtime --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_g2_runtime_acceptance.py --exercise-tc03 \
  --preflight artifacts/tc03-preflight.json \
  --artifact-dir artifacts/tc03-runtime --operator-approved-runtime

# Kich ban TC04 (mo rong ngang them may chu s4)
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_tc04_runtime_acceptance.py \
  --preflight artifacts/tc04-preflight.json \
  --artifact-dir artifacts/tc04-runtime --preflight-only && \
sudo env PATH="$PATH" LD_LIBRARY_PATH="$LD_LIBRARY_PATH" "$PYTHON" -I \
  tools/run_tc04_runtime_acceptance.py \
  --preflight artifacts/tc04-preflight.json \
  --artifact-dir artifacts/tc04-runtime --operator-approved-runtime
```

- **Giải thích:** Điểm khác biệt kỹ thuật quan trọng ở Bước 4 là mọi khẳng định chức năng đều không dựa duy nhất vào mã trả lời HTTP ở tầng ứng dụng mà được đối chiếu chéo bằng hai lớp độc lập: đọc lại nguyên bảng từ switch qua `P4Runtime ReadRequest` và bắt gói tin thô ở mức Ethernet/IPv4/TCP trên từng cổng vật lý ảo `lb-eth*`.
- **Kết quả:** Cả ba kịch bản **`TC02` (`a0ec2d6c`)**, **`TC03` (`05f945ce`)** và **`TC04` (`9693ed06`)** đều kết thúc với trạng thái **`PASS`**, vượt qua kiểm tra `protected_ovs_comparison` và dọn sạch `0` tiến trình/giao diện tồn dư. Số liệu chi tiết từng kịch bản được trình bày tại Phần 3.
- **Minh chứng:** Ba tệp `final-report-evidence/v2/tc02-a0ec2d6c-result.json`, `tc03-05f945ce-result.json`, `tc04-9693ed06-result.json`, các bảng kết quả Mục 3.4–3.6 và Hình 2.4 bên dưới.
- **Nhận xét:** Bước 4 đạt **`PASS`** trọn vẹn. Kết quả khẳng định đầy đủ các tính năng cốt lõi của bộ cân bằng tải: định tuyến đúng, failover tối thiểu xáo trộn, bảo vệ phiên TCP mẫu qua failback, đóng an toàn khi all-down và mở rộng ngang có kiểm soát.

> **[KHUNG ĐỂ TRỐNG CHÈN ẢNH MINH CHỨNG GỐC — HÌNH 2.4]**
> - **Lệnh cần hiển thị trong terminal:** Kết quả chạy thật và trích xuất kiểm chứng PCAP/readback của `TC02` (`a0ec2d6c`), `TC03` (`05f945ce`) và `TC04` (`9693ed06`).
> - **Đối tượng cần thấy rõ:** `connections_held = 2`, `socket_reconnects = 0`, `client_tcp_retransmissions = 0` (`TC02`); `192/192 drop_default`, `ingress = 3`, `egress = 0/0/0` (`TC03`); `changed = 48`, `unchanged = 144`, NAT 2 chiều `c1:33203 ↔ 10.0.0.14:8080` (`TC04`).
> - **Quy tắc che dữ liệu nhạy cảm:** Che tên phiên đăng nhập hoặc địa chỉ LAN ngoài lab nếu xuất hiện (`[REDACTED_LAN_IP]`).

*Hình 2.4. Minh chứng thực thi `TC02`, `TC03` và `TC04` kèm đối chiếu readback P4Runtime và bắt gói PCAP đa cổng.*

**Nhận xét Hình 2.4:** Bằng chứng đa lớp (readback bảng + PCAP ingress/egress + kiểm tra `TCP_INFO`) xác nhận trực tiếp từng hành vi gói tin tại data plane mà không có hiện tượng pass giả.

---

### Bước 5: Triển khai giao diện trực quan hóa và đóng gói toàn bộ mã nguồn, bằng chứng lên kho Git

- **Mục tiêu:** Cung cấp giao diện web trực quan hóa topology, ánh xạ 192 bucket `CRC16-ARC` và kết quả thực nghiệm của 5 kịch bản (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`), đồng thời hợp nhất toàn bộ mã nguồn, tài liệu và 6 tệp `result.json` bằng chứng kèm `manifest.sha256` lên nhánh `main` của kho GitHub.
- **Công cụ:** `Python 3.14.4` (`demo/server.py`, `demo/test_demo.py`), `Git`, `sha256sum`.
- **Thao tác:**
  1. Tích hợp web dashboard vào thư mục `demo/` của kho chính và cấu hình `REPO_ROOT` tự nhận đường dẫn tương đối theo thư mục gốc của kho để bất kỳ máy nào clone về đều chạy được ngay.
  2. Trích xuất 6 tệp `result.json` đã xác minh vào `final-report-evidence/v2/` và tạo tệp kiểm tra toàn vẹn `final-report-evidence/v2/manifest.sha256`.
  3. Loại bỏ hoàn toàn tệp tạm (`.bak`, `.tmp.*`, `__pycache__`, `.pcap` dung lượng lớn), quét kiểm tra không lộ khóa bí mật/token, chạy lại toàn bộ kiểm thử rồi commit và đẩy lên `origin/main`.
- **Câu lệnh:**

```bash
cd /home/cuong/CNMKLT-project
(cd demo && python3 -m unittest test_demo.py -v)
(cd final-report-evidence/v2 && sha256sum -c manifest.sha256)
git status -sb
git log -n 2 --oneline --decorate
```

- **Giải thích:** Việc đóng gói riêng các tệp `result.json` và `manifest.sha256` vào `final-report-evidence/v2/` (trong khi giữ `artifacts/` và `build/` trong `.gitignore`) vừa giữ kho mã nguồn gọn nhẹ, vừa cho phép kiểm tra độc lập mọi con số trích dẫn trong báo cáo bằng mã băm `SHA-256`.
- **Kết quả:** Toàn bộ mã nguồn, bộ kiểm thử (`181/181 PASS`), tài liệu, bằng chứng v2 và giao diện `demo/` đã được hợp nhất sạch tại nhánh `main`, commit `03966f17552322c6363a4feacaccd6502d66cda8` trên `https://github.com/CuongUIT-ATTT/CNMKLT-project`; kiểm tra `sha256sum -c manifest.sha256` đạt `6/6 OK`; quét secret trả kết quả sạch.
- **Minh chứng:** Commit `03966f1`, tệp `final-report-evidence/v2/manifest.sha256` và Hình 2.5 bên dưới.
- **Nhận xét:** Bước 5 đạt **`PASS`**. Giao diện web chỉ phục vụ mục đích trực quan hóa kiến trúc và đọc lại bằng chứng đã xác minh, tuyệt đối không dùng làm công cụ phát tải kiểm thử hiệu năng.

> **[KHUNG ĐỂ TRỐNG CHÈN ẢNH MINH CHỨNG GỐC — HÌNH 2.5]**
> - **Lệnh / URL cần hiển thị:** Giao diện web dashboard tại `http://[REDACTED_LAB_IP]:8090` hiển thị sơ đồ topology, phân bổ 192 bucket và kết quả 5 kịch bản `TC01`, `TC01b`, `TC02`, `TC03`, `TC04`.
> - **Đối tượng cần thấy rõ:** Trạng thái `s1`/`s2`/`s3`, bộ mô phỏng băm `CRC16-ARC`, bảng đối chiếu kết quả thực nghiệm và thanh điều hướng không báo lỗi.
> - **Quy tắc che dữ liệu nhạy cảm:** Che cookie phiên, token đăng nhập Hub SSO (`[REDACTED_COOKIE]`, `[REDACTED_TOKEN]`) và địa chỉ IP LAN nếu cần.

*Hình 2.5. Giao diện web trực quan hóa kiến trúc bộ cân bằng tải P4/SDN và kết quả thực nghiệm.*

**Nhận xét Hình 2.5:** Giao diện phản ánh nhất quán trạng thái bộ điều khiển thực từ mô-đun `controller/` và các số liệu thực nghiệm đã xác minh trong `final-report-evidence/v2/`.

---

## 2.3. Phân tích chuyên sâu các cơ chế và vấn đề kỹ thuật theo 6 chiều

### 2.3.1. Vấn đề 1 — Nút cổ chai thông lượng ở `TC01` và phép cô lập 3 bậc ở `TC01b`

1. **Hiện tượng:** Khi bắn tải bậc thang `1.000 → 10.000 RPS` bằng harness Python trên BMv2 mặc định (`TC01`), cả 10 nấc đều không đạt ngưỡng phát mục tiêu (`NOT_REACHED`), tốc độ mở kết nối bị chặn quanh `610`–`645 RPS`, đỉnh HTTP 200 chỉ đạt `326,33 RPS` và `p95` tiệm cận ngưỡng timeout (`1.433`–`1.496 ms`), dù tỷ trọng tải giữa 3 backend vẫn cân bằng (`0,28`–`4,32 pp`).
2. **Nguyên nhân:** Có ba lớp nút cổ chai xếp chồng lên nhau: (i) `ThreadingHTTPServer` của Python dùng hàng đợi `listen(5)`, tạo luồng theo mỗi kết nối và tranh chấp GIL; (ii) client Python giới hạn `WORKER_LIMIT = 256`/client (`768` tổng), tạo trần theo định luật Little `768 / ~1,2 s ≈ 640 RPS`; và (iii) bản dựng BMv2 mặc định (`86 MB`) biên dịch với `-g -O2`, bật logging macros và `elogger` chạy ở userspace trên CPU 2 lõi vật lý (`i5-6200U`).
3. **Cơ chế:** Mỗi yêu cầu `Connection: close` phát sinh `~10` gói tin đi qua cặp giao diện ảo `veth` vào socket thô của `simple_switch_grpc`. Khi bật logging macros, mỗi gói tin tạo thêm hàng loạt lệnh định dạng chuỗi log bên trong vòng xử lý gói, khiến CPU BMv2 đạt `135,8%` ngay ở mức vài trăm RPS.
4. **Đánh giá:** Nếu chỉ nhìn kết quả `TC01`, người đánh giá dễ kết luận nhầm rằng thuật toán cân bằng tải `P4_16` bị lỗi hoặc không xử lý nổi `1.000 RPS`. Thí nghiệm đối chứng 3 bậc ở `TC01b` đã tách bạch hoàn toàn nguyên nhân: thay harness sang C `epoll` + BMv2 gốc nâng trần phát tới `4.104 RPS` nhưng BMv2 gốc chỉ qua được `400 RPS`; tiếp tục tắt logging macros (`bmv2-opt`) trên cùng `load_balancer.json` nâng thông lượng thành công lên **`2.942,67 RPS`** (`×9,02`) và **`PASS` đến `2.000 RPS`** (`p99 = 0,63 ms` tại `1.000 RPS`).
5. **Khắc phục:** Sử dụng bộ đo C `epoll` (`listen(4096)`, `WORKER_LIMIT = 2.048`/client) và bản dựng `bmv2-opt` (`-O3 -march=native -DNDEBUG --disable-logging-macros --disable-elogger`) để đo đúng trần userspace BMv2; về kiến trúc triển khai thật cần chuyển sang dataplane tốc độ dây (`eBPF/XDP`, `P4-DPDK` hoặc P4 ASIC).
6. **Giới hạn:** Trên phần cứng CPU 2 lõi hiện tại, `bmv2-opt` vẫn bão hòa userspace ở `147,4`–`157,7%` CPU từ `3.000 RPS` trở lên, nên mức `4.000`–`10.000 RPS` chưa thể đạt `PASS` trong Mininet/BMv2.

### 2.3.2. Vấn đề 2 — Nguy cơ đứt phiên TCP khi máy chủ phục hồi và cơ chế `flow_pin` (`TC02`)

1. **Hiện tượng:** Khi `s2` lỗi, `64` bucket của `s2` được gán tạm sang `s1` và `s3`. Các kết nối TCP mới mở trong giai đoạn này (ví dụ `c1:34001` trên bucket `#79` tới `s1`, `c1:34006` trên bucket `#190` tới `s3`) đang truyền dữ liệu ổn định. Nếu khi `s2` sống lại mà bộ điều khiển trả thẳng `64` bucket về `s2` mà không có bảo vệ, các gói tin kế tiếp của hai kết nối cũ sẽ bị băm sang `s2` (nơi không có trạng thái socket TCP) và lập tức nhận `TCP RST`, làm đứt kết nối.
2. **Nguyên nhân:** Cân bằng tải không trạng thái dựa hoàn toàn vào bảng băm tĩnh `bucket_to_server` không phân biệt được gói tin thuộc phiên TCP cũ đã thiết lập trên máy chủ sống sót với gói `SYN` của phiên TCP mới.
3. **Cơ chế:** Pipeline `p4src/load_balancer_case2.p4` bổ sung bảng khớp chính xác 5-tuple `MyIngress.flow_pin` thực thi ngay trước `bucket_to_server`. Khi một 5-tuple khớp `record_flow_pin(dip, dmac, port)`, metadata `meta.pin_valid = 1` ghi đè đích của hành động `set_server` sang máy chủ sống sót ban đầu, trong khi các phiên TCP mới không khớp `flow_pin` vẫn dùng kết quả mới của `bucket_to_server` (đi về `s2`). Bộ điều khiển (`controller/recovery_pin.py`) áp dụng cổng khóa an toàn: chỉ cho phép trả 64 bucket khi đọc lại chính xác các mục pin và xác nhận `s2` khỏe, và chỉ xóa pin sau khi xác nhận socket mẫu đã đóng.
4. **Đánh giá:** Cơ chế đạt **`PASS`** tuyệt đối ở `TC02`: cả hai kết nối mẫu gửi dở yêu cầu xuyên qua thời điểm cập nhật bảng đều hoàn tất `6/6` HTTP 200 trên đúng socket/backend cũ (`0` reconnect, `0` tăng `TCP_INFO` retrans phía client), trong khi `13/48` luồng mới không ghim đã quay lại `s2`.
5. **Khắc phục:** Tích hợp sẵn `p4src/load_balancer_case2.p4` và `controller/recovery_pin.py` trong kho chính, dùng cờ `--protect-failback` cùng trình kiểm tra readback chặt chẽ trước khi ghi đè bảng bucket.
6. **Giới hạn:** `flow_pin` chỉ bảo vệ các 5-tuple đã được control plane đăng ký tường minh trong cửa sổ failback (và không bảo vệ kết nối đang nằm trên chính `s2` tại thời điểm `s2` sập); chưa thay thế cơ chế học trạng thái kết nối tự động ở tốc độ đường dây bằng thanh ghi P4 (như SilkRoad [4]).

### 2.3.3. Vấn đề 3 — Chống truy cập vượt mặt `DIP:8080` và hành vi đóng an toàn `fail-closed` (`TC03`)

1. **Hiện tượng:** Trong hệ thống có nhiều backend, hai rủi ro vận hành phổ biến là (i) client gửi thẳng gói TCP tới địa chỉ `DIP:8080` để bỏ qua lớp cân bằng tải và chính sách VIP, và (ii) khi toàn bộ backend đều sập, bảng băm cũ vẫn tiếp tục đẩy gói tin xuống các máy chủ lỗi gây hành vi bất định hoặc rò rỉ gói ra cổng backend.
2. **Nguyên nhân:** Nếu switch chỉ kiểm tra `dstAddr == VIP` và định tuyến mặc định phần còn lại bằng `ipv4_forward_tbl`, các gói đi thẳng `DIP:8080` sẽ lọt qua switch; tương tự, nếu bộ điều khiển chỉ xóa mục bảng thay vì ghi tường minh `drop_default` khi all-down, hành vi mặc định có thể gây nhầm lẫn giữa thiếu cấu hình và trạng thái khóa an toàn.
3. **Cơ chế:** Bảng `MyIngress.backend_ips` đánh dấu tất cả các địa chỉ DIP; ở nhánh không phải VIP và không khớp `reverse_nat`, mọi gói TCP có `meta.check_backend_ip == 1` và `tcp.dstPort == 8080` bị thả ngay tại ingress (`DROP_DIRECT_BACKEND`), trong khi `tcp.dstPort == 80` (health check) vẫn đi qua bình thường. Khi cả 3 backend báo lỗi (`3× HTTP 503`), `plan_tc03` cập nhật tường minh cả `192/192` mục `bucket_to_server` sang hành động `MyIngress.drop_default`.
4. **Đánh giá:** Đạt **`PASS`** ở kiểm thử đơn vị và `TC03`: readback xác nhận đủ `192/192` luật `drop_default`, PCAP 4 cổng chứng minh `3/3` gói thử đi vào `lb-eth1`, `0/0/0` gói thoát ra `lb-eth5/6/7` và `0` HTTP 200 giả.
5. **Khắc phục:** Duy trì bắt buộc thứ tự tra cứu `backend_ips → reverse_nat → kiểm tra DROP_DIRECT_BACKEND` và chính sách ghi rõ 192 mục `drop_default` khi tập backend khỏe rỗng.
6. **Giới hạn:** Hành vi `silent drop` làm phía client chờ hết thời gian timeout (`curl exit 28`); trong mạng sản xuất có thể cân nhắc bổ sung tín hiệu phản hồi có kiểm soát (`TCP RST` hoặc thông báo tầng điều khiển) tùy yêu cầu SLA.

### 2.3.4. Vấn đề 4 — Mở rộng ngang sang `s4` tối thiểu xáo trộn và kiểm chứng NAT hai chiều (`TC04`)

1. **Hiện tượng:** Khi cần tăng năng lực cụm từ 3 lên 4 backend, nếu thêm trực tiếp `s4` vào bảng `bucket_to_server` trước khi chuẩn bị hạ tầng định tuyến/NAT hoặc kiểm tra sức khỏe, các gói tin đầu tiên bị chuyển sang `s4` sẽ rơi gói ở chiều đi hoặc thất bại Reverse SNAT ở chiều về (client nhận gói có địa chỉ nguồn `10.0.0.14:8080` thay vì `10.0.0.100:80` và loại bỏ kết nối).
2. **Nguyên nhân:** Thiếu kiểm soát thứ tự phụ thuộc giữa các bảng (`backend_ips`, `ipv4_forward_tbl`, `reverse_nat` phải tồn tại trước `bucket_to_server`) và thiếu xác minh sẵn sàng thực tế của backend mới trước thời điểm cắt tải (cutover).
3. **Cơ chế:** `TC04` mở rộng topology sang 8 cổng (`lb-eth8` nối `s4`), nạp trước 3 luật tiên quyết của `s4` (tổng bảng từ `205` lên `208` mục trong khi 192 bucket vẫn giữ `64/64/64`), xác minh `s4` đạt `3/3` health `HTTP 200` và dịch vụ `s4:8080` hoạt động, xác nhận `0` kết nối cũ còn mở, rồi thực hiện đúng `48` lệnh `MODIFY` (`16` bucket từ mỗi `s1`, `s2`, `s3`) và giữ nguyên `144` bucket để đạt `48/48/48/48`.
4. **Đánh giá:** Đạt **`PASS`** trọn vẹn: `48/48` luồng mới phân bố đủ 4 máy chủ (`s4 = 12/48`), và PCAP đồng thời trên `lb-eth1` và `lb-eth8` xác nhận đủ `4/4` điều kiện biến đổi NAT hai chiều trên cùng kết nối `c1:33203`.
5. **Khắc phục:** Áp dụng quy trình hai pha bắt buộc (chuẩn bị luật tiên quyết + xác minh sức khỏe → chuyển đúng `25%` số bucket) mà không cần thay đổi một dòng nào trong pipeline `p4src/load_balancer.p4`.
6. **Giới hạn:** Kịch bản `TC04` giả định quy trình chuyển bảng sau khi rút kết nối cũ (`drained cutover`); mở rộng ngang nóng không rớt kết nối đang sống yêu cầu kết hợp thêm cơ chế theo dõi trạng thái kết nối tự động.

---

# PHẦN 3. KẾT QUẢ THỰC NGHIỆM

## 3.1. Ma trận kiểm chứng đa lớp

Bảng sau tổng hợp trạng thái xác minh trên cả 5 lớp kiểm thử độc lập của toàn đồ án:

| Lớp kiểm chứng | Phạm vi & công cụ kiểm tra | Kết quả đo thực tế | Trạng thái |
| :--- | :--- | :--- | :---: |
| **Kiểm tra tĩnh** | `tools/validate_config.py`, `tools/check_p4_source.py` | Cấu hình YAML, 4 hằng số biên dịch, hàm băm `crc16 % 192` và cấu trúc bảng hợp lệ `100%`. | **`PASS`** |
| **Biên dịch & P4Info** | `tools/compile_p4.sh` (4 bảng), `tools/compile-case2-recovery.sh` (5 bảng), `tools/compile-tc1b.sh` | Cả 2 pipeline P4 vượt qua xác thực lược đồ `P4Info`; 2 binary C `epoll` biên dịch sạch `0` cảnh báo. | **`PASS`** |
| **Kiểm thử đơn vị** | `pytest tests/unit` (`168`), `test_tc01.py` (`7`), `demo/test_demo.py` (`6`) | Tổng **`181 / 181`** kiểm thử đạt (`0` lỗi, `0` bỏ qua). | **`PASS`** |
| **Runtime hiệu năng** | `TC01` (`4d526ef9`) và `TC01b` (`551b6e7f`, `5e5051ce`) trên Mininet/BMv2 | `TC01`: `0/10` nấc (`NOT_REACHED`, đỉnh `326,33 RPS`); `TC01b` tối ưu: `8/16` nấc `PASS` (`200→2.000 RPS`, đỉnh `2.942,67 RPS`, bão hòa CPU BMv2 từ `3.000 RPS`). | **`PARTIAL`** |
| **Runtime chức năng & PCAP** | `TC02` (`a0ec2d6c`), `TC03` (`05f945ce`), `TC04` (`9693ed06`) kèm `tcpdump` đa cổng | Toàn bộ `3/3` kịch bản chức năng đạt đủ tiêu chí readback P4Runtime, PCAP ingress/egress và cleanup sạch. | **`PASS`** |

---

## 3.2. Kết quả `TC01` — Cân bằng tải bậc thang `1.000 → 10.000 RPS`

Phiên chạy `TC01` (`run_id: 4d526ef93efd4757b3a1a0d6b3853876`, cửa sổ `3 giây/nấc`, `Connection: close`, harness Python + BMv2 mặc định `86 MB`) ghi nhận số liệu chi tiết của 10 nấc tải như sau:

**Bảng 3.1. Số đo thực nghiệm chi tiết 10 nấc tải của kịch bản `TC01`**

| Mục tiêu (RPS) | Thực phát TCP / Gửi HTTP (RPS) | HTTP 200 (RPS) | Bỏ lỡ bộ phát / Timeout | `p50` / `p95` / `p99` (ms) | Tỷ trọng `s1 / s2 / s3` % (Lệch max) | Đánh giá nấc |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 1.000 (3k yc) | 623,00 / 538,33 | 272,67 | 1.131 / 1.051 | 1.348,58 / 1.495,91 / 1.499,58 | 30,81 / 37,65 / 31,54 (4,32 pp) | **`FAIL`** *(NOT_REACHED)* |
| 2.000 (6k yc) | 610,00 / 489,00 | 257,67 | 4.170 / 1.057 | 1.364,40 / 1.486,35 / 1.496,53 | 35,96 / 31,69 / 32,34 (2,63 pp) | **`FAIL`** *(NOT_REACHED)* |
| 3.000 (9k yc) | 614,00 / 475,00 | 281,33 | 7.158 / 998 | 1.382,25 / 1.483,43 / 1.495,51 | 33,53 / 33,06 / 33,41 (0,28 pp) | **`FAIL`** *(NOT_REACHED)* |
| 4.000 (12k yc) | 627,67 / 493,33 | 300,33 | 10.117 / 982 | 1.356,89 / 1.466,88 / 1.488,90 | 34,52 / 30,63 / 34,85 (2,70 pp) | **`FAIL`** *(NOT_REACHED)* |
| 5.000 (15k yc) | 639,33 / 497,00 | 326,33 | 13.082 / 939 | 1.344,41 / 1.446,13 / 1.480,33 | 34,63 / 32,48 / 32,89 (1,29 pp) | **`FAIL`** *(NOT_REACHED)* |
| 6.000 (18k yc) | 638,33 / 507,67 | 318,33 | 16.085 / 960 | 1.346,91 / 1.450,61 / 1.484,28 | 35,18 / 31,62 / 33,19 (1,85 pp) | **`FAIL`** *(NOT_REACHED)* |
| 7.000 (21k yc) | 639,67 / 510,67 | 317,33 | 19.081 / 967 | 1.339,41 / 1.432,52 / 1.486,98 | 33,72 / 32,98 / 33,30 (0,39 pp) | **`FAIL`** *(NOT_REACHED)* |
| 8.000 (24k yc) | 634,00 / 500,00 | 299,00 | 22.098 / 1.005 | 1.355,28 / 1.451,63 / 1.483,99 | 33,11 / 33,78 / 33,11 (0,45 pp) | **`FAIL`** *(NOT_REACHED)* |
| 9.000 (27k yc) | 645,00 / 516,00 | 320,67 | 25.065 / 973 | 1.349,77 / 1.445,09 / 1.489,14 | 30,98 / 35,86 / 33,16 (2,53 pp) | **`FAIL`** *(NOT_REACHED)* |
| 10.000 (30k yc) | 638,00 / 514,67 | 303,00 | 28.086 / 1.005 | 1.338,75 / 1.453,20 / 1.487,54 | 33,88 / 33,77 / 32,34 (0,99 pp) | **`FAIL`** *(NOT_REACHED)* |

**Phân tích `TC01`:** Xuyên suốt 10 nấc, hàm băm `CRC16-ARC mod 192` giữ tỷ trọng phản hồi giữa `s1`, `s2`, `s3` bám sát mức `33,33%` với độ lệch tối đa chỉ `0,28`–`4,32 pp` (thấp hơn nhiều ngưỡng `10 pp`). Tuy nhiên toàn bộ `10/10` nấc đều ở trạng thái `NOT_REACHED` (`FAIL` theo chuẩn 6 nhãn) vì tốc độ thực phát bị ghìm cứng ở `610`–`645 RPS` và HTTP 200 đạt đỉnh `326,33 RPS`.

---

## 3.3. Kết quả `TC01b` — Thực nghiệm cô lập nút cổ chai (`C epoll + bmv2-opt`)

Trên **đúng tệp biên dịch `load_balancer.json` nguyên bản (`SHA-256: 559cf063...`)**, ba cấu hình đo lần lượt loại bỏ từng nút cổ chai cho thấy sự khác biệt định lượng rõ rệt:

**Bảng 3.2. Đối chiếu trực tiếp 3 bậc cô lập nút cổ chai (`TC01` và hai lượt đối chứng `TC01b`)**

| Kịch bản (Run ID) | Harness & bản dựng BMv2 | Nấc đạt `PASS` | Đỉnh HTTP 200 & `p99@1k` | Đỉnh CPU BMv2 / BE & `ListenDrops` | Trạng thái |
| :--- | :--- | :---: | :--- | :--- | :---: |
| **`TC01`** (`4d526ef9`) | Python `ThreadingHTTPServer` + BMv2 gốc (`86 MB`) | `0 / 10` | `326,33 RPS` · `p99 = 1.499,58 ms` | *Chưa đo tách* | **`FAIL`** |
| **`TC01b` trung gian** (`551b6e7f`) | C `epoll` + BMv2 gốc (`86 MB`, bật logging) | `2 / 14` (`200`, `400`) | `400,00 RPS` (phát đỉnh `4.104 RPS`) | BMv2 `135,8%` · BE `≤ 2,4%` · `0` drops | **`PARTIAL`** |
| **`TC01b` tối ưu** (`5e5051ce`) | C `epoll` + `bmv2-opt` (`3,8 MB`, `-O3`, tắt logging) | **`8 / 16` (`200 → 2.000`)** | **`2.942,67 RPS` (`×9,02`)** · **`p99 = 0,63 ms` (`↓2.388×`)** | BMv2 `157,7%` · BE `≤ 11,8%` · **`0` drops** | **`PARTIAL`** |

*Ghi chú hiệu chuẩn độc lập:* Khi chạy cặp `tc1b-fast-client` / `tc1b-fast-backend` trực tiếp trên loopback (không qua BMv2) ở `10.000 RPS` trong 3 giây, harness ghi nhận **`30.000 / 30.000` kết nối thành công (`10.000,0 RPS`), `0` lỗi, `p50 = 0,22 ms`, `p95 = 0,30 ms`, `p99 = 0,34 ms`**.

**Bảng 3.3. Số đo thực nghiệm chi tiết 16 nấc tải của `TC01b` tối ưu (`5e5051ce`, C `epoll` + `bmv2-opt`, `3s/nấc`)**

| Mục tiêu (RPS) | Thực phát TCP / HTTP 200 (RPS) | Timeout / Bỏ lỡ | `p50` / `p95` / `p99` (ms) | Tỷ trọng `s1 / s2 / s3` % (Lệch) | CPU BMv2 / BE (%) & `SYN Retr.` | Đánh giá nấc |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| 200 | 200,00 / 200,00 | 0 / 0 | 0,71 / 0,87 / 0,95 | 30,33 / 35,83 / 33,83 (3,00 pp) | 14,1 / 0,4 · `0` | **`PASS`** |
| 400 | 400,00 / 400,00 | 0 / 0 | 0,58 / 0,74 / 0,81 | 33,83 / 34,50 / 31,67 (1,67 pp) | 26,8 / 1,8 · `0` | **`PASS`** |
| 500 | 500,00 / 500,00 | 0 / 0 | 0,59 / 0,76 / 0,83 | 33,53 / 34,60 / 31,87 (1,47 pp) | 32,4 / 2,2 · `0` | **`PASS`** |
| 600 | 600,00 / 600,00 | 0 / 0 | 0,56 / 0,73 / 0,84 | 34,39 / 33,83 / 31,78 (1,56 pp) | 39,0 / 2,2 · `0` | **`PASS`** |
| 800 | 800,00 / 800,00 | 0 / 0 | 0,50 / 0,64 / 0,72 | 35,75 / 31,21 / 33,04 (2,42 pp) | 50,7 / 3,2 · `0` | **`PASS`** |
| 1.000 | 1.000,00 / 1.000,00 | 0 / 0 | 0,49 / 0,58 / 0,63 | 33,57 / 33,57 / 32,87 (0,47 pp) | 63,5 / 3,6 · `0` | **`PASS`** |
| 1.500 | 1.500,00 / 1.500,00 | 0 / 0 | 0,46 / 0,52 / 0,55 | 33,20 / 34,96 / 31,84 (1,62 pp) | 92,1 / 5,2 · `0` | **`PASS`** |
| 2.000 | 2.000,00 / 2.000,00 | 0 / 0 | 0,55 / 0,64 / 0,69 | 34,03 / 32,68 / 33,28 (0,70 pp) | 116,0 / 7,0 · `0` | **`PASS`** |
| 3.000 | 3.000,00 / 2.942,67 | 172 / 0 | 170,45 / 1.054,33 / 1.316,00 | 33,95 / 33,73 / 32,32 (1,02 pp) | 133,4 / 9,3 · `587` | **`FAIL`** |
| 4.000 | 4.000,00 / 2.881,00 | 3.357 / 0 | 180,77 / 1.295,33 / 1.396,10 | 33,54 / 33,61 / 32,85 (0,49 pp) | 147,4 / 10,5 · `2.031` | **`FAIL`** *(NOT_REACHED)* |
| 5.000 | 5.000,00 / 2.770,33 | 6.689 / 0 | 182,10 / 1.317,77 / 1.390,63 | 33,94 / 33,38 / 32,68 (0,65 pp) | 153,0 / 11,1 · `3.348` | **`FAIL`** *(NOT_REACHED)* |
| 6.000 | 5.743,67 / 2.650,00 | 9.281 / 769 | 184,31 / 1.351,21 / 1.423,09 | 33,28 / 33,77 / 32,94 (0,44 pp) | 155,2 / 11,7 · `4.381` | **`FAIL`** *(NOT_REACHED)* |
| 7.000 | 5.774,67 / 2.556,33 | 9.655 / 3.676 | 185,36 / 1.344,19 / 1.429,48 | 33,03 / 33,43 / 33,54 (0,30 pp) | 157,7 / 11,8 · `4.785` | **`FAIL`** *(NOT_REACHED)* |
| 8.000 | 5.809,33 / 2.497,00 | 9.937 / 6.572 | 185,18 / 1.326,59 / 1.440,70 | 33,15 / 33,65 / 33,20 (0,32 pp) | 153,2 / 11,3 · `5.213` | **`FAIL`** *(NOT_REACHED)* |
| 9.000 | 5.840,33 / 2.482,33 | 10.074 / 9.479 | 185,94 / 1.353,81 / 1.433,60 | 34,24 / 33,62 / 32,13 (1,20 pp) | 154,7 / 11,1 · `5.516` | **`FAIL`** *(NOT_REACHED)* |
| 10.000 | 5.855,67 / 2.450,33 | 10.216 / 12.433 | 188,92 / 1.311,28 / 1.438,68 | 33,63 / 33,85 / 32,53 (0,81 pp) | 153,3 / 11,2 · `5.938` | **`FAIL`** *(NOT_REACHED)* |

**Phân tích `TC01b`:** Trong dải `200`–`2.000 RPS`, CPU `bmv2-opt` tăng tuyến tính từ `14,1%` lên `116,0%` (`~20.000` gói/giây qua `veth`/userspace), độ trễ `p99` luôn dưới `1 ms` (`0,55`–`0,95 ms`), `0` lỗi và `0` `SYN Retrans`. Từ `3.000 RPS` trở lên, `bmv2-opt` vượt `133,4%` và bão hòa ở `157,7%` CPU (trên 2 lõi vật lý) nên bắt đầu rơi gói `SYN` (`587` → `5.938`), trong khi cả 3 backend chỉ tiêu tốn tối đa `11,8%` CPU và ghi nhận **`0` `ListenDrops` / `0` `ListenOverflows`**. Trên toàn dải `1.000`–`10.000 RPS`, độ lệch phân tải chỉ từ `0,30` đến `1,62 pp` và readback sau tải giữ nguyên `205/205` mục.

---

## 3.4. Kết quả `TC02` — Chịu lỗi `s2` và phục hồi có bảo vệ kết nối mẫu

Phiên chạy `TC02` (`run_id: a0ec2d6c17c14c6284ff436bef7eff7d`, pipeline 5 bảng `build/case2-recovery.json`) tách bạch số đo theo 3 pha hoạt động liên tiếp:

**Bảng 3.4. Số đo tách riêng từng giai đoạn của kịch bản `TC02`**

| Giai đoạn | Bucket (`s1/s2/s3`) & thay đổi | Kết quả lưu lượng HTTP 200 | Thời gian hội tụ đo được | Bằng chứng PCAP & kết nối mẫu | Trạng thái |
| :--- | :---: | :--- | :--- | :--- | :---: |
| **1. Nền (Baseline)** | `64 / 64 / 64` (205 mục) | `48 / 48` (`s1=14, s2=14, s3=20`) | Readback `205/205` mục | 4 PCAP (`eth1=192`, `eth5=168`, `eth6=168`, `eth7=240` gói), 100% checksum TCP hợp lệ | **`PASS`** |
| **2. Hạ `s2` (Failover)** | `96 / 0 / 96` (`64` đổi / `128` giữ) | `48 / 48` (`s1=30, s2=0, s3=18`) | Phát hiện: `1.040,97 ms` · Cập nhật bảng: **`38,96 ms`** · Tổng: `1.079,93 ms` | `lb-eth5=360` gói, **`lb-eth6=0` gói**, `lb-eth7=216` gói (0 gói tới `s2`) | **`PASS`** |
| **3. Phục hồi `s2` (`flow_pin`)** | `64 / 64 / 64` (`64` trả / `128` giữ) | 2 socket ghim: **`6 / 6` OK** · Luồng mới: **`48 / 48`** (`s1=14, s2=13, s3=21`) | Phát hiện khỏe: `1.389,43 ms` · Cập nhật bảng: **`146,38 ms`** · Tổng: `1.535,81 ms` | 2 kết nối mẫu giữ nguyên socket & backend, `0` reconnect, `0` TCP retrans phía client; luồng mới về `s2` | **`PASS`** |

**Bảng 3.5. Chi tiết hai kết nối TCP mẫu truyền dở xuyên qua thời điểm trả 64 bucket về `s2` (`TC02`)**

| Kết nối mẫu (5-tuple) | Bucket gốc `s2` & BE ghim | Trước failback (`before`) | Xuyên qua failback (`crossing`) | Sau failback (`after`) | Reconnect / `TCP_INFO` Retrans |
| :--- | :---: | :--- | :--- | :--- | :---: |
| `c1:34001 → 10.0.0.100:80` | `#79` → `s1` | `HTTP 200` (`s1`, port `34001`) | Nửa đầu đã ACK → hoàn tất `HTTP 200` (`s1`, port `34001`) | `HTTP 200` (`s1`, port `34001`) | **`0` / `0`** |
| `c1:34006 → 10.0.0.100:80` | `#190` → `s3` | `HTTP 200` (`s3`, port `34006`) | Nửa đầu đã ACK → hoàn tất `HTTP 200` (`s3`, port `34006`) | `HTTP 200` (`s3`, port `34006`) | **`0` / `0`** |

**Phân tích `TC02`:** Kịch bản đạt **`PASS`** trọn vẹn. Sau khi hoàn tất 6 yêu cầu trên 2 socket ghim và xác nhận luồng mới đi lại được tới `s2`, runner đã đóng socket mẫu và đọc lại bảng xác nhận gỡ sạch mục `flow_pin`.

---

## 3.5. Kết quả `TC03` — Hạ toàn bộ ba máy chủ backend (`fail-closed`)

Phiên chạy `TC03` (`run_id: 05f945cef0b24690a0cc4b1200e738a4`, pipeline 4 bảng chuẩn) xác nhận hành vi đóng an toàn khi đồng thời dừng dịch vụ dữ liệu của `s1`, `s2` và `s3`:

**Bảng 3.6. Kết quả thực nghiệm kịch bản `TC03` (toàn bộ 3 backend ngừng hoạt động)**

| Tiêu chí kiểm chứng | Kết quả đo thực tế | Trạng thái |
| :--- | :--- | :---: |
| Chuyển trạng thái sức khỏe (`s1 / s2 / s3`) | Từ `HTTP 200 / 200 / 200` chuyển sang `DOWN` sau đúng 3 lần `HTTP 503` liên tiếp mỗi máy | **`PASS`** |
| Đọc lại bảng `bucket_to_server` qua P4Runtime | Xác nhận đủ **`192 / 192`** mục hành động `MyIngress.drop_default` | **`PASS`** |
| Bắt gói PCAP cổng vào switch (`lb-eth1`) | Bắt được **`3` gói** khớp đủ 3 cổng nguồn probe (`32200: 1`, `32201: 1`, `32202: 1`) | **`PASS`** |
| Bắt gói PCAP 3 cổng backend (`lb-eth5 / 6 / 7`) | **`s1 = 0`**, **`s2 = 0`**, **`s3 = 0`** (cả 3 tệp PCAP chỉ chứa header rỗng `24 bytes`) | **`PASS`** |
| Phản hồi HTTP tại client | **`0` HTTP 200** — cả `3/3` probe hết hạn kết nối (`curl exit 28`) đúng kỳ vọng `silent drop` | **`PASS`** |

---

## 3.6. Kết quả `TC04` — Mở rộng ngang thêm máy chủ `s4`

Phiên chạy `TC04` (`run_id: 9693ed06283b49ecbad8f81ebc2f2213`, pipeline 4 bảng chuẩn trên topology 8 cổng) ghi nhận kết quả kiểm chứng từng bước như sau:

**Bảng 3.7. Kết quả thực nghiệm kịch bản mở rộng ngang `TC04` (3 → 4 backend)**

| Tiêu chí kiểm chứng | Kết quả đo thực tế | Trạng thái |
| :--- | :--- | :---: |
| Nạp luật tiên quyết cho `s4` khi bucket vẫn `64/64/64` | Readback **`208`** mục (`backend_ips`, `ipv4_forward_tbl`, `reverse_nat` đã bổ sung `s4`), 18 luồng nền đi vào `s1=7`, `s2=1`, `s3=10` | **`PASS`** |
| Xác minh sức khỏe và dịch vụ dữ liệu `s4` | Health probe từ `probe`: **`[200, 200, 200]`** · Data trực tiếp `s4:8080`: **`HTTP 200 (s4)`** | **`PASS`** |
| Kiểm tra kết nối cũ trước khi chuyển bảng | Xác nhận **`0`** kết nối cũ còn mở trước thời điểm cutover | **`PASS`** |
| Cập nhật bảng `bucket_to_server` sang 4 máy chủ | Đổi đúng **`48` bucket** (`16` từ mỗi `s1`, `s2`, `s3`), giữ nguyên **`144` bucket** · Phân bổ cuối **`48 / 48 / 48 / 48`** (`208` mục) | **`PASS`** |
| Phân tải `48` luồng mới qua VIP `10.0.0.100:80` | `48/48` HTTP 200 phân bố đủ 4 máy chủ: **`s1 = 18`**, **`s2 = 6`**, **`s3 = 12`**, **`s4 = 12`** | **`PASS`** |
| Bằng chứng PCAP NAT 2 chiều trên cùng luồng (`c1:33203`) | Đạt `4/4` điều kiện: `10.0.0.1:33203 → 10.0.0.100:80` (`lb-eth1`) → DNAT `10.0.0.14:8080` (`dmac=02:00:00:00:00:14` trên `lb-eth8`) → phản hồi `s4` → Reverse SNAT `10.0.0.100:80` (`smac=02:00:00:00:00:64` trên `lb-eth1`) | **`PASS`** |

---

## 3.7. Bảng tổng hợp kết quả 5 kịch bản thực nghiệm

**Bảng 3.8. Tổng hợp kết quả toàn bộ 5 kịch bản thực nghiệm (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`)**

| STT | Kịch bản kiểm thử | Phạm vi & pipeline | Chỉ số xác minh nổi bật | Trạng thái |
| :---: | :--- | :--- | :--- | :---: |
| 1 | **`TC01`** — Bậc tải `1k → 10k RPS` | 4 bảng (`load_balancer.json`), Python + BMv2 gốc | Thực phát `610–645 RPS`, đỉnh HTTP 200 `326,33 RPS`, `p95` `1.433–1.496 ms`, lệch tỷ trọng `0,28–4,32 pp` (`0/10` nấc đạt ngưỡng phát). | **`FAIL`** |
| 2 | **`TC01b`** — Cô lập nút cổ chai | Cùng `load_balancer.json`, C `epoll` + `bmv2-opt` | Loopback `10.000 RPS` (`0` lỗi). **PASS `8/16` nấc `200→2.000 RPS`** (`p99@1k = 0,63 ms`), đỉnh **`2.942,67 RPS` (`×9,02`)**, lệch `1k–10k` `0,30–1,62 pp`, `0` `ListenDrops`, bão hòa CPU BMv2 `157,7%` từ `3.000 RPS`. | **`PARTIAL`** |
| 3 | **`TC02`** — Failover `s2` & phục hồi `flow_pin` | 5 bảng (`case2-recovery.json`), có `flow_pin` | Failover `64` đổi / `128` giữ trong `38,96 ms` (`0` gói về `s2`); phục hồi giữ `6/6` HTTP 200 trên 2 socket mẫu (`0` reconnect, `0` retrans) và `s2` nhận `13/48` luồng mới. | **`PASS`** |
| 4 | **`TC03`** — Hạ cả 3 backend (`fail-closed`) | 4 bảng (`load_balancer.json`) | Readback `192/192` luật `drop_default`; PCAP 4 cổng: `3` gói vào switch, `0/0/0` gói ra backend, `0` HTTP 200 (`3/3` timeout). | **`PASS`** |
| 5 | **`TC04`** — Mở rộng ngang thêm `s4` | 4 bảng (`load_balancer.json`), topology 8 cổng | Health `s4` `3/3` và drain trước cutover; `48` đổi / `144` giữ (`48×4`); `s4` nhận `12/48` luồng mới, PCAP xác nhận NAT 2 chiều đúng `4/4`. | **`PASS`** |

---

## 3.8. Bảng đối chiếu mã băm toàn vẹn (`SHA-256`) các tệp biên dịch và bằng chứng

Toàn bộ các tệp mã nguồn P4, artifact biên dịch, binary đo tải C `epoll` và 6 tệp kết quả thực nghiệm JSON (lưu tại `final-report-evidence/v2/` trên commit `03966f1`) đã được tính và xác thực `SHA-256`:

**Bảng 3.9. Danh mục mã băm toàn vẹn `SHA-256` các artifact và bằng chứng thực nghiệm**

| Tập tin / Artifact | Loại | Đường dẫn / Vai trò | Mã băm `SHA-256` | Trạng thái |
| :--- | :--- | :--- | :--- | :---: |
| `load_balancer.p4` | Mã nguồn `P4_16` | `p4src/load_balancer.p4` (4 bảng chuẩn) | `c12f5802af1368201027119e7b2726b2afa205b193af57c5526c08d8bebe8246` | **`PASS`** |
| `load_balancer_case2.p4` | Mã nguồn `P4_16` | `p4src/load_balancer_case2.p4` (5 bảng `flow_pin`) | `420f8693ea903f7a949c4ef99893064218ed9940291010b649d26167864e8de5` | **`PASS`** |
| `load_balancer.json` | Pipeline BMv2 | `build/load_balancer.json` (dùng cho `TC01`, `TC01b`, `TC03`, `TC04`) | `559cf0631a5c1ee558ba0fc70d51e7774d43f81682b243c2c7066dcb51bf05e3` | **`PASS`** |
| `load_balancer.p4info.txt` | Lược đồ `P4Info` | `build/load_balancer.p4info.txt` (4 bảng) | `d40505bcb17dba2d7c2a8d7fd3c082872ba53423c0bc252319c742827ff73b17` | **`PASS`** |
| `case2-recovery.json` (biên dịch trên `main`) | Pipeline BMv2 | `build/case2-recovery.json` (từ `p4src/load_balancer_case2.p4`; cùng `P4Info` `324547e9...` với bản chạy `TC02` `a0ec2d6c` có `bmv2_json_sha256: 972241cbc89fe29d41ecc50889c60e0788512b3d97ea6f786673411c8c41b34c` do khác tiền tố tên tệp nguồn trong metadata biên dịch) | `d41ba5290135e04b128031ac3cbe591c24f202121ccb3516bc8c0f007dd79c52` | **`PASS`** |
| `case2-recovery.p4info.txt` | Lược đồ `P4Info` | `build/case2-recovery.p4info.txt` (5 bảng) | `324547e9880886da5d65cebce23ddae78a3eb1d58a9093ba8bb4e08420c37a1c` | **`PASS`** |
| `tc1b-fast-backend` | Binary C `epoll` | `build/tc1b-fast-backend` (backend `TC01b`) | `301756f2ee6a9a6338096788220e00d00b0f88550a95f263ca674ce9aa501ad0` | **`PASS`** |
| `tc1b-fast-client` | Binary C `epoll` | `build/tc1b-fast-client` (client `TC01b`) | `6389f516805d8691ce4b9ea2af5126833ac5c12d9a53099257d0c794b1f7c242` | **`PASS`** |
| `tc01-4d526ef9-result.json` | Bằng chứng JSON | `final-report-evidence/v2/` (`TC01`, `190.624 B`) | `4fa4811624f4d473d44c6e212dc737d21788b1f20259fe8b8976ce3f3e4ab9d7` | **`PASS`** |
| `tc1b-default-551b6e7f-result.json` | Bằng chứng JSON | `final-report-evidence/v2/` (`TC01b` BMv2 gốc, `98.824 B`) | `6e0bca96dddfef9971b841e2b27ce9f29149e70522f1f573b4fe6702bb708b75` | **`PASS`** |
| `tc1b-opt-5e5051ce-result.json` | Bằng chứng JSON | `final-report-evidence/v2/` (`TC01b` `bmv2-opt`, `103.103 B`) | `456a1f99f78ab393b747b33ac6838b0992565b2cc9e2b5e50d051c73a268cfea` | **`PASS`** |
| `tc02-a0ec2d6c-result.json` | Bằng chứng JSON | `final-report-evidence/v2/` (`TC02`, `1.295.782 B`) | `493179229a9ec895078639469fd7d7fb8ecc3f9cbcadd743addc6e2868080de7` | **`PASS`** |
| `tc03-05f945ce-result.json` | Bằng chứng JSON | `final-report-evidence/v2/` (`TC03`, `193.153 B`) | `d565539cf94defb6dd2720b825211e5be5cbce55b5d86ca483a0c5b318d1573a` | **`PASS`** |
| `tc04-9693ed06-result.json` | Bằng chứng JSON | `final-report-evidence/v2/` (`TC04`, `310.144 B`) | `79f79b219e9e90c1e354beb161f25a95cad44d963fde8e1e1138a4cec45e1eca` | **`PASS`** |

---

## 3.9. Đối chiếu mục tiêu thực tế và danh mục hạng mục `NOT VERIFIED` / `NOT RUN`

Đối chiếu trực tiếp giữa mục tiêu đề ra ở Mục 1.3 và kết quả thực nghiệm cho thấy các mục tiêu về thiết kế pipeline `P4_16`, bộ điều khiển `P4Runtime`, chịu lỗi (`TC02`), đóng an toàn (`TC03`) và mở rộng ngang (`TC04`) đều hoàn thành `100%`; mục tiêu đo tải đạt mức `PARTIAL` ở `TC01b` (`PASS` đến `2.000 RPS`, đỉnh `2.942,67 RPS`, định lượng rõ trần BMv2 userspace). Nhằm bảo đảm tính trung thực khoa học, các hạng mục ngoài phạm vi bằng chứng trực tiếp được ghi nhận minh bạch tại bảng sau:

**Bảng 3.10. Tổng hợp các hạng mục `NOT VERIFIED` và `NOT RUN` trong phạm vi đồ án**

| Hạng mục | Trạng thái | Lý do kỹ thuật & giới hạn phạm vi |
| :--- | :---: | :--- |
| Bảo toàn 0 mất gói chiều ngược tại switch cho mọi kết nối tùy ý trong `TC02` | **`NOT VERIFIED`** | `TC02` xác minh `0` reconnect và `0` tăng `TCP_INFO` retransmission phía client cho 2 kết nối TCP mẫu đã đăng ký trong `flow_pin`; chưa chứng minh cho lưu lượng bất kỳ không đăng ký hoặc mất gói chiều ngược ngoài 2 socket mẫu. |
| Thông lượng bền tải `4.000`–`10.000 RPS` với `Connection: close` qua switch | **`BLOCKED`** | Bị chặn bởi trần CPU userspace của `bmv2-opt` trên phần cứng 2 lõi (`147,4`–`157,7%` CPU); cần dataplane `eBPF/XDP`, `P4-DPDK` hoặc P4 ASIC. |
| Đối chuẩn hiệu năng trực tiếp với `IPVS` hoặc `HAProxy` trên cùng topology | **`NOT RUN`** | Ngoài phạm vi bài thực nghiệm hiện tại; dự kiến triển khai ở bước phát triển tiếp theo. |
| Xử lý động giao thức ARP / ICMP cho VIP và cân bằng tải có trọng số không đều | **`NOT RUN`** | Thiết kế hiện hành sử dụng ARP tĩnh và trọng số đồng đều trên 192 bucket. |

---

# PHẦN 4. KẾT LUẬN VÀ HƯỚNG PHÁT TRIỂN

## 4.1. Tổng kết kết quả và mức độ hoàn thành

Đồ án đã hoàn thành thiết kế, hiện thực và kiểm chứng thực nghiệm bộ cân bằng tải lớp 4 trên nền tảng `P4_16`, `BMv2`, `P4Runtime` và `Mininet`:

1. Xây dựng hoàn chỉnh hai biến thể pipeline `P4_16` (`p4src/load_balancer.p4` 4 bảng chuẩn và `p4src/load_balancer_case2.p4` 5 bảng có `flow_pin`) thực hiện băm 5-tuple `CRC16-ARC mod 192`, DNAT/Reverse SNAT kèm cập nhật checksum TCP tăng dần theo RFC 1624 và ngăn chặn truy cập vượt mặt `DIP:8080`.
2. Hiện thực bộ điều khiển `P4Runtime` có kiểm tra sức khỏe chống dao động, lập kế hoạch chuyển đổi bucket chọn lọc, đồng bộ trạng thái đích xác nhận bằng đọc lại chính xác và đạt `181/181` kiểm thử đơn vị (`PASS`).
3. Thực thi đầy đủ 5 kịch bản thực nghiệm (`TC01`, `TC01b`, `TC02`, `TC03`, `TC04`) trong môi trường Mininet/BMv2 cô lập: đạt **`PASS`** trọn vẹn ở cả 3 kịch bản chức năng (`TC02`, `TC03`, `TC04`), ghi nhận trung thực giới hạn ở `TC01` (`FAIL` / `NOT_REACHED`, đỉnh `326,33 RPS`) và chứng minh định lượng qua `TC01b` (`PARTIAL`: **`PASS` 8 nấc từ `200` đến `2.000 RPS`**, `p99 = 0,63 ms` tại `1.000 RPS`, đỉnh **`2.942,67 RPS`** tăng `9,02×`, độ lệch phân tải chỉ `0,30`–`1,62 pp` trên cùng tệp `load_balancer.json` nguyên bản).
4. Hợp nhất toàn bộ mã nguồn, bộ kiểm thử, tài liệu, 6 tệp `result.json` bằng chứng (kèm `manifest.sha256`) và web dashboard vào nhánh `main` tại `https://github.com/CuongUIT-ATTT/CNMKLT-project` (commit `03966f1`).

## 4.2. Hạn chế còn tồn tại

- **Trần hiệu năng của switch phần mềm BMv2 userspace:** Ngay cả khi đã gỡ bỏ nút cổ chai harness Python bằng C `epoll` và tắt logging macros bằng `bmv2-opt` (`TC01b`), BMv2 trên CPU 2 lõi vẫn bão hòa ở `~157,7%` CPU từ `3.000 RPS` trở lên, chưa đạt được dải `4.000`–`10.000 RPS` trong chế độ `Connection: close`.
- **Phạm vi bảo vệ kết nối còn mang tính kiểm soát:** Bảng `flow_pin` ở `TC02` yêu cầu đăng ký tường minh 5-tuple mẫu từ control plane và `TC04` giả định rút kết nối cũ trước cutover; chưa có cơ chế tự học trạng thái kết nối tự động (stateful conntrack) tại data plane.
- **Giả định mạng phòng thí nghiệm:** Hệ thống yêu cầu cấu hình ARP tĩnh, chưa có đối chuẩn hiệu năng trực tiếp với `IPVS`/`HAProxy` và các khung hình chụp terminal/dashboard gốc cần chèn ảnh từ phiên chụp thực tế trước khi nộp bản in cuối.

## 4.3. Đề xuất hướng cải tiến và phát triển kiến trúc

1. **Tự động lưu dấu kết nối tại data plane:** Kết hợp bảng băm nhất quán Maglev [5] với cấu trúc thanh ghi/bảng trạng thái P4 theo hướng tiếp cận SilkRoad [4] để tự động ghi nhớ ánh xạ các kết nối TCP đang hoạt động ngay trong pipeline khi failover hoặc mở rộng ngang.
2. **Chuyển dịch sang mặt phẳng dữ liệu tốc độ dây:** Biên dịch chương trình `P4_16` sang đích `eBPF/XDP` (qua `p4c-ebpf`/`NIKSS`), `P4-DPDK` hoặc switch phần cứng P4 để vượt qua trần userspace `~2.943 RPS` của BMv2, kiểm chứng trọn vẹn dải `4.000`–`10.000+ RPS` và đối chuẩn song song với `IPVS`/`HAProxy`.
3. **Hoàn thiện năng lực vận hành thực tế:** Hỗ trợ phân tải theo trọng số không đồng đều giữa các backend, bổ sung xử lý ARP/ICMP cho VIP và giám sát sức khỏe đa giao thức (TCP/HTTP/gRPC).

---

# TÀI LIỆU THAM KHẢO

[1] P. Bosshart et al., "P4: Programming Protocol-Independent Packet Processors," *ACM SIGCOMM Computer Communication Review*, vol. 44, no. 3, pp. 87–95, Jul. 2014.

[2] The P4 Language Consortium, *P4_16 Language Specification*, Version 1.2.4, May 2023. [Online]. Available: https://p4.org/p4-spec/docs/P4-16-spec.html

[3] The P4.org API Working Group, *P4Runtime Specification*, Version 1.3.0, Dec. 2020. [Online]. Available: https://p4.org/p4-spec/p4runtime/main/P4Runtime-Spec.html

[4] R. Miao, H. Zeng, C. Kim, J. Lee, and M. Yu, "SilkRoad: Making Stateful Layer-4 Load Balancing Fast and Cheap Using Switching ASICs," in *Proc. ACM SIGCOMM 2017*, Los Angeles, CA, USA, Aug. 2017, pp. 15–28.

[5] D. E. Eisenbud et al., "Maglev: A Fast and Reliable Software Network Load Balancer," in *Proc. 13th USENIX Symposium on Networked Systems Design and Implementation (NSDI '16)*, Santa Clara, CA, USA, Mar. 2016, pp. 523–535.

[6] P4Lang, *Behavioral Model (BMv2) — Reference P4 Software Switch* (`simple_switch_grpc`). [Online]. Available: https://github.com/p4lang/behavioral-model

[7] A. Rijsinghani, *Computation of the Internet Checksum via Incremental Update*, IETF RFC 1624, May 1994. [Online]. Available: https://datatracker.ietf.org/doc/html/rfc1624

[8] B. Lantz, B. Heller, and N. McKeown, "A Network in a Laptop: Rapid Prototyping for Software-Defined Networks," in *Proc. 9th ACM SIGCOMM Workshop on Hot Topics in Networks (HotNets-IX)*, Monterey, CA, USA, Oct. 2010.

[9] Phạm Hùng Cường, *Kho mã nguồn và gói bằng chứng thực nghiệm CNMKLT-project* (nhánh `main`, commit `03966f1`), 2026. [Online]. Available: https://github.com/CuongUIT-ATTT/CNMKLT-project

---

# PHỤ LỤC: CHECKLIST 12 TIÊU CHUẨN NGHIỆM THU

| STT | Tiêu chuẩn nghiệm thu học thuật | Trạng thái | Ghi chú kiểm tra thực tế |
| :---: | :--- | :---: | :--- |
| 1 | Đúng cấu trúc báo cáo học thuật 4 phần | **`PASS`** | Đủ Trang bìa, Mục lục, Tóm tắt, 4 phần chính, Tài liệu tham khảo và Phụ lục. |
| 2 | Có mục tiêu, phạm vi và môi trường thực nghiệm | **`PASS`** | Trình bày đầy đủ tại Mục 1.2, 1.3 và Bảng thông số thực tế Mục 1.5. |
| 3 | Mỗi bước triển khai đủ 8 thành phần chuẩn | **`PASS`** | Cả 5 bước triển khai (Mục 2.2) đều có đủ 8 thành phần, không dùng ký hiệu cột mốc nội bộ. |
| 4 | Câu lệnh và kết quả đúng với thực tế | **`PASS`** | Khớp chính xác mã nguồn và kết quả đo thật trên kho `CuongUIT-ATTT/CNMKLT-project` (`03966f1`). |
| 5 | Có vị trí ảnh minh chứng gốc & quy tắc che dữ liệu | **`PARTIAL`** | Đã đặt đủ 4 khung chờ ảnh gốc (`Hình 2.2`–`Hình 2.5`) kèm lệnh chụp và quy tắc `[REDACTED_*]`; cần chèn ảnh PNG chụp màn hình thật trước khi in nộp. |
| 6 | Có bảng tổng hợp kết quả và bảng mã băm toàn vẹn | **`PASS`** | Đầy đủ Bảng 3.8 (5 kịch bản `TC01`, `TC01b`, `TC02`, `TC03`, `TC04`) và Bảng 3.9 (`14` mã `SHA-256`). |
| 7 | Có phân tích nguyên nhân và cơ chế đủ 6 chiều | **`PASS`** | Phân tích đủ 6 chiều cho 4 vấn đề kỹ thuật trọng tâm tại Mục 2.3.1–2.3.4. |
| 8 | Phân biệt chặt 6 nhãn trạng thái đánh giá | **`PASS`** | Áp dụng nhất quán `PASS`, `FAIL`, `PARTIAL`, `NOT VERIFIED`, `BLOCKED`, `NOT RUN`. |
| 9 | Nêu đầy đủ hạn chế và hạng mục chưa xác minh | **`PASS`** | Trình bày minh bạch tại Bảng 3.10 và Mục 4.2. |
| 10 | Kết luận không vượt quá phạm vi bằng chứng | **`PASS`** | Phân tách rõ thuật toán P4 với trần BMv2 userspace và phạm vi 2 kết nối mẫu của `TC02`. |
| 11 | Có tài liệu tham khảo chính thống chuẩn IEEE | **`PASS`** | Đầy đủ 9 nguồn trích dẫn chuẩn IEEE (`[1]`–`[9]`). |
| 12 | Kiểm tra DOCX, Unicode và bảng biểu không tràn lề | **`PASS`** | Đã xuất và kiểm định tự động bản A4 DOCX bằng `md_to_academic_docx.py --verify` (bảng cố định `≤ 16,50 cm`, ngắt mềm `SHA-256`). |
