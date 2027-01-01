# Cách tôi tự động hóa upload Gofile hàng triệu file mà không sợ mất dữ liệu

> **Bản nháp chỉ nằm trong repo.** `web/scripts/lib/links.mjs` loại `docs/blog/` và `docs/tutorials/` khỏi site đã phát hành, nên cả sidebar lẫn `llms.txt` đều không trỏ tới trang này. Các cổng tài liệu vẫn quét nó: hãy giữ lệnh, cờ và giới hạn cho đúng, và chuyển thành hướng dẫn (một trang trong `docs/guides/` cộng mục sidebar trong `web/astro.config.mjs`) khi sẵn sàng phát hành.

Câu chuyện Vấn đề → Giải pháp: upload hàng loạt bị đứt giữa chừng, không
resume, không kiểm chứng — và cách `gft` làm pipeline đủ deterministic để
tin tưởng.

## Vấn đề

Công việc trông đơn giản: đẩy một tập file lớn (liên tục lớn dần) lên Gofile
theo lịch, lưu các link kết quả ở đâu đó máy đọc được, và không bao giờ mất
bảng kê file nào đã upload. Phiên bản đầu tiên là một vòng lặp quanh `curl`.
Nó hoạt động — cho tới khi không:

- **Lỗi âm thầm.** Rate limit, website token bị xoay, hay mạng chập chờn đều
  trả về cùng một response rỗng, và vòng lặp vui vẻ chuyển sang file tiếp.
- **Không resume được.** Khi tiến trình chết ở file 4.000, không có ghi chép
  nào cho biết 3.999 file đầu đã thật sự lên hay chưa, nên cả loạt chạy lại
  từ đầu — hoặc tệ hơn, sinh bản trùng lặp.
- **Không kiểm chứng.** "Lệnh thoát ra" không đồng nghĩa với "file đã nguyên
  vẹn phía bên kia", và không ai phân biệt được điều đó trong log.

## Thực tế đã hỏng

Ba thứ riêng biệt, phát hiện theo cách đắt giá:

1. **Website token của Gofile xoay vòng.** Việc scrape `X-Website-Token` tĩnh
   chết ngay khi trang chuyển sang token sinh phía trình duyệt. Bất kỳ script
   nào đọc `config.js` một lần rồi cache đều bắt đầu trả `error-notPremium`
   hoặc fail im lặng.
2. **Đầu ra hướng người.** Bảng Rich có màu trong terminal thì tuyệt, nhưng vô
   dụng trong file log. `grep` chúng vỡ mỗi lần layout đổi.
3. **Không có hợp đồng lỗi.** Không có exit code có tài liệu thì "retry" và
   "bỏ cuộc" là cùng một nhánh trong script.

## Giải pháp

`gft` (CLI của `gofile-tool`) coi từng vấn đề trên là bài toán chính thống —
xem [automation contract](../reference/automation-contract.vi.md) cho đặc tả
đầy đủ:

- **Đầu ra đọc bằng máy.** Mọi lệnh chấp nhận `--json` và in bao ổn định:
  `ok`, `error.code`, `data`. Script phân nhánh theo `error.code`, không bao
  giờ theo chữ trong thông báo.
- **Exit code có tài liệu** (`0–6` cộng `130` cho ngắt), để CI phân biệt
  "hãy retry tôi" với "cấu hình sai" mà không cần parse stdout.
- **Job có thể tiếp tục.** Upload chạy như job có journal (`--job-dir`); tiến
  trình bị giết được đối soát bằng `gft job-reconcile` thay vì chạy lại. Chi
  tiết trong [hướng dẫn vận hành và hàng đợi](../guides/operations-and-queue.vi.md).
- **Xác thực không cần trình duyệt.** Website token được tạo bởi QuickJS nhúng
  trong ~80 ms — không Chromium, không copy token tay. Xem
  [vì sao tool tải vỡ](../guides/gofile-token-rotation.vi.md).
- **Guardrails.** `gft.policy.toml` có thể cấm lệnh, chặn trần byte và ép
  chạy `--dry-run` trước — xem [chính sách và hàng rào](../guides/policy-and-guardrails.vi.md).

## Quy trình hiện tại trông như thế nào

Preflight, upload, và đọc bao JSON như mọi API khác:

```bash
gft doctor --local --json
gft upload ./report.pdf --public --json
gft download CONTENT_ID -o ./downloads -w 16 --segments 8 --auth-mode quickjs --json
gft job-status --job-dir ./upload.job --summary --json
gft commands --search upload --json
```

Mọi thứ script cần nằm ở dòng cuối của stdout và ở exit code của tiến trình
— không phải cào từ bảng in màu.

## Kết quả

- **Lỗi trở nên tường minh.** Exit khác không kèm `error.code` nghĩa là scheduler
  retry đúng các file thất bại, không phải cả loạt.
- **Ngắt là rẻ.** Journal ghi lại tiến độ, nên redeploy hay máy ngủ đánh thức
  là tiếp tục, không phải bắt đầu lại.
- **Kiểm chứng là một phần của truyền tải**, không phải ý nghĩ sau: hash check
  và `gft info` xác nhận thứ thật sự đã tới nơi.
- **Cùng một lệnh chạy mọi nơi** — laptop, cron, CI — vì đầu vào duy nhất là
  đường dẫn, một file token và các cờ.

Không có phép thuật: chiến thắng đến từ việc từ chối xây tự động hóa trên đầu
ra vốn dĩ không được thiết kế để parse.

## Đọc thêm

- [CLI reference — toàn bộ lệnh và alias](../reference/cli.vi.md)
- [Automation contract — bao JSON và exit code](../reference/automation-contract.vi.md)
- [Vận hành & hàng đợi — job bền vững quy mô lớn](../guides/operations-and-queue.vi.md)
- [Chính sách & guardrails — deny-by-default](../guides/policy-and-guardrails.vi.md)
- [Xử lý sự cố — bảng tra mã lỗi](../guides/troubleshooting.vi.md)
