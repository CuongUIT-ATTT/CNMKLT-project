<div align="center">

**ĐẠI HỌC QUỐC GIA THÀNH PHỐ HỒ CHÍ MINH**  
**TRƯỜNG ĐẠI HỌC CÔNG NGHỆ THÔNG TIN**  
**KHOA MẠNG MÁY TÍNH VÀ TRUYỀN THÔNG**

---

# BÁO CÁO ĐỒ ÁN MÔN HỌC

## THIẾT KẾ, TRIỂN KHAI VÀ ĐÁNH GIÁ BỘ CÂN BẰNG TẢI LỚP 4 TRÊN NỀN TẢNG P4/SDN

**Học phần:** Công nghệ mạng khả lập trình  
**Sinh viên thực hiện:** Phạm Hùng Cường  
**MSSV:** 23520206  
**Email:** 23520206@gm.uit.edu.vn  
**Ngày hoàn thành:** 17/12/2026

</div>

---

## TÓM TẮT

Báo cáo trình bày quá trình thiết kế, hiện thực và đánh giá thực nghiệm một **bộ cân bằng tải lớp 4 (Layer-4 Load Balancer)** trên kiến trúc mạng định nghĩa bằng phần mềm (SDN) sử dụng ngôn ngữ lập trình mặt phẳng dữ liệu `P4_16`, bộ chuyển mạch tham chiếu `BMv2` (`simple_switch_grpc`) và giao thức điều khiển `P4Runtime` trong môi trường mô phỏng `Mininet`. Hệ thống tiếp nhận lưu lượng TCP từ nhiều client hướng tới một địa chỉ dịch vụ ảo duy nhất (VIP `10.0.0.100:80`), phân phối luồng dựa trên hàm băm 5-tuple `CRC16-ARC mod 192`, thực hiện dịch địa chỉ đích (DNAT) sang cụm máy chủ thực (`10.0.0.11–14:8080`) kèm cập nhật checksum TCP tăng dần theo chuẩn RFC 1624, khôi phục địa chỉ VIP ở chiều phản hồi (Reverse SNAT) và ngăn chặn mọi kết nối đi thẳng vào cổng dữ liệu máy chủ thực.

Ở mặt phẳng điều khiển, bộ điều khiển Python thực hiện giám sát sức khỏe định kỳ, tính toán ánh xạ bucket chọn lọc nhằm giảm tối đa số luồng bị ảnh hưởng khi có sự cố hoặc mở rộng, đồng thời áp dụng cơ chế đồng bộ theo trạng thái đích (desired-state reconciliation) có xác nhận đọc lại (exact readback) qua `P4Runtime`. Hệ thống được đánh giá thực nghiệm qua bốn kịch bản trọng tâm:

1. **Cân bằng tải bậc thang (`1.000`–`10.000 RPS` — `TC01`) và thực nghiệm cô lập nút cổ chai (`TC01b`):** Đánh giá độ đều phân tải và giới hạn thông lượng thực tế của switch phần mềm BMv2 qua 10 mức tải; ở `TC01`, hàm băm phân phối đều giữa 3 máy chủ (độ lệch tối đa `0,28`–`4,32` điểm phần trăm), nhưng trần xử lý trên CPU 2 lõi với harness Python và bản dựng BMv2 mặc định chỉ đạt `610`–`645` kết nối/giây (`258`–`326` HTTP 200/giây, `NOT_REACHED`). Thực nghiệm đối chứng bổ sung **`TC01b`** giữ nguyên tuyệt đối tệp biên dịch `load_balancer.json` (`SHA-256: 559cf063...`) và thuật toán băm `CRC16-ARC mod 192`, chỉ thay harness sang C `epoll` (hiệu chuẩn loopback đạt `10.000,0 RPS`, `p99 = 0,34 ms`, `0` lỗi) và biên dịch BMv2 không bật logging macros (`-O3 -march=native --disable-logging-macros --disable-elogger`, `3,8 MB` so với `86 MB`), qua đó đạt **`PASS` liên tiếp 8 nấc từ `200` đến `2.000 RPS`** (`0` lỗi, `p99 = 0,63 ms` tại `1.000 RPS` — giảm `2.388×`), đỉnh **`2.942,67` HTTP 200/giây** (`9,02×` `TC01`) và độ lệch phân tải chỉ `0,30`–`1,62` điểm phần trăm trên dải `1.000`–`10.000 RPS` với `0` `ListenDrops` trước khi CPU userspace của BMv2 bão hòa (`157,7%`). Kết quả chứng minh định lượng nút cổ chai ở `TC01` đến từ harness và bản dựng BMv2 mặc định chứ không nằm ở thuật toán cân bằng tải P4.
2. **Chịu lỗi đơn điểm và phục hồi có bảo vệ kết nối:** Khi máy chủ `s2` ngừng hoạt động, hệ thống phát hiện trong `1.040,97 ms` và chuyển đổi đúng `64/192` bucket trong `38,96 ms` (giữ nguyên `128` bucket của `s1`/`s3`, `0` gói tin đi tới `s2`). Khi `s2` phục hồi, bảng ghim 5-tuple (`flow_pin`) bảo vệ thành công hai kết nối TCP mẫu đang truyền dở yêu cầu trên `s1` và `s3` hoàn tất `6/6` HTTP 200 với `0` lần kết nối lại và `0` gói truyền lại TCP phía client, đồng thời các luồng mới quay lại được `s2` (`13/48` luồng).
3. **Đóng an toàn khi toàn cụm ngừng hoạt động (fail-closed):** Khi cả ba máy chủ `s1`, `s2`, `s3` đều dừng, bộ điều khiển nạp và xác nhận đủ `192/192` luật thả gói; bắt gói đồng thời 4 cổng chứng minh `3/3` gói thử đi vào switch đều bị chặn, `0` gói thoát ra bất kỳ cổng máy chủ nào và `0` phản hồi HTTP 200.
4. **Mở rộng ngang thêm máy chủ `s4`:** Sau khi xác minh kết nối, sức khỏe và nạp trước các luật định tuyến/NAT cho `s4`, hệ thống chuyển đúng `48/192` bucket (`16` từ mỗi máy chủ cũ) sang `s4`, giữ nguyên `144` bucket, đạt phân bổ cuối `48/48/48/48`; lưu lượng mới qua VIP đạt đủ 4 máy chủ (`s4` nhận `12/48` luồng) và bắt gói xác nhận biến đổi NAT đúng cả hai chiều.

**Từ khóa:** `P4_16`; `P4Runtime`; `BMv2`; `Mininet`; cân bằng tải lớp 4; `CRC16-ARC`; DNAT; Reverse SNAT; RFC 1624; failover; scale-out.

---

## DANH MỤC TỪ VIẾT TẮT

| Ký hiệu | Thuật ngữ tiếng Anh | Diễn giải |
| :--- | :--- | :--- |
| **ARP** | Address Resolution Protocol | Giao thức phân giải địa chỉ IP sang địa chỉ MAC. |
| **BMv2** | Behavioral Model version 2 | Bộ chuyển mạch phần mềm tham chiếu thực thi chương trình `P4_16`. |
| **CRC16-ARC** | Cyclic Redundancy Check 16-bit (ARC) | Thuật toán băm 16-bit dùng ánh xạ 5-tuple TCP vào 192 bucket. |
| **DIP** | Direct IP | Địa chỉ IP thực của máy chủ backend. |
| **DNAT** | Destination Network Address Translation | Biến đổi địa chỉ/cổng đích từ VIP sang DIP theo chiều yêu cầu. |
| **L4** | Layer 4 (Transport Layer) | Tầng giao vận (TCP/UDP) trong mô hình OSI. |
| **LPM** | Longest Prefix Match | Cơ chế tra cứu bảng theo tiền tố dài nhất. |
| **P4Info** | P4 Control Plane Interface Metadata | Lược đồ mô tả bảng, khóa khớp và hành động giữa control plane và data plane. |
| **PCAP** | Packet Capture | Tệp lưu vết gói tin mạng thu thập bằng `tcpdump`. |
| **RPS** | Requests Per Second | Số yêu cầu HTTP trên mỗi giây. |
| **SDN** | Software-Defined Networking | Mạng định nghĩa bằng phần mềm, tách biệt control plane và data plane. |
| **SNAT** | Source Network Address Translation | Biến đổi địa chỉ/cổng nguồn từ DIP về VIP theo chiều phản hồi (Reverse SNAT). |
| **VIP** | Virtual IP | Địa chỉ dịch vụ ảo duy nhất mà người dùng/client kết nối tới. |

---

# CHƯƠNG 1. GIỚI THIỆU VÀ ĐẶT VẤN ĐỀ

## 1.1. Bối cảnh và động lực nghiên cứu

Trong kiến trúc dịch vụ mạng hiện đại, bộ cân bằng tải lớp 4 (Layer-4 Load Balancer) là thành phần trung tâm giúp phân phối các kết nối TCP từ một điểm truy cập ảo duy nhất (Virtual IP — VIP) đến nhiều máy chủ ứng dụng phía sau (Direct IP — DIP), nhằm nâng cao khả năng mở rộng và duy trì tính sẵn sàng khi có sự cố phần cứng hoặc phần mềm. Các bộ cân bằng tải phần mềm chạy trên hệ điều hành đa dụng thường gặp chi phí lớn do chuyển ngữ cảnh nhân hệ điều hành, trong khi các thiết bị cân bằng tải phần cứng chuyên dụng có giá thành cao và khó tùy biến logic xử lý gói tin.

Sự phát triển của kiến trúc SDN thế hệ mới với ngôn ngữ **P4 (`P4_16`)** [1], [2] và giao thức **P4Runtime** [3] cho phép lập trình trực tiếp hành vi xử lý gói tin ngay tại mặt phẳng dữ liệu (data plane): từ định nghĩa parser, kiểm tra hợp lệ tiêu đề, băm phân tải, dịch địa chỉ NAT hai chiều cho tới thực thi chính sách bảo mật và đếm thống kê ở tốc độ chuyển mạch [4]. Việc nghiên cứu, thiết kế và kiểm chứng một bộ cân bằng tải L4 hoàn chỉnh trên nền tảng P4/SDN mang lại giá trị thực tiễn cao trong việc hiểu sâu cơ chế tương tác giữa mặt phẳng dữ liệu khả lập trình và bộ điều khiển tập trung.

## 1.2. Phát biểu bài toán

Bài toán đặt ra là thiết kế và hiện thực một hệ thống cân bằng tải TCP lớp 4 đáp ứng đồng thời các yêu cầu sau:

1. **Phân phối lưu lượng qua VIP và dịch địa chỉ hai chiều:** Tiếp nhận các kết nối TCP tới `VIP 10.0.0.100:80`, ánh xạ 5-tuple `(srcIP, dstIP, protocol, srcPort, dstPort)` vào bảng 192 bucket bằng hàm băm `CRC16-ARC`, thực hiện DNAT sang `DIP:8080` ở chiều đi và Reverse SNAT khôi phục `VIP:80` ở chiều về, bảo đảm checksum IPv4 và TCP luôn hợp lệ.
2. **Ngăn chặn truy cập vượt mặt máy chủ thực:** Cưỡng chế mọi lưu lượng dữ liệu phải đi qua VIP; mọi gói tin từ client gửi trực tiếp tới cổng dữ liệu `DIP:8080` phải bị switch loại bỏ, trong khi lưu lượng kiểm tra sức khỏe tới `DIP:80` vẫn hoạt động bình thường.
3. **Chịu lỗi tối thiểu xáo trộn và bảo vệ luồng khi phục hồi:** Giám sát sức khỏe backend định kỳ; khi một máy chủ ngừng hoạt động, chỉ cập nhật lại đúng tập bucket thuộc máy chủ đó và giữ nguyên bucket của các máy chủ còn khỏe. Khi máy chủ phục hồi, hỗ trợ cơ chế ghim luồng chính xác theo 5-tuple để bảo vệ các kết nối mẫu đang truyền dở trên máy chủ sống sót trong lúc khôi phục bảng băm.
4. **Hành vi đóng an toàn (fail-closed) và khả năng mở rộng ngang (scale-out):** Khi toàn bộ backend ngừng hoạt động, switch phải thả toàn bộ gói tin tới VIP ngay tại cửa vào thay vì chuyển nhầm xuống backend lỗi. Khi bổ sung backend mới (`s4`), hệ thống phải kiểm tra sẵn sàng trước khi cấp tải và chỉ chuyển dịch đúng `1/4` số bucket (`48/192` bucket) sang máy chủ mới.

## 1.3. Mục tiêu và phạm vi đồ án

- **Mục tiêu:**
  1. Thiết kế, biên dịch và xác thực pipeline `P4_16` cho cân bằng tải L4 (bản chuẩn 4 bảng và biến thể 5 bảng có hỗ trợ ghim luồng khi phục hồi).
  2. Xây dựng bộ điều khiển `P4Runtime` theo mô hình đồng bộ trạng thái đích (desired-state reconciliation) có kiểm tra sức khỏe và xác nhận đọc lại bảng sau mỗi lần ghi.
  3. Tổ chức thực nghiệm đo đạc khách quan 4 kịch bản (`TC01`–`TC04`) trong môi trường Mininet/BMv2, phân tích trung thực cả kết quả đạt yêu cầu lẫn giới hạn hiệu năng thực tế của bộ chuyển mạch phần mềm.
- **Phạm vi và giới hạn:**
  - Đồ án thực nghiệm trong mạng mô phỏng Mininet một switch BMv2 với cấu hình ARP tĩnh (các gói ARP đi vào switch bị loại bỏ có chủ ý vì pipeline chỉ xử lý IPv4).
  - Không triển khai trên phần cứng P4 ASIC thương mại; hiệu năng chịu tải đo được phản ánh trực tiếp giới hạn của môi trường mô phỏng BMv2 trên CPU đa dụng.
  - Cơ chế bảo vệ kết nối khi phục hồi (`TC02`) kiểm chứng trên tập kết nối TCP mẫu đã đăng ký tường minh, không thay thế bộ theo dõi trạng thái kết nối (conntrack) tổng quát cho mọi lưu lượng sản xuất.

## 1.4. Bố cục báo cáo

Báo cáo gồm 5 chương: **Chương 1** giới thiệu bối cảnh, bài toán và phạm vi; **Chương 2** trình bày cơ sở lý thuyết về cân bằng tải L4, `P4_16`, `P4Runtime` và RFC 1624; **Chương 3** đi sâu vào kiến trúc, thiết kế dataplane và control-plane; **Chương 4** trình bày môi trường, kịch bản và kết quả thực nghiệm chi tiết cho `TC01`–`TC04`; **Chương 5** tổng kết kết quả đạt được, hạn chế và hướng phát triển.

---

# CHƯƠNG 2. CƠ SỞ LÝ THUYẾT VÀ CÔNG NGHỆ NỀN TẢNG

## 2.1. Cân bằng tải lớp 4 và tính nhất quán luồng

Bộ cân bằng tải lớp 4 phân phối lưu lượng dựa trên thông tin tầng mạng và tầng giao vận (5-tuple gồm địa chỉ IP nguồn, địa chỉ IP đích, giao thức, cổng nguồn, cổng đích) mà không cần giải mã dữ liệu tầng ứng dụng. Đối với giao thức hướng kết nối như TCP, mọi gói tin thuộc cùng một kết nối bắt buộc phải được chuyển đến cùng một máy chủ backend (tính nhất quán luồng — *flow affinity*). Nếu hàm phân tải sử dụng phép chia dư trực tiếp theo số lượng máy chủ (`hash % N`), khi `N` thay đổi (do sự cố hoặc mở rộng), phần lớn kết nối sẽ bị ánh xạ lại sang máy chủ khác và bị ngắt kết nối.

Để khắc phục hiện tượng xáo trộn hàng loạt, đồ án áp dụng kiến trúc **bảng gián tiếp kích thước cố định (`NUM_BUCKETS = 192`)** tương tự nguyên lý bảng tra cứu của các bộ cân bằng tải hiện đại như Maglev [5]:

$$\text{bucket} = \text{CRC16-ARC}(\text{srcIP}, \text{dstIP}, \text{proto}, \text{srcPort}, \text{dstPort}) \bmod 192$$

Vì `192` chia hết cho cả `2`, `3` và `4` (`192 = 64 × 3 = 96 × 2 = 48 × 4`), cấu trúc này cho phép:
- Chia đều tuyệt đối `64/64/64` cho 3 backend ban đầu.
- Khi 1 backend gặp sự cố, chỉ sửa đúng `64` bucket của máy chủ đó (`32` sang mỗi máy chủ còn lại thành `96/96`), giữ nguyên hoàn toàn `128` bucket đang ổn định.
- Khi mở rộng lên 4 backend, chỉ lấy đúng `16` bucket từ mỗi máy chủ cũ (`48` bucket thay đổi), giữ nguyên `144` bucket để đạt tỷ lệ `48/48/48/48`.

## 2.2. Kiến trúc SDN, ngôn ngữ `P4_16` và mô hình `v1model`

P4 (*Programming Protocol-Independent Packet Processors*) là ngôn ngữ lập trình chuyên dụng cho mặt phẳng dữ liệu [1], [2]. Trong kiến trúc chuẩn tham chiếu **`v1model`** chạy trên bộ chuyển mạch phần mềm **`BMv2`** (`simple_switch_grpc`) [6], mỗi gói tin đi qua 6 khối xử lý tuần tự:

1. **`MyParser`:** Phân tích tiêu đề gói tin theo máy trạng thái hữu hạn (Ethernet → IPv4 → TCP).
2. **`MyVerifyChecksum`:** Kiểm tra tính toàn vẹn checksum tiêu đề IPv4 đầu vào.
3. **`MyIngress`:** Thực thi logic chuyển tiếp, bảng match-action, hàm băm, biến đổi tiêu đề và quyết định cổng ra hoặc thả gói (`mark_to_drop`).
4. **`MyEgress`:** Xử lý hậu chuyển mạch (không biến đổi thêm trong thiết kế này).
5. **`MyComputeChecksum`:** Tính lại checksum tiêu đề IPv4 sau khi giảm TTL hoặc thay đổi địa chỉ IP.
6. **`MyDeparser`:** Đóng gói lại các tiêu đề hợp lệ ra giao diện mạng đầu ra.

## 2.3. Giao thức `P4Runtime` và đồng bộ trạng thái đích

`P4Runtime` là giao thức điều khiển chuẩn mở dựa trên gRPC/Protobuf dùng để tương tác giữa bộ điều khiển và switch P4 một cách độc lập với phần cứng [3]. Hai cơ chế then chốt được áp dụng trong đồ án:

- **Mastership Arbitration:** Bộ điều khiển thiết lập luồng `StreamChannel` hai chiều và bầu chọn quyền chủ (primary mastership) với `election_id > 0` trước khi được phép ghi bảng.
- **Desired-State Reconciliation với Exact Readback:** Thay vì chỉ gửi lệnh ghi một chiều và giả định thành công, bộ điều khiển đọc lại toàn bộ trạng thái thực tế trên switch (`ReadRequest`), tính toán tập thay đổi tối thiểu (`INSERT`, `MODIFY`, `DELETE`), ghi theo thứ tự phụ thuộc an toàn, sau đó đọc lại lần nữa để đối chiếu khớp từng mục trước khi xác nhận hoàn tất.

## 2.4. Dịch địa chỉ hai chiều và cập nhật checksum TCP theo RFC 1624

Khi switch thay đổi trường địa chỉ IP đích và cổng đích TCP (DNAT: `VIP:80 → DIP:8080`) hoặc địa chỉ IP nguồn và cổng nguồn TCP (Reverse SNAT: `DIP:8080 → VIP:80`), phần tiêu đề giả (pseudo-header) và tiêu đề TCP thay đổi nên trường `hdr.tcp.checksum` phải được cập nhật tương ứng.

Nếu tính lại toàn bộ checksum TCP trên cả phần dữ liệu (payload), switch vừa chịu chi phí cao vừa dễ bị sai lệch bởi các byte đệm (Ethernet padding) và có thể vô tình làm hợp lệ một gói tin vốn đã lỗi checksum trước khi vào switch. Do đó, đồ án áp dụng công thức **cập nhật checksum bù 1 tăng dần theo RFC 1624** [7]:

$$\text{HC}' = \sim\left(\sim\text{HC} + \sim m_{\text{old}} + m_{\text{new}}\right)$$

Trong đó $\text{HC}$ là checksum TCP 16-bit cũ, $m_{\text{old}}$ gồm 3 từ 16-bit của địa chỉ IP và cổng cũ, $m_{\text{new}}$ gồm 3 từ 16-bit của địa chỉ IP và cổng mới. Phép tính này chỉ thao tác trên 7 hạng tử 16-bit, không đọc payload, chạy trong thời gian hằng số $O(1)$ và giữ nguyên tính đúng/sai ban đầu của checksum gói tin.

---

# CHƯƠNG 3. THIẾT KẾ VÀ TRIỂN KHAI HỆ THỐNG

## 3.1. Kiến trúc tổng thể và topology mạng thực nghiệm

Hệ thống gồm hai mặt phẳng tách biệt giao tiếp qua kênh `P4Runtime gRPC` (`127.0.0.1:50051`, `device_id = 1`). Topology mạng mô phỏng trong `Mininet` [8] bao gồm một bộ chuyển mạch P4 trung tâm (`lb`), ba máy khách (`c1`, `c2`, `c3`), một máy trạm giám sát sức khỏe riêng (`probe`) và cụm máy chủ backend (`s1`, `s2`, `s3`; bổ sung cổng 8 cho `s4` trong kịch bản mở rộng `TC04`).

```mermaid
flowchart LR
    subgraph Clients["Nhóm Client & Giám sát sức khỏe"]
        C1["c1 (10.0.0.1 · cổng 1)"]
        C2["c2 (10.0.0.2 · cổng 2)"]
        C3["c3 (10.0.0.3 · cổng 3)"]
        PR["probe (10.0.0.50 · cổng 4)"]
    end

    subgraph ControlPlane["Mặt phẳng điều khiển (Python P4Runtime)"]
        HM["Giám sát sức khỏe (500ms · ngưỡng 3x DOWN/UP)"]
        DS["Bộ lập kế hoạch phân bổ 192 buckets"]
        RC["Bộ đối chiếu Reconciler (Mastership + Exact Readback)"]
        HM --> DS --> RC
    end

    subgraph DataPlane["Bộ chuyển mạch P4 BMv2 (lb · VIP 10.0.0.100:80)"]
        P["MyParser & Bộ lọc hợp lệ IPv4/TCP"]
        T1["1. backend_ips (Chặn truy cập thẳng :8080)"]
        T2["2. flow_pin (Ghim 5-tuple khi phục hồi · TC02)"]
        T3["3. bucket_to_server (192 buckets · DNAT)"]
        T4["4. reverse_nat (Reverse SNAT)"]
        T5["5. ipv4_forward_tbl (Định tuyến IPv4 LPM)"]
        P --> T1 --> T2 --> T3
        T1 --> T4 --> T5
    end

    subgraph Backends["Cụm máy chủ Backend (Data :8080 · Health :80)"]
        S1["s1 (10.0.0.11 · cổng 5)"]
        S2["s2 (10.0.0.12 · cổng 6)"]
        S3["s3 (10.0.0.13 · cổng 7)"]
        S4["s4 (10.0.0.14 · cổng 8 · TC04)"]
    end

    C1 & C2 & C3 -->|"TCP tới VIP 10.0.0.100:80"| P
    PR -->|"HTTP GET /health (:80)"| P
    RC <-->|"P4Runtime gRPC (127.0.0.1:50051)"| DataPlane
    T3 -->|"DNAT → DIP:8080"| S1 & S2 & S3 & S4
    S1 & S2 & S3 & S4 -->|"Phản hồi từ DIP:8080"| T4
```

**Bảng 3.1. Bảng quy hoạch địa chỉ IP, MAC và cổng kết nối trong topology thực nghiệm**

| Nút mạng | Vai trò | Cổng switch `lb` | Địa chỉ IP | Địa chỉ MAC tĩnh | Dịch vụ đảm nhiệm |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `c1` | Client 1 | 1 (`lb-eth1`) | `10.0.0.1/24` | `02:00:00:00:00:01` | Phát lưu lượng kiểm thử tới VIP |
| `c2` | Client 2 | 2 (`lb-eth2`) | `10.0.0.2/24` | `02:00:00:00:00:02` | Phát lưu lượng kiểm thử tới VIP |
| `c3` | Client 3 | 3 (`lb-eth3`) | `10.0.0.3/24` | `02:00:00:00:00:03` | Phát lưu lượng kiểm thử tới VIP |
| `probe` | Health Probe | 4 (`lb-eth4`) | `10.0.0.50/24` | `02:00:00:00:00:50` | Gửi HTTP `GET /health` kiểm tra các backend |
| `s1` | Backend 1 | 5 (`lb-eth5`) | `10.0.0.11/24` | `02:00:00:00:00:11` | Data HTTP `:8080`, Health HTTP `:80` |
| `s2` | Backend 2 | 6 (`lb-eth6`) | `10.0.0.12/24` | `02:00:00:00:00:12` | Data HTTP `:8080`, Health HTTP `:80` |
| `s3` | Backend 3 | 7 (`lb-eth7`) | `10.0.0.13/24` | `02:00:00:00:00:13` | Data HTTP `:8080`, Health HTTP `:80` |
| `s4` | Backend 4 *(TC04)* | 8 (`lb-eth8`) | `10.0.0.14/24` | `02:00:00:00:00:14` | Data HTTP `:8080`, Health HTTP `:80` |
| **VIP** | Địa chỉ dịch vụ ảo | — | `10.0.0.100:80` | `02:00:00:00:00:64` | Địa chỉ đích duy nhất của dịch vụ |

## 3.2. Thiết kế mặt phẳng dữ liệu `P4_16`

Chương trình `p4src/load_balancer.p4` được thiết kế với các hằng số cố định tại thời điểm biên dịch: `VIP = 0x0A000064` (`10.0.0.100`), `VIP_PORT = 80`, `BACKEND_DATA_PORT = 8080`, `NUM_BUCKETS = 192`.

### 3.2.1. Quy trình kiểm tra hợp lệ và phân luồng gói tin

Tại `MyIngress`, mọi gói tin đi qua chuỗi kiểm tra nghiêm ngặt và ghi nhận vào bộ đếm `drop_counter` (11 mã lý do từ `0` đến `10`) nếu không hợp lệ:
- Loại bỏ gói lỗi parser (`DROP_PARSER`), sai IPv4 checksum (`DROP_CHECKSUM`), không phải IPv4 (`DROP_NOT_IPV4`), `ttl <= 1` (`DROP_TTL`), có IP options hoặc phân mảnh (`DROP_UNSUPPORTED`), độ dài IPv4/TCP bất thường (`DROP_MALFORMED`).
- Cho phép chuyển tiếp ICMP thông thường qua `ipv4_forward_tbl` (trừ VIP không có route sẽ bị thả).
- Với gói TCP hợp lệ, switch tra cứu `backend_ips` để đánh dấu `meta.check_backend_ip`, sau đó phân nhánh:
  - **Nhánh hướng tới VIP (`dstAddr == 10.0.0.100`):** Từ chối nếu `tcp.dstPort != 80` (`DROP_VIP_PORT`). Nếu đúng cổng 80, tính `meta.bucket = crc16(5-tuple) % 192`, tra cứu `bucket_to_server` (cùng bảng `flow_pin` ở biến thể bảo vệ failback), thực hiện hành động `set_server` (DNAT sang `DIP:8080`, cập nhật MAC đích, giảm TTL, gán cổng ra) hoặc `drop_default` nếu toàn cụm không có backend khỏe.
  - **Nhánh không hướng tới VIP:** Tra cứu `reverse_nat` theo bộ khóa `(ingress_port, srcAddr, tcp.srcPort)`. Nếu khớp (gói phản hồi từ backend `:8080` đi đúng cổng vật lý đã đăng ký), thực hiện `restore_vip` khôi phục `srcAddr = 10.0.0.100`, `srcPort = 80`, `srcMAC = 02:00:00:00:00:64` rồi chuyển tiếp về client qua `ipv4_forward_tbl`. Nếu không khớp `reverse_nat` nhưng gói đang nhắm thẳng tới `DIP:8080` (`meta.check_backend_ip == 1`), switch loại bỏ ngay (`DROP_DIRECT_BACKEND`). Các gói hợp lệ khác (như HTTP health check tới `DIP:80`) được chuyển tiếp bình thường qua `ipv4_forward_tbl`.

### 3.2.2. Cấu trúc các bảng Match-Action

**Bảng 3.2. Đặc tả các bảng P4Runtime trong pipeline**

| Tên bảng (`MyIngress.*`) | Khóa khớp | Kiểu khớp | Hành động chính | Số mục (3 / 4 backend) | Chức năng |
| :--- | :--- | :---: | :--- | :---: | :--- |
| `backend_ips` | `hdr.ipv4.dstAddr` (32b) | EXACT | `mark_backend_ip` | 3 / 4 | Đánh dấu địa chỉ DIP để chặn kết nối thẳng `:8080` |
| `ipv4_forward_tbl` | `hdr.ipv4.dstAddr` (32b) | LPM | `forward_ipv4`, `drop_default` | 7 / 8 | Chuyển tiếp IPv4 theo `/32` tới từng host |
| `reverse_nat` | `ingress_port` (9b), `srcAddr` (32b), `tcp.srcPort` (16b) | EXACT | `restore_vip` | 3 / 4 | Khôi phục VIP:80 cho chiều phản hồi từ backend |
| `bucket_to_server` | `meta.bucket` (32b, `0..191`) | EXACT | `set_server`, `drop_default` | 192 / 192 | Phân phối tải theo 192 bucket hoặc thả gói khi all-down |
| `flow_pin` *(TC02)* | 5-tuple TCP đầy đủ | EXACT | `record_flow_pin` | 0–2 *(max 4096)* | Ghi đè đích cho phiên TCP mẫu đang giữ khi failback |
| **Tổng số mục quản lý** | | | | **205 / 208** *(+0–2 mục `flow_pin` trong TC02)* | Đồng bộ và đọc lại chính xác qua P4Runtime |

### 3.2.3. Hiện thực cập nhật checksum TCP tăng dần và bảo vệ failback

Đoạn mã `P4_16` dưới đây thể hiện phép cập nhật checksum theo RFC 1624 và cơ chế ghi đè đích bằng bảng `flow_pin` (chỉ có tác dụng khi `bucket_to_server` khớp hành động `set_server`, vẫn bảo toàn quyền ưu tiên thả gói của `drop_default`):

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

## 3.3. Thiết kế mặt phẳng điều khiển `P4Runtime`

Bộ điều khiển được tổ chức thành các mô-đun độc lập, có kiểm thử đơn vị toàn diện trước khi chạy thật trên switch:

- **Quản lý cấu hình và danh tính pipeline (`config.py`, `p4info.py`, `pipeline.py`):** Tải cấu hình topology/chính sách từ YAML, kiểm tra hợp đồng bảng trong `P4Info` và xác thực toàn vẹn tệp biên dịch trước khi nạp lên BMv2.
- **Giám sát sức khỏe có chống dao động (`health.py`):** Thực hiện HTTP `GET /health` tới từng backend với chu kỳ `500 ms`, timeout `300 ms`, ngưỡng xác nhận lỗi `down_threshold = 3` lần liên tiếp, ngưỡng xác nhận hồi phục `up_threshold = 3` lần liên tiếp và thời gian làm nguội `transition_cooldown_ms = 2000 ms`.
- **Lập kế hoạch trạng thái đích (`desired_state.py`, `recovery_pin.py`):**
  - *Trạng thái nền:* Phân bổ vòng tròn `64/64/64` cho `s1`, `s2`, `s3`.
  - *Failover chọn lọc:* Khi `s2` down, chỉ gán lại đúng `64` bucket của `s2` đều cho `s1` và `s3` (`96/0/96`), giữ nguyên tuyệt đối `128` bucket còn lại.
  - *Phục hồi có bảo vệ (`TC02`):* Xác nhận `s2` khỏe nhưng chưa tự động đổi bảng cho tới khi đọc lại chính xác các mục `flow_pin` của 2 kết nối mẫu đang giữ; sau khi khôi phục `64` bucket về `s2` và xác nhận các phiên mẫu hoàn tất, mới đóng socket và gỡ bỏ pin.
  - *Toàn cụm dừng (`TC03`):* Ghi rõ hành động `drop_default` cho toàn bộ `192/192` bucket mà không thay đổi các bảng khác.
  - *Mở rộng ngang (`TC04`):* Nạp trước 3 luật tiên quyết (`backend_ips`, `ipv4_forward_tbl`, `reverse_nat` → `208` mục) khi bảng bucket vẫn là `64/64/64`; chỉ sau khi `s4` đạt `3/3` health HTTP 200, dịch vụ data phản hồi đúng và xác nhận không còn kết nối cũ mở, mới chuyển đúng `16` bucket từ mỗi máy chủ cũ (`48` đổi, `144` giữ nguyên) để đạt `48/48/48/48`.
- **Bộ đối chiếu (`reconciler.py`):** Sắp xếp thứ tự ghi bảng bảo đảm điều kiện tiên quyết an toàn (`backend_ips → ipv4_forward_tbl → reverse_nat → flow_pin → bucket_to_server` khi thêm/sửa và đảo ngược khi xóa), thực hiện ghi P4Runtime rồi đọc lại toàn bộ bảng để xác nhận khớp tuyệt đối trước khi ghi trạng thái `CONFIRMED`.

## 3.4. Dịch vụ backend mẫu và giao diện trực quan hóa

Mỗi backend trong topology chạy hai dịch vụ HTTP độc lập:
- **`backend_data` (cổng `8080`):** Phản hồi `HTTP 200 OK` kèm header `X-Backend-Id` và nội dung JSON `{"backend": "<id>", "path": "..."}` để xác định chính xác máy chủ phục vụ từng yêu cầu; hỗ trợ `HTTP/1.1 keep-alive` cho kịch bản kiểm thử kết nối kéo dài `TC02`.
- **`health_endpoint` (cổng `80`):** Tiếp nhận `GET /health` từ host `probe`, kiểm tra thực chất khả năng kết nối tới `backend_data` nội bộ (`127.0.0.1:8080`) rồi trả `HTTP 200` khi khỏe hoặc `HTTP 503` khi dịch vụ dữ liệu ngừng hoạt động.

Bên cạnh hệ thống lab cốt lõi, đồ án xây dựng kèm một ứng dụng web trực quan giúp hiển thị kết quả thực nghiệm đã xác minh của 4 kịch bản `TC01`–`TC04` cùng thực nghiệm cô lập nút cổ chai `TC01b`, sơ đồ topology và trình mô phỏng ánh xạ 192 bucket theo đúng thuật toán `CRC16-ARC` phục vụ minh họa kiến trúc.

---

# CHƯƠNG 4. MÔI TRƯỜNG, KỊCH BẢN VÀ KẾT QUẢ THỰC NGHIỆM

## 4.1. Môi trường thực nghiệm

Toàn bộ các phép đo được thực thi trong môi trường Mininet/BMv2 cô lập trên máy chủ Ubuntu với cấu hình ghi nhận trực tiếp như sau:

**Bảng 4.1. Thông số môi trường phần cứng và phần mềm thực nghiệm**

| Thành phần | Thông số thực tế |
| :--- | :--- |
| Bộ vi xử lý (CPU) | `Intel(R) Core(TM) i5-6200U CPU @ 2.30GHz` (2 lõi vật lý, 4 luồng, `x86_64`) |
| Bộ nhớ (RAM) | `7,1 GiB` |
| Hệ điều hành / Nhân Linux | `Ubuntu 26.04.1 LTS` — `Linux 7.0.0-48-generic x86_64` |
| Trình biên dịch P4 | `p4c-bm2-ss` phiên bản `1.2.5.6` |
| Bộ chuyển mạch BMv2 | `simple_switch_grpc` phiên bản `1.15.0-c0ff3aba` — bản gốc `86 MB` (`-g -O2`, bật logging macros) dùng cho `TC01`–`TC04`; bản tối ưu cô lập `bmv2-opt` `3,8 MB` (`-O3 -march=native -DNDEBUG --disable-logging-macros --disable-elogger`) dùng riêng cho `TC01b` |
| Môi trường giả lập & Python | `Mininet 2.3.0`, `Python 3.14.4` |
| Công cụ kiểm thử & bắt gói | `tcpdump`, `scapy`, `curl 8.18.0`, `unittest`, harness C `epoll` (`tc1b-fast-client` / `tc1b-fast-backend` cho `TC01b`) |

Trước khi thực nghiệm runtime, toàn bộ hợp đồng tĩnh (`validate_config`, `check_p4info_contract`) và bộ kiểm thử đơn vị của tất cả các mô-đun điều khiển, băm `CRC16-ARC`, phân bổ bucket và bộ máy kiểm tra sức khỏe đều đạt `100%` (`155/155` kiểm thử cốt lõi, `7/7` cho `TC01`, `4/4` cho `TC01b`, `16/16` cho cơ chế `reconciler` và `flow_pin`, `10/10` cho `TC03` và `4/4` cho `TC04`).

## 4.2. Thiết kế 4 kịch bản kiểm thử thực nghiệm

Bốn kịch bản kiểm thử được thiết kế độc lập, thực thi tuần tự trong các phiên Mininet/BMv2 cô lập hoàn toàn, chỉ phát lưu lượng từ client Mininet tới VIP `10.0.0.100:80` và kiểm tra dọn sạch tiến trình/giao diện mạng sau mỗi kịch bản:

- **TC01 — Cân bằng tải bậc thang (`1.000` → `10.000 RPS`):** 3 backend khỏe (`64/64/64`), tăng tải qua 10 nấc (`+1.000 RPS/nấc`, cửa sổ `3 giây/nấc`), mỗi yêu cầu HTTP mở một kết nối TCP mới không retry. Nấc nào không ghi đạt tối thiểu `98%` tải mục tiêu vào TCP được ghi nhận trung thực là **`NOT_REACHED`**; chỉ đạt **`PASS`** khi đủ ngưỡng phát, tỷ lệ HTTP 200 ≥ `99,9%` và độ lệch tỷ trọng mỗi backend ≤ `10` điểm phần trăm so với `33,33%`.
- **TC01b — Thực nghiệm cô lập nút cổ chai (C `epoll` + `bmv2-opt`):** Thực hiện trong worktree cô lập trên **đúng tệp biên dịch `load_balancer.json` nguyên bản của `TC01`** (`SHA-256` khớp từng bit `559cf063...`), áp dụng cùng tiêu chí nghiệm thu nghiêm ngặt và cùng chế độ `Connection: close`, nhưng thay harness Python bằng C `epoll` (`listen(4096)`, `WORKER_LIMIT = 2.048`/client, đã hiệu chuẩn loopback trước khi đưa qua BMv2) và thay bản dựng BMv2 mặc định bằng `bmv2-opt` tắt logging macros/elogger, đo kèm `CPU %` của BMv2 và các backend cùng bộ đếm `netstat` (`ListenDrops`, `ListenOverflows`, `TCPSynRetrans`) qua 16 nấc từ `200` đến `10.000 RPS`.
- **TC02 — Hạ `s2` và phục hồi không gián đoạn hai kết nối mẫu trên `s1`/`s3`:** Xác nhận chỉ `64` bucket của `s2` thay đổi khi `s2` down (`128` bucket khác giữ nguyên), `0` gói tin đi về `s2`. Trước khi trả `64` bucket về `s2`, mở hai kết nối TCP mẫu ghim trên `s1` và `s3`, gửi nửa đầu một HTTP request (chờ ACK của máy chủ), thực hiện cập nhật bảng trả bucket về `s2`, rồi gửi nốt phần còn lại và thêm một request kế tiếp trên cùng socket. Chỉ đạt **`PASS`** khi cả hai socket hoàn tất `HTTP 200` đúng backend, `0` reconnect, `0` tăng bộ đếm `TCP_INFO` retransmission phía client và các luồng mới không ghim đến được `s2`.
- **TC03 — Hạ toàn bộ ba backend (fail-closed):** Dừng dịch vụ dữ liệu của `s1`, `s2`, `s3`; xác nhận health check chuyển trạng thái down và đọc lại đủ `192/192` luật `drop`. Bắt gói `tcpdump` đồng thời 4 cổng (`lb-eth1`, `lb-eth5`, `lb-eth6`, `lb-eth7`) khi gửi 3 probe tới VIP. Chỉ đạt **`PASS`** khi bắt được gói thử vào switch, `0` gói thử thoát ra bất kỳ cổng backend nào và `0` HTTP 200 (timeout có bằng chứng là kết quả mong đợi).
- **TC04 — Mở rộng ngang thêm máy chủ `s4`:** Sử dụng topology 8 cổng nối sẵn `s4` (`10.0.0.14:8080`, cổng 8). Xác minh link, health (`3/3` HTTP 200), dịch vụ dữ liệu `s4`, nạp `208` mục tiên quyết và kiểm tra kết nối cũ đã kết thúc trước khi đổi bảng. Xác nhận chuyển đúng `48` bucket sang `s4` (`16` từ mỗi `s1`/`s2`/`s3`), giữ nguyên `144` bucket, phân bổ cuối `48/48/48/48`. Gửi luồng mới qua VIP cũ và xác nhận qua PCAP rằng `s4` trả lời đúng kèm biến đổi NAT chính xác cả hai chiều.

## 4.3. Kết quả TC01 — Cân bằng tải và thông lượng bậc thang `1.000 → 10.000 RPS`

**Bảng 4.2. Số đo thực nghiệm chi tiết 10 nấc tải của kịch bản TC01 (cửa sổ 3 giây/nấc)**

| RPS mục tiêu | Yêu cầu dự kiến (3s) | Thực phát TCP (RPS) | HTTP đã gửi (RPS) | HTTP 200 thành công (RPS) | Bỏ lỡ bộ phát (`generator_miss`) | Timeout | `p50` (ms) | `p95` (ms) | `p99` (ms) | Tỷ trọng `s1 / s2 / s3` (%) | Độ lệch max (pp) | Đánh giá nấc |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | :---: | ---: | :---: |
| 1.000 | 3.000 | 623,00 | 538,33 | 272,67 | 1.131 | 1.051 | 1.348,58 | 1.495,91 | 1.499,58 | 30,81 / 37,65 / 31,54 | 4,32 | `NOT_REACHED` |
| 2.000 | 6.000 | 610,00 | 489,00 | 257,67 | 4.170 | 1.057 | 1.364,40 | 1.486,35 | 1.496,53 | 35,96 / 31,69 / 32,34 | 2,63 | `NOT_REACHED` |
| 3.000 | 9.000 | 614,00 | 475,00 | 281,33 | 7.158 | 998 | 1.382,25 | 1.483,43 | 1.495,51 | 33,53 / 33,06 / 33,41 | 0,28 | `NOT_REACHED` |
| 4.000 | 12.000 | 627,67 | 493,33 | 300,33 | 10.117 | 982 | 1.356,89 | 1.466,88 | 1.488,90 | 34,52 / 30,63 / 34,85 | 2,70 | `NOT_REACHED` |
| 5.000 | 15.000 | 639,33 | 497,00 | 326,33 | 13.082 | 939 | 1.344,41 | 1.446,13 | 1.480,33 | 34,63 / 32,48 / 32,89 | 1,29 | `NOT_REACHED` |
| 6.000 | 18.000 | 638,33 | 507,67 | 318,33 | 16.085 | 960 | 1.346,91 | 1.450,61 | 1.484,28 | 35,18 / 31,62 / 33,19 | 1,85 | `NOT_REACHED` |
| 7.000 | 21.000 | 639,67 | 510,67 | 317,33 | 19.081 | 967 | 1.339,41 | 1.432,52 | 1.486,98 | 33,72 / 32,98 / 33,30 | 0,39 | `NOT_REACHED` |
| 8.000 | 24.000 | 634,00 | 500,00 | 299,00 | 22.098 | 1.005 | 1.355,28 | 1.451,63 | 1.483,99 | 33,11 / 33,78 / 33,11 | 0,45 | `NOT_REACHED` |
| 9.000 | 27.000 | 645,00 | 516,00 | 320,67 | 25.065 | 973 | 1.349,77 | 1.445,09 | 1.489,14 | 30,98 / 35,86 / 33,16 | 2,53 | `NOT_REACHED` |
| 10.000 | 30.000 | 638,00 | 514,67 | 303,00 | 28.086 | 1.005 | 1.338,75 | 1.453,20 | 1.487,54 | 33,88 / 33,77 / 32,34 | 0,99 | `NOT_REACHED` |

**Phân tích kết quả TC01:**
- **Hiệu quả cân bằng tải:** Xuyên suốt cả 10 nấc, tỷ trọng phản hồi thành công giữa `s1`, `s2`, `s3` bám sát mức lý tưởng `33,33%` với độ lệch tối đa chỉ từ **`0,28` đến `4,32` điểm phần trăm** (thấp hơn nhiều ngưỡng cho phép `10` điểm phần trăm). Điều này khẳng định hàm băm `CRC16-ARC mod 192` phân tải ổn định ngay cả dưới trạng thái bão hòa.
- **Giới hạn thông lượng thực tế:** Cả 10 nấc đều có kết luận **`NOT_REACHED`** vì tốc độ mở kết nối thực phát bị chặn ở trần **`610`–`645 RPS`** và tốc độ hoàn tất HTTP 200 đạt đỉnh **`326,33 RPS`**, độ trễ `p95` tiệm cận ngưỡng timeout (`1.432`–`1.496 ms`). Ba nguyên nhân kỹ thuật trực tiếp gây ra trần này là: (i) máy chủ mẫu `ThreadingHTTPServer` của Python dùng hàng đợi mặc định `request_queue_size = 5` (`listen(5)`), tạo luồng theo từng kết nối và chịu tranh chấp GIL; (ii) bộ phát tải Python giới hạn `WORKER_LIMIT = 256` kết nối đồng thời trên mỗi client (`768` tổng trên 3 client), dẫn tới trần theo định luật Little `768 / ~1,2 s ≈ 640 RPS` khi độ trễ tăng cao; (iii) bản dựng `simple_switch_grpc` mặc định (`86 MB`) được biên dịch với cờ `-g -O2`, bật logging macros và `elogger` chạy ở không gian người dùng trên CPU 2 lõi vật lý, nơi mỗi kết nối TCP ngắn phát sinh khoảng 10 gói tin qua switch và các giao diện ảo `veth`.

### 4.3.1. Thực nghiệm cô lập nút cổ chai TC01b (C `epoll` + `bmv2-opt`)

Để kiểm chứng độc lập rằng giới hạn `326,33 RPS` ở `TC01` xuất phát từ lớp harness Python và bản dựng BMv2 mặc định chứ không xuất phát từ thuật toán cân bằng tải `P4_16` (`CRC16-ARC mod 192`, DNAT/Reverse SNAT, RFC 1624), một thí nghiệm đối chứng (`TC01b`, run `5e5051ce`) đã được xây dựng và thực thi trong worktree cô lập (`/home/cuong/CNMKLT-case1b-bottleneck`) với **ràng buộc bất biến về data plane**:

- **Giữ nguyên 100% chương trình P4 và bảng luật:** Cả `TC01` và `TC01b` nạp cùng một tệp biên dịch `load_balancer.json` (`SHA-256: 559cf0631a5c1ee558ba0fc70d51e7774d43f81682b243c2c7066dcb51bf05e3`) và `load_balancer.p4info.txt` (`SHA-256: d40505bcb17dba2d7c2a8d7fd3c082872ba53423c0bc252319c742827ff73b17`), cấu hình `205` mục ban đầu (`64/64/64` bucket), chế độ `Connection: close` (mở mới hoàn toàn kết nối TCP cho mỗi request, không retry) và tiêu chí nghiệm thu `PASS`/`FAIL`/`NOT_REACHED` giống hệt `TC01`.
- **Hiệu chuẩn độc lập harness C `epoll` trên loopback (không qua BMv2):** Hai tiến trình C đơn luồng dựa trên `epoll` (`tc1b-fast-backend` `17 KB` với `listen(4096)`, `RLIMIT_NOFILE = 65536`; `tc1b-fast-client` `31 KB` open-loop với `WORKER_LIMIT = 2.048`/client = `6.144` tổng) được kiểm chuẩn trực tiếp trên loopback của chính CPU `i5-6200U` trong cửa sổ 3 giây ở mức `10.000 RPS`. Kết quả ghi nhận **`30.000 / 30.000` kết nối TCP mới thành công (`10.000,0 RPS`), `0` lỗi, `p50 = 0,22 ms`, `p95 = 0,30 ms`, `p99 = 0,34 ms`** — loại trừ hoàn toàn giả thuyết bộ phát tải hoặc máy chủ backend bị nghẽn dưới `10.000 RPS`.
- **Biên dịch tối ưu switch phần mềm `bmv2-opt`:** Sử dụng đúng mã nguồn BMv2 `1.15.0-c0ff3aba` nhưng biên dịch cô lập sang `bmv2-opt` (`3,8 MB`, `SHA-256: e7b8cc32...` so với bản gốc `86 MB`, `SHA-256: b778aa14...`) với cờ `--disable-logging-macros --disable-elogger CFLAGS="-O3 -march=native -DNDEBUG" CXXFLAGS="-O3 -march=native -DNDEBUG"`. Phiên chạy xác nhận `post_traffic_readback = 205/205`, cleanup sạch (`0` tiến trình/giao diện tồn dư) và đối chiếu OVS baseline `PASS`.

**Bảng 4.3. Đối chiếu trực tiếp `TC01` và `TC01b` (C `epoll` + `bmv2-opt`) trên cùng pipeline `load_balancer.json`**

| Kịch bản (Run ID) | Harness & bản dựng BMv2 | Nấc đạt `PASS` | Đỉnh HTTP 200 (RPS) | `p99` tại `1.000 RPS` | Độ lệch tỷ trọng (`1k–10k`) | Đỉnh CPU BMv2 / Backends | `ListenDrops` backend | Kết luận tổng thể |
| :--- | :--- | :---: | ---: | ---: | :---: | :---: | :---: | :---: |
| **TC01** (`4d526ef9`) | Python `ThreadingHTTPServer` + BMv2 gốc (`86 MB`) | `0 / 10` | `326,33` | `1.499,58 ms` | `0,28–4,32 pp` | *Chưa đo tách* | *Chưa đo* | `NOT_REACHED` |
| **TC01b** (`5e5051ce`) | C `epoll` + `bmv2-opt` (`3,8 MB`, `-O3`, tắt logging) | **`8 / 16` (`200 → 2.000`)** | **`2.942,67`** *(×9,02)* | **`0,63 ms`** *(↓2.388×)* | **`0,30–1,62 pp`** | `157,7%` / `≤ 11,8%` | **`0`** | `PARTIAL PASS` (bão hòa userspace BMv2) |

**Bảng 4.4. Số đo thực nghiệm chi tiết 16 nấc tải của `TC01b` (C `epoll` + `bmv2-opt`, cửa sổ 3 giây/nấc)**

| RPS mục tiêu | Thực phát TCP (RPS) | HTTP 200 thành công (RPS) | Timeout / Bỏ lỡ bộ phát | `p50` (ms) | `p95` (ms) | `p99` (ms) | Tỷ trọng `s1 / s2 / s3` (%) | Lệch max (pp) | CPU BMv2 / Backends (%) | Client `SYN Retrans` | Đánh giá nấc |
| ---: | ---: | ---: | :---: | ---: | ---: | ---: | :---: | ---: | :---: | ---: | :---: |
| 200 | 200,00 | 200,00 | 0 / 0 | 0,71 | 0,87 | 0,95 | 30,33 / 35,83 / 33,83 | 3,00 | 14,1 / 0,4 | 0 | **`PASS`** |
| 400 | 400,00 | 400,00 | 0 / 0 | 0,58 | 0,74 | 0,81 | 33,83 / 34,50 / 31,67 | 1,67 | 26,8 / 1,8 | 0 | **`PASS`** |
| 500 | 500,00 | 500,00 | 0 / 0 | 0,59 | 0,76 | 0,83 | 33,53 / 34,60 / 31,87 | 1,47 | 32,4 / 2,2 | 0 | **`PASS`** |
| 600 | 600,00 | 600,00 | 0 / 0 | 0,56 | 0,73 | 0,84 | 34,39 / 33,83 / 31,78 | 1,56 | 39,0 / 2,2 | 0 | **`PASS`** |
| 800 | 800,00 | 800,00 | 0 / 0 | 0,50 | 0,64 | 0,72 | 35,75 / 31,21 / 33,04 | 2,42 | 50,7 / 3,2 | 0 | **`PASS`** |
| 1.000 | 1.000,00 | 1.000,00 | 0 / 0 | 0,49 | 0,58 | 0,63 | 33,57 / 33,57 / 32,87 | 0,47 | 63,5 / 3,6 | 0 | **`PASS`** |
| 1.500 | 1.500,00 | 1.500,00 | 0 / 0 | 0,46 | 0,52 | 0,55 | 33,20 / 34,96 / 31,84 | 1,62 | 92,1 / 5,2 | 0 | **`PASS`** |
| 2.000 | 2.000,00 | 2.000,00 | 0 / 0 | 0,55 | 0,64 | 0,69 | 34,03 / 32,68 / 33,28 | 0,70 | 116,0 / 7,0 | 0 | **`PASS`** |
| 3.000 | 3.000,00 | 2.942,67 | 172 / 0 | 170,45 | 1.054,33 | 1.316,00 | 33,95 / 33,73 / 32,32 | 1,02 | 133,4 / 9,3 | 587 | **`FAIL`** |
| 4.000 | 4.000,00 | 2.881,00 | 3.357 / 0 | 180,77 | 1.295,33 | 1.396,10 | 33,54 / 33,61 / 32,85 | 0,49 | 147,4 / 10,5 | 2.031 | `NOT_REACHED` |
| 5.000 | 5.000,00 | 2.770,33 | 6.689 / 0 | 182,10 | 1.317,77 | 1.390,63 | 33,94 / 33,38 / 32,68 | 0,65 | 153,0 / 11,1 | 3.348 | `NOT_REACHED` |
| 6.000 | 5.743,67 | 2.650,00 | 9.281 / 769 | 184,31 | 1.351,21 | 1.423,09 | 33,28 / 33,77 / 32,94 | 0,44 | 155,2 / 11,7 | 4.381 | `NOT_REACHED` |
| 7.000 | 5.774,67 | 2.556,33 | 9.655 / 3.676 | 185,36 | 1.344,19 | 1.429,48 | 33,03 / 33,43 / 33,54 | 0,30 | 157,7 / 11,8 | 4.785 | `NOT_REACHED` |
| 8.000 | 5.809,33 | 2.497,00 | 9.937 / 6.572 | 185,18 | 1.326,59 | 1.440,70 | 33,15 / 33,65 / 33,20 | 0,32 | 153,2 / 11,3 | 5.213 | `NOT_REACHED` |
| 9.000 | 5.840,33 | 2.482,33 | 10.074 / 9.479 | 185,94 | 1.353,81 | 1.433,60 | 34,24 / 33,62 / 32,13 | 1,20 | 154,7 / 11,1 | 5.516 | `NOT_REACHED` |
| 10.000 | 5.855,67 | 2.450,33 | 10.216 / 12.433 | 188,92 | 1.311,28 | 1.438,68 | 33,63 / 33,85 / 32,53 | 0,81 | 153,3 / 11,2 | 5.938 | `NOT_REACHED` |

**Phân tích định lượng và kết luận từ TC01b:**
1. **Bước nhảy hiệu năng khi giữ nguyên 100% pipeline P4:** Chỉ thay harness Python bằng C `epoll` và tắt logging macros/elogger kèm tối ưu biên dịch `-O3 -march=native` (`bmv2-opt`) mà **không sửa bất kỳ dòng mã `P4_16` nào**, hệ thống chuyển từ `0/10` nấc đạt ở `TC01` lên **`PASS` liên tiếp 8 nấc từ `200` đến `2.000 RPS`** (`0` lỗi, `0` timeout, `0` `SYN retrans`), thông lượng đỉnh HTTP 200 tăng **`9,02×`** (`326,33 → 2.942,67 RPS`) và độ trễ `p99` tại `1.000 RPS` giảm **`2.388×`** (`1.499,58 → 0,63 ms`).
2. **Định lượng trần thực sự của userspace BMv2 trên CPU 2 lõi:** Trong vùng `200`–`2.000 RPS`, CPU của `bmv2-opt` tăng tuyến tính từ `14,1%` lên `116,0%` (`~20.000` gói/giây qua `veth`/userspace) còn độ trễ `p99` luôn giữ dưới `1 ms` (`0,55`–`0,95 ms`). Tại `3.000 RPS`, `bmv2-opt` vượt `133,4%` CPU và bắt đầu rơi gói (`587` client `SYN retrans`, `172/9.000` timeout → `FAIL` dù vẫn đạt đỉnh `2.942,67` HTTP 200/giây). Ở dải `4.000`–`10.000 RPS`, tiến trình `bmv2-opt` bão hòa ở `147,4`–`157,7%` CPU (trên phần cứng 2 lõi vật lý), trong khi cả 3 backend chỉ dùng tối đa `11,8%` CPU và ghi nhận **`0` `ListenDrops` / `0` `ListenOverflows`** xuyên suốt toàn bộ 16 nấc.
3. **Khẳng định tính đúng đắn và độ cân bằng của thuật toán P4:** Trạng thái bảng P4Runtime sau tải giữ nguyên vẹn `205/205` mục, còn tỷ trọng phân tải giữa `s1/s2/s3` trên toàn dải `1.000`–`10.000 RPS` duy trì độ lệch cực nhỏ **`0,30`–`1,62` điểm phần trăm** (riêng 10 nấc chuẩn `1k–10k`: `0,30`–`1,20 pp`). Điều này chứng minh có bằng chứng thực nghiệm rằng thuật toán cân bằng tải `P4_16` vận hành chính xác, ổn định và không phải là nguyên nhân gây `NOT_REACHED` ở `TC01`.

## 4.4. Kết quả TC02 — Chịu lỗi `s2` và phục hồi có bảo vệ kết nối mẫu

**Bảng 4.5. Số đo tách riêng từng giai đoạn của kịch bản TC02**

| Giai đoạn | Phân bổ bucket (`s1/s2/s3`) | Bucket thay đổi / giữ nguyên | Kết quả lưu lượng HTTP 200 | Thời gian hội tụ đo được | Bằng chứng gói tin & kết nối mẫu | Kết luận |
| :--- | :---: | :---: | :--- | :--- | :--- | :---: |
| **1. Baseline** | `64 / 64 / 64` | — | `48 / 48` (`s1=14, s2=14, s3=20`) | Readback `205/205` mục | 4 PCAP (`lb-eth1=192`, `eth5=168`, `eth6=168`, `eth7=240` gói), 100% checksum TCP hợp lệ | **`PASS`** |
| **2. Hạ `s2` (Failover)** | `96 / 0 / 96` | **`64` đổi / `128` giữ nguyên** | `48 / 48` (`s1=30, s2=0, s3=18`) | Phát hiện lỗi: `1.040,97 ms` · Cập nhật bảng: **`38,96 ms`** · Tổng: `1.079,93 ms` | `lb-eth5=360` gói, **`lb-eth6=0` gói**, `lb-eth7=216` gói (0 gói gửi về `s2`) | **`PASS`** |
| **3. Phục hồi `s2` (Protected Failback)** | `64 / 64 / 64` | **`64` khôi phục / `128` giữ nguyên** | 2 socket ghim: **`6 / 6` OK** · Luồng mới: **`48 / 48`** (`s1=14, s2=13, s3=21`) | Phát hiện khỏe: `1.389,43 ms` · Cập nhật bảng: **`146,38 ms`** · Tổng: `1.535,81 ms` | 2 kết nối mẫu giữ nguyên socket & backend, `0` reconnect, `0` TCP retransmit phía client; luồng mới đến được `s2` | **`PASS`** |

**Bảng 4.6. Chi tiết hai kết nối TCP mẫu xuyên qua thời điểm trả 64 bucket về `s2`**

| Kết nối mẫu | Bucket gốc của `s2` | Backend sống sót được ghim | Yêu cầu trước failback (`before`) | Yêu cầu gửi dở xuyên qua failback (`crossing`) | Yêu cầu sau failback (`after`) | Số lần reconnect | Tăng `TCP_INFO` retrans phía client |
| :--- | :---: | :---: | :--- | :--- | :--- | :---: | :---: |
| `c1:34001 → 10.0.0.100:80` | `#79` | `s1` | `HTTP 200` (`s1`, port `34001`) | Nửa đầu đã ACK → hoàn tất `HTTP 200` (`s1`, port `34001`) | `HTTP 200` (`s1`, port `34001`) | **`0`** | **`0`** |
| `c1:34006 → 10.0.0.100:80` | `#190` | `s3` | `HTTP 200` (`s3`, port `34006`) | Nửa đầu đã ACK → hoàn tất `HTTP 200` (`s3`, port `34006`) | `HTTP 200` (`s3`, port `34006`) | **`0`** | **`0`** |

**Nhận xét và phạm vi kết luận TC02:** Kịch bản đạt **`PASS`** đầy đủ. Khi `s2` gặp sự cố, 128 bucket của `s1` và `s3` hoàn toàn không bị xáo trộn và `s2` không còn nhận bất kỳ gói nào. Khi `s2` quay lại, hai kết nối mẫu đã đăng ký trong `MyIngress.flow_pin` tiếp tục truyền thông suốt trên đúng socket cũ ngay cả khi yêu cầu HTTP đang gửi dở đi qua thời điểm thay đổi bảng, trong khi các kết nối mới không ghim được phân phối trở lại `s2` (`13/48` luồng). Phạm vi chứng minh chỉ áp dụng cho hai kết nối mẫu đã đăng ký trong cửa sổ failback và bộ đếm truyền lại TCP phía client; không suy rộng thành đảm bảo sống sót cho mọi kết nối tùy ý hay không mất gói trên toàn hệ thống.

## 4.5. Kết quả TC03 — Hạ toàn bộ ba backend (Fail-Closed)

Sau khi dừng đồng thời dịch vụ dữ liệu của `s1`, `s2` và `s3`, máy trạng thái giám sát sức khỏe phát hiện đủ 3 lần `HTTP 503` liên tiếp trên từng backend, chuyển toàn bộ sang trạng thái `DOWN` và nạp rõ ràng hành động `drop_default` cho toàn bộ bảng `bucket_to_server`.

**Bảng 4.7. Kết quả thực nghiệm kịch bản TC03 (hạ cả 3 backend)**

| Tiêu chí kiểm chứng | Kết quả đo thực tế | Trạng thái |
| :--- | :--- | :---: |
| Sức khỏe ban đầu (`s1 / s2 / s3`) | `HTTP 200 / 200 / 200` → chuyển `DOWN` sau 3 lần `HTTP 503` mỗi máy | `PASS` |
| Số luật `drop` đọc lại từ P4Runtime | **`192 / 192`** mục `drop_default` được xác nhận | `PASS` |
| Gói thử bắt được tại cổng vào switch (`lb-eth1`) | **`3` gói** khớp đủ 3 cổng nguồn (`32200: 1`, `32201: 1`, `32202: 1`) | `PASS` |
| Gói thử thoát ra các cổng backend (`lb-eth5 / 6 / 7`) | **`s1 = 0`**, **`s2 = 0`**, **`s3 = 0`** (cả 3 tệp PCAP rỗng `24 bytes`) | `PASS` |
| Phản hồi HTTP nhận được tại client | **`0` HTTP 200** — cả `3/3` probe hết hạn kết nối (`curl exit 28`) đúng kỳ vọng | `PASS` |

**Nhận xét TC03:** Kịch bản đạt **`PASS`**. Việc bắt được đủ 3 gói thử tại cổng ingress đồng thời ghi nhận `0` gói tại cả ba cổng egress chứng minh gói tin đã thực sự đi vào switch và bị chặn tại data plane theo chính sách *silent fail-closed*, loại trừ khả năng timeout do lỗi đường truyền trước switch.

## 4.6. Kết quả TC04 — Mở rộng ngang thêm máy chủ `s4`

Trong kịch bản mở rộng ngang, cổng số 8 của switch `lb` được nối sẵn tới máy chủ `s4` (`10.0.0.14:8080`, MAC `02:00:00:00:00:14`) nhưng chưa được phân bổ bucket trong giai đoạn nền (`18` luồng nền đi vào `s1=7`, `s2=1`, `s3=10`).

**Bảng 4.8. Kết quả từng bước kiểm chứng mở rộng ngang TC04**

| Giai đoạn kiểm chứng | Kết quả đo thực tế | Trạng thái |
| :--- | :--- | :---: |
| Nạp luật tiên quyết cho `s4` (khi bucket vẫn `64/64/64`) | Readback **`208`** mục (`backend_ips`, `ipv4_forward_tbl`, `reverse_nat` đã bổ sung `s4`) | `PASS` |
| Xác minh sức khỏe và dịch vụ dữ liệu của `s4` | Health probe từ `probe`: **`[200, 200, 200]`** · Data trực tiếp `s4:8080`: **`HTTP 200 (s4)`** | `PASS` |
| Xác nhận kết thúc kết nối cũ trước khi đổi bảng | `0` kết nối cũ còn mở trước thời điểm chuyển bảng | `PASS` |
| Cập nhật bảng phân tải sang 4 backend | Đổi đúng **`48` bucket** (`16` từ mỗi `s1`, `s2`, `s3`), giữ nguyên **`144` bucket** · Phân bổ cuối **`48 / 48 / 48 / 48`** (`208` mục) | `PASS` |
| Gửi `48` luồng mới qua VIP cũ (`10.0.0.100:80`) | `48/48` HTTP 200 đi đủ 4 backend: **`s1 = 18`**, **`s2 = 6`**, **`s3 = 12`**, **`s4 = 12`** | `PASS` |
| Bằng chứng PCAP NAT 2 chiều trên cùng luồng (`c1:33203`) | 4/4 điều kiện đạt: `10.0.0.1:33203 → 10.0.0.100:80` (ingress `lb-eth1`) → DNAT `10.0.0.14:8080` (`dmac=02:00:00:00:00:14` trên `lb-eth8`) → phản hồi `s4` → Reverse SNAT `10.0.0.100:80` (`smac=02:00:00:00:00:64` trên `lb-eth1`) | `PASS` |

**Nhận xét TC04:** Kịch bản đạt **`PASS`** trọn vẹn. Hệ thống chứng minh khả năng mở rộng ngang không cần thay đổi cấu trúc 4 bảng P4 lõi, bảo đảm tính tối ưu về số bucket phải dịch chuyển (`48/192 = 25%`) và tính đúng đắn của DNAT/Reverse SNAT hai chiều cho máy chủ mới `s4`. Kết quả này áp dụng cho quy trình chuyển bảng có kiểm soát sau khi rút kết nối cũ (drained cutover).

## 4.7. Tổng hợp kết quả thực nghiệm và thảo luận

**Bảng 4.9. Tổng hợp kết quả 4 kịch bản chính TC01–TC04 và thực nghiệm cô lập nút cổ chai TC01b**

| Kịch bản | Nội dung kiểm thử | Kết quả | Chỉ số nổi bật đã xác minh |
| :---: | :--- | :---: | :--- |
| **TC01** | Tải bậc thang `1.000`–`10.000 RPS` (harness Python + BMv2 gốc) | **`NOT_REACHED`** | Thực phát `610–645 RPS`, HTTP 200 `258–326 RPS`, `p95` `1.433–1.496 ms`, lệch tỷ trọng backend chỉ `0,28–4,32 pp`. |
| **TC01b** | Cô lập nút cổ chai trên cùng `load_balancer.json` (C `epoll` + `bmv2-opt`) | **`PARTIAL PASS`** *(PASS `≤ 2.000 RPS`)* | Loopback harness `10.000,0 RPS` (`p99 = 0,34 ms`). **PASS 8 nấc `200→2.000 RPS`** (`0` lỗi, `p99@1k = 0,63 ms`), đỉnh **`2.942,67 RPS`** (`×9,02`), lệch `1k–10k` chỉ `0,30–1,62 pp`, `0` `ListenDrops`, bão hòa CPU BMv2 ở `157,7%` (backends `≤ 11,8%`). |
| **TC02** | Hạ `s2` và phục hồi bảo vệ 2 kết nối mẫu | **`PASS`** | Failover đổi `64` / giữ `128` bucket trong `38,96 ms` (`0` gói về `s2`); phục hồi giữ `6/6` HTTP 200 trên 2 socket mẫu (`0` reconnect, `0` retrans) và `s2` nhận `13/48` luồng mới. |
| **TC03** | Hạ toàn bộ 3 backend (fail-closed) | **`PASS`** | Đọc lại `192/192` luật `drop`; PCAP 4 cổng: `3` gói vào switch, `0/0/0` gói ra backend, `0` HTTP 200 (`3/3` timeout). |
| **TC04** | Mở rộng ngang thêm máy chủ `s4` | **`PASS`** | Xác minh health `3/3` và drain trước cutover; đổi `48` / giữ `144` bucket (`48×4`); `s4` phục vụ `12/48` luồng mới và NAT 2 chiều đúng `4/4` qua PCAP. |

**Thảo luận chung:**
- **Về tính đúng đắn chức năng:** Cả ba kịch bản kiểm chứng cơ chế định tuyến, chịu lỗi, đóng an toàn và mở rộng (`TC02`, `TC03`, `TC04`) đều đạt **`PASS`** với bằng chứng rõ ràng từ readback P4Runtime và tệp bắt gói PCAP đa cổng.
- **Về hiệu năng trên môi trường mô phỏng:** Kết quả `NOT_REACHED` ở `TC01` kết hợp với đối chứng `TC01b` (C `epoll` + `bmv2-opt`) chứng minh rạch ròi sự tách biệt giữa *tính đúng đắn của thuật toán P4* và *tốc độ thực thi của môi trường đo + switch phần mềm BMv2*. Chỉ cần loại bỏ nút cổ chai harness Python và logging macros trên BMv2 mà giữ nguyên từng bit `load_balancer.json`, thông lượng đỉnh tăng `9,02×` lên `2.942,67 RPS` (`PASS` đến `2.000 RPS`, `p99 < 1 ms`). Để đạt `4.000`–`10.000+ RPS` trên cùng chương trình `P4_16`, bước tiếp theo về mặt kiến trúc là biên dịch sang mặt phẳng dữ liệu tốc độ dây như `eBPF/XDP`, `P4-DPDK` hoặc P4 ASIC thay vì BMv2 userspace trên CPU 2 lõi.

---

# CHƯƠNG 5. KẾT LUẬN VÀ HƯỚNG PHÁT TRIỂN

## 5.1. Kết luận

Đồ án đã hoàn thành việc thiết kế, triển khai và kiểm chứng thực nghiệm bộ cân bằng tải lớp 4 trên nền tảng `P4_16`, `BMv2`, `P4Runtime` và `Mininet`:

1. Xây dựng thành công pipeline `P4_16` thực thi băm 5-tuple `CRC16-ARC mod 192`, DNAT/Reverse SNAT với cập nhật checksum TCP tăng dần theo RFC 1624, chặn truy cập vượt mặt `DIP:8080` và mở rộng bảng `flow_pin` hỗ trợ bảo vệ luồng TCP mẫu trong quá trình phục hồi backend.
2. Hiện thực bộ điều khiển `P4Runtime` ổn định với cơ chế giám sát sức khỏe có chống dao động, phân bổ bucket tối thiểu xáo trộn và đồng bộ trạng thái đích xác nhận bằng đọc lại chính xác.
3. Thực thi và đánh giá khách quan trọn vẹn 4 kịch bản thực nghiệm chính (`TC01`–`TC04`) cùng thực nghiệm cô lập nút cổ chai `TC01b`: đạt **`PASS`** ở toàn bộ các kịch bản chức năng (`TC02`, `TC03`, `TC04`), định lượng trung thực giới hạn của cấu hình mặc định (`TC01: NOT_REACHED`, đỉnh `326,33 RPS`), đồng thời chứng minh thực nghiệm ở `TC01b` rằng trên đúng `load_balancer.json` nguyên bản, hệ thống đạt **`PASS` liên tiếp 8 nấc đến `2.000 RPS`** (`p99 = 0,63 ms` tại `1.000 RPS`, `0` lỗi), đỉnh **`2.942,67` HTTP 200/giây** (`9,02×` `TC01`) và độ lệch phân tải chỉ `0,30`–`1,62` điểm phần trăm.

## 5.2. Hạn chế của đồ án

- **Giới hạn hiệu năng của BMv2 userspace:** Ở cấu hình mặc định (`TC01`), harness Python và BMv2 bật logging macros tạo trần tại `~645` kết nối/giây (`~326` HTTP 200/giây). Ngay cả khi đã loại bỏ nút cổ chai harness (C `epoll`) và logging macros (`bmv2-opt` ở `TC01b`), switch phần mềm BMv2 chạy trên CPU 2 lõi vẫn đạt ngưỡng bão hòa ở `~157,7%` CPU từ `3.000 RPS` trở lên (đạt `PASS` đến `2.000 RPS`, đỉnh `2.942,67 RPS`), chưa đáp ứng được dải `4.000`–`10.000 RPS` trong điều kiện không keep-alive.
- **Phạm vi bảo vệ kết nối:** Bảng `flow_pin` ở `TC02` chỉ bảo vệ tập kết nối mẫu được đăng ký trước và kịch bản `TC04` giả định các kết nối cũ đã kết thúc trước khi chuyển bảng; hệ thống chưa tích hợp bộ theo dõi trạng thái kết nối tự động (stateful conntrack) trên mặt phẳng dữ liệu.
- **Giả định mạng phòng thí nghiệm:** Hệ thống yêu cầu cấu hình ARP tĩnh và chưa thực hiện đối chuẩn hiệu năng song song với các giải pháp phổ biến như `IPVS` hoặc `HAProxy`.

## 5.3. Hướng phát triển

1. **Nâng cấp thuật toán băm nhất quán và lưu dấu kết nối tự động:** Áp dụng bảng tra cứu Maglev [5] kết hợp thanh ghi P4 (register/bloom filter) theo hướng tiếp cận của SilkRoad [4] để tự động ghi nhớ ánh xạ các kết nối TCP đang hoạt động mà không cần đăng ký thủ công từ control plane khi failover hoặc scale-out.
2. **Triển khai trên mặt phẳng dữ liệu hiệu năng cao:** Biên dịch chương trình `P4_16` sang `eBPF/XDP` (qua `p4c-ebpf`/`NIKSS`), `P4-DPDK` hoặc switch phần cứng P4 để vượt qua trần userspace `~2.943 RPS` của BMv2, kiểm chứng trọn vẹn dải `4.000`–`10.000+ RPS` và so sánh trực tiếp với `IPVS`/`HAProxy`.
3. **Mở rộng tính năng vận hành:** Hỗ trợ phân tải có trọng số không đồng đều theo năng lực từng backend, bổ sung xử lý ARP/ICMP cơ bản cho VIP và kiểm tra sức khỏe đa giao thức (TCP/HTTP/gRPC).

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
