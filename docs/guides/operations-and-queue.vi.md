# Vận hành offline, journal upload SQLite/JSON và download queue bền vững (`0.2.8`)

[Tham chiếu CLI](../reference/cli.md) · [Hợp đồng tự động hóa](../reference/automation-contract.md) · [Giới hạn runtime](../reference/limits.md).

## 1. Doctor offline và gói chẩn đoán

```bash
# Kiểm preflight offline: zero call mạng, zero đọc token, zero khởi động trình duyệt.
gft doctor --local --json
# Xuất gói chẩn đoán JSON riêng tư create-only, 0600 trên POSIX.
gft doctor --local --out ./diagnostics --diagnostic-file diagnostic.json --json
# Kiểm live dùng sandbox website-token QuickJS nhúng (~210 ms cho token đầu trong
# tiến trình, ~80 ms cho các lần sau):
gft doctor --auth-mode quickjs --json
# Kiểm tra các endpoint HTTPS cố định mà không tạo tài khoản (thoát mã 4 nếu --network-strict thất bại):
gft doctor --network-only --network-strict --timeout 10 --json
```

`doctor --local` không bao giờ tạo client mạng, đọc file token, mint tài khoản khách, khởi
động trình duyệt, liên hệ endpoint từ xa hay phát telemetry. Báo cáo được dựng từ allowlist
nghiêm ngặt của sự kiện cục bộ thay vì log đã redact: `diagnostic_version`, `diagnostic_id`
ngẫu nhiên, `version`, `python`, `platform`, `filesystem_guard`
(`posix-dirfd-nofollow` hoặc `portable-private-directory`), sự hiện diện của các extra
`playwright`, `quickjs`, `cryptography` và `mcp`, `proxy_configured`, sáu kiểm tra khuyến
nghị, cùng các cờ `advisory`, `network_access: false`, `credential_access: false`,
`telemetry: false`. Chuỗi proxy, token, biến môi trường, hostname, đường dẫn người dùng thô
và body exception không bao giờ được xuất.

- Các kiểm tra gồm `PLATFORM_SUPPORT` (nền tảng này có được runtime hỗ trợ không — `ok` trên
  Linux và macOS, cảnh báo ở nơi khác vì đường ghi vẫn cần descriptor POSIX, issue #94),
  `OUTPUT_DIRECTORY` (thư mục `--out` có tồn tại và ghi được; không thử ghi),
  `PROXY_CONFIGURATION` (chuỗi `--proxy` có phân tích thành `http`, `https`, `socks5` hoặc
  `socks5h` với host và port hợp lệ; không kết nối), `BROWSER_SANDBOX` (cảnh báo khi truyền
  `--browser-no-sandbox`), `TOKEN_PROVIDER` (engine QuickJS nhúng có import và chạy được thử nghiệm
  không, tức có mint được website token mà không cần trình duyệt) và `RCLONE` (`rclone` có trên
  `PATH` cho `gft serve --mount DIR` không; kiểm tra chỉ tra binary và báo có/không, không bao giờ
  chạy nó). Đó là nhãn, không phải mã lỗi.
- `--local` từ chối lệnh không phải `doctor`, một target, `--network-only`, `--export-token`,
  `--token-file`, `--token-stdin` và `--password-env` với `INVALID_INPUT`; credential môi
  trường bị bỏ qua. `--diagnostic-file` yêu cầu `--local`.
- Tên `--diagnostic-file` tương đối được tạo bên trong `--out`; file là create-only, nên bundle
  đã tồn tại là `COLLISION`. Kiểm tra `OUTPUT_DIRECTORY` sau đó mô tả thư mục mà bundle được
  ghi vào.

## 2. Journal upload mười triệu file (`json` & `sqlite`) và `job-reconcile`

```bash
# Upload đệ quy quy mô lớn dùng journal SQLite WAL O(1) và 32 worker song song:
gft upload ./dataset --recursive --folder-id FOLDER_ID \
  --job-dir ./upload.job --journal-backend sqlite --upload-workers 32 \
  --auth-mode quickjs --token-file ./owner.token --json

# Kiểm tiến trình journal offline (tự phát hiện state.part.json hoặc state.sqlite3):
gft job-status --job-dir ./upload.job --json
gft job-status --job-dir ./upload.job --summary --json   # chỉ đếm, bộ nhớ hằng

# Hỏi job nào đã upload một file, và content id từ xa của nó (chỉ đọc):
gft history ./dataset/part-0001.parquet --root . --json

# Đối soát các record inflight không chắc sau crash/mất điện trước khi tiếp tục:
gft job-reconcile --job-dir ./upload.job --apply --auth-mode quickjs --token-file ./owner.token --json
gft upload ./dataset --recursive --folder-id FOLDER_ID \
  --job-dir ./upload.job --journal-backend sqlite --resume --reconcile \
  --auth-mode quickjs --token-file ./owner.token --json
```

### 2.1. Backend journal và các trần (`0.2.8`)

| Thuộc tính | backend `json` (`state.part.json`) | backend `sqlite` (`state.sqlite3`) |
|---|---|---|
| File tối đa mỗi job | `10.000.000` | `10.000.000` |
| Độ phức tạp checkpoint | Rewrite nguyên tử toàn bộ (`<= 512 MiB`) | **Giao dịch SQLite WAL tăng dần O(1)** |
| `--upload-workers` song song | `1..256` (lock thread-safe) | **`1..256` (khuyến nghị cho `>10.000` file)** |
| Pre-hash cục bộ | Pool SHA-256 + MD5 đa lõi | Pool SHA-256 + MD5 đa lõi |
| Chống crash `inflight` | Dừng replay tới khi đối soát | Dừng replay tới khi đối soát |
| Kết quả `gft job-status` | Snapshot v1 đã giải mã (`directories`, `files`, `inflight`) | `{version, backend: "sqlite", binding, directories, files, inflight}` đọc qua URI read-only |
| Kết quả `gft job-status --summary` | `{version, backend, summary: true, binding, directory_count, file_count, states, inflight}` (snapshot có trần được giải mã rồi đếm) | Cùng khóa, trả lời bằng truy vấn tổng hợp không đọc row file nào |

### 2.2. Quy tắc binding job và resume

- Mọi journal lưu một `binding`: SHA-256 của đường dẫn nguồn, đích, kế hoạch, digest token tài
  khoản và hash từng file. Nếu nguồn, nội dung, tài khoản hoặc đích thay đổi, `--resume` bị từ chối
  với `INVALID_INPUT`; thư mục hoặc file ledger không hợp lệ cũng bị từ chối tương tự.
- Không có `--resume`, journal đã tồn tại là `COLLISION`; chọn `--job-dir` mới.
- Record `inflight` khác null chặn `--resume` với `PARTIAL_FAILURE`
  ("Uncertain mutation requires manual reconciliation (or `--reconcile`); no replay"), nên
  mutation bị gián đoạn không bao giờ bị replay bừa.

### 2.3. `job-reconcile` làm gì

`gft job-reconcile` (alias `reconcile`) cần owner token và liệt kê từng thư mục cha theo trang
`1000` (tới `1.000.000` trang; dừng khi `hasNextPage: false`, không có id mới hoặc trang ngắn).
Với mỗi entry `inflight`, nó ghi một hành động:

| `kind` | Bằng chứng từ xa | `resolution` | Hiệu lực của `--apply` |
|---|---|---|---|
| `upload` | đúng một file cùng `name`, `size` và `md5` | `confirmed_done` | trạng thái file thành `done` kèm id từ xa |
| `upload` | không khớp | `absent_reset_pending` | trạng thái file về `pending` và id bị bỏ |
| `upload` | hơn một khớp | — | `PARTIAL_FAILURE` ("Ambiguous remote state") |
| `mkdir` | đúng một thư mục cùng tên | `confirmed_folder` | id thư mục được ghi lại |
| `mkdir` | không khớp | `absent_folder` | entry thư mục bị xóa |

Thư mục cha không có id từ xa đã ghi là `PARTIAL_FAILURE`; record sai cấu trúc là
`INVALID_INPUT`; journal có map `directories`/`files` không phải object là `SCHEMA_ERROR`;
`kind` không hỗ trợ là `INVALID_INPUT`. Không có record `inflight` thì kết quả là
`{"reconciled": true, "applied": false, "actions": [], "reason": "No inflight mutations present"}`.
`--apply` ghi backup có timestamp (`state.part.json.bak.<ts>` hoặc `state.sqlite3.bak.<ts>`)
trước khi xóa `inflight` và báo đường dẫn của nó dưới dạng `backup`. Không có `--apply`, nó
chỉ báo.

## 3. Download queue bền vững (`gft queue` / `gft q`)

Download queue bền vững là lệnh CLI bậc nhất (`gft queue` / `gft q`) và cũng có thể khởi chạy
bằng `python -m gofile_tool.jobs.download_queue`.

```bash
gft queue add CODE --queue-dir ./queue --out ./downloads --workers 16
gft queue list --queue-dir ./queue
gft queue status JOB_ID --queue-dir ./queue
# Chạy một job trong queue với QuickJS auth:
gft queue run JOB_ID --queue-dir ./queue --token-file ./owner.token --auth-mode quickjs
# Drain tối đa 8 job trong queue song song qua các worker thread:
gft queue drain --queue-dir ./queue --jobs 8 --token-file ./owner.token --auth-mode quickjs
# Yêu cầu hủy hợp tác hoặc tiếp tục job bị gián đoạn:
gft queue cancel JOB_ID --queue-dir ./queue
gft queue run JOB_ID --queue-dir ./queue --token-file ./owner.token --auth-mode quickjs --resume
```

### 3.1. Giao thức và exit code

- Output là envelope v1 (`--json`, hoặc khi stdout không phải terminal): payload của action nằm ở
  `data.result`, kèm `data.action` và `data.queue_schema_version: 1`. Trên terminal không có
  `--json`, lệnh in bảng job cho `list` và các dòng key/value cho action khác.
  Lệnh không nhận `--json`, `--format` hay cờ trình bày.
- Exit code theo bản đồ dùng chung (`2` input không hợp lệ, `3` auth/không tìm thấy, `5` partial
  failure, …). `OSError` hệ thống file thành `FILESYSTEM_ERROR` với exit `6`. Action sai là
  `INVALID_INPUT` với exit `2`.
- `drain` trả `{total, completed, failed, jobs}` và ném `PARTIAL_FAILURE` khi job nào không
  hoàn tất; `run` ném `PARTIAL_FAILURE` trừ khi job kết thúc ở `done`.
- Tùy chọn thực thi (`--token-file`, `--resume`, `--proxy`, `--auth-mode`) bị từ chối với
  `add`, `list`, `status` và `cancel`. Worker nhận tùy chọn thực thi trừ `--resume`. `run` chạy
  đúng một job nên `--jobs` phải giữ `1`; `drain --jobs` nhận `1..128`.

Để xả hàng đợi theo lịch mà không dùng cron, khởi động vòng theo cấu hình: `gft daemon run --config-file daemon.json` với job dạng `{"name": "drain", "command": ["gft", "queue", "drain"], "interval": "5m"}`; mỗi lượt được ghi journal và `gft daemon status` báo cáo (xem mục daemon trong [CLI workflows](cli-workflows.vi.md#một-tiến-trình-nhiều-lịch-gft-daemon)).

### 3.2. Worker foreground

```bash
gft queue worker --queue-dir ./queue --token-file ./owner.token --auth-mode quickjs --poll-interval 5
```

Worker tùy chọn chạy foreground và giữ khóa theo queue để không có hai worker cùng sở hữu queue.
Worker xử lý job đang `queued` **tuần tự**; chưa hỗ trợ `--jobs` khác 1 hoặc `--resume` trong
worker. Job lỗi, bị hủy hoặc gián đoạn không được tự thử lại: kiểm tra rồi chủ động dùng
`queue run --resume` hoặc `queue drain --resume`. SIGINT/SIGTERM dừng sau khi job hiện tại kết
thúc. Nếu bị kill cưỡng bức, job có thể còn trạng thái `running` và cần kiểm tra, khôi phục thủ
công. Worker không cài service, không tự khởi động và không lưu credential. Có thể quản lý bằng
service manager bên ngoài; khi dừng bình thường, worker in tóm tắt JSON.

### 3.3. Bảo đảm vận hành và giới hạn (`0.2.8`)

- **Dung lượng**: Tới **`1.000.000` job mỗi queue**, journal tối đa **`512 MiB`**,
  **`1..1024` worker file mỗi job** và **`1..128` job song song** trong `gft queue drain --jobs`.
- **Trạng thái job**: `version: 1`, `kind: "download-queue"`, `id` hex chữ thường `32` ký tự,
  `code`, `out` tuyệt đối, `workers`, `verify`, `selection`, `status`, `attempts` và
  `account_binding`. Các trạng thái là `queued`, `running`, `done`, `failed`, `interrupted`,
  `cancelled`.
- **Binding tài khoản**: `run`/`drain` yêu cầu token tài khoản tường minh (không thì
  `AUTH_REQUIRED`). Mỗi job gắn với vân tay SHA-256 của token đầu tiên thực thi nó, và tài khoản
  khác bị từ chối với `AUTH_REQUIRED` ("Download job belongs to a different account"). Token
  thô, password và link trực tiếp không bao giờ được ghi ra đĩa.
- **Resume và cancel**: job không ở `queued` cần `--resume`, trước tiên gỡ marker `cancel` cũ.
  `cancel` trên job chưa xong tạo và fsync marker đó rồi trả `cancel_requested`; các worker đang
  chạy quan sát nó theo hợp tác và job kết thúc là `cancelled`. `cancel` trên job đã xong là
  no-op trả `done`.
- **Khóa**: journal được bảo vệ bằng lock tiến trình `SafeStore`; lượt chạy chồng lấn cùng đích
  trả lỗi `BUSY` thay vì ghi hai lần.
- **Enqueue staged**: `add` ghi journal hoàn chỉnh vào thư mục riêng `.enqueue-<id>` (`0700`)
  và rename vào chỗ dưới khóa chỉ mục queue, nên crash không bao giờ để job lộ một phần. ID trùng
  là `COLLISION`.

## 4. Enqueue bị gián đoạn và khôi phục journal cục bộ

Nếu enqueue bị gián đoạn trước khi rename, thư mục staging `.enqueue-<id>` bị `list` và bộ đếm
dung lượng bỏ qua, trong khi thư mục job hỏng cuối cùng báo lỗi ồn ào thay vì biến mất im lặng.
Kiểm `gft queue list --queue-dir ./queue` trước khi thêm lại sau lỗi I/O.

Khi truyền tải lỗi hoặc `SIGINT`, job ghi `interrupted` hoặc `failed` best-effort và yêu cầu
`--resume` tường minh (`gft queue drain --resume` hoặc `gft queue run JOB_ID --resume`) với
token tài khoản đã bind. `--resume` không bao giờ vượt qua OS lock đang hoạt động.

Không bao giờ tự xóa `state.part.json` / `state.sqlite3` để ép upload mới: điều đó sẽ nhân bản
mọi file đã tải lên. Nếu có bản trùng từ xa, hãy kiểm tra bằng
`gft dedup FOLDER_ID --recursive --json` và prune bằng
`gft dedup FOLDER_ID --recursive --apply --yes --json`.

## 5. Khóa runtime và `gft clean-locks`

```bash
gft clean-locks --json
gft clean-locks ./downloads --json
```

Trên hệ thống POSIX có hỗ trợ `O_NOFOLLOW` và `dir_fd`, khóa đích là file advisory không rác
trong `{tempdir}/gft-locks-{uid}` (`0700`), tên
`{st_dev:x}-{st_ino:x}-{sha256(leaf)[:24]}.lock` (`0600`), nên thư mục tải xuống luôn sạch.
`gft clean-locks [DIRECTORY]` xóa file khóa runtime không còn giữ cùng mọi file `.gft-lock-*`
legacy dưới đích tùy chọn và trả `{removed, busy, paths}`; khóa vẫn còn giữ được đếm là `busy`
và được để nguyên.

`gft cleanup` hoàn tất cùng công việc vệ sinh trạng thái cục bộ: xem trước (và xóa khi có `--apply`) thư mục tạm
`gft-download-check-*` mồ côi (`--older-than`, mặc định `24h`) cùng nhật ký resume `pack-upload` cũ
trong `$XDG_STATE_HOME/gofile-tool` (`--resume-older-than`, mặc định `30d`), báo trong khoá
`resume_journals`. `journal.jsonl` telemetry, file khóa và symlink không bao giờ là ứng viên, và
không xóa gì khi thiếu `--apply`.

## 6. Download kiểm chứng tạm (`gft check` / `gft ck`)

```bash
# Xem trước plan offline (không mạng):
gft check links.txt -n --json
# Download kiểm chứng thật dưới shared byte budget:
gft check links.txt -x --budget 20GiB -j 8 -w 16 --token-file ./owner.token --auth-mode quickjs
# Dùng profile đã lưu (xem cli-workflows):
gft check -p weekly -x
```

`gft check` đọc tới `1.000.000` code/URL từ danh sách UTF-8 (hoặc một profile), tải nội dung
được ủy quyền, kiểm chứng nó, rồi chỉ xóa payload tạm của đúng lượt chạy này. Không có gì được
tải khi thiếu `-x/--execute`, và thực thi còn yêu cầu byte budget tường minh hoặc `--unlimited`;
`-n/--dry-run` ghi đè cờ execute đã truyền trước. `-b/--budget` (alias `--max-bytes`) là trần
payload được admit dùng chung và `-U/--unlimited` chủ động chấp nhận không trần. `-j/--jobs`
là `1..256` link đồng thời, `-w/--workers` là `1..1024` file song song mỗi link, và
`jobs * workers` phải `<= 4096`. `--continue-on-error` và `--fail-fast` chọn hành vi sau khi
một đích bị lỗi, `--forward` giữ thứ tự đầu vào, `--offset N` bỏ qua N đích duy nhất đầu tiên, và
`--take N` xử lý tối đa N đích duy nhất sau offset. Lệnh phát envelope JSON v1 với
`command: "check"`; entry point độc lập `gft-check-downloads` là cùng chương trình.
Không có bảo đảm giữ lại payload tạm nào sau lượt chạy.

## 7. Dashboard journal chỉ-đọc (`gft webui`)

```bash
# Console loopback với cổng ngẫu nhiên và token riêng từng tiến trình:
gft webui --root ~/.local/state/gofile-tool
# Cổng cố định, thoát sau request thành công đầu tiên (dùng cho smoke check):
gft webui --root ./state --port 8787 --once
# Cùng phép tra cứu nhưng bằng JSON, không mở trình duyệt:
gft history ./big.iso --root ./state --json
```

`gft webui` phục vụ `/` (khung công khai, không kèm dữ liệu), `/api/health`, `/api/jobs` và
`/api/history`; mọi lời gọi `/api/*` cần header `X-GFT-Token` in ra lúc khởi động, nên một tab
trình duyệt đang mở không tự đọc được journal. Console **không** ghi, sửa hay xóa gì — nó chỉ hiển
thị những gì `gft job-status`, `gft job-reconcile` và `gft history` đã báo. Bind địa chỉ không phải
loopback cần `--allow-remote` kèm `GFT_WEB_TOKEN` đủ mạnh, bind wildcard vẫn bị từ chối; hãy đặt sau
reverse proxy TLS, đừng mở trực tiếp ra internet.

## 8. Xác minh phát hành và triển khai

Hãy kiểm chứng OS đích, quyền filesystem, các extra tùy chọn (`quickjs`, `crypto`, `browser`,
`mcp`, `http2`, `zstd`, `keyring`) và profile seccomp container trước khi chạy production không
người. Xem [releasing](../development/releasing.md) và [verification](../development/verification.md).
