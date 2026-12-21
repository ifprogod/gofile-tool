# rclone và gofile-tool

Hai công cụ, hai hướng — chọn hướng hợp với quy trình của bạn:

| Hướng | Dùng khi |
| --- | --- |
| Backend Gofile chính thức của rclone | Bạn sống trong rclone và muốn Gofile như một remote thêm (copy, sync, mount) |
| `gft serve` làm endpoint WebDAV / S3 cho rclone | Bạn muốn đồng bộ nội dung Gofile với các dịch vụ khác của rclone mà không tải về trước |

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

Chọn backend chính thức (hướng 1) cho truy cập file hằng ngày; chọn `gft serve` (hướng 2) khi bạn cần engine sync của rclone với các dịch vụ cloud khác.
