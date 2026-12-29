# Cài đặt, extras, nâng cấp và gỡ bỏ (`0.2.7`)

Đối chiếu mã nguồn phiên bản **`0.2.7`**. Distribution trên PyPI: `gofile-tool`; namespace Python: `gofile_tool`; CLI: `gft` / `gofile-tool` / `gf`; MCP server: `gft-mcp`; chương trình kiểm tra tải xuống: `gft-check-downloads`; Agent Skill tích hợp sẵn: `gft skill` (`sk`).

## 1. Yêu cầu nền tảng và nhóm extras

Nhánh nâng cấp hiện tại nhắm **Python 3.11+** cho toàn dự án, gồm mọi extra. Mốc `0.2.4` vẫn giữ chính sách hỗ trợ trước đó; việc nâng mức tối thiểu trong `0.2.5` là breaking change, hãy xem [hướng dẫn migration](migration.md) trước khi nâng cấp. Luôn dùng virtualenv riêng (không `sudo pip`).

Phụ thuộc cơ sở luôn được cài: `requests>=2.31,<3`, `PySocks>=1.7.1,<2`, `requests-toolbelt>=1.0,<2`, `rich>=13.7,<16`, `defusedxml>=0.7,<1`.

| Extra | Thư viện đi kèm | Công dụng |
|---|---|---|
| *(cơ sở)* | xem trên | Lập kế hoạch offline, `verify`, `schema`, `profile`, `skill`, `commands`, `examples`, `completion`, `doctor --local`, `queue` và `--auth-mode api` |
| `[quickjs]` | `quickjs>=1.19,<2` | **Khuyến nghị số 1**: sandbox nhúng (thực thi script ~80 ms, `64 MiB` RAM; lần gọi đầu ~210 ms gồm tải script) sinh `websiteToken` cho `--auth-mode quickjs` và `--auth-mode auto`, **không cần cài trình duyệt 300 MB** |
| `[crypto]` | `cryptography>=51.0.1` | Mã hóa/giải mã luồng `GFTENC01` (AES-256-GCM + PBKDF2-HMAC-SHA256 `200.000` vòng), `GFTENC02` (Argon2id, X25519, mã hóa tên file), `GFTENC03` (envelope nhiều người nhận), ký và kiểm chứng Ed25519; cần cho `encrypt`, `decrypt`, `keygen`, `sign`, `verify-sig`, `envelope-encrypt`, `envelope-decrypt`, `archive-upload --key-env`, `archive-download --key-env`, `repo --key-env`, `pack-* --sign-key-env` |
| `[mcp]` | `mcp>=2.4,<2.5` (Python `>=3.11`) | MCP server `gft-mcp`: 12 công cụ phân quyền theo phạm vi, 4 resource (xem trước nội dung là resource template) và 3 prompt; xem [hướng dẫn MCP](mcp.md) |
| `[browser]` | `playwright>=1.66.0,<2` | Chromium headless cho `--auth-mode browser` (cần chạy thêm `python -m playwright install chromium`) |
| `[http2]` | `httpx[http2]>=0.27,<1` | `AsyncGofile` dùng `httpx.AsyncClient(http2=True)`; thiếu `httpx` thì tự rơi về transport đồng bộ `Gofile` |
| `[zstd]` | `zstandard>=0.22,<1` | `--archive-compression zstd` và backup spec `compression: "zst"`; thiếu thì lệnh trả `INVALID_INPUT` |
| `[keyring]` | `keyring>=25,<26` | `--token-keyring service:account` đọc credential từ keyring của hệ điều hành |
| `[all]` | mọi extra tính năng tương thích với Python đang chạy | Cài mọi thứ tương thích; mọi feature extra đều khả dụng trên Python 3.11+ |
| `[dev]` | `pytest>=8`, `pytest-cov>=7`, `coverage>=7.10`, `hypothesis>=6`, `build>=1`, `ruff>=0.17.7`, `jsonschema>=4`, `mypy>=1.15`, `bandit>=1.8`, `types-defusedxml>=0.7` | Phát triển, kiểm thử coverage 100% và quality gates |
| `[release]` | `build>=1`, `twine>=6` | Đóng gói và kiểm tra artifact phát hành |

Bảy extra tính năng là `mcp`, `browser`, `quickjs`, `crypto`, `http2`, `zstd`, `keyring`; `[all]` yêu cầu cả bảy, còn không cần Python marker cho `mcp` hoặc `browser`. `gft doctor --local --json` báo cáo trạng thái cài đặt của `playwright`, `quickjs`, `cryptography` và `mcp`.

## 2. Cài đặt từ PyPI (khuyến nghị)

```bash
# Cài đặt nhẹ, đầy đủ tính năng cho CLI, AI Agent, Docker và CI/CD:
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version
gft doctor --local --json

# Nếu cần thêm trình duyệt Chromium cho --auth-mode browser:
python -m pip install --upgrade 'gofile-tool[browser,quickjs,crypto,mcp]'
python -m playwright install chromium
```

Trên Linux, nếu dùng Chromium và thiếu thư viện hệ thống:

```bash
python -m playwright install-deps chromium
```

Các biến thể thường dùng:

```bash
# Không cần website token (chỉ --auth-mode api), không extra nào:
python -m pip install --upgrade gofile-tool

# Đầy đủ mọi tính năng:
python -m pip install --upgrade 'gofile-tool[all]'

# Thêm zstd, keyring và HTTP/2 cho SDK bất đồng bộ:
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,zstd,keyring,http2]'
```

## 3. Cài đặt từ source checkout

Chạy từ thư mục chứa `pyproject.toml` (build cần `setuptools>=77` và `wheel`):

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[quickjs,crypto,dev,mcp,browser]'
gft --version
gft doctor --local --json
gft skill check --json
```

Trên Windows PowerShell, kích hoạt bằng `.venv\Scripts\Activate.ps1`; trên `cmd.exe` dùng `.venv\Scripts\activate.bat`.

## 4. Lock Python 3.13 Linux có kiểm tra hash

```bash
python -m pip install --require-hashes -r constraints/quality-py313-linux.txt
python -m pip install -e '.[dev,mcp,browser]' --no-deps --no-build-isolation
```

`constraints/quality-py313-linux.txt` là lock đầy đủ cho môi trường chất lượng (dev + mọi extra); `constraints/release-py313-linux.txt` là lock riêng cho production/release theo quy trình tại [releasing](../development/releasing.md). Dockerfile dùng chính lock này với `pip install -c constraints/quality-py313-linux.txt '.[browser]'`.

## 5. Điểm vào sau khi cài

| Lệnh | Mục đích |
|---|---|
| `gft`, `gofile-tool`, `gf` | Cùng một CLI (`gofile_tool.cli:entrypoint`) |
| `gft-mcp` | MCP server stdio / streamable HTTP (`gofile_tool.integrations.mcp.launcher:main`) |
| `gft-check-downloads` | Cùng chương trình với `gft check` (`gofile_tool.jobs.temp_downloads:main`) |
| `python -m gofile_tool.jobs.download_queue` | Cùng chương trình với `gft queue` |

## 6. Kiểm tra nhanh sau khi cài đặt

```bash
gft --version
gft doctor --local --json
gft doctor --auth-mode quickjs --json
gft schema --json
gft commands --group transfer
gft queue list --queue-dir ./queue-test
gft skill check --json
gft completion bash > ./gft-completion.bash
```

- `doctor --local` hoàn toàn offline; `doctor --auth-mode quickjs` cần mạng để tải script sinh website token.
- `gft queue list` trên thư mục chưa tồn tại trả danh sách rỗng, không tạo thư mục.
- `gft completion SHELL` in script hoàn thành mà không liên hệ Gofile.

Để cài đặt Agent Skill chính thức vào thư mục kỹ năng của AI coding agent (Claude Code, Codex, Cursor, Arena…):

```bash
gft skill install -o ~/.claude/skills --json
```

`gft skill install` mặc định ghi vào `./.agents/skills`; dùng `--force` để ghi đè bản đã có. Xem [cli-workflows](cli-workflows.md) để biết cấu hình profile và các quy trình vận hành.

## 7. Docker

Image chính thức chạy bằng user không đặc quyền `10001:10001`, `WORKDIR /downloads`, `ENTRYPOINT ["gft"]`, `CMD ["--help"]` và `HEALTHCHECK` chạy `gft --version` mỗi 60 giây. Mỗi tag phiên bản cũng publish image lên GitHub Container Registry (nếu muốn, tự build bằng `docker build -t gft-local .`):

```bash
docker pull ghcr.io/ifprogod/gofile-tool:v0.2.7     # tag phiên bản giữ tiền tố `v`; :latest đi theo tag mới nhất
docker run --rm --network none ghcr.io/ifprogod/gofile-tool:v0.2.7 --version
docker run --rm -v "$PWD/downloads:/downloads" -v "$PWD/gft.token:/run/gft.token:ro" \
  ghcr.io/ifprogod/gofile-tool:v0.2.7 quota --token-file /run/gft.token --json
```

Xem [docker/README.md](https://github.com/ifprogod/gofile-tool/blob/main/docker/README.md) về hồ sơ seccomp cho Chromium và cách mount token.

## 8. Homebrew (macOS / Linux)

```bash
brew tap ifprogod/gofile-tool
brew install gofile-tool
brew test gofile-tool
brew upgrade gofile-tool
brew uninstall gofile-tool
brew untap ifprogod/gofile-tool
```

## 9. Nâng cấp và gỡ bỏ an toàn

Trước khi nâng cấp:

1. Ghi nhận phiên bản hiện tại (`gft --version`) và sao lưu các file token riêng tư (`0600`) cùng thư mục `--job-dir` / `--queue-dir`.
2. Nếu còn job upload có trạng thái `inflight`, chạy `gft job-reconcile --job-dir DIR --apply --token-file FILE` bằng đúng tài khoản đã bind trước khi `--resume`.
3. Job trong hàng đợi tải xuống gắn với dấu vân tay SHA-256 của token đã chạy; giữ nguyên tài khoản khi `--resume`.
4. Nâng cấp bằng `python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'` (giữ nguyên tập extra đang dùng), rồi chạy lại `gft doctor --local --json` và `gft skill check --json`.

Gỡ cài đặt bằng `python -m pip uninstall gofile-tool` không tự xóa dữ liệu đã tải, file token, profiles (`~/.config/gofile-tool/profiles.json`), hàng đợi hay khóa runtime trong `{tempdir}/gft-locks-{uid}`, hãy tự kiểm tra và dọn dẹp theo chính sách bảo mật của bạn. Xem thêm [migration](migration.md), [troubleshooting](troubleshooting.md) và [automation contract](../reference/automation-contract.md).
