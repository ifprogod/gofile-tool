# Hướng dẫn: Gofile trong pipeline CI/CD và upload cho AI agent bằng `gft`

Hai tích hợp thực tế: (1) đưa artifact build lên Gofile từ pipeline CI với
exit code deterministic, và (2) cho phép AI agent upload qua server `gft-mcp`
với quyền bị giới hạn phạm vi.

## Phần 1 — Pipeline CI/CD với `gft`

### Bạn cần gì

- Python 3.11+ trên runner.
- Token tài khoản Gofile xuất ra một **secret** (không bao giờ commit).
- Id thư mục đích (ví dụ `vars.GOFILE_FOLDER` trong GitHub Actions).

### Bước 1: cài một phiên bản ghim

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version
gft-mcp --help
```

Extra QuickJS quan trọng trong CI: việc tạo token chạy nhúng (~80 ms), không
cần trình duyệt và không cần cài Chromium trên runner.

### Bước 2: ghi token ra file, không đổ ra biến môi trường

```yaml
- name: Write Gofile token
  run: printf '%s' "${{ secrets.GOFILE_TOKEN }}" > "$RUNNER_TEMP/gofile.token"
```

`gft` ưu tiên `--token-file` hơn biến môi trường xung quanh, nên secret chỉ
đụng đĩa một lần với quyền của runner và không bao giờ xuất hiện trong output
của `ps`.

### Bước 3: preflight trước khi tốn bandwidth upload

```bash
gft doctor --local --json
```

`doctor --local` kiểm tra cấu hình và file token ngoại tuyến — một cổng rẻ
biến "lỗi bí ẩn lúc upload" thành một check có tên.

### Bước 4: upload artifact như một job

```yaml
- name: Upload release artifacts
  run: >-
    gft upload ./dist
    --folder-id "${{ vars.GOFILE_FOLDER }}"
    --job-dir "$RUNNER_TEMP/upload.job"
    --token-file "$RUNNER_TEMP/gofile.token"
    --auth-mode quickjs
    --json
```

Tương đương one-liner trong script cục bộ (cùng grammar, đã đối chiếu với CLI
reference):

```bash
gft archive-upload ./dist --folder-id FOLDER_ID --archive-compression none --token-file ./acc1.token --auth-mode quickjs --json
```

Journal `--job-dir` khiến bước này có thể tiếp tục: runner bị ngắt thì chạy
lại job sẽ đối soát thay vì upload lại từ đầu.

### Bước 5: phân nhánh theo exit code và `error.code`

```bash
gft download CONTENT_ID -o ./artifacts -w 16 --segments 8 --auth-mode quickjs --json
gft info CONTENT_ID --json
```

[Automation contract](../reference/automation-contract.vi.md) có tài liệu exit
code `0–6` cộng `130` (ngắt): `0` là thành công, lớp có thể retry và lỗi cấu
hình là hai thứ khác nhau, nên bước `retry:` của bạn chính xác. Luôn đọc
`error.code`, không bao giờ đọc `error.message` đã địa phương hóa.

### Job GitHub Actions tối giản

```yaml
name: release-artifacts
on:
  push:
    tags: ['v*']
jobs:
  upload:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: actions/setup-python@v5
        with:
          python-version: '3.12'
      - name: Install gofile-tool
        run: python -m pip install --upgrade 'gofile-tool[quickjs,crypto]'
      - name: Write Gofile token
        run: printf '%s' "${{ secrets.GOFILE_TOKEN }}" > "$RUNNER_TEMP/gofile.token"
      - name: Preflight
        run: gft doctor --local --json
      - name: Upload release artifacts
        run: >-
          gft upload ./dist
          --folder-id "${{ vars.GOFILE_FOLDER }}"
          --job-dir "$RUNNER_TEMP/upload.job"
          --token-file "$RUNNER_TEMP/gofile.token"
          --auth-mode quickjs
          --json
      - name: Check job summary
        run: gft job-status --job-dir "$RUNNER_TEMP/upload.job" --summary --json
```

### Action GitHub có sẵn trong repo

Repo cũng phát hành một composite action (`action.yml`, có trên GitHub Marketplace), nên workflow không phải lặp lại các bước cài đặt:

```yaml
      - id: upload
        uses: ifprogod/gofile-tool@v1
        with:
          command: upload ./dist --folder-id ${{ vars.GOFILE_FOLDER }}
          token: ${{ secrets.GOFILE_TOKEN }}
          extras: crypto,zstd
      - run: echo '${{ steps.upload.outputs.result }}'
```

| Input | Mặc định | Ý nghĩa |
|---|---:|---|
| `command` | — | Tham số sau `gft`, gói trong một chuỗi |
| `token` | rỗng | Xuất thành `GOFILE_TOKEN`; không bao giờ đặt trên `argv` |
| `version` | `0.2.7` | Phiên bản package mà action cài |
| `extras` | rỗng | Extra phân tách bằng dấu phẩy, ví dụ `crypto,zstd` hoặc `quickjs` |
| `json` | `true` | Thêm `--json` và điền output `result` |
| `working-directory` | `.` | Thư mục chạy lệnh |

| Output | Ý nghĩa |
|---|---|
| `result` | Stdout: envelope `schema_version` `"1"` khi `json` bật |
| `ok` | `true` khi `gft` thoát với mã `0` |
| `exit-code` | Mã thoát dạng số |

Tag `@v1` đi theo hợp đồng của action, còn `version:` chọn bản `gft` được cài, nên workflow giữ nguyên interface mà vẫn nâng tool có chủ ý. Upload ẩn danh vẫn cần `--export-token FILE` do chính lệnh của bạn truyền; action không tự thêm cờ nào.

## Phần 2 — Upload cho AI agent với `gft-mcp`

`gft-mcp` là entrypoint riêng (không có lệnh `gft mcp`), nói chuẩn MCP qua
`stdio`, `streamable-http` hoặc `sse` legacy. Xem [hướng dẫn MCP](../guides/mcp.vi.md) để
biết danh sách công cụ đầy đủ.

### Bước 1: cài extra MCP

```bash
python -m pip install --upgrade 'gofile-tool[mcp]'
gft-mcp --help
```

### Bước 2: đăng ký server với MCP host

Cấu hình kiểu Claude Desktop / Claude Code (đường dẫn do bạn đặt):

```json
{
  "mcpServers": {
    "gofile": {
      "command": "/ABS/venv/bin/gft-mcp",
      "args": [
        "--read-root", "/ABS/gofile-mcp/read",
        "--download-root", "/ABS/gofile-mcp/downloads",
        "--allow-network",
        "--allow-account"
      ]
    }
  }
}
```

Đặc điểm của cấu hình này:

- **Công cụ local trước.** `gofile_plan_upload` và `gofile_job_status` luôn
  bật và không đụng mạng — agent có thể lập kế hoạch trước khi hành động.
- **Phạm vi tường minh.** Công cụ remote chỉ đăng ký khi có cờ `--allow-*`
  tương ứng *và* `GOFILE_TOKEN` trong môi trường của server. Bắt đầu hẹp;
  mở rộng có chủ đích.
- **Filesystem có gốc.** `--read-root` / `--download-root` giới hạn những gì
  agent thấy và ghi — không truy cập home directory mặc định.

### Bước 3: luồng của agent

1. Agent gọi `gofile_plan_upload` (chỉ metadata) để hiển thị danh sách file
   và tổng kích thước cho bạn.
2. Bạn duyệt; nó chạy upload qua đúng cơ chế job có journal như CLI.
3. Nó báo tiến độ qua `gofile_job_status` và bao cuối cùng — cùng hợp đồng
   `ok` / `error.code` như `gft --json`.

Vì đầu ra là JSON đầu đến cuối, agent không bao giờ phải diễn giải bảng định
dạng cho người, và lỗi là một `error.code` nó có thể suy luận.

### Lưu ý an toàn

- Giữ scope `gofile:delete` / `gofile:admin` ra khỏi cấu hình agent trừ khi
  bạn có nhu cầu cụ thể — server không đăng ký tool nào cho chúng theo mặc
  định.
- Chỉ dùng `--transport streamable-http --host 127.0.0.1` trên máy tin cậy;
  transport mặc định `stdio` giữ server trong ranh giới process của host.
- Journal job là file local: coi nội dung `--job-dir` là nhạy cảm.

## Đọc thêm

- [Hướng dẫn MCP — 12 tool theo phạm vi, resource, prompt](../guides/mcp.vi.md)
- [Hướng dẫn upload CLI — auth, resume, mẫu CI](../guides/cli-upload.vi.md)
- [Automation contract — bao JSON, exit code](../reference/automation-contract.vi.md)
- [Chính sách & guardrails — deny-by-default](../guides/policy-and-guardrails.vi.md)
- [Vận hành & hàng đợi — job bền vững](../guides/operations-and-queue.vi.md)
