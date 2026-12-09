# Cài đặt, extras, nâng cấp và gỡ bỏ (`0.3.5`)

Đối chiếu mã nguồn phiên bản **`0.3.5`** (ngày `2026-12-09`). Distribution trên PyPI: `gofile-tool`, namespace Python: `gofile_tool`, CLI: `gft` / `gofile-tool` / `gf`, MCP server: `gft-mcp`, Agent Skill tích hợp sẵn: `gft skill` (`sk`).

## 1. Chọn môi trường và nhóm extras (`0.3.5`)

Core CLI/SDK hỗ trợ **Python 3.9+**; extra `[mcp]` yêu cầu **Python 3.10+**. Luôn khuyến nghị dùng virtualenv riêng (không `sudo pip`):

| Extra | Thư viện đi kèm | Công dụng |
|---|---|---|
| *(cơ sở)* | `requests`, `PySocks`, `requests-toolbelt`, `rich` | Lập kế hoạch offline, `verify`, `schema`, `profile`, `skill`, và `--auth-mode api` |
| `[quickjs]` | `quickjs>=1.19,<2` | **Khuyến nghị số 1**: Sandbox nhúng ~80 ms (`64 MiB` RAM) sinh `websiteToken` cho `--auth-mode quickjs` và `--auth-mode auto`, **không cần cài trình duyệt 300 MB** |
| `[crypto]` | `cryptography>=44` | Mã hóa/giải mã luồng `GFTENC01` (AES-256-GCM + PBKDF2-SHA256 200.000 vòng; `GFTENC02` hỗ trợ Argon2id) cho `encrypt`, `decrypt`, `archive-upload --key-env`, `archive-download --key-env` |
| `[mcp]` | `mcp>=2.3,<2.4` (Python `>=3.10`) | MCP stdio server `gft-mcp` với 8 công cụ phân quyền chặt chẽ |
| `[browser]` | `playwright>=1.45,<2` | Trình duyệt Chromium headless cho `--auth-mode browser` (cần chạy thêm `playwright install chromium`) |
| `[dev]` | `pytest`, `mypy`, `ruff`, `bandit`, `hypothesis`, `build` | Phát triển, kiểm thử coverage 100% và quality gates |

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

## 3. Cài đặt từ source checkout

Chạy từ thư mục chứa `pyproject.toml`:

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

Production/release có `constraints/release-py313-linux.txt` riêng theo quy trình phát hành tại [releasing](../development/releasing.md).

## 5. Kiểm tra nhanh sau khi cài đặt

```bash
gft --version
gft doctor --local --json
gft doctor --auth-mode quickjs --json
gft schema --json
gft commands --group transfer
gft queue list --queue-dir ./queue-test
gft skill check --json
```

Để cài đặt Agent Skill chính thức vào thư mục kỹ năng của AI coding agent (Claude Code, Codex, Cursor, Arena...):

```bash
gft skill install -o ~/.claude/skills --json
```

## 6. Nâng cấp và gỡ bỏ an toàn

Trước khi nâng cấp:
1. Ghi nhận phiên bản hiện tại (`gft --version`) và sao lưu các file token riêng tư (`0600`) cùng thư mục `--job-dir` / `--queue-dir`.
2. Nếu còn job upload có trạng thái `inflight`, chạy `gft job-reconcile --job-dir DIR --apply --token-file FILE` bằng đúng tài khoản đã bind trước khi `--resume`.
3. Gỡ cài đặt bằng `python -m pip uninstall gofile-tool` không tự xóa dữ liệu đã tải, file token, profiles hay hàng đợi — hãy tự kiểm tra và dọn dẹp theo chính sách bảo mật của bạn. Xem thêm [migration](migration.md) và [troubleshooting](troubleshooting.vi.md).
