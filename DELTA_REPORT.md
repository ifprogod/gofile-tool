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

## Wave 5 — fix toàn bộ lỗi + sweep toàn bộ docs (2026-12-20T13:16Z, HEAD `2f8ad44`)

### Code
- `tools/quality/complexity_gate.py` (mới): ratchet cyclomatic-complexity cho `src/gofile_tool` — fail khi CC≥11 > 166, CC≥21 > 9, CC≥31 > 1 hoặc max > 62 (radon 6.0.1, đo 2026-12-20); baseline chỉ được hạ; có hàm `evaluate()` thuần để test.
- `tools/dev.py`: task `complexity` mới trong `CHECK_TASKS`, đứng giữa `security` và `docs`.
- `.github/workflows/tests.yml`: quality job chạy `python tools/dev.py complexity`.
- `tests/contract/tooling/test_complexity_gate.py` (mới, 5 test): metric, ratchet qua/tại ngưỡng, từ chối rỗng, chạy thật trên cây hiện tại, wiring CHECK_TASKS+CI.
- Contract layout mở rộng (D014): `ROOT_FILES` pin 3 báo cáo audit, `QUALITY_TOOLS` thêm `complexity_gate.py`, `MEMBERSHIP["contract/tooling"]` thêm test mới.
- `Dockerfile`: `# hadolint ignore=DL3008` có chú thích (libatomic1 không pin ổn định; base image digest-pin) → hadolint exit 0.
- Sửa message lỗi nhóm `--group/--search` sai catalogue (commit `0e4c904`, wave 4) đã có test; wave 5 chỉ sweep docs tương ứng.

### Docs (commit `67d2b5c`)
- README.md / README.en.md: cây test → 323 module (unit 260, contract 29, security 21, integration 13); đoạn "3,095 + 3,105" gộp mơ hồ → tách theo checkout (9971cb6 vs tag 8cfc719) + hướng dẫn đo lại `pytest --collect-only`.
- docs/development/testing.{md,vi.md}: thêm `complexity` vào thứ tự cổng; vi bỏ claim "3.105" (en đã có sẵn wording đúng).
- docs/development/verification.{md,vi.md}: bỏ số "3,105/3.105" không tái lập được; thêm đoạn "Independent re-verification (2026-12-20)" liệt kê gate đã chạy lại (gitleaks 172 commit, pip-audit, twine, SBOM, fuzz 106, complexity).
- docs/ROADMAP.en.md: "62 commands" → "61 catalogue (v0.2.4) + nine expansion + aliases".
- docs/reference/cli.{md,vi.md}: mô tả `gft commands --count`.
- docs/guides/cli-workflows.{en,vi}.md: "62 lệnh" → "64 danh mục" + `--count`.
- docs/development/workflow.{md,vi.md}: hàng `complexity` trong bảng task + thứ tự `check`.
- CONTRIBUTING.md: bullet `complexity_gate.py` trong danh sách gate.
- docs/README.{md,en.md}: tiêu đề/intro khung 0.2.5 (PyPI latest 0.2.4); link tham chiếu `(0.2.5)`; giữ "Migration đến 0.2.4" (lịch sử).
- docs/llms.txt + web/public/llms.txt: version line0.2.5 (unreleased; PyPI latest 0.2.4).
- SECURITY.md: tiêu đề khung 0.2.5; mục mới "Independent verification (2026-12-20)" với 6 lệnh tái chạy.
- CHANGELOG.md 0.2.5 Unreleased: +`--count`, +complexity ratchet, +3 mục Fixed (invalid-choice, httpx skip, đợt sửa docs).

### Gates wave 5
- `python tools/dev.py check`: **3146 passed, 5 skipped, coverage 100.00%, exit 0** (13:05:36Z) — gồm `complexity` gate xanh.
- `hadolint Dockerfile`: exit 0.
- `npm run build`: exit 0, 65 page(s) built (13:13:12Z; cần `ASTRO_TELEMETRY_DISABLED=1` vì sandbox có `/home/user/.config` là file — môi trường, không phải repo).
- Contracts layout: 15 passed sau khi cập nhật golden lists.

### Không đổi (đã quyết)
- Catalog 64 + "nine expansion commands" (D015); `--version --json` plain (D016); F-P3-12 false positive (D017); nợ CC giữ nguyên, gate chặn tăng (D018); trọng số SCORES (D019).
