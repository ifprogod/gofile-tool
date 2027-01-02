# Tự động hóa miễn phí: thứ gì đang review kho này, và thứ gì cần một cú nhấp

Mọi kiểm tra trên trang này đều miễn phí. Điều cần phân biệt không phải giá, mà là *ai sở hữu cú
kích hoạt*: workflow trong kho chạy vì kho nói vậy, còn GitHub App chạy vì một owner đã cài nó một
lần, từ một trang mà workflow không thể với tới. Trang này giữ cả hai loại trong cùng một danh sách,
để loại thứ hai là một quyết định chứ không phải một tin đồn.

## 1. Các bước quét và review chạy từ kho này

| Workflow | Kích hoạt | Chứng minh điều gì | Chi phí |
|---|---|---|---|
| `ci.yml` | mỗi push, mỗi pull request | test và các cổng chất lượng trong `docs/development/workflow` | Miễn phí với kho công khai |
| `dependency-review.yml` | pull request có thay đổi manifest | một diff thêm advisory `high` hoặc `critical` sẽ làm đỏ pull request | Miễn phí, không cần secret |
| `workflow-audit.yml` | khi workflow hoặc `dependabot.yml` đổi, hằng tuần, chạy tay | `zizmor` soát các file workflow và cấu hình Dependabot, rồi đẩy phát hiện lên tab Security | Miễn phí, không cần secret |
| `image-scan.yml` | `Dockerfile`, `pyproject.toml`, hằng tuần, chạy tay | `trivy` tìm gói `HIGH` và `CRITICAL` có bản vá bên trong image mà bản phát hành đẩy lên | Miễn phí, không cần secret |
| `scorecard.yml` | hằng tuần, trên `main`, khi bảo vệ nhánh đổi | điểm OpenSSF Scorecard cho bảo vệ nhánh, phụ thuộc ghim, quyền token và bản phát hành ký | Miễn phí, không cần secret |
| `docker-validation.yml` | pull request, `main` | image build được và chạy read-only không mạng | Miễn phí |
| `check-links.yml` | hằng tuần, chạy tay | site tài liệu đã deploy không có link chết | Miễn phí |
| `pr-agent.yml` | pull request mở hoặc mở lại, lệnh `/review` | review bằng LLM trên route miễn phí, với chuỗi dự phòng năm route | Miễn phí, cần khoá OpenRouter miễn phí |

CodeQL, Dependabot và Socket Security cũng chạy, nhưng GitHub sở hữu cú kích hoạt của chúng: CodeQL và
Dependabot được cấu hình ngoài thư mục workflow, còn Socket Security là app đã cài. Chúng được liệt kê
trong `docs/development/verification`, vì trang này chỉ nói về thứ người đọc đổi được bằng cách sửa một
file ở đây.

## 2. Các bước quét đã tìm ra gì

Lần chạy `zizmor` cục bộ đầu tiên chính là lý do `workflow-audit.yml` tồn tại: nó tìm ra mười một thứ
trong các workflow viết tay — mười chỗ checkout để `GITHUB_TOKEN` nằm trong `.git/config` nơi artifact
tải lên có thể nhặt được, tất cả đã sửa bằng `persist-credentials: false`, và một trigger `issue_comment`
trong `pr-agent.yml` là cố ý, có hàng rào, và nay có lý do viết ngay cạnh trigger để người đọc sau thấy
lập luận thay vì tranh luận lại.

## 3. GitHub App cần một cú nhấp, không phải một pull request

Workflow không thể cài app. Đây là những lựa chọn miễn phí có review pull request, và mỗi cái cần owner
mở link một lần. Việc một mức giá cụ thể còn miễn phí hay không là quyết định của họ trên trang giá của
họ, nên điều kiện được nêu ra chứ không mặc định.

| App | Thêm được gì | Nơi bắt đầu cài |
|---|---|---|
| CodeRabbit | bình luận review theo từng dòng cho mỗi pull request | `https://coderabbit.ai` |
| Codex connector | bản tóm tắt review thứ hai kèm các phát hiện chưa xử lý | trang GitHub Marketplace của app Codex |
| Socket Security | review phụ thuộc tập trung vào rủi ro chuỗi cung ứng | `https://socket.dev` |
| Codacy | phân tích tĩnh và xu hướng coverage | `https://www.codacy.com` |
| DeepSource | phân tích tĩnh kèm bot tự sửa | `https://deepsource.com` |
| Sourcery | bình luận review dành riêng cho Python | `https://sourcery.ai` |

Hai trong số đó đã hoạt động ở đây: bình luận của chúng xuất hiện trên pull request của kho này, đó là
bằng chứng app đã được cài chứ không chỉ được gợi ý. Phần còn lại là quyết định của owner kho.

## 4. Thứ cố ý không thêm

- **Thêm một reviewer AI viết lại mô tả pull request hoặc đăng tóm tắt mỗi lần push.** Cái giá của bot
  review không phải số phút, mà là sự chú ý của người đọc: ba bot nói cùng một chuyện sẽ dạy người ta bỏ
  qua cả ba. `pr-agent.yml` review một lần cho mỗi pull request và `/review` để xin thêm một vòng.
- **Một máy quét secret bên cạnh cái có sẵn.** Secret scanning và push protection của GitHub miễn phí và
  đang bật với kho công khai; máy quét thứ hai chủ yếu báo lại đúng những chuỗi đó.
- **Một engine SAST thứ hai bên cạnh CodeQL.** CodeQL đã chạy trên `main` và trên pull request; thêm một
  engine với cơ sở dữ liệu khác là một cam kết bảo trì, không phải một thắng lợi miễn phí.
- **Bất cứ thứ gì cần khoá trả phí** — route miễn phí là ràng buộc mà reviewer được dựng quanh nó, và
  `docs/development/free-automation` là trang phải sửa trước nếu điều đó thay đổi.

## 5. Thêm một cái nữa

Bốn luật, tất cả do test giữ chứ không do review:

1. dòng đầu là `name:`, sau đó là khối comment có dòng `# Trigger:`;
2. mọi `uses:` ghim vào commit đủ 40 ký tự, không bao giờ là tag;
3. workflow được nêu trong `docs/development/workspace` ở cả hai ngôn ngữ, nếu không
   `tests/contract/tooling/test_docs_inventory.py` sẽ đỏ;
4. `actions/checkout` đặt `persist-credentials: false` trừ khi job push bằng thông tin đăng nhập git, mà
   không job nào ở đây làm vậy.
