"""Ordered phrase substitutions applied after the catalog lookup."""

_SEGMENTS = (
    (
        "; access was denied. Check the account token, permissions, and content ID. "
        "This response does not confirm whether the content ID exists or identify the exact cause",
        "; truy cập bị từ chối. Kiểm tra token, quyền tài khoản và mã nội dung. "
        "Phản hồi này không xác nhận mã nội dung có tồn tại hay nguyên nhân chính xác",
    ),
    (
        "; the service has nothing at that ID. The same answer covers a mistyped or deleted "
        "ID and a folder the expiry policy already emptied — open https://gofile.io/d/CONTENT_ID "
        "to check it by hand, and `gft tree --json` to see what the current token can still reach",
        "; dịch vụ không có nội dung nào ở mã đó. Phản hồi này cũng xuất hiện với mã gõ sai, "
        "nội dung đã bị xóa và thư mục đã bị chính sách hết hạn dọn trống — mở "
        "https://gofile.io/d/CONTENT_ID để kiểm tra thủ công, và dùng `gft tree --json` để xem "
        "token hiện tại còn truy cập được gì",
    ),
    (
        "; the service rejected a value in the request. Compare the payload with `gft schema`, "
        "and fall back to https://gofile.io to perform this one operation in the web UI while "
        "the accepted values are unclear",
        "; dịch vụ từ chối một giá trị trong yêu cầu. Đối chiếu payload với `gft schema`, và tạm "
        "thời thao tác bằng giao diện web tại https://gofile.io trong khi chưa rõ giá trị hợp lệ",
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
    ("Blob cache fill failed", "Không thể ghi blob cache"),
    ("File or directory not found", "Không tìm thấy file hoặc thư mục"),
    ("Filesystem operation failed", "Thao tác filesystem thất bại"),
    ("Refusing to overwrite existing file", "Từ chối ghi đè file có sẵn"),
    ("--value-file does not contain valid JSON", "--value-file không chứa JSON hợp lệ"),
    ("Gofile request failed", "Yêu cầu Gofile thất bại"),
    ("Profile config not found: ", "Không tìm thấy cấu hình profile: "),
    (": JOB_ID required", ": cần JOB_ID"),
    ("(see gft queue list)", "(xem gft queue list)"),
    (
        "mkdir value must be a JSON string folder name",
        "giá trị mkdir phải là tên thư mục JSON dạng string",
    ),
    ("name value must be a JSON string", "giá trị name phải là JSON dạng string"),
    ("(Example:", "(Ví dụ:"),
    ("run 'gft profile init' first", "chạy 'gft profile init' trước"),
    ("Unknown profile ", "Profile không xác định "),
    ("Profile name required", "Cần đặt tên profile"),
    ("; available: ", "; có sẵn: "),
    (
        "--config is only valid with -p/--profile NAME",
        "--config chỉ hợp lệ khi có -p/--profile NAME",
    ),
    (
        "-p/--profile: profile NAME required",
        "-p/--profile: cần tên profile",
    ),
    ("(see gft profile --help)", "(xem gft profile --help)"),
    (", status ", ", trạng thái "),
    ("Unknown command for help: ", "Lệnh không xác định cho help: "),
    ("unrecognized arguments: ", "tham số không được nhận diện: "),
    ("the following arguments are required: ", "thiếu tham số bắt buộc: "),
    (
        "COMMAND is required; run `gft -h` for the full command list "
        "or `gft help COMMAND` for one command",
        "thiếu tham số bắt buộc: COMMAND; chạy `gft -h` để xem toàn bộ danh sách "
        "lệnh hoặc `gft help COMMAND` cho một lệnh",
    ),
    ("; did you mean `gft ", "; phải chăng bạn muốn `gft "),
    ("Invalid duration ", "thời lượng không hợp lệ "),
    ("(use s, m, h, d)", "(dùng s, m, h, d)"),
    ("invalid choice: ", "lựa chọn không hợp lệ: "),
    ("Permission denied", "Không có quyền truy cập"),
    ("Invalid input", "Đầu vào không hợp lệ"),
    ("worker stderr", "stderr của worker"),
)
