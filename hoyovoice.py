#!/usr/bin/env python3
"""HoyoVoice control script (cross-platform).

    python hoyovoice.py {start|guide|stop|status|log|restart}

On Windows this is THE launcher. On macOS ./hoyovoice.sh still works for
start/stop/status/log/restart; this script additionally preflights the
port and the venv and forces UTF-8 stdout, so prefer it when both exist.

Uses a pidfile + process groups: live.py's children (ffmpeg, the OCR
daemon, sox on macOS) die with it — live.py's own SIGTERM/finally cleanup
handles them, and the process-group/tree kill is the backstop.
"""
import http.client
import ipaddress
import json
import os
import re
import signal
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PIDFILE = ROOT / "hoyovoice.pid"
LOG = ROOT / "live.log"
WIN = sys.platform == "win32"
VENV_PY = ROOT / (".venv/Scripts/python.exe" if WIN else ".venv/bin/python")

sys.path.insert(0, str(ROOT / "tools"))
try:                           # one source of truth, shared with the dashboard
    from webui import DASHBOARD_PORT, DEFAULT_BIND, LOG_NOISE
except ImportError:            # flask not installed yet (pre-setup)
    DASHBOARD_PORT = int(os.environ.get("HOYOVOICE_PORT", "8470"))
    DEFAULT_BIND = "localhost"
    LOG_NOISE = re.compile(
        "pixel format|Supported|uyvy|yuyv|nv12|0rgb|bgr0|in#0|Fetching|"
        "vad: chunks")


def read_pid():
    try:
        return int(PIDFILE.read_text(encoding="utf-8").strip())
    except (FileNotFoundError, ValueError):
        return None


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
            if len(lines) < 2:
                raise SystemExit("Cannot verify the Python command. Left the process alone.")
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


def dashboard_host():
    # Resolve the same setting as Flask. A wildcard bind is for listening,
    # never an address to send the user's browser to.
    path = Path(os.environ.get("HOYOVOICE_STATE_DIR", ROOT)) / "voices.json"
    try:
        settings = json.loads(path.read_text(encoding="utf-8")).get("settings", {})
        host = settings.get("dashboard_bind", DEFAULT_BIND)
    except FileNotFoundError:
        return DEFAULT_BIND
    except (OSError, ValueError, AttributeError) as exc:
        raise SystemExit(f"Could not read {path}. Check the file before starting.") from exc
    if not isinstance(host, str):
        raise SystemExit("Check dashboard_bind in voices.json.")
    if not host or host == "localhost":
        return DEFAULT_BIND
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9._-]+", host):
            raise SystemExit("Check dashboard_bind in voices.json.")
        return host
    return DEFAULT_BIND if address.is_unspecified else str(address)


def dashboard_url(host):
    name = f"[{host}]" if ":" in host else host
    return f"http://{name}:{DASHBOARD_PORT}/"


def port_busy(port=DASHBOARD_PORT):
    try:
        with socket.create_connection((dashboard_host(), port), timeout=.5):
            return True
    except OSError:
        return False


def start():
    if pid_alive(read_pid()):
        print(f"Already running. Check Dialogue engine at {dashboard_url(dashboard_host())} "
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
    print(f"Dialogue engine: {dashboard_url(dashboard_host())}#enginePanel")
    return p


def setup_ready(host):
    # Don't navigate to an unrelated service on a busy dashboard port.
    conn = http.client.HTTPConnection(host, DASHBOARD_PORT, timeout=1)
    try:
        conn.request("HEAD", "/setup")
        response = conn.getresponse()
        return response.status == 200 and response.getheader("X-HoyoVoice-Setup") == "1"
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def guide():
    host = dashboard_host()
    url = dashboard_url(host) + "setup"
    process = start()
    print("Waiting for the reader. The guide will open in your browser.", flush=True)
    deadline = time.monotonic() + 120
    next_update = time.monotonic() + 10
    while time.monotonic() < deadline:
        if process and process.poll() is not None:
            raise SystemExit("The reader stopped during startup. Check the log and rerun setup.")
        if setup_ready(host):
            print(f"Setup guide: {url}", flush=True)
            try:
                if webbrowser.open(url):
                    return
            except (OSError, webbrowser.Error):
                pass
            print("Open the address above in your browser. The reader is running.")
            return
        if time.monotonic() >= next_update:
            print("Still waiting for the reader. Check the log if startup stalls.", flush=True)
            next_update = time.monotonic() + 15
        time.sleep(.5)
    raise SystemExit("The guide did not answer within two minutes. Check status and log. "
                     "If the reader came from an older version, stop it and try again.")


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
    elif cmd == "guide":
        guide()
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
        print(f"usage: {sys.argv[0]} {{start|guide|stop|status|log|restart}}")


if __name__ == "__main__":
    main()
