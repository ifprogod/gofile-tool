# Tài liệu gofile-tool `0.2.8` (bản trên PyPI: `0.2.8`)

[English README](https://github.com/ifprogod/gofile-tool/blob/main/README.md) · [README tiếng Việt](https://github.com/ifprogod/gofile-tool/blob/main/README.vi.md) · [Official Agent Skill](https://github.com/ifprogod/gofile-tool/blob/main/skills/gofile-tool/SKILL.md)

Bộ tài liệu cho **`gofile-tool 0.2.8`** (`0.2.8` là bản PyPI gần nhất): cài đặt (bao gồm QuickJS thực thi script ~80 ms, không cần trình duyệt, Crypto AES-256-GCM, Browser và MCP), CLI hiệu năng cao (`gft` / `gofile-tool` / `gf`), Python SDK v3 (`Gofile` & `AsyncGofile`), MCP server (`gft-mcp`, `stdio` / `streamable-http` / `sse` kế thừa), Agent Skill tích hợp sẵn (`gft skill`), vận hành job quy mô 10 triệu file (SQLite WAL), đồng bộ hai chiều (`sync`), chống trùng phía xa (`dedup`), clone đám mây (`clone`), lịch sinh sẵn (`gft schedule-recipe`), daemon theo cấu hình (`gft daemon`), và các tiêu chuẩn bảo mật/kiểm chứng.

## Bắt đầu theo nhu cầu

- **Người dùng mới**: [Hướng dẫn cài đặt, extras và nâng cấp](guides/installation.vi.md) · [English installation guide](guides/installation.md), [Upload lên Gofile từ dòng lệnh](guides/cli-upload.vi.md) · [FAQ ngắn](guides/faq.vi.md), sau đó xem [README chính](https://github.com/ifprogod/gofile-tool/blob/main/README.vi.md) và [tham chiếu CLI](reference/cli.md).
- **CLI nâng cao, truyền tải tốc độ cao & đồng bộ**: [Workflow tiếng Việt](guides/cli-workflows.vi.md) · [English CLI workflows](guides/cli-workflows.md) (`--auth-mode quickjs`, `--segments 1..128`, `--upload-workers 1..256`, `stream-upload`/`stream-download`, `archive-upload`/`archive-download`, `pack-upload`/`pack-download`, `sync`, `dedup`, `clone`, `token-pool`, profiles, themes, scheduler, `gft daemon`).
- **Job bền vững, SQLite WAL & Hàng đợi tải xuống (`gft queue`)**: [Vận hành offline, đối soát journal và hàng đợi download](guides/operations-and-queue.md).
- **Tích hợp Python SDK v3**: [Hướng dẫn Python SDK](guides/python-sdk.vi.md) và [Automation Contract](reference/automation-contract.md).
- **AI Agent, MCP Host & Agent Skill**: [Hướng dẫn MCP (`gft-mcp`, tối đa 12 công cụ, 4 resource và 3 prompt; output schema v1 và tool hints)](guides/mcp.vi.md) và [Official Agent Skill (`gft skill` / `skills/gofile-tool/SKILL.md`)](https://github.com/ifprogod/gofile-tool/blob/main/skills/gofile-tool/SKILL.md).
- **Chẩn đoán sự cố & Bảo mật**: [Xử lý lỗi và phục hồi](guides/troubleshooting.vi.md) · [English troubleshooting guide](guides/troubleshooting.md) · [Website token đổi khi nào, vì sao tool tải vỡ](guides/gofile-token-rotation.vi.md) · [Câu hỏi thường gặp](guides/faq.vi.md) · [Chính sách bảo mật](https://github.com/ifprogod/gofile-tool/blob/main/SECURITY.md).
- **Định hướng & so sánh**: [Roadmap](ROADMAP.vi.md) · [Hệ sinh thái công cụ Gofile: danh sách đầy đủ](ecosystem/gofile-projects.vi.md) · [Ghi công trong README](https://github.com/ifprogod/gofile-tool/blob/main/README.vi.md#5-ghi-công).

## Tất cả hướng dẫn

- [Bắt đầu trong 5 phút: upload và tải file đầu tiên](guides/quickstart.vi.md)
- [Thẻ lệnh nhanh: 10 lệnh dùng mỗi ngày](guides/cheatsheet.vi.md) · [English cheat sheet](guides/cheatsheet.md)
- [Cài đặt, extras, nâng cấp và gỡ bỏ](guides/installation.vi.md)
- [Tài khoản Free vs Premium: hạn mức từng tier và lệnh nào chạy được ở tier nào](guides/free-vs-premium.vi.md)
- [Tải lên Gofile từ dòng lệnh](guides/cli-upload.vi.md)
- [Tải xuống từ dòng lệnh](guides/downloads.vi.md)
- [Quy trình CLI: sync, streaming, mã hóa, sao lưu](guides/cli-workflows.vi.md)
- [Sổ công thức: mười quy trình copy-paste cho sao lưu, sync hai chiều, chia sẻ tạm, mount và lịch chạy](guides/cookbook.vi.md)
- [Vận hành offline, journal SQLite và hàng đợi download](guides/operations-and-queue.vi.md)
- [Chính sách & hàng rào (`gft.policy.toml`)](guides/policy-and-guardrails.vi.md)
- [MCP server cho Claude / Cursor](guides/mcp.vi.md)
- [Python SDK v3 (`Gofile`, `AsyncGofile`)](guides/python-sdk.vi.md)
- [Xoay website token — vì sao tool tải vỡ](guides/gofile-token-rotation.vi.md)
- [Xử lý sự cố, chẩn đoán và phục hồi](guides/troubleshooting.vi.md)
- [Tích hợp rclone: backend chính thức và endpoint `gft serve`](guides/rclone.vi.md) · [English rclone guide](guides/rclone.md)
- [Câu hỏi thường gặp](guides/faq.vi.md)
- Công thức shell trong [`examples/`](https://github.com/ifprogod/gofile-tool/tree/main/examples): [xoay token pool khi 429](https://github.com/ifprogod/gofile-tool/blob/main/examples/rotate-tokens.sh) · [upload thư mục](https://github.com/ifprogod/gofile-tool/blob/main/examples/upload-folder.sh) · [tải theo danh sách link](https://github.com/ifprogod/gofile-tool/blob/main/examples/download-links.sh)
- [Đối chiếu Gofile API và tương thích](guides/gofile-api-compatibility.vi.md)
- [Di chuyển giữa các phiên bản](guides/migration.vi.md)

## Tham chiếu kỹ thuật đầy đủ

- [CLI Reference: toàn bộ lệnh, alias, quyền và ví dụ (`0.2.8`)](reference/cli.md).
- [CLI Options Catalog: sinh tự động từ toàn bộ runtime parsers (`0.2.8`)](reference/cli-options.md).
- [Automation Contract: JSON Schema v1, exit codes, i18n EN/VI và SDK errors](reference/automation-contract.md).
- [Giới hạn runtime: mọi trần số, phạm vi cờ và kích thước bộ đệm (`0.2.8`)](reference/limits.md).
- [Kiểm toán API Gofile: API công khai thực sự mở những gì](reference/gofile-api-audit.vi.md).
- [Danh mục endpoint công khai Gofile và mức hỗ trợ client](reference/gofile-api-inventory.vi.md).
- [Docker, QuickJS/Chromium sandbox và giới hạn container](https://github.com/ifprogod/gofile-tool/blob/main/docker/README.md).

## Bản nháp chỉ nằm trong kho mã

Hai trang nằm trong kho mã nhưng không lên site tài liệu, vì chúng đọc như bài viết chứ không phải
tài liệu tra cứu. Chúng vẫn chịu đúng các cổng kiểm tài liệu như mọi trang khác, nên lệnh và con số
trong đó đều được kiểm:

- [Hướng dẫn: Gofile trong pipeline CI/CD và upload bằng AI agent với `gft`](tutorials/cicd-and-agent-automation.vi.md)
- [Cách tự động hoá upload Gofile cho bộ file rất lớn mà không mất dữ liệu](blog/automating-gofile-uploads.vi.md)

## Phát triển, kiểm thử và phát hành

- [Hướng dẫn đóng góp và quality gates](https://github.com/ifprogod/gofile-tool/blob/main/CONTRIBUTING.md).
- [Developer workflow: setup, `tools/dev.py check` và CI](development/workflow.md).
- [Kiến trúc hệ thống, mô-đun `0.2.8`, state protocols và lazy imports](development/architecture.md).
- [Chiến lược kiểm thử, fixtures, coverage 100% và matrix Python](development/testing.md).
- [Bố cục workspace và vệ sinh artifact](development/workspace.md).
- [Bản đồ đường dẫn của đợt tái cấu trúc `0.2.3 beta thử nghiệm 5` (`131` đường dẫn đổi)](development/layout-map.md).
- [Quy trình build sạch, reproducible sdist và phát hành PyPI](development/releasing.md).
- [Phạm vi kiểm chứng thực tế (Offline & Live E2E)](development/verification.md).
- [Tự động hóa miễn phí: các bước quét và review kho này chạy, và các GitHub App chỉ cần cài một lần](development/free-automation.vi.md).
- [Changelog](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) · [Mô tả PyPI đã biên dịch](PYPI_DESCRIPTION.md) · [Nguồn biên soạn PyPI](PYPI_OVERVIEW.md).
- [Apache License 2.0](https://github.com/ifprogod/gofile-tool/blob/main/LICENSE) · [NOTICE](https://github.com/ifprogod/gofile-tool/blob/main/NOTICE) · [MIT notice gốc](https://github.com/ifprogod/gofile-tool/blob/main/LICENSES/MIT-original.txt).

## Quy ước đọc và kiểm chứng tài liệu tự động

Các định danh `CONTENT_ID`, `FOLDER_ID`, `SHARE_CODE`, `JOB_ID` và đường dẫn `/ABS/...` là placeholder cần thay bằng tài nguyên hợp lệ mà operator sở hữu hoặc được phép truy cập. Các khối lệnh shell trong tài liệu không tự chạy khi đọc; `tools/quality/check_docs.py` kiểm tra tự động cú pháp Bash/Python/JSON, ngữ pháp CLI `gft`, liên kết nội bộ và Markdown anchors trên toàn bộ kho mã.

`docs/PYPI_OVERVIEW.md` là nguồn biên soạn độc lập cho PyPI (chỉ dùng URL tuyệt đối hoặc `#anchor`); `tools/quality/build_pypi_description.py` sinh `docs/PYPI_DESCRIPTION.md`. `docs/blog/` và `docs/tutorials/` chứa bản nháp chỉ nằm trong repo: `web/scripts/lib/links.mjs` loại chúng khỏi site đã phát hành, nên cả sidebar lẫn `llms.txt` đều không trỏ tới, trong khi các cổng tài liệu vẫn quét chúng. Hãy giữ lệnh, cờ và giới hạn cho đúng; khi sẵn sàng phát hành thì chuyển trang vào `docs/guides/` kèm mục sidebar trong `web/astro.config.mjs`.

`docs/reference/cli-options.md` và `docs/reference/cli-options.vi.md` đều được sinh bởi `tools/quality/generate_cli_reference.py` từ các parser thời gian chạy; phần chữ tiếng Việt nằm trong `tools/quality/cli_help_vi.json`, và một cờ hay nhóm option chưa có bản dịch sẽ làm sinh tài liệu thất bại thay vì lọt tiếng Anh vào tài liệu.
