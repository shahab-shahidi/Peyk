#!/usr/bin/env python3
"""
Peyk Universal Native Desktop Launcher (Linux, Windows, macOS)
- Zero browser dependency (does NOT require Chrome or Firefox to be installed)
- Renders natively & crisply on every OS and fractional display scale:
    * Linux: Native GTK4 + WebKitGTK 6.0 (native Wayland wp_fractional_scale_v1)
             with automatic silent fallback to GTK3 + WebKit2 4.1/4.0 -> browser
    * Windows: Native Edge WebView2 via pywebview (Per-Monitor V2 HiDPI)
    * macOS: Native Apple WKWebView via pywebview (Retina)
- Single-instance desktop window with real Peyk icon, centered 80% first launch,
  and automatic persistence of custom user-resized window dimensions.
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
from typing import Optional, Tuple

PORT = int(os.environ.get("PEYK_PORT", "8765"))
BASE_URL = f"http://127.0.0.1:{PORT}"
APP_ID = "io.github.shahab_shahidi.Peyk"


def _get_peyk_data_dir() -> Path:
    if os.environ.get("PEYK_DATA_DIR"):
        d = Path(os.environ["PEYK_DATA_DIR"]).expanduser()
    elif sys.platform == "win32":
        d = Path(os.environ.get("LOCALAPPDATA") or (Path.home() / "AppData" / "Local")) / "Peyk"
    elif sys.platform == "darwin":
        d = Path.home() / "Library" / "Application Support" / "Peyk"
    else:
        xdg = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))
        d = xdg / "peyk"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _ensure_stdio() -> None:
    log_file = None
    if sys.stdout is None or sys.stderr is None:
        try:
            log_dir = _get_peyk_data_dir()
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
        if hasattr(ctypes.windll.user32, "SetProcessDpiAwarenessContext"):
            if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return
    except Exception:
        pass
    try:
        import ctypes
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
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


def _cleanup_legacy_desktop_aliases() -> None:
    """Removes legacy Chromium Wayland alias .desktop files so only the single real Peyk icon appears."""
    if not sys.platform.startswith("linux"):
        return
    try:
        apps_dir = Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")) / "applications"
        stale_names = [
            "chrome-127.0.0.1__-Default.desktop",
            "chromium-127.0.0.1__-Default.desktop",
            "brave-127.0.0.1__-Default.desktop",
            "msedge-127.0.0.1__-Default.desktop",
            "vivaldi-127.0.0.1__-Default.desktop",
            f"chrome-127.0.0.1__{PORT}-Default.desktop",
            f"chromium-127.0.0.1__{PORT}-Default.desktop",
            "127.0.0.1__.desktop",
            "Peyk.desktop",
        ]
        removed = False
        for nm in stale_names:
            p = apps_dir / nm
            if p.is_file():
                p.unlink(missing_ok=True)
                removed = True
        if removed and shutil.which("update-desktop-database"):
            subprocess.Popen(["update-desktop-database", str(apps_dir)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
    # Enable GNOME Mutter center-new-windows so Peyk opens cleanly centered on GNOME Wayland
    try:
        desk_env = (os.environ.get("XDG_CURRENT_DESKTOP") or "").lower()
        if ("gnome" in desk_env or "ubuntu" in desk_env) and shutil.which("gsettings"):
            cur = subprocess.check_output(
                ["gsettings", "get", "org.gnome.mutter", "center-new-windows"],
                stderr=subprocess.DEVNULL, text=True, timeout=1.0,
            ).strip()
            if cur == "false":
                subprocess.run(
                    ["gsettings", "set", "org.gnome.mutter", "center-new-windows", "true"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.0,
                )
    except Exception:
        pass


def _read_saved_window_state() -> Optional[dict]:
    p = _get_peyk_data_dir() / "window_state.json"
    if not p.is_file():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return None


def _snap12(val: int, lo: int) -> int:
    """Snaps logical pixel size to a multiple of 12 so physical pixels are exact integers at 100/125/133/150/167/175/200% scale."""
    return max(lo, (int(val) // 12) * 12)


def _save_window_state_local(w: int, h: int, x: int, y: int, sw: int, sh: int, user_resized: bool = True) -> None:
    try:
        p = _get_peyk_data_dir() / "window_state.json"
        cur = _read_saved_window_state() or {}
        if sw >= 640 and sh >= 480:
            cur["screen_w"] = int(sw)
            cur["screen_h"] = int(sh)
        if user_resized and w >= 680 and h >= 460:
            is_max = (sw >= 640 and w >= sw - 40 and sh >= 480 and h >= sh - 50)
            if not is_max:
                if sw >= 640 and sh >= 480 and (w * h) >= 0.77 * (sw * sh):
                    sd = (0.76 * sw * sh / float(w * h)) ** 0.5
                    w = max(680, int(round(w * sd)))
                    h = max(460, int(round(h * sd)))
                cur["width"] = _snap12(int(w), 684)
                cur["height"] = _snap12(int(h), 468)
                cur["x"] = int(x)
                cur["y"] = int(y)
                cur["user_resized"] = True
        p.write_text(json.dumps(cur), encoding="utf-8")
    except Exception:
        pass


def _parse_mutter_logical_display(out: str) -> Optional[Tuple[int, int]]:
    conn_modes = {}
    for m in re.finditer(r"\(\('([^']+)',\s*'[^']*',\s*'[^']*',\s*'[^']*'\)[\s\S]*?(?=\(\('|$)", out):
        cname = m.group(1)
        block = m.group(0)
        mm = re.search(r"\('[^']+',\s*(\d+),\s*(\d+),[^)]*'is-current':\s*<true>", block)
        if mm:
            conn_modes[cname] = (int(mm.group(1)), int(mm.group(2)))

    lm_pat = re.compile(
        r"\(\s*(-?\d+),\s*(-?\d+),\s*([0-9]+(?:\.[0-9]+)?),\s*(?:uint32\s+)?(\d+),\s*(true|false),\s*\[\(\s*'([^']+)'"
    )
    chosen = None
    for lm in lm_pat.finditer(out):
        scale = float(lm.group(3))
        transform = int(lm.group(4))
        is_primary = (lm.group(5) == "true")
        cname = lm.group(6)
        if scale < 0.5 or scale > 4.0:
            scale = 1.0
        if cname in conn_modes:
            pw, ph = conn_modes[cname]
            if transform in (1, 3, 5, 7):
                pw, ph = ph, pw
            cand = (int(round(pw / scale)), int(round(ph / scale)))
            if is_primary:
                return cand
            if chosen is None:
                chosen = cand
    if chosen:
        return chosen

    m_mode = re.search(r"\('[^']+',\s*(\d+),\s*(\d+),[^)]*'is-current':\s*<true>", out)
    m_lm = re.search(r"\(\s*-?\d+,\s*-?\d+,\s*([0-9]+(?:\.[0-9]+)?),\s*(?:uint32\s+)?\d+,\s*true,", out)
    if not m_lm:
        m_lm = re.search(r"\(\s*-?\d+,\s*-?\d+,\s*([0-9]+(?:\.[0-9]+)?),\s*(?:uint32\s+)?\d+,\s*(?:true|false),", out)
    if m_mode:
        pw, ph = int(m_mode.group(1)), int(m_mode.group(2))
        sc = float(m_lm.group(1)) if m_lm else 1.0
        if sc < 0.5 or sc > 4.0:
            sc = 1.0
        return int(round(pw / sc)), int(round(ph / sc))
    return None


def _get_windows_logical_work_area() -> Tuple[int, int, int, int]:
    _enable_windows_dpi_awareness()
    try:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
            scale = 1.0
            try:
                pt = wintypes.POINT(0, 0)
                hmon = ctypes.windll.user32.MonitorFromPoint(pt, 1)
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
    return 0, 0, 1440, 840


def _get_macos_logical_work_area() -> Tuple[int, int, int, int]:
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
            stderr=subprocess.DEVNULL, text=True, timeout=2.0,
        ).strip()
        parts = [int(p.strip()) for p in out.split(",")]
        if len(parts) == 4 and parts[2] >= 640 and parts[3] >= 480:
            return parts[0], parts[1], parts[2], parts[3]
    except Exception:
        pass
    return 0, 28, 1512, 900


def _get_linux_logical_work_area() -> Tuple[int, int, int, int]:
    PANEL_RESERVE_Y = 72

    # 1. GNOME Mutter DisplayConfig (exact fractional scale 1.25/1.5/2.0 on Fedora & Ubuntu)
    try:
        out = subprocess.check_output(
            [
                "gdbus", "call", "--session",
                "--dest", "org.gnome.Mutter.DisplayConfig",
                "--object-path", "/org/gnome/Mutter/DisplayConfig",
                "--method", "org.gnome.Mutter.DisplayConfig.GetCurrentState",
            ],
            stderr=subprocess.DEVNULL, text=True, timeout=1.5,
        )
        res = _parse_mutter_logical_display(out)
        if res and res[0] >= 640 and res[1] >= 480:
            return 0, 0, res[0], max(480, res[1] - PANEL_RESERVE_Y)
    except Exception:
        pass

    # 2. ~/.config/monitors.xml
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
                    cand = (0, 0, int(round(pw / sc)), max(480, int(round(ph / sc)) - PANEL_RESERVE_Y))
                    best = cand
                    if lm.find("primary") is not None and (lm.find("primary").text or "").strip().lower() == "yes":
                        return cand
            if best and best[2] >= 640 and best[3] >= 480:
                return best
    except Exception:
        pass

    # 3. KDE Plasma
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
            sw, sh = int(round(pw / sc)), max(480, int(round(ph / sc)) - PANEL_RESERVE_Y)
            if sw >= 640 and sh >= 480:
                return 0, 0, sw, sh
    except Exception:
        pass

    # 4. wlroots / Sway / Hyprland
    try:
        out = subprocess.check_output(["wlr-randr"], stderr=subprocess.DEVNULL, text=True, timeout=1.5)
        m_mode = re.search(r"(\d+)x(\d+)\s+px,[^\n]*\(current\)", out)
        m_sc = re.search(r"Scale:\s*([0-9]+(?:\.[0-9]+)?)", out)
        if m_mode:
            pw, ph = int(m_mode.group(1)), int(m_mode.group(2))
            sc = float(m_sc.group(1)) if m_sc else 1.0
            if sc < 0.5 or sc > 4.0:
                sc = 1.0
            sw, sh = int(round(pw / sc)), max(480, int(round(ph / sc)) - PANEL_RESERVE_Y)
            if sw >= 640 and sh >= 480:
                return 0, 0, sw, sh
    except Exception:
        pass

    # 5. Saved browser screen dimensions
    saved = _read_saved_window_state()
    if saved:
        try:
            ssw = int(saved.get("screen_w") or 0)
            ssh = int(saved.get("screen_h") or 0)
            if ssw >= 640 and ssh >= 480:
                return 0, 0, ssw, ssh
        except Exception:
            pass

    # 6. X11 xrandr fallback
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
            sw, sh = int(round(pw / sc)), max(480, int(round(ph / sc)) - PANEL_RESERVE_Y)
            if sw >= 640 and sh >= 480:
                return 0, 0, sw, sh
    except Exception:
        pass

    return 0, 0, 1440, 840


def compute_window_geometry() -> Tuple[int, int, int, int, int, int]:
    """Returns (win_w, win_h, win_x, win_y, work_w, work_h) sized cleanly to 80% centered or remembered resize."""
    if sys.platform == "win32":
        wx, wy, ww, wh = _get_windows_logical_work_area()
    elif sys.platform == "darwin":
        wx, wy, ww, wh = _get_macos_logical_work_area()
    else:
        wx, wy, ww, wh = _get_linux_logical_work_area()

    if ww < wh:
        ww, wh = max(1024, wh), max(640, ww)

    saved = _read_saved_window_state()
    if saved and saved.get("user_resized"):
        try:
            sw_saved = int(saved.get("width") or 0)
            sh_saved = int(saved.get("height") or 0)
            sx_saved = int(saved.get("x") if saved.get("x") is not None else -9999)
            sy_saved = int(saved.get("y") if saved.get("y") is not None else -9999)
            if 680 <= sw_saved <= ww - 40 and 460 <= sh_saved <= wh - 50:
                area_ratio = (sw_saved * sh_saved) / float(max(1, ww * wh))
                if area_ratio >= 0.77:
                    scale_down = (0.76 / area_ratio) ** 0.5
                    sw_saved = max(680, int(round(sw_saved * scale_down)))
                    sh_saved = max(460, int(round(sh_saved * scale_down)))
                if sx_saved <= wx or sx_saved + sw_saved > wx + ww + 20:
                    sx_saved = wx + max(0, (ww - sw_saved) // 2)
                if sy_saved <= wy or sy_saved + sh_saved > wy + wh + 20:
                    sy_saved = wy + max(0, (wh - sh_saved) // 2)
                sw_saved = _snap12(sw_saved, 684)
                sh_saved = _snap12(sh_saved, 468)
                return sw_saved, sh_saved, sx_saved, sy_saved, ww, wh
        except Exception:
            pass

    w = _snap12(int(round(ww * 0.80)), 720)
    h = _snap12(int(round(wh * 0.80)), 480)
    if w > ww - 48:
        w = _snap12(ww - 48, 720)
    if h > wh - 56:
        h = _snap12(wh - 56, 480)
    if ww > 0 and wh > 0 and (w * h) >= 0.72 * (ww * wh):
        sc_safe = (0.68 * ww * wh / float(w * h)) ** 0.5
        w = _snap12(int(round(w * sc_safe)), 720)
        h = _snap12(int(round(h * sc_safe)), 480)
    x = wx + max(0, (ww - w) // 2)
    y = wy + max(0, (wh - h) // 2)
    return w, h, x, y, ww, wh


def _open_external_url_via_backend(url: str) -> None:
    try:
        req = urllib.request.Request(
            f"{BASE_URL}/api/open-url",
            data=json.dumps({"url": url}).encode("utf-8"),
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        urllib.request.urlopen(req, timeout=2.0).read()
        return
    except Exception:
        pass
    try:
        webbrowser.open(url)
    except Exception:
        pass


def _unique_download_path(suggested_name: str) -> Path:
    dl_dir = Path.home() / "Downloads"
    dl_dir.mkdir(parents=True, exist_ok=True)
    fname = Path(suggested_name or "peyk-download").name
    dest = dl_dir / fname
    stem, suf = dest.stem, dest.suffix
    n = 1
    while dest.exists():
        dest = dl_dir / f"{stem} ({n}){suf}"
        n += 1
    return dest


def _find_linux_icon_file() -> str:
    for cand in (
        "/usr/share/icons/hicolor/256x256/apps/peyk.png",
        "/usr/share/pixmaps/peyk.png",
        str(Path(__file__).resolve().parent / "static" / "icon-256.png"),
    ):
        if Path(cand).is_file():
            return cand
    return ""


# =========================================================================
# ENGINE 1 (LINUX PRIMARY): NATIVE GTK4 + WebKitGTK 6.0 (Wayland Fractional Scale!)
# =========================================================================
def _ensure_webkit_sandbox_compatible() -> None:
    """
    On Ubuntu 24.04+ (Noble) and hardened Linux kernels, AppArmor sets
    `kernel.apparmor_restrict_unprivileged_userns = 1`, which causes WebKitGTK's
    internal `bwrap` sandbox to fail with:
      `bwrap: setting up uid map: Permission denied` -> `SIGTRAP`.
    Because Peyk's WebView strictly loads only local `http://127.0.0.1` and opens
    all external links in the user's real browser, disabling the bwrap sandbox
    when unprivileged userns is restricted prevents the crash cleanly.
    """
    if os.environ.get("WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS"):
        return
    restricted = False
    try:
        p_aa = Path("/proc/sys/kernel/apparmor_restrict_unprivileged_userns")
        if p_aa.is_file() and p_aa.read_text(encoding="utf-8").strip() == "1":
            restricted = True
    except Exception:
        pass
    if not restricted:
        try:
            p_un = Path("/proc/sys/kernel/unprivileged_userns_clone")
            if p_un.is_file() and p_un.read_text(encoding="utf-8").strip() == "0":
                restricted = True
        except Exception:
            pass
    if not restricted and shutil.which("bwrap"):
        try:
            rc = subprocess.run(
                ["bwrap", "--ro-bind", "/", "/", "--unshare-user", "--uid", "0", "--", "/bin/true"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=1.2,
            ).returncode
            if rc != 0:
                restricted = True
        except Exception:
            pass
    if restricted:
        os.environ["WEBKIT_DISABLE_SANDBOX_THIS_IS_DANGEROUS"] = "1"



def _read_gpu_mode() -> str:
    """Reads user GPU rendering preference ('fast' default or 'safe' software fallback)."""
    env_m = (os.environ.get("PEYK_GPU_MODE") or "").strip().lower()
    if env_m in ("fast", "safe"):
        return env_m
    try:
        p = _get_peyk_data_dir() / "gpu_mode.txt"
        if p.is_file():
            val = p.read_text(encoding="utf-8").strip().lower()
            if val in ("fast", "safe"):
                return val
    except Exception:
        pass
    return "fast"

def _run_linux_gtk4_webkit6(url: str) -> bool:
    _ensure_webkit_sandbox_compatible()
    gpu_mode = _read_gpu_mode()
    if gpu_mode == "safe":
        os.environ.setdefault("GSK_RENDERER", "cairo")
        os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
    else:
        # Smooth 60fps OpenGL compositing (`gl` works on GTK 4.0–4.18+):
        # bypasses GTK4 Vulkan + Intel xe GuC hang without sluggish CPU rendering!
        os.environ.setdefault("GSK_RENDERER", "gl")
        if Path("/proc/driver/nvidia/version").exists() and not os.environ.get("WEBKIT_DISABLE_DMABUF_RENDERER"):
            os.environ["WEBKIT_DISABLE_DMABUF_RENDERER"] = "1"
    try:
        import gi
        gi.require_version("Gdk", "4.0")
        gi.require_version("Gtk", "4.0")
        gi.require_version("WebKit", "6.0")
        from gi.repository import Gdk, Gio, GLib, Gtk, WebKit
    except Exception:
        return False

    GLib.set_prgname("peyk")
    GLib.set_application_name("Peyk")
    data_dir = str(_get_peyk_data_dir() / "webkit-data")
    cache_dir = str(_get_peyk_data_dir() / "webkit-cache")
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(cache_dir, exist_ok=True)

    state = {"win": None, "wv": None, "overlay": None, "win_w": 1200, "win_h": 720, "sw": 1536, "sh": 864}
    app = Gtk.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def _compute_gtk4_exact_size() -> Tuple[int, int, int, int]:
        """Gets exact logical monitor size straight from GTK4/Wayland and computes true 80% (or user saved size)."""
        mon_w, mon_h = 0, 0
        try:
            disp = Gdk.Display.get_default()
            mons = disp.get_monitors() if disp is not None else None
            if mons is not None and mons.get_n_items() > 0:
                mon = mons.get_item(0)
                g = mon.get_geometry()
                if g.width >= 640 and g.height >= 480:
                    mon_w, mon_h = int(g.width), int(g.height)
        except Exception:
            pass

        if mon_w < 640 or mon_h < 480:
            w, h, _x, _y, sw, sh = compute_window_geometry()
            return _snap12(w, 720), _snap12(h, 480), sw, sh

        saved = _read_saved_window_state()
        if saved and saved.get("user_resized"):
            try:
                rw = int(saved.get("width") or 0)
                rh = int(saved.get("height") or 0)
                if 680 <= rw <= mon_w - 48 and 460 <= rh <= mon_h - 84:
                    area_ratio = (rw * rh) / float(max(1, mon_w * mon_h))
                    if area_ratio >= 0.77:
                        sd = (0.76 / area_ratio) ** 0.5
                        rw = int(round(rw * sd))
                        rh = int(round(rh * sd))
                    return _snap12(rw, 684), _snap12(rh, 468), mon_w, mon_h
            except Exception:
                pass

        # True exact 80% of logical monitor, snapped to multiple of 12 (integer physical pixels at every scale!)
        w = _snap12(int(round(mon_w * 0.80)), 720)
        h = _snap12(int(round(mon_h * 0.80)), 480)
        max_h = _snap12(max(480, mon_h - 96), 480)
        if h > max_h:
            h = max_h
        return w, h, mon_w, mon_h

    def _build_window(target_url: str) -> None:
        Gtk.Window.set_default_icon_name("peyk")
        try:
            gset = Gtk.Settings.get_default()
            if gset is not None:
                gset.set_property("gtk-hint-font-metrics", True)
        except Exception:
            pass

        win_w, win_h, sw, sh = _compute_gtk4_exact_size()
        state["win_w"], state["win_h"], state["sw"], state["sh"] = win_w, win_h, sw, sh

        # Pure native Gtk.ApplicationWindow (no custom CSS, no forced dark/light override, no manual HeaderBar)
        # -> 100% native system theme, dark/light mode, rounded corners & titlebar on Fedora & Ubuntu!
        win = Gtk.ApplicationWindow(application=app)
        win.set_title("Peyk")
        win.set_default_size(win_w, win_h)
        win.set_size_request(720, 480)

        ucm = WebKit.UserContentManager()
        try:
            session = WebKit.NetworkSession.new(data_dir, cache_dir)
            wv = WebKit.WebView(network_session=session, user_content_manager=ucm)
        except Exception:
            session = WebKit.NetworkSession.get_default()
            wv = WebKit.WebView(user_content_manager=ucm)

        wv.set_hexpand(True)
        wv.set_vexpand(True)
        wv.set_margin_top(0)
        wv.set_margin_bottom(0)
        wv.set_margin_start(0)
        wv.set_margin_end(0)

        overlay = Gtk.Overlay()
        overlay.set_child(wv)
        state["overlay"] = overlay

        settings = wv.get_settings()
        try:
            pol_cls = getattr(WebKit, "HardwareAccelerationPolicy", None)
            if pol_cls is not None:
                if gpu_mode == "safe":
                    pol_val = getattr(pol_cls, "NEVER", None)
                else:
                    pol_val = getattr(pol_cls, "ALWAYS", getattr(pol_cls, "ON_DEMAND", None))
                if pol_val is not None:
                    settings.set_hardware_acceleration_policy(pol_val)
        except Exception:
            pass
        for prop, val in (
            ("enable_javascript", True),
            ("enable_smooth_scrolling", True),
            ("enable_webgl", False),
            ("javascript_can_access_clipboard", True),
            ("javascript_can_open_windows_automatically", True),
            ("enable_developer_extras", bool(os.environ.get("PEYK_DEVTOOLS"))),
        ):
            try:
                settings.set_property(prop, val)
            except Exception:
                pass

        # Realized offscreen-overlay WebKit6 PDF exporter (100% reliable vector PDF with Save-As dialog!)
        def _export_pdf_gtk4(print_url: str, suggested_name: str) -> None:
            safe_fn = re.sub(r'[\\/:*?"<>|]+', "_", (suggested_name or "email.pdf").strip())[:100]
            if not safe_fn.lower().endswith(".pdf"):
                safe_fn += ".pdf"

            def _notify_js(ok: bool, info: str) -> None:
                js_code = f"window.__peykPdfSaved && window.__peykPdfSaved({'true' if ok else 'false'}, {json.dumps(info)});"
                try:
                    wv.evaluate_javascript(js_code, -1, None, None, None, None)
                except Exception:
                    pass

            def _cleanup_off(off_view) -> None:
                try:
                    if off_view is not None and overlay is not None:
                        overlay.remove_overlay(off_view)
                except Exception:
                    pass
                state["_pdf_wv"] = None

            def _do_print_to_uri(dest_uri: str, dest_path: str) -> None:
                if state.get("_pdf_wv") is not None:
                    _cleanup_off(state["_pdf_wv"])
                try:
                    off_wv = WebKit.WebView(network_session=session)
                except Exception:
                    off_wv = WebKit.WebView()
                off_wv.set_opacity(0.0)
                off_wv.set_can_target(False)
                off_wv.set_can_focus(False)
                overlay.add_overlay(off_wv)
                state["_pdf_wv"] = off_wv
                printed_flag = {"done": False}

                def _on_load_changed(view, event):
                    if event == WebKit.LoadEvent.FINISHED and not printed_flag["done"]:
                        printed_flag["done"] = True

                        def _trigger_print():
                            try:
                                op = WebKit.PrintOperation.new(view)
                                ps = Gtk.PrintSettings.new()
                                ps.set(Gtk.PRINT_SETTINGS_PRINTER, "Print to File")
                                ps.set(Gtk.PRINT_SETTINGS_OUTPUT_FILE_FORMAT, "pdf")
                                ps.set(Gtk.PRINT_SETTINGS_OUTPUT_URI, dest_uri)
                                op.set_print_settings(ps)
                                page_setup = Gtk.PageSetup.new()
                                try:
                                    page_setup.set_paper_size(Gtk.PaperSize.new(Gtk.PAPER_NAME_A4))
                                except Exception:
                                    pass
                                op.set_page_setup(page_setup)

                                def _verify_and_finish():
                                    _cleanup_off(view)
                                    try:
                                        p_chk = Path(dest_path)
                                        if p_chk.is_file() and p_chk.stat().st_size > 200:
                                            _notify_js(True, dest_path)
                                            return False
                                    except Exception:
                                        pass
                                    _notify_js(False, "fallback_backend")
                                    return False

                                def _on_finished(_op):
                                    GLib.timeout_add(160, _verify_and_finish)

                                def _on_failed(_op, _err):
                                    try:
                                        op2 = WebKit.PrintOperation.new(view)
                                        op2.set_print_settings(ps)
                                        op2.set_page_setup(page_setup)
                                        op2.connect("finished", lambda _o: GLib.timeout_add(160, _verify_and_finish))
                                        op2.connect("failed", lambda _o, _e2: (_cleanup_off(view), _notify_js(False, "fallback_backend")))
                                        op2.run_dialog(win)
                                    except Exception:
                                        _cleanup_off(view)
                                        _notify_js(False, "fallback_backend")

                                op.connect("finished", _on_finished)
                                op.connect("failed", _on_failed)
                                op.print_()
                            except Exception as exc:
                                _cleanup_off(view)
                                _notify_js(False, str(exc))
                            return False

                        GLib.timeout_add(450, _trigger_print)

                off_wv.connect("load-changed", _on_load_changed)
                off_wv.load_uri(print_url)

            try:
                dlg = Gtk.FileDialog()
                dlg.set_title("ذخیره PDF ایمیل / Save Email as PDF")
                dlg.set_initial_name(safe_fn)
                dl_folder = Path.home() / "Downloads"
                dl_folder.mkdir(parents=True, exist_ok=True)
                dlg.set_initial_folder(Gio.File.new_for_path(str(dl_folder)))

                def _on_save_ready(dialog, result):
                    try:
                        gfile = dialog.save_finish(result)
                        if gfile:
                            p_str = gfile.get_path() or str(_unique_download_path(safe_fn))
                            if not p_str.lower().endswith(".pdf"):
                                p_str += ".pdf"
                            _do_print_to_uri(Path(p_str).as_uri(), p_str)
                        else:
                            _notify_js(False, "cancelled")
                    except Exception as exc_dlg:
                        msg_l = str(exc_dlg).lower()
                        if "dismiss" in msg_l or "cancel" in msg_l:
                            _notify_js(False, "cancelled")
                        else:
                            dest_fb = _unique_download_path(safe_fn)
                            _do_print_to_uri(dest_fb.as_uri(), str(dest_fb))

                dlg.save(win, None, _on_save_ready)
            except Exception:
                dest = _unique_download_path(safe_fn)
                _do_print_to_uri(dest.as_uri(), str(dest))

        def _on_pdf_msg(_ucm, js_val):
            try:
                raw_s = js_val.to_string() if hasattr(js_val, "to_string") else str(js_val)
                info = json.loads(raw_s)
                p_url = str(info.get("url") or "")
                p_fn = str(info.get("filename") or "email.pdf")
                if p_url.startswith("/"):
                    p_url = BASE_URL + p_url
                if p_url.startswith(BASE_URL):
                    _export_pdf_gtk4(p_url, p_fn)
            except Exception:
                pass

        try:
            ucm.register_script_message_handler("peykPdf", None)
            ucm.connect("script-message-received::peykPdf", _on_pdf_msg)
        except Exception:
            try:
                ucm.register_script_message_handler("peykPdf")
                ucm.connect("script-message-received::peykPdf", _on_pdf_msg)
            except Exception:
                pass

        def on_download_started(_sess, download):
            def on_decide_dest(dl, suggested_name):
                dest = _unique_download_path(suggested_name)
                dl.set_destination(str(dest))
                return True
            download.connect("decide-destination", on_decide_dest)

        try:
            session.connect("download-started", on_download_started)
        except Exception:
            pass

        def on_decide_policy(_view, decision, decision_type):
            if decision_type == WebKit.PolicyDecisionType.RESPONSE:
                try:
                    resp = decision.get_response()
                    hdrs = resp.get_http_headers() if resp is not None else None
                    cd = (hdrs.get_one("Content-Disposition") or "") if hdrs is not None else ""
                    if "attachment" in cd.lower() or not decision.is_mime_type_supported():
                        decision.download()
                        return True
                except Exception:
                    pass
                return False
            if decision_type in (
                WebKit.PolicyDecisionType.NAVIGATION_ACTION,
                WebKit.PolicyDecisionType.NEW_WINDOW_ACTION,
            ):
                try:
                    uri = decision.get_navigation_action().get_request().get_uri() or ""
                    if uri.startswith(("http://", "https://")) and not uri.startswith(BASE_URL):
                        decision.ignore()
                        threading.Thread(target=_open_external_url_via_backend, args=(uri,), daemon=True).start()
                        return True
                except Exception:
                    pass
            return False

        def on_create(_view, nav_action):
            try:
                uri = nav_action.get_request().get_uri() or ""
                if uri.startswith(("http://", "https://")) and not uri.startswith(BASE_URL):
                    threading.Thread(target=_open_external_url_via_backend, args=(uri,), daemon=True).start()
            except Exception:
                pass
            return None

        wv.connect("decide-policy", on_decide_policy)
        wv.connect("create", on_create)

        key_ctrl = Gtk.EventControllerKey()
        def on_key_pressed(_ctrl, keyval, _keycode, mod):
            ctrl_held = bool(mod & Gdk.ModifierType.CONTROL_MASK)
            if keyval == Gdk.KEY_F5 or (ctrl_held and keyval in (Gdk.KEY_r, Gdk.KEY_R)):
                wv.reload()
                return True
            if ctrl_held and keyval in (Gdk.KEY_0, Gdk.KEY_KP_0):
                wv.set_zoom_level(1.0)
                return True
            if ctrl_held and keyval in (Gdk.KEY_plus, Gdk.KEY_equal, Gdk.KEY_KP_Add):
                wv.set_zoom_level(min(1.6, round(wv.get_zoom_level() + 0.1, 2)))
                return True
            if ctrl_held and keyval in (Gdk.KEY_minus, Gdk.KEY_KP_Subtract):
                wv.set_zoom_level(max(0.7, round(wv.get_zoom_level() - 0.1, 2)))
                return True
            return False
        key_ctrl.connect("key-pressed", on_key_pressed)
        win.add_controller(key_ctrl)

        def on_close_request(w_obj):
            try:
                if not w_obj.is_maximized() and not w_obj.is_fullscreen():
                    cw = int(w_obj.get_width() or 0)
                    ch = int(w_obj.get_height() or 0)
                    if cw >= 680 and ch >= 460 and (abs(cw - state["win_w"]) > 12 or abs(ch - state["win_h"]) > 12):
                        _save_window_state_local(cw, ch, 0, 0, state["sw"], state["sh"], user_resized=True)
            except Exception:
                pass
            return False
        win.connect("close-request", on_close_request)

        win.set_child(overlay)
        wv.load_uri(target_url)
        state["win"] = win
        state["wv"] = wv
        win.present()

    def _raise_gtk4_window(target_url: str = "") -> None:
        win = state.get("win")
        wv = state.get("wv")
        if win is None:
            _build_window(target_url or url)
            return
        try:
            win.set_visible(True)
        except Exception:
            pass
        try:
            if hasattr(win, "unminimize"):
                win.unminimize()
        except Exception:
            pass
        try:
            win.present()
        except Exception:
            pass
        def _present_idle():
            try:
                if state.get("win") is not None:
                    state["win"].set_visible(True)
                    if hasattr(state["win"], "unminimize"):
                        state["win"].unminimize()
                    state["win"].present()
            except Exception:
                pass
            return False
        GLib.idle_add(_present_idle)
        if target_url and "?open=" in target_url and wv is not None:
            try:
                m_oid = re.search(r"[?&]open=(\d+)", target_url)
                if m_oid:
                    eid_val = int(m_oid.group(1))
                    js_focus = f"if(typeof openEmailFromNotification==='function'){{openEmailFromNotification({eid_val});}}"
                    if hasattr(wv, "evaluate_javascript"):
                        wv.evaluate_javascript(js_focus, -1, None, None, None, None, None)
            except Exception:
                pass

    def on_activate(_app):
        _raise_gtk4_window(url)

    def on_command_line(_app, cmdline):
        args = cmdline.get_arguments()
        target_url = url
        for a in args[1:]:
            if a.startswith(("http://", "https://")):
                target_url = a
                break
        _raise_gtk4_window(target_url)
        return 0

    app.connect("activate", on_activate)
    app.connect("command-line", on_command_line)
    app.run(["peyk", url])
    return True


# =========================================================================
# ENGINE 2 (LINUX FALLBACK FOR OLDER DISTROS): NATIVE GTK3 + WebKit2 4.1 / 4.0
# =========================================================================
def _run_linux_gtk3_webkit2(url: str) -> bool:
    _ensure_webkit_sandbox_compatible()
    gpu_mode = _read_gpu_mode()
    if gpu_mode == "safe":
        os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
    elif Path("/proc/driver/nvidia/version").exists() and not os.environ.get("WEBKIT_DISABLE_DMABUF_RENDERER"):
        os.environ["WEBKIT_DISABLE_DMABUF_RENDERER"] = "1"
    try:
        import gi
        gi.require_version("Gdk", "3.0")
        gi.require_version("Gtk", "3.0")
        loaded_wk = False
        for wk_ver in ("4.1", "4.0"):
            try:
                gi.require_version("WebKit2", wk_ver)
                loaded_wk = True
                break
            except Exception:
                continue
        if not loaded_wk:
            return False
        from gi.repository import Gdk, Gio, GLib, Gtk, WebKit2
    except Exception:
        return False

    GLib.set_prgname("peyk")
    GLib.set_application_name("Peyk")
    win_w, win_h, win_x, win_y, sw, sh = compute_window_geometry()
    data_dir = str(_get_peyk_data_dir() / "webkit-data")
    cache_dir = str(_get_peyk_data_dir() / "webkit-cache")
    os.makedirs(data_dir, exist_ok=True)
    os.makedirs(cache_dir, exist_ok=True)

    state = {"win": None, "wv": None}
    app = Gtk.Application(application_id=APP_ID, flags=Gio.ApplicationFlags.HANDLES_COMMAND_LINE)

    def _build_window(target_url: str) -> None:
        win = Gtk.ApplicationWindow(application=app)
        win.set_title("Peyk")
        win.set_default_size(win_w, win_h)
        win.set_size_request(720, 480)
        win.set_position(Gtk.WindowPosition.CENTER)
        ico = _find_linux_icon_file()
        if ico:
            try:
                win.set_icon_from_file(ico)
            except Exception:
                win.set_icon_name("peyk")
        else:
            win.set_icon_name("peyk")

        ucm3 = WebKit2.UserContentManager()
        try:
            dm = WebKit2.WebsiteDataManager(base_data_directory=data_dir, base_cache_directory=cache_dir)
            ctx = WebKit2.WebContext.new_with_website_data_manager(dm)
            wv = WebKit2.WebView.new_with_user_content_manager(ucm3)
        except Exception:
            ctx = WebKit2.WebContext.get_default()
            wv = WebKit2.WebView.new_with_user_content_manager(ucm3)

        def _on_pdf_msg3(_ucm, js_res):
            try:
                jval = js_res.get_js_value()
                info = json.loads(jval.to_string())
                p_url = str(info.get("url") or "")
                p_fn = re.sub(r'[\\/:*?"<>|]+', '_', str(info.get("filename") or "email.pdf"))[:100]
                if not p_fn.lower().endswith(".pdf"):
                    p_fn += ".pdf"
                if p_url.startswith("/"):
                    p_url = BASE_URL + p_url
                if not p_url.startswith(BASE_URL):
                    return
                dlg = Gtk.FileChooserDialog(
                    title="ذخیره PDF ایمیل / Save Email as PDF",
                    parent=win,
                    action=Gtk.FileChooserAction.SAVE,
                )
                dlg.add_buttons(Gtk.STOCK_CANCEL, Gtk.ResponseType.CANCEL, Gtk.STOCK_SAVE, Gtk.ResponseType.OK)
                dlg.set_do_overwrite_confirmation(True)
                dlg.set_current_folder(str(Path.home() / "Downloads"))
                dlg.set_current_name(p_fn)
                resp = dlg.run()
                chosen = dlg.get_filename() if resp == Gtk.ResponseType.OK else None
                dlg.destroy()
                if not chosen:
                    wv.run_javascript("window.__peykPdfSaved && window.__peykPdfSaved(false, 'cancelled');", None, None)
                    return
                if not chosen.lower().endswith(".pdf"):
                    chosen += ".pdf"
                off_wv = WebKit2.WebView()
                state["_pdf_wv"] = off_wv
                def _on_lc3(view, ev):
                    if ev == WebKit2.LoadEvent.FINISHED:
                        def _go3():
                            op = WebKit2.PrintOperation.new(view)
                            ps = Gtk.PrintSettings.new()
                            ps.set(Gtk.PRINT_SETTINGS_PRINTER, "Print to File")
                            ps.set(Gtk.PRINT_SETTINGS_OUTPUT_FILE_FORMAT, "pdf")
                            ps.set(Gtk.PRINT_SETTINGS_OUTPUT_URI, Path(chosen).as_uri())
                            op.set_print_settings(ps)
                            op.connect("finished", lambda _o: wv.run_javascript(f"window.__peykPdfSaved && window.__peykPdfSaved(true, {json.dumps(chosen)});", None, None))
                            op.print_()
                            return False
                        GLib.timeout_add(350, _go3)
                off_wv.connect("load-changed", _on_lc3)
                off_wv.load_uri(p_url)
            except Exception:
                pass

        try:
            ucm3.register_script_message_handler("peykPdf")
            ucm3.connect("script-message-received::peykPdf", _on_pdf_msg3)
        except Exception:
            pass

        settings = wv.get_settings()
        try:
            pol_cls3 = getattr(WebKit2, "HardwareAccelerationPolicy", None)
            if pol_cls3 is not None:
                pol_val3 = (
                    getattr(pol_cls3, "NEVER", None)
                    if gpu_mode == "safe"
                    else getattr(pol_cls3, "ON_DEMAND", getattr(pol_cls3, "ALWAYS", None))
                )
                if pol_val3 is not None:
                    settings.set_hardware_acceleration_policy(pol_val3)
        except Exception:
            pass
        for prop, val in (
            ("enable_javascript", True),
            ("enable_smooth_scrolling", True),
            ("enable_webgl", False),
            ("javascript_can_access_clipboard", True),
            ("javascript_can_open_windows_automatically", True),
            ("enable_developer_extras", bool(os.environ.get("PEYK_DEVTOOLS"))),
        ):
            try:
                settings.set_property(prop, val)
            except Exception:
                pass

        def on_download_started(_ctx, download):
            def on_decide_dest(dl, suggested_name):
                dest = _unique_download_path(suggested_name)
                dl.set_destination(dest.as_uri())
                return True
            download.connect("decide-destination", on_decide_dest)

        try:
            ctx.connect("download-started", on_download_started)
        except Exception:
            pass

        def on_decide_policy(_view, decision, decision_type):
            if decision_type == WebKit2.PolicyDecisionType.RESPONSE:
                try:
                    resp = decision.get_response()
                    hdrs = resp.get_http_headers() if resp is not None else None
                    cd = (hdrs.get_one("Content-Disposition") or "") if hdrs is not None else ""
                    if "attachment" in cd.lower() or not decision.is_mime_type_supported():
                        decision.download()
                        return True
                except Exception:
                    pass
                return False
            if decision_type in (
                WebKit2.PolicyDecisionType.NAVIGATION_ACTION,
                WebKit2.PolicyDecisionType.NEW_WINDOW_ACTION,
            ):
                try:
                    uri = decision.get_navigation_action().get_request().get_uri() or ""
                    if uri.startswith(("http://", "https://")) and not uri.startswith(BASE_URL):
                        decision.ignore()
                        threading.Thread(target=_open_external_url_via_backend, args=(uri,), daemon=True).start()
                        return True
                except Exception:
                    pass
            return False

        def on_create(_view, nav_action):
            try:
                uri = nav_action.get_request().get_uri() or ""
                if uri.startswith(("http://", "https://")) and not uri.startswith(BASE_URL):
                    threading.Thread(target=_open_external_url_via_backend, args=(uri,), daemon=True).start()
            except Exception:
                pass
            return None

        wv.connect("decide-policy", on_decide_policy)
        wv.connect("create", on_create)

        def on_delete_event(w_obj, _ev):
            try:
                cw, ch = w_obj.get_size()
                cx, cy = w_obj.get_position()
                if cw >= 680 and ch >= 460 and (abs(cw - win_w) > 12 or abs(ch - win_h) > 12):
                    _save_window_state_local(cw, ch, cx, cy, sw, sh, user_resized=True)
            except Exception:
                pass
            return False
        win.connect("delete-event", on_delete_event)

        win.add(wv)
        wv.load_uri(target_url)
        win.show_all()
        state["win"] = win
        state["wv"] = wv
        win.present()

    def _raise_gtk3_window(target_url: str = "") -> None:
        win = state.get("win")
        wv = state.get("wv")
        if win is None:
            _build_window(target_url or url)
            return
        try:
            win.show_all()
            win.deiconify()
            win.present()
        except Exception:
            pass
        if target_url and "?open=" in target_url and wv is not None:
            try:
                m_oid = re.search(r"[?&]open=(\d+)", target_url)
                if m_oid:
                    eid_val = int(m_oid.group(1))
                    js_focus = f"if(typeof openEmailFromNotification==='function'){{openEmailFromNotification({eid_val});}}"
                    if hasattr(wv, "run_javascript"):
                        wv.run_javascript(js_focus, None, None, None)
            except Exception:
                pass

    def on_activate(_app):
        _raise_gtk3_window(url)

    def on_command_line(_app, cmdline):
        args = cmdline.get_arguments()
        target_url = url
        for a in args[1:]:
            if a.startswith(("http://", "https://")):
                target_url = a
                break
        _raise_gtk3_window(target_url)
        return 0

    app.connect("activate", on_activate)
    app.connect("command-line", on_command_line)
    app.run(["peyk", url])
    return True


# =========================================================================
# ENGINE 3 (WINDOWS Edge WebView2 & macOS WKWebView): pywebview
# =========================================================================
def _run_pywebview_window(url: str) -> bool:
    try:
        import webview
    except Exception:
        return False

    win_w, win_h, win_x, win_y, sw, sh = compute_window_geometry()
    storage_dir = str(_get_peyk_data_dir() / "webview-profile")
    os.makedirs(storage_dir, exist_ok=True)

    window = webview.create_window(
        "Peyk",
        url=url,
        width=win_w,
        height=win_h,
        x=win_x,
        y=win_y,
        min_size=(720, 480),
        resizable=True,
    )

    def _on_closing():
        try:
            cw = int(getattr(window, "width", 0) or 0)
            ch = int(getattr(window, "height", 0) or 0)
            cx = int(getattr(window, "x", 0) or 0)
            cy = int(getattr(window, "y", 0) or 0)
            if cw >= 680 and ch >= 460 and (abs(cw - win_w) > 12 or abs(ch - win_h) > 12):
                _save_window_state_local(cw, ch, cx, cy, sw, sh, user_resized=True)
        except Exception:
            pass

    try:
        window.events.closing += _on_closing
    except Exception:
        pass

    gui_backend = None
    if sys.platform == "win32":
        gui_backend = "edgechromium"
    elif sys.platform == "darwin":
        gui_backend = "cocoa"

    try:
        webview.start(
            gui=gui_backend,
            private_mode=False,
            storage_path=storage_dir,
            debug=bool(os.environ.get("PEYK_DEVTOOLS")),
        )
        return True
    except Exception:
        try:
            webview.start(private_mode=False, storage_path=storage_dir)
            return True
        except Exception:
            return False


# =========================================================================
# EMERGENCY SILENT FALLBACK (ONLY if OS native WebView is missing)
# =========================================================================
def _find_app_browser() -> str:
    if sys.platform == "win32":
        candidates = [
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
            Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Google/Chrome/Application/chrome.exe",
            Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
        ]
        for c in candidates:
            if c.is_file():
                return str(c)
        return ""
    if sys.platform == "darwin":
        for c in (
            "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
            "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
            "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
        ):
            if Path(c).is_file():
                return c
        return ""
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "brave-browser", "microsoft-edge"):
        found = shutil.which(name)
        if found:
            return found
    return ""


def _open_browser_fallback(url: str) -> None:
    browser_bin = _find_app_browser()
    if browser_bin:
        win_w, win_h, win_x, win_y, _sw, _sh = compute_window_geometry()
        prof = str(_get_peyk_data_dir() / "browser-profile")
        os.makedirs(prof, exist_ok=True)
        cmd = [
            browser_bin,
            f"--user-data-dir={prof}",
            "--no-first-run",
            "--no-default-browser-check",
            f"--window-size={win_w},{win_h}",
            f"--window-position={win_x},{win_y}",
            f"--app={url}",
        ]
        if sys.platform.startswith("linux"):
            if os.environ.get("WAYLAND_DISPLAY") or os.environ.get("XDG_SESSION_TYPE") == "wayland":
                cmd.insert(1, "--ozone-platform=wayland")
                cmd.insert(2, "--enable-features=WaylandWindowDecorations,WaylandPerSurfaceScale,WaylandUiScale")
                cmd.insert(3, "--enable-wayland-ime")
        try:
            kwargs = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL}
            if sys.platform == "win32":
                kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(cmd, **kwargs)
            return
        except Exception:
            pass
    webbrowser.open(url)


def launch_native_window(url: str = BASE_URL) -> None:
    """
    Launches Peyk's universal native desktop window (blocking until closed).
    Order:
      - Linux: GTK4+WebKit6 -> GTK3+WebKit2 -> system python3 GTK helper (for AppImage) -> pywebview -> browser fallback
      - Windows/macOS: pywebview (Edge WebView2 / WKWebView) -> browser fallback
    """
    _cleanup_legacy_desktop_aliases()

    if sys.platform.startswith("linux"):
        if _run_linux_gtk4_webkit6(url):
            return
        if _run_linux_gtk3_webkit2(url):
            return
        # If running inside a frozen PyInstaller AppImage without bundled gi, delegate to system python3 if it has gi
        if getattr(sys, "frozen", False) and Path("/usr/bin/python3").is_file():
            helper = Path(__file__).resolve().parent / "peyk_launcher.py"
            if helper.is_file():
                try:
                    rc = subprocess.run(["/usr/bin/python3", str(helper), "--window-only", url]).returncode
                    if rc == 0:
                        return
                except Exception:
                    pass
        if _run_pywebview_window(url):
            return
        _open_browser_fallback(url)
        return

    # Windows & macOS: native Edge WebView2 / Apple WKWebView via pywebview
    if _run_pywebview_window(url):
        return
    _open_browser_fallback(url)


def _start_uvicorn_server() -> None:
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


def _wait_for_server_ready(max_wait_sec: float = 12.0) -> bool:
    deadline = time.time() + max_wait_sec
    while time.time() < deadline:
        if _health_ok(timeout=0.4):
            return True
        time.sleep(0.15)
    return _health_ok(timeout=0.5)


def main() -> None:
    _ensure_stdio()
    _enable_windows_dpi_awareness()

    if "--print-geometry" in sys.argv:
        _cleanup_legacy_desktop_aliases()
        w, h, x, y, _sw, _sh = compute_window_geometry()
        print(f"{w} {h} {x} {y}")
        return

    if "--window-only" in sys.argv:
        idx = sys.argv.index("--window-only")
        url_arg = sys.argv[idx + 1] if idx + 1 < len(sys.argv) and sys.argv[idx + 1].startswith(("http://", "https://")) else BASE_URL
        launch_native_window(url_arg)
        return

    daemon_only = "--daemon" in sys.argv
    open_email = os.environ.get("PEYK_OPEN_EMAIL_ID", "").strip()
    target_url = f"{BASE_URL}/?open={open_email}" if open_email else BASE_URL

    if daemon_only:
        if _health_ok():
            return
        _start_uvicorn_server()
        return

    # If server is already running (e.g. background daemon), just open/activate the native window!
    if _health_ok():
        launch_native_window(target_url)
        return

    # Start Uvicorn in a background daemon thread so the native GUI runs cleanly on the MAIN thread
    # (strictly required by macOS Cocoa WKWebView, Windows STA WebView2, and GTK4/GTK3!)
    server_thread = threading.Thread(target=_start_uvicorn_server, daemon=True, name="peyk-uvicorn")
    server_thread.start()
    _wait_for_server_ready(12.0)

    launch_native_window(target_url)


if __name__ == "__main__":
    main()
