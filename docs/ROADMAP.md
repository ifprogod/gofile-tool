# Roadmap

> **English summary.** This roadmap describes the direction of `gofile-tool` after `0.2.4`: what is planned, what is
> deliberately out of scope, and how to propose a change. It is a statement of direction, not a schedule, no item is
> promised for a specific release.

Tài liệu này mô tả hướng phát triển của `gofile-tool` sau `0.2.4`. Đây là **định hướng, không phải lịch cam kết**:
thứ tự có thể thay đổi và một số mục có thể bị loại bỏ. Mọi đề xuất đều được xem xét qua
[issue](https://github.com/ifprogod/gofile-tool/issues/new/choose).

> **Caveat ngày tháng (`2026-12-04`):** tài liệu ghi release/state `2026-12-14` và hoạt động `2026-12-15`, tức là ở tương lai so với ngày audit. Những mục này chưa được xác minh và không được xem là release, đăng ký hoặc kiểm chứng đã xảy ra.

## Trạng thái hiện tại, `0.2.4` (ngày ghi trong tài liệu: 2026-12-14; chưa xác minh tại audit)

- CLI `gft` với `62` lệnh, Python SDK v3, MCP server (`gft-mcp`, tối đa 10 công cụ và 1 resource) và Agent Skill chính thức.
- Hỗ trợ Linux và macOS; Python `3.9+` (MCP cần `3.10+`).
- Đã phát hành trên PyPI: `0.1.0` → `0.2.0` → `0.2.1` → `0.2.2` → `0.2.3` → `0.2.4`.

## Ưu tiên 1, Phát hành và độ tin cậy

| Việc | Trạng thái | Ghi chú |
|---|---|---|
| Phát hành qua PyPI Trusted Publishing kèm provenance | Đã đăng ký (2026-12-15) | Publisher trên PyPI: owner `ifprogod`, repository `gofile-tool`, workflow `release.yml`, environment `pypi`. Bản phát hành kế tiếp sẽ qua OIDC, không dùng API token |
| Commit của maintainer hiển thị **Verified** | Xong (2026-12-15) | Khóa SSH đã được thêm dưới dạng **Signing Key**; các commit `6810fd0`, `18f5a06` và `4d9d899` hiện Verified |
| Xác nhận hiển thị của issue forms khi đăng nhập | Đang chờ | Schema đã hợp lệ; cần kiểm tra trên trình duyệt |
| Sửa lỗi upload dưới symlink hệ thống trên macOS | Đã sửa | Sẽ có trong bản phát hành kế tiếp |
| Bản phát hành kế tiếp (`0.2.5`) | Chưa phát hành | Gồm bản sửa lỗi symlink trên macOS, README và mô tả PyPI mới, tên tác giả `hieu`; là lần đầu phát hành qua Trusted Publishing |
| `gft-mcp --version` | Xong — [#1](https://github.com/ifprogod/gofile-tool/issues/1) đã đóng | Cờ `--version` in `gft-mcp {version}` (`integrations/mcp/launcher.py`) |
| `tools/quality/reproducible_sdist.py` chạy được khi thiếu hard link | Xong — [#2](https://github.com/ifprogod/gofile-tool/issues/2) đã đóng | Fallback tạo file exclusive (`O_EXCL`) khi hệ thống cấm hard link |

## Ưu tiên 2, Tài liệu và cộng đồng

- **Bản dịch tiếng Anh cho năm hướng dẫn:** hoàn tất — `installation`
  ([#3](https://github.com/ifprogod/gofile-tool/issues/3) đã đóng), `troubleshooting`
  ([#4](https://github.com/ifprogod/gofile-tool/issues/4) đã đóng), `mcp`, `python-sdk` và
  `gofile-api-compatibility` đều có bản `.en.md` song song.
- **Thêm "good first issue"** cho các việc nhỏ, có tiêu chí nghiệm thu rõ ràng; xem [CONTRIBUTING](https://github.com/ifprogod/gofile-tool/blob/main/CONTRIBUTING.md).
- **Cập nhật ảnh chụp hệ sinh thái** trong [danh sách dự án Gofile](ecosystem/gofile-projects.md) khi có thay đổi lớn.

## Ưu tiên 3, Tính năng

- **Windows native.** Mã nguồn dùng descriptor POSIX (`dir_fd`, `os.pwrite`, `os.fchmod`) nên chưa chạy được trên
  Windows. Cần một đợt rà soát khả thi trước khi hứa hẹn; cho tới lúc đó, Windows chỉ được hỗ trợ qua container hoặc WSL.
- **Cổng cục bộ `gft serve` (HTTP 206 / WebDAV / S3).** Tiếp tục làm ổn định và bổ sung kiểm thử với các client thực tế.
- **i18n.** Hiện có tiếng Việt và tiếng Anh; các ngôn ngữ khác chỉ được thêm khi có người bảo trì.
- **Docker image chính thức.** Đang cân nhắc xuất bản image trên GitHub Container Registry; hiện tại `Dockerfile`
  được kiểm chứng trong CI và người dùng tự build.

## Không nằm trong kế hoạch

- **Vượt giới hạn của Gofile.** Không có chế độ bypass, không dò mật khẩu, không khai thác lỗ hổng, không dùng
  endpoint chưa công bố. Công cụ chỉ làm những gì tài khoản của bạn được phép.
- **Daemon chạy ngầm.** `sync`, `queue drain` và `check` chạy tường minh theo lệnh hoặc bộ lập lịch của hệ thống.
- **Công cụ xóa hoặc công khai nội dung qua MCP.** MCP chỉ cung cấp công cụ đọc, tải có giới hạn và upload vào thư mục
  do operator chỉ định.

## Cách đề xuất thay đổi

1. Mở issue bằng [mẫu phù hợp](https://github.com/ifprogod/gofile-tool/issues/new/choose) và mô tả bài toán trước khi
   mô tả giải pháp.
2. Với thay đổi lớn (CLI, định dạng file, giao thức MCP), hãy thảo luận trong issue trước khi viết mã.
3. Đọc [CONTRIBUTING](https://github.com/ifprogod/gofile-tool/blob/main/CONTRIBUTING.md) để biết cách chạy cổng kiểm chất lượng và [CHANGELOG](https://github.com/ifprogod/gofile-tool/blob/main/CHANGELOG.md) để
   xem những gì đã thay đổi.
