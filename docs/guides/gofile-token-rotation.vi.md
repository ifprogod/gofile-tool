# Website token của Gofile đổi khi nào và vì sao tool tải vỡ (`0.2.4`)

Nhiều tool Gofile chết trong 2026 cùng một lý do: chúng hardcode một cách sinh header `X-Website-Token`, rồi trang web đổi. Trang này giải thích token là gì, cái gì thực sự đổi, cách tự kiểm tra toolchain của bạn, và `gofile-tool` làm khác thế nào — với số đo lấy ngày `2026-12-16`, không phải phỏng đoán.

- Bản tiếng Anh: [Gofile website token rotation in 2026 — and why downloaders keep breaking](gofile-token-rotation.en.md).
- Liên quan: [Xử lý sự cố §3 `WEBSITE_TOKEN_UNAVAILABLE`](troubleshooting.vi.md) · [Cài đặt và extras](installation.vi.md).

> **Client không chính thức.** `gofile-tool` là dự án độc lập, không liên kết hay được bảo trợ bởi gofile.io. Mọi số dưới đây đo trên script công khai của trang với token giả; không gọi tài khoản hay API nào.

## 1. Website token là gì

Web app của Gofile sinh header `X-Website-Token` bằng cách **thực thi một phần JavaScript của chính nó** (`wt.obf.js` — "website token") trong trình duyệt. Bất cứ thứ gì nói chuyện với Gofile ngoài app chính thức — script, CLI, downloader — phải lặp lại bước đó hoặc bị từ chối.

Từ chối không phải lúc nào cũng giống lỗi auth. Cùng một token hỏng lộ ra thành:

| Triệu chứng dịch vụ trả | Nghĩa thật |
|---|---|
| HTTP `401`/`403` + `error-notPremium` | Phân loại `ACCESS_DENIED` — dịch vụ có thể trả lời thế cả với nội dung không tồn tại, nên **không** xác nhận nội dung có tồn tại |
| `error-notPremium` không kèm `401`/`403` | `PREMIUM_REQUIRED` — hạn chế hạng tài khoản thật |
| HTTP `401` + `error-token` / `error-wrongToken` | Thiếu hoặc hết hạn website token |
| Tool treo rồi chết với "browser timed out" | Đường sinh token kiểu Chromium cũ không còn kịp nữa |

## 2. Cái gì đã đổi (võng vẫn đổi)

- Script trang `wt.obf.js` bị **mờ hoá và re-roll**; hardcode logic trích xuất từ bản cũ là bom hẹn giờ. Đo ngày `2026-12-16`, script công khai dài `35.321` byte.
- Môi trường thực thi script ngày càng khắt khe hơn: sandbox, thời gian fetch, kỳ vọng header đều dịch chuyển. Dự án mở trình duyệt thật cho từng request sụp trước — một uploader nổi ghi **BROKEN từ 3/2026** vì phụ thuộc đường sinh token cũ (xem [danh sách hệ sinh thái](../ecosystem/gofile-projects.md)).
- Vỡ lan theo mẫu: sinh token thất bại → client thử lại cùng đường thất bại → request chạm rate limit hoặc tường auth → người dùng thấy "Gofile lại đổi" trong khi lỗi thật là chiến lược sinh token đã cũ.

## 3. `gofile-tool` sinh token thế nào (đo thật)

`gofile-tool` có ba chế độ auth; chế độ khuyến nghị thực thi `wt.obf.js` trong **sandbox QuickJS nhúng ngay trong tiến trình** — không Chromium, không X11, không mạng ngoài lúc tải script:

| Chế độ | Cơ chế | Chi phí đo được (máy này, `2026-12-16`, n=7, token giả, không API) |
|---|---|---|
| `--auth-mode quickjs` | QuickJS eval `wt.obf.js` in-process, trần RAM `64 MiB` | fetch `127,6 ms` median · eval `82,7 ms` median · **tổng `208,9 ms` median** |
| `--auth-mode browser` | Chromium headless qua Playwright | hàng trăm ms cộng cài trình duyệt ~300 MB; hay timeout trong container hạn chế |
| `--auth-mode api` | bỏ qua hoàn toàn website token | ~0 ms; quyền tài khoản/hạng vẫn áp dụng |

Các con số này tái lập đúng claim đã công bố của dự án (~80 ms eval / ~210 ms lần đầu) từ script công khai thô. Token được cache trong tiến trình tối đa 10 phút, nên transfer dài chỉ trả chi phí một lần, không phải mỗi request. `--auth-mode auto` (mặc định) ưu tiên QuickJS, rơi về browser nếu cần.

## 4. Tự kiểm tra toolchain trong 5 phút

```bash
gft doctor --local --json
gft doctor --auth-mode quickjs --json
```

- `doctor --local` hoàn toàn ngoại tuyến: báo extra nào (`quickjs`, `playwright`, `cryptography`, `mcp`) đã cài, không đụng mạng, không tạo tài khoản.
- `doctor --auth-mode quickjs` thử đúng đường sinh token quan trọng.
- Nếu request thật sau đó lỗi `WEBSITE_TOKEN_UNAVAILABLE` (exit `6`), đọc [troubleshooting §3](troubleshooting.vi.md): cài `[quickjs]`, truyền `--auth-mode quickjs`, bỏ mọi workaround `--browser-no-sandbox`.

Với tool khác bạn đang dùng, câu hỏi tương ứng là: *chúng còn thực thi `wt.obf.js` hiện hành, hay bản copy cache? Có mở trình duyệt mỗi request không? Dự án cập nhật sau 3/2026 chưa?* Nếu câu cuối là "chưa", hãy coi như đã hỏng.

## 5. Quy tắc thiết kế sống sót qua lần đổi tới

1. **Không bao giờ hardcode trích xuất token.** Tải và thực thi script *hiện hành* (QuickJS) hoặc ủy quyền cho đường trình duyệt được bảo trì.
2. **Cẩn thận với `error-notPremium`.** Chỉ biến thể không kèm `401`/`403` mới là "hạn mức hạng"; kèm `401`/`403` thì là lỗi truy cập, không tiết lộ gì về sự tồn tại của nội dung.
3. **Thất bại bằng mã lỗi, không phải stack trace.** `gofile-tool` quy mọi lỗi về `error.code` + exit ổn định (`WEBSITE_TOKEN_UNAVAILABLE` → `6`, `AUTH_REQUIRED` → `3`, …) để pipeline rẽ theo mã, không theo chuỗi.
4. **Cache token nhưng phải hết hạn.** Mười phút khớp với dung nạp của chính trang; mặc định không ghi website token ra đĩa.
5. **Giữ đường dry-run.** `--auth-mode api` cộng lập kế hoạch ngoại tuyến (`gft upload --dry-run`) cho phép CI kiểm chứng phần lớn pipeline kể cả khi sinh token đang sập.

## 6. Đọc tiếp

- [Câu hỏi thường gặp](faq.vi.md) · [Upload từ dòng lệnh](cli-upload.vi.md)
- [Cài đặt: extra `[quickjs]`](installation.vi.md) · [Tham số auth của Python SDK](python-sdk.vi.md)
- [Hệ sinh thái công cụ Gofile — cái gì còn chạy](../ecosystem/gofile-projects.md)
