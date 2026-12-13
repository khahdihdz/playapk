<p align="center">
  <img src="assets/logo.svg" alt="PlayAPK Termux" width="180">
</p>

<h1 align="center">PlayAPK Termux</h1>

<p align="center">Menu tiếng Việt trên Termux để tìm và tải APK <b>miễn phí</b> từ Google Play.</p>

## Cài đặt một dòng lệnh

Mở Termux và chạy:

```bash
curl -fsSL https://raw.githubusercontent.com/khahdihdz/playapk/main/install.sh | bash
```

Sau khi cài xong:

```bash
hash -r
playapk
```

Trình cài đặt sẽ tự kiểm tra dependency (`python`, `curl`), tạo môi trường Python riêng (venv) tại `~/.local/share/playapk/venv`, cài thư viện backend `goopdl==2.0.5` vào venv đó và đặt lệnh `playapk` vào `$PREFIX/bin`. Cài lại khi đã có bản cũ là nâng cấp, cấu hình và lịch sử vẫn được giữ nguyên.

Nếu chưa cấp quyền truy cập bộ nhớ cho Termux, hãy chạy một lần:

```bash
termux-setup-storage
```

## Tính năng

Menu chính tiếng Việt:

1. Tìm app theo tên, chọn số để tải
2. Tải app bằng package name hoặc link Google Play
3. Xem thông tin app
4. Tải nhiều app một lúc
5. Lịch sử đã tải (xóa một mục/xóa toàn bộ, không xóa file APK)
6. Cài đặt: thư mục lưu, kiến trúc, quốc gia, ngôn ngữ, split APK, OBB, số luồng tải
7. Kiểm tra cấu hình và kết nối
8. Kiểm tra cập nhật script và tự cập nhật từ GitHub
9. Hướng dẫn sử dụng và giới hạn
10. Cài đặt XAPK / APKS / APK từ file

Lệnh dòng lệnh:

```bash
playapk                              # mở menu
playapk search "zalo"                # tìm app theo tên
playapk info com.zing.zalo           # xem thông tin app
playapk download com.zing.zalo       # tải app
playapk download https://play.google.com/store/apps/details?id=com.zing.zalo
playapk download com.a com.b -o ~/storage/downloads/PlayAPK
playapk install ~/storage/downloads/app.xapk   # cài XAPK/APKS/APK từ file
playapk install app.apks --method rish         # ép phương thức: auto/rish/adb/root/open
playapk install ~/storage/downloads/PlayAPK/com.example.app_1.0 --yes
playapk history                      # lịch sử đã tải
playapk check-update                 # kiểm tra bản mới của script
playapk update [--force]             # tự cập nhật script
playapk uninstall                    # gỡ PlayAPK, giữ file APK đã tải
playapk --help
playapk --version
```

## File tải về ở đâu?

Mặc định: `Download/PlayAPK` (`~/storage/downloads/PlayAPK`), tự tạo khi tải lần đầu.

Mỗi app nằm trong một thư mục con riêng dạng `<package>_<phiên bản>/`, bên trong gồm:

- File APK chính, các file split APK (nếu app dạng App Bundle) và file OBB (nếu có)
- `manifest.json` ghi package, phiên bản, kiến trúc, quốc gia, thời gian tải và SHA-256 của từng file

Cài đặt app có nhiều file split: dùng SAI (Split APKs Installer) chọn cả thư mục của app, hoặc dùng máy tính chạy `adb install-multiple *.apk`. File OBB cần chép vào `Android/obb/<package>/` trên điện thoại trước khi mở app. PlayAPK không gộp split APK thành một file duy nhất.

Cấu hình lưu tại `~/.config/playapk/config` (quyền 600), lịch sử tại `~/.local/share/playapk/history.tsv`.

## Cài đặt XAPK / APKS / APK từ file

Chọn mục **10** trong menu: PlayAPK quét các file `.xapk`/`.apks`/`.apk` gần nhất trong thư mục tải (`Download/PlayAPK`) và thư mục `Download`, liệt kê kèm dung lượng + thời gian để chọn bằng số, hoặc dán đường dẫn file/thư mục thủ công. Dùng dòng lệnh:

```bash
playapk install <file.xapk|file.apks|file.apk|thư-mục-chứa-split> [--method auto|rish|adb|root|open] [--yes]
```

Trước khi cài, PlayAPK phân tích gói (base APK + split APK + OBB, package/phiên bản nếu gói có `manifest.json`), hiển thị danh sách file và phương thức sẽ dùng rồi hỏi xác nhận (trừ khi có `--yes`). Gói zip được kiểm tra chống path traversal/symlink trước khi giải nén vào thư mục tạm `~/.cache/playapk/install-*`; cài xong thư mục tạm được dọn, khi lỗi sẽ giữ lại và in đường dẫn để kiểm tra.

Phương thức cài theo thứ tự `auto`:

1. **rish/Shizuku** — `pm install-multiple -r` qua Shizuku, cần Shizuku đang chạy và Termux đã được cấp quyền.
2. **adb** — `adb install-multiple -r`, cần `adb get-state` trả về `device` (ví dụ gỡ lỗi không dây).
3. **root** — `su -c pm install-multiple -r`, cần máy đã root.
4. **open** — chuyển file gốc cho SAI/trình cài XAPK xử lý qua `termux-open`; PlayAPK không kiểm chứng được kết quả theo cách này và không chép OBB.

Giới hạn: Termux không tự cài split APK được nếu không có Shizuku (rish)/adb/root — không có các thứ đó thì cần SAI hoặc trình cài XAPK/APKS, PlayAPK không hứa cài trực tiếp 100%. Nếu gói có OBB và cài APK thành công bằng rish/adb/root, PlayAPK chép OBB vào `Android/obb/<package>/`; không ghi được sẽ báo rõ đường dẫn đích để chép tay. Nếu app đã cài trên máy có chữ ký khác, Android sẽ từ chối cài đè (`INSTALL_FAILED_UPDATE_INCOMPATIBLE`): muốn cài bản này phải gỡ bản cũ trước và sẽ mất dữ liệu của app; PlayAPK không tự gỡ app.

## Cập nhật và gỡ cài đặt

- Cập nhật: chọn mục 8 trong menu hoặc chạy `playapk update`. Script chỉ cập nhật khi có bản mới hơn (không hạ cấp trừ khi dùng `--force`), kiểm tra cú pháp và số phiên bản trước khi thay file, sao lưu bản cũ vào `~/.cache/playapk/`.
- Gỡ: chạy `playapk uninstall`. Lệnh `playapk`, helper và venv sẽ bị gỡ; script hỏi riêng có xóa cấu hình/lịch sử hay không; file APK đã tải luôn được giữ nguyên.

## Cách hoạt động và giới hạn

Google Play không có API công khai chính thức để tải APK. PlayAPK dùng thư viện mã nguồn mở [goopdl](https://pypi.org/project/goopdl/) 2.0.5 (giấy phép MIT) và cơ chế token ẩn danh của Aurora Store dispenser (`auroraoss.com/api/auth`). Token ẩn danh chỉ lưu trên máy của bạn tại `~/.config/goopdl` (quyền 0600), không có token/tài khoản nào bị hardcode trong code hay repo này.

Giới hạn cần biết:

- Chỉ tải app **miễn phí** cho nhu cầu cá nhân. App trả phí, app khóa vùng, app không tương thích thiết bị/kiến trúc hoặc có DRM/license check sẽ báo lỗi rõ ràng; PlayAPK không bypass thanh toán, DRM hay giới hạn vùng.
- Nếu máy chủ cấp token giới hạn tần suất (lỗi 429), hãy đợi vài phút rồi thử lại, đừng bấm tải liên tục.
- App dạng App Bundle thường gồm nhiều file split APK và có thể kèm OBB; tải được file không đồng nghĩa cài được bằng một lần bấm, xem hướng dẫn cài ở trên.
- Kết quả tìm kiếm/thông tin phụ thuộc quốc gia (`COUNTRY`, mặc định `VN`) và kiến trúc (`ARCH`, tự nhận diện máy) trong mục Cài đặt.

## Trạng thái kiểm chứng

- Đã kiểm chứng: lấy token ẩn danh thành công với quốc gia VN; toàn bộ test tự động (mock backend, không gọi mạng thật) đạt, gồm tách package từ link Play, cấu hình, lịch sử, manifest + SHA-256, tải giả lập nhiều file, lỗi app trả phí, phân tích/cài giả lập XAPK/APKS (chống path traversal, chọn phương thức rish/adb/root/open, chép OBB), cài/gỡ và tự cập nhật với máy chủ local.
- Chưa kiểm chứng: tải thật một APK từ Google Play và cài thật XAPK/APKS trên điện thoại. Môi trường phát triển bị proxy chặn kết nối tới máy chủ Google Play (403) nên chưa tải thật được file nào từ đó. Bước test đầu tiên trên điện thoại: cài bằng lệnh một dòng ở trên, rồi tải một app miễn phí nhỏ, ví dụ `playapk download com.kolehoenicke.apkextractor`, và kiểm tra thư mục `Download/PlayAPK`.

## Phát triển

Chạy test (không cần mạng, backend được mock):

```bash
python3 -m unittest discover -s tests -v
```

## Giấy phép

MIT, xem file [LICENSE](LICENSE).
