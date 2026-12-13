#!/usr/bin/env bash
# Cai dat PlayAPK Termux bang mot dong lenh:
#   curl -fsSL https://raw.githubusercontent.com/khahdihdz/playapk/main/install.sh | bash
set -eu

APP_VERSION="1.1.0"
GOOPDL_VERSION="2.0.5"
RAW_BASE="${PLAYAPK_RAW_BASE:-https://raw.githubusercontent.com/khahdihdz/playapk/main}"
SOURCE_DIR="${PLAYAPK_SOURCE_DIR:-}"

if [ -z "${HOME:-}" ]; then
  echo "Lỗi: không xác định được thư mục HOME." >&2
  exit 1
fi

CONFIG_DIR="${PLAYAPK_CONFIG_DIR:-$HOME/.config/playapk}"
DATA_DIR="${PLAYAPK_DATA_DIR:-$HOME/.local/share/playapk}"
VENV_DIR="$DATA_DIR/venv"

# Termux: cai vao $PREFIX/bin. Ngoai Termux: ~/.local/bin (de test duoc).
if [ -n "${PREFIX:-}" ] && [ -d "$PREFIX" ]; then
  BIN_DIR="$PREFIX/bin"
  IS_TERMUX=1
else
  BIN_DIR="$HOME/.local/bin"
  IS_TERMUX=0
fi

echo "=== Cài đặt PlayAPK Termux v$APP_VERSION ==="
if [ "$IS_TERMUX" -eq 1 ]; then
  echo "Môi trường: Termux ($PREFIX)"
else
  echo "Môi trường: không phải Termux, cài vào $BIN_DIR để dùng/test."
fi

# Dependency he thong: chi cai cai thieu, liet ke ro.
missing=""
command -v python3 >/dev/null 2>&1 || missing="$missing python"
command -v curl >/dev/null 2>&1 || missing="$missing curl"
if [ -n "$missing" ]; then
  if command -v pkg >/dev/null 2>&1; then
    echo "Đang cài dependency còn thiếu:$missing"
    # shellcheck disable=SC2086
    pkg install -y $missing
  else
    echo "Lỗi: thiếu dependency:$missing và không có lệnh pkg để tự cài." >&2
    echo "Trên Termux hãy chạy: pkg install -y python curl" >&2
    exit 1
  fi
fi
command -v python3 >/dev/null 2>&1 || { echo "Lỗi: vẫn không tìm thấy python3." >&2; exit 1; }
if [ -z "$SOURCE_DIR" ]; then
  command -v curl >/dev/null 2>&1 || { echo "Lỗi: vẫn không tìm thấy curl." >&2; exit 1; }
fi

mkdir -p "$BIN_DIR" "$DATA_DIR" "$CONFIG_DIR"

# Tao venv rieng, khong dung vao Python he thong.
if [ ! -x "$VENV_DIR/bin/python" ]; then
  echo "Đang tạo môi trường Python riêng tại $VENV_DIR ..."
  if ! python3 -m venv "$VENV_DIR"; then
    echo "Lỗi: tạo venv thất bại. Trên Termux hãy thử: pkg install -y python" >&2
    exit 1
  fi
fi

if [ "${PLAYAPK_SKIP_PIP:-0}" = "1" ]; then
  echo "Bỏ qua cài goopdl (PLAYAPK_SKIP_PIP=1, chỉ dùng khi test)."
else
  echo "Đang cài goopdl==$GOOPDL_VERSION vào venv (lần đầu có thể mất ít phút)..."
  "$VENV_DIR/bin/pip" install -q --upgrade "goopdl==$GOOPDL_VERSION"
fi

fetch_to() {
  # fetch_to <ten-file-tren-repo> <duong-dan-dich-tam>
  local name="$1" dest="$2" attempt sep
  if [ -n "$SOURCE_DIR" ]; then
    cp -f "$SOURCE_DIR/$name" "$dest"
    return 0
  fi
  attempt=1
  while [ "$attempt" -le 3 ]; do
    if curl -fsSL --connect-timeout 10 --max-time 120 \
        "$RAW_BASE/$name?cb=$(date +%s)-$attempt" -o "$dest"; then
      return 0
    fi
    attempt=$((attempt + 1))
    sleep 1
  done
  return 1
}

TMP_SH="$BIN_DIR/.playapk.tmp.$$"
TMP_PY="$DATA_DIR/.playapk.py.tmp.$$"
trap 'rm -f "$TMP_SH" "$TMP_PY"' EXIT

echo "Đang tải PlayAPK..."
fetch_to "playapk.sh" "$TMP_SH" || { echo "Lỗi: tải playapk.sh thất bại." >&2; exit 1; }
fetch_to "playapk.py" "$TMP_PY" || { echo "Lỗi: tải playapk.py thất bại." >&2; exit 1; }

bash -n "$TMP_SH" || { echo "Lỗi: playapk.sh tải về bị lỗi cú pháp, không cài." >&2; exit 1; }
"$VENV_DIR/bin/python" -m py_compile "$TMP_PY" || {
  echo "Lỗi: playapk.py tải về bị lỗi cú pháp, không cài." >&2
  exit 1
}

# Doi shebang thanh bash that tren may nay (Termux khong co /usr/bin/env).
BASH_PATH="$(command -v bash || echo /usr/bin/env bash)"
TMP_SH2="$BIN_DIR/.playapk.tmp2.$$"
{
  printf '#!%s\n' "$BASH_PATH"
  tail -n +2 "$TMP_SH"
} > "$TMP_SH2"
mv -f "$TMP_SH2" "$TMP_SH"
chmod +x "$TMP_SH"

# Xoa ban cu truoc khi cai ban moi; giu nguyen cau hinh va lich su.
rm -f "$BIN_DIR/playapk" "$DATA_DIR/playapk.py"
mv -f "$TMP_PY" "$DATA_DIR/playapk.py"
mv -f "$TMP_SH" "$BIN_DIR/playapk"
chmod +x "$BIN_DIR/playapk"
trap - EXIT

echo "Đang kiểm tra lệnh playapk..."
if ! PLAYAPK_CONFIG_DIR="$CONFIG_DIR" PLAYAPK_DATA_DIR="$DATA_DIR" \
     "$BIN_DIR/playapk" --version; then
  echo "Lỗi: cài xong nhưng lệnh playapk --version không chạy được." >&2
  exit 1
fi

case ":$PATH:" in
  *":$BIN_DIR:"*) ;;
  *)
    echo "Lưu ý: $BIN_DIR chưa nằm trong PATH."
    echo "Thêm dòng sau vào ~/.bashrc rồi mở lại Termux:"
    echo "export PATH=\"$BIN_DIR:\$PATH\""
    ;;
esac

echo ""
echo "Cài đặt thành công PlayAPK v$APP_VERSION."
echo "Chạy lệnh sau để mở menu (nếu shell còn nhớ lệnh cũ, chạy hash -r trước):"
echo "hash -r"
echo "playapk"
echo "Thư mục tải mặc định: ~/storage/downloads/PlayAPK (Download/PlayAPK)"
echo "Nếu chưa cấp quyền bộ nhớ, hãy chạy một lần: termux-setup-storage"
