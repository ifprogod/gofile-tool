# Quy trình phát triển (`0.2.6`)

Làm việc trong virtual environment cách ly từ thư mục gốc checkout `gofile-tool`. Mọi lệnh dưới đây đều offline trừ khi nói khác.

## 1. Cài đặt môi trường

```bash
python -m venv .venv
. .venv/bin/activate
python -m pip install -e '.[quickjs,crypto,dev,mcp,browser,release]'
```

Bộ test chạy mọi tính năng tùy chọn, vì vậy môi trường đóng góp nên cài `[dev,all]` (hoặc tối thiểu các extra `quickjs`, `crypto`, `mcp`, `browser`, `http2`, `zstd`, `keyring`). Các kiểm tra import extra tùy chọn trong `tests/contract/tooling/` sẽ thất bại nếu tính năng sử dụng thư viện chưa được khai báo.

Để lock quality Python 3.13 Linux ghim bằng hash:

```bash
python -m pip install --require-hashes -r constraints/quality-py313-linux.txt
python -m pip install -e '.[dev,mcp,browser]' --no-deps --no-build-isolation
```

> [!IMPORTANT]
> File `constraints/*.in` chỉ là **đầu vào pip-compile**. Chúng chứa extras yêu cầu
> (ví dụ `httpx[http2]`) mà pip hiện đại từ chối khi dùng làm constraints
> (`ERROR: Constraints cannot have extras`). Luôn cài từ file `constraints/*.txt`
> đã biên dịch như trên; sinh lại `.txt` bằng `pip-compile --strip-extras`.

## 2. Task runner hợp nhất (`tools/dev.py`)

```bash
python tools/dev.py check
python tools/dev.py check --dry-run
```

`tools/dev.py` chạy mỗi task bằng interpreter đang dùng (`sys.executable`), đặt `MYPYPATH` thành `<root>/src:<root>/typings`, và không bao giờ cài dependency, chạy test live, dọn dẹp hay phát hành. `--dry-run` in lệnh mà không chạy.

| Task | Lệnh thực thi | Ghi |
|---|---|---|
| `lint` | `python -m ruff check src tests tools examples typings` | Ruff cache |
| `format-check` | `python -m ruff format --check src tests tools examples typings` | Ruff cache |
| `format` | `python -m ruff format src tests tools examples typings` | File nguồn |
| `types` | `python -m mypy --strict src/gofile_tool`; `python -m mypy --strict --explicit-package-bases tools examples`; `python -m mypy --strict tests/fixtures/service.py` | Mypy cache |
| `security` | `python -m bandit -r src/gofile_tool -q` | Không |
| `complexity` | `python tools/quality/complexity_gate.py` (ratchet độ phức tạp vòng so với baseline đã ghi) | Không |
| `docs` | `tools/quality/build_pypi_description.py --check`; `tools/quality/generate_cli_reference.py --check`; `tools/quality/scan_vi_cli_reference.py`; `tools/quality/scan_doc_pairs.py`; `tools/quality/check_docs.py`; `tools/quality/check_i18n_coverage.py`; `tools/quality/check_site_stats.py`; `tools/quality/audit_project_structure.py` | Không |
| `docs-generate` | `tools/quality/build_pypi_description.py`; `tools/quality/generate_cli_reference.py` | `docs/PYPI_DESCRIPTION.md`, `docs/reference/cli-options.md`, `docs/reference/cli-options.vi.md` |
| `test` | `python -m pytest -q --cov=gofile_tool --cov-branch --cov-fail-under=100 --cov-report=term` | Cache coverage/pytest |
| `test-fast` | `python -m pytest -q` | Pytest cache |
| `check` | `lint`, `format-check`, `types`, `security`, `complexity`, `docs`, `test` theo thứ tự | Tất cả ở trên |
| `build` | `python -m build --no-isolation` | `dist/` |

`check` dừng ở task fail đầu tiên. `build` cố ý tách khỏi `check` và không upload gì.

## 3. Quy tắc tài liệu

- `docs/PYPI_DESCRIPTION.md` và `docs/reference/cli-options.md` là file sinh tự động; không bao giờ sửa tay. Hãy sửa `docs/PYPI_OVERVIEW.md` hoặc bảng parser/help của CLI rồi chạy `python tools/dev.py docs-generate`.
- `tools/quality/check_docs.py` xác minh liên kết nội bộ tồn tại và nằm trong kho, fragment Markdown khớp heading, fence `python`/`json` parse được, fence `bash`/`sh`/`shell` qua `bash -n`, và mọi dòng `gft …` qua ngữ pháp CLI.
- `tools/quality/check_i18n_coverage.py` đo tỉ lệ message lỗi runtime có bản tiếng Việt theo từng
  loại (tĩnh và template) và fail khi một trong hai tỉ lệ tụt dưới mức sàn đã ghi (`1.0` hiện nay),
  nên message tiếng Anh mới không thể vào kho mà thiếu bản dịch.
- `tools/quality/check_site_stats.py` so mọi con số đã công bố với kho mã: bốn bộ đếm và badge
  trên landing page, cộng chính những con số ấy khi được viết trong câu văn ở cả hai ngôn ngữ
  (số lệnh trong danh mục, số module runtime và module test, bề mặt MCP, bảng redirect, và độ
  phủ message tiếng Việt). Những dòng dẫn một bản phát hành đã có ngày hoặc một checkout nền
  được bỏ qua, vì chúng ghi lại số đo của lúc đó.
- `tools/quality/scan_vi_cli_reference.py` fail khi một dòng help tiếng Anh lọt vào `docs/reference/cli-options.vi.md`, hoặc khi một hàng option vẫn còn câu giữ chỗ của tham số vị trí (`Tham số vị trí.`), và `tools/quality/scan_doc_pairs.py` fail khi một file docs mất đôi ngôn ngữ của nó (`.md`+`.vi.md`, hoặc quy ước gốc `.md`+`.md`; input PyPI chỉ-English được allowlist), để hai ngôn ngữ luôn đầy đủ và song song.
- Các hợp đồng tài liệu trong `tests/contract/docs/` ghim chuỗi cụ thể: mọi giá trị `_SAFE_API_STATUSES` trong `automation-contract.md`, cụm từ lỗi thời bị cấm trong `cli.md`, `mcp.md` và `migration.md`, cùng cách diễn đạt phạm vi kiểu trong `testing.md`.
- Mục lục README phải khớp các heading đánh số `## N. ` trong cả hai README.

## 4. Checklist thay đổi

1. Viết test offline unit/integration tất định trước.
2. Triển khai thay đổi trong subsystem sở hữu, giữ `import gofile_tool` và `import gofile_tool.cli` lười và không mạng.
3. Nếu cờ lệnh CLI hoặc file Agent Skill đổi, cập nhật cả `src/gofile_tool/skill/` và `skills/gofile-tool/` (hợp đồng bố cục yêu cầu tên và byte giống hệt), chạy `python tools/dev.py docs-generate` và xác minh `gft skill check --json`.
4. Nếu phiên bản đổi, cập nhật `pyproject.toml`, `src/gofile_tool/__init__.py`, heading đầu `CHANGELOG.md`, cả hai README, tài liệu PyPI và cả hai front matter `SKILL.md` cùng lúc.
5. Giữ giới hạn runtime được tài liệu hóa: thêm mọi trần mới vào `docs/reference/limits.md` kèm test hợp đồng của nó.
6. Chạy `python tools/dev.py check` trước khi commit hoặc đóng gói. Xem [testing](testing.md), [releasing](releasing.md) và [verification](verification.md).
