#!/usr/bin/env python3
# Requested workflow specified by the user.
# Implementation generated with AI assistance from Codex (GPT-6.1).
# SPDX-License-Identifier: MIT
"""Restart a selected PIME instance with native Windows APIs, without a shell."""

from __future__ import annotations

import argparse
import ctypes
from ctypes import wintypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time


PHONETIC_GUID = "{ec866ad1-a8f1-4845-858f-04942ffaf6cd}"
PIPE_SUFFIX = r"\PIME\Launcher"
MAX_REPLY_SIZE = 1024 * 1024
WM_COMMAND = 0x0111
RESTART_PIME_BACKENDS = 1002


class PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [
        ("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD),
        ("th32ProcessID", wintypes.DWORD), ("th32DefaultHeapID", ctypes.c_size_t),
        ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
        ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", wintypes.LONG),
        ("dwFlags", wintypes.DWORD), ("szExeFile", wintypes.WCHAR * 260),
    ]


class WindowsAPI:
    """Use explicit, pointer-safe signatures with either x86 or x64 Python."""

    def __init__(self):
        if os.name != "nt":
            raise RuntimeError("PIME restart is supported only on Windows.")
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.user = ctypes.WinDLL("user32", use_last_error=True)
        self.advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        declarations = [
            (self.kernel, "CreateToolhelp32Snapshot", [wintypes.DWORD, wintypes.DWORD], wintypes.HANDLE),
            (self.kernel, "Process32FirstW", [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)], wintypes.BOOL),
            (self.kernel, "Process32NextW", [wintypes.HANDLE, ctypes.POINTER(PROCESSENTRY32W)], wintypes.BOOL),
            (self.kernel, "OpenProcess", [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE),
            (self.kernel, "QueryFullProcessImageNameW", [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
            (self.kernel, "CloseHandle", [wintypes.HANDLE], wintypes.BOOL),
            (self.kernel, "ProcessIdToSessionId", [wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
            (self.kernel, "CreateFileW", [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                         ctypes.c_void_p, wintypes.DWORD, wintypes.DWORD,
                                         wintypes.HANDLE], wintypes.HANDLE),
            (self.kernel, "GetNamedPipeServerProcessId",
             [wintypes.HANDLE, ctypes.POINTER(wintypes.ULONG)], wintypes.BOOL),
            (self.kernel, "SetNamedPipeHandleState", [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD), ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
            (self.user, "FindWindowW", [wintypes.LPCWSTR, wintypes.LPCWSTR], wintypes.HWND),
            (self.user, "GetWindowThreadProcessId", [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD),
            (self.user, "PostMessageW", [wintypes.HWND, wintypes.UINT, ctypes.c_size_t, ctypes.c_ssize_t], wintypes.BOOL),
            (self.advapi, "GetUserNameW", [wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL),
        ]
        for library, name, arguments, result in declarations:
            function = getattr(library, name)
            function.argtypes = arguments
            function.restype = result

    def image_path(self, pid):
        handle = self.kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return None
        try:
            size = wintypes.DWORD(32768)
            buffer = ctypes.create_unicode_buffer(size.value)
            if self.kernel.QueryFullProcessImageNameW(handle, 0, buffer, ctypes.byref(size)):
                return buffer.value
            return None
        finally:
            self.kernel.CloseHandle(handle)

    def session_id(self, pid):
        value = wintypes.DWORD()
        if self.kernel.ProcessIdToSessionId(pid, ctypes.byref(value)):
            return value.value
        return None

    def processes(self):
        """Return relevant processes in this session, with actual executable paths."""
        own_session = self.session_id(os.getpid())
        snapshot = self.kernel.CreateToolhelp32Snapshot(0x00000002, 0)
        if snapshot == ctypes.c_void_p(-1).value:
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            entry = PROCESSENTRY32W()
            entry.dwSize = ctypes.sizeof(entry)
            success = self.kernel.Process32FirstW(snapshot, ctypes.byref(entry))
            result = []
            relevant = {"pimelauncher.exe", "python.exe", "pythonw.exe", "node.exe"}
            while success:
                pid = entry.th32ProcessID
                if entry.szExeFile.lower() in relevant and self.session_id(pid) == own_session:
                    image = self.image_path(pid)
                    if image:
                        result.append({"pid": int(pid), "parent_pid": int(entry.th32ParentProcessID),
                                       "name": entry.szExeFile, "path": image})
                success = self.kernel.Process32NextW(snapshot, ctypes.byref(entry))
            return result
        finally:
            self.kernel.CloseHandle(snapshot)

    def launcher_window(self):
        hwnd = self.user.FindWindowW("PIMELauncherWnd", None)
        if not hwnd:
            return None, None
        pid = wintypes.DWORD()
        if not self.user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid)):
            raise ctypes.WinError(ctypes.get_last_error())
        return hwnd, int(pid.value)

    def username(self):
        size = wintypes.DWORD(32768)
        buffer = ctypes.create_unicode_buffer(size.value)
        if not self.advapi.GetUserNameW(buffer, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return buffer.value

    def connect_probe(self, expected_pid):
        """Open the local pipe and verify its owner before sending any request."""
        import msvcrt

        pipe_path = "\\\\.\\pipe\\" + self.username() + PIPE_SUFFIX

        def connect():
            handle = self.kernel.CreateFileW(pipe_path, 0xC0000000, 0, None, 3, 0, None)
            if handle != ctypes.c_void_p(-1).value:
                return handle
            error = ctypes.get_last_error()
            if error not in (2, 231):  # The pipe is absent or all instances are busy.
                raise ctypes.WinError(error)
            return None

        handle = wait_until(connect, 8, "The PIME launcher pipe did not become available.")
        try:
            pid = wintypes.ULONG()
            if not self.kernel.GetNamedPipeServerProcessId(handle, ctypes.byref(pid)):
                raise ctypes.WinError(ctypes.get_last_error())
            if pid.value != expected_pid:
                raise RuntimeError("The PIME pipe belongs to a different launcher.")
            return msvcrt.open_osfhandle(handle, os.O_RDWR | os.O_BINARY)
        except Exception:
            self.kernel.CloseHandle(handle)
            raise


def normalized_path(path):
    return os.path.normcase(os.path.abspath(str(path)))


def launcher_processes(api, install_dir):
    expected = normalized_path(install_dir / "PIMELauncher.exe")
    return [p for p in api.processes() if normalized_path(p["path"]) == expected]


def launcher_tree(api, install_dir, line_based):
    """Return the launcher root and the process serving its client pipe."""
    launchers = launcher_processes(api, install_dir)
    if not launchers:
        return None, None
    if len(launchers) == 1:
        launcher = launchers[0]
        return launcher, None if line_based else launcher
    if line_based and len(launchers) == 2:
        # PIME 2.0 runs the same executable as a watchdog and a /worker child.
        watchdog, worker = launchers
        if watchdog["parent_pid"] == worker["pid"]:
            watchdog, worker = worker, watchdog
        if worker["parent_pid"] == watchdog["pid"]:
            return watchdog, worker
    raise RuntimeError("Multiple independent PIME launchers are running.")


def uses_line_protocol(install_dir):
    try:
        version = (install_dir / "version.txt").read_text(encoding="utf-8-sig").strip()
    except FileNotFoundError:
        return False
    return version.startswith("2.")


def backend_processes(api, install_dir, launcher_pid):
    expected = {normalized_path(install_dir / "python/python3/python.exe"),
                normalized_path(install_dir / "node/node.exe")}
    return [p for p in api.processes() if p["parent_pid"] == launcher_pid
            and normalized_path(p["path"]) in expected]


def running_installation():
    """Find this session's PIME directory without registry or shell commands."""
    api = WindowsAPI()
    hwnd, pid = api.launcher_window()
    if hwnd:
        image = api.image_path(pid)
        if image and Path(image).name.lower() == "pimelauncher.exe":
            return Path(image).parent
    launchers = [p for p in api.processes() if p["name"].lower() == "pimelauncher.exe"]
    unique = {normalized_path(p["path"]) for p in launchers}
    if len(unique) == 1:
        return Path(launchers[0]["path"]).parent
    if len(unique) > 1:
        raise RuntimeError("More than one PIME installation is running.")
    return None


def wait_until(callback, timeout, message):
    deadline = time.monotonic() + timeout
    while True:
        result = callback()
        if result:
            return result
        if time.monotonic() >= deadline:
            raise RuntimeError(message)
        time.sleep(0.1)


def start_launcher(api, install_dir, line_based):
    startup = subprocess.STARTUPINFO()
    startup.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    child = subprocess.Popen(
        [str(install_dir / "PIMELauncher.exe")], cwd=str(install_dir),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        startupinfo=startup, close_fds=True,
        creationflags=subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP,
    )
    def started():
        code = child.poll()
        if code not in (None, 0):
            raise RuntimeError("PIME launcher exited with code {}.".format(code))
        launcher, pipe_host = launcher_tree(api, install_dir, line_based)
        return (launcher, pipe_host) if pipe_host else None

    return wait_until(started, 10, "PIME launcher did not start its pipe host.")


def graceful_launcher_restart(api, install_dir, line_based):
    """Use the launcher's built-in quit command, then start it again."""
    completed = subprocess.run(
        [str(install_dir / "PIMELauncher.exe"), "/quit"], cwd=str(install_dir),
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        timeout=10, creationflags=subprocess.CREATE_NO_WINDOW, check=False,
    )
    if completed.returncode:
        raise RuntimeError("PIME /quit returned an error.")
    wait_until(lambda: not launcher_processes(api, install_dir), 10,
               "PIME did not exit after /quit; no process was forcibly terminated.")
    return start_launcher(api, install_dir, line_based)


def probe_requests(fd, line_based):
    """Talk to a disposable client using the installed launcher's framing."""
    replies = []
    with os.fdopen(fd, "rb", closefd=False) as reader:
        def request(method, **fields):
            seq_num = len(replies) + 1
            request_data = {"method": method, "seqNum": seq_num, **fields}
            data = json.dumps(request_data, separators=(",", ":")).encode("utf-8")
            if line_based:
                data += b"\n"
            if os.write(fd, data) != len(data):
                raise RuntimeError("Incomplete PIME pipe request.")
            if line_based:
                raw_reply = reader.readline(MAX_REPLY_SIZE + 1)
                if raw_reply and not raw_reply.endswith(b"\n"):
                    raise RuntimeError("PIME returned an incomplete or oversized JSON line.")
            else:
                raw_reply = os.read(fd, MAX_REPLY_SIZE)
            if not raw_reply:
                raise RuntimeError("PIME closed the probe pipe.")
            reply = json.loads(raw_reply.decode("utf-8-sig"))
            if reply.get("success") is not True or reply.get("seqNum") != seq_num:
                raise RuntimeError("PIME request failed: " + method)
            replies.append({"method": method, "success": True})
            return reply

        def table_ready():
            # The filter consumes all keys while loading, then passes Alt through.
            alt = 0x12
            key_states = [0] * 256
            key_states[alt] = 0x80
            reply = request("filterKeyDown", charCode=0, keyCode=alt, repeatCount=1,
                            scanCode=0, isExtended=False, keyStates=key_states)
            return reply.get("return") is False

        request("init", id=PHONETIC_GUID, isWindows8Above=True,
                isMetroApp=False, isUiLess=False, isConsole=False)
        if line_based:
            # In beta5/6, activating too early makes the next request access
            # the table before the asynchronous loader has assigned it.
            wait_until(table_ready, 4, "The PIME Bopomofo table did not finish loading.")
        request("onActivate", isKeyboardOpen=True)
        if line_based:
            # The activated service may reload the table after checking its settings.
            wait_until(table_ready, 4, "The PIME Bopomofo table was not ready after activation.")
        request("onDeactivate")
    return replies


def probe_current_backend(install_dir, expected_pairs, pipe_pid):
    """Check that the selected launcher can load and activate Bopomofo."""
    import msvcrt

    line_based = uses_line_protocol(install_dir)
    api = WindowsAPI()
    fd = api.connect_probe(pipe_pid)
    try:
        if not line_based:
            mode = wintypes.DWORD(2)  # PIPE_READMODE_MESSAGE on the 1.3 launcher.
            handle = wintypes.HANDLE(msvcrt.get_osfhandle(fd))
            if not api.kernel.SetNamedPipeHandleState(handle, ctypes.byref(mode), None, None):
                raise ctypes.WinError(ctypes.get_last_error())
        replies = probe_requests(fd, line_based)
    finally:
        os.close(fd)

    if line_based:
        # PIME 2.0 uses cincount.json for candidate learning. It does not store
        # the installed table's size in that per-user file.
        return {"requests": replies, "table_ready": True}

    count_path = Path(os.environ["APPDATA"]) / "PIME/chephonetic/cincount.json"
    deadline = time.monotonic() + 2
    count = None
    while time.monotonic() < deadline:
        try:
            count = json.loads(count_path.read_text(encoding="utf-8-sig"))
            if count.get("totalchardefs") == expected_pairs:
                return {"requests": replies, "loaded_candidate_pairs": count["totalchardefs"]}
        except (OSError, ValueError):
            pass
        time.sleep(0.1)
    actual = count.get("totalchardefs") if isinstance(count, dict) else None
    raise RuntimeError("PIME loaded %r pairs, expected %r. Keep its table set to Traditional Bopomofo."
                       % (actual, expected_pairs))


def run_bounded_probe(install_dir, expected_pairs, pipe_pid):
    """Bound a synchronous pipe read by killing only our child probe on timeout."""
    command = [sys.executable, "-B", "-X", "utf8", str(Path(__file__).resolve()),
               "--probe", "--install-dir", str(install_dir),
               "--expected-pairs", str(expected_pairs), "--pipe-pid", str(pipe_pid)]
    try:
        result = subprocess.run(command, stdin=subprocess.DEVNULL, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=20,
                                creationflags=subprocess.CREATE_NO_WINDOW, check=False)
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("PIME verification timed out; its probe was closed.") from exc
    if result.returncode:
        raise RuntimeError("PIME verification failed: " + (result.stderr.strip() or result.stdout.strip()))
    try:
        return json.loads(result.stdout)
    except ValueError as exc:
        raise RuntimeError("PIME probe did not return valid JSON.") from exc


def restart_and_verify(install_dir: Path, expected_pairs: int) -> dict:
    """Restart only the selected installation and prove its fresh backend loaded.

    The normal-user parent calls this after its separate elevated file worker.
    Backend selection uses both the parent launcher PID and the exact executable
    path, preserving independently opened settings tools and unrelated Python.
    """
    install_dir = Path(install_dir).resolve()
    if not (install_dir / "PIMELauncher.exe").is_file():
        raise FileNotFoundError("PIME launcher does not exist in " + str(install_dir))
    if not isinstance(expected_pairs, int) or expected_pairs <= 0:
        raise ValueError("expected_pairs must be a positive integer.")
    api = WindowsAPI()
    line_based = uses_line_protocol(install_dir)
    old_launcher, old_host = launcher_tree(api, install_dir, line_based)
    before = backend_processes(api, install_dir, old_host["pid"]) if old_host else []
    if not old_launcher:
        new_launcher, new_host = start_launcher(api, install_dir, line_based)
        method = "start_launcher"
    elif line_based:
        new_launcher, new_host = graceful_launcher_restart(api, install_dir, line_based)
        method = "graceful_launcher_restart"
    elif not before:
        # The legacy launcher starts backends on demand. No old table is cached.
        new_launcher, new_host = old_launcher, old_host
        method = "start_idle_backend"
    else:
        hwnd, window_pid = api.launcher_window()
        if hwnd and window_pid == old_launcher["pid"]:
            if not api.user.PostMessageW(hwnd, WM_COMMAND, RESTART_PIME_BACKENDS, 0):
                raise ctypes.WinError(ctypes.get_last_error())
            old_ids = {p["pid"] for p in before}

            def restarted_backends():
                current = backend_processes(api, install_dir, old_host["pid"])
                current_ids = {p["pid"] for p in current}
                return current_ids and old_ids.isdisjoint(current_ids)

            wait_until(restarted_backends, 12,
                       "PIME did not restart its backends after the tray command.")
            new_launcher, new_host = old_launcher, old_host
            method = "native_restart_backends"
        else:
            new_launcher, new_host = graceful_launcher_restart(api, install_dir, line_based)
            method = "graceful_launcher_restart"

    probe = run_bounded_probe(install_dir, expected_pairs, new_host["pid"])
    after = backend_processes(api, install_dir, new_host["pid"])
    if not any(p["name"].lower() == "python.exe" for p in after):
        raise RuntimeError("PIME verification succeeded but the Python backend did not stay running.")
    if {p["pid"] for p in before}.intersection(p["pid"] for p in after):
        raise RuntimeError("An old PIME backend is still running.")
    return {"method": method, "launcher_before": old_launcher, "launcher_after": new_launcher,
            "pipe_host_before": old_host, "pipe_host_after": new_host,
            "backends_before": before, "backends_after": after, "probe": probe,
            "status": "restarted_and_backend_ready" if line_based else "restarted_and_new_table_loaded"}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--probe", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument("--pipe-pid", type=int, help=argparse.SUPPRESS)
    parser.add_argument("--install-dir", type=Path, required=True)
    parser.add_argument("--expected-pairs", type=int, required=True)
    args = parser.parse_args()
    if args.probe and not args.pipe_pid:
        parser.error("--probe requires --pipe-pid.")
    try:
        result = (probe_current_backend(args.install_dir, args.expected_pairs, args.pipe_pid) if args.probe
                  else restart_and_verify(args.install_dir, args.expected_pairs))
        print(json.dumps(result, ensure_ascii=False))
        return 0
    except Exception as exc:
        print(str(exc), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
