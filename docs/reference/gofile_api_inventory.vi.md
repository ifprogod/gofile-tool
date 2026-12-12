# Danh mục API Gofile công khai và mức hỗ trợ trong `gofile-tool 0.2.3`

Đối chiếu [tài liệu Gofile API chính thức](https://gofile.io/api) với mã nguồn `0.2.3` (`src/gofile_tool/api/`, `src/gofile_tool/transfers/`). Base URL của API: `https://api.gofile.io`. Các thao tác quản lý và xóa nội dung cần Bearer token của chủ sở hữu (`require_owner()` → `AUTH_REQUIRED` nếu thiếu); `GET /servers` thì không. `GET /contents/{id}` đọc được mã chia sẻ công khai mà không cần owner token.

Quan sát dịch vụ thực tế (Live E2E) được ghi nhận ngày **`2026-12-02`** trên bản `0.2.3 beta thử nghiệm 1`; dịch vụ có thể đã thay đổi. Xem thêm [Đối chiếu Gofile API](../guides/gofile-api-compatibility.vi.md), [CLI reference](cli.md) và [Automation Contract](automation_contract.md).

## 1. Bảng ánh xạ Endpoint Gofile → Lệnh CLI & Phương thức SDK (`0.2.3`)

| Phương thức & Tuyến | Mục đích | Hỗ trợ trong `gofile-tool 0.2.3` |
|---|---|---|
| `GET https://gofile.io/js/wt.obf.js` | Script sinh `X-Website-Token` | `QuickJSTokenProvider` (tải không redirect, trần `8 MiB`, sandbox `64 MiB` RAM, giới hạn `0,5–5 s`) và `BrowserTokenProvider` (Playwright Chromium); `--auth-mode api` bỏ qua |
| `POST https://upload.gofile.io/uploadfile` *(và cụm vùng)* | Upload multipart file (`token`, `folderId`, `file`) | `upload`, `upload --recursive` (`1..256` workers), `stream-upload` (`stdin`), `archive-upload`, `pack-upload`, `sync`, `repo`, `gofile_upload` (MCP); `--upload-region auto\|fastest\|…` |
| `POST /accounts` | Tạo tài khoản guest mới | `guest`; tự tạo trong `upload`, `archive-upload`, `stream-upload`, `pack-upload`, `pack-inspect`, `archive-extract` khi chưa có token (CLI yêu cầu `--export-token` để lưu credential). Không tự phát lại nếu mạng đứt giữa chừng, trừ khi có `--retry-guest` |
| `GET /accounts/getid` | Lấy Account UUID từ Bearer token | Bước 1 của `account` và `quota`; UUID không hợp lệ → `SCHEMA_ERROR` |
| `GET /accounts/{accountId}` | Thông tin tài khoản, `rootFolder`, `statsCurrent`, `ipTraffic` | Bước 2 của `account` (lọc bỏ trường bí mật) và `quota` (dung lượng + lưu lượng trượt 30 ngày, gộp nhiều tài khoản qua `--token-pool`) |
| `POST /accounts/{accountId}/resettoken` | Hủy token hiện tại | **Không triển khai**: không có mã gọi trong `src/gofile_tool`; tránh làm mất vĩnh viễn quyền truy cập tài khoản guest |
| `POST /contents/createFolder` | Tạo thư mục con (`parentFolderId`, `folderName`, `public: false`) | `mkdir`, `upload --recursive`, `sync` (push), `pack-upload` (thư mục `*.gftpack` và `*.gftshard`), `repo backup` (thư mục `objects` và `snapshots`), `serve` (gateway WebDAV/S3) |
| `GET /contents/{contentId}` | Đọc metadata & phân trang (`page`, `pageSize` `1..1000`, `sortField`, `sortDirection`, `contentFilter`, `maxDepth` `1..1024`, `password` = SHA-256 hex) | `info`, `tree`, `links`, `download`, `stream-download`, `archive-download`, `archive-extract`, `pack-download`, `pack-inspect`, `sync`, `dedup`, `clone`, `lifecycle`, `watch`, `job-reconcile`, `gofile_info` / `gofile_tree` / `gofile_dedup` (MCP) |
| URL tải do API trả về (`*.gofile.io`, HTTPS, không credential, cổng 443) | Tải luồng dữ liệu file (`Range: bytes=…`) | `download` (`1..1024` workers, `--segments 1..128` qua `os.pwrite`), `stream-download` (`stdout`), `archive-download`, `archive-extract`, `pack-download`, `sync --pull`, `queue`, `check`, `serve`. URL không thỏa điều kiện → `SCHEMA_ERROR` |
| `PUT /contents/{contentId}/update` | Cập nhật thuộc tính (`attribute`, `attributeValue`, `recursive`); thuộc tính hợp lệ: `name`, `public`, `password`, `expiry`, `tags`, `description`, `modTime` | `rename` (luôn là `name`), `set` (`expiry` bắt buộc `--yes`), `public` (chỉ đặt `public` cho chính nội dung, `recursive: true`; thư mục cha chỉ được publish kèm bởi `upload --public` và `stream-upload --public`, còn `pack-upload --public` chỉ publish thư mục pack) |
| `DELETE /contents` | Xóa danh sách ID nội dung (`{"contentsId": "id1,id2,…"}`) | `delete` (`--yes`), `sync` (xóa bản sao từ xa đã bị thay thế; `--mirror --yes` xóa mục thừa), `dedup --apply --yes` (chia lô `500` ID/lần), `repo --prune --yes` (lô `500` ID), `serve` (gateway ghi đè/xóa). Mọi ID phải được xác nhận `status: ok`, nếu không → `PARTIAL_FAILURE` |
| `POST /contents/copy` | Sao chép nội dung phía máy chủ (`contentsId`, `folderId`, `password` tùy chọn) | `copy` (theo UUID) và `clone` (đọc `GET /contents/{code}` để phân giải share code sang UUID rồi sao chép phía máy chủ, không tốn băng thông cục bộ) |
| `PUT /contents/move` | Di chuyển nội dung sang thư mục khác (`contentsId`, `folderId`) | `move`. Live E2E `2026-12-02`: là tính năng Premium; tài khoản guest nhận HTTP `401` kèm `error-notPremium` → `ACCESS_DENIED` |
| `POST /contents/import` | Import nội dung vào thư mục gốc tài khoản (`contentsId`, `password` tùy chọn) | `import` (hỗ trợ `--password-env`; mật khẩu được băm SHA-256 trước khi gửi) |
| `GET /contents/search` | Tìm kiếm trong thư mục sở hữu (`contentId`, `searchedString`, `createTimeFrom`, `createTimeTo`, `password` tùy chọn) | `search` (`--query`, `--created-after`, `--created-before`, `--password-env`); bộ lọc thời gian chỉ hợp lệ với `search` và phải là số nguyên không âm |
| `POST / PUT / DELETE /contents/{id}/directlinks[/{linkId}]` | Quản lý direct link (Premium) | `direct-link`, `update-link`, `delete-link` (`--yes`); giá trị là JSON object truyền thẳng làm payload. Kết quả luôn được lọc bỏ các trường `token`, `_token`, `password`, `authorization`, `auth`, `cookie`, `secret` |
| `GET /servers` | Danh sách máy chủ | `servers` (lệnh duy nhất không cần owner token) |
| `POST /contents/restore` · `DELETE /contents/recycle` | Khôi phục / dọn thùng rác | **Thực nghiệm**: Live E2E `2026-12-02` ghi nhận HTTP `404` / `400`; `empty-recycle` cần `--yes`; cả hai thêm cảnh báo vào `warnings` khi hoàn tất |

Với mọi thao tác không phải GET, nếu bất kỳ mục nào trong `data` có `status` bắt đầu bằng `error-`, lệnh trả `PARTIAL_FAILURE` (“Management operation contains a failed item”) thay vì báo thành công một phần.

## 2. Cụm máy chủ Upload theo vùng (`--upload-region`)

Danh sách cố định HTTPS: `auto` (`https://upload.gofile.io/uploadfile`), **`fastest`** (đo độ trễ song song tới các vùng rồi chọn máy chủ nhanh nhất, kết quả được nhớ trong phiên), `eu-par`, `na-phx`, `na-nyc`, `ap-sgp`, `ap-hkg`, `ap-tyo`, `ap-syd`, `sa-sao` (mỗi vùng là `https://upload-<vùng>.gofile.io/uploadfile`).

`--upload-region` chỉ hợp lệ với `upload`, `pack-upload`, `archive-upload`, `stream-upload` và `repo`; dùng với lệnh khác → `INVALID_INPUT`.

## 3. Các lệnh xử lý cục bộ không phát sinh endpoint mới

`doctor --local`, `upload --dry-run`, `job-status`, `clean-locks`, `encrypt`, `decrypt`, `keygen`, `sign`, `verify-sig`, `envelope-encrypt`, `envelope-decrypt`, `schema`, `completion`, `profile`, `skill`, `commands`, `examples` xử lý hoàn toàn cục bộ trên máy trạm. `queue add|list|status|cancel`, `plugin-list`, `controlplane-user-add` và `audit-verify` cũng không gọi Gofile. `doctor --network-only` chỉ dò các endpoint HTTPS cố định mà không tạo tài khoản.
