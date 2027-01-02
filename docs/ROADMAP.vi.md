# Roadmap

> **English summary.** This roadmap describes the direction of `gofile-tool` after `0.2.4`: what is planned, what is
> deliberately out of scope, and how to propose a change. It is a statement of direction, not a schedule, no item is
> promised for a specific release.

Tài liệu này mô tả hướng phát triển của `gofile-tool` sau `0.2.4`. Đây là **định hướng, không phải lịch cam kết**:
thứ tự có thể thay đổi và một số mục có thể bị loại bỏ. Mọi đề xuất đều được xem xét qua
[issue](https://github.com/ifprogod/gofile-tool/issues/new/choose).

> **Ghi chú kiểm chứng (`2026-12-19`):** các mốc `2026-12-14` và `2026-12-15` dưới đây là ngày ghi trong snapshot roadmap, không còn là ngày tương lai. Tài liệu này không tự xác nhận trạng thái xuất bản/đăng ký; hãy đối chiếu tag và artifact trước khi coi chúng là bản phát hành. Những nâng cấp trong `0.2.5` (đã phát hành 2026-12-21) không thuộc `0.2.4`.

## Snapshot trạng thái dự án, `0.2.8` (mốc ghi nhận: 2026-12-20; `0.2.9` chưa phát hành)

- CLI `gft` với `75` lệnh trong bảng `gft commands`, cộng các lệnh mở rộng mà parser nhận thêm ngoài bảng và các alias (xem `docs/guides/cli-workflows`), Python SDK v3, MCP server (`gft-mcp`, `12` công cụ, `4` resource và `3` prompt) và Agent Skill chính thức.
- Dòng hỗ trợ: Linux/macOS trên Python `3.11+`, mức sàn mà `0.2.5` nâng từ `3.9+`; Windows chưa được hỗ trợ và `gft doctor --local` nói thẳng điều đó thay vì chạy nửa vời.
- Đã phát hành trên PyPI: `0.1.0` → `0.2.0` → `0.2.1` → `0.2.2` → `0.2.3` → `0.2.4` → `0.2.5` → `0.2.6` → `0.2.7` → `0.2.8`.

### Nâng cấp đã phát hành trong `0.2.5`

- Nâng mức Python tối thiểu toàn dự án từ 3.9 lên 3.11; CI hiện kiểm thử Python 3.11–3.14. Đây là breaking change cho lần phát hành tới, không phải tuyên bố về mốc `0.2.4`.
- Chuyển MCP SDK từ 2.3.x sang 2.4.x sau khi rà soát mức Python tối thiểu và chạy hồi quy cục bộ.
- MCP công bố output schema `GofileToolMCPResultV1` cho envelope `ok/data` hoặc `ok/error`; shape payload `data` vẫn phụ thuộc từng tool.
- MCP read-only tools có annotations `readOnlyHint`, `destructiveHint=false`, `idempotentHint=true`; đây là hints advisory, không thay thế startup grants/scopes. Upload/download không được đánh dấu idempotent.
- CLI/MCP có fast path cho lệnh `--version`; số đo startup chỉ mang tính cục bộ, không phải cam kết benchmark.
- Các thay đổi trong `0.2.5` không thuộc `0.2.4`; đối chiếu tag `v0.2.5` và artifact để xác nhận nội dung đã phát hành.

### Có trong `0.2.6` (2026-12-25)

Toàn bộ dưới đây đã merge vào `main` sau `0.2.5` và phát hành trong bản này:

- **#97–#99:** chỉ số nén wire cho pack-upload, spinner tiến trình cải thiện, telemetry tiến trình trực tiếp.
- **Wave A (#100–#103):** nhãn thực nghiệm + bảng giới hạn cap, sửa nhịp limiter kèm chống đếm đôi retry,
  preflight token kèm ghi chú, quét tự động thư mục tạm theo tuổi.
- **Wave B (#104–#107):** bearer auth tùy chọn cho HTTP transport của MCP, thông báo tiến trình truyền file
  tùy chọn trong MCP tool, transport kế thừa `sse` sau chung policy HTTP, contract test theo fixture shape
  cho `restore`/`empty-recycle` (đóng #87).
- **Recipes, bench, daemon (#108–#110):** `gft schedule-recipe` (unit systemd/launchd/Windows cho `doctor`,
  `queue-drain`, `sync-mirror`), `tools.quality.benchmark_rate` (số đo `--limit-rate` publish được),
  `gft daemon` (vòng lệnh theo cấu hình kèm journal JSONL).
- **Tài liệu & tài khoản (#111–#115):** làm mới tài liệu hậu `0.2.5` kèm siết wording
  skill/Docker, làm mới số liệu landing docs-site, FAQ/CI-CD cho `sse` kế thừa, chẩn
  đoán tier `gft account`/`gft quota`, và hướng dẫn Free vs Premium đã kiểm chứng.
- **Tính năng dòng phát hành (#116–#119):** `gft reset-token`, bảng tóm tắt nén của
  `pack-inspect`, nhật ký tiếp tục của `pack-upload`, và audit tham chiếu CLI tiếng Việt
  kèm scanner.
- **Hậu kiểm toán (#120):** báo cáo phân tích độ đầy đủ và mười issue theo dõi
  (#127–#136: journal GC, khóa cùng nguồn, MCP search/links, live-smoke, snapshot
  ecosystem, ma trận serve, Windows).
- **Làm mới dependency (#121–#126):** mypy, coverage, zstandard, hypothesis,
  cyclonedx-bom và action upload-pages-artifact, ghim SBOM phát hành lấy từ lock file.
- **Cổng chất lượng & đồng bộ tài liệu (#137, #138):** scanner dòng help tiếng Anh và
  scanner cặp EN/VI trong `tools/dev.py check`, journal chỉ-thuộc-chủ, dòng output
  `resumed:`, và lần đồng bộ tài liệu đầy đủ.

### Có trong `0.2.7` (2026-12-29)

Các commit này đã được phát hành ngày `2026-12-29`: tag `v0.2.7`, artifact PyPI và image container
đều dựng từ đúng cây mã này. Catalogue `gft commands` báo `75` lệnh và parser nhận thêm
`11` lệnh mở rộng ngoài catalogue (đo trên `main`, 2026-12-20).

- **#142:** phát hành image container lên GHCR khi có tag `v*`, lỗi manual-web chỉ gợi ý, recipe
  `daemon` chạy dưới supervisor.
- **#143:** bộ dò lệch dữ liệu live dạng opt-in (`.github/workflows/smoke-live.yml` +
  `tools/smoke/validate_live_cycle.py`; đóng #134). Cần secret `GOFILE_SMOKE_TOKEN` và **chưa từng
  chạy thật**.
- **#144:** `gft history` — job nào đã upload một file và content id từ xa của nó.
- **#145:** `gft webui` — dashboard journal chỉ-đọc sau token riêng từng tiến trình.
- **#146:** check doctor `PLATFORM_SUPPORT`, pha 0 của #94 (`gofile-tool` chỉ chạy Linux/macOS; chưa
  hỗ trợ Windows).
- **#147–#148:** changelog cho `0.2.7` lúc đó còn chưa phát hành (các mục nằm trong `CHANGELOG.md`) và đợt rà tài liệu cho danh sách trên.
- **#149:** audit toàn bộ tài liệu (đo lại số module/test kèm guard, niên biểu `0.2.6`, độ phủ
  index, guide `gft webui`, dấu cách tiếng Việt).
- **#150 (issue #133):** hai công cụ MCP chỉ-đọc `gofile_search` và `gofile_links` — bề mặt MCP giờ
  là 12 công cụ theo phạm vi, 4 resource và 3 prompt.
- **#151 (issue #127):** `gft cleanup` dọn thêm journal resume `pack-upload` cũ
  (`--resume-older-than`, mặc định `30d`, chỉ xem trước nếu thiếu `--apply`).
- **#152 (issue #129):** các lần `pack-upload` đồng thời trên cùng một nguồn được tuần tự hóa
  bằng khóa advisory theo digest và báo `BUSY` thay vì ghi nhật ký xen kẽ.
- **#157:** rà soát tên toàn kho — một quy ước ngôn ngữ tài liệu (`X.md` tiếng Anh, `X.vi.md` tiếng
  Việt; bỏ `.en.md`), tên tài liệu kebab-case, và đổi tên module/test/script theo vai trò miền
  (`pack/upload.py`, `gateways/http_ranges.py`, `xml_codec.py`, `extraction_hardening.py`,
  `cli/command_help/usage*.py`, `benchmark_rate.py`). Quy tắc nằm ở `docs/development/layout-map.md` §0.
- **#164 (issue #158–#163):** roadmap ghi nhận các issue nền tảng đang cần người nhận.
- **#165:** đợt chuẩn hóa văn phong tài liệu — quy tắc đặt tên và trạng thái cục bộ được phát biểu
  theo văn phong maintainer trong `layout-map.md` và các guide upload/operations. Không đổi quy tắc,
  đường dẫn hay mặc định nào.
- **#166:** sửa các điểm gãy hợp đồng CLI và bộ đếm trên landing page do một lượt chạy end-to-end
  thật phát hiện.
- **#167:** đường dẫn cục bộ không tồn tại giờ trả `NOT_FOUND`, và lỗi tham số nêu rõ tên lệnh.
- **#168:** bốn frontend cục bộ — `gft version`, `gft env`, `gft support-bundle` và `gft mcp`
  (catalogue `68` → `72`).
- **#169:** `gft link-info`, `gft update-check`, `gft skill list`, completion PowerShell và kiểm tra
  bind của MCP (catalogue `72` → `74`).
- **#170:** `gft mcp --list-tools` và `gft history --export FILE` (export JSON Lines chỉ-tạo-mới).
- **#171:** `gft doctor --fix-plan`, `gft serve --bind-test` và `gft env --diff FILE`.
- **#172:** `gft` trần in bản tổng quan lệnh, và gợi ý khi lỗi khớp với chính lỗi đang giải thích.
- **#173:** `tools/quality/check_links.py` cùng `.github/workflows/check-links.yml` — crawl cho site
  tài liệu đã deploy (sitemap, các trang, đích nội bộ và đích ngoài tùy chọn), chạy theo yêu cầu và
  hằng tuần, không bao giờ chặn pull request hay deploy.
- **#174:** `tools/quality/link-ignore.txt` giữ những link mà tài liệu đã ghi nhận là chết ra khỏi
  danh sách lỗi của crawl, báo chúng là documented, và nêu tên mục nào phân giải lại được.
- **#154:** `gft state` — kiểm kê chỉ-đọc trạng thái cục bộ mà một lần bảo trì sẽ chạm tới
  (journal job, hàng đợi, khóa, cache blob, profiles, allowlist plugin, policy) kèm số mục, số byte,
  thời điểm sửa mới nhất, số symlink bị bỏ qua và cờ cắt bớt; lệnh không mở client, không đọc token,
  báo lần duyệt bị chặn là truncated và dừng ở `MAX_ENTRIES` mỗi root.
- **#155:** event tiến trình `--stream-json` cho mọi lệnh chạy lâu: `sync`, `pack-*`, `archive-*`,
  `stream-*`, `dedup`, `repo`, `backup-*`, `lifecycle`, `batch`, `pack-heal` và `verify` nhận cờ này,
  quảng bá nó trong `gft help COMMAND`, phát `command_start` trước lời gọi mạng đầu tiên, một
  `item_done` cho mỗi mục được báo, và `command_done` kèm `ok`/`elapsed_ms` (lượt chạy lỗi vẫn đóng
  luồng event trước envelope lỗi).
- **#153:** ratchet độ phủ tiếng Việt cho message runtime. `gft` có thêm catalog template
  (`i18n/catalog.TEMPLATES`): message có nội suy được khớp ngược về template `{}` của nó và render
  sang tiếng Việt, nên không phải sửa bất kỳ chỗ gọi nào. `tools/quality/check_i18n_coverage.py`
  quét mọi message được truyền cho constructor lỗi và báo lỗi khi độ phủ tụt dưới mức đã ghi —
  đo được `608/608` message tĩnh và `275/275` message template (`100%` cả hai).
- Còn mở từ audit #120: #135, #136 và phần còn lại của #94 — đường ghi trên Windows cần một job CI
  `windows-latest` thật trước khi có thể tuyên bố hỗ trợ. #127, #129 và #133 đã đóng.
- Việc mới mở ngày 2026-12-20 — **#153**, **#154** và **#155** đều đã xong; **#158**, **#159**,
  **#160**, **#161** và **#163** vẫn mở cùng #94, #135 và #136.

### Có trong `0.2.8` (2026-12-31)

Đã phát hành ngày `2026-12-31`: tag `v0.2.8`, artifact PyPI và image container GHCR đều build từ cây này.

- **`gft serve --mount DIR` (#199):** gateway WebDAV cục bộ có thể được mount thành thư mục qua `rclone mount`,
  kèm `--rclone-arg` cho cờ bổ sung và `--dry-run` in đúng argv. Cố ý là wrapper trên rclone chứ không viết FUSE
  trong repo: Gofile trả link có chữ ký và hết hạn, không có rename hay ghi ngẫu nhiên, nên một filesystem POSIX
  sẽ phải bịa semantics. Từ chối: `MOUNT_UNAVAILABLE` (thiếu rclone), `INVALID_INPUT` (protocol khác webdav, thư
  mục tương đối, hoặc kết hợp `--serve-requests`), `UNSAFE_PATH` (symlink hoặc thư mục không tồn tại).
- **Ánh xạ cổng đang bận (#200):** cổng bị chiếm giờ trả `INVALID_INPUT` kèm message hành động được, thay cho
  `FILESYSTEM_ERROR` cùng lời khuyên filesystem; `--port 0` được nêu là cách sửa.
- **Tài liệu:** mục 3 của hướng dẫn rclone mô tả `--mount` ở cả hai ngôn ngữ, hướng dẫn di chuyển có mục
  `0.2.7` → `0.2.8`, hướng dẫn xử lý sự cố ghi lại hành vi cổng bận.
- **Phân tầng đóng góp:** `CONTRIBUTING.md` §5 giải thích các nhãn `difficulty: starter` / `intermediate` /
  `advanced`, và backlog có thêm mười hai issue mới kèm tiêu chí nghiệm thu (#201–#212): ba starter, sáu
  intermediate, ba advanced, gồm workflow DSL (#208) và primitive approval cho MCP (#209).

## Ưu tiên 1, Phát hành và độ tin cậy

| Việc | Trạng thái | Ghi chú |
|---|---|---|
| Phát hành qua PyPI Trusted Publishing kèm provenance | Đã đăng ký (2026-12-15) | Publisher trên PyPI: owner `ifprogod`, repository `gofile-tool`, workflow `release.yml`, environment `pypi`. Bản phát hành kế tiếp sẽ qua OIDC, không dùng API token |
| Commit của maintainer hiển thị **Verified** | Xong (2026-12-15) | Khóa SSH đã được thêm dưới dạng **Signing Key**; các commit `6810fd0`, `18f5a06` và `4d9d899` hiện Verified |
| Xác nhận hiển thị của issue forms khi đăng nhập | Đang chờ | Schema đã hợp lệ; cần kiểm tra trên trình duyệt |
| Sửa lỗi upload dưới symlink hệ thống trên macOS | Đã sửa | Có trong `0.2.5` |
| Bản phát hành `0.2.5` | Đã phát hành (2026-12-21) | Gồm bản sửa lỗi symlink trên macOS, README và mô tả PyPI mới, tên tác giả `hieu`; là lần đầu phát hành qua Trusted Publishing |
| Bản phát hành `0.2.6` | Đã phát hành (2026-12-25) | Nhật ký tiếp tục pack + tóm tắt nén wire, `gft reset-token`, `gft daemon` + `schedule-recipe`, chẩn đoán tier tài khoản, MCP bearer/progress/`sse`, cổng cặp tài liệu |
| Bản phát hành `0.2.7` | Đã phát hành (2026-12-29) | `--stream-json` cho mọi lệnh chạy lâu, catalog message runtime tiếng Việt đầy đủ (602 tĩnh + 272 template), `gft state`/`gft history`/`gft webui`, MCP chỉ-đọc `gofile_search`/`gofile_links`, check `PLATFORM_SUPPORT`, `cleanup` dọn journal resume, lock `pack-upload` theo digest, phát hành image GHCR, đợt rà độ chính xác tài liệu thứ hai |
| Bản phát hành `0.2.8` | Đã phát hành (2026-12-31) | `gft serve --mount` qua rclone với `--rclone-arg` và
  `--dry-run` in argv, lỗi cổng bận được báo là xung đột cổng thay vì lỗi filesystem, mục 3 hướng dẫn
  rclone, mục migration `0.2.7` → `0.2.8`, và phân tầng đóng góp với mười hai issue có phạm vi rõ |
| Bản phát hành `0.2.9` | Chưa phát hành | `gft doctor --local` thêm kiểm tra `RCLONE` cho phụ thuộc của `serve --mount` ([#202](https://github.com/ifprogod/gofile-tool/issues/202) đã đóng); bảy lệnh frontend nêu rõ `--lang` và thoát `2` ở cả hai cách viết ([#207](https://github.com/ifprogod/gofile-tool/issues/207) đã đóng) |
| `gft-mcp --version` | Xong — [#1](https://github.com/ifprogod/gofile-tool/issues/1) đã đóng | Cờ `--version` in `gft-mcp {version}` (`integrations/mcp/launcher.py`) |
| `tools/quality/reproducible_sdist.py` chạy được khi thiếu hard link | Xong — [#2](https://github.com/ifprogod/gofile-tool/issues/2) đã đóng | Fallback tạo file exclusive (`O_EXCL`) khi hệ thống cấm hard link |

## Ưu tiên 2, Tài liệu và cộng đồng

- **Bản dịch tiếng Anh cho năm hướng dẫn:** hoàn tất — `installation`
  ([#3](https://github.com/ifprogod/gofile-tool/issues/3) đã đóng), `troubleshooting`
  ([#4](https://github.com/ifprogod/gofile-tool/issues/4) đã đóng), `mcp`, `python-sdk` và
  `gofile-api-compatibility` đều có bản `.md` song song.
- **Thêm "good first issue"** cho các việc nhỏ, có tiêu chí nghiệm thu rõ ràng; xem [CONTRIBUTING](https://github.com/ifprogod/gofile-tool/blob/main/CONTRIBUTING.md).
- **Cần người giúp: độ phủ nền tảng và môi trường.** Năm việc này còn mở vì chúng cần phần cứng, hệ điều hành hoặc mạng mà CI không có; mỗi issue ghi rõ một báo cáo hay một patch phải chứa những gì:
  - [#158](https://github.com/ifprogod/gofile-tool/issues/158) — báo cáo QA Windows (Windows 10/11, ARM64, Server, WSL2, profile OneDrive bị redirect, đường dẫn dài). Phase 0 của #94; checklist 15 phút mỗi máy.
  - [#159](https://github.com/ifprogod/gofile-tool/issues/159) — thư mục người dùng đúng chuẩn nền tảng (`~/Library` trên macOS, Known Folders trên Windows) kèm migration một lần.
  - [#160](https://github.com/ifprogod/gofile-tool/issues/160) — ma trận tương thích filesystem (NFS, SMB, FUSE, exFAT, APFS không phân biệt hoa thường, HOME chỉ đọc) chạy bằng probe stdlib.
  - [#161](https://github.com/ifprogod/gofile-tool/issues/161) — image container đa kiến trúc (`linux/amd64` + `linux/arm64`) có kiểm chứng offline từng kiến trúc.
  - [#163](https://github.com/ifprogod/gofile-tool/issues/163) — CPython 3.14t không GIL, FreeBSD, và harness soak runtime.
- **Cập nhật ảnh chụp hệ sinh thái** trong [danh sách dự án Gofile](ecosystem/gofile-projects.vi.md) khi có thay đổi lớn.
- **Đã đóng vì đã có sẵn ([#162](https://github.com/ifprogod/gofile-tool/issues/162)):** lo ngại về SOCKS
  không còn đúng. `PySocks>=1.7.1,<2` là phụ thuộc runtime chính (`pyproject.toml`), nên
  `--proxy socks5://` / `socks5h://` đi ra mạng qua transport SOCKS của urllib3;
  `tests/fixtures/proxy.py` dựng một SOCKS5 server thật và `tests/integration/test_simulator.py`
  chạy end-to-end qua nó. Proxy chết giờ trả `NETWORK_ERROR` (lỗi kết nối), không phải lỗi thiếu phụ thuộc.

## Ưu tiên 3, Tính năng

- **Windows native.** Mã nguồn dùng descriptor POSIX (`dir_fd`, `os.pwrite`, `os.fchmod`) nên chưa chạy được trên
  Windows. Cần một đợt rà soát khả thi trước khi hứa hẹn; cho tới lúc đó, Windows chỉ được hỗ trợ qua container hoặc WSL.
- **Cổng cục bộ `gft serve` (HTTP 206 / WebDAV / S3).** Tiếp tục làm ổn định và bổ sung kiểm thử với các client thực tế.
- **i18n.** Hiện có tiếng Việt và tiếng Anh; các ngôn ngữ khác chỉ được thêm khi có người bảo trì.
- **Docker image chính thức.** Đang cân nhắc xuất bản image trên GitHub Container Registry; hiện tại `Dockerfile`
  được kiểm chứng trong CI và người dùng tự build.

## Không nằm trong kế hoạch

- **Vượt giới hạn của Gofile.** Không có chế độ bypass, không dò mật khẩu, không khai thác lỗ hổng, không dùng
  endpoint chưa công bố. Công cụ chỉ làm những gì tài khoản của bạn được phép.
- **Daemon tự khởi động hoặc do service quản lý.** `gft daemon run` chạy vòng lịch do operator cung cấp
  (journal JSONL, dừng êm khi nhận SIGTERM) nhưng không cài unit, không tự khởi động và không quản lý
  process; `sync`, `queue drain` và `check` vẫn chạy tường minh theo lệnh hoặc qua bộ lập lịch hệ thống.
- **Công cụ xóa hoặc công khai nội dung qua MCP.** MCP chỉ cung cấp công cụ đọc, tải có giới hạn và upload vào thư mục
  do operator chỉ định.

## Cách đề xuất thay đổi

1. Mở issue bằng [mẫu phù hợp](https://github.com/ifprogod/gofile-tool/issues/new/choose) và mô tả bài toán trước khi
   mô tả giải pháp.
2. Với thay đổi lớn (CLI, định dạng file, giao thức MCP), hãy thảo luận trong issue trước khi viết mã.
3. Đọc [CONTRIBUTING](https://github.com/ifprogod/gofile-tool/blob/main/CONTRIBUTING.md) để biết cách chạy cổng kiểm chất lượng và [CHANGELOG](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) để
   xem những gì đã thay đổi.
