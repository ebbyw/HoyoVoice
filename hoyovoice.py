#!/usr/bin/env python3
"""HoyoVoice control script (cross-platform).

    python hoyovoice.py {start|stop|status|log|restart}

On Windows this is THE launcher. On macOS ./hoyovoice.sh still works for
start/stop/status/log/restart; this script additionally preflights the
port and the venv and forces UTF-8 stdout, so prefer it when both exist.

Uses a pidfile + process groups: live.py's children (ffmpeg, the OCR
daemon, sox on macOS) die with it — live.py's own SIGTERM/finally cleanup
handles them, and the process-group/tree kill is the backstop.
"""
import os
import re
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PIDFILE = ROOT / "hoyovoice.pid"
LOG = ROOT / "live.log"
WIN = sys.platform == "win32"
VENV_PY = ROOT / (".venv/Scripts/python.exe" if WIN else ".venv/bin/python")

sys.path.insert(0, str(ROOT / "tools"))
try:                           # one source of truth, shared with the dashboard
    from webui import DASHBOARD_PORT, LOG_NOISE
except ImportError:            # flask not installed yet (pre-setup)
    DASHBOARD_PORT = 8470
    LOG_NOISE = re.compile(
        "pixel format|Supported|uyvy|yuyv|nv12|0rgb|bgr0|in#0|Fetching|"
        "vad: chunks")


def read_pid():
    try:
        return int(PIDFILE.read_text(encoding="utf-8").strip())
    except (FileNotFoundError, ValueError):
        return None


def _win_process_info(pid):
    """Best-effort (image_path, target_elevated, self_elevated) on Windows.

    Uses PROCESS_QUERY_LIMITED_INFORMATION, which succeeds even when a
    non-elevated terminal inspects an elevated process whose Win32_Process
    CommandLine WMI withholds.
    """
    if sys.platform != "win32":
        return None, None, None
    import ctypes
    from ctypes import wintypes

    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    TOKEN_QUERY = 0x0008
    TOKEN_ELEVATION = 20

    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
    kernel32.OpenProcess.restype = wintypes.HANDLE
    kernel32.GetCurrentProcess.argtypes = []
    kernel32.GetCurrentProcess.restype = wintypes.HANDLE
    kernel32.QueryFullProcessImageNameW.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]
    kernel32.QueryFullProcessImageNameW.restype = wintypes.BOOL
    kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
    kernel32.CloseHandle.restype = wintypes.BOOL

    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    advapi32.OpenProcessToken.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, ctypes.POINTER(wintypes.HANDLE)]
    advapi32.OpenProcessToken.restype = wintypes.BOOL
    advapi32.GetTokenInformation.argtypes = [
        wintypes.HANDLE, wintypes.DWORD, wintypes.LPVOID, wintypes.DWORD,
        ctypes.POINTER(wintypes.DWORD)]
    advapi32.GetTokenInformation.restype = wintypes.BOOL

    def token_elevated(proc_handle):
        tok = wintypes.HANDLE()
        if not advapi32.OpenProcessToken(proc_handle, TOKEN_QUERY, ctypes.byref(tok)):
            return None
        try:
            elev = wintypes.DWORD()
            ret = wintypes.DWORD()
            if not advapi32.GetTokenInformation(
                    tok, TOKEN_ELEVATION, ctypes.byref(elev),
                    ctypes.sizeof(elev), ctypes.byref(ret)):
                return None
            return bool(elev.value)
        finally:
            kernel32.CloseHandle(tok)

    handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not handle:
        return None, None, None
    try:
        buf = ctypes.create_unicode_buffer(32768)
        size = wintypes.DWORD(len(buf))
        image_path = (buf.value if kernel32.QueryFullProcessImageNameW(
            handle, 0, buf, ctypes.byref(size)) else None)
        target_elevated = token_elevated(handle)
        self_elevated = token_elevated(kernel32.GetCurrentProcess())
        return image_path, target_elevated, self_elevated
    finally:
        kernel32.CloseHandle(handle)


def pid_alive(pid):
    """True only if `pid` is alive AND is one of OUR processes.

    A stale pidfile whose PID has been recycled by an unrelated program
    would otherwise make `stop` kill that program — on Windows with /T,
    its whole process tree.
    """
    if pid is None or not 0 < pid <= 0x7fffffff:
        return False
    script = str(ROOT / "live.py")
    try:
        if WIN:
            # tasklist only tells us "python.exe". The venv launcher and
            # script together identify the process started by this checkout.
            query = ("$ErrorActionPreference = 'Stop'; "
                     "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                     "$p = Get-CimInstance Win32_Process "
                     f"-Filter 'ProcessId = {pid}'; "
                     "if ($p) { $p.Name; $p.CommandLine }")
            result = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", query],
                capture_output=True, encoding="utf-8-sig", timeout=10, check=True)
            lines = result.stdout.splitlines()
            if not lines:
                return False
            if lines[0].lower() != "python.exe":
                return False
            if len(lines) < 2 or not lines[1].strip():
                image_path, target_elevated, self_elevated = _win_process_info(pid)
                if image_path:
                    try:
                        same_py = os.path.samefile(image_path, VENV_PY)
                    except OSError:
                        same_py = image_path.casefold() == str(VENV_PY).casefold()
                    if not same_py:
                        return False
                if target_elevated and self_elevated is False:
                    raise SystemExit(
                        f"Cannot verify HoyoVoice PID {pid}: it is running as "
                        "Administrator, while this terminal is not. Re-run this "
                        "command in an Administrator terminal.")
                raise SystemExit(
                    f"Cannot verify the Python command for PID {pid}. Left the process alone.")
            expected = subprocess.list2cmdline([str(VENV_PY), script])
            return lines[1].strip().casefold() == expected.casefold()

        if os.getpgid(pid) != pid:    # start() creates a new session
            return False
        result = subprocess.run(["ps", "-ww", "-o", "command=", "-p", str(pid)],
                                capture_output=True, text=True, timeout=5)
        if result.returncode == 1 and not result.stdout.strip():
            return False
        result.check_returncode()
        cmd = result.stdout.strip()
        suffix = " " + script
        return (cmd.endswith(suffix) and
                re.fullmatch(r"python(?:[0-9.]+)?",
                             Path(cmd.removesuffix(suffix)).name, re.I) is not None)
    except ProcessLookupError:
        return False
    except (OSError, subprocess.SubprocessError, UnicodeError) as exc:
        raise SystemExit(f"Cannot verify HoyoVoice PID {pid}. Left the process alone. "
                         "Check the running command before retrying.") from exc


def port_busy(port=DASHBOARD_PORT):
    s = socket.socket()
    s.settimeout(0.5)
    try:
        return s.connect_ex(("127.0.0.1", port)) == 0
    finally:
        s.close()


def start():
    if pid_alive(read_pid()):
        print(f"Already running. Check Dialogue engine at http://127.0.0.1:{DASHBOARD_PORT}/ "
              "or restart the reader after updating it.")
        return
    if port_busy():
        print(f"Dashboard port {DASHBOARD_PORT} is in use. Check which "
              "application owns the port. Stop HoyoVoice from the checkout "
              "that started it.")
        sys.exit(1)
    if not VENV_PY.exists():
        print(f"venv python not found: {VENV_PY}\n"
              f"run {'setup.ps1' if WIN else './setup.sh'} first")
        sys.exit(1)
    log = open(LOG, "w", encoding="utf-8")
    env = dict(os.environ, PYTHONUTF8="1")   # cp1252 stdout chokes on '→'
    kw = {"env": env}
    if WIN:
        # CREATE_NO_WINDOW (hidden console, inherited by ffmpeg/ocr children)
        # — do NOT combine with DETACHED_PROCESS: they're mutually exclusive,
        # and a detached parent makes each console child pop its own window
        kw["creationflags"] = (subprocess.CREATE_NEW_PROCESS_GROUP
                               | subprocess.CREATE_NO_WINDOW)
    else:
        kw["start_new_session"] = True   # group leader → killpg reaches children
    p = subprocess.Popen([str(VENV_PY), str(ROOT / "live.py")],
                         cwd=str(ROOT), stdout=log, stderr=subprocess.STDOUT,
                         stdin=subprocess.DEVNULL, **kw)
    PIDFILE.write_text(str(p.pid), encoding="utf-8")
    print(f"started (pid {p.pid}) — tail with: python hoyovoice.py log")
    print(f"Dialogue engine: http://127.0.0.1:{DASHBOARD_PORT}/#enginePanel")


def stop():
    pid = read_pid()
    if not pid_alive(pid):
        print("not running")
        PIDFILE.unlink(missing_ok=True)
        return
    if WIN:
        # /T kills the whole tree (live.py + ffmpeg + ocrd_win)
        result = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"],
                                capture_output=True)
        if result.returncode and pid_alive(pid):
            raise SystemExit("Failed to stop HoyoVoice. Kept the PID file.")
    else:
        try:                     # graceful first: live.py's finally cleans up
            os.killpg(pid, signal.SIGTERM)
        except (ProcessLookupError, PermissionError):
            pass
        for _ in range(20):
            if not pid_alive(pid):
                break
            time.sleep(0.2)
        if pid_alive(pid):
            try:
                os.killpg(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError):
                pass
    time.sleep(0.5)
    if pid_alive(pid):
        raise SystemExit("Failed to stop HoyoVoice. Kept the PID file.")
    if read_pid() == pid:
        PIDFILE.unlink(missing_ok=True)
    print("stopped")


def status():
    pid = read_pid()
    if pid_alive(pid):
        print(f"running (pid {pid})")
        try:
            spoken = sum(1 for ln in LOG.read_text(
                             encoding="utf-8", errors="ignore").splitlines()
                         if "→" in ln)
            print(f"lines spoken this session: {spoken}")
        except FileNotFoundError:
            pass
    else:
        print("not running")


def log():
    try:
        lines = [ln for ln in LOG.read_text(
                     encoding="utf-8", errors="ignore").splitlines()
                 if not LOG_NOISE.search(ln)]
    except FileNotFoundError:
        print("no log yet")
        return
    print("\n".join(lines[-30:]))


def main():
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "start":
        start()
    elif cmd == "stop":
        stop()
    elif cmd == "restart":
        stop()
        start()
    elif cmd == "status":
        status()
    elif cmd == "log":
        log()
    else:
        print(f"usage: {sys.argv[0]} {{start|stop|status|log|restart}}")


if __name__ == "__main__":
    main()
