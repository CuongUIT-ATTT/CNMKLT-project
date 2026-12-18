# Bộ kiểm thử P4/SDN v2

Phạm vi: chỉ topology Mininet/BMv2 của đồ án. Không nhắm dashboard :8090, dịch vụ LAN hoặc máy sản xuất. Bốn testcase sau thay danh sách demo cũ; minh chứng G0/G1/G2 giữ riêng để đối chiếu, không tự chuyển sang PASS cho v2.

| ID | Bài kiểm thử | Điều kiện đối chiếu | Bằng chứng cần giữ |
|---|---|---|---|
| TC-01 | Bậc tải HTTP 1.000, 2.000, …, 10.000 RPS qua VIP | 3 backend khỏe, 192 bucket chia 64/64/64. Báo từng nấc, không suy diễn đạt 10.000 từ nấc thấp. | RPS mục tiêu, số kết nối được thử, số yêu cầu HTTP đã ghi vào TCP, số phản hồi 200 hợp lệ, lỗi/timeout, p50/p95/p99, số phản hồi theo backend. |
| TC-02 | Hạ riêng s2; giữ luồng dài trên survivors qua lúc đưa s2 trở lại | Khi DOWN chỉ sửa 64 bucket s2, 128 khác không đổi. Khi UP chỉ đưa lại sau health check; giữ nguyên backend cho các kết nối đã ghim. Luồng mới phải thấy s2. | Mốc lỗi/khôi phục, đọc lại bảng/luồng ghim, ID của yêu cầu trên cùng socket, số request gửi/nhận, lỗi/timeout/RST, retransmit từ capture nếu có. |
| TC-03 | Cả s1, s2, s3 đều down | Readback đủ 192 mục drop rõ ràng; có gói vào switch nhưng không có gói phù hợp ra backend. Không có HTTP 200 giả. So sánh cả ba egress; số liệu quan sát thực nghiệm không lấy từ mô phỏng. | Trạng thái health cả ba, snapshot 192 mục drop, ingress/egress PCAP, kết quả yêu cầu đến VIP và trạng thái cleanup. |
| TC-04 | Mở rộng từ 3 lên 4 backend | Chuẩn bị cổng riêng, IP/MAC, health, forward, DNAT/reverse NAT của s4 trước khi phân tải. Kỳ vọng 48 bucket mỗi máy: chuyển 16 từ mỗi máy cũ, không sửa 144 bucket còn lại. | Readback/topology trước và sau, 48 bucket đổi, các luồng mới có phản hồi từ s4 và packet capture chứng minh NAT hai chiều qua cùng VIP. |

## Các giới hạn quan trọng

- RPS đo **request HTTP trên giây**, không phải packet/s. TC-01 dùng kết nối TCP mới cho mỗi yêu cầu, không retry, ba client Mininet chạy cùng cửa sổ. Cửa sổ 3 giây/nấc là bài demo ngắn, không phải đo bền tải. Nếu ghi được dưới 98% tải mục tiêu vào TCP, kết quả là NOT_REACHED; nếu đạt ngưỡng phát nhưng thành công dưới 99,9% số yêu cầu định phát, hoặc tỷ trọng của bất kỳ backend nào lệch quá 10 điểm phần trăm so với 1/3, là FAIL. Ghi trung thực số bị bỏ qua do giới hạn bộ phát, lỗi kết nối, HTTP và timeout. Không có SLA chia đều chính xác theo số byte.
- TC-02 mục tiêu “không mất” chỉ kiểm chứng cho dòng đang khỏe đi qua thời điểm **failback**, không hứa giữ được kết nối đã nằm trên s2 lúc chính s2 tắt. Giữ phân biệt mất yêu cầu, TCP retransmit và bằng chứng có mất gói/không; không suy ra zero packet loss từ HTTP 200.
- TC-03 drop là **hành vi mong đợi trong lab all-down**; PASS của testcase không có nghĩa request được phục vụ.
- TC-04 48/48/48/48 là phân bổ bucket dự kiến, không bảo đảm tỷ lệ request luôn đúng 25% hoặc chứng minh hiệu năng tăng tuyến tính.

## TC-01: kiểm tra tại chỗ trước khi chạy thật

Chạy unit test: python3 tools/testcases-v2/test_tc01.py -v

Runner real có tùy chọn --exercise-rps-ladder. Nó yêu cầu bộ công cụ chuẩn và hai bước đã có của đồ án: preflight đặc quyền mới, sau đó runtime được operator chấp thuận. Cả hai phải cùng bật --exercise-rps-ladder và dùng cùng biên nhận. Dùng receipt và artifact riêng cho TC01, không dùng lại của G2. Bộ chạy không khởi động từ HTTP dashboard, không cho đổi VIP hoặc địa chỉ đích, và từ chối namespace của host. Chưa chạy thực tế mức tải nào khi soạn bộ v2 này.


## TC-03: chuẩn bị chạy thật

Dùng tùy chọn --exercise-tc03 ở cả bước preflight mới và bước runtime đã có xác nhận của operator. Đây là chế độ độc lập, không dùng chế độ G2 --exercise-all-down cũ. Chỉ dừng tiến trình data của s1/s2/s3 do phiên lab này tạo; sau khi khóa 192 đường, chạy ba probe HTTP giới hạn rồi giữ PCAP và thực hiện dọn dẹp có xác minh. Không chạy trên dashboard.

Chi tiết TC-03/04 được ghi trong docs/acceptance-v2-tc03-tc04.md. Bản chạy thử TC-04 ở checkout riêng CNMKLT-case4-scaleout để bổ sung cổng 8, quy trình readiness và thu bằng chứng mà không đổi topology chuẩn. Đọc docs của bản đó và kiểm tra đã biên dịch trước khi xin phép chạy lab.

TC-02 có bản thử riêng CNMKLT-case2-recovery, hướng dẫn docs/case2-protected-reintegration.md. Bản này không cài lên dashboard hoặc thay pipeline chính. Phạm vi giữ kết nối là chính các luồng mẫu đã ghi nhận trước, không phải mọi phiên TCP bất kỳ.
