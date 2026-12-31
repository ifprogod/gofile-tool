# Bắt đầu trong 5 phút: upload và tải file đầu tiên (`0.2.8`)

Cài CLI, gửi một file lên Gofile, tải về — toàn bộ hành trình gói trong năm
phút. Mức nặng hơn (journal quy mô lớn, sync, MCP, SDK) nằm ở
[Tiếp theo](#4-tiếp-theo).

## 1. Cài đặt

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version
```

Chuộng môi trường cách ly hoặc trình quản lý gói hệ thống:

```bash
pipx install 'gofile-tool[quickjs,crypto,mcp]'
brew tap ifprogod/gofile-tool && brew install gofile-tool
```

Docker, Termux, extras và cách gỡ: [Cài đặt](installation.md).

## 2. Upload một file

```bash
gft upload ./report.pdf --public --json
```

JSON trên stdout chứa content id trong `data.id` — chuỗi đó là vé tải xuống
của bạn. `--public` cho phép bất kỳ ai có link đều đọc được file; bỏ cờ này
để giữ file trong thư mục của bạn.

## 3. Tải về

```bash
gft download CONTENT_ID -o ./downloads --json
```

Thay `CONTENT_ID` bằng `data.id` ở bước 2. CLI kiểm tra kích thước và hash
trước khi báo thành công; lỗi dùng exit code đã document trong
[tham chiếu CLI](../reference/cli.md).

## 4. Tiếp theo

- **Upload lớn, hay gián đoạn** — journal, resume, hàng đợi: [Quy trình CLI](cli-workflows.md)
- **Auth, token, pool đa tài khoản** — [Hướng dẫn upload](cli-upload.md)
- **Agent và tự động hóa** — [Máy chủ MCP](mcp.md) · [Hợp đồng tự động hóa](../reference/automation-contract.md)
- **Python** — [SDK v3](python-sdk.md)
- **Nội dung như một thư mục cục bộ** — `gft serve --mount`: [Cầu nối rclone](rclone.md)
- **Sự cố lần chạy đầu, không cần mạng** — `gft doctor --local` (sáu kiểm tra, không đọc credential): [Vận hành và hàng đợi](operations-and-queue.md)
- **Kẹt?** — [Xử lý sự cố](troubleshooting.md) · [FAQ](faq.md)
