# Hướng dẫn di chuyển (`0.1.0` → `0.2.7`)

## Thay đổi tương thích trong `0.2.5`

Phiên bản `0.2.5` nâng mức Python tối thiểu toàn dự án từ 3.9 lên 3.11 và chuyển MCP SDK tùy chọn từ 2.3.x sang 2.4.x. Môi trường Python 3.9/3.10 cần tiếp tục dùng bản tương thích trước đó; đây là thay đổi breaking về chính sách hỗ trợ, không chỉ là cập nhật dependency trong suốt. Toàn bộ bộ test MCP đã pass với SDK 2.4.0; full test suite cũng pass trên Linux/Python 3.11, 3.12, 3.13 và 3.14; `tools/dev.py check` pass trên Python 3.13 với coverage statement/branch 100%. Build wheel/sdist, kiểm vệ sinh archive, `twine check`, parity hai build đã chuẩn hóa, smoke-test wheel cài sạch, tạo SBOM CycloneDX và xác minh checksum đều pass local. Provenance, SBOM và checksum SHA-256 đi cùng GitHub Release `v0.2.5`; việc publish qua PyPI Trusted Publishing.

---

## `0.2.6` → `0.2.7`

Không có thay đổi tương thích với script đang chạy: `0.2.7` chỉ thêm tính năng, tài liệu và bản sửa
lỗi. Bề mặt mới: `--stream-json` cho `sync`, `pack-upload`, `pack-download`, `archive-upload`,
`archive-download`, `stream-upload`, `stream-download`, `dedup`, `repo`, `backup-run`,
`backup-drill`, `lifecycle`, `batch`, `pack-heal` và `verify`; `gft state` (kiểm kê chỉ-đọc mọi thư
mục trạng thái), `gft history`, `gft webui`, và `gft cleanup` mặc định dọn journal resume
`pack-upload` cũ (`--resume-older-than`, mặc định `30d`, chỉ xem trước nếu không có `--apply`);
hai tool MCP chỉ-đọc (`gofile_search`, `gofile_links`) đưa bề mặt MCP lên 12 tool, 4 resource và 3
prompt; check `PLATFORM_SUPPORT` trong `gft doctor`; và catalog message runtime tiếng Việt đầy đủ.
Cờ, mặc định, mã thoát, envelope `schema_version: "1"`, file `GFTENC01`/`GFTENC02`, manifest
`.gftpack.json`, journal upload SQLite/JSON, thư mục `download_queue` và cấu hình khởi động
`gft-mcp` mặc định đều không đổi — event `--stream-json` mới được ghi *trước* envelope cuối không
đổi.

Hai thay đổi hành vi cần biết: các lượt `pack-upload` đồng thời trên cùng một nguồn giờ fail nhanh
với `BUSY` thay vì ghi journal xen kẽ (hãy tuần tự hoá hoặc để lượt đầu chạy xong), và
`gft history`/`gft state` coi đường dẫn cục bộ không tồn tại là `NOT_FOUND` thay vì lỗi chung.

## `0.2.5` → `0.2.6`

Không có thay đổi tương thích: `0.2.6` chỉ thêm tính năng, tài liệu và bản sửa lỗi. Những bổ sung
đáng chú ý là journal resume của `pack-upload` (lượt pack bị ngắt sẽ xác minh lại các phần đã ghi
và chỉ tải phần còn thiếu), `gft reset-token`, `gft daemon`, `gft schedule-recipe`, transport MCP
`sse` kế thừa cùng bearer auth tùy chọn và thông báo tiến trình truyền file, chẩn đoán
`gft account` theo hạng tài khoản free/Premium, và output help chính được nhóm theo khu vực. Cờ,
mặc định, mã thoát, envelope `schema_version: "1"`, file `GFTENC01`/`GFTENC02`, manifest
`.gftpack.json`, journal upload SQLite/JSON, thư mục `download_queue` và cấu hình khởi động
`gft-mcp` mặc định đều không đổi, nên script đang chạy không cần sửa. Phần việc merged vào `main` sau bản đó cũng chỉ bổ sung theo cùng cách và phát hành trong `0.2.7`
— xem [CHANGELOG](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md).

## `0.2.3` → `0.2.4`

Phiên bản `0.2.4` không đổi hành vi CLI, SDK, MCP hay định dạng file: mọi script `0.2.3`, envelope JSON (`schema_version: "1"`), file mã hóa, manifest pack, journal upload và cấu hình khởi động `gft-mcp` vẫn hoạt động. Bản này sửa lỗi import trên Python dựng không có hard link (Termux trên Android), nơi `import gofile_tool` ném `AttributeError: module 'os' has no attribute 'link'`; việc công bố file giờ đi qua `gofile_tool.filesystem.publish.link_noreplace` và vẫn không bao giờ thay đích đã tồn tại.

Xem [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) cho danh sách đầy đủ.

---

## `0.2.3 beta thử nghiệm 5` → `0.2.3`

Phiên bản `0.2.3` không đổi hành vi CLI, SDK, MCP hay định dạng file hiện có: mọi script `0.2.3 beta thử nghiệm 5`, envelope JSON (`schema_version: "1"`), file mã hóa, manifest pack, journal upload và cấu hình khởi động `gft-mcp` vẫn hoạt động. Bản này thêm `gft job-status --summary` (đếm journal không giải mã ledger) và `gofile_tool.transfers.crypto.read_header` (một lần dẫn khóa mỗi stream). Module runtime từ `400` dòng trở lên đã thành package sau façade re-export những tên mà module cũ expose, mọi định nghĩa công khai của module nội bộ có docstring, và `docs/reference/limits.md` giờ liệt kê mọi giới hạn runtime. Đóng góp viên chạy test hoặc đọc tài liệu theo đường dẫn cũ phải dùng [bản đồ đường dẫn](../development/layout-map.md).

Xem [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) cho danh sách đầy đủ.

---

## `0.2.3 beta thử nghiệm 4` → `0.2.3 beta thử nghiệm 5`

Phiên bản `0.2.3 beta thử nghiệm 5` không đổi hành vi CLI, SDK, MCP hay định dạng file: mọi script `0.2.3 beta thử nghiệm 4`, envelope JSON (`schema_version: "1"`), file mã hóa, manifest pack, journal upload và cấu hình khởi động `gft-mcp` vẫn hoạt động. Chỉ bố cục kho đổi: module test chuyển vào `tests/unit/<package>/`, `tests/contract/` và `tests/regression/`, và hướng dẫn vận hành chuyển dưới `docs/guides/`. Đóng góp viên chạy test hoặc đọc tài liệu theo đường dẫn cũ phải dùng [bản đồ đường dẫn](../development/layout-map.md).

Xem [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) cho danh sách đầy đủ.

---

## `0.2.3 beta thử nghiệm 3` → `0.2.3 beta thử nghiệm 4`

Phiên bản `0.2.3 beta thử nghiệm 4` là bản hardening đa tiến trình: script CLI, envelope JSON (`schema_version: "1"`), file mã hóa, manifest pack, journal upload và cấu hình khởi động `gft-mcp` của `0.2.3 beta thử nghiệm 3` vẫn hoạt động. Ba thay đổi hành vi quan trọng khi nâng cấp:

1. **`gft-mcp --host` phải là IP literal hoặc hostname.** Dạng `host:port` và giá trị sai khác bị từ chối lúc khởi động (exit code 2), host không phân giải được hoặc port đang bị chiếm báo `Invalid MCP policy` (exit code 2) thay vì thoát không thông báo.
2. **Bind `streamable-http` loopback giờ xác thực `Host` và `Origin`.** Client cục bộ phải truy cập qua `127.0.0.1`, `localhost` hoặc địa chỉ loopback đã bind; tên khác trả `421`, `Origin` lạ trả `403`. Bind không-loopback giữ nguyên và vẫn có cảnh báo.
3. **`audit-verify` chấp nhận bản ghi đang được ghi dở.** Fragment cuối thiếu newline bị reader bỏ qua; `append` vẫn từ chối mở rộng log như vậy, nên sửa file trước khi thêm bản ghi.

Xem [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) cho danh sách đầy đủ.

---

## `0.2.3 beta thử nghiệm 2` → `0.2.3 beta thử nghiệm 3`

Phiên bản `0.2.3 beta thử nghiệm 3` là bản hardening tiếp theo: script CLI, envelope JSON (`schema_version: "1"`), file mã hóa, manifest pack, journal upload và cấu hình khởi động `gft-mcp` của `0.2.3 beta thử nghiệm 2` vẫn hoạt động. Hai thay đổi hành vi quan trọng khi nâng cấp:

1. **`gft-mcp --host`, `--port` và `--path` yêu cầu `--transport streamable-http`.** Truyền chúng với transport mặc định `stdio` bị từ chối (exit code 2) thay vì bị bỏ qua im lặng; khi không có chúng, HTTP transport bind tường minh `127.0.0.1:8000/mcp` thay vì dựa vào mặc định của SDK.
2. **File biến mất trong lúc `sync` bị bỏ qua, không làm hỏng lượt chạy.** `gft sync` liệt kê các đường dẫn trong `vanished`; với `--mirror`, object từ xa của file biến mất được giữ tới lần chạy kế tiếp.

Tool MCP `gofile_repo_snapshots` nhận tham số tùy chọn mới `key_env` cho kho mã hóa, và principal control-plane giờ được lưu cạnh audit log (`<audit>.principals.json`, mode `0600`) thay vì chỉ sống trong bộ nhớ.

Xem [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) cho danh sách đầy đủ.

---

## `0.2.3 beta thử nghiệm 1` → `0.2.3 beta thử nghiệm 2`

Phiên bản `0.2.3 beta thử nghiệm 2` là bản bảo mật và độ tin cậy: script CLI, envelope JSON (`schema_version: "1"`), file mã hóa, manifest pack, journal upload và cấu hình khởi động `gft-mcp` của `0.2.3 beta thử nghiệm 1` vẫn hoạt động. Hai thay đổi hành vi quan trọng khi nâng cấp:

1. **Kho mã hóa cần `--key-env` cho `snapshots` và `check`.** Metadata snapshot giờ được lưu mã hóa nên `gft repo --repo-action snapshots` và `gft repo --repo-action check` (có hoặc không `--prune`) trả `AUTH_REQUIRED` (exit code 3) cho tới khi passphrase được cung cấp. Truyền cùng biến `--key-env` đã dùng cho `backup` và `restore`. Kho plaintext và document snapshot legacy plaintext đọc bằng key không bị ảnh hưởng. Tool MCP `gofile_repo_snapshots` không có tham số key nên chỉ hoạt động với kho plaintext.
2. **Option mà lệnh không dùng bị từ chối.** Parser fail-closed với `INVALID_INPUT` (exit code 2) và thông điệp `Option(s) not used by 'gft <cmd>': <flags>. Run 'gft help <cmd>' for its options.` thay vì chấp nhận cờ lạ im lặng; gỡ chúng khỏi script. `gft help <cmd>` liệt kê các option được chấp nhận.

Xem [changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) cho danh sách đầy đủ các bản sửa.

---
## `0.2.3` → `0.2.3 beta thử nghiệm 1`

Phiên bản `0.2.3 beta thử nghiệm 1` **tương thích ngược 100%** với script CLI, envelope JSON (`schema_version: "1"`), file mã hóa `GFTENC01`, manifest `.gftpack.json`, journal upload SQLite/JSON và cấu hình khởi động `gft-mcp` mặc định 4-tool / 8-tool của `0.2.3`, đồng thời giữ nguyên bốn dependency lõi ban đầu (`requests`, `PySocks`, `requests-toolbelt`, `rich`). Bản hardening còn dùng `defusedxml` cho việc parse XML WebDAV để tấn công DTD/entity bị từ chối trước khi dữ liệu chạm plugin lưu trữ.

### Khả năng mới trong `0.2.3 beta thử nghiệm 1`

1. **Kho backup chống trùng FastCDC (`gft repo`)**: `init`, `backup`, `snapshots`, `restore` và `check --prune --yes` với dedup Gear rolling-hash, mã hóa tùy chọn và chữ ký manifest Ed25519.
2. **Mã hóa xóa Reed-Solomon & Unpack trực tiếp Zero-Staging**: `pack-upload --parity-shards N`, `pack-inspect` và `pack-download --direct-unpack` (`0 byte` đĩa staging tạm qua `os.pwrite` song song).
3. **`GFTENC02` (`argon2id`, `X25519`, `AES-GCM-SIV`) & Ký số Ed25519**: `gft keygen`, `gft sign`, `gft verify-sig`, `decrypt_range` truy cập ngẫu nhiên và checkpoint tải `.part.gftseg` của `--resume-segments`.
4. **Gateway giao thức cục bộ (`gft serve`), Git LFS, Watch, Lifecycle & TUI**: `gft serve --protocol http|webdav|s3`, `gft git-lfs`, `gft watch`, `gft lifecycle`, `--webhook-url` và `gft tui`.
5. **`AsyncGofile` HTTP/2, Điều khiển tắc nghẽn AIMD, OS Keyring & MCP v2**: extra tùy chọn `http2`, `zstd`, `keyring`, `all`, cùng `gft-mcp --allow-pack --allow-repo --allow-resources --transport streamable-http`.

---

## `0.2.2` → `0.2.3`

Phiên bản `0.2.3` **tương thích ngược 100%** với script CLI, envelope JSON (`schema_version: "1"`), file `profiles.json`, journal upload `state.part.json` và thư mục `download_queue` hiện có của `0.2.2`, đồng thời mở khóa nâng cấp hiệu năng, quy mô và workflow lớn:

### Khuyến nghị nâng cấp khi chuyển từ `0.2.2` sang `0.2.3`

1. **Chuyển xác thực container/CI từ Chromium sang QuickJS (đánh giá script ~80 ms)**:
   - Cài `python -m pip install 'gofile-tool[quickjs,crypto]'` và truyền `--auth-mode quickjs` hoặc `--auth-mode auto` (`Gofile(..., auth_mode="auto")` trong Python). Bạn không cần Playwright Chromium hay profile Docker seccomp tùy chỉnh nữa, trừ khi chủ động chọn `--auth-mode browser`.
2. **Dùng `with Gofile(...) as client:` trong Python (SDK v2)**:
   - `Gofile` giờ hỗ trợ lifecycle context manager cho pool kết nối `HTTPAdapter(64, 1024)` bền vững, `TokenPool` (`token_pool=[...]`), `progress_callback` theo byte và các method bậc nhất: `stream_upload`, `stream_download`, `archive_upload`, `archive_download`, `pack_upload`, `pack_download`, `sync_push`, `sync_pull`, `sync_bidirectional`, `dedup`, `clone`, `quota` và `reconcile_job`.
3. **Dùng `--journal-backend sqlite` và `gft job-reconcile` cho upload đệ quy lớn**:
   - Journal `state.part.json` hiện có vẫn hoạt động (giờ nâng lên `512 MiB` và `10.000.000` file). Job lớn mới nên truyền `--journal-backend sqlite --upload-workers 32` để có checkpoint WAL O(1), và dùng `gft job-reconcile --job-dir DIR --apply` thay vì kiểm tra tay sau crash.
4. **Dùng `gft queue` và `gft skill` bậc nhất**:
   - `python -m gofile_tool.jobs.download_queue` vẫn được hỗ trợ, và `gft queue` (`gft q`) giờ có ngay trên `gft` với `gft queue drain --jobs 1..128`.
   - Chạy `gft skill install -o ~/.claude/skills --force` để cài Agent Skill chính thức đóng gói.
5. **MCP server mở rộng (`gft-mcp`)**:
   - Mặc định `gft-mcp --read-root DIR` vẫn chỉ mở 2 tool offline (`gofile_plan_upload`, `gofile_job_status`), và `--allow-network --download-root DIR` vẫn mở đúng 4 tool như `0.2.2`. Các cờ khởi động opt-in mới `--allow-tree` (`gofile_tree`), `--allow-account` (`gofile_quota`, `gofile_dedup`) và `--allow-upload --upload-folder-id UUID` (`gofile_upload`) mở server lên tối đa 8 tool theo phạm vi operator.

---

## `0.2.1` → `0.2.2`

- Extra `[mcp]` chuyển từ MCP Python SDK `1.30` sang `2.3` (`>=2.3,<2.4`, Python `>=3.10`). Người dùng Python SDK trực tiếp đang migrate wrapper tùy chỉnh phải thay `FastMCP` bằng `MCPServer` và chuyển thuộc tính camelCase sang snake_case.
- Thêm `gft check` / `gft ck`, `gft profile` (`pf`, `config`), `gft commands` / `gft examples`, `doctor --local`, `doctor --network-only` và `download_queue` bền vững.
- HTTP 200 với `error-notOwner`, `error-owner` hoặc `error-limits` ánh xạ sang `ACCESS_DENIED` (exit code `3`).
- Output management redact trường `auth` trong khi giữ URL `directLink`.

---

## `0.2.0` → `0.2.1`

- Thêm bản địa hóa Anh/Việt (`--lang vi`, `GFT_LANG=vi`) cho `error.message` và `warnings` trong khi giữ `error.code` và `str(error)` bằng tiếng Anh.
- File `--export-token` của guest trở thành create-only (`COLLISION` trừ khi `--force`).
- Cờ argv `--token` thô trên CLI bị loại bỏ, thay bằng `--token-file`, `--token-pool`, `GOFILE_TOKEN` hoặc `--token-stdin`.
- HTTP 401/403 với `error-notPremium` ánh xạ sang `ACCESS_DENIED` thay vì khẳng định content ID tồn tại.

---

## `0.1.0` → `0.2.0`

| Hành vi `0.1.0` trước đây | Hành vi `0.2.x` |
|---|---|
| Chỉ có lệnh `gofile-tool` dài | CLI chính `gft` ngắn (`gofile-tool` và `gf` vẫn là alias) |
| Hành động `pip`/`apt`/`brew`/Tor ngầm | Bị loại bỏ; dependency và `--proxy` phải tường minh |
| `_token` bị echo trong output JSON | Bị loại bỏ; dùng `--export-token FILE` (`0600`) |
| Upload bị công khai ngầm | Yêu cầu `--public` tường minh |
| Ghi đè file đã tồn tại khác nội dung | Ném `COLLISION` không ghi đè |
| Chỉ có timeout CLI hợp tác | Watchdog deadline cứng giám sát chuỗi tiến trình |

Đọc [hợp đồng tự động hóa](../reference/automation-contract.md) và [tương thích API](gofile-api-compatibility.md) trước khi nâng cấp pipeline tự động.

---

## Di chuyển từ các công cụ upload Gofile khác

Nếu bạn chuyển từ `gofilepy`, `pygofile` hoặc script `curl` tự viết, ba ví dụ sau ánh xạ trực tiếp sang các cờ `gft` đã tài liệu hóa (không truyền token thô qua argv).

### 1. Upload một file

```bash
# Trước (curl)
curl -sS -F "file=@./photo.jpg" -F "folderId=FOLDER_ID" https://upload.gofile.io/uploadfile

# Sau (gft)
gft upload ./photo.jpg --folder-id FOLDER_ID --json
```

Xem [Upload từ CLI](cli-upload.vi.md) về `--token-file`, `--public` và kiểm tra hash từ xa.

### 2. Upload thư mục có resume

```bash
# Trước (vòng lặp shell / script gofilepy không có khôi phục khi gián đoạn)
for f in ./dataset/*; do curl -sS -F "file=@$f" -F "folderId=FOLDER_ID" https://upload.gofile.io/uploadfile; done

# Sau (gft — journal an toàn khi crash + resume)
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --upload-workers 8 --json
# Tiếp tục sau khi gián đoạn:
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --resume --auth-mode quickjs --token-file ./acc1.token --json
```

Xem [Upload từ CLI](cli-upload.vi.md) và [Quy trình CLI](cli-workflows.vi.md) về `job-status`, `job-reconcile` và `--journal-backend sqlite`.

### 3. Tải file bằng script

```bash
# Trước (curl)
curl -fsSL -o ./downloads/archive.bin "https://store1.gofile.io/download/web/CONTENT_ID/archive.bin"

# Sau (gft — tải an toàn, tránh ghi đè và có kiểm tra toàn vẹn)
gft download CONTENT_ID -o ./downloads --auth-mode quickjs --json
```

Xem [Tải file](downloads.vi.md) về `--segments`, `--resume-segments` và `--use-cache`.
