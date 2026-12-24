#!/usr/bin/env python3
"""
Peyk Cross-Platform Desktop Launcher (Linux, Windows, macOS)
- Starts the local Peyk FastAPI/Uvicorn server on 127.0.0.1:8765 (or reuses an active daemon)
- Calculates exact 80% logical screen dimensions (accounting for HiDPI/fractional scaling,
  taskbars, docks, and menu bars) on Linux, Windows, and macOS
- Enables native sharp rendering (Wayland native on Linux, Per-Monitor V2 DPI on Windows, Retina on macOS)
- Resets stale Chromium/Edge maximized state so the window always opens centered at ~80%
"""
import json
import os
import re
import shutil
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Tuple

PORT = int(os.environ.get("PEYK_PORT", "8765"))
BASE_URL = f"http://127.0.0.1:{PORT}"


def _ensure_stdio() -> None:
    """
    In PyInstaller windowed builds (`console=False` on Windows/macOS), sys.stdout and
    sys.stderr are None. Libraries like uvicorn.logging call `.isatty()` on them and
    crash with `AttributeError: 'NoneType' object has no attribute 'isatty'`.
    Redirect None streams to a UTF-8 log file (or os.devnull) before starting the server.
    """
    log_file = None
    if sys.stdout is None or sys.stderr is None:
        try:
            if sys.platform == "win32":
                log_dir = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "Peyk"
            elif sys.platform == "darwin":
                log_dir = Path.home() / "Library" / "Application Support" / "Peyk"
            else:
                log_dir = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "peyk"
            log_dir.mkdir(parents=True, exist_ok=True)
            log_file = open(log_dir / "peyk.log", "a", encoding="utf-8", errors="replace")
        except Exception:
            try:
                log_file = open(os.devnull, "w", encoding="utf-8", errors="replace")
            except Exception:
                import io
                log_file = io.StringIO()
    if sys.stdout is None and log_file is not None:
        sys.stdout = log_file
    if sys.stderr is None and log_file is not None:
        sys.stderr = log_file
    if sys.stdin is None:
        try:
            sys.stdin = open(os.devnull, "r", encoding="utf-8", errors="replace")
        except Exception:
            pass


def _enable_windows_dpi_awareness() -> None:
    if sys.platform != "win32":
        return
    try:
        import ctypes
        # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2 = -4
        if hasattr(ctypes.windll.user32, "SetProcessDpiAwarenessContext"):
            if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return
    except Exception:
        pass
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
        return
    except Exception:
        pass
    try:
        import ctypes
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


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
    (base / "Default").mkdir(parents=True, exist_ok=True)
    return base


def _get_windows_logical_work_area() -> Tuple[int, int, int, int]:
    """Returns (work_x, work_y, work_w, work_h) in logical DIPs on Windows 10/11."""
    _enable_windows_dpi_awareness()
    try:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        SPI_GETWORKAREA = 0x0030
        if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
            scale = 1.0
            try:
                # Primary monitor DPI
                pt = wintypes.POINT(0, 0)
                hmon = ctypes.windll.user32.MonitorFromPoint(pt, 1)  # MONITOR_DEFAULTTOPRIMARY
                dpi_x = ctypes.c_uint(96)
                dpi_y = ctypes.c_uint(96)
                if ctypes.windll.shcore.GetDpiForMonitor(hmon, 0, ctypes.byref(dpi_x), ctypes.byref(dpi_y)) == 0:
                    if dpi_x.value >= 72:
                        scale = dpi_x.value / 96.0
            except Exception:
                try:
                    dpi = ctypes.windll.user32.GetDpiForSystem()
                    if dpi >= 72:
                        scale = dpi / 96.0
                except Exception:
                    scale = 1.0
            if scale < 0.5 or scale > 4.0:
                scale = 1.0
            wx = int(round(rect.left / scale))
            wy = int(round(rect.top / scale))
            ww = int(round((rect.right - rect.left) / scale))
            wh = int(round((rect.bottom - rect.top) / scale))
            if ww >= 640 and wh >= 480:
                return wx, wy, ww, wh
    except Exception:
        pass
    return 0, 0, 1366, 768


def _get_macos_logical_work_area() -> Tuple[int, int, int, int]:
    """Returns (work_x, work_y, work_w, work_h) in logical Retina points (top-left origin) on macOS."""
    try:
        jxa = (
            'ObjC.import("AppKit");'
            'var s = $.NSScreen.mainScreen;'
            'var f = s.frame;'
            'var v = s.visibleFrame;'
            'var topY = f.size.height - (v.origin.y + v.size.height);'
            'Math.round(v.origin.x)+","+Math.round(topY)+","+Math.round(v.size.width)+","+Math.round(v.size.height);'
        )
        out = subprocess.check_output(
            ["osascript", "-l", "JavaScript", "-e", jxa],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=2.0,
        ).strip()
        parts = [int(p.strip()) for p in out.split(",")]
        if len(parts) == 4 and parts[2] >= 640 and parts[3] >= 480:
            return parts[0], parts[1], parts[2], parts[3]
    except Exception:
        pass
    return 0, 28, 1440, 840


def _get_linux_logical_work_area() -> Tuple[int, int, int, int]:
    """Returns (work_x, work_y, work_w, work_h) in logical pixels across GNOME, KDE, wlroots, and X11."""
    # 1. GNOME Mutter DisplayConfig (exact physical mode + HiDPI/fractional scale on Ubuntu & Fedora)
    try:
        out = subprocess.check_output(
            [
                "gdbus", "call", "--session",
                "--dest", "org.gnome.Mutter.DisplayConfig",
                "--object-path", "/org/gnome/Mutter/DisplayConfig",
                "--method", "org.gnome.Mutter.DisplayConfig.GetCurrentState",
            ],
            stderr=subprocess.DEVNULL,
            text=True,
            timeout=1.5,
        )
        m_mode = re.search(r"\('[^']+',\s*(\d+),\s*(\d+),[^)]*'is-current':\s*<true>", out)
        m_lm = re.search(r"\(\s*\d+,\s*\d+,\s*([0-9]+(?:\.[0-9]+)?),\s*uint32\s+\d+,\s*true,", out)
        if not m_lm:
            m_lm = re.search(r"\(\s*\d+,\s*\d+,\s*([0-9]+(?:\.[0-9]+)?),\s*uint32\s+\d+,\s*(?:true|false),", out)
        if m_mode:
            pw, ph = int(m_mode.group(1)), int(m_mode.group(2))
            sc = float(m_lm.group(1)) if m_lm else 1.0
            if sc < 0.5 or sc > 4.0:
                sc = 1.0
            sw, sh = int(round(pw / sc)), int(round(ph / sc))
            if sw >= 640 and sh >= 480:
                return 0, 0, sw, sh
    except Exception:
        pass

    # 2. KDE Plasma (kscreen-doctor -o)
    try:
        out = subprocess.check_output(["kscreen-doctor", "-o"], stderr=subprocess.DEVNULL, text=True, timeout=1.5)
        clean = re.sub(r"\x1b\[[0-9;]*m", "", out)
        m_mode = re.search(r"(\d+)x(\d+)@\d+(?:\.\d+)?\*", clean)
        m_sc = re.search(r"Scale:\s*([0-9]+(?:\.[0-9]+)?)", clean)
        if m_mode:
            pw, ph = int(m_mode.group(1)), int(m_mode.group(2))
            sc = float(m_sc.group(1)) if m_sc else 1.0
            if sc < 0.5 or sc > 4.0:
                sc = 1.0
            sw, sh = int(round(pw / sc)), int(round(ph / sc))
            if sw >= 640 and sh >= 480:
                return 0, 0, sw, sh
    except Exception:
        pass

    # 3. wlroots / Sway / Hyprland (wlr-randr)
    try:
        out = subprocess.check_output(["wlr-randr"], stderr=subprocess.DEVNULL, text=True, timeout=1.5)
        m_mode = re.search(r"(\d+)x(\d+)\s+px,[^\n]*\(current\)", out)
        m_sc = re.search(r"Scale:\s*([0-9]+(?:\.[0-9]+)?)", out)
        if m_mode:
            pw, ph = int(m_mode.group(1)), int(m_mode.group(2))
            sc = float(m_sc.group(1)) if m_sc else 1.0
            if sc < 0.5 or sc > 4.0:
                sc = 1.0
            sw, sh = int(round(pw / sc)), int(round(ph / sc))
            if sw >= 640 and sh >= 480:
                return 0, 0, sw, sh
    except Exception:
        pass

    # 4. ~/.config/monitors.xml (GNOME persistent display config)
    try:
        mxml = Path.home() / ".config" / "monitors.xml"
        if mxml.is_file():
            root = ET.parse(mxml).getroot()
            best = None
            for lm in root.findall(".//logicalmonitor"):
                sc_el = lm.find("scale")
                w_el = lm.find(".//mode/width")
                h_el = lm.find(".//mode/height")
                if w_el is not None and h_el is not None:
                    pw, ph = int(w_el.text), int(h_el.text)
                    sc = float(sc_el.text) if (sc_el is not None and sc_el.text) else 1.0
                    if sc < 0.5 or sc > 4.0:
                        sc = 1.0
                    cand = (0, 0, int(round(pw / sc)), int(round(ph / sc)))
                    best = cand
                    if lm.find("primary") is not None and (lm.find("primary").text or "").strip().lower() == "yes":
                        return cand
            if best and best[2] >= 640 and best[3] >= 480:
                return best
    except Exception:
        pass

    # 5. X11 xrandr + Xft.dpi fallback
    try:
        out = subprocess.check_output(["xrandr", "--current"], stderr=subprocess.DEVNULL, text=True, timeout=1.5)
        m = (
            re.search(r"primary\s+(\d+)x(\d+)", out)
            or re.search(r"connected\s+(\d+)x(\d+)", out)
            or re.search(r"(\d+)x(\d+)\s+\d+\.\d+\*", out)
            or re.search(r"current\s+(\d+)\s*x\s*(\d+)", out)
        )
        if m:
            pw, ph = int(m.group(1)), int(m.group(2))
            sc = 1.0
            try:
                xr = subprocess.check_output(["xrdb", "-query"], stderr=subprocess.DEVNULL, text=True, timeout=1.0)
                md = re.search(r"Xft\.dpi:\s*([0-9.]+)", xr)
                if md:
                    dpi = float(md.group(1))
                    if dpi > 105:
                        sc = dpi / 96.0
            except Exception:
                pass
            sw, sh = int(round(pw / sc)), int(round(ph / sc))
            if sw >= 640 and sh >= 480:
                return 0, 0, sw, sh
    except Exception:
        pass

    return 0, 0, 1366, 768


def compute_window_geometry() -> Tuple[int, int, int, int, int, int]:
    """Returns (win_w, win_h, win_x, win_y, work_w, work_h) sized cleanly to 80% centered on any platform."""
    if sys.platform == "win32":
        wx, wy, ww, wh = _get_windows_logical_work_area()
    elif sys.platform == "darwin":
        wx, wy, ww, wh = _get_macos_logical_work_area()
    else:
        wx, wy, ww, wh = _get_linux_logical_work_area()

    if ww < wh:
        ww, wh = max(1024, wh), max(640, ww)

    w = min(max(760, int(round(ww * 0.80))), max(760, ww - 64))
    h = min(max(500, int(round(wh * 0.80))), max(500, wh - 80))
    x = wx + max(0, (ww - w) // 2)
    y = wy + max(0, (wh - h) // 2)
    return w, h, x, y, ww, wh


def _write_browser_window_prefs(profile_dir: Path, w: int, h: int, x: int, y: int, sw: int, sh: int) -> None:
    """Writes non-maximized centered 80% placement into Chromium/Edge Preferences so it never reopens fullscreen."""
    prefs_path = profile_dir / "Default" / "Preferences"
    prefs = {}
    if prefs_path.is_file():
        try:
            prefs = json.loads(prefs_path.read_text(encoding="utf-8"))
        except Exception:
            prefs = {}
    placement = {
        "left": x,
        "top": y,
        "right": x + w,
        "bottom": y + h,
        "maximized": False,
        "work_area_left": 0,
        "work_area_top": 0,
        "work_area_right": sw,
        "work_area_bottom": sh,
    }
    browser_sec = prefs.setdefault("browser", {})
    if isinstance(browser_sec, dict):
        browser_sec["window_placement"] = placement
        browser_sec["app_window_placement"] = placement
        for k in list(browser_sec.keys()):
            if k.startswith("window_placement_"):
                browser_sec[k] = placement
    try:
        prefs_path.parent.mkdir(parents=True, exist_ok=True)
        prefs_path.write_text(json.dumps(prefs), encoding="utf-8")
    except Exception:
        pass


def _find_app_browser() -> str:
    if sys.platform == "win32":
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "BraveSoftware/Brave-Browser/Application/brave.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Vivaldi/Application/vivaldi.exe",
        ]
        for c in candidates:
            if c.is_file():
                return str(c)
        for name in ("msedge", "chrome", "brave", "vivaldi"):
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
            "/Applications/Vivaldi.app/Contents/MacOS/Vivaldi",
        ]
        for c in mac_candidates:
            if Path(c).is_file():
                return c
        return ""

    for name in (
        "google-chrome",
        "google-chrome-stable",
        "chromium",
        "chromium-browser",
        "brave-browser",
        "microsoft-edge",
        "vivaldi",
        "vivaldi-stable",
    ):
        found = shutil.which(name)
        if found:
            return found
    return ""


def open_peyk_window(url: str = BASE_URL) -> None:
    browser_bin = _find_app_browser()
    profile_dir = _get_chrome_profile_dir()

    if browser_bin:
        win_w, win_h, win_x, win_y, sw, sh = compute_window_geometry()
        _write_browser_window_prefs(profile_dir, win_w, win_h, win_x, win_y, sw, sh)
        cmd = [
            browser_bin,
            f"--user-data-dir={str(profile_dir)}",
            "--no-first-run",
            "--no-default-browser-check",
            f"--window-size={win_w},{win_h}",
            f"--window-position={win_x},{win_y}",
            f"--app={url}",
        ]
        if sys.platform.startswith("linux"):
            if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland":
                cmd.insert(1, "--ozone-platform-hint=auto")
                cmd.insert(2, "--enable-features=WaylandWindowDecorations")
                cmd.insert(3, "--enable-wayland-ime")
            elif os.environ.get("DISPLAY"):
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
    _ensure_stdio()
    _enable_windows_dpi_awareness()
    if "--print-geometry" in sys.argv:
        w, h, x, y, sw, sh = compute_window_geometry()
        _write_browser_window_prefs(_get_chrome_profile_dir(), w, h, x, y, sw, sh)
        print(f"{w} {h} {x} {y}")
        return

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
        log_config=None,
        use_colors=False,
        access_log=False,
    )


if __name__ == "__main__":
    main()
