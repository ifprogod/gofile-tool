# Hợp đồng tự động hóa v1 (`0.2.8`)

Luôn yêu cầu `--json` trong script và agent, và kiểm tra **cả** exit code của tiến trình lẫn `ok`. `--stream-json` in thêm event JSON Lines (mỗi event có `"schema_version": "1"`) trước envelope: `upload` phát `upload_start`, một `file_done` cho mỗi file, và `upload_done` (lệnh `download` từ chối cờ này với `INVALID_INPUT`, nên hãy đọc `data.files` trong envelope), còn mọi lệnh chạy lâu (`sync`, `pack-upload`, `pack-download`, `archive-upload`, `archive-download`, `stream-upload`, `stream-download`, `dedup`, `repo`, `backup-run`, `backup-drill`, `lifecycle`, `batch`, `pack-heal`, `verify`) phát `command_start` trước lời gọi mạng đầu tiên, một `item_done` cho mỗi mục xong mà kết quả báo về (`pushed`, `pulled`, `uploaded`, `downloaded`, `groups`, `parts`, `files`, `items`, `results`), và `command_done` kèm `ok` và `elapsed_ms` — lượt chạy lỗi vẫn phát `command_done` với `ok: false` trước envelope lỗi — envelope luôn là dòng stdout cuối cùng: parse event cho tới dòng cuối, rồi parse dòng đó như envelope thông thường. Có hai lệnh cố ý bỏ qua envelope trên `stdout`: `stream-download` ra `stdout` streaming byte payload file thô, và `git-lfs --lfs-mode transfer` nói giao thức JSON-Lines của Git LFS (envelope lỗi đi `stderr`).

```json
{"schema_version":"1","ok":false,"command":"download","data":{"files":[],"total":1,"failed":1},"error":{"code":"PARTIAL_FAILURE","message":"1 of 1 files failed","retryable":false,"http_status":null,"api_status":null},"warnings":[]}
```

## 1. Schema envelope & tính ổn định

JSON Schema chính thức được đóng gói tại `gofile_tool/schema.json` (`gft schema --json`):

```python
import json
from importlib.resources import files

schema = json.loads(files("gofile_tool").joinpath("schema.json").read_text(encoding="utf-8"))
```

| Trường | Kiểu | Hợp đồng |
|---|---|---|
| `schema_version` | `"1"` (const) | Không đổi trong `0.2.x` (`0.2.8`). |
| `ok` | boolean | `true` ngụ ý `error` là `null`; `false` ngụ ý `error` là object. |
| `command` | string hoặc `null` | Tên lệnh chuẩn như `gft commands` liệt kê (`download`, `upload`, `check`, …). `null` khi parser từ chối lệnh gọi trước khi biết lệnh. |
| `data` | any | Dữ liệu của lệnh; `null` nếu lỗi xảy ra trước khi tạo payload. |
| `error` | object hoặc `null` | `code`, `message`, `retryable` là bắt buộc; `http_status` là integer hoặc `null`; `api_status` là string trong allowlist hoặc `null`; `suggestion` là bước tiếp theo cố định hoặc `null`. Không có khóa khác. |
| `error.suggestion` | string hoặc `null` | Bước tiếp theo cố định: cờ, lệnh hoặc file cần dùng. Phần lớn mã lỗi dùng một gợi ý chung của mã; một số lỗi có gợi ý riêng theo lệnh (ví dụ `gft check --execute` mà không có ngân sách byte sẽ nêu `-b/--max-bytes` và `-U/--unlimited`). Trường này không bao giờ chứa chi tiết exception, đường dẫn của người gọi, credential hay URL lấy từ lỗi. |
| `warnings` | `list[str]` | Có thể không rỗng (ví dụ: thông báo stderr của worker bị giữ lại, bỏ qua export token khi `--dry-run`, cảnh báo chỉ xác minh theo kích thước, cảnh báo endpoint thử nghiệm `restore`/`empty-recycle`, hoặc bỏ qua tên từ xa không an toàn). |

- `info` giữ payload `{status, data, metadata}` của Gofile dưới `data.data`; `download` đặt record mỗi file dưới `data.files`; `batch` đặt tóm tắt mỗi đích dưới `data.jobs`.
- `error.message` và `warnings` được bản địa hóa theo `--lang {en,vi}` / `GFT_LANG`, trong khi `error.code`, `http_status`, `api_status`, exit code và khóa `data` **không bao giờ** đổi theo ngôn ngữ. Luôn branch theo `error.code`.
- Cờ trình bày (`--theme`, `--width 40..1000`, `--rows 1..100000`, `--compact`, `--no-color`) chỉ ảnh hưởng render Rich TTY và không bao giờ cắt hay đổi JSON.
- Lỗi usage do parser phát hiện (option lạ, thiếu giá trị, thiếu lệnh) vẫn báo dưới dạng envelope v1: `ok: false`, `command: null`, `data: null`, `error.code: "INVALID_INPUT"`, thoát `2`. Ngoại lệ duy nhất là `gft` trần trên terminal tương tác: nó in phần tổng quan lệnh và thoát `0`; cùng lệnh đó khi stdout bị pipe/redirect vẫn là lỗi usage, nên automation luôn thấy thất bại.
- Supervisor thực thi deadline cứng của CLI (`--deadline`, mặc định `7200 s` cho lệnh truyền tải và `300 s` cho lệnh khác). Khi hết hạn, envelope mang `DEADLINE` (exit `4`) và có thể kèm cảnh báo rằng stderr của worker đã bị giữ lại; hãy kiểm tra trạng thái từ xa trước khi chạy lại thao tác làm thay đổi dữ liệu.

### 1.1. Hợp đồng giao thức riêng

| Surface | Tài liệu | Ghi chú |
|---|---|---|
| CLI `gft` | envelope v1 (`schema_version: "1"`) | Trang này. |
| `gft queue` / `gft q` | Envelope v1; payload của queue nằm dưới `data.result` cùng `data.action` và `data.queue_schema_version: 1` | Parser riêng có nhận `--json`; không nhận `--format`, cờ trình bày hay `--lang`. Không có `--json` trên terminal thì in bảng. |
| `gft check` / `gft ck` (`gft-check-downloads`) | envelope v1 với `command: "check"` | Parser riêng; `gft check --help` liệt kê cờ của nó. Entry point độc lập `gft-check-downloads` chạy cùng chương trình. |
| `gft-mcp` | MCP JSON-RPC `CallToolResult` | `structured_content` là `{"ok": true, "data": …}` hoặc `{"ok": false, "error": {"code", "message"}}`. `tools/list` công bố output schema riêng `GofileToolMCPResultV1`; annotations của tool chỉ đọc là gợi ý, không phải quyền truy cập, và `data` vẫn có cấu trúc riêng theo từng tool. Xem [hướng dẫn MCP](../guides/mcp.vi.md). |
| Nhật ký kiểm toán control-plane | JSON Lines, chuỗi hash, tùy chọn ký Ed25519 từng bản ghi | `gft audit-verify AUDIT_JSONL` trả `INTEGRITY_ERROR` nếu chuỗi bị đứt; kèm `--verify-pubkey HEX` sẽ báo lỗi nếu `sig` không khớp bản ghi (`--strict` còn từ chối bản ghi chưa ký). |

### 1.2. Event tiến trình `--stream-json`

Mỗi event là một object JSON trên một dòng stdout riêng, mang `"schema_version": "1"` cùng
`event`, và chỉ bổ sung: envelope cuối giữ nguyên hình dạng đã tài liệu hóa và luôn là dòng cuối.

| Event | Phát bởi | Trường |
|---|---|---|
| `command_start` | mọi lệnh chạy lâu, trước lời gọi mạng đầu tiên | `event`, `command` |
| `item_done` | cùng các lệnh đó, một event cho mỗi mục xong mà kết quả báo về | `event`, `command`, `kind` (khóa kết quả sinh ra dòng đó: `pushed`, `pulled`, `uploaded`, `downloaded`, `groups`, `parts`, `files`, `items`, `results`), cộng `path`, `file`, `name`, `ok`, `skipped`, `size`, `bytes`, `state` nếu dòng đó có các khóa ấy |
| `command_done` | cùng các lệnh đó, kể cả khi chạy lỗi | `event`, `command`, `ok`, `elapsed_ms` |
| `upload_start` | `upload` — một file, một cây đệ quy, hoặc một lượt replay idempotency — trước byte đầu tiên | `event`, `total_files`, `total_bytes` |
| `file_done` | `upload`: một event mỗi file xong, kể cả file bị bỏ qua bởi journal hoặc replay idempotency | `event`, `file`, `ok`, `skipped`, `file_id`, `size`, `sha256` |
| `upload_done` | `upload`: sau file cuối cùng | `event`, `uploaded`, `skipped`, `failed` |

```text
{"schema_version": "1", "event": "command_start", "command": "sync"}
{"schema_version": "1", "event": "item_done", "command": "sync", "kind": "pushed", "path": "docs/guide.md", "ok": true, "size": 4212}
{"schema_version": "1", "event": "command_done", "command": "sync", "ok": true, "elapsed_ms": 1834}
{"schema_version": "1", "ok": true, "command": "sync", "data": {...}, "error": null, "warnings": []}
```

- Chỉ các trường định danh và tiến trình được sao từ dòng kết quả, nên event không bao giờ bịa
  ra giá trị mà envelope không có. Một dòng không mang khóa nào trong số đó vẫn sinh `item_done`
  với `event`, `command` và `kind`.
- Event được ghi và flush theo từng dòng; envelope vẫn chỉ in một lần ở cuối, nên consumer có thể
  pipe stdout vào `jq -c` và lấy dòng cuối làm phần tóm tắt.
- Cờ này là option chứ không phải công tắc toàn cục: mọi lệnh có streaming đều quảng bá nó trong
  `gft help COMMAND`, còn lệnh khác từ chối nó với `INVALID_INPUT` (`Option(s) not used by 'gft
  version': --stream-json`) thay vì lặng lẽ bỏ qua. `download` là lệnh truyền tải đáng chú ý không
  streaming: tiến trình theo từng file chỉ hiện trên thanh tiến trình Rich, nên automation đọc
  `data.files` trong envelope thay vì chờ `file_done`.
- Hai lệnh không bao giờ đặt envelope lên stdout khi streaming: `stream-download` ghi byte payload
  thô ở đó, và `git-lfs --lfs-mode transfer` nói giao thức JSON-Lines của Git LFS, trong đó
  envelope lỗi đi `stderr`.

## 2. Exit code tất định

| Exit | Mã lỗi | Ý nghĩa |
|---:|---|---|
| `0` | *(không)* | Thao tác thành công (`ok: true`) |
| `2` | `INVALID_INPUT`, `UNSAFE_PATH`, `COLLISION` | Tham số sai, vi phạm symlink/traversal/quyền, hoặc đích đã tồn tại xung đột |
| `3` | `AUTH_REQUIRED`, `ACCESS_DENIED`, `NOT_FOUND`, `PREMIUM_REQUIRED`, `PASSWORD_REQUIRED`, `CONTENT_EXPIRED`, `CONTENT_FROZEN` | Credential thiếu/từ chối, nội dung thiếu, cổng tier, password thư mục bắt buộc, nội dung hết hạn hoặc bị đóng băng |
| `4` | `NETWORK_ERROR`, `RATE_LIMIT`, `DEADLINE`, `BUSY` | Lỗi kết nối, cạn kiệt HTTP 429, hết deadline, hoặc khóa đang hoạt động / giới hạn admission |
| `5` | `PARTIAL_FAILURE`, `INTEGRITY_ERROR` | Lỗi theo file/job, lệch SHA-256/MD5/GCM/Merkle, hoặc chuỗi audit đứt |
| `6` | `SCHEMA_ERROR`, `API_ERROR`, `FILESYSTEM_ERROR`, `WORKER_ERROR`, `INTERNAL_ERROR`, `WEBSITE_TOKEN_UNAVAILABLE`, `LIMIT_EXCEEDED`, `BUDGET_EXCEEDED`, `INSUFFICIENT_SPACE`, `RESULT_TOO_LARGE`, `APPROVAL_REQUIRED`, và mọi mã không nhận dạng được | Payload upstream sai cấu trúc, lỗi I/O cục bộ, worker crash, thiếu runtime ký, hoặc trần cứng |
| `130` | `CANCELLED` | Bị ngắt qua `SIGINT` / `SIGTERM` |

`GofileError.exit_code` thực thi đúng bảng này; mã không được liệt kê được ánh xạ sang `6`. Parser `gft queue` tuân theo cùng bảng: lỗi `OSError` được báo thành `FILESYSTEM_ERROR` với exit `6`.

`retryable: true` là metadata chẩn đoán cho thao tác đọc có thể lặp an toàn; nó **không bao giờ** cho phép tự ý phát lại lệnh upload, tạo thư mục hay xóa khi chưa kiểm tra trạng thái từ xa hoặc chạy `gft job-reconcile`.

## 3. Danh mục mã lỗi đầy đủ

Mọi mã `GofileError` mà runtime ném, exit code của nó và cờ `retryable` thường gặp. Cờ được đặt theo từng chỗ ném; bảng liệt kê giá trị mà các subsystem transport và job dùng.

| Mã | Exit | `retryable` | Ném khi |
|---|---:|---|---|
| `INVALID_INPUT` | 2 | false | Tham số, cờ, đường dẫn, đơn vị hoặc giá trị chính sách bị từ chối trước mọi lời gọi từ xa (gồm lỗi parser, chính sách khởi động MCP và phản hồi `error-field` / `error-contentsId` / `error-tags` của Gofile), hoặc thành viên tar không an toàn bị từ chối khi giải nén cục bộ. |
| `UNSAFE_PATH` | 2 | false | Gặp symlink, thành viên traversal, device node, sai chủ sở hữu/quyền, hoặc — với `--strict` — tên remote không an toàn. |
| `COLLISION` | 2 | false | File đích, export token, thư mục skill, job đã lên lịch hoặc principal control-plane đã tồn tại. |
| `AUTH_REQUIRED` | 3 | false | Không có token, cần owner token, kho mã hóa thiếu `--key-env`, scope MCP chưa được cấp, hoặc token control-plane không hợp lệ. |
| `ACCESS_DENIED` | 3 | false | Gofile từ chối: `error-owner`, `error-notOwner`, `error-limits`, `error-rootFolder`, `error-protectedFolder`, `error-token`, `error-wrongToken`, `error-accountId`, HTTP `401`/`403`, hoặc `error-notPremium` kèm `401`/`403`. |
| `POLICY_DENIED` | 3 | false | `gft.policy.toml` cục bộ từ chối lệnh (danh sách deny, danh sách chỉ-dry-run, cấm ghi đè, hoặc trần byte mỗi lượt); đặt `GFT_POLICY_BYPASS=1` để ghi đè có audit. |
| `NOT_FOUND` | 3 | false | Nội dung, thư mục, secret keyring hoặc backup không tồn tại (HTTP `404` hoặc `error-notFound`), hoặc đường dẫn cục bộ truyền cho lệnh không tồn tại (`FileNotFoundError`). |
| `PASSWORD_REQUIRED` | 3 | false | Thư mục cần password; cung cấp qua `--password-env`. |
| `PREMIUM_REQUIRED` | 3 | false | Cổng tier tài khoản không mơ hồ (`error-notPremium` không kèm `401`/`403`). |
| `CONTENT_EXPIRED` | 3 | false | Metadata nội dung báo mục đã hết hạn. |
| `CONTENT_FROZEN` | 3 | false | Server lưu trữ báo file bị đóng băng. |
| `NETWORK_ERROR` | 4 | true | Lỗi kết nối, DNS, proxy, TLS hoặc read timeout, hoặc HTTP `5xx`. |
| `RATE_LIMIT` | 4 | true | HTTP `429` hoặc `error-rateLimit` (cũng cả throttling S3 và webhook). |
| `DEADLINE` | 4 | true | Hết budget theo request, thời gian chờ retry, hoặc deadline CLI cứng. |
| `BUSY` | 4 | false | Tiến trình khác giữ khóa, hoặc call MCP vượt `--max-concurrent`. |
| `PARTIAL_FAILURE` | 5 | false | Một số file/job trong queue lỗi; kiểm `data`. |
| `INTEGRITY_ERROR` | 5 | false | Lệch size, MD5, SHA-256, tag GCM, digest Merkle hoặc hash-chain audit, hoặc stream bị cắt. |
| `SCHEMA_ERROR` | 6 | false | Payload upstream sai cấu trúc, thiếu field, manifest không đọc được, hoặc chạm trần listing (`1.000.000` trang, độ sâu `1024`). |
| `API_ERROR` | 6 | false | Response Gofile hoặc webhook không phân loại được. |
| `FILESYSTEM_ERROR` | 6 | false | Lỗi I/O cục bộ: guarded store, keyring, journal, hash cache, cài skill, khởi động web console, hoặc đường dẫn mà tiến trình không được phép đọc (`PermissionError`). |
| `WORKER_ERROR` | 6 | false | Supervisor không khởi động được worker, hoặc worker thoát không có kết quả hợp lệ. |
| `INTERNAL_ERROR` | 6 | false | Lỗi nội bộ bất ngờ, hoặc Agent Skill đóng gói không khớp. |
| `WEBSITE_TOKEN_UNAVAILABLE` | 6 | false | Không có provider `X-Website-Token` khả dụng (thiếu QuickJS hoặc Chromium, sandbox gặp lỗi hoặc hết thời gian chờ). |
| `LIMIT_EXCEEDED` | 6 | false | Vượt budget hardening, trần thành viên/byte archive, hoặc trần header/frame `GFTENC03`. |
| `BUDGET_EXCEEDED` | 6 | false | Vượt budget payload download tạm. |
| `INSUFFICIENT_SPACE` | 6 | false | Không đáp ứng biên an toàn dung lượng lưu trữ tạm. |
| `RESULT_TOO_LARGE` | 6 | false | Kết quả tool MCP vượt `--max-result-bytes`. |
| `APPROVAL_REQUIRED` | 6 | false | Tool MCP trong scope bị cổng phê duyệt được gọi không có token phê duyệt dùng một lần. |
| `CANCELLED` | 130 | false | `SIGINT` / `SIGTERM`, hoặc `cancel_event` do caller đặt. |

`INTEGRITY_ERROR` là ngoại lệ duy nhất trong cột `retryable`: download worker trả lỗi này với `retryable: true` khi đặt lại một phần tải xuống cục bộ không hợp lệ (HTTP `416`), khi kiểm tra kích thước/checksum thất bại hoặc khi phương án tải toàn bộ thay thế không hoàn tất (`transfers/download_worker/`), vì có thể truyền lại từ đầu.

`gft doctor --local` báo các mã kiểm tra khuyến nghị trong `data.checks[].code`, `PLATFORM_SUPPORT`, `OUTPUT_DIRECTORY`, `PROXY_CONFIGURATION`, `BROWSER_SANDBOX`, `TOKEN_PROVIDER` và `RCLONE`, với `status` `ok` hoặc `warning`. `PLATFORM_SUPPORT` là `ok` trên Linux và macOS và cảnh báo trên mọi nền tảng khác, nơi đường ghi POSIX (issue #94) chưa có. Đây là nhãn chẩn đoán, không phải mã `GofileError`, và không bao giờ đổi exit code.

### 3.1. Response của Gofile ánh xạ sang mã thế nào

`decode_response` chỉ chấp nhận response khi HTTP status là `2xx` **và** JSON `status` là `ok`. Mọi response khác được phân loại mà không echo body:

| Điều kiện | Mã | `retryable` |
|---|---|---:|
| `error-owner`, `error-notOwner`, `error-limits`, `error-rootFolder`, `error-protectedFolder` | `ACCESS_DENIED` | false |
| `error-field`, `error-contentsId`, `error-tags` | `INVALID_INPUT` | false |
| HTTP `429` hoặc `error-rateLimit` | `RATE_LIMIT` | true |
| HTTP `>= 500` | `NETWORK_ERROR` | true |
| `error-notPremium` kèm HTTP `401`/`403` | `ACCESS_DENIED` | false |
| `error-notPremium` còn lại | `PREMIUM_REQUIRED` | false |
| HTTP `401`/`403`, `error-token`, `error-wrongToken`, `error-accountId` | `ACCESS_DENIED` | false |
| HTTP `404` hoặc `error-notFound` | `NOT_FOUND` | false |
| Body không phải JSON | `SCHEMA_ERROR` | false |
| Còn lại (gồm `2xx` với status không nhận dạng) | `API_ERROR` | false |

## 4. Allowlist status của provider

Để tránh phản chiếu chuỗi proxy/server không đáng tin hay chứa bí mật vào envelope lỗi, `decode_response` chỉ giữ `api_status` **cho allowlist đã xác minh này**:

`ok`, `error-rateLimit`, `error-notPremium`, `error-token`, `error-wrongToken`, `error-accountId`, `error-notFound`, `error-notOwner`, `error-owner`, `error-limits`, `error-field`, `error-contentsId`, `error-tags`, `error-rootFolder`, `error-protectedFolder`.

Mọi status không nhận dạng được đặt `api_status` thành `null`. HTTP `401`/`403` với `error-notPremium` ánh xạ sang `ACCESS_DENIED` vì Gofile có thể trả nó cho ID không tồn tại hoặc không được ủy quyền; `PREMIUM_REQUIRED` dành cho cổng tier không mơ hồ.

## 5. Biến môi trường

Runtime chỉ đọc các biến này. Tên truyền vào `--key-env`, `--password-env`, `--identity-key-env`, `--sign-key-env`, `--gateway-auth-env` và `--webhook-secret-env` do operator chọn; ví dụ trong tài liệu dùng `GFT_KEY` và `GFT_SIGN_KEY` chỉ theo quy ước.

| Biến | Được đọc bởi | Hiệu lực |
|---|---|---|
| `GOFILE_TOKEN` | CLI, SDK (`resolve_token`), queue, `gft-mcp` | Token tài khoản dùng khi không có `--token-file`, `--token-pool`, `--token-keyring`, `--token-stdin` hay `token` SDK tường minh. |
| `GOFILE_PROXY` | SDK transport | URL forward-proxy độc quyền khi thiếu `--proxy` / `proxy=`; phải nêu scheme (`http`, `https`, `socks5`, `socks5h`), host và port. |
| `GOFILE_PROXY_PREFIX` | SDK/CLI transport | Tiền tố HTTPS reverse-proxy tường minh. Proxy đáng tin nhận toàn bộ URL Gofile và header authorization. |
| `REQUESTS_CA_BUNDLE`, `CURL_CA_BUNDLE` | Requests transport | File CA-bundle tùy chọn đọc được; xác thực TLS vẫn bật. Provider token trình duyệt không hỗ trợ bundle tùy chỉnh. |
| `GFT_LANG` | CLI, SDK (`i18n`) | Ngôn ngữ thông điệp (`en` hoặc `vi`) khi thiếu `--lang`. Mã, exit code và khóa dữ liệu không bao giờ được bản địa hóa. |
| `NO_COLOR` | CLI output | Tắt màu ANSI trong output Rich; JSON không bị ảnh hưởng. |
| `GOFILE_PASSWORD` | `gft-mcp` | Password thư mục plaintext dùng bởi mọi tool MCP remote; được băm theo giao thức Gofile trước khi dùng. |
| `GFT_WEB_TOKEN` | `gft webui` | Access token của web console cục bộ (`>= 32` ký tự và `>= 12` ký tự khác nhau). Token ngẫu nhiên theo tiến trình được sinh khi chưa đặt. |
| `GFT_TEST_GIT_LFS` | Chỉ suite test | Đường dẫn binary `git-lfs` cho test tích hợp agent thật tùy chọn. |
| `XDG_CONFIG_HOME` | CLI (`gft profile`) | Thư mục gốc tuyệt đối cho file cấu hình profile; unset hoặc tương đối thì fallback về `~/.config`. |
| `XDG_CACHE_HOME` | CLI (`gft check` temp-download, blob `download --use-cache`) | Thư mục gốc tuyệt đối cho mặc định `--lock-dir` và gốc cache blob; unset hoặc tương đối thì fallback về `~/.cache`. |
| `GFT_CACHE_MAX_BYTES` | CLI (`download --use-cache`, `cache`) | Số byte nguyên dương ghi đè quota LRU blob cache mặc định 5 GiB. |

Thứ tự phân giải token trong SDK là `token` tường minh, rồi `token_pool.current()`, rồi `GOFILE_TOKEN`, rồi mục OS keyring tên `keyring_account`. CLI không xích các nguồn này: nó chỉ nhận một trong `--token-file`, `--token-pool` và `--token-keyring` (nhiều hơn một là `INVALID_INPUT`), từ chối `--token-stdin` cùng `--token-file`, `--token-pool`, `--token-keyring` hoặc `GOFILE_TOKEN`, và chỉ fallback về `GOFILE_TOKEN` khi không có nguồn tường minh nào.

## 6. Python SDK, Journal bền vững, Queue & ranh giới MCP

```python
from gofile_tool import Gofile, GofileError, TokenPool

pool = TokenPool(["tok_primary", "tok_secondary"])
with Gofile(token_pool=pool, auth_mode="auto", timeout=20, deadline=300) as client:
    try:
        quota = client.quota()
        results = client.download("CODE", "downloads", workers=16, segments=8)
        assert all(item["ok"] for item in results)
    except GofileError as error:
        print(error.code, error.retryable, error.as_dict()["message"])
```

- **Exception SDK**: `GofileError(code, message, *, retryable=False, http_status=None, api_status=None)` expose `code`, `retryable`, `http_status`, `api_status`, `exit_code` và `as_dict()`. `str(error)` luôn tiếng Anh; `as_dict()["message"]` tôn trọng `i18n.set_language(...)`.
- **Làm sạch state bền vững**: `error_summary(exc, limit=200)` chỉ lưu kiểu exception, mã `GofileError` và văn bản với mọi URL bị rút về scheme và host, nên capability link và query string presigned không bao giờ chạm journal, record queue hay entry scheduler.
- **Journal upload (`json` & `sqlite`)**: `upload --recursive` hỗ trợ tới `10.000.000` file qua `state.part.json` (`<=512 MiB`) hoặc `state.sqlite3` (SQLite WAL O(1)). Mutation `inflight` bị gián đoạn được đối soát qua `gft job-reconcile --job-dir DIR --apply`.
- **Payload queue**: `gft queue` phát envelope v1 trên mọi action; payload của action là `data.result` (`list` trả mảng job, `add`/`status`/`cancel`/`run`/`drain`/`worker` trả object trạng thái) kèm `data.action` và `data.queue_schema_version: 1`.
- **Kết quả MCP**: kết quả tool `gft-mcp` mang `structured_content` `{"ok": true, "data": …}` hoặc `{"ok": false, "error": {"code", "message}}` kèm `is_error`; thông điệp là văn bản khắc phục cố định, không bao giờ là chi tiết exception.
- **Frontend & trình bày**: `commands`, `examples`, `profile`, `skill`, `queue` và `plugin` phát envelope CLI v1 (`--theme`, `--width 40..1000`, `--rows 1..100000` và `--compact` chỉ ảnh hưởng render Rich TTY, không bao giờ đổi output JSON).

## 7. `gofile-tool` so với `curl` thuần

Một lệnh `curl` đủ cho upload thủ công nhanh, còn `gft` bổ sung hợp đồng ổn định cho script và CI:

```bash
# curl thuần
curl -sS -F "file=@./photo.jpg" -F "folderId=FOLDER_ID" https://upload.gofile.io/uploadfile

# gofile-tool
gft upload ./photo.jpg --folder-id FOLDER_ID --json
```

Những gì `gft` bổ sung so với `curl` thuần:

- **Sinh token không cần trình duyệt**: `--auth-mode quickjs` (hoặc `api`) tự xử lý website token mà không cần lấy token thủ công hay chạy Chromium.
- **Retry kèm mã thoát cố định**: lỗi tạm thời được phân loại retryable/non-retryable và ánh xạ sang mã thoát tài liệu hóa (`2`, `3`, `4`, `5`, `6`, `130`).
- **Journal và resume**: upload đệ quy ghi journal nguyên tử (`state.part.json` hoặc `state.sqlite3`) để các lượt chạy bị gián đoạn đối soát và tiếp tục an toàn.
- **Envelope JSON ổn định**: mọi lệnh trả về phản hồi `schema_version: "1"` nhất quán (`ok`, `command`, `data` hoặc `error`) kèm kiểm tra MD5/SHA-256.
