# CLI workflows: hiệu năng cao, đồng bộ, streaming, mã hóa, sao lưu và vận hành (`0.2.8`)

Hướng dẫn sử dụng CLI cho phiên bản **`0.2.8`**. [CLI reference](../reference/cli.md) · [Catalog sinh từ parser](../reference/cli-options.md) · [Automation contract](../reference/automation-contract.md).

Mọi ví dụ dùng `--json` khi cần kết quả máy đọc được; bỏ `--json` để xem bảng Rich trên terminal. Không có ví dụ nào truyền token thô trên dòng lệnh.

## 1. Khám phá toàn bộ hệ thống lệnh offline

```bash
gft commands --group transfer
gft commands --group manage
gft commands --search archive --json
gft examples sync
gft help stream-upload
gft help skill
```

`commands` và `examples` chạy `100%` offline (`data.network_access` là `false`), không khởi tạo client mạng hay tài khoản. `gft commands --json` trả về `75` lệnh trong danh mục; `gft commands --count` chỉ in số lệnh khớp bộ lọc; `gft examples` kèm một ví dụ chạy được cho từng lệnh.

| Nhóm | Các lệnh trong `0.2.8` |
|---|---|
| `transfer` | `download` (`dl`, `d`), `upload` (`up`, `u`), `sync`, `watch` (`wt`), `repo` (`rp`), `pack-upload` (`pu`), `pack-download` (`pd`), `archive-upload` (`au`), `archive-download` (`ad`), `archive-extract` (`ae`), `stream-upload` (`su`), `stream-download` (`sd`), `git-lfs`, `batch`, `queue` (`q`), `check` (`ck`) |
| `inspect` | `info` (`i`, `ls`), `tree`, `links`, `pack-inspect` (`pi`), `verify`, `quota`, `tui` |
| `account` | `guest`, `login`, `register`, `account`, `servers` |
| `manage` | `mkdir`, `rename`, `set`, `copy`, `clone` (`cl`), `move`, `import`, `search`, `dedup` (`dd`), `lifecycle` (`lc`), `public`, `delete` (`rm`), `restore`, `empty-recycle` |
| `links` | `direct-link`, `update-link`, `delete-link`, `serve` (`sv`) |
| `crypto` | `encrypt` (`enc`), `decrypt` (`dec`), `keygen` (`kg`), `sign`, `verify-sig` |
| `local` | `doctor`, `job-status`, `job-reconcile` (`reconcile`), `clean-locks`, `history`, `state`, `webui` (`ui`), `cleanup`, `skill` (`sk`), `plugin`, `schema`, `completion`, `profile` (`pf`, `config`, `profiles`), `commands`, `examples`, `version`, `env`, `support-bundle`, `mcp`, `link-info`, `update-check` |
| `legacy` | `stop-tor` (chỉ trả thông báo tương thích, không quản lý Tor) |

Parser còn nhận mười một lệnh mở rộng không có trong bảng trên: `daemon`, `cache`, `backup-run` (`bj`), `backup-drill` (`bd`), `schedule` (`sch`), `schedule-recipe`, `plugin-list`, `controlplane-user-add`, `audit-verify`, `envelope-encrypt` (`encm`), `envelope-decrypt` (`decm`). Xem [mục 8](#8-backup-job-storage-plugin-control-plane-envelope-và-web-console).

Mỗi trang help đều có phần mô tả, đúng các option của lệnh và một dòng `Example:` copy-paste được: `77` lệnh trong registry cộng chín lệnh front-end (`check`, `profile`, `queue`, `skill`, `plugin`, `mcp`, `commands`, `examples`, `state`). `gft help` thích ứng với terminal đang hiển thị - dưới `72` cột thì mỗi invocation xuống dòng riêng và phần chữ thụt vào dưới, các mục cách nhau một dòng trống, còn dòng văn xuôi dài hơn bề rộng terminal sẽ được ngắt theo từ. Dòng `Example` không bao giờ bị ngắt, nên luôn dán lại vào shell được.

## 2. Xác thực QuickJS không cần trình duyệt & Multi-Account Token Pool

```bash
# Tạo guest token, yêu cầu sign-in link email và đăng nhập token có sẵn:
gft guest --export-token ./acc1.token --json
gft guest --export-token ./acc2.token --json
gft register --email you@example.com --json  # gửi link; không xuất token
# Đăng nhập nhiều tài khoản vào pool (0600):
gft login --token-file ./owner.token --export-token ./owner.copy.token --json
# Kiểm tra hạn ngạch gộp (dung lượng + ipTraffic trượt 30 ngày):
gft quota --token-pool ./pool.tokens --auth-mode quickjs --json
```

- `--auth-mode quickjs` (hoặc `auto`): thực thi `wt.obf.js` trong sandbox nhúng QuickJS (`64 MiB` RAM, `8 MiB` trần script; thực thi script ~80 ms, lần gọi đầu ~210 ms gồm tải `wt.obf.js`, token được cache tối đa 10 phút trong tiến trình), không cần Chromium cùng các thư viện X11/GTK trên server/container.
- `--token-pool FILE`: tự động xoay sang token tiếp theo an toàn đa luồng ngay khi một token chạm giới hạn HTTP `429 RATE_LIMIT`. File pool phải là file thường `0600`, tối đa `1 MiB` và `10.000` token.
- `--token-file FILE` (một token, `0600`), `--token-keyring service:account` (OS keyring, cần extra `[keyring]`), `--token-stdin` (một dòng ASCII, không dùng được với các lệnh đọc `stdin`/`stdout`), hoặc biến môi trường `GOFILE_TOKEN`. Chỉ dùng một trong `--token-file`, `--token-pool`, `--token-keyring` (truyền nhiều nguồn là `INVALID_INPUT`); `--token-stdin` không kết hợp được với `--token-file`, `--token-pool`, `--token-keyring` hay `GOFILE_TOKEN`; `GOFILE_TOKEN` chỉ được dùng khi không có nguồn tường minh nào.
- `--export-token FILE` là **create-only** (`0600` trên POSIX); dùng `--force` để ghi đè. Guest `upload`, `archive-upload` và `stream-upload` bắt buộc có `--export-token` để giữ credential quản lý. Với `upload --dry-run`, cờ này bị bỏ qua kèm cảnh báo vì việc lập kế hoạch không tạo credential.
- `gft guest` luôn tạo tài khoản guest mới bất kể token sẵn có trong môi trường; `gft login` xác minh token hiện có rồi lưu vào file riêng. `gft register --email` yêu cầu gửi sign-in link; nếu response mơ hồ, client không tự replay, hãy kiểm tra mailbox và tránh gửi lại mù.

## 3. Truyền tải tốc độ tối đa, UNIX Pipes, Archive mã hóa & Zero-Disk Pack

```bash
# 1. Tải song song nhiều file + chia mảnh HTTP Range (os.pwrite) trên từng file lớn:
gft dl CONTENT_ID -o ./downloads -w 32 --segments 16 --resume-segments --auth-mode quickjs --token-pool ./pool.tokens --json

# 2. Stream trực tiếp từ ống dẫn UNIX (0 byte đĩa tạm) kèm đối chiếu SHA-256 + MD5:
tar -czf - ./logs | gft stream-upload --name logs.tar.gz --folder-id FOLDER_ID --upload-region fastest --token-file ./acc1.token --auth-mode quickjs --json
gft stream-download CONTENT_ID --token-file ./acc1.token --auth-mode quickjs > ./logs.tar.gz

# 3. Gom thư mục thành .tar.gz + mã hóa AES-256-GCM (GFTENC01) + giải nén SafeTarExtractor:
GFT_KEY='passphrase' gft archive-upload ./src --folder-id FOLDER_ID --key-env GFT_KEY --token-file ./acc1.token --auth-mode quickjs --json
GFT_KEY='passphrase' gft archive-download CONTENT_ID -o ./restored --key-env GFT_KEY --token-file ./acc1.token --auth-mode quickjs --json

# 4. Cắt/ghép file cực lớn không tạo file tạm (_SliceStream; số mảnh = ceil(kích thước / --chunk-size)):
gft pack-upload ./vm.raw --chunk-size 64MiB -w 16 --parity-shards 4 --folder-id FOLDER_ID --token-file ./acc1.token --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored_vm -w 16 --segments 8 --direct-unpack --token-file ./acc1.token --auth-mode quickjs --json
gft pack-inspect CONTENT_ID --verify-pubkey 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef --token-file ./acc1.token --auth-mode quickjs --json

# 5. Trích xuất đúng một file từ archive .tar + .gftidx.json qua HTTP Range (không tải toàn bộ):
gft archive-upload ./src --folder-id FOLDER_ID --archive-compression none --token-file ./acc1.token --auth-mode quickjs --json
gft archive-extract FOLDER_ID --member docs/report.pdf -o ./extracted --token-file ./acc1.token --auth-mode quickjs --json
```

- `--segments 1..128` chỉ có tác dụng với file `>= 2 MiB` (mỗi segment `>= 1 MiB`; file nhỏ hơn được tải bằng một luồng duy nhất); `--resume-segments` lưu bitmap `.part.gftseg` để tiếp tục sau gián đoạn.
- `--limit-rate 20MiB/s` (bí danh `--rate`) giới hạn băng thông tổng; `--adaptive-rate` bật pacing AIMD.
- `--strict` biến tên từ xa không an toàn thành lỗi `UNSAFE_PATH` thay vì bỏ qua kèm cảnh báo.
- `--no-verify` chỉ kiểm tra kích thước; mặc định kiểm tra hash. `--verify` ghi đè lựa chọn của profile.
- `archive-upload --archive-compression none` (không mã hóa) công bố thêm chỉ mục `.gftidx.json` để `archive-extract` đọc một thành viên qua HTTP `Range`; `zstd` cần extra `[zstd]`.
- `pack-upload --parity-shards 0..64` thêm mảnh parity Reed-Solomon GF(2^8); `pack-inspect` báo số mảnh còn nguyên, mảnh thiếu và khả năng tự phục hồi mà không tải dữ liệu.
- `gft public CONTENT_ID` cập nhật thuộc tính public của nội dung được chọn; quyền đọc thực tế do server quyết định và có thể chịu ảnh hưởng từ thư mục cha. Trước khi dựa vào quyền riêng tư của file con trong thư mục public, hãy thử với thư mục dùng riêng và tài khoản đọc độc lập. Audit này không chạy kiểm thử visibility trực tiếp.

## 4. Đồng bộ 4 chế độ (`sync`), `watch`, chống trùng (`dedup`), Cloud Clone (`clone`) & `lifecycle`

```bash
# Đẩy file mới/thay đổi lên Gofile (mặc định push):
gft sync ./dataset --folder-id FOLDER_ID -w 16 --auth-mode quickjs --token-file ./acc1.token --json
# Kéo thay đổi từ Gofile về thư mục cục bộ (TARGET là mã nội dung, -o là thư mục đích):
gft sync CONTENT_ID -o ./dataset --pull -w 16 --auth-mode quickjs --token-file ./acc1.token --json
# Đồng bộ gương (xóa file dư phía xa không còn ở local — bắt buộc --yes):
gft sync ./dataset --folder-id FOLDER_ID --mirror --yes -w 16 --auth-mode quickjs --token-file ./acc1.token --json
# Hợp nhất hai chiều không phá hủy:
gft sync ./dataset --folder-id FOLDER_ID --bidirectional -w 16 --auth-mode quickjs --token-file ./acc1.token --json

# Theo dõi thư mục và đẩy gia tăng (mặc định 1 chu kỳ; 0 = chạy liên tục):
gft watch ./dataset --folder-id FOLDER_ID --watch-interval 5 --max-cycles 0 --hash-cache ./dataset.hash.sqlite3 --token-file ./acc1.token --auth-mode quickjs --json

# Kiểm toán và xóa các bản sao trùng (size, md5) trong thư mục sở hữu:
gft dedup FOLDER_ID --recursive --auth-mode quickjs --token-file ./acc1.token --json
gft dedup FOLDER_ID --recursive --apply --yes --auth-mode quickjs --token-file ./acc1.token --json

# Sao chép phía máy chủ từ mã chia sẻ công khai vào thư mục sở hữu (0 byte băng thông local):
gft clone SHARE_CODE --destination FOLDER_ID --auth-mode quickjs --token-file ./acc1.token --json

# Vòng đời nội dung: kiểm toán hết hạn, gia hạn, chữa lành từ bản sao cục bộ:
gft lifecycle FOLDER_ID --lifecycle-action audit --warn-days 14 --token-file ./acc1.token --auth-mode quickjs --json
gft lifecycle FOLDER_ID --lifecycle-action keepalive --extend-days 30 --yes --token-file ./acc1.token --auth-mode quickjs --json
gft lifecycle ./dataset --lifecycle-action heal --folder-id FOLDER_ID --token-file ./acc1.token --auth-mode quickjs --json
```

- `sync --pull` nhận mã nội dung từ xa làm `TARGET` và không dùng `--folder-id`; `--mirror` chỉ áp dụng cho push và cần `--yes` (trừ khi `--dry-run`). `--bidirectional` cần `--folder-id` và không kết hợp được với `--pull` hay `--mirror`.
- `--hash-cache FILE` là cache SQLite `(device, inode, size, mtime_ns)` dùng chung cho `sync`, `watch` và `lifecycle`.
- Push tái upload file thay đổi rồi xóa bản sao cũ phía xa, nên mỗi đường dẫn cục bộ chỉ còn một đối tượng từ xa; pull gặp nhiều đối tượng cùng đường dẫn sẽ tải bản mới nhất và cảnh báo về các bản cũ.
- `lifecycle heal` đẩy lại từ bản sao cục bộ những file bị thiếu hoặc khác nội dung phía xa và không xóa file chỉ có trên xa (không dùng `--mirror`); `keepalive` thay đổi thời điểm hết hạn nên cần `--yes`.

## 5. Upload quy mô 10 triệu file (SQLite WAL), Hàng đợi `gft queue` & `gft check`

```bash
# Upload đệ quy quy mô lớn với SQLite WAL O(1) và đối soát tự động sau sự cố:
gft upload ./lake --recursive --folder-id FOLDER_ID --job-dir ./lake.job --journal-backend sqlite --upload-workers 32 --auth-mode quickjs --token-file ./acc1.token --json
gft job-status --job-dir ./lake.job --json
gft job-status --job-dir ./lake.job --summary --json
gft job-reconcile --job-dir ./lake.job --apply --auth-mode quickjs --token-file ./acc1.token --json

# Hàng đợi tải xuống bền vững chạy song song nhiều job:
gft queue add CONTENT_ID --queue-dir ./queue --out ./downloads --workers 16
gft queue list --queue-dir ./queue
gft queue drain --queue-dir ./queue --jobs 8 --token-file ./acc1.token --auth-mode quickjs

# Kiểm chứng tải tạm hàng loạt (tới 256 link × 1024 worker, tích <= 4096):
gft ck links.txt -x --token-file ./acc1.token --budget 20GiB -j 8 -w 16 --auth-mode quickjs
```

- `--journal-backend json` (mặc định, `state.part.json` `<= 512 MiB`) hoặc `sqlite` (`state.sqlite3`, giao dịch WAL tăng dần O(1)). `--resume` tiếp tục job sau khi xác minh các file đã hoàn tất; `job-reconcile` giải quyết bản ghi `inflight` chưa rõ kết quả, và chỉ khi có `--apply` mới sao lưu journal có dấu thời gian (khóa kết quả `backup`) trước khi xóa `inflight`.
- `job-status` trả về toàn bộ snapshot đã giải mã (`directories`, `files`, `inflight`); `--summary` chỉ trả `directory_count`, `file_count`, `states` (số file theo trạng thái) và `inflight`, nên journal SQLite hàng triệu file vẫn xem được mà không đọc dòng file nào.
- `gft queue` in envelope v1 và nhận `--json`; payload của action nằm ở `data.result` cùng `data.action` và `data.queue_schema_version: 1`; terminal không có `--json` sẽ hiện bảng. Các tùy chọn thực thi chỉ hợp lệ với `run`, `drain` hoặc `worker` (worker không nhận `--resume`); `run` chạy đúng một job, `drain --jobs 1..128` chạy song song. Job thất bại trả `PARTIAL_FAILURE`. Worker foreground xử lý job tuần tự cho tới khi được dừng.
- `gft check` chỉ tải thật khi có `-x/--execute`; `-n/--dry-run` xem trước offline. `-b/--budget` (bí danh `--max-bytes`) đặt trần dung lượng, `-U/--unlimited` bỏ trần, `--continue-on-error` / `--fail-fast` điều khiển khi một link lỗi, `--offset N` bỏ qua N mục tiêu đầu.

## 6. Kho sao lưu FastCDC (`repo`), Git LFS & Gateway cục bộ (`serve`)

```bash
# Khởi tạo kho (có --key-env = kho mã hóa), sao lưu, liệt kê, kiểm tra, khôi phục:
gft repo FOLDER_ID --repo-action init --token-file ./acc1.token --auth-mode quickjs --json
gft repo ./dataset --repo-action backup --folder-id FOLDER_ID --tag nightly -w 16 --token-file ./acc1.token --auth-mode quickjs --json
gft repo FOLDER_ID --repo-action snapshots --token-file ./acc1.token --auth-mode quickjs --json
gft repo FOLDER_ID --repo-action check --token-file ./acc1.token --auth-mode quickjs --json
gft repo FOLDER_ID --repo-action restore --snapshot-id latest -o ./restored -w 16 --token-file ./acc1.token --auth-mode quickjs --json

# In đoạn cấu hình Git LFS cho custom transfer agent:
gft git-lfs FOLDER_ID --lfs-mode config --token-file ./acc1.token --auth-mode quickjs --json

# Gateway cục bộ HTTP 206 Range / WebDAV / S3:
gft serve CONTENT_ID --protocol http --bind-host 127.0.0.1 --port 8080 --gateway-auth-env GFT_GATEWAY_SECRET --token-file ./acc1.token --auth-mode quickjs
gft serve CONTENT_ID --protocol s3 --bucket gofile --port 9000 --serve-requests -1 --token-file ./acc1.token --auth-mode quickjs --json
gft serve CONTENT_ID --protocol webdav --mount /mnt/gofile --rclone-arg=--dir-cache-time=30s --token-file ./acc1.token --auth-mode quickjs
```

- `repo` mặc định `--repo-action snapshots`; `backup` cần cả `SOURCE_DIR` và `--folder-id`; kết quả `backup` gồm `ok`, `snapshot_id`, `tag`, `encrypted`, `signed`, `file_count`, `total_bytes`, `uploaded_chunks`, `uploaded_plain_bytes`, `deduped_chunks`, `dedup_saved_bytes`. `init` với `--key-env` tạo kho mã hóa, kho đó sau này yêu cầu `--key-env` cho `backup`, `snapshots`, `restore` và `check` (thiếu thì `AUTH_REQUIRED`); kho không mã hóa từ chối passphrase (`INVALID_INPUT`). `--sign-key-env` ký snapshot, `--verify-pubkey` xác minh khi khôi phục, `--prune --yes` xóa khối mồ côi.
- `serve --mount DIR`: chạy gateway WebDAV trong một luồng nền và chạy
  `rclone mount :webdav: DIR --webdav-url <endpoint>/ --vfs-cache-mode writes` ở foreground, nên nội dung của bạn hiện ra
  như một thư mục cục bộ mà không cần tự viết filesystem — Gofile chỉ trả link tải có chữ ký và hết hạn, không có rename
  hay ghi ngẫu nhiên, đúng những gì tầng VFS của rclone đã mô hình hóa. Cần `rclone` trong `PATH` (thiếu thì
  `MOUNT_UNAVAILABLE`), chỉ dùng với `--protocol webdav`, thư mục phải là đường dẫn tuyệt đối đã tồn tại và không phải
  symlink (`UNSAFE_PATH`), và không kết hợp được với `--serve-requests`; khi rclone thoát, gateway tắt theo và lệnh trả
  về `rclone_exit`. `--rclone-arg` thêm cờ vào argv của rclone (lặp lại được), `--dry-run` in đúng argv đó mà không mount.
- `serve --serve-requests N`: `0` phục vụ liên tục, `-1` chỉ thử bind rồi thoát, `N > 0` phục vụ đúng N request. `--port 0` chọn cổng tạm. `--gateway-auth-env` chứa secret Bearer/Basic, hoặc `ACCESS_KEY:SECRET_KEY` cho S3.

## 7. Mã hóa, khóa bất đối xứng, chữ ký số và envelope nhiều người nhận

```bash
# Mã hóa cục bộ (GFTENC01 = PBKDF2; GFTENC02 = Argon2id hoặc người nhận X25519):
GFT_KEY='passphrase' gft encrypt ./report.pdf -o ./report.pdf.gftenc --key-env GFT_KEY --json
GFT_KEY='passphrase' gft encrypt ./report.pdf -o ./report.pdf.gftenc --key-env GFT_KEY --kdf argon2id --encrypt-filenames --json
GFT_KEY='passphrase' gft decrypt ./report.pdf.gftenc -o ./report.pdf --key-env GFT_KEY --json

# Sinh khóa, ký manifest, xác minh:
gft keygen --key-type ed25519 -o ./signing.json --json
gft keygen --key-type x25519 -o ./recipient.json --json
GFT_SIGN_KEY='<private hex>' gft sign ./manifest.json --sign-key-env GFT_SIGN_KEY -o ./manifest.signed.json --force --json
gft verify-sig ./manifest.signed.json --verify-pubkey 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef --json

# Envelope GFTENC03 cho nhiều passphrase và nhiều người nhận X25519:
GFT_KEY='passphrase' gft envelope-encrypt ./report.pdf -o ./report.pdf.gftenc03 --key-env GFT_KEY --recipient 0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef --json
GFT_KEY='passphrase' gft envelope-decrypt ./report.pdf.gftenc03 -o ./report.pdf --key-env GFT_KEY --json
```

- `encrypt` / `decrypt` yêu cầu `-o FILE` tường minh và từ chối đích đã tồn tại (`COLLISION`). `GFTENC01` dùng PBKDF2-HMAC-SHA256 (`200.000` vòng lặp); `GFTENC02` thêm Argon2id (`--kdf argon2id`) hoặc người nhận X25519 (`--recipient-pubkey`). `--encrypt-filenames` mã hóa tất định **tên file đầu ra** thành `gftn_…` và cần `--key-env`.
- `keygen -o FILE` lưu một đối tượng JSON (`algorithm`, `public_key`, `private_key`), không phải hex thô. Khóa riêng chỉ nên đi qua biến môi trường (`--sign-key-env`, `--identity-key-env`).
- Mọi giá trị `--verify-pubkey`, `--recipient` và `--recipient-pubkey` đều dài đúng 64 ký tự hex (32 byte), đúng dạng `public_key` mà `gft keygen` in ra; giá trị ngắn hơn là `INVALID_INPUT`. Chuỗi lặp trong ví dụ chỉ là placeholder.
- `envelope-encrypt` nhận `--key-env`, `--passphrase-env` (lặp lại) và `--recipient HEX` (lặp lại); khi bỏ `-o`, đầu ra mặc định là `<input>.gftenc03`. `envelope-decrypt` chỉ cần một passphrase hoặc một khóa riêng; đầu ra mặc định `<input>.plain`.

## 8. Backup job, storage plugin, control plane, envelope và web console

```bash
# Job sao lưu khai báo (JSON, hoặc TOML trên Python 3.11+ / có tomli):
gft backup-run ./nightly.json --token-file ./acc1.token --auth-mode quickjs --json
gft backup-drill ./nightly.json -o ./drill --token-file ./acc1.token --auth-mode quickjs --json
gft schedule ./nightly.json --once --token-file ./acc1.token --auth-mode quickjs --json

# Plugin lưu trữ, control plane RBAC và kiểm toán chuỗi hash:
gft plugin-list --json
gft controlplane-user-add alice --role operator --audit-log ./audit.jsonl --json
gft audit-verify ./audit.jsonl --json

# Web console cục bộ chỉ đọc (token từ GFT_WEB_TOKEN hoặc sinh mỗi tiến trình):
gft webui --once --json
```

- Job spec gồm `name`, `source`, `folder_id` (bắt buộc), `compression` (`gz`, `zst`, `xz`, `none`), `schedule` (`30s`, `5m`, `2h`, `1d` hoặc số giây), `include`, `exclude`, `min_size`, `max_size`, `max_files`, `retention`, `verify`, `storage` (`gofile`, `local`, `s3`, `sftp`, `webdav` hoặc plugin đã đăng ký) và `storage_options`. Trường lạ bị từ chối bằng `SCHEMA_ERROR`; credential không bao giờ nằm trong spec.
- `backup-drill` khôi phục bản sao mới nhất vào thư mục cô lập và so sánh từng file bằng SHA-256; nó không bao giờ ghi đè thư mục nguồn. `schedule` chạy theo `schedule` của spec: `--once` chạy đúng một lần, `--max-cycles N` giới hạn số chu kỳ (`0` = liên tục).
- `controlplane-user-add` in token một lần và chỉ lưu digest SHA-256; `audit-verify` trả `INTEGRITY_ERROR` khi chuỗi hash đứt. `webui` chỉ bind loopback trừ khi có `--allow-remote` cùng `GFT_WEB_TOKEN` mạnh; wildcard luôn bị từ chối.
- Web console là dashboard chỉ-đọc trên cây journal: `/api/jobs` tổng hợp mọi journal job dưới `--root` (số lượng theo state, backend, thời điểm sửa) và `/api/history?size=&sha256=&md5=` trả lời đúng truy vấn như `gft history`. Cả hai đều cần header token, bản thân shell không mang dữ liệu, và không phần nào của console ghi, sửa hay xóa journal.

### Lệnh lặp lại không cần job spec (`gft schedule-recipe`)

```bash
# Kiểm tra sức khỏe hằng ngày lúc 03:00 bằng systemd timer cho user (in service + timer dạng JSON):
gft schedule-recipe doctor --json | jq -r '.data.units[] | "\(.filename)\n\(.content)"'

# Xả hàng đợi mỗi 10 phút bằng launchd agent:
gft schedule-recipe queue-drain --platform launchd --every 10m --json

# Đồng bộ mirror mỗi 15 phút bằng Windows scheduled task:
gft schedule-recipe sync-mirror --platform windows --every 15m \
  --folder-id FOLDER_ID --local-dir /srv/mirror --json

# Cho chính daemon chạy dưới supervisor (một service sống lâu, tự khởi động lại khi lỗi):
gft schedule-recipe daemon --config-file /etc/gofile-tool/daemon.json --json
```

- `schedule-recipe` sinh file unit kèm đúng các bước cài và không giữ state — service manager của bạn giữ lịch sau đó. Mỗi recipe nhúng một dòng lệnh `gft` có thật, nên không thể xếp lịch một lệnh hỏng.
- Recipes: `doctor` (mặc định `03:00` hằng ngày), `queue-drain` (mỗi `5m`), `sync-mirror` (mỗi `15m`; cần `--folder-id` và `--local-dir`), và `daemon` (một tiến trình sống lâu `gft daemon run --config-file FILE`). Đổi bằng `--every DURATION` hoặc `--at HH:MM` (loại trừ nhau); `--unit-name` đổi tên unit.
- `daemon` là recipe service duy nhất: bắt buộc `--config-file` (`gft daemon run` không có config bị từ chối) và từ chối `--every`/`--at`, vì daemon tự giữ interval của từng job. Nó sinh `Type=simple` với `Restart=always`/`RestartSec=5s` và `KillSignal=SIGTERM` trên systemd, `RunAtLoad`/`KeepAlive` trên launchd, và task `/sc onstart /rl highest` trên Windows. `~` trong đường dẫn config được mở rộng sẵn; trong unit đã sinh hãy dùng đường dẫn tuyệt đối.
- Nền tảng: `systemd` (mặc định; `.service` + `.timer`, `systemctl --user enable --now`), `launchd` (plist vào `~/Library/LaunchAgents/`), `windows` (`schtasks /create` trong một file `.cmd`).

### File này đã upload chưa? (`gft history`)

Journal của job vốn đã ghi content id từ xa và digest của từng file đã upload, nhưng chỉ một journal mỗi lần. `gft history` join tất cả theo kiểu chỉ-đọc, nên khi chạy lại, dựng lại mirror hay kiểm toán đều trả lời được "byte này đã đi đâu" mà không phải upload lại:

```bash
# Băm một file cục bộ rồi tra trên mọi journal dưới state root:
gft history ./big.iso --root ~/.local/state/gofile-tool --json

# Tra trực tiếp khi file đã mất nhưng còn biết digest:
gft history --root /srv/gft/jobs --size 4718592 --sha256 HEX --limit 5 --json
```

- Journal SQLite được mở `mode=ro`, snapshot JSON chỉ được giải mã; lệnh không bao giờ lấy writer lock, không sửa và không xóa gì.
- Bước quét dừng ở độ sâu `4`, bỏ qua thư mục vendor (`node_modules`, `.venv`, `__pycache__`, ...) và từ chối journal là symlink; journal hỏng, bị khóa hoặc lạ được liệt kê trong `journals_skipped` kèm lý do thay vì làm hỏng truy vấn.
- Mỗi kết quả mang đường dẫn journal, backend, `path` tương đối trong job, `state`, `file_id`, cả hai digest, `size` và thời điểm sửa journal, journal mới nhất trước.

### Máy này đang giữ gì trước khi tôi chạy lệnh? (`gft state`)

`gft state` là câu trả lời chỉ-đọc cho câu hỏi "`cleanup`, `queue drain`, `cache` hay `clean-locks` sẽ chạm vào cái gì?". Lệnh không mở client, không đọc token và không tạo gì — trên máy mới mọi root đều hiện `missing` thay vì lỗi:

```bash
gft state --format plain                            # bảng: kind, entries, bytes, path
gft state --queue-dir ./queue --job-dir ./jobs --json
```

- Các root: journal job upload (`--job-dir`, mặc định `$XDG_STATE_HOME/gofile-tool/jobs`), hàng đợi download bền (`--queue-dir`, chỉ liệt kê khi được nêu), thư mục khóa (`--lock-dir`, mặc định là thư mục `download-checks` trong cache), cache blob (`--cache-dir`, mặc định `$XDG_CACHE_HOME/gofile-tool/blobs`), file profiles, allowlist plugin và file policy.
- Mỗi root báo `exists`, `entries`, `bytes`, `newest` (epoch của file mới nhất), `symlinks` (đếm nhưng không đi theo) và `truncated`. Khối `totals` cộng thêm `roots`, `missing`, `entries`, `bytes` và `truncated`.
- Lần duyệt dừng ở `MAX_ENTRIES` (`200.000`) mỗi root, nên một `--job-dir $HOME` nhầm không thể biến việc kiểm kê thành quét cả ổ đĩa; lần duyệt bị chặn ghi `truncated: true` thay vì báo số thiếu như thể đã đủ.
- Root là symlink được báo `symlink: true` với 0 mục: `gft state` không bao giờ đi theo link ra khỏi thư mục bạn chỉ định.

### Một tiến trình, nhiều lịch (`gft daemon`)

Lưu nội dung sau thành `daemon.json` — mỗi job là một dòng lệnh chính xác kèm interval:

```json
{
  "version": 1,
  "jobs": [
    {"name": "mirror", "command": ["gft", "sync", "--mirror", "--folder-id", "FID", "/srv/mirror"], "interval": "15m", "timeout": "30m"},
    {"name": "drain",  "command": ["gft", "queue", "drain"], "interval": "5m"},
    {"name": "check",  "command": ["gft", "doctor", "--local"], "interval": "1d"}
  ]
}
```

```bash
gft daemon run --config-file ./daemon.json --json     # SIGTERM dừng êm sau lượt hiện tại
gft daemon status --json                              # tổng cộng + số lượt/lỗi/entry cuối mỗi job
```

- `gft daemon` dùng lại scheduler khai báo: một vòng lặp, mỗi job đến hạn chạy như subprocess với `timeout` tùy chọn, mỗi lượt ghi một dòng vào `$XDG_STATE_HOME/gofile-tool/daemon/journal.jsonl` (đổi gốc bằng `XDG_STATE_HOME`). Lệnh `gft ...` được giải qua interpreter đang chạy nên daemon không cần `PATH` chứa `gft`.
- Daemon ghi log ra stderr/journald và journal kết quả — không quản lý process, không tự sinh service file, còn `status` chỉ đọc journal thuần. Dùng `gft schedule-recipe daemon --config-file FILE` để có unit chạy dưới supervisor, hoặc `schedule-recipe` thường khi bạn thích mỗi lệnh một timer riêng.
- Config nhận `.json` hoặc `.toml` (`version: 1`, `jobs` khác rỗng, `name` trùng lặp bị từ chối, `command` là argv khác rỗng, `interval` dạng `30s`/`5m`/`2h`/`1d`, `timeout` tùy chọn); trường lạ lỗi `SCHEMA_ERROR`.

## 9. Giao diện terminal, Profiles (`16 MiB`) và Agent Skill (`gft skill`)

```bash
gft commands --format rich --theme violet --width 120 --rows 30 --compact
gft profile init
gft profile validate
gft profile resolve fast --json
gft -p fast download CONTENT_ID -o ./downloads
gft skill check --json
gft skill install -o ~/.claude/skills --json
gft doctor --local --json
```

| Điều khiển | Hợp đồng (`0.2.8`) |
|---|---|
| `--theme cyan/violet/ocean/mono` | Bảng màu nhấn cố định; `mono` tắt màu |
| `--width 40..1000` | Độ rộng output Rich, mặc định tự dò theo terminal |
| `--rows 1..100000` | Trần số hàng bảng Rich (mặc định 50); không bao giờ cắt `--json` hay `plain` |
| `--compact` | Header trạng thái một dòng thay cho panel |
| `--lang en/vi` hoặc `GFT_LANG` | Chỉ bản địa hóa `error.message` và `warnings` — mọi message runtime do constructor lỗi phát ra đều có bản tiếng Việt, câu cố định lấy từ catalog còn câu có nội suy lấy từ catalog template (`tools/quality/check_i18n_coverage.py` báo lỗi khi có message mới chưa được dịch) |
| `gft profile` (`pf`, `config`) | `~/.config/gofile-tool/profiles.json` (hoặc `$XDG_CONFIG_HOME/gofile-tool/profiles.json` khi biến đó được đặt với đường dẫn tuyệt đối; đổi bằng `--config`), dạng `{"version": 1, "profiles": {name: {command, target?, options}}}`, file thường không phải symlink tối đa `16 MiB`; tên profile khớp `[A-Za-z0-9_-]{1,64}`; **không bao giờ** lưu secret thô hay quyền thực thi (`token`, `token-pool`, `password`, `value`, `execute`, `yes`, `force`, `apply`, `overwrite`, `token-stdin`, `help`, `version`, `export-token`, `browser-no-sandbox` bị từ chối); `gft profile init` ghi file `0600` với hai profile mẫu `weekly` và `fast` |
| `-p NAME` / `--profile NAME` | Mở rộng profile cho mọi lệnh; cờ tường minh ghi đè cờ của profile và lệnh gõ trực tiếp phải trùng `command` của profile; `gft profile resolve NAME` in tham số sau khi mở rộng kèm `execution_consent_saved: false` |
| `gft skill` (`sk`) | `show`, `path`, `check`, `install -o DIR [--force]` (mặc định `./.agents/skills`) cho Agent Skill chính thức đi kèm gói |
| `gft doctor --local` | Preflight offline (không credential, không mạng): phiên bản, Python, nền tảng, chế trình bảo vệ filesystem, extras đã cài và các kiểm tra `PLATFORM_SUPPORT`, `OUTPUT_DIRECTORY`, `PROXY_CONFIGURATION`, `BROWSER_SANDBOX`, `TOKEN_PROVIDER`, `RCLONE`; `--network-only` dò các endpoint HTTPS cố định mà không tạo tài khoản và `--network-strict` thoát `4` khi có endpoint không tới được |
## 10. Tham chiếu nhanh

- **Biến môi trường**: `GOFILE_TOKEN`, `GOFILE_PROXY`, `GOFILE_PROXY_PREFIX`, `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE`, `GFT_LANG`, `NO_COLOR`, `GOFILE_PASSWORD` (`gft-mcp`), `GFT_WEB_TOKEN` (`gft webui`). Reverse-proxy prefix chỉ định tuyến qua HTTPS endpoint do operator tin cậy; xác minh TLS vẫn bật. Mọi bí mật khác đi qua **tên biến**: `--password-env`, `--key-env`, `--identity-key-env`, `--sign-key-env`, `--gateway-auth-env`, `--webhook-secret-env`, `--passphrase-env`. `GFT_KEY` và `GFT_SIGN_KEY` trong tài liệu chỉ là tên ví dụ do người gọi chọn.
- **Mã thoát**: `0` thành công; `2` `INVALID_INPUT` / `UNSAFE_PATH` / `COLLISION`; `3` `AUTH_REQUIRED` / `ACCESS_DENIED` / `NOT_FOUND` / `PREMIUM_REQUIRED` / `PASSWORD_REQUIRED` / `CONTENT_EXPIRED` / `CONTENT_FROZEN`; `4` `NETWORK_ERROR` / `RATE_LIMIT` / `DEADLINE` / `BUSY`; `5` `PARTIAL_FAILURE` / `INTEGRITY_ERROR`; `130` `CANCELLED`; `6` cho mọi mã còn lại.
- **Thử lại**: chỉ GET, upload bị từ chối bằng `429`/`5xx` hoặc chưa gửi byte nào, và tạo guest với `--retry-guest`. Mutation có kết quả không rõ không bao giờ được tự động gửi lại.
- Chi tiết đầy đủ: [Automation contract](../reference/automation-contract.md) · [Giới hạn runtime](../reference/limits.md) · [Xử lý sự cố](troubleshooting.md).
