# AUDIT REPORT — gofile-tool

- Archive: `_work/gofile-tool.tar.xz`, sha256 `9a8dbeee579080dc9d7b48f61b80999d4ea61703b195027d46d07101577f5b1f`
- Baseline: commit `24324e7d0dcfe6f5220fbf8b7b2e4bb8682ca8c4`, nhánh `audit-20261220T1000+07`, tag `audit-baseline-20261220T1000`
- Phiên: 2026-12-20, chế độ AUDIT_FIX liên tục, bằng chứng tại `_audit/EVIDENCE/` (55 file)

## (a) Tóm tắt điều hành

- Điểm tổng hợp 8 hạng mục: **77.6/100** (evidence-first, hard cap không kích hoạt) — chi tiết `_audit/SCORES.md`.
- Không có finding P0/P1/P2. 6 finding P3 đã fix trong phiên (3 commit local), 7 P3/INFO ghi nhận kèm lý do trong `_audit/FINDINGS.md`.
- Bộ test tại HEAD sau fix: **3141 passed, 5 skipped, coverage 100.00% line+branch**, `tools/dev.py check` exit 0.
- Reproducible build: 2 lần build với `SOURCE_DATE_EPOCH=1797757151` cho wheel/sdist giống nhau; `twine check --strict` PASSED; golden path trên venv sạch từ wheel mới PASS.
- Rủi ro lớn nhất còn mở: nợ phức tạp (344 hàm CC≥11, hàm xấu nhất CC=62), đa phiên bản Python chỉ mới chạy 3.13 cục bộ, container runtime chưa build được trong môi trường này.

```mermaid
flowchart TB
  subgraph Nguon["Nguồn"]
    A[tmpfiles.org archive 13.8 MB<br/>sha256 9a8dbeee…]
  end
  A --> B[Phần 0.0: kiểm kê vẹn<br/>tar 6009 entry sạch, git fsck OK]
  B --> C[_audit/ scaffold + QUEUE 49 mục]
  C --> D[Đọc toàn bộ tài liệu<br/>14 claims ledger]
  D --> E[Môi trường dev sạch<br/>venv [dev,all]]
  E --> F[Chạy 3146 test + coverage 100%]
  F --> G[Chuyên sâu 6A-6J<br/>bảo mật, hiệu năng, đóng gói, CI]
  G --> H[Chấm điểm 77.6]
  H --> I[Fix 6 finding P3<br/>3 commit local]
  I --> J[Gate cuối: dev.py check + golden path]
  J --> K[_audit/DONE]
```

## (b) Phạm vi, phương pháp và giới hạn

- Phạm vi: toàn bộ archive đã khôi phục (R1-R8 không cần kích hoạt — archive đầy đủ 6009 entry, thiếu 0, sửa 0), 896 file trong cây dự án đã phân loại trong `_audit/INVENTORY.md` (878 DONE + 18 N/A, 0 PENDING).
- Phương pháp: reality-first — mọi claim trong README/docs đối chiếu bằng lệnh thật tại đúng ref (`git show`, `pytest --collect-only`, đếm GROUPS tại tag); bằng chứng ghi vào `_audit/EVIDENCE/` kèm timestamp ISO 8601.
- Quy trình: 49 mục QUEUE theo phase, log tại `_audit/LOG.md`, quyết định tự quyết tại `_audit/DECISIONS.md` (D001-D012), hạng mục B2 ghi tại `_audit/APPROVALS_NEEDED.md` và KHÔNG thực hiện.
- Giới hạn môi trường (Z7 ≥5 phương án tại `_audit/FINDINGS.md` mục BLOCKED-ENV): không docker/podman/sudo, chỉ Python 3.13.18, không token gofile.io thật, không chạy được GitHub Actions.

```mermaid
flowchart LR
  subgraph MoiTruong["Môi trường phiên"]
    P[Python 3.13.18]
    L[Static tools: rg fd shellcheck<br/>gitleaks hyperfine cloc<br/>hadolint trivy]
    N[Node 22.23.4<br/>tải nodejs.org]
    X[Không: docker podman<br/>sudo pyenv Windows]
  end
  P --> T[pytest / mypy / ruff / bandit]
  L --> S[scan + phân tích tĩnh]
  N --> W[build web docs 65 trang]
  X -.thay bằng .-> A[đọc tĩnh + mô phỏng + BLOCKED ghi rõ]
```

## (c) Nhận diện dự án

- gofile-tool 0.2.5 (chuẩn bị; PyPI gần nhất 0.2.4): CLI `gft` + Python SDK + MCP server `gft-mcp` + Agent Skill, Apache-2.0, Python >=3.11 (classifiers 3.11-3.14).
- Quy mô: 620 file Python / 66.706 dòng theo cloc; `src/gofile_tool/` 264 module; `tests/` 322 file test; web docs Astro (65 trang build); 5 GitHub Actions workflows.
- Bề mặt lệnh: parser nhận 98 choices (spec 12 + extended 56 + 31 alias, trước fix thêm 13 frontend names), catalog `gft commands` 64 dòng, header `--help` 75 tên — chênh lệch được giải thích tại (f).
- Điểm mạnh thấy ngay: coverage 100.00% enforced, envelope JSON thống nhất + schema.json, exit code phân lớp (0/2/4/5/6/130), actions pin theo SHA.

## (d) Kiến trúc và luồng dữ liệu

- Lớp CLI: `launcher` → `supervisor` (spawn subprocess worker, watchdog deadline) → `parser` (build_parser) → `profiles.dispatch` (bắt sớm 7 frontend commands) → `engine.runner` (profile expansion) → command handlers → `output.emit` (rich/plain/json).
- Lớp transfer: `transfers/` (upload/download/stream/pack/archive) dùng `api/transport` (requests/httpx, retry, jitter), journal `jobs/journal/sqlite` (WAL, atomic write), `filesystem/` (link_noreplace, digest md5+sha256 `usedforsecurity=False`).
- Lớp tích hợp: MCP server (`integrations/mcp`, đúng 10 tools + 1 resource), plugins (`plugins/store.py` exec hash-pin), quickjs sandbox cho auth (`authentication/quickjs_provider.py`, eval trong sandbox 64 MiB).
- Sơ đồ luồng chính:

```mermaid
flowchart LR
  A[gft upload FILE --dry-run] --> B[argparse<br/>build_parser]
  B --> C{dispatch sớm?}
  C -->|commands/queue/check/...| D[frontend parser riêng]
  C -->|lệnh chuẩn| E[engine.runner<br/>profile expansion]
  E --> F[handler + policy guard]
  F --> G[envelope JSON<br/>schema.json validate]
  D --> G
  G --> H[stdout / exit code]
  F -.luồng thật-.-> I[transport HTTP<br/>retry + deadline]
  I --> J[journal SQLite WAL<br/>resume sau crash]
  J --> K[verify sha256/md5<br/>atomic rename]
```

## (e) Kế hoạch ↔ thực tế ↔ git history

- ROADMAP có ghi chú kiểm chứng 2026-12-19 (tự cảnh báo snapshot không phải bản phát hành) — đúng tinh thần reality-first.
- Git: 161 commit, HEAD `24324e7` (feat(queue), nhánh `work/queue-worker-20261220` chưa merge vào `main=bae7863`); các nhánh audit cũ tồn tại nhưng không kèm báo cáo → không có claim audit cũ để đối chiếu.
- Nhánh audit phiên này thêm 3 commit fix local: `0e4c904` (fix(cli)), `01e5757` (fix(docs)), `be7df44` (fix(tests)).
- Số liệu kế hoạch vs thực tế chi tiết: `_audit/EVIDENCE/12-plan-vs-reality.txt`.

## (f) Mâu thuẫn tài liệu và claims — đã đối chiếu từng cái

- D1 "3.095 test trong 292 module": trộn hai checkout (3.095/318 module = `9971cb6`; 2.612/292 = tag `v0.2.4`) → **FIX** bằng cách nêu rõ từng checkout (commit `01e5757`).
- D2 "3.105 test ngày 2026-12-19": không ref nào tái lập được → **FIX**, bỏ số cụ thể, thay bằng hướng dẫn đo lại.
- D3 "mọi lệnh đều có --json": `gft queue` có JSON riêng, không nhận `--json` (docs/reference/cli.md:30) → **FIX**, nêu ngoại lệ tại README:33.
- D4 ROADMAP "62 lệnh (mốc 0.2.4)": GROUPS tại tag = 61 → **FIX** còn 61 kèm cách đếm.
- D5 catalog 64 / header 75 / argparse 98: 9 expansion commands có tài liệu giải thích (`docs/guides/cli-workflows.*.md:30-31`) + contract test → giữ nguyên, downgrade INFO (F-P3-07, D005).
- D6 thông báo invalid command thiếu 7 tên frontend: root cause `profiles.cli.dispatch` bắt trước argparse → **FIX** (commit `0e4c904`, thêm `FRONTEND_NAMES` vào choices + test regression).
- D7 test httpx fail trên `[dev]`-only: **FIX** bằng `pytest.mark.skipif` (commit `be7df44`).
- Claim UNVERIFIED còn lại (không dùng để chấm điểm): kết quả CI thật, Python 3.11/3.12/3.14, Trusted Publishing 2026-12-15, hành vi Termux thật — khai báo tại `_audit/FINDINGS.md` mục UNVERIFIED.
- Claim VERIFIED: 3.095/3.093+2 tại `9971cb6`, coverage 100%, PyPI latest 0.2.4, 10 MCP tools, badge "Verified" của 3 commit trên GitHub, reproducible build.

## (g) Mô hình đe doạ

- Tài sản: token người dùng (`GOFILE_TOKEN`, `gft export-token` file 0600), nội dung upload, journal/queue local, plugin code, SBOM/release artifact.
- Entry point: CLI (64+ lệnh), MCP stdio/streamable-http, profile JSON, plugin loader, quickjs script từ gofile.io.
- Trust boundary: giữa process worker và frontend; giữa journal và filesystem (TOCTOU đã được chống bằng hash-pin trước exec); giữa sandbox quickjs và host (64 MiB, không network).
- Threats T1-T8 (token leak, path traversal, plugin code exec, supply chain, journal corruption, symlink race, DoS/deadline, telemetry) — phân tích và mitigations: `_audit/EVIDENCE/14-threat-model.txt`. Trong phiên: fuzz 106 input xấu không crash, kill -9 không hỏng journal, 0 secret trong 161 commit.

## (h) An ninh

- Secret: gitleaks 161 commit = 0; token không xuất hiện trong 6 lệnh JSON hay log (kiêm `GFT_TOKEN` env) — `_audit/EVIDENCE/6a-gitleaks-history.txt`, `6c-privacy.txt`.
- Dependency: pip-audit 97 gói = 0 CVE; license không copyleft; deps đi qua `pip-compile --generate-hashes` → typosquat = 0.
- SAST: bandit trong gate; rà tay eval/exec/shell=True/pickle/SQL/TLS không có pattern nguy hiểm; `exec` duy nhất tại `plugins/store.py:165` có SHA-256 pin trước khi chạy (ACCEPTABLE, B102).
- Container: Dockerfile digest-pin base, non-root 10001, healthcheck, không secret COPY; hadolint 1 warning DL3008; trivy misconfig HIGH/CRITICAL = 0; build/ chạy container = BLOCKED-ENV (Z7 ×5).
- SBOM: `cyclonedx-bom==8.0.1` (đúng pin release) → 13 components, root `gofile-tool 0.2.5` — `_audit/EVIDENCE/6a-sbom.cdx.json`.

## (i) Kiểm thử

- Lần 1 (`[dev]`): 3125 pass + 1 fail httpx (môi trường). Lần 2 (`[dev,all]`): **3126 pass, 5 skip, 147.39s**. Sau fix: **3141 pass, 5 skip, 237.17s, coverage 100.00%** (gate cuối `dev.py check` exit 0).
- Baseline: `9971cb6` = 3.095 collect / 3.093+2 chạy (tái lập trong phiên); tag `v0.2.4` = 2.612 (chạy trước khi worktree đổi ref).
- Skip chỉ gồm 3 interop opt-in + 2 git-lfs (đúng chủ đích). Không flaky qua 4 lần chạy full liên tiếp.
- Vai: AI agent 5/5 tác vụ, end-user 5/5, devops 4/5 (1 BLOCKED), dev spike feature+fix+docs+tests trong 6m17s — `_audit/EVIDENCE/50-persona-*`.

## (j) Chất lượng code

- mypy --strict 264 file sạch; ruff check/format toàn bộ pass; bandit không finding mới.
- Coverage 100.00% line+branch (17.600 stmts, 5.554 branches sau fix) với `fail_under=100` thật.
- Nợ phức tạp (không có gate): CC≥11 = 344/839 hàm, CC≥21 = 147, CC≥31 = 7; `_execute_upload` CC=62 grade F (`cli/commands.py:298`); 116 hàm >50 dòng; 2 file >500 dòng — `_audit/EVIDENCE/6f-code-quality.txt`, finding F-P3-08.

## (k) Hiệu năng

- `--version` 56.5±3.1ms; `commands --json` 186.7ms; `doctor --local` 616ms; plan 100 file 639ms; plan 100k file 11.3s.
- Độ bền kèm đo: kill -9 giữ nguyên nguồn; SIGTERM/SIGINT → exit 130 + envelope `CANCELLED` kèm gợi ý resume; 2 tiến trình `queue add` đồng thời exit 0 (WAL) — `_audit/EVIDENCE/6d-durability*.txt`.
- Live throughput: NOT-RUN (không token thật, B-03).

## (l) Tài liệu

- 37 ví dụ lệnh offline chạy thật: 35 OK, 2 "FAIL" là overwrite protection khi chạy lại (`--force` OK) — không phải defect.
- 463 link nội bộ trong docs: 0 hỏng (`check_docs.py` exit 0); trang web build 65 trang, axe-core WCAG 2.0 A/AA trên 5 trang quan trọng = 0 vi phạm, `html[lang]` đúng vi/en, 2.799 href nội bộ 0 broken.
- i18n: guides 13/13, development 7/7, reference 6/6 khớp giữa vi và en; còn 3 trang root vi trùng chữ hoa/thường (F-P3-12).
- Số liệu baseline trong README/testing đã sửa cho khớp từng checkout (commit `01e5757`).

## (m) Đóng gói, phát hành, CI/CD

- Build 2 lần giống nhau: wheel `417ed781…`, sdist `9064d5c3…` (SOURCE_DATE_EPOCH=1797757151); `twine check --strict` PASSED; sdist 888 members; wheel không chứa secret/pyc.
- Cài sạch: venv mới từ wheel → 5 console script (`gft`, `gf`, `gofile-tool`, `gft-mcp`, `gft-check-downloads`) version 0.2.5; `pip check` OK; yêu cầu Python >=3.11.
- Dựng lại môi trường 2 lần từ manifest đều thành công (lần 2: 187s, `_audit/EVIDENCE/21-rebuild-2.txt`).
- CI: 5 workflows, 0 `|| true`/`continue-on-error`, mọi `uses:` pin SHA 40 hex, permissions `contents: read` (job publish mới có `id-token: write`), quality job cài bằng `--require-hashes` đúng lock — `_audit/EVIDENCE/6j-cicd.txt`. Chạy lại trên GitHub = U-01 (APPROVALS_NEEDED).

## (n) Trải nghiệm người dùng và tự động hóa

- Non-interactive toàn bộ (stdin `/dev/null` không treo); JSON hợp lệ qua `jq` cho 10 lệnh; exit code 0/2/4/5/6/130 ổn định; `NO_COLOR`, `LANG=C`, không TTY đều đúng contract — `42-cli-error-matrix.txt`, `43-cli-json-locale.txt`.
- Khám phá: `gft --help` 17,7KB, `gft help <cmd>` đủ, `gft commands`/`examples`/`schema` offline; sau fix thông báo lỗi liệt kê đủ mọi tên hợp lệ.
- Completion bash/zsh/fish sinh và nạp được; fish test được cập nhật theo cờ `--count` mới.
- Gỡ cài đặt sạch (uninstall exit 0, không còn script residue).

## (o) Phân điểm, findings, kế hoạch

- 77.6/100 với trọng số: an ninh 15 (92), chất lượng code 12 (72), kiểm thử 15 (85), tài liệu 10 (88), hiệu năng 10 (90), đóng gói 12 (88), CI/CD 8 (85), UX 8 (90). Hard cap: không kích hoạt (không P0/P1/P2, 0 secret leak). Ceiling do nợ CC, đa phiên bản NOT-RUN, container BLOCKED — `_audit/SCORES.md`.
- Findings: 6 P3 FIXED (commits `0e4c904`, `01e5757`, `be7df44`), 7 P3/INFO OPEN kèm lý do không fix (D005, D007, B-01…), 6 INFO, 5 UNVERIFIED khai báo, 3 BLOCKED-ENV với Z7 ≥5 hướng — `_audit/FINDINGS.md`.
- Việc cần người dùng phê duyệt (B2, chưa thực hiện): push/PR nhánh audit, Trusted Publishing, chạy CI thật, docker build host có daemon, phát hành 0.2.5 — `_audit/APPROVALS_NEEDED.md`.
- Đề xuất dài hạn cho maintainer: complexity gate theo baseline (F-P3-08), refactor `_execute_upload`, pin apt hoặc bỏ `apt-get upgrade` trong Dockerfile (F-P3-09), gộp route trùng case trên web (F-P3-12).
