# Hệ sinh thái công cụ Gofile, danh sách đầy đủ

**Ảnh chụp được ghi ngày 2026-12-15.** Đây là ngày sau ngày audit hiện tại `2026-12-04`; dữ liệu, stars, giấy phép, commit dates và số lượng chưa được xác minh trong audit này. Không dùng như snapshot đã kiểm chứng cho ngày hiện tại cho đến khi nguồn/ngày được làm rõ.

Tài liệu này là **danh sách tra cứu**, không phải khuyến nghị sử dụng. Mọi dự án thuộc về tác giả của chúng và giữ giấy phép riêng. `gofile-tool` là client không chính thức, không liên kết với Gofile và không được Gofile bảo trợ. Xem [so sánh và ghi công trong README](https://github.com/ifprogod/gofile-tool/blob/main/README.vi.md) để biết dự án nào nên dùng cho việc gì.

## Link chết sau ảnh chụp

Kiểm tra lại ngày `2026-12-20` và lần nữa ngày `2026-12-31`: `10` link dự án GitHub bên dưới không
còn phân giải — chủ dự án đã xoá hoặc đổi tên kho mã từ thời điểm ảnh chụp. Các dòng vẫn giữ nguyên
như đã ghi; link là bản ghi chứ không phải con trỏ sống.

| Dự án đã ghi | Đã kiểm |
|---|---|
| `Eksess1/gofile-downloader` | `404` (2026-12-20) |
| `Eltigani-web/getit` | `404` (2026-12-20) |
| `JonathanHaas/popcorn-jawn` | `404` (2026-12-31) |
| `Micky014/gofile` | `404` (2026-12-20) |
| `ericcug/gofile-web` | `404` (2026-12-31) |
| `matrixlolz/rdp-old` | `404` (2026-12-31) |
| `rdnkarchiver/gofile-client` | `404` (2026-12-20) |
| `rdnkarchiver/gofile-dl` | `404` (2026-12-20) |
| `sheikhmehraann/gofile-fast-link-transfer` | `404` (2026-12-31) |
| `steewbsd/gofilego` | `404` (2026-12-20) |
| `sumitvoid/gofile` | `404` (2026-12-31) |
| `sumitvoid/youtube-downloader` | `404` (2026-12-31) |

Lần chạy `2026-12-31` gần nhất đo cả trang: trong `437` đích ngoài, `416` trả `200`, `9` là chặn
bot (`npmjs.com` `403`, `429` do giới hạn tần suất, `crates.io` trả `404` trên HTML cho client tự
động) chứ không phải trang đã mất, và `12` còn lại là các dòng ở trên. Những lần chạy trước đó cùng
ngày, khi chưa phát hiện từng dòng mới, thấy `433` và `431` đích với `11` và `10` dòng đã ghi. Lần
chạy `2026-12-20` báo `414` trên `432` trả `200` với `18` chặn bot. GitHub giới hạn tần suất khi bị
hỏi hàng trăm repo một lượt, nên một lần kiểm tra trả nhiều `429` là lần bị chặn, không phải cả
trang link chết; mọi dòng thêm sau ảnh chụp đều được xác nhận tay bằng User-Agent trình duyệt
trước khi ghi vào đây. `matrixlolz/rdp-old` vẫn còn tài khoản chủ nhưng repo trả `404`, và
`JonathanHaas/popcorn-jawn` cũng trả `404` từ REST API, nên không phải bộ lọc bot nói.

## Cách thu thập

- **Nguồn:** GitHub Search API (14 truy vấn theo tên, mô tả, chủ đề, nội dung README và `api.gofile.io`), PyPI,
  npm, crates.io, pkg.go.dev, GitLab và MCP registry, tất cả truy vấn trong ngày 2026-12-15.
- **Quy trình:** `1.585` kho mã được quét → `632` kho có dấu hiệu là công cụ Gofile → `575` kho được clone nông
  (`--depth 1`) để đọc mã nguồn → giữ lại kho **có mã hoặc tài liệu làm việc trực tiếp với `gofile.io`**
  (endpoint `api.gofile.io` / `upload.gofile.io`, link `gofile.io/d/…`, hoặc import thư viện client Gofile).
- **Kết quả:** `353` dự án, `241` dự án lấy Gofile làm chủ đề chính và `112` công cụ
  đa dịch vụ có hỗ trợ Gofile. Trong đó `25` dự án có từ 10 sao trở lên và `198` dự án không có
  giấy phép.
- **Ngôn ngữ phổ biến nhất:** Python (177), Shell (35), JavaScript (33), TypeScript (19), Go (17), HTML (15), Rust (9), .py (7).

## Tiêu chí loại trừ

Các kho mã sau **không** có trong danh sách và `gofile-tool` không học hỏi hay sao chép từ chúng:

- kho mà README hoặc mô tả quảng cáo/tích hợp cơ chế vượt giới hạn của dịch vụ (bypass), bẻ khoá, dò mật khẩu
  hoặc khai thác lỗ hổng;
- kho có nội dung người lớn trong mô tả hoặc README;
- kho có dấu hiệu mã độc (stealer, grabber, RAT, binder, công cụ cheat);
- kho trùng tên nhưng không liên quan tới `gofile.io` (ví dụ thư viện xử lý file của ngôn ngữ Go, máy chủ file
  tự dựng, công cụ phát hiện kiểu file);
- kho chỉ nhắc tới `gofile.io` trong một liên kết hoặc dữ liệu thử nghiệm mà không dùng dịch vụ.

## Cách đọc bảng

| Cột | Ý nghĩa |
|---|---|
| Dự án | `chủ sở hữu/tên kho` trên GitHub (liên kết tới kho mã) |
| ★ | Số sao tại thời điểm chụp; sẽ thay đổi theo thời gian |
| Ngôn ngữ | Ngôn ngữ chính theo GitHub (hoặc phần mở rộng chiếm ưu thế) |
| Giấy phép | SPDX theo GitHub hoặc file `LICENSE`; **“không có” nghĩa là mặc định mọi quyền được bảo lưu** — không được sao chép mã khi chưa được phép |
| Commit gần nhất | Ngày commit mới nhất trong bản clone nông; dự án lâu không cập nhật có thể đã hỏng khi Gofile đổi API |
| LOC | Số dòng mã đếm sơ bộ trong các file mã nguồn (không tính dữ liệu, ảnh, file nhị phân) |
| Mô tả | Mô tả do chính tác giả viết trên GitHub, giữ nguyên văn và rút gọn |

## 1. Dự án lấy Gofile làm chủ đề chính (241)

Tên kho hoặc mô tả nhắc trực tiếp tới Gofile.

| Dự án | ★ | Ngôn ngữ | Giấy phép | Commit gần nhất | LOC | Mô tả (nguyên văn) |
|---|---:|---|---|---|---:|---|
| [ltsdw/gofile-downloader](https://github.com/ltsdw/gofile-downloader) | 410 | Python | GPL-3.0 | 2026-09-29 | 982 | Download files from https://gofile.io |
| [rkwyu/gofile-dl](https://github.com/rkwyu/gofile-dl) | 160 | Python | MIT | 2026-05-04 | 417 | Download all directories and files in Gofile (gofile.io) as a batch |
| [Lysagxra/GoFileDownloader](https://github.com/Lysagxra/GoFileDownloader) | 139 | Python | GPL-3.0 | 2026-09-19 | 1.491 | Efficient downloader for GoFile |
| [Sushrut1101/GoFile-Upload](https://github.com/Sushrut1101/GoFile-Upload) | 69 | Shell | không có | 2024-09-07 | 27 | A Simple Script to upload Files to gofile.io via Terminal (CLI). Written in Bash. |
| [fayasnoushad/gofile-bot](https://github.com/fayasnoushad/gofile-bot) | 58 | Python | MIT | 2025-11-06 | 210 | A telegram media to gofile bot |
| [martadams89/gofile-dl](https://github.com/martadams89/gofile-dl) | 48 | Python | MIT | 2026-12-14 | 4.262 | Download all directories and files in Gofile (gofile.io) as a batch |
| [sim0n00ps/GoFile-DL](https://github.com/sim0n00ps/GoFile-DL) | 36 | C# | không có | 2023-11-03 | 936 | Simple Tool to download GoFile albums with Password support, written in C# |
| [Alyetama/Gofile](https://github.com/Alyetama/Gofile) | 34 | HTML | không có | 2026-06-25 | 376 | 🚀 A fast, friendly Python CLI & wrapper for the Gofile.io upload API. |
| [xersbtt/ultimate-downloader-colab](https://github.com/xersbtt/ultimate-downloader-colab) | 34 | Python | MIT | 2026-12-12 | 116.902 | 🚀 Google Colab tool for downloading media from Gofile, Pixeldrain, Mega, YouTube, and Real-Debrid to Google Drive with… |
| [partiallywritten/Gofile2](https://github.com/partiallywritten/Gofile2) | 31 | Python | MIT | 2026-03-28 | 1.962 | An API Wrapper for Gofile API |
| [RajShree1854/Gofile](https://github.com/RajShree1854/Gofile) | 28 | Shell | GPL-3.0 | 2025-05-06 | 75 | Gofile Upload Support in Terminal |
| [gautamajay52/pygofile](https://github.com/gautamajay52/pygofile) | 25 | Python | MIT | 2021-08-03 | 389 | Asynchronous Python Wrapper for the GoFile API |
| [ShivangKakkar/GoFileBot](https://github.com/ShivangKakkar/GoFileBot) | 22 | Python | AGPL-3.0 | 2021-10-05 | 531 | — |
| [xcscxr/gofile-dl](https://github.com/xcscxr/gofile-dl) | 22 | Python | không có | 2022-04-13 | 65 | Gofile DL generator |
| [totallynotdavid/megaloader](https://github.com/totallynotdavid/megaloader) | 21 | Python | Apache-2.0 | 2026-12-05 | 23.173 | Download from GoFile, Bunkr, PixelDrain, Cyberdrop, and more |
| [j0rd1s3rr4n0/FileUploader](https://github.com/j0rd1s3rr4n0/FileUploader) | 19 | Python | MIT | 2026-06-10 | 4.111 | Python Script for Automated File Uploads and Downloads to Anonfiles, Bayfiles, GoFile, and More |
| [leenc123/gopeed-extension-gofile](https://github.com/leenc123/gopeed-extension-gofile) | 18 | JavaScript | không có | 2025-11-11 | 6.406 | 一个gofile下载器拓展 |
| [littleweirdlab0514-web/NASDROP](https://github.com/littleweirdlab0514-web/NASDROP) | 16 | Python | MIT | 2026-10-18 | 13.737 | Synology DSM package that downloads GigaFile, GoFile, and Pixeldrain share links directly to your NAS |
| [m0bb1n/gofilepy](https://github.com/m0bb1n/gofilepy) | 10 | Python | MIT | 2024-09-21 | 4.882 | Unofficial Gofile api wrapper |
| [alexmi256/gofile-uploader](https://github.com/alexmi256/gofile-uploader) | 9 | Python | MIT | 2026-08-21 | 2.083 | Gofile.io uploader supporting parallel uploads |
| [inactive9083745/gofile](https://github.com/inactive9083745/gofile) | 8 | Python | MIT | 2022-01-20 | 223 | — |
| [lisalee23042605/kgmusicbot](https://github.com/lisalee23042605/kgmusicbot) | 8 | Python | không xác định | 2026-08-16 | 1.282 | 基于酷狗概念版（Kugou Concept）API 的音乐搜索、下载工具。支持扫码登录、Hi-Res 无损下载、歌词/封面内嵌、Gofile 大文件分享。 |
| [steewbsd/gofilego](https://github.com/steewbsd/gofilego) | 7 | Go | MIT | 2020-05-28 | 263 | Golang library wrapper around Gofile.io's upload API |
| [Iulian-Liviu/gofile-cli](https://github.com/Iulian-Liviu/gofile-cli) | 6 | C# | không có | 2023-02-02 | 485 | gofile-cli is a command line tool that allows you to easily upload files to the GoFile service (https://gofile.io/) dir… |
| [sya-ri/Gofile.kt](https://github.com/sya-ri/Gofile.kt) | 5 | Kotlin | Apache-2.0 | 2024-06-10 | 3.583 | Kotlin wrapper for the Gofile.io API |
| [iGwkang/gopeed-extension-gofile](https://github.com/iGwkang/gopeed-extension-gofile) | 4 | JavaScript | MIT | 2026-07-17 | 5.746 | Gopeed 插件：自动解析并下载 Gofile 分享链接 |
| [TheBabaYaga0502/uploaders](https://github.com/TheBabaYaga0502/uploaders) | 4 | Python | không có | 2026-01-27 | 2.385 | GoFile , Pixeldrain , 1fichier python uploader scripts |
| [WebStaticCS/GoFile-Direct-Link](https://github.com/WebStaticCS/GoFile-Direct-Link) | 4 | Python | không có | 2025-05-11 | 252 | Gofile.io Direct Link Download |
| [yyyywaiwai/gofile-dl](https://github.com/yyyywaiwai/gofile-dl) | 4 | JavaScript | không có | 2026-07-05 | 1.406 | Download every file from a Gofile folder using the public share page. |
| [alex-away/tg-ytdl-gofile](https://github.com/alex-away/tg-ytdl-gofile) | 3 | Python | không có | 2024-12-30 | 1.663 | Telegram bot for downloading YouTube content and automatic gofile uploads for large files |
| [CrazyCoder009/FileSharing-API-Client](https://github.com/CrazyCoder009/FileSharing-API-Client) | 3 | Python | không có | 2020-10-08 | 27 | Upload your files via this free API client connected to gofile.io |
| [freeman649/Gofile-Easy-Uploader](https://github.com/freeman649/Gofile-Easy-Uploader) | 3 | JavaScript | không có | 2026-04-14 | 893 | This small nodejs script allows you to add a small option in your menu to upload directly to gofile |
| [hari-python/gofile-io-api](https://github.com/hari-python/gofile-io-api) | 3 | Python | không có | 2021-09-29 | 81 | Learning Python |
| [jerowang/node-gofile](https://github.com/jerowang/node-gofile) | 3 | JavaScript | không có | 2020-09-03 | 3.114 | A gofile.io API wrapper written in Node.js. Documentation: |
| [MoonWalker440/Tosho-Drops](https://github.com/MoonWalker440/Tosho-Drops) | 3 | Kotlin | không có | 2026-12-10 | 12.098 | Tosho Drops is an Android application designed to make discovering, downloading, streaming, and sharing anime releases… |
| [niuhuan/gofile](https://github.com/niuhuan/gofile) | 3 | Go | không có | 2022-10-23 | 439 | gofile.io api for golang |
| [NohamR/GoFileCLI](https://github.com/NohamR/GoFileCLI) | 3 | Python | không có | 2025-10-08 | 977 | A CLI to upload and download from https://gofile.io/ |
| [Ognisty321/gofile-cli](https://github.com/Ognisty321/gofile-cli) | 3 | Shell | MIT | 2026-11-16 | 2.159 | A simple and flexible Bash CLI for interacting with the Gofile.io API |
| [snowx-dev/gofile-downloader](https://github.com/snowx-dev/gofile-downloader) | 3 | Python | Apache-2.0 | 2026-06-12 | 213 | Quick script to batch download large gofile.io archives |
| [waffle-lord/GoFileSharp](https://github.com/waffle-lord/GoFileSharp) | 3 | C# | GPL-3.0 | 2024-04-16 | 2.692 | A .NET library for the GoFile API written in C# |
| [wsnlndrv/Gui-for-gofile-downloader](https://github.com/wsnlndrv/Gui-for-gofile-downloader) | 3 | Python | GPL-3.0 | 2024-07-15 | 681 | — |
| [DinuthInduwara/OC.GoFile-Uploading-Telegram-Bot](https://github.com/DinuthInduwara/OC.GoFile-Uploading-Telegram-Bot) | 2 | Python | không có | 2021-12-09 | 234 | — |
| [fdkevin0/gofile-downloader](https://github.com/fdkevin0/gofile-downloader) | 2 | Go | không có | 2025-11-20 | 1.003 | — |
| [itzenzy2/GoFileMasterBot](https://github.com/itzenzy2/GoFileMasterBot) | 2 | Python | không có | 2025-07-27 | 395 | A Telegram bot that upload files to GoFile.io and download entire folders from GoFile.io to Telegram. |
| [k1ngcool/MirrorFiles](https://github.com/k1ngcool/MirrorFiles) | 2 | Python | không có | 2023-06-16 | 86 | Upload files to 18 Anonfiles-Mirrors and gofile.io and file.io |
| [kavinduchamiran/gofile-downloader](https://github.com/kavinduchamiran/gofile-downloader) | 2 | Python | GPL-3.0 | 2021-12-21 | 158 | Python module to download all media from a GoFile gallery. |
| [khodekhadem/gofile-uploader](https://github.com/khodekhadem/gofile-uploader) | 2 | Python | không có | 2021-04-14 | 23 | simple gofile uploader whit python |
| [masked8knights/Download-Manager](https://github.com/masked8knights/Download-Manager) | 2 | Python | MIT | 2026-10-21 | 10.073 | Desktop download manager: qBittorrent search to Torbox to GoFile, one folder per release, one share link |
| [mrx7014/GoFile-Uploder-Website](https://github.com/mrx7014/GoFile-Uploder-Website) | 2 | TypeScript | MIT | 2026-10-15 | 23.822 | A clean, fast web interface for uploading files to GoFile and getting a shareable link in seconds. |
| [NichtStudioCode/GoFile4j](https://github.com/NichtStudioCode/GoFile4j) | 2 | Java | MIT | 2020-10-24 | 476 | A java wrapper for the GoFile.io API |
| [officialputuid/GoFileCLI](https://github.com/officialputuid/GoFileCLI) | 2 | Shell | không có | 2025-10-14 | 319 | Quickly upload and download with GoFile.io. |
| [Pratyay360/blueee-os](https://github.com/Pratyay360/blueee-os) | 2 | Shell | MIT | 2026-11-25 | 793 | https://gofile.io/d/Q6Cp6x |
| [sethbang/gofile-cl](https://github.com/sethbang/gofile-cl) | 2 | Shell | không có | 2024-08-14 | 1.482 | Bash script for command line file actions using api for gofile.com storage. |
| [tanvirr007/gofile](https://github.com/tanvirr007/gofile) | 2 | Shell | không có | 2025-02-28 | 188 | A simple Bash script to upload files to gofile.io via the terminal (CLI) |
| [WishMelz/gFile](https://github.com/WishMelz/gFile) | 2 | Vue | không có | 2022-12-29 | 923 | 免费在线文件储存基于gofile.io https://wishmelz.github.io/gFile/#/ |
| [aeongdesu/gofile.js](https://github.com/aeongdesu/gofile.js) | 1 | .yml | MIT | 2022-04-20 | 64 | Implement gofile.io API including secret api |
| [AliMehdiAbdi/Gofile-upload](https://github.com/AliMehdiAbdi/Gofile-upload) | 1 | Python | MIT | 2025-03-25 | 143 | — |
| [almightygodthor/gofile_script](https://github.com/almightygodthor/gofile_script) | 1 | Shell | không có | 2026-09-25 | 151 | — |
| [Bro7777/EZDownloader-bot](https://github.com/Bro7777/EZDownloader-bot) | 1 | Python | không có | 2025-11-22 | 701 | 🎵 Download videos and audio from any URL through a Discord bot – powered by yt-dlp, ffmpeg, and Gofile! |
| [comrademedic/GofileReuploader](https://github.com/comrademedic/GofileReuploader) | 1 | Python | không có | 2022-04-25 | 383 | — |
| [davidroman0O/gofile](https://github.com/davidroman0O/gofile) | 1 | Go | không có | 2025-12-01 | 6.193 | — |
| [DeWarexd/USBSPY](https://github.com/DeWarexd/USBSPY) | 1 | Python | không có | 2025-03-30 | 179 | A Python script that automatically detects connected USB flash drives, creates encrypted backups of their contents, upl… |
| [DolphyWind/Gofile-Api-Wrapper](https://github.com/DolphyWind/Gofile-Api-Wrapper) | 1 | Python | MIT | 2020-09-24 | 305 | Unofficial gofile.io api wrapper |
| [dreamyoak/gofile-uploader](https://github.com/dreamyoak/gofile-uploader) | 1 | Python | không có | 2023-03-06 | 15 | fastest gofile uploader real |
| [dreamyoak/Gofile-uploader-cpp](https://github.com/dreamyoak/Gofile-uploader-cpp) | 1 | C++ | không có | 2023-04-02 | 129 | the best c++ gofile uploader |
| [garnajee/gofilepy](https://github.com/garnajee/gofilepy) | 1 | Python | MIT | 2026-02-15 | 871 | A Python library and CLI tool for gofile.io |
| [KasimKaizer/gofileioupload](https://github.com/KasimKaizer/gofileioupload) | 1 | Go | MIT | 2025-05-19 | 305 | A simple package to upload files to gofile.io |
| [KINGSTABLE/GOFILE-BOT](https://github.com/KINGSTABLE/GOFILE-BOT) | 1 | Python | không có | 2026-04-28 | 3.984 | — |
| [Kurotodev/gofile-free-api](https://github.com/Kurotodev/gofile-free-api) | 1 | JavaScript | MIT | 2026-08-12 | 2.292 | Zero-cost Node.js backend wrapper for Gofile guest uploads, links, content lookup, and downloads |
| [LeGrizzly/Gofile](https://github.com/LeGrizzly/Gofile) | 1 | TypeScript | không có | 2026-12-04 | 3.764 | A NodeJS wrapper for the Gofile.co API |
| [lol219/BetterUploads](https://github.com/lol219/BetterUploads) | 1 | JavaScript | không có | 2022-01-24 | 1.273 | A BetterDiscord Plugin (Fixed version of an old repo) that it has Aditionnal Tools to upload or scan files to discord (… |
| [Mewnyers/gofile-downloader](https://github.com/Mewnyers/gofile-downloader) | 1 | Python | GPL-3.0 | 2026-08-15 | 1.169 | Download files from https://gofile.io |
| [mrx7014/GofileUploader-TGBot](https://github.com/mrx7014/GofileUploader-TGBot) | 1 | Python | MIT | 2026-10-01 | 1.099 | A single-file Telegram bot that uploads whatever you send it to [GoFile] (https://gofile.io) and replies with the downl… |
| [notauthorisedxd/gofile-package](https://github.com/notauthorisedxd/gofile-package) | 1 | JavaScript | không có | 2024-12-09 | 3.929 | NPM package for Node.JS to communicate with gofile.io |
| [nullvm6/gofile_upload_script](https://github.com/nullvm6/gofile_upload_script) | 1 | Shell | không có | 2026-01-22 | 281 | — |
| [plutack/go-gofile](https://github.com/plutack/go-gofile) | 1 | Go | MIT | 2026-06-21 | 968 | A Go client for interacting with gofile.io API endpoints. |
| [Samridh212/File_Uploader_goFile](https://github.com/Samridh212/File_Uploader_goFile) | 1 | Python | không có | 2023-09-13 | 68 | — |
| [SaumitraLohokare/anonymous-fileshare](https://github.com/SaumitraLohokare/anonymous-fileshare) | 1 | TypeScript | không có | 2022-07-17 | 310 | Share files anonymously with anyone using the GoFile API. |
| [shivam1608/GoFile4Java](https://github.com/shivam1608/GoFile4Java) | 1 | Java | MIT | 2021-04-21 | 573 | The most light weight and stable library to wrap GoFile.io API made with Java |
| [Sighyu/GoFileBigUpload](https://github.com/Sighyu/GoFileBigUpload) | 1 | TypeScript | không có | 2026-03-11 | 324 | Automatically uploads large files to GoFile when they go over Discord's upload limit, and then pastes the download link… |
| [soukied/gofile.io-to-zip](https://github.com/soukied/gofile.io-to-zip) | 1 | JavaScript | MIT | 2021-05-27 | 109 | Plugin for a functional 'Create Zip' feature on Gofile.io |
| [stwanubhav/Gofile_FileTransfer_Client](https://github.com/stwanubhav/Gofile_FileTransfer_Client) | 1 | HTML | MIT | 2026-06-20 | 2.555 | — |
| [tanbaycu/file-exchange-manager](https://github.com/tanbaycu/file-exchange-manager) | 1 | Python | MIT | 2026-11-26 | 427 | Công cụ Python quản lý và chia sẻ file thông qua API của Google Drive và GoFile. |
| [TesaCze/Vencord-MaxFileSizeOverride](https://github.com/TesaCze/Vencord-MaxFileSizeOverride) | 1 | TypeScript | không có | 2025-03-03 | 88 | Vencord user plugin that allows overriding the max file upload size using GoFile API. |
| [themrsami/GoFile-To-GoogleDrive-Downloader-Remotely-for-Google-Collab](https://github.com/themrsami/GoFile-To-GoogleDrive-Downloader-Remotely-for-Google-Collab) | 1 | Jupyter Noteb… | không có | 2025-04-30 | 326 | This is a Python script for downloading files from GoFile on Google Colab. It allows you to easily download files from… |
| [xxmisaoxx/GoFileDownloader](https://github.com/xxmisaoxx/GoFileDownloader) | 1 | Go | GPL-3.0 | 2026-08-22 | 3.109 | ⚡ High-speed GoFile desktop downloader with multi-threaded Goroutines, folder crawling, batch link export, and modern U… |
| [yaGatito/gofile](https://github.com/yaGatito/gofile) | 1 | Go | MIT | 2025-12-23 | 697 | Remote storage |
| [yoefun/GofilePan](https://github.com/yoefun/GofilePan) | 1 | Rust | GPL-3.0 | 2026-05-18 | 2.355 | — |
| [404ProgramNotFound/apiWrap-Gofile](https://github.com/404ProgramNotFound/apiWrap-Gofile) | 0 | JavaScript | MIT | 2021-03-02 | 752 | api wrapper for Gofile api |
| [911218sky/gofile-skill](https://github.com/911218sky/gofile-skill) | 0 | Python | MIT | 2026-12-02 | 408 | GoFile agent skill: guest tokens, uploads, quotas, full REST API reference |
| [Abdo-omran2206/Gofilecli](https://github.com/Abdo-omran2206/Gofilecli) | 0 | Python | không có | 2026-11-27 | 2.390 | The missing command-line companion for GoFile.io. Upload files, manage your account, and track your history straight fr… |
| [actions-marketplace-validations/7jari_gofile-upload](https://github.com/actions-marketplace-validations/7jari_gofile-upload) | 0 | Shell | không có | 2026-08-30 | 222 | — |
| [actions-marketplace-validations/Edmondi-Kacaj_gofile-upload-action](https://github.com/actions-marketplace-validations/Edmondi-Kacaj_gofile-upload-action) | 0 | TypeScript | không xác định | 2026-10-16 | 3.704 | — |
| [Adarsh0127-Elite/gofile](https://github.com/Adarsh0127-Elite/gofile) | 0 | Shell | không có | 2026-01-12 | 188 | — |
| [adigeo08/gofile-cf-downloader](https://github.com/adigeo08/gofile-cf-downloader) | 0 | JavaScript | không có | 2026-09-09 | 2.063 | Cloudflare Worker proxy for GoFile, designed to safely expose file listings and downloads to browser clients. It accept… |
| [akram-arc/GoFile](https://github.com/akram-arc/GoFile) | 0 | Shell | không có | 2026-10-07 | 32 | — |
| [aldan9610/go-gofile](https://github.com/aldan9610/go-gofile) | 0 | Go | MIT | 2026-11-15 | 1.848 | Gofile client library and CLI for Go, inspired by go-pixeldrain |
| [amachang/gofile_api](https://github.com/amachang/gofile_api) | 0 | Rust | không có | 2024-03-17 | 1.190 | — |
| [aminelazz/aio-dl](https://github.com/aminelazz/aio-dl) | 0 | Python | không có | 2026-11-30 | 6.465 | Universal asynchronous download manager for HTTP, Torrents, YouTube, Google Drive, Mega, Gofile, Buzzheavier, Pixeldrai… |
| [Angels-Ray/goFile](https://github.com/Angels-Ray/goFile) | 0 | HTML | không có | 2025-02-20 | 252 | — |
| [antnardo/synologygofilehosting](https://github.com/antnardo/synologygofilehosting) | 0 | Python | MIT | 2026-09-26 | 789 | Enables Download Station to download gofile.io links (https://gofile.io/d/{id}) directly, without going through a brows… |
| [Arased/gofile-cli](https://github.com/Arased/gofile-cli) | 0 | Python | GPL-3.0 | 2024-02-28 | 1.449 | — |
| [arsynox/Mega-gofile-bot](https://github.com/arsynox/Mega-gofile-bot) | 0 | Python | MIT | 2025-08-16 | 820 | — |
| [arsynox/mega-gofilebot](https://github.com/arsynox/mega-gofilebot) | 0 | Python | MIT | 2025-08-16 | 486 | — |
| [ArthurM577/graball-rs](https://github.com/ArthurM577/graball-rs) | 0 | Rust | MIT | 2026-12-12 | 4.624 | Download anything, fast. A tiny (~6 MB) Rust download manager for MEGA, Gofile, Pixeldrain, MediaFire, Google Drive, Dr… |
| [ashendilsara100-stack/gofile.io-download](https://github.com/ashendilsara100-stack/gofile.io-download) | 0 | Python | Apache-2.0 | 2026-02-20 | 501 | — |
| [ashendilsara100-stack/gofile.io-downloader](https://github.com/ashendilsara100-stack/gofile.io-downloader) | 0 | Python | Apache-2.0 | 2026-02-18 | 323 | Gofile.io Download in Telegram |
| [ayush-prasad15/gofile-to-gdrive-colab](https://github.com/ayush-prasad15/gofile-to-gdrive-colab) | 0 | Jupyter Noteb… | không có | 2024-07-26 | 100 | Using Google colab to upload gofile.io files on gdrive |
| [b0tTest/GoFile](https://github.com/b0tTest/GoFile) | 0 | Python | MIT | 2021-09-22 | 104 | — |
| [biplobhasan2070/gofilebot](https://github.com/biplobhasan2070/gofilebot) | 0 | Python | MIT | 2025-06-07 | 2.034 | — |
| [bntxperses/gofile_upload](https://github.com/bntxperses/gofile_upload) | 0 | Shell | không có | 2025-10-28 | 93 | — |
| [brayhandeaza/windows-gofile-uploader](https://github.com/brayhandeaza/windows-gofile-uploader) | 0 | Python | không có | 2026-11-24 | 3.743 | Standalone Windows uploader for streaming original Webtor files to GoFile |
| [chnd372/ultimate-downloader-fix](https://github.com/chnd372/ultimate-downloader-fix) | 0 | Python | MIT | 2026-07-20 | 71.114 | Fixed Gofile downloader — dynamic X-Website-Token + password support + recursive folders |
| [choyeun/gofile-uploader](https://github.com/choyeun/gofile-uploader) | 0 | Python | không có | 2024-03-01 | 50 | — |
| [chrisbeltr/gofile](https://github.com/chrisbeltr/gofile) | 0 | Python | không có | 2024-12-16 | 249 | Unofficial GoFile API |
| [csravuri/GoFileClient](https://github.com/csravuri/GoFileClient) | 0 | C# | MIT | 2023-11-26 | 2.876 | mobile client with https://gofile.io/api |
| [DappaNISM/gofile-downloader-uploader](https://github.com/DappaNISM/gofile-downloader-uploader) | 0 | Python | GPL-3.0 | 2026-07-21 | 944 | Mirrored from fdciabdul/gofile-downloader-uploader |
| [dem3nt0r/GoFileUploader](https://github.com/dem3nt0r/GoFileUploader) | 0 | C++ | không có | 2026-05-16 | 325 | — |
| [devabdulharis/mirror-byte-group](https://github.com/devabdulharis/mirror-byte-group) | 0 | Python | không có | 2026-06-14 | 5.391 | Download dari berbagai platform & upload ke berbagai cloud — langsung dari Telegram! YouTube, GitHub, Terabox, URL lang… |
| [devdagoat/Gofile.py](https://github.com/devdagoat/Gofile.py) | 0 | Python | không có | 2023-03-19 | 456 | Python API wrapper for Gofile.io with extensive features such as uploading/downloading bulk files/folders |
| [Djambulat69/GoFileClient](https://github.com/Djambulat69/GoFileClient) | 0 | Kotlin | không có | 2021-12-19 | 1.660 | — |
| [dkppg2/GofileUplodingTelegramBot](https://github.com/dkppg2/GofileUplodingTelegramBot) | 0 | .py | không có | 2022-11-18 | 243 | — |
| [DreamCasterX/GoFileShare](https://github.com/DreamCasterX/GoFileShare) | 0 | Python | GPL-3.0 | 2025-07-08 | 413 | A simple tool to upload and download files on gofile.io |
| [dreamyoak/gofile-uploader-js](https://github.com/dreamyoak/gofile-uploader-js) | 0 | JavaScript | không có | 2023-03-06 | 48 | fastest gofile uploader fr? yes |
| [dvwzj/gofile](https://github.com/dvwzj/gofile) | 0 | Go | MIT | 2024-05-20 | 1.794 | Gofile.io API for golang |
| [dvwzj/gofile-private-api](https://github.com/dvwzj/gofile-private-api) | 0 | JavaScript | MIT | 2020-05-30 | 4.462 | Gofile Private API |
| [dz775/gofile-upload](https://github.com/dz775/gofile-upload) | 0 | Shell | không có | 2023-01-04 | 21 | — |
| [eathanhu/gofilepixel](https://github.com/eathanhu/gofilepixel) | 0 | Python | AGPL-3.0 | 2025-10-09 | 801 | — |
| [Edmondi-Kacaj/gofile-upload-action](https://github.com/Edmondi-Kacaj/gofile-upload-action) | 0 | TypeScript | không xác định | 2026-10-13 | 3.629 | GitHub Action to upload files and folders to Gofile.io |
| [Edmondi-Kacaj/simple-github-action](https://github.com/Edmondi-Kacaj/simple-github-action) | 0 | TypeScript | không có | 2026-09-29 | 441 | Simple Gofile Upload (blog sample) Minimal GitHub Action used in the blog post: upload one file (or first glob match) t… |
| [Eksess1/gofile-downloader](https://github.com/Eksess1/gofile-downloader) | 0 | Shell | MIT | 2026-12-09 | 256 | Resumable Gofile downloads for macOS using aria2 |
| [elohim-etz/GoFile-Upload](https://github.com/elohim-etz/GoFile-Upload) | 0 | Shell | không có | 2025-12-11 | 48 | A simple bash script to upload on GoFile |
| [erayalkis/gofile_ruby](https://github.com/erayalkis/gofile_ruby) | 0 | Ruby | MIT | 2023-03-14 | 8.430 | A Ruby wrapper for the GoFile API. |
| [ericcug/gofile-web](https://github.com/ericcug/gofile-web) | 0 | JavaScript | không có | 2025-02-13 | 2.109 | a gofile downloader webui in nodejs |
| [EternalMikaelson/gofile-uploader](https://github.com/EternalMikaelson/gofile-uploader) | 0 | Shell | không có | 2026-08-01 | 96 | A Simple Script to upload Files to https://gofile.io via Terminal (CLI). |
| [ExperTnot/gofile-uploader](https://github.com/ExperTnot/gofile-uploader) | 0 | Python | không xác định | 2026-01-11 | 4.531 | Gofile uplaoder for headless systems. Only supports temp accounts for now. |
| [fawad0dev/GofilePro](https://github.com/fawad0dev/GofilePro) | 0 | Python | không có | 2026-10-17 | 3.028 | — |
| [fdkevin0/gofile-dl-rs](https://github.com/fdkevin0/gofile-dl-rs) | 0 | Rust | MIT | 2026-11-25 | 10.767 | Download all directories and files in Gofile (gofile.io) as a batch |
| [fxderico/gofile-uploader](https://github.com/fxderico/gofile-uploader) | 0 | C# | AGPL-3.0 | 2026-09-06 | 665 | Sleek WPF desktop app + cross-platform CLI for uploading files to gofile.io |
| [GauravSharma2005/GoFiles](https://github.com/GauravSharma2005/GoFiles) | 0 | Python | AGPL-3.0 | 2022-01-06 | 531 | — |
| [gimpyestrada/gofile](https://github.com/gimpyestrada/gofile) | 0 | Python | không có | 2026-12-05 | 8.547 | Gofile API with python |
| [github-userx/GoFile-Uploader](https://github.com/github-userx/GoFile-Uploader) | 0 | .py | GPL-3.0 | 2021-08-18 | 85 | file uploader that uses gofile.io api on python🐍 |
| [hangys/Scrimego](https://github.com/hangys/Scrimego) | 0 | Python | không có | 2025-12-17 | 1.711 | Scribd.com, Mediafire.com, Gofile.io downloader |
| [himanshuksr0007/gofile-upload-script](https://github.com/himanshuksr0007/gofile-upload-script) | 0 | Shell | không có | 2026-06-21 | 390 | A bash script for uploading files to Gofile.io with or without their API. |
| [Hoyomaru/gofile-jd2-manager](https://github.com/Hoyomaru/gofile-jd2-manager) | 0 | TypeScript | MIT | 2026-12-14 | 11.936 | Gofile の不存在タブ・重複タブを整理し、Too many requests のタブを時間をおいて再読み込みする Chrome 拡張機能 |
| [idovpn1321/Uploader-GoFile](https://github.com/idovpn1321/Uploader-GoFile) | 0 | Shell | MIT | 2025-05-27 | 89 | — |
| [ij-israfil/GoFile-Upload](https://github.com/ij-israfil/GoFile-Upload) | 0 | Shell | không có | 2023-09-19 | 24 | — |
| [imner0/gofile-downloader](https://github.com/imner0/gofile-downloader) | 0 | Python | GPL-3.0 | 2023-07-20 | 290 | — |
| [jangilimahesh/multithreads-to-gofile](https://github.com/jangilimahesh/multithreads-to-gofile) | 0 | Python | không có | 2026-01-15 | 286 | GoFile upload ✅ 100% solid Drive file download ✅ fixed Drive folder download ✅ fixed Multi-thread ✅ via gdown+aria2 Pro… |
| [jangilimahesh/test-gofile-bot](https://github.com/jangilimahesh/test-gofile-bot) | 0 | HTML | không có | 2026-01-20 | 431 | — |
| [jattsbots/Gofile_Uploader](https://github.com/jattsbots/Gofile_Uploader) | 0 | Python | không có | 2025-06-14 | 160 | — |
| [JKearnsl/gofileAPI](https://github.com/JKearnsl/gofileAPI) | 0 | Python | không có | 2021-11-27 | 61 | Just a small wrapper that only allows you to work with the essential functions of the gofile.io web hosting |
| [jujukingg/gofile-downloader](https://github.com/jujukingg/gofile-downloader) | 0 | JavaScript | LGPL-2.1 | 2025-04-27 | 270 | gofile-downloader is a lightweight Node.js module to easily retrieve download links for files hosted on Gofile.io |
| [kenway214/GoFile-Upload-Script](https://github.com/kenway214/GoFile-Upload-Script) | 0 | Shell | không có | 2026-01-16 | 28 | — |
| [KyokoMiki/haberlea-gofile-uploader](https://github.com/KyokoMiki/haberlea-gofile-uploader) | 0 | Python | AGPL-3.0 | 2026-07-06 | 505 | — |
| [laeartes/goFileUploader](https://github.com/laeartes/goFileUploader) | 0 | Python | không có | 2025-07-25 | 92 | simple file uploader using gofile |
| [LiaoAnn/gofile-downloader](https://github.com/LiaoAnn/gofile-downloader) | 0 | JavaScript | không có | 2022-12-27 | 1.399 | — |
| [lijunjie2232/gofile_cli](https://github.com/lijunjie2232/gofile_cli) | 0 | Python | không có | 2026-03-31 | 3.856 | — |
| [lzcc20/gopeed-extension-gofile](https://github.com/lzcc20/gopeed-extension-gofile) | 0 | JavaScript | không có | 2026-11-03 | 199 | — |
| [m2Link/GoFile-Bot](https://github.com/m2Link/GoFile-Bot) | 0 | Python | AGPL-3.0 | 2021-12-31 | 529 | — |
| [malucsta/diseases-integration](https://github.com/malucsta/diseases-integration) | 0 | TypeScript | không có | 2022-08-10 | 836 | A project built w/ nestjs to integrate disease.sh and goFile API |
| [manish254/gofile-downloader](https://github.com/manish254/gofile-downloader) | 0 | Python | không có | 2026-09-06 | 680 | — |
| [manish254/gofile-downloader-colab](https://github.com/manish254/gofile-downloader-colab) | 0 | Python | không có | 2026-12-10 | 715 | for colab |
| [Map9876/gofile-downloader-with-proxy](https://github.com/Map9876/gofile-downloader-with-proxy) | 0 | Python | không có | 2026-05-07 | 585 | 使用cloudflare workers代理gofile下载链接，以直连下载的命令行下载python脚本，原项目是https://github.com/Lysagxra/GoFileDownloader |
| [marcegeek/gofilepyfs](https://github.com/marcegeek/gofilepyfs) | 0 | Python | MIT | 2025-10-10 | 616 | A Python path-like interface for Gofile |
| [marjanbalazs/gofileclient](https://github.com/marjanbalazs/gofileclient) | 0 | Go | không có | 2021-07-18 | 405 | GoFile CLI |
| [markeynz/gofile_upload](https://github.com/markeynz/gofile_upload) | 0 | Python | không có | 2024-06-10 | 69 | Script to upload files to https://gofile.io |
| [martindepanne/MRT-Gofile-Discord](https://github.com/martindepanne/MRT-Gofile-Discord) | 0 | JavaScript | không có | 2026-01-05 | 145 | Selfbot Discord pour uploader automatiquement vos fichiers et liens CDN Discord vers GoFile.io. Inclus une commande man… |
| [meillaya/go_fast](https://github.com/meillaya/go_fast) | 0 | Go | không có | 2026-04-12 | 2.639 | Go CLI for downloading public Gofile album trees |
| [metilonov/windows-iso-gofile-bot](https://github.com/metilonov/windows-iso-gofile-bot) | 0 | Python | không có | 2026-11-05 | 691 | Telegram bot for Bothost: official Windows 11 Russian x64 ISO, SHA-256 verification and Gofile.io upload. |
| [MilkyWayTop16/BackupManager](https://github.com/MilkyWayTop16/BackupManager) | 0 | Java | không có | 2026-11-07 | 608 | Ultra-lightweight Paper/Leaf server backup plugin streaming to Gofile.io |
| [mnaoki20081106-afk/TiktokLite-gofile](https://github.com/mnaoki20081106-afk/TiktokLite-gofile) | 0 | JavaScript | không có | 2026-12-10 | 1.660 | — |
| [mpiton/vortex-mod-gofile](https://github.com/mpiton/vortex-mod-gofile) | 0 | Rust | GPL-3.0 | 2026-09-03 | 2.018 | Vortex plugin — Gofile free hoster, folder/file resolution via the public JSON API with a guest token (WASM/Extism) |
| [mytypebotrec/FILE-TO-LINK-TELEGRAM-BOT](https://github.com/mytypebotrec/FILE-TO-LINK-TELEGRAM-BOT) | 0 | .py | MIT | 2025-05-28 | 182 | A Telegram bot that uploads files to Gofile.io and returns a temporary download link with Zeabur sponsorship integration |
| [nathaniel-daniel/gofile-rs](https://github.com/nathaniel-daniel/gofile-rs) | 0 | Rust | Apache-2.0 | 2026-11-27 | 1.529 | A Rust library to interact with gofile.io |
| [Nedrozak/gofile-bulk-downloader](https://github.com/Nedrozak/gofile-bulk-downloader) | 0 | .js | không có | 2025-10-10 | 373 | Download all files from Gofile automatically by clicking download buttons. |
| [Nehapj143/Gofile.io-pj](https://github.com/Nehapj143/Gofile.io-pj) | 0 | Python | MIT | 2024-06-19 | 207 | — |
| [nel/gofile-cli](https://github.com/nel/gofile-cli) | 0 | Shell | MIT | 2026-08-01 | 141 | Lightweight Bash CLI for uploading files to a shared Gofile folder |
| [Nexian2/SocialMediaVideo-Downloader](https://github.com/Nexian2/SocialMediaVideo-Downloader) | 0 | Python | MIT | 2026-07-08 | 161 | Aplikasi web praktis untuk mengunduh video dan audio langsung dari YouTube dan TikTok secara otomatis. Cukup tempel lin… |
| [nezumi0627/gofile-downloader](https://github.com/nezumi0627/gofile-downloader) | 0 | Python | không có | 2025-03-12 | 794 | — |
| [NguyeZcom/gofile-downloader](https://github.com/NguyeZcom/gofile-downloader) | 0 | Python | không có | 2026-11-08 | 781 | Tai tat ca file trong 1 thu muc gofile.io, cho X giay giua 2 file, phan loai Anh / Tai lieu / Video |
| [Nk125/CPP-GoFile-Client](https://github.com/Nk125/CPP-GoFile-Client) | 0 | C++ | không có | 2022-05-12 | 218 | Submit files to gofile file sharing service using C++ |
| [objectiveSquid/GoFile-API](https://github.com/objectiveSquid/GoFile-API) | 0 | Python | MIT | 2024-12-28 | 1.459 | A python library for communicating with the Gofile API. |
| [oguxmercan/mercatcher](https://github.com/oguxmercan/mercatcher) | 0 | Python | MIT | 2026-12-12 | 5.400 | ⚡ Fast, modern bulk media & file downloader with modern UI. Supports GoFile, Bunkr, Pixeldrain, KrakenFiles, MEGA, Balb… |
| [papaiya169-cpu/gofile-folder-searcher](https://github.com/papaiya169-cpu/gofile-folder-searcher) | 0 | .js | không có | 2024-12-19 | 167 | UserScript to search the contents of a folder in gofile.io |
| [PARAD0X1CAL1TY/gofile-share-discord](https://github.com/PARAD0X1CAL1TY/gofile-share-discord) | 0 | Python | không có | 2023-10-12 | 102 | — |
| [Paromoslav/posh-gofile](https://github.com/Paromoslav/posh-gofile) | 0 | PowerShell | GPL-3.0 | 2025-12-11 | 114 | A PowerShell function to download files from gofile.io |
| [passthesh3ll/gofile](https://github.com/passthesh3ll/gofile) | 0 | Python | GPL-3.0 | 2026-11-28 | 546 | A python Gofile client |
| [pauloricardo43321-boop/uploader-gofile](https://github.com/pauloricardo43321-boop/uploader-gofile) | 0 | HTML | không có | 2025-08-01 | 147 | — |
| [pure-soul-kk/gofile-uploader](https://github.com/pure-soul-kk/gofile-uploader) | 0 | Shell | không có | 2026-08-05 | 100 | — |
| [r-sbr90/GoFile-Colab-Downloader](https://github.com/r-sbr90/GoFile-Colab-Downloader) | 0 | Jupyter Noteb… | không có | 2026-11-06 | 441 | — |
| [radenrishwan/gofilesdk](https://github.com/radenrishwan/gofilesdk) | 0 | Dart | BSD-3-Clause | 2024-12-05 | 915 | Gofile SDK for Dart and Flutter |
| [Rahat4089/gofiledl](https://github.com/Rahat4089/gofiledl) | 0 | HTML | không có | 2026-04-01 | 1.098 | — |
| [ramirez55/Gofilee](https://github.com/ramirez55/Gofilee) | 0 | Python | MIT | 2025-02-23 | 190 | — |
| [RaSan147/gofile-downloader](https://github.com/RaSan147/gofile-downloader) | 0 | Python | MIT | 2026-07-08 | 2.150 | — |
| [realcringe313-star/webtor-free-cloud](https://github.com/realcringe313-star/webtor-free-cloud) | 0 | Shell | MIT | 2026-08-01 | 1.040 | Torrent -› gofile.io links via free GitHub Actions (Webtor-Free-Cloud) |
| [really-yash/Gofile-Mirror](https://github.com/really-yash/Gofile-Mirror) | 0 | .yml | không có | 2026-11-30 | 347 | Ultra-fast multi-source file mirror to Gofile.io via GitHub Actions |
| [reicezaroni/api-gofile](https://github.com/reicezaroni/api-gofile) | 0 | JavaScript | không có | 2022-05-28 | 1.047 | — |
| [REX-BOTZ/GoFile-Bot](https://github.com/REX-BOTZ/GoFile-Bot) | 0 | Python | MIT | 2021-12-17 | 158 | — |
| [RitikKTech/BackupBuddy-v2.0-](https://github.com/RitikKTech/BackupBuddy-v2.0-) | 0 | Python | không có | 2025-08-01 | 155 | Advanced backup automation with gofile.io, alerts, and dashboard |
| [Rustbeard86/gofile-api](https://github.com/Rustbeard86/gofile-api) | 0 | Rust | không có | 2026-06-21 | 2.399 | Async Rust client for the Gofile.io API, built for automating uploads to a paid account |
| [Ryxeensenpai/uploaders](https://github.com/Ryxeensenpai/uploaders) | 0 | Shell | không có | 2026-01-12 | 67 | GoFile Uploaders scripts from Gemini AI |
| [sanultemp/StarKing-GoFile-Uploader](https://github.com/sanultemp/StarKing-GoFile-Uploader) | 0 | Python | không có | 2021-10-08 | 949 | — |
| [SathiyaSenpai/gofile-sourceforge-uploader](https://github.com/SathiyaSenpai/gofile-sourceforge-uploader) | 0 | Shell | không có | 2026-08-09 | 696 | Gofile + SourceForge Uploader |
| [sayann70/gofile](https://github.com/sayann70/gofile) | 0 | Shell | không có | 2025-04-30 | 188 | A simple Bash script to upload files to gofile.io via the terminal (CLI) - NOT MY ORIGNAL SCRIPT [KANGED] |
| [ShahriarXD/Gofile-Direct-Download-Link-Uploader](https://github.com/ShahriarXD/Gofile-Direct-Download-Link-Uploader) | 0 | HTML | không có | 2026-03-22 | 1.694 | — |
| [ShaikMagdum/yt2gofile](https://github.com/ShaikMagdum/yt2gofile) | 0 | TypeScript | không có | 2026-11-08 | 5.612 | High-speed YouTube video & audio downloader (4K, 1080p, MP3) with automated GoFile cloud uploads |
| [sheikhmehraann/gofile-fast-link-transfer](https://github.com/sheikhmehraann/gofile-fast-link-transfer) | 0 | Python | MIT | 2026-08-14 | 1.941 | Multi-connection CLI and GitHub Actions tool for transferring Google Drive, SourceForge, MediaFire, and direct links to… |
| [simwai/gofile-playwright](https://github.com/simwai/gofile-playwright) | 0 | TypeScript | không có | 2026-05-09 | 424 | Upload files to gofile.io via Playwright + lightweight pre-commit asset verification |
| [strimoflow-ctrl/telegram-gofile-uploader](https://github.com/strimoflow-ctrl/telegram-gofile-uploader) | 0 | Python | không có | 2026-05-06 | 338 | — |
| [subashbuilds/UploadHub](https://github.com/subashbuilds/UploadHub) | 0 | Python | MIT | 2026-06-30 | 834 | A Telegram Bot that uploads telegram files and direct download links to Pixeldrain or Gofile |
| [sumitvoid/gofile](https://github.com/sumitvoid/gofile) | 0 | Python | không có | 2026-12-11 | 736 | CLI tool to convert GoFile.io share links into 1-click direct download links. |
| [sumitvoid/youtube-downloader](https://github.com/sumitvoid/youtube-downloader) | 0 | Python | không có | 2026-12-11 | 800 | Fast interactive terminal YouTube MP4 downloader with search, quality selector, safe cookies handling, and integrated G… |
| [superhoridev/gofile.io-uploader](https://github.com/superhoridev/gofile.io-uploader) | 0 | Shell | MIT | 2024-04-04 | 99 | — |
| [superman-enamy/gofile](https://github.com/superman-enamy/gofile) | 0 | .py | không có | 2023-02-20 | 219 | — |
| [systemjacker/GoFile-DL](https://github.com/systemjacker/GoFile-DL) | 0 | C# | không có | 2025-07-04 | 1.052 | A CLI file downloader for Gofile.io written in C# |
| [taurojo/gofileFFASTRANS](https://github.com/taurojo/gofileFFASTRANS) | 0 | Python | không có | 2023-03-12 | 201 | Send file from FFASTRANS to Gofile |
| [THE-EGO-999-GH/GoFile-Upload](https://github.com/THE-EGO-999-GH/GoFile-Upload) | 0 | Shell | không có | 2025-09-27 | 26 | — |
| [tigefa4u/gofile-cli](https://github.com/tigefa4u/gofile-cli) | 0 | Python | MIT | 2026-12-08 | 2.907 | CLI for the Gofile API |
| [TnZzZHlp/GofileDownloader](https://github.com/TnZzZHlp/GofileDownloader) | 0 | JavaScript | không có | 2025-08-28 | 94 | — |
| [toiletpuppy/gofile](https://github.com/toiletpuppy/gofile) | 0 | Shell | không có | 2025-03-10 | 139 | — |
| [vamsivirigineni/gofile-bot](https://github.com/vamsivirigineni/gofile-bot) | 0 | Python | không có | 2026-05-26 | 46 | — |
| [vherawidatama/gofile_downloader](https://github.com/vherawidatama/gofile_downloader) | 0 | Python | GPL-3.0 | 2025-07-02 | 720 | just backup old version |
| [vherawidatama/gofile_upload](https://github.com/vherawidatama/gofile_upload) | 0 | Shell | không có | 2024-09-07 | 27 | — |
| [ViniciusRuiz/gofile.io_uploader](https://github.com/ViniciusRuiz/gofile.io_uploader) | 0 | .py | không có | 2021-01-17 | 210 | Upload your files to gofile.io easily with this simple Python script!. |
| [viraj-bookanna/GofileTransloader](https://github.com/viraj-bookanna/GofileTransloader) | 0 | Python | không có | 2026-06-06 | 811 | Telegram bot to transload telegram files or direct links to gofile.io |
| [VkTheEncoder/Gofile-1](https://github.com/VkTheEncoder/Gofile-1) | 0 | Python | không có | 2025-09-03 | 1.337 | — |
| [VltraHeaven/gofile-cli](https://github.com/VltraHeaven/gofile-cli) | 0 | Go | Apache-2.0 | 2023-01-12 | 79 | A tool to help interact with gofile's API from the command line |
| [volkner39/gofile](https://github.com/volkner39/gofile) | 0 | Python | không có | 2023-07-03 | 152 | — |
| [w0rmbit/tg-gofile-bot](https://github.com/w0rmbit/tg-gofile-bot) | 0 | Python | không có | 2025-09-05 | 103 | — |
| [whatamihere-4/migradora](https://github.com/whatamihere-4/migradora) | 0 | Python | không có | 2026-08-14 | 14.744 | Migrate gofile to filester |
| [xmtaha/gofile-bulk-downloader](https://github.com/xmtaha/gofile-bulk-downloader) | 0 | JavaScript | không có | 2026-10-29 | 260 | Download all files from Gofile automatically by clicking download buttons. |
| [xvilo/gofile-php-api](https://github.com/xvilo/gofile-php-api) | 0 | PHP | Apache-2.0 | 2024-02-24 | 309 | GoFile API Client in PHP |
| [yamuchao/gofile_bot_komyuyou](https://github.com/yamuchao/gofile_bot_komyuyou) | 0 | Python | không có | 2025-09-12 | 1.364 | — |
| [yopremium21/GoFile-uploader](https://github.com/yopremium21/GoFile-uploader) | 0 | Python | MIT | 2022-05-09 | 173 | — |
| [z9bp-xk/gofile.io-unofficial-api](https://github.com/z9bp-xk/gofile.io-unofficial-api) | 0 | Python | không có | 2026-03-18 | 55 | — |
| [zeemyself/GoFileDownloaderMac](https://github.com/zeemyself/GoFileDownloaderMac) | 0 | Swift | GPL-3.0 | 2026-11-22 | 6.001 | Native macOS SwiftUI downloader for GoFile albums |
| [zenin-373/Collab-File-Hoster-Upload](https://github.com/zenin-373/Collab-File-Hoster-Upload) | 0 | Jupyter Noteb… | không có | 2026-08-06 | 332 | Google Colab notebook to upload files from Google Drive to Gofile and Pixeldrain with progress bars. Credentials are no… |
| [ZenSlashBS/File-Uploader](https://github.com/ZenSlashBS/File-Uploader) | 0 | Python | không có | 2026-07-08 | 163 | ⚡ Telegram bot that uploads user media to Gofile.io and returns download links — with folders, batch upload and a Mongo… |
| [Zockerwolf76/gofile-vlc-bridge](https://github.com/Zockerwolf76/gofile-vlc-bridge) | 0 | Go | MIT | 2026-10-09 | 781 | — |
| [zrpy/gofile.py](https://github.com/zrpy/gofile.py) | 0 | Python | không có | 2025-08-30 | 449 | — |

## 2. Công cụ đa dịch vụ có hỗ trợ Gofile (112)

Tên và mô tả không nhắc tới Gofile, nhưng mã nguồn hoặc tài liệu sử dụng `gofile.io` như một trong nhiều dịch vụ.

| Dự án | ★ | Ngôn ngữ | Giấy phép | Commit gần nhất | LOC | Mô tả (nguyên văn) |
|---|---:|---|---|---|---:|---|
| [partiallywritten/Unzipper-Bot](https://github.com/partiallywritten/Unzipper-Bot) | 124 | Python | GPL-3.0 | 2024-01-23 | 2.319 | Simple Telegram Bot to extract various types of archives from a telegram file or a direct link |
| [AbirHasan2005/Cloud-UPManager-Bot](https://github.com/AbirHasan2005/Cloud-UPManager-Bot) | 46 | Python | không có | 2022-05-02 | 952 | Telegram Cloud Upload Manager Bot by @AbirHasan2005 |
| [NYCU-Chung/claude-line-channel](https://github.com/NYCU-Chung/claude-line-channel) | 46 | TypeScript | không có | 2026-04-06 | 1.417 | LINE Messaging API channel plugin for Claude Code |
| [Official-Husko/mul-tor](https://github.com/Official-Husko/mul-tor) | 45 | Python | MPL-2.0 | 2024-07-01 | 4.225 | Your tool for easy file uploading and sharing. |
| [mrwnwttk/livestream_scripts](https://github.com/mrwnwttk/livestream_scripts) | 40 | Python | không có | 2025-10-19 | 444 | All the scripts needed to capture, split, and upload livestreams |
| [Reindears/Cloudsy](https://github.com/Reindears/Cloudsy) | 14 | Python | không có | 2022-02-15 | 326 | A simple bot to upload file to various cloud servers. |
| [jshsakura/oc-proxy-downloader](https://github.com/jshsakura/oc-proxy-downloader) | 8 | Python | MIT | 2026-11-10 | 69.703 | 1fichier Proxy Downloader (Docker Container Base And Windows EXE) |
| [NotStark/dlx](https://github.com/NotStark/dlx) | 7 | Jupyter Noteb… | không có | 2025-05-30 | 1.491 | Downloading and Uploading files made easier! |
| [devsdocs/dart_api_collection](https://github.com/devsdocs/dart_api_collection) | 6 | Dart | MIT | 2026-07-30 | 9.335 | Dart API Wrappers for known media services |
| [JohanLindvall/HeapLeach](https://github.com/JohanLindvall/HeapLeach) | 6 | Go | MIT | 2026-12-14 | 159.130 | Bulk download manager for 180+ sites, with an embedded web UI and CLI. Parallel, resumable downloads for albums, folder… |
| [Sin213/cove-download-manager](https://github.com/Sin213/cove-download-manager) | 6 | Python | MIT | 2026-12-14 | 119.015 | Multi-connection download manager built on aria2 — IDM-style queue, schedule, and global speed cap. Linux + Windows. |
| [yunuseeeeeeee/Yunze-Transfer](https://github.com/yunuseeeeeeee/Yunze-Transfer) | 5 | HTML | không xác định | 2026-12-07 | 2.585 | This is a completely secure project that allows easy transfer of files between devices without hosting your files on an… |
| [c-kr/multi_hoster_uploader](https://github.com/c-kr/multi_hoster_uploader) | 4 | Python | MIT | 2023-08-17 | 342 | CLI and Python package for uploading files to multiple file hosting services, automatically trying the next hoster on f… |
| [laiduc1312209/pld-cli](https://github.com/laiduc1312209/pld-cli) | 4 | JavaScript | không có | 2026-01-13 | 3.624 | — |
| [MrSmiiith/foxibackup](https://github.com/MrSmiiith/foxibackup) | 4 | JavaScript | không có | 2025-06-09 | 1.918 | FoxiBackup automatically backs up your FiveM server's MySQL database every 12 hours, uploads it to the cloud, and sends… |
| [GeopJr/action-accessibility](https://github.com/GeopJr/action-accessibility) | 3 | JavaScript | MIT | 2021-09-17 | 306 | Programming is for everyone. No matter what. This action helps achieve that. Uses TTS and OpenDyslexic to create altern… |
| [nezumi0627/dler-kun](https://github.com/nezumi0627/dler-kun) | 3 | Python | MIT | 2026-10-22 | 23.065 | — |
| [ratulhasanruhan/flutter_build_uploader](https://github.com/ratulhasanruhan/flutter_build_uploader) | 3 | Dart | MIT | 2025-07-02 | 362 | A Flutter CLI tool to simplify your post-build workflow: |
| [Cinichi/Ani-Downloader](https://github.com/Cinichi/Ani-Downloader) | 2 | Jupyter Noteb… | không có | 2026-04-09 | 4.411 | — |
| [driftywinds/manyup](https://github.com/driftywinds/manyup) | 2 | Go | AGPL-3.0 | 2026-11-27 | 16.925 | A multi uploader that supports popular temporary file storage services written in go |
| [gamernothing97-blip/backup-wings](https://github.com/gamernothing97-blip/backup-wings) | 2 | Shell | không có | 2026-12-13 | 1.988 | — |
| [matrixlolz/rdp-old](https://github.com/matrixlolz/rdp-old) | 2 | Python | không có | 2026-11-29 | 251 | — |
| [thenapaextra/FileStoreBot](https://github.com/thenapaextra/FileStoreBot) | 2 | Python | GPL-3.0 | 2026-03-31 | 5.899 | The ultimate file store bot with many features |
| [TR-TECH-GUIDE/Cloud-Up-Manager](https://github.com/TR-TECH-GUIDE/Cloud-Up-Manager) | 2 | Python | không có | 2021-08-04 | 952 | Cloud Up Manager bot for Telegram |
| [wm-jenildgohel/share_my_apk](https://github.com/wm-jenildgohel/share_my_apk) | 2 | Dart | MIT | 2025-07-15 | 4.222 | A powerful command-line tool to build and upload your Flutter APKs directly to Diawi. This package can also be used as… |
| [1224HuangJin/Discord-File-Downloader](https://github.com/1224HuangJin/Discord-File-Downloader) | 1 | Python | MIT | 2026-08-29 | 243 | 一键快速导出Discord当前频道内的所有消息中的附件 |
| [achrafthedev/mysql-auto-backup](https://github.com/achrafthedev/mysql-auto-backup) | 1 | JavaScript | không có | 2026-07-24 | 2.026 | Automatically backs up your FiveM server's MySQL database every 12 hours, uploads it to the cloud, and sends you Discor… |
| [Achu2234/coloud](https://github.com/Achu2234/coloud) | 1 | Python | không có | 2021-03-31 | 834 | — |
| [Adityasharma0101911/Endo-s-Unified-Downloader](https://github.com/Adityasharma0101911/Endo-s-Unified-Downloader) | 1 | Rust | GPL-3.0 | 2026-11-23 | 124.964 | — |
| [calap0309/image-to-url](https://github.com/calap0309/image-to-url) | 1 | JavaScript | không có | 2026-09-01 | 758 | — |
| [jblade666/trove-downloader](https://github.com/jblade666/trove-downloader) | 1 | Python | MIT | 2026-11-28 | 13.068 | — |
| [l3gl1tch3r/GoFlieDownLoader_French](https://github.com/l3gl1tch3r/GoFlieDownLoader_French) | 1 | Python | GPL-3.0 | 2025-09-21 | 1.089 | — |
| [lipsiv/weather-snapshot-vault](https://github.com/lipsiv/weather-snapshot-vault) | 1 | Go | không có | 2026-01-27 | 834 | — |
| [LuciferM1/Cloud-Uploader-Bot-orgi](https://github.com/LuciferM1/Cloud-Uploader-Bot-orgi) | 1 | Python | không có | 2022-05-15 | 934 | — |
| [Matei02355/bunni-download-manager](https://github.com/Matei02355/bunni-download-manager) | 1 | TypeScript | MIT | 2026-08-29 | 17.974 | Segmented desktop download manager for Windows, CachyOS and Arch Linux |
| [nostalgiceagle/Samsung-Firmware-Dumper](https://github.com/nostalgiceagle/Samsung-Firmware-Dumper) | 1 | Python | GPL-3.0 | 2025-12-19 | 1.083 | — |
| [PrakharDoneria/Ai-Video-Bot](https://github.com/PrakharDoneria/Ai-Video-Bot) | 1 | JavaScript | không có | 2025-07-04 | 1.949 | — |
| [sayann70/YT-Reels-BotTG-Public](https://github.com/sayann70/YT-Reels-BotTG-Public) | 1 | Python | MIT | 2026-06-27 | 1.298 | A Telegram Bot That Can Download Youtube Videos & Youtube Music In Different Forms & Reels At The Highest Quality Possi… |
| [serverdiablo99-creator/wings-backup](https://github.com/serverdiablo99-creator/wings-backup) | 1 | Shell | không có | 2026-12-13 | 1.988 | — |
| [Shazgul/surfload](https://github.com/Shazgul/surfload) | 1 | Python | MIT | 2026-05-08 | 5.350 | — |
| [slophisticated/rejoin2](https://github.com/slophisticated/rejoin2) | 1 | Lua | GPL-3.0 | 2026-12-09 | 20.353 | — |
| [StardustCollective/Starchive-Extractor](https://github.com/StardustCollective/Starchive-Extractor) | 1 | Shell | Apache-2.0 | 2026-01-05 | 4.826 | — |
| [vulgarfuzz67-ship-it/Rdp-](https://github.com/vulgarfuzz67-ship-it/Rdp-) | 1 | .yml | không có | 2026-02-19 | 335 | Hh |
| [X1nDi/remote_control](https://github.com/X1nDi/remote_control) | 1 | Python | MIT | 2026-09-05 | 10.393 | — |
| [aanshdevs/yt-downloader-bot](https://github.com/aanshdevs/yt-downloader-bot) | 0 | Python | không có | 2026-09-20 | 721 | Download |
| [abdullah-979/CloudUploader](https://github.com/abdullah-979/CloudUploader) | 0 | .py | không có | 2021-05-24 | 957 | — |
| [abhisek0001/ZIP_UNZIP](https://github.com/abhisek0001/ZIP_UNZIP) | 0 | Python | GPL-3.0 | 2022-08-26 | 2.318 | — |
| [Adarsh0127-Elite/yukino](https://github.com/Adarsh0127-Elite/yukino) | 0 | Shell | không có | 2026-04-16 | 257 | — |
| [aidencullo/drop](https://github.com/aidencullo/drop) | 0 | HTML | không có | 2026-12-08 | 338 | Drop — upload files up to 200 MB and share them with a link. Static site on GitHub Pages. |
| [Akshar2325/blinkdrop-cloudflare-worker](https://github.com/Akshar2325/blinkdrop-cloudflare-worker) | 0 | TypeScript | không có | 2026-09-17 | 4.490 | — |
| [Alejndromaldonado/sharedrop](https://github.com/Alejndromaldonado/sharedrop) | 0 | JavaScript | MIT | 2026-03-30 | 3.553 | — |
| [alphadlplus/unzipper](https://github.com/alphadlplus/unzipper) | 0 | Python | GPL-3.0 | 2022-08-22 | 2.318 | — |
| [AnimationHeaven/goflix](https://github.com/AnimationHeaven/goflix) | 0 | TypeScript | không có | 2026-09-27 | 11.279 | — |
| [anonytry/GoRelay](https://github.com/anonytry/GoRelay) | 0 | Python | GPL-3.0 | 2026-09-12 | 1.214 | — |
| [ardiandideyashidiq/pawload](https://github.com/ardiandideyashidiq/pawload) | 0 | Python | không có | 2026-11-09 | 13.919 | — |
| [Arup-Bots/Unzip-Bot](https://github.com/Arup-Bots/Unzip-Bot) | 0 | Python | GPL-3.0 | 2022-09-11 | 2.318 | — |
| [caroangiolino1928-pixel/a](https://github.com/caroangiolino1928-pixel/a) | 0 | Python | GPL-3.0 | 2026-05-28 | 1.498 | — |
| [cornsnaker/mxdlbot](https://github.com/cornsnaker/mxdlbot) | 0 | Python | không có | 2026-05-04 | 8.117 | MX Player Telegram Bot A production-ready Telegram bot for downloading videos from MX Player with quality selection, re… |
| [Doctorstra/streamtape-cloud](https://github.com/Doctorstra/streamtape-cloud) | 0 | Python | không có | 2022-02-28 | 951 | — |
| [drsanjula/macdl](https://github.com/drsanjula/macdl) | 0 | Python | MIT | 2026-02-01 | 3.344 | 🚀 A lightweight, open-source download manager for macOS with multi-threaded downloads and file hosting site support |
| [estetica-mona/pedsafio](https://github.com/estetica-mona/pedsafio) | 0 | Python | không có | 2025-11-16 | 446 | — |
| [EustaceSop/MAS-auto-backuper](https://github.com/EustaceSop/MAS-auto-backuper) | 0 | Python | MIT | 2026-01-16 | 145 | 一個不讓你失去莫妮卡的工具 |
| [FastMirrorsBot/unzipto](https://github.com/FastMirrorsBot/unzipto) | 0 | Python | GPL-3.0 | 2024-12-08 | 2.320 | — |
| [freecontent/Cloud-Uploader](https://github.com/freecontent/Cloud-Uploader) | 0 | Python | không có | 2021-07-16 | 947 | — |
| [githubesson/alldebrid-proxy](https://github.com/githubesson/alldebrid-proxy) | 0 | Python | không có | 2025-07-15 | 943 | — |
| [HaithamOfficial/Cloud-UPManager](https://github.com/HaithamOfficial/Cloud-UPManager) | 0 | Python | không có | 2021-12-12 | 949 | — |
| [helplessg/unzip](https://github.com/helplessg/unzip) | 0 | Python | GPL-3.0 | 2022-08-20 | 2.251 | — |
| [Imtiaz9800/Porter](https://github.com/Imtiaz9800/Porter) | 0 | HTML | không có | 2026-04-15 | 2.321 | — |
| [JonathanHaas/popcorn-jawn](https://github.com/JonathanHaas/popcorn-jawn) | 0 | HTML | không có | 2026-11-20 | 2.606 | — |
| [jonysins2211/Gfileupload](https://github.com/jonysins2211/Gfileupload) | 0 | Python | không có | 2021-12-09 | 234 | — |
| [jtharindudhanushka/QuickSync](https://github.com/jtharindudhanushka/QuickSync) | 0 | HTML | không có | 2025-11-03 | 846 | QuickSync Clip is a secure, real-time clipboard application built with vanilla JavaScript and Supabase. It allows you t… |
| [Karan-Frost/Build-Script](https://github.com/Karan-Frost/Build-Script) | 0 | Python | không có | 2026-01-20 | 433 | — |
| [kareem-g/Unzipper-Bot](https://github.com/kareem-g/Unzipper-Bot) | 0 | Python | GPL-3.0 | 2023-09-21 | 2.325 | — |
| [loooveee/gf-dl](https://github.com/loooveee/gf-dl) | 0 | Python | MIT | 2026-11-14 | 1.023 | — |
| [Lync-official/asd](https://github.com/Lync-official/asd) | 0 | JavaScript | không có | 2026-06-20 | 1.428 | — |
| [malik1476/cloudupbot](https://github.com/malik1476/cloudupbot) | 0 | Python | không có | 2021-09-05 | 953 | — |
| [MistOS-Devices/sourceforge-auto](https://github.com/MistOS-Devices/sourceforge-auto) | 0 | .yml | không có | 2026-10-17 | 1.540 | — |
| [morisono/dler-kun](https://github.com/morisono/dler-kun) | 0 | .py | MIT | 2026-08-13 | 11.193 | — |
| [muhammadhaseebiqbal-dev/fylfly](https://github.com/muhammadhaseebiqbal-dev/fylfly) | 0 | TypeScript | không có | 2026-08-25 | 6.853 | A lightweight interface to upload and share data of any kind with no limits |
| [MukeshM2/go-file](https://github.com/MukeshM2/go-file) | 0 | Python | AGPL-3.0 | 2021-12-31 | 529 | — |
| [nbfrodri/shrip](https://github.com/nbfrodri/shrip) | 0 | Python | MIT | 2026-03-10 | 4.070 | Zip and share files from the terminal — no browser needed. Compress files & folders into a .zip and get a temporary dow… |
| [NickB926/kettu-auto-compress](https://github.com/NickB926/kettu-auto-compress) | 0 | TypeScript | không có | 2026-12-14 | 3.352 | Kettu/Revenge plugin: auto-compress videos under Discord upload limit |
| [oktest145/cloudup29](https://github.com/oktest145/cloudup29) | 0 | Python | không có | 2021-05-27 | 956 | — |
| [oktest145/okcloudup](https://github.com/oktest145/okcloudup) | 0 | Python | không có | 2021-05-30 | 956 | — |
| [prashilshah98/Downloader4All](https://github.com/prashilshah98/Downloader4All) | 0 | Python | GPL-3.0 | 2026-12-08 | 5.614 | A downloader script for all websites. |
| [priyadentalclinic/friday-via-claude-code](https://github.com/priyadentalclinic/friday-via-claude-code) | 0 | Kotlin | không có | 2026-07-29 | 11.709 | — |
| [prolifemedia/Unzipper-Bot](https://github.com/prolifemedia/Unzipper-Bot) | 0 | Python | GPL-3.0 | 2022-08-04 | 2.219 | — |
| [RajbharSaheb/GOupl](https://github.com/RajbharSaheb/GOupl) | 0 | Python | không có | 2025-06-13 | 82 | — |
| [Ramc26/ShareChat](https://github.com/Ramc26/ShareChat) | 0 | HTML | không có | 2025-05-15 | 431 | Meet ShareChat, my terminal-powered collaboration baby! Now I can zip files and messages straight from my shell to Goog… |
| [ritikroy960/streamtape-bot](https://github.com/ritikroy960/streamtape-bot) | 0 | Python | không có | 2023-05-17 | 965 | — |
| [rolexf-panel/rindumanahon](https://github.com/rolexf-panel/rindumanahon) | 0 | Python | không có | 2026-02-15 | 464 | — |
| [rylaix/g-Downloader](https://github.com/rylaix/g-Downloader) | 0 | Python | GPL-3.0 | 2024-07-11 | 225 | g Downloader is a versatile and friendly for use tool to download all your emails through Gmail API |
| [samy-dev-glitch/ai-bg-remover](https://github.com/samy-dev-glitch/ai-bg-remover) | 0 | HTML | không có | 2026-02-14 | 1.178 | — |
| [sandy2k25/VideoA](https://github.com/sandy2k25/VideoA) | 0 | JavaScript | không có | 2025-07-04 | 1.949 | — |
| [scarlegion/Unzipper-Bot](https://github.com/scarlegion/Unzipper-Bot) | 0 | Python | GPL-3.0 | 2022-11-07 | 2.323 | — |
| [seeubot/T](https://github.com/seeubot/T) | 0 | JavaScript | không có | 2026-08-14 | 2.779 | — |
| [sherlockholmese/filesharing-cli](https://github.com/sherlockholmese/filesharing-cli) | 0 | Rust | không có | 2026-11-30 | 4.009 | — |
| [shnygns/unzipbotv2](https://github.com/shnygns/unzipbotv2) | 0 | Python | GPL-3.0 | 2025-03-14 | 2.464 | — |
| [SlayerDev2121/Unzipper-Bot](https://github.com/SlayerDev2121/Unzipper-Bot) | 0 | Python | GPL-3.0 | 2022-08-22 | 2.318 | — |
| [sumit891/team-rna-book](https://github.com/sumit891/team-rna-book) | 0 | HTML | không có | 2025-08-17 | 354 | — |
| [Taheraldev/taher764](https://github.com/Taheraldev/taher764) | 0 | Python | GPL-3.0 | 2022-07-14 | 1.243 | — |
| [tahukacong69/Cloud-UPManager-Bot](https://github.com/tahukacong69/Cloud-UPManager-Bot) | 0 | Python | không có | 2021-04-10 | 956 | — |
| [testinganything/mario-dutch-dub](https://github.com/testinganything/mario-dutch-dub) | 0 | .yml | không có | 2026-09-05 | 99 | Dutch dub of The Super Mario Bros. Movie (2023) - synced audio + video |
| [TheWitAnpav/UnZip](https://github.com/TheWitAnpav/UnZip) | 0 | Python | GPL-3.0 | 2026-07-28 | 2.320 | — |
| [tomassefiiw-cloud/yichalal-engineering](https://github.com/tomassefiiw-cloud/yichalal-engineering) | 0 | Dart | không có | 2026-05-26 | 5.664 | — |
| [ToukaSama/File-store-bot](https://github.com/ToukaSama/File-store-bot) | 0 | Python | GPL-3.0 | 2026-06-29 | 5.783 | — |
| [udhayanidhi-me/Aelynnix-File-Uploader](https://github.com/udhayanidhi-me/Aelynnix-File-Uploader) | 0 | Python | không có | 2026-04-11 | 618 | — |
| [ViniciusRuiz/Libretuition-remote](https://github.com/ViniciusRuiz/Libretuition-remote) | 0 | .sh | không có | 2020-12-13 | 281 | Libretuition scripts to run on remote VMs (Debian based) |
| [Xenon2434/SpankingForum-Integrated-Upload-Script](https://github.com/Xenon2434/SpankingForum-Integrated-Upload-Script) | 0 | JavaScript | không có | 2025-01-06 | 705 | — |
| [yezizang/auto_download](https://github.com/yezizang/auto_download) | 0 | Python | không có | 2026-11-27 | 8.745 | — |
| [Yushi47/yoink](https://github.com/Yushi47/yoink) | 0 | TypeScript | không có | 2026-05-03 | 3.776 | Universal headless file downloader. If a human can click download on it, `yoink` can too. |
| [zakennn/unzip](https://github.com/zakennn/unzip) | 0 | Python | GPL-3.0 | 2023-03-07 | 2.328 | — |

## 3. Gói trên các kho khác

Các kho mã ngoài GitHub cũng được tra cứu trong cùng ngày. Số phiên bản và ngày phát hành là ảnh chụp.

### PyPI

| Gói | Phiên bản | Phát hành | Giấy phép | Kho mã |
|---|---|---|---|---|
| [gofile-tool](https://pypi.org/project/gofile-tool/) | 0.2.8 | 2026-12-31 | Apache-2.0 | [ifprogod/gofile-tool](https://github.com/ifprogod/gofile-tool) |
| [gofile](https://pypi.org/project/gofile/) | 0.2.0 | 2022-01-16 | MIT | — |
| [gofile-dl](https://pypi.org/project/gofile-dl/) | 1.2.2 | 2022-04-08 | Apache-2.0 | [rdnkarchiver/gofile-dl](https://github.com/rdnkarchiver/gofile-dl) |
| [gofile-client](https://pypi.org/project/gofile-client/) | 1.0.1 | 2022-04-08 | Apache-2.0 | [rdnkarchiver/gofile-client](https://github.com/rdnkarchiver/gofile-client) |
| [gofile-api](https://pypi.org/project/gofile-api/) | 0.2.0 | 2023-10-02 | MIT | [objectiveSquid/GoFile-API](https://github.com/objectiveSquid/GoFile-API) |
| [gofile-tui](https://pypi.org/project/gofile-tui/) | 2.2.8 | 2026-10-01 | không ghi | — |
| [gofile-dl-proxy](https://pypi.org/project/gofile-dl-proxy/) | 1.0.2 | 2026-05-06 | không ghi | [Lysagxra/GoFileDownloader](https://github.com/Lysagxra/GoFileDownloader) |
| [gofile2](https://pypi.org/project/gofile2/) | 2.1 | 2026-03-06 | MIT | [Itz-fork/Gofile2](https://github.com/Itz-fork/Gofile2) |
| [gofilepy](https://pypi.org/project/gofilepy/) | 0.3.3 | 2024-08-12 | MIT | [Alyetama/Gofile](https://github.com/Alyetama/Gofile) |
| [pygofile](https://pypi.org/project/pygofile/) | 1.0.2 | 2021-08-03 | MIT | [gautamajay52/pygofile](https://github.com/gautamajay52/pygofile) |
| [pygofile2](https://pypi.org/project/pygofile2/) | 1.0.0 | 2023-04-21 | MIT | [Micky014/gofile](https://github.com/Micky014/gofile) |
| [gofilepy-api](https://pypi.org/project/gofilepy-api/) | 0.2.10 | 2024-09-21 | MIT | [m0bb1n/gofilepy](https://github.com/m0bb1n/gofilepy) |
| [GofileIOUploader](https://pypi.org/project/gofileiouploader/) | 0.14.0 | 2026-02-03 | MIT | [alexmi256/gofile-uploader](https://github.com/alexmi256/gofile-uploader) |
| [getit-cli](https://pypi.org/project/getit-cli/) | 0.2.0 | 2026-01-30 | GPL | [Eltigani-web/getit](https://github.com/Eltigani-web/getit) |
| [aio-dl-manager](https://pypi.org/project/aio-dl-manager/) | 0.1.2 | 2026-11-30 | MIT | [aminelazz/aio-dl](https://github.com/aminelazz/aio-dl) |
| [shrip](https://pypi.org/project/shrip/) | 1.0.1 | 2026-03-09 | không ghi | [nbfrodri/shrip](https://github.com/nbfrodri/shrip) |
| [megaloader](https://pypi.org/project/megaloader/) | 0.4.0 | 2026-12-04 | không ghi | [totallynotdavid/megaloader](https://github.com/totallynotdavid/megaloader) |

### npm

| Gói | Phiên bản | Mô tả | Kho mã |
|---|---|---|---|
| [gofile-dl](https://www.npmjs.com/package/gofile-dl) | 0.1.1 | Download every file from a Gofile folder using the public share page. | [yyyywaiwai/gofile-dl](https://github.com/yyyywaiwai/gofile-dl) |
| [gofile-downloader](https://www.npmjs.com/package/gofile-downloader) | 0.0.2 | Lightweight Node.js module to retrieve download links for files. | [jujukingg/gofile-downloader](https://github.com/jujukingg/gofile-downloader) |
| [gofile-package](https://www.npmjs.com/package/gofile-package) | 1.0.1 | NPM package for Node.js to use the gofile.io API. | [notauthorisedxd/gofile-package](https://github.com/notauthorisedxd/gofile-package) |
| [gofile-apiwrapper](https://www.npmjs.com/package/gofile-apiwrapper) | 1.1.2 | API wrapper. | [404ProgramNotFound/apiWrap-Gofile](https://github.com/404ProgramNotFound/apiWrap-Gofile) |
| [@hackmesenpai/gofile-api-wrapper](https://www.npmjs.com/package/@hackmesenpai/gofile-api-wrapper) | 1.0.1 | Unofficial API wrapper for GoFile.io. | — |
| [gofile.js](https://www.npmjs.com/package/gofile.js) | 1.0.0 | Implement of gofile.io API including secret API. | [aeongdesu/gofile.js](https://github.com/aeongdesu/gofile.js) |
| [n8n-nodes-gofile](https://www.npmjs.com/package/n8n-nodes-gofile) | 0.1.0 | Gofile provides reliable, secure cloud storage for all your content needs. | — |
| [picgo-plugin-gofile](https://www.npmjs.com/package/picgo-plugin-gofile) | 0.1.0 | PicGo plugin for GoFile. | [songquanpeng/picgo-plugin-gofile](https://github.com/songquanpeng/picgo-plugin-gofile) |

### crates.io, Go, GitLab và MCP registry

| Nền tảng | Gói / dự án | Phiên bản | Ghi chú |
|---|---|---|---|
| crates.io | [gofile-dl](https://crates.io/crates/gofile-dl) | 0.1.1 | [fdkevin0/gofile-dl-rs](https://github.com/fdkevin0/gofile-dl-rs) — CLI và web downloader viết bằng Rust |
| Go | [rclone `backend/gofile`](https://pkg.go.dev/github.com/rclone/rclone/backend/gofile) | rclone v1.76.1 | Backend chính thức của rclone; yêu cầu `access_token`, băm MD5 |
| GitLab | [tigefa/gofile-cli](https://gitlab.com/tigefa/gofile-cli) | — | “CLI for the Gofile API” |
| GitLab | [laeartes/goFileUploader](https://gitlab.com/laeartes/goFileUploader) | — | “simple file uploader using gofile” |
| GitLab | [naisu/gofiledl](https://gitlab.com/naisu/gofiledl) | — | “Bulk downloader for gofile.io” |
| GitLab | [Lynquatiq/action-upload-gofile](https://gitlab.com/Lynquatiq/action-upload-gofile) | — | GitHub Action để upload file lên Gofile.io |
| MCP registry | — | — | Truy vấn `gofile` trên `registry.modelcontextprotocol.io` trả về `0` server |

## 4. Giới hạn của ảnh chụp

- Số sao, giấy phép và ngày commit thay đổi theo thời gian; hãy kiểm tra lại kho mã trước khi dựa vào.
- Một số kho không có `LICENSE`; khi đó mặc định mọi quyền được bảo lưu và không được tái sử dụng mã.
- Phân loại “chủ đề chính” và “đa dịch vụ” dựa trên tên và mô tả do tác giả viết, không phải đánh giá chất lượng.
- Các công cụ dùng endpoint riêng tư hoặc chưa công bố của Gofile có thể ngừng hoạt động bất cứ lúc nào khi dịch vụ thay đổi.
