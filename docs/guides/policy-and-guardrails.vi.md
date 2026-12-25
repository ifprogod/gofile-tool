# Chính sách & hàng rào an toàn (`gft.policy.toml`) (`0.2.6`)

Hàng rào an toàn khai báo chạy **trước mọi lệnh** — cục bộ hay mạng — tại một
điểm chặn duy nhất của bộ điều phối. Tệp chính sách có thể cấm lệnh, giới hạn
tổng byte mà một lần chạy được phép lên kế hoạch, ép lệnh phá hoại chỉ chạy
`--dry-run`, và cấm ghi đè bằng `--force`. Không có tệp thì không có hàng rào;
tệp tồn tại nhưng hỏng **thất bại khép kín** (fail closed).

## Thứ tự tìm tệp

1. `--policy FILE` (dùng chung cho mọi lệnh)
2. `$XDG_CONFIG_HOME/gofile-tool/gft.policy.toml` (mặc định `~/.config/gofile-tool/gft.policy.toml`)
3. `./gft.policy.toml` trong thư mục làm việc hiện tại

Tệp thiếu không phải lỗi. Đường dẫn `--policy` truyền tường minh mà không tồn
tại thì là `INVALID_INPUT`.

## Khóa (tất cả tùy chọn; khóa lạ bị từ chối)

| Khóa | Kiểu | Hiệu lực |
| --- | --- | --- |
| `deny` | danh sách tên lệnh | Chạy bất kỳ lệnh nào trong danh sách sẽ ném `POLICY_DENIED` (exit `3`). Tên được đối chiếu với từ vựng lệnh thật, nên lỗi chính tả (`delte`) bị chặn lúc nạp tệp thay vì âm thầm không bao giờ kích hoạt. |
| `max_bytes_per_run` | số byte nguyên | Một ngân sách byte tổng hợp cho mỗi lần chạy. Upload, transfer (cả hai chiều, gồm transfer ngoài), pack (metadata + dữ liệu) và đếm chỉ mục archive dùng chung một trần; vượt trần thì ném `POLICY_DENIED` (exit `3`). |
| `require_dry_run_first` | danh sách tên lệnh | Các lệnh đó chỉ được chạy với `--dry-run` dưới chính sách này; chạy thật sẽ ném `POLICY_DENIED` (exit `3`). |
| `allow_overwrite` | boolean (mặc định `true`) | Khi `false`, `--force` định ghi đè dữ liệu tồn tại sẽ ném `POLICY_DENIED` (exit `3`). |

```toml
# team.policy.toml — ví dụ hàng rào cho runner dùng chung
deny = ["empty-recycle"]
max_bytes_per_run = 50_000_000_000   # 50 GB byte kế hoạch mỗi lần chạy
require_dry_run_first = ["archive-extract"]
allow_overwrite = false
```

```bash
# Lên kế hoạch trước — luôn an toàn dưới mọi chính sách:
gft upload ./dataset --folder-id FOLDER_ID --policy ./team.policy.toml --dry-run --json

# Cùng lệnh không có --dry-run sẽ bị từ chối khi chính sách liệt kê nó:
gft archive-extract FOLDER_ID -o ./restored --policy ./team.policy.toml --json
```

## Thực thi, mã thoát và vượt quyền

- `enforce_policy()` chạy tại điểm chặn duy nhất **trước** mọi lệnh thực thi;
  ngân sách byte được kiểm lại trong lúc transfer đang chạy.
- `POLICY_DENIED` quy về **exit `3`**, cùng lớp với `ACCESS_DENIED` / `NOT_FOUND`.
- `GFT_POLICY_BYPASS=1` bỏ qua thực thi và ghi lại lần vượt quyền vào nhật ký
  kiểm soát của control plane (xem hợp đồng tự động hóa).
- Máy chủ MCP hiển thị chính sách đang áp dụng (ví dụ `allow_overwrite`) dưới
  dạng resource để agent thích nghi trước khi hành động.

## Xem thêm

- [Hợp đồng tự động hóa](../reference/automation-contract.md) — mã thoát, nhật ký kiểm toán, kế toán vượt quyền.
- [Vận hành & hàng đợi](operations-and-queue.md) — chạy lệnh có hàng rào không người giám sát.
- [Xử lý sự cố](troubleshooting.md) — giải mã `POLICY_DENIED`.
