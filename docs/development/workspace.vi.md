# Bố cục workspace và vệ sinh artifact (`0.2.8`)

Distribution PyPI là `gofile-tool`, package Python là `gofile_tool`, entrypoint CLI là `gft` / `gofile-tool` / `gf` / `gft-check-downloads`, MCP server là `gft-mcp`, và Agent Skill chính thức đóng gói nằm ở cả `skills/gofile-tool/` (khám phá từ repo-root) lẫn `src/gofile_tool/skill/` (resource wheel/sdist cho `gft skill`).

## 1. Bố cục kho

- `src/gofile_tool/`: `280` module runtime kiểu chặt (`235` module cộng `45` file `__init__.py` package), `schema.json`, `py.typed` và asset Agent Skill đóng gói trong `skill/`.

  ```text
  src/gofile_tool/
  ├── __init__.py __main__.py async_client.py core.py diagnostics.py errors.py extraction_hardening.py
  ├── api/            # contents/, transport/, dedup.py, management.py, network_probe.py, quota.py
  ├── authentication/ # browser.py, keyring_store.py, provider.py, quickjs_provider.py, token_file.py, token_pool.py
  ├── cli/            # parser/, engine/, supervisor/, extended_commands/, command_handlers/, command_help/, profiles/
  ├── client/         # content.py, jobs.py, pack.py, protocol.py, repo.py, sync.py
  ├── controlplane/   # audit.py và kho principal
  ├── filesystem/     # locks.py, paths.py, publish.py, source.py, store/
  ├── gateways/       # dav.py, http_errors.py, http_ranges.py, http_stream.py, webdav.py, xml_codec.py, s3/
  ├── i18n/           # catalog.py, segments.py
  ├── integrations/   # git_lfs.py, mcp/ (launcher, policy, scopes, execution, server/)
  ├── jobs/           # journal/, download_queue/, temp_downloads/, backup_spec/, lifecycle.py, reconcile.py, scheduler.py, watcher.py, webhooks.py
  ├── observability/  # metrics, JSON event, export Prometheus
  ├── plugins/        # sdk.py
  ├── skill/          # SKILL.md, references/, scripts/
  ├── storage/        # base.py, local.py, s3.py, sftp.py, webdav.py
  ├── transfers/      # archive/, crypto/, download_worker/, envelope/, pack/, repo/, sync/, upload_tree/
  └── webui/          # web console loopback
  ```

- `skills/gofile-tool/`: Agent Skill cấp kho (`SKILL.md`, `references/limits-and-contracts.md`, `scripts/*.py`) gương byte-for-byte với `src/gofile_tool/skill/`.
- `tests/`: `346` module test bốn nhóm, cộng harness dùng chung.

  ```text
  tests/
  ├── conftest.py                 # fixture dùng chung; mọi thư mục là package
  ├── contract/                   # 31 hợp đồng kho
  │   ├── docs/                   #   6  liên kết, anchor, ví dụ, limits, badge, phạm vi type
  │   ├── layout/                 #   2  bố cục này và gương skill, thực thi dưới dạng test
  │   ├── release/                #   7  artifact, provenance, SBOM, đồng bộ phiên bản, sdist reproducible, pin
  │   ├── security/               #   3  container, context Docker, waiver Bandit
  │   └── tooling/                #  13  task runner, action CI, lock, cổng type, guard optional-extra, báo cáo
  ├── unit/                       # 275 module gương src/gofile_tool/
  │   ├── api/ authentication/ client/ controlplane/ gateways/ i18n/
  │   ├── cli/ (+ engine/ presentation/ supervisor/)
  │   ├── filesystem/ (+ store/)  integrations/ (+ mcp/)
  │   ├── jobs/ observability/ plugins/ skill/ storage/ webui/
  │   ├── transfers/ (+ download/ pack/ upload/)
  │   └── test_<module>.py        #   async_client, diagnostics, hardening, package cấp root
  ├── security/                   # 21 test đối kháng và theo property
  ├── integration/                # 14 test tiến trình, wire, benchmark và phiên MCP
  ├── fixtures/                   # service.py, proxy.py
  └── support/                    # ctx_response.py download_queue.py gateway.py http.py lfs_agent.py mcp_server.py pack_manifest.py repo_client.py webdav.py
  ```

- `examples/`: ví dụ import-safe, kiểu chặt (`cli_download.py`, `python_client.py`, `sdk_v2_workflows.py`).
- `tools/`: task runner `dev.py`, `tools/quality/` (`audit_project_structure.py`, `benchmark_rate.py`, `benchmark_local_download.py`, `benchmark_mcp_local.py`, `benchmark_streaming.py`, `build_mcp_bundle.py`, `build_pypi_description.py`, `check_doc_parity.py`, `check_docs.py`, `check_i18n_coverage.py`, `check_links.py` (crawl site đã deploy, chạy bởi `.github/workflows/check-links.yml`), `check_release_artifacts.py`, `check_site_stats.py`, `complexity_gate.py`, `doc_rules.py`, `environment_evidence.py`, `generate_cli_reference.py` (cùng file chữ tiếng Việt `cli_help_vi.json` mà nó dùng để sinh), `profile_local_download.py`, `release_provenance.py`, `reproducible_sdist.py`, `run_python_matrix.py`, `scan_doc_pairs.py`, `scan_vi_cli_reference.py`, `score_mcp_surface.py`, `streaming_fixture.py`) và harness live bật chọn lọc trong `tools/smoke/` (`validate_live_cycle.py`, `validate_live_management.py`, `validate_live_mcp.py`, `validate_live_transfers.py`, `validate_live_upload_jobs.py`). Đường dẫn `tools/dev.py` và `tools/quality/` là neo: không bao giờ di chuyển.
- `typings/requests_toolbelt/`: stub cho upstream package không ship metadata typing.
- `docs/`: cặp song ngữ `README.md` / `README.vi.md` và `ROADMAP.md` / `ROADMAP.vi.md`, `index.md` / `index.vi.md` (trên site được thay bằng landing page viết tay), `PYPI_OVERVIEW.md`, `PYPI_DESCRIPTION.md`, `llms.txt`, `robots.txt`, `assets/*`, `guides/*` (gồm `operations-and-queue.md`), `reference/*`, `development/*` (gồm `layout-map.md`), `ecosystem/*`, cộng `blog/` và `tutorials/` chỉ có trong repo (viết vào tài liệu dự án nhưng không xuất bản lên site).
- `docker/` và `constraints/`: `seccomp-chromium.json`, `docker/README.md` và file constraint Linux hash-pinned (`quality-py313-linux`, `release-py313-linux`).
- `web/`: site tài liệu Astro/Starlight (`astro.config.mjs` chứa sidebar, `scripts/sync-docs.mjs` sinh `src/content/docs/` từ `docs/`, `scripts/check-routes.mjs` và `scripts/verify-built-redirects.mjs` kiểm route, `src/landing/` landing page viết tay). `src/content/docs/` và `public/assets/` là output sinh tự động: không sửa tay, chạy `npm run sync` trong `web/`. Site được build và deploy lên GitHub Pages bởi `.github/workflows/static.yml` ở mỗi lần push `main`.
- `.github/workflows/`: `ci.yml` (test và các cổng chất lượng), `docker-validation.yml`, `smoke.yml`, `smoke-live.yml`, `release.yml`, `attach-release-assets.yml`, `docker-publish.yml`, `check-links.yml`, `pr-agent.yml` (review pull request), `dependency-review.yml` (diff phụ thuộc thêm advisory `high` sẽ làm đỏ pull request), `image-scan.yml` (`trivy` trên image mà bản phát hành đẩy lên), `scorecard.yml` (OpenSSF Scorecard, hằng tuần), `workflow-audit.yml` (`zizmor` trên chính các file workflow) và `static.yml` (build `web/` rồi deploy site tài liệu lên GitHub Pages). `docs/development/free-automation` liệt kê tất cả cùng cú kích hoạt của chúng.

## 2. Hợp đồng bố cục và bản đồ đường dẫn

`tests/contract/layout/` là dạng thực thi của mục này: nó ghim thành viên chính xác của từng nhóm, chuỗi package, tên file mô tả, gương `tests/unit/` so với `src/gofile_tool/`, đường dẫn tooling có neo và sự vắng mặt của mọi đường dẫn trước `0.2.3 beta thử nghiệm 5`.

| Trước `0.2.3 beta thử nghiệm 5` | Từ `0.2.3 beta thử nghiệm 5` |
|---|---|
| `tests/test_*.py` (`4` file) | `tests/contract/{docs,security,tooling}/` |
| `tests/unit/test_*.py` (`125` file, phẳng) | `tests/unit/<package>/`, `tests/contract/` |
| `tests/unit/test_v050_audit_n13_followups.py` | `tests/unit/controlplane/`, `tests/unit/integrations/mcp/` (tách theo module) |
| `tests/platform/test_windows_adapters_fake.py` | `tests/unit/filesystem/`, `tests/unit/cli/supervisor/` (tách theo module) |
| `docs/OPERATIONS_AND_QUEUE.md` | `docs/guides/operations-and-queue.md` |

Bảng old → new đầy đủ cho mọi đường dẫn đổi nằm trong [layout-map.md](layout-map.md). Module test là nội bộ nên không có shim ở đường dẫn cũ: tham chiếu lỗi thời sẽ báo lỗi ngay khi import. `13` suite cross-package của `0.2.3 beta thử nghiệm 5` (`tests/regression/`) và các suite unit đa-theme đã được tách theo package về sau; mục 4 của bản đồ liệt kê từng lượt tách.

## 3. Vệ sinh artifact và quy tắc snapshot sạch

```bash
python tools/quality/audit_project_structure.py
python tools/quality/check_release_artifacts.py --artifacts dist
```

- Giữ virtualenv, workspace benchmark streaming lớn và output build tạm ngoài cây nguồn được track (ví dụ `/var/tmp` trong sandbox nhất thời) và xóa thư mục `src/*.egg-info` / `build/` / `dist/` tạm sau khi xem xong artifact.
- Không bao giờ commit `.token`, `.tokens`, `.gftenc`, journal upload `state.part.json` / `state.sqlite3` thô hoặc payload đã tải.
- Khóa POSIX runtime mặc định `{tempdir}/gft-locks-{uid}` (`0700`) nên thư mục làm việc hoàn toàn không có sidecar `.gft-lock-*`; `gft clean-locks` tỉa file khóa không còn giữ.
- Báo cáo sinh tự động và output live-smoke thuộc `reports/` và không nằm trong distribution.
