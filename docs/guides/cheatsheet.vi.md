# Thẻ lệnh nhanh một trang: 10 lệnh dùng mỗi ngày

Mười dòng sao chép cho các quy trình hằng ngày; giải thích đầy đủ nằm trong
[quickstart](quickstart.vi.md) và [tham chiếu CLI](../reference/cli.md).

## 1. Cài đặt

```bash
pipx install 'gofile-tool[quickjs,crypto,mcp]'
```

Cài đặt cách ly với các extra thường dùng; chạy `gft doctor` sau đó để kiểm tra môi trường cục bộ.

## 2. Tải lên

```bash
gft upload ./report.pdf --public --json
```

Gửi một file và đọc mã nội dung từ trường `data.id` trong JSON.

## 3. Tải xuống

```bash
gft download CONTENT_ID -o ./downloads --json
```

Tải một liên kết về đĩa có kiểm tra kích thước và băm.

## 4. Thông tin

```bash
gft info CONTENT_ID
```

Siêu dữ liệu của một liên kết; dùng `gft tree CONTENT_ID` để duyệt các mục con.

## 5. Đồng bộ

```bash
gft sync ./local-folder --folder-id FOLDER_ID
```

Đẩy thay đổi cục bộ vào thư mục theo khác biệt MD5/kích thước.

## 6. Hàng đợi

```bash
gft queue add CONTENT_ID --queue-dir ./gft-queue
```

Đưa tải xuống vào hàng đợi bền vững; xử lý sau bằng `gft queue drain --queue-dir ./gft-queue`.

## 7. Kiểm thử

```bash
gft check ./links.txt -x --budget 2GiB --json
```

Kiểm tra danh sách liên kết trong ngân sách byte; dữ liệu tải về không được giữ lại.

## 8. Hồ sơ

```bash
gft profile init
```

Tạo hồ sơ JSON cục bộ mà các cờ có thể ghi đè theo từng lần chạy.

## 9. Kỹ năng

```bash
gft skill install
```

Cài đặt Agent Skill chính thức kèm theo cho Claude, Cursor và bạn bè.

## 10. Chẩn đoán

```bash
gft doctor
gft doctor --local --json
```

Kiểm tra cấu hình cục bộ, mức sẵn sàng của trình duyệt và các điểm mạng cố định. `--local` chỉ chạy sáu kiểm tra offline (`PLATFORM_SUPPORT`, `OUTPUT_DIRECTORY`, `PROXY_CONFIGURATION`, `BROWSER_SANDBOX`, `TOKEN_PROVIDER`, `RCLONE`), không tạo network client và không đọc credential.

*Không có trên trang này:* `gft serve` — gateway HTTP 206 / WebDAV / S3, gồm `--mount DIR` để đưa nội dung ra như một thư mục cục bộ — xem [Cầu nối rclone](rclone.md) và [Quy trình CLI](cli-workflows.md).

