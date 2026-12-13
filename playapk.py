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
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

APP_VERSION = "1.0.0"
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
