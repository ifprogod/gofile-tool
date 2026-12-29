# Câu hỏi thường gặp về `gofile-tool` (`0.2.6`)

Câu trả lời ngắn trước, link sau.

## `gofile-tool` là gì?

CLI truyền file có kiểm chứng, Python SDK và MCP server **không chính thức** cho gofile.io: upload, download, sync, thư mục mã hóa, sao lưu chống trùng FastCDC, cổng cục bộ HTTP/WebDAV/S3, Git LFS và Agent Skill, tất cả với JSON ổn định và mã thoát có tài liệu để script cùng AI agent điều khiển. Không liên kết với gofile.io.

## Tên lệnh là gì?

`tên phân phối` `gofile-tool` → CLI `gft` (ưu tiên), alias `gofile-tool` và `gf` → Python `import gofile_tool` → MCP server `gft-mcp` → Agent Skill `gft skill`. Một implementation, bốn tên; `gft --help` liệt kê tất cả.

## Cài đặt thế nào?

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version
```

Toàn dự án, gồm `[mcp]`, cần Python 3.11+. Extras: `[quickjs]` sinh token không cần trình duyệt (khuyến nghị), `[crypto]` mã hóa/ký, `[browser]` Playwright, `[http2]`, `[zstd]`, `[keyring]`, `[all]`. Ma trận đầy đủ: [cài đặt](installation.md).

## Xác thực không cần trình duyệt thế nào?

Dùng `--auth-mode quickjs` (mặc định `auto` ưu tiên nó): website token sinh bằng sandbox QuickJS nhúng khoảng `80 ms`, không Chromium, không X11. Đo tổng lần đầu ~`209 ms` gồm tải script. Cách khác: `--auth-mode api` bỏ qua website token hoàn toàn. Chi tiết: [website token đổi khi nào](gofile-token-rotation.md).

## Token và cấu hình nằm ở đâu?

Token: `--token-file FILE` (chế độ `0600`), `--token-pool FILE`, `--token-keyring service:account`, `GOFILE_TOKEN` hoặc `--token-stdin`, không bao giờ token thô trên `argv`. Cấu hình tôn trọng `XDG_CONFIG_HOME` (profiles) và `XDG_CACHE_HOME` (khóa tải tạm); mặc định `~/.config/gofile-tool/` và `~/.cache/`.

## Tại sao tôi nhận `ACCESS_DENIED` với `error-notPremium`?

Vì Gofile trả mã đó cả cho hạn mức hạng **và** cho nội dung nó không muốn xác nhận là tồn tại. Chỉ `error-notPremium` *không kèm* `401`/`403` mới là `PREMIUM_REQUIRED`. Xem [bảng mã lỗi](troubleshooting.md).

## Upload chết giữa chừng, chạy lại không?

Được, và an toàn, với cùng `--job-dir`:

```bash
gft job-reconcile --job-dir ./upload.job --apply --auth-mode quickjs --token-file ./owner.token --json
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --resume --json
```

Tuyệt đối không xóa journal bằng tay (sẽ nhân bản file phía xa). Luồng phục hồi đầy đủ: [troubleshooting §6](troubleshooting.md).

## Upload cùng tên file thì sao — tool có ghi đè không?

Không — Gofile tạo một record mới cho mỗi lượt upload cùng tên. Để thay thế có kiểm chứng, dùng `--replace` với một file và `--folder-id`: upload dưới tên tạm → đối chiếu MD5 cục bộ → chỉ khi khớp mới xóa bản cũ → đổi tên về tên gốc. Xem [cli-upload §7](cli-upload.md).

## Chạy nhiều token để "gộp" quota premium được không?

`--token-pool` **xoay vòng** token khi gặp 429 (mỗi lượt thử dùng một token trong pool) — đó là cơ chế dự phòng hợp lệ. Còn **gộp hạn mức** của nhiều tài khoản thành một hạn mức chung thì tool không làm: đó là lợi dụng cách tính quota của Gofile, vi phạm điều khoản dịch vụ, và rủi ro đổ lên bạn chứ không phải tool. Pool nghĩa là xoay khi bị chặn, không phải tăng quota.

## Tắt hash (`--no-verify`) để upload nhanh hơn?

Không cần: MD5 chạy cục bộ, chi phí thấp hơn nhiều so với việc nói chuyện với network — nó không làm chậm upload đáng kể. `--no-verify` **bỏ kiểm chứng** chứ không tăng tốc: bytes hỏng sẽ lọt qua. Giữ mặc định (hash + đối chiếu size); chỉ dùng `--no-verify` khi bạn tự kiểm chứng ở nơi khác.

## Mã thoát nghĩa là gì?

`2` đầu vào sai / đường dẫn không an toàn / đích đã tồn tại · `3` auth, truy cập, không tìm thấy, hạn mức, mật khẩu, hết hạn · `4` mạng, giới hạn tốc độ, deadline, busy · `5` một phần hoặc toàn vẹn · `6` schema, API, filesystem, nội bộ, thiếu token · `130` bị hủy. Bảng đầy đủ: [automation contract](../reference/automation-contract.md).

## Có MCP server cho Claude / Cursor không?

Có: `gft-mcp` với tối đa 12 công cụ theo phạm vi, 4 resource và 3 prompt, `stdio`, `streamable-http` hoặc `sse` legacy, read-root đóng sandbox, mặc định không có công cụ xóa. Cài cho Claude Code, Cursor và host MCP khác: [hướng dẫn MCP](mcp.md).

## Hỗ trợ Windows không?

Không. Nền tảng hỗ trợ là Linux và macOS (POSIX; classifier `Operating System :: POSIX` / `MacOS`). Termux/Android chạy được từ `0.2.3` trên bản không có hard link. Cần Windows? Danh sách hệ sinh thái có option GUI/downloader: [hệ sinh thái](../ecosystem/gofile-projects.vi.md).

## Có chạy trên Termux / Android không?

Có. Các lệnh CLI cốt lõi (upload, download, kiểm tra toàn vẹn và xuất JSON) chạy được trên Termux, kể cả bản Python không có `os.link` từ `0.2.4`. Cài các extra gọn nhẹ không cần trình duyệt:

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto]'
gft doctor --local --json
```

Dùng `--auth-mode quickjs` (không cần Chromium) hoặc `--auth-mode api`. Tránh cài `[browser]` trên Termux. Xem [hướng dẫn cài đặt](installation.md) về yêu cầu Python và các nhóm extras.

## Làm sao chứng minh upload/download thực sự khớp?

`gft verify FILE --sha256 EXPECTED --json` cục bộ; transfer đối chiếu kích thước + MD5 với từ xa và báo `verified_remote` / `md5_ok`. Không khớp toàn vẹn exit `5` (`INTEGRITY_ERROR`).

## Tại sao MCP trả `UNSAFE_PATH`?

Tham số đường dẫn của MCP là **tương đối so với read root của operator**; đường dẫn tuyệt đối, `..` và symlink bị từ chối theo thiết kế. Truyền `"source": "."` hoặc subpath tương đối. Chi tiết: [MCP §4.1](mcp.md).

## Đầu vào `gft git-lfs` có được kiểm không?

Có. JSON hỏng exit `2` (`INVALID_INPUT`); giá trị JSON hợp lệ nhưng không phải object cũng bị từ chối tương tự; event gửi trước `init` trả dòng lỗi protocol với exit `0` (semantics custom-transfer của Git LFS).

## Một gói `pack-upload` có thể lớn đến mức nào?

Bản thân gói không có trần byte cứng: khi không dùng parity, `pack-upload` chia file thành bao nhiêu phần cũng được theo `--chunk-size` (tối thiểu `MIN_CHUNK_BYTES` = 1 MiB, mặc định `DEFAULT_CHUNK_BYTES` = 64 MiB; xem `src/gofile_tool/transfers/pack/limits.py`).

Khi bật parity Reed-Solomon (`--parity-shards`), `src/gofile_tool/transfers/erasure.py` giới hạn gói ở `MAX_DATA_SHARDS = 128` shard dữ liệu, `MAX_PARITY_SHARDS = 64` shard parity và tổng cộng `MAX_TOTAL_SHARDS = 255` shard. Thay vì từ chối file lớn, `pack-upload` tự nâng `chunk_size` lên bội số 1 MiB nhỏ nhất để giữ tối đa 128 shard dữ liệu và phát cảnh báo. Mỗi shard parity được đệm bằng đúng `chunk_size` mới này, nên `pack_extra_bytes(total_size, chunk_size, parity_shards)` cộng thêm `parity_shards * chunk_size_đã_nâng` byte ngoài file nguồn. Bước kiểm tra trước của `gft.policy.toml` đối chiếu `total_bytes + pack_extra_bytes(...)` với ngân sách byte của bạn trước khi upload.

**Ví dụ minh họa (100 GiB, chunk mặc định 64 MiB, `--parity-shards 4`):**
- Với chunk 64 MiB, 100 GiB cần `1,600` shard dữ liệu (vượt mức `128`).
- `chunk_size` được nâng lên `ceil(100 GiB / 128)` làm tròn lên bội số 1 MiB = **800 MiB** (`838,860,800` byte), cho ra **128** shard dữ liệu.
- Parity cộng thêm `4 × 800 MiB` = **3,200 MiB** (**3.125 GiB**, `3,355,443,200` byte) theo `pack_extra_bytes`.
- `gft.policy.toml` tính tổng ngân sách là **103.125 GiB** (`110,729,625,600` byte).

## `pack-upload` có tiếp tục sau khi bị gián đoạn không?

Có. Mỗi phần đã hoàn tất được ghi vào nhật ký theo từng nguồn trong thư mục trạng thái, và lần chạy sau của cùng file sẽ kiểm chứng lại từng phần đã ghi (size theo spec, SHA-256 mới của dải nguồn, kiểm tra trực tiếp ở phía máy chủ) rồi mới bỏ qua — gói bị gián đoạn chỉ tốn phần thiếu. Thư mục pack ghi trong nhật ký được tái sử dụng để phần tải lại và manifest mới cùng chỗ. Dùng `--no-resume` để bỏ qua nhật ký và tải lại toàn bộ; các gói single-pass (không có digest đầy đủ) không bao giờ ghi nhật ký.

## Có daemon chạy ngầm không?

`gft daemon run --config-file FILE` chạy một vòng các lệnh do operator cung cấp (`.json`/`.toml`: `name`, `command` (argv đầy đủ), `interval`, `timeout` tùy chọn) và ghi journal mỗi lượt vào `$XDG_STATE_HOME/gofile-tool/daemon/journal.jsonl`; `gft daemon status` tóm tắt journal. Tiến trình dừng êm khi nhận SIGTERM, không tự khởi động, không viết service file và không quản lý process — dùng cùng cron/systemd hoặc `gft schedule-recipe` khi để hệ điều hành giữ lịch.

## Báo lỗi hay đặt câu hỏi ở đâu?

GitHub issues: https://github.com/ifprogod/gofile-tool/issues, kèm `gft --version`, `gft doctor --local --json` và `error.code` thất bại. Không dán token, mật khẩu hay URL trực tiếp.

## Đọc tiếp

- [Upload từ dòng lệnh](cli-upload.md) · [Python SDK](python-sdk.md) · [MCP server](mcp.md)
- [Xử lý sự cố](troubleshooting.md) · [Workflow CLI](cli-workflows.md) · [Hệ sinh thái](../ecosystem/gofile-projects.vi.md)
