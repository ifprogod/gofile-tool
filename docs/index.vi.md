---
hide:
  - toc
---

# gofile-tool {.hero-title}

### Tải tệp ổn định cho gofile.io, dành cho tác nhân AI trước, vận hành viên sau. {.hero-subtitle}

**Không phải** client chính thức: đầu ra JSON ổn định, mã lỗi có tài liệu, xác thực không cần trình duyệt, và một triển khai duy nhất sau bốn tên, CLI `gft`, Python SDK, MCP server `gft-mcp`, và Agent Skill.

<p class="hero-badges" markdown>
[![PyPI](https://img.shields.io/pypi/v/gofile-tool?label=PyPI&color=5b21b6)](https://pypi.org/project/gofile-tool/)
[![Python](https://img.shields.io/badge/python-3.11%2B-5b21b6?logo=python&logoColor=white)](https://pypi.org/project/gofile-tool/)
[![License](https://img.shields.io/badge/license-Apache%202.0-5b21b6)](https://github.com/ifprogod/gofile-tool/blob/main/LICENSE)
[![Tests](https://img.shields.io/badge/tests-3675%20passed%20%7C%20100%25%20coverage-5b21b6)](https://github.com/ifprogod/gofile-tool)
</p>

---

## Bạn nhận được gì

<div class="grid cards" markdown>

- :material-console: **CLI, `gft`**

  Tải lên, tải xuống, đồng bộ, khử trùng lặp, pack, archive, hàng đợi.

  [Tham khảo CLI](reference/cli.md)

- :language-python: **Python SDK v3**

  `Gofile` + `AsyncGofile`, có kiểu, độ phủ 100 %, `py.typed`.

  [Hướng dẫn SDK](guides/python-sdk.md)

- :material-server: **MCP server, `gft-mcp`**

  Tới 12 công cụ theo phạm vi, 4 resource và 3 prompt; output schema v1 và hints advisory cho Claude, Cursor, mọi host MCP.

  [Hướng dẫn MCP](guides/mcp.md)

- :material-shield-check: **Không cần trình duyệt**

  Website token tạo bởi QuickJS nhúng trong ~80 ms, không Chromium, không X11.

  [Cách tạo token hoạt động](guides/gofile-token-rotation.md)

- :material-flash: **Thiết kế thân thiện máy**

  Bao JSON ổn định, `error.code`, mã lỗi có tài liệu `0–6` + `130`.

  [Hợp đồng tự động hóa](reference/automation-contract.md)

- :material-database: **Mở rộng tới 10 triệu tệp**

  Nhật ký bền (JSON/SQLite WAL), `1..1024` worker tải, `1..256` worker upload, repo backup FastCDC.

  [Vận hành & hàng đợi](guides/operations-and-queue.md)

</div>

## Bắt đầu nhanh

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto,mcp]'
gft --version
gft doctor --local --json
```

```bash
gft upload ./report.pdf --public --json          # tải lên với đầu ra đọc bằng máy
gft download CONTENT_ID -o ./downloads -w 16 --segments 8 --auth-mode quickjs --json
```

![Terminal hiển thị bảng lệnh gft chia nhóm upload, download và bảo trì kèm các cờ tùy chọn](assets/cli-preview.svg){ loading=lazy }

<div class="grid cards" markdown>

- :material-download: **Cài đặt & extras**

  Python 3.11+, `[quickjs]`, `[crypto]`, `[mcp]`, Docker, ghi chú Termux.

  [Cài đặt](guides/installation.md)

- :material-rocket-launch: **Tải lên từ dòng lệnh**

  Chế độ auth, resume/journal, kiểm thử, mẫu CI.

  [Hướng dẫn upload CLI](guides/cli-upload.md)

- :material-cloud-download: **Tải xuống từ dòng lệnh**

  Tải đa đoạn có thể tiếp tục, lịch trình thích nghi, dò region, cache theo nội dung.

  [Hướng dẫn tải xuống](guides/downloads.md)

- :material-shield-check: **Chính sách bảo vệ**

  `gft.policy.toml` khai báo: cấm lệnh, trần byte, ép dry-run trước, kiểm soát ghi đè.

  [Chính sách & hàng rào](guides/policy-and-guardrails.md)

- :material-frequently-asked-questions: **FAQ**

  20 câu trả lời ngắn: token, mã lỗi, MCP, daemon, Windows, khôi phục.

  [FAQ](guides/faq.md)

- :material-robot: **Dành cho tác nhân AI**

  Agent Skill (`gft skill`), công cụ MCP, dump toàn văn `llms.txt`.

  [Hướng dẫn MCP](guides/mcp.md)

</div>

!!! warning "Không phải client chính thức"
    `gofile-tool` là dự án độc lập, **không liên kết và không được gofile.io bảo trợ**.
    Content code, thư mục và token trong ví dụ đều là placeholder (`CONTENT_ID`, `FOLDER_ID`) , 
    thay bằng tài nguyên bạn sở hữu hoặc được phép truy cập.

!!! success "Tài liệu song ngữ"
    Dùng **nút chuyển ngôn ngữ** (góc trên bên phải) để qua lại giữa tiếng Anh và
    tiếng Việt trên mọi trang, một site, một switcher, không tách trang Anh/Việt.
    Dành cho máy: [`llms.txt`](llms.txt) ·
    [full dump `llms-full.txt`](https://ifprogod.github.io/gofile-tool/llms-full.txt) ·
    [sitemap](https://ifprogod.github.io/gofile-tool/sitemap.xml).
