# Python SDK (`0.2.4` baseline + audit worktree): `Gofile`, `AsyncGofile`, `TokenPool` và `GofileError`

Facade công khai là `from gofile_tool import Gofile, GofileError, TokenPool, __version__` (đúng `gofile_tool.__all__`); `AsyncGofile` được export cùng nhóm. Core hỗ trợ **Python 3.11+**; việc `import gofile_tool` hoàn toàn lazy, không thực hiện bất kỳ lời gọi mạng hay tạo tiến trình con nào. Gói có marker PEP 561 (`py.typed`) nên type checker nhận diện annotation.

> **Ghi chú về tên gọi “SDK v2” / “SDK v3”.** Tài liệu cũ và ví dụ `examples/sdk_v2_workflows.py` gọi facade kiểu hóa là “SDK v2”; mã nguồn hiện tại (`src/gofile_tool/client/__init__.py`) gọi cùng API đó là “SDK v3” sau khi bổ sung `AsyncGofile`, phương thức kiểu hóa, cổng giao thức và kho FastCDC. Đây chỉ là hai cách gọi của **cùng một API**, không có thay đổi tương thích nào giữa hai tên.

## 1. Cài đặt và extras

```bash
python -m pip install 'gofile-tool[quickjs,crypto,http2]'
gft --version
gft doctor --local --json
```

| Extra | Thư viện | Cần cho |
|---|---|---|
| *(cơ sở)* | `requests`, `PySocks`, `requests-toolbelt`, `rich`, `defusedxml` | Mọi phương thức đồng bộ, `--auth-mode api`, lập kế hoạch offline |
| `[quickjs]` | `quickjs` | `auth_mode="quickjs"` / `"auto"` (thực thi script ~80 ms, không cần trình duyệt) |
| `[browser]` | `playwright` | `auth_mode="browser"` (cần `python -m playwright install chromium`) |
| `[crypto]` | `cryptography>=51.0.1` | `transfers.crypto` (`GFTENC01`/`GFTENC02`), `transfers.envelope` (`GFTENC03`), ký số Ed25519 |
| `[http2]` | `httpx[http2]` | Đường HTTP/2 của `AsyncGofile` |
| `[zstd]` | `zstandard` | Archive `.tar.zst` seekable và `.gftidx` |
| `[keyring]` | `keyring` | `keyring_account` (token trong OS keyring) |
| `[mcp]` | `mcp>=2.4,<2.5` (Python `>=3.11`) | `gft-mcp` (không cần cho SDK) |

## 2. Khởi tạo `Gofile`: bảng tham số đầy đủ

```python
import os
from gofile_tool import Gofile, GofileError, TokenPool

pool = TokenPool([t for t in [os.environ.get("GOFILE_TOKEN")] if t])


def on_bytes(chunk_bytes: int, cumulative_bytes: int) -> None:
    pass  # cập nhật thanh tiến độ UI/log của ứng dụng


try:
    with Gofile(
        token_pool=pool,
        auth_mode="auto",  # ưu tiên QuickJS (thực thi script ~80 ms) -> Browser
        upload_region="fastest",  # tự chọn máy chủ upload độ trễ thấp nhất
        timeout=30,
        deadline=600,
        retries=3,  # 0..100
        limit_rate=50 * 1024 * 1024,
        progress_callback=on_bytes,
    ) as client:
        quota = client.quota()
        files = client.download("CONTENT_ID", "downloads", workers=16, segments=8)
        failed = [item for item in files if not item.get("ok")]
except GofileError as error:
    safe_code = error.code
    localized = error.as_dict()["message"]
```

| Tham số | Mặc định | Ý nghĩa và ràng buộc |
|---|---|---|
| `token` | `None` | Token tài khoản tường minh; ưu tiên cao nhất khi phân giải token. |
| `use_tor` | `False` | Chỉ giữ cho tương thích: `True` luôn bị từ chối bằng `INVALID_INPUT` (quản lý Tor tự động đã bị gỡ; hãy dùng `proxy`). |
| `verbose` | `False` | Được lưu trên client; không thay đổi đầu ra. |
| `proxy` | `None` | Proxy độc quyền cho cả control và data; khi `None` thì đọc `GOFILE_PROXY`. Phải có scheme (`http`, `https`, `socks5`, `socks5h`), host và port tường minh. |
| `proxy_prefix` | `None` | URL prefix HTTPS của reverse proxy tin cậy; khi `None` thì đọc `GOFILE_PROXY_PREFIX`. Prefix nhận URL Gofile đầy đủ nối sau path; proxy thấy request và bearer token. |
| `ca_bundle` | `None` | Đường dẫn PEM CA bundle riêng; khi `None` thì đọc `REQUESTS_CA_BUNDLE` rồi `CURL_CA_BUNDLE`. TLS verification vẫn bật; auth mode `browser` không hỗ trợ bundle riêng. |
| `timeout` | `30` | Timeout mỗi HTTP request (giây); phải là số hữu hạn dương. |
| `retries` | `2` | Số lần thử lại `0..100`; chỉ áp dụng cho GET và — khi `retry_guest=True` — cho `POST /accounts`. |
| `deadline` | `300` | Ngân sách thời gian của toàn bộ thao tác (giây); phải dương và hữu hạn. |
| `provider` | `None` | Provider `X-Website-Token` tùy chỉnh (giao thức `get(token, timeout=...)`); khi được truyền thì `auth_mode` không được dùng để dựng provider. |
| `auth_mode` | `"auto"` | `browser`, `quickjs`, `auto`, `api`; giá trị khác bị từ chối bằng `INVALID_INPUT`. |
| `browser_sandbox` | `True` | Giữ sandbox OS của Chromium cho `auth_mode="browser"`. |
| `token_callback` | `None` | `Callable[[str], None]` được gọi với token mới ngay sau khi `new_account()` tạo guest. |
| `limit_rate` | `0` | Giới hạn băng thông (byte/giây); `0` là không giới hạn. |
| `cancel_event` | `None` | Đối tượng có `is_set()` (ví dụ `threading.Event`) để hủy hợp tác giữa các chunk, bộ giới hạn băng thông và các lần thử lại. |
| `upload_region` | `"auto"` | `auto`, `fastest`, `eu-par`, `na-phx`, `na-nyc`, `ap-sgp`, `ap-hkg`, `ap-tyo`, `ap-syd`, `sa-sao`. |
| `token_pool` | `None` | `TokenPool` hoặc iterable các token; client tự xoay vòng khi gặp HTTP `429`. |
| `progress_callback` | `None` | `Callable[[int, int], None]` nhận `(chunk_bytes, cumulative_bytes)`. |
| `adaptive_rate` | `False` | Bật bộ điều khiển AIMD cho pacing request và cửa sổ luồng truyền tải. |
| `keyring_account` | `None` | Entry OS keyring (`service:account`, hoặc `account` → `gofile-tool:account`); chỉ đọc khi chưa có token nào khác. |
| `retry_guest` | `False` | Cho phép thử lại việc tạo guest sau lỗi có thể thử lại (có thể tạo thêm tài khoản guest). |
| `strict_names` | `False` | Tên từ xa không an toàn phát sinh `UNSAFE_PATH` thay vì bị bỏ qua kèm cảnh báo (tối đa 20 cảnh báo mỗi lần duyệt). |

`validate_transport_options` chạy trước khi chạm vào session hay credential: vùng upload lạ, `use_tor=True`, `timeout`/`deadline` không phải số hữu hạn dương, `retries` không phải số nguyên trong `0..100`, hoặc `auth_mode` lạ đều raise `INVALID_INPUT`.

## 3. Token, `TokenPool`, keyring và vòng đời tài nguyên

- **Thứ tự phân giải token** (`resolve_token`): `token` tường minh → `token_pool.current()` → biến môi trường `GOFILE_TOKEN` → entry OS keyring `keyring_account`.
- **`TokenPool(tokens)`** là pool xoay vòng tròn an toàn đa luồng: `current()` trả token đang dùng, `rotate(failed_token=None)` chuyển sang token kế tiếp khi token vừa thất bại còn hiệu lực (hoặc chuyển vô điều kiện khi không truyền), và thuộc tính `tokens` trả về danh sách token.
- Khi một request bị `RATE_LIMIT` và pool có hơn một token, `rotate_token()` đổi `Authorization` (và `X-Website-Token` nếu cần) rồi thử lại; pool một token trả về `False`.
- **Context manager**: `with Gofile(...) as client:` gọi `close()` khi thoát. `close()` đóng hồ kết nối HTTP và xóa URL upload đã phân giải; nó không nuốt lỗi của thao tác đang chạy.
- **Hồ kết nối**: `session()` trả về lease quanh một `requests.Session` dùng chung cho mọi luồng con, gắn `HTTPAdapter(pool_connections=64, pool_maxsize=1024)` cho cả `http` và `https`. Khi `proxy` được đặt, `trust_env` bị tắt để proxy là độc quyền.
- **Tạo guest**: `new_account(*, end=None)` gọi `POST /accounts`, lưu `token` và `root`, rồi gọi `token_callback(token)`. Nếu việc tạo tài khoản thất bại bằng lỗi có thể thử lại ở lần cuối, lỗi được báo lại với `retryable=False` và thông điệp “Guest account creation failed; an account may have been created.” kèm ghi chú “No automatic replay was attempted.” (hoặc “N attempt(s) were made; one or more guest accounts may have been created.” khi `retry_guest=True`). Response thiếu token raise `SCHEMA_ERROR` với cùng cảnh báo.
- **Upload không bao giờ replay mù**: `upload()` chỉ gửi lại khi chắc chắn chưa có gì được lưu (timeout ở pha kết nối, hoặc phản hồi từ chối có thể thử lại như HTTP `429`/`5xx`) trong ngân sách `retries`. Lỗi mạng sau khi byte đã được gửi (read timeout, reset, body bị cắt) raise `NETWORK_ERROR` với thông điệp “completion is unknown” và không tự động gửi lại.

## 4. Bảng phương thức đầy đủ của `Gofile`

`Gofile` ghép các mixin `ManagementMixin`, `DownloadMixin`, `UploadMixin`, `ContentMixin`, `Transport`, `ContentOps`, `SyncOps`, `PackOps`, `RepoOps`, `JobsOps`. Mọi phương thức đều trả `dict`/`list` đã giải mã JSON hoặc raise `GofileError`.

### 4.1. Kiểm tra, quota và duyệt cây

| Phương thức | Mô tả |
|---|---|
| `info(code, page=1, page_size=100, password=None, *, _end=None, sort_field=None, sort_direction=None, content_filter=None, max_depth=None)` | Đọc một trang metadata. `page_size` `1..1000`; `sort_field` ∈ `createTime`, `name`, `size`, `downloads`, `mimetype`; `sort_direction` ∈ `-1`, `1`; `max_depth` cục bộ bị giới hạn `1..16` (khớp snapshot API đọc trong audit gốc; trần upstream chưa được xác minh độc lập trong audit đó hoặc lượt rà soát tài liệu offline ngày `2026-12-19`); việc duyệt cây cục bộ của `walk` có trần riêng `1024`. Các tùy chọn listing chỉ hợp lệ với `info`. |
| `walk(code, password=None, *, _end=None)` | Duyệt đệ quy tối đa `1.000.000` trang và độ sâu `1024`; trả về danh sách bản ghi file phẳng có đường dẫn tương đối. |
| `quota()` | Dung lượng lưu trữ + lưu lượng `ipTraffic` trượt 30 ngày. |
| `account()` | Metadata tài khoản (đã lọc bỏ trường bí mật). |
| `servers()` | Danh sách máy chủ lưu trữ Gofile đang quảng bá. |
| `search(folder_id, query, *, password=None, created_after=None, created_before=None)` | Tìm kiếm trong thư mục sở hữu. |
| `pack_inspect(code, *, password=None, verify_pubkey=None)` | Kiểm tra manifest `.gftpack` từ xa (phiên bản, số mảnh, parity, mảnh thiếu, khả năng tự phục hồi, chữ ký) mà không tải dữ liệu. |

### 4.2. Tải xuống và upload

| Phương thức | Mô tả |
|---|---|
| `download(code, outdir=".", workers=4, verify=True, password=None, *, segments=1, resume_segments=False, discard_on_cancel=False, dry_run=False, refresh_links=False, **selection)` | Tải file hoặc thư mục vào `outdir`; `workers` `1..1024`, `segments` `1..128` (HTTP `Range` qua `os.pwrite`), `resume_segments` lưu bitmap `.part.gftseg`, `refresh_links` làm mới link bị từ chối một lần, `dry_run` chỉ lập kế hoạch. `**selection` nhận `include`, `exclude`, `min_size`, `max_size`, `max_files`. Trả về một bản ghi cho mỗi file. |
| `upload(path, folder_id=None, public=False, timeout=None, *, _end=None, expected=None)` | Upload một file cục bộ bằng multipart streaming (`GuardedEncoder`, không đọc toàn bộ file vào bộ nhớ), băm SHA-256 + MD5 trước khi gửi và đối chiếu kích thước/MD5 từ xa. `expected` là snapshot `(device, inode, size, mtime_ns, ctime_ns)` từ kế hoạch upload; nguồn thay đổi sau khi lập kế hoạch raise `INTEGRITY_ERROR`. |
| `upload_tree(source, destination, job_dir, *, resume=False, workers=1, reconcile=False, journal_backend="json", **selection)` | Upload cây thư mục với journal bền vững (`json` hoặc `sqlite`), tới `10.000.000` file và `1..256` workers. |
| `reconcile_job(job_dir, *, apply=False)` | Đối soát các bản ghi `inflight` chưa rõ kết quả với metadata thư mục từ xa; `apply=False` chỉ báo cáo. |

### 4.3. Streaming, archive và pack

| Phương thức | Mô tả |
|---|---|
| `stream_upload(stream, name, *, folder_id=None, public=False, timeout=None)` | Stream trực tiếp từ `BinaryIO` lên Gofile (0 byte đĩa tạm) kèm kiểm tra SHA-256 + MD5. |
| `stream_download(code, sink, *, file_name=None, password=None, verify=True)` | Stream một file từ Gofile vào `BinaryIO` kèm kiểm tra kích thước + MD5. |
| `archive_upload(source_dir, *, folder_id=None, archive_name=None, passphrase=None, chunk_size=None, workers=4, public=False, compression="gz", with_index=False, kdf="pbkdf2", recipient_pubkey=None, **selection)` | Đóng gói thư mục thành `.tar.gz` / `.tar.zst` / `.tar.xz` / `.tar` rồi upload; `compression` nhận `gz`, `zst`, `xz`, `none` (bí danh `gzip`, `zstd`). `with_index=True` chỉ hợp lệ với `compression="none"` hoặc `"zst"` và không kết hợp mã hóa hay `chunk_size` (ngược lại raise `INVALID_INPUT`). |
| `archive_download(code, outdir=".", *, passphrase=None, private_key=None, password=None, workers=4, segments=1, overwrite=False)` | Tải archive và giải nén an toàn qua `SafeTarExtractor`. |
| `archive_extract_member(code, member, outdir=".", *, password=None)` | Trích xuất đúng một file từ archive `.tar.zst` seekable + `.gftidx` qua HTTP `Range`. |
| `pack_upload(source_path, *, folder_id=None, chunk_size=67108864, workers=4, public=False, parity_shards=0, sign_private_key=None, resume=True)` | Cắt file lớn bằng `_SliceStream` (0 byte đĩa tạm), tùy chọn parity Reed-Solomon và ký số manifest; `resume=True` kiểm chứng lại các mảnh đã ghi nhật ký từ lần chạy trước và chỉ tải những mảnh đã thay đổi (`resume=False` ép tải lại toàn bộ từ đầu). |
| `pack_download(code, outdir=".", *, workers=4, segments=1, password=None, direct_unpack=False, verify_pubkey=None)` | Tải và ghép lại thư mục `.gftpack` với kiểm tra Merkle/SHA-256; `direct_unpack` ghi song song thẳng vào file đích. |

### 4.4. Đồng bộ, watch và lifecycle

| Phương thức | Mô tả |
|---|---|
| `sync_push(source_dir, folder_id, *, workers=4, dry_run=False, mirror=False, hash_cache=None, **selection)` | Đồng bộ gia tăng local → Gofile theo `(size, md5)`; `mirror=True` xóa file dư phía xa. |
| `sync_pull(remote_code, local_dir, *, workers=4, segments=1, password=None, dry_run=False)` | Đồng bộ gia tăng Gofile → local theo `(size, md5)`. |
| `sync_bidirectional(local_dir, folder_id, *, workers=4, segments=1, password=None, dry_run=False, hash_cache=None, **selection)` | Hợp nhất hai chiều không phá hủy (file chỉ có ở xa được giữ lại). |
| `watch(local_dir, folder_id, *, interval=2.0, max_cycles=1, workers=4, hash_cache=None, on_error=None, **selection)` | Thăm dò thư mục cục bộ và đẩy gia tăng thay đổi; `on_error` nhận từng ngoại lệ. |
| `lifecycle_audit(folder_id, *, warn_within_seconds=604800, local_mirror=None)` | Kiểm toán thời điểm hết hạn và độ lệch của bản sao cục bộ. |
| `lifecycle_keepalive(folder_id, *, extend_seconds=2592000)` | Gia hạn thời điểm hết hạn cho toàn bộ nội dung trong thư mục. |
| `lifecycle_heal(local_dir, folder_id, *, workers=4, hash_cache=None)` | Tải lại các file cục bộ bị thiếu hoặc đã hết hạn trên remote. |

### 4.5. Kho sao lưu FastCDC (`repo`)

| Phương thức | Mô tả |
|---|---|
| `repo_init(folder_id, *, encrypted=False)` | Khởi tạo kho sao lưu chống trùng mức khối FastCDC trong `folder_id`. |
| `repo_backup(source_dir, folder_id, *, tag="", passphrase=None, sign_private_key=None, workers=4, **selection)` | Tạo snapshot chống trùng của `source_dir`. |
| `repo_snapshots(folder_id, *, passphrase=None)` | Liệt kê mọi snapshot; kho mã hóa cần `passphrase` vì metadata snapshot cũng được mã hóa. |
| `repo_restore(folder_id, snapshot_id, outdir, *, passphrase=None, verify_pubkey=None, workers=4)` | Khôi phục `snapshot_id` (hoặc `"latest"`) vào `outdir`. |
| `repo_check(folder_id, *, prune=False, passphrase=None)` | Kiểm tra toàn vẹn khối và tùy chọn xóa khối không còn được tham chiếu. |

### 4.6. Quản lý nội dung sở hữu

| Phương thức | Mô tả |
|---|---|
| `new_account()` | Tạo guest qua `POST /accounts`, lưu token vào client đồng bộ bên dưới; chạy trong thread, trả `True` khi có token. |
| `create_account(email)` | Gọi `POST /accounts` để yêu cầu gửi passwordless sign-in link; không cần owner token, response được lọc trường token và không tự replay. |
| `mkdir(parent_folder_id, name)` | Tạo thư mục con. |
| `rename(content_id, new_name)` | Đổi tên thư mục hoặc file. |
| `set_attribute(content_id, attribute, value, *, recursive=False, delete_after_expiry=None)` | Cập nhật một thuộc tính được hỗ trợ: `name`, `public`, `password`, `expiry`, `tags`, `description`, `modTime`; chỉ `expiry` nhận boolean `delete_after_expiry`. |
| `set_public(content_id=None, code=None, parent_id=None, *, public=True)` | Công khai nội dung sở hữu hoặc đặt lại riêng tư. |
| `copy(contents_id, destination_folder_id, *, password=None)` | Sao chép nội dung vào thư mục đích. |
| `move(contents_id, destination_folder_id)` | Di chuyển nội dung sở hữu (Premium trên gofile.io). |
| `import_content(contents_id, *, password=None)` | Import nội dung được chia sẻ vào tài khoản. |
| `delete(*ids)` | Xóa các ID nội dung (yêu cầu owner token). |
| `dedup(folder_id, *, recursive=True, same_name=False, apply=False)` | Kiểm toán (và xóa theo lô 500 ID khi `apply=True`) các file trùng `(size, md5)`. |
| `clone(source, destination_folder_id, *, password=None)` | Sao chép đám mây phía server từ URL/mã chia sẻ hoặc UUID, không tốn băng thông máy trạm. |
| `create_direct_link(content_id, options=None)` / `update_direct_link(content_id, link_id, options)` / `delete_direct_link(content_id, link_id)` | Quản lý direct link Premium; trường `auth` bị lọc khỏi kết quả. |
| `reset_token()` | Thu hồi token chủ sở hữu ngay lập tức (`POST /accounts/{accountId}/resettoken`); phản hồi không cấp token thay thế, nên phiên hiện tại phải đăng nhập lại. |
| `manage(action, target=None, *, destination=None, value=None, attribute=None, link_id=None, query=None, recursive=False, password=None, created_after=None, created_before=None, delete_after_expiry=None)` | Chạy một thao tác quản lý theo tên: `account`, `servers`, `register`, `mkdir`, `rename`, `set`, `copy`, `move`, `import`, `search`, `direct-link`, `update-link`, `delete-link`, `restore`, `empty-recycle`, `reset-token`. `servers` và `register` không cần owner token; các thao tác owner-scoped còn lại yêu cầu token. `register` gửi email xin sign-in link, không tự replay. `delete_after_expiry` chỉ hợp lệ với `set` thuộc tính `expiry`. |

### 4.7. Phương thức nền tảng (transport)

| Phương thức | Mô tả |
|---|---|
| `request(method, path, *, end=None, auth=True, website=False, **kw)` | Gửi một request API. Chỉ thử lại khi `method` là GET (hoặc tạo guest với `retry_guest`); thêm `Authorization: Bearer`, và `X-Website-Token` + `X-BL` khi `website=True` và `auth_mode != "api"`; không tự theo redirect. |
| `session()` | Trả về lease quanh session dùng chung của client. |
| `close()` | Đóng socket đã pool và trạng thái tạm. |
| `new_account(*, end=None)` | Tạo tài khoản guest và lưu token cùng thư mục gốc. |
| `require_owner()` | Raise `AUTH_REQUIRED` nếu client chưa có owner token. |
| `rotate_token()` | Chuyển sang token kế tiếp trong pool khi bị giới hạn tốc độ. |
| `pause(attempt, end, retry_after=None)` | Chờ backoff lũy thừa có jitter, tôn trọng `Retry-After` và deadline. |
| `remaining(end)` | Trả timeout cho request kế tiếp, hoặc raise khi bị hủy hay hết deadline. |
| `start_transfer()` | Xóa cửa sổ AIMD hiện tại, để lần truyền tải kế tiếp tạo cửa sổ mới với biên của riêng nó; mọi lệnh truyền tải cấp cao nhất gọi hàm này trước khi chạy. |
| `transfer_window(concurrency)` | Trả cửa sổ AIMD điều tiết luồng truyền tải khi `adaptive_rate=True`, hoặc `None` khi tắt. Cửa sổ được tạo ở lần gọi đầu sau mỗi `start_transfer()` với biên `max(1, min(concurrency, 1024))`; các lời gọi sau trong cùng lần truyền tải trả về cùng cửa sổ đó. |

## 5. Hình dạng kết quả

| Phương thức | Khóa chính trong kết quả |
|---|---|
| `quota()` | `account_id`, `tier`, `root_folder`, `storage_bytes`, `file_count`, `folder_count`, `ip_traffic_today_bytes`, `ip_traffic_30d_bytes`, `free_tier_reference_cap_bytes`, `free_tier_reference_used_pct`, `active_days` |
| `upload()` | `ok`, `file_id`, `name`, `size`, `md5`, `sha256`, `verified_remote`, `page`, `public` (`null` khi không yêu cầu công khai), `public_requested`, và `link` khi dịch vụ trả về định danh dùng được. Nếu yêu cầu công khai thất bại, `ok` là `false` và `error` chứa lỗi (file đã được upload) |
| `download()` | Thành công: `file`, `path`, `size`, `ok: true`, `md5_ok` (`true` hoặc `null`), `warnings`, thêm `segments` khi tải phân đoạn hoặc `skipped: true` khi đích đã tồn tại và khớp. `dry_run`: thêm `planned: true`. Thất bại: `file`, `ok: false`, `error` (dạng `as_dict()`) |
| `stream_download()` | `ok`, `file`, `size`, `md5`, `sha256`, `verified`, `warnings` |
| `dedup()` | `folder_id`, `recursive`, `same_name_only`, `keep`, `applied`, `scanned_files`, `duplicate_groups`, `duplicate_files`, `reclaimable_bytes`, `deleted_files`, `groups` |
| `clone()` | `ok`, `source`, `resolved_id`, `source_type`, `source_name`, `destination_folder_id`, `response` |
| `pack_upload()` | `ok`, `pack_version`, `pack_folder_id`, `chunk_size`, `part_count`, `parity_shards`, `resumed_parts`, `signed`, `manifest_file_id`, `original_name`, `total_size`, `sha256`, `merkle_sha256`, `code`, `link`, `warnings`, `compression` (`enabled`, `parts_compressed`, `parts_total`, `wire_bytes`, `plain_bytes`) |
| `pack_inspect()` | `ok`, `pack_version`, `original_name`, `total_size`, `sha256`, `merkle_sha256`, `part_count`, `parity_shards`, `parity_present`, `intact_shards`, `missing_parts`, `missing_parity`, `healable`, `signed`, `signature_verified`; plus `compression` and `parts` when the manifest records per-part codecs |
| `lifecycle_audit()` | `ok`, `folder_id`, `healthy`, `scanned_items`, `expiring_soon`, `frozen_files`, `missing_from_remote` |
| `lifecycle_keepalive()` | `ok`, `folder_id`, `new_expiry`, `updated_count`, `updated_ids` |
| `lifecycle_heal()` | `ok`, `folder_id`, `healed_files`, `created_folders`, `intact_skipped`, `files` |
| `watch()` | `ok`, `source`, `folder_id`, `cycles`, `sync_runs`, `total_uploaded`, `errors`, `last_error` |
| `reconcile_job()` | `reconciled`, `applied`, `actions` (mỗi mục có `kind` là `upload` hoặc `mkdir`, `path`, `resolution`, `id`), thêm `backup` khi `apply=True` đã sao lưu journal, hoặc `reason` khi không có bản ghi `inflight` |

Các phương thức còn lại trả về payload JSON đã giải mã của Gofile (ví dụ `info` giữ nguyên `{status, data, metadata}`) hoặc từ điển tóm tắt của engine tương ứng.

## 6. `AsyncGofile` (HTTP/2)

```python
import asyncio
from gofile_tool import AsyncGofile


async def run() -> None:
    async with AsyncGofile(token="tok1", auth_mode="quickjs", http2=True) as client:
        info = await client.info("CONTENT_ID")
        print(info["data"]["name"])
        print(client.http2_enabled)


asyncio.run(run())
```

- **Khởi tạo**: `AsyncGofile(*, token=None, timeout=30.0, deadline=600.0, retries=3, auth_mode="auto", http2=True, **client_kwargs)`. Mọi `client_kwargs` được chuyển cho `Gofile` bên dưới.
- **Vòng đời**: `async with` tạo `httpx.AsyncClient(base_url=API, http2=True, timeout=timeout)` khi `httpx` được cài, `http2=True` và không có `proxy`, `proxy_prefix` hoặc CA bundle riêng (tự hạ về HTTP/1.1 nếu khởi tạo HTTP/2 thất bại). Khi có cấu hình transport riêng, API dùng `Gofile.request` trong thread để giữ nguyên proxy/TLS; `http2_enabled` sẽ là `False`. `aclose()` đóng pool async và pool đồng bộ.
- **Thuộc tính**: `sync_client` (client đồng bộ thực hiện mọi truyền tải), `token`, `http2_enabled`.
- **`request(method, path, *, website=False, params=None, json_body=None, auth=True)`**: dùng đường HTTP/2 khi pool đang hoạt động và `website=False`; nếu không thì chạy `Gofile.request` trong `asyncio.to_thread`. Chỉ GET mới được thử lại (cùng ngân sách `retries`, backoff và deadline); mutation không bao giờ được gửi hai lần. `auth=False` chỉ dành cho endpoint công khai không cần token như `POST /accounts`. Lỗi `httpx.HTTPError` được ánh xạ thành `NETWORK_ERROR` (`retryable=True`).
- **Phương thức account & đọc**: khi HTTP/2 khả dụng, `account()` dùng đường async cho `GET /accounts/getid` + `GET /accounts/{id}`, trả metadata đầy đủ và lọc token; nếu không, dùng transport đồng bộ trong thread. `new_account()` tạo guest trong thread; `create_account(email)` gửi email registration không xác thực và không replay; `servers()` dùng HTTP/2 khi khả dụng; `quota()`, `info(...)` (đầy đủ `sort_field`, `sort_direction`, `content_filter`, `max_depth` như SDK sync), `walk(code, password=None)` chạy engine đồng bộ trong thread.
- **Quản lý**: `manage(...)` và các wrapper `rename`, `set_attribute`, `copy`, `move`, `import_content`, `search`, `create_direct_link`, `update_direct_link`, `delete_direct_link` và `reset_token` bao toàn bộ management surface của SDK sync bằng `asyncio.to_thread` để không chặn event loop. Các API mutation vẫn chịu owner/Premium checks phía dịch vụ; `set_attribute` hỗ trợ `delete_after_expiry`.
- **Truyền tải**: `mkdir()` dùng HTTP/2; `delete()` dùng HTTP/2 và chấp nhận response thành công `data: {}` theo API; `download`, `upload`, `pack_upload`, `pack_download`, `sync_push`, `sync_pull`, `deduplicate` tiếp tục chạy engine đồng bộ trong thread.
- **Khác biệt cần biết**: `AsyncGofile.delete()` nhận một `Sequence[str]`, còn `Gofile.delete(*ids)` nhận tham số vị trí. `AsyncGofile` không có `close()` đồng bộ; hãy dùng `aclose()`.

## 7. `TokenPool`

```python
from gofile_tool import TokenPool

pool = TokenPool(["tok_primary", "tok_secondary"])
assert pool.current() == "tok_primary"
assert pool.rotate("tok_primary") == "tok_secondary"
assert pool.rotate() == "tok_primary"
```

`TokenPool` là pool xoay vòng tròn an toàn đa luồng của các token tài khoản Gofile. Client tự gọi `rotate()` khi một token chạm giới hạn tốc độ; `gft quota --token-pool` cộng gộp dung lượng và lưu lượng của mọi tài khoản trong pool. File pool của CLI (`--token-pool FILE`) phải là file thường `0600`, tối đa `1 MiB` và `10.000` token.

## 8. `GofileError`, mã lỗi và hủy hợp tác

```python
from gofile_tool import GofileError, i18n

i18n.set_language("vi")
error = GofileError("NOT_FOUND", "Content not found", http_status=404, api_status="error-notFound")
print(error.code, error.retryable, error.http_status, error.api_status, error.exit_code)
print(error.as_dict())
print(str(error))  # luôn giữ tiếng Anh ổn định
```

- `GofileError(code, message, *, retryable=False, http_status=None, api_status=None)` cung cấp `code`, `retryable`, `http_status`, `api_status`, thuộc tính `exit_code` và `as_dict()`.
- `str(error)` luôn là tiếng Anh; `error.as_dict()["message"]` trả bản dịch theo ngôn ngữ hiện hành. SDK mặc định tiếng Anh: gọi `gofile_tool.i18n.set_language("vi")` để bật tiếng Việt (CLI tự áp dụng `--lang` / `GFT_LANG` trước khi phân tích tham số; biến môi trường một mình không đổi ngôn ngữ trong SDK). Catalog có `226` thông điệp và hai quy tắc viết lại cho thông điệp ghép; thông điệp tùy chỉnh không có trong catalog thì giữ nguyên. `error.code` không bao giờ được dịch.
- `exit_code` ánh xạ ổn định: `2` (`INVALID_INPUT`, `UNSAFE_PATH`, `COLLISION`), `3` (`AUTH_REQUIRED`, `ACCESS_DENIED`, `NOT_FOUND`, `PREMIUM_REQUIRED`, `PASSWORD_REQUIRED`, `CONTENT_EXPIRED`, `CONTENT_FROZEN`), `4` (`NETWORK_ERROR`, `RATE_LIMIT`, `DEADLINE`, `BUSY`), `5` (`PARTIAL_FAILURE`, `INTEGRITY_ERROR`), `130` (`CANCELLED`), và `6` cho mọi mã còn lại. Danh mục đầy đủ nằm trong [Automation Contract](../reference/automation_contract.md).
- `gofile_tool.errors.error_summary(exc, limit=200)` tạo bản tóm tắt bền vững: chỉ giữ kiểu ngoại lệ, mã `GofileError` và văn bản đã rút gọn mọi URL về `scheme://host/…`, nên link năng lực và query string không bao giờ lọt vào journal, hàng đợi hay bộ lập lịch.
- Truyền `cancel_event=threading.Event()` vào `Gofile(...)` để hủy hợp tác giữa các chunk đọc/ghi, bộ giới hạn băng thông và các lần thử lại; thao tác bị hủy raise `CANCELLED` (exit `130`).

## 9. Mã hóa luồng: `transfers.crypto` và `transfers.envelope`

Hai module mã hóa là API cấp thấp độc lập với client; chúng không cần token hay mạng.

```python
from gofile_tool.transfers.crypto import decrypt_file, encrypt_file

enc_meta = encrypt_file("plain.tar.gz", "plain.tar.gz.gftenc", "secret", kdf="argon2id")
dec_meta = decrypt_file("plain.tar.gz.gftenc", "restored.tar.gz", "secret")
```

| Module | Định dạng | API công khai |
|---|---|---|
| `gofile_tool.transfers.crypto` | `GFTENC01` (PBKDF2-HMAC-SHA256 `200.000` vòng + AES-256-GCM, frame `1 MiB`) và `GFTENC02` (thêm Argon2id `64 MiB`, X25519 qua HKDF-SHA256, header `69` byte) | `encrypt_file`, `decrypt_file`, `encrypt_stream`, `decrypt_stream`, `decrypt_range`, `read_header`, `encrypted_geometry`, `encrypt_filename`, `decrypt_filename`, `generate_x25519_keypair` |
| `gofile_tool.transfers.envelope` | `GFTENC03`: một khóa dữ liệu 256-bit ngẫu nhiên được bọc riêng cho từng passphrase và từng người nhận X25519; header tối đa `1 MiB`, frame `1 MiB` | `encrypt_file`, `decrypt_file`, `encrypt_stream`, `decrypt_stream`, `inspect_envelope`, `read_header`, `build_header` |

- `encrypt_file(source, dest, passphrase=None, *, kdf="pbkdf2", recipient_pubkey=None)` và `decrypt_file(source, dest, passphrase=None, *, private_key=None)` ghi nguyên tử và từ chối đích đã tồn tại bằng `COLLISION`.
- Trong `transfers.envelope`, `encrypt_file(source, destination, *, passphrases=(), recipient_pubkeys=(), kdf="argon2id")` nhận **nhiều** passphrase và người nhận; `decrypt_file(source, destination, *, passphrase=None, private_key=None)` chỉ cần một trong hai.
- `decrypt_range` giải mã ngẫu nhiên `O(1)` theo dải byte trên file cục bộ hoặc qua HTTP `Range`; `encrypted_geometry` trả về hình học khung của file mã hóa. `read_header` đọc header và dẫn xuất khóa một lần; truyền kết quả qua `header=` để mọi lần `decrypt_range` sau đó dùng lại khóa đó thay vì dẫn xuất lại (200.000 vòng PBKDF2 hoặc một lượt Argon2id) cho từng dải.
- `encrypt_filename` / `decrypt_filename` mã hóa tên file tất định bằng AES-256-GCM-SIV với tiền tố `gftn_`.
- Sai khóa, dữ liệu bị sửa hoặc luồng bị cắt đều raise `INTEGRITY_ERROR` ngay tại frame đầu tiên hỏng tag GCM, không xuất dữ liệu hỏng.

## 10. Kiểm tra kiểu, ví dụ và tài liệu liên quan

- Gói phát hành kèm `py.typed`; `mypy --strict src/gofile_tool` sạch trên toàn bộ `244` module runtime.
- Ví dụ có kiểm tra kiểu nghiêm ngặt: `examples/python_client.py`, `examples/sdk_v2_workflows.py`, `examples/cli_download.py`.
- Tài liệu liên quan: [Automation Contract](../reference/automation_contract.md) · [CLI reference](../reference/cli.md) · [Giới hạn runtime](../reference/limits.md) · [Hướng dẫn MCP](../guides/mcp.md) · [Xử lý sự cố](troubleshooting.md).
