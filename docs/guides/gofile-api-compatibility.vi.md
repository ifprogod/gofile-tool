# Đối chiếu Gofile API, thực chứng Live E2E và tương thích (`0.2.3`)

Tham chiếu [tài liệu Gofile API chính thức](https://gofile.io/api) và kết quả kiểm chứng E2E trực tiếp trên hệ thống Gofile.io thực tế cho phiên bản **`0.2.3 beta thử nghiệm 1`** (ngày **`2026-12-02`**).

## 1. Bảng đối chiếu Gofile API và hành vi `gofile-tool 0.2.3`

| Hạng mục | Hành vi dịch vụ Gofile.io & Triển khai trong `gofile-tool 0.2.3` |
|---|---|
| **Bearer Token & Token Pool** | Bearer token đại diện quyền tài khoản. `0.2.3 beta thử nghiệm 1` bổ sung `TokenPool` (`--token-pool FILE`) tự động xoay vòng sang token dự phòng khi nhận HTTP `429` (`error-rateLimit`) và cộng gộp thống kê qua `gft quota --token-pool`. |
| **Website Token (`X-Website-Token`)** | Trang web Gofile tính `X-Website-Token` qua `https://gofile.io/dist/js/wt.obf.js` (`generateWT`). `0.2.3 beta thử nghiệm 1` bổ sung `QuickJSTokenProvider` (`--auth-mode quickjs` / `auto`) thực thi `wt.obf.js` trong sandbox nhúng `64 MiB` RAM (~80 ms trên máy cục bộ, ~450 ms tính cả mạng thực tế), bên cạnh `BrowserTokenProvider` (Playwright Chromium) và `api`. |
| **Upload & Upload Regions** | Sử dụng `POST https://upload.gofile.io/uploadfile` hoặc các cụm vùng (`upload-eu-par`, `upload-na-phx`, `upload-ap-sgp`, `upload-ap-hkg`, `upload-ap-tyo`, `upload-sa-sao`). `0.2.3 beta thử nghiệm 1` nâng buffer đọc luồng lên `1 MiB`, tái sử dụng kết nối TCP/TLS (`HTTPAdapter(64, 1024)`), hỗ trợ `--upload-region fastest` tự chọn máy chủ độ trễ thấp nhất, và hỗ trợ `stream-upload` trực tiếp từ `stdin`. |
| **Đọc Metadata, Phân trang & HTTP Range** | `GET /contents/{id}` hỗ trợ `page`, `pageSize` (`1..1000`), `sortField`, `sortDirection`, `contentFilter`, `maxDepth`. Máy chủ lưu trữ Gofile hỗ trợ `Accept-Ranges: bytes` (`206 Partial Content`): `0.2.3 beta thử nghiệm 1` khai thác tối đa qua `--segments 1..128` kết hợp `os.pwrite` không khóa luồng. |
| **Quota & `ipTraffic`** | `GET /accounts/getid` + `GET /accounts/{id}` trả `statsCurrent` và cây `ipTraffic` theo năm/tháng/ngày. Lệnh `gft quota` tính tổng lưu lượng trượt 30 ngày chính xác cho một hoặc nhiều tài khoản. |
| **Quản lý thư mục, Copy, Clone, Dedup** | `POST /contents/createFolder` (`mkdir`), `PUT /contents/{id}/update` (`rename`, `set`), `POST /contents/copy` (`copy` và `clone` tự phân giải mã chia sẻ công khai sang UUID), `PUT /contents/move`, `DELETE /contents` (xóa theo lô cho `delete`, `sync --mirror --yes`, `dedup --apply --yes`). Đã kiểm chứng Live E2E thành công. |
| **Endpoint thực nghiệm (`restore`, `empty-recycle`)** | Thực nghiệm Live E2E ghi nhận `POST /contents/restore` trả HTTP `404` và `DELETE /contents/recycle` trả HTTP `400` trên tài khoản thường; client giữ hai lệnh để tương thích ngược nhưng luôn phát cảnh báo trong mảng `warnings`. |
| **Allowlist `api_status` an toàn** | Chỉ phản chiếu các mã trạng thái chuẩn đã biết (`ok`, `error-rateLimit`, `error-notPremium`, `error-token`, `error-wrongToken`, `error-accountId`, `error-notFound`, `error-notOwner`, `error-owner`, `error-limits`); mọi chuỗi lạ do proxy/gateway chèn được che thành `null` để ngăn rò rỉ dữ liệu nhạy cảm. |

## 2. Tương thích Dependency & Python Matrix

- **Python**: `>=3.9` cho CLI/SDK cốt lõi, `[quickjs]`, `[crypto]`, `[browser]`; `>=3.10` cho `[mcp]`.
- **Kiểm tra kiểu tĩnh & Bảo mật**: `mypy --strict` sạch 100% trên toàn bộ 112 tệp mã nguồn runtime + `tools` + `examples`, `ruff` sạch 100%, `bandit` 0 cảnh báo.
- **Danh mục endpoint chi tiết**: xem [danh mục API công khai Gofile](../reference/gofile_api_inventory.vi.md) và [trạng thái kiểm chứng](../development/verification.md).
