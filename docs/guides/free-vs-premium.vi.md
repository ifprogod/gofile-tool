# Tài khoản miễn phí so với Premium

Gofile có hai dạng miễn phí — tài khoản **guest** tự tạo và tài khoản **standard** đã đăng
ký — cùng hai dạng trả phí: **Premium theo gói** và **Premium trả theo sử dụng (credit)**.
Trang này ghi lại mỗi tầng được dùng gì, `gft` làm được gì trên từng tầng, và số đo từ một
phiên test trực tiếp, để script thất bại đúng lý do và người vận hành chọn đúng tầng.

**Nguồn:** [FAQ](https://gofile.io/faq), [tham chiếu API](https://gofile.io/api) và
[trang Premium](https://gofile.io/premium) chính thức, tải ngày 2026-12-23, kèm một phiên
test cùng máy chủ với một tài khoản guest và một tài khoản Premium trả theo sử dụng
trong cùng ngày.

## Giới hạn các tầng trong cái nhìn nhanh

| | Guest / standard (miễn phí) | Premium theo gói | Premium trả theo sử dụng |
| --- | --- | --- | --- |
| Lưu trữ | Tạm thời: giữ ~10 ngày không có lượt tải (mỗi lượt tải đặt lại đồng hồ); nội dung hết hạn có thể chuyển sang kho lạnh | 3 TB vĩnh viễn | Không giới hạn, tính $3 / TB / tháng |
| Traffic tháng | 100 GB / 30 ngày, tính **theo địa chỉ IP** | 5 TB | $2 / TB |
| Chi phí | $0 (có quảng cáo) | $7,50 / tháng trả theo năm ($9 trả tháng) | Tối thiểu $10 / tháng |
| Số nội dung lưu | Tối đa 10.000 (`error-limits`, HTTP 403) | Theo gói | Theo gói |
| Băng thông | Không bao giờ ép tốc (chính thức) | Không ép tốc, ưu tiên máy chủ | Không ép tốc, ưu tiên máy chủ |
| Direct link | Không có | Tối đa 100 mỗi nội dung: hạn expiry, IP allowlist, quy tắc domain, HTTP basic auth | Như trên |
| Diện API | Upload, tạo thư mục, cập nhật, xóa, chi tiết tài khoản | Mọi endpoint | Mọi endpoint |

Traffic của tài khoản miễn phí tính theo IP: trên mạng văn phòng hoặc VPN dùng chung, lượt
tải của người khác cũng trừ vào 100 GB của bạn. Vượt hạn mức sẽ tạm giới hạn một số chức năng
tải xuống cho đến khi mức dùng giảm lại.

## `gft` làm được gì trên từng tầng

| Lệnh hoặc đường đi | Guest / standard | Premium | Ghi chú |
| --- | --- | --- | --- |
| `upload`, `mkdir`, `rename`, `set`, `delete` | được | được | Endpoint miễn phí — đã thử trên cả hai tầng |
| `account`, `quota` | được | được | `gft account` cảnh báo tầng miễn phí từ PR #114; `gft quota` in các trường credit trên premium |
| `info`, `tree` (auth mode mặc định) | được | được | Đi qua đường website-token, không phải API liệt kê Premium |
| `info`, `tree --auth-mode api` | không — `ACCESS_DENIED` (`error-notPremium`, HTTP 401) | được | `GET /contents/{id}` gắn thẻ Premium |
| `search` | không — cùng lỗi | được | Endpoint Premium-only, không có fallback website |
| `copy`, `move`, `import` | không — cùng lỗi | được | Endpoint Premium-only |
| `direct-link`, `update-link`, `delete-link` | không — cùng lỗi | được | Direct link là tính năng Premium; guest tạo trả `401 error-notPremium`, premium tạo ra link vĩnh viễn |
| Tải nội dung của chính bạn | được | được | Tầng miễn phí tải qua luồng website-token |
| Tải đa segment (`--segments`) | được, tới giới hạn range của CDN | được | Xem mục giới hạn tốc độ bên dưới |

Trên tầng miễn phí, lỗi đến dạng `ACCESS_DENIED` với `api_status: error-notPremium`. Từ
PR #114, thông điệp nêu rõ các thao tác Premium-only (liệt kê, search, copy, move, import,
direct link) và trỏ tới `gft account` để xem tầng của token. Vượt hạn mức (`error-limits`)
nêu giới hạn 10.000 nội dung và trỏ tới `gft quota`.

## Giới hạn tốc độ và những gì chúng tôi quan sát được

- Giới hạn áp dụng **theo từng endpoint, theo cả IP lẫn tài khoản**; vượt sẽ trả HTTP 429
  `error-rateLimit`, `gft` ánh xạ thành mã `RATE_LIMIT` có thể thử lại. Lạm dụng lặp lại
  có thể khiến IP bị chặn tạm (chính thức).
- Trong phiên 2026-12-23, tải một file với `--segments 32` và `--segments 64` dính
  `429 Download service tạm thời không khả dụng`; `--segments 16` ổn định. Giảm
  `--segments` khi CDN phản kháng — chính thông điệp lỗi cũng gợi ý như vậy.
- Upload đệ quy 200 × 1 MB chạm trần ~23 MB/s tổng, bất kể `--upload-workers 64` hay
  `256` (chế độ tuần tự `--upload-workers 1` mất 50 giây so với 8,5 giây), nên số worker
  mua độ trễ thấp chứ không phải throughput vô hạn.

## Hiệu năng đo được (cùng máy chủ, 2026-12-23)

| Thao tác | Guest | Premium |
| --- | --- | --- |
| Upload 100 MB | 37,4 MB/s | 30,6 MB/s |
| Upload 500 MB | 58,7 MB/s | 59,1 MB/s |
| Upload 2 GB | 21,2 MB/s (96 giây) | 27,3 MB/s (75 giây) |
| Tải 500 MB, `--segments 1` | 32,4 MB/s | 36,8 MB/s |
| Tải 500 MB, `--segments 16` | qua được sau một lần 429 | 25,0 MB/s |
| Upload đệ quy 200 × 1 MB | 8,5 giây (`--upload-workers 64`) | 8,7 giây (`--upload-workers 256`) |
| Tải ẩn danh qua direct link | không có trên bản miễn phí | 56–71 MB/s |

Không thấy trần kích thước file ở 2 GB trên cả hai tầng, và tài liệu chính thức không
công bố giới hạn kích thước file cố định cho upload miễn phí. Tốc độ lấy từ một máy chủ
datacenter; mạng dân cư sẽ khác, nhưng hai tầng cùng nằm trong khoảng này tại đây.

## Tóm tắt giá (2026-12)

- **Miễn phí:** $0, có quảng cáo, lưu trữ tạm thời, traffic 100 GB / 30 ngày tính theo IP.
- **Theo gói:** $7,50 / tháng trả theo năm (hoặc $9 trả tháng) → 3 TB lưu trữ vĩnh viễn,
  5 TB traffic tháng, đủ tính năng Premium.
- **Trả theo sử dụng (credit):** lưu trữ $3 / TB / tháng cộng traffic $2 / TB, tối thiểu
  $10 usage tháng — mô hình sau các tài khoản `premiumType: credit`; `gft quota` in số dư
  và đơn giá.

## Xem thêm

- [Xử lý sự cố](troubleshooting.md) — tra mã lỗi `RATE_LIMIT`, `ACCESS_DENIED` và bạn
- [FAQ](faq.md) — câu hỏi về ghép token và hạn mức premium
- [Quy trình CLI](cli-workflows.md) — lịch trình và daemon theo cấu hình
- [Tương thích API Gofile](gofile-api-compatibility.md) — cách công cụ ánh xạ phản hồi
  từ upstream
