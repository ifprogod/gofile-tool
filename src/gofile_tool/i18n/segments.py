"""Ordered phrase substitutions applied after the catalog lookup."""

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
