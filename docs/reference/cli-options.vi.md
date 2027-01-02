# Danh mục option CLI, 0.2.8

Sinh bởi `python tools/quality/generate_cli_reference.py`. Không sửa tay.

Parser runtime là quyết định cuối. Tính áp dụng, credential và quyền server vẫn được áp dụng.
Cờ trình bày không bao giờ cắt JSON. `-p NAME` / `--profile NAME` và `--config FILE`
được frontend expand trước khi parse lệnh; option CLI tường minh ghi đè profile.
MCP dùng parser riêng `gft-mcp` được tài liệu hóa trong hướng dẫn MCP.

## CLI truyền tải, kiểm tra và quản lý dùng chung

```text
usage: gft COMMAND [TARGET] [OPTIONS]
```

### tham số vị trí

#### `cmd`

thao tác; xem nhóm lệnh ở trên

Choices: `info`, `download`, `upload`, `public`, `delete`, `doctor`, `completion`, `stop-tor`, `job-status`, `guest`, `login`, `register`, `tree`, `links`, `batch`, `verify`, `schema`, `quota`, `job-reconcile`, `clean-locks`, `history`, `cleanup`, `daemon`, `sync`, `pack-upload`, `pack-download`, `archive-upload`, `archive-download`, `stream-upload`, `stream-download`, `encrypt`, `decrypt`, `dedup`, `cache`, `clone`, `pack-inspect`, `pack-heal`, `archive-extract`, `repo`, `serve`, `lifecycle`, `watch`, `git-lfs`, `keygen`, `sign`, `verify-sig`, `tui`, `backup-run`, `backup-drill`, `schedule`, `schedule-recipe`, `plugin-list`, `controlplane-user-add`, `audit-verify`, `envelope-encrypt`, `envelope-decrypt`, `webui`, `version`, `env`, `support-bundle`, `link-info`, `update-check`, `account`, `reset-token`, `servers`, `mkdir`, `rename`, `set`, `copy`, `move`, `import`, `search`, `direct-link`, `update-link`, `delete-link`, `restore`, `empty-recycle`, `i`, `ls`, `dl`, `up`, `rm`, `d`, `u`, `reconcile`, `enc`, `dec`, `pu`, `pd`, `au`, `ad`, `su`, `sd`, `dd`, `cl`, `pi`, `ae`, `rp`, `sv`, `lc`, `wt`, `kg`, `bj`, `bd`, `sch`, `ui`, `encm`, `decm`, `check`, `ck`, `profile`, `profiles`, `config`, `pf`, `queue`, `q`, `skill`, `sk`, `plugin`, `mcp`, `commands`, `examples`, `state`.

#### `target`

Tham số vị trí.

### tùy chọn

#### `-h / --help`

in thông báo help này rồi thoát

#### `-v / -V / --version`

hiện số phiên bản của chương trình rồi thoát

### truyền tải

#### `-o / --out`

thư mục hoặc file đầu ra

Default: `'.'`.

#### `-w / --workers`

số file song song, 1..1024 (mặc định 4)

Default: `4`.

#### `--segments`

đoạn HTTP Range song song mỗi file, 1..128 (mặc định 1)

Default: `1`.

#### `--resume-segments`

download: lưu bitmap .part.gftseg để tiếp tục tải đa đoạn bị gián đoạn

Default: `False`.

#### `--adaptive-schedule`

download: giảm concurrency segment khi thông lượng sụt giảm; một segment thất bại hoặc quá hạn được xếp lại một lần vào cuối hàng

Default: `False`.

#### `--region-probe`

download: dò RTT HTTPS tới các store host ứng viên của file lúc bắt đầu tải và tải từ host nhanh nhất (chỉ đổi host; không failover giữa chừng)

Default: `False`.

#### `--adaptive-rate`

bật pacing worker/request nhận biết tắc nghẽn AIMD

Default: `False`.

#### `--max-rps`

trần hợp tác: không bao giờ vượt N yêu cầu API mỗi giây (0 = không giới hạn)

Default: `0`.

#### `--hash-cache`

sync/watch/lifecycle: file hash cache SQLite cục bộ (dev, inode, size, mtime_ns)

#### `--use-cache`

download: dùng lại blob đã xác minh từ cache cục bộ định địa chỉ nội dung; bản tải có xác minh sẽ tự nạp cache

Default: `False`.

#### `--cache-size`

download: quota cache blob với xóa LRU (mặc định 5G, env GFT_CACHE_MAX_BYTES)

#### `--folder-id`

thư mục đích sở hữu cho upload hoặc sync

#### `--upload-region`

vùng upload (`fastest` dò endpoint độ trễ thấp nhất; mặc định: auto)

Choices: `auto`, `fastest`, `eu-par`, `na-phx`, `na-nyc`, `ap-sgp`, `ap-hkg`, `ap-tyo`, `ap-syd`, `sa-sao`.

Default: `'auto'`.

#### `--public`

công bố file đã upload và thư mục cha

Default: `False`.

#### `-y / --yes`

xác nhận thay đổi xóa/expiry không hỏi lại

Default: `False`.

#### `--include`

glob đường dẫn tương đối cần bao gồm

#### `--exclude`

glob đường dẫn tương đối cần loại trừ

#### `--min-size`

số byte tối thiểu

Default: `0`.

#### `--max-size`

số byte tối đa

#### `--max-files`

giới hạn chọn mỗi link (mặc định 10000000)

Default: `10000000`.

#### `-n / --dry-run`

lập kế hoạch truyền tải (bước lập kế hoạch upload chỉ đọc metadata cục bộ) hoặc in argv của rclone cho serve --mount

Default: `False`.

### upload và đồng bộ

#### `--upload-workers`

worker song song cho upload đệ quy, 1..256 (mặc định 1)

Default: `1`.

#### `--verify`

bật kiểm hash (ghi đè profile)

#### `--no-verify`

kiểm chứng chỉ theo size tường minh

Default: `False`.

#### `--replace`

file đơn: hoán đổi file trùng tên trong --folder-id (tải lên bằng tên tạm, kiểm chứng, xóa bản cũ, đổi tên) — không bao giờ xóa trước khi byte mới được kiểm chứng

Default: `False`.

#### `--limit-rate / --rate`

tổng bytes/giây; 0 không giới hạn

Default: `0`.

#### `--job-dir`

thư mục job upload riêng tư ngoài nguồn

#### `--root`

history/webui: thư mục được quét để tìm journal của job (mặc định là thư mục làm việc)

Default: `'.'`.

#### `--size`

history: kích thước file chính xác theo byte

#### `--md5`

history: digest MD5 cần tra

#### `--limit`

history: dừng sau số kết quả khớp này (mặc định 50)

Default: `50`.

#### `--export`

history: ghi thêm các kết quả khớp dưới dạng JSON Lines vào FILE; file chỉ được tạo mới (đường dẫn đã tồn tại là COLLISION) và symlink bị từ chối

#### `--resume`

chạy tiếp job sau khi xác minh các file đã xong

Default: `False`.

#### `--reconcile`

đối soát record upload inflight với metadata từ xa trước --resume

Default: `False`.

#### `--journal-backend`

backend journal upload bền vững: json (mặc định) hoặc sqlite (WAL O(1))

Choices: `json`, `sqlite`.

Default: `'json'`.

#### `--apply`

job-reconcile/clean-locks/cleanup: áp dụng thay đổi (lưu backup có timestamp)

Default: `False`.

#### `--older-than`

cleanup: chỉ xóa thư mục tạm đã nghỉ ngần này lâu (mặc định 24h)

Default: `86400`.

#### `--resume-older-than`

cleanup: chỉ xóa journal resume của pack-upload đã nghỉ ngần này lâu (mặc định 30 ngày)

Default: `2592000`.

#### `--summary`

job-status: chỉ báo số đếm, không giải mã từng row file

Default: `False`.

#### `--pull`

sync: kéo thư mục từ xa về --out cục bộ (hướng mặc định là push)

Default: `False`.

#### `--mirror`

sync: tỉa file/thư mục từ xa mồ côi không có cục bộ (yêu cầu --yes trừ khi --dry-run)

Default: `False`.

#### `--bidirectional`

sync: hợp nhất hai chiều với --folder-id; file cục bộ đổi thay bản từ xa

Default: `False`.

#### `--chunk-size`

pack-upload: chunk size >=1MiB (mặc định 64MiB; pack parity nâng nó trên 128 mảnh)

Default: `67108864`.

#### `--compression`

pack-upload: nén các mảnh trên đường truyền (auto: deflate/zstd khi có lợi, off: bytes thô)

Choices: `auto`, `off`.

Default: `'auto'`.

#### `--no-resume`

pack-upload: bỏ qua nhật ký tiếp tục cục bộ và tải lại toàn bộ các mảnh

Default: `False`.

#### `--name`

stream-upload / archive-upload: ghi đè tên file từ xa

#### `--file`

stream-download: chọn tên file cụ thể trong thư mục nhiều file

#### `--overwrite`

archive-download: ghi đè các file đã trích sẵn

Default: `False`.

#### `--key-env`

encrypt/decrypt/archive/repo: biến môi trường chứa passphrase

#### `--refresh-links`

làm mới một lần các link tải bị từ chối kèm kiểm tra danh tính

Default: `False`.

#### `--sign-plan`

dry-run: ký kế hoạch và thêm plan_token cho lượt chạy `--plan-token` về sau

Default: `False`.

#### `--plan-token`

kiểm plan token đã ký với cây hiện tại trước bất kỳ call mạng nào

#### `--stream-json`

phát event JSON Lines (command_start/item_done/command_done, cộng upload_start/file_done/upload_done) trước envelope cuối

Default: `False`.

#### `--verify-sample`

sau upload, tải lại PCT phần trăm file (0..100) và đối chiếu băm SHA-256

Default: `0.0`.

#### `--verify-sample-seed`

seed lấy mẫu tất định cho `--verify-sample` (mặc định 0)

#### `--idempotency-key`

phát lại kết quả upload đã hoàn thành thay vì gửi lần nữa; bỏ KEY để tự sinh khóa theo kế hoạch + đích, chia bucket 10 phút

### archive và pack

#### `--parity-shards`

pack-upload: mảnh parity Reed-Solomon GF(2^8), 0..64 (mặc định 0; <=128 mảnh dữ liệu)

Default: `0`.

#### `--direct-unpack`

pack-download: tái dựng pwrite song song zero-staging

Default: `False`.

#### `--source`

pack-heal: nguồn vá (auto: dùng --source-file nếu có, không thì parity; mặc định auto)

Choices: `auto`, `local`, `parity`.

Default: `'auto'`.

#### `--source-file`

pack-heal: bản gốc còn nguyên trên đĩa cục bộ để cắt lại các mảnh thiếu

#### `--archive-compression`

archive-upload: codec nén (gzip, zstd hoặc none; none không mã hóa sẽ thêm index .gftidx.json cho archive-extract

Choices: `gzip`, `zstd`, `none`.

Default: `'gzip'`.

#### `--member`

archive-extract: đường dẫn thành viên tương đối trong .tar có index (+ .gftidx.json)

### mã hóa

#### `--kdf`

encrypt/archive-upload: KDF passphrase AEAD (pbkdf2 hoặc argon2id)

Choices: `pbkdf2`, `argon2id`.

Default: `'pbkdf2'`.

#### `--recipient-pubkey`

encrypt/archive-upload: khóa công khai người nhận X25519 (hex) cho GFTENC02

#### `--identity-key-env`

decrypt/archive-download/serve: biến môi trường chứa khóa riêng X25519 (hex)

#### `--encrypt-filenames`

encrypt: mã hóa tên file metadata HMAC-SIV tất định

Default: `False`.

#### `--sign-key-env`

sign/pack-upload/repo: biến môi trường chứa khóa riêng ký Ed25519 (hex)

#### `--verify-pubkey`

verify-sig/pack-download/pack-inspect/pack-heal/repo: khóa công khai Ed25519 (hex)

#### `--key-type`

keygen: thuật toán cặp khóa bất đối xứng (x25519 hoặc ed25519)

Choices: `x25519`, `ed25519`.

Default: `'x25519'`.

#### `--audit`

keygen: sinh keypair Ed25519 ký audit vào thư mục cấu hình (0600)

Default: `False`.

#### `--recipient`

envelope-encrypt: khóa công khai người nhận X25519 (lặp được, hex)

Default: `[]`.

#### `--passphrase-env`

envelope-encrypt: biến môi trường chứa passphrase (lặp được)

Default: `[]`.

### repo và backup

#### `--repo-action`

repo: hành động phụ của kho lưu trữ backup FastCDC

Choices: `init`, `backup`, `snapshots`, `restore`, `check`.

Default: `'snapshots'`.

#### `--snapshot-id`

repo restore: định danh snapshot hoặc 'latest'

Default: `'latest'`.

#### `--tag`

repo backup: tag snapshot tùy chọn

Default: `''`.

#### `--prune`

repo check: xóa các khối dữ liệu từ xa không còn được tham chiếu (yêu cầu --yes)

Default: `False`.

### serve và controlplane

#### `--role`

controlplane-user-add: vai trò RBAC (mặc định viewer)

Choices: `viewer`, `operator`, `admin`.

Default: `'viewer'`.

#### `--audit-log`

controlplane-user-add: đường dẫn audit JSONL (mặc định .gft-controlplane-audit.jsonl)

#### `--allow-remote`

webui: cho bind đúng một địa chỉ không-loopback phía sau TLS reverse-proxy (yêu cầu GFT_WEB_TOKEN mạnh; bind wildcard vẫn bị từ chối)

Default: `False`.

#### `--protocol`

serve: giao thức gateway cục bộ (http, webdav hoặc s3)

Choices: `http`, `webdav`, `s3`.

Default: `'http'`.

#### `--bind-host`

serve: địa chỉ interface cục bộ (mặc định 127.0.0.1)

Default: `'127.0.0.1'`.

#### `--port`

serve: cổng TCP cục bộ (0 chọn cổng tạm)

Default: `8080`.

#### `--bucket`

serve --protocol s3: tên bucket ảo (mặc định gofile)

Default: `'gofile'`.

#### `--gateway-auth-env`

serve: biến môi trường chứa secret Bearer/Basic, hoặc S3 ACCESS_KEY:SECRET_KEY

#### `--serve-requests`

serve: xử lý N request rồi thoát (0 liên tục, -1 chỉ kiểm bind)

Default: `0`.

#### `--mount`

serve: mount gateway vào thư mục cục bộ này qua rclone và giữ foreground cho tới khi rclone thoát (cần rclone; chỉ với giao thức webdav)

#### `--rclone-arg`

serve --mount: argv bổ sung truyền cho rclone, lặp lại được (ví dụ --rclone-arg=--vfs-cache-mode=writes)

#### `--bind-test`

serve: bind cổng, báo endpoint rồi thoát (tương đương --serve-requests -1)

Default: `False`.

### tự động hóa (lifecycle, watch, git-lfs, tui)

#### `--lifecycle-action`

vòng đời: hành động phụ watchdog cho expiry & mirror

Choices: `audit`, `keepalive`, `heal`.

Default: `'audit'`.

#### `--warn-days`

lifecycle audit: cảnh báo khi expiry còn trong N ngày (mặc định 7)

Default: `7`.

#### `--extend-days`

lifecycle keepalive: kéo dài expiry thêm N ngày (mặc định 30)

Default: `30`.

#### `--watch-interval`

watch/schedule: khoảng poll tính bằng giây (mặc định 2,0)

Default: `2.0`.

#### `--max-cycles`

watch/schedule: số vòng poll có chặn trước khi thoát (0 chạy liên tục)

Default: `1`.

#### `--lfs-mode`

git-lfs: in đoạn config git hoặc chạy transfer agent JSONL tùy chỉnh

Choices: `config`, `transfer`.

Default: `'config'`.

#### `--config-file`

daemon run/schedule-recipe daemon: đường dẫn tới cấu hình daemon .json/.toml

#### `--platform`

schedule-recipe: định dạng unit cần sinh (mặc định systemd)

Choices: `systemd`, `launchd`, `windows`.

Default: `'systemd'`.

#### `--every`

schedule-recipe: chạy mỗi DURATION (ví dụ 15m, 2h); ghi đè mặc định của recipe

#### `--at`

schedule-recipe: chạy hằng ngày lúc HH:MM theo 24h (loại trừ lẫn nhau với --every)

#### `--unit-name`

schedule-recipe: tên unit/task được sinh (mặc định gft-RECIPE)

#### `--local-dir`

schedule-recipe sync-mirror: thư mục cục bộ mà sync theo lịch theo dõi

#### `--once`

tui: render một frame dashboard rồi thoát; schedule: chạy một vòng; webui: kiểm bind rồi thoát

Default: `False`.

### quản lý và kiểm chứng

#### `--destination`

ID thư mục đích

#### `--attribute`

thuộc tính nội dung cho set

#### `--value`

giá trị JSON (string, boolean, object hoặc array)

#### `--value-file`

đọc giá trị JSON từ file thay vì argv

#### `--link-id`

ID link trực tiếp

#### `--email`

register: địa chỉ email cho link đăng nhập không mật khẩu

#### `--delete-after-expiry`

set expiry: xóa đệ quy sau khi truy cập hết hạn (tùy chọn Premium)

Default: `False`.

#### `--query`

văn bản tìm kiếm

#### `--page`

info: số trang (mặc định 1)

#### `--page-size`

info: mục mỗi trang (1..1000)

#### `--sort-field`

info: trường sắp xếp listing

Choices: `createTime`, `name`, `size`, `downloads`, `mimetype`.

#### `--sort-direction`

info: -1 giảm dần, 1 tăng dần

Choices: `-1`, `1`.

#### `--content-filter`

info: lọc chuỗi con phía server

#### `--max-depth`

info: độ sâu metadata lồng (1..16)

#### `--created-after`

search: thời điểm tạo Unix sớm nhất

#### `--created-before`

search: thời điểm tạo Unix muộn nhất

#### `--recursive`

duyệt thư mục con đệ quy (các lệnh kiểu tree, links, delete và sync)

Default: `False`.

#### `--private`

public: đổi thuộc tính public của nội dung sở hữu đã chọn thành false

Default: `False`.

#### `--same-name`

dedup: chỉ khớp bản trùng khi đường dẫn cha, tên file, size và MD5 đều khớp

Default: `False`.

#### `--against-cache`

dedup: báo cáo PATH cục bộ nào trùng blob từng được tải về cache

Default: `False`.

#### `--sha256`

SHA-256 mong đợi để verify

#### `--strict`

báo lỗi UNSAFE_PATH thay vì bỏ qua mục từ xa có tên không an toàn

Default: `False`.

### xác thực và định tuyến

#### `--token-file`

đọc file token tài khoản riêng

#### `--token-pool`

đọc file pool đa-token riêng tư để xoay vòng 429 và quota gộp

#### `--token-keyring`

đọc token tài khoản từ OS keyring ('service:account' hoặc 'account')

#### `--token-stdin`

đọc một dòng token riêng tư từ stdin; chỉ cho entrypoint CLI đã cài

Default: `False`.

#### `--proxy`

proxy riêng cho cả control lẫn data

#### `--local`

doctor: preflight offline, không credential hay mạng

Default: `False`.

#### `--diff`

env: so cấu hình hiện tại với environment.json của support-bundle (hoặc thư mục bundle chứa file đó)

#### `--fix-plan`

doctor --local: thêm các lệnh cụ thể để xử lý từng check đang fail

Default: `False`.

#### `--diagnostic-file`

doctor --local: file chẩn đoán JSON riêng tư create-only

#### `--network-only`

với doctor: dò các endpoint HTTPS cố định không tạo tài khoản

Default: `False`.

#### `--network-strict`

với doctor --network-only: exit 4 nếu endpoint nào không truy cập được

Default: `False`.

#### `--auth-mode`

provider website-token cho lượt đọc nội dung (mặc định: auto = QuickJS, rồi Chromium)

Choices: `browser`, `quickjs`, `auto`, `api`.

Default: `'auto'`.

#### `--password-env`

biến môi trường chứa password của thư mục

#### `--export-token`

file credential riêng tư, create-only trừ khi --force

#### `--force`

cho phép `--export-token` ghi đè file đã tồn tại (giữ `0600`)

Default: `False`.

#### `--browser-no-sandbox`

tắt sandbox Chromium TƯỜNG MINH chỉ trong container đã cách ly

Default: `False`.

### timeout và retry

#### `-t / --timeout`

mỗi lời gọi HTTP, tính bằng giây

Default: `30`.

#### `--deadline`

hạn chót cứng của CLI tính bằng giây (mặc định: 7200 khi truyền tải, 300 với lệnh khác)

#### `-r / --retries`

số lần thử lại, 0..100: GET, upload bị từ chối với 429/5xx hoặc chưa gửi được, và tạo guest với --retry-guest; mutation không rõ ràng thì không phát lại

Default: `2`.

#### `--retry-guest`

cũng replay tạo tài khoản khách sau lỗi retryable (có thể tạo thêm guest)

Default: `False`.

### policy

#### `--policy`

guardrail policy TOML (mặc định: $XDG_CONFIG_HOME/gofile-tool/gft.policy.toml, rồi ./gft.policy.toml)

### output

#### `--json`

một tài liệu JSON có phiên bản; không spinner

Default: `False`.

#### `--format`

trình bày terminal; auto chọn rich khi có TTY, còn lại JSON

Choices: `auto`, `json`, `plain`, `rich`.

Default: `'auto'`.

#### `--no-color`

tắt màu ANSI

Default: `False`.

#### `--lang`

ngôn ngữ thông điệp (mặc định: GFT_LANG hoặc en)

Choices: `en`, `vi`.

#### `--webhook-url`

phát event JSON hoàn tất có chữ ký tới endpoint HTTPS/HTTP webhook

#### `--webhook-secret-env`

biến môi trường chứa secret HMAC-SHA256 cho --webhook-url

### trình bày terminal (JSON không đổi)

#### `--theme`

màu nhấn terminal: cyan, violet, ocean hoặc mono

Choices: `cyan`, `violet`, `ocean`, `mono`.

Default: `'cyan'`.

#### `--width`

số cột terminal, 40..1000; mặc định auto

#### `--rows`

số dòng bảng tối đa, 1..100000; mặc định 50

Default: `50`.

#### `--compact`

header trạng thái compact không panel

Default: `False`.

## Kiểm tạm: gft check / ck

```text
usage: gft check [LIST_FILE] [-p PROFILE] [OPTIONS]
```

### tham số vị trí

#### `list_file`

code/URL UTF-8, mỗi dòng một cái; tối đa 1.000.000 entry

### tùy chọn

#### `-h / --help`

in thông báo help này rồi thoát

### trình bày terminal (JSON không đổi)

#### `--theme`

màu nhấn terminal: cyan, violet, ocean hoặc mono

Choices: `cyan`, `violet`, `ocean`, `mono`.

Default: `'cyan'`.

#### `--width`

số cột terminal, 40..1000; mặc định auto

#### `--rows`

số dòng bảng tối đa, 1..100000; mặc định 50

Default: `50`.

#### `--compact`

header trạng thái compact không panel

Default: `False`.

### thực thi và budget

#### `-n / --dry-run`

xem trước offline; ghi đè c_execute đã truyền trước

#### `-x / --execute`

chủ động tải mạng thật

Default: `False`.

#### `-b / --budget / --max-bytes`

budget payload được admit dùng chung tính bằng byte

#### `-U / --unlimited`

chủ động chấp nhận không trần byte payload

Default: `False`.

#### `-j / --jobs`

link đồng thời, 1..256; mặc định tuần tự

Default: `1`.

#### `-w / --workers`

file song song mỗi link, 1..1024; jobs*workers <=4096

Default: `4`.

#### `--continue-on-error`

tiếp tục nếu một đích bị lỗi (ghi đè thiết lập trong profile)

#### `--fail-fast`

hủy các đích còn lại khi một đích bị lỗi; những việc song song đang chạy vẫn có thể hoàn tất

Default: `False`.

### chọn đích

#### `--forward`

dùng thứ tự đầu vào (ghi đè profile)

#### `--include`

glob đường dẫn tương đối cần bao gồm

#### `--exclude`

glob đường dẫn tương đối cần loại trừ

#### `--min-size`

số byte tối thiểu

Default: `0`.

#### `--max-size`

số byte tối đa

#### `--max-files`

giới hạn chọn mỗi link

Default: `10000000`.

#### `--offset`

bỏ N đích duy nhất trước khi chọn

Default: `0`.

#### `--take`

xử lý tối đa N đích duy nhất sau offset

#### `--reverse`

đảo thứ tự đích đã chọn

Default: `False`.

### lưu trữ và kiểm chứng

#### `--temp-root`

cha đã tồn tại cho thư mục chạy riêng; mặc định OS temp

#### `--lock-dir`

thư mục bền vững riêng; cùng thư mục chống chạy chồng lấn

Default: `'~/.cache/gofile-tool/download-checks'`.

#### `--min-free-bytes`

biên an toàn dung lượng trống, mặc định 64 MiB

Default: `67108864`.

#### `--refresh-links`

bỏ qua direct link đã cache và yêu cầu link mới

Default: `False`.

#### `--no-verify`

kiểm chứng chỉ theo size tường minh

Default: `False`.

#### `--verify`

bật kiểm hash (ghi đè profile)

### mạng và credential

#### `--rate / --limit-rate`

payload bytes/giây dùng chung, 0 không giới hạn

Default: `0`.

#### `--deadline`

số giây hợp tác cho toàn lượt chạy, mặc định 7200

Default: `7200`.

#### `-t / --timeout`

số giây mỗi request, mặc định 30

Default: `30`.

#### `-r / --retries`

số lần thử lại mỗi target, mặc định 2

Default: `2`.

#### `--token-file`

token tài khoản riêng đã có; nếu không thì dùng GOFILE_TOKEN

#### `--password-env`

tên biến môi trường cho password nội dung dùng chung

#### `--auth-mode`

nguồn credential: cookie trình duyệt, replay quickjs, tự dò (auto) hoặc api

Choices: `browser`, `quickjs`, `auto`, `api`.

Default: `'auto'`.

#### `--proxy`

địa chỉ proxy HTTP(S)

### báo cáo

#### `--format`

trình bày terminal; auto chọn rich khi có TTY, còn lại JSON

Choices: `auto`, `json`, `plain`, `rich`.

Default: `'json'`.

#### `--json`

JSON máy đọc được, ghi đè --format

Default: `False`.

#### `--no-color`

tắt màu ANSI

Default: `False`.

#### `--report`

báo cáo JSON riêng create-only; không bao giờ ghi đè

## Download queue bền vững: gft queue / q

```text
usage: gft queue [-h] --queue-dir QUEUE_DIR [--out OUT] [--resume] [--jobs JOBS]
                 [--workers WORKERS] [--poll-interval POLL_INTERVAL]
                 [--limit-rate LIMIT_RATE] [--deadline DEADLINE]
                 [--token-file TOKEN_FILE]
                 [--auth-mode {browser,quickjs,auto,api}] [--proxy PROXY]
                 [--json]
                 {add,list,status,cancel,run,drain,worker} [target]
```

### tham số vị trí

#### `action`

thao tác queue cần chạy

Choices: `add`, `list`, `status`, `cancel`, `run`, `drain`, `worker`.

#### `target`

content ID, URL trực tiếp hoặc ID job trong queue, tùy theo action

### tùy chọn

#### `-h / --help`

in thông báo help này rồi thoát

#### `--queue-dir`

thư mục riêng tư lưu trạng thái queue

#### `--out`

thư mục hoặc file đích

Default: `'.'`.

#### `--resume`

tiếp tục phần đã tải thay vì tải lại từ đầu

Default: `False`.

#### `--jobs`

drain: job song song, 1..128; run thực thi đúng một job

Default: `1`.

#### `--workers`

file song song mỗi job, 1..1024 (mặc định 4)

Default: `4`.

#### `--poll-interval`

khoảng thời gian worker chờ giữa hai lần kiểm tra, tính bằng giây (mặc định 5)

#### `--limit-rate`

payload bytes/giây dùng chung, 0 không giới hạn

Default: `0`.

#### `--deadline`

số giây hợp tác cho toàn lượt chạy, mặc định 7200

Default: `7200`.

#### `--token-file`

token tài khoản riêng đã có; nếu không thì dùng GOFILE_TOKEN

#### `--auth-mode`

nguồn credential: cookie trình duyệt, replay quickjs, tự dò (auto) hoặc api

Choices: `browser`, `quickjs`, `auto`, `api`.

Default: `'auto'`.

#### `--proxy`

địa chỉ proxy HTTP(S)

#### `--json`

in envelope JSON ổn định

Default: `False`.

## Plugins: gft plugin

```text
usage: gft plugin [-h] [--json] {install,list,verify} ...
```

### tham số vị trí

#### `action`

thao tác plugin cần chạy

Choices: `install`, `list`, `verify`.

### tùy chọn

#### `-h / --help`

in thông báo help này rồi thoát

#### `--json`

in envelope JSON ổn định

Default: `False`.

## Profile: gft profile / pf / config

```text
usage: gft profile [-h] [--config CONFIG] [--format {auto,json,plain,rich}]
                   [--json] [--no-color] [--theme {cyan,violet,ocean,mono}]
                   [--width WIDTH] [--rows ROWS] [--compact]
                   {init,list,show,validate,path,resolve} [name]
```

### tham số vị trí

#### `action`

thao tác profile cần chạy

Choices: `init`, `list`, `show`, `validate`, `path`, `resolve`.

#### `name`

tên profile dùng cho show và resolve

### tùy chọn

#### `-h / --help`

in thông báo help này rồi thoát

#### `--config`

file JSON profile cần đọc hoặc ghi

Default: `'~/.config/gofile-tool/profiles.json'`.

#### `--format`

trình bày terminal; auto chọn rich khi có TTY, còn lại JSON

Choices: `auto`, `json`, `plain`, `rich`.

Default: `'auto'`.

#### `--json`

in envelope JSON ổn định

Default: `False`.

#### `--no-color`

tắt màu ANSI

Default: `False`.

### trình bày terminal (JSON không đổi)

#### `--theme`

màu nhấn terminal: cyan, violet, ocean hoặc mono

Choices: `cyan`, `violet`, `ocean`, `mono`.

Default: `'cyan'`.

#### `--width`

số cột terminal, 40..1000; mặc định auto

#### `--rows`

số dòng bảng tối đa, 1..100000; mặc định 50

Default: `50`.

#### `--compact`

header trạng thái compact không panel

Default: `False`.

## Agent Skill đóng gói: gft skill / sk

```text
usage: gft skill [-h] [-o OUT] [--force] [--format {auto,json,plain,rich}]
                 [--json] [--no-color] [--theme {cyan,violet,ocean,mono}]
                 [--width WIDTH] [--rows ROWS] [--compact]
                 {show,path,list,check,install}
```

### tham số vị trí

#### `action`

thao tác skill cần chạy

Choices: `show`, `path`, `list`, `check`, `install`.

### tùy chọn

#### `-h / --help`

in thông báo help này rồi thoát

#### `-o / --out`

thư mục cha của skills cho `install` (mặc định: ./.agents/skills)

Default: `'./.agents/skills'`.

#### `--force`

ghi đè thư mục kỹ năng gofile-tool đã có sẵn

Default: `False`.

#### `--format`

trình bày terminal; auto chọn rich khi có TTY, còn lại JSON

Choices: `auto`, `json`, `plain`, `rich`.

Default: `'auto'`.

#### `--json`

in envelope JSON ổn định

Default: `False`.

#### `--no-color`

tắt màu ANSI

Default: `False`.

### trình bày terminal (JSON không đổi)

#### `--theme`

màu nhấn terminal: cyan, violet, ocean hoặc mono

Choices: `cyan`, `violet`, `ocean`, `mono`.

Default: `'cyan'`.

#### `--width`

số cột terminal, 40..1000; mặc định auto

#### `--rows`

số dòng bảng tối đa, 1..100000; mặc định 50

Default: `50`.

#### `--compact`

header trạng thái compact không panel

Default: `False`.

## Khám phá: gft commands / examples

```text
usage: gft commands [-h]
                    [--group {transfer,inspect,account,manage,links,crypto,local,legacy}]
                    [--search SEARCH] [--count]
                    [--format {auto,json,plain,rich}] [--json] [--no-color]
                    [--theme {cyan,violet,ocean,mono}] [--width WIDTH]
                    [--rows ROWS] [--compact]
                    [command]
```

### tham số vị trí

#### `command`

lệnh canonical hoặc alias tùy chọn

### tùy chọn

#### `-h / --help`

in thông báo help này rồi thoát

#### `--group`

lọc theo nhóm lệnh

Choices: `transfer`, `inspect`, `account`, `manage`, `links`, `crypto`, `local`, `legacy`.

#### `--search`

chuỗi con lệnh/ví dụ không phân biệt hoa thường

Default: `''`.

#### `--count`

in số lệnh khớp và thoát

Default: `False`.

#### `--format`

trình bày terminal; auto chọn rich khi có TTY, còn lại JSON

Choices: `auto`, `json`, `plain`, `rich`.

Default: `'auto'`.

#### `--json`

in envelope JSON ổn định

Default: `False`.

#### `--no-color`

tắt màu ANSI

Default: `False`.

### trình bày terminal (JSON không đổi)

#### `--theme`

màu nhấn terminal: cyan, violet, ocean hoặc mono

Choices: `cyan`, `violet`, `ocean`, `mono`.

Default: `'cyan'`.

#### `--width`

số cột terminal, 40..1000; mặc định auto

#### `--rows`

số dòng bảng tối đa, 1..100000; mặc định 50

Default: `50`.

#### `--compact`

header trạng thái compact không panel

Default: `False`.
