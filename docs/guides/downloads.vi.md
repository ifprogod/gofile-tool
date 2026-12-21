# Tải xuống từ dòng lệnh (`0.2.5`)

`gft download` (biệt danh `dl`) kéo các tệp truy cập được về đích cục bộ
**mà không ghi đè âm thầm**: đường dẫn tồn tại khác nội dung sẽ lỗi
`COLLISION`, tệp dở dang được giữ chỗ, và việc công bố là nguyên tử (atomic).

## Dùng cơ bản

```bash
gft download CONTENT_ID -o ./downloads --auth-mode quickjs --json
gft dl CONTENT_ID -o ./downloads -w 16 --segments 8 --token-file ./acc1.token --json
```

## Song song: worker và phân đoạn

| Flag | Ý nghĩa |
| --- | --- |
| `-w` / `--workers` | Số file tải đồng thời mỗi lần chạy (`1..1024`, mặc định `4`) |
| `--segments` | Số đoạn HTTP `Range` song song trên mỗi file (`1..128`, mặc định `1`; chỉ áp dụng cho file `>= 2 MiB`, tối thiểu `1 MiB`/đoạn) |
| `--resume-segments` | Ghi bitmap phân đoạn `.part.gftseg` để lần tải đa đoạn bị ngắt tiếp tục đúng chỗ dừng |
| `--adaptive-schedule` | Giảm độ song song phân đoạn khi thông lượng sụp; phân đoạn lỗi hoặc quá hạn được xếp lại một lần ở cuối hàng |
| `--region-probe` | Dò các host lưu trữ ứng viên của file qua HTTPS lúc bắt đầu transfer và tải từ host độ trễ thấp nhất (chỉ đổi host — không failover giữa chừng) |
| `--adaptive-rate` | Điều pace worker/request theo AIMD chống nghẽn |

```bash
# Tải đa đoạn có thể tiếp tục với lịch trình thích nghi:
gft download CONTENT_ID -o ./downloads --segments 16 --resume-segments \
  --adaptive-schedule --region-probe --auth-mode quickjs --json
```

## Cache theo nội dung (`--use-cache`)

| Flag / thiết đặt | Ý nghĩa |
| --- | --- |
| `--use-cache` | Tái sử dụng blob đã xác minh từ cache cục bộ theo nội dung; tải đã xác minh sẽ lấp cache |
| `--cache-size SIZE` | Trần blob cache với loại LRU (mặc định `5G`, env `GFT_CACHE_MAX_BYTES`) |
| Gốc cache | `$XDG_CACHE_HOME/gofile-tool/blobs` (mặc định `~/.cache/gofile-tool/blobs`) |

```bash
# Phục vụ các lần tải lặp từ cache với trần 10 GiB:
gft download CONTENT_ID -o ./downloads --use-cache --cache-size 10GiB \
  --auth-mode quickjs --json
```

## Tính toàn vẹn & kiểm soát tốc độ

- `--verify` bật hash; `--no-verify` chủ động hạ xuống chỉ kiểm size (đánh
  đổi rủi ro có chủ đích).
- `--limit-rate` / `--rate` chặn tổng byte/giây (`0` = không giới hạn);
  `--adaptive-rate` pace request thay vì trần cứng.

## Lên kế hoạch & bộ lọc

`--include` / `--exclude` (mỗi flag một glob POSIX), `--min-size` / `--max-size`,
`--max-files`, và `-n` / `--dry-run` (chỉ metadata, không chuyển nội dung).
`--refresh-links` thử lại link bị từ chối một lần kèm kiểm tra định danh.

## Xem thêm

- [Quy trình CLI](cli-workflows.md) — pipe, streaming, archive và tham chiếu nhanh.
- [Vận hành & hàng đợi](operations-and-queue.md) — hàng đợi bền (`gft queue`) cho nhiều target.
- [Hợp đồng tự động hóa](../reference/automation_contract.md) — mã thoát, retry và deadline.
