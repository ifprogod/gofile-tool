# gofile-tool

**`gofile-tool` is a verified file-transfer CLI, Python SDK and MCP server for Gofile.io, built for AI agents first, operators second.**

> **Tiếng Việt:** CLI truyền file có kiểm chứng, Python SDK và MCP server cho Gofile.io, viết cho AI agent trước, cho người vận hành sau.

**Documentation:** https://ifprogod.github.io/gofile-tool/ · source: https://github.com/ifprogod/gofile-tool/tree/main/docs

[![PyPI version](https://img.shields.io/pypi/v/gofile-tool.svg)](https://pypi.org/project/gofile-tool/)
[![Python](https://img.shields.io/badge/python-3.11%2B-blue.svg)](https://pypi.org/project/gofile-tool/)
[![License](https://img.shields.io/badge/license-Apache--2.0-green.svg)](https://github.com/ifprogod/gofile-tool/blob/main/LICENSE)
[![CI](https://github.com/ifprogod/gofile-tool/actions/workflows/ci.yml/badge.svg)](https://github.com/ifprogod/gofile-tool/actions/workflows/ci.yml)
[![Docker validation](https://github.com/ifprogod/gofile-tool/actions/workflows/docker-validation.yml/badge.svg)](https://github.com/ifprogod/gofile-tool/actions/workflows/docker-validation.yml)

![Bản ghi thật của gft 0.2.8: upload lên gofile.io, tải về có kiểm chứng và xuất JSON cho agent](https://raw.githubusercontent.com/ifprogod/gofile-tool/main/docs/assets/quickstart.gif)

**Phiên bản tài liệu: `0.2.8` · Beta · Python ≥3.11 · Apache-2.0**

**English summary.** Unofficial high-throughput CLI, Python SDK and MCP server for Gofile.io: verified downloads and uploads (size and MD5), resumable journals, AES-256-GCM encrypted archives, deduplicated FastCDC backups, and a local HTTP 206 / WebDAV / S3 gateway. Install with `python -m pip install 'gofile-tool[quickjs,crypto,mcp]'`, then run `gft --help`. The documentation below is in Vietnamese; the source distribution also ships an English README, the CLI reference, the changelog, and the security policy.

CLI tốc độ cao, Python SDK v3 (`Gofile` & `AsyncGofile` HTTP/2), cổng giao thức cục bộ (`gft serve` HTTP 206 / WebDAV / S3), kho sao lưu chống trùng FastCDC (`gft repo`), MCP v2 server (`gft-mcp`) và Agent Skill tích hợp sẵn (`gft skill`) không chính thức cho Gofile.io. Công cụ phục vụ tải xuống, upload, đồng bộ, đóng gói mã hóa, truyền qua UNIX pipe, chống trùng và quản lý nội dung **bạn sở hữu hoặc được phép truy cập**; không vượt quyền private, password, Premium hoặc hạn mức dịch vụ.

## Điểm mới trong `0.2.8` (2026-12-31)

- **`gft serve --mount DIR`:** gateway WebDAV cục bộ giờ hiện ra như một thư mục. Lệnh chạy gateway ở luồng nền và `rclone mount :webdav: DIR --webdav-url <endpoint>/ --vfs-cache-mode writes` ở foreground, rclone thoát thì gateway tắt theo và envelope trả `rclone_exit`. Thiết kế có chủ đích: Gofile trả link tải có chữ ký và hết hạn, không có rename hay ghi ngẫu nhiên, nên một filesystem tự viết sẽ phải bịa semantics POSIX, còn tầng VFS của rclone đã mô hình hoá đúng thứ tồn tại. Từ chối rõ ràng: `MOUNT_UNAVAILABLE` khi thiếu `rclone`, `INVALID_INPUT` cho protocol khác `webdav` / thư mục tương đối / kết hợp `--serve-requests`, `UNSAFE_PATH` cho symlink hoặc thư mục không tồn tại. `--rclone-arg` thêm cờ cho rclone, `--dry-run` in đúng argv kèm `rclone_path`.
- **Cổng đang bận được báo đúng là xung đột cổng:** `gft serve`, `gft webui` và `gft mcp` bind một cổng đã có tiến trình giữ trước đây trả `FILESYSTEM_ERROR: Filesystem operation failed: Address already in use` kèm lời khuyên "kiểm tra dung lượng trống" — sai cả mã lẫn cách sửa. Giờ trả `INVALID_INPUT` với `Address already in use: … pass --port 0 for an ephemeral port …` (EN + VI).
- **Tài liệu và đóng góp:** hướng dẫn rclone có thêm mục 3 cho `--mount`, `CONTRIBUTING.md` phân tầng việc cần làm theo ba mức (starter / intermediate / advanced) kèm nhãn tương ứng trên issue, và 12 issue mới được mở có tiêu chí nghiệm thu cụ thể.

## Điểm mới trong `0.2.7` (2026-12-29)

- **`--stream-json` cho mọi lệnh chạy lâu:** `sync`, `pack-upload`, `pack-download`, `archive-upload`, `archive-download`, `stream-upload`, `stream-download`, `dedup`, `repo`, `backup-run`, `backup-drill`, `lifecycle`, `batch`, `pack-heal` và `verify` in event JSON Lines (`command_start` → một `item_done` cho mỗi mục trong kết quả → `command_done` kèm `ok`/`elapsed_ms`) trước envelope cuối, và quảng bá cờ trong `gft help COMMAND`. Lượt chạy lỗi vẫn đóng luồng event trước envelope lỗi, nên consumer không bao giờ treo.
- **Message runtime tiếng Việt đầy đủ:** catalog dịch tăng từ `223` lên `650` câu và thêm `272` template nội suy, nên mọi message lỗi runtime render được tiếng Việt (`--lang vi` / `GFT_LANG`) mà không sửa chỗ gọi nào; `tools/quality/check_i18n_coverage.py` đo `602/602` tĩnh và `272/272` template và chặn mọi message mới chưa dịch.
- **`gft state`:** bản kiểm kê chỉ-đọc mọi thư mục trạng thái mà lệnh bảo trì sẽ chạm (journal upload, download queue, lock, blob cache, profile, plugin allowlist, policy) kèm `exists`/`entries`/`bytes`/`newest`/`truncated`; không mở client, không đọc token, không tạo gì.
- **Vận hành & MCP:** `gft history`, `gft webui --root DIR`, check `PLATFORM_SUPPORT` trong `gft doctor`, hai tool MCP chỉ-đọc `gofile_search` và `gofile_links` (bề mặt 12 tool, 4 resource, 3 prompt), `gft cleanup` dọn journal resume cũ, `pack-upload` tuần tự hoá lượt chạy đồng thời trên cùng nguồn, `gft schedule-recipe daemon`, image container phát hành lên GHCR theo tag `v*`, và bộ dò lệch live dạng opt-in.
- **Tài liệu hai ngôn ngữ được đo, không chỉ viết:** số lệnh, số module runtime/test, bề mặt MCP, bảng redirect và độ phủ i18n trong câu văn giờ bị `tools/quality/check_site_stats.py` đối chiếu với kho mã, nên một con số lệch sẽ làm đỏ CI thay vì lên site.

## Điểm mới trong `0.2.6` (2026-12-25)

- **Tiếp tục upload sau gián đoạn (`pack-upload` resume):** mỗi phần đã hoàn tất được ghi vào nhật ký theo từng nguồn; chạy lại cùng file chỉ tải phần thiếu (kiểm chứng lại kích thước, SHA-256 của nguồn và bản sống trên máy chủ), `--no-resume` ép làm lại từ đầu. Trên POSIX nhật ký chỉ thuộc chủ sở hữu (file `0600`, thư mục trạng thái `0700`).
- **Nén wire thông minh cho `pack-upload`:** deflate/zstd tự động theo từng phần, `pack-inspect` báo codec cùng wire size thật, output plain/Rich in `compression: N/M parts` và `resumed: N/M parts skipped` (JSON giữ nguyên các khối `compression` và `resumed_parts`).
- **`gft reset-token`:** gọi endpoint cuối cùng còn thiếu `POST /accounts/{accountId}/resettoken` để thu hồi owner token ngay lập tức (xác nhận `--yes`, cảnh báo sau thành công).
- **Hiểu tier tài khoản:** `gft account` cảnh báo Guest/Standard (lưu tạm ~10 ngày, 100 GB / 30 ngày / IP, cap 10.000 nội dung), `gft quota` báo số dư PAYG trên premium, kèm hướng dẫn Free vs Premium đã kiểm chứng; lỗi `error-notPremium` / `error-limits` nêu rõ nguyên nhân.
- **Vận hành theo lịch + MCP:** `gft daemon` (vòng lệnh theo cấu hình kèm journal JSONL) và `gft schedule-recipe` (systemd / launchd / schtasks đã kiểm chứng); MCP thêm bearer auth cho `streamable-http`, thông báo tiến trình opt-in và legacy `sse`.

## Điểm mới trong `0.2.5`

- **Breaking change về Python:** yêu cầu tối thiểu tăng lên `3.11` cho toàn dự án và mọi extra; Python `3.9`/`3.10` cần tiếp tục dùng bản tương thích trước đó.
- **MCP SDK 2.4.x:** extra `[mcp]` cập nhật lên SDK `2.4.x` (Python `>=3.11`). Tool discovery công bố schema ổn định cho envelope `ok/data` hoặc `ok/error`; các annotation read-only là advisory, không cấp quyền hay thay thế startup scopes.
- **Khởi động CLI/MCP gọn hơn:** các lệnh `--version` dùng entrypoint nhẹ, tránh nạp toàn bộ graph CLI/server; số đo startup không phải cam kết hiệu năng.

## Điểm mới trong `0.2.4` (2026-12-14)

- **Chạy trên Python không có hard link (Termux trên Android).** Bản `0.2.3` văng `AttributeError: module 'os' has no attribute 'link'` ngay khi import, nên `gft tui` và mọi lệnh khác không khởi động được. Bản này công bố file qua `link_noreplace` (hard-link nếu máy hỗ trợ, nếu không thì giữ chỗ tên bằng `O_EXCL` rồi move file vào), nên tải xuống, giải nén tar, mã hoá, ghi file khoá và lưu trữ vẫn không ghi đè đích đã tồn tại.
- Không đổi cờ, mặc định, mã thoát, định dạng file hay đường dẫn import; lịch sử thay đổi đầy đủ nằm trong `CHANGELOG.md` của sdist.

## Điểm mới trong `0.2.3` (2026-12-13)

- **Tài liệu**: mọi định nghĩa công khai trong module nội bộ có docstring; `docs/reference/limits.md` liệt kê mọi trần số, kèm test hợp đồng đối chiếu với mã nguồn.
- **Tái cấu trúc**: mọi module runtime từ `400` dòng trở lên đã thành package (phần lớn nhất `369` dòng); không module kiểm thử nào còn từ `400` dòng (`291` module trong `32` nhóm). Không đổi cờ, mặc định, mã thoát hay định dạng file đang có.
- **Hiệu năng**: upload `256 MiB` giảm từ `1.74 s` xuống `1.15 s` trên simulator loopback (băm SHA-256/MD5 song song hai luồng, không băm lại sau upload); journal của upload đệ quy ghi checkpoint tối đa mỗi `0.2 s`; FastCDC cắt khối nhanh hơn khoảng `1.7x`; giải nén `100.000` thành viên tar giảm từ `66.15 s` xuống `21.55 s` (đồng bộ theo lô); hash cache của `sync` băm các miss trên pool (`2.000` file × `1 MiB`: `7.3-8.7 s` → `3.6-3.7 s`); job bền vững `200.000` file đạt đỉnh `510-512 MiB` RAM (`2.6 KiB`/file).
- **Journal & đối soát**: `gft job-status --summary` trả số thư mục, số file, số file theo trạng thái và `inflight` mà không giải mã từng dòng (journal SQLite `1.000.000` dòng: `0.33 s` và `24 MiB`, so với `1.9 s` và `574 MiB` khi giải mã đầy đủ); `job-reconcile` chỉ đọc các dòng `inflight`; một job mới chỉ kiểm tra sự tồn tại của journal thay vì giải mã nó.
- **Độ tin cậy**: mỗi lần truyền tải cấp cao nhất có cửa sổ AIMD riêng; đọc dải byte trên file mã hóa chỉ dẫn xuất khóa một lần mỗi file (`read_header`); `--token-stdin` không còn bị `--token-pool`/`--token-keyring` lấn át; `gft serve --serve-requests N` trả lời request cuối; `gft check` nêu lý do khi dừng trước khi tải.
- **Công khai nội dung**: `gft public` chỉ công khai nội dung đó và các phần tử con; thư mục cha quyết định quyền truy cập, file trong thư mục public vẫn được tài khoản khác tải kể cả khi đã `gft public FILE_ID --private`.

## Tính năng chính

- **Kho sao lưu chống trùng mức khối FastCDC (`gft repo` / `rp`)**: cắt khối lăn Gear (`64 KiB..1 MiB`, trung bình `256 KiB`), chống trùng xuyên phiên bản, hỗ trợ mã hóa (kể cả metadata snapshot) và ký số Ed25519 (`init`, `backup`, `snapshots`, `restore`, `check --prune --yes`; kho mã hóa cần `--key-env` cho mọi hành động).
- **Phục hồi lỗi Reed-Solomon GF(2^8) & Ghép trực tiếp 0-Byte Staging (`pack-upload` / `pack-download` / `pack-inspect`)**: `--parity-shards 0..64` tự khôi phục mảnh hỏng/mất, cây băm Merkle SHA-256 và `--direct-unpack` ghi song song `os.pwrite` trực tiếp vào file đích không tốn đĩa tạm.
- **Mã hóa `GFTENC02` (`Argon2id`, `X25519`, `AES-GCM-SIV`), Ký số `Ed25519` & Giải nén Zstd/Range (`archive-extract`)**: tạo khóa `gft keygen` (`kg`), ký/xác thực manifest `gft sign` / `gft verify-sig`, giải mã ngẫu nhiên `O(1)` theo dải byte, và rút trích tức thì 1 file lẻ từ `.tar` chỉ mục `.gftidx` qua HTTP `Range` (`gft archive-extract` / `ae`).
- **Cổng giao thức cục bộ `gft serve` (`HTTP 206` / `WebDAV` / `S3`), `git-lfs`, `watch`, `lifecycle`, Webhook & `tui`**: mount/stream trực tiếp nội dung Gofile qua trình phát video, Finder/Explorer, `rclone`, `aws s3` hoặc Git LFS mà không cần tải toàn bộ về đĩa; theo dõi thư mục `gft watch`, gia hạn/tự phục hồi `gft lifecycle`, và bảng điều khiển song cửa sổ `gft tui`.
- **`AsyncGofile` HTTP/2, Điều khiển tắc nghẽn AIMD, OS Keyring, Hash Cache SQLite & MCP v2**: hỗ trợ `async with AsyncGofile(...)` (`gofile-tool[http2]`), `--adaptive-rate`, `--token-keyring`, `--resume-segments` (`.part.gftseg`), `--hash-cache`, và `gft-mcp --transport stdio|streamable-http` (lên tới 12 tools + tài nguyên `gofile://content/{code}`).
- **Nền tảng `0.2.3` với 5 core dependencies** (bổ sung `defusedxml` cho WebDAV XML an toàn): xác thực QuickJS không cần trình duyệt (`gofile-tool[quickjs]`, thực thi script ~80 ms), `1024` workers × `128` HTTP Range segments, `SQLiteJournal` quy mô `10.000.000` file, `TokenPool`, `stream-upload`/`stream-download`, `sync` 4 chế độ, `dedup` và `clone`.
- **Xác thực QuickJS (không cần trình duyệt)**: `--auth-mode quickjs` và `--auth-mode auto` (`gofile-tool[quickjs]`) thực thi `wt.obf.js` trong sandbox cô lập `64 MiB` RAM (giới hạn script `8 MiB`, không mạng/filesystem), thực thi script mất ~80 ms, lần gọi đầu ~210 ms gồm tải script, token được cache tối đa 10 phút trong tiến trình, loại bỏ hoàn toàn yêu cầu cài đặt Chromium 300 MB trong container/CI.
- **Hiệu năng truyền tải tối đa phần cứng**: tái sử dụng kết nối HTTP/1.1 (`HTTPAdapter(64, 1024)`), buffer đọc upload `1 MiB` (giảm `16x` syscall so với `64 KiB`), tải song song `1..1024` workers kết hợp chia mảnh HTTP `Range` `--segments 1..128` (`os.pwrite`), upload đệ quy song song `--upload-workers 1..256` (cờ này chỉ có trên `upload`; `sync` và `pack-upload` dùng `--workers`) kèm băm SHA-256/MD5 đa nhân, và tự động chọn máy chủ nhanh nhất `--upload-region fastest`.
- **Kiến trúc cho job lớn**: `SQLiteJournal` (`--journal-backend sqlite`, WAL O(1) mỗi checkpoint), trần `10.000.000` file cho `plan_upload`/`upload_tree`/`select_files` (giới hạn kiểm tra, không phải dung lượng đã đo: kế hoạch giữ khoảng `2 KiB` RAM mỗi file), `1.000.000` trang duyệt cây (`walk`/`sync`/`reconcile`/`dedup`), `1.000.000` mục `batch` (hỗ trợ `gft batch -` từ `stdin`) và `queue` (`gft queue drain --jobs 1..128`), cùng đối soát tự động sau sự cố `gft job-reconcile`.
- **Token Pool đa tài khoản & Quota gộp**: `--token-pool FILE` (`TokenPool`) tự động xoay vòng an toàn luồng khi gặp HTTP `429 RATE_LIMIT` và cộng gộp dung lượng + lưu lượng 30 ngày qua `gft quota --token-pool`.
- **Streaming UNIX Pipe, Archive mã hóa, Pack Zero-Disk, Sync 4 chế độ, Dedup & Cloud Clone**:
  - `gft stream-upload` (`su`) / `gft stream-download` (`sd`): truyền trực tiếp từ `stdin` lên Gofile và từ Gofile ra `stdout` không tốn một byte đĩa tạm, vẫn kiểm chứng MD5/SHA-256.
  - `gft archive-upload` (`au`) / `gft archive-download` (`ad`): gom cả thư mục thành `.tar.gz` tất định (tùy chọn mã hóa `GFTENC01` AES-256-GCM qua `--key-env`) và giải nén an toàn qua `SafeTarExtractor` (chặn tuyệt đối path traversal, symlink, hardlink, FIFO, device node và bit `setuid`).
  - `gft pack-upload` (`pu`) / `gft pack-download` (`pd`): cắt/ghép file cực lớn không tạo file tạm (`_SliceStream`, số mảnh = `ceil(kích thước / --chunk-size)`; không parity thì không trần số mảnh, còn với `--parity-shards` thì tối đa `128` mảnh dữ liệu (`--chunk-size` tự tăng kèm cảnh báo) và `64` mảnh parity; trần Reed-Solomon chung là `255` mảnh) kèm manifest `.gftpack.json` xác thực SHA-256 toàn cục.
  - `gft sync`: đồng bộ gia tăng theo `(size, md5)` hỗ trợ đẩy lên (mặc định), kéo về (`--pull`), gương xóa file dư (`--mirror --yes`) và hợp nhất hai chiều không phá hủy (`--bidirectional`).
  - `gft dedup` (`dd`) & `gft clone` (`cl`): quét/xóa file trùng `(size, md5)` tiết kiệm dung lượng và sao chép đám mây phía server từ share URL/code sang thư mục sở hữu không tốn băng thông máy trạm.
  - `gft encrypt` (`enc`) / `gft decrypt` (`dec`): mã hóa/giải mã luồng định dạng `GFTENC01` (AES-256-GCM + PBKDF2-HMAC-SHA256 200.000 vòng, frame `1 MiB`).
- **Python SDK v3, MCP Server 12 công cụ & Agent Skill tích hợp (`gft skill`)**: hỗ trợ `with Gofile(...) as client:`, `AsyncGofile` HTTP/2, `TokenPool`, `progress_callback`, `gft-mcp` với tối đa 12 công cụ phân quyền chặt chẽ (kèm 1 resource xem trước) và `gft skill install -o ~/.claude/skills`.

Các bản `0.2.3 beta thử nghiệm 1–5` (2026-12-07) chỉ phát hành nội bộ và không có trên PyPI; lịch sử thay đổi đầy đủ nằm trong `CHANGELOG.md` của sdist.

## Cài đặt

```bash
# Khuyến nghị cho CLI, Agent, Container & CI/CD (nhẹ, không cần trình duyệt):
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version

# Tùy chọn thêm trình duyệt Chromium nếu muốn dùng --auth-mode browser:
python -m pip install --upgrade 'gofile-tool[browser,quickjs,crypto,mcp]'
python -m playwright install chromium
```

Python `>=3.11` cho toàn dự án, gồm `[mcp]`. Có thể cài bản cơ sở `pip install gofile-tool` cho môi trường chỉ dùng lập kế hoạch offline hoặc `--auth-mode api`. Tên lệnh `gft`, `gofile-tool` và `gf` dùng chung một entrypoint.

## Sử dụng nhanh

```bash
gft doctor --local --json
gft guest --export-token ./acc.token --json
gft quota --token-file ./acc.token --auth-mode quickjs --json
gft download CONTENT_ID -o ./downloads -w 16 --segments 8 --auth-mode quickjs --json
gft upload ./dataset --recursive --dry-run --include '*.parquet' --json
gft sync ./dataset --folder-id FOLDER_ID -w 16 --bidirectional --auth-mode quickjs --token-file ./acc.token --json
gft dedup FOLDER_ID --recursive --auth-mode quickjs --token-file ./acc.token --json
gft clone SHARE_CODE --destination FOLDER_ID --auth-mode quickjs --token-file ./acc.token --json
gft skill check --json
```

Thay `CONTENT_ID`, `FOLDER_ID`, `SHARE_CODE` bằng đối tượng hợp lệ được phép truy cập. Trên POSIX, thư mục tải xuống phải thuộc UID hiện tại và không có quyền ghi cho group/others; file token phải có mode `0600`.

## Truyền luồng UNIX Pipe, Đóng gói mã hóa & Chia mảnh file lớn

```bash
# Stream trực tiếp từ tar qua stdin lên Gofile (0 byte đĩa tạm):
tar -czf - ./logs | gft stream-upload --name logs.tar.gz --folder-id FOLDER_ID --upload-region fastest --token-file ./acc.token --auth-mode quickjs --json
gft stream-download CONTENT_ID --token-file ./acc.token --auth-mode quickjs > ./logs.tar.gz

# Gom thư mục + mã hóa AES-256-GCM (GFTENC01) + giải nén SafeTarExtractor:
GFT_KEY='strong-passphrase' gft archive-upload ./project --folder-id FOLDER_ID --key-env GFT_KEY --token-file ./acc.token --auth-mode quickjs --json
GFT_KEY='strong-passphrase' gft archive-download CONTENT_ID -o ./restored --key-env GFT_KEY --token-file ./acc.token --auth-mode quickjs --json

# Chia mảnh file lớn Zero-Disk (_SliceStream) và ghép lại kèm kiểm tra SHA-256:
gft pack-upload ./image.iso --chunk-size 64MiB -w 16 --folder-id FOLDER_ID --token-file ./acc.token --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored_iso -w 16 --segments 8 --token-file ./acc.token --auth-mode quickjs --json
```

## Xác thực, Token Pool và An toàn vận hành

Không truyền token, mật khẩu thư mục hay khóa mã hóa trực tiếp trên `argv`. Sử dụng `--token-file FILE` (`0600`), `--token-pool FILE` (`0600`, mỗi dòng một token để xoay vòng khi gặp `429`), `GOFILE_TOKEN` từ secret manager hoặc `--token-stdin` (không kết hợp `--token-stdin` với lệnh đọc dữ liệu từ `stdin` như `stream-upload` hay `batch -`, và không dùng chung với `--token-file`, `--token-pool`, `--token-keyring` hay `GOFILE_TOKEN`). Mật khẩu thư mục truyền qua `--password-env TEN_BIEN`; khóa mã hóa truyền qua `--key-env TEN_BIEN`.

Upload không có token tài khoản (`upload`, `archive-upload`, `stream-upload`) bắt buộc kèm `--export-token FILE` để không làm mất quyền sở hữu. Các thao tác xóa/cắt tỉa (`delete`, `delete-link`, `empty-recycle`, `sync --mirror`, `dedup --apply`) và đổi `expiry` bắt buộc xác nhận `--yes`. Khi upload đệ quy bị gián đoạn giữa cửa sổ mạng (`inflight`), dùng `gft job-reconcile --job-dir DIR --apply --token-file FILE` để đối soát metadata thực tế trên Gofile trước khi `--resume`, công cụ không bao giờ tự động gửi lặp mù quáng gây nhân bản dữ liệu.

Mô hình bảo mật, các biện pháp đã được kiểm thử và các giới hạn còn lại được mô tả trong `SECURITY.md` của sdist. Báo cáo lỗ hổng riêng tư qua kênh đã thỏa thuận với maintainer, kèm bản tái hiện đã che thông tin; không đăng token, khóa hay URL nội dung riêng tư lên issue công khai.

## CLI tùy biến, Hàng đợi bền vững, Profiles và Kiểm chứng định kỳ

```bash
gft commands --group transfer
gft examples sync
gft queue add CONTENT_ID --queue-dir ./queue --out ./downloads --workers 8
gft queue drain --queue-dir ./queue --jobs 4 --token-file ./acc.token --auth-mode quickjs
gft profile init
gft ck links.txt
gft skill install -o ./agent-skills --json
```

Rich hỗ trợ `--theme cyan|violet|ocean|mono`, `--width 40..1000`, `--rows 1..100000` (mặc định 50 dòng trên màn hình; `--json` luôn xuất đầy đủ 100% dữ liệu) và `--compact`. Hỗ trợ đơn vị dung lượng (`64MiB`, `10GiB`), tốc độ (`20MiB/s`) và thời lượng (`30s`, `2h`). Cấu hình profile JSON tối đa `16 MiB` lưu tùy chọn tái sử dụng mà không lưu credential thô hay quyền thực thi ngầm.

## Python SDK v3 và MCP Server (`gft-mcp`)

Python SDK v3 hỗ trợ context manager đóng kết nối tất định, `AsyncGofile` HTTP/2 (`gofile-tool[http2]`), `TokenPool`, `progress_callback` theo dõi tiến độ byte thực tế và đầy đủ phương thức kiểu hóa:

```python
import io
from gofile_tool import Gofile, GofileError, TokenPool

pool = TokenPool(["token_primary", "token_backup"])
with Gofile(token_pool=pool, auth_mode="auto", timeout=30, deadline=600) as client:
    quota = client.quota()
    stream_res = client.stream_upload(
        io.BytesIO(b"verified payload"),
        "hello.txt",
        folder_id=quota["root_folder"],
    )
    dedup_info = client.dedup(quota["root_folder"], recursive=True, apply=False)
```

MCP server cài qua `python -m pip install 'gofile-tool[mcp,quickjs]'`, khởi chạy bằng `gft-mcp --read-root /ABS/read` (mặc định chỉ mở 2 công cụ offline `gofile_plan_upload`, `gofile_job_status`) và mở rộng tối đa 12 công cụ khi operator cấp cờ tường minh (`--allow-network` cho `gofile_info`, `--allow-tree` cho `gofile_tree`, `--allow-account` cho `gofile_quota` & `gofile_dedup`, `--allow-pack` cho `gofile_pack_inspect`, `--allow-repo` cho `gofile_repo_snapshots`, `--download-root` cho `gofile_download`, `--allow-upload --upload-folder-id UUID` cho `gofile_upload`) cùng resource `gofile://content/{code}` qua `--allow-resources`. Transport là `stdio` (mặc định) hoặc `streamable-http`; `--scope` giới hạn theo phạm vi. Không có công cụ xóa hay công khai dữ liệu qua MCP.

## Tài liệu và Liên kết phát hành

Tra cứu trực tiếp bằng `gft --help`, `gft commands`, `gft examples` và `gft help COMMAND`. Bản phân phối mã nguồn (sdist) chứa đầy đủ tài liệu tiếng Việt/Anh, hướng dẫn CLI/SDK/MCP/Queue, Agent Skill chính thức, kiến trúc, chính sách bảo mật (`SECURITY.md`), lịch sử phiên bản (`CHANGELOG.md`) và bộ kiểm thử.

- [Mã nguồn trên GitHub](https://github.com/ifprogod/gofile-tool)
- [Báo lỗi và yêu cầu tính năng](https://github.com/ifprogod/gofile-tool/issues/new/choose)
- [Roadmap](https://github.com/ifprogod/gofile-tool/blob/main/docs/ROADMAP.md)
- [So sánh với các công cụ Gofile khác và ghi công](https://github.com/ifprogod/gofile-tool/blob/main/README.vi.md)
- [Hệ sinh thái công cụ Gofile: danh sách đầy đủ](https://github.com/ifprogod/gofile-tool/blob/main/docs/ecosystem/gofile-projects.md)
- [Lịch sử phiên bản (CHANGELOG)](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md)
- [Chính sách bảo mật](https://github.com/ifprogod/gofile-tool/security/policy)
- [Quy tắc ứng xử (Code of Conduct)](https://github.com/ifprogod/gofile-tool/blob/main/CODE_OF_CONDUCT.md)
- [Trang package trên PyPI](https://pypi.org/project/gofile-tool/)
- [Lịch sử phiên bản trên PyPI](https://pypi.org/project/gofile-tool/#history)

Giấy phép Apache-2.0 kèm NOTICE và MIT notice gốc trong gói phân phối. Dự án độc lập, không được Gofile bảo trợ hay chứng nhận.
