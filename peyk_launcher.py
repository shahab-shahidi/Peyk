#!/usr/bin/env python3
"""
Peyk Cross-Platform Desktop Launcher (Linux, Windows, macOS)
Starts the local Peyk FastAPI/Uvicorn server on 127.0.0.1:8765 (or reuses an
already-running Peyk daemon) and opens a clean standalone desktop app window.
"""
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

PORT = int(os.environ.get("PEYK_PORT", "8765"))
BASE_URL = f"http://127.0.0.1:{PORT}"


def _health_ok(timeout: float = 0.7) -> bool:
    try:
        with urllib.request.urlopen(f"{BASE_URL}/api/health", timeout=timeout) as r:
            data = json.loads(r.read().decode("utf-8", errors="replace"))
            return data.get("app") == "Peyk"
    except Exception:
        return False


def _get_chrome_profile_dir() -> Path:
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "Peyk" / "browser-profile"
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Application Support" / "Peyk" / "browser-profile"
    else:
        xdg = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
        base = xdg / "peyk-chrome"
    base.mkdir(parents=True, exist_ok=True)
    return base


def _find_app_browser() -> str:
    if sys.platform == "win32":
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "BraveSoftware/Brave-Browser/Application/brave.exe",
        ]
        for c in candidates:
            if c.is_file():
                return str(c)
        for name in ("msedge", "chrome", "brave"):
            found = shutil.which(name)
            if found:
                return found
        return ""

    if sys.platform == "darwin":
        mac_candidates = [
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            "/Applications/Chromium.app/Contents/MacOS/Chromium",
        ]
        for c in mac_candidates:
            if Path(c).is_file():
                return c
        return ""

    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def open_peyk_window(url: str = BASE_URL) -> None:
    browser_bin = _find_app_browser()
    profile_dir = str(_get_chrome_profile_dir())

    if browser_bin:
        cmd = [
            browser_bin,
            f"--user-data-dir={profile_dir}",
            "--no-first-run",
            "--no-default-browser-check",
            "--window-size=1360,820",
            f"--app={url}",
        ]
        if sys.platform.startswith("linux"):
            if os.environ.get("DISPLAY"):
                cmd.insert(1, "--ozone-platform=x11")
            cmd.extend(["--class=Peyk", "--name=Peyk"])
        try:
            kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(cmd, **kwargs)
            return
        except Exception:
            pass

    webbrowser.open(url)


def main() -> None:
    daemon_only = "--daemon" in sys.argv
    open_email = os.environ.get("PEYK_OPEN_EMAIL_ID", "").strip()
    target_url = f"{BASE_URL}/?open={open_email}" if open_email else BASE_URL

    if _health_ok():
        if not daemon_only:
            open_peyk_window(target_url)
        return

    if not daemon_only:
        def _wait_and_open() -> None:
            for _ in range(80):
                if _health_ok(timeout=0.4):
                    open_peyk_window(target_url)
                    return
                time.sleep(0.15)
            open_peyk_window(target_url)

        threading.Thread(target=_wait_and_open, daemon=True).start()

    import uvicorn
    import server as peyk_server

    uvicorn.run(
        peyk_server.app,
        host="127.0.0.1",
        port=PORT,
        log_level="warning",
        access_log=False,
    )


if __name__ == "__main__":
    main()
