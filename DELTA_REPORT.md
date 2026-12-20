# DELTA REPORT — thay đổi giữa baseline và HEAD phiên audit

- Baseline: `audit-baseline-20261220T1000` = `24324e7d0dcfe6f5220fbf8b7b2e4bb8682ca8c4`
- HEAD phiên: `be7df44` (nhánh `audit-20261220T1000+07`, 3 commit local, KHÔNG push)
- Không có thay đổi nào ngoài nhánh audit; `_audit/` loại bằng `.git/info/exclude` (D001).

## Code (src/)

- `src/gofile_tool/cli/parser/build.py`
  - Thêm import `FRONTEND_NAMES` và cộng vào `choices` của positional `cmd`.
  - Trước: thông báo `invalid choice` liệt kê 98 tên, thiếu 7 tên frontend bắt sớm (check, queue, skill, plugin, commands, examples, profile) + alias ck/q/sk/pf/config/profiles.
  - Sau: message đầy đủ mọi tên hợp lệ; không đổi hành vi parse (frontend vẫn được `profiles.cli.dispatch` bắt trước).
- `src/gofile_tool/cli/catalog.py`
  - Thêm cờ `--count` cho `gft commands`: in `data.count` (lọc theo `--group`/`--search`), không in bảng.
  - Trước: chỉ có `--group/--search/--format/--json/--no-color` + display.
  - Sau: `gft commands --count --json` → `{"count": 64}`; nhóm transfer → 17.

## Tests (tests/)

- `tests/unit/cli/presentation/test_terminal_customization.py`
  - Thêm `test_commands_count_flag_filters_and_reports` (đếm toàn bộ = tổng GROUPS, lọc group/search).
  - Thêm `test_frontend_commands_appear_in_invalid_choice_error` (7 tên frontend phải có trong message lỗi).
- `tests/unit/cli/presentation/test_output.py`
  - `expected_flags` thêm `--count` (fish completion sinh từ parser — test bao phủ độ đầy đủ của completion).
- `tests/unit/test_async_client.py`
  - `@pytest.mark.skipif(async_mod._load_httpx() is None, ...)` cho `test_async_client_httpx_detection`.
  - Trước: fail (exit 1) trên cài `[dev]` thiếu httpx. Sau: skip khi thiếu httpx, chạy bình thường khi có (CI `[all]`).

## Tài liệu (docs/, README)

- `README.md:33` — "mọi lệnh đều có `--json`" → nêu ngoại lệ `gft queue` và trỏ `docs/reference/cli.md`.
- `README.md:819` — gỡ ghép số liệu hai checkout: nêu `3.095/318 module @ 9971cb6` và `2.612/292 module @ v0.2.4` riêng; gỡ claim `3.105 test ngày 2026-12-19` (không tái lập được), thay bằng hướng dẫn `pytest --collect-only`.
- `docs/development/testing.md:20` — sửa cùng logic như README.
- `docs/ROADMAP.md:14` — "62 lệnh" → "61 lệnh trong bảng `gft commands` (đo tại tag v0.2.4)" kèm chú thích parser nhận thêm 9 lệnh mở rộng.
- `docs/reference/cli-options.md` — regenerate bằng `tools/quality/generate_cli_reference.py` (+11/-4 dòng): Choices thêm 13 frontend names, usage thêm `[--count]`, mục `--count` mới.

## Không gian `_audit/` (workproduct của phiên)

- `_audit/check_done.sh` — sửa bug đánh giá ở 2 dòng đếm (D013): `grep -Ec … || echo 0` sinh `n="0\n0"` khi QUEUE/INVENTORY sạch → `[ -eq ]` lỗi → FAIL sai. Đổi sang `|| true` + `n=${n:-0}`; ngưỡng FAIL khi còn PENDING giữ nguyên, toàn bộ check khác (file, BLOCKED≥5 hướng, cấu trúc báo cáo, cấm bảng/secret/cụm từ, STATE, UNVERIFIED) không đổi. Đây là sửa để gate chạy đúng chức năng, không phải nới lỏng.
- 55 file bằng chứng tại `_audit/EVIDENCE/`, QUEUE 49/49 DONE, INVENTORY 896/896 xử lý.

## Không thay đổi (đã cân nhắc, lý do trong DECISIONS.md)

- Catalog thiếu 9 expansion commands: thiết kế có tài liệu (D005) → giữ nguyên.
- Complexity gate CI: thêm sẽ fail ngay 344 hàm (D007) → ghi finding, đề xuất baseline-gate.
- Dockerfile apt pin (DL3008): không build được image để verify (B-01) → ghi finding.
- Không có commit nào sửa gate/coverage threshold/test để "xanh giả": `fail_under=100` giữ nguyên, mọi test mới là test thật cho hành vi mới.

## Đối số regression

- Gate cuối sau fix: `python tools/dev.py check` exit 0 — 3141 passed, 5 skipped, coverage 100.00% (`_audit/EVIDENCE/98-final-gates.txt`).
- Golden path trên venv sạch từ wheel build từ HEAD: PASS toàn bộ (version, doctor, upload dry-run, verify, schema, `--count`, message lỗi, pip check).
- Reproducible build trước fix vẫn giữ bằng chứng 2 lần giống nhau (`6h-packaging.txt`); wheel mới từ HEAD build thành công (`build exit=0`).
