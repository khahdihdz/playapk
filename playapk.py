#!/usr/bin/env python3
"""PlayAPK Termux helper: tim/thong tin/tai APK mien phi tu Google Play.

Backend: goopdl 2.0.5 (MIT) + Aurora anonymous token dispenser.
Chi tai app mien phi; khong bypass thanh toan/DRM/khoa vung.
Import goopdl theo kieu lazy de --help va test khong can mang.
"""
import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

APP_VERSION = "1.1.0"
GOOPDL_VERSION = "2.0.5"
PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z][A-Za-z0-9_]*)+$")


class PlayAPKError(Exception):
    pass


def home_dir():
    return Path(os.environ.get("HOME") or "~").expanduser()


def config_path():
    if os.environ.get("PLAYAPK_CONFIG"):
        return Path(os.environ["PLAYAPK_CONFIG"]).expanduser()
    base = os.environ.get("PLAYAPK_CONFIG_DIR")
    if base:
        return Path(base).expanduser() / "config"
    return home_dir() / ".config" / "playapk" / "config"


def history_path():
    if os.environ.get("PLAYAPK_HISTORY"):
        return Path(os.environ["PLAYAPK_HISTORY"]).expanduser()
    base = os.environ.get("PLAYAPK_DATA_DIR")
    if base:
        return Path(base).expanduser() / "history.tsv"
    return home_dir() / ".local" / "share" / "playapk" / "history.tsv"


def detect_arch():
    machine = os.uname().machine.lower() if hasattr(os, "uname") else ""
    if machine in ("aarch64", "arm64"):
        return "arm64"
    if machine.startswith("armv7") or machine.startswith("armv8l"):
        return "armv7"
    if machine in ("x86_64", "amd64"):
        return "x86_64"
    if machine in ("i386", "i686", "x86"):
        return "x86"
    return "arm64"


def default_config():
    return {
        "DOWNLOAD_DIR": str(home_dir() / "storage" / "downloads" / "PlayAPK"),
        "ARCH": detect_arch(),
        "COUNTRY": "VN",
        "LOCALE": "vi",
        "SPLITS": "1",
        "EXTRAS": "1",
        "CONCURRENT": "2",
    }


def load_config(path=None):
    cfg = default_config()
    p = Path(path).expanduser() if path else config_path()
    try:
        text = p.read_text(encoding="utf-8")
    except OSError:
        text = ""
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip().upper()
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        if key in cfg:
            cfg[key] = value
    # Bien moi truong ghi de (dung cho test va nguoi dung nang cao).
    if os.environ.get("PLAYAPK_DOWNLOAD_DIR"):
        cfg["DOWNLOAD_DIR"] = os.environ["PLAYAPK_DOWNLOAD_DIR"]
    cfg["DOWNLOAD_DIR"] = os.path.expandvars(os.path.expanduser(cfg["DOWNLOAD_DIR"]))
    cfg["COUNTRY"] = (cfg["COUNTRY"] or "VN").upper()
    cfg["LOCALE"] = cfg["LOCALE"] or "vi"
    if cfg["ARCH"] not in ("arm64", "armv7", "x86_64", "x86"):
        cfg["ARCH"] = detect_arch()
    try:
        cfg["CONCURRENT"] = str(max(1, min(3, int(cfg["CONCURRENT"]))))
    except ValueError:
        cfg["CONCURRENT"] = "2"
    for key in ("SPLITS", "EXTRAS"):
        cfg[key] = "1" if str(cfg[key]).lower() in ("1", "true", "yes", "on") else "0"
    return cfg


def parse_package(text):
    """Nhan package name hoac link Google Play, tra ve package name."""
    if text is None:
        raise ValueError("Chưa nhập package name hoặc link Google Play.")
    value = str(text).strip().strip('"').strip("'")
    if not value:
        raise ValueError("Chưa nhập package name hoặc link Google Play.")
    if "://" in value or value.startswith("play.google.com") or "details?" in value:
        url = value if "://" in value else "https://" + value
        parsed = urllib.parse.urlparse(url)
        params = urllib.parse.parse_qs(parsed.query)
        ids = params.get("id") or []
        if not ids:
            raise ValueError("Link Google Play không có tham số id=<package>.")
        value = ids[0].strip()
    if not PACKAGE_RE.match(value):
        raise ValueError(
            "Package name không hợp lệ: %r (ví dụ đúng: com.zing.zalo)" % value
        )
    return value


def sanitize_filename(name):
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(name)).strip("._")
    return cleaned or "app"


def format_size(num):
    try:
        size = float(num)
    except (TypeError, ValueError):
        return "?"
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024 or unit == "GB":
            if unit == "B":
                return "%d B" % int(size)
            return "%.1f %s" % (size, unit)
        size /= 1024.0
    return "%.1f GB" % size


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def map_error(exc):
    msg = str(exc)
    low = msg.lower()
    if any(k in low for k in ("not purchased", "purchase", "paid app", "payment", "buy this")):
        return ("App này là app trả phí hoặc tài khoản ẩn danh chưa mua app, "
                "PlayAPK chỉ tải app miễn phí nên không tải được.")
    if "429" in low or "rate limit" in low or "too many requests" in low:
        return ("Máy chủ cấp token ẩn danh (Aurora dispenser) đang giới hạn tần suất (429). "
                "Hãy đợi vài phút rồi thử lại, đừng bấm tải liên tục.")
    if any(k in low for k in ("not available in your country", "not available in your region",
                              "country", "region", "incompatible", "not compatible",
                              "device is not", "no version")):
        return ("App không khả dụng cho quốc gia/thiết bị hiện tại (khóa vùng hoặc "
                "không tương thích kiến trúc/Android). Hãy kiểm tra lại COUNTRY/ARCH trong Cài đặt.")
    if "404" in low or "not found" in low or "no app" in low:
        return "Không tìm thấy app với package này trên Google Play (kiểm tra lại package name)."
    if "401" in low or "403" in low or "unauthorized" in low or "forbidden" in low:
        return ("Google Play từ chối yêu cầu (401/403), có thể token ẩn danh đã hết hạn "
                "hoặc mạng đang chặn. Hãy thử lại sau ít phút hoặc đổi mạng.")
    if any(k in low for k in ("token", "auth", "dispenser", "anonymous")):
        return ("Không lấy được token ẩn danh từ Aurora dispenser. Hãy kiểm tra mạng, "
                "đợi vài phút rồi thử lại.")
    if any(k in low for k in ("timeout", "timed out", "connection", "network",
                              "dns", "name resolution", "unreachable", "ssl", "eof")):
        return "Lỗi mạng khi kết nối Google Play. Hãy kiểm tra Wi-Fi/4G rồi thử lại."
    short = re.sub(r"\s+", " ", msg).strip()[:220]
    return "Không tải được app (%s: %s)" % (type(exc).__name__, short or "lỗi không rõ")


def make_client(cfg):
    try:
        import goopdl  # lazy: chi import khi that su can mang
    except ImportError as exc:
        raise PlayAPKError(
            "Chưa cài thư viện goopdl==%s. Hãy cài lại PlayAPK bằng lệnh cài một dòng "
            "để tạo venv và cài dependency." % GOOPDL_VERSION
        ) from exc
    config_cls = getattr(goopdl, "Config", None)
    client_cls = getattr(goopdl, "Client", None)
    if config_cls is None or client_cls is None:
        raise PlayAPKError("Phiên bản goopdl không đúng (thiếu Config/Client), hãy cài lại PlayAPK.")
    try:
        gcfg = config_cls(arch=cfg["ARCH"], country=cfg["COUNTRY"], locale=cfg["LOCALE"])
    except TypeError:
        gcfg = config_cls(arch=cfg["ARCH"], country=cfg["COUNTRY"])
    return client_cls(gcfg)


def field(obj, *names, default=""):
    for name in names:
        if isinstance(obj, dict) and obj.get(name) not in (None, ""):
            return obj[name]
        value = getattr(obj, name, None)
        if value not in (None, ""):
            return value
    return default


def clean_cell(value):
    return re.sub(r"[\t\r\n]+", " ", str(value)).strip()


def append_history(entry, path=None):
    p = Path(path).expanduser() if path else history_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    row = "\t".join(clean_cell(entry.get(k, "")) for k in
                    ("time", "package", "title", "version", "size", "path"))
    with open(p, "a", encoding="utf-8") as fh:
        fh.write(row + "\n")
    return p


def read_history(path=None):
    p = Path(path).expanduser() if path else history_path()
    rows = []
    try:
        lines = p.read_text(encoding="utf-8").splitlines()
    except OSError:
        return rows
    for line in lines:
        if not line.strip():
            continue
        parts = line.split("\t")
        while len(parts) < 6:
            parts.append("")
        rows.append({
            "time": parts[0], "package": parts[1], "title": parts[2],
            "version": parts[3], "size": parts[4], "path": parts[5],
        })
    return rows


def write_history(rows, path=None):
    p = Path(path).expanduser() if path else history_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        for entry in rows:
            fh.write("\t".join(clean_cell(entry.get(k, "")) for k in
                                ("time", "package", "title", "version", "size", "path")) + "\n")
    os.replace(tmp, p)


def print_history(rows):
    if not rows:
        print("Chưa có lịch sử tải nào.")
        return
    for i, row in enumerate(rows, 1):
        try:
            size = format_size(int(row["size"]))
        except (TypeError, ValueError):
            size = row["size"] or "?"
        print("%d. %s (%s) - bản %s - %s - %s" % (
            i, row["title"] or row["package"], row["package"],
            row["version"] or "?", size, row["time"]))
        print("   %s" % row["path"])


class Progress:
    def __init__(self):
        self.starts = {}

    def __call__(self, label, done, total):
        now = time.monotonic()
        start = self.starts.setdefault(label, now)
        elapsed = max(now - start, 0.001)
        speed = done / elapsed if done else 0
        if total:
            percent = min(100.0, done * 100.0 / total)
            eta = int((total - done) / speed) if speed > 0 and done < total else 0
            text = "\r%s: %.1f%% (%s / %s) - %s/s - còn ~%ds   " % (
                label, percent, format_size(done), format_size(total),
                format_size(speed), eta)
        else:
            text = "\r%s: %s - %s/s   " % (label, format_size(done), format_size(speed))
        sys.stdout.write(text)
        sys.stdout.flush()
        if total and done >= total:
            sys.stdout.write("\n")
            self.starts.pop(label, None)


def collect_files(result, folder):
    files = []
    raw = field(result, "files", default=None)
    if raw:
        for item in raw:
            p = Path(str(item))
            if not p.is_absolute():
                p = folder / p.name
            if p.is_file():
                files.append(p)
    if not files:
        files = sorted(
            p for p in folder.iterdir()
            if p.is_file() and p.suffix.lower() in (".apk", ".obb")
        )
    # Loai trung, giu thu tu.
    seen = set()
    unique = []
    for p in files:
        key = str(p)
        if key not in seen:
            seen.add(key)
            unique.append(p)
    return unique


def download_one(package, out_root, cfg, client=None):
    package = parse_package(package)
    client = client or make_client(cfg)
    out_root = Path(out_root).expanduser()
    out_root.mkdir(parents=True, exist_ok=True)

    title = package
    version = ""
    try:
        details = client.details(package)
        title = str(field(details, "title", "name", default=package))
        version = str(field(details, "version_string", "version", default=""))
    except Exception:
        # Chi tiet la phu; loi that su se lo ra o buoc download va duoc map tieng Viet.
        pass

    folder_name = sanitize_filename("%s_%s" % (package, version)) if version else sanitize_filename(package)
    folder = out_root / folder_name
    suffix = 2
    base_folder = folder
    while folder.exists() and any(folder.iterdir()):
        folder = out_root / ("%s-%d" % (base_folder.name, suffix))
        suffix += 1
    folder.mkdir(parents=True, exist_ok=True)

    print("Đang tải: %s (%s)%s" % (title, package, (" - bản " + version) if version else ""))
    try:
        result = client.download(
            package,
            str(folder),
            splits=cfg["SPLITS"] == "1",
            extras=cfg["EXTRAS"] == "1",
            on_progress=Progress(),
            max_concurrent=int(cfg["CONCURRENT"]),
        )
    except PlayAPKError:
        raise
    except Exception as exc:
        raise PlayAPKError(map_error(exc)) from exc

    version = str(field(result, "version_string", "version", default=version))
    files = collect_files(result, folder)
    files = [p for p in files if p.stat().st_size > 0]
    if not files:
        raise PlayAPKError(
            "Tải xong nhưng không thấy file APK/OBB nào trong %s, "
            "không báo thành công giả." % folder)

    file_infos = []
    total_size = 0
    for p in files:
        size = p.stat().st_size
        total_size += size
        file_infos.append({"name": p.name, "size": size, "sha256": sha256_file(p)})

    manifest = {
        "package": package,
        "title": title,
        "version": version,
        "arch": cfg["ARCH"],
        "country": cfg["COUNTRY"],
        "locale": cfg["LOCALE"],
        "downloaded_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "files": file_infos,
    }
    (folder / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    append_history({
        "time": manifest["downloaded_at"],
        "package": package,
        "title": title,
        "version": version,
        "size": str(total_size),
        "path": str(folder),
    })

    apk_files = [f for f in file_infos if f["name"].lower().endswith(".apk")]
    obb_files = [f for f in file_infos if f["name"].lower().endswith(".obb")]
    print("Tải thành công: %s (%s) bản %s" % (title, package, version or "?"))
    print("Thư mục: %s" % folder)
    for info in file_infos:
        print("- %s (%s) SHA-256: %s" % (info["name"], format_size(info["size"]), info["sha256"]))
    print("Tổng dung lượng: %s" % format_size(total_size))
    if len(apk_files) > 1:
        print("App này có %d file split APK: hãy cài bằng SAI (Split APKs Installer) "
              "chọn cả thư mục trên, hoặc dùng máy tính chạy: adb install-multiple *.apk" % len(apk_files))
    elif apk_files:
        print("Cài đặt: mở file %s trong thư mục trên bằng trình quản lý file." % apk_files[0]["name"])
    if obb_files:
        print("Có file OBB: chép file .obb vào Android/obb/%s/ trên điện thoại trước khi mở app." % package)
    return {"package": package, "title": title, "version": version,
            "folder": str(folder), "files": file_infos, "total_size": total_size}


def do_search(query, cfg, client=None, limit=20, pick=False, out_root=None):
    client = client or make_client(cfg)
    try:
        results = client.search(query, limit=max(limit, 20))
    except Exception as exc:
        raise PlayAPKError(map_error(exc)) from exc
    results = list(results or [])
    if not results:
        print("Không tìm thấy app nào cho từ khóa: %s" % query)
        return None
    page_size = 20
    page = 0
    while True:
        start = page * page_size
        chunk = results[start:start + page_size]
        print("Kết quả tìm kiếm cho: %s (trang %d)" % (query, page + 1))
        for i, item in enumerate(chunk, start + 1):
            print("%d. %s" % (i, field(item, "title", "name", default="(không tên)")))
            print("   %s - %s" % (field(item, "package", default="?"),
                                  field(item, "creator", "developer", default="")))
        if not pick:
            return results
        hint = "Nhập số để tải app đó"
        if start + page_size < len(results):
            hint += ", n = trang sau"
        if page > 0:
            hint += ", p = trang trước"
        hint += ", q = quay lại: "
        choice = input(hint).strip().lower()
        if choice in ("", "q", "0"):
            return None
        if choice == "n" and start + page_size < len(results):
            page += 1
            continue
        if choice == "p" and page > 0:
            page -= 1
            continue
        if choice.isdigit() and 1 <= int(choice) <= len(results):
            chosen = results[int(choice) - 1]
            package = str(field(chosen, "package", default=""))
            return download_one(package, out_root or cfg["DOWNLOAD_DIR"], cfg, client=client)
        print("Lựa chọn không hợp lệ, hãy nhập số trong danh sách hoặc q.")


def do_info(package, cfg, client=None):
    package = parse_package(package)
    client = client or make_client(cfg)
    try:
        details = client.details(package)
    except Exception as exc:
        raise PlayAPKError(map_error(exc)) from exc
    rows = [
        ("Tên app", field(details, "title", "name")),
        ("Package", field(details, "package", default=package)),
        ("Nhà phát triển", field(details, "developer", "creator")),
        ("Phiên bản", field(details, "version_string", "version")),
        ("Version code", field(details, "version_code")),
        ("Đánh giá", field(details, "rating")),
        ("Lượt tải", field(details, "downloads")),
        ("Link Google Play", field(details, "play_url",
                                    default="https://play.google.com/store/apps/details?id=" + package)),
    ]
    for label, value in rows:
        if value not in ("", None):
            print("%s: %s" % (label, value))
    print("Lưu ý: PlayAPK chỉ tải app miễn phí; app trả phí sẽ báo lỗi khi tải.")
    return details


def do_check(cfg, network=True):
    print("PlayAPK %s - backend goopdl %s" % (APP_VERSION, GOOPDL_VERSION))
    print("Python: %s" % sys.version.split()[0])
    try:
        import goopdl  # noqa: F401
        try:
            from importlib import metadata
            version = metadata.version("goopdl")
        except Exception:
            version = "đã cài (không đọc được version)"
        print("goopdl: %s" % version)
    except ImportError:
        print("goopdl: CHƯA CÀI - hãy cài lại PlayAPK bằng lệnh cài một dòng.")
    print("Kiến trúc: %s - Quốc gia: %s - Ngôn ngữ: %s - Luồng tải: %s" % (
        cfg["ARCH"], cfg["COUNTRY"], cfg["LOCALE"], cfg["CONCURRENT"]))
    print("Tải split APK: %s - Tải OBB/extra: %s" % (
        "bật" if cfg["SPLITS"] == "1" else "tắt",
        "bật" if cfg["EXTRAS"] == "1" else "tắt"))
    folder = Path(cfg["DOWNLOAD_DIR"])
    try:
        folder.mkdir(parents=True, exist_ok=True)
        probe = folder / ".playapk-write-test"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        print("Thư mục tải: %s (ghi được)" % folder)
    except OSError as exc:
        print("Thư mục tải: %s (KHÔNG ghi được: %s)" % (folder, exc))
        print("Gợi ý: chạy termux-setup-storage rồi thử lại.")
    token_dir = home_dir() / ".config" / "goopdl"
    print("Token ẩn danh đã lưu trên máy: %s (không hiển thị giá trị)" %
          ("có" if token_dir.exists() else "chưa có, sẽ lấy khi tải lần đầu"))
    if network:
        url = os.environ.get(
            "PLAYAPK_CHECK_URL",
            "https://raw.githubusercontent.com/khahdihdz/playapk/main/VERSION")
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "PlayAPK/" + APP_VERSION})
            with urllib.request.urlopen(req, timeout=8) as resp:
                print("Kết nối mạng: thông (HTTP %s)" % resp.status)
        except Exception as exc:
            print("Kết nối mạng: chưa thông (%s)" % map_error(exc))
    return 0


# ---------------------------------------------------------------------------
# Cai dat XAPK / APKS / APK tu file (menu 10)
# Termux khong tu cai split APK duoc neu khong co Shizuku (rish)/adb/root;
# khong co cac thu do thi chuyen file cho SAI/trinh cai XAPK qua termux-open.
# ---------------------------------------------------------------------------

MAX_INSTALL_ENTRIES = 200
MAX_INSTALL_TOTAL_BYTES = 8 * 1024 * 1024 * 1024
INSTALL_METHODS = ("auto", "rish", "adb", "root", "open")
METHOD_LABELS = {
    "rish": "rish/Shizuku (pm install-multiple)",
    "adb": "adb (adb install-multiple)",
    "root": "root (su -c pm install-multiple)",
    "open": "mở file bằng trình cài đặt khác (SAI/trình cài XAPK qua termux-open)",
}
METHOD_LIMITS = {
    "rish": "Cần Shizuku đang chạy và Termux đã được cấp quyền trong Shizuku.",
    "adb": "Cần adb kết nối được tới thiết bị (adb get-state = device), ví dụ gỡ lỗi không dây.",
    "root": "Cần máy đã root và cấp quyền root cho Termux khi được hỏi.",
    "open": "PlayAPK chỉ chuyển file cho app khác (SAI/trình cài XAPK) xử lý, "
            "không kiểm chứng được kết quả cài đặt và không chép OBB.",
}


def cache_dir():
    base = os.environ.get("PLAYAPK_CACHE_DIR")
    if base:
        return Path(base).expanduser()
    return home_dir() / ".cache" / "playapk"


def obb_root():
    override = os.environ.get("PLAYAPK_OBB_DIR")
    if override:
        return Path(override).expanduser()
    shared = home_dir() / "storage" / "shared"
    if shared.exists():
        return shared / "Android" / "obb"
    emulated = Path("/storage/emulated/0")
    if emulated.exists():
        return emulated / "Android" / "obb"
    return shared / "Android" / "obb"


def _is_split_name(name):
    low = Path(str(name)).name.lower()
    if low in ("base.apk", "base-master.apk"):
        return False
    return any(k in low for k in ("config.", "split", "language", "density",
                                  "arm64", "armeabi", "x86", "dpi", "ldpi",
                                  "mdpi", "hdpi", "xhdpi", "xxhdpi", "xxxhdpi"))


def sort_apk_entries(entries):
    """Base APK truoc, split APK sau (theo ten). entries: list dict co 'name'."""
    return sorted(entries, key=lambda e: (_is_split_name(e["name"]),
                                          Path(e["name"]).name.lower()))


def _manifest_info(data):
    info = {"package": "", "version_name": "", "version_code": ""}
    if not isinstance(data, dict):
        return info
    for key in ("package_name", "package", "packageName", "pkg"):
        if data.get(key):
            info["package"] = str(data[key])
            break
    for key in ("version_name", "versionName", "version"):
        if data.get(key) not in (None, ""):
            info["version_name"] = str(data[key])
            break
    for key in ("version_code", "versionCode", "versioncode"):
        if data.get(key) not in (None, ""):
            info["version_code"] = str(data[key])
            break
    # XAPK expansions: install_path dang Android/obb/<package>/<file>.obb
    if not info["package"]:
        for exp in data.get("expansions") or []:
            if isinstance(exp, dict):
                m = re.search(r"Android/obb/([A-Za-z][\w.]+)/",
                              str(exp.get("install_path") or ""))
                if m:
                    info["package"] = m.group(1)
                    break
    return info


def _package_from_obb(name):
    m = re.match(r"^(?:main|patch)\.(\d+)\.([A-Za-z][A-Za-z0-9_]*(?:\.[A-Za-z][A-Za-z0-9_]*)+)\.obb$",
                 Path(str(name)).name)
    if m:
        return m.group(2), m.group(1)
    return "", ""


def inspect_install_source(source):
    """Phan tich file .xapk/.apks/.apk hoac thu muc chua split APK.

    Tra dict: source, kind, package, version_name, version_code,
    apks=[{name,size,entry|path}], obbs=[...]. Khong giai nen o buoc nay.
    """
    path = Path(str(source)).expanduser()
    if not path.exists():
        raise PlayAPKError("Không tìm thấy file/thư mục: %s" % path)
    info = {"source": str(path), "kind": "", "package": "",
            "version_name": "", "version_code": "", "apks": [], "obbs": []}

    if path.is_dir():
        info["kind"] = "folder"
        for child in sorted(path.iterdir()):
            if not child.is_file():
                continue
            suffix = child.suffix.lower()
            if suffix == ".apk":
                info["apks"].append({"name": child.name,
                                     "size": child.stat().st_size,
                                     "path": str(child)})
            elif suffix == ".obb":
                info["obbs"].append({"name": child.name,
                                     "size": child.stat().st_size,
                                     "path": str(child)})
            elif child.name.lower() == "manifest.json":
                try:
                    data = json.loads(child.read_text(encoding="utf-8"))
                    info.update({k: v for k, v in _manifest_info(data).items() if v})
                except (OSError, ValueError):
                    pass
    elif path.suffix.lower() == ".apk":
        info["kind"] = "apk"
        info["apks"].append({"name": path.name, "size": path.stat().st_size,
                             "path": str(path)})
    elif path.suffix.lower() in (".xapk", ".apks", ".zip"):
        info["kind"] = path.suffix.lower().lstrip(".")
        try:
            archive = zipfile.ZipFile(str(path))
        except zipfile.BadZipFile:
            raise PlayAPKError(
                "File %s không phải gói zip XAPK/APKS hợp lệ (file hỏng hoặc "
                "không đúng định dạng)." % path.name)
        with archive:
            entries = [e for e in archive.infolist() if not e.is_dir()]
            if len(entries) > MAX_INSTALL_ENTRIES:
                raise PlayAPKError(
                    "Gói có quá nhiều file (%d > %d), dừng để an toàn."
                    % (len(entries), MAX_INSTALL_ENTRIES))
            total = 0
            for entry in entries:
                name = entry.filename.replace("\\", "/")
                parts = [p for p in name.split("/") if p not in ("", ".")]
                # Chong path traversal + duong dan tuyet doi + symlink.
                if (name.startswith("/") or ".." in parts
                        or re.match(r"^[A-Za-z]:", name)):
                    raise PlayAPKError(
                        "Gói chứa đường dẫn không an toàn (%s), đã dừng, "
                        "không giải nén gì cả." % entry.filename)
                mode = (entry.external_attr >> 16) & 0xFFFF
                if mode and stat.S_ISLNK(mode):
                    raise PlayAPKError(
                        "Gói chứa symlink (%s), đã dừng để an toàn."
                        % entry.filename)
                suffix = Path(name).suffix.lower()
                base = Path(name).name.lower()
                if suffix in (".apk", ".obb"):
                    total += entry.file_size
                    if total > MAX_INSTALL_TOTAL_BYTES:
                        raise PlayAPKError(
                            "Tổng dung lượng giải nén quá lớn (> %s), dừng để an toàn."
                            % format_size(MAX_INSTALL_TOTAL_BYTES))
                    item = {"name": Path(name).name, "size": entry.file_size,
                            "entry": entry.filename}
                    info["apks" if suffix == ".apk" else "obbs"].append(item)
                elif base in ("manifest.json", "meta.json", "info.json"):
                    if entry.file_size <= 1024 * 1024:
                        try:
                            data = json.loads(
                                archive.read(entry).decode("utf-8", "replace"))
                            for k, v in _manifest_info(data).items():
                                if v and not info[k]:
                                    info[k] = v
                        except (ValueError, RuntimeError, zipfile.BadZipFile):
                            pass
    else:
        raise PlayAPKError(
            "Định dạng không hỗ trợ: %s (chỉ nhận .xapk, .apks, .apk hoặc "
            "thư mục chứa split APK)." % path.name)

    if not info["apks"]:
        raise PlayAPKError(
            "Không thấy file APK nào trong %s, không cài được." % path)
    info["apks"] = sort_apk_entries(info["apks"])
    if not info["package"] and info["obbs"]:
        pkg, vc = _package_from_obb(info["obbs"][0]["name"])
        info["package"] = pkg
        if vc and not info["version_code"]:
            info["version_code"] = vc
    if info["package"] and not PACKAGE_RE.match(info["package"]):
        info["package"] = ""
    return info


def extract_install_bundle(info, dest=None):
    """Giai nen .apk/.obb tu goi zip vao thu muc tam; tra (apk_paths, obb_paths, tmp_dir).

    Voi file .apk don/thu muc thi dung truc tiep file goc, tmp_dir = None.
    """
    if info["kind"] not in ("xapk", "apks", "zip"):
        return ([Path(a["path"]) for a in info["apks"]],
                [Path(o["path"]) for o in info["obbs"]], None)
    base = Path(dest).expanduser() if dest else cache_dir()
    base.mkdir(parents=True, exist_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix="install-", dir=str(base)))
    used = {}

    def unique_name(name):
        clean = re.sub(r"[/\\]+", "_", Path(name).name) or "file"
        if clean not in used:
            used[clean] = 1
            return clean
        used[clean] += 1
        stem, dot, ext = clean.rpartition(".")
        return "%s-%d.%s" % (stem, used[clean], ext) if dot else "%s-%d" % (clean, used[clean])

    apk_paths, obb_paths = [], []
    try:
        with zipfile.ZipFile(info["source"]) as archive:
            for item, bucket in [(a, apk_paths) for a in info["apks"]] + \
                                [(o, obb_paths) for o in info["obbs"]]:
                target = tmp / unique_name(item["name"])
                with archive.open(item["entry"]) as src, open(target, "wb") as out:
                    shutil.copyfileobj(src, out, 1024 * 1024)
                if target.stat().st_size != item["size"]:
                    raise PlayAPKError(
                        "Giải nén %s không khớp dung lượng khai báo (%s != %s), "
                        "gói có thể đã hỏng." % (item["name"],
                                                 format_size(target.stat().st_size),
                                                 format_size(item["size"])))
                bucket.append(target)
    except BaseException:
        # Giu thu muc tam de debug khi loi; noi goi se thong bao duong dan.
        raise
    # Cho shell/root doc duoc file tam (neu SELinux cho phep).
    try:
        os.chmod(tmp, 0o755)
        for p in apk_paths + obb_paths:
            os.chmod(p, 0o644)
    except OSError:
        pass
    return apk_paths, obb_paths, tmp


def find_install_candidates(cfg, limit=20, roots=None):
    """Quet file .xapk/.apks/.apk gan nhat trong thu muc tai + Download."""
    if roots is None:
        roots = [cfg["DOWNLOAD_DIR"],
                 str(home_dir() / "storage" / "downloads"),
                 str(home_dir() / "storage" / "shared" / "Download"),
                 "/storage/emulated/0/Download"]
    found = {}
    for root in roots:
        root_path = Path(str(root)).expanduser()
        if not root_path.is_dir():
            continue
        for dirpath, dirnames, filenames in os.walk(str(root_path)):
            depth = len(Path(dirpath).relative_to(root_path).parts) \
                if Path(dirpath) != root_path else 0
            if depth >= 3:
                dirnames[:] = []
            dirnames[:] = [d for d in dirnames if not d.startswith(".")]
            for name in filenames:
                if Path(name).suffix.lower() in (".xapk", ".apks", ".apk"):
                    p = Path(dirpath) / name
                    try:
                        key = str(p.resolve())
                        mtime = p.stat().st_mtime
                        size = p.stat().st_size
                    except OSError:
                        continue
                    if key not in found:
                        found[key] = {"path": str(p), "name": name,
                                      "size": size, "mtime": mtime}
    items = sorted(found.values(), key=lambda x: x["mtime"], reverse=True)
    return items[:limit]


def map_install_error(output):
    text = str(output or "")
    code_match = re.search(r"INSTALL_FAILED_[A-Z_]+", text)
    code = code_match.group(0) if code_match else ""
    mapping = [
        ("INSTALL_FAILED_UPDATE_INCOMPATIBLE",
         "App đã cài trên máy có chữ ký khác với file này. Muốn cài bản này "
         "phải gỡ bản cũ trước (sẽ mất dữ liệu của app); PlayAPK không tự gỡ app."),
        ("INSTALL_FAILED_VERSION_DOWNGRADE",
         "File này là bản cũ hơn bản đang cài, Android không cho hạ cấp. "
         "Hãy gỡ bản hiện tại trước nếu thật sự muốn cài bản cũ."),
        ("INSTALL_FAILED_MISSING_SPLIT",
         "Thiếu file split APK cần thiết (gói chưa đủ file cho máy này)."),
        ("INSTALL_FAILED_NO_MATCHING_ABIS",
         "Gói không có thư viện cho kiến trúc CPU của máy này "
         "(ví dụ gói arm64 cài lên máy armv7)."),
        ("INSTALL_FAILED_OLDER_SDK",
         "App yêu cầu phiên bản Android mới hơn máy này."),
        ("INSTALL_FAILED_NEWER_SDK",
         "App yêu cầu phiên bản Android cũ hơn, không còn tương thích với máy này."),
        ("INSTALL_FAILED_INSUFFICIENT_STORAGE",
         "Máy không còn đủ dung lượng trống để cài app."),
        ("INSTALL_FAILED_USER_RESTRICTED",
         "Việc cài đặt bị chặn bởi cài đặt/bảo mật trên máy "
         "(kiểm tra quyền cài ứng dụng từ nguồn này, hoặc hồ sơ người dùng)."),
        ("INSTALL_FAILED_VERIFICATION_FAILURE",
         "Android không xác minh được gói cài đặt (file có thể đã hỏng)."),
        ("INSTALL_FAILED_INVALID_APK",
         "File APK không hợp lệ hoặc đã hỏng."),
        ("INSTALL_FAILED_CONFLICTING_PROVIDER",
         "App xung đột với một app khác đã cài trên máy (trùng provider)."),
        ("INSTALL_FAILED_DUPLICATE_PERMISSION",
         "App xung đột quyền với một app khác đã cài trên máy."),
        ("INSTALL_PARSE_FAILED",
         "Android không đọc được file APK (file hỏng hoặc không đúng định dạng)."),
    ]
    for key, message in mapping:
        if key in text:
            return "%s (%s)" % (message, code or key)
    low = text.lower()
    if "permission denied" in low or "cannot open" in low or "no such file" in low:
        return ("Trình cài đặt không đọc được file APK (quyền truy cập/đường dẫn). "
                "Hãy thử phương thức open để SAI xử lý, hoặc chép file vào thư mục Download rồi cài lại.")
    if "shizuku" in low or "rish" in low:
        return ("Không gọi được Shizuku qua rish. Hãy mở Shizuku, đảm bảo dịch vụ "
                "đang chạy và Termux đã được cấp quyền, rồi thử lại.")
    short = re.sub(r"\s+", " ", text).strip()[:300]
    return "Cài đặt thất bại%s" % ((": " + short) if short else ".")


def _run_capture(argv, runner=None, timeout=30):
    runner = runner or subprocess.run
    return runner(argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                  text=True, timeout=timeout)


def _method_available(method, runner=None, which=None):
    which = which or shutil.which
    if method == "rish":
        return bool(which("rish"))
    if method == "open":
        return bool(which("termux-open"))
    if method == "adb":
        if not which("adb"):
            return False
        try:
            proc = _run_capture(["adb", "get-state"], runner=runner, timeout=15)
        except (OSError, subprocess.SubprocessError):
            return False
        return (proc.stdout or "").strip() == "device"
    if method == "root":
        if not which("su"):
            return False
        try:
            proc = _run_capture(["su", "-c", "id"], runner=runner, timeout=20)
        except (OSError, subprocess.SubprocessError):
            return False
        return "uid=0" in (proc.stdout or "")
    return False


def choose_install_method(requested="auto", runner=None, which=None):
    requested = (requested or "auto").lower()
    if requested not in INSTALL_METHODS:
        raise PlayAPKError("Phương thức cài không hợp lệ: %s (chọn auto/rish/adb/root/open)."
                           % requested)
    if requested != "auto":
        if not _method_available(requested, runner=runner, which=which):
            raise PlayAPKError(
                "Phương thức %s chưa dùng được trên máy này. %s"
                % (METHOD_LABELS[requested], METHOD_LIMITS[requested]))
        return requested
    for method in ("rish", "adb", "root", "open"):
        if _method_available(method, runner=runner, which=which):
            return method
    raise PlayAPKError(
        "Không tìm thấy cách cài nào: máy chưa có rish/Shizuku, adb, root "
        "hay termux-open. Hãy cài SAI (Split APKs Installer) rồi mở file "
        "XAPK/APKS bằng trình quản lý file.")


def build_install_command(method, apk_paths, source):
    """Tra argv lenh cai. pm/adb dung install-multiple -r (khong -d ha cap)."""
    paths = [str(p) for p in apk_paths]
    if method == "adb":
        return ["adb", "install-multiple", "-r"] + paths
    if method in ("rish", "root"):
        inner = "pm install-multiple -r " + " ".join(shlex.quote(p) for p in paths)
        return ["rish", "-c", inner] if method == "rish" else ["su", "-c", inner]
    if method == "open":
        target = str(source)
        if Path(target).is_dir() and paths:
            target = paths[0]
        return ["termux-open", target]
    raise PlayAPKError("Phương thức cài không hợp lệ: %s" % method)


def _is_shared_path(path):
    text = str(path)
    return (text.startswith("/storage/")
            or "/storage/downloads/" in text
            or "/storage/shared/" in text)


def stage_apks_for_pm(apk_paths, cfg):
    """pm (shell/root) thuong khong doc duoc thu muc rieng cua Termux.

    Neu APK nam ngoai bo nho dung chung, chep sang thu muc tam trong
    thu muc tai (Download/PlayAPK) de pm doc duoc. Tra (paths, staged_dir).
    """
    if all(_is_shared_path(p) for p in apk_paths):
        return list(apk_paths), None
    staging_root = Path(cfg["DOWNLOAD_DIR"]).expanduser()
    try:
        staging_root.mkdir(parents=True, exist_ok=True)
        staged = Path(tempfile.mkdtemp(prefix=".playapk-install-",
                                        dir=str(staging_root)))
        paths = []
        for p in apk_paths:
            target = staged / Path(p).name
            if target.exists():
                target = staged / ("%s-%d%s" % (target.stem, len(paths), target.suffix))
            shutil.copyfile(str(p), str(target))
            paths.append(target)
        try:
            os.chmod(staged, 0o755)
            for p in paths:
                os.chmod(p, 0o644)
        except OSError:
            pass
        return paths, staged
    except OSError:
        return list(apk_paths), None


def copy_obb_files(obb_paths, package):
    """Chep OBB vao Android/obb/<package>/; tra (ok, dest_dir, error_text)."""
    dest_dir = obb_root() / package
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        for obb in obb_paths:
            shutil.copyfile(str(obb), str(dest_dir / Path(obb).name))
        return True, dest_dir, ""
    except OSError as exc:
        return False, dest_dir, str(exc)


def do_install(source, cfg, method="auto", yes=False, runner=None, which=None,
               input_fn=input):
    info = inspect_install_source(source)
    chosen = choose_install_method(method, runner=runner, which=which)

    print("=== Cài đặt từ file ===")
    print("File: %s" % info["source"])
    print("Loại gói: %s" % info["kind"].upper())
    print("Package: %s" % (info["package"] or "(không đọc được từ gói)"))
    version_text = info["version_name"]
    if info["version_code"]:
        version_text = ("%s (%s)" % (version_text, info["version_code"])).strip()
    print("Phiên bản: %s" % (version_text or "(không đọc được từ gói)"))
    print("File APK sẽ cài (%d):" % len(info["apks"]))
    for item in info["apks"]:
        print("- %s (%s)%s" % (item["name"], format_size(item["size"]),
                               " [base]" if not _is_split_name(item["name"]) else " [split]"))
    if info["obbs"]:
        print("File OBB (%d):" % len(info["obbs"]))
        for item in info["obbs"]:
            print("- %s (%s)" % (item["name"], format_size(item["size"])))
    print("Phương thức cài: %s" % METHOD_LABELS[chosen])
    print("Giới hạn: %s" % METHOD_LIMITS[chosen])
    print("Lưu ý: nếu app đã cài trên máy có chữ ký khác, Android sẽ từ chối "
          "cài đè; muốn cài bản này phải gỡ bản cũ trước (mất dữ liệu). "
          "PlayAPK không tự gỡ app.")
    if not yes:
        answer = input_fn("Cài đặt ngay? (y/N): ").strip().lower()
        if answer not in ("y", "yes"):
            print("Đã hủy cài đặt.")
            return {"method": chosen, "success": False, "cancelled": True,
                    "package": info["package"]}

    apk_paths, obb_paths, tmp_dir = extract_install_bundle(info)
    staged_dir = None
    keep_tmp = False
    try:
        if chosen == "open":
            argv = build_install_command(chosen, apk_paths, info["source"])
            proc = _run_capture(argv, runner=runner, timeout=60)
            output = (proc.stdout or "").strip()
            if proc.returncode != 0:
                raise PlayAPKError(
                    "Không mở được file bằng termux-open%s. Hãy cài SAI "
                    "(Split APKs Installer) rồi mở file %s bằng trình quản lý file."
                    % ((": " + output[:200]) if output else "", info["source"]))
            print("Đã chuyển file cho trình cài đặt khác xử lý (SAI/trình cài XAPK).")
            print("PlayAPK không kiểm chứng được kết quả cài đặt theo cách này; "
                  "hãy hoàn tất các bước trong app cài đặt vừa mở.")
            if info["obbs"]:
                print("Có file OBB: SAI thường tự chép OBB; nếu app báo thiếu "
                      "dữ liệu, hãy chép .obb vào Android/obb/%s/ thủ công."
                      % (info["package"] or "<package>"))
            return {"method": chosen, "success": False, "transferred": True,
                    "package": info["package"]}

        install_paths, staged_dir = stage_apks_for_pm(apk_paths, cfg)
        argv = build_install_command(chosen, install_paths, info["source"])
        print("Đang cài bằng %s..." % METHOD_LABELS[chosen])
        try:
            proc = _run_capture(argv, runner=runner, timeout=1800)
        except (OSError, subprocess.SubprocessError) as exc:
            raise PlayAPKError(map_install_error(str(exc)))
        output = (proc.stdout or "").strip()
        if output:
            print(output)
        if proc.returncode != 0 or "Success" not in output:
            raise PlayAPKError(map_install_error(output))
        print("Cài thành công%s." % ((": " + info["package"]) if info["package"] else ""))

        if obb_paths:
            if info["package"]:
                ok, dest_dir, error = copy_obb_files(obb_paths, info["package"])
                if ok:
                    print("Đã chép %d file OBB vào: %s" % (len(obb_paths), dest_dir))
                else:
                    keep_tmp = True
                    print("Cài APK xong nhưng KHÔNG chép được OBB (%s)." % error)
                    print("Hãy chép tay các file .obb vào: %s" % dest_dir)
                    for obb in obb_paths:
                        print("- %s" % obb)
                    if tmp_dir is not None:
                        print("File OBB đã giải nén được giữ tại: %s" % tmp_dir)
            else:
                keep_tmp = True
                print("Có file OBB nhưng không đọc được package từ gói nên chưa "
                      "chép; hãy chép .obb vào Android/obb/<package>/ thủ công.")
        return {"method": chosen, "success": True, "transferred": False,
                "package": info["package"]}
    except BaseException:
        keep_tmp = True
        if tmp_dir is not None and Path(tmp_dir).exists():
            print("Giữ lại thư mục tạm để kiểm tra lỗi: %s" % tmp_dir)
        raise
    finally:
        if staged_dir is not None:
            shutil.rmtree(str(staged_dir), ignore_errors=True)
        if tmp_dir is not None and not keep_tmp:
            shutil.rmtree(str(tmp_dir), ignore_errors=True)


def do_install_pick(cfg, method="auto", yes=False, runner=None, which=None,
                    input_fn=input):
    candidates = find_install_candidates(cfg)
    print("=== Cài đặt XAPK / APKS / APK từ file ===")
    if candidates:
        print("File gần nhất trong thư mục tải và Download:")
        for i, item in enumerate(candidates, 1):
            when = datetime.fromtimestamp(item["mtime"]).strftime("%d/%m/%Y %H:%M")
            print("%d. %s (%s - %s)" % (i, item["name"],
                                        format_size(item["size"]), when))
            print("   %s" % item["path"])
        prompt = "Nhập số để cài, hoặc dán đường dẫn file/thư mục (Enter/q để quay lại): "
    else:
        print("Chưa thấy file .xapk/.apks/.apk nào trong thư mục tải (%s) "
              "và thư mục Download." % cfg["DOWNLOAD_DIR"])
        prompt = "Dán đường dẫn file/thư mục cần cài (Enter/q để quay lại): "
    choice = input_fn(prompt).strip()
    if choice in ("", "q", "0"):
        return None
    if choice.isdigit() and candidates and 1 <= int(choice) <= len(candidates):
        source = candidates[int(choice) - 1]["path"]
    else:
        source = choice.strip('"').strip("'")
    return do_install(source, cfg, method=method, yes=yes, runner=runner,
                      which=which, input_fn=input_fn)


def build_parser():
    parser = argparse.ArgumentParser(
        prog="playapk",
        description="PlayAPK Termux - tìm và tải APK miễn phí từ Google Play.")
    parser.add_argument("--version", action="store_true", help="Hiện phiên bản")
    sub = parser.add_subparsers(dest="command")

    p = sub.add_parser("search", help="Tìm app theo tên")
    p.add_argument("query", nargs="+")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--pick", action="store_true", help="Chọn số để tải luôn (dùng trong menu)")
    p.add_argument("-o", "--output", default=None)

    p = sub.add_parser("info", help="Xem thông tin app")
    p.add_argument("package")

    p = sub.add_parser("download", help="Tải app bằng package hoặc link Play")
    p.add_argument("packages", nargs="+")
    p.add_argument("-o", "--output", default=None)

    p = sub.add_parser("history", help="Lịch sử đã tải")
    p.add_argument("--delete", type=int, default=None)
    p.add_argument("--clear", action="store_true")
    p.add_argument("--yes", action="store_true")

    p = sub.add_parser("check", help="Kiểm tra cấu hình/kết nối")
    p.add_argument("--no-network", action="store_true")

    p = sub.add_parser("install", help="Cài đặt XAPK/APKS/APK từ file")
    p.add_argument("path", nargs="?", default=None,
                   help="File .xapk/.apks/.apk hoặc thư mục chứa split APK")
    p.add_argument("--method", choices=list(INSTALL_METHODS), default="auto",
                   help="Phương thức cài: auto/rish/adb/root/open")
    p.add_argument("--yes", action="store_true", help="Không hỏi xác nhận")
    p.add_argument("--pick", action="store_true",
                   help="Liệt kê file gần nhất để chọn số (dùng trong menu)")
    return parser


def main(argv=None):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print("PlayAPK %s (goopdl %s)" % (APP_VERSION, GOOPDL_VERSION))
        return 0
    cfg = load_config()
    try:
        if args.command == "search":
            do_search(" ".join(args.query), cfg, limit=args.limit,
                      pick=args.pick, out_root=args.output)
            return 0
        if args.command == "info":
            do_info(args.package, cfg)
            return 0
        if args.command == "download":
            out_root = args.output or cfg["DOWNLOAD_DIR"]
            ok = 0
            failed = []
            for item in args.packages:
                try:
                    download_one(item, out_root, cfg)
                    ok += 1
                except (PlayAPKError, ValueError) as exc:
                    print("Lỗi với %s: %s" % (item, exc), file=sys.stderr)
                    failed.append(item)
            if len(args.packages) > 1:
                print("Tổng kết: tải thành công %d/%d app." % (ok, len(args.packages)))
                if failed:
                    print("App lỗi: %s" % ", ".join(failed))
            return 0 if ok == len(args.packages) else 1
        if args.command == "history":
            rows = read_history()
            if args.delete is not None:
                if not 1 <= args.delete <= len(rows):
                    print("Không có mục lịch sử số %d." % args.delete, file=sys.stderr)
                    return 1
                removed = rows.pop(args.delete - 1)
                write_history(rows)
                print("Đã xóa khỏi lịch sử: %s (%s). File APK vẫn còn nguyên." %
                      (removed["title"] or removed["package"], removed["package"]))
                return 0
            if args.clear:
                if not args.yes:
                    answer = input("Xóa toàn bộ lịch sử? File APK không bị xóa. (y/N): ").strip().lower()
                    if answer not in ("y", "yes"):
                        print("Đã hủy.")
                        return 0
                write_history([])
                print("Đã xóa toàn bộ lịch sử. File APK vẫn còn nguyên.")
                return 0
            print_history(rows)
            return 0
        if args.command == "install":
            if args.pick or not args.path:
                do_install_pick(cfg, method=args.method, yes=args.yes)
            else:
                do_install(args.path, cfg, method=args.method, yes=args.yes)
            return 0
        if args.command == "check":
            return do_check(cfg, network=not args.no_network)
        parser.print_help()
        return 0
    except KeyboardInterrupt:
        print("\nĐã dừng theo yêu cầu (Ctrl+C). File tải dở có thể còn trong thư mục tải.",
              file=sys.stderr)
        return 130
    except (PlayAPKError, ValueError) as exc:
        print("Lỗi: %s" % exc, file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
