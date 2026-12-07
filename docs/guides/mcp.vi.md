# MCP server (`gft-mcp` `0.3.4`): cài đặt, 8 công cụ phân quyền và vận hành an toàn

## 1. Trạng thái và Kiến trúc

`gft-mcp` triển khai giao thức MCP chuẩn qua `stdio` trên nền **MCP Python SDK `2.3.x`** (`>=2.3,<2.4`), yêu cầu **Python 3.10+**. Trong phiên bản **`0.3.0`**, `gft-mcp` hỗ trợ xác thực siêu nhẹ `--auth-mode quickjs` (~80 ms, không cần cài trình duyệt Chromium), đọc cả journal JSON lẫn **SQLite WAL** (`state.sqlite3`), mở rộng giới hạn lập kế hoạch lên `10.000.000` file, tải song song `1..1024` workers × `1..128` HTTP `Range` segments, và cung cấp tối đa **8 công cụ** được kiểm soát hoàn toàn bởi startup policy của operator.

Lệnh khởi chạy độc lập: **`gft-mcp`** (không dùng `gft mcp`).

## 2. Cài đặt

```bash
# Khuyến nghị nhẹ, không cần trình duyệt (QuickJS + MCP):
python -m pip install --upgrade 'gofile-tool[mcp,quickjs]'

# Hoặc cài từ source checkout để phát triển:
python -m pip install -e '.[mcp,quickjs,dev]'
```

Nếu muốn dùng `--auth-mode browser`, cài thêm extra `[browser]` và chạy `python -m playwright install chromium`.

## 3. Cấu hình MCP Host (`mcpServers`)

### Chế độ mặc định Local-Only (0 mạng, 0 token)

```json
{
  "mcpServers": {
    "gofile-local": {
      "command": "/ABS/venv/bin/gft-mcp",
      "args": ["--read-root", "/ABS/gofile-mcp/read"]
    }
  }
}
```

### Chế độ đầy đủ 8 công cụ được kiểm soát phạm vi (QuickJS + Scoped Upload)

Cấp `GOFILE_TOKEN` qua secret manager của môi trường host (không bao giờ truyền token vào `args`):

```json
{
  "mcpServers": {
    "gofile": {
      "command": "/ABS/venv/bin/gft-mcp",
      "args": [
        "--read-root", "/ABS/gofile-mcp/read",
        "--download-root", "/ABS/gofile-mcp/downloads",
        "--allow-network",
        "--allow-tree",
        "--allow-account",
        "--allow-upload",
        "--upload-folder-id", "OWNED_FOLDER_UUID",
        "--auth-mode", "quickjs",
        "--download-workers", "8",
        "--download-segments", "4",
        "--download-rate", "20MiB/s"
      ]
    }
  }
}
```

## 4. Danh mục 8 công cụ MCP và điều kiện đăng ký (`0.3.4`)

| Công cụ | Cờ khởi động bắt buộc | Hợp đồng và bảo vệ |
|---|---|---|
| `gofile_plan_upload` | *(Luôn bật)* | Lập kế hoạch upload offline trong `--read-root` (tới `10.000.000` entries, độ sâu `1024`), không đọc nội dung file, không gọi mạng |
| `gofile_job_status` | *(Luôn bật)* | Đọc tóm tắt an toàn của journal JSON (`state.part.json`), SQLite WAL (`state.sqlite3`) hoặc `download_queue` (chấp nhận cả tham số `directory` và alias `job_dir`) |
| `gofile_info` | `--allow-network` + `GOFILE_TOKEN` | Đọc một trang metadata (`page` `1..1.000.000`, `page_size` `1..1000`), tự động lọc bỏ `token`, `password`, `link` nhạy cảm |
| `gofile_tree` | `+ --allow-tree` | Duyệt đệ quy danh sách file (`id`, `path`, `size`, `md5`) có bộ lọc `include`/`exclude` và giới hạn `max_files` |
| `gofile_quota` | `+ --allow-account` | Báo cáo chỉ đọc dung lượng lưu trữ hiện tại và lưu lượng `ipTraffic` trượt 30 ngày |
| `gofile_dedup` | `+ --allow-account` | Kiểm toán chỉ đọc (`apply=False`) các nhóm file trùng `(size, md5)` và dung lượng có thể thu hồi |
| `gofile_download` | `+ --download-root` | Tải file được phép vào thư mục con có sẵn dưới `--download-root`, không bao giờ ghi đè (`COLLISION`), hỗ trợ `1..1024` workers & `1..128` segments |
| `gofile_upload` | `+ --allow-upload --upload-folder-id UUID` | Upload đúng một file thường trong `--read-root` (`<= --max-file-bytes`) vào thư mục cố định `UUID` của operator với `public=False` |

**Không bao giờ có công cụ `delete`, `public`, `rename`, `move` hay gửi HTTP tùy ý qua MCP.** Tên file và metadata từ Gofile luôn được coi là dữ liệu không tin cậy, không phải chỉ dẫn điều khiển mô hình.

### Kho mã hoá và `gofile_repo_snapshots`

Công cụ `gofile_repo_snapshots` (cờ `--allow-repo`, phạm vi `gofile:repo`) liệt kê snapshot của kho FastCDC. Với kho mã hoá, truyền `key_env` là tên một biến môi trường của tiến trình server chứa passphrase (ví dụ `"key_env": "GFT_REPO_KEY"`); khoá không bao giờ đi qua giao thức MCP và tên biến phải đúng cú pháp biến môi trường. Thiếu khoá thì kho mã hoá fail-closed bằng `AUTH_REQUIRED`.

## 5. Các tham số giới hạn dành cho Operator trên `gft-mcp`

- `--max-plan-files` (`1..10000000`, mặc định `1000`): trần tham số `max_files` mỗi lần gọi công cụ.
- `--max-file-bytes` (mặc định `64MiB`; truyền `0` để bỏ giới hạn kích thước mỗi file).
- `--download-workers` (`1..1024`, mặc định `2`) và `--download-segments` (`1..128`, mặc định `1`).
- `--download-rate` (mặc định `2MiB/s`; truyền `0` để không giới hạn băng thông).
- `--request-timeout` (mặc định `10s`), `--operation-deadline` (mặc định `60s`), `--retries` (`0..100`, mặc định `0`).
- `--max-concurrent` (mặc định `1`; cuộc gọi vượt ngưỡng nhận lỗi `BUSY` rõ ràng) và `--max-result-bytes` (mặc định `128KiB`).
- `--host` (mặc định `127.0.0.1`), `--port` (`1..65535`, mặc định `8000`), `--path` (mặc định `/mcp`): chính sách bind của `--transport streamable-http`, được truyền tường minh thay vì dựa vào mặc định của SDK. Ba cờ này bị từ chối với `stdio`; bind ra ngoài loopback sẽ in cảnh báo.
- `--host` (mặc định `127.0.0.1`), `--port` (`1..65535`, mặc định `8000`), `--path` (mặc định `/mcp`): chính sách bind của `--transport streamable-http`, được truyền tường minh thay vì dựa vào mặc định của SDK. Ba cờ này bị từ chối với `stdio`; `--host` phải là địa chỉ IP hoặc hostname (dạng `host:port` bị từ chối, rc 2); tên không phân giải được hoặc cổng đang bị chiếm được báo `Invalid MCP policy` (rc 2) trước khi khởi động; bind ra ngoài loopback sẽ in cảnh báo. Mọi bind loopback bật chống DNS rebinding: `Host` lạ trả `421`, `Origin` lạ trả `403`.

## 6. Kiểm thử MCP

```bash
python -m pytest tests/integration/test_mcp.py tests/regression/test_architecture_upgrades.py -q
```
