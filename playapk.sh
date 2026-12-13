#!/usr/bin/env bash
# PlayAPK Termux - menu tieng Viet tai APK mien phi tu Google Play.
# Backend: goopdl (Python, trong venv) + Aurora anonymous token dispenser.
set -u

APP_VERSION="1.1.0"
GOOPDL_VERSION="2.0.5"
RAW_BASE="${PLAYAPK_RAW_BASE:-https://raw.githubusercontent.com/khahdihdz/playapk/main}"

CONFIG_DIR="${PLAYAPK_CONFIG_DIR:-$HOME/.config/playapk}"
DATA_DIR="${PLAYAPK_DATA_DIR:-$HOME/.local/share/playapk}"
CACHE_DIR="${PLAYAPK_CACHE_DIR:-$HOME/.cache/playapk}"
CONFIG_FILE="$CONFIG_DIR/config"
HISTORY_FILE="$DATA_DIR/history.tsv"
VENV_DIR="$DATA_DIR/venv"

# Gia tri mac dinh, se bi ghi de boi file cau hinh.
DOWNLOAD_DIR="$HOME/storage/downloads/PlayAPK"
ARCH=""
COUNTRY="VN"
LOCALE="vi"
SPLITS="1"
EXTRAS="1"
CONCURRENT="2"

detect_arch() {
  case "$(uname -m 2>/dev/null)" in
    aarch64|arm64) echo "arm64" ;;
    armv7*|armv8l) echo "armv7" ;;
    x86_64|amd64) echo "x86_64" ;;
    i386|i686|x86) echo "x86" ;;
    *) echo "arm64" ;;
  esac
}
ARCH="$(detect_arch)"

load_config() {
  [ -f "$CONFIG_FILE" ] || return 0
  local key value
  while IFS='=' read -r key value || [ -n "$key" ]; do
    # Bo khoang trang dau/cuoi cua key, giu nguyen value (ke ca dau = va khoang trang).
    key="$(printf '%s' "$key" | tr -d ' \t\r')"
    value="$(printf '%s' "$value" | sed 's/\r$//')"
    case "$key" in
      DOWNLOAD_DIR) [ -n "$value" ] && DOWNLOAD_DIR="$value" ;;
      ARCH) case "$value" in arm64|armv7|x86_64|x86) ARCH="$value" ;; esac ;;
      COUNTRY) [ -n "$value" ] && COUNTRY="$value" ;;
      LOCALE) [ -n "$value" ] && LOCALE="$value" ;;
      SPLITS) case "$value" in 0|1) SPLITS="$value" ;; esac ;;
      EXTRAS) case "$value" in 0|1) EXTRAS="$value" ;; esac ;;
      CONCURRENT) case "$value" in 1|2|3) CONCURRENT="$value" ;; esac ;;
    esac
  done < "$CONFIG_FILE"
  case "$DOWNLOAD_DIR" in
    "~/"*) DOWNLOAD_DIR="$HOME/${DOWNLOAD_DIR#~/}" ;;
    "~") DOWNLOAD_DIR="$HOME" ;;
  esac
}

save_config() {
  mkdir -p "$CONFIG_DIR" || return 1
  local tmp="$CONFIG_FILE.tmp.$$"
  {
    printf 'DOWNLOAD_DIR=%s\n' "$DOWNLOAD_DIR"
    printf 'ARCH=%s\n' "$ARCH"
    printf 'COUNTRY=%s\n' "$COUNTRY"
    printf 'LOCALE=%s\n' "$LOCALE"
    printf 'SPLITS=%s\n' "$SPLITS"
    printf 'EXTRAS=%s\n' "$EXTRAS"
    printf 'CONCURRENT=%s\n' "$CONCURRENT"
  } > "$tmp" || return 1
  chmod 600 "$tmp" 2>/dev/null || true
  mv -f "$tmp" "$CONFIG_FILE"
  chmod 600 "$CONFIG_FILE" 2>/dev/null || true
}

helper_path() {
  if [ -f "$DATA_DIR/playapk.py" ]; then
    printf '%s' "$DATA_DIR/playapk.py"
    return 0
  fi
  # Che do chay truc tiep tu thu muc source (dev/test).
  local self_dir
  self_dir="$(cd "$(dirname "$0")" 2>/dev/null && pwd)"
  if [ -n "$self_dir" ] && [ -f "$self_dir/playapk.py" ]; then
    printf '%s' "$self_dir/playapk.py"
    return 0
  fi
  return 1
}

python_bin() {
  if [ -x "$VENV_DIR/bin/python" ]; then
    printf '%s' "$VENV_DIR/bin/python"
  elif command -v python3 >/dev/null 2>&1; then
    command -v python3
  else
    return 1
  fi
}

run_py() {
  local helper py
  helper="$(helper_path)" || {
    echo "Lỗi: không tìm thấy playapk.py. Hãy cài lại PlayAPK bằng lệnh cài một dòng:" >&2
    echo "curl -fsSL https://raw.githubusercontent.com/khahdihdz/playapk/main/install.sh | bash" >&2
    return 1
  }
  py="$(python_bin)" || {
    echo "Lỗi: không tìm thấy Python. Trên Termux hãy chạy: pkg install -y python" >&2
    return 1
  }
  PLAYAPK_CONFIG_DIR="$CONFIG_DIR" PLAYAPK_DATA_DIR="$DATA_DIR" PLAYAPK_CACHE_DIR="$CACHE_DIR" "$py" "$helper" "$@"
}

pause_menu() {
  printf '\nNhấn Enter để quay lại menu...'
  read -r _ || true
}

print_logo() {
  cat <<'EOF'
 ____  _        _ __   __  _    ____  _  __
|  _ \| |      / \\ \ / / / \  |  _ \| |/ /
| |_) | |     / _ \\ V / / _ \ | |_) | ' /
|  __/| |___ / ___ \| | / ___ \|  __/| . \
|_|   |_____/_/   \_\_|/_/   \_\_|   |_|\_\
EOF
  echo "PlayAPK Termux v$APP_VERSION - tải APK miễn phí từ Google Play"
}

print_menu() {
  print_logo
  cat <<EOF

 1. Tìm app theo tên
 2. Tải app bằng package name hoặc link Google Play
 3. Xem thông tin app
 4. Tải nhiều app một lúc
 5. Lịch sử đã tải
 6. Cài đặt
 7. Kiểm tra cấu hình và kết nối
 8. Kiểm tra cập nhật script
 9. Hướng dẫn sử dụng và giới hạn
10. Cài đặt XAPK / APKS / APK từ file
 0. Thoát

Thư mục tải: $DOWNLOAD_DIR
Kiến trúc: $ARCH - Quốc gia: $COUNTRY - Ngôn ngữ: $LOCALE
EOF
}

menu_search() {
  local query
  printf 'Nhập tên app cần tìm (Enter trống để quay lại): '
  read -r query || return 0
  [ -n "$query" ] || return 0
  run_py search --pick "$query"
}

menu_download_one() {
  local item
  printf 'Nhập package name hoặc link Google Play (Enter trống để quay lại): '
  read -r item || return 0
  [ -n "$item" ] || return 0
  run_py download "$item"
}

menu_info() {
  local item
  printf 'Nhập package name hoặc link Google Play (Enter trống để quay lại): '
  read -r item || return 0
  [ -n "$item" ] || return 0
  run_py info "$item"
}

menu_download_many() {
  echo "Nhập mỗi dòng một package name hoặc link Google Play."
  echo "Nhập dòng trống để bắt đầu tải, hoặc q để quay lại."
  local items=() line
  while true; do
    printf '> '
    read -r line || break
    [ -z "$line" ] && break
    if [ "$line" = "q" ] && [ "${#items[@]}" -eq 0 ]; then
      return 0
    fi
    items+=("$line")
  done
  if [ "${#items[@]}" -eq 0 ]; then
    echo "Chưa nhập app nào."
    return 0
  fi
  run_py download "${items[@]}"
}

menu_install() {
  run_py install --pick
}

menu_history() {
  while true; do
    echo ""
    echo "=== Lịch sử đã tải ==="
    run_py history || true
    echo ""
    echo "Nhập số mục để xóa khỏi lịch sử, a để xóa toàn bộ, Enter/q để quay lại."
    printf 'Lựa chọn: '
    local choice answer
    read -r choice || return 0
    case "$choice" in
      ""|q|0) return 0 ;;
      a|A)
        printf 'Xóa toàn bộ lịch sử? File APK không bị xóa. (y/N): '
        read -r answer || return 0
        case "$answer" in
          y|Y|yes) run_py history --clear --yes ;;
          *) echo "Đã hủy." ;;
        esac
        ;;
      *[!0-9]*)
        echo "Lựa chọn không hợp lệ."
        ;;
      *)
        run_py history --delete "$choice"
        ;;
    esac
  done
}

on_off() {
  if [ "$1" = "1" ]; then echo "bật"; else echo "tắt"; fi
}

menu_settings() {
  while true; do
    cat <<EOF

=== Cài đặt ===
 1. Thư mục lưu file: $DOWNLOAD_DIR
 2. Kiến trúc: $ARCH (arm64 / armv7 / x86_64 / x86)
 3. Quốc gia Play Store: $COUNTRY
 4. Ngôn ngữ: $LOCALE
 5. Tải split APK: $(on_off "$SPLITS")
 6. Tải OBB/file phụ: $(on_off "$EXTRAS")
 7. Số luồng tải đồng thời: $CONCURRENT (1-3)
 0. Quay lại
EOF
    printf 'Chọn mục cần sửa: '
    local choice value
    read -r choice || return 0
    case "$choice" in
      0|"") return 0 ;;
      1)
        printf 'Thư mục mới (Enter để giữ nguyên): '
        read -r value || continue
        if [ -n "$value" ]; then
          DOWNLOAD_DIR="$value"
          load_config >/dev/null 2>&1 || true
          DOWNLOAD_DIR="$value"
          case "$DOWNLOAD_DIR" in
            "~/"*) DOWNLOAD_DIR="$HOME/${DOWNLOAD_DIR#~/}" ;;
          esac
          save_config && echo "Đã lưu thư mục: $DOWNLOAD_DIR"
        fi
        ;;
      2)
        printf 'Kiến trúc (arm64/armv7/x86_64/x86, Enter để tự nhận diện lại): '
        read -r value || continue
        if [ -z "$value" ]; then
          ARCH="$(detect_arch)"
        else
          case "$value" in
            arm64|armv7|x86_64|x86) ARCH="$value" ;;
            *) echo "Kiến trúc không hợp lệ, giữ nguyên $ARCH."; continue ;;
          esac
        fi
        save_config && echo "Đã lưu kiến trúc: $ARCH"
        ;;
      3)
        printf 'Mã quốc gia 2 chữ cái (ví dụ VN, US): '
        read -r value || continue
        value="$(printf '%s' "$value" | tr '[:lower:]' '[:upper:]' | tr -d ' ')"
        if [ "${#value}" -eq 2 ]; then
          COUNTRY="$value"; save_config && echo "Đã lưu quốc gia: $COUNTRY"
        else
          echo "Mã quốc gia phải gồm 2 chữ cái, giữ nguyên $COUNTRY."
        fi
        ;;
      4)
        printf 'Mã ngôn ngữ (ví dụ vi, en): '
        read -r value || continue
        value="$(printf '%s' "$value" | tr -d ' ')"
        if [ -n "$value" ]; then
          LOCALE="$value"; save_config && echo "Đã lưu ngôn ngữ: $LOCALE"
        fi
        ;;
      5)
        if [ "$SPLITS" = "1" ]; then SPLITS="0"; else SPLITS="1"; fi
        save_config && echo "Tải split APK: $(on_off "$SPLITS")"
        ;;
      6)
        if [ "$EXTRAS" = "1" ]; then EXTRAS="0"; else EXTRAS="1"; fi
        save_config && echo "Tải OBB/file phụ: $(on_off "$EXTRAS")"
        ;;
      7)
        printf 'Số luồng tải (1-3): '
        read -r value || continue
        case "$value" in
          1|2|3) CONCURRENT="$value"; save_config && echo "Đã lưu số luồng: $CONCURRENT" ;;
          *) echo "Chỉ nhận 1, 2 hoặc 3." ;;
        esac
        ;;
      *) echo "Lựa chọn không hợp lệ." ;;
    esac
  done
}

menu_check() {
  echo "=== Kiểm tra cấu hình và kết nối ==="
  echo "Phiên bản script: $APP_VERSION (goopdl $GOOPDL_VERSION)"
  echo "File cấu hình: $CONFIG_FILE"
  echo "Lịch sử: $HISTORY_FILE"
  if [ -x "$VENV_DIR/bin/python" ]; then
    echo "Môi trường Python (venv): $VENV_DIR"
  else
    echo "Môi trường Python (venv): chưa có, đang dùng python3 hệ thống nếu có."
  fi
  run_py check
}

menu_help() {
  cat <<EOF
=== Hướng dẫn sử dụng ===
- Menu 1: tìm app theo tên rồi nhập số để tải.
- Menu 2: dán package name (ví dụ com.zing.zalo) hoặc link Google Play.
- Menu 4: nhập nhiều package/link, mỗi dòng một app, dòng trống để tải.
- File tải về thư mục: $DOWNLOAD_DIR
  Mỗi app nằm trong thư mục con riêng kèm manifest.json ghi SHA-256.
- App có nhiều file split APK: cài bằng SAI (Split APKs Installer)
  chọn cả thư mục của app, hoặc dùng adb install-multiple trên máy tính.
- App có file OBB: chép .obb vào Android/obb/<package>/ trước khi mở app.
- Menu 10: cài đặt XAPK/APKS/APK từ file (quét file gần nhất trong
  thư mục tải và Download, chọn bằng số hoặc dán đường dẫn).
  Lệnh tương đương: playapk install <file> [--method auto|rish|adb|root|open] [--yes]
- Lệnh dòng lệnh: playapk search/info/download/install/history/check-update/
  update/uninstall/--help/--version. Gõ playapk --help để xem chi tiết.

=== Giới hạn ===
- Chỉ tải app MIỄN PHÍ. App trả phí, khóa vùng, không tương thích
  thiết bị hoặc có DRM/license check sẽ báo lỗi rõ ràng, không bypass.
- Google Play không có API tải APK chính thức; PlayAPK dùng thư viện
  mã nguồn mở goopdl $GOOPDL_VERSION và token ẩn danh của Aurora dispenser.
  Token chỉ lưu trên máy của bạn, không gửi đi nơi khác.
- Nếu bị giới hạn tần suất (429), hãy đợi vài phút rồi thử lại.
- Tải được file không đồng nghĩa cài được bằng một lần bấm nếu app
  gồm split APK/OBB, xem hướng dẫn cài ở trên.
- Cài XAPK/APKS (menu 10): Termux không tự cài split APK được nếu
  không có Shizuku (rish), adb hoặc root. Không có các thứ đó,
  PlayAPK sẽ chuyển file cho SAI/trình cài XAPK xử lý qua termux-open
  và không kiểm chứng được kết quả. Khác chữ ký với bản đang cài thì
  phải gỡ bản cũ trước (mất dữ liệu); PlayAPK không tự gỡ app.
EOF
}

# So sanh phien ban dang x.y.z: tra 0 neu $1 > $2.
version_gt() {
  local a="$1" b="$2" i x y
  local IFS='.'
  # shellcheck disable=SC2206
  local pa=($a) pb=($b)
  unset IFS
  for i in 0 1 2; do
    x="${pa[$i]:-0}"; y="${pb[$i]:-0}"
    x="${x//[^0-9]/}"; y="${y//[^0-9]/}"
    [ -n "$x" ] || x=0
    [ -n "$y" ] || y=0
    if [ "$x" -gt "$y" ]; then return 0; fi
    if [ "$x" -lt "$y" ]; then return 1; fi
  done
  return 1
}

fetch_file() {
  # fetch_file <url> <dest>: thu lai 3 lan, them cache-buster.
  local url="$1" dest="$2" attempt sep
  case "$url" in
    *\?*) sep="&" ;;
    *) sep="?" ;;
  esac
  attempt=1
  while [ "$attempt" -le 3 ]; do
    if curl -fsSL --connect-timeout 10 --max-time 120 \
        "${url}${sep}cb=$(date +%s)-$attempt" -o "$dest"; then
      return 0
    fi
    attempt=$((attempt + 1))
    sleep 1
  done
  return 1
}

fetch_stdout() {
  local url="$1" attempt sep out
  case "$url" in
    *\?*) sep="&" ;;
    *) sep="?" ;;
  esac
  attempt=1
  while [ "$attempt" -le 3 ]; do
    if out="$(curl -fsSL --connect-timeout 10 --max-time 30 \
        "${url}${sep}cb=$(date +%s)-$attempt" 2>/dev/null)"; then
      printf '%s' "$out"
      return 0
    fi
    attempt=$((attempt + 1))
    sleep 1
  done
  return 1
}

remote_version() {
  local v
  v="$(fetch_stdout "$RAW_BASE/VERSION")" || return 1
  v="$(printf '%s' "$v" | tr -d ' \t\r\n')"
  case "$v" in
    [0-9]*.[0-9]*.[0-9]*) printf '%s' "$v" ;;
    *) return 1 ;;
  esac
}

do_check_update() {
  local remote
  remote="$(remote_version)" || {
    echo "Không đọc được phiên bản mới nhất từ GitHub (kiểm tra mạng rồi thử lại)." >&2
    return 1
  }
  echo "Phiên bản hiện tại: $APP_VERSION"
  echo "Phiên bản mới nhất: $remote"
  if version_gt "$remote" "$APP_VERSION"; then
    echo "Có bản mới. Chạy: playapk update"
  else
    echo "Bạn đang dùng bản mới nhất."
  fi
}

fix_shebang() {
  # fix_shebang <file>: doi dong dau thanh bash that tren may nay (Termux khong co /usr/bin/env).
  local file="$1" bash_path tmp
  bash_path="$(command -v bash 2>/dev/null || echo /usr/bin/env bash)"
  tmp="$file.shebang.$$"
  {
    printf '#!%s\n' "$bash_path"
    tail -n +2 "$file"
  } > "$tmp" && mv -f "$tmp" "$file"
}

do_update() {
  # do_update [--force] [--from-menu]
  local force=0 from_menu=0 arg
  for arg in "$@"; do
    case "$arg" in
      --force) force=1 ;;
      --from-menu) from_menu=1 ;;
    esac
  done
  local remote
  remote="$(remote_version)" || {
    echo "Không đọc được phiên bản mới nhất từ GitHub (kiểm tra mạng rồi thử lại)." >&2
    return 1
  }
  echo "Phiên bản hiện tại: $APP_VERSION - mới nhất: $remote"
  if ! version_gt "$remote" "$APP_VERSION" && [ "$force" -ne 1 ]; then
    echo "Bạn đang dùng bản mới nhất, không cập nhật (không hạ cấp)."
    return 0
  fi

  local self_path self_dir helper_target
  self_path="$0"
  case "$self_path" in
    /*) ;;
    *) self_path="$(command -v "$self_path" 2>/dev/null || printf '%s/%s' "$(pwd)" "$self_path")" ;;
  esac
  self_dir="$(dirname "$self_path")"
  mkdir -p "$DATA_DIR" "$CACHE_DIR" || return 1
  helper_target="$DATA_DIR/playapk.py"

  local tmp_sh tmp_py
  tmp_sh="$self_dir/.playapk.sh.tmp.$$"
  tmp_py="$DATA_DIR/.playapk.py.tmp.$$"
  # Don dep khi loi.
  if ! fetch_file "$RAW_BASE/playapk.sh" "$tmp_sh"; then
    echo "Tải playapk.sh bản mới thất bại, giữ nguyên bản cũ." >&2
    rm -f "$tmp_sh" "$tmp_py"
    return 1
  fi
  if ! fetch_file "$RAW_BASE/playapk.py" "$tmp_py"; then
    echo "Tải playapk.py bản mới thất bại, giữ nguyên bản cũ." >&2
    rm -f "$tmp_sh" "$tmp_py"
    return 1
  fi
  if ! bash -n "$tmp_sh" 2>/dev/null; then
    echo "Bản mới tải về bị lỗi cú pháp shell, giữ nguyên bản cũ." >&2
    rm -f "$tmp_sh" "$tmp_py"
    return 1
  fi
  local py
  py="$(python_bin || echo python3)"
  if ! "$py" -m py_compile "$tmp_py" 2>/dev/null; then
    echo "Bản mới tải về bị lỗi cú pháp Python, giữ nguyên bản cũ." >&2
    rm -f "$tmp_sh" "$tmp_py"
    return 1
  fi
  local new_version
  new_version="$(grep -m1 '^APP_VERSION=' "$tmp_sh" | cut -d'"' -f2)"
  if [ "$new_version" != "$remote" ]; then
    echo "Phiên bản trong script mới ($new_version) không khớp VERSION ($remote), giữ nguyên bản cũ." >&2
    rm -f "$tmp_sh" "$tmp_py"
    return 1
  fi
  local new_goopdl
  new_goopdl="$(grep -m1 '^GOOPDL_VERSION=' "$tmp_sh" | cut -d'"' -f2)"
  [ -n "$new_goopdl" ] || new_goopdl="$GOOPDL_VERSION"

  # Sao luu ban cu truoc khi thay.
  local stamp
  stamp="$(date +%Y%m%d%H%M%S)"
  cp -f "$self_path" "$CACHE_DIR/playapk-$APP_VERSION-$stamp.bak" 2>/dev/null || true
  if [ -f "$helper_target" ]; then
    cp -f "$helper_target" "$CACHE_DIR/playapk.py-$APP_VERSION-$stamp.bak" 2>/dev/null || true
  fi

  fix_shebang "$tmp_sh"
  chmod +x "$tmp_sh" 2>/dev/null || true
  mv -f "$tmp_py" "$helper_target" || { rm -f "$tmp_sh" "$tmp_py"; return 1; }
  mv -f "$tmp_sh" "$self_path" || return 1
  chmod +x "$self_path" 2>/dev/null || true

  if [ "${PLAYAPK_SKIP_PIP:-0}" != "1" ] && [ -x "$VENV_DIR/bin/pip" ]; then
    echo "Đang cài goopdl==$new_goopdl vào venv..."
    if ! "$VENV_DIR/bin/pip" install -q "goopdl==$new_goopdl"; then
      echo "Cảnh báo: cài goopdl==$new_goopdl chưa thành công, hãy chạy lại lệnh cài một dòng nếu tải app bị lỗi." >&2
    fi
  fi

  echo "Đã cập nhật PlayAPK lên bản $remote."
  if [ "$from_menu" -eq 1 ]; then
    echo "Đang mở lại menu bản mới..."
    exec "$self_path"
  fi
  return 0
}

do_uninstall() {
  local assume_yes=0 purge=0 arg
  for arg in "$@"; do
    case "$arg" in
      --yes|-y) assume_yes=1 ;;
      --purge) purge=1 ;;
    esac
  done
  local self_path
  self_path="$0"
  case "$self_path" in
    /*) ;;
    *) self_path="$(command -v "$self_path" 2>/dev/null || printf '%s/%s' "$(pwd)" "$self_path")" ;;
  esac
  case "$(basename "$self_path")" in
    playapk) ;;
    *)
      if [ "${PLAYAPK_ALLOW_UNINSTALL_SOURCE:-0}" != "1" ]; then
        echo "Bạn đang chạy script từ thư mục source ($self_path), không gỡ để tránh xóa nhầm source." >&2
        echo "Hãy chạy lệnh playapk đã cài rồi gõ: playapk uninstall" >&2
        return 1
      fi
      ;;
  esac
  if [ "$assume_yes" -ne 1 ]; then
    printf 'Gỡ PlayAPK (lệnh playapk, helper và venv)? File APK đã tải vẫn giữ nguyên. (y/N): '
    local answer
    read -r answer || return 0
    case "$answer" in
      y|Y|yes) ;;
      *) echo "Đã hủy gỡ cài đặt."; return 0 ;;
    esac
    printf 'Xóa luôn cấu hình và lịch sử? (y/N): '
    read -r answer || answer=""
    case "$answer" in
      y|Y|yes) purge=1 ;;
    esac
  fi
  rm -rf "$VENV_DIR"
  rm -f "$DATA_DIR/playapk.py"
  if [ "$purge" -eq 1 ]; then
    rm -rf "$CONFIG_DIR"
    rm -f "$HISTORY_FILE"
    echo "Đã xóa cấu hình và lịch sử."
  else
    echo "Giữ lại cấu hình ($CONFIG_DIR) và lịch sử ($HISTORY_FILE)."
  fi
  rm -f "$self_path"
  echo "Đã gỡ PlayAPK. File APK đã tải trong $DOWNLOAD_DIR vẫn còn nguyên."
  echo "Nếu shell còn nhớ lệnh cũ, hãy chạy: hash -r"
}

print_help() {
  cat <<EOF
PlayAPK Termux v$APP_VERSION - tải APK miễn phí từ Google Play

Cách dùng:
  playapk                              Mở menu tiếng Việt
  playapk search "zalo"                Tìm app theo tên
  playapk info com.zing.zalo           Xem thông tin app
  playapk download com.zing.zalo       Tải app
  playapk download <link-google-play>  Tải từ link Google Play
  playapk download com.a com.b -o DIR  Tải nhiều app vào thư mục DIR
  playapk install <file.xapk>          Cài XAPK/APKS/APK từ file
  playapk install <file> --method rish Ép phương thức cài (auto/rish/adb/root/open)
  playapk install <thư-mục-split> --yes Cài thư mục split, không hỏi xác nhận
  playapk history                      Lịch sử đã tải
  playapk check-update                 Kiểm tra bản mới của script
  playapk update [--force]             Tự cập nhật script từ GitHub
  playapk uninstall [--yes] [--purge]  Gỡ PlayAPK (giữ file APK đã tải)
  playapk --help                       Hướng dẫn này
  playapk --version                    Hiện phiên bản

Thư mục tải mặc định: $DOWNLOAD_DIR
Chỉ tải app miễn phí; app trả phí/khóa vùng/DRM sẽ báo lỗi rõ ràng.
EOF
}

main_menu() {
  while true; do
    print_menu
    printf '\nChọn mục (0-10): '
    local choice
    if ! read -r choice; then
      echo ""
      return 0
    fi
    case "$choice" in
      1) menu_search; pause_menu ;;
      2) menu_download_one; pause_menu ;;
      3) menu_info; pause_menu ;;
      4) menu_download_many; pause_menu ;;
      5) menu_history ;;
      6) menu_settings ;;
      7) menu_check; pause_menu ;;
      8)
        do_check_update || true
        printf 'Cập nhật ngay nếu có bản mới? (y/N): '
        local answer
        read -r answer || answer=""
        case "$answer" in
          y|Y|yes) do_update --from-menu; pause_menu ;;
          *) pause_menu ;;
        esac
        ;;
      9) menu_help; pause_menu ;;
      10) menu_install; pause_menu ;;
      0|q) echo "Tạm biệt anh, hẹn gặp lại!"; return 0 ;;
      "") ;;
      *) echo "Lựa chọn không hợp lệ, hãy nhập số từ 0 đến 10."; pause_menu ;;
    esac
  done
}

load_config

case "${1:-}" in
  "")
    main_menu
    ;;
  --help|-h|help)
    print_help
    ;;
  --version|-v|version)
    echo "PlayAPK $APP_VERSION (goopdl $GOOPDL_VERSION)"
    ;;
  check-update)
    do_check_update
    ;;
  update)
    shift
    do_update "$@"
    exit $?
    ;;
  uninstall)
    shift
    do_uninstall "$@"
    exit $?
    ;;
  search|info|download|install|history|check)
    run_py "$@"
    exit $?
    ;;
  *)
    echo "Lệnh không hợp lệ: $1" >&2
    print_help >&2
    exit 1
    ;;
esac
