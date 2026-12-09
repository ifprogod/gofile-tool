# CLI workflows: hiệu năng cao, đồng bộ, streaming, cấu hình và vận hành (`0.3.5`)

Hướng dẫn sử dụng CLI cho phiên bản **`0.3.5`**. [CLI reference](../reference/cli.md) · [Catalog sinh từ parser](../reference/cli-options.md) · [English workflows](cli-workflows.en.md).

## 1. Khám phá toàn bộ hệ thống lệnh offline

```bash
gft commands --group transfer
gft commands --group manage
gft commands --search stream --json
gft examples sync
gft help archive-upload
gft help skill
```

`commands` và `examples` chạy hoàn toàn offline, không khởi tạo client mạng hay tài khoản:

| Nhóm | Các lệnh trong `0.3.5` |
|---|---|
| `transfer` | `download` (`dl`, `d`), `upload` (`up`, `u`), `sync`, `pack-upload` (`pu`), `pack-download` (`pd`), `archive-upload` (`au`), `archive-download` (`ad`), `stream-upload` (`su`), `stream-download` (`sd`), `batch`, `queue` (`q`), `check` (`ck`) |
| `inspect` | `info` (`i`, `ls`), `tree`, `links`, `verify`, `quota` |
| `account` | `guest`, `login`, `account`, `servers` |
| `manage` | `mkdir`, `rename`, `set`, `copy`, `clone` (`cl`), `move`, `import`, `search`, `dedup` (`dd`), `public`, `delete` (`rm`), `restore`, `empty-recycle` |
| `links` | `direct-link`, `update-link`, `delete-link` |
| `crypto` | `encrypt` (`enc`), `decrypt` (`dec`) |
| `local` | `doctor`, `job-status`, `job-reconcile` (`reconcile`), `clean-locks`, `skill` (`sk`), `schema`, `completion`, `profile` (`pf`, `config`, `profiles`), `commands`, `examples` |
| `legacy` | `stop-tor` (chỉ trả thông báo tương thích, không quản lý Tor) |

## 2. Xác thực nhanh QuickJS (~80 ms) & Multi-Account Token Pool

```bash
# Tạo nhiều guest token hoặc đăng nhập nhiều tài khoản vào pool (0600):
gft guest --export-token ./acc1.token --json
gft guest --export-token ./acc2.token --json
# Kiểm tra hạn ngạch gộp (dung lượng + ipTraffic trượt 30 ngày):
gft quota --token-pool ./pool.tokens --auth-mode quickjs --json
```

- `--auth-mode quickjs` (hoặc `auto`): thực thi `wt.obf.js` trong sandbox nhúng QuickJS (`64 MiB` RAM, ~80 ms) — nhanh hơn 20–40 lần so với khởi chạy Chromium và không cần thư viện GUI trên server/container.
- `--token-pool FILE`: tự động xoay sang token tiếp theo an toàn đa luồng ngay khi một token chạm giới hạn HTTP `429 RATE_LIMIT`.

## 3. Truyền tải tốc độ tối đa, UNIX Pipes, Archive mã hóa & Zero-Disk Pack

```bash
# 1. Tải song song nhiều file + chia mảnh HTTP Range (os.pwrite) trên từng file lớn:
gft download CONTENT_ID -o ./downloads -w 32 --segments 16 --auth-mode quickjs --token-pool ./pool.tokens --json

# 2. Stream trực tiếp từ ống dẫn UNIX (0 byte đĩa tạm) kèm đối chiếu SHA-256 + MD5:
tar -czf - ./logs | gft stream-upload --name logs.tar.gz --folder-id FOLDER_ID --upload-region fastest --token-file ./acc1.token --auth-mode quickjs --json
gft stream-download CONTENT_ID --token-file ./acc1.token --auth-mode quickjs > ./logs.tar.gz

# 3. Gom thư mục thành .tar.gz + mã hóa AES-256-GCM (GFTENC01) + giải nén SafeTarExtractor:
GFT_KEY='passphrase' gft archive-upload ./src --folder-id FOLDER_ID --key-env GFT_KEY --token-file ./acc1.token --auth-mode quickjs --json
GFT_KEY='passphrase' gft archive-download CONTENT_ID -o ./restored --key-env GFT_KEY --token-file ./acc1.token --auth-mode quickjs --json

# 4. Cắt/ghép file cực lớn không tạo file tạm (_SliceStream, tới 1.000.000 mảnh):
gft pack-upload ./vm-disk.raw --chunk-size 64MiB -w 16 --folder-id FOLDER_ID --token-file ./acc1.token --auth-mode quickjs --json
gft pack-download CONTENT_ID -o ./restored_vm -w 16 --segments 8 --token-file ./acc1.token --auth-mode quickjs --json
```

## 4. Đồng bộ 4 chế độ (`sync`), Chống trùng (`dedup`) & Cloud Clone (`clone`)

```bash
# Đẩy file mới/thay đổi lên Gofile (mặc định push):
gft sync ./dataset --folder-id FOLDER_ID -w 16 --auth-mode quickjs --token-file ./acc1.token --json
# Kéo thay đổi từ Gofile về thư mục cục bộ:
gft sync ./dataset --folder-id FOLDER_ID --pull -w 16 --auth-mode quickjs --token-file ./acc1.token --json
# Đồng bộ gương (xóa file dư phía xa không còn ở local — bắt buộc --yes):
gft sync ./dataset --folder-id FOLDER_ID --mirror --yes -w 16 --auth-mode quickjs --token-file ./acc1.token --json
# Hợp nhất hai chiều không phá hủy:
gft sync ./dataset --folder-id FOLDER_ID --bidirectional -w 16 --auth-mode quickjs --token-file ./acc1.token --json

# Kiểm toán và xóa các bản sao trùng (size, md5) trong thư mục sở hữu:
gft dedup FOLDER_ID --recursive --auth-mode quickjs --token-file ./acc1.token --json
gft dedup FOLDER_ID --recursive --apply --yes --auth-mode quickjs --token-file ./acc1.token --json

# Sao chép phía máy chủ từ mã chia sẻ công khai vào thư mục sở hữu (0 byte băng thông local):
gft clone SHARE_CODE --destination FOLDER_ID --auth-mode quickjs --token-file ./acc1.token --json
```

## 5. Upload quy mô 10 triệu file (SQLite WAL), Hàng đợi `gft queue` & `gft check`

```bash
# Upload đệ quy quy mô lớn với SQLite WAL O(1) và đối soát tự động sau sự cố:
gft upload ./lake --recursive --folder-id FOLDER_ID --job-dir ./lake.job --journal-backend sqlite --upload-workers 32 --auth-mode quickjs --token-file ./acc1.token --json
gft job-reconcile --job-dir ./lake.job --apply --auth-mode quickjs --token-file ./acc1.token --json

# Hàng đợi tải xuống bền vững chạy song song nhiều job:
gft queue add CONTENT_ID --queue-dir ./queue --out ./downloads --workers 16
gft queue drain --queue-dir ./queue --jobs 8 --token-file ./acc1.token --auth-mode quickjs

# Kiểm chứng tải tạm hàng loạt (tới 256 link × 1024 worker, tích <= 4096):
gft ck links.txt -x --token-file ./acc1.token --budget 20GiB -j 8 -w 16 --auth-mode quickjs
```

## 6. Giao diện terminal, Profiles (`16 MiB`) và Agent Skill (`gft skill`)

```bash
gft commands --format rich --theme violet --width 120 --rows 30 --compact
gft profile init
gft profile validate
gft skill check --json
gft skill install -o ~/.claude/skills --json
```

- `--width 40..1000`, `--rows 1..100000` (mặc định 50 dòng bảng Rich; `--json` luôn giữ trọn vẹn 100% kết quả).
- File cấu hình `profiles.json` hỗ trợ tối đa `16 MiB`, không bao giờ lưu secret thô hay quyền thực thi ngầm (`execute`, `yes`, `force`).
