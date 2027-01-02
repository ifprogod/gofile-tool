# Kiểm thử, coverage, phân tích static và benchmark (dòng phát hành `0.2.8` + các PR trên `main`)

Chạy quality gate đóng góp đầy đủ bằng `python tools/dev.py check` (xem [quy trình phát triển](workflow.md)). `0.2.8` là bản phát hành gần nhất; `main` đã gộp các PR độ chính xác tài liệu, độ phủ i18n và streaming (#142–#180, xem phần `0.2.8` của CHANGELOG). Các con số `0.2.4` trích ở nơi khác chỉ là baseline lịch sử, không phải kết quả gate hiện tại — hãy đo lại trên checkout này.

## 1. Suite test offline và các cổng static

```bash
python -m pip install -e '.[dev,all]'  # mọi extra runtime mà suite chạy, như trong CI
python -m pytest -q
python -m pytest --cov=gofile_tool --cov-branch --cov-fail-under=100 --cov-report=term-missing
python -m ruff check src tests tools examples typings
python -m ruff format --check src tests tools examples typings
MYPYPATH=src:typings python -m mypy --strict src/gofile_tool
MYPYPATH=src:typings python -m mypy --strict --explicit-package-bases tools examples
MYPYPATH=src:typings python -m mypy --strict tests/fixtures/service.py
python -m bandit -r src/gofile_tool -q
python tools/quality/check_docs.py
python tools/quality/check_site_stats.py
```

Bản thân site đã deploy được kiểm bằng một crawl bật chọn lọc riêng: `python tools/quality/check_links.py` đi theo sitemap đã publish và mọi liên kết trên đó (`.github/workflows/check-links.yml` chạy đúng lệnh này qua `workflow_dispatch` và mỗi thứ Hai lúc 04:00 UTC, để link rot đến từ bên ngoài kho mã vẫn bị phát hiện). Lệnh cần mạng, nên cố ý **không** nằm trong `tools/dev.py check`. Những link đã được tài liệu ghi là chết trong `tools/quality/link-ignore.txt` được báo dưới `external.ignored` thay vì làm lệnh fail.

Lượt chạy nền `0.2.4` thu thập `3.095` test trong `318` module test tại checkout `9971cb6` (2026-12-19) trên Python 3.13/Linux (`3.093` đạt; `2` bỏ qua vì không có `git-lfs`); chính tag `v0.2.4` (`8cfc719`, 2026-12-14) thu thập `2.612` test trong `292` module — hai số đo thuộc hai checkout khác nhau, không được trộn. Trên nhánh nâng cấp (đã phát hành trong `0.2.5`), full gate chạy trên Python 3.13 với coverage statement và branch `100%`; số test tăng theo từng commit — đo lại bằng `pytest --collect-only`. Full test suite cũng được ghi nhận pass trên Python 3.11, 3.12, 3.13 và 3.14. Số liệu phụ thuộc checkout, không phải cam kết cho bản phát hành. Suite không truy cập mạng và không cần tài khoản Gofile live. `tools/dev.py check` chạy các cổng theo thứ tự `lint`, `format-check`, `types`, `security`, `complexity`, `docs`, `test`; cổng coverage thất bại nếu dưới `100%` statement + branch.

`typings/requests_toolbelt/` cung cấp stub cho upstream package không có metadata typing. Trên checkout nâng cấp hiện tại, `mypy --strict src/gofile_tool` kiểm tra `280` module runtime; `tools`, `examples` và `tests/fixtures/service.py` được kiểm tra riêng. Log console chi tiết của full gate mới nhất không được giữ trong repository; phần tóm tắt checkout-specific ở trên ghi lại phạm vi và kết quả.

## 2. Nhóm test

| Nhóm | Module | Phạm vi |
|---|---|---|
| `tests/unit/` | `277` | Gương `src/gofile_tool/` theo từng package |
| `tests/contract/` | `34` | Hợp đồng kho: `docs` (7), `layout` (2), `release` (7), `security` (3), `tooling` (15) |
| `tests/security/` | `21` | Test đối kháng và theo property |
| `tests/integration/` | `14` | Test tiến trình, wire, benchmark và phiên MCP |
| **Tổng** | **`346`** | Cộng `tests/conftest.py`, `tests/fixtures/` và `tests/support/` |

### 2.1. `tests/unit/`

`tests/unit/<package>/` gương bố cục package runtime: `api`, `authentication`, `cli` (+ `engine`, `presentation`, `supervisor`), `client`, `controlplane`, `filesystem` (+ `store`), `gateways`, `i18n`, `integrations` (+ `mcp`), `jobs`, `observability`, `plugins`, `skill`, `storage`, `transfers` (+ `download`, `pack`, `upload`), `webui`, và các `test_<module>.py` cấp root cho `async_client`, `diagnostics`, `hardening` và các module package.

Coverage gate phát hành cho các nâng cấp `0.2.3 beta thử nghiệm` nằm ở đúng tính năng nó phủ:

- `authentication/test_token_providers.py`, sandbox `64 MiB` / trần script `8 MiB` của `QuickJSTokenProvider`, xoay `TokenPool` khi `429`, `quota` pooled.
- `api/test_transport_connection_pool.py`, pooling `HTTPAdapter(64, 1024)`.
- `transfers/download/test_segmented_range_download.py`, đoạn HTTP `Range` `1..128`.
- `jobs/test_journal_parallel_and_reconcile.py`, `SQLiteJournal` WAL, `reconcile_upload_job`, `queue drain --jobs` song song.
- `transfers/test_crypto_streaming_roundtrip.py`, lật bit và cắt cụm từ `GFTENC01`.
- `transfers/test_pack_roundtrip.py`, `_SliceStream` không đĩa.
- `transfers/test_archive_roundtrip.py`, `SafeTarExtractor`.
- `transfers/test_stream_roundtrip.py`, pipe nhị phân của supervisor.
- `transfers/test_sync_modes.py`, `sync` bốn chế độ.
- `client/test_dedup_and_clone_methods.py` và `cli/test_dedup_clone_cli_guards.py`, `dedup`, `clone`.
- `skill/test_skill_install_and_scripts.py`, `gft skill`.
- `client/test_progress_callback.py`, tiến trình theo byte.
- `integrations/mcp/`, tool/scope/resource của `gft-mcp` và chính sách launcher.

### 2.2. `tests/contract/`

- `docs/`, toàn vẹn liên kết và anchor, khớp mục lục README, ví dụ parse được, tham chiếu limits, link badge PyPI và phạm vi type-docs.
- `layout/`, thành viên chính xác của mọi nhóm test, chuỗi package, tên file mô tả, gương `tests/unit/` so với `src/gofile_tool/`, đường dẫn tooling có neo và gương skill đóng gói.
- `release/`, phiên bản package, artifact phát hành, provenance, SBOM, đồng bộ phiên bản, sdist reproducible, pin chuỗi cung ứng.
- `security/`, cập nhật bảo mật container, context build Docker, waiver Bandit.
- `tooling/`, action CI, quy trình phát triển, vệ sinh báo cáo sinh tự động, profile cục bộ, tool bảo trì, guard import optional-extra, cách ly proxy-environment, chính sách hỗ trợ Python, quality lock, cổng type.

### 2.3. Harness dùng chung

- `tests/support/`: `ctx_response.py` (response double), `download_queue.py` (barrier job queue và tiến trình con), `gateway.py` (client gateway HTTP/S3), `http.py`, `lfs_agent.py`, `mcp_server.py` (MCP server offline), `pack_manifest.py`, `repo_client.py`, `webdav.py` (session WebDAV trong bộ nhớ).
- `tests/fixtures/service.py` và `tests/fixtures/proxy.py`: mô phỏng loopback API/lưu trữ Gofile (HTTP `Range` `206`, phân trang, rate limit, cổng Premium và password) cùng proxy loopback HTTP/SOCKS5.

### 2.4. `tests/security/`

Tấn công đổi symlink cha/leaf POSIX và ngữ nghĩa mode store, bất biến syscall của `docker/seccomp-chromium.json`, preflight tham số download và budget xác thực, hardening queue, nhất quán sau crash và cách ly tiến trình, chính sách recovery/deadline/journal, preflight resume, lưu trữ hỗn loạn và bảo mật, an toàn export token, Unicode và tên thiết bị Windows, chẩn đoán cục bộ, cấu hình số và fuzzing theo property với Hypothesis (`test_properties.py`: năm property tất định, `250–400` ví dụ mỗi property, `1.600` ca sinh mỗi lần chạy).

### 2.5. `tests/integration/`

Watchdog CLI và terminate chuỗi tiến trình gốc, dọn dẹp `SIGTERM`, hành vi broken-pipe, hợp đồng wire HTTP và management, upload-tree HTTP, mô phỏng, benchmark local và streaming, hợp đồng live-smoke, và phiên client-server MCP `stdio` thật.

## 3. Benchmark loopback cục bộ và streaming đa-GiB

```bash
python -m tools.quality.benchmark_local_download --multipliers 10 100 1000 --repetitions 3
mkdir -p /var/tmp/stream-fixture
python -m tools.quality.benchmark_streaming --bytes 2147483649 --segments 1 --work-root /var/tmp/stream-fixture
# So sánh đồng thời Range cùng kích thước/host; chạy tuần tự để tránh tranh chấp.
for n in 1 2 4 8; do
  python -m tools.quality.benchmark_streaming --bytes 1073741824 --segments "$n" --work-root /var/tmp/stream-fixture
done
```

`benchmark_streaming --segments` nhận `1..128` và chạy HTTP `Range` thật với fixture loopback tổng hợp nhiều thread; nó xác minh MD5 của provider và một SHA-256 độc lập. Chọn `--work-root` trên filesystem đủ dung lượng trống (`>= 3 GiB` cho thử nghiệm `2 GiB + 1`, `>= 4,25 GiB` cho thử nghiệm 4 GiB tối đa; tránh tmpfs `/tmp` nhỏ đặt trên RAM). Đây là **đo lường harness cục bộ, không phải benchmark dịch vụ Gofile hay Internet**; đĩa/cache, CPU, TLS, region CDN, ISP và gói Premium đều khác. `tools/quality/profile_local_download.py`, `streaming_fixture.py` và `environment_evidence.py` hỗ trợ cùng kiểu đo.

`benchmark_rate` chốt lời hứa `--limit-rate` (mục 4.4 của phân tích): một lượt download loopback chạy dưới trần thấp và harness khẳng định **không cửa sổ wall-clock đủ một giây nào mang nhiều hơn `rate × 1.2` byte** — bộ chống vượt trần. Script thoát khác không khi vi phạm, nên đồng thời là regression check:

```bash
python -m tools.quality.benchmark_rate --rate 524288 --repetitions 3
```

Ví dụ đo (2026-12-23, máy này; `--rate 512 KiB/s`, payload 2.228.224 byte): cả 3 lượt đều chạm đỉnh đúng `524.288 byte` mỗi cửa sổ (**1,00× trần**), trung bình `514.831–516.429 B/s` (≈98,3% trần), mỗi lượt `4,32 s`; báo cáo `ok: true`, `violations: []`. Giống mọi harness ở đây, đây là **số đo cục bộ, không phải benchmark dịch vụ Gofile hay Internet**.

## 4. Tích hợp `git lfs` thật tùy chọn

`tests/unit/integrations/test_git_lfs_real_agent.py` chạy transfer agent tùy chỉnh `gft git-lfs` với binary `git lfs` thật (không mạng, không tài khoản Gofile: một service double có backing file thay cho API). Nó phủ `git lfs push` (object sharded theo `<folder>/<oid[:2]>/<oid>` với byte chính xác), `git lfs pull` trong clone mới (khôi phục byte-identical) và nhánh lỗi (object thiếu làm `git lfs pull` thoát khác không với lỗi của agent trong khi các object khác vẫn khôi phục). Test skip trừ khi `git-lfs` có trên `PATH`; trỏ `GFT_TEST_GIT_LFS` vào executable để chạy khi không có:

```bash
GFT_TEST_GIT_LFS=/opt/git-lfs/bin/git-lfs python -m pytest -q tests/unit/integrations/test_git_lfs_real_agent.py
```

## 5. Xác minh dịch vụ live bật chọn lọc

Harness smoke E2E Gofile.io live tạo và dọn fixture test khách/sở hữu cách ly, và chỉ được chạy khi có đồng ý rõ ràng của operator. Các harness management, MCP và upload-job từ chối khởi động nếu thiếu `--allow-remote-mutations`:

```bash
python tools/smoke/validate_live_transfers.py --target https://gofile.io/d/CODE
python tools/smoke/validate_live_transfers.py --target https://gofile.io/d/CODE --allow-remote-mutations
python tools/smoke/validate_live_management.py --allow-remote-mutations
python tools/smoke/validate_live_mcp.py --allow-remote-mutations
python tools/smoke/validate_live_upload_jobs.py --allow-remote-mutations
```

Mỗi harness ghi báo cáo JSON vào đường dẫn `--output` (mặc định dưới `reports/`). Lượt live không bao giờ nằm trong `tools/dev.py check`.

### 5.1 Bộ dò lệch upstream (`validate_live_cycle.py`, issue #134)

`tools/smoke/validate_live_cycle.py` là bước kiểm tra upstream định kỳ: nó chạy vòng ngắn nhất đủ phát hiện route bị đổi hay field bị đổi tên — `account` → `upload` → `info` → `download` → `verify` (SHA-256 của byte tải về) → `quota` → `delete` — trên một fixture khách dùng một lần, chỉ chạm đúng file nó tạo. Năm lệnh gọi API mỗi lượt nằm ngoài vùng rate limit theo IP, và client vẫn backoff khi gặp `error-rateLimit` trước khi lượt chạy thất bại.

```bash
# Diễn tập trình tự mà không cần mạng (in kế hoạch rồi thoát):
python tools/smoke/validate_live_cycle.py --plan

# Vòng đầy đủ với token khách lấy từ biến môi trường:
GOFILE_SMOKE_TOKEN=... python tools/smoke/validate_live_cycle.py --allow-remote-mutations

# Cùng vòng đó nhưng tự tạo tài khoản khách dùng một lần thay vì dùng token đã lưu:
python tools/smoke/validate_live_cycle.py --allow-remote-mutations --new-account
```

Báo cáo JSON ghi trạng thái và độ trễ từng bước, digest của upload/download/verify, và `website_script_sha256`, nên chỉ cần so hai lượt là biết bước nào lệch. `.github/workflows/smoke-live.yml` chạy đúng lệnh này bằng `workflow_dispatch` với secret `GOFILE_SMOKE_TOKEN` (không bao giờ chạy trên `push` hay `pull_request`), dừng ngay ở bước hỏng đầu tiên và đính kèm báo cáo làm artifact; có thể chạy không cần secret bằng cách bật `new_account`, hoặc chỉ kiểm tra endpoint account/quota bằng `skip_upload`.
