# Xử lý sự cố, chẩn đoán và phục hồi an toàn (`0.2.3`)

Khi gặp lỗi, luôn bắt đầu từ `error.code`, `exit code`, phiên bản (`gft --version`) và kết quả chẩn đoán offline. Không bao giờ gửi file token, mật khẩu thư mục, khóa mã hóa `GFT_KEY`, URL trực tiếp hay nhật ký chưa lọc vào issue/chat.

## 1. Chẩn đoán Offline và QuickJS trước tiên

```bash
gft --version
gft doctor --local --json
gft doctor --local --diagnostic-file diagnostic-new.json --json
gft doctor --auth-mode quickjs --json
gft doctor --network-only --json --timeout 10
```

## 2. `WEBSITE_TOKEN_UNAVAILABLE` (Thiếu trình duyệt hoặc sandbox container)

Trong `0.2.3 beta thử nghiệm 1`, bạn **không còn bắt buộc** phải cài trình duyệt Chromium 300 MB hay cấu hình seccomp phức tạp trong Docker nữa:
- **Cách khắc phục nhanh nhất (khuyến nghị)**: cài `python -m pip install 'gofile-tool[quickjs]'` và truyền `--auth-mode quickjs` (hoặc `--auth-mode auto`). QuickJS chạy trong bộ nhớ quy trình với giới hạn `64 MiB` RAM, mất ~80 ms và hoạt động ngay trên container rootless/read-only.
- Nếu bắt buộc dùng `--auth-mode browser`: cài `gofile-tool[browser]`, chạy `python -m playwright install chromium` (và `install-deps chromium` trên Linux), đồng thời xem `docker/README.md` về hồ sơ seccomp.

## 3. `AUTH_REQUIRED`, `ACCESS_DENIED`, `PREMIUM_REQUIRED`

- CLI không nhận token thô trên `argv`: dùng `--token-file FILE` (`chmod 600` trên POSIX), `--token-pool FILE` (`0600`), `GOFILE_TOKEN` hoặc `--token-stdin`.
- Lưu ý: không kết hợp `--token-stdin` với các lệnh đọc dữ liệu nhị phân/danh sách từ `stdin` (`stream-upload`, `batch -`) — hãy dùng `--token-file` hoặc `GOFILE_TOKEN`.
- HTTP `401`/`403` kèm `error-notPremium` được phân loại là `ACCESS_DENIED` vì Gofile có thể trả mã này cho cả mã nội dung không tồn tại hoặc không đủ quyền.
- Kho mã hoá (`gft repo`): `snapshots` và `check` trả `AUTH_REQUIRED` nếu thiếu `--key-env` — metadata snapshot cũng được mã hoá, nên hãy truyền cùng biến khoá đã dùng cho `backup`/`restore`.

## 4. `RATE_LIMIT` (HTTP `429`), `NETWORK_ERROR`, `DEADLINE`

- Khi gặp HTTP `429`: giảm số lượng `--workers` / `--segments`, tôn trọng `Retry-After`, hoặc cấu hình `--token-pool ./pool.tokens` chứa các tài khoản hợp lệ của bạn để client tự động xoay vòng an toàn luồng.
- Khi upload chậm do khoảng cách địa lý: dùng `--upload-region fastest` để client đo độ trễ song song và chọn cụm máy chủ gần nhất.
- Khi chạm `DEADLINE` trong thao tác ghi: kiểm tra trạng thái từ xa hoặc chạy `gft job-reconcile` trước khi chạy lại.

## 5. Phục hồi Job Upload (`inflight`), Khóa `BUSY` và Dọn khóa (`clean-locks`)

```bash
# Xem trạng thái journal (tự nhận diện cả state.part.json và state.sqlite3):
gft job-status --job-dir ./upload.job --json

# Đối soát an toàn các file đang ở trạng thái inflight sau khi mất mạng/crash:
gft job-reconcile --job-dir ./upload.job --apply --auth-mode quickjs --token-file ./owner.token --json

# Tiếp tục upload sau khi đã đối soát:
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --resume --auth-mode quickjs --token-file ./owner.token --json

# Dọn sạch các file khóa không còn tiến trình giữ (idle locks):
gft clean-locks ./downloads --json
```

Tuyệt đối **không xóa tay** `state.part.json` / `state.sqlite3` để ép upload lại từ đầu — việc đó sẽ nhân bản toàn bộ file đã đẩy thành công lên thư mục đích. Nếu lỡ phát sinh file trùng trên Gofile, hãy kiểm tra bằng `gft dedup FOLDER_ID --recursive --json` rồi dọn sạch bằng `gft dedup FOLDER_ID --recursive --apply --yes --json`.

## 6. Lỗi Giải mã (`INTEGRITY_ERROR`) hoặc Giải nén Archive (`UNSAFE_PATH`)

- Với `decrypt` / `archive-download --key-env`: sai mật khẩu hoặc dữ liệu bị sửa đổi trên đường truyền sẽ báo `INTEGRITY_ERROR` ngay ở frame `1 MiB` đầu tiên bị sai tag GCM mà không xuất dữ liệu hỏng.
- Với `archive-download`: `SafeTarExtractor` chủ động từ chối bằng `UNSAFE_PATH` nếu file `.tar.gz` chứa `..`, đường dẫn tuyệt đối, symlink, hardlink hoặc device node.

## 7. Sự cố MCP (`gft-mcp`) và Agent Skill (`gft skill`)

- Dùng đúng binary `gft-mcp` trong virtualenv có Python `>=3.10` và extra `[mcp]`.
- Để kiểm tra tính toàn vẹn của gói Agent Skill tích hợp sẵn, chạy `gft skill check --json`; nếu cập nhật lên phiên bản mới, chạy `gft skill install -o ~/.claude/skills --force --json`.
