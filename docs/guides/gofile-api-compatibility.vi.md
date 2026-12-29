# Đối chiếu Gofile API và tương thích (`0.2.6`, từ snapshot audit `0.2.4` ngày 2026-12-04)

Tham chiếu [tài liệu Gofile API chính thức](https://gofile.io/api) và mã trong `src/gofile_tool/`. Các thay đổi đang audit đã phát hành trong `0.2.5`; chính audit này dựa trên nền source `0.2.4`.

> **Caveat thời gian và bằng chứng:** `gofile.io/api` trả nội dung mô tả email registration, `deleteAfterExpiry`, `maxdepth` và response delete, nhưng web-search index hiển thị page age `2026-12-14`, sau ngày audit `2026-12-04`. Không thể coi snapshot đó là bằng chứng API đã có cùng semantics vào ngày audit. Lượt audit đó không gọi API live hoặc dùng tài khoản xác thực. Repo có ghi một lượt Live E2E `2026-12-02`, nhưng lượt này không tái chạy và không kiểm tra log/artifact gốc.
>
> **Rà soát tài liệu (`2026-12-19`):** chỉ cập nhật cách diễn đạt về mốc thời gian/phạm vi; không gọi API live hay dùng tài khoản xác thực. Mốc audit `2026-12-04` được giữ nguyên và hành vi upstream hiện tại vẫn chưa được xác minh ở đây.

Danh mục endpoint và ma trận CLI/SDK/MCP/web: [gofile-api-inventory.vi.md](../reference/gofile-api-inventory.vi.md); [báo cáo audit](../reference/gofile-api-audit.vi.md) tách findings và evidence classes. Trạng thái kiểm chứng: [verification.md](../development/verification.md).

## 1. Bảng đối chiếu Gofile API và hành vi `gofile-tool 0.2.4`

| Hạng mục | Hành vi dịch vụ Gofile.io & triển khai trong `gofile-tool 0.2.4` |
|---|---|
| **Bearer Token & Token Pool** | Bearer token đại diện quyền tài khoản và được gửi qua header `Authorization`. `TokenPool` (`--token-pool FILE`, tối đa `10.000` token / `1 MiB`, file `0600`) tự xoay vòng sang token dự phòng khi nhận HTTP `429` và cộng gộp thống kê qua `gft quota --token-pool`. |
| **Website Token (`X-Website-Token`)** | Trang web Gofile tính `X-Website-Token` bằng script `https://gofile.io/js/wt.obf.js`. `QuickJSTokenProvider` (`--auth-mode quickjs` / `auto`) tải script đó (không theo redirect, trần `8 MiB`, có `User-Agent` và `Accept-Language`) rồi thực thi trong sandbox QuickJS nhúng: `64 MiB` RAM, giới hạn thời gian `0,5–5 s`, không có binding OS/filesystem/network. `BrowserTokenProvider` (Playwright Chromium) chạy cùng script trong trang `about:blank`; `--auth-mode api` bỏ qua hoàn toàn. |
| **Upload & Upload Regions** | `POST https://upload.gofile.io/uploadfile` hoặc cụm vùng `upload-{eu-par,na-phx,na-nyc,ap-tyo,ap-syd,ap-sgp,ap-hkg,sa-sao}.gofile.io`. Buffer đọc luồng `1 MiB`, tái sử dụng kết nối TCP/TLS (`HTTPAdapter(64, 1024)`), `--upload-region fastest` đo độ trễ song song rồi chọn máy chủ nhanh nhất, `stream-upload` đọc trực tiếp từ `stdin`. |
| **Đọc Metadata, Phân trang & HTTP Range** | API reference snapshot được lấy trong audit liệt kê `page`, `pageSize`, `sortField`, `sortDirection`, `contentFilter`, `maxdepth` (`1..16`) và đánh dấu direct API listing là Premium; snapshot có lệch ngày như cảnh báo ở đầu trang. `ContentMixin.info` dùng `website=True` cùng Bearer auth, gửi `maxdepth` lowercase; client mặc định `sortField=name`, `sortDirection=1`, khác snapshot default `createTime`, `-1`. `MAX_DEPTH=1024` của `walk` là trần traversal cục bộ riêng. Download code hỗ trợ HTTP Range/segmented transfer trong loopback tests, không phải xác nhận CDN Gofile live. |
| **Quota & `ipTraffic`** | `GET /accounts/getid` + `GET /accounts/{id}` trả `statsCurrent` và cây `ipTraffic` theo năm/tháng/ngày. `gft quota` tính tổng lưu lượng trượt 30 ngày cho một hoặc nhiều tài khoản, kèm `free_tier_reference_cap_bytes` (`100.000.000.000` byte, là mốc tham chiếu quan sát được, không phải cam kết của dịch vụ). `AsyncGofile.account()` nay trả đầy đủ metadata như SDK đồng bộ. |
| **Danh sách servers** | Worktree gọi `GET /servers` không owner-auth qua CLI và sync/async SDK. Endpoint này không xuất hiện trong API reference snapshot đã lấy; coi là code path không tài liệu hóa/chưa live-verified. |
| **Quản lý thư mục, Copy, Clone, Dedup** | Mã nguồn ánh xạ `createFolder`, `update`, `copy`, `move`, `import`, `search`, `delete`; API reference snapshot đánh dấu `copy`/`move`/`import`/`search` là Premium, nhưng chưa xác minh bằng tài khoản/tác vụ live trong audit. `clone` resolve share code rồi gọi copy phía server. Snapshot mô tả `deleteAfterExpiry` chỉ cho `expiry`, dành cho Premium folder owner; guest/standard content bị xóa khi expiry bất kể cờ. Snapshot không liệt kê `recursive` trong payload update và chỉ mô tả `public` cho folder; code hiện vẫn gửi `recursive` và một số workflow có thể gửi update với file ID. Cần xác minh trước khi đổi contract. Repo có ghi smoke test `2026-12-02`, chưa tái chạy. |
| **Tạo tài khoản qua email** | API reference snapshot nói `POST /accounts` không cần token: body rỗng tạo guest, body có `email` tạo tài khoản chuẩn và gửi sign-in link mang token. `gft register --email`, `Gofile.create_account()` và `AsyncGofile.create_account()` tạo payload email; mutation không tự replay. Chưa kiểm tra gửi email/response bằng live request, và snapshot có lệch ngày. |
| **Xóa nội dung** | API reference snapshot minh họa `{status: "ok", data: {}}`; sync/async client đã được sửa để chấp nhận mapping rỗng hoặc yêu cầu đủ `status: "ok"` nếu có per-ID outcomes. Wire tests xác nhận logic client cục bộ; response từ dịch vụ chưa được gọi live. |
| **Endpoint thực nghiệm (`restore`, `empty-recycle`)** | API reference snapshot không liệt kê recycle/restore endpoints. Repo ghi nhận HTTP `404`/`400` trong lượt E2E `2026-12-02`; chưa tái chạy trong audit. Client giữ tương thích ngược và thêm cảnh báo `Upstream Gofile recycle/restore endpoint is experimental and may be unavailable` khi lệnh hoàn tất; lỗi trả phong bì lỗi. |
| **Allowlist `api_status` an toàn** | Chỉ phản chiếu 15 nhãn cố định (`ok`, các status API đã biết gồm `error-rateLimit`, `error-notPremium`, `error-token`, `error-wrongToken`, `error-accountId`, `error-notFound`, `error-notOwner`, `error-owner`, `error-limits`, `error-field`, `error-contentsId`, `error-tags`, `error-rootFolder`, `error-protectedFolder`); chuỗi lạ do proxy/gateway chèn được che thành `null`. Code ánh xạ các lỗi field sang `INVALID_INPUT`, root/protected folder sang `ACCESS_DENIED`. Thân phản hồi không bao giờ được lặp lại trong thông điệp lỗi. |

## 2. Ánh xạ phản hồi dịch vụ → mã lỗi

Thứ tự kiểm tra trong `decode_response` (dòng đầu tiên khớp sẽ quyết định):

| Điều kiện | `error.code` | `retryable` |
|---|---|---|
| HTTP `2xx` và `status == "ok"` | *(thành công)* | — |
| `error-owner`, `error-notOwner`, `error-limits`, `error-rootFolder`, `error-protectedFolder` | `ACCESS_DENIED` | không |
| `error-field`, `error-contentsId`, `error-tags` | `INVALID_INPUT` | không |
| HTTP `429` hoặc `error-rateLimit` | `RATE_LIMIT` | **có** |
| HTTP `>= 500` | `NETWORK_ERROR` | **có** |
| `error-notPremium` kèm HTTP `401`/`403` | `ACCESS_DENIED` | không |
| `error-notPremium` (mã khác) | `PREMIUM_REQUIRED` | không |
| HTTP `401`/`403`, hoặc `error-token`, `error-wrongToken`, `error-accountId` | `ACCESS_DENIED` | không |
| HTTP `404` hoặc `error-notFound` | `NOT_FOUND` | không |
| Thân không phải JSON | `SCHEMA_ERROR` | không |
| Mọi trường hợp còn lại | `API_ERROR` | không |

Lưu ý: `error-notPremium` kèm `401`/`403` được coi là từ chối truy cập chung chung, nó **không** xác nhận mã nội dung có tồn tại và không xác định nguyên nhân chính xác.

## 3. Tương thích Dependency & Python Matrix

- **Python**: `>=3.11` cho toàn bộ dự án và mọi extra. Mã nguồn được kiểm tra với `mypy --strict`; Ruff giữ target cú pháp thận trọng `py39` để tránh churn chỉ vì cú pháp.
- **Kiểm tra kiểu tĩnh & bảo mật**: `mypy --strict` sạch trên toàn bộ `279` module runtime; `ruff` sạch; `bandit` 0 cảnh báo. Xem [testing](../development/testing.md).
- **Phụ thuộc runtime**: `requests>=2.31,<3`, `PySocks>=1.7.1,<2`, `requests-toolbelt>=1.0,<2`, `rich>=13.7,<16`, `defusedxml>=0.7,<1`. Danh sách extras đầy đủ: [installation](installation.md).

## 4. Những gì cố ý không triển khai

- `POST /accounts/{accountId}/resettoken` (hủy token hiện tại): chỉ đi tới được qua `gft reset-token` và lệnh này đòi `--yes`; không lệnh nào tự gọi ngầm vì token cũ mất hiệu lực ngay và không có token thay thế.
- Tự động phát lại mutation sau khi đã gửi byte: mặc định không. GET và upload trong các điều kiện retry an toàn có chính sách riêng; guest `POST /accounts` chỉ replay nếu bật `--retry-guest`. Email registration `POST /accounts` không bao giờ auto-replay, kể cả khi bật cờ đó, vì link có thể đã được gửi dù response mất.
- Quản lý Tor: `stop-tor` chỉ là thông báo tương thích; công cụ không bao giờ khởi động hay dừng dịch vụ Tor.
