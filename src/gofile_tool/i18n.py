"""User-facing message localization: English default, Vietnamese catalog.

Language is process-global and set once by the CLI (``--lang`` or ``GFT_LANG``).
The Python SDK keeps English unless the caller opts in. Error codes are never
translated; only presentation text is. Unknown strings fall back to English.
"""

import os
import re
from typing import Callable, Optional, Sequence, overload

LANG = "en"
LANGUAGES = ("en", "vi")
# This is a message key describing a credential requirement, not a credential.
NETWORK_AUTH_REQUIRED = "Network tools require an existing GOFILE_TOKEN"
STDIN_AUTH_CONFLICT = (
    "--token-stdin cannot be combined with commands that read payload or batch data "
    "from stdin; use --token-file or GOFILE_TOKEN"
)

# Composite messages that embed dynamic segments are rewritten by rule; constant
# messages use the exact-match catalog below.
_RULES: tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], str]], ...] = (
    (re.compile(r"^(.+) requires (.+)$"), lambda m: f"{m.group(1)} yêu cầu {m.group(2)}"),
    (
        re.compile(r"^(\d+) of (\d+) files failed$"),
        lambda m: f"{m.group(1)}/{m.group(2)} file thất bại",
    ),
)

CATALOG = {
    # --- content / pagination ---
    "Invalid pagination": "Phân trang không hợp lệ",
    "Missing content metadata": "Thiếu metadata nội dung",
    "Content requires a valid password": "Nội dung cần mật khẩu hợp lệ",
    "Content has expired": "Nội dung đã hết hạn",
    "Content is private or otherwise unavailable": "Nội dung riêng tư hoặc không khả dụng",
    "Unknown content type": "Loại nội dung không xác định",
    "Folder nesting exceeds safety limit": "Độ sâu thư mục vượt giới hạn an toàn",
    "Folder cycle or duplicate folder ID": "Thư mục lặp vòng hoặc trùng ID",
    "Expected children mapping": "Kỳ vọng danh sách children",
    "Child has no ID": "Phần tử con thiếu ID",
    "Unknown child type": "Loại phần tử con không xác định",
    "Invalid pagination metadata": "Metadata phân trang không hợp lệ",
    "Empty page contradicts pagination metadata": "Trang rỗng mâu thuẫn với metadata phân trang",
    "Pagination made no progress": "Phân trang không tiến triển",
    "Pagination safety limit exceeded": "Vượt giới hạn an toàn phân trang",
    # --- ownership / management ---
    "An owner token is required; refusing to create a guest for an owner-scoped operation": "Cần token chủ sở hữu; từ chối tạo guest cho thao tác yêu cầu quyền chủ sở hữu",
    "Content IDs are required": "Cần ID nội dung",
    "Delete did not confirm success for every content ID": "Xóa không xác nhận thành công cho mọi ID nội dung",
    "Content ID is required": "Cần ID nội dung",
    "Unknown management operation": "Thao tác quản lý không xác định",
    "Unsupported content attribute": "Thuộc tính nội dung không được hỗ trợ",
    "Direct-link options must be a JSON object": "Tùy chọn direct-link phải là object JSON",
    "Management operation contains a failed item": "Thao tác quản lý chứa phần tử thất bại",
    # --- client configuration ---
    "Automatic Tor management was removed. Supply an explicit --proxy instead.": "Quản lý Tor tự động đã bị gỡ bỏ. Hãy cung cấp --proxy tường minh.",
    "Timeout and deadline must be numeric": "Timeout và deadline phải là số",
    "retries must be an integer": "retries phải là số nguyên",
    "Timeout and deadline must be finite": "Timeout và deadline phải hữu hạn",
    "Timeout/deadline must be positive; retries must be 0..10": "Timeout/deadline phải dương; retries phải trong 0..10",
    "auth_mode must be browser or api": "auth_mode phải là browser hoặc api",
    "Malformed proxy URL": "URL proxy sai định dạng",
    "Invalid proxy URL; explicit host and port are required": "URL proxy không hợp lệ; cần host và port tường minh",
    "Bandwidth rate must be finite and non-negative": "Tốc độ băng thông phải hữu hạn và không âm",
    "Language must be 'en' or 'vi'": "Ngôn ngữ phải là 'en' hoặc 'vi'",
    # --- transfer control ---
    "Transfer cancelled": "Đã hủy truyền tải",
    "Operation deadline exceeded": "Vượt thời hạn thao tác",
    "Retry wait exceeds operation deadline": "Thời gian chờ retry vượt thời hạn thao tác",
    "Network request failed": "Yêu cầu mạng thất bại",
    "Bandwidth wait exceeded deadline": "Chờ băng thông vượt thời hạn",
    "Guest account creation failed; an account may have been created. No automatic replay was attempted.": "Tạo tài khoản guest thất bại; tài khoản có thể đã được tạo. Không tự động thử lại.",
    "Guest response has no account token; an account may have been created": "Phản hồi guest không có token; tài khoản có thể đã được tạo",
    "Browser token provider timed out": "Trình cung cấp token trình duyệt hết thời gian chờ",
    "Browser token provider unavailable. Install gofile-tool[browser] and run "
    "`python -m playwright install chromium`; on Linux, install system dependencies with "
    "`python -m playwright install-deps chromium` (may need administrator privileges). "
    "Check Chromium sandbox support; only in an isolated container, explicitly opt in to --browser-no-sandbox. "
    "The website generator may also have changed.": "Trình cung cấp token trình duyệt không khả dụng. Cài 'gofile-tool[browser]' và chạy "
    "`python -m playwright install chromium`; trên Linux, cài đặt thư viện hệ thống bằng "
    "`python -m playwright install-deps chromium` (có thể cần quyền quản trị). "
    "Kiểm tra hỗ trợ Chromium sandbox; chỉ trong container cách ly mới dùng --browser-no-sandbox. "
    "Trình tạo token của website cũng có thể đã thay đổi.",
    # --- CLI commands ---
    "Some batch jobs failed": "Một số job batch thất bại",
    "Recursive upload does not publish parent folders": "Upload đệ quy không publish thư mục cha",
    "Upload job stopped; inspect journal before resuming": "Job upload dừng; kiểm tra journal trước khi resume",
    "Upload selection/job options require --recursive or --dry-run": "Tùy chọn lọc/job upload cần --recursive hoặc --dry-run",
    "Guest upload requires --export-token FILE to preserve management credentials": "Upload guest cần --export-token FILE để giữ credential quản lý",
    "Upload completed, but publishing failed": "Upload xong nhưng publish thất bại",
    "Delete requires --yes; only delete content you own": "Xóa cần --yes; chỉ xóa nội dung thuộc quyền của bạn",
    "Unsupported command": "Lệnh không được hỗ trợ",
    "Choose completion shell: bash, zsh, fish": "Chọn shell cho completion: bash, zsh, fish",
    "GFT does not manage external Tor processes": "GFT không quản lý tiến trình Tor bên ngoài",
    "A target is required": "Cần một target",
    "workers must be 1..32": "workers phải trong 1..32",
    "Password environment variable is not set": "Biến môi trường mật khẩu chưa được đặt",
    "Operation cancelled": "Thao tác đã bị hủy",
    "Unexpected internal error": "Lỗi nội bộ không mong đợi",
    "SHA-256 does not match": "SHA-256 không khớp",
    "Destructive management operation requires --yes": "Thao tác quản lý phá hủy cần --yes",
    "Use either --value or --value-file, not both": "Chỉ dùng một trong --value hoặc --value-file",
    "Use only one of --token-file, --token-pool, or --token-keyring": "Chỉ dùng một trong --token-file, --token-pool hoặc --token-keyring",
    "Manifest root must be a JSON object": "Gốc manifest phải là object JSON",
    "Webhook URL must not embed credentials": "URL webhook không được nhúng thông tin xác thực",
    "Webhook delivery request failed": "Gửi yêu cầu webhook thất bại",
    "Batch line exceeds 2048 characters": "Dòng batch vượt quá 2048 ký tự",
    "Batch exceeds 1000 targets": "Batch vượt quá 1000 target",
    "Batch contains no targets": "Batch không có target nào",
    "deadline must be positive": "deadline phải dương",
    "deadline must be finite": "deadline phải hữu hạn",
    "Worker exited without a valid result": "Worker thoát mà không có kết quả hợp lệ",
    "Hard CLI deadline reached; process-tree termination may be incomplete. Check exported credentials "
    "before retrying mutations.": "Đã chạm thời hạn CLI; có thể chưa kết thúc toàn bộ cây tiến trình. Kiểm tra credential đã "
    "export trước khi thử lại các thao tác ghi.",
    "Cancelled; process-tree termination may be incomplete": "Đã hủy; có thể chưa kết thúc toàn bộ cây tiến trình",
    "Unable to start command worker": "Không thể khởi chạy worker lệnh",
    "Use `gft help COMMAND` with exactly one command": "Hãy dùng `gft help COMMAND` với đúng một lệnh",
    # --- paths / filesystem policy ---
    "Another process is writing this destination": "Tiến trình khác đang ghi vào đích này",
    "A content code or Gofile URL is required": "Cần mã nội dung hoặc URL Gofile",
    "Malformed Gofile URL": "URL Gofile sai định dạng",
    "Expected an HTTPS gofile.io/d/<code> URL": "Cần URL HTTPS dạng gofile.io/d/<code>",
    "Invalid Gofile URL path": "Đường dẫn URL Gofile không hợp lệ",
    "Invalid content code": "Mã nội dung không hợp lệ",
    "Unsafe filename or folder component": "Tên file/thư mục không an toàn",
    "Token export must not be a symlink": "File token xuất ra không được là liên kết tượng trưng",
    "Token export must be a regular file": "File token xuất ra phải là file thông thường",
    "Invalid folder components": "Thành phần thư mục không hợp lệ",
    "Symlink output paths are not allowed": "Không cho phép đường dẫn output là symlink",
    "Output escapes download directory": "Output thoát khỏi thư mục tải xuống",
    "Symlink partial files are not allowed": "Không cho phép file partial là symlink",
    "Missing download URL": "Thiếu URL tải xuống",
    "Malformed download URL": "URL tải xuống sai định dạng",
    "Download URL must be an HTTPS Gofile subdomain": "URL tải xuống phải là HTTPS Gofile subdomain",
    "Source symlinks are not allowed": "Không cho phép nguồn là symlink",
    "Upload source must be a regular file": "Nguồn upload phải là file thường",
    "Cannot safely open upload source": "Không thể mở nguồn upload một cách an toàn",
    "Upload source changed; remote completion may be unknown": "Nguồn upload đã thay đổi; hoàn tất phía xa có thể không xác định",
    "Download directory must be owned by this user and not group/world writable": "Thư mục tải phải thuộc sở hữu của user này và không được group/world ghi",
    "Symlink leaf rejected": "Từ chối leaf là symlink",
    "Symlink or unsafe path rejected": "Từ chối symlink hoặc đường dẫn không an toàn",
    "Only regular, non-hardlinked output files are allowed": "Chỉ cho phép file output thường, không hardlink",
    "Destination appeared during download": "Đích xuất hiện trong khi tải xuống",
    "Symlink paths are not permitted": "Không cho phép đường dẫn qua symlink",
    "Path is outside the configured root": "Đường dẫn nằm ngoài root đã cấu hình",
    "A dedicated existing directory is required": "Cần một thư mục chuyên dụng đã tồn tại",
    "Cannot write download output": "Không thể ghi output tải xuống",
    # --- journals / jobs ---
    "No job journal found": "Không tìm thấy journal của job",
    "Journal exceeds size limit": "Journal vượt giới hạn kích thước",
    "Invalid job snapshot": "Ảnh chụp job không hợp lệ",
    "Job journal exceeds size limit": "Journal job vượt giới hạn kích thước",
    "Job journal is corrupt": "Journal job bị hỏng",
    "Invalid or unsupported job journal": "Journal job không hợp lệ hoặc không được hỗ trợ",
    "An existing --job-dir is required": "Cần --job-dir đã tồn tại",
    # --- MCP policy ---
    NETWORK_AUTH_REQUIRED: "Các công cụ mạng cần GOFILE_TOKEN đã có sẵn",
    "Downloads require explicit network permission": "Tải xuống cần quyền mạng tường minh",
    "Output subdirectory must already exist": "Thư mục con output phải đã tồn tại",
    "Inspect output before retrying": "Kiểm tra output trước khi thử lại",
    # --- download ---
    "workers must be between 1 and 32": "workers phải trong khoảng 1..32",
    "Download filenames collide": "Tên file tải xuống va chạm",
    "Content is in cold storage; GFT will not bypass service access requirements": "Nội dung đang lưu trữ lạnh; GFT sẽ không vượt yêu cầu truy cập của dịch vụ",
    "File access denied": "Truy cập file bị từ chối",
    "Missing or invalid file size": "Thiếu hoặc sai kích thước file",
    "Server supplied malformed MD5; use --no-verify only if you accept size-only verification": "Server trả MD5 sai định dạng; chỉ dùng --no-verify nếu chấp nhận chỉ kiểm tra kích thước",
    "Existing destination differs; move it or choose another output directory": "Đích hiện có khác với dự kiến; di chuyển nó hoặc chọn thư mục output khác",
    "Too many download redirects": "Quá nhiều chuyển hướng tải xuống",
    "Invalid range; local partial reset": "Phạm vi không hợp lệ; reset file partial cục bộ",
    "Download denied": "Tải xuống bị từ chối",
    "Invalid Content-Range": "Content-Range không hợp lệ",
    "Unexpected compressed transfer": "Truyền tải bị nén không mong đợi",
    "Response exceeds advertised size": "Phản hồi vượt kích thước công bố",
    "Size or checksum verification failed": "Kiểm tra kích thước hoặc checksum thất bại",
    "Download connection failed": "Kết nối tải xuống thất bại",
    "File validation failed": "Kiểm tra file thất bại",
    "Server supplied no MD5; only size verified": "Server không có MD5; chỉ kiểm tra kích thước",
    # --- planning / selection ---
    "Invalid size or file-count limits": "Giới hạn kích thước hoặc số file không hợp lệ",
    "File metadata contains an invalid size": "Metadata file chứa kích thước không hợp lệ",
    "Selection exceeds --max-files": "Lựa chọn vượt --max-files",
    "Refreshed content is not accessible": "Nội dung sau refresh không truy cập được",
    "Refreshed link does not identify the original file": "Link sau refresh không xác định đúng file gốc",
    "Invalid upload planning limits or source": "Giới hạn lập kế hoạch upload hoặc nguồn không hợp lệ",
    "Upload plans do not follow symlinks": "Kế hoạch upload không theo symlink",
    "Directory planning requires --recursive": "Lập kế hoạch thư mục cần --recursive",
    "Upload scan exceeds depth limit": "Quét upload vượt giới hạn độ sâu",
    "Upload scan exceeds entry limit": "Quét upload vượt giới hạn số mục",
    "Upload source contains a special file": "Nguồn upload chứa file đặc biệt",
    "Cannot inspect upload source": "Không thể kiểm tra nguồn upload",
    # --- upload / upload jobs ---
    "Token file must not be a symlink": "File token không được là symlink",
    "Token file must be a regular file": "File token phải là file thông thường",
    "Token file must not be accessible to group or others": "File token không được cấp quyền cho group hoặc người khác",
    "Token file is too large": "File token quá lớn",
    "Invalid token file content": "Nội dung file token không hợp lệ",
    "guest and login do not accept a target": "guest và login không nhận target",
    "guest and login require --export-token FILE": "guest và login cần --export-token FILE",
    "Use either --token or --token-file, not both": "Chỉ dùng một trong --token hoặc --token-file",
    "guest creates a new account; do not pass a token": "guest tạo tài khoản mới; không truyền token",
    "login requires an account token": "login cần account token",
    "login needs a terminal or GOFILE_TOKEN/--token-file": "login cần terminal hoặc GOFILE_TOKEN/--token-file",
    "Unable to read a hidden token": "Không thể nhập token ở chế độ ẩn",
    "Invalid account token": "Account token không hợp lệ",
    "Gofile account API token (hidden): ": "Account API token Gofile (nhập ẩn): ",
    "Upload source must be a file": "Nguồn upload phải là một file",
    "Source no longer matches upload plan": "Nguồn không còn khớp kế hoạch upload",
    "Upload failed; completion is unknown. No automatic replay was attempted.": "Upload thất bại; không rõ đã hoàn tất hay chưa. Không tự động chạy lại.",
    "Source content changed during upload": "Nội dung nguồn thay đổi trong khi upload",
    "Upload response has no content ID": "Phản hồi upload không có ID nội dung",
    "Uploaded metadata does not match source; remote file may exist": "Metadata đã upload không khớp nguồn; file phía xa có thể đã tồn tại",
    "A destination folder ID is required for recursive upload (--folder-id)": "Upload đệ quy cần ID thư mục đích (--folder-id)",
    "Directory upload requires a source directory and --job-dir": "Upload thư mục cần thư mục nguồn và --job-dir",
    "Job directory must be outside the upload source": "Thư mục job phải nằm ngoài nguồn upload",
    "A durable upload job is limited to 10000 files": "Job upload bền vững giới hạn 10000 file",
    "Job source, content, account or destination changed": "Nguồn, nội dung, tài khoản hoặc đích của job đã thay đổi",
    "Job directory ledger is invalid": "Sổ cái thư mục của job không hợp lệ",
    "Uncertain mutation requires manual reconciliation; no replay": "Thao tác ghi không chắc chắn cần xử lý thủ công; không chạy lại",
    "Job file ledger is invalid": "Sổ cái file của job không hợp lệ",
    "Job already exists; use --resume or a new directory": "Job đã tồn tại; dùng --resume hoặc thư mục mới",
    "Upload destination must be a folder": "Đích upload phải là thư mục",
    "Folder creation response is malformed": "Phản hồi tạo thư mục sai định dạng",
    "Folder creation response has no ID": "Phản hồi tạo thư mục không có ID",
    "Job file history is invalid": "Lịch sử file của job không hợp lệ",
    "Completed remote file no longer verifies": "File phía xa đã hoàn tất không còn kiểm chứng được",
    "Unknown job file state": "Trạng thái file của job không xác định",
    "Remote upload not verified; reconciliation required": "Upload phía xa chưa được kiểm chứng; cần đối soát",
    "Job persistence failed; completion may be unknown": "Lưu job thất bại; không rõ đã hoàn tất hay chưa",
    # --- transport message parts ---
    "Gofile request failed": "Yêu cầu Gofile thất bại",
    "status": "trạng thái",
    "; access was denied. Check the account token, permissions, and content ID. "
    "This response does not confirm whether the content ID exists or identify the exact cause": "; truy cập bị từ chối. Kiểm tra token, quyền tài khoản và mã nội dung. "
    "Phản hồi này không xác nhận mã nội dung có tồn tại hay nguyên nhân chính xác",
    "; the service reports an account-tier restriction for this operation": "; dịch vụ báo thao tác này bị giới hạn theo cấp tài khoản",
    "; the service requires a different account tier for this operation"
    " (server-side gate, not a local configuration problem)": "; dịch vụ yêu cầu gói tài khoản khác cho thao tác này"
    " (hàng rào phía máy chủ, không phải lỗi cấu hình cục bộ)",
    # --- engine message parts (composed with dynamic segments) ---
    "Refusing to overwrite existing file": "Từ chối ghi đè file có sẵn",
    "--export-token files are create-only; remove it, choose another path,"
    " or pass --force to overwrite": "File --export-token là create-only; hãy xóa nó, chọn đường dẫn khác,"
    " hoặc dùng --force để ghi đè",
    "File or directory not found": "Không tìm thấy file hoặc thư mục",
    "Permission denied": "Không có quyền truy cập",
    "Expected a file but found a directory": "Cần một file nhưng nhận được thư mục",
    "Filesystem operation failed": "Thao tác filesystem thất bại",
    "Invalid input": "Đầu vào không hợp lệ",
    "--value-file does not contain valid JSON": "--value-file không chứa JSON hợp lệ",
    # --- warnings ---
    "Could not close token export file; inspect the export directory": (
        "Không thể đóng file xuất token; hãy kiểm tra thư mục xuất"
    ),
    "Token export close failed; command may already have completed": (
        "Không thể đóng file xuất token; lệnh có thể đã hoàn tất"
    ),
    "Could not remove an unused token export file; inspect the export directory": "Không thể xóa file token không dùng; hãy kiểm tra thư mục xuất",
    "Chromium sandbox explicitly disabled; use an isolated, unprivileged container": "Đã tắt tường minh Chromium sandbox; chỉ dùng trong container cách ly, không đặc quyền",
    "--export-token is ignored with upload --dry-run; planning mints no credentials": "--export-token bị bỏ qua với upload --dry-run; lập kế hoạch không tạo credential",
    "worker stderr": "stderr của worker",
    "Worker stderr omitted to prevent sensitive data exposure": "Đã ẩn stderr của worker để tránh lộ dữ liệu nhạy cảm",
    "Links may expire; cookies and service access rules still apply": "Link có thể hết hạn; cookie và quy tắc truy cập của dịch vụ vẫn áp dụng",
    # --- 0.2.3 upgraded limits, auth, sync, archive, stream, dedup, clone & skill ---
    "Timeout/deadline must be positive; retries must be 0..100": "Timeout/deadline phải dương; retries phải trong khoảng 0..100",
    "auth_mode must be browser, quickjs, auto or api": "auth_mode phải là browser, quickjs, auto hoặc api",
    "workers must be 1..1024": "workers phải trong khoảng 1..1024",
    "segments must be 1..128": "segments phải trong khoảng 1..128",
    "upload-workers must be 1..256": "upload-workers phải trong khoảng 1..256",
    "Batch line exceeds 8192 characters": "Dòng trong batch vượt quá 8192 ký tự",
    "Batch exceeds 1000000 targets": "Batch vượt quá 1000000 target",
    "A durable upload job is limited to 10000000 files": "Job upload bền vững giới hạn 10000000 file",
    "Unknown upload region": "Vùng upload không hợp lệ",
    "QuickJS website token generation requires the optional quickjs dependency: python -m pip install 'gofile-tool[quickjs]'": "Tạo websiteToken bằng QuickJS cần cài thêm tùy chọn quickjs: python -m pip install 'gofile-tool[quickjs]'",
    "Could not generate websiteToken via QuickJS; retry or use --auth-mode browser": "Không thể tạo websiteToken bằng QuickJS; hãy thử lại hoặc dùng --auth-mode browser",
    "Client-side encryption requires the optional cryptography dependency: python -m pip install 'gofile-tool[crypto]'": "Mã hóa phía client cần cài thêm tùy chọn cryptography: python -m pip install 'gofile-tool[crypto]'",
    STDIN_AUTH_CONFLICT: (
        "--token-stdin không thể dùng chung với lệnh đọc dữ liệu từ stdin; hãy dùng --token-file hoặc GOFILE_TOKEN"
    ),
    "stream-upload requires --name FILENAME": "stream-upload yêu cầu --name FILENAME",
    "Guest stream-upload requires --export-token FILE to preserve management credentials": "Guest stream-upload cần --export-token FILE để lưu token quản trị",
    "Guest archive-upload requires --export-token FILE to preserve management credentials": "Guest archive-upload cần --export-token FILE để lưu token quản trị",
    "sync requires --folder-id FOLDER_ID": "sync yêu cầu --folder-id FOLDER_ID",
    "sync --mirror deletes remote orphans and requires --yes": "sync --mirror sẽ xóa file dư phía xa và yêu cầu --yes",
    "dedup --apply deletes duplicate remote files and requires --yes": "dedup --apply sẽ xóa các file trùng phía xa và yêu cầu --yes",
    "Deduplication target must be a folder": "Đích dedup phải là một thư mục",
    "clone requires --destination FOLDER_ID": "clone yêu cầu --destination FOLDER_ID",
    "Unable to resolve content UUID for server-side clone": "Không thể phân giải UUID nội dung để clone phía máy chủ",
    "Token pool contains no usable tokens": "Token pool không chứa token hợp lệ nào",
    "Experimental Gofile endpoint: /contents/restore returned HTTP 404 in live service audits": "Endpoint thử nghiệm của Gofile: /contents/restore từng trả về HTTP 404 khi kiểm thử dịch vụ thực",
    "Experimental Gofile endpoint: /contents/recycle returned HTTP 400 in live service audits": "Endpoint thử nghiệm của Gofile: /contents/recycle từng trả về HTTP 400 khi kiểm thử dịch vụ thực",
}


def set_language(lang: str) -> None:
    """Set the process-global message language; validated against LANGUAGES."""
    global LANG
    if lang not in LANGUAGES:
        from gofile_tool.errors import GofileError

        raise GofileError("INVALID_INPUT", "Language must be 'en' or 'vi'")
    LANG = lang


def configure_from_argv(argv: Optional[Sequence[str]]) -> None:
    """Apply --lang or GFT_LANG before argument parsing so early CLI errors localize."""
    chosen: Optional[str] = None
    if argv is not None:
        items = list(argv)
        for index, argument in enumerate(items):
            if argument == "--lang" and index + 1 < len(items):
                chosen = items[index + 1]
            elif argument.startswith("--lang="):
                chosen = argument.split("=", 1)[1]
    set_language(chosen or os.environ.get("GFT_LANG") or "en")


# Messages composed around dynamic segments (paths, counts) are localized by
# replacing their known English segments; longest segments come first.
_SEGMENTS = (
    (
        "; access was denied. Check the account token, permissions, and content ID. "
        "This response does not confirm whether the content ID exists or identify the exact cause",
        "; truy cập bị từ chối. Kiểm tra token, quyền tài khoản và mã nội dung. "
        "Phản hồi này không xác nhận mã nội dung có tồn tại hay nguyên nhân chính xác",
    ),
    (
        "; the service reports an account-tier restriction for this operation",
        "; dịch vụ báo thao tác này bị giới hạn theo cấp tài khoản",
    ),
    (
        "--export-token files are create-only; remove it, choose another path,"
        " or pass --force to overwrite",
        "File --export-token là create-only; hãy xóa nó, chọn đường dẫn khác,"
        " hoặc dùng --force để ghi đè",
    ),
    (
        "; the service requires a different account tier for this operation"
        " (server-side gate, not a local configuration problem)",
        "; dịch vụ yêu cầu gói tài khoản khác cho thao tác này"
        " (hàng rào phía máy chủ, không phải lỗi cấu hình cục bộ)",
    ),
    ("Expected a file but found a directory", "Cần một file nhưng nhận được thư mục"),
    ("File or directory not found", "Không tìm thấy file hoặc thư mục"),
    ("Filesystem operation failed", "Thao tác filesystem thất bại"),
    ("Refusing to overwrite existing file", "Từ chối ghi đè file có sẵn"),
    ("--value-file does not contain valid JSON", "--value-file không chứa JSON hợp lệ"),
    ("Gofile request failed", "Yêu cầu Gofile thất bại"),
    (", status ", ", trạng thái "),
    ("Unknown command for help: ", "Lệnh không xác định cho help: "),
    ("unrecognized arguments: ", "tham số không được nhận diện: "),
    ("the following arguments are required: ", "thiếu tham số bắt buộc: "),
    ("invalid choice: ", "lựa chọn không hợp lệ: "),
    ("Permission denied", "Không có quyền truy cập"),
    ("Invalid input", "Đầu vào không hợp lệ"),
    ("worker stderr", "stderr của worker"),
)


@overload
def translate(text: str) -> str: ...


@overload
def translate(text: object) -> object: ...


def translate(text: object) -> object:
    """Translate presentation text; codes, identifiers and unknown text pass through."""
    if LANG == "en" or not isinstance(text, str) or not text:
        return text
    hit = CATALOG.get(text)
    if hit is not None:
        return hit
    for pattern, build in _RULES:
        match = pattern.match(text)
        if match:
            return build(match)
    for english, localized in _SEGMENTS:
        if english in text:
            text = text.replace(english, localized)
    return text
