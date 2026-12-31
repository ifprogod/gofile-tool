# Sổ công thức: mười quy trình cho những việc người ta thật sự chạy

Mỗi công thức là một dòng lệnh copy-paste mà bản phát hành này phân tích được, và mỗi công thức ghi rõ hàng rào bảo vệ nào đang áp dụng. Không cần máy thứ hai, không cần GUI, không cần service account — nhưng đúng những lệnh này chạy nguyên văn qua `gft schedule-recipe` khi bạn muốn hệ điều hành giữ lịch.

**Trước công thức đầu tiên:** chạy `gft login` (hoặc `gft guest`) một lần để có token tài khoản, và `gft doctor --local --fix-plan` một lần để xác nhận môi trường:

```bash
gft doctor --local --fix-plan
```

`--fix-plan` in ra mỗi kiểm tra đang lỗi kèm đúng những lệnh để xử lý, nên một dòng đỏ là hành động tiếp theo chứ không phải điều bí ẩn.

## 1. Sao lưu thư viện ảnh một chiều, không upload lại thứ đã có

```bash
gft sync ./photos --folder-id AbCdEf123 --include "**/*.jpg" --dry-run
gft sync ./photos --folder-id AbCdEf123 --include "**/*.jpg"
```

`sync` so sánh theo MD5 và kích thước, nên lần chạy sau chỉ đẩy phần thay đổi. Giữ `--hash-cache ./photos.hashcache` giữa các lần chạy để bỏ qua việc băm lại file không đổi; `--dry-run` in kế hoạch mà không chạm mạng.

## 2. Đồng bộ hai chiều với quy tắc xung đột đọc được

```bash
gft sync ./notes --folder-id AbCdEf123 --bidirectional --dry-run
gft sync ./notes --folder-id AbCdEf123 --bidirectional
```

`--bidirectional` trộn cả hai chiều theo MD5/kích thước; file bị sửa ở cả hai phía được xử lý theo quy tắc đã ghi trong tài liệu chứ không phải "ai ghi sau thì thắng". Luôn chạy `--dry-run` trước — nó liệt kê từng thay đổi mà mỗi chiều sẽ làm.

## 3. Chia sẻ file tạm thời rồi thu hồi

```bash
gft upload ./report.pdf --folder-id AbCdEf123 --public   # tải lên và publish trong một lệnh
gft links AbCdEf123                                      # xem chính xác link chia sẻ lộ gì
gft delete AbCdEf123 --yes                               # thu hồi khi xong
```

Upload mặc định là riêng tư: `--public` publish ngay trong lệnh, và `gft public --private` đảo lại. `gft links` in URL tải xuống cùng giới hạn số mục mỗi link, để bạn biết người nhận thấy gì trước khi gửi. Hạn dùng là thuộc tính của `set` — `gft set AbCdEf123 --attribute ATTRIBUTE --value JSON`, kèm `--delete-after-expiry` cho tuỳ chọn premium "xoá sau khi link hết hạn" — và `gft lifecycle --folder-id AbCdEf123` rà soát nội dung sắp hết hạn rồi gia hạn keepalive.

## 4. Tải gói lớn và tiếp tục sau khi mạng rớt

```bash
gft dl AbCdEf123 -o ./incoming --resume --segments 4 --resume-segments
```

`--resume` bỏ qua file đã xong, `--resume-segments` giữ bitmap `.part.gftseg` để file nhiều segment bị ngắt tiếp tục đúng chỗ. `gft dl AbCdEf123 -o ./incoming --dry-run` cho xem danh sách chọn trước khi ghi bất cứ thứ gì.

## 5. Duyệt hoặc mount nội dung remote mà không tải trước

```bash
gft serve AbCdEf123 --protocol webdav --port 8080
```

`gft serve` mở nội dung qua HTTP Range, WebDAV, hoặc S3 trên loopback; rclone (hoặc "Connect to Server" của file manager) mount endpoint đó, nên không có gì bị copy cho tới khi một file được đọc. Xem [rclone và gofile-tool](rclone.md) để biết cách nối `rclone mount` / `rclone serve` và cách xử lý token.

## 6. Lưu trữ mã hoá một thư mục thành một file tất định

```bash
export GFT_KEY="$(cat ~/.secrets/backup.key)"
gft archive-upload ./documents --folder-id AbCdEf123 --key-env GFT_KEY --dry-run
gft archive-upload ./documents --folder-id AbCdEf123 --key-env GFT_KEY
```

Thư mục thành một `.tar.gz` tất định (có thể bọc `GFTENC01`), nên cùng một cây mã cho ra cùng một archive và dedup vẫn hiệu quả. Passphrase đọc từ biến môi trường bạn chỉ định, không bao giờ nằm trên dòng lệnh.

## 7. Kho snapshot: giữ lịch sử, khôi phục bất kỳ mốc nào

```bash
gft repo AbCdEf123 --repo-action init --key-env GFT_KEY
gft repo ./data --repo-action backup --folder-id AbCdEf123 --tag nightly --key-env GFT_KEY
gft repo AbCdEf123 --repo-action snapshots --key-env GFT_KEY
gft repo AbCdEf123 --repo-action restore --snapshot-id latest -o ./restored --key-env GFT_KEY
```

`repo` lưu chunk theo content-defined chunking, nên snapshot thứ hai chỉ đẩy phần chunk thay đổi. `--tag` đặt nhãn cho snapshot, và `restore` dựng lại một snapshot vào thư mục trống.

## 8. Để hệ điều hành giữ lịch (systemd, launchd, hoặc Windows Task Scheduler)

```bash
gft schedule-recipe sync-mirror --platform systemd --every 15m --folder-id AbCdEf123 --json
gft schedule-recipe queue-drain --platform systemd --every 10m --json
gft schedule-recipe doctor --platform launchd --at 03:00 --json
```

`schedule-recipe` dựng unit, timer, hoặc scheduled task đã được kiểm tra rồi in ra — nó không cài gì cả, nên bạn xem file trước khi `systemctl --user enable --now`. Recipe có sẵn: `sync-mirror`, `queue-drain`, `doctor`, và `daemon` chạy dài hạn (`Restart=always` trên systemd, `KeepAlive` trên launchd). `--platform windows` in ra file lệnh `schtasks`.

## 9. Xả hàng đợi offline với giới hạn băng thông

```bash
gft queue drain --queue-dir ./queue --workers 2 --jobs 2 --limit-rate 4194304
```

`queue drain` xử lý các job đã ghi journal trong một thư mục: sống qua lần khởi động lại, giữ đúng thứ tự hàng đợi, và `--limit-rate` nhận byte/giây (ở đây 4 MiB/s) để lần xả ban đêm không chiếm hết đường truyền. `gft queue drain --queue-dir ./queue` khi hàng đợi rỗng là no-op, nên đặt lịch vài phút một lần là an toàn.

## 10. Cho AI agent dùng cùng tài khoản, chỉ đọc

```bash
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --allow-account
```

Lệnh này mở MCP server trên stdio với sáu tool và **không** có khả năng ghi: `gofile_plan_upload` và `gofile_job_status` luôn bật, thêm `--allow-network --allow-account` thì có `gofile_info`, `gofile_quota`, `gofile_dedup`, `gofile_search`. Các động từ phá huỷ (`delete`, `rename`, `move`, `public`) hoàn toàn không được phơi ra qua MCP. Muốn xem toàn bộ 12 tool, danh sách resource/prompt, và cờ publish lên directory, đọc [hướng dẫn MCP](mcp.md).

## Nên biết thêm

- Mọi lệnh đều nhận `--json` cho envelope có version, và `--lang vi` (hoặc `GFT_LANG=vi`) bản địa hóa message cho mọi lệnh có nhận cờ toàn cục. Bảy lệnh frontend (`check`, `queue`, `profile`, `skill`, `plugin`, `commands`, `examples`) nêu rõ cờ này không được hỗ trợ và thoát `2` thay vì lặng lẽ bỏ qua.
- `gft tui` là trình duyệt hai khung trên terminal kèm dashboard quota; `gft webui --root DIR` mở web console cục bộ chỉ đọc cho các journal trong `DIR`.
- `gft doctor --local --fix-plan` là lệnh đầu tiên nên chạy khi có gì đó sai, và `gft support-bundle` gom đúng những dữ kiện đó vào một file cho bug report.
