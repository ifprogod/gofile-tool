# Xử lý sự cố, chẩn đoán và phục hồi an toàn (`0.2.8`)

Khi gặp lỗi, luôn bắt đầu từ `error.code`, exit code, phiên bản (`gft --version`) và kết quả chẩn đoán offline. Không bao giờ gửi file token, mật khẩu thư mục, khóa mã hóa hay passphrase, URL trực tiếp, hoặc nhật ký chưa lọc vào issue/chat. Bảng mã lỗi đầy đủ nằm trong [Automation contract](../reference/automation-contract.md).

## 1. Chẩn đoán offline và QuickJS trước tiên

```bash
gft --version
gft version --json
gft env --json
gft support-bundle -o ./gft-support
gft doctor --local --json
gft doctor --local --out ./diagnostics --diagnostic-file diagnostic-new.json --json
gft doctor --auth-mode quickjs --json
gft doctor --network-only --network-strict --timeout 10 --json
```

- `gft version --json` báo phiên bản package, phiên bản distribution (kèm `distribution_metadata_stale: true` khi metadata đã cài lệch với package đang chạy), trình thông dịch, nền tảng, đường dẫn cài đặt, entry point và extra tùy chọn nào import được. `gft env --json` báo cấu hình đã phân giải — *nguồn* credential thay vì giá trị, đường dẫn policy/profiles/plugin-allowlist/cache kèm trạng thái tồn tại, các gốc XDG, proxy rút gọn về `scheme://host:port`, ngôn ngữ, và biến `GOFILE_*`/`GFT_*`/proxy nào đang được đặt. `gft support-bundle -o DIR` ghi `version.json`, `environment.json` và `manifest.json` chứa độ dài byte cùng SHA-256 của từng file; không bao giờ chứa byte credential, nội dung file hay metadata từ xa, nên thư mục này đính kèm issue được ngay. `gft env --diff ./gft-support` (hoặc thư mục bất kỳ chứa `environment.json` của bundle) so cấu hình đang chạy với bundle đó và báo các khóa dạng dấu chấm `changed`, `added`, `removed`, kèm `identical` và số `differences` — vẫn offline, credential vẫn chỉ hiện ở mức nguồn. Cả hai lệnh chạy offline và không tạo client.
- `doctor --local --fix-plan` thêm `data.fix_plan`: mỗi check không `ok` một mục kèm lệnh cụ thể để khắc phục (`PLATFORM_SUPPORT` → lựa chọn container/WSL2, `OUTPUT_DIRECTORY` → `-o` ghi được, `PROXY_CONFIGURATION` → `gft env --json` cùng dạng proxy được báo, `BROWSER_SANDBOX` → bỏ `--browser-no-sandbox`, `TOKEN_PROVIDER` → cài extra `quickjs`, `RCLONE` → cài rclone cho `serve --mount`, hoặc serve WebDAV cho bất kỳ client nào). Lệnh này không tự chạy gì, và `--fix-plan` không kèm `--local` là `INVALID_INPUT`.
- `doctor --local` không tạo client mạng, không đọc token, không tạo guest, không mở trình duyệt, không gọi endpoint và không phát telemetry. Nó từ chối mọi lệnh không phải `doctor`, mọi target, `--network-only`, `--export-token`, `--token-file`, `--token-stdin`, `--password-env`.
- Báo cáo chỉ gồm sự thật cục bộ trong allowlist: phiên bản, Python, nền tảng, `filesystem_guard`, bốn extra `playwright` / `quickjs` / `cryptography` / `mcp`, `proxy_configured` và các kiểm tra `PLATFORM_SUPPORT`, `OUTPUT_DIRECTORY`, `PROXY_CONFIGURATION`, `BROWSER_SANDBOX`, `TOKEN_PROVIDER`, `RCLONE`. `RCLONE` chỉ tra `rclone` trên `PATH` (không bao giờ chạy nó và chỉ báo có/không, không nêu đường dẫn), để thiếu phụ thuộc mount hiện ở đây thay vì lúc `serve --mount`.
- `--diagnostic-file` là create-only; file đã tồn tại là `COLLISION`. Tên tương đối được đặt trong `--out`.
- `doctor --network-only` dò các endpoint HTTPS cố định mà không tạo tài khoản; thêm `--network-strict` để thoát `4` (`NETWORK_ERROR`) khi có endpoint không tới được.

## 2. Bảng tra nhanh mã lỗi

| Mã (`exit`) | Nghĩa | Việc cần làm |
|---|---|---|
| `INVALID_INPUT` (`2`) | Tham số, đường dẫn, cấu hình hoặc trạng thái không hợp lệ | Đọc `error.message`; kiểm tra cú pháp bằng `gft help COMMAND` và [catalog cờ](../reference/cli-options.md) |
| `UNSAFE_PATH` (`2`) | Tên hoặc đường dẫn không an toàn (symlink, `..`, tên điều khiển, thoát khỏi root, thư mục đích không thuộc sở hữu người dùng hoặc ghi được cho group/world) | Không dùng `--strict` nếu muốn bỏ qua kèm cảnh báo; chọn thư mục đích khác; kiểm tra quyền sở hữu thư mục |
| `COLLISION` (`2`) | Đích đã tồn tại (file tải, file mã hóa, thành viên giải nén, `--export-token`, job, bundle chẩn đoán) | Đổi đích, xóa file cũ, hoặc dùng cờ tương ứng khi có: `--force` (`--export-token`, `sign`, `skill install`), `--overwrite` (`archive-download`), `--resume` (job upload, hàng đợi) |
| `AUTH_REQUIRED` (`3`) | Thiếu credential, thiếu quyền owner, sai tài khoản cho job, thiếu passphrase kho mã hóa, thiếu phạm vi MCP | Xem mục 4 |
| `ACCESS_DENIED` (`3`) | Dịch vụ từ chối truy cập (HTTP `401`/`403`, `error-owner`, `error-notOwner`, `error-limits`, `error-token`, `error-wrongToken`, `error-accountId`, hoặc `error-notPremium` kèm `401`/`403`) | Kiểm tra token, quyền sở hữu và mã nội dung; phản hồi này **không** xác nhận mã nội dung có tồn tại hay không |
| `NOT_FOUND` (`3`) | Không có nội dung, thư mục, job, journal, plugin hay khóa (HTTP `404`, `error-notFound`) | Kiểm tra lại mã nội dung, `--job-dir`, `--queue-dir` |
| `PREMIUM_REQUIRED` (`3`) | Dịch vụ báo hạn chế theo hạng tài khoản (`error-notPremium` không kèm `401`/`403`) | Dùng tài khoản có quyền; đây là giới hạn của dịch vụ |
| `PASSWORD_REQUIRED` (`3`) | Nội dung yêu cầu mật khẩu | Truyền `--password-env VAR_NAME` (biến chứa mật khẩu thuần; client tự băm SHA-256) |
| `CONTENT_EXPIRED` (`3`) | Nội dung đã hết hạn | Dùng `gft lifecycle … --lifecycle-action keepalive --yes` để gia hạn trước khi hết hạn, hoặc khôi phục từ bản sao |
| `CONTENT_FROZEN` (`3`) | File nằm trong kho lạnh (`isFrozen`) | Chờ dịch vụ mở băng; GFT không vượt yêu cầu truy cập của dịch vụ |
| `POLICY_DENIED` (`3`) | `gft.policy.toml` cục bộ từ chối lệnh (danh sách cấm, chỉ-được-dry-run, cấm ghi đè, trần byte mỗi lần chạy) | Sửa chính sách, lên kế hoạch bằng `--dry-run`, hoặc đặt `GFT_POLICY_BYPASS=1` (ghi nhật ký kiểm toán); xem [chính sách & hàng rào](policy-and-guardrails.md) |
| `NETWORK_ERROR` (`4`) | Lỗi mạng, TLS, proxy, timeout hoặc HTTP `5xx` | Xem mục 5 |
| `RATE_LIMIT` (`4`) | HTTP `429` hoặc `error-rateLimit` | Xem mục 5 |
| `DEADLINE` (`4`) | Hết ngân sách thời gian của supervisor | Xem mục 5 |
| `BUSY` (`4`) | Khóa đích đang được tiến trình khác giữ, hoặc vượt `--max-concurrent` của MCP | Đợi tiến trình kia xong, chạy `gft clean-locks`, hoặc tăng `--max-concurrent` |
| `PARTIAL_FAILURE` (`5`) | Một phần thao tác thất bại (một số file, một số job, một mục quản lý, trạng thái từ xa mơ hồ) | Kiểm tra `data`/journal trước khi chạy lại; không xóa journal |
| `INTEGRITY_ERROR` (`5`) | Hash, kích thước, chữ ký, tag GCM hoặc chuỗi hash kiểm toán không khớp | Xem mục 7 |
| `SCHEMA_ERROR` (`6`) | Phản hồi hoặc dữ liệu không đúng hình dạng (JSON không hợp lệ, journal hỏng, manifest không phải object, plugin sai kiểu, URL tải không phải subdomain HTTPS của Gofile) | Kiểm tra nguồn dữ liệu; với journal dùng `gft job-status` |
| `API_ERROR` (`6`) | Lỗi dịch vụ không thuộc các nhóm trên (ví dụ webhook trả mã lỗi) | Đọc `http_status`; thử lại sau |
| `FILESYSTEM_ERROR` (`6`, hoặc `1` với `gft queue`) | Thao tác filesystem thất bại | Kiểm tra quyền, dung lượng đĩa, đích là thư mục hay file |
| `WORKER_ERROR` (`6`) | Supervisor không khởi động được worker hoặc worker không trả JSON hợp lệ | Chạy lại với `--json`; kiểm tra Python/venv của `gft` |
| `INTERNAL_ERROR` (`6`) | Lỗi ngoài dự kiến | Báo lỗi kèm `error.code`, phiên bản và `gft doctor --local --json` |
| `WEBSITE_TOKEN_UNAVAILABLE` (`6`) | Không sinh được `X-Website-Token` | Xem mục 3 |
| `LIMIT_EXCEEDED` (`6`) | Vượt trần an toàn (số file/byte giải nén, số thành viên tar, kích thước header envelope) | Giảm phạm vi hoặc dùng công cụ phù hợp; xem [Giới hạn runtime](../reference/limits.md) |
| `BUDGET_EXCEEDED` (`6`) | `gft check` vượt `--budget` / `--max-bytes` | Tăng ngân sách, chia nhỏ danh sách, hoặc dùng `--offset` / `--take` |
| `INSUFFICIENT_SPACE` (`6`) | `gft check` chạm biên an toàn dung lượng trống (`--min-free-bytes`, mặc định `64 MiB`) | Giải phóng đĩa hoặc đổi thư mục tạm |
| `RESULT_TOO_LARGE` (`6`) | Kết quả MCP vượt `--max-result-bytes` | Thu hẹp truy vấn (`max_files`, `page_size`) hoặc tăng trần |
| `APPROVAL_REQUIRED` (`6`) | Công cụ MCP thuộc phạm vi cần token phê duyệt dùng một lần | Chỉ phát sinh khi nhúng `ScopePolicy`; xem [hướng dẫn MCP](mcp.md) |
| `CANCELLED` (`130`) | Người dùng hủy (`SIGINT`) hoặc `cancel_event` được đặt | Kiểm tra trạng thái từ xa trước khi chạy lại mutation |

## 3. `WEBSITE_TOKEN_UNAVAILABLE` (thiếu trình duyệt hoặc sandbox container)

- **Cách khắc phục nhanh nhất (khuyến nghị)**: cài `python -m pip install 'gofile-tool[quickjs]'` và truyền `--auth-mode quickjs` (hoặc `--auth-mode auto`). QuickJS chạy trong bộ nhớ tiến trình với giới hạn `64 MiB` RAM, thực thi script mất ~80 ms (lần gọi đầu ~210 ms gồm tải `wt.obf.js`; token được cache tối đa 10 phút trong tiến trình) và hoạt động trên container rootless/read-only mà không cần Chromium hay thư viện X11/GTK.
- Nếu bắt buộc dùng `--auth-mode browser`: cài `gofile-tool[browser]`, chạy `python -m playwright install chromium` (và `install-deps chromium` trên Linux), đồng thời xem `docker/README.md` về hồ sơ seccomp. `Browser token provider timed out` nghĩa là Chromium không trả token trong thời gian cho phép.
- `--auth-mode api` bỏ qua hoàn toàn việc sinh `websiteToken`; quyền của tài khoản/hạng dịch vụ vẫn áp dụng.
- `--browser-no-sandbox` chỉ dùng trong container đã cô lập và không có đặc quyền; nó luôn thêm cảnh báo vào `warnings`.

## 4. `AUTH_REQUIRED`, `ACCESS_DENIED`, `PREMIUM_REQUIRED`, `NOT_FOUND`, `PASSWORD_REQUIRED`

- CLI không nhận token thô trên `argv`. Dùng `--token-file FILE` (`chmod 600` trên POSIX), `--token-pool FILE` (`0600`), `--token-keyring service:account`, `GOFILE_TOKEN` hoặc `--token-stdin`.
- `--token-stdin` cần `stdin` được pipe/redirect, chứa đúng một dòng ASCII in được dài tối đa `8192` byte. Nó **không** dùng được với `stream-upload`, `stream-download`, `serve`, `tui`, `git-lfs`, `batch -`, với `guest`, và không được kết hợp với `--token-file`, `--token-pool`, `--token-keyring` hay `GOFILE_TOKEN`.
- `gft login --export-token FILE` không có nguồn token nào (`--token-file`, `--token-pool`, `--token-keyring`, `--token-stdin`, `GOFILE_TOKEN`) sẽ hỏi token ẩn trên terminal; nếu `stdin` không phải terminal thì trả `AUTH_REQUIRED`.
- HTTP `401`/`403` kèm `error-notPremium` được phân loại là `ACCESS_DENIED` vì Gofile có thể trả mã này cho cả mã nội dung không tồn tại hoặc không đủ quyền. `error-notPremium` không kèm `401`/`403` mới là `PREMIUM_REQUIRED`.
- Guest `upload`, `archive-upload`, `stream-upload` cần `--export-token FILE`; nếu không có, lệnh trả `INVALID_INPUT` trước khi tạo tài khoản.
- Kho mã hóa (`gft repo`): `backup`, `snapshots`, `restore` và `check` trả `AUTH_REQUIRED` nếu thiếu `--key-env`, metadata snapshot cũng được mã hóa. Kho không mã hóa lại từ chối passphrase bằng `INVALID_INPUT`.
- Hàng đợi tải xuống: `run`/`drain` cần token tài khoản tường minh, và job gắn với dấu vân tay SHA-256 của token đã chạy nó; đổi tài khoản sẽ bị từ chối.
- MCP: công cụ mạng cần `--allow-network` cùng `GOFILE_TOKEN`; khi dùng `--scope`, mọi công cụ đã bật phải được phủ bởi phạm vi đã cấp, nếu không launcher in `Invalid MCP policy: …` và thoát `2`.

## 5. `RATE_LIMIT` (HTTP `429`), `NETWORK_ERROR`, `DEADLINE`, `BUSY`

- Khi gặp HTTP `429`: giảm `--workers` / `--segments`, tôn trọng `Retry-After`, hoặc cấu hình `--token-pool ./pool.tokens` chứa các tài khoản hợp lệ để client tự xoay vòng an toàn luồng. `--adaptive-rate` bật pacing AIMD.
- Khi upload chậm do khoảng cách địa lý: dùng `--upload-region fastest` để client đo độ trễ song song và chọn cụm máy chủ gần nhất.
- `NETWORK_ERROR` chỉ được tự động thử lại trong ngân sách `--retries` khi request là GET, hoặc upload bị từ chối bằng `429`/`5xx` hay chưa gửi byte nào. Lỗi sau khi đã gửi byte (read timeout, reset, body cắt) **không** được tự động gửi lại.
- Khi chạm `DEADLINE`: supervisor giết cây tiến trình worker (SIGKILL theo process group trên POSIX, `taskkill /T /F` trên Windows) và trả exit `4` với thông điệp “process-tree termination may be incomplete”. Việc chấm dứt có thể chưa hoàn tất, nên **kiểm tra trạng thái từ xa** hoặc chạy `gft job-reconcile` trước khi chạy lại mutation, và kiểm tra file `--export-token`.
- `BUSY` từ khóa đích nghĩa là một tiến trình khác đang ghi cùng đích. Chạy `gft clean-locks [DIRECTORY] --json` để dọn khóa không còn ai giữ; khóa còn hiệu lực được đếm trong `busy` và giữ nguyên.
- `SIGINT` trả `CANCELLED` (exit `130`). Với `gft queue`, job đang chạy được đánh dấu `interrupted` và cần `--resume`.
- Cổng đang bận bị từ chối trước mọi lời gọi Gofile: `gft serve`, `gft webui` và `gft mcp` đều trả
  `INVALID_INPUT` kèm `Address already in use` (exit `2`), và `--port 0` sẽ chọn cổng tạm thay thế.
  Trước `0.2.8`, lỗi này hiện ra với người vận hành dưới dạng `FILESYSTEM_ERROR: Filesystem operation failed:
  Address already in use`, và lời khuyên "kiểm tra dung lượng trống" là sai với một xung đột cổng.

## 6. Phục hồi job upload (`inflight`), hàng đợi và dọn khóa

```bash
# Xem trạng thái journal (tự nhận diện cả state.part.json và state.sqlite3):
gft job-status --job-dir ./upload.job --json
gft job-status --job-dir ./upload.job --summary --json   # chỉ đếm, không giải mã từng dòng file

# Tìm job nào đã upload một file, và content id từ xa nó nhận (chỉ đọc, không gọi API):
gft history ./dataset/part-0001.parquet --root . --json
gft history --root ./jobs --size 4718592 --sha256 HEX --limit 5 --json

# Đối soát an toàn các file đang ở trạng thái inflight sau khi mất mạng/crash:
gft job-reconcile --job-dir ./upload.job --apply --auth-mode quickjs --token-file ./owner.token --json

# Tiếp tục upload sau khi đã đối soát:
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --resume --auth-mode quickjs --token-file ./owner.token --json

# Hàng đợi tải xuống: xem, hủy hợp tác, tiếp tục:
gft queue list --queue-dir ./queue
gft queue status JOB_ID --queue-dir ./queue
gft queue cancel JOB_ID --queue-dir ./queue
gft queue run JOB_ID --queue-dir ./queue --token-file ./owner.token --auth-mode quickjs --resume

# Dọn sạch các file khóa không còn tiến trình giữ (idle locks):
gft clean-locks ./downloads --json

# Quét các thư mục tạm gft-download-check-* còn sót sau SIGKILL/mất điện:
gft cleanup --json                 # chỉ xem trước (mặc định)
gft cleanup --apply --json         # xóa thư mục đã nghỉ quá 24h
```

- `--resume` bị từ chối bằng `INVALID_INPUT` khi nguồn, nội dung, tài khoản hoặc thư mục đích đã thay đổi so với lúc tạo job; bằng `PARTIAL_FAILURE` khi còn bản ghi `inflight` chưa đối soát; bằng `COLLISION` khi job đã tồn tại mà không có `--resume`.
- `job-reconcile` phân loại từng bản ghi: `confirmed_done`, `absent_reset_pending`, `confirmed_folder`, `absent_folder`. Nhiều kết quả khớp là `PARTIAL_FAILURE` (“Ambiguous remote state”), tuyệt đối không tự động chọn.
- Tuyệt đối **không xóa tay** `state.part.json` / `state.sqlite3` để ép upload lại từ đầu, việc đó sẽ nhân bản toàn bộ file đã đẩy thành công lên thư mục đích. Nếu lỡ phát sinh file trùng trên Gofile, hãy kiểm tra bằng `gft dedup FOLDER_ID --recursive --json` rồi dọn sạch bằng `gft dedup FOLDER_ID --recursive --apply --yes --json`.
- Trong hàng đợi, thư mục `.enqueue-<id>` còn sót sau sự cố được bỏ qua an toàn; thư mục job hoàn chỉnh nhưng hỏng sẽ báo lỗi rõ ràng thay vì biến mất.
- `gft cleanup` quét các thư mục `gft-download-check-*` còn sót do SIGKILL/mất điện: mặc định chỉ xem trước, chỉ xóa mục đã nghỉ lâu hơn `--older-than` (mặc định `24h`), và tuyệt đối không đi theo symlink.

## 7. Lỗi giải mã (`INTEGRITY_ERROR`), giải nén archive (`INVALID_INPUT`, `LIMIT_EXCEEDED`) và `COLLISION`

- Với `decrypt` / `archive-download --key-env` / `envelope-decrypt`: sai mật khẩu, sai khóa riêng, dữ liệu bị sửa đổi hoặc luồng bị cắt sẽ báo `INTEGRITY_ERROR` ngay ở frame `1 MiB` đầu tiên sai tag GCM mà không xuất dữ liệu hỏng. `decrypt_filename` sai khóa hoặc sai `context` cũng là `INTEGRITY_ERROR`.
- `encrypt`, `decrypt` và hai lệnh envelope ghi nguyên tử và từ chối đích đã tồn tại bằng `COLLISION`; đừng xóa đích cũ nếu chưa chắc nó không cần thiết.
- Với `archive-download` / `archive-extract`: `SafeTarExtractor` từ chối bằng `INVALID_INPUT` (exit `2`) mọi thành viên `..`, đường dẫn tuyệt đối, symlink, hardlink, FIFO/device node, thành viên trùng tên hoặc kiểu lạ; file không phải tar hoàn chỉnh là `INTEGRITY_ERROR`, còn đích đã tồn tại là `COLLISION` (chỉ `archive-download --overwrite` mới ghi đè). Giới hạn mặc định: tối đa `100.000` thành viên, `16 GiB` mỗi file, `64 GiB` tổng dung lượng giải nén, vượt trần là `LIMIT_EXCEEDED`.
- `INTEGRITY_ERROR` khi upload nghĩa là metadata từ xa không khớp nguồn và file từ xa **có thể đã tồn tại**; khi download nghĩa là kích thước hoặc hash không khớp. Luôn kiểm tra trạng thái từ xa trước khi chạy lại.
- `audit-verify` trả `INTEGRITY_ERROR` khi chuỗi hash của audit JSONL bị đứt (kèm vị trí `broken_at` và số bản ghi đã kiểm). `verify-sig` trả `INTEGRITY_ERROR` khi manifest thiếu `gft_signature`, có trường lạ trong envelope, khóa công khai không khớp người ký tin cậy, hoặc chữ ký Ed25519 sai.

## 8. Sự cố MCP (`gft-mcp`) và Agent Skill (`gft skill`)

- Dùng đúng binary `gft-mcp` trong virtualenv có Python `>=3.11` và extra `[mcp]`. Nếu thiếu, launcher in `MCP requires Python >=3.11 and pip install 'gofile-tool[mcp]'.` và thoát `2`.
- Mọi lỗi chính sách lúc khởi động đều in `Invalid MCP policy: …` (stderr) và thoát `2` **trước khi** server chạy: cờ ngoài khoảng, `--host/--port/--path` dùng với `stdio`, host không phân giải được, cổng bị chiếm, thiếu `GOFILE_TOKEN`, thiếu phạm vi, `--download-root` khi chưa có `--allow-network`.
- Kết quả công cụ chỉ chứa `code` và thông điệp khắc phục cố định; `BUSY` nghĩa là đã đủ `--max-concurrent`; `RESULT_TOO_LARGE` nghĩa là JSON vượt `--max-result-bytes`. Xem [hướng dẫn MCP](mcp.md).
- Để kiểm tra tính toàn vẹn của gói Agent Skill tích hợp sẵn, chạy `gft skill check --json`; nếu cập nhật lên phiên bản mới, chạy `gft skill install -o ~/.claude/skills --force --json`.

## 9. Khi Gofile thay đổi API (website script và token hỏng)

Gofile là API không chính thức: website script (`wt.obf.js`), salt và cửa sổ token thay đổi mà không báo trước. Tool lấy script lúc runtime và `gft doctor` vân tay hóa nó, nên thay đổi được nhìn thấy trước khi biến thành sự cố khó hiểu:

```bash
# Vân tay website script; doctor so với lần chạy trước:
gft doctor --json
# -> "website_script_sha256": "…"
# Khi script đổi, doctor cảnh báo một lần kèm cả hai hash (cũ -> mới).
```

Playbook phục hồi:

1. Nâng cấp gofile-tool rồi chạy lại `gft doctor`; cảnh báo đổi script biến mất khi tool đã xử lý script mới.
2. Nếu token vẫn lỗi `AUTH_REQUIRED` / `ACCESS_DENIED`, đổi `--auth-mode` (mục 3): `quickjs` sửa nhanh nhất, `browser` cần Playwright, `api` bỏ qua website token hoàn toàn ( quyền tài khoản vẫn áp dụng).
3. Website token xoay theo bucket 4 giờ — đọc [Xoay website token](gofile-token-rotation.md) trước khi kết luận tool hỏng.
4. Nếu vẫn lỗi, mở issue kèm output `gft doctor --json` (chỉ script SHA và trạng thái provider — tuyệt đối không kèm token).

## 10. Những việc không nên làm

- Không truyền token, mật khẩu hay khóa riêng qua `argv`, biến lịch sử shell, hoặc URL.
- Không dùng `--retry-guest` trừ khi chấp nhận việc tạo thêm tài khoản guest.
- Không chạy lại mutation sau `DEADLINE` hoặc `CANCELLED` mà chưa kiểm tra trạng thái từ xa.
- Không tắt kiểm tra hash (`--no-verify`) hoặc sandbox (`--browser-no-sandbox`) chỉ để “cho chạy được”.
- Không dán `stderr` thô của worker vào báo cáo: supervisor chỉ giữ lại cảnh báo “Worker stderr omitted to prevent sensitive data exposure”.
