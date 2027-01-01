# Tham chiếu CLI (`0.2.8`)

![Mẫu output Rich thực tế](../assets/cli-preview.svg)

`gft COMMAND [TARGET] [OPTIONS]` (`gofile-tool` và `gf` là alias đầy đủ). Dùng `gft help COMMAND` hoặc `gft COMMAND --help` cho cú pháp tập trung, cờ bắt buộc và ví dụ, hay `gft commands` / `gft examples` để khám phá offline.

## 1. Nhóm lệnh và khám phá

`gft commands` và `gft examples` chạy hoàn toàn offline (`data.network_access` là `false`): chúng không bao giờ tạo client, tài khoản hay credential. `gft commands --json` liệt kê `75` lệnh trong danh mục; `gft commands --group GROUP` và `gft commands --search TEXT` lọc danh mục; `gft commands --count` chỉ in số lệnh khớp bộ lọc (cho automation cần con số, không cần bảng).

| Nhóm | Lệnh (alias) |
|---|---|
| `transfer` | `download` (`d`, `dl`), `upload` (`u`, `up`), `sync`, `watch` (`wt`), `repo` (`rp`), `pack-upload` (`pu`), `pack-download` (`pd`), `pack-heal`, `archive-upload` (`au`), `archive-download` (`ad`), `archive-extract` (`ae`), `stream-upload` (`su`), `stream-download` (`sd`), `git-lfs`, `batch`, `queue` (`q`), `check` (`ck`) |
| `inspect` | `info` (`i`, `ls`), `tree`, `links`, `pack-inspect` (`pi`), `verify`, `quota`, `tui` |
| `account` | `guest`, `login`, `register`, `account`, `servers`, `reset-token` (phá hủy) |
| `manage` | `mkdir`, `rename`, `set`, `copy`, `clone` (`cl`), `move`, `import`, `search`, `dedup` (`dd`), `lifecycle` (`lc`), `public`, `delete` (`rm`), `restore` (endpoint upstream thực nghiệm), `empty-recycle` (endpoint upstream thực nghiệm, phá hủy) |
| `links` | `direct-link`, `update-link`, `delete-link`, `serve` (`sv`) |
| `crypto` | `encrypt` (`enc`), `decrypt` (`dec`), `keygen` (`kg`), `sign`, `verify-sig` |
| `local` | `doctor`, `job-status`, `job-reconcile` (`reconcile`), `clean-locks`, `history`, `state`, `webui` (`ui`), `cleanup`, `skill` (`sk`), `plugin`, `schema`, `completion`, `profile` (`config`, `pf`, `profiles`), `commands`, `examples`, `version`, `env`, `support-bundle`, `mcp`, `link-info`, `update-check` |
| `legacy` | `stop-tor` (chỉ thông báo tương thích; Tor không bao giờ được quản lý) |

Parser còn nhận mười một **lệnh expansion** không nằm trong danh mục `gft commands` — `daemon`, `cache`, `backup-run` (`bj`), `backup-drill` (`bd`), `schedule` (`sch`), `schedule-recipe`, `plugin-list`, `controlplane-user-add`, `audit-verify`, `envelope-encrypt` (`encm`) và `envelope-decrypt` (`decm`); xem [mục 7](#7-job-backup-plugin-lưu-trữ-envelope-web-console--control-plane). `gft help COMMAND` hoạt động với mọi lệnh, có trong danh mục hay không.

## 2. Output & bản địa hóa

- **Auto** (mặc định): bảng Rich trên TTY tương tác, JSON tinh khiết khi pipe/redirect (`stream-download` ra `stdout` phát byte nhị phân thô trực tiếp, và `git-lfs --lfs-mode transfer` phát Git LFS JSON-Lines không envelope).
- `--json`: envelope JSON Schema v1 một document, zero ANSI hay spinner. Luôn ghi đè `--format`.
- `--format plain|rich|json|auto`, `--theme cyan|violet|ocean|mono`, `--width 40..1000`, `--rows 1..100000` (mặc định `50` trong bảng Rich; `--json` không bao giờ cắt), `--compact`, `--no-color` / `NO_COLOR`.
- `--lang {en,vi}` (hoặc `GFT_LANG`): bản địa hóa `error.message` và `warnings`; `error.code`, exit code và khóa dữ liệu không bao giờ đổi.
- `gft queue` và `gft plugin` nhận `--json` và in cùng envelope v1 như mọi lệnh khác. Payload của queue, gồm `queue_schema_version: 1`, nằm dưới `data.result`, còn `data.action` cho biết action; nếu không có `--json` trên terminal thì cả hai in bảng. Cả hai không nhận `--format`, cờ trình bày hay `--lang`.
- Các lệnh frontend `check`, `queue`, `profile`, `skill`, `plugin`, `commands` và `examples` từ chối `--lang` và thoát với mã `2`, dù cờ đứng sau lệnh hay đứng trước lệnh ở vị trí cờ toàn cục. Thông báo nêu rõ tên cờ, còn `error.suggestion` mang bước tiếp theo. Ví dụ, `gft check --lang vi --json` trả về `gft check không nhận --lang.` với gợi ý `gft help check`. Nhãn cột vẫn bằng tiếng Anh.
- Lỗi usage vẫn là envelope: `ok: false`, `command: null`, `data: null`, `error.code: "INVALID_INPUT"`, thoát `2`.
- `gft` trần trên terminal tương tác in phần tổng quan lệnh — cùng các nhóm như `gft -h` cộng phần quick start, bỏ danh sách cờ dùng chung — và thoát `0`. Khi bị pipe/redirect, nó vẫn là lỗi usage, nên script mất lệnh sẽ không bao giờ báo thành công.
- `error.suggestion` là bước tiếp theo cố định, không lặp lại message: gợi ý chung của mã lỗi với phần lớn trường hợp, và gợi ý riêng theo lệnh khi gợi ý chung dễ gây hiểu nhầm (ví dụ `gft check --execute` thiếu ngân sách byte sẽ chỉ tới `-b/--max-bytes` và `-U/--unlimited`).

## 3. Xác thực, Token Pool, mã hóa & định tuyến

- **Không có `--token` thô trên argv.** Cung cấp credential qua `--token-file FILE` (`0600`), `--token-pool FILE` (`0600` file đa-token tự xoay khi HTTP `429 RATE_LIMIT` và gộp `quota`), `--token-keyring SPEC` (`service:account` trong OS keyring; cả hai phần bắt buộc), `GOFILE_TOKEN`, hoặc `--token-stdin` (một dòng ASCII; bị từ chối khi kết hợp với lệnh stdin/stdout `stream-upload`, `stream-download`, `serve`, `tui`, `git-lfs` và `batch -`). Chỉ một trong `--token-file`, `--token-pool`, `--token-keyring` được truyền (không thì `INVALID_INPUT`); `--token-stdin` không được kết hợp với `--token-file`, `--token-pool`, `--token-keyring` hoặc `GOFILE_TOKEN`, và `GOFILE_TOKEN` chỉ được đọc khi không có nguồn tường minh nào.
- `--auth-mode {browser,quickjs,auto,api}` (mặc định `auto`):
  - `quickjs`: sandbox QuickJS nhúng (`gofile-tool[quickjs]`, trần RAM `64 MiB`, trần script `8 MiB`, không cần trình duyệt); đánh giá script mất ~80 ms, lần đầu ~210 ms gồm tải `wt.obf.js`, và token được cache tới 10 phút mỗi tiến trình.
  - `auto`: ưa `quickjs` khi đã cài, fallback sang `browser` (lần fallback đầu tiên in một dòng `gft-notice:` ra stderr); không bao giờ fallback về `api`, chế độ này phải chọn tường minh.
  - `browser`: Playwright Chromium sandbox tạm thời (`gofile-tool[browser]`); chọn tường minh hoặc làm fallback `auto` khi thiếu QuickJS. `--browser-no-sandbox` là opt-in nguy hiểm cho container đã cách ly.
  - `api`: bỏ qua sinh `websiteToken`; quyền theo tài khoản/tier vẫn áp dụng.
- `gft register --email ADDRESS`: request không xác thực để tạo tài khoản chuẩn và gửi link đăng nhập không mật khẩu. Nó không trả/export token tài khoản; đăng ký email không bao giờ bị replay sau lỗi mạng mơ hồ.
- `--export-token FILE`: chỉ tạo mới (`0600` trên POSIX, `--force` để ghi đè). Bắt buộc cho guest `upload`, `archive-upload` và `stream-upload`; không hợp lệ cho `register`.
- `--password-env VAR_NAME`: đọc password thư mục plaintext từ `VAR_NAME` và tính hash SHA-256 theo giao thức Gofile.
- `--key-env VAR_NAME`: đọc passphrase từ `VAR_NAME` cho mã hóa phía client (`encrypt`, `decrypt`, `archive-upload`, `archive-download`, `repo`, `envelope-encrypt`, `envelope-decrypt`).
- `--kdf {pbkdf2,argon2id}` (mặc định `pbkdf2`), `--recipient-pubkey HEX`, `--identity-key-env VAR_NAME`: tùy chọn Argon2id và khóa công khai X25519 của `GFTENC02`.
- `--sign-key-env VAR_NAME` / `--verify-pubkey HEX`: ký/xác minh manifest Ed25519 (`sign`, `verify-sig`, `pack-upload`, `pack-download`, `pack-inspect`, `pack-heal`, `repo`).
- `--gateway-auth-env VAR_NAME`: secret Bearer/Basic, hoặc `ACCESS_KEY:SECRET_KEY` cho gateway S3 (`serve`).
- `--webhook-url URL` / `--webhook-secret-env VAR_NAME`: event JSON hoàn tất có chữ ký (HMAC-SHA256).
- `--proxy URL` / `GOFILE_PROXY`: proxy HTTP/HTTPS/SOCKS5/SOCKS5H độc quyền với host và port tường minh.
- `--retry-guest`: cũng replay việc tạo tài khoản khách ẩn danh sau lỗi retryable (có thể tạo thêm guest); `register` email không bao giờ bị replay.
- `--no-tor`: cờ tương thích ẩn; quản lý Tor tự động đã bị loại bỏ, dùng `--proxy`.

## 4. Truyền tải tốc độ cao, streaming, archive, Pack & Sync

- `-o, --out DIR_OR_FILE`: thư mục hoặc file đích (mặc định `.`).
- `-w, --workers N`: `1..1024` worker file song song (mặc định `4`).
- `--segments N`: `1..128` đoạn HTTP `Range` song song mỗi file lớn (file `>=2 MiB`, `>=1 MiB` mỗi đoạn, `os.pwrite` không khóa, mặc định `1`); `--resume-segments` lưu bitmap `.part.gftseg` để tiếp tục tải segment bị gián đoạn.
- `--upload-workers N`: `1..256` worker song song cho `upload --recursive` (mặc định `1`), ghép với pre-hash SHA-256 + MD5 đa lõi.
- `--upload-region {auto,fastest,eu-par,na-phx,na-nyc,ap-sgp,ap-hkg,ap-tyo,ap-syd,sa-sao}`: `fastest` dò các host upload song song và chọn endpoint độ trễ thấp nhất.
- `--limit-rate` / `--rate`: trần băng thông (đơn vị `20MiB/s`; `0` không giới hạn); `--adaptive-rate` bật pacing nhận biết tắc nghẽn AIMD.
- `--hash-cache FILE`: cache SQLite `(dev, inode, size, mtime_ns)` cho `sync`, `watch` và `lifecycle`.
- `--strict`: báo lỗi `UNSAFE_PATH` thay vì bỏ qua mục từ xa có tên không an toàn.
- `--verify` / `--no-verify`: bật kiểm hash (mặc định) hoặc chỉ kiểm theo size tường minh.
- `stream-upload` (`su`) / `stream-download` (`sd`): truyền pipe UNIX không đĩa tạm (`stdin` → Gofile và Gofile → `stdout`) với kiểm chứng SHA-256 + MD5 đang bay (`--name FILENAME` bắt buộc với `stream-upload`; `--file NAME` chọn file trong share nhiều file với `stream-download`).
- `archive-upload` (`au`) / `archive-download` (`ad`): đóng gói thư mục tất định (`--archive-compression gzip|zstd|none`; `none` không mã hóa còn xuất index `.gftidx.json` cho `archive-extract`, `zstd` cần extra `[zstd]`) + mã hóa tùy chọn `GFTENC01`/`GFTENC02` (`--key-env`, `--kdf`, `--recipient-pubkey`) + trích xuất `SafeTarExtractor` (`--overwrite` opt-in).
- `pack-upload` (`pu`) / `pack-download` (`pd`): chunking `_SliceStream` không đĩa tạm (`--chunk-size`, mặc định `64MiB`, `ceil(size / chunk-size)` phần không trần số phần; với parity thì chunk size được nâng để tối đa `128` mảnh dữ liệu), parity Reed-Solomon GF(2^8) `--parity-shards 0..64`, manifest Merkle/SHA-256 và tái dựng zero-staging `--direct-unpack`. Kết quả JSON của `pack-upload` có khối `compression` — `{enabled, parts_compressed, parts_total, wire_bytes, plain_bytes}` — để script thấy `--compression auto` thực sự tiết kiệm gì (`wire_bytes == plain_bytes` với `parts_compressed: 0` khi không nén được hoặc khi `--compression off`). Mỗi mảnh đã hoàn tất được ghi vào nhật ký tiếp tục trong thư mục trạng thái, nên khi chạy lại cùng nguồn, các mảnh đã có sẵn trên máy chủ được kiểm chứng và bỏ qua (tái sử dụng thư mục pack) thay vì tải lại; `--no-resume` ép tải lại toàn bộ từ đầu. Kết quả JSON còn mang `resumed_parts` (số phần tái sử dụng từ nhật ký); output plain và Rich in `resumed: N/M parts skipped` khi giá trị này dương, và trên POSIX file nhật ký là `0600` với thư mục trạng thái `0700` (best-effort, siết lại sau mỗi lần ghi).
- `sync`: đồng bộ thư mục tăng dần `(size, md5)` theo các chế độ push (mặc định), `--pull`, `--mirror --yes` (xóa mục mồ côi ở phía từ xa) và `--bidirectional` (hợp nhất hai chiều). Khi push, file đã thay đổi được tải lên lại rồi bản cũ phía từ xa bị gỡ, để mỗi đường dẫn cục bộ tương ứng với đúng một đối tượng từ xa; khi pull gặp nhiều đối tượng từ xa cho cùng một đường dẫn, bản mới nhất được tải xuống và các bản cũ được cảnh báo.
- `batch FILE_OR_DASH`: danh sách đích UTF-8 hoặc `-` (`stdin`), tối đa `1.000.000` đích và `8.192` ký tự/dòng.
- `queue` (`q`): `add`, `list`, `status`, `run`, `drain --jobs 1..128`, `cancel` trên tới `1.000.000` job bền vững.
- `check` (`ck`): download kiểm chứng tạm trên `1..256` job × `1..1024` worker (`<=4096` tổng).

## 5. Journal upload mười triệu file & đối soát

```bash
gft up ./photos --recursive --dry-run --include '*.jpg' --max-files 500000 --json
gft up ./photos --recursive --folder-id FOLDER_ID --job-dir ./photos.job --journal-backend sqlite --upload-workers 32 --auth-mode quickjs --token-file ./owner.token --json
gft job-status --job-dir ./photos.job --summary --json
gft job-reconcile --job-dir ./photos.job --apply --auth-mode quickjs --token-file ./owner.token --json
```

- `plan_upload` và `upload_tree` quét tới **`10.000.000` file** và độ sâu **`1024`**, còn `select_files` lọc tới `10.000.000` entry metadata; khi bộ lọc chọn (`--include`, `--exclude`, `--min-size`, `--max-size`) làm rỗng một thư mục, `plan_upload` tỉa nó và giữ các thư mục vốn rỗng trong nguồn.
- `--journal-backend {json,sqlite}`: `json` (`state.part.json`, `<=512 MiB`) hoặc `sqlite` (`state.sqlite3`, giao dịch WAL tăng dần O(1)).
- `job-status`: giải mã toàn bộ snapshot (`directories`, `files`, `inflight`); `--summary` báo `directory_count`, `file_count`, số theo trạng thái (`states`) và `inflight` không materialize row file (backend SQLite trả lời bằng truy vấn tổng hợp).
- `job-reconcile` (`reconcile`): phân giải record `inflight` không chắc với metadata thư mục từ xa (`<=1.000.000` trang) và ghi backup có timestamp trước `--apply`.
- `history`: mở mọi `state.sqlite3` (SQLite `mode=ro`) và `state.part.json` bên dưới `--root` (mặc định `.`, độ sâu `4`, bỏ qua thư mục vendor và symlink) rồi trả về các dòng có `size`/`sha256`/`md5` khớp, journal mới nhất trước. Truyền `FILE` sẽ hash file đó một lần và truy vấn bằng size cùng cả hai digest, nên câu hỏi quen thuộc — "file này đã upload chưa?" — không cần tự lo digest. Journal hỏng, bị khóa hoặc lạ được báo trong `journals_skipped` kèm lý do thay vì làm hỏng truy vấn.

## 6. Kiểm tra, chống trùng, Cloud Clone, quản lý owner & Skill

| Lệnh | Tóm tắt & cờ bắt buộc |
|---|---|
| `info` (`i`, `ls`) | Một trang metadata (`--page`, `--page-size 1..1000`, `--sort-field`, `--sort-direction`, `--content-filter`, `--max-depth 1..16`) |
| `tree` / `links` | Danh sách file đệ quy hoặc URL trực tiếp có cấu trúc (`<=1.000.000` trang) |
| `quota` | Dùng lưu trữ + `ipTraffic` trượt 30 ngày (`--token-file` hoặc `--token-pool`) |
| `dedup` (`dd`) | Audit (`--recursive`, `--same-name`) hoặc prune (`--apply --yes`) file trùng `(size, md5)` |
| `clone` (`cl`) | Sao chép phía server không tốn băng thông từ share URL/code hoặc UUID vào `--destination FOLDER_ID` |
| `mkdir` / `rename` / `set` | Tạo thư mục, đổi tên hoặc cập nhật `name`, `public`, `password`, `expiry` (`--yes`; Premium tùy chọn `--delete-after-expiry`), `tags`, `description`, `modTime` (`--value`, hoặc `--value-file` cho giá trị JSON) |
| `copy` / `move` / `import` / `search` | Thao tác nội dung của owner (`search` hỗ trợ `--query`, `--created-after`, `--created-before`); tham chiếu API công khai hiện tại gắn các endpoint này sau cổng Premium. Client không vượt cổng; response dịch vụ là quyết định cuối. Audit này không khẳng định kiểm entitlement Premium live. |
| `public` / `delete` (`rm`) | Đổi thuộc tính public của nội dung đã chọn (`--private` đặt nó thành false) hoặc xóa các ID phân cách phẩy (`--yes`); quyền đọc thực tế do dịch vụ quyết định và nên xác minh bằng reader tay riêng trước khi tin vào tính riêng tư. |
| `direct-link` / `update-link` / `delete-link` | Tạo/cập nhật/xóa link trực tiếp Premium (`delete-link` yêu cầu `--yes`; `auth` bị redact trong output) |
| `encrypt` (`enc`) / `decrypt` (`dec`) | Mã hóa/giải mã streaming cục bộ `GFTENC01`/`GFTENC02` (`--key-env`, `--kdf`, `--recipient-pubkey`, `--identity-key-env`, `--encrypt-filenames`) |
| `clean-locks` | Quét file khóa runtime/legacy nhàn rỗi |
| `cleanup` | Xem trước hoặc xóa thư mục tạm `gft-download-check-*` mồ côi (`--older-than`, mặc định `24h`) **và** journal resume `pack-upload` cũ trong `$XDG_STATE_HOME/gofile-tool` (`--resume-older-than`, mặc định `30d`); không bao giờ chạm `journal.jsonl` telemetry, file khóa hay symlink, và phải có `--apply` mới xóa |
| `history` | Phép join chỉ-đọc trên mọi journal job dưới `--root`: job nào đã upload `(size, digest)` và content id từ xa của nó (`FILE` băm một file cục bộ; `--size`, `--sha256`, `--md5` tra trực tiếp; `--limit` giới hạn số kết quả; `--export FILE` ghi các kết quả dưới dạng JSON Lines vào file chỉ-tạo-mới: đường dẫn đã tồn tại là `COLLISION`, symlink bị từ chối, và `data.export` báo file, số byte, số dòng |
| `state` | Kiểm kê chỉ-đọc trạng thái cục bộ mà một lần chạy sẽ chạm tới: journal job upload (`--job-dir`), hàng đợi download bền (`--queue-dir`, chỉ liệt kê khi được nêu), các thư mục khóa (`--lock-dir`), cache blob (`--cache-dir`), file profiles, allowlist plugin và file policy — mỗi mục kèm trạng thái tồn tại, số mục, số byte, thời điểm sửa mới nhất và số symlink bị bỏ qua; lệnh không mở client, không đọc token và không tạo gì, nên an toàn trên máy chưa từng đăng nhập (`MAX_ENTRIES` chặn số mục duyệt và lần duyệt bị chặn được báo là truncated thay vì lặng lẽ thiếu) |
| `repo` (`rp`) | Kho backup chống trùng theo nội dung FastCDC (`--repo-action init\|backup\|snapshots\|restore\|check` (mặc định `snapshots`), đích `FOLDER_ID` hoặc `--folder-id`, `--tag`, `--snapshot-id latest`, `--prune --yes`, `--sign-key-env`, `--verify-pubkey`); `init` tạo kho mã hóa khi có `--key-env`, và kho mã hóa sau đó yêu cầu `--key-env` cho `backup`, `snapshots`, `restore` và `check` (không thì `AUTH_REQUIRED`) |
| `pack-inspect` (`pi`) | Kiểm manifest `.gftpack.json` từ xa và `--verify-pubkey` tùy chọn không tải phần |
| `pack-heal` | Vá gói `.gftpack` từ xa bằng cách upload lại các mảnh có trong manifest nhưng thiếu trong thư mục: `--source local --source-file FILE` cắt lại từ bản gốc còn nguyên, `--source parity` tái dựng từ parity Reed-Solomon (`auto` ưu tiên file), `--dry-run` in kế hoạch, `--yes` là bắt buộc, và bước kiểm tra lại sau khi vá (`--no-verify` để bỏ qua) exit `5` nếu vẫn còn mảnh thiếu |
| `archive-extract` (`ae`) | Trích một `--member PATH` từ thư mục giữ `.tar` có index và `.gftidx.json` của nó qua HTTP `Range` (index `.tar.zst` seekable được SDK dựng với `with_index=True`; CLI chỉ xuất index với `--archive-compression none`) |
| `serve` (`sv`) | Gateway cục bộ (`--protocol http\|webdav\|s3`, `--bind-host 127.0.0.1`, `--port` (`0` = tạm), `--bucket` (mặc định `gofile`), `--gateway-auth-env`, `--key-env` / `--identity-key-env` cho nội dung mã hóa, `--serve-requests N` (`0` liên tục, `-1` kiểm tra bind)); `--bind-test` là cách viết dễ đọc của `--serve-requests -1`: bind, báo endpoint rồi thoát |
| `lifecycle` (`lc`) | `--lifecycle-action audit\|keepalive\|heal` (`--warn-days`, `--extend-days`; `keepalive` yêu cầu `--yes`) |
| `watch` (`wt`) | Poll thư mục cục bộ và push thay đổi tăng dần (`--folder-id`, `--watch-interval`, `--max-cycles` (`0` liên tục), `--hash-cache`) |
| `git-lfs` | `--lfs-mode config\|transfer` transfer agent Git LFS tùy chỉnh độc lập |
| `keygen` (`kg`) / `sign` / `verify-sig` | Sinh khóa `x25519` / `ed25519` (`--key-type`), ký manifest (`--sign-key-env`) và xác minh (`--verify-pubkey`) |
| `tui` | Trình explorer Rich hai cửa sổ & bảng quota (`--once` hoặc TTY tương tác) |
| `skill` (`sk`) | `show`, `path`, `list` (kích thước + SHA-256 từng file đi kèm), `check`, `install -o DIR [--force]` cho Agent Skill chính thức đóng gói |
| `plugin` | `install FILE` (ghim SHA-256 vào `$XDG_CONFIG_HOME/gofile-tool/gft.plugins.allow.json`), `list` (plugin tích hợp, entry point và trạng thái ghim allowlist), `verify` (băm lại từng ghim; nếu thiếu hoặc sai hash thì từ chối nạp và không bao giờ chạy file đã bị sửa) |
| `verify` / `schema` / `completion` | Kiểm SHA-256 cục bộ (`--sha256 HEX`), xuất JSON Schema v1 và completion `bash`/`zsh`/`fish`/`powershell` |
| `version` | Siêu dữ liệu bản dựng, không truy cập mạng: phiên bản package và distribution (kèm `distribution_metadata_stale` khi metadata đã cài lệch), phiên bản và implementation Python, nền tảng, executable, đường dẫn package, entry point, và extra tùy chọn (`quickjs`, `crypto`, `mcp`) có import được hay không |
| `env` | Cấu hình đã phân giải cho một lần chạy: **nguồn** credential (không bao giờ in giá trị), đường dẫn policy/profiles/plugin-allowlist/cache kèm trạng thái tồn tại, các gốc XDG, proxy rút gọn về `scheme://host:port`, ngôn ngữ đang dùng, trạng thái policy-bypass và `NO_COLOR`, và những biến `GOFILE_*`/`GFT_*`/proxy đang được đặt; `--diff FILE` (hoặc thư mục bundle) so cấu hình hiện tại với `environment.json` của `support-bundle` trước đó, báo các khóa dạng dấu chấm trong `changed`/`added`/`removed` kèm `identical` và `differences` |
| `support-bundle` | `-o DIR` ghi `version.json`, `environment.json` và `manifest.json` chứa độ dài byte cùng SHA-256 của từng file; không gồm byte credential, nội dung file hay metadata từ xa; thư mục đích là symlink bị từ chối (`UNSAFE_PATH`), đích không phải thư mục là `COLLISION` |
| `mcp` | Chạy MCP server đi kèm ngay từ executable chính; mọi tham số được chuyển tiếp nguyên vẹn nên `gft mcp --allow-network --read-root DIR` hoạt động đúng như `gft-mcp` với cùng cờ. `gft help mcp` hiển thị chính bề mặt tùy chọn của server — `gft mcp --list-tools` in ra JSON các tool, resource, template và prompt mà chính sách hiện tại sẽ đăng ký, không mở transport |
| `link-info` | Mô tả link chia sẻ hoặc mã nội dung hoàn toàn offline — loại, mã trích xuất, URL chuẩn `https://gofile.io/d/CODE`, host, segment thừa — để bên gọi kiểm tra đầu vào trước khi tốn một request; host, scheme hay định dạng khác là `INVALID_INPUT` |
| `update-check` | Một request HTTPS cố định tới `https://pypi.org/pypi/gofile-tool/json` (từ chối redirect, không token, không bao giờ echo nội dung phản hồi) trả về `current`, `latest`, `update_available` và lệnh nâng cấp |

## 7. Job backup, plugin lưu trữ, envelope, Web Console & Control Plane

Các lệnh này được parser CLI thực thi nhưng không được `gft commands` liệt kê. Chúng local-first: chỉ `backup-run`, `backup-drill` và `schedule` dựng client Gofile.

| Lệnh | Alias | Mục đích | Tham số chính |
|---|---|---|---|
| `backup-run` | `bj` | Chạy một job backup khai báo trên thư mục sở hữu | `JOB_SPEC` (`.json`, hoặc `.toml` trên Python 3.11+ / với `tomli`) |
| `backup-drill` | `bd` | Khôi phục backup mới nhất vào thư mục cách ly và so từng file bằng SHA-256 | `JOB_SPEC`, `-o/--out WORK_DIRECTORY` (bắt buộc) |
| `schedule` | `sch` | Chạy job backup theo interval, một lần hoặc số vòng có chặn | `JOB_SPEC` có `schedule`, `--once`, `--max-cycles N` (`0` liên tục), `--watch-interval` giây poll |
| `schedule-recipe` | — | Sinh unit systemd/launchd/Windows đã kiểm chứng cho lệnh lặp (`doctor`, `queue-drain`, `sync-mirror`); không giữ state | `RECIPE`, `--platform`, `--every DURATION`, `--at HH:MM`, `--unit-name`, `--folder-id` + `--local-dir` (sync-mirror) |
| `daemon` | — | Vòng lặp dài hạn theo danh sách job `.json`/`.toml`: chạy lệnh đến hạn như subprocess, ghi journal mỗi lượt vào `$XDG_STATE_HOME/gofile-tool/daemon/journal.jsonl`, dừng êm khi nhận SIGTERM; không quản lý process | `run\|status`, `--config-file FILE` (run), `--once` (một lượt) |
| `plugin-list` | — | Liệt kê plugin lưu trữ và version plugin API semver (offline) | `--json` |
| `controlplane-user-add` | — | Tạo principal RBAC và in token dùng một lần của nó | `SUBJECT`, `--role viewer\|operator\|admin`, `--audit-log FILE` (mặc định `.gft-controlplane-audit.jsonl`) |
| `audit-verify` | — | Xác minh chuỗi hash của tệp nhật ký JSONL control-plane (trả `INTEGRITY_ERROR` nếu chuỗi bị đứt) | `AUDIT_JSONL` |
| `envelope-encrypt` | `encm` | Mã hóa một file thành envelope đa người nhận `GFTENC03` | `INPUT_FILE`, `-o OUTPUT_FILE` (mặc định `<input>.gftenc03`), `--key-env`, `--passphrase-env` lặp được, `--recipient HEX` lặp được, `--recipient-pubkey HEX`, `--kdf` |
| `envelope-decrypt` | `decm` | Giải mã một envelope `GFTENC03` | `INPUT_FILE`, `-o OUTPUT_FILE` (mặc định `<input>.plain`), `--key-env` hoặc `--identity-key-env` |
| `webui` | `ui` | Chạy web console cục bộ read-only với access token theo tiến trình: `/` là shell công khai, mọi phản hồi `/api/*` cần header token, và `--root` chọn cây journal mà dashboard đọc | `--bind-host` (mặc định `127.0.0.1`), `--port` (`0` tạm), `--root` (mặc định `.`), `--once`, `--allow-remote` |

### 7.1. Specification job backup

File job mô tả *cái gì* cần bảo vệ; credential nằm ở cơ chế token/keyring/môi trường và không bao giờ lưu trong spec. Field lạ bị từ chối với `SCHEMA_ERROR`.

| Field | Kiểu | Mặc định | Ghi chú |
|---|---|---|---|
| `name` | string | — | Bắt buộc; cũng là tiền tố từ xa và khóa scheduler. |
| `source` | string | — | Bắt buộc; đường dẫn tương đối resolve theo thư mục của spec. |
| `folder_id` | string | — | Bắt buộc; thư mục đích sở hữu. |
| `compression` | string | `gz` | `gz`, `zst`, `xz` hoặc `none`. |
| `schedule` | string | — | Interval `30s`, `5m`, `2h`, `1d` hoặc số nguyên dương tính bằng giây; `schedule` bắt buộc. |
| `include` / `exclude` | string | — | Mẫu chọn. |
| `min_size` / `max_size` | integer | `0` / unset | Byte; `max_size` phải `>= min_size`. |
| `max_files` | integer | `1.000.000` | `1..10.000.000`. |
| `retention` | integer | `0` | `0..10.000`; `0` giữ mọi phiên bản. |
| `verify` | boolean | `true` | Kiểm hash của archive đã upload. |
| `storage` | string | `gofile` | `gofile` hoặc tên plugin lưu trữ đã đăng ký. |
| `storage_options` | object | `{}` | Chỉ data; `client`, `session` và `sftp_client` dành cho dùng programmatic. |

`backup-drill` trả `ok`, `job`, `restore`, `expected_files`, `restored_files`, `missing`, `extra` và `mismatched`; nó không bao giờ ghi đè thư mục nguồn.

### 7.2. Plugin lưu trữ, Control Plane & Web Console

- **Plugin lưu trữ** thực thi `upload(source, key)`, `download(key, destination)`, `list(prefix)`, `delete(key)` và `exists(key)`. Built-in là `local`, `s3`, `sftp` và `webdav`. Plugin bên thứ ba đăng ký `PluginManifest` qua entry-point group `gofile_tool.plugins` (khai báo trong `pyproject.toml` cùng bốn built-in) hoặc file cục bộ được ghim hash qua `gft plugin install`; registry bị cổng semver (`PLUGIN_API_VERSION` `1.0.0`: cùng major, plugin minor không mới hơn), tôn trọng `requires_api` tối thiểu (cùng major, host minor/patch ≥ yêu cầu) và fail-closed với `SCHEMA_ERROR` khi entry point hoặc allowlist sai cấu trúc.
- **Vai trò control plane** là `viewer` (`read:jobs`, `read:audit`, `read:metrics`), `operator` (cộng `run:backup`, `run:restore`, `write:jobs`) và `admin` (cộng `manage:users`, `manage:tokens`). Principal nằm trong store JSON `0600` cạnh audit log và chỉ giữ digest SHA-256 của token; principal không ghi được record audit bị rollback. Record audit là JSON Lines chuỗi hash.
- **Web console** phục vụ `/`, `/static/app.js`, `/static/app.css` và `/api/health`. Endpoint health yêu cầu header `X-GFT-Token` (không bao giờ là query string) và trả `401 {"ok": false, "error": "AUTH_REQUIRED"}` nếu không; đường dẫn lạ trả `404 {"ok": false, "error": "NOT_FOUND"}`. Token đến từ `GFT_WEB_TOKEN` (tối thiểu `32` ký tự với ít nhất `12` ký tự khác nhau) hoặc được sinh theo tiến trình. `--allow-remote` cho đúng một địa chỉ không-loopback phía sau TLS reverse-proxy; bind wildcard luôn bị từ chối.

```bash
gft plugin-list --json
gft controlplane-user-add alice --role operator --audit-log ./audit.jsonl --json
gft audit-verify ./audit.jsonl --json
gft envelope-encrypt ./report.pdf -o ./report.pdf.gftenc03 --passphrase-env GFT_KEY --json
gft webui --once --json
```

## 8. Timeout, retry & danh mục option đầy đủ

- `--timeout N` (`-t`): timeout mỗi HTTP request (mặc định `30s`).
- `--deadline N`: budget cứng của supervisor chuỗi tiến trình (`7200s` cho lệnh truyền tải; `300s` trường hợp khác). Khi hết deadline, supervisor cố terminate chuỗi tiến trình worker; kiểm trạng thái từ xa trước khi chạy lại mutation.
- `--retries N` (`-r`): `0..100` (mặc định `2`), áp cho GET tất định và upload bị từ chối HTTP `429`/`5xx` hoặc chưa từng gửi, với backoff/jitter lũy thừa và xử lý `Retry-After`; upload không rõ kết quả và các mutation nội dung khác không bị replay, và tạo tài khoản khách chỉ replay với `--retry-guest`.
- Xem [danh mục option CLI sinh tự động](cli-options.md) cho mọi cờ, lựa chọn và mặc định trong `0.2.8`.

- **Giới hạn vận hành (caps cứng):** `--workers` 1..1024 (mặc định `4`) và `--upload-workers` 1..256 (mặc định `1`); `--download-workers` 1..1024 cùng `--download-segments` 1..128; job bền vững và planning quét tối đa `10.000.000` file mỗi job/link (`--max-files` mặc định `10_000_000`, độ sâu `1024`); MCP `--max-plan-files` 1..10.000.000 (mặc định `1000`) và tối đa 12 tool mỗi phiên. Khi bật `--limit-rate`, stream đọc 64 KiB mỗi slot định độ để burst bị giới hạn theo một slot.

## 9. Biến môi trường & đầu vào bí mật

| Biến | Được dùng bởi | Hiệu lực |
|---|---|---|
| `GOFILE_TOKEN` | mọi lệnh, SDK, `gft queue`, `gft-mcp` | Token tài khoản khi không truyền `--token-file`, `--token-pool`, `--token-keyring` hay `--token-stdin`. |
| `GOFILE_PROXY` | transport | URL proxy khi thiếu `--proxy`; scheme, host và port bắt buộc. |
| `GOFILE_PROXY_PREFIX` | transport | Tiền tố HTTPS reverse-proxy tường minh; proxy đáng tin nhận toàn bộ URL Gofile và header authorization. |
| `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` | Requests transport | File CA-bundle tùy chọn đọc được; xác thực TLS vẫn bật. Provider token `browser` không hỗ trợ bundle tùy chỉnh. |
| `GFT_LANG` | CLI, SDK | Ngôn ngữ thông điệp (`en`, `vi`) khi thiếu `--lang`. |
| `NO_COLOR` | CLI output | Tắt màu ANSI; JSON không đổi. |
| `GOFILE_PASSWORD` | `gft-mcp` | Password thư mục cho mọi tool MCP remote. |
| `GFT_WEB_TOKEN` | `gft webui` | Access token web console; dùng token ngẫu nhiên theo tiến trình khi unset. |

Mọi bí mật ngoài token được truyền bằng **tên biến**: `--password-env`, `--key-env`, `--identity-key-env`, `--sign-key-env`, `--gateway-auth-env`, `--webhook-secret-env` và `--passphrase-env` lặp được. Tài liệu dùng `GFT_KEY` và `GFT_SIGN_KEY` chỉ làm ví dụ; runtime không bao giờ tự đọc các tên này.

## 10. Mã lỗi & exit code

| Exit | Mã |
|---:|---|
| `0` | *(thành công)* |
| `2` | `INVALID_INPUT`, `UNSAFE_PATH`, `COLLISION` |
| `3` | `AUTH_REQUIRED`, `ACCESS_DENIED`, `NOT_FOUND`, `PREMIUM_REQUIRED`, `PASSWORD_REQUIRED`, `CONTENT_EXPIRED`, `CONTENT_FROZEN` |
| `4` | `NETWORK_ERROR`, `RATE_LIMIT`, `DEADLINE`, `BUSY` |
| `5` | `PARTIAL_FAILURE`, `INTEGRITY_ERROR` |
| `6` | `SCHEMA_ERROR`, `API_ERROR`, `FILESYSTEM_ERROR`, `WORKER_ERROR`, `INTERNAL_ERROR`, `WEBSITE_TOKEN_UNAVAILABLE`, `LIMIT_EXCEEDED`, `BUDGET_EXCEEDED`, `INSUFFICIENT_SPACE`, `RESULT_TOO_LARGE`, `APPROVAL_REQUIRED`, và mọi mã không nhận dạng được |
| `130` | `CANCELLED` |

[Hợp đồng tự động hóa](automation-contract.md) tài liệu hóa mọi mã, ánh xạ response→mã, allowlist `api_status` và ngữ nghĩa `retryable`.
