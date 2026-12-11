# Danh mục API Gofile công khai và mức hỗ trợ trong `gofile-tool 0.2.3`

Đối chiếu cập nhật ngày **`2026-12-02`** với [tài liệu Gofile API chính thức](https://gofile.io/api) và kiểm thử thực tế (Live E2E) của `gofile-tool 0.2.3 beta thử nghiệm 1`.

## 1. Bảng ánh xạ Endpoint Gofile → Lệnh CLI & Phương thức SDK (`0.2.3`)

| Phương thức & Tuyến | Mục đích | Hỗ trợ trong `gofile-tool 0.2.3` |
|---|---|---|
| `GET https://gofile.io/dist/js/wt.obf.js` | Script sinh `X-Website-Token` | Hỗ trợ qua `QuickJSTokenProvider` (~80 ms, sandbox `64 MiB` RAM, giới hạn script `8 MiB`) và `BrowserTokenProvider` (Playwright Chromium) |
| `POST https://upload.gofile.io/uploadfile` *(và cụm vùng)* | Upload multipart file | `upload`, `upload --recursive` (`1..256` workers), `stream-upload` (`stdin`), `archive-upload`, `pack-upload`, `sync`, `gofile_upload` (MCP); hỗ trợ `--upload-region fastest` |
| `POST /accounts` | Tạo tài khoản guest mới | `guest`, hoặc tự tạo trước upload đơn khi kèm `--export-token`; không bao giờ tự replay nếu mạng đứt giữa chừng |
| `GET /accounts/getid` | Lấy Account UUID từ Bearer token | Bước 1 của `account` và `quota` (có kiểm tra định dạng UUID) |
| `GET /accounts/{accountId}` | Thông tin tài khoản, `rootFolder`, `statsCurrent`, `ipTraffic` | Bước 2 của `account` (lọc bỏ token) và `quota` (tính dung lượng + lưu lượng trượt 30 ngày, hỗ trợ gộp nhiều tài khoản qua `--token-pool`) |
| `POST /accounts/{accountId}/resettoken` | Hủy token hiện tại | Cố ý không triển khai trên CLI để tránh làm mất vĩnh viễn quyền truy cập tài khoản guest |
| `POST /contents/createFolder` | Tạo thư mục con | `mkdir`, `upload --recursive`, `pack-upload`, `sync` |
| `GET /contents/{contentId}` | Đọc metadata & phân trang (`1..1000` mục/trang) | `info` (`--max-depth 1..1024`), `tree`, `links`, `download`, `stream-download`, `archive-download`, `pack-download`, `sync`, `dedup`, `clone`, `job-reconcile`, `gofile_info`/`gofile_tree`/`gofile_dedup` |
| `GET https://store*.gofile.io/download/...` | Tải luồng dữ liệu file (`Range: bytes=...`) | `download` (`1..1024` workers, `--segments 1..128` qua `os.pwrite`), `stream-download` (`stdout`), `archive-download`, `pack-download`, `sync --pull`, `queue`, `check` |
| `PUT /contents/{contentId}/update` | Cập nhật thuộc tính (`name`, `public`, `password`, `expiry`, `tags`, `description`, `modTime`) | `rename`, `set` (`expiry` bắt buộc `--yes`), `public` |
| `DELETE /contents` | Xóa danh sách ID nội dung | `delete` (`--yes`), `sync --mirror --yes`, `dedup --apply --yes` (chia lô an toàn 500 ID/lần) |
| `POST /contents/copy` | Sao chép nội dung phía máy chủ | `copy` (theo UUID) và `clone` (tự động phân giải URL/share code sang UUID rồi sao chép phía server không tốn băng thông local) |
| `PUT /contents/move` | Di chuyển nội dung sang thư mục khác (Premium; guest nhận 401 `error-notPremium`) | `move` |
| `POST /contents/import` | Import nội dung vào thư mục gốc tài khoản | `import` (hỗ trợ `--password-env`) |
| `GET /contents/search` | Tìm kiếm trong thư mục sở hữu | `search` (`--query`, `--created-after`, `--created-before`, `--password-env`) |
| `POST / PUT / DELETE /contents/{id}/directlinks[/{linkId}]` | Quản lý direct link (Premium) | `direct-link`, `update-link`, `delete-link` (`--yes`); tự động lọc bỏ trường `auth` khỏi output |
| `GET /servers` | Danh sách máy chủ | `servers` |
| `POST /contents/restore` · `DELETE /contents/recycle` | Khôi phục / dọn thùng rác | **Thực nghiệm**: Live E2E ghi nhận HTTP 404 / 400; giữ tương thích kèm cảnh báo rõ trong `warnings` |

## 2. Cụm máy chủ Upload theo vùng (`--upload-region`)

Hỗ trợ danh sách cố định HTTPS chính thức: `auto` (`upload.gofile.io`), **`fastest`** (đo độ trễ TCP/TLS song song tới các vùng và chọn máy chủ nhanh nhất), `eu-par`, `na-phx`, `na-nyc`, `ap-sgp`, `ap-hkg`, `ap-tyo`, `ap-syd`, `sa-sao`.

## 3. Các lệnh xử lý cục bộ không phát sinh endpoint mới

`doctor --local`, `upload --dry-run`, `job-status`, `clean-locks`, `encrypt`, `decrypt`, `verify`, `schema`, `completion`, `profile`, `skill`, `commands`, `examples` xử lý hoàn toàn cục bộ trên máy trạm. Xem thêm [CLI reference](cli.md), [Automation Contract](automation_contract.md) và [Đối chiếu Gofile API](../guides/gofile-api-compatibility.vi.md).
