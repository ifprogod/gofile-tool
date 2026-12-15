# gofile-tool — CLI, Python SDK và MCP server cho Gofile

[![PyPI version](https://img.shields.io/pypi/v/gofile-tool.svg)](https://pypi.org/project/gofile-tool/)
[![Python](https://img.shields.io/badge/python-3.9%2B-blue.svg)](https://pypi.org/project/gofile-tool/)
[![License](https://img.shields.io/badge/license-Apache--2.0-green.svg)](LICENSE)

**Tiếng Việt (mặc định)** · [English](README.en.md) · [Chỉ mục tài liệu](docs/README.md) · [Agent Skill](skills/gofile-tool/SKILL.md)

**Phiên bản: `0.2.4` · Beta · Python ≥3.9 · Apache-2.0**

Tài liệu này dành cho phiên bản `0.2.4`. Dùng `gft --version` để kiểm tra bản đang cài;
xem [lịch sử phiên bản](https://pypi.org/project/gofile-tool/#history) trên PyPI. Mã nguồn:
[github.com/ifprogod/gofile-tool](https://github.com/ifprogod/gofile-tool) · [báo lỗi](https://github.com/ifprogod/gofile-tool/issues).

`gofile-tool` là bộ công cụ hiệu năng cao để tải xuống, upload, sao lưu chống trùng FastCDC (`gft repo`), đồng bộ hai chiều, truyền luồng UNIX pipe, đóng gói mã hóa `GFTENC02`, mở cổng giao thức cục bộ (`gft serve` HTTP 206 / WebDAV / S3), Git LFS, chống trùng và quản lý nội dung Gofile **bạn sở hữu hoặc được phép truy cập**, với kết quả JSON ổn định để tích hợp chương trình và AI agent. Lệnh viết tắt được ưu tiên là **`gft`**; **`gofile-tool`** và **`gf`** là các tên đầy đủ cùng một implementation. Kèm theo **Python SDK v3** (`Gofile` & `AsyncGofile`), **MCP v2 server** (`gft-mcp`, hỗ trợ `stdio` & `streamable-http`) và **Agent Skill chính thức** (`gft skill` / `skills/gofile-tool/SKILL.md`).

> **Tích hợp:** JSON/JSON Schema dành cho script và chương trình; `gft-mcp` dành cho MCP host; `gft skill` dành cho Claude Code / Codex / Cursor / Arena Agent. Xem [phạm vi kiểm thử](#17-test-và-kiểm-chứng) khi chọn môi trường triển khai.

---

## Mục lục

1. [Tên dự án và phạm vi](#1-tên-dự-án-và-phạm-vi)
2. [Tính năng và giới hạn](#2-tính-năng-và-giới-hạn)
3. [Yêu cầu môi trường](#3-yêu-cầu-môi-trường)
4. [Cài đặt và cập nhật](#4-cài-đặt-và-cập-nhật)
5. [Làm quen nhanh](#5-làm-quen-nhanh)
6. [Token, quyền sở hữu, mật khẩu và proxy](#6-token-quyền-sở-hữu-mật-khẩu-và-proxy)
7. [Tải xuống, lọc và batch](#7-tải-xuống-lọc-và-batch)
8. [Upload file và thư mục](#8-upload-file-và-thư-mục)
9. [Journal, resume và chống trùng](#9-journal-resume-và-chống-trùng)
10. [Băng thông, retry, timeout và hủy](#10-băng-thông-retry-timeout-và-hủy)
11. [Các lệnh quản lý](#11-các-lệnh-quản-lý)
12. [JSON, exit code, ngôn ngữ và agent](#12-json-exit-code-ngôn-ngữ-và-agent)
13. [Python SDK](#13-python-sdk)
14. [MCP stdio server](#14-mcp-stdio-server)
15. [Bảo mật và dữ liệu nhạy cảm](#15-bảo-mật-và-dữ-liệu-nhạy-cảm)
16. [Cấu trúc dự án](#16-cấu-trúc-dự-án)
17. [Test và kiểm chứng](#17-test-và-kiểm-chứng)
18. [Build và phát hành PyPI](#18-build-và-phát-hành-pypi)
19. [Xử lý lỗi thường gặp](#19-xử-lý-lỗi-thường-gặp)
20. [Tài liệu và giấy phép](#20-tài-liệu-và-giấy-phép)
21. [Terminal và hiệu năng](#21-giao-diện-terminal-và-hiệu-năng)
22. [Ví dụ queue đầy đủ](#22-hàng-đợi-download-ví-dụ-đầy-đủ)
23. [Bản đồ tài liệu và nâng cấp](#23-bản-đồ-tài-liệu-và-quy-trình-nâng-cấp)
24. [Giao diện và khám phá lệnh](#24-giao-diện-và-khám-phá-lệnh)
25. [Profile và cấu hình CLI](#25-profile-và-cấu-hình-cli)
26. [Tải tạm hàng loạt và tự dọn](#26-tải-tạm-hàng-loạt-và-tự-dọn)
27. [Streaming, Archive mã hóa, Sync, Dedup, Clone và Agent Skill](#27-streaming-archive-mã-hóa-sync-dedup-clone-và-agent-skill)
28. [Kiến trúc thế hệ mới 0.2.3 beta thử nghiệm 1: FastCDC Repo, Gateways, GFTENC02, AsyncGofile & TUI](#28-kiến-trúc-thế-hệ-mới-023-beta-thử-nghiệm-1-fastcdc-repo-gateways-gftenc02-asyncgofile--tui)

---

## 1. Tên dự án và phạm vi

| Tên | Ý nghĩa |
|---|---|
| `gofile-tool` | Distribution trên PyPI; lệnh CLI đầy đủ |
| `gft` / `gf` | Lệnh viết tắt; `gf` là alias tương thích cũ |
| `gofile_tool` | Namespace Python khi import (`Gofile`, `GofileError`, `TokenPool`) |
| `gft-mcp` | Entrypoint MCP stdio server (optional extra `[mcp]`) |
| `gft skill` (`sk`) | Quản lý và cài đặt Agent Skill chính thức tích hợp sẵn |

Dự án là **client không chính thức**, không được Gofile bảo trợ hay chứng nhận.
Công cụ không vượt quyền private, password, Premium, frozen hay giới hạn tài khoản
của dịch vụ — các hàng rào truy cập do **server quyết định**.

Các chuỗi `CONTENT_ID`, `FILE_ID`, `FOLDER_ID`, `ROOT_FOLDER_ID`, `LINK_ID` trong
ví dụ là placeholder; không chạy lệnh có tác động remote khi chưa xác định rõ đối tượng.

## 2. Tính năng và giới hạn

### Tính năng chính (`0.2.4`)

| Nhóm | Khả năng |
|---|---|
| Xác thực nhanh & Pool | Sandbox nhúng `QuickJS` (thực thi script ~80 ms, `64 MiB` RAM, không cần trình duyệt qua `--auth-mode quickjs` / `auto`), Chromium (`browser`), `api`, và `--token-pool FILE` tự xoay vòng khi gặp HTTP `429` + gộp `quota` |
| HTTP & Download | Keep-Alive `HTTPAdapter(64, 1024)`, kiểm tra size/MD5, song song `--workers 1..1024`, chia mảnh HTTP `Range` `--segments 1..128` (`os.pwrite`), partial manifest, publish atomic |
| Upload file & cây | Buffer đọc luồng `1 MiB` (giảm `16x` syscall), `--upload-region fastest`, upload đệ quy tới trần `10.000.000` file (kế hoạch giữ ~`2 KiB` RAM/file) với `--upload-workers 1..256` và băm SHA-256/MD5 đa nhân |
| Journal & Đối soát | Hỗ trợ cả JSON (`<=512 MiB`) và **SQLite WAL O(1)** (`--journal-backend sqlite`), cộng lệnh đối soát tự động sau sự cố `gft job-reconcile --apply` (`--resume --reconcile`) |
| Streaming & Archive | `stream-upload` (`su`) / `stream-download` (`sd`) qua `stdin`/`stdout` (0 byte đĩa tạm); `archive-upload` (`au`) / `archive-download` (`ad`) (`.tar.gz` + `GFTENC01` + `SafeTarExtractor`) |
| Pack & Mã hóa | `pack-upload` (`pu`) cắt mảnh Zero-Disk (`_SliceStream`, số mảnh = `ceil(kích thước / --chunk-size)`, không trần số mảnh) / `pack-download` (`pd`); `encrypt` (`enc`) / `decrypt` (`dec`) chuẩn `GFTENC01` AES-256-GCM |
| Sync, Dedup & Clone | `sync` gia tăng theo `(size, md5)` (push thay bản cũ trên remote, `--pull` chọn bản mới nhất khi trùng tên, `--mirror --yes`, `--bidirectional`); `dedup` quét/xóa file trùng phía xa; `clone` sao chép phía server không tốn băng thông |
| Queue & Check | Hàng đợi bền vững `gft queue` (`1.000.000` jobs, `drain --jobs 1..128`) và kiểm chứng tải tạm `gft check` (`1..256` jobs, tổng `<=4096` workers) |
| Quản lý & Quota | `quota` (dung lượng + `ipTraffic` trượt 30 ngày), `account`/`servers`, `mkdir`/`rename`/`set`/`copy`/`move`/`import`/`search`, `direct-link`, `clean-locks` |
| i18n, SDK v3, MCP & Skill | Thông báo lỗi/cảnh báo **tiếng Việt hoặc tiếng Anh** (`--lang vi`, `GFT_LANG`); Python SDK v3 (`Gofile`, `AsyncGofile` HTTP/2, `with Gofile(...)`, `progress_callback`); `gft-mcp` (tối đa 10 công cụ + 1 resource, `stdio` / `streamable-http`); `gft skill` |
| Repo, Gateway & Mở rộng | Kho sao lưu chống trùng FastCDC `gft repo` (`init`/`backup`/`snapshots`/`restore`/`check`), cổng cục bộ `gft serve` (HTTP 206 / WebDAV / S3), `gft git-lfs`, `gft watch`, `gft lifecycle`, `gft tui`, `GFTENC02`/`GFTENC03`, ký số Ed25519, `backup-run`/`schedule`/`plugin-list`/`controlplane-user-add`/`audit-verify`/`webui` |

### Giới hạn được công bố

- MCP chạy qua `stdio` cục bộ hoặc `streamable-http` (mặc định loopback, có chống DNS rebinding); chỉ cung cấp các công cụ đọc, tải có giới hạn và `gofile_upload` vào thư mục cố định do operator chỉ định — **không** có công cụ xóa hoặc công khai qua MCP.
- Không có daemon chạy ngầm tự động: `sync`, `queue drain` và `check` chạy tường minh theo lệnh hoặc bộ lập lịch hệ thống (cron / systemd / Task Scheduler).
- Hai endpoint `/contents/restore` và `/contents/recycle` hiện trả lỗi HTTP 404/400 trên dịch vụ Gofile thực tế và được gắn cảnh báo thực nghiệm.
- Không tự động replay mù quáng các thao tác ghi (`inflight`) khi chưa đối soát qua `job-reconcile`.
- Phạm vi kiểm thử theo nền tảng được nêu tại [mục 17](#17-test-và-kiểm-chứng).

## 3. Yêu cầu môi trường

- Hệ điều hành: **Linux và macOS** (POSIX). Windows chưa được hỗ trợ: mã nguồn dùng descriptor POSIX (`dir_fd`, `os.pwrite`, `os.fchmod`) và ngữ nghĩa symlink POSIX.
- Python **3.9 trở lên** (MCP cần **3.10+** và extra `[mcp]`).
- Khuyến nghị cài `gofile-tool[quickjs,crypto]` để có xác thực `websiteToken` bằng QuickJS (thực thi script ~80 ms, lần gọi đầu ~210 ms gồm tải script), không cần cài đặt trình duyệt Chromium 300 MB, và hỗ trợ mã hóa `GFTENC01`.
- Xác thực `browser` (tùy chọn) cần extra `[browser]`, Chromium và thư viện hệ thống tương ứng.
- Quyền đọc nguồn upload, quyền ghi thư mục output/job — thư mục tải trên POSIX phải thuộc sở hữu của bạn và **không group/world-writable**; file khóa runtime được cô lập sạch sẽ trong `/tmp/gft-locks-{uid}`.
- Mạng tới dịch vụ cho thao tác remote; `doctor --local`, `upload --dry-run`, `job-status`, `clean-locks`, `verify`, `encrypt`/`decrypt`, `skill`, `commands`, `examples`, `schema`, `completion` là thao tác **offline**.

`--auth-mode api` bỏ qua signing provider nhưng **không phải cách vượt hạn chế truy cập** — endpoint/tài khoản vẫn cần quyền hoặc gói dịch vụ phù hợp.

## 4. Cài đặt và cập nhật

### 4.1. Từ PyPI (khuyến nghị)

```bash
# Bộ cài đặt khuyến nghị nhẹ & đầy đủ (QuickJS + Mã hóa AES-256-GCM + MCP):
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version

# Hoặc cài thêm trình duyệt nếu cần --auth-mode browser:
python -m pip install --upgrade 'gofile-tool[browser,quickjs,crypto,mcp]'
python -m playwright install chromium
```

Trên Linux, nếu dùng Chromium và thiếu thư viện hệ thống:

```bash
python -m playwright install-deps chromium
```

### 4.2. Từ wheel local

```bash
python -m venv .venv
source .venv/bin/activate
python -m pip install 'gofile_tool-0.2.4-py3-none-any.whl[quickjs,crypto]'
gft --help
```

### 4.3. Cho phát triển

```bash
cd gofile-tool
python -m pip install -e '.[quickjs,crypto,browser,dev,mcp]'
python -m pytest -q
```

Sau khi di chuyển checkout, cài lại editable package (`.pth`/shebang có thể chứa
đường dẫn cũ).

## 5. Làm quen nhanh

```bash
# Metadata nội dung được phép truy cập
gft info CONTENT_ID --json

# Tải xuống với kiểm tra MD5
gft dl CONTENT_ID -o ./downloads --workers 4 --json

# Cây nội dung và danh sách link
gft tree CONTENT_ID --json
gft links CONTENT_ID --json

# Kế hoạch upload local — không gửi byte nào lên dịch vụ
gft upload ./photos --recursive --dry-run --include '*.jpg' --json

# Chẩn đoán cấu hình (không chết khi thiếu browser — tự báo cáo)
gft doctor --json
```

Alias: `i`/`ls` → `info`, `dl` → `download`, `up` → `upload`, `rm` → `delete`.

Mỗi lệnh có help riêng: `gft help upload`, `gft upload --help`, `gft help mkdir`.
Help hiển thị cú pháp và tham số bắt buộc; `gft --help` vẫn hiển thị tổng quan.

## 6. Token, quyền sở hữu, mật khẩu và proxy

### Owner token

Không có tuỳ chọn token dạng đối số dòng lệnh. Dùng `GOFILE_TOKEN` qua secret
manager, `--token-file` (file riêng tư), hoặc `--token-stdin` (đọc một dòng từ
stdin; worker nhận secret trong request JSON qua stdin, không qua argv hoặc environment). Không ghi token vào source/log/issue. Các lệnh
`account`, mutation quản lý và upload thư mục cần **owner token**; có token không
nghĩa sở hữu mọi folder — server quyết định quyền thực tế.

### Tạo guest hoặc đăng nhập bằng API token

```bash
# Tạo một guest mới và lưu account token. Hãy giữ file này để dùng lại.
gft guest --export-token ./guest.token --json

# Tài khoản thật: đăng nhập vào Gofile trên trình duyệt, lấy account/API token
# trong profile. Sau đó chạy lệnh dưới và dán token vào prompt ẩn:
gft login --export-token ./account.token --json

# Dùng lại file token cho mọi lần truyền hoặc quản lý
gft account --token-file ./account.token --json
gft upload ./document.pdf --token-file ./guest.token --json
gft download CONTENT_ID --token-file ./account.token -o ./downloads --json
```

`login` xác thực token với API trước khi lưu; không thu thập mật khẩu/email, không
phải OAuth và không tạo API key riêng. `guest` chủ động tạo một tài khoản mới;
nó bỏ qua `GOFILE_TOKEN` đang có để tránh ghi nhầm, và không chấp nhận file token.
CLI không còn nhận token thô qua argv; dùng `--token-file`, `GOFILE_TOKEN` hoặc `--token-stdin`, ví dụ `gft info CONTENT_ID --token-stdin < ./private-token.txt`. Nếu không có terminal tương tác, `login` dùng `GOFILE_TOKEN`
được cấp bởi secret manager hoặc `--token-file FILE` thay cho prompt. Nếu
`GOFILE_TOKEN` đã được đặt, `login` dùng giá trị đó và không hiện prompt; bỏ biến
này nếu muốn dán một token khác. File nhập
không được là symlink, phải là file thường; trên POSIX không được cấp quyền cho
group/others (`chmod 600 FILE` nếu cần). Trên Windows cần tự bảo vệ bằng ACL;
mode 0600 không bảo đảm tương đương. `--token-file` được ưu tiên hơn `GOFILE_TOKEN`. `--token-stdin` không dùng cùng
`--token-file`, `--token-pool`, `--token-keyring` hay `GOFILE_TOKEN` và chỉ nhận một dòng ASCII riêng tư.

File token là mật khẩu có toàn quyền: không gửi vào chat, log hay Git. `--force`
chỉ dùng khi thực sự muốn thay thế file đích; login lỗi không thay thế file cũ.
Trần/quyền Premium và rate limit vẫn do Gofile quyết định.

### Guest upload một file

```bash
gft upload ./document.pdf --export-token ./guest.token --json
```

- Guest upload **bắt buộc** `--export-token FILE` để giữ credential quản lý file
  đã upload (file create-only, mode 0600 trên POSIX).
- Chạy lại cùng lệnh khi file token đã tồn tại sẽ nhận `COLLISION` kèm hướng dẫn:
  xóa file, đổi đường dẫn, hoặc thêm **`--force`** để chủ động ghi đè.
- Credential được ghi **sớm** khi account được tạo, không chỉ khi lệnh kết thúc.
- Với `--force`, token mới được ghi vào file tạm cùng thư mục rồi thay thế đích;
  lỗi khởi tạo không xóa file cũ và đích symlink bị từ chối. Nếu process bị kill
  giữa chừng, file tạm `.gft-token-*` có thể còn dữ liệu nhạy cảm; chỉ người sở
  hữu nên kiểm tra và xóa file tạm của chính mình. Không cam kết chống mất điện.
- `upload --dry-run` không tạo file token (có warning trong envelope).
- Upload thư mục (`--recursive`) cần owner token, không tự tạo guest.

### Password nội dung

```bash
gft info CONTENT_ID --password-env GOFILE_FOLDER_PASSWORD --json
# Info trả một trang; tùy chọn listing không áp dụng cho download/tree
gft info CONTENT_ID --page 1 --page-size 100 --sort-field name --sort-direction 1 --content-filter photo --json
```

Truyền **tên biến** môi trường, không truyền password literal. Đây là hash theo
metadata protocol của dịch vụ, không phải mã hóa phía client.

### Proxy

`--proxy`/`GOFILE_PROXY` với scheme HTTP/HTTPS/SOCKS5/SOCKS5H, host và port tường
minh. Proxy explicit là tuyến **độc quyền** — không âm thầm fallback. Không có
proxy explicit, Requests có thể dùng cấu hình environment của hệ thống.

### Chẩn đoán mạng trong agent/container

* `curl -I --connect-timeout 10 https://gofile.io/` và tương tự với
  `https://api.gofile.io/`. HTTP 200 chỉ chứng minh endpoint gốc có phản hồi,
  không chứng minh nội dung cụ thể được phép tải. Thử `gft doctor --json` và
  `gft info URL --auth-mode browser --json`.
* `NETWORK_ERROR` là lỗi kết nối API, không tự chứng minh IP bị chặn. So sánh
  DNS, timeout/kết nối, TLS và mạng khác; nếu cần, dùng proxy đáng tin cậy do
  bạn quản lý qua `GOFILE_PROXY` hoặc `--proxy` (xem lưu ý ở trên). Cả browser
  và HTTP cần truy cập được proxy; không có fallback trực tiếp. Không công bố
  credential proxy hoặc token trong log.
* `WEBSITE_TOKEN_UNAVAILABLE`: cài browser và thư viện Linux theo mục 4, sau đó
  kiểm tra sandbox. Docker seccomp mặc định có thể chặn user namespace; xem
  profile opt-in và cảnh báo mở rộng syscall ở `docker/README.md`. Không tự tắt
  Chromium sandbox hoặc dùng `--privileged` để ép chạy.
* `ACCESS_DENIED` có thể do mã nội dung sai hoặc quyền không đủ; HTTP 401/403
  không xác nhận content ID tồn tại hay Premium là nguyên nhân. Kiểm tra token,
  quyền và mã nội dung, rồi tôn trọng quyết định của dịch vụ. `PREMIUM_REQUIRED`
  chỉ dùng khi service báo rõ giới hạn tier; không thử vượt hạn chế bằng browser.
* `RATE_LIMIT`: chờ và thử lại, tôn trọng Retry-After; tránh tạo nhiều guest
  account liên tục. Có thể lưu token guest bằng `--export-token` (file nhạy cảm,
  0600) và dùng lại qua `GOFILE_TOKEN` từ secret manager. Không paste token vào
  issue, terminal log công khai hoặc process arguments.

#### Kiểm tra và xử lý đường mạng bị chặn

```bash
# Không tạo account, không gửi token, không retry, không theo redirect.
gft doctor --network-only --json --timeout 10
# Tùy chọn cho automation: exit 4 nếu có endpoint không nhận được HTTP response.
gft doctor --network-only --network-strict --json --timeout 10
```

Lệnh gửi HEAD tới ba host cố định `gofile.io`, `api.gofile.io` và
`upload.gofile.io` theo cùng chính sách proxy của HTTP transport. Kết quả
`--network-strict` chỉ kiểm tra kết nối; 403 hoặc 429 vẫn là HTTP response và
không làm strict mode fail. Dữ liệu chẩn đoán được giữ trong JSON khi có lỗi.
`reachable: true` chỉ nghĩa là nhận được HTTP response (kể cả 403 hoặc 429),
không chứng minh nội dung có thể tải; `ok: true` ở envelope chỉ nghĩa là lệnh
chẩn đoán đã chạy. Store thực tế, browser, phân giải DNS phía browser và quyền
truy cập file vẫn cần kiểm tra riêng bằng `gft info`/`gft download`. Không có
proxy explicit, Requests có thể dùng proxy từ environment, nhưng browser không
nhất thiết dùng cùng proxy: với browser hãy cấu hình `GOFILE_PROXY` rõ ràng.

1. **Firewall/DNS**: nhờ quản trị viên cho phép outbound TCP 443 và DNS tới
   `gofile.io`, `api.gofile.io`, `upload.gofile.io` và các store Gofile cần
   thiết, kể cả `store-*.gofile.io` và `storeN.gofile.io`. Host/IP có thể thay
   đổi; kiểm tra cấu hình hiện tại của dịch vụ, đừng hard-code một IP. Với mạng
   IPv4/IPv6, so sánh phân giải và kết nối từng family trước khi kết luận.
2. **Proxy được phép và do bạn quản lý**: cấu hình proxy đủ quyền kết nối tới
   các host trên. Biến môi trường tránh để credential trong argv:

   ```bash
   # Lấy giá trị từ secret manager; chỉ ví dụ proxy không cần mật khẩu.
   export GOFILE_PROXY='http://proxy.internal:3128'
   gft doctor --network-only --json
   gft info 'https://gofile.io/d/CODE' --auth-mode browser --json
   gft download 'https://gofile.io/d/CODE' -o downloads --auth-mode browser --json
   ```

   `GOFILE_PROXY`/`--proxy` là exclusive: API, tải và browser dùng proxy,
   không fallback trực tiếp. Để trở lại tuyến mặc định cần chủ động bỏ cấu hình.
   Browser support cho các loại proxy/xác thực phụ thuộc Chromium/Playwright;
   test cả browser, không suy ra từ HEAD. `HTTP_PROXY`/`HTTPS_PROXY` không đảm
   bảo tuyến browser trùng với Requests.
3. **SSH tunnel SOCKS5 tới máy của bạn** (chỉ khi chính sách mạng cho phép):

   ```bash
   # Chạy trong terminal/process riêng; cần SSH key và bastion được cấp phép.
   ssh -N -D 127.0.0.1:1080 your-approved-bastion
   # Trong môi trường CÙNG container/network namespace với SSH:
   export GOFILE_PROXY='socks5h://127.0.0.1:1080'
   gft doctor --network-only --json
   gft info 'https://gofile.io/d/CODE' --auth-mode browser --json
   ```

   `socks5h` cho Requests phân giải tên qua proxy; browser dùng `socks5` tương
   ứng. SOCKS này không có xác thực: chỉ bind loopback, không expose công khai,
   dừng tunnel khi không dùng và xác nhận bastion được phép truy cập Gofile.
   Nếu firewall không cho kết nối tới proxy/bastion, cần sửa policy hoặc chuyển
   job sang môi trường được phép; không có tùy chọn client nào tự sửa firewall.
4. **TLS/proxy doanh nghiệp**: nếu nhận TLS error, nhờ admin kiểm tra trust
   store/CA, HTTPS CONNECT và chính sách kiểm tra TLS cho cả Python lẫn Chromium.
   Không tắt xác minh TLS. Với proxy bị lỗi, kiểm tra host, port, auth, DNS và
   ACL của proxy; không dùng proxy công cộng không tin cậy vì proxy thấy metadata
   kết nối và có thể nhận credential qua cấu hình không an toàn.

Với HTTP 429 `RATE_LIMIT`, giảm tần suất/đồng thời, dùng lại guest token, tôn
trọng `Retry-After` và thử lại sau. Không đổi proxy/IP để né quota hay block của
Gofile; nếu block kéo dài, liên hệ Gofile hoặc dùng tài khoản/quyền phù hợp.

## 7. Tải xuống, lọc và batch

```bash
gft download CONTENT_ID -o ./downloads --workers 16 --segments 8 --auth-mode quickjs --json

# Bộ lọc
gft dl CONTENT_ID -o ./downloads \
  --include '*.jpg' --exclude '*thumbnail*' \
  --min-size 1024 --max-size 10485760 --max-files 500 --json
```

| Flag | Ý nghĩa |
|---|---|
| `--workers` / `-w` | Số file tải đồng thời (`1..1024`, mặc định `4`) |
| `--segments` | Số phân đoạn HTTP `Range` song song trên mỗi file lớn (`1..128`, tối thiểu `1 MiB`/đoạn, ghi qua `os.pwrite`) |
| `--include` / `--exclude` | Một glob mỗi flag trên đường dẫn tương đối POSIX (`fnmatchcase`, phân biệt hoa/thường) |
| `--min-size` / `--max-size` | Kích thước tối thiểu/tối đa (byte hoặc đơn vị `MiB`/`GiB`) |
| `--max-files` | Giới hạn số file chọn (mặc định `10.000.000`; vượt quá → lỗi rõ ràng) |
| `--no-verify` | Giảm kiểm tra xuống size-only — chủ động chấp nhận rủi ro |
| `--refresh-links` | Làm mới link bị 401/403 tối đa một lần/file, có kiểm tra định danh |
| `--dry-run` | Vẫn gọi metadata (có thể cần auth) nhưng không tải nội dung |

Công cụ reserve đường dẫn (kể cả va chạm `a.part`/`a`), lock destination, xử lý
partial/Range, xác minh size + MD5 khi server cung cấp, publish atomic. File đích
khác nội dung **không bị ghi đè âm thầm** (`COLLISION`).

### Batch (`1.000.000` target & hỗ trợ `stdin`)

```bash
gft batch ./targets.txt -o ./downloads --workers 8 --auth-mode quickjs --json
cat ./targets.txt | gft batch - -o ./downloads --workers 8 --auth-mode quickjs --json
```

`targets.txt` UTF-8 (hoặc `-` để đọc từ `stdin`): mỗi dòng một URL/code, `#` là comment. Giới hạn **`1.000.000` target**, **`8.192` ký tự/dòng**. Mỗi target có thư mục output riêng; job lỗi nằm trong `data.jobs`.

## 8. Upload file và thư mục

### Một file

```bash
gft upload ./document.pdf --folder-id FOLDER_ID --upload-region fastest --auth-mode quickjs --token-file ./account.token --json
gft upload ./photo.jpg --public --export-token ./guest.token --json
```

Nguồn được mở có kiểm soát (regular file, no-follow), truyền luồng với buffer **`1 MiB`** và kiểm tra identity/hash trước/sau. `--upload-region fastest` tự thăm dò độ trễ song song để chọn endpoint upload nhanh nhất.

### Kế hoạch thư mục (offline — tới `10.000.000` file)

```bash
gft up ./photos --recursive --dry-run --include '*.jpg' --max-files 500000 --json
```

Plan báo file, path, size, source identity, danh sách thư mục, tổng byte. Quét tối đa **`10.000.000` entry**, độ sâu **`1024`**; symlink/special file bị từ chối.

### Upload thư mục thật (durable job, song song `1..256` workers + SQLite WAL)

```bash
gft up ./photos --recursive --folder-id FOLDER_ID \
  --job-dir ./transfer-jobs/photos --journal-backend sqlite \
  --upload-workers 32 --auth-mode quickjs --token-file ./account.token --json
```

1. Bắt buộc owner token (`--token-file` hoặc `--token-pool`); `--folder-id` là **bắt buộc** với `--recursive`.
2. `--job-dir` phải nằm **ngoài source**; hỗ trợ tối đa **`10.000.000` file/job** với `--journal-backend sqlite` (O(1) WAL) hoặc `json` (`<=512 MiB`).
3. Mọi file được băm SHA-256 + MD5 đa nhân trước mutation đầu tiên; upload song song qua `--upload-workers 1..256`.

## 9. Journal, resume và chống trùng

```bash
gft job-status --job-dir ./transfer-jobs/photos --json
gft job-status --job-dir ./transfer-jobs/photos --summary --json
gft job-reconcile --job-dir ./transfer-jobs/photos --apply --auth-mode quickjs --token-file ./account.token --json
gft up ./photos --recursive --folder-id FOLDER_ID \
  --job-dir ./transfer-jobs/photos --journal-backend sqlite --resume --reconcile --json
```

`job-status` trả về toàn bộ snapshot đã giải mã; `--summary` chỉ trả số thư mục, số file, số file theo trạng thái và `inflight`, nên journal SQLite hàng triệu file vẫn xem được mà không đọc dòng file nào.

Journal: `JOB_DIR/state.part.json` hoặc `JOB_DIR/state.sqlite3` (không lưu token/password). Khi tiến trình chết giữa cửa sổ POST (`inflight`), `gft job-reconcile --apply` (hoặc `--resume --reconcile`) quét tới `1.000.000` trang metadata từ xa để đối soát chính xác `(name, size, md5)` trước khi tiếp tục mà không gửi lặp file. Ngoài ra, lệnh **`gft dedup FOLDER_ID --recursive [--apply --yes]`** cho phép kiểm toán và xóa file trùng lặp toàn cục trong thư mục sở hữu.

## 10. Băng thông, retry, timeout và hủy

| Tham số | Mặc định | Phạm vi (`0.2.4`) |
|---|---:|---|
| `--limit-rate` / `--rate` | 0 | Byte/giây chung mỗi client (ví dụ `20MiB/s`); 0 = không giới hạn |
| `--timeout` / `-t` | 30 | Timeout mỗi HTTP call |
| `--deadline` | 7200s (transfer) / 300s (khác) | Hard wall-clock watchdog của CLI; SDK mặc định 300 giây |
| `--retries` / `-r` | 2 | **`0..100`**; áp cho GET + tự xoay token trong `--token-pool` khi gặp `429` |
| `--workers` / `-w` | 4 | Download / sync / pack workers, **`1..1024`** |
| `--segments` | 1 | Phân đoạn HTTP `Range` mỗi file, **`1..128`** |
| `--upload-workers` | 1 | Upload đệ quy song song, **`1..256`** |

## 11. Các lệnh quản lý

Cần owner scope (trừ `servers`); quyền Premium/feature do **server quyết định**. Dùng `--value` hoặc `--value-file`.

`move` (`PUT /contents/move`) yêu cầu tài khoản Premium trên gofile.io: guest nhận HTTP 401 `error-notPremium` → `ACCESS_DENIED` (rc 3); trong lượt kiểm thử trực tiếp 2026-12-13, tài khoản guest cũng nhận `401 error-notPremium` cho `copy` và `search`. `public --private` đưa nội dung đã public trở lại private. Thư mục cha quyết định quyền truy cập: một file nằm trong thư mục public vẫn được tài khoản khác đọc và tải, kể cả khi file đó chưa từng được công khai hoặc đã `public FILE_ID --private`; muốn ẩn file thì đặt thư mục cha về private hoặc chuyển file ra ngoài.

| Lệnh | Ví dụ |
|---|---|
| `quota` | `gft quota --token-file ./account.token --auth-mode quickjs --json` (hoặc `--token-pool`) |
| `account` / `servers` | `gft account --token-file ./account.token --json` |
| `mkdir` / `rename` / `set` | `gft mkdir ROOT_FOLDER_ID --value '"Photos"' --json` |
| `copy` / `clone` / `move` | `gft clone SHARE_CODE --destination FOLDER_ID --json` |
| `dedup` (`dd`) | `gft dedup FOLDER_ID --recursive --apply --yes --json` |
| `import` / `search` | `gft search FOLDER_ID --query photo --json` |
| `public` / `delete` (`rm`) | `gft delete FILE_ID --yes --json` |
| `direct-link` / `update-link` / `delete-link` | `gft direct-link CONTENT_ID --value '{}' --json` |
| `clean-locks` | `gft clean-locks ./downloads --json` |
| `restore` / `empty-recycle` | Endpoint thực nghiệm (có cảnh báo compatibility) |

Kết quả quản lý loại trường `auth` (có thể chứa `user:password`), cùng các trường
credential đã biết. Đường dẫn `directLink` vẫn được trả về để sử dụng; hãy coi nó là
thông tin nhạy cảm và không ghi vào log công khai.

Attribute hỗ trợ: `name`, `public`, `password`, `expiry`, `tags`, `description`,
`modTime` — giá trị/quyền thực tế phụ thuộc API. Thao tác phá hủy (`delete`,
`empty-recycle`, `delete-link`) đều yêu cầu `--yes`.

Lệnh tiện ích: `verify FILE --sha256 HASH`, `schema`, `completion bash|zsh|fish`
(trả script trong response — kiểm tra trước khi dùng). `schema` là schema của
**CLI envelope**, không phải MCP tool schema.

## 12. JSON, exit code, ngôn ngữ và agent

Lệnh CLI dùng auto mặc định: Rich trên terminal, JSON khi redirect. Riêng check
mặc định JSON ở cả hai trường hợp. Dùng `--json` cho automation;
`--format auto|json|plain|rich`, `--no-color` được hỗ trợ.

```json
{
  "schema_version": "1",
  "ok": true,
  "command": "upload",
  "data": { "planned": true, "operation": "upload", "files": [], "total": 0, "total_bytes": 0, "failed": 0 },
  "error": null,
  "warnings": []
}
```

Schema authoritative: `src/gofile_tool/schema.json` (đóng trong wheel, xem
`gft schema --json`). `info` giữ envelope dịch vụ → metadata ở `data.data`;
download ở `data.files`; batch ở `data.jobs`. Luôn kiểm tra **exit code và `ok`**.

| Exit code | Ý nghĩa |
|---:|---|
| 0 | Thành công |
| 2 | Input/path không hợp lệ, `COLLISION`, `UNSAFE_PATH` |
| 3 | Auth/access, not-found, password, expiry/frozen/Premium |
| 4 | Network, rate limit, deadline, busy |
| 5 | Partial failure, integrity failure |
| 6 | Schema/internal/filesystem/provider/worker |
| 130 | Đã hủy (Ctrl+C) |

### Ngôn ngữ thông báo (i18n) — `--lang vi|en`

Thông báo lỗi và cảnh báo có thể là **tiếng Việt hoặc tiếng Anh**; **mã lỗi**
(`COLLISION`, `PREMIUM_REQUIRED`…), exit code và trường dữ liệu **không được dịch**.

```bash
gft dl CONTENT_ID -o ./downloads --lang vi --json
GFT_LANG=vi gft up ./document.pdf --export-token guest.token --json
```

- Thứ tự ưu tiên: `--lang` > `GFT_LANG` > mặc định `en`.
- Python SDK: `from gofile_tool import i18n; i18n.set_language("vi")`.
- `error.message` và `warnings` được dịch; `error.code`, `http_status` và
  `api_status` không được dịch. Vì status do server trả về có thể chứa thông tin
  nhạy cảm, chỉ các giá trị cố định được client biết được giữ trong `api_status`:
  `ok`, `error-rateLimit`, `error-notPremium`, `error-token`, `error-wrongToken`,
  `error-accountId`, `error-notFound`, `error-notOwner`, `error-owner`, `error-limits`.
  Các lỗi owner/quota được phân loại `ACCESS_DENIED`, không tự thử lại, kể cả HTTP 200. Status khác không được
  phản chiếu: `api_status` là `null` và message ghi status không được nhận diện.
  Đây là thay đổi có thể gây lỗi tương thích cho consumer dựa vào status chưa biết; phân loại
  lỗi dựa trên HTTP vẫn được giữ.

### Agent

Gọi subprocess với timeout ngoài rồi parse JSON (xem `examples/cli_download.py`).
Không parse bảng terminal, không đặt secret vào prompt/log. **Đây là tích hợp CLI,
không phải MCP** (xem mục 14).

Các lệnh frontend `check`, `profile`, `commands` và `examples` không nhận `--lang`;
ngôn ngữ tên cột không thay đổi theo lựa chọn ngôn ngữ thông báo.

## 13. Python SDK

Gói có marker PEP 561 để type checker nhận diện annotation. SDK v3 (`0.2.4`) hỗ trợ context manager `with Gofile(...) as client:`, `TokenPool`, `progress_callback` và đầy đủ phương thức đồng bộ/streaming/mã hóa/dedup/clone (tài liệu cũ và `examples/sdk_v2_workflows.py` gọi cùng API này là “SDK v2”):

```python
import io
from gofile_tool import Gofile, GofileError, TokenPool, i18n

i18n.set_language("vi")
pool = TokenPool(["token_primary", "token_backup"])

with Gofile(
    token_pool=pool,
    auth_mode="auto",
    timeout=20,
    deadline=600,
    limit_rate=20 * 1024 * 1024,
    progress_callback=lambda chunk, total: None,
) as client:
    try:
        quota = client.quota()
        files = client.download("CONTENT_ID", "downloads", workers=16, segments=8)
        client.stream_upload(io.BytesIO(b"hello"), "note.txt", folder_id=quota["root_folder"])
        dedup_report = client.dedup(quota["root_folder"], recursive=True, apply=False)
    except GofileError as error:
        print(error.code, error.retryable, error.as_dict()["message"])
```

Upload job quy mô lớn với SQLite WAL + đối soát tự động:

```python
import threading
from gofile_tool import Gofile

cancel = threading.Event()
with Gofile(auth_mode="quickjs", deadline=3600, cancel_event=cancel) as client:
    result = client.upload_tree(
        source="photos",
        destination="FOLDER_ID",
        job_dir="transfer-jobs/photos",
        journal_backend="sqlite",
        workers=32,
        resume=True,
        reconcile=True,
        include="*.jpg",
    )
```

## 14. MCP stdio server

**MCP server thật** qua MCP Python SDK 2.3.x — entrypoint **`gft-mcp`**
(Python ≥ 3.10, extra `[mcp]`). `gft-mcp` hỗ trợ `--auth-mode quickjs` (không cần trình duyệt), transport `stdio` (mặc định) hoặc `streamable-http`, và tối đa **10 công cụ** phân quyền tường minh cùng 1 resource xem trước:

```bash
python -m pip install 'gofile-tool[mcp,quickjs]'
gft-mcp --read-root /ABS/gofile-mcp/read
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --auth-mode quickjs
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --allow-tree --allow-account \
  --download-root /ABS/gofile-mcp/downloads --allow-upload --upload-folder-id FOLDER_ID \
  --auth-mode quickjs --download-workers 8 --download-segments 4
gft-mcp --read-root /ABS/gofile-mcp/read --allow-network --allow-pack --allow-repo --allow-resources \
  --transport streamable-http --host 127.0.0.1 --port 8000 --path /mcp --auth-mode quickjs
```

| Tool | Điều kiện kích hoạt | Phạm vi (`0.2.4`) |
|---|---|---|
| `gofile_plan_upload` | Luôn bật | Kế hoạch metadata local tới `10.000.000` file, không mạng |
| `gofile_job_status` | Luôn bật | Tóm tắt journal JSON/SQLite hoặc queue (nhận `directory` hoặc `job_dir`) |
| `gofile_info` | `--allow-network` + `GOFILE_TOKEN` | Metadata phân trang (`page`, `page_size`) đã lọc sạch secret |
| `gofile_tree` | `+ --allow-tree` | Duyệt đệ quy danh sách file có lọc `include`/`exclude` |
| `gofile_quota` | `+ --allow-account` | Dung lượng + lưu lượng `ipTraffic` trượt 30 ngày (chỉ đọc) |
| `gofile_dedup` | `+ --allow-account` | Kiểm toán file trùng `(size, md5)` chỉ đọc (`apply=False`) |
| `gofile_pack_inspect` | `+ --allow-pack` | Đọc manifest `.gftpack.json`, digest Merkle và khả năng phục hồi Reed-Solomon (chỉ đọc) |
| `gofile_repo_snapshots` | `+ --allow-repo` | Liệt kê snapshot của kho FastCDC; kho mã hóa cần `key_env` |
| `gofile_download` | `+ --download-root` | Tải không ghi đè, hỗ trợ `1..1024` workers & `1..128` segments |
| `gofile_upload` | `+ --allow-upload --upload-folder-id` | Upload một file từ `read_root` vào đúng thư mục cố định (`public=False`) |
| resource `gofile://content/{code}` | `+ --allow-resources` | Xem trước metadata hoặc tối đa `64 KiB` nội dung UTF-8 (chỉ đọc) |

Mọi cờ được cố định lúc khởi động bởi operator, không bao giờ do model điều khiển. `--scope` giới hạn server theo phạm vi đã cấp; kết quả bị chặn bởi `--max-result-bytes` (`RESULT_TOO_LARGE`) và `--max-concurrent` (`BUSY`). Bind loopback qua HTTP kiểm tra `Host` (`421`) và `Origin` (`403`).

Chi tiết: [hướng dẫn MCP](docs/guides/mcp.vi.md). Dùng `gft-mcp` (có gạch nối), không có lệnh `gft mcp`.

## 15. Bảo mật và dữ liệu nhạy cảm

- Chỉ thao tác trên dữ liệu được phép; không bypass entitlement/password/private.
- Giữ token/password ngoài source, argv dễ lộ, log, issue, gói publish.
- Link, filename, remote ID, journal cũng có thể nhạy cảm.
- POSIX: descriptor anchoring/no-follow; fallback Windows yếu hơn trước race.
- MD5 chỉ là kiểm tra tương thích provider, không chứng minh tính xác thực hay
  chống collision chủ động. Để kiểm tra nội dung đáng tin cậy, đối chiếu SHA-256
  từ nguồn độc lập bằng `gft verify FILE --sha256 HASH`. SHA-256 cũng được dùng
  cho local hash/roundtrip.
- Advisory lock không ngăn process cùng quyền cố tình phá. Trên POSIX, khóa
  runtime nằm trong `{tempdir}/gft-locks-{uid}` (`0700`) nên thư mục đích không
  còn file `.gft-lock-*`; `gft clean-locks [DIRECTORY]` chỉ xóa khóa không còn
  tiến trình nào giữ và báo số khóa còn bận trong `busy`.
- Chromium sandbox giữ mặc định; `--browser-no-sandbox` là opt-in nguy hiểm,
  chỉ dùng trong container cách ly đã đánh giá.
- Không gắn `ok=true` cho mutation chỉ vì đã gửi request xong mất kết nối.

Đọc [SECURITY.md](SECURITY.md) trước khi chạy unattended với dữ liệu quan trọng.

## 16. Cấu trúc dự án

```text
gofile-tool/
├── README.md · README.en.md     # tài liệu chính (VI mặc định, EN song song)
├── pyproject.toml               # metadata, deps, extras [quickjs,crypto,browser,mcp,http2,zstd,keyring,all,dev,release], entrypoints
├── skills/gofile-tool/          # Agent Skill chính thức tích hợp sẵn (SKILL.md + references + scripts)
├── src/gofile_tool/             # 244 module runtime, 43 package
│   ├── api/                     # transport/ (HTTPAdapter pool), contents/, management, quota, dedup/clone, network_probe
│   ├── authentication/          # QuickJS (~80 ms script eval), Browser Chromium, TokenPool (429 rotation), token_file, keyring_store
│   ├── transfers/               # upload/download, download_worker/, upload_tree/, sync/, archive/ (SafeTarExtractor), pack/, repo/, crypto/ (GFTENC01/02), envelope/ (GFTENC03)
│   ├── filesystem/              # path policy, guarded source/store, zero-litter {tempdir}/gft-locks-{uid}
│   ├── jobs/                    # journal/ (JSON + SQLite WAL), reconcile, download_queue/, temp_downloads/, backup_spec/, scheduler, watcher, lifecycle, webhooks
│   ├── gateways/ · storage/     # gft serve (HTTP 206 / WebDAV / S3) · backend lưu trữ cho backup job
│   ├── cli/                     # parser/, engine/, supervisor/, extended_commands/, command_handlers/, command_help/, profiles, skill_cli
│   ├── skill/                   # bản đóng gói Agent Skill trong wheel/sdist cho `gft skill`
│   ├── integrations/            # git_lfs.py · mcp/ (launcher, policy, scopes, server/ — 10 công cụ + resource)
│   ├── client/ · core.py        # public SDK v3 facade · compatibility exports
│   ├── i18n/                    # catalog thông báo VI/EN
│   ├── controlplane/ · plugins/ · observability/ · webui/
│   ├── async_client.py          # AsyncGofile HTTP/2
│   ├── errors.py                # structured errors + exit codes
│   └── schema.json              # JSON Schema v1 của CLI envelope
├── tests/                       # 292 module: unit (232) · contract (28) · security (20) · integration (12) + fixtures/support
├── tools/                       # dev.py, quality/ (docs, package, provenance, benchmark), smoke/ (live, opt-in)
├── typings/                     # stubs cho requests-toolbelt
├── docs/                        # reference · guides · development · PYPI_OVERVIEW/DESCRIPTION
└── examples/                    # cli_download.py · python_client.py · sdk_v2_workflows.py
```

Quy ước: `snake_case` (module/function), `PascalCase` (class), tên theo trách
nhiệm; script: `run_` (orchestration), `validate_` (smoke), `check_` (guard).
Comment giải thích contract/invariant thay vì mô tả dòng code.

## 17. Test và kiểm chứng

Contributor có thể chạy toàn bộ quality gate bằng `python tools/dev.py check`;
xem [developer workflow](docs/development/workflow.md) để setup và chạy từng tác vụ.

```bash
python -m pip install -e '.[dev,all]'
python -m pytest -q                                          # suite offline
python -m pytest --cov=gofile_tool --cov-branch --cov-fail-under=100 --cov-report=term-missing
python -m ruff check src tests tools examples typings
python -m ruff format --check src tests tools examples typings
python tools/dev.py check                                    # toàn bộ quality gate
```

- Suite offline (`2,613` test được thu thập trong `292` module) không cần
  token/mạng. Quality gate yêu cầu coverage 100% statement + branch cho runtime
  code (`fail_under=100`); kết quả và số test thực tế phụ thuộc checkout, môi
  trường và lệnh chạy.
- Local HTTP fixtures: crash subprocess, phản hồi hỏng, thay nguồn, lock,
  throttling, refresh identity, i18n, error mapping — đều có regression test.
- Live smoke với fixture thuộc sở hữu test (opt-in): `tools/smoke/validate_live_*.py`.
- Matrix CI: Ubuntu/macOS × Python 3.9–3.14 — push repo và chạy CI để kiểm chứng
  nền tảng. Windows chưa nằm trong matrix và chưa được hỗ trợ: mã nguồn dùng
  descriptor POSIX (`dir_fd`, `os.pwrite`, `os.fchmod`) nên bộ test chưa chạy được
  trên Windows. Docker runtime và soak dài cần được kiểm tra riêng trước khi triển khai.

```bash
python tools/quality/run_python_matrix.py
```

## 18. Build và phát hành PyPI

```bash
python -m pip install build twine
python -m build
python -m twine check --strict dist/*
python tools/quality/check_release_artifacts.py --artifacts dist
```

`python -m build` là build thông thường; sdist do setuptools tạo có thể khác
hash giữa hai lần. Workflow release build từ hai source archive độc lập với cùng toolchain và
`SOURCE_DATE_EPOCH`, chuẩn hoá gzip/tar bằng
`tools/quality/reproducible_sdist.py`, rồi so sánh hai bộ artifact. Đây không
chứng minh reproducible giữa các toolchain/máy khác nhau. Công cụ chuẩn hoá chỉ
nhận artifact build local tin cậy và không ghi đè output đã tồn tại.

Long description PyPI được **biên soạn riêng trong docs/PYPI_OVERVIEW.md** (`tools/quality/build_pypi_description.py`,
CI check tính đồng bộ). Quy trình phát hành (tóm tắt):

1. Version chưa từng upload (PEP 440); CHANGELOG cập nhật đầy đủ.
2. `pytest` + coverage 100% + ruff + `twine check` + clean-install wheel trong venv mới.
3. Artefact không chứa token/journal/cache dữ liệu thử.
4. Upload TestPyPI → verify → PyPI; **không thể upload đè version đã tồn tại** —
   bản fix là version mới (ví dụ `0.2.0` → `0.2.1`), yanked chứ không xóa bản cũ.

Trước khi upload: chạy đủ 5 kiểm tra ở mục 17 và các lệnh trên; sau khi đăng,
chạy smoke `gft --version` từ bản cài mới; chỉ yank release cũ khi có lý do
và quyền phê duyệt riêng.

Workflow release cũng tạo CycloneDX SBOM cho một lần resolve **default runtime**
trong venv riêng từ wheel; SBOM không bao gồm các extra/dev chưa cài và không
thay cho provenance hay chữ ký. Tool SBOM pin version trực tiếp, không đồng nghĩa
toàn bộ dependency của tool đã được pin bằng hash.

Tham khảo [quy trình phát hành](docs/development/releasing.md) để đóng gói và upload.

## 19. Xử lý lỗi thường gặp

| Hiện tượng | Cách xử lý |
|---|---|
| `gft` không có trong PATH | Kiểm tra environment đã kích hoạt; thử `python -m gofile_tool --help` |
| `COLLISION` với `--export-token` | File token đã tồn tại: giữ bản cũ an toàn, dùng đường dẫn mới; chỉ `--force` khi cố ý thay thế |
| `File or directory not found` | Sai đường dẫn file/thư mục — thông báo nêu rõ đích bị thiếu |
| `Cannot safely open upload source` / `Source symlinks are not allowed` trên macOS | `/tmp`, `/var`, `/etc` là symlink hệ thống; nguồn nằm trực tiếp trong thư mục symlink bị từ chối — dùng đường dẫn thật (`/private/tmp/...`) |
| `WEBSITE_TOKEN_UNAVAILABLE` | Cài `gofile-tool[browser]` + `python -m playwright install chromium`; `gft doctor` báo trạng thái chi tiết |
| `ACCESS_DENIED` | Kiểm tra token, quyền và mã nội dung; HTTP 401/403 không chứng minh content ID tồn tại hay Premium là nguyên nhân |
| `PREMIUM_REQUIRED` | Dịch vụ báo rõ thao tác cần cấp tài khoản khác; không thử vượt hạn chế |
| `AUTH_REQUIRED` khi upload thư mục | Cần owner token + `--folder-id` + `--job-dir` |
| `AUTH_REQUIRED` với `gft repo snapshots`/`check` | Kho mã hoá cần `--key-env` cho mọi hành động (metadata snapshot cũng được mã hoá) |
| `PASSWORD_REQUIRED` | Đặt password vào biến môi trường, truyền tên biến qua `--password-env` |
| `COLLISION` khi tải | File đích khác nội dung — đổi thư mục output hoặc tự đối soát |
| `BUSY` | Process khác đang giữ lock destination |
| Source changed / plan mismatch | Dừng ghi source, lập plan mới; không ép bỏ kiểm tra toàn vẹn |
| Job có `inflight` | Đối soát remote trước; không xóa journal để replay mù |
| `DEADLINE` | Kiểm tra journal/trạng thái remote trước khi tăng `--deadline` |
| Muốn thông báo tiếng Việt | Thêm `--lang vi` hoặc đặt `GFT_LANG=vi` |
| Không có `gft mcp` | Dùng `gft-mcp` (Python ≥ 3.10 + extra `[mcp]`) |

Khi báo lỗi: version, OS/Python, lệnh đã redact, `error.code`, input tối thiểu.
Không gửi token, password, URL riêng tư hay journal chưa xem xét.

## 20. Tài liệu và giấy phép

- [English README](README.en.md) · [Chỉ mục tài liệu](docs/README.md)
- [CLI reference](docs/reference/cli.md) · [Automation contract](docs/reference/automation_contract.md) · [Giới hạn runtime](docs/reference/limits.md)
- [Migration](docs/guides/migration.md) · [MCP guide](docs/guides/mcp.vi.md)
- [Architecture](docs/development/architecture.md) · [Testing](docs/development/testing.md)
- [Changelog](CHANGELOG.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

Giấy phép [Apache License 2.0](LICENSE). Thông báo MIT của phần code gốc được giữ
tại [LICENSES/MIT-original.txt](LICENSES/MIT-original.txt); xem [NOTICE](NOTICE).

Dự án không tự nhận là client chính thức của Gofile và không cam kết vượt giới hạn
của dịch vụ.

## 21. Giao diện terminal và hiệu năng

![GFT terminal preview](docs/assets/cli-preview.svg)

Minh họa terminal bằng dữ liệu giả lập; không phải kết quả tải mạng thực.

### Chế độ hiển thị

- **Auto:** terminal dùng Rich; khi pipe/redirect thì dùng một JSON document, không ANSI.
- **Rich:** bảng kết quả, trạng thái rõ chữ, size theo đơn vị nhị phân và màu có chừng mực.
- **Plain:** text đơn giản cho terminal hạn chế; không cần hiểu màu để phân biệt lỗi/thành công.
- **JSON:** giữ nguyên schema và mọi file result; dùng cho automation và lưu kết quả đầy đủ.

```bash
gft doctor --local --format rich
gft info CONTENT_ID --format plain
gft download CONTENT_ID -o ./downloads --format rich --no-color
gft download CONTENT_ID -o ./downloads --json > result.json
gft help download
```

Bảng Rich mặc định giới hạn 50 hàng (tùy chỉnh `--rows 1..100000`, `--width 40..1000`) để terminal không bị ngập khi tải/list nhiều file;
footer báo số hàng đang hiển thị. Đây chỉ là giới hạn trình bày, không bỏ kết quả khỏi
JSON hoặc bỏ file khỏi tác vụ. Tên file hiển thị như text, không thực thi Rich markup.
`--no-color` và NO_COLOR tắt màu; JSON không có spinner hoặc banner chen vào.

### Hiểu đúng tiến độ và tốc độ

Spinner chỉ cho biết command còn hoạt động, không phải phần trăm tải. Công cụ không
bịa ETA hay throughput chưa đo. `--workers 1..1024` điều khiển số file song song, trong khi **`--segments 1..128`** chia mảnh HTTP `Range` song song trên từng file lớn (`>= 1 MiB`/mảnh, ghi qua `os.pwrite`) và **`--upload-workers 1..256`** tăng tốc upload đệ quy.

Streaming không nạp toàn bộ payload vào RAM (`1 MiB` read buffer). Help/version không cần import Requests,
Playwright, QuickJS hay MCP.

## 22. Hàng đợi download: ví dụ đầy đủ

Từ `0.2.3`, hàng đợi tải xuống là lệnh hạng nhất **`gft queue`** (`gft q`) đồng thời giữ tương thích `python -m gofile_tool.jobs.download_queue`:

```bash
gft queue add CONTENT_ID --queue-dir ./jobs-download --out ./downloads --workers 16
gft queue list --queue-dir ./jobs-download
gft queue status JOB_ID --queue-dir ./jobs-download
gft queue run JOB_ID --queue-dir ./jobs-download --token-file ./owner.token --auth-mode quickjs
gft queue drain --queue-dir ./jobs-download --jobs 8 --token-file ./owner.token --auth-mode quickjs
gft queue cancel JOB_ID --queue-dir ./jobs-download
gft queue run JOB_ID --queue-dir ./jobs-download --token-file ./owner.token --auth-mode quickjs --resume
```

Thay `JOB_ID` bằng ID trả từ `add`/`list`. Giới hạn **`1.000.000` job/queue**, **`512 MiB`/journal**, **`1..1024` file workers**, và **`1..128` jobs song song** với `gft queue drain --jobs`. Job bind fingerprint tài khoản, không lưu token/password/direct links. Hướng dẫn chi tiết: [queue operations](docs/guides/operations-and-queue.en.md).

## 23. Bản đồ tài liệu và quy trình nâng cấp

- Mới bắt đầu: [cài đặt/nâng cấp/gỡ bỏ](docs/guides/installation.vi.md).
- Cần mọi flag/default: [catalog parser](docs/reference/cli-options.md).
- Tích hợp Python: [SDK lifecycle và exception](docs/guides/python-sdk.vi.md).
- Chẩn đoán/recovery: [troubleshooting](docs/guides/troubleshooting.vi.md).
- Chuyển từ 0.2.1: [migration](docs/guides/migration.md); MCP dependency đổi SDK 1.30 → 2.3.
- Phát hành: [release procedure](docs/development/releasing.md), build từ commit sạch,
  kiểm artifact và cài wheel trong môi trường riêng trước khi publish.

Không có repository hoặc website docs công khai được cấu hình hiện tại. Các link tài liệu
ở đây dùng trong source checkout/sdist; mô tả PyPI là bản độc lập, chỉ dùng URL công khai thật.
Kiểm tra schema/exit code, không parse bảng terminal hoặc câu lỗi được dịch. Trước nâng cấp,
back up private token/journal; không replay mutation chưa rõ kết quả để “thử phiên bản mới”.

## 24. Giao diện và khám phá lệnh

[Workflow CLI đầy đủ](docs/guides/cli-workflows.vi.md) ·
[Catalog option sinh từ parser](docs/reference/cli-options.md) ·
[English workflows](docs/guides/cli-workflows.en.md).

```bash
gft commands --group transfer
gft examples dl
gft commands --format rich --theme violet --width 100 --rows 12 --compact
gft ck -p weekly --format rich --theme ocean
```

`commands` liệt kê lệnh, nhóm, alias và ví dụ; `examples COMMAND` lọc theo lệnh/alias.
Thêm `--group` hoặc `--search` để tìm nhanh. Tất cả là offline, không thực thi ví dụ,
không tạo account/client/token. Remote examples vẫn cần quyền khi operator chạy thật.

| Tùy chọn | Phạm vi và tác dụng |
|---|---|
| `--theme cyan/violet/ocean/mono` | Accent Rich cố định; mono không màu |
| `--width 40..1000` | Độ rộng kết quả Rich; mặc định tự nhận terminal |
| `--rows 1..100000` | Giới hạn dòng bảng Rich, mặc định 50; không cắt JSON/plain |
| `--compact` | Header một dòng thay vì panel, không che lỗi/cảnh báo |
| `--json` | Dữ liệu đầy đủ, ưu tiên hơn format; không ANSI/spinner |
| `--no-color` / `NO_COLOR` | Vô hiệu màu độc lập với theme |

Các bảng files, check jobs, targets preview, profile names và command catalog có
renderer riêng. Các cấu trúc khác vẫn hiển thị JSON. Tên file/target là literal Text,
không thực thi markup. Theme/rows/width không đổi bộ lọc file, worker, rate hoặc dữ liệu.
Check vẫn mặc định JSON; profile/catalog mặc định auto (Rich ở terminal, JSON khi pipe).
Presentation không đổi layout help. Spinner hiện có chỉ ở supervisor; không tạo progress
phần trăm/ETA giả cho check/local commands. Preview check được gắn nhãn PREVIEW.

Thêm lệnh profile:

```bash
gft profile path
gft pf resolve weekly
gft config list --format rich --theme violet
```

`profile`, `pf`, `config`, `profiles` cùng một nhóm lệnh. `path` chỉ xem đường dẫn và
trạng thái tồn tại, không tạo/read config. `resolve` xem command, target và argv từ
options **đang lưu**, không gọi mạng/nạp token, không phải trace của một invocation
khác hoặc toàn bộ SDK defaults. Configured paths/metadata có thể nhạy cảm: bảo vệ log.
Các profile vẫn không lưu execute/yes/force consent; tải thật cần `-x` từ lời gọi hiện tại.

## 25. Profile và cấu hình CLI

Không cần lặp một chuỗi cờ dài cho mỗi lần chạy. Lệnh chính thống là **`gft`**;
`gf` cũng dùng được. Tên cũ `gft-check-downloads` vẫn tương thích nhưng không còn
là cú pháp khuyến nghị. Các lệnh/cờ cũ vẫn hoạt động.

| Công việc | Cú pháp ngắn |
|---|---|
| Tải file/folder để giữ lại | `gft dl CODE -o downloads` (`d` cũng là download) |
| Upload | `gft up FILE` (`u` cũng là upload) |
| Kiểm chứng tải rồi xóa | `gft ck links.txt` (`check` là tên đầy đủ) |
| Tạo cấu hình mẫu | `gft profile init` |
| Liệt kê / xem / kiểm tra cấu hình | `gft profile list`, `gft profile show weekly`, `gft profile validate` |
| Dùng cấu hình cho bất kỳ lệnh | `gft dl CODE -p fast` |
| Tải tạm bằng cấu hình, cho phép thực thi rõ ràng | `gft ck -p weekly -x` |
| Help tập trung | `gft help ck`, `gft help dl`, `gft profile --help` |

### Profile: thiết lập một lần, lần sau gõ ngắn

`gft profile init` tạo file JSON **create-only**, không ghi đè file có sẵn, quyền
0600 trên POSIX: `~/.config/gofile-tool/profiles.json`. Chỉnh bằng trình soạn thảo;
không chạy Python/shell trong file này. `--config FILE` chọn file khác cho lệnh
profile hoặc cho một lời gọi `-p NAME`. Không có `-p` thì không tự đọc cấu hình,
không thay đổi hành vi lệnh cũ. Profile dùng được cho toàn bộ nhóm lệnh CLI.

```json
{
  "version": 1,
  "profiles": {
    "weekly": {
      "command": "check",
      "target": "links.txt",
      "options": {
        "token-file": "/private/owner.token",
        "max-bytes": "10GiB",
        "jobs": 2,
        "workers": 4,
        "deadline": "2h",
        "min-free-bytes": "1GiB"
      }
    },
    "fast": {
      "command": "download",
      "options": {"workers": 8, "limit-rate": "5MiB/s"}
    }
  }
}
```

Tên profile: chữ/số/`_`/`-`, tối đa 64 ký tự. `options` dùng tên cờ dài **không có
`--`**. Cờ có giá trị nhận string/number; cờ bật/tắt nhận boolean (true = thêm cờ,
false = bỏ cờ). Không tự nội suy biến môi trường, `~`, include file hay câu lệnh;
đường dẫn tương đối tính theo **working directory lúc chạy**, không theo file JSON.
Dùng đường dẫn tuyệt đối cho scheduler. Config tối đa **16 MiB**, phải là file thường,
không symlink; lỗi cấu hình không in lại giá trị bí mật.

**Ưu tiên:** cờ hiện tại > options trong profile > mặc định CLI. Target hiện tại
thay target profile. Có thể chỉ gõ `gft -p weekly` để lấy command từ profile.
Nếu ghi command rõ ràng, command/alias phải khớp profile để tránh chạy nhầm tác vụ.
`--unlimited` ghi đè ngân sách trong profile và ngược lại. `--verify` ghi đè
`no-verify`; `--continue-on-error` ghi đè `fail-fast`; `--forward` ghi đè `reverse`.
Cờ ngắn có giá trị có thể viết `-j4`, `-w8`, `-pweekly`.

Không cho lưu `execute`, `yes`, `force`, token/password thô, `token-stdin`,
`export-token`, raw `value`, tắt sandbox hay proxy kèm user/password trong profile.
Chỉ lưu **đường dẫn** `token-file` hoặc **tên biến** `password-env`; bí mật ở ngoài
config. Consent tải thật vẫn cần `-x` mỗi lần; thao tác cần `--yes` vẫn phải truyền
trực tiếp. Profile không tạo daemon, lịch chạy hay tài khoản. `profile validate`
kiểm tra cấu trúc/tên cờ/kiểu và preflight cấu hình check, không kiểm chứng mạng,
quyền sở hữu hay bảo đảm mọi lệnh remote sẽ thành công.

### Cờ bổ sung và đơn vị

- Chung: `-w` workers, `-t` timeout, `-r` retries, `--rate` alias `--limit-rate`;
  `-n` alias `--dry-run` cho transfer hiện có; `--verify` bật lại hash khi profile tắt.
- Byte: `--min-size 1MiB`, `--max-size 2GiB`, `--rate 5MiB/s`. `KB/MB/GB/TB`
  là thập phân; `KiB/MiB/GiB/TiB` là nhị phân. Byte size phải ra số byte nguyên;
  số byte thuần vẫn được hỗ trợ. Rate có thể là số lẻ; `0` không giới hạn rate.
- Thời gian: `--timeout 30s`, `--deadline 2h`; chấp nhận `s/m/h/d` hoặc giây thuần.
- Riêng check: `-x` execute, `-n`/`--dry-run` preview offline, `-b`/`--budget` alias `--max-bytes`, `-U` unlimited,
  `-j` jobs, `--offset N` bỏ N link đã loại trùng, `--take N` lấy tối đa N link,
  `--reverse` đảo phần đã chọn, `--forward` dùng thứ tự gốc.
- `--fail-fast` hủy hợp tác sau link lỗi đầu tiên; mặc định tiếp tục các link khác.
  Chế độ song song có thể có link đang chạy; không hứa dừng tức thì hay rollback.
- `--report FILE` tạo JSON report riêng tư, **không ghi đè**, kể cả symlink;
  stdout vẫn có kết quả. Hãy chọn tên report mới cho mỗi lượt. Trùng report đã có
  bị từ chối trước khi tải. Report ghi lỗi có thể làm exit code thành 6.

Ví dụ ngắn: `gft ck -p weekly -x -j4 --take 20 --budget 2GiB`.
`--json` ép JSON kể cả khi profile chọn format khác; check cũng nhận `--format auto`.
Help check chia nhóm execution/budget, selection, storage, network, report.
Completion bash/zsh/fish cũng có check/profile, cờ ngắn và cờ mới.

## 26. Tải tạm hàng loạt và tự dọn

Lệnh bổ sung **`gft check`** (hoặc `python -m gofile_tool.jobs.temp_downloads`)
chạy một lượt rồi thoát, phù hợp dùng tay, cron hoặc Windows Task Scheduler.
Đây là **kiểm chứng download**, không phải API gia hạn và không bảo đảm reset retention.
Theo [FAQ Gofile](https://gofile.io/faq), nội dung miễn phí có thời gian không hoạt động
10 ngày và các lượt tải có thể giúp giữ nội dung lâu hơn; nhà cung cấp không công bố
ngưỡng byte/lượt tải đủ điều kiện hay thời điểm reset chính xác. Mở trang, kiểm tra
metadata hoặc chỉ tải một phần không phải bằng chứng gia hạn. Custom expiry riêng
vẫn có hiệu lực. Link lạnh, quyền Premium/API, mật khẩu và giới hạn tài khoản/IP
vẫn do Gofile quyết định; công cụ không vượt qua các điều kiện này.

Tạo `links.txt`: một code hoặc URL `https://gofile.io/d/...` mỗi dòng; bỏ qua dòng
trống và dòng bắt đầu bằng `#`, loại trùng, tối đa `1.000.000` dòng đầu vào. Chỉ sử dụng
nội dung bạn được phép tải. Không cần và không tự tạo tài khoản mới.

```bash
# Offline preview: không đọc metadata, không xác định alive/dead, không tải
gft ck links.txt

# Tuần tự: tải các file của link -> xóa payload link đó -> xử lý link tiếp
# Dùng token-file riêng tư có sẵn, không ghi token vào argv/chat/log
gft ck links.txt --execute \
  --token-file /private/owner.token --max-bytes 10737418240 \
  --jobs 1 --workers 4

# Không giới hạn tổng byte (phải chủ động chọn), 4 link cùng lúc
gft ck links.txt --execute \
  --token-file /private/owner.token --unlimited --jobs 4 --workers 4 \
  --limit-rate 5242880 --deadline 21600 --min-free-bytes 1073741824
```

Token cũng có thể lấy từ `GOFILE_TOKEN`; token-file phải là file thường riêng tư,
không symlink (`chmod 600` trên POSIX). Không có token thì execute bị từ chối,
không ngầm tạo guest. `--password-env TEN_BIEN` đọc mật khẩu chung từ biến môi
trường, không nhận mật khẩu trực tiếp trên dòng lệnh.

| Tùy chọn | Ý nghĩa |
|---|---|
| `--execute` | Cho phép mạng/tải thật; thiếu tùy chọn này luôn preview offline |
| `--max-bytes N` / `--unlimited` | Chọn một khi execute; không áp quota nhỏ cố định |
| `--jobs N` | Số link đồng thời, `1..256`, mặc định 1 |
| `--workers N` | Số file đồng thời mỗi link, `1..1024`, mặc định 4; tích `jobs×workers <= 4096` |
| `--temp-root PATH` | Parent thư mục tạm đã tồn tại, không symlink; mặc định temp của OS |
| `--min-free-bytes N` | Biên dung lượng trống, mặc định 64 MiB; không phải quota đĩa cứng |
| `--limit-rate N` | Rate payload chung, byte/giây; 0 = không giới hạn |
| `--deadline N`, `--timeout N`, `--retries N` | Deadline toàn lượt (mặc định 7200 giây), timeout request (30), retry (2, tối đa 100) |
| `--include`, `--exclude`, `--min-size`, `--max-size`, `--max-files` | Bộ lọc selection SDK; max-files mặc định `10.000.000` mỗi link |
| `--no-verify` | Bỏ kiểm tra hash, vẫn kiểm tra kích thước; mặc định kiểm chứng bật |
| `--refresh-links`, `--auth-mode browser/quickjs/auto/api`, `--proxy` | Dùng cơ chế SDK hiện có; khuyến nghị `quickjs` hoặc `auto` |
| `--lock-dir PATH` | Thư mục khóa riêng tư dùng chung cho các lượt; chống chạy chồng |
| `--format json/plain/rich`, `--no-color` | JSON mặc định phù hợp scheduler |

**Ngân sách không phải tổng byte trên đường truyền.** Bộ đếm `observed_payload_bytes`
nhìn thấy chunk sau khi HTTP đã nhận; `admitted_payload_bytes` chỉ nhận chunk nếu
còn ngân sách. Byte nhận có thể vượt giới hạn do chunk đang bay (tới 1 MiB mỗi
worker mỗi lần đọc); retry có thể tính lại byte. Header, metadata, browser traffic
không nằm trong bộ đếm. Rate limiter cũng chạy sau khi nhận chunk. Đạt giới hạn
sẽ dừng khởi động link mới; link còn lại được ghi `not_started`, không giả thành
thành công. Chọn unlimited vẫn chịu deadline, dung lượng đĩa và quy định Gofile.

Mỗi link có thư mục con riêng tư mới, xóa sau khi link kết thúc hoặc thất bại.
Chế độ song song giữ payload của các link đang chạy cho đến khi từng link kết thúc;
không lưu toàn bộ batch. Trong một link, các file hoàn thành vẫn giữ đến hết link.
`--workers 1` tuần tự file nhưng không xóa từng file giữa link. Kiểm tra dung lượng
chỉ là biên an toàn best-effort; hãy dành đủ chỗ cho các link đang chạy.
Không xóa file ngoài các thư mục do lượt hiện tại tạo. Ctrl+C yêu cầu hủy hợp tác
và đợi worker trước khi dọn; request đang block có thể chờ timeout. SIGKILL,
Task Scheduler cưỡng bức kết thúc, SIGTERM hoặc mất điện có thể để lại thư mục
`gft-download-check-*`; chỉ kiểm tra/xóa thủ công thư mục của chính mình sau khi
chắc chắn không còn tiến trình dùng nó. Không có quét/xóa stale directory tự động.

JSON giữ thứ tự đầu vào, trạng thái `downloaded`, `failed`, `no_files`, `not_started`,
số file lỗi và error code; không xuất direct URL, token, mật khẩu hay raw exception.
`retention_reset: null` cố ý không khẳng định gia hạn. Chỉ link có ít nhất một file
và tất cả file đã chọn tải thành công mới được tính thành công; lỗi một phần trả
exit code 5; input lỗi 2, thiếu auth 3, lock busy 4, filesystem 6, Ctrl+C 130.
Không có byte cuối cùng trên đĩa được giữ như một bản backup: đây là lượt tải rồi xóa.

### Lên lịch bên ngoài, không daemon

Cron mẫu (đổi thành đường dẫn tuyệt đối của bạn, chỉ dùng lịch phù hợp chính sách
Gofile; bảo vệ token và log bằng quyền riêng tư):

```cron
0 3 * * 1 /opt/gft/venv/bin/gft ck -p weekly -x --config /private/profiles.json >> /private/download-checks.jsonl 2>> /private/download-checks.stderr
```

Windows Task Scheduler: Program = đường dẫn tuyệt đối tới `gft.exe` của venv;
Arguments = `ck -p weekly -x --config C:\private\profiles.json`;
Start in = thư mục làm việc riêng tư. Đặt ACL chỉ tài khoản chạy task được đọc
credentials; chọn “Do not start a new instance”. Khóa ứng dụng vẫn bảo vệ nếu dùng
cùng `--lock-dir` (không đổi lock-dir để né lượt đang chạy). Tự quản lý rotation/log
và thử một lượt nhỏ trước. Không coi lịch tải là dịch vụ lưu trữ vĩnh viễn.

## 27. Streaming, Archive mã hóa, Sync, Dedup, Clone và Agent Skill

Các phiên bản `0.2.3` và các bản `0.2.3 beta thử nghiệm 1`–`5` bổ sung hệ sinh thái truyền tải không đĩa tạm, đóng gói an toàn, đồng bộ thông minh và kỹ năng AI Agent tích hợp trực tiếp trong dự án:

### 27.1. UNIX Pipe Streaming (`stream-upload` / `stream-download`)

```bash
tar -czf - ./logs | gft stream-upload --name logs.tar.gz --folder-id FOLDER_ID --upload-region fastest --token-file ./account.token --auth-mode quickjs --json
gft stream-download CONTENT_ID --token-file ./account.token --auth-mode quickjs > ./restored_logs.tar.gz
```

Không tạo file tạm trên đĩa, tính đồng thời SHA-256 + MD5 trên luồng và đối chiếu với MD5 phía máy chủ Gofile trước khi xác nhận thành công.

### 27.2. Đóng gói thư mục & Mã hóa `GFTENC01` (`archive-upload` / `archive-download` / `encrypt` / `decrypt`)

```bash
GFT_KEY='strong-secret' gft archive-upload ./project --folder-id FOLDER_ID --key-env GFT_KEY --token-file ./account.token --auth-mode quickjs --json
GFT_KEY='strong-secret' gft archive-download CONTENT_ID -o ./extracted --key-env GFT_KEY --token-file ./account.token --auth-mode quickjs --json
GFT_KEY='strong-secret' gft encrypt ./backup.sql -o ./backup.sql.gftenc --key-env GFT_KEY --json
GFT_KEY='strong-secret' gft decrypt ./backup.sql.gftenc -o ./backup.sql --key-env GFT_KEY --json
```

`SafeTarExtractor` chặn tuyệt đối path traversal (`..`), đường dẫn tuyệt đối, symlink, hardlink, FIFO/device node và xóa bit `setuid`/`setgid`.

### 27.3. Chia mảnh Zero-Disk (`pack-upload` / `pack-download`), Đồng bộ 4 chế độ (`sync`), Chống trùng (`dedup`) & Cloud Clone (`clone`)

```bash
# Cắt file lớn bằng _SliceStream (0 byte đĩa tạm) và ghép lại kèm kiểm tra SHA-256 toàn file:
gft pack-upload ./dataset.bin --chunk-size 64MiB -w 16 --folder-id FOLDER_ID --token-file ./account.token --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored -w 16 --segments 8 --token-file ./account.token --auth-mode quickjs --json

# Đồng bộ gia tăng theo (size, md5): push, --pull, --mirror --yes, hoặc --bidirectional:
gft sync ./dataset --folder-id FOLDER_ID -w 16 --auth-mode quickjs --token-file ./account.token --json
gft sync ./dataset --folder-id FOLDER_ID -w 16 --mirror --yes --auth-mode quickjs --token-file ./account.token --json
gft sync ./dataset --folder-id FOLDER_ID -w 16 --bidirectional --auth-mode quickjs --token-file ./account.token --json

# Kiểm toán / dọn file trùng phía xa và sao chép đám mây phía máy chủ:
gft dedup FOLDER_ID --recursive --auth-mode quickjs --token-file ./account.token --json
gft dedup FOLDER_ID --recursive --apply --yes --auth-mode quickjs --token-file ./account.token --json
gft clone SHARE_CODE --destination FOLDER_ID --auth-mode quickjs --token-file ./account.token --json
```

### 27.4. Official Bundled Agent Skill (`gft skill` & `skills/gofile-tool/`)

Kỹ năng AI Agent chính thức được đóng gói sẵn trong kho mã (`skills/gofile-tool/SKILL.md`) và trong wheel Python (`gofile_tool.skill`), đi kèm 3 script hỗ trợ đa nền tảng (`preflight_check.py`, `reconcile_inflight.py`, `cleanup_locks.py`):

```bash
gft skill check --json
gft skill path --json
gft skill show --json
gft skill install -o ~/.claude/skills --json
```

## 28. Kiến trúc thế hệ mới `0.2.3 beta thử nghiệm 1`: FastCDC Repo, Gateways, `GFTENC02`, `AsyncGofile` & TUI

Phiên bản `0.2.3 beta thử nghiệm 1` mở rộng hệ sinh thái truyền tải và tích hợp với **5 core dependencies**; bản vá tăng cường bổ sung `defusedxml` để phân tích WebDAV XML an toàn, chống XXE/DTD:

Phiên bản `0.2.3 beta thử nghiệm 2` (2026-12-07) là bản vá sau kiểm toán: xử lý 38 vấn đề (35 sửa bằng mã, 1 bằng tài liệu, 2 dương tính giả của probe được khoá bằng test hồi quy) và 10 nhóm lỗi phát hiện khi chạy lại; metadata snapshot của repo mã hoá nay được mã hoá nên `snapshots`/`check` cần `--key-env`; và `gft git-lfs` có kiểm thử tích hợp với `git lfs` thật. Chi tiết trong [CHANGELOG](CHANGELOG.md).

Phiên bản `0.2.3 beta thử nghiệm 3` (2026-12-07) là bản vá tiếp theo sau kiểm toán: xử lý các mục fail-safe còn lại sau vòng rà soát thứ hai (hash cache, `BandwidthLimiter`, vòng đời client MCP, control plane, `jobs/journal/`, `jobs/watcher.py`), thêm tham số `key_env` cho công cụ MCP `gofile_repo_snapshots`, ấn định chính sách bind tường minh cho `gft-mcp --transport streamable-http` (`--host`/`--port`/`--path`, mặc định `127.0.0.1:8000/mcp`), cài `git-lfs` trong workflow CI, và đồng bộ `skills/gofile-tool/` với skill đóng gói. Chi tiết trong [CHANGELOG](CHANGELOG.md).
Phiên bản `0.2.3 beta thử nghiệm 4` (2026-12-07) là bản vá tăng cường cho chạy nhiều tiến trình: control plane hoàn tác principal khi không ghi được bản ghi kiểm toán, `append` kết thúc bản ghi bị mất newline và đầu đọc bỏ qua mảnh đang được ghi; `gft-mcp --transport streamable-http` kiểm tra `--host`/cổng trước khi khởi động và bật chống DNS rebinding cho mọi bind loopback; kèm kiểm thử đa tiến trình thật. Chi tiết trong [CHANGELOG](CHANGELOG.md).
Phiên bản `0.2.3 beta thử nghiệm 5` (2026-12-07) là bản tái cấu trúc kho mã: không đổi hành vi CLI, SDK hay MCP; `164` module kiểm thử khi đó được phân loại theo gói (`tests/unit/<package>/`), hợp đồng kho mã (`tests/contract/`) và hồi quy liên gói (`tests/regression/`, đã bỏ ở `0.2.3`); `42` file đổi tên theo mô-đun; bố cục được khoá bằng `tests/contract/layout/`. Chi tiết trong [CHANGELOG](CHANGELOG.md).

Phiên bản `0.2.3` (2026-12-13): mọi module runtime từ `400` dòng trở lên đã thành package, không module kiểm thử nào còn từ `400` dòng (`291` module trong `32` nhóm), upload lớn băm song song hai luồng và không băm lại sau khi tải lên, journal của upload đệ quy ghi checkpoint tối đa mỗi `0.2 s`, FastCDC cắt khối nhanh hơn khoảng `1.7x`, mọi định nghĩa công khai trong module nội bộ có docstring và có trang tham chiếu `docs/reference/limits.md`; bản phát hành này có thêm `gft job-status --summary` và các sửa lỗi hiệu năng, journal, độ tin cậy và tài liệu. Chi tiết ở mục đầu tiên của [CHANGELOG](CHANGELOG.md).

Phiên bản `0.2.4` (2026-12-14): bản vá cho Python build không có hard link (Termux trên Android) — `gofile_tool` không còn đọc `os.link` lúc import nên `gft tui` và mọi lệnh khác khởi động được; mọi chỗ công bố file (download `commit()`, giải nén tar, mã hoá envelope, file khoá, storage) đi qua `link_noreplace`, vẫn không bao giờ ghi đè đích đã tồn tại. Không đổi cờ, mặc định, mã thoát, định dạng file hay đường dẫn import. Chi tiết ở mục đầu tiên của [CHANGELOG](CHANGELOG.md).

```bash
# 1. Kho sao lưu chống trùng mức khối FastCDC (Gear rolling hash):
gft repo --repo-action init --folder-id FOLDER_ID --token-file ./account.token --json
GFT_KEY='secret' gft repo ./workspace --repo-action backup --folder-id FOLDER_ID --tag v1 --key-env GFT_KEY --token-file ./account.token --json
GFT_KEY='secret' gft repo --repo-action restore --folder-id FOLDER_ID --snapshot-id latest -o ./restored --key-env GFT_KEY --token-file ./account.token --json
gft repo --repo-action check --folder-id FOLDER_ID --prune --yes --token-file ./account.token --json
# Kho mã hoá: snapshots/check cũng cần --key-env; metadata snapshot được mã hoá GFTENC cùng các khối
GFT_KEY='secret' gft repo --repo-action snapshots --folder-id FOLDER_ID --key-env GFT_KEY --token-file ./account.token --json

# 2. Mã sửa lỗi Reed-Solomon GF(2^8), kiểm tra manifest & ghép trực tiếp 0-Byte Staging:
gft pack-upload ./huge.iso --chunk-size 64MiB --parity-shards 2 -w 16 --folder-id FOLDER_ID --token-file ./account.token --auth-mode quickjs --json
gft pack-inspect CONTENT_ID --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored --direct-unpack -w 16 --token-file ./account.token --auth-mode quickjs --json

# 3. Mã hóa công khai X25519 / Argon2id (GFTENC02), ký số Ed25519 & trích xuất file lẻ .gftidx:
gft keygen --key-type x25519 -o ./recipient.key.json --json
gft keygen --key-type ed25519 -o ./signer.key.json --json
gft archive-upload ./project --folder-id FOLDER_ID --archive-compression none --token-file ./account.token --auth-mode quickjs --json
gft archive-extract CONTENT_ID --member src/main.py -o ./single --auth-mode quickjs --json

# 4. Cổng giao thức cục bộ (HTTP 206 Range / WebDAV / S3), Git LFS, Watch, Lifecycle & TUI:
gft serve CONTENT_ID --protocol http --bind-host 127.0.0.1 --port 8080 --auth-mode quickjs
gft serve FOLDER_ID --protocol webdav --port 8081 --token-file ./account.token
gft serve FOLDER_ID --protocol s3 --bucket artifacts --port 9000 --token-file ./account.token
gft git-lfs FOLDER_ID --lfs-mode config --json
gft watch ./dataset --folder-id FOLDER_ID --hash-cache ./.gft-hashes.sqlite --max-cycles 1 --token-file ./account.token --json
gft lifecycle FOLDER_ID --lifecycle-action audit --warn-days 7 --token-file ./account.token --json
gft tui --once --token-file ./account.token
```


