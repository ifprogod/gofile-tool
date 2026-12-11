# Python SDK v2 (`0.2.3`): hợp đồng, vòng đời và toàn bộ phương thức

Facade công khai là `from gofile_tool import Gofile, GofileError, TokenPool, __version__`. Core hỗ trợ **Python 3.9+**; việc `import gofile_tool` hoàn toàn lazy, không thực hiện bất kỳ lời gọi mạng hay tạo tiến trình con nào.

## 1. Khởi tạo, Context Manager và Vòng đời tài nguyên

Từ phiên bản **`0.2.3 beta thử nghiệm 1`**, `Gofile` là context manager đầy đủ (`with Gofile(...) as client:` / `client.close()`), quản lý hồ kết nối HTTP Keep-Alive `HTTPAdapter(pool_connections=64, pool_maxsize=1024)` dùng chung cho mọi luồng con của client, tự động xoay vòng `TokenPool` khi gặp HTTP `429`, và hỗ trợ callback theo dõi tiến độ theo thời gian thực (`progress_callback`):

```python
import os
from gofile_tool import Gofile, GofileError, TokenPool

pool = TokenPool([t for t in [os.environ.get("GOFILE_TOKEN")] if t])

def on_bytes(chunk_bytes: int, cumulative_bytes: int) -> None:
    pass  # cập nhật thanh tiến độ UI/log của ứng dụng

try:
    with Gofile(
        token_pool=pool,
        auth_mode="auto",          # ưu tiên QuickJS (~80ms) -> Browser -> API
        upload_region="fastest",   # tự chọn máy chủ upload độ trễ thấp nhất
        timeout=30,
        deadline=600,
        retries=3,                 # 0..100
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

## 2. Bảng phương thức đầy đủ của `Gofile` (SDK v2 — `0.2.3`)

| Nhóm | Phương thức kiểu hóa | Mô tả |
|---|---|---|
| **Kiểm tra & Quota** | `info(code, *, page=1, page_size=..., password=None, ...)` | Đọc một trang metadata (`1..1000` mục/trang, `max_depth` `1..1024`) |
| | `walk(code, *, password=None)` | Duyệt đệ quy tối đa `1.000.000` trang và độ sâu `1024` |
| | `quota()` | Dung lượng lưu trữ + lưu lượng `ipTraffic` trượt 30 ngày (gộp toàn `TokenPool` nếu dùng pool) |
| **Tải & Upload** | `download(code, outdir, *, workers=4, segments=1, ...)` | Tải song song `1..1024` workers + `1..128` phân đoạn HTTP `Range` (`os.pwrite`) |
| | `upload(filepath, *, folder_id=None, public=False)` | Upload luồng `1 MiB` buffer, xác minh hash trước/sau và đối chiếu MD5 từ xa |
| | `upload_tree(source, destination, job_dir, *, workers=1, journal_backend="json", resume=False, reconcile=False, ...)` | Upload cây tới `10.000.000` file, `1..256` workers, JSON hoặc SQLite WAL O(1) |
| | `reconcile_job(job_dir, *, apply=False)` | Đối soát bản ghi `inflight` chưa rõ kết quả sau sự cố mất điện/crash |
| **UNIX Pipe & Archive** | `stream_upload(stream, name, *, folder_id=None, public=False)` | Stream trực tiếp từ `BinaryIO` lên Gofile (0 byte đĩa tạm) kèm kiểm tra SHA-256 + MD5 |
| | `stream_download(code, sink, *, file_name=None, password=None, verify=True)` | Stream trực tiếp file từ Gofile vào `BinaryIO` kèm kiểm tra kích thước + MD5 |
| | `archive_upload(source_dir, *, folder_id=None, passphrase=None, ...)` | Đóng gói `.tar.gz` tất định (tùy chọn mã hóa `GFTENC01` AES-256-GCM) và upload |
| | `archive_download(code, outdir=".", *, passphrase=None, workers=4, segments=1, overwrite=False)` | Tải archive và giải nén an toàn qua `SafeTarExtractor` |
| **Pack & Đồng bộ** | `pack_upload(filepath, *, folder_id=None, chunk_size=64MiB, workers=4, public=False)` | Cắt file lớn bằng `_SliceStream` (0 byte đĩa tạm, tối đa `1.000.000` mảnh) kèm `.gftpack.json` |
| | `pack_download(code, outdir=".", *, workers=4, segments=1, password=None)` | Tải song song các mảnh `.gftpack` và ghép lại kèm kiểm tra SHA-256 toàn cục |
| | `sync_push(local_dir, folder_id, *, workers=4, mirror=False, dry_run=False, ...)` | Đồng bộ gia tăng local → Gofile theo `(size, md5)` (`mirror=True` xóa file dư phía xa) |
| | `sync_pull(code, local_dir, *, workers=4, dry_run=False, password=None)` | Đồng bộ gia tăng Gofile → local theo `(size, md5)` |
| | `sync_bidirectional(local_dir, folder_id, *, workers=4, dry_run=False, ...)` | Hợp nhất hai chiều không phá hủy giữa thư mục cục bộ và thư mục Gofile |
| **Quản lý, Dedup & Clone** | `dedup(folder_id, *, recursive=True, same_name=False, apply=False)` | Quét (và xóa theo lô 500 ID khi `apply=True`) các file trùng `(size, md5)` |
| | `clone(source, destination_folder_id, *, password=None)` | Sao chép đám mây phía server từ URL/mã chia sẻ hoặc UUID sang `destination_folder_id` |
| | `mkdir`, `rename`, `copy`, `move`, `delete`, `set_option`, `create_direct_link`, `update_direct_link`, `delete_direct_link`, `manage` | Bộ phương thức quản lý nội dung sở hữu kiểu hóa đầy đủ |

## 3. Mã hóa luồng độc lập (`gofile_tool.crypto`)

Ngoài `archive_upload(..., passphrase=...)`, ứng dụng Python có thể gọi trực tiếp bộ mã hóa luồng `GFTENC01`:

```python
from gofile_tool.crypto import decrypt_file, encrypt_file

enc_meta = encrypt_file("plain.tar.gz", "plain.tar.gz.gftenc", passphrase="secret")
dec_meta = decrypt_file("plain.tar.gz.gftenc", "restored.tar.gz", passphrase="secret")
```

## 4. Xử lý ngoại lệ (`GofileError`) và Hủy hợp tác (`cancel_event`)

- `GofileError` cung cấp `error.code`, `error.retryable`, `error.http_status`, `error.api_status`, `error.exit_code`. `str(error)` luôn giữ tiếng Anh ổn định; `error.as_dict()["message"]` trả chuỗi đã dịch khi bật `i18n.set_language("vi")`.
- Truyền `cancel_event=threading.Event()` vào `Gofile(...)` để hủy hợp tác giữa các chunk đọc/ghi, bộ giới hạn băng thông và các lần thử lại.
- Xem ví dụ hoàn chỉnh có kiểm tra kiểu nghiêm ngặt (`mypy --strict`) tại `examples/python_client.py` và `examples/sdk_v2_workflows.py`.
