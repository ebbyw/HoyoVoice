"""Never stop a different Python job that inherited a stale PID."""
import subprocess
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import hoyovoice as launcher


def test_ownership():
    pid = 321
    script = str(launcher.ROOT / "live.py")
    py = str(launcher.VENV_PY)
    with patch.object(launcher, "WIN", True), patch("subprocess.run") as run:
        assert not launcher.pid_alive(None)
        assert not launcher.pid_alive(0)
        assert not launcher.pid_alive(-1)
        run.assert_not_called()
        for command, matches in (([py, script], True),
                                 ([py, script + ".bak"], False),
                                 ([py, "other/live.py"], False),
                                 ([py, "monitor.py", script], False)):
            run.return_value.stdout = "python.exe\n" + subprocess.list2cmdline(command)
            assert launcher.pid_alive(pid) is matches
        run.return_value.stdout = "python.exe\n"
        with patch.object(launcher, "_win_process_info",
                          return_value=(r"C:\Other\python.exe", True, False)):
            assert not launcher.pid_alive(pid)
        with patch.object(launcher, "_win_process_info",
                          return_value=(py, True, False)):
            try:
                launcher.pid_alive(pid)
            except SystemExit as exc:
                assert "Administrator" in str(exc)
            else:
                raise AssertionError("elevated process mismatch must report elevation")
        with patch.object(launcher, "_win_process_info",
                          return_value=(None, None, None)):
            try:
                launcher.pid_alive(pid)
            except SystemExit as exc:
                assert "Left the process alone" in str(exc)
            else:
                raise AssertionError("unreadable command line must fail closed")
        run.return_value.stdout = "python.exe\n" + subprocess.list2cmdline([py, "other/live.py"])
        with tempfile.TemporaryDirectory() as tmp, \
                patch.object(launcher, "PIDFILE", Path(tmp) / "pid"):
            launcher.PIDFILE.write_text(str(pid), encoding="utf-8")
            run.reset_mock()
            launcher.stop()
            assert all(c.args[0][0] != "taskkill" for c in run.call_args_list)
            launcher.PIDFILE.write_text(str(pid), encoding="utf-8")
            run.side_effect = OSError("no permission")
            try:
                launcher.stop()
            except SystemExit:
                assert launcher.PIDFILE.exists()
            else:
                raise AssertionError("failed process check looked like success")
    with patch.object(launcher, "WIN", False), patch("subprocess.run") as run, \
            patch.object(launcher.os, "getpgid", return_value=pid, create=True):
        run.return_value.returncode = 0
        run.return_value.stdout = f"/path to/Python {script}"
        assert launcher.pid_alive(pid)
        run.return_value.stdout = f"/path to/Python {script}.backup"
        assert not launcher.pid_alive(pid)
        run.side_effect = OSError("ps unavailable")
        try:
            launcher.pid_alive(pid)
        except SystemExit:
            pass
        else:
            raise AssertionError("ps failure must stop the operation")


if __name__ == "__main__":
    test_ownership()
    print("ok    scoped launcher ownership checks")
