#!/usr/bin/env python3
# Workflow specified by the user.
# Implementation generated with AI assistance from Codex (GPT-6.1).
# SPDX-License-Identifier: MIT
"""Back up, apply and reload a PIME Bopomofo table using Python and Win32."""

import argparse
from codecs import BOM_UTF8
import ctypes
from ctypes import wintypes
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid


ROOT = Path(__file__).resolve().parent

sys.path.insert(0, str(ROOT / "scripts"))
from restart_pime import restart_and_verify, running_installation

TABLE_RELATIVE = Path("python/cinbase/json/bpmf.json")
# PIME's traditional table layout is independent of the file being repaired.
BPMF_KEYS = dict(zip("1qaz2wsxedcrfv5tgbyhnujm8ik,9ol.0p;/-6347",
                     "ㄅㄆㄇㄈㄉㄊㄋㄌㄍㄎㄏㄐㄑㄒㄓㄔㄕㄖㄗㄘㄙㄧㄨㄩㄚㄛㄜㄝㄞㄟㄠㄡㄢㄣㄤㄥㄦˊˇˋ˙"))
CONFIG_RELATIVE = Path("PIME/chephonetic/config.json")
CONFIG_DEFAULT = Path("python/input_methods/chephonetic/config/config.json")
PHONETIC_SETTINGS = {"selCinType": 2, "sortByPhrase": False, "showPhrase": False}
_NO_SNAPSHOT = object()
REQUIRED_FIELDS = {
    "ename", "cname", "selkey", "keynames", "cincount", "chardefs",
    "privateuse", "dupchardefs",
}


class ApplyError(RuntimeError):
    """A validation or application error that must be shown to the user."""


def sha256_bytes(payload):
    return hashlib.sha256(payload).hexdigest()


def validate_table_bytes(payload, *, for_install=False):
    """Validate the complete runtime table before creating any backup or file."""
    try:
        table = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise ApplyError("碼表不是有效的 UTF-8 JSON：{}".format(exc)) from exc
    if not isinstance(table, dict) or REQUIRED_FIELDS.difference(table):
        raise ApplyError("碼表缺少 PIME 所需欄位。")
    if not all(isinstance(table[name], str) and table[name]
               for name in ("ename", "cname", "selkey")):
        raise ApplyError("碼表名稱或選字鍵格式不正確。")
    keynames, definitions = table["keynames"], table["chardefs"]
    if not isinstance(keynames, dict) or not keynames or not isinstance(definitions, dict) or not definitions:
        raise ApplyError("碼表鍵名或候選資料為空。")
    if not all(isinstance(key, str) and len(key) == 1 and isinstance(value, str)
               for key, value in keynames.items()):
        raise ApplyError("碼表鍵名格式不正確。")
    if for_install and (keynames != BPMF_KEYS or table["selkey"] != "123456789"):
        raise ApplyError("來源碼表的注音鍵名或選字鍵與 PIME 傳統注音不符。")
    pairs, characters = 0, set()
    for key, values in definitions.items():
        if (not isinstance(key, str) or not 1 <= len(key) <= 4
                or any(char not in keynames for char in key)):
            raise ApplyError("碼表包含不支援的注音鍵碼：{!r}".format(key))
        if not isinstance(values, list) or not values:
            raise ApplyError("候選清單格式不正確：{!r}".format(key))
        if any(not isinstance(value, str) or len(value) != 1 for value in values):
            raise ApplyError("候選必須是單一 Unicode 字元：{!r}".format(key))
        if len(values) != len(set(values)):
            raise ApplyError("同一讀音包含重複候選：{!r}".format(key))
        pairs += len(values)
        characters.update(values)
    counts = table["cincount"]
    if (not isinstance(counts, dict) or counts.get("totalchardefs") != pairs
            or any(type(value) is not int or value < 0 for value in counts.values())
            or sum(value for name, value in counts.items() if name != "totalchardefs") != pairs):
        raise ApplyError("碼表統計與實際候選數不一致，請先重新生成。")
    for field in ("privateuse", "dupchardefs"):
        if not isinstance(table[field], dict):
            raise ApplyError("碼表 {} 欄位格式不正確。".format(field))
    return {"name": table["cname"], "readings": len(definitions),
            "pairs": pairs, "unique_candidates": len(characters)}


def _read_optional(path):
    try:
        return path.read_bytes()
    except FileNotFoundError:
        return None


def _write_json(path, data, *, config_before=_NO_SNAPSHOT):
    # The backend opens config.json with the Windows default encoding.
    is_config = config_before is not _NO_SNAPSHOT
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=str(path.parent),
                                         prefix=path.stem + "-", suffix=".tmp", delete=False) as stream:
            temporary = Path(stream.name)
            json.dump(data, stream, ensure_ascii=is_config, indent=4 if is_config else 2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        if is_config and _read_optional(path) != config_before:
            raise ApplyError("ㄅ半注音設定已被其他程式修改，請關閉設定視窗後重試。")
        os.replace(str(temporary), str(path))
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _parse_config(payload):
    try:
        data = json.loads(payload.decode("utf-8-sig"))
    except (UnicodeError, ValueError) as exc:
        raise ApplyError("無法讀取 ㄅ半注音設定，請檢查 config.json。") from exc
    if not isinstance(data, dict):
        raise ApplyError("ㄅ半注音的 config.json 格式不正確。")
    return data


def _settings_match(data):
    return all(type(data.get(key)) is type(value) and data[key] == value
               for key, value in PHONETIC_SETTINGS.items())


class PhoneticSettings:
    """Plan personal settings in the invoking user's process, never in the UAC worker."""

    def __init__(self, install_dir):
        self.current = Path(os.environ["APPDATA"]) / CONFIG_RELATIVE
        self.path = self.current
        self.before = _read_optional(self.path)
        if not self.before:
            # PIME migrates the entire legacy folder on first load. Creating a
            # new APPDATA config prematurely would skip the user's dictionaries.
            legacy = Path.home() / CONFIG_RELATIVE
            previous = _read_optional(legacy)
            if previous:
                self.path, self.before = legacy, previous
        # 1.3 uses the shipped file only when there is no personal file.
        self.data = _parse_config(self.before or (install_dir / CONFIG_DEFAULT).read_bytes())
        self.changed = (not self.before or self.before.startswith(BOM_UTF8)
                        or not _settings_match(self.data))
        self.data.update(PHONETIC_SETTINGS)

    def backup(self, directory):
        info = {"path": str(self.path), "before_exists": self.before is not None,
                "requested": PHONETIC_SETTINGS, "status": "prepared"}
        if self.before is not None:
            path = directory / "config.before.json"
            info["before_sha256"] = _backup_file(path, self.before)
            info["backup"] = str(path)
        return info

    def apply(self):
        if self.changed:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            _write_json(self.path, self.data, config_before=self.before)
        if _parse_config(self.path.read_bytes()) != self.data:
            raise ApplyError("ㄅ半注音設定已變動，請關閉設定視窗後重試。")

    def verify_after_restart(self):
        data = _read_optional(self.current)
        if not data or not _settings_match(_parse_config(data)):
            raise ApplyError("未確認傳統注音與兩項聯想設定，請關閉設定視窗後重試。")


def _backup_file(path, payload):
    with path.open("xb") as stream:
        stream.write(payload)
        stream.flush()
        os.fsync(stream.fileno())
    digest = sha256_bytes(payload)
    if sha256_bytes(path.read_bytes()) != digest:
        raise ApplyError("備份核對失敗，未替換碼表：{}".format(path))
    return digest


def prepare_operation(source, target, backup_root, settings=None):
    """Preserve existing bytes even if the installed table cannot be parsed."""
    source = Path(source).resolve(strict=True)
    target = Path(target).absolute()
    payload = source.read_bytes()
    summary = validate_table_bytes(payload, for_install=True)
    before = _read_optional(target)
    operation = datetime.now().astimezone().strftime("%Y%m%d-%H%M%S-%f") + "-" + uuid.uuid4().hex[:8]
    operation_dir = Path(backup_root).resolve() / operation
    operation_dir.mkdir(parents=True, exist_ok=False)
    backup = operation_dir / "bpmf.before.json" if before is not None else None
    record = {
        "created_at": datetime.now().astimezone().isoformat(),
        "source": str(source), "target": str(target), "backup": str(backup) if backup else None,
        "source_sha256": sha256_bytes(payload),
        "target_sha256_before": _backup_file(backup, before) if backup else None,
        "summary": summary, "status": "prepared",
    }
    if settings is not None:
        record["settings"] = settings.backup(operation_dir)
    record_path = operation_dir / "apply-record.json"
    _write_json(record_path, record)
    return record_path, record


def native_replace(target, incoming, native_backup):
    """Replace one file while retaining its ACL and a same-volume original backup."""
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    replace = kernel.ReplaceFileW
    replace.argtypes = [wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.LPCWSTR,
                        wintypes.DWORD, ctypes.c_void_p, ctypes.c_void_p]
    replace.restype = wintypes.BOOL
    if not replace(str(target), str(incoming), str(native_backup), 0, None, None):
        raise ctypes.WinError(ctypes.get_last_error())


def apply_operation(record_path, expected_target, replace_callback=None):
    """Revalidate the transaction, stage locally, atomically replace, and verify."""
    record_path = Path(record_path)
    record = json.loads(record_path.read_text(encoding="utf-8-sig"))
    target = Path(expected_target)
    if Path(record["target"]) != target:
        raise ApplyError("操作紀錄的目標與 PIME 碼表位置不符。")
    payload = Path(record["source"]).read_bytes()
    if sha256_bytes(payload) != record["source_sha256"]:
        raise ApplyError("來源碼表在備份後已改變，停止套用。")
    validate_table_bytes(payload, for_install=True)
    # PIME reads plain UTF-8. Keep the original source and backup byte-for-byte.
    if payload.startswith(BOM_UTF8):
        payload = payload[len(BOM_UTF8):]
    installed_hash = sha256_bytes(payload)
    backup = record["backup"]
    original = Path(backup).read_bytes() if backup is not None else None
    if (sha256_bytes(original) if original is not None else None) != record["target_sha256_before"]:
        raise ApplyError("原碼表備份核對失敗，停止套用。")
    if _read_optional(target) != original:
        raise ApplyError("安裝目錄的碼表在備份後已改變，停止覆寫。")
    incoming = target.with_name(target.name + ".apply-" + record_path.parent.name + ".tmp")
    native_backup = target.with_name(target.name + ".before-" + record_path.parent.name + ".bak")
    if incoming.exists() or native_backup.exists():
        raise ApplyError("本次操作的暫存檔或目錄內備份已存在，停止覆寫。")
    created = False
    replace_callback = replace_callback or native_replace
    try:
        with incoming.open("xb") as stream:
            created = True
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        if sha256_bytes(incoming.read_bytes()) != installed_hash:
            raise ApplyError("待替換檔核對失敗。")
        if _read_optional(target) != original:
            raise ApplyError("替換前偵測到其他程式改動原碼表，已停止。")
        try:
            if original is None:
                # On Windows rename fails if a file appeared after the last check.
                os.rename(incoming, target)
            else:
                replace_callback(target, incoming, native_backup)
        except OSError as exc:
            if original is None:
                raise
            current = sha256_bytes(target.read_bytes()) if target.exists() else None
            if current == installed_hash:
                record["native_replace_note"] = str(exc)
            elif current == record["target_sha256_before"]:
                raise
            elif current is None:
                # Recover the known original if the API moved its directory entry.
                record["status"] = "restore_required"
                recovery = target.with_name(target.name + ".recover-" + record_path.parent.name + ".tmp")
                with recovery.open("xb") as stream:
                    stream.write(original)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(str(recovery), str(target))
                if sha256_bytes(target.read_bytes()) != record["target_sha256_before"]:
                    raise ApplyError("原碼表復原核對失敗，請使用備份手動復原：{}".format(backup))
                record["recovered_original"] = True
                record["status"] = "apply_failed"
                raise
            else:
                record["status"] = "restore_required"
                raise ApplyError("替換失敗且目標內容不明，已保留所有備份：{}".format(backup)) from exc
        if sha256_bytes(target.read_bytes()) != installed_hash:
            raise ApplyError("替換後碼表核對失敗。")
        record.update(status="applied", applied_at=datetime.now().astimezone().isoformat(),
                      installed_sha256=installed_hash)
        if native_backup.exists():
            if sha256_bytes(native_backup.read_bytes()) != record["target_sha256_before"]:
                raise ApplyError("碼表已套用，但安裝目錄內的額外備份核對失敗。")
            record["in_place_backup"] = str(native_backup)
        record.pop("error", None)
        _write_json(record_path, record)
        return record
    except Exception as exc:
        if record.get("status") not in ("restore_required", "applied"):
            record["status"] = "apply_failed"
        record["error"] = str(exc)
        _write_json(record_path, record)
        raise
    finally:
        if created and incoming.exists() and record.get("status") != "restore_required":
            incoming.unlink()


def detect_install(explicit=None):
    """Prefer the running PIME, then its registry entries, then standard folders."""
    if explicit:
        candidates = [Path(explicit)]
    else:
        import winreg
        candidates = []
        try:
            running = running_installation()
        except RuntimeError as exc:
            raise ApplyError(str(exc)) from exc
        if running is not None:
            candidates.append(running)
        for view in (winreg.KEY_WOW64_32KEY, winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\PIME", 0,
                                    winreg.KEY_READ | view) as key:
                    candidates.append(Path(winreg.QueryValueEx(key, "")[0]))
            except OSError:
                pass
        for variable in ("ProgramFiles(x86)", "ProgramFiles"):
            if os.environ.get(variable):
                candidates.append(Path(os.environ[variable]) / "PIME")
    for candidate in candidates:
        if ((candidate / "PIMELauncher.exe").is_file() and (candidate / CONFIG_DEFAULT).is_file()
                and (candidate / TABLE_RELATIVE.parent).is_dir()):
            return candidate.resolve()
    raise ApplyError("找不到含注音組件的 PIME。請確認安裝位置或使用 --install-dir 指定。")


def elevate_worker(record_path, install_dir):
    """Elevate only the file replacement; the caller retains its normal user token."""
    class ShellExecuteInfo(ctypes.Structure):
        _fields_ = [("cbSize", wintypes.DWORD), ("fMask", wintypes.ULONG),
                    ("hwnd", wintypes.HWND), ("lpVerb", wintypes.LPCWSTR),
                    ("lpFile", wintypes.LPCWSTR), ("lpParameters", wintypes.LPCWSTR),
                    ("lpDirectory", wintypes.LPCWSTR), ("nShow", ctypes.c_int),
                    ("hInstApp", wintypes.HANDLE), ("lpIDList", ctypes.c_void_p),
                    ("lpClass", wintypes.LPCWSTR), ("hkeyClass", wintypes.HKEY),
                    ("dwHotKey", wintypes.DWORD), ("hIcon", wintypes.HANDLE),
                    ("hProcess", wintypes.HANDLE)]
    shell = ctypes.WinDLL("shell32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    shell.ShellExecuteExW.argtypes = [ctypes.POINTER(ShellExecuteInfo)]
    shell.ShellExecuteExW.restype = wintypes.BOOL
    kernel.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
    kernel.WaitForSingleObject.restype = wintypes.DWORD
    kernel.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
    kernel.CloseHandle.argtypes = [wintypes.HANDLE]
    parameters = subprocess.list2cmdline(["-B", "-X", "utf8", str(Path(__file__).resolve()),
                                        "--worker", str(record_path), "--install-dir", str(install_dir)])
    info = ShellExecuteInfo()
    info.cbSize, info.fMask = ctypes.sizeof(info), 0x40
    info.lpVerb, info.lpFile, info.lpParameters = "runas", sys.executable, parameters
    info.lpDirectory, info.nShow = str(ROOT), 0
    if not shell.ShellExecuteExW(ctypes.byref(info)):
        code = ctypes.get_last_error()
        if code == 1223:
            raise ApplyError("已取消 Windows 管理員授權；原碼表尚未替換，備份已保留。")
        raise ctypes.WinError(code)
    try:
        if kernel.WaitForSingleObject(info.hProcess, 300000) != 0:
            raise ApplyError("等待管理員替換逾時，請查看本次備份目錄的操作紀錄。")
        code = wintypes.DWORD()
        if not kernel.GetExitCodeProcess(info.hProcess, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        record = json.loads(Path(record_path).read_text(encoding="utf-8-sig"))
        if code.value != 0 or record.get("status") != "applied":
            raise ApplyError("管理員替換未成功：{}".format(record.get("error", "未知錯誤")))
        return record
    finally:
        kernel.CloseHandle(info.hProcess)


def choose_table(default):
    print("PIME Layered Bopomofo\n")
    print("  1. 541權重排序方案（預設，盡量保留傳統注音的選字位置）")
    print("  2. 小麥注音排序方案（依同音單字分數排序）")
    print("  0. 取消\n")
    while True:
        try:
            choice = input("請選擇碼表，按 Enter 確認 [1]：").strip()
        except (EOFError, KeyboardInterrupt):
            return None
        if choice in ("", "1"):
            return default
        if choice == "2":
            return ROOT / "bpmf-mcbopomofo.json"
        if choice == "0":
            return None
        print("請輸入 1、2 或 0。")


def main(argv=None):
    parser = argparse.ArgumentParser(description="備份並套用碼表，選用傳統注音、關閉兩項聯想功能，再重啟 PIME。")
    selection = parser.add_mutually_exclusive_group()
    selection.add_argument("--source", type=Path, default=ROOT / "bpmf-541.json",
                           help="指定碼表或備份檔，預設使用 541。")
    selection.add_argument("--menu", action="store_true", help="顯示碼表選單。")
    parser.add_argument("--install-dir", type=Path)
    parser.add_argument("--dry-run", action="store_true", help="只檢查碼表、安裝位置及個人設定，不修改檔案或重啟。")
    parser.add_argument("--worker", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if os.name != "nt":
        raise ApplyError("本工具只能在 Windows 執行。")
    if args.menu and not args.worker:
        args.source = choose_table(args.source)
        if args.source is None:
            print("已取消，未變更任何檔案。")
            return 0
    install_dir = detect_install(args.install_dir)
    target = install_dir / TABLE_RELATIVE
    if target.is_symlink() or target.parent.resolve(strict=True) != target.parent:
        raise ApplyError("PIME 碼表路徑已重新導向，停止套用。")
    if args.worker:
        apply_operation(args.worker.resolve(strict=True), expected_target=target)
        return 0
    source = args.source.resolve(strict=True)
    payload = source.read_bytes()
    summary = validate_table_bytes(payload, for_install=True)
    settings = PhoneticSettings(install_dir)
    print("PIME：{}".format(install_dir), flush=True)
    print("碼表：{}（{} 組讀音，{} 個碼字配對）".format(source, summary["readings"], summary["pairs"]), flush=True)
    if payload.startswith(BOM_UTF8):
        print("寫入 PIME 時會移除 UTF-8 BOM，來源檔保持原樣。", flush=True)
    print("ㄅ半注音{}選用傳統注音，關閉聯想排序與輸出後的聯想提示。".format(
        "將" if settings.changed else "已"), flush=True)
    if args.dry_run:
        if _read_optional(target) is None:
            print("安裝目錄缺少 bpmf.json，套用時會建立新碼表。", flush=True)
        print("檢查通過。未建立備份、未替換檔案、未重啟 PIME。", flush=True)
        return 0
    record_path, record = prepare_operation(source, target, ROOT / "backups", settings)
    if record["backup"] is None:
        print("安裝目錄缺少 bpmf.json，將直接建立新碼表。", flush=True)
    else:
        print("原碼表已備份：{}".format(record["backup"]), flush=True)
    if "backup" in record["settings"]:
        print("原設定已備份：{}".format(record["settings"]["backup"]), flush=True)
    try:
        try:
            record = apply_operation(record_path, expected_target=target)
        except OSError as exc:
            if not isinstance(exc, PermissionError) and getattr(exc, "winerror", None) != 5:
                raise
            print("替換 Program Files 需要管理員權限，請允許 Windows 的 UAC 提示。", flush=True)
            record = elevate_worker(record_path, install_dir)
        if sha256_bytes(target.read_bytes()) != record["installed_sha256"]:
            raise ApplyError("管理員操作後碼表雜湊不符。")
        settings.apply()
        record["settings"]["status"] = "changed" if settings.changed else "unchanged"
        _write_json(record_path, record)
        print("碼表與設定已套用。正在重新載入 PIME…", flush=True)
        record["restart"] = restart_and_verify(install_dir, record["summary"]["pairs"])
        if sha256_bytes(target.read_bytes()) != record["installed_sha256"]:
            raise ApplyError("重啟期間碼表已改變，請重新套用。")
        settings.verify_after_restart()
        record["settings"]["verified"] = True
        record.update(status="completed", completed_at=datetime.now().astimezone().isoformat())
        _write_json(record_path, record)
        print("完成。碼表已套用，PIME 已重啟，ㄅ半注音後台已就緒。", flush=True)
        print("備份及操作紀錄：{}".format(record_path.parent), flush=True)
        return 0
    except Exception as exc:
        current = json.loads(record_path.read_text(encoding="utf-8-sig"))
        if current.get("status") == "applied" and current["settings"]["status"] == "prepared":
            current["status"] = "applied_settings_failed"
            print("碼表已替換，但未能套用 ㄅ半注音設定。請檢查設定後重新執行。", file=sys.stderr)
        elif current.get("status") == "applied":
            current["status"] = "applied_restart_failed"
            print("碼表已套用，但未確認 PIME 重新載入及設定。備份已保留。", file=sys.stderr)
        current["error"] = str(exc)
        _write_json(record_path, current)
        print("操作紀錄：{}".format(record_path), file=sys.stderr)
        raise


if __name__ == "__main__":
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    try:
        sys.exit(main())
    except Exception as exc:
        print("失敗：{}".format(exc), file=sys.stderr, flush=True)
        sys.exit(1)
