# Tải lên Gofile từ dòng lệnh (`0.2.8`)

`gft upload` là cách không tương tác để đẩy file và thư mục lên [gofile.io](https://gofile.io) từ shell, cron job hay CI pipeline: JSON ổn định trên stdout, mã thoát có tài liệu, journal chống đứt quãng, và không cần trình duyệt.

- Danh mục cờ đầy đủ: [Tham chiếu CLI](../reference/cli.md) · [Catalog cờ sinh tự động](../reference/cli-options.md).
- Hướng dẫn này mô tả phiên bản **`0.2.8`**. Không ví dụ nào truyền token thô trên dòng lệnh.

## 1. Cài đặt và xác thực trong một phút

```bash
python -m pip install --upgrade 'gofile-tool[quickjs,crypto]'
gft --version
gft doctor --local --json
```

Upload cần token owner hoặc guest. Export một lần rồi dùng lại file token (chế độ `0600`):

```bash
gft guest --export-token ./acc1.token --json
```

`--auth-mode quickjs` (extra `[quickjs]`) sinh website token ngay trong tiến trình khoảng `80 ms` không cần trình duyệt; `--auth-mode api` bỏ qua website token hoàn toàn. Chi tiết `AUTH_REQUIRED` nằm trong [hướng dẫn xử lý sự cố](troubleshooting.md).

## 2. Upload đầu tiên: một file, JSON ra stdout

```bash
gft upload ./photo.jpg --folder-id FOLDER_ID --json
```

Phong bì JSON giống mọi lệnh khác (`schema_version`, `ok`, `command`, `data` hoặc `error`, xem [automation contract](../reference/automation-contract.md)). Payload `data` mang `file_id`, `size`, `md5`, `sha256` và `verified_remote`, để script ghi lại chính xác cái gì đã lên mà không phải đọc văn bản.

Dùng `gft help upload` để liệt kê mọi cờ ngoại tuyến; `gft examples upload` in một ví dụ chạy được ngay.

## 3. Thư mục, song song và vùng upload gần nhất

```bash
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --upload-workers 8 --upload-region fastest --json
```

- `--recursive` quét cây thư mục cục bộ và **bắt buộc `--job-dir`** (journal chống đứt — xem mục 4); `--upload-workers 1..256` upload song song theo file.
- `--upload-region fastest` đo độ trễ các cụm regional và chọn cụm gần nhất (các tên cố định `eu-par`, `na-phx`, `na-nyc`, `ap-sgp`, `ap-hkg`, `ap-tyo`, `ap-syd`, `sa-sao` cũng dùng được).
- `--adaptive-rate` bật pacing AIMD khi dùng chung đường truyền.
- `--max-rps N` giữ tool dưới N request API/giây (chế độ hợp tác: nhường nhịn service thay vì chạm ngưỡng 429); `0` = tắt.
- Chỉ thêm `--public` khi nội dung phải công khai; mặc định là riêng tư.

## 4. Upload chống đứt: journal, sự cố, resume

Transfer lớn hoặc trên mạng kém nên có thư mục journal. Journal ghi nguyên tử (snapshot JSON hoặc SQLite WAL) và sống sót qua `SIGKILL`:

```bash
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --json
```

Sau crash hoặc `Ctrl-C`:

```bash
gft job-status --job-dir ./upload.job --summary --json
gft job-reconcile --job-dir ./upload.job --apply --auth-mode quickjs --token-file ./acc1.token --json
gft upload ./dataset --recursive --folder-id FOLDER_ID --job-dir ./upload.job --resume --auth-mode quickjs --token-file ./acc1.token --json
```

Quy tắc quan trọng:

- Tuyệt đối **không xóa tay** `state.part.json` / `state.sqlite3`, việc đó upload lại toàn bộ và nhân bản file phía xa. Nếu lỡ có bản trùng, kiểm tra bằng `gft dedup FOLDER_ID --recursive --json`.
- `--resume` từ chối bằng `INVALID_INPUT` khi nguồn, tài khoản hoặc đích đã thay đổi từ khi tạo job, và bằng `PARTIAL_FAILURE` khi còn bản ghi `inflight` chưa đối soát.
- `job-reconcile` báo `confirmed_done` / `absent_reset_pending` / `confirmed_folder` / `absent_folder`; hàng mơ hồ không bao giờ được tự chọn.

## 5. Kiểm chứng cái gì đã thực sự lên

```bash
gft verify ./photo.jpg --sha256 EXPECTED_SHA256 --json
gft info CONTENT_ID --json
```

`upload()` băm SHA-256 + MD5 trước khi gửi và đối chiếu kích thước/MD5 với phản hồi từ xa; `verified_remote` trong kết quả là bằng chứng dạng máy. Không khớp sau upload raise `INTEGRITY_ERROR` (exit `5`), kiểm tra trạng thái từ xa trước khi chạy lại.

Kiểm tra mẫu theo lô: `upload --verify-sample 5` tải lại mẫu 5% tất định (`--verify-sample-seed` ghim việc chọn mẫu) và đối chiếu SHA-256 với giá trị upload đã ghi; sai lệch còn lại sau một lần thử lại làm lệnh thất bại với `INTEGRITY_ERROR` (exit `5`) và để báo cáo `verify_sample` trong `data`.

## 6. Mẫu không tương tác (CI, cron, agent)

| Quan tâm | Mẫu |
|---|---|
| Token trên đĩa | `--token-file ./owner.token` kèm `chmod 600`; không bao giờ trên `argv`, không bao giờ trong URL |
| Output cho máy | luôn kèm `--json`; kiểm tra `ok` cộng `error.code` |
| Mã thoát | `2` đầu vào sai · `3` auth/quyền/không tìm thấy · `4` mạng/giới hạn tốc độ · `5` toàn vẹn/một phần · `130` bị hủy |
| Giới hạn tốc độ (HTTP 429) | giảm `--workers`, hoặc `--token-pool ./pool.tokens` để xoay vòng tài khoản, kèm `--adaptive-rate` |
| Bất biến | `--dry-run` chỉ lập kế hoạch không ghi; `--job-dir` + `--resume` làm việc chạy lại an toàn |
| Chống cây lỗi thời | `upload --dry-run --sign-plan` → ở lượt sau, `upload --plan-token TOKEN` lập kế hoạch lại và từ chối cây đã thay đổi trước mọi lời gọi mạng |
| Gửi trùng lặp | `--idempotency-key KEY` (hoặc `--idempotency-key` không giá trị cho khóa tự sinh) phát lại kết quả đã lưu khi chạy lại thay vì upload lần nữa |
| Tiến trình cho agent | `--stream-json` in JSON Lines `upload_start`/`file_done`/`upload_done` trước envelope cuối (vẫn là dòng stdout cuối) |
| Kiểm tra ngoại tuyến | upload có `--dry-run`; `gft verify` chạy hoàn toàn không mạng |

## 7. Thay thế an toàn file trùng tên (`--replace`)

Upload cùng tên trên Gofile **không** ghi đè — mỗi lượt tạo một record mới, thư mục đầy bản trùng. `--replace` tự dọn theo đúng thứ tự an toàn (chỉ áp dụng cho **một file** + `--folder-id` + token chủ sở hữu):

1. Upload file mới dưới **tên tạm** `tên.gftrep-xxxx`.
2. So sánh MD5 cục bộ với phản hồi — không khớp thì **xóa bản tạm**, báo lỗi, **bản cũ nguyên vẹn**.
3. Chỉ khi bytes đã xác minh: xóa bản cũ (gộp mọi record trùng tên trong một lệnh `DELETE`), rồi đổi tên bản mới về tên gốc.

Nếu lỗi mạng xảy ra ở bước xóa/đổi tên, tool báo rõ file đang nằm ở tên tạm và id của nó để bạn phục hồi tay. `--recursive` (upload thư mục) giữ nguyên ngữ cảnh nối tiếp — không đánh giá `--replace`.

```bash
gft upload ./report.pdf --folder-id FOLDER_ID --replace --json
```

## 8. Khi nào dùng lệnh upload khác

| Nhu cầu | Lệnh |
|---|---|
| Một file cực lớn, không dùng đĩa tạm, parity Reed–Solomon tùy chọn | `gft pack-upload FILE --parity-shards 4` |
| Stream thẳng từ pipe | `gft stream-upload` |
| cả thư mục thành `.tar.gz` / `.tar.zst` mã hóa | `gft archive-upload DIR --key-env GFT_KEY` |
| Giữ thư mục cục bộ luôn đồng bộ | `gft sync SOURCE --folder-id FOLDER_ID` |
| Truyền object Git LFS | `gft git-lfs` (agent custom transfer) |

`pack-upload` giữ một nhật ký tiếp tục theo từng nguồn trong thư mục trạng thái: lần chạy bị gián đoạn sẽ được kiểm chứng lại ở lần chạy sau và chỉ tải các phần thiếu hoặc đã thay đổi (`--no-resume` ép tải lại toàn bộ từ đầu). Các phần được nén trên đường truyền tự động (`--compression auto`: deflate/zstd khi có lợi, `off` gửi byte thô), và `gft pack-inspect --json` báo codec cùng wire size thật của từng phần để thấy rõ mức tiết kiệm. Khi nhật ký bỏ qua các phần đã có, output plain và Rich in dòng `resumed: N/M parts skipped` (JSON báo `resumed_parts`), và trên POSIX nhật ký luôn chỉ thuộc chủ sở hữu: file `0600`, thư mục trạng thái `0700`, được siết lại sau mỗi lần ghi (best-effort).
Các lần chạy cùng một digest nguồn được tuần tự hóa: một file khóa advisory
(`gft.pack-resume.<sha256>.lock`, `0600`) được giữ trong lúc quyết định resume và trong mỗi
lần ghi nhật ký, nên lần chạy thứ hai chờ tối đa năm giây rồi thất bại với `BUSY`
(mã thoát `4`, `retryable: true`) thay vì ghi xen kẽ với lần cắt tỉa nhật ký; file khóa do
tiến trình bị kill để lại không chặn gì, vì hệ điều hành thu hồi khóa cùng tiến trình.
Mỗi digest nguồn giữ lại một nhật ký cho tới khi thư mục trạng thái bị xoá, nên `gft cleanup` dọn các nhật ký cũ theo tuổi
(`--resume-older-than`, mặc định `30d`; mặc định chỉ xem trước, phải có `--apply` mới xóa):

```bash
# Xem trước những nhật ký resume và thư mục tạm mà cleanup sẽ xóa:
gft cleanup --json
# Chỉ xóa những gì đã nhàn rỗi quá ngưỡng bạn truyền vào:
gft cleanup --apply --resume-older-than 30d --older-than 24h
```

## 9. Đọc tiếp

- [Python SDK: `upload()` và các bạn](python-sdk.md)
- [MCP server cho Claude / Cursor](mcp.md)
- [Câu hỏi thường gặp](faq.md)
- [Website token của Gofile đổi khi nào và vì sao tool tải vỡ](gofile-token-rotation.md)
- [Xử lý sự cố và mã lỗi](troubleshooting.md) · [Workflow CLI](cli-workflows.md)
