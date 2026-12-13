# Đối chiếu Gofile API, quan sát Live E2E và tương thích (`0.2.3`)

Tham chiếu [tài liệu Gofile API chính thức](https://gofile.io/api). Tài liệu này tách rõ hai loại thông tin:

- **Hành vi theo mã nguồn `0.2.3`** — đối chiếu trực tiếp với `src/gofile_tool/` (đường dẫn endpoint, ánh xạ lỗi, cờ CLI, giới hạn).
- **Quan sát dịch vụ thực tế (Live E2E)** — ghi nhận ngày **`2026-12-02`** trên bản `0.2.3 beta thử nghiệm 1`. Dịch vụ Gofile có thể đã thay đổi; hãy kiểm tra lại trước khi dựa vào.

Danh mục endpoint chi tiết: [gofile_api_inventory.vi.md](../reference/gofile_api_inventory.vi.md). Trạng thái kiểm chứng: [verification.md](../development/verification.md).

## 1. Bảng đối chiếu Gofile API và hành vi `gofile-tool 0.2.3`

| Hạng mục | Hành vi dịch vụ Gofile.io & triển khai trong `gofile-tool 0.2.3` |
|---|---|
| **Bearer Token & Token Pool** | Bearer token đại diện quyền tài khoản và được gửi qua header `Authorization`. `TokenPool` (`--token-pool FILE`, tối đa `10.000` token / `1 MiB`, file `0600`) tự xoay vòng sang token dự phòng khi nhận HTTP `429` và cộng gộp thống kê qua `gft quota --token-pool`. |
| **Website Token (`X-Website-Token`)** | Trang web Gofile tính `X-Website-Token` bằng script `https://gofile.io/js/wt.obf.js`. `QuickJSTokenProvider` (`--auth-mode quickjs` / `auto`) tải script đó (không theo redirect, trần `8 MiB`, có `User-Agent` và `Accept-Language`) rồi thực thi trong sandbox QuickJS nhúng: `64 MiB` RAM, giới hạn thời gian `0,5–5 s`, không có binding OS/filesystem/network. `BrowserTokenProvider` (Playwright Chromium) chạy cùng script trong trang `about:blank`; `--auth-mode api` bỏ qua hoàn toàn. |
| **Upload & Upload Regions** | `POST https://upload.gofile.io/uploadfile` hoặc cụm vùng `upload-{eu-par,na-phx,na-nyc,ap-tyo,ap-syd,ap-sgp,ap-hkg,sa-sao}.gofile.io`. Buffer đọc luồng `1 MiB`, tái sử dụng kết nối TCP/TLS (`HTTPAdapter(64, 1024)`), `--upload-region fastest` đo độ trễ song song rồi chọn máy chủ nhanh nhất, `stream-upload` đọc trực tiếp từ `stdin`. |
| **Đọc Metadata, Phân trang & HTTP Range** | `GET /contents/{id}` hỗ trợ `page`, `pageSize` (`1..1000`), `sortField`, `sortDirection`, `contentFilter`, `maxDepth` (`1..1024`). Máy chủ lưu trữ Gofile hỗ trợ `Accept-Ranges: bytes` (`206 Partial Content`): `--segments 1..128` kết hợp `os.pwrite` không khóa luồng cho file `>= 2 MiB`. |
| **Quota & `ipTraffic`** | `GET /accounts/getid` + `GET /accounts/{id}` trả `statsCurrent` và cây `ipTraffic` theo năm/tháng/ngày. `gft quota` tính tổng lưu lượng trượt 30 ngày cho một hoặc nhiều tài khoản, kèm `free_tier_reference_cap_bytes` (`100.000.000.000` byte, là mốc tham chiếu quan sát được, không phải cam kết của dịch vụ). |
| **Quản lý thư mục, Copy, Clone, Dedup** | `POST /contents/createFolder` (`mkdir`), `PUT /contents/{target}/update` (`rename`, `set`), `POST /contents/copy` (`copy`; `clone` tự phân giải mã chia sẻ công khai sang UUID rồi sao chép phía máy chủ), `PUT /contents/move`, `DELETE /contents` (xóa theo lô cho `delete`, `sync --mirror --yes`, `dedup --apply --yes`). Live E2E `2026-12-02`: thành công. |
| **Endpoint thực nghiệm (`restore`, `empty-recycle`)** | Live E2E `2026-12-02`: `POST /contents/restore` trả HTTP `404`, `DELETE /contents/recycle` trả HTTP `400` trên tài khoản thường. Client giữ hai lệnh để tương thích ngược và thêm cảnh báo `Upstream Gofile recycle/restore endpoint is experimental and may be unavailable` vào `warnings` khi lệnh hoàn tất; lệnh thất bại chỉ trả phong bì lỗi. |
| **Allowlist `api_status` an toàn** | Chỉ phản chiếu 10 mã trạng thái đã biết (`ok`, `error-rateLimit`, `error-notPremium`, `error-token`, `error-wrongToken`, `error-accountId`, `error-notFound`, `error-notOwner`, `error-owner`, `error-limits`); mọi chuỗi lạ do proxy/gateway chèn được che thành `null`. Thân phản hồi không bao giờ được lặp lại trong thông điệp lỗi. |

## 2. Ánh xạ phản hồi dịch vụ → mã lỗi

Thứ tự kiểm tra trong `decode_response` (dòng đầu tiên khớp sẽ quyết định):

| Điều kiện | `error.code` | `retryable` |
|---|---|---|
| HTTP `2xx` và `status == "ok"` | *(thành công)* | — |
| `error-owner`, `error-notOwner`, `error-limits` | `ACCESS_DENIED` | không |
| HTTP `429` hoặc `error-rateLimit` | `RATE_LIMIT` | **có** |
| HTTP `>= 500` | `NETWORK_ERROR` | **có** |
| `error-notPremium` kèm HTTP `401`/`403` | `ACCESS_DENIED` | không |
| `error-notPremium` (mã khác) | `PREMIUM_REQUIRED` | không |
| HTTP `401`/`403`, hoặc `error-token`, `error-wrongToken`, `error-accountId` | `ACCESS_DENIED` | không |
| HTTP `404` hoặc `error-notFound` | `NOT_FOUND` | không |
| Thân không phải JSON | `SCHEMA_ERROR` | không |
| Mọi trường hợp còn lại | `API_ERROR` | không |

Lưu ý: `error-notPremium` kèm `401`/`403` được coi là từ chối truy cập chung chung — nó **không** xác nhận mã nội dung có tồn tại và không xác định nguyên nhân chính xác.

## 3. Tương thích Dependency & Python Matrix

- **Python**: `>=3.9` cho CLI/SDK cốt lõi, `[quickjs]`, `[crypto]`, `[browser]`, `[http2]`, `[zstd]`, `[keyring]`; `>=3.10` cho `[mcp]`. Mã nguồn được kiểm tra kiểu với `mypy --strict` ở cấu hình `target-version = py39`.
- **Kiểm tra kiểu tĩnh & bảo mật**: `mypy --strict` sạch trên toàn bộ `243` module runtime; `ruff` sạch; `bandit` 0 cảnh báo. Xem [testing](../development/testing.md).
- **Phụ thuộc runtime**: `requests>=2.31,<3`, `PySocks>=1.7.1,<2`, `requests-toolbelt>=1.0,<2`, `rich>=13.7,<16`, `defusedxml>=0.7,<1`. Danh sách extras đầy đủ: [installation](installation.vi.md).

## 4. Những gì cố ý không triển khai

- `POST /accounts/{accountId}/resettoken` (hủy token hiện tại): không có mã gọi trong `src/gofile_tool`; tránh làm mất vĩnh viễn quyền truy cập tài khoản guest.
- Tự động phát lại mutation sau khi đã gửi byte: không. Chỉ GET, upload bị từ chối bằng `429`/`5xx` hoặc chưa gửi, và `guest --retry-guest` mới được thử lại.
- Quản lý Tor: `stop-tor` chỉ là thông báo tương thích; công cụ không bao giờ khởi động hay dừng dịch vụ Tor.
