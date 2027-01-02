# rclone và gofile-tool

Hai công cụ, hai hướng — chọn hướng hợp với quy trình của bạn:

| Hướng | Dùng khi |
| --- | --- |
| Backend Gofile chính thức của rclone | Bạn sống trong rclone và muốn Gofile như một remote thêm (copy, sync, mount) |
| `gft serve` làm endpoint WebDAV / S3 cho rclone | Bạn muốn đồng bộ nội dung Gofile với các dịch vụ khác của rclone mà không tải về trước |
| `gft serve --mount DIR` | Bạn chỉ muốn nội dung hiện ra như thư mục cục bộ, và đồng ý cài `rclone` |

## 1. Backend Gofile chính thức của rclone

rclone `>= 1.76.1` có sẵn backend `gofile` chính thức, chỉ cần đúng một thứ từ gofile-tool: token tài khoản của bạn.

```bash
# Xuất cùng token tài khoản mà gft đang dùng (hoặc tạo tài khoản guest):
gft login --export-token ./account.token      # tài khoản có sẵn
gft guest --export-token ./guest.token        # guest mới

# Đăng ký một lần với rclone:
rclone config
#   New remote -> name: gofile -> type: gofile
#   access_token -> dán nội dung file account.token

# Từ đó Gofile hoạt động như mọi remote rclone khác:
rclone lsf gofile:
rclone copy gofile:MyFolder ./local --transfers 8
rclone mount gofile: /mnt/gofile --daemon
rclone sync ./local gofile:MyFolder --dry-run   # xem trước trước đã
```

- Backend băm MD5 (rclone `>= 1.76.1`); chạy `rclone backend help gofile` để xem mọi khóa cấu hình.
- Token tài khoản Gofile xoay vòng: khi rclone bắt đầu lỗi xác thực, xuất lại token (`gft login --export-token`) và cập nhật remote. Xem [Xoay website token](gofile-token-rotation.md).
- Để gương hai chiều có xử lý xung đột, `rclone bisync gofile: ./local` chạy trên cùng remote — đọc lưu ý của bisync trước.

## 2. `gft serve` làm endpoint WebDAV / S3 cho rclone

`gft serve` expose nội dung Gofile — và ghi ngược qua nó — dưới dạng gateway cục bộ. rclone dùng gateway đó như một remote WebDAV hoặc S3, đây là con đường ngắn nhất giữa Gofile và bất kỳ backend nào khác của rclone:

```bash
# Terminal A - gateway trên nội dung Gofile (đọc và ghi):
gft serve CONTENT_ID --protocol webdav --port 8080 --auth-mode quickjs

# Terminal B - trỏ rclone vào gateway:
rclone config
#   New remote -> name: gfile-dav -> type: webdav
#   url -> http://127.0.0.1:8080 -> vendor -> Other

# Gofile -> dịch vụ khác:
rclone sync gfile-dav: s3:my-bucket/backup --dry-run

# Dịch vụ khác -> Gofile (PUT tải lên qua gateway):
rclone copy ./local gfile-dav:
```

- `--protocol s3` thay bằng endpoint tương thích S3 (`--bucket` đặt tên bucket; truyền `ACCESS_KEY:SECRET_KEY` qua `--gateway-auth-env`).
- Gateway mặc định gắn `127.0.0.1`. Khi expose ra ngoài localhost, hãy đặt `--gateway-auth-env` (Bearer/Basic hoặc `ACCESS_KEY:SECRET_KEY`) — tuyệt đối không chạy gateway mở trên interface công khai.
- Gateway là tiến trình cục bộ, không phải daemon: giữ nó chạy trong suốt thời gian job rclone chạy.
- `--auth-mode quickjs|browser|api` quyết định gateway tự xác thực với Gofile thế nào; xem [hướng dẫn xử lý sự cố](troubleshooting.md), mục 3.

- Chưa chắc rclone đã cài? `gft doctor --local --json` báo kiểm tra `RCLONE`: `ok` khi `rclone` có trên `PATH`, `warning` kèm link cài đặt khi không có. Nó chỉ tra binary, không bao giờ chạy nó, và chỉ báo có/không thay vì đường dẫn tìm được, nhờ vậy báo cáo vẫn dán vào issue được. `gft doctor --local --fix-plan` sau đó liệt kê các lệnh cài đặt.

## 3. `gft serve --mount`: một lệnh khi bạn chỉ muốn có một thư mục

`0.2.8` thêm `--mount DIR` cho `gft serve`: lệnh dựng gateway WebDAV, mount nó bằng rclone và giữ foreground cho
tới khi rclone thoát — tức là quy trình hai terminal ở mục 2 gộp thành một lệnh.

```bash
# Mount nội dung của bạn tại /mnt/gofile rồi dùng như một thư mục bình thường:
gft serve CONTENT_ID --protocol webdav --mount /mnt/gofile --token-file ./acc1.token --auth-mode quickjs

# Xem đúng lệnh rclone sẽ chạy mà không mount gì:
gft serve CONTENT_ID --protocol webdav --mount /mnt/gofile --dry-run --json

# Truyền cờ cho rclone (lặp lại được):
gft serve CONTENT_ID --protocol webdav --mount /mnt/gofile \
  --rclone-arg=--dir-cache-time=30s --rclone-arg=--vfs-cache-max-size=2G
```

Argv cố định và kiểm tra được:

```text
rclone mount :webdav: /mnt/gofile --webdav-url http://127.0.0.1:<port>/ --vfs-cache-mode writes [--rclone-arg …]
```

| Tình huống | Kết quả |
| --- | --- |
| Máy chưa cài `rclone` | `MOUNT_UNAVAILABLE` trước khi mount bất cứ thứ gì; `--dry-run` vẫn in argv và báo `rclone_path: null` |
| `--protocol http` hoặc `s3`, thư mục tương đối, hoặc kèm `--serve-requests` | `INVALID_INPUT` |
| Thư mục là symlink hoặc không tồn tại | `UNSAFE_PATH` |
| rclone thoát | gateway tắt theo, envelope báo `rclone_exit` (khác không thì `ok: false`) |

- Vì sao đây là wrapper chứ không phải filesystem tự viết: Gofile trả link tải có chữ ký và hết hạn, không có
  rename hay ghi ngẫu nhiên, nên một filesystem POSIX sẽ phải bịa ra semantics mà tầng VFS của rclone đã mô hình
  hoá trung thực. Mount thừa hưởng luật cache của rclone — đọc là range request, ghi đi qua
  `--vfs-cache-mode writes`.
- `--mount` cần `--protocol webdav`; dùng mục 2 (`--protocol s3`) khi bạn thực sự muốn một endpoint S3.
- Đã kiểm chứng trong repo: mã từ chối và argv của `--dry-run` có test riêng
  (`tests/unit/cli/test_command_handlers.py`), đường mount được chạy với rclone giả. Mount bằng rclone thật trong
  CI vẫn còn mở — theo dõi ở issue #206.

Chọn backend chính thức (hướng 1) cho truy cập file hằng ngày; chọn `gft serve` (hướng 2) khi bạn cần engine sync của rclone với các dịch vụ cloud khác; chọn `--mount` (hướng 3) khi muốn nội dung hiện ra như một thư mục cục bộ mà không phải tự viết `rclone config`.
