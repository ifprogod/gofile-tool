# Quy trình phát hành (`0.2.8`)

Làm theo checklist này để xác minh, build, chuẩn hóa và xuất bản một bản phát hành `gofile-tool`. Bước 1–3 xác minh và build; việc xuất bản diễn ra ở bước 4 qua workflow `Release`.

## 1. Đóng băng nguồn, phiên bản và artifact đồng bộ

1. Xác nhận mọi file mang phiên bản khớp phiên bản đích PEP 440 (`0.2.8`):
   - `pyproject.toml` (`version`)
   - `src/gofile_tool/__init__.py` (`__version__`)
   - heading phát hành đầu tiên của `CHANGELOG.md` (`## 0.2.8 — …`); một mục
     `## X.Y.Z — Unreleased` có thể nằm phía trên, và commit phát hành đổi nó thành
     heading kèm ngày
   - `README.md` và `README.vi.md`
   - `docs/PYPI_OVERVIEW.md` (nguồn của `docs/PYPI_DESCRIPTION.md` sinh tự động)
   - `skills/gofile-tool/SKILL.md` và `src/gofile_tool/skill/SKILL.md` (`package_version`)

   `tests/contract/release/test_release_version.py` ép sự khớp này; phiên bản đã phát hành không được mô tả là "unreleased".
2. Sinh lại tài liệu dẫn xuất và xác minh không có sai khác:

   ```bash
   python tools/dev.py docs-generate
   python tools/dev.py docs
   ```

3. Đảm bảo working tree không còn file token riêng, journal, `.egg-info`, `dist/`, `build/` hay fixture benchmark.

## 2. Chạy quality gate đầy đủ trước khi đóng gói

```bash
python tools/dev.py check
```

`check` chạy theo thứ tự: `ruff check`, `ruff format --check`, `mypy --strict` (runtime, `tools`, `examples`, `tests/fixtures/service.py`), `bandit -r src/gofile_tool -q`, tám kiểm tra tài liệu, và `pytest` với cổng coverage statement + branch `100%`. Các lệnh riêng lẻ được liệt kê trong [workflow](workflow.md) và [testing](testing.md).

## 3. Build archive sạch, sdist reproducible và vệ sinh artifact

```bash
release_tmp=$(mktemp -d)
git archive HEAD | tar -x -C "$release_tmp"
python -m build --no-isolation --outdir "$release_tmp/artifacts" "$release_tmp"
python -m twine check --strict "$release_tmp"/artifacts/*
python tools/quality/check_release_artifacts.py --artifacts "$release_tmp/artifacts"
```

- `tools/quality/check_release_artifacts.py` từ chối archive không an toàn hoặc bị bẩn cùng resource runtime/license thiếu; trần kích thước mặc định là `--max-mib 20`.
- `tools/quality/reproducible_sdist.py SOURCE --epoch SOURCE_DATE_EPOCH --output DEST` chuẩn hóa metadata tar/gzip của sdist dưới một epoch cố định mà không đổi nội dung hay mode file, và không bao giờ ghi đè output đã có.
- `python -m build` trần tạo sdist có metadata tar/gzip nhúng mtime thư mục; hai build cùng nội dung vì thế khác byte-for-byte; hash sdist reproducible chỉ được bảo đảm sau khi chuẩn hóa bằng `reproducible_sdist.py` (hoặc lượt build đôi CI trong `release.yml`). Wheel đã reproducible chỉ với `SOURCE_DATE_EPOCH`.
- `.github/workflows/release.yml` build từ hai cây `git archive HEAD` độc lập, chuẩn hóa cả hai sdist với `SOURCE_DATE_EPOCH=$(git log -1 --format=%ct)`, và yêu cầu `diff -qr` parity cho wheel lẫn sdist. Sau đó nó chạy `check_release_artifacts.py`, `twine check --strict`, SBOM CycloneDX từ một install wheel cách ly, cùng sinh và xác minh provenance.
- Cài wheel đã build vào virtualenv sạch ngoài checkout và smoke-test `gft --version`, `gft doctor --local --json`, `gft commands --json` và `gft skill check --json`.

## 4. Provenance và xuất bản

```bash
python tools/quality/release_provenance.py --artifacts dist --commit "$(git rev-parse HEAD)" --output PROVENANCE.json
python tools/quality/release_provenance.py --artifacts dist --verify PROVENANCE.json
sha256sum dist/* PROVENANCE.json > SHA256SUMS
```

`release_provenance.py` tạo và xác minh provenance cục bộ, không chữ ký; nó không bao giờ xuất bản hay attest. `tools/quality/environment_evidence.py --commit SHA --output FILE` ghi lại sự thật host build/test thực tế và cũng không phải attestation có chữ ký.

Việc xuất bản được tự động hóa bởi `.github/workflows/release.yml` và không cần API token:

1. Thiết lập một lần trên PyPI: project `gofile-tool` → Manage → Publishing → Add a new publisher → GitHub, với owner `ifprogod`, repository `gofile-tool`, tên workflow `release.yml` và tên environment `pypi`.
2. Tag commit phát hành `vX.Y.Z` và xuất bản GitHub Release cho tag đó.
3. Job `package` chạy lại toàn bộ suite và build đôi reproducible trên commit có tag, rồi staging wheel, sdist, SBOM, `PROVENANCE.json` và `SHA256SUMS` làm một artifact.
4. Job `publish` (GitHub environment `pypi`, giới hạn tag `v*`) kiểm tag khớp phiên bản package và checksum đúng, đính kèm mọi file vào GitHub Release, rồi chỉ upload wheel và sdist lên PyPI qua `pypa/gh-action-pypi-publish`. OIDC identity thay token, và action sinh attestations PEP 740 nên PyPI hiển thị provenance cho cả hai file.
5. Chạy workflow thủ công chỉ đóng gói và xác minh; nó không bao giờ upload hay xuất bản.
6. **Khôi phục — đính kèm asset khi lượt chạy Release không qua được:** nếu tag được cắt trước khi lock được làm mới và job `package` thất bại, chạy workflow `Attach release assets` (`workflow_dispatch`) với tag đó làm input. Workflow build lại từ tag, chạy lại các kiểm artifact, rồi đính kèm wheel, sdist, `PROVENANCE.json` và `SHA256SUMS` vào Release đã có bằng workflow token; nó không bao giờ publish lên PyPI.

Phiên PyPI là bất biến: không bao giờ ghi đè phiên bản đã có; mang fix như phiên mới và chỉ yank bản bị thay khi maintainer đồng ý.

### Xác minh bản phát hành (làm, đừng giả định)

```bash
# 1. PyPI có đúng phiên bản và đúng file
curl -sS https://pypi.org/pypi/gofile-tool/json | python -c "import json,sys; d=json.load(sys.stdin); \
  print(d['info']['version']); [print(f['filename'], f['digests']['sha256']) for f in d['urls']]"

# 2. Release có kèm đủ file đã kiểm
gh release view "vX.Y.Z" --json assets --jq '.assets[].name'

# 3. Tag container tồn tại
tok=$(curl -s "https://ghcr.io/token?scope=repository:ifprogod/gofile-tool:pull&service=ghcr.io" \
  | python -c "import json,sys; print(json.load(sys.stdin)['token'])")
curl -sS -H "Authorization: Bearer $tok" https://ghcr.io/v2/ifprogod/gofile-tool/tags/list

# 4. Wheel đã phát hành chạy đúng — cài ngoài thư mục mã nguồn
python -m venv /tmp/smoke && /tmp/smoke/bin/pip install "gofile-tool[quickjs,crypto,mcp]==X.Y.Z"
/tmp/smoke/bin/gft --version && /tmp/smoke/bin/gft-mcp --version
/tmp/smoke/bin/gft doctor --local --json && /tmp/smoke/bin/gft commands --count
```

Chỉ coi là xong khi bốn bước trên đều đạt; việc `Release` và `Publish container image` xanh là điều kiện cần nhưng chưa
đủ, vì bước publish chạy ở job khác với bước đóng gói.

Image container đi theo cùng tag (`docker-publish`), nên `ghcr.io/ifprogod/gofile-tool:v0.2.8` (đúng tên tag phát hành, gồm cả `v`) và `:latest` mô tả đúng commit mà wheel được build ra. Việc publish không cần secret registry lưu sẵn: job đăng nhập bằng token của workflow và không action bên thứ ba nào thấy credential này. Lượt `workflow_dispatch` chỉ build và smoke-test image, không bao giờ push, và tag phải khớp version package trước khi build.

## 5. Workflow tích hợp liên tục

| Workflow | Việc làm |
|---|---|
| `.github/workflows/ci.yml` | `ubuntu-latest` và `macos-latest` (Python `3.11`–`3.14`) với `pip install -e ".[dev,all]"` và `pytest -q`; một job Python `3.13` cài lock hash-pinned, chạy mọi task `tools/dev.py`, ghi nhận Bandit findings không lọc, build và kiểm artifact phát hành |
| `.github/workflows/pr-agent.yml` | Review pull request: PR-Agent trả lời `/review`, `/describe`, `/improve` và `/ask` trong bình luận pull request, đồng thời review các sự kiện `opened`/`reopened`/`ready_for_review` bằng một route OpenRouter miễn phí khai trong `.pr_agent.toml`. Nó chạy trên `pull_request`, nên pull request mở từ nhánh trong chính repo này được review tự động còn pull request từ fork được review khi ai đó bình luận `/review` (`pull_request_target` sẽ tự động phủ cả fork, nhưng GitHub giới hạn sự kiện đó trên repo công khai theo mặc định); nó không bao giờ checkout hay thực thi mã của pull request, và cần secret `OPENROUTER_API_KEY` |
| `.github/workflows/docker-validation.yml` | Kiểm Docker: upload plan offline non-root read-only, sandbox Chromium với seccomp profile đã duyệt, và các điều khiển phủ định namespace seccomp |
| `.github/workflows/smoke.yml` | Smoke upstream theo lịch: `gft doctor` với sandbox trình duyệt bật; chỉ tạo tài khoản, không bao giờ upload/xóa/tải nội dung |
| `.github/workflows/smoke-live.yml` | Bộ dò lệch upstream thủ công (issue #134): chỉ chạy bằng `workflow_dispatch`, nó chạy vòng account → upload → info → download → verify → quota → delete qua `tools/smoke/validate_live_cycle.py` với secret `GOFILE_SMOKE_TOKEN` phạm vi khách, dừng ở bước hỏng đầu tiên và đính kèm báo cáo JSON |
| `.github/workflows/release.yml` | Build đôi, diff parity, kiểm artifact, `twine check --strict`, SBOM, provenance và `SHA256SUMS`; khi GitHub Release được xuất bản nó cũng đính kèm các file vào Release và publish wheel/sdist lên PyPI qua Trusted Publishing |
| `.github/workflows/docker-publish.yml` | Image container: khi có tag `v*` nó build `Dockerfile` của repo từ chính commit của tag, kiểm tag khớp version package, chạy image offline (`--network none --read-only`) như smoke test, rồi push `ghcr.io/<owner>/<repo>:<tag>` cùng `:latest` bằng token của workflow |

`tools/quality/run_python_matrix.py` chạy toàn bộ suite offline trên các interpreter CPython đã cài qua `uv`; đây là chạy interpreter thật, không phải mô phỏng.
