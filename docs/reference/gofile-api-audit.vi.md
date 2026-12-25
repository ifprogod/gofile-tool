# Báo cáo audit tương thích Gofile API

**Mốc audit:** `2026-12-04` · **nền mã:** commit `2e482d2` + worktree chưa phát hành · **trạng thái:** audit offline, chưa xác nhận live.

> **Caveat thời gian:** tài liệu [`gofile.io/api`](https://gofile.io/api) được truy xuất để đối chiếu; web-search index của lần tra cứu ghi page age `2026-12-14`, sau mốc audit `2026-12-04`. Snapshot được dùng như nội dung tham khảo lấy được, **không** chứng minh những semantics đó đã tồn tại vào ngày audit. Repo có ghi một lượt Live E2E `2026-12-02`; lượt này không tái chạy và log/artifact gốc không được kiểm tra. Audit gốc không gọi API, đăng ký email, thao tác Premium hay dùng tài khoản xác thực.
>
> **Rà soát tài liệu (`2026-12-19`):** giữ nguyên mốc lịch sử; lượt này chỉ rà soát offline nội dung tài liệu, không gọi API bên ngoài hoặc dùng tài khoản xác thực. Vì vậy hành vi dịch vụ hiện tại vẫn chưa được xác minh.

## 1. Phương pháp và mức bằng chứng

| Nhãn | Bằng chứng | Có thể kết luận | Không thể kết luận |
|---|---|---|---|
| **D** | Nội dung trang API chính thức được truy xuất | Trang trả về mô tả endpoint, parameter, status và ví dụ response tại lúc lấy snapshot | Hành vi dịch vụ hiện hành hoặc lịch sử tại `2026-12-04` |
| **S** | Đọc source worktree, ví dụ `api/management.py`, `api/transport/response.py`, `client/`, `async_client.py`, CLI, MCP, gateway | Method/path/body/header mà client dự định gửi; giới hạn và nhánh xử lý trong code | Server có chấp nhận payload, entitlement, email có gửi, hay remote mutation có hoàn tất |
| **T** | Unit tests, HTTP loopback/wire tests, service doubles | Hành vi client trước/sau khi nhận response giả; method/path/body/auth; quy tắc retry và replacement local test | Tính đúng của response/permission từ Gofile production, TLS/CDN hay vùng upload live |
| **L** | Live Gofile observation | **Không có L mới trong audit này.** | Không xác nhận bất kỳ thao tác remote nào trong worktree này |

Danh mục endpoint và ma trận capability chi tiết nằm trong [gofile-api-inventory.vi.md](gofile-api-inventory.vi.md). Đối chiếu hành vi SDK/mã lỗi nằm trong [gofile-api-compatibility.vi.md](../guides/gofile-api-compatibility.vi.md).

## 2. Kết quả chính

### Đã nâng cấp trong worktree

1. **Email registration:** thêm `register --email`, `Gofile.create_account(email)` và `AsyncGofile.create_account(email)` trên `POST /accounts`; request đăng ký không đính kèm Bearer token, response được redaction, và không tự replay vì email/link có thể đã được gửi dù response mất.
2. **Expiry:** thêm `deleteAfterExpiry` chỉ cho `set expiry`, xác nhận kiểu boolean; CLI yêu cầu `--yes` cho expiry và có `--delete-after-expiry`; SDK sync/async có `delete_after_expiry`.
3. **Listing depth:** tách giới hạn request API `maxdepth=1..16` khỏi trần traversal cục bộ `MAX_DEPTH=1024`; code gửi chính xác tên query parameter `maxdepth`.
4. **Delete response:** sync/async client chấp nhận documented empty object `data: {}`; nếu server trả per-ID map thì yêu cầu xác nhận `status: "ok"` cho mọi ID đã yêu cầu.
5. **API error labels:** decoder chỉ phản chiếu nhãn cố định; bổ sung các nhãn field/root/protected-folder được thấy trong snapshot, ánh xạ field sang `INVALID_INPUT` và root/protected folder sang `ACCESS_DENIED`. Nhãn không biết vẫn bị che, không echo body.
6. **Replacement qua gateway:** đổi WebDAV PUT và S3 PutObject/CompleteMultipart từ **xóa bản cũ trước upload** sang **upload bản mới trước, rồi mới xóa ID cũ**. Upload thất bại thì bản cũ còn nguyên. Nếu xóa bản cũ thất bại/không xác nhận sau khi upload mới thành công, gateway trả lỗi partial/502, giữ bản mới và nêu rõ có thể còn bản trùng; không cố xóa bản mới vì kết quả DELETE cũ có thể mơ hồ.
7. **Async SDK:** thêm parity cho account details, registration, management wrappers và listing options; các transfer/management paths không có HTTP/2 riêng tiếp tục chạy qua synchronous client trong `asyncio.to_thread`.

Các thay đổi trên được kiểm bằng test offline/loopback; chúng không tạo bằng chứng **L**.

### Sai khác cần giữ rõ trong docs

| Hạng mục | Nội dung snapshot **D** | Hành vi source **S** | Kết luận audit |
|---|---|---|---|
| `GET /contents/{id}` | Premium badge cho direct API listing; snapshot nêu `maxdepth` 1–16, mặc định sort `createTime` / direction `-1` | `ContentMixin.info` dùng website-token flow (`website=True`), gửi `maxdepth` nếu được chỉ định, và luôn gửi mặc định `sortField=name`, `sortDirection=1` | Không gọi đây là xác nhận direct API Premium bypass. Default của client khác default tài liệu; phải ghi là hành vi tường minh của client, chưa live-test. |
| `PUT /contents/{id}/update` | Snapshot mô tả attribute và `deleteAfterExpiry`; không liệt kê `recursive`; `public` áp dụng cho folder | `manage`/`set_public` gửi `recursive`; `set_public` và `upload(public=True)` có thể gửi update cho content ID file cùng parent folder | Đây là payload/đối tượng chưa khớp mô tả snapshot. Không bỏ `recursive` hoặc đổi semantics `public` chỉ dựa trên snapshot sau mốc audit; cần xác nhận upstream trước khi đổi contract. |
| `POST /contents/createFolder` | `folderName` và `public` optional; khi bỏ `public` thì inherit từ parent | CLI/SDK generic `mkdir` yêu cầu tên và gửi `public: false` | Chủ ý không tự public; khác hành vi inherit nếu API bỏ field. |
| `GET /servers` | Không xuất hiện trong API reference snapshot đã lấy | `servers` gọi `GET /servers` không owner token | Giữ là endpoint code có nhưng không được reference snapshot liệt kê; chưa xác minh live. |
| `DELETE /contents` | Ví dụ thành công trả `{ "status": "ok", "data": {} }`; xóa có thể vào recycle bin nếu account bật tính năng | Client chấp nhận `{}` hoặc kết quả đầy đủ từng ID; không thể suy ra permanently deleted từ success response | Không mô tả `delete` là xóa vĩnh viễn; khả năng khôi phục do cấu hình dịch vụ quyết định. |
| `POST /contents/copy`, `PUT /contents/move`, `POST /contents/import`, `GET /contents/search`, direct links | Snapshot gắn Premium cho các endpoint này | Code có wrapper/CLI; mật khẩu folder được hash trước khi gửi; `auth` trong direct-link payload là dữ liệu nhạy cảm | Bề mặt code có sẵn; entitlement thực tế và các payload phụ thuộc upstream chưa được kiểm live. |
| Account reset / recycle | Snapshot có reset-token endpoint; ghi rõ guest reset có thể làm mất quyền truy cập; recycle endpoints bị bỏ khỏi reference trong lúc beta | Reset-token đã triển khai, phạm vi owner (thu hồi thuần túy, không token thay thế; PR #116); restore/recycle vẫn là route legacy trong code | Guest reset mất quyền vĩnh viễn theo thiết kế; không khẳng định route recycle tồn tại trong API công khai. |

### Thay thế object và cửa sổ lỗi

Trước thay đổi, WebDAV PUT, S3 PutObject và S3 multipart completion gọi DELETE cho object hiện tại **trước** khi upload replacement. Nếu upload kế tiếp lỗi, dữ liệu cũ đã bị xóa. Worktree hiện upload trước rồi DELETE ID cũ. Loopback tests cover hai tình huống: lỗi upload giữ nguyên old object; lỗi DELETE sau upload giữ cả hai phiên bản và trả thông báo partial. Đây không phải transaction nguyên tử: nếu DELETE đã commit nhưng response bị mất, chỉ replacement có thể còn; nếu DELETE chưa commit, có thể có duplicate name/key. Không phát hành yêu cầu live từ audit này.

## 3. Ma trận bề mặt workflow

| Workflow | CLI `gft` | SDK sync `Gofile` | SDK async `AsyncGofile` | MCP | Web surfaces trong repo |
|---|---|---|---|---|---|
| Guest / account / email | `guest`, `account`, `register --email`, `servers` | `new_account`, `account`, `create_account`, `servers` | Cùng nhóm; account/register direct async request, guest/quota delegated qua thread | `gofile_quota` (không có registration/account profile tool) | `webui` chỉ local health/metrics; `serve` cần token owner |
| Listing / metadata | `info`, `tree`, `links`, workflow download/sync/dedup/clone | `info`, `walk`, transfer/management workflows | `info`/`walk`, listing tùy chọn được forward qua thread | `gofile_info` chỉ page/page-size; `gofile_tree` có include/exclude và max-files cap | WebDAV PROPFIND/GET/HEAD; S3 List/GET/HEAD; không phải Gofile admin UI |
| Upload | file/tree/stream/archive/pack/sync/repo/Git LFS; upload-region | `upload`, `upload_tree`, `stream_upload`, `archive_upload`, `pack_upload`, sync/repo | `upload`, `pack_upload`, sync push; không có wrapper riêng cho archive/stream/tree/repo/Git LFS | `gofile_upload` một file trong read-root tới folder scope đã cấu hình | WebDAV PUT; S3 PutObject/UploadPart/CompleteMultipart |
| Download | file/tree/stream/archive/pack/sync/queue/check | download/stream/archive/pack/sync | wrapper transfer chạy qua thread | `gofile_download` trong download-root đã grant | WebDAV GET/HEAD; S3 GET/HEAD và Range |
| Mutation management | mkdir/rename/set/public/copy/move/import/search/delete/direct-link; confirmation tùy thao tác | wrapper methods + `manage` | wrapper methods + `manage` qua thread cho management | Không expose delete/publish/direct-link; MCP upload có thể ghi nội dung | WebDAV MKCOL/DELETE; S3 DELETE; gateway không expose update attribute |
| Backup / repository / local UI | sync/repo/lifecycle/watch, `serve`, `webui` | sync/repo methods | sync push/pull và quota delegated qua thread; repo-specific wrapper không có trong async | pack/repo tools chỉ bật theo flag và token scope | `webui` không gọi Gofile; `serve` là WebDAV/S3 gateway cho folder đã cấp quyền |

**MCP policy:** remote tools cần token có sẵn lúc khởi động và cờ allow tương ứng; không tự tạo guest. `gofile_info` không expose sort/filter/max-depth của SDK; `gofile_tree` giới hạn file-count/size. Tool tree/account/upload/download có thể không được bật cùng lúc. **Web UI:** trang trạng thái cục bộ, không có quota Gofile hay UI quản trị nội dung. **Gateway:** thực hiện request Gofile thay cho client WebDAV/S3 cục bộ; vẫn chịu entitlement/token ở server.

## 4. Gaps và xác minh tiếp theo

1. Dùng disposable account/content và chỉ khi có phê duyệt rõ ràng để kiểm tra live: email registration (email có gửi/link token), `maxdepth`/sorting, `recursive`, `public` folder-vs-file, payload `public: false` khi tạo folder, `/servers`, upload response fields và HTTP Range từ storage host.
2. Kiểm tra quyền Premium chỉ bằng account phù hợp; không dùng `error-notPremium`/HTTP `401` làm bằng chứng content tồn tại hoặc không tồn tại.
3. Kiểm tra output/log/artifact gốc của Live E2E `2026-12-02` trước khi tái sử dụng con số/tuyên bố từ README/verification docs.
4. Nếu upstream xác nhận `recursive` hoặc `public` semantics khác, cập nhật contract tests và docs trước khi đổi code; không đoán từ `gofile.io/api` snapshot sau cutoff.
5. Gateway replacement không thể đảm bảo atomic rename trên Gofile. Nếu DELETE không xác nhận, cần người vận hành kiểm tra folder/key để dọn duplicate an toàn.

## 5. Reproduction offline

```bash
PYTHONPATH=src python -m pytest -q tests/integration/test_management_wire.py
PYTHONPATH=src python -m pytest -q tests/unit/gateways/test_webdav.py tests/unit/gateways/test_s3_write_paths.py tests/unit/gateways/test_s3_multipart.py
python tools/dev.py check
```

Gate trên chỉ kiểm chất lượng worktree và test doubles/loopback; nó không gọi dịch vụ Gofile.