# MCP server (`gft-mcp` `0.2.7`): cài đặt, 12 công cụ, 4 resource + 3 prompt phân quyền và vận hành an toàn

## 1. Trạng thái và kiến trúc

`gft-mcp` triển khai giao thức MCP chuẩn trên nền **MCP Python SDK `2.4.x`** (`mcp>=2.4,<2.5`), yêu cầu **Python 3.11+**. Server được khởi chạy bằng entrypoint độc lập **`gft-mcp`** (không có lệnh con `gft mcp`), hỗ trợ ba transport: `stdio` (mặc định), `streamable-http`, và transport kế thừa `sse` cho các client MCP cũ.

Tối đa **12 công cụ**, **4 resource** và **3 prompt** được đăng ký, tùy thuộc hoàn toàn vào chính sách khởi động của operator:

- Hai công cụ cục bộ luôn bật: `gofile_plan_upload`, `gofile_job_status` (không mạng, không credential).
- Mười công cụ từ xa và cả bốn resource (`gofile_content_preview`, `gft://quota`, `gft://config`, `gft://last-run`) chỉ được đăng ký khi có cờ `--allow-*` tương ứng **và** `GOFILE_TOKEN`.
- Ba prompt (`pre-upload-checklist`, `diagnose-failure`, `safe-delete`) là văn quy trình tĩnh, không truy cập dữ liệu nên luôn được đăng ký.
- Server đọc được cả journal JSON (`state.part.json`) lẫn **SQLite WAL** (`state.sqlite3`), lập kế hoạch tới `10.000.000` entries ở độ sâu `1024`, và tải song song `1..1024` workers × `1..128` HTTP `Range` segments.

Mỗi lần gọi công cụ tạo **một client `Gofile` mới** với `timeout=--request-timeout`, `deadline=--operation-deadline`, `retries=--retries`, `limit_rate=--download-rate`, `auth_mode=--auth-mode` và `cancel_event` riêng, rồi đóng client khi thao tác kết thúc. Thao tác blocking chạy trong worker thread dưới bộ điều khiển đồng thời (`--max-concurrent`); hủy cuộc gọi sẽ đặt `cancel_event` nhưng worker giữ slot cho tới khi thoát thật.

## 2. Cài đặt

```bash
# Khuyến nghị nhẹ, không cần trình duyệt (QuickJS + MCP):
python -m pip install --upgrade 'gofile-tool[mcp,quickjs]'

# Hoặc cài từ source checkout để phát triển:
python -m pip install -e '.[mcp,quickjs,dev]'
```

`gft mcp --list-tools` dựng server từ đúng các cờ đó rồi in JSON `{"tools": [...], "resources": [...], "resource_templates": [...], "prompts": [...]}` và thoát mà không mở transport — cách xem một chính sách thực sự cấp gì trước khi nối client.

`gft mcp --bind-test [--host H] [--port P]` bind địa chỉ đó một lần, in `{"ok": true, "host": …, "port": …}` rồi thoát mà không mở transport; cổng đang bận in `{"ok": false, …, "error": "Address already in use"}` và thoát `2`.

`gft-mcp` và `gft mcp` là cùng một server: lệnh con chuyển tiếp nguyên vẹn mọi tham số, nên `gft mcp --read-root ./data` tương đương `gft-mcp --read-root ./data`, và `gft help mcp` hiển thị bề mặt tùy chọn của server.

Nếu muốn dùng `--auth-mode browser`, cài thêm extra `[browser]` và chạy `python -m playwright install chromium`. Nếu thiếu extra `[mcp]` hoặc Python `<3.11`, launcher in `MCP requires Python >=3.11 and pip install 'gofile-tool[mcp]'.` và thoát với mã `2`.

## 3. Cấu hình MCP host (`mcpServers`)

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

### Chế độ đầy đủ 12 công cụ + resource, có kiểm soát phạm vi (QuickJS + Scoped Upload)

Cấp `GOFILE_TOKEN` (và tùy chọn `GOFILE_PASSWORD`) qua secret manager của môi trường host, không bao giờ truyền token trong `args`:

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
        "--allow-pack",
        "--allow-repo",
        "--allow-resources",
        "--allow-upload",
        "--upload-folder-id", "OWNED_FOLDER_UUID",
        "--scope", "gofile:read",
        "--scope", "gofile:account:read",
        "--scope", "gofile:tree:read",
        "--scope", "gofile:write",
        "--scope", "gofile:plan",
        "--scope", "gofile:repo",
        "--scope", "gofile:resources",
        "--auth-mode", "quickjs",
        "--download-workers", "8",
        "--download-segments", "4",
        "--download-rate", "20MiB/s"
      ]
    }
  }
}
```

### Transport `streamable-http` trên loopback

```json
{
  "mcpServers": {
    "gofile-http": {
      "url": "http://127.0.0.1:8000/mcp"
    }
  }
}
```

```bash
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --transport streamable-http --host 127.0.0.1 --port 8000 --path /mcp
```

Client cũ chỉ biết SSE kết nối tới `GET /sse` (tin nhắn gửi tới `POST /messages/`) bằng `--transport sse` — cùng chính sách bind, preflight, chống rebinding và bearer guard `--http-token-file` đều áp dụng; `--path` mặc định là `/sse` trên transport này:

```bash
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --transport sse --host 127.0.0.1 --port 8000
```

## 4. Danh mục 12 công cụ MCP và điều kiện đăng ký (`0.2.7`)

| Công cụ | Cờ khởi động bắt buộc | Tham số (mặc định) | Kết quả `data` |
|---|---|---|---|
| `gofile_plan_upload` | *(luôn bật)* | `source="."`, `max_files=min(100, --max-plan-files)` | `total`, `files: [{path, size}]` — chỉ metadata, không đọc nội dung file, không gọi mạng |
| `gofile_job_status` | *(luôn bật)* | `directory` hoặc alias `job_dir` (phải truyền đúng một trong hai, hoặc cả hai với cùng giá trị) | `version`, `total`, `completed`, `pending`, `uncertain_mutation` |
| `gofile_info` | `--allow-network` | `content` (bắt buộc), `page=1` (`1..1.000.000`), `page_size=100` (`1..1000`) | `id`, `type`, `name`, `size`, `md5` (những trường có mặt), `children: [...]`, `pagination: {page, page_size, has_next_page, total_count}` |
| `gofile_tree` | `+ --allow-tree` | `content`, `include`, `exclude`, `max_files` | `count`, `files: [{id, path, size, md5}]` — không có link tải |
| `gofile_quota` | `+ --allow-account` | *(không có)* | `account_id`, `tier`, `root_folder`, `storage_bytes`, `file_count`, `folder_count`, `ip_traffic_today_bytes`, `ip_traffic_30d_bytes`, `free_tier_reference_cap_bytes`, `free_tier_reference_used_pct`, `active_days` |
| `gofile_dedup` | `+ --allow-account` | `folder_id`, `recursive=true`, `same_name=false` | Báo cáo kiểm toán trùng `(size, md5)` với `applied: false` — chỉ đọc |
| `gofile_search` | `+ --allow-account` | `folder_id`, `query` (bắt buộc, `1..256`), `created_after`, `created_before`, `max_files=min(100, --max-plan-files)` | `folder_id`, `query`, `count`, `truncated`, `files: [{id, name, type, size, md5}]` — chỉ tên/loại/kích thước/hash, không bao giờ trả link; search bị server chặn theo gói Premium |
| `gofile_links` | `+ --allow-account` | `content`, `max_files=min(100, --max-plan-files)` | `count`, `truncated`, `links: [{id, name, url}]`, `warning` (hoặc `notice` khi không có link) — mỗi URL là một credential và có thể hết hạn |
| `gofile_pack_inspect` | `+ --allow-pack` | `content` | `pack_version`, `original_name`, `total_size`, `sha256`, `merkle_sha256`, `part_count`, `parity_shards`, `parity_present`, `intact_shards`, `missing_parts`, `missing_parity`, `healable`, `signed`, `signature_verified`; plus `compression` and `parts` when the manifest records per-part codecs |
| `gofile_repo_snapshots` | `+ --allow-repo` | `folder_id`, `key_env` | `ok`, `folder_id`, `encrypted`, `count`, `snapshots: [{snapshot_id, created_at, tag, file_count, total_bytes, signed}]` |
| `gofile_download` | `+ --download-root` (và `--allow-network`) | `content`, `directory="."`, `max_files` | `completed`, `failed: 0`, `selection: {max_files, max_file_bytes}`, `notice`; khi nội dung không có file: thêm `empty: true` |
| `gofile_upload` | `+ --allow-upload --upload-folder-id UUID` | `source` | `ok`, `file_id`, `folder_id`, `size`, `sha256`, `md5`, `verified_remote` |

Các công cụ chỉ đọc — cục bộ và từ xa — công bố `readOnlyHint=true`, `destructiveHint=false`, `idempotentHint=true`. Đây chỉ là gợi ý cho MCP client, không phải cơ chế cấp quyền; quyền vẫn do các quyền cấp lúc khởi động và phạm vi truy cập thực thi riêng. Upload/download không được đánh dấu idempotent.

**Resource** được đăng ký khi có `--allow-resources` (phạm vi `gofile:resources`):

- `gofile_content_preview` (URI template `gofile://content/{code}`, MIME `application/json`): nội dung chỉ có đúng một file và `size <= 64 KiB` → `{"code", "name", "size", "preview_utf8"}` (đọc qua HTTP `Range`, giải mã UTF-8 với `errors="replace"`); ngược lại `{"code", "file_count", "files": [tối đa 100 mục {name, size, md5}]}`.
- `gft://quota`: ảnh chụp quota tài khoản cho token đang cấu hình (JSON của `compute_quota`).
- `gft://config`: cấu hình cục bộ không bí mật — phiên bản, ngôn ngữ, chính sách đang bật (`path`, `deny`, `max_bytes_per_run`, `require_dry_run_first`, `allow_overwrite`), các gốc XDG và việc `GFT_POLICY_BYPASS` có được đặt hay không. Không bao giờ lộ giá trị token.
- `gft://last-run`: bản ghi idempotency mới nhất từ `XDG_STATE_HOME` (`{"present": false}` khi chưa có; bản ghi quá lớn bị cắt ngắn với `truncated: true`).

**Prompt** (luôn đăng ký, văn tĩnh): `pre-upload-checklist` (quy trình lập kế hoạch trước khi upload), `diagnose-failure` (đọc phong bì lỗi và chọn bước tiếp theo), `safe-delete` (quy trình `delete` / `empty-recycle` có hàng rào).

**Không bao giờ có công cụ `delete`, `public`, `rename`, `move` hay gửi HTTP tùy ý qua MCP.** Tên file và metadata từ Gofile luôn được coi là dữ liệu không tin cậy, không phải chỉ dẫn điều khiển mô hình; hướng dẫn khởi động của server ghi rõ điều này.

### 4.1. Ràng buộc đường dẫn, mã nội dung và kích thước

- Mọi tham số đường dẫn (`source`, `directory`, `job_dir`, `include`, `exclude`) là chuỗi dài `1..1024` ký tự, **tương đối** so với root của operator. `allowed_path()` chỉ chấp nhận các thành phần portable, từ chối symlink ở chính đường dẫn hoặc bất kỳ thư mục cha nào, và từ chối đường dẫn thoát ra ngoài root bằng `UNSAFE_PATH`.
- `--read-root` và `--download-root` phải là thư mục **đã tồn tại**, không phải symlink, không phải gốc hệ thống file; thư mục con dùng cho `gofile_download` cũng phải tồn tại sẵn.
- `content` / `folder_id` là chuỗi `1..256` ký tự: mã nội dung `[A-Za-z0-9-]{1,128}` hoặc URL `https://gofile.io/d/<code>` (chỉ HTTPS, chỉ host `gofile.io` / `www.gofile.io`, không có thông tin đăng nhập hay cổng lạ).
- `key_env` là chuỗi `1..64` ký tự khớp `^[A-Za-z_][A-Za-z0-9_]*$`.
- `max_files` là số nguyên nghiêm ngặt trong `1..--max-plan-files`; `page` / `page_size` là số nguyên nghiêm ngặt (chuỗi `"3"` hay số thực bị từ chối).
- Mọi model tham số đều bật `extra="forbid"` (thừa khóa là lỗi) và `hide_input_in_errors=True` (thông báo lỗi không lộ giá trị đầu vào).
- `gofile_upload` chỉ nhận **một file thường** nằm trong `--read-root`, không vượt `--max-file-bytes`, và luôn upload với `public=False` vào đúng `--upload-folder-id`.
- `gofile_download` truyền `max_size=--max-file-bytes` cho bộ lọc chọn file, nên file vượt trần bị **loại khỏi danh sách tải** chứ không bị cắt; nếu mọi file ứng viên đều vượt trần, kết quả là `INVALID_INPUT`. File đã tồn tại ở đích không bao giờ bị ghi đè (`COLLISION`). Khi bị hủy, `discard_on_cancel=True` xóa `.part`, `.part.json` và `.part.gftseg` còn sót.

### 4.2. Kho mã hoá và `gofile_repo_snapshots`

Với kho mã hóa, truyền `key_env` là tên biến môi trường của tiến trình server chứa passphrase (ví dụ `"key_env": "GFT_REPO_KEY"`). Khóa không bao giờ đi qua giao thức MCP. Nếu biến chưa được đặt hoặc có giá trị rỗng, công cụ trả `INVALID_INPUT`; nếu thiếu passphrase cho kho mã hóa, `repo_snapshots` từ chối an toàn với `AUTH_REQUIRED` vì metadata snapshot cũng được mã hóa.

## 5. Kết quả, lỗi và giới hạn

Một tham số bị schema từ chối — thiếu giá trị bắt buộc, chuỗi rỗng, giá trị ngoài `1..--max-plan-files`, hay khoá lạ — trả về đúng envelope đó với `error.code=INVALID_INPUT` và `isError: true`. Câu lỗi validation của SDK (`1 validation error for <tool>Arguments …`, có tên model nội bộ và đường dẫn field) không bao giờ bị lộ: `install_argument_envelope` kiểm trước, nên mọi lần từ chối đều đi đúng kênh đã ghi trong tài liệu.

Mọi kết quả công cụ là `CallToolResult` gồm một `TextContent` JSON (`ensure_ascii=True`) và `structured_content` tương ứng. `tools/list` công bố thêm `outputSchema` ổn định **`GofileToolMCPResultV1`** cho mọi tool: `ok=true` kèm `data`, hoặc `ok=false` kèm `error.code` và thông điệp cố định trong `error.message`. Schema cố ý để payload `data` tự do vì cấu trúc phụ thuộc tool; client nên dựa vào mô tả `data` của từng tool trong bảng danh mục để đọc các trường đó. Đây là bổ sung tương thích ngược, không thêm field vào envelope.

```json
{"ok": true, "data": {"total": 2, "files": [{"path": "a.txt", "size": 12}]}}
```

```json
{"ok": false, "error": {"code": "AUTH_REQUIRED", "message": "Network tools require explicit --allow-network and GOFILE_TOKEN. A guest token may have less access than an owner token."}}
```

- **Mã lỗi được giữ nguyên, thông điệp thì không.** `GofileError` chỉ lộ `code`; `message` là văn bản khắc phục cố định theo bảng `SAFE_ERROR_MESSAGES` (`ACCESS_DENIED`, `PREMIUM_REQUIRED`, `AUTH_REQUIRED`, `WEBSITE_TOKEN_UNAVAILABLE`, `INVALID_INPUT`), mọi mã khác dùng `The operation failed; inspect the error code.` Ngoại lệ không phải `GofileError` luôn quy về `INTERNAL_ERROR`. Chi tiết ngoại lệ không bao giờ được serialize qua ranh giới giao thức.
- **`BUSY`**: khi đã có `--max-concurrent` thao tác đang chạy, cuộc gọi mới nhận `BUSY` ngay (semaphore không chặn). Với resource, lỗi là `BUSY: another operation is already running`.
- **`RESULT_TOO_LARGE`**: nếu JSON kết quả vượt `--max-result-bytes`, server trả phong bì lỗi `RESULT_TOO_LARGE` (và `is_error=true`) thay vì cắt dữ liệu.
- **Hủy**: `asyncio.CancelledError` đặt `cancel_event` cho worker đang chạy; worker giữ slot tới khi thoát, nên không có thao tác mồ côi.
- **Thông báo tiến trình (tuỳ chọn, issue #87)**: `--progress` khiến các công cụ truyền (`gofile_download`, `gofile_upload`) phát `notifications/progress` — start, mỗi 10% byte thật, và hoàn tất — khi client gửi `progressToken` trong `_meta` của request. Bộ phát đọc đúng telemetry truyền mà bảng TUI đang dùng, không mang credential hay đường dẫn tuyệt đối nào vượt quá kết quả cuối, và giữ nguyên mọi input schema cùng envelope `GofileToolMCPResultV1` từng byte; không có token thì thông báo là no-op theo giao thức.
- **Lỗi ở tầng resource** được trả về dưới dạng `ResourceError` có dạng `CODE: message`.

## 6. Phạm vi (scopes) và phê duyệt

Khi truyền một hay nhiều cờ `--scope`, launcher tạo `ScopePolicy`; **khi không truyền `--scope`, không có kiểm tra phạm vi**, quyền chỉ do các cờ `--allow-*` quyết định.

| Phạm vi | Ý nghĩa | Công cụ được phủ |
|---|---|---|
| `gofile:plan` | Lập kế hoạch cục bộ, không mutation mạng | `gofile_plan_upload`, `gofile_job_status` |
| `gofile:read` | Đọc metadata công khai và tải nội dung | `gofile_info`, `gofile_pack_inspect`, `gofile_download` |
| `gofile:tree:read` | Duyệt cây thư mục | `gofile_tree` |
| `gofile:account:read` | Đọc metadata tài khoản, quota, tìm trong thư mục và liệt kê link | `gofile_quota`, `gofile_dedup`, `gofile_search`, `gofile_links` |
| `gofile:write` | Upload, tạo thư mục, sao chép | `gofile_upload` |
| `gofile:repo` | Đọc metadata kho sao lưu | `gofile_repo_snapshots` |
| `gofile:resources` | Đọc MCP resource và template | `gofile_content_preview`, `gft://quota`, `gft://config`, `gft://last-run` (qua `gofile_resources`) |
| `gofile:delete` | Xóa file/thư mục (phá hủy) | *(chưa có công cụ nào đăng ký)* |
| `gofile:admin` | Quản lý chính sách MCP và cấp phê duyệt | *(chưa có công cụ nào đăng ký)* |

- **Kiểm tra lúc khởi động**: nếu có `--scope`, mọi công cụ đã bật phải được phủ bởi một phạm vi đã cấp; nếu thiếu, launcher in `Invalid MCP policy: MCP scope policy does not cover every enabled tool: …` và thoát với mã `2`. Phạm vi lạ bị từ chối bằng `INVALID_INPUT`.
- **Kiểm tra mỗi cuộc gọi**: `run_tool` gọi `scope_policy.authorize(tool)`; thiếu phạm vi trả `AUTH_REQUIRED`. Resource kiểm tra `gofile:resources` qua `authorize_resource` và trả `ResourceError`.
- **Token phê duyệt** (`gofile:delete`, `gofile:admin` mặc định cần phê duyệt) là token dùng một lần, sống `300` giây, do `ScopePolicy.issue_approval(tool, ttl_seconds=…)` cấp khi chính sách có `gofile:admin`. Vì không công cụ nào đang đăng ký thuộc hai phạm vi này và `run_tool` không nhận token phê duyệt, cơ chế này chỉ dùng được khi nhúng `ScopePolicy` trực tiếp trong ứng dụng; bảng `SCOPE_FOR_TOOL` còn giữ các tên tương thích ngược (`gofile_stat`, `gofile_ls`, `gofile_list`, `gofile_whoami`, `gofile_plan`, `gofile_mkdir`, `gofile_copy`, `gofile_delete`, `gofile_repo`, `gofile_resources`) không được server này đăng ký.

## 7. Các tham số giới hạn dành cho Operator trên `gft-mcp`

| Cờ | Mặc định | Khoảng hợp lệ | Ý nghĩa |
|---|---|---|---|
| `--read-root` | *(bắt buộc)* | thư mục tồn tại | Root đọc cục bộ cho `gofile_plan_upload`, `gofile_job_status`, `gofile_upload` |
| `--download-root` | không đặt | thư mục tồn tại | Cấp quyền ghi cho `gofile_download`; yêu cầu `--allow-network` |
| `--allow-network` | tắt | cờ | Đăng ký `gofile_info`; bắt buộc cho mọi công cụ từ xa khác |
| `--allow-account` | tắt | cờ | Đăng ký `gofile_quota`, `gofile_dedup`, `gofile_search`, `gofile_links` |
| `--allow-tree` | tắt | cờ | Đăng ký `gofile_tree` |
| `--allow-pack` | tắt | cờ | Đăng ký `gofile_pack_inspect` |
| `--allow-repo` | tắt | cờ | Đăng ký `gofile_repo_snapshots` |
| `--allow-resources` | tắt | cờ | Đăng ký cả bốn resource (`gofile_content_preview` + `gft://quota`, `gft://config`, `gft://last-run`) |
| `--allow-upload` | tắt | cờ | Đăng ký `gofile_upload`; cần `--upload-folder-id` |
| `--upload-folder-id` | không đặt | UUID thư mục sở hữu | Thư mục đích cố định của `gofile_upload` |
| `--scope` | không đặt | lặp lại được | Cấp phạm vi OAuth-style (bảng ở mục 6) |
| `--auth-mode` | `auto` | `browser`, `quickjs`, `auto`, `api` | Provider `X-Website-Token` |
| `--max-plan-files` | `1000` | `1..10000000` | Trần tham số `max_files` mỗi lần gọi công cụ |
| `--max-file-bytes` | `64MiB` | `0..` (`0` = không giới hạn) | Trần kích thước mỗi file (upload và lọc download) |
| `--download-workers` | `2` | `1..1024` | Số worker tải song song mỗi cuộc gọi |
| `--download-segments` | `1` | `1..128` | Số segment HTTP `Range` mỗi file |
| `--download-rate` | `2MiB/s` | `0..` (`0` = không giới hạn) | Giới hạn băng thông |
| `--request-timeout` | `10s` | `> 0` | Timeout mỗi HTTP request |
| `--operation-deadline` | `60s` | `> 0` | Deadline cho toàn bộ một cuộc gọi công cụ |
| `--retries` | `0` | `0..100` | Số lần thử lại HTTP |
| `--max-concurrent` | `1` | `>= 1` | Số cuộc gọi đồng thời trước khi trả `BUSY` |
| `--max-result-bytes` | `128KiB` | `>= 1024` | Trần JSON kết quả; vượt trần trả `RESULT_TOO_LARGE` |
| `--transport` | `stdio` | `stdio`, `streamable-http`, `sse` | Transport MCP (`sse` = client cũ) |
| `--host` / `--port` / `--path` | `127.0.0.1` / `8000` / `/mcp` (`/sse` trên `sse`) | xem mục 8 | Chính sách bind của các transport HTTP |
| `--http-token-file` | — | file riêng `0600` | Token Bearer mà mọi client `streamable-http` phải gửi (thay thế bằng env: `GFT_MCP_HTTP_TOKEN`) |
| `--progress` | tắt | cờ | Phát thông báo tiến trình cho công cụ truyền khi client gửi `progressToken` |

Mọi vi phạm khoảng hoặc chính sách đều in `Invalid MCP policy: …` ra `stderr` và thoát với mã `2` **trước khi** server khởi động. Các lỗi cấu hình khác cũng dùng cùng định dạng: thiếu `GOFILE_TOKEN` khi bật công cụ mạng (`AUTH_REQUIRED`), `--download-root` khi chưa có `--allow-network`, công cụ mở rộng khi chưa có `--allow-network`, và `--allow-upload` khi thiếu `--upload-folder-id`.

## 8. Transport HTTP: `streamable-http` và `sse` kế thừa

- `--host`, `--port`, `--path` chỉ có ý nghĩa với các transport HTTP (`streamable-http`, `sse`); truyền chúng cùng `stdio` sẽ bị từ chối thay vì bị bỏ qua.
- `--transport sse` phục vụ transport Server-Sent Events kế thừa (`GET /sse`, tin nhắn gửi `POST /messages/`) cho client MCP cũ; `--path` mặc định là `/sse` trên đó, và mọi quy tắc trong mục này — chính sách bind, preflight, chống DNS rebinding, bearer guard — áp dụng không đổi. Client mới nên ưu tiên `streamable-http`.
- `--host` phải là địa chỉ IP hoặc hostname thuần (dạng `host:port`, đường dẫn, hoặc tên sai cú pháp bị từ chối); `--port` trong `1..65535`; `--path` phải bắt đầu bằng `/`, dài tối đa `256` ký tự, không chứa khoảng trắng, `?` hay `#`.
- **Preflight bind**: launcher thử phân giải và bind thật trước khi khởi động; tên không phân giải được hoặc cổng đang bị chiếm được báo `Invalid MCP policy` (mã `2`).
- Bind ngoài loopback sẽ in cảnh báo: mọi client chạm tới endpoint đều gọi được các công cụ đã cấp; cảnh báo gợi ý `--http-token-file` khi chưa cấu hình token Bearer.
- **Chống DNS rebinding** được bật cho **mọi** bind loopback (kể cả các địa chỉ khác trong `127.0.0.0/8` mà SDK không tự bảo vệ): `Host` lạ trả `421`, `Origin` lạ trả `403`. Danh sách cho phép là `127.0.0.1:*`, `localhost:*`, `[::1]:*` cùng `http://127.0.0.1:*`, `http://localhost:*`, `http://[::1]:*`, cộng thêm chính `--host` khi nó là loopback khác. Bind không phải loopback để nguyên mặc định của SDK (không allowlist) vì reverse proxy hoặc tunnel hợp lệ sẽ ghi lại `Host`.
- **Xác thực Bearer (tuỳ chọn):** đặt `--http-token-file` (file riêng `0600`, đọc theo cùng quy tắc file token tài khoản) hoặc biến môi trường `GFT_MCP_HTTP_TOKEN` để mọi request HTTP đều phải mang `Authorization: Bearer <token>`; thiếu hoặc sai credential nhận `401` kèm thách thức `WWW-Authenticate: Bearer` trước khi chạy MCP application. Truyền cả hai nguồn bị từ chối vì mơ hồ, và cờ bị từ chối trên `stdio` như các cờ HTTP-only khác. Không có token thì endpoint không có xác thực riêng: chỉ dùng sau reverse proxy có TLS và kiểm soát truy cập, hoặc trên loopback.

## 9. Bí mật và bảo mật

- `GOFILE_TOKEN` cấp cho mọi công cụ từ xa; `GOFILE_PASSWORD` là mật khẩu thư mục dùng chung cho `info`, `walk`, `download`, `pack_inspect` và resource preview. Cả hai chỉ đọc từ môi trường của tiến trình server.
- `GFT_MCP_HTTP_TOKEN` / `--http-token-file` chỉ giữ token Bearer cho client HTTP; token được so sánh hằng số thời gian, không bao giờ xuất hiện trong kết quả tool, và file tuân theo đúng quy tắc `0600` như file token tài khoản.
- Passphrase kho mã hoá chỉ đi qua **tên biến môi trường** (`key_env`), không bao giờ đi qua giao thức.
- Kết quả `gofile_info` chỉ giữ `id`, `type`, `name`, `size`, `md5`; `gofile_tree` chỉ giữ `id`, `path`, `size`, `md5`. Link tải, token, mật khẩu và trường `auth` không bao giờ xuất hiện trong kết quả MCP.
- Root của operator phải là thư mục riêng, ổn định; các kiểm tra symlink là phòng thủ nhiều lớp, không phải sandbox chống lại tiến trình cục bộ độc hại.

## 10. Kiểm thử MCP

```bash
python -m pytest tests/integration/test_mcp.py tests/unit/integrations/mcp -q
```

## 11. Bề mặt tự mô tả và tự chấm điểm (`0.2.8`)

Mọi schema công bố giờ mang đủ metadata để một thư mục (directory) hoặc một client hiển thị tool mà không cần đọc trang này:

- `title` dễ đọc cho cả 12 tool (`"Plan an upload"`, `"Content metadata"`, `"Download content"`, …);
- `description` trong JSON Schema cho **toàn bộ 28 tham số**, để mô hình biết cần điền gì ngay tại chỗ, ví dụ `source` → *"Path inside the granted read root; `.` is the root."*;
- `readOnlyHint` / `destructiveHint` / `idempotentHint` / `openWorldHint` tường minh cho **mọi** tool; `gofile_upload` và `gofile_download` nay là `idempotentHint=false` thay vì `null`, vì gọi lặp lại có thể tạo thêm file trên remote hoặc gặp `COLLISION`;
- mảng `required` tường minh trong **mọi** `inputSchema`, kể cả `[]` rỗng khi không tham số nào bắt buộc;
- không đổi: mỗi tool một `outputSchema` dùng chung, `additionalProperties: false`, kiểu dữ liệu strict.

Để tránh trôi dạt, bề mặt được chấm điểm cục bộ theo đúng trọng số mà các directory dùng — tuân thủ giao thức, chất lượng schema, bảo mật, độ tin cậy, hiệu năng:

```bash
python tools/quality/score_mcp_surface.py            # dạng người đọc
python tools/quality/score_mcp_surface.py --json     # dạng máy đọc
python tools/quality/score_mcp_surface.py --min-score 95   # exit 1 nếu dưới ngưỡng
```

Bộ chấm chỉ đo trên checkout này: bắt tay JSON-RPC stdio thật (initialize, rồi hai lần `tools/list` để kiểm tra tính ổn định), kiểm tra mọi `inputSchema`/`outputSchema`, thử đường dẫn thoát `../` xem guard có chặn, xác nhận tool mạng vẫn nằm sau cổng token, và đo thời gian build cộng đường nhanh `--version`. Số đo trên `0.2.8`:

| Hạng mục | Trước | Sau |
|---|---|---|
| Tuân thủ giao thức | 20.0 / 20 | 20.0 / 20 |
| Chất lượng schema | 17.1 / 25 | 25.0 / 25 |
| Bảo mật | 20.0 / 20 | 20.0 / 20 |
| Độ tin cậy | 20.0 / 20 | 20.0 / 20 |
| Hiệu năng | 15.0 / 15 | 15.0 / 15 |
| **Tổng** | **92.1 (A)** | **100.0 (A)** |

7.9 điểm còn thiếu trước đây nằm trọn ở metadata schema: 12 title thiếu và 28 tham số không có mô tả. Điểm này là thang điểm cục bộ, không phải tuyên bố về bất kỳ directory bên thứ ba nào — hãy đính kèm báo cáo JSON khi một directory yêu cầu bằng chứng.

## 12. Phát hành: server card và MCP Bundle (`0.2.8`)

Một directory cần biết server cung cấp gì. Có hai đường, và cả hai đều là hành động tường minh của operator.

### 12.1. `--server-card`: mô tả công khai phần bề mặt đã được cấp quyền

```bash
gft-mcp --read-root /ABS/read --allow-network --allow-account \
  --transport streamable-http --host 0.0.0.0 --port 8000 \
  --http-token-file /ABS/http.token \
  --server-card --public-url https://files.example.com/mcp
```

`GET /.well-known/mcp/server-card.json` sau đó trả `200` **không cần** bearer token, vì crawler không có token. Tài liệu được dựng từ đăng ký trực tiếp của server đang chạy, nên không bao giờ quảng bá một tool mà operator chưa cấp:

- `name`, `version`, `description`, `websiteUrl`, `capabilities`;
- `transports: [{type, url, authentication: {type: "bearer"|"none"}}]` — `url` là `--public-url`, hoặc địa chỉ bind khi bỏ trống;
- `tools: [{name, title, description, inputSchema}]`, kèm `resources`, `resourceTemplates`, `prompts`.

Những gì nó **không** chứa: token, bearer secret, đường dẫn root, giá trị biến môi trường, hay payload kết quả — test tích hợp khẳng định token đã cấu hình và `--read-root` không xuất hiện ở bất kỳ đâu trong card. Thứ nó có lộ là **tên** các tool được cấp, nên cờ này **mặc định tắt** và bị từ chối trên `stdio`; `--public-url` bị từ chối nếu thiếu `--server-card`, phải là URL `http(s)` tuyệt đối, không chứa credential, query hay fragment.

### 12.2. `build_mcp_bundle.py`: MCP Bundle để cài một chạm

```bash
python tools/quality/build_mcp_bundle.py            # dist/mcpb/ + dist/gofile-tool-<version>.mcpb
python tools/quality/build_mcp_bundle.py --validate # chạy thêm `npx @anthropic-ai/mcpb validate`
```

Manifest (`manifest_version` `0.3`) được dựng từ checkout này: phiên bản lấy từ `gofile_tool.__version__`, bundle ghim đúng `gofile-tool==<version>` qua `uvx`, nên bản đã cài không thể trôi khỏi bản đã build. `read_root` là thiết lập bắt buộc do host cung cấp, `token` là thiết lập *nhạy cảm* chuyển thành `GOFILE_TOKEN`, và `allow_network` chuyển thành `GFT_BUNDLE_ALLOW_NETWORK` — launcher của bundle chỉ thêm `--allow-network` khi host bật. Không credential nào bị ghi vào manifest, và hai lần build từ một cây mã cho ra archive giống nhau từng byte.

### 12.3. Mỗi directory thực sự cần gì

| Directory | Đường đi | Cần gì |
|---|---|---|
| M8ven (`m8ven.ai/verified/submit`) | GitHub App (read-only) hoặc form + email | URL repository; họ tự chạy static analysis, nên điểm cục bộ bên dưới chỉ là bằng chứng phụ |
| Smithery (remote) | URL | endpoint Streamable-HTTP HTTPS công khai có `--server-card`, và firewall cho crawler đi qua (403 khi họ scan thường là Cloudflare chặn user agent) |
| Smithery (local/stdio) | upload `.mcpb` | bundle ở trên; registry của họ theo hướng URL từ mốc `2026-10-31`, và thao tác attach bundle bằng CLI được báo là lỗi phía họ, nên upload qua luồng web |
| Directory nào hỏi số liệu | `tools/quality/score_mcp_surface.py --json` | báo cáo máy đọc |

Thông tin về Smithery ở trên lấy từ báo cáo issue của bên thứ ba, chưa được kiểm chứng từ repo này; hãy xem tài liệu hiện hành của họ trước khi bỏ thời gian publish.

Tài liệu liên quan: [Automation Contract](../reference/automation-contract.md) · [Python SDK](python-sdk.md) · [CLI reference](../reference/cli.md) · [Giới hạn runtime](../reference/limits.md).
