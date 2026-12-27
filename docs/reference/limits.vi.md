# Tham chiếu giới hạn runtime (`0.2.4` baseline + worktree audit)

Mọi trần số, ranh giới phạm vi và kích thước bộ đệm mà `gofile-tool` ép khi runtime, kèm module
định nghĩa. Giá trị là mặc định biên dịch trong `src/gofile_tool`; chúng không phải cấu hình.
Nơi cờ CLI hoặc tùy chọn launcher MCP ghi đè mặc định, tùy chọn đó được nêu trong cột **Hiệu lực**.

> **Ghi chú bằng chứng lịch sử:** snapshot tham chiếu API dùng cho `maxdepth=1..16` có page age `2026-12-14`, sau mốc audit gốc `2026-12-04`. Trần phía client là 16; trần upstream chưa được xác minh độc lập tại đây. Các khẳng định hiệu năng ngày `2026-12-13` là ghi nhận trong repository, không phải phép đo được lặp lại độc lập trong audit gốc. Rà soát tài liệu ngày `2026-12-19` thực hiện offline và không xác minh hành vi upstream hiện tại.

`tests/contract/docs/test_limits_reference.py` đọc trang này và đối chiếu từng giá trị với hằng trong
cây nguồn, nhờ đó bảng không lệch khỏi mã: đổi tên hoặc giá trị hằng sẽ làm kiểm tra hợp đồng thất bại.

## 1. Listing và phân trang API

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `MAX_DEPTH` | 1.024 | `api/contents/options.py` | Độ sâu lồng thư mục mà `walk` chấp nhận; cây sâu hơn ném `SCHEMA_ERROR`. |
| `MAX_LISTING_DEPTH` | 16 | `api/contents/options.py` | Trần kiểm tra `info --max-depth` cục bộ (`1..16`), khớp snapshot API đã lấy; trần upstream chưa được xác minh độc lập tại đây. Duyệt cây cục bộ có trần riêng `MAX_DEPTH=1.024`. |
| `MAX_PAGES` | 1.000.000 | `api/contents/options.py` | Số trang `walk` đọc mỗi thư mục; chạm trần ném `SCHEMA_ERROR`. |
| `MAX_DEDUP_PAGES` | 1.000.000 | `api/dedup.py` | Số trang `dedup` đọc mỗi thư mục trước khi dừng. |
| `MAX_RECONCILE_PAGES` | 1.000.000 | `jobs/reconcile.py` | Số trang `job-reconcile` đọc mỗi thư mục trước khi dừng. |
| `MAX_SYNC_PAGES` | 1.000.000 | `transfers/sync/tree.py` | Số trang `sync` đọc mỗi thư mục trước khi dừng. |

Các trần trang chặn listing không bao giờ kết thúc. Chúng không chặn bộ nhớ: record của listing
lớn như vậy vẫn bị thu thập.

## 2. Xác thực

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `MAX_SCRIPT_BYTES` | 8 MiB | `authentication/quickjs_provider.py` | Trần tải xuống cho script website-token `wt.obf.js`. |
| `QUICKJS_MEMORY_LIMIT` | 64 MiB | `authentication/quickjs_provider.py` | Trần bộ nhớ của ngữ cảnh QuickJS. |
| `MAX_POOL_BYTES` | 1 MiB | `authentication/token_pool.py` | Trần kích thước file `--token-pool`. |
| `MAX_POOL_TOKENS` | 10.000 | `authentication/token_pool.py` | Số token chấp nhận trong một pool. |

## 3. CLI, cấu hình và lỗi

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `MAX_BATCH_TARGETS` | 1.000.000 | `cli/extended_commands/schema.py` | Số đích một lần gọi `gft batch` chấp nhận. |
| `MAX_DISPLAY_FILES` | 50 | `cli/output.py` | Số dòng mặc định của bảng Rich (`--rows`); output `--json` không bao giờ bị cắt. |
| `MAX_CONFIG` | 16 MiB | `cli/profiles/model.py` | Trần kích thước file cấu hình profile. |
| `MAX_ENTRIES` | 200.000 | `cli/local_state.py` | Số mục thư mục `gft state` duyệt cho mỗi root trước khi báo kết quả bị cắt. |
| `_SUMMARY_LIMIT` | 200 | `errors.py` | Giới hạn ký tự mặc định của `error_summary`. |

## 4. Control plane và hệ thống file

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `_TAIL_WINDOW` | 64 KiB | `controlplane/audit.py` | Số byte đọc từ cuối audit log để tìm hash cuối cùng. |
| `_LOCK_TIMEOUT` | 5,0 s | `controlplane/audit.py` | Thời gian tối đa một lần ghi nối nhật ký kiểm toán chờ khóa trước khi trả `BUSY`. |
| `PARALLEL_HASH_MIN_BYTES` | 8 MiB | `filesystem/source.py` | File từ kích thước này trở lên được hai thread băm (SHA-256 và MD5). |
| `_HASH_CHUNK_BYTES` | 1 MiB | `filesystem/source.py` | Kích thước đọc của một chunk băm. |

## 5. Gateway cục bộ (`gft serve`)

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `SPOOL_CHUNK_BYTES` | 1 MiB | `gateways/http_errors.py` | Kích thước chunk khi spool body request ra đĩa. |
| `STREAM_WINDOW_BYTES` | 4 MiB | `gateways/http_ranges.py` | Kích thước cửa sổ của body `GET` được relay. |
| `MAX_S3_OBJECT_BYTES` | 512 MiB | `gateways/s3/write.py` | Object lớn nhất gateway S3 chấp nhận; `Content-Length` lớn hơn trả `413 EntityTooLarge`. |
| `MAX_WEBDAV_PUT_BYTES` | 512 MiB | `gateways/webdav.py` | Body `PUT` lớn nhất gateway WebDAV chấp nhận; lớn hơn trả `413`. |
| `MAX_XML_BYTES` | 1 MiB | `gateways/xml_codec.py` | Body XML lớn nhất được parse cho request WebDAV và S3. |

## 6. Trích xuất archive

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `DEFAULT_MAX_EXTRACTED_BYTES` | 64 GiB | `extraction_hardening.py` | Budget byte mặc định của `ExtractionBudget`. |
| `DEFAULT_MAX_EXTRACTED_FILES` | 1.000.000 | `extraction_hardening.py` | Budget file mặc định của `ExtractionBudget`. |
| `DEFAULT_MAX_MEMBERS` | 100.000 | `transfers/archive/tar_safety.py` | Trần thành viên mặc định của `SafeTarExtractor.extract_all`. |
| `DEFAULT_MAX_TOTAL_BYTES` | 64 GiB | `transfers/archive/tar_safety.py` | Trần tổng byte mặc định của `SafeTarExtractor.extract_all`. |
| `DEFAULT_MAX_MEMBER_BYTES` | 16 GiB | `transfers/archive/tar_safety.py` | Trần byte mỗi thành viên mặc định của `SafeTarExtractor.extract_all`. |

`DEFAULT_MAX_TOTAL_BYTES` chính là hằng `DEFAULT_MAX_EXTRACTED_BYTES` của
`extraction_hardening.py`: hai extractor dùng chung một budget mặc định.

## 7. Git LFS

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `_LFS_PAGE_SIZE` | 1.000 | `integrations/git_lfs.py` | Kích thước trang listing mà `gft git-lfs` dùng. |
| `_LFS_MAX_PAGES` | 10.000 | `integrations/git_lfs.py` | Số trang đọc mỗi thư mục, tức mười triệu object. |

## 8. MCP server (`gft-mcp`)

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `MAX_RESULT_BYTES` | 128 KiB | `integrations/mcp/execution.py` | Giới hạn mặc định của một kết quả tool sau tuần tự hóa; kết quả vượt giới hạn trả `RESULT_TOO_LARGE`. |
| `MIN_RESULT_BYTES` | 1.024 | `integrations/mcp/launcher_policy.py` | Giá trị `--max-result-bytes` nhỏ nhất được chấp nhận. |
| `MAX_SUMMARY_JOBS` | 1.000.000 | `integrations/mcp/policy.py` | Số job một lần tóm tắt queue quét. |
| `MAX_SCAN_ENTRIES` | 10.000.000 | `integrations/mcp/server/limits.py` | Số entry mà `gofile_plan_upload` quét. |
| `MAX_SCAN_DEPTH` | 1.024 | `integrations/mcp/server/limits.py` | Độ sâu mà `gofile_plan_upload` quét. |
| `MAX_FILE_BYTES` | 64 MiB | `integrations/mcp/server/limits.py` | Trần mỗi file mặc định cho download/upload MCP; `--max-file-bytes 0` gỡ bỏ. |
| `MAX_RESOURCE_PREVIEW_BYTES` | 64 KiB | `integrations/mcp/server/limits.py` | File lớn nhất trả inline bởi resource `gofile://content/{code}`. |
| `METADATA_PAGE_SIZE` | 100 | `integrations/mcp/server/limits.py` | Trang mặc định của các tool metadata remote. |
| `REQUEST_TIMEOUT` | 10,0 s | `integrations/mcp/server/limits.py` | Timeout mặc định của một request API. |
| `OPERATION_DEADLINE` | 60,0 s | `integrations/mcp/server/limits.py` | Deadline mặc định của một thao tác tool. |
| `DOWNLOAD_RATE` | 2 MiB/s | `integrations/mcp/server/limits.py` | Tốc độ pacing mặc định của download MCP. |
| `DOWNLOAD_WORKERS` | 2 | `integrations/mcp/server/limits.py` | Số worker file song song mặc định của download MCP. |

## 9. Job: download queue, download tạm, journal, webhook

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `MAX_QUEUE_JOBS` | 1.000.000 | `jobs/download_queue/model.py` | Số job mà download queue bền vững lưu. |
| `MAX_QUEUE_WORKERS` | 1.024 | `jobs/download_queue/model.py` | Số worker file song song của một job trong queue. |
| `MAX_DRAIN_JOBS` | 128 | `jobs/download_queue/model.py` | Số job `gft queue drain --jobs` chạy song song. |
| `MAX_JOURNAL` | 512 MiB | `jobs/journal/json.py` | Trần kích thước một snapshot journal JSON. |
| `MAX_JOBS` | 256 | `jobs/temp_downloads/common.py` | Số link đồng thời của một lượt download tạm (`-j/--jobs`). |
| `MAX_WORKERS` | 1.024 | `jobs/temp_downloads/common.py` | Số file song song mỗi link (`-w/--workers`). |
| `MAX_COMBINED_WORKERS` | 4.096 | `jobs/temp_downloads/common.py` | Trần của `jobs × workers` trong một lượt. |
| `MAX_RETRY_DELAY` | 30,0 s | `jobs/webhooks.py` | Delay dài nhất giữa hai lần retry webhook. |

## 10. Truyền tải: download, sync, upload

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `MAX_DOWNLOAD_WORKERS` | 1.024 | `transfers/download.py` | Phạm vi `-w/--workers` của `download`. |
| `MAX_SEGMENTS` | 128 | `transfers/download_worker/common.py` | Phạm vi `--segments` mỗi file. |
| `MIN_SEGMENT_SIZE` | 1 MiB | `transfers/download_worker/segmented.py` | Đoạn nhỏ nhất; file chỉ bị chia khi lớn ít nhất gấp đôi giá trị này. |
| `MAX_SYNC_PUSH_WORKERS` | 256 | `transfers/sync/common.py` | Worker của pha push của `sync`. |
| `MAX_SYNC_PULL_WORKERS` | 1.024 | `transfers/sync/pull.py` | Worker của pha pull của `sync`. |
| `_DUPLICATE_WARNING_LIMIT` | 20 | `transfers/sync/tree.py` | Số cảnh báo đích trùng in mỗi lượt chạy. |
| `DEFAULT_MAX_PLAN_FILES` | 10.000.000 | `transfers/upload_plan.py` | Trần file mặc định của `plan_upload` (`--max-files`). |
| `DEFAULT_MAX_PLAN_ENTRIES` | 10.000.000 | `transfers/upload_plan.py` | Trần entry mặc định của `plan_upload`. |
| `MAX_KEY_BYTES` | 4.096 | `transfers/plan_token.py` | Trần byte file key ký của `upload --sign-plan`; sai lệch bị từ chối với `INVALID_INPUT`. |
| `MAX_TOKEN_BYTES` | 8.192 | `transfers/plan_token.py` | Trần byte của `--plan-token`; đầu vào dài hơn bị từ chối trước khi parse. |
| `MAX_INTENT_BYTES` | 8 MiB | `transfers/intent.py` | Trần kích thước một file intent `--idempotency-key` (kèm kết quả phát lại); kết quả lớn hơn bị từ chối thay vì lưu. |
| `DEFAULT_MAX_BLOB_CACHE_BYTES` | 5 GiB | `cache/store.py` | Quota LRU mặc định cho blob `download --use-cache` (`GFT_CACHE_MAX_BYTES`, `--cache-size`); hết quota thì xóa blob ít dùng nhất trước. |
| `DEFAULT_MAX_PLAN_DEPTH` | 1.024 | `transfers/upload_plan.py` | Trần độ sâu mặc định của `plan_upload`. |
| `MAX_UPLOAD_WORKERS` | 256 | `transfers/upload_tree/job.py` | Phạm vi `--upload-workers` của `upload --recursive`. |
| `MAX_DURABLE_FILES` | 10.000.000 | `transfers/upload_tree/prepare.py` | Số file một job `upload --recursive` bền vững chấp nhận. |
| `JSON_CHECKPOINT_INTERVAL` | 0,2 s | `transfers/upload_tree/ledger.py` | Khoảng cách ngắn nhất giữa hai checkpoint journal JSON. |

## 11. Pack, kho lưu trữ, mã hóa xóa và mã hóa

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `MIN_CHUNK_BYTES` | 1 MiB | `transfers/pack/limits.py` | `--chunk-size` nhỏ nhất của `pack-upload`. |
| `DEFAULT_CHUNK_BYTES` | 64 MiB | `transfers/pack/limits.py` | `--chunk-size` mặc định của `pack-upload`. |
| `MAX_PACK_WORKERS` | 256 | `transfers/pack/limits.py` | Phạm vi `-w/--workers` của `pack-upload`. |
| `MAX_DATA_SHARDS` | 128 | `transfers/erasure.py` | Số mảnh dữ liệu mỗi dải Reed–Solomon. |
| `MAX_PARITY_SHARDS` | 64 | `transfers/erasure.py` | Phạm vi `--parity-shards` (`0..64`). |
| `MAX_PARITY_HEAL_BYTES` | 4 GiB | `transfers/pack/heal.py` | Trần dải Reed–Solomon nạp vào RAM cho `pack-heal --source parity`; gói lớn hơn cần `--source-file`. |
| `MAX_TOTAL_SHARDS` | 255 | `transfers/erasure.py` | Trần của mảnh `data + parity`: GF(2^8) có 255 phần tử khác không, nên dải không thể rộng hơn. |
| `DEFAULT_MIN_CHUNK` | 64 KiB | `transfers/repo/common.py` | Chunk size nhỏ nhất của FastCDC. |
| `DEFAULT_AVG_CHUNK` | 256 KiB | `transfers/repo/common.py` | Chunk size trung bình của FastCDC. |
| `DEFAULT_MAX_CHUNK` | 1 MiB | `transfers/repo/common.py` | Chunk size lớn nhất của FastCDC. |
| `MAX_REPO_WORKERS` | 128 | `transfers/repo/common.py` | Phạm vi `-w/--workers` của `repo backup` và `repo restore`. |
| `FRAME_PLAIN_BYTES` | 1 MiB | `transfers/crypto/common.py` | Kích thước frame plaintext của định dạng stream `GFTENC02`. |
| `FRAME_BYTES` | 1 MiB | `transfers/envelope/common.py` | Kích thước frame của định dạng envelope `GFTENC03`. |
| `MAX_HEADER_BYTES` | 1 MiB | `transfers/envelope/stream.py` | Header envelope `GFTENC03` lớn nhất được chấp nhận. |

`pack-upload` tự nâng `--chunk-size` khi yêu cầu parity mà file cần nhiều mảnh dữ liệu hơn
`MAX_DATA_SHARDS`, nên `--parity-shards` không bao giờ ngụ ý dải rộng hơn `MAX_TOTAL_SHARDS`.

## 12. Web console

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `MIN_TOKEN_LENGTH` | 32 | `webui/__init__.py` | Access token web console ngắn nhất được chấp nhận. |
| `MIN_TOKEN_DISTINCT` | 12 | `webui/__init__.py` | Số ký tự khác nhau tối thiểu mà access token phải có. |

## 13. Định cỡ

Các trần là upper bound, không phải mục tiêu thông lượng. Đo trên máy đích trước khi nâng số
worker. Các đo lường **loopback tổng hợp một lượt** dưới đây được ghi trong lúc audit
`2026-12-04` trên Linux x86_64, Python `3.13.18`, 2 vCPU và khoảng 1,9 GiB RAM. Chúng xác minh
hành vi và hash của client, không phải hiệu năng Gofile/CDN hay Internet; chúng không phải trung vị
hay bảo đảm năng lực ổn định.

| Payload | Đoạn | Thời gian truyền | Thông lượng | RSS client đỉnh |
|---|---:|---:|---:|---:|
| 1 GiB | 1 | 5,548 s | 184,58 MiB/s | 39.380 KiB |
| 1 GiB | 2 | 3,474 s | 294,74 MiB/s | 41.680 KiB |
| 1 GiB | 4 | 3,062 s | 334,43 MiB/s | 45.928 KiB |
| 1 GiB | 8 | 3,203 s | 319,65 MiB/s | 54.156 KiB |
| 4 GiB | 1 | 23,154 s | 176,90 MiB/s | 39.392 KiB |
| 4 GiB | 4 | 29,526 s | 138,73 MiB/s | 45.796 KiB |

Chúng không được lặp lại: với 1 GiB, 4 đoạn nhanh nhất trong lượt này và 8 chậm hơn; với 4 GiB,
1 đoạn thắng 4. Coi `--segments` là tham số hiệu chỉnh phụ thuộc workload, không phải cách tăng
tốc phổ dụng. Mọi lượt xác minh MD5 của provider và SHA-256 độc lập với server Range tổng hợp.

Kho mã cũng chứa các khẳng định năng lực cũ (kế hoạch 200.000 file và thời gian journal hàng triệu
dòng) mà audit này không chạy lại; ngày/chi tiết của chúng không được dùng làm đo lường hiện tại
ở đây. Các trần `10.000.000` file là giới hạn xác thực, không phải bằng chứng một job lớn như vậy
vừa bộ nhớ.

## 14. Không phải trần

| Hằng | Giá trị | Định nghĩa trong | Hiệu lực |
|---|---:|---|---|
| `FREE_TRAFFIC_REFERENCE_BYTES` | 100.000.000.000 | `api/quota.py` | Giá trị tham chiếu hiển thị cho quota lưu lượng gói miễn phí quan sát được (khoảng 100 GB mỗi 30 ngày). `quota` báo mức dùng so với nó; không có gì được ép. |
