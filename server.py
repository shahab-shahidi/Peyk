import asyncio
import base64
import email
import email.utils
import imaplib
import json
import mimetypes
import ctypes
import html as html_mod
import http.client
import math
import os
import struct
import wave
import re
import select
import socket
import shutil
import smtplib
import sqlite3
import ssl
import subprocess
import sys
import webbrowser
import threading
import time
import hashlib
import secrets
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed
from contextlib import asynccontextmanager
from datetime import date, datetime, time as dt_time, timedelta, timezone
try:
    from zoneinfo import ZoneInfo
except Exception:
    ZoneInfo = None
from email.header import decode_header, make_header
from email.message import EmailMessage
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import traceback
from fastapi import FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

# Prevent imaplib from choking on large Gmail responses
imaplib._MAXLINE = 10_000_000

IS_FROZEN = bool(getattr(sys, "frozen", False))
if IS_FROZEN and hasattr(sys, "_MEIPASS"):
    BUNDLE_DIR = Path(sys._MEIPASS)
    APP_DIR = Path(sys.executable).resolve().parent
else:
    BUNDLE_DIR = Path(__file__).resolve().parent
    APP_DIR = BUNDLE_DIR

if os.environ.get("PEYK_DATA_DIR"):
    DATA_DIR = Path(os.environ["PEYK_DATA_DIR"]).expanduser()
elif sys.platform == "win32":
    _win_base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
    DATA_DIR = Path(_win_base) / "Peyk"
elif sys.platform == "darwin":
    DATA_DIR = Path.home() / "Library" / "Application Support" / "Peyk"
elif (not IS_FROZEN) and os.access(APP_DIR, os.W_OK) and not str(APP_DIR).startswith(("/opt/", "/usr/", "/app/", "/tmp/.mount_")):
    DATA_DIR = APP_DIR / "data"
else:
    _xdg_data = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    DATA_DIR = Path(_xdg_data) / "peyk"

DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = DATA_DIR / "peyk.db"
ATTACH_CACHE_DIR = DATA_DIR / "attachments_cache"
ATTACH_CACHE_DIR.mkdir(parents=True, exist_ok=True)
APP_BUILD = "1.0.0"
if not DB_PATH.exists():
    _legacy_db = Path.home() / "Peyk" / "data" / "peyk.db"
    if _legacy_db.exists() and _legacy_db.resolve() != DB_PATH.resolve():
        try:
            shutil.copy2(_legacy_db, DB_PATH)
        except Exception:
            pass
STATIC_DIR = BUNDLE_DIR / "static"

ACCOUNT_LOCKS_GUARD = threading.Lock()
ACCOUNT_LOCKS: Dict[int, threading.Lock] = {}
ARCHIVE_BACKFILL_GUARD = threading.Lock()
ARCHIVE_BACKFILL_ACTIVE: set = set()

# Real-time IMAP IDLE Watchers & Server-Sent Events (SSE) Hub
IDLE_WATCHERS_LOCK = threading.Lock()
IDLE_WATCHERS: Dict[int, threading.Event] = {}
IDLE_CONNECTED_ACCOUNTS: set = set()

SSE_LOCK = threading.Lock()
SSE_SUBSCRIBERS: List[Tuple[asyncio.AbstractEventLoop, asyncio.Queue]] = []

GAPGPT_DEFAULT_BASE_URL = "https://api.gapgpt.ir/v1"
GAPGPT_DEFAULT_MODEL = "gpt-6.2-sol"

AI_PROVIDERS_CATALOG: Dict[str, Dict[str, Any]] = {
    "ollama": {
        "name": "Ollama",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "qwen2.5:7b",
        "api_format": "ollama",
        "requires_key": False,
        "key_url": "https://ollama.com/download",
        "key_placeholder": "نیازی به کلید ندارد (اجرای محلی رایگان)",
        "models": [
            "qwen2.5:7b",
            "qwen2.5:3b",
            "qwen3:8b",
            "qwen3:4b",
            "gemma3:4b",
            "gemma3:12b",
            "gemma2:9b",
            "deepseek-r1:8b",
            "llama3.2:3b",
            "mistral:7b",
        ],
    },
    "gemini": {
        "name": "Google Gemini",
        "base_url": "https://generativelanguage.googleapis.com/v1beta",
        "default_model": "gemini-2.5-flash",
        "api_format": "gemini",
        "requires_key": True,
        "key_url": "https://aistudio.google.com/apikey",
        "key_placeholder": "AIzaSy...",
        "models": [
            "gemini-2.5-flash",
            "gemini-2.5-flash-lite",
            "gemini-2.5-pro",
            "gemma-3-27b-it",
            "gemma-3-12b-it",
            "gemini-flash-latest",
        ],
    },
    "openrouter": {
        "name": "OpenRouter",
        "base_url": "https://openrouter.ai/api/v1",
        "default_model": "google/gemma-3-27b-it:free",
        "api_format": "openai",
        "requires_key": True,
        "key_url": "https://openrouter.ai/keys",
        "key_placeholder": "sk-or-v1-...",
        "models": [
            "google/gemma-3-27b-it:free",
            "qwen/qwen3-235b-a22b:free",
            "qwen/qwen-2.5-72b-instruct:free",
            "deepseek/deepseek-r1:free",
            "deepseek/deepseek-chat-v3-0324:free",
            "meta-llama/llama-3.3-70b-instruct:free",
        ],
    },
    "groq": {
        "name": "Groq",
        "base_url": "https://api.groq.com/openai/v1",
        "default_model": "openai/gpt-oss-120b",
        "api_format": "openai",
        "requires_key": True,
        "key_url": "https://console.groq.com/keys",
        "key_placeholder": "gsk_...",
        "models": [
            "openai/gpt-oss-120b",
            "openai/gpt-oss-20b",
            "qwen/qwen3.8-27b",
            "meta-models/muse-spark-open",
        ],
    },
    "deepseek": {
        "name": "DeepSeek",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-chat",
        "api_format": "openai",
        "requires_key": True,
        "key_url": "https://platform.deepseek.com/api_keys",
        "key_placeholder": "sk-...",
        "models": [
            "deepseek-chat",
            "deepseek-reasoner",
        ],
    },
    "openai": {
        "name": "ChatGPT (OpenAI)",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-5.2",
        "api_format": "openai",
        "requires_key": True,
        "key_url": "https://platform.openai.com/api-keys",
        "key_placeholder": "sk-proj-...",
        "models": [
            "gpt-5.2",
            "gpt-5.2-mini",
            "gpt-5",
            "gpt-4.1",
            "gpt-4.1-mini",
            "gpt-4o",
            "gpt-4o-mini",
            "o4-mini",
        ],
    },
    "claude": {
        "name": "Anthropic Claude",
        "base_url": "https://api.anthropic.com/v1",
        "default_model": "claude-sonnet-4-5",
        "api_format": "anthropic",
        "requires_key": True,
        "key_url": "https://console.anthropic.com/settings/keys",
        "key_placeholder": "sk-ant-api03-...",
        "models": [
            "claude-sonnet-4-5",
            "claude-opus-4-5",
            "claude-haiku-4-5",
            "claude-opus-4-1",
            "claude-3-7-sonnet-latest",
        ],
    },
    "gapgpt": {
        "name": "GapGPT",
        "base_url": "https://api.gapgpt.ir/v1",
        "default_model": "gpt-6.2-sol",
        "api_format": "openai",
        "requires_key": True,
        "key_url": "https://gapgpt.ir",
        "key_placeholder": "sk-...",
        "models": [
            "gpt-6.2-sol",
            "gpt-6.3-astra",
            "gpt-6.1-terra",
            "gpt-6-luna",
            "gpt-5.4",
            "gpt-5.2",
            "gemini-2.5-pro",
            "claude-sonnet-4-5",
        ],
    },
}

LANG_ENGLISH_NAMES: Dict[str, str] = {
    "fa": "Persian (Farsi)",
    "en": "English",
    "ar": "Arabic",
    "ja": "Japanese",
    "zh": "Simplified Chinese",
    "hi": "Hindi",
    "it": "Italian",
    "fr": "French",
    "pt": "Portuguese",
    "es": "Spanish",
    "de": "German",
    "ru": "Russian",
    "eo": "Esperanto",
    "ko": "Korean",
    "tr": "Turkish",
}

OAUTH_STATES: Dict[str, Dict[str, Any]] = {}
OAUTH_STATES_LOCK = threading.Lock()
GOOGLE_OAUTH_SCOPES = (
    "https://mail.google.com/ "
    "https://www.googleapis.com/auth/calendar "
    "https://www.googleapis.com/auth/userinfo.email "
    "https://www.googleapis.com/auth/userinfo.profile"
)


def broadcast_sse_event(event_type: str, payload: Dict[str, Any]) -> None:
    msg = json.dumps({"type": event_type, **payload}, ensure_ascii=False)
    with SSE_LOCK:
        dead = []
        for loop, q in SSE_SUBSCRIBERS:
            try:
                loop.call_soon_threadsafe(q.put_nowait, msg)
            except Exception:
                dead.append((loop, q))
        for item in dead:
            if item in SSE_SUBSCRIBERS:
                SSE_SUBSCRIBERS.remove(item)


NOTIF_ICON_DIR = DATA_DIR / "notif_icons"
NOTIF_ICON_DIR.mkdir(parents=True, exist_ok=True)
NOTIF_SOUND_DIR = DATA_DIR / "notif_sounds"
NOTIF_SOUND_DIR.mkdir(parents=True, exist_ok=True)
_NOTIFY_SUPPORTS_ACTIONS: Optional[bool] = None


DEFAULT_BRAND_BY_LANG: Dict[str, str] = {
    "fa": "پیک",
    "ar": "بيك",
    "ru": "Пейк",
    "eo": "Peyk",
    "en": "Peyk",
}

BRAND_TEMPLATE_BY_LANG: Dict[str, str] = {
    "fa": "نامه‌های {name}",
    "en": "{name} Mails",
    "ar": "رسائل {name}",
    "ru": "Почта {name}",
    "eo": "Poŝto de {name}",
    "fr": "Courriels de {name}",
    "es": "Correos de {name}",
    "it": "Email di {name}",
    "pt": "E-mails de {name}",
    "de": "{name} Mails",
    "tr": "{name} Posta",
    "ja": "{name}のメール",
    "zh": "{name}的邮件",
    "ko": "{name} 메일",
    "hi": "{name} मेल",
}


def format_brand_name(lang: str = "en", owner_name: str = "", owner_en: str = "") -> str:
    """Formats the personalized app name in the chosen UI language using a single name field."""
    lg = (lang or "en").strip().lower()
    raw = (owner_name or owner_en or "").strip()
    if not raw:
        return DEFAULT_BRAND_BY_LANG.get(lg, "Peyk")
    low = raw.lower()
    if lg == "fa" and raw.startswith("نامه‌های"):
        return raw
    if lg == "en" and (low.endswith("mail") or low.endswith("mails")):
        return raw
    if lg == "ru" and low.startswith("почта "):
        return raw
    if lg == "eo" and low.startswith("poŝto "):
        return raw
    tpl = BRAND_TEMPLATE_BY_LANG.get(lg, "{name} Mails")
    return tpl.format(name=raw)


def get_brand_from_db(conn: Optional[sqlite3.Connection] = None, lang: Optional[str] = None) -> Tuple[str, str, str, str]:
    """Returns (brand_name_for_lang, ui_lang, owner_name, owner_name)."""
    own_conn = conn is None
    if own_conn:
        conn = get_db()
    try:
        ui_lang = lang or get_setting(conn, "ui_lang", "en") or "en"
        owner = (
            get_setting(conn, "owner_name", "")
            or (get_setting(conn, "owner_name_fa", "") if ui_lang == "fa" else get_setting(conn, "owner_name_en", ""))
            or get_setting(conn, "owner_name_en", "")
            or get_setting(conn, "owner_name_fa", "")
        ).strip()
        return format_brand_name(ui_lang, owner), ui_lang, owner, owner
    finally:
        if own_conn:
            conn.close()


def sync_desktop_launcher_brand(ui_lang: str, owner_name: str) -> None:
    """
    Intentionally does NOT create or overwrite ~/.local/share/applications/peyk.desktop at runtime.
    Mutating a .desktop file or running update-desktop-database while the window is open causes
    GNOME Shell / Dash-to-Dock to reload ShellAppSystem and spawn a duplicate taskbar icon.
    The system /usr/share/applications/peyk.desktop (StartupWMClass=Peyk) remains the single canonical entry.
    """
    return


def _synthesize_chime_wav(sound_id: str) -> Optional[str]:
    """
    Synthesizes warm, studio-quality polyphonic notification chimes in pure Python (no external deps).
    Supported: crystal, piano, droplet.
    """
    if sound_id not in ("crystal", "piano", "droplet"):
        return None
    wav_path = NOTIF_SOUND_DIR / f"chime_{sound_id}_v18.wav"
    if wav_path.exists():
        return str(wav_path)

    sample_rate = 44100
    if sound_id == "crystal":
        # Sparkling ascending major-9th crystal bell arpeggio
        notes = [
            (0.00, 0.34, 783.99, 0.24, 9.0),   # G5
            (0.08, 0.38, 1046.50, 0.26, 8.2),  # C6
            (0.16, 0.44, 1318.51, 0.26, 7.5),  # E6
            (0.24, 0.56, 1567.98, 0.28, 6.2),  # G6
        ]
        duration = 0.85
    elif sound_id == "piano":
        # Warm velvet modern chord chime
        notes = [
            (0.00, 0.48, 523.25, 0.20, 5.8),   # C5
            (0.00, 0.48, 659.25, 0.17, 6.0),   # E5
            (0.09, 0.55, 783.99, 0.22, 5.2),   # G5
            (0.18, 0.62, 1174.66, 0.20, 4.8),  # D6
        ]
        duration = 0.85
    else:
        # Soft upbeat water-droplet marimba pop
        notes = [
            (0.00, 0.22, 698.46, 0.26, 14.0),  # F5
            (0.10, 0.36, 1046.50, 0.28, 10.0), # C6
        ]
        duration = 0.52

    total_samples = int(sample_rate * duration)
    buf = [0.0] * total_samples
    two_pi = 2.0 * math.pi

    for start_t, note_dur, freq, amp, decay in notes:
        s0 = int(start_t * sample_rate)
        n_len = min(total_samples - s0, int(note_dur * sample_rate))
        attack_len = max(1, int(0.008 * sample_rate))
        for k in range(n_len):
            t = k / sample_rate
            attack = min(1.0, k / attack_len)
            env = attack * math.exp(-decay * t)
            # Fundamental + gentle 2nd & 3rd shimmer overtones
            val = (
                math.sin(two_pi * freq * t)
                + 0.28 * math.sin(two_pi * (freq * 2.0) * t) * math.exp(-4.0 * t)
                + 0.10 * math.sin(two_pi * (freq * 3.0) * t) * math.exp(-7.0 * t)
            )
            buf[s0 + k] += amp * env * val

    try:
        with wave.open(str(wav_path), "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(sample_rate)
            pcm = bytearray()
            for sample in buf:
                clamped = max(-0.92, min(0.92, sample))
                pcm += struct.pack("<h", int(clamped * 32767))
            wf.writeframes(pcm)
        return str(wav_path)
    except Exception:
        return None


def play_notification_sound(sound_id: str = "crystal") -> None:
    """Cross-platform async notification chime: PipeWire/PulseAudio/ALSA (Linux), afplay (macOS), winsound (Windows)."""
    if not sound_id or sound_id == "none":
        return
    wav_path = _synthesize_chime_wav(sound_id)
    if not wav_path:
        return
    try:
        if sys.platform == "win32":
            import winsound
            winsound.PlaySound(wav_path, winsound.SND_FILENAME | winsound.SND_ASYNC)
        elif sys.platform == "darwin" and shutil.which("afplay"):
            subprocess.Popen(["afplay", wav_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("pw-play"):
            subprocess.Popen(["pw-play", wav_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("paplay"):
            subprocess.Popen(["paplay", wav_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("aplay"):
            subprocess.Popen(["aplay", "-q", wav_path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


def _hex_to_rgb_tuple(hex_color: str) -> Tuple[int, int, int]:
    h = (hex_color or "#344966").strip().lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    except Exception:
        return 52, 73, 102


def _tint_hex(hex_color: str, factor: float) -> str:
    r, g, b = _hex_to_rgb_tuple(hex_color)
    if factor >= 1.0:
        mix = min(1.0, factor - 1.0)
        r = int(r + (255 - r) * mix)
        g = int(g + (255 - g) * mix)
        b = int(b + (255 - b) * mix)
    else:
        r = int(r * factor)
        g = int(g * factor)
        b = int(b * factor)
    return f"#{max(0, min(255, r)):02x}{max(0, min(255, g)):02x}{max(0, min(255, b)):02x}"


def _to_fa_digits(val: Any) -> str:
    return re.sub(r"\d", lambda m: "۰۱۲۳۴۵۶۷۸۹"[int(m.group(0))], str(val))


def generate_notification_icon(accent_color: str = "#344966", badge_text: str = "") -> str:
    """
    Generates an exciting, glossy 3D sparkle SVG icon tinted to the account's accent color
    with a floating white envelope, golden sparkles, and vibrant unread badge.
    """
    base = (accent_color or "#344966").strip()
    if not re.match(r"^#[0-9a-fA-F]{6}$", base):
        base = "#344966"
    top_c = _tint_hex(base, 1.30)
    deep_c = _tint_hex(base, 0.62)
    flap_stroke = _tint_hex(base, 0.80)
    clean_badge = re.sub(r"[^0-9۰-۹A-Za-z\u0600-\u06FF+]", "", (badge_text or "").strip())[:2]
    safe_key = f"v18_{base.lstrip('#')}_{clean_badge or 'dot'}"
    safe_key = re.sub(r"[^a-zA-Z0-9_]", lambda m: f"u{ord(m.group(0)):x}", safe_key)
    icon_file = NOTIF_ICON_DIR / f"mail_{safe_key}.svg"

    if clean_badge:
        badge_svg = (
            '<circle cx="101" cy="27" r="18" fill="#f43f5e" stroke="#ffffff" stroke-width="4.5"/>'
            '<text x="101" y="33" text-anchor="middle" fill="#ffffff" '
            'font-family="Vazirmatn, Inter, sans-serif" font-size="16" font-weight="800">'
            + html_mod.escape(clean_badge)
            + "</text>"
        )
    else:
        badge_svg = (
            '<circle cx="102" cy="26" r="15" fill="#f43f5e" stroke="#ffffff" stroke-width="4.5"/>'
            '<circle cx="98" cy="22" r="3.8" fill="#ffffff" opacity="0.7"/>'
        )

    svg = (
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 128 128" width="128" height="128">\n'
        "  <defs>\n"
        '    <linearGradient id="bg" x1="0" y1="0" x2="1" y2="1">\n'
        f'      <stop offset="0%" stop-color="{top_c}"/>\n'
        f'      <stop offset="100%" stop-color="{base}"/>\n'
        "    </linearGradient>\n"
        '    <radialGradient id="halo" cx="50%" cy="35%" r="60%">\n'
        '      <stop offset="0%" stop-color="#ffffff" stop-opacity="0.55"/>\n'
        '      <stop offset="100%" stop-color="#ffffff" stop-opacity="0"/>\n'
        "    </radialGradient>\n"
        '    <linearGradient id="env" x1="0" y1="0" x2="0" y2="1">\n'
        '      <stop offset="0%" stop-color="#ffffff"/>\n'
        '      <stop offset="100%" stop-color="#eaf1fb"/>\n'
        "    </linearGradient>\n"
        '    <linearGradient id="sheet" x1="0" y1="0" x2="0" y2="1">\n'
        '      <stop offset="0%" stop-color="#ffffff"/>\n'
        '      <stop offset="100%" stop-color="#dbe7f9"/>\n'
        "    </linearGradient>\n"
        "  </defs>\n"
        f'  <rect x="10" y="18" width="108" height="100" rx="28" fill="{deep_c}"/>\n'
        '  <rect x="10" y="10" width="108" height="100" rx="28" fill="url(#bg)"/>\n'
        '  <rect x="10" y="10" width="108" height="100" rx="28" fill="url(#halo)"/>\n'
        '  <path d="M26 28 L29 20 L32 28 L40 31 L32 34 L29 42 L26 34 L18 31 Z" fill="#fde047" opacity="0.95"/>\n'
        '  <circle cx="22" cy="48" r="2.8" fill="#ffffff" opacity="0.8"/>\n'
        '  <rect x="31" y="25" width="66" height="44" rx="9" fill="url(#sheet)" opacity="0.98"/>\n'
        f'  <rect x="42" y="34" width="30" height="5.5" rx="2.7" fill="{base}" opacity="0.78"/>\n'
        '  <rect x="42" y="43" width="44" height="4.5" rx="2.2" fill="#94a3b8" opacity="0.65"/>\n'
        f'  <rect x="23" y="46" width="82" height="50" rx="13" fill="{deep_c}" opacity="0.30"/>\n'
        '  <rect x="23" y="41" width="82" height="51" rx="13" fill="url(#env)"/>\n'
        f'  <path d="M27 45 L64 70 L101 45" fill="none" stroke="{flap_stroke}" stroke-width="5.2" stroke-linecap="round" stroke-linejoin="round"/>\n'
        '  <path d="M30 85 L51 67 M98 85 L77 67" fill="none" stroke="#cbd5e1" stroke-width="3.2" stroke-linecap="round"/>\n'
        f"  {badge_svg}\n"
        "</svg>\n"
    )
    try:
        if not icon_file.exists():
            icon_file.write_text(svg, encoding="utf-8")
        return str(icon_file)
    except Exception:
        return str(STATIC_DIR / "icon-256.png")


def _notify_send_supports_actions() -> bool:
    global _NOTIFY_SUPPORTS_ACTIONS
    if _NOTIFY_SUPPORTS_ACTIONS is not None:
        return _NOTIFY_SUPPORTS_ACTIONS
    if not shutil.which("notify-send"):
        _NOTIFY_SUPPORTS_ACTIONS = False
        return False
    try:
        out = subprocess.check_output(["notify-send", "--help"], stderr=subprocess.STDOUT, text=True, timeout=3)
        _NOTIFY_SUPPORTS_ACTIONS = ("--action" in out and "--wait" in out)
    except Exception:
        _NOTIFY_SUPPORTS_ACTIONS = False
    return _NOTIFY_SUPPORTS_ACTIONS


def _focus_x11_window_ctypes() -> bool:
    """Zero-dependency X11/XWayland window activator using libX11.so.6 (_NET_ACTIVE_WINDOW)."""
    if not os.environ.get("DISPLAY"):
        return False
    try:
        x11 = ctypes.cdll.LoadLibrary("libX11.so.6")
        x11.XOpenDisplay.restype = ctypes.c_void_p
        x11.XOpenDisplay.argtypes = [ctypes.c_char_p]
        dpy = x11.XOpenDisplay(None)
        if not dpy:
            return False
        try:
            x11.XDefaultRootWindow.restype = ctypes.c_ulong
            x11.XDefaultRootWindow.argtypes = [ctypes.c_void_p]
            root = x11.XDefaultRootWindow(dpy)

            x11.XInternAtom.restype = ctypes.c_ulong
            x11.XInternAtom.argtypes = [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_int]
            atom_clients = x11.XInternAtom(dpy, b"_NET_CLIENT_LIST", 0)
            atom_active = x11.XInternAtom(dpy, b"_NET_ACTIVE_WINDOW", 0)
            atom_wm_class = x11.XInternAtom(dpy, b"WM_CLASS", 0)

            x11.XGetWindowProperty.argtypes = [
                ctypes.c_void_p, ctypes.c_ulong, ctypes.c_ulong,
                ctypes.c_long, ctypes.c_long, ctypes.c_int, ctypes.c_ulong,
                ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_int),
                ctypes.POINTER(ctypes.c_ulong), ctypes.POINTER(ctypes.c_ulong),
                ctypes.POINTER(ctypes.c_void_p),
            ]
            x11.XGetWindowProperty.restype = ctypes.c_int
            x11.XFree.argtypes = [ctypes.c_void_p]

            actual_type = ctypes.c_ulong()
            actual_fmt = ctypes.c_int()
            nitems = ctypes.c_ulong()
            bytes_after = ctypes.c_ulong()
            prop = ctypes.c_void_p()

            status = x11.XGetWindowProperty(
                dpy, root, atom_clients, 0, 1024, 0, 0,
                ctypes.byref(actual_type), ctypes.byref(actual_fmt),
                ctypes.byref(nitems), ctypes.byref(bytes_after),
                ctypes.byref(prop),
            )
            if status != 0 or not prop.value or nitems.value == 0:
                return False

            win_ids = (ctypes.c_ulong * nitems.value).from_address(prop.value)
            target_win = None

            for wid in list(win_ids):
                ct = ctypes.c_ulong()
                cf = ctypes.c_int()
                cn = ctypes.c_ulong()
                cb = ctypes.c_ulong()
                cp = ctypes.c_void_p()
                st2 = x11.XGetWindowProperty(
                    dpy, wid, atom_wm_class, 0, 256, 0, 0,
                    ctypes.byref(ct), ctypes.byref(cf),
                    ctypes.byref(cn), ctypes.byref(cb),
                    ctypes.byref(cp),
                )
                if st2 == 0 and cp.value and cn.value > 0:
                    raw_cls = ctypes.string_at(cp.value, cn.value).decode("utf-8", errors="ignore").lower()
                    x11.XFree(cp)
                    if "peyk" in raw_cls:
                        target_win = wid
                        break
            x11.XFree(prop)

            if not target_win:
                return False

            class XClientMessageEvent(ctypes.Structure):
                _fields_ = [
                    ("type", ctypes.c_int),
                    ("serial", ctypes.c_ulong),
                    ("send_event", ctypes.c_int),
                    ("display", ctypes.c_void_p),
                    ("window", ctypes.c_ulong),
                    ("message_type", ctypes.c_ulong),
                    ("format", ctypes.c_int),
                    ("data", ctypes.c_long * 5),
                    ("_pad", ctypes.c_long * 12),
                ]

            ev = XClientMessageEvent()
            ev.type = 33
            ev.send_event = 1
            ev.display = dpy
            ev.window = target_win
            ev.message_type = atom_active
            ev.format = 32
            ev.data[0] = 2
            ev.data[1] = 0
            ev.data[2] = 0

            x11.XSendEvent.argtypes = [ctypes.c_void_p, ctypes.c_ulong, ctypes.c_int, ctypes.c_long, ctypes.c_void_p]
            x11.XMapRaised.argtypes = [ctypes.c_void_p, ctypes.c_ulong]
            x11.XFlush.argtypes = [ctypes.c_void_p]

            x11.XMapRaised(dpy, target_win)
            x11.XSendEvent(dpy, root, 0, (1 << 20) | (1 << 19), ctypes.byref(ev))
            x11.XFlush(dpy)
            return True
        finally:
            x11.XCloseDisplay.argtypes = [ctypes.c_void_p]
            x11.XCloseDisplay(dpy)
    except Exception:
        return False


def _is_peyk_window_open() -> bool:
    with SSE_LOCK:
        if len(SSE_SUBSCRIBERS) > 0:
            return True
    try:
        res = subprocess.run(
            ["pgrep", "-f", "peyk-chrome"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=2,
        )
        return res.returncode == 0
    except Exception:
        return False


def _quick_mark_email_read(email_id: int) -> None:
    """Marks an email read directly from a desktop notification action button."""
    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
        if not row:
            return
        account = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["account_id"],)).fetchone()
        if not account:
            return
        imap = connect_imap(account)
        try:
            imap.select(quote_imap(row["imap_mailbox"]))
            imap.uid("store", row["uid"], "+FLAGS.SILENT", "(\\Seen)")
            conn.execute("UPDATE emails SET is_read = 1 WHERE id = ?", (email_id,))
            conn.commit()
        finally:
            try:
                imap.logout()
            except Exception:
                pass
        broadcast_sse_event("sync_update", {"account_id": account["id"], "email_id": email_id})
    except Exception:
        pass
    finally:
        conn.close()


def activate_or_launch_app(email_id: Optional[int] = None) -> None:
    """Brings the running window to foreground (jumping to `email_id`), or launches it if closed."""
    broadcast_sse_event("focus_email", {"email_id": email_id})

    raised = False
    if shutil.which("wmctrl"):
        try:
            out = subprocess.check_output(["wmctrl", "-lx"], stderr=subprocess.DEVNULL, text=True, timeout=2)
            for line in out.splitlines():
                if "peyk" in line.lower():
                    wid = line.split()[0]
                    subprocess.run(["wmctrl", "-ia", wid], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
                    raised = True
                    break
        except Exception:
            pass

    if not raised and shutil.which("xdotool"):
        try:
            out = subprocess.check_output(
                ["xdotool", "search", "--class", "Peyk"],
                stderr=subprocess.DEVNULL,
                text=True,
                timeout=2,
            ).strip()
            if out:
                wid = out.splitlines()[0].strip()
                subprocess.run(["xdotool", "windowactivate", "--sync", wid], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2)
                raised = True
        except Exception:
            pass

    if not raised:
        raised = _focus_x11_window_ctypes()

    if not raised and not _is_peyk_window_open():
        env = os.environ.copy()
        if email_id:
            env["PEYK_OPEN_EMAIL_ID"] = str(email_id)
        try:
            subprocess.Popen(
                ["bash", str(APP_DIR / "run.sh")],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
        except Exception:
            pass


def send_desktop_notification(
    title: str,
    body: str,
    accent_color: str = "#344966",
    badge_text: str = "",
    email_id: Optional[int] = None,
    lang: Optional[str] = None,
    is_markup: bool = False,
    play_chime: bool = True,
) -> bool:
    """
    Sends an exciting, glossy, interactive desktop notification:
    - Dynamically uses personalized owner brand name («نامه‌های فلانی» / «Name Mails»)
    - Plays the selected synthesized crystal/piano/droplet chime
    - Includes instant clickable actions: Open Email + Mark as Read!
    """
    conn = get_db()
    try:
        brand_name, ui_lang, _ofa, _oen = get_brand_from_db(conn, lang=lang)
        sound_id = get_setting(conn, "notification_sound", "crystal") or "crystal"
    finally:
        conn.close()

    if play_chime and sound_id != "none":
        play_notification_sound(sound_id)

    is_en = (ui_lang == "en")
    default_lbl = "Open" if is_en else "باز کردن"
    open_btn_lbl = "🚀 Open Email" if is_en else "🚀 مشاهده نامه"
    read_btn_lbl = "✓ Mark Read" if is_en else "✓ خوانده شد"
    icon_path = generate_notification_icon(accent_color=accent_color, badge_text=badge_text)

    clean_title = (title or brand_name).strip()[:140]
    clean_body = (body or "").strip()[:420]
    if not is_markup:
        clean_body = html_mod.escape(clean_body)

    plain_body_clean = re.sub(r"<[^>]+>", "", html_mod.unescape(clean_body)).strip()[:300]
    if sys.platform == "darwin" and shutil.which("osascript"):
        try:
            esc_t = clean_title.replace("\\", "\\\\").replace('"', '\\"')
            esc_b = plain_body_clean.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " — ")
            esc_sub = brand_name.replace("\\", "\\\\").replace('"', '\\"')
            script = f'display notification "{esc_b}" with title "{esc_t}" subtitle "{esc_sub}"'
            subprocess.Popen(["osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return True
        except Exception:
            return False

    if sys.platform == "win32":
        try:
            ps_t = clean_title.replace("'", "''")
            ps_b = plain_body_clean.replace("'", "''").replace("\n", " - ")
            ps_cmd = (
                "[void][System.Reflection.Assembly]::LoadWithPartialName('System.Windows.Forms');"
                "$n = New-Object System.Windows.Forms.NotifyIcon;"
                "$n.Icon = [System.Drawing.SystemIcons]::Information;"
                "$n.BalloonTipTitle = '" + ps_t + "';"
                "$n.BalloonTipText = '" + ps_b + "';"
                "$n.Visible = $true; $n.ShowBalloonTip(5000); Start-Sleep -Seconds 6; $n.Dispose();"
            )
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_cmd],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=creationflags,
            )
            return True
        except Exception:
            return False

    if shutil.which("notify-send"):
        if _notify_send_supports_actions():
            cmd = [
                "notify-send",
                f"--app-name={brand_name}",
                "-u", "normal",
                "-i", icon_path,
                "-h", "string:category:email.arrived",
                "-A", f"default={default_lbl}",
                "-A", f"open={open_btn_lbl}",
            ]
            if email_id:
                cmd.extend(["-A", f"read={read_btn_lbl}"])
            cmd.extend(["-w", clean_title, clean_body])

            def _wait_for_click() -> None:
                try:
                    proc = subprocess.Popen(
                        cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.DEVNULL,
                        text=True,
                    )
                    out, _ = proc.communicate(timeout=3600)
                    action = (out or "").strip()
                    if action in ("default", "open"):
                        activate_or_launch_app(email_id=email_id)
                    elif action == "read" and email_id:
                        _quick_mark_email_read(email_id)
                except subprocess.TimeoutExpired:
                    try:
                        proc.kill()
                    except Exception:
                        pass
                except Exception:
                    pass

            threading.Thread(target=_wait_for_click, daemon=True, name="notif-click").start()
            return True

        try:
            subprocess.Popen(
                [
                    "notify-send",
                    f"--app-name={brand_name}",
                    "-u", "normal",
                    "-i", icon_path,
                    clean_title,
                    clean_body,
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception:
            pass

    if shutil.which("gdbus"):
        try:
            subprocess.Popen(
                [
                    "gdbus",
                    "call",
                    "--session",
                    "--dest=org.freedesktop.Notifications",
                    "--object-path=/org/freedesktop/Notifications",
                    "--method=org.freedesktop.Notifications.Notify",
                    brand_name,
                    "0",
                    icon_path,
                    clean_title,
                    clean_body,
                    "[]",
                    "{}",
                    "7000",
                ],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            return True
        except Exception:
            pass
    return False


def is_persian_email(subject: str, body_text: str) -> bool:
    """Returns True if the email is already primarily written in Persian."""
    sample = f"{subject or ''} {(body_text or '')[:2500]}"
    fa_chars = len(re.findall(r"[\u0600-\u06FF]", sample))
    latin_chars = len(re.findall(r"[A-Za-z\u00C0-\u024F\u0400-\u04FF\u4E00-\u9FFF]", sample))
    total = fa_chars + latin_chars
    if total == 0:
        return True
    if fa_chars >= 40 and (fa_chars / total) >= 0.22:
        return True
    return (fa_chars / total) >= 0.30


def _mask_api_key(key: str) -> str:
    k = (key or "").strip()
    if not k:
        return ""
    if len(k) <= 10:
        return k[:2] + "••••" + k[-2:]
    return k[:6] + "••••" + k[-4:]


def _provider_needs_key(pid: str) -> bool:
    meta = AI_PROVIDERS_CATALOG.get((pid or "").strip().lower())
    if not meta:
        return True
    return bool(meta.get("requires_key", True))


def _get_saved_ai_proxy() -> str:
    try:
        conn = get_db()
        try:
            return (get_setting(conn, "ai_proxy_url", "") or "").strip()
        finally:
            conn.close()
    except Exception:
        return ""


def _should_bypass_ai_proxy(url: str) -> bool:
    try:
        host = (urllib.parse.urlparse(url).hostname or "").lower()
    except Exception:
        return False
    if not host or host in ("127.0.0.1", "localhost", "::1") or host.startswith("127."):
        return True
    if host.endswith(".local") or host.endswith("gapgpt.ir"):
        return True
    return False


def _open_socks5_socket(proxy_host: str, proxy_port: int, dest_host: str, dest_port: int, timeout: float = 25.0, username: str = "", password: str = "") -> socket.socket:
    """Minimal RFC 1928 SOCKS5 client with remote DNS resolution (works with v2rayN, Hiddify, Nekoray, Tor, SSH -D — zero extra pip deps!)."""
    sock = socket.create_connection((proxy_host, int(proxy_port)), timeout=timeout)
    try:
        if username:
            sock.sendall(b"\x05\x02\x00\x02")
        else:
            sock.sendall(b"\x05\x01\x00")
        hdr = sock.recv(2)
        if len(hdr) < 2 or hdr[0] != 5:
            raise OSError("SOCKS5 handshake failed")
        method = hdr[1]
        if method == 2:
            u_b = username.encode("utf-8")[:255]
            p_b = password.encode("utf-8")[:255]
            sock.sendall(bytes([1, len(u_b)]) + u_b + bytes([len(p_b)]) + p_b)
            auth_r = sock.recv(2)
            if len(auth_r) < 2 or auth_r[1] != 0:
                raise OSError("SOCKS5 authentication failed")
        elif method != 0:
            raise OSError(f"SOCKS5 unsupported auth method: {method}")

        host_b = dest_host.encode("idna")
        req_pkt = b"\x05\x01\x00\x03" + bytes([len(host_b)]) + host_b + struct.pack(">H", int(dest_port))
        sock.sendall(req_pkt)
        rep = sock.recv(4)
        if len(rep) < 4 or rep[0] != 5 or rep[1] != 0:
            code = rep[1] if len(rep) >= 2 else -1
            raise OSError(f"SOCKS5 connect rejected (code {code})")
        atyp = rep[3]
        if atyp == 1:
            sock.recv(6)
        elif atyp == 3:
            alen = sock.recv(1)
            if alen:
                sock.recv(alen[0] + 2)
        elif atyp == 4:
            sock.recv(18)
        return sock
    except Exception:
        try:
            sock.close()
        except Exception:
            pass
        raise


def _ai_urlopen(req: urllib.request.Request, timeout: float = 60.0, proxy_override: Optional[str] = None):
    """
    Opens an HTTP(S) request for AI providers & free Google Translate, automatically routing through
    the user's configured AI Proxy (HTTP, HTTPS, or SOCKS5/SOCKS5h) while bypassing local Ollama & gapgpt.ir.
    """
    url = req.full_url
    if _should_bypass_ai_proxy(url):
        # Explicitly disable ALL proxies (including OS/GNOME/env HTTP_PROXY & HTTPS_PROXY) for localhost/Ollama & local hosts!
        direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return direct_opener.open(req, timeout=timeout)
    proxy_url = (proxy_override if proxy_override is not None else _get_saved_ai_proxy()).strip()
    if not proxy_url:
        return urllib.request.urlopen(req, timeout=timeout)

    if "://" not in proxy_url:
        proxy_url = "http://" + proxy_url
    parsed_p = urllib.parse.urlparse(proxy_url)
    scheme = (parsed_p.scheme or "").lower()

    if scheme in ("http", "https"):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}))
        return opener.open(req, timeout=timeout)

    if scheme in ("socks5", "socks5h"):
        p_host = parsed_p.hostname or "127.0.0.1"
        p_port = parsed_p.port or 10808
        p_user = urllib.parse.unquote(parsed_p.username or "")
        p_pass = urllib.parse.unquote(parsed_p.password or "")

        class _Socks5HTTPConnection(http.client.HTTPConnection):
            def connect(self):
                self.sock = _open_socks5_socket(p_host, p_port, self.host, self.port, timeout=self.timeout or timeout, username=p_user, password=p_pass)

        class _Socks5HTTPSConnection(http.client.HTTPSConnection):
            def connect(self):
                raw_sock = _open_socks5_socket(p_host, p_port, self.host, self.port, timeout=self.timeout or timeout, username=p_user, password=p_pass)
                ctx = ssl.create_default_context()
                self.sock = ctx.wrap_socket(raw_sock, server_hostname=self.host)

        class _Socks5HTTPHandler(urllib.request.HTTPHandler):
            def http_open(self, r):
                return self.do_open(_Socks5HTTPConnection, r)

        class _Socks5HTTPSHandler(urllib.request.HTTPSHandler):
            def https_open(self, r):
                return self.do_open(_Socks5HTTPSConnection, r)

        opener = urllib.request.build_opener(_Socks5HTTPHandler(), _Socks5HTTPSHandler())
        return opener.open(req, timeout=timeout)

    return urllib.request.urlopen(req, timeout=timeout)


_EDGE_TR_TOKEN_LOCK = threading.Lock()
_EDGE_TR_TOKEN_CACHE: Dict[str, Any] = {"token": "", "exp": 0.0}

_EDGE_LANG_MAP: Dict[str, str] = {
    "fa": "fa",
    "en": "en",
    "ar": "ar",
    "ja": "ja",
    "zh": "zh-Hans",
    "hi": "hi",
    "it": "it",
    "fr": "fr",
    "pt": "pt",
    "es": "es",
    "de": "de",
    "ru": "ru",
    "ko": "ko",
    "tr": "tr",
}


def _normalize_tr_output(text: str, target_lang: str) -> str:
    out = (text or "").strip()
    if target_lang == "fa":
        out = out.replace("ي", "ی").replace("ك", "ک")
    return out


def _get_edge_translate_token(force_refresh: bool = False) -> str:
    now = time.time()
    with _EDGE_TR_TOKEN_LOCK:
        if not force_refresh and _EDGE_TR_TOKEN_CACHE["token"] and now < float(_EDGE_TR_TOKEN_CACHE["exp"]):
            return str(_EDGE_TR_TOKEN_CACHE["token"])
    req = urllib.request.Request(
        "https://edge.microsoft.com/translate/auth",
        headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
            "Accept": "*/*",
        },
        method="GET",
    )
    with _ai_urlopen(req, timeout=10) as resp:
        tok = resp.read().decode("utf-8", errors="replace").strip()
    if not tok or len(tok) < 20:
        raise RuntimeError("Empty Edge translator auth token")
    with _EDGE_TR_TOKEN_LOCK:
        _EDGE_TR_TOKEN_CACHE["token"] = tok
        _EDGE_TR_TOKEN_CACHE["exp"] = time.time() + 480.0
    return tok


def _translate_texts_via_edge(texts: List[str], target_lang: str) -> List[str]:
    """Translates a list of strings in ONE single JSON POST via Microsoft Edge Neural Translator (zero API key, zero 429)."""
    edge_tl = _EDGE_LANG_MAP.get((target_lang or "fa").lower())
    if not edge_tl:
        raise RuntimeError(f"Language {target_lang} not supported by Edge Translator")
    if not texts:
        return []

    def _call_with_token(tok: str) -> List[str]:
        qs = urllib.parse.urlencode({"to": edge_tl, "api-version": "3.0"})
        url = f"https://api-edge.cognitive.microsofttranslator.com/translate?{qs}"
        payload = [{"Text": (t or "")[:4800]} for t in texts]
        req = urllib.request.Request(
            url,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/json; charset=UTF-8",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Edg/131.0.0.0",
            },
            method="POST",
        )
        with _ai_urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        if not isinstance(raw, list) or len(raw) != len(texts):
            raise RuntimeError("Unexpected Edge translator response")
        out: List[str] = []
        for orig, item in zip(texts, raw):
            trs = item.get("translations") if isinstance(item, dict) else None
            txt = (trs[0].get("text") if (isinstance(trs, list) and trs and isinstance(trs[0], dict)) else "") or orig
            out.append(_normalize_tr_output(str(txt), target_lang))
        return out

    tok = _get_edge_translate_token(force_refresh=False)
    try:
        return _call_with_token(tok)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            tok = _get_edge_translate_token(force_refresh=True)
            return _call_with_token(tok)
        raise


def _translate_chunk_via_google_mobile(txt: str, target_lang: str) -> str:
    """Google Translate mobile web endpoint (separate rate-limit bucket from client=gtx)."""
    clean = (txt or "").strip()
    if not clean:
        return ""
    qs = urllib.parse.urlencode({"sl": "auto", "tl": target_lang, "hl": target_lang, "q": clean[:1800]})
    url = f"https://translate.google.com/m?{qs}"
    req = urllib.request.Request(
        url,
        headers={
            "User-Agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Mobile Safari/537.36",
            "Accept": "text/html,application/xhtml+xml,*/*",
        },
        method="GET",
    )
    with _ai_urlopen(req, timeout=12) as resp:
        page = resp.read().decode("utf-8", errors="replace")
    m = re.search(r'<div[^>]+class="result-container"[^>]*>(.*?)</div>', page, re.S)
    if not m:
        raise RuntimeError("Google mobile result container missing")
    res_txt = html_mod.unescape(re.sub(r"<[^>]+>", "", m.group(1)))
    return _normalize_tr_output(res_txt, target_lang) or clean


def _translate_chunk_via_google_gtx(txt: str, target_lang: str) -> str:
    """Single non-burst Google translate_a/single call."""
    clean = (txt or "").strip()
    if not clean:
        return ""
    base_qs = urllib.parse.urlencode({"client": "gtx", "sl": "auto", "tl": target_lang, "dt": "t"})
    post_url = f"https://translate.googleapis.com/translate_a/single?{base_qs}"
    post_data = urllib.parse.urlencode({"q": clean[:3600]}).encode("utf-8")
    req = urllib.request.Request(
        post_url,
        data=post_data,
        headers={
            "User-Agent": AI_HTTP_USER_AGENT,
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Accept": "application/json,text/plain,*/*",
        },
        method="POST",
    )
    with _ai_urlopen(req, timeout=12) as resp:
        raw = json.loads(resp.read().decode("utf-8", errors="replace"))
    if not isinstance(raw, list) or not raw or not isinstance(raw[0], list):
        raise RuntimeError("Invalid Google GTX response")
    out = "".join(str(seg[0] or "") for seg in raw[0] if isinstance(seg, list) and seg)
    return _normalize_tr_output(out, target_lang) or clean


def _detect_simple_source_lang(text: str, target_lang: str) -> str:
    s = (text or "")[:1200]
    if re.search(r"[\u0600-\u06FF]", s):
        return "fa" if target_lang != "fa" else "ar"
    if re.search(r"[\u0400-\u04FF]", s):
        return "ru"
    if re.search(r"[\u3040-\u30FF]", s):
        return "ja"
    if re.search(r"[\u4E00-\u9FFF]", s):
        return "zh-CN"
    if re.search(r"[\uAC00-\uD7AF]", s):
        return "ko"
    if re.search(r"[\u0900-\u097F]", s):
        return "hi"
    return "en" if target_lang != "en" else "fa"


def _translate_chunk_via_mymemory(txt: str, target_lang: str) -> str:
    """Zero-key fallback via MyMemory public translation API."""
    clean = (txt or "").strip()
    if not clean:
        return ""
    src_lg = _detect_simple_source_lang(clean, target_lang)
    dst_lg = "zh-CN" if target_lang == "zh" else target_lang
    if src_lg == dst_lg:
        return clean
    pieces = []
    for k in range(0, min(len(clean), 2200), 460):
        seg = clean[k : k + 460].strip()
        if not seg:
            continue
        qs = urllib.parse.urlencode({"q": seg, "langpair": f"{src_lg}|{dst_lg}"})
        req = urllib.request.Request(
            f"https://api.mymemory.translated.net/get?{qs}",
            headers={"User-Agent": AI_HTTP_USER_AGENT, "Accept": "application/json"},
            method="GET",
        )
        with _ai_urlopen(req, timeout=12) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        if int(data.get("responseStatus") or 0) == 429:
            raise RuntimeError("MyMemory 429")
        tr = ((data.get("responseData") or {}).get("translatedText") or "").strip()
        if tr and not tr.upper().startswith("MYMEMORY WARNING"):
            pieces.append(_normalize_tr_output(tr, target_lang))
        else:
            raise RuntimeError("MyMemory quota warning")
    return " ".join(pieces).strip() or clean


def _split_email_body_chunks(body_text: str, chunk_max: int = 3400, max_chunks: int = 4) -> List[str]:
    paragraphs = re.split(r"\n{2,}", (body_text or "").strip()[:10000])
    chunks: List[str] = []
    cur = ""
    for para in paragraphs:
        p = para.strip()
        if not p:
            continue
        if len(cur) + len(p) + 2 > chunk_max:
            if cur:
                chunks.append(cur)
            if len(p) > chunk_max:
                for k in range(0, len(p), chunk_max):
                    chunks.append(p[k : k + chunk_max])
                cur = ""
            else:
                cur = p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        chunks.append(cur)
    return chunks[:max_chunks]


def _translate_email_via_google_free(subject: str, body_text: str, target_lang: str) -> Tuple[str, str, str]:
    """
    Resilient 4-engine zero-API-key email translator (eliminates Google 429 Too Many Requests!):
    1. Microsoft Edge Neural Translator (single JSON POST for entire email, fast & high quality)
    2. Google Mobile Web (`translate.google.com/m`, separate rate-limit pool, sequential)
    3. Google GTX (`translate_a/single`, sequential non-burst)
    4. MyMemory Free API (last-resort fallback)
    Returns: (translated_subject, translated_body, engine_label)
    """
    clean_subj = (subject or "").strip()[:450]
    body_chunks_lg = _split_email_body_chunks(body_text, chunk_max=3400, max_chunks=4)
    errors: List[str] = []

    # 1. Microsoft Edge Neural Translator (1 single fast POST!)
    if (target_lang or "").lower() in _EDGE_LANG_MAP:
        try:
            items_in: List[str] = []
            if clean_subj:
                items_in.append(clean_subj)
            items_in.extend(body_chunks_lg)
            if items_in:
                outs = _translate_texts_via_edge(items_in, target_lang)
                t_subj = outs[0] if clean_subj else subject
                b_outs = outs[1:] if clean_subj else outs
                t_body = "\n\n".join(x for x in b_outs if x)
                return t_subj or subject, t_body or body_text, "Free Translator (Microsoft)"
        except Exception as exc:
            errors.append(f"Edge: {exc}")

    # 2. Google Mobile Web (sequential, separate rate-limit bucket from client=gtx)
    try:
        body_chunks_sm = _split_email_body_chunks(body_text, chunk_max=1600, max_chunks=5)
        t_subj = _translate_chunk_via_google_mobile(clean_subj, target_lang) if clean_subj else subject
        t_parts = [_translate_chunk_via_google_mobile(ch, target_lang) for ch in body_chunks_sm]
        t_body = "\n\n".join(x for x in t_parts if x)
        return t_subj or subject, t_body or body_text, "Free Translator (Google)"
    except Exception as exc:
        errors.append(f"Google-M: {exc}")

    # 3. Google GTX (sequential single-request batching — NO concurrent burst!)
    try:
        sep = "\n[[PEYK_SEP_99]]\n"
        if clean_subj and len(body_chunks_lg) == 1 and (len(clean_subj) + len(body_chunks_lg[0])) < 3300:
            comb = _translate_chunk_via_google_gtx(clean_subj + sep + body_chunks_lg[0], target_lang)
            if "[[PEYK_SEP_99]]" in comb:
                p_s, p_b = comb.split("[[PEYK_SEP_99]]", 1)
                return p_s.strip() or subject, p_b.strip() or body_text, "Free Translator (Google)"
        t_subj = _translate_chunk_via_google_gtx(clean_subj, target_lang) if clean_subj else subject
        t_parts = [_translate_chunk_via_google_gtx(ch, target_lang) for ch in body_chunks_lg]
        t_body = "\n\n".join(x for x in t_parts if x)
        return t_subj or subject, t_body or body_text, "Free Translator (Google)"
    except Exception as exc:
        errors.append(f"Google-GTX: {exc}")

    # 4. MyMemory Free API (final fallback)
    try:
        t_subj = _translate_chunk_via_mymemory(clean_subj, target_lang) if clean_subj else subject
        t_body = _translate_chunk_via_mymemory((body_text or "").strip()[:2200], target_lang) if (body_text or "").strip() else ""
        return t_subj or subject, t_body or body_text, "Free Translator (MyMemory)"
    except Exception as exc:
        errors.append(f"MyMemory: {exc}")

    raise RuntimeError(
        "سرویس‌های ترجمه رایگان موقتاً شلوغ یا در دسترس نیستند. چند لحظه بعد دوباره تلاش کنید یا از دکمه «🚀 چت وب» استفاده کنید."
    )


def _get_ai_providers_config(conn: sqlite3.Connection) -> Dict[str, Any]:
    """Loads independent multi-provider AI config from SQLite."""
    raw_json = get_setting(conn, "ai_providers_json", "")
    stored: Dict[str, Dict[str, str]] = {}
    if raw_json:
        try:
            parsed = json.loads(raw_json)
            if isinstance(parsed, dict):
                stored = parsed
        except Exception:
            stored = {}

    legacy_key = get_setting(conn, "gapgpt_api_key", "").strip()
    legacy_url = get_setting(conn, "gapgpt_base_url", GAPGPT_DEFAULT_BASE_URL).strip() or GAPGPT_DEFAULT_BASE_URL
    legacy_model = get_setting(conn, "gapgpt_model", GAPGPT_DEFAULT_MODEL).strip() or GAPGPT_DEFAULT_MODEL

    providers: Dict[str, Dict[str, Any]] = {}
    for pid, meta in AI_PROVIDERS_CATALOG.items():
        p_cfg = dict(stored.get(pid) or {})
        api_key = (p_cfg.get("api_key") or (legacy_key if pid == "gapgpt" else "")).strip()
        base_url = (p_cfg.get("base_url") or (legacy_url if pid == "gapgpt" else meta["base_url"])).strip()
        # Normalize legacy Gemini openai-compat URL cleanly if present
        if pid == "gemini" and base_url.rstrip("/").endswith("/v1beta/openai"):
            base_url = "https://generativelanguage.googleapis.com/v1beta"
        model = (p_cfg.get("model") or (legacy_model if pid == "gapgpt" else meta["default_model"])).strip()
        if pid == "groq" and model in ("gemma2-9b-it", "deepseek-r1-distill-llama-70b", "qwen/qwen3-32b", "llama3-8b-8192", "llama3-70b-8192", "mixtral-8x7b-32768", "qwen-qwq-32b"):
            model = meta["default_model"]
        if pid == "gemini" and (model.startswith(("gemini-1.0", "gemini-1.5", "gemini-2.0")) or model in ("gemini-pro", "gemini-pro-vision")):
            model = meta["default_model"]
        saved_live = p_cfg.get("live_models")
        eff_models = list(saved_live) if (isinstance(saved_live, list) and len(saved_live) > 0) else list(meta["models"])
        if pid == "gemini" and api_key.startswith("AQ."):
            eff_models = [m for m in eff_models if not m.lower().startswith("gemma-") and not m.lower().endswith("-latest")] or list(meta["models"][:3])
        req_key = bool(meta.get("requires_key", True))
        providers[pid] = {
            "id": pid,
            "name": meta["name"],
            "api_format": meta["api_format"],
            "requires_key": req_key,
            "api_key": api_key,
            "key_masked": _mask_api_key(api_key) if req_key else "Local (Free)",
            "configured": (bool(api_key) if req_key else True),
            "base_url": base_url,
            "model": model,
            "default_model": meta["default_model"],
            "key_url": meta["key_url"],
            "key_placeholder": meta["key_placeholder"],
            "models": eff_models,
        }

    active_provider = get_setting(conn, "ai_active_provider", "gapgpt") or "gapgpt"
    if active_provider not in providers:
        active_provider = "openai"
    # If active_provider has no key yet, prefer first key-configured cloud provider (don't blindly jump to unstarted Ollama)
    if _provider_needs_key(active_provider) and not providers[active_provider]["api_key"]:
        for pid, pinfo in providers.items():
            if _provider_needs_key(pid) and pinfo["api_key"]:
                active_provider = pid
                break

    active_model = get_setting(conn, "ai_active_model", "") or providers[active_provider]["model"]
    if active_provider == "groq" and active_model in ("gemma2-9b-it", "deepseek-r1-distill-llama-70b", "qwen/qwen3-32b", "llama3-8b-8192", "llama3-70b-8192", "mixtral-8x7b-32768", "qwen-qwq-32b"):
        active_model = providers["groq"]["default_model"]
    auto_translate = get_setting(conn, "auto_translate_fa", "0") == "1"
    translate_target = get_setting(conn, "ai_translate_target", "auto") or "auto"
    translate_provider = get_setting(conn, "ai_translate_provider", "google_free") or "google_free"
    ai_proxy_url = (get_setting(conn, "ai_proxy_url", "") or "").strip()

    return {
        "active_provider": active_provider,
        "active_model": active_model,
        "auto_translate": auto_translate,
        "translate_target": translate_target,
        "translate_provider": translate_provider,
        "ai_proxy_url": ai_proxy_url,
        "providers": providers,
    }


def _resolve_provider_url(base_url: str, suffix: str) -> str:
    clean_base = (base_url or GAPGPT_DEFAULT_BASE_URL).strip().rstrip("/")
    for tail in ("/chat/completions", "/messages"):
        if clean_base.endswith(tail):
            clean_base = clean_base[: -len(tail)]
    if not clean_base.endswith("/v1") and "/v1/" not in clean_base and "/v1beta" not in clean_base:
        clean_base = clean_base + "/v1"
    return f"{clean_base}/{suffix.lstrip('/')}"


def _extract_clean_api_err_msg(body: str) -> str:
    raw = (body or "").strip()
    if not raw:
        return ""
    try:
        parsed = json.loads(raw)
        if isinstance(parsed, list) and parsed:
            parsed = parsed[0]
        if isinstance(parsed, dict):
            err_obj = parsed.get("error")
            if isinstance(err_obj, dict):
                msg = str(err_obj.get("message") or "").strip()
                status = str(err_obj.get("status") or "").strip()
                if msg:
                    return (f"{status}: {msg}" if status and status not in msg else msg)[:200]
                if status:
                    return status[:120]
            if isinstance(err_obj, str) and err_obj.strip():
                return err_obj.strip()[:200]
            if parsed.get("message"):
                return str(parsed["message"]).strip()[:200]
    except Exception:
        pass
    if raw.startswith("<"):
        m_title = re.search(r"(?is)<title[^>]*>(.*?)</title>", raw)
        if m_title:
            return re.sub(r"\s+", " ", html_mod.unescape(m_title.group(1))).strip()[:140]
        return ""
    if raw.startswith("{") or raw.startswith("["):
        m_msg = re.search(r'"message"\s*:\s*"((?:\\.|[^"\\]){3,240})"', raw)
        if m_msg:
            return m_msg.group(1).replace('\\"', '"').replace("\\n", " ").strip()[:200]
        return ""
    return raw[:160]


def _format_ai_http_error(provider_name: str, endpoint: str, code: int, body: str, reason: str) -> str:
    low = (body or "").lower()
    clean_msg = _extract_clean_api_err_msg(body)
    if (
        code == 402
        or "insufficient" in low
        or "quota" in low
        or "credit" in low
        or "balance" in low
        or "billing" in low
    ):
        return f"اعتبار حساب {provider_name} به پایان رسیده است. حساب را شارژ کنید یا از تنظیمات، سرویس/مدل دیگری انتخاب کنید."
    if code == 401 or "invalid_api_key" in low or "authentication" in low or "api_key_invalid" in low:
        extra = f" — {clean_msg}" if clean_msg else ""
        return f"کلید API برای {provider_name} نامعتبر است{extra}"
    if code == 429 or "rate limit" in low or "too many requests" in low:
        extra = f" — {clean_msg}" if clean_msg else ""
        return f"محدودیت موقت تعداد درخواست در {provider_name}{extra}"
    if code == 404 or ("model" in low and ("not found" in low or "does not exist" in low)):
        extra = f" ({clean_msg})" if clean_msg else ""
        return f"مدل انتخاب‌شده در {provider_name} یافت نشد{extra}. مدل دیگری انتخاب کنید."
    if "location is not supported" in low or "region" in low or "country" in low:
        return f"محدودیت جغرافیایی در {provider_name} (کد {code}): موقعیت IP فعلی پشتیبانی نمی‌شود؛ VPN یا پروکسی هوش مصنوعی را بررسی کنید."
    if code == 403 or "permission" in low:
        extra = f": {clean_msg}" if clean_msg else " (اتصال اینترنت، VPN یا دسترسی کلید API را بررسی کنید)"
        return f"دسترسی به {provider_name} رد شد (کد ۴۰۳){extra}"
    return f"خطا در ارتباط با {provider_name} (کد {code}){(': ' + clean_msg) if clean_msg else ''}"


AI_HTTP_USER_AGENT = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"


def _build_openai_compat_headers(pid: str, api_key: str) -> Dict[str, str]:
    eff = (api_key or "").strip() or ("ollama" if pid == "ollama" else "")
    hdrs: Dict[str, str] = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {eff}",
        "User-Agent": AI_HTTP_USER_AGENT,
        "Accept": "application/json",
    }
    if pid == "openrouter":
        hdrs["HTTP-Referer"] = "https://github.com/shahab-shahidi/Peyk"
        hdrs["X-Title"] = "Peyk Mail"
    return hdrs


AI_BILLING_URLS: Dict[str, str] = {
    "ollama": "https://ollama.com/library",
    "gemini": "https://aistudio.google.com/usage",
    "openrouter": "https://openrouter.ai/credits",
    "groq": "https://console.groq.com/settings/limits",
    "deepseek": "https://platform.deepseek.com/usage",
    "openai": "https://platform.openai.com/usage",
    "claude": "https://console.anthropic.com/settings/billing",
    "gapgpt": "https://gapgpt.ir",
}

AI_QUOTA_LOCK = threading.Lock()


def _load_json_setting(key: str) -> Dict[str, Any]:
    try:
        conn = get_db()
        try:
            raw = get_setting(conn, key, "")
            if raw:
                val = json.loads(raw)
                if isinstance(val, dict):
                    return val
        finally:
            conn.close()
    except Exception:
        pass
    return {}


def _save_json_setting(key: str, data: Dict[str, Any]) -> None:
    try:
        conn = get_db()
        try:
            set_setting(conn, key, json.dumps(data, ensure_ascii=False))
            conn.commit()
        finally:
            conn.close()
    except Exception:
        pass


def _parse_reset_duration_seconds(val: str) -> Optional[float]:
    """Parses rate-limit reset headers like '2h15m30s', '14m20s', '7.66s', '500ms', or ISO-8601 UTC timestamps."""
    s = (val or "").strip()
    if not s:
        return None
    # ISO-8601 timestamp (e.g. Anthropic: 2026-12-23T20:15:00Z)
    if "T" in s and ("-" in s):
        try:
            iso = s.replace("Z", "+00:00")
            dt = datetime.fromisoformat(iso)
            return max(0.0, dt.timestamp() - time.time())
        except Exception:
            pass
    # Pure number (seconds)
    if re.match(r"^\d+(?:\.\d+)?$", s):
        return float(s)
    # Go-style duration tokens: 1d2h15m30.5s, 7.66s, 500ms
    total = 0.0
    matched = False
    for num_s, unit in re.findall(r"(\d+(?:\.\d+)?)(ms|d|h|m|s)", s, re.I):
        matched = True
        v = float(num_s)
        u = unit.lower()
        if u == "d":
            total += v * 86400.0
        elif u == "h":
            total += v * 3600.0
        elif u == "m":
            total += v * 60.0
        elif u == "s":
            total += v
        elif u == "ms":
            total += v / 1000.0
    return total if matched else None


def _fmt_duration_fa(seconds: float) -> str:
    sec = max(0, int(round(seconds)))
    if sec < 60:
        return f"{max(1, sec)} ثانیه"
    mins = sec // 60
    rem_s = sec % 60
    if mins < 60:
        return f"{mins} دقیقه" if rem_s < 10 else f"{mins} دقیقه و {rem_s} ثانیه"
    hrs = mins // 60
    rem_m = mins % 60
    if hrs < 24:
        return f"{hrs} ساعت و {rem_m} دقیقه" if rem_m else f"{hrs} ساعت"
    days = hrs // 24
    rem_h = hrs % 24
    return f"{days} روز و {rem_h} ساعت" if rem_h else f"{days} روز"


def _fmt_int_sep(val: Any) -> str:
    try:
        return f"{int(float(str(val).replace(',', ''))):,}"
    except Exception:
        return str(val)


def _record_ai_usage(pid: str, total_tokens: int = 0, headers: Any = None) -> None:
    """Tracks per-provider local request/token count AND captures real-time rate-limit headers with reset timestamps."""
    clean_pid = (pid or "").strip().lower()
    if not clean_pid:
        return
    now_ts = time.time()
    with AI_QUOTA_LOCK:
        stats = _load_json_setting("ai_usage_stats_json")
        cur = dict(stats.get(clean_pid) or {})
        cur["requests"] = int(cur.get("requests") or 0) + 1
        cur["tokens"] = int(cur.get("tokens") or 0) + max(0, int(total_tokens or 0))
        cur["last_used_ts"] = int(now_ts)
        stats[clean_pid] = cur
        _save_json_setting("ai_usage_stats_json", stats)

        if headers:
            h_low = {str(k).lower(): str(v).strip() for k, v in headers.items()}
            rem_req = h_low.get("x-ratelimit-remaining-requests") or h_low.get("anthropic-ratelimit-requests-remaining")
            lim_req = h_low.get("x-ratelimit-limit-requests") or h_low.get("anthropic-ratelimit-requests-limit")
            rst_req = h_low.get("x-ratelimit-reset-requests") or h_low.get("anthropic-ratelimit-requests-reset")
            rem_tok = h_low.get("x-ratelimit-remaining-tokens") or h_low.get("anthropic-ratelimit-tokens-remaining")
            lim_tok = h_low.get("x-ratelimit-limit-tokens") or h_low.get("anthropic-ratelimit-tokens-limit")
            rst_tok = h_low.get("x-ratelimit-reset-tokens") or h_low.get("anthropic-ratelimit-tokens-reset")
            if rem_req or rem_tok:
                qcache = _load_json_setting("ai_quota_cache_json")
                entry = dict(qcache.get(clean_pid) or {})
                if rem_req:
                    entry["rem_requests"] = rem_req
                if lim_req:
                    entry["lim_requests"] = lim_req
                if rst_req:
                    entry["reset_requests_raw"] = rst_req
                    dur_r = _parse_reset_duration_seconds(rst_req)
                    if dur_r is not None:
                        entry["req_reset_ts"] = now_ts + dur_r
                        entry["req_reset_dur"] = dur_r
                if rem_tok:
                    entry["rem_tokens"] = rem_tok
                if lim_tok:
                    entry["lim_tokens"] = lim_tok
                if rst_tok:
                    entry["reset_tokens_raw"] = rst_tok
                    dur_t = _parse_reset_duration_seconds(rst_tok)
                    if dur_t is not None:
                        entry["tok_reset_ts"] = now_ts + dur_t
                        entry["tok_reset_dur"] = dur_t
                entry["rate_updated_ts"] = int(now_ts)
                qcache[clean_pid] = entry
                _save_json_setting("ai_quota_cache_json", qcache)


def _capture_quota_from_error(pid: str, err_body: str) -> None:
    """Captures exact remaining dollar quota when GapGPT/NewAPI includes `remaining quota: $ X` in error messages."""
    clean_pid = (pid or "").strip().lower()
    if not clean_pid or not err_body:
        return
    m = re.search(r"remaining\s+quota\s*:\s*\$?\s*(-?\d+(?:\.\d+)?)", err_body, re.I)
    if m:
        try:
            rem_val = float(m.group(1))
            with AI_QUOTA_LOCK:
                qcache = _load_json_setting("ai_quota_cache_json")
                entry = dict(qcache.get(clean_pid) or {})
                entry["last_remaining_usd"] = rem_val
                entry["last_remaining_ts"] = int(time.time())
                qcache[clean_pid] = entry
                _save_json_setting("ai_quota_cache_json", qcache)
        except Exception:
            pass


def _fmt_usd(val: float) -> str:
    if abs(val) < 0.01 and val != 0:
        return f"${val:.4f}"
    return f"${val:.2f}"


def fetch_provider_quota(pid: str, api_key: str, base_url: str) -> Dict[str, Any]:
    """
    Fetches live remaining balance / credit / rate-limit quota + exact reset countdown for each AI provider.
    Cleanly handles New-API/GapGPT unlimited-key sentinel ($100,000,000) and avoids noisy placeholder messages.
    """
    clean_pid = (pid or "").strip().lower()
    meta = AI_PROVIDERS_CATALOG.get(clean_pid, AI_PROVIDERS_CATALOG["openai"])
    billing_url = AI_BILLING_URLS.get(clean_pid, meta.get("key_url") or "")
    stats = _load_json_setting("ai_usage_stats_json").get(clean_pid) or {}
    qcache = _load_json_setting("ai_quota_cache_json").get(clean_pid) or {}
    local_reqs = int(stats.get("requests") or 0)
    local_toks = int(stats.get("tokens") or 0)

    base_out: Dict[str, Any] = {
        "ok": True,
        "provider": clean_pid,
        "provider_name": meta["name"],
        "billing_url": billing_url,
        "local_requests": local_reqs,
        "local_tokens": local_toks,
        "percent_remaining": None,
        "status": "hidden",
        "remaining_text": "",
        "used_text": "",
        "note": "",
    }

    # Ollama is local — no quota card needed at all
    if clean_pid == "ollama":
        base_out["status"] = "hidden"
        return base_out

    clean_key = (api_key or "").strip()
    if not clean_key:
        base_out["status"] = "no_key"
        return base_out

    def _get_json(url: str, hdrs: Dict[str, str], timeout: float = 10.0) -> Optional[Dict[str, Any]]:
        req = urllib.request.Request(url, headers=hdrs, method="GET")
        with _ai_urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            obj = json.loads(raw)
            return obj if isinstance(obj, dict) else None

    std_hdrs = {
        "Authorization": f"Bearer {clean_key}",
        "User-Agent": AI_HTTP_USER_AGENT,
        "Accept": "application/json",
    }
    if clean_pid == "openrouter":
        std_hdrs["HTTP-Referer"] = "https://github.com/shahab-shahidi/Peyk"
        std_hdrs["X-Title"] = "Peyk Mail"

    # 1. DeepSeek official balance endpoint
    if clean_pid == "deepseek":
        try:
            root = (base_url or meta["base_url"]).strip().rstrip("/")
            if root.endswith("/v1"):
                root = root[:-3]
            data = _get_json(f"{root}/user/balance", std_hdrs)
            if data and isinstance(data.get("balance_infos"), list) and data["balance_infos"]:
                parts = []
                total_num = 0.0
                for b in data["balance_infos"]:
                    cur_code = str(b.get("currency") or "USD")
                    sym = "$" if cur_code == "USD" else ("¥" if cur_code == "CNY" else f"{cur_code} ")
                    tot = float(b.get("total_balance") or 0)
                    total_num += tot
                    parts.append(f"{sym}{tot:.2f}")
                is_avail = bool(data.get("is_available", total_num > 0))
                base_out.update({
                    "status": "ok" if (is_avail and total_num > 0) else "exhausted",
                    "remaining_text": f"موجودی باقی‌مانده: {' · '.join(parts)}",
                })
                return base_out
        except Exception:
            pass

    # 2. OpenRouter official credits & key limits endpoints
    if clean_pid == "openrouter":
        root = (base_url or meta["base_url"]).strip().rstrip("/")
        try:
            cred = _get_json(f"{root}/credits", std_hdrs)
            cdata = (cred or {}).get("data") if isinstance((cred or {}).get("data"), dict) else None
            if cdata and "total_credits" in cdata:
                tot_c = float(cdata.get("total_credits") or 0)
                used_c = float(cdata.get("total_usage") or 0)
                rem_c = max(0.0, tot_c - used_c)
                if tot_c > 0:
                    pct = rem_c / tot_c * 100.0
                    base_out.update({
                        "status": "ok" if rem_c > 0 else "exhausted",
                        "percent_remaining": round(pct, 1),
                        "remaining_text": f"موجودی باقی‌مانده: {_fmt_usd(rem_c)} از {_fmt_usd(tot_c)}",
                        "used_text": f"مصرف کل: {_fmt_usd(used_c)}",
                    })
                    return base_out
        except Exception:
            pass
        try:
            kinfo = _get_json(f"{root}/key", std_hdrs)
            kdata = (kinfo or {}).get("data") if isinstance((kinfo or {}).get("data"), dict) else None
            if kdata:
                lim = kdata.get("limit")
                rem = kdata.get("limit_remaining")
                used = float(kdata.get("usage") or 0)
                if lim is not None and rem is not None and float(lim) > 0:
                    lim_f, rem_f = float(lim), float(rem)
                    pct = rem_f / lim_f * 100.0
                    base_out.update({
                        "status": "ok" if rem_f > 0 else "exhausted",
                        "percent_remaining": round(max(0.0, min(100.0, pct)), 1),
                        "remaining_text": f"سقف کلید: {_fmt_usd(rem_f)} از {_fmt_usd(lim_f)}",
                        "used_text": f"مصرف کل: {_fmt_usd(used)}",
                    })
                    return base_out
                if used > 0:
                    base_out.update({
                        "status": "ok",
                        "remaining_text": f"مصرف کل ثبت‌شده: {_fmt_usd(used)}",
                    })
                    return base_out
        except Exception:
            pass

    # 3. GapGPT (New-API / One-API — strictly guard against $100,000,000 unlimited-key sentinel!)
    if clean_pid == "gapgpt":
        root = (base_url or meta["base_url"]).strip().rstrip("/")
        base_no_v1 = root[:-3] if root.endswith("/v1") else root
        SENTINEL_LIMIT = 1_000_000.0  # One-API returns 100,000,000 for keys without per-key cap!

        # 3a. Try `/api/usage/token/` first (often returns real token quota or unlimited flag)
        for path_try in (f"{base_no_v1}/api/usage/token/", f"{base_no_v1}/v1/usage"):
            try:
                uobj = _get_json(path_try, std_hdrs, timeout=7.0)
                if not uobj:
                    continue
                udata = uobj.get("data") if isinstance(uobj.get("data"), dict) else uobj
                is_unlim = bool(udata.get("unlimited_quota"))
                rem_v = udata.get("remaining_usd", udata.get("remaining", udata.get("balance")))
                used_v = udata.get("used_usd", udata.get("total_used"))
                if rem_v is None and "total_available" in udata and "total_used" in udata:
                    rem_v = float(udata["total_available"]) / 500000.0
                    used_v = float(udata["total_used"]) / 500000.0
                if rem_v is not None and not is_unlim and float(rem_v) < SENTINEL_LIMIT:
                    rem_f = float(rem_v)
                    used_f = float(used_v or 0)
                    tot_f = max(0.0, rem_f) + max(0.0, used_f)
                    pct = (max(0.0, rem_f) / tot_f * 100.0) if tot_f > 0 else (100.0 if rem_f > 0 else 0.0)
                    base_out.update({
                        "status": "ok" if rem_f > 0.0001 else "exhausted",
                        "percent_remaining": round(max(0.0, min(100.0, pct)), 1),
                        "remaining_text": f"اعتبار باقی‌مانده: {_fmt_usd(max(0.0, rem_f))}",
                        "used_text": f"مصرف‌شده: {_fmt_usd(used_f)}" if used_v is not None else "",
                    })
                    return base_out
            except Exception:
                continue

        # 3b. Try `/v1/dashboard/billing/subscription` + `/usage`
        used_usd: Optional[float] = None
        try:
            today_s = date.today().strftime("%Y-%m-%d")
            start_s = (date.today() - timedelta(days=90)).strftime("%Y-%m-%d")
            usg = _get_json(f"{base_no_v1}/v1/dashboard/billing/usage?start_date={start_s}&end_date={today_s}", std_hdrs, timeout=7.0)
            if usg and "total_usage" in usg:
                used_usd = float(usg.get("total_usage") or 0) / 100.0
        except Exception:
            pass

        try:
            sub = _get_json(f"{base_no_v1}/v1/dashboard/billing/subscription", std_hdrs, timeout=7.0)
            if sub and ("hard_limit_usd" in sub or "system_hard_limit_usd" in sub):
                hard_lim = float(sub.get("hard_limit_usd") or sub.get("system_hard_limit_usd") or 0)
                if 0 < hard_lim < SENTINEL_LIMIT:
                    u_val = float(used_usd or 0.0)
                    rem_usd = hard_lim - u_val
                    pct = max(0.0, rem_usd) / hard_lim * 100.0
                    base_out.update({
                        "status": "ok" if rem_usd > 0.0001 else "exhausted",
                        "percent_remaining": round(max(0.0, min(100.0, pct)), 1),
                        "remaining_text": f"اعتبار باقی‌مانده: {_fmt_usd(max(0.0, rem_usd))} از {_fmt_usd(hard_lim)}",
                        "used_text": f"مصرف‌شده: {_fmt_usd(u_val)}",
                    })
                    return base_out
        except Exception:
            pass

        # 3c. Sentinel key (no per-key cap; uses account wallet) -> show REAL captured balance or real usage ONLY!
        if "last_remaining_usd" in qcache and float(qcache["last_remaining_usd"]) <= 0:
            rem_c = float(qcache["last_remaining_usd"])
            base_out.update({
                "status": "exhausted",
                "percent_remaining": 0.0,
                "remaining_text": f"اعتبار کیف پول به پایان رسیده ({_fmt_usd(rem_c)})",
                "used_text": f"مصرف کلید: {_fmt_usd(used_usd)}" if used_usd is not None else "",
            })
            return base_out

        if used_usd is not None:
            base_out.update({
                "status": "ok",
                "percent_remaining": None,
                "remaining_text": f"مصرف این کلید (۹۰ روز اخیر): {_fmt_usd(used_usd)}",
            })
            return base_out

    # 4. Rate-limit header info (Groq, OpenAI, Claude) WITH exact reset period & live countdown!
    now_ts = time.time()
    rem_req = qcache.get("rem_requests")
    lim_req = qcache.get("lim_requests")
    req_reset_ts = qcache.get("req_reset_ts")
    req_reset_dur = float(qcache.get("req_reset_dur") or 0)
    rem_tok = qcache.get("rem_tokens")
    lim_tok = qcache.get("lim_tokens")
    tok_reset_ts = qcache.get("tok_reset_ts")
    tok_reset_dur = float(qcache.get("tok_reset_dur") or 0)

    if rem_req or rem_tok:
        pct_val: Optional[float] = None
        main_txt = ""
        sub_parts: List[str] = []

        if rem_req and lim_req:
            # Infer window period: Groq requests header is Daily (RPD); otherwise infer from reset duration
            if clean_pid == "groq" or req_reset_dur > 3600:
                req_period = "روزانه"
            elif req_reset_dur > 90:
                req_period = "ساعتی"
            else:
                req_period = "دقیقه‌ای"

            if req_reset_ts and now_ts >= float(req_reset_ts):
                main_txt = f"سهمیه {req_period}: {_fmt_int_sep(lim_req)} از {_fmt_int_sep(lim_req)} درخواست (تجدید شد)"
                pct_val = 100.0
            else:
                rst_note = ""
                if req_reset_ts:
                    left_s = float(req_reset_ts) - now_ts
                    rst_note = f" · تجدید تا {_fmt_duration_fa(left_s)} دیگر"
                main_txt = f"سهمیه {req_period}: {_fmt_int_sep(rem_req)} از {_fmt_int_sep(lim_req)} درخواست{rst_note}"
                try:
                    pct_val = max(0.0, min(100.0, float(rem_req) / max(1.0, float(lim_req)) * 100.0))
                except Exception:
                    pass

        if rem_tok and lim_tok:
            if clean_pid == "groq" or (0 < tok_reset_dur <= 90):
                tok_period = "دقیقه‌ای"
            elif tok_reset_dur > 3600:
                tok_period = "روزانه"
            else:
                tok_period = "ساعتی"

            if tok_reset_ts and now_ts >= float(tok_reset_ts):
                tok_txt = f"سقف {tok_period}: {_fmt_int_sep(lim_tok)} از {_fmt_int_sep(lim_tok)} توکن (تجدید شد)"
            else:
                rst_t = ""
                if tok_reset_ts:
                    rst_t = f" · تجدید تا {_fmt_duration_fa(float(tok_reset_ts) - now_ts)} دیگر"
                tok_txt = f"سقف {tok_period}: {_fmt_int_sep(rem_tok)} از {_fmt_int_sep(lim_tok)} توکن{rst_t}"

            if main_txt:
                sub_parts.append(tok_txt)
            else:
                main_txt = tok_txt
                try:
                    pct_val = max(0.0, min(100.0, float(rem_tok) / max(1.0, float(lim_tok)) * 100.0))
                except Exception:
                    pass

        base_out.update({
            "status": "ok",
            "percent_remaining": round(pct_val, 1) if pct_val is not None else None,
            "remaining_text": main_txt,
            "used_text": " · ".join(sub_parts),
        })
        return base_out

    # 5. If provider doesn't expose balance API: show clean local usage ONLY if used, otherwise hide!
    if local_reqs > 0 or local_toks > 0:
        base_out.update({
            "status": "usage_only",
            "remaining_text": f"مصرف ثبت‌شده در پیک: {_fmt_int_sep(local_reqs)} درخواست · {_fmt_int_sep(local_toks)} توکن",
        })
        return base_out

    base_out["status"] = "hidden"
    return base_out


def _call_gemini_generate_content(
    base_url: str,
    api_key: str,
    model_id: str,
    system_prompt: str,
    gem_contents: List[Dict[str, Any]],
    temperature: Optional[float],
    provider_name: str,
) -> str:
    """
    Calls Google Gemini REST API supporting BOTH:
    - Standard Google AI Studio keys (`AIzaSy...`) via `generativelanguage.googleapis.com` (`x-goog-api-key` header)
    - Vertex AI Express Mode keys (`AQ....`) via `aiplatform.googleapis.com/v1/publishers/google/models/...:generateContent?key=...`
      with automatic fallback to `generativelanguage.googleapis.com`.
    Uses browser-compatible User-Agent (avoids SNI/WAF 403s) and reads full error payloads (4096 bytes) so
    exact Google error reasons are never hidden.
    """
    clean_key = (api_key or "").strip()
    clean_base = (base_url or "https://generativelanguage.googleapis.com/v1beta").strip().rstrip("/")
    if clean_base.endswith("/openai"):
        clean_base = clean_base[: -len("/openai")]
    clean_model = model_id[7:] if model_id.startswith("models/") else model_id
    enc_model = urllib.parse.quote(clean_model, safe="")
    enc_key = urllib.parse.quote(clean_key, safe="")
    is_aq_key = clean_key.startswith("AQ.")

    candidate_endpoints: List[Tuple[str, bool]] = []
    if is_aq_key and "generativelanguage.googleapis.com" in clean_base.lower():
        candidate_endpoints.append((f"https://aiplatform.googleapis.com/v1/publishers/google/models/{enc_model}:generateContent?key={enc_key}", False))
        candidate_endpoints.append((f"{clean_base}/models/{enc_model}:generateContent", True))
        candidate_endpoints.append((f"{clean_base}/models/{enc_model}:generateContent?key={enc_key}", False))
    else:
        candidate_endpoints.append((f"{clean_base}/models/{enc_model}:generateContent", True))
        candidate_endpoints.append((f"{clean_base}/models/{enc_model}:generateContent?key={enc_key}", False))

    def _build_payload(include_sys_inst: bool) -> Dict[str, Any]:
        contents_copy = json.loads(json.dumps(gem_contents))
        pl: Dict[str, Any] = {"contents": contents_copy}
        if include_sys_inst and (system_prompt or "").strip():
            pl["system_instruction"] = {"parts": [{"text": system_prompt}]}
        elif (not include_sys_inst) and (system_prompt or "").strip():
            if contents_copy and contents_copy[0].get("parts"):
                orig_t = str(contents_copy[0]["parts"][0].get("text") or "")
                contents_copy[0]["parts"][0]["text"] = f"{system_prompt}\n\n{orig_t}"
            else:
                contents_copy.insert(0, {"role": "user", "parts": [{"text": system_prompt}]})
        if temperature is not None:
            pl["generationConfig"] = {"temperature": temperature}
        return pl

    def _post_once(ep: str, use_hdr: bool, include_sys_inst: bool) -> Dict[str, Any]:
        hdrs = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": AI_HTTP_USER_AGENT,
        }
        if use_hdr:
            hdrs["x-goog-api-key"] = clean_key
        req = urllib.request.Request(
            ep,
            data=json.dumps(_build_payload(include_sys_inst)).encode("utf-8"),
            headers=hdrs,
            method="POST",
        )
        with _ai_urlopen(req, timeout=60) as resp:
            resp_hdrs = resp.headers
            data_g = json.loads(resp.read().decode("utf-8", errors="replace"))
        um = data_g.get("usageMetadata") if isinstance(data_g, dict) else None
        tok_g = int((um or {}).get("totalTokenCount") or 0)
        _record_ai_usage("gemini", tok_g, resp_hdrs)
        return data_g

    def _enrich_aq_hint(msg: str, code: int) -> str:
        if is_aq_key and code in (400, 401, 403, 404):
            return (
                msg
                + " — نکته: کلید شما با AQ. شروع می‌شود (کلید Vertex AI). اگر با شکن خطا می‌گیرید، در aistudio.google.com/apikey یک کلید استاندارد AIzaSy بسازید."
            )
        return msg

    best_http_err: Optional[Tuple[str, int, str, str]] = None
    for idx_ep, (ep, use_hdr) in enumerate(candidate_endpoints):
        try:
            data = _post_once(ep, use_hdr, include_sys_inst=True)
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:4096]
            except Exception:
                pass
            low_b = err_body.lower()
            if exc.code == 400 and ("developer instruction" in low_b or "system_instruction" in low_b or "system instruction" in low_b):
                try:
                    data = _post_once(ep, use_hdr, include_sys_inst=False)
                except urllib.error.HTTPError as exc2:
                    err_body2 = ""
                    try:
                        err_body2 = exc2.read().decode("utf-8", errors="replace")[:4096]
                    except Exception:
                        pass
                    if best_http_err is None or (_extract_clean_api_err_msg(err_body2) and not _extract_clean_api_err_msg(best_http_err[2])):
                        best_http_err = (ep, exc2.code, err_body2, str(exc2.reason))
                    if idx_ep + 1 < len(candidate_endpoints) and exc2.code in (400, 401, 403, 404):
                        continue
                    raise RuntimeError(_enrich_aq_hint(_format_ai_http_error(provider_name, ep, exc2.code, err_body2, str(exc2.reason)), exc2.code))
                except Exception as exc2:
                    if idx_ep + 1 < len(candidate_endpoints):
                        continue
                    raise RuntimeError(f"عدم اتصال شبکه به سرور {provider_name} ({clean_base}): {exc2}")
            else:
                if best_http_err is None or (_extract_clean_api_err_msg(err_body) and not _extract_clean_api_err_msg(best_http_err[2])):
                    best_http_err = (ep, exc.code, err_body, str(exc.reason))
                if idx_ep + 1 < len(candidate_endpoints) and exc.code in (400, 401, 403, 404):
                    continue
                raise RuntimeError(_enrich_aq_hint(_format_ai_http_error(provider_name, ep, exc.code, err_body, str(exc.reason)), exc.code))
        except Exception as exc:
            if idx_ep + 1 < len(candidate_endpoints):
                continue
            if best_http_err is not None:
                raise RuntimeError(_enrich_aq_hint(_format_ai_http_error(provider_name, *best_http_err), best_http_err[1]))
            raise RuntimeError(f"عدم اتصال شبکه به سرور {provider_name} ({clean_base}) — در صورت محدودیت اینترنت، VPN یا پروکسی هوش مصنوعی را بررسی کنید: {exc}")

        cands = data.get("candidates") or []
        if not cands:
            raise RuntimeError("پاسخ معتبری از Google Gemini دریافت نشد.")
        parts = ((cands[0].get("content") or {}).get("parts") or [])
        text = "\n".join(p.get("text", "") for p in parts if isinstance(p, dict) and p.get("text")).strip()
        if not text:
            raise RuntimeError("پاسخ Google Gemini خالی بود.")
        return text

    if best_http_err:
        raise RuntimeError(_enrich_aq_hint(_format_ai_http_error(provider_name, *best_http_err), best_http_err[1]))
    raise RuntimeError("پاسخ معتبری از Google Gemini دریافت نشد.")


def _format_ollama_error(endpoint: str, model_id: str, exc: Exception, http_code: int = 0, err_body: str = "") -> str:
    """Produces accurate, local-only diagnostic messages for Ollama (NEVER blames internet/VPN/proxy!)."""
    low_err = (f"{exc} {err_body}").lower()
    if http_code == 404 or ("model" in low_err and ("not found" in low_err or "pull" in low_err)):
        return (
            f"مدل «{model_id}» در Ollama محلی نصب نشده است. "
            f"دکمه «↻ لیست مدل‌ها» را بزنید تا مدل‌های نصب‌شده روی سیستم نمایش داده شوند "
            f"(یا در ترمینال دستور ollama pull {model_id} را اجرا کنید)."
        )
    if "timed out" in low_err or "timeout" in low_err:
        return (
            f"بارگذاری مدل محلی «{model_id}» در Ollama زمان‌بر شد. "
            f"در اجرای اول روی CPU ممکن است تا یک دقیقه طول بکشد؛ دوباره تلاش کنید یا مدل سبک‌تر مثل gemma3:4b انتخاب کنید."
        )
    if "refused" in low_err or "errno 111" in low_err or "10061" in low_err or "connection" in low_err or "urlopen error" in low_err:
        return (
            f"سرویس محلی Ollama روی {endpoint.split('/v1')[0].split('/api')[0]} پاسخ نمی‌دهد (نیازی به اینترنت یا VPN نیست). "
            f"مطمئن شوید سرویس Ollama روشن است: در ترمینال دستور «ollama serve» یا «sudo systemctl start ollama» را اجرا کنید."
        )
    clean_b = _extract_clean_api_err_msg(err_body)
    return f"خطای سرویس محلی Ollama ({model_id}): {clean_b or exc}"


def call_ai_chat(
    provider: str,
    api_key: str,
    base_url: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    temperature: Optional[float] = 0.25,
) -> str:
    """
    Unified independent AI chat caller supporting:
    - ChatGPT (OpenAI native /v1/chat/completions)
    - Google Gemini (Native /v1beta/models/{model}:generateContent)
    - Anthropic Claude (Native /v1/messages)
    - GapGPT (OpenAI-compatible /v1/chat/completions)
    """
    pid = (provider or "openai").strip().lower()
    meta = AI_PROVIDERS_CATALOG.get(pid, AI_PROVIDERS_CATALOG["openai"])
    model_id = (model or meta["default_model"]).strip() or meta["default_model"]
    api_format = meta["api_format"]

    if _provider_needs_key(pid) and (not api_key or not api_key.strip()):
        raise RuntimeError(f"کلید API برای {meta['name']} وارد نشده است. در تنظیمات ← هوش مصنوعی کلید را ذخیره کنید.")
    eff_key = (api_key or "").strip() or ("ollama" if pid == "ollama" else "")

    # 1. Native Google Gemini REST API (x-goog-api-key header — supports both AQ. and AIza... keys!)
    if api_format == "gemini":
        return _call_gemini_generate_content(
            base_url=base_url or meta["base_url"],
            api_key=api_key,
            model_id=model_id,
            system_prompt=system_prompt,
            gem_contents=[{"role": "user", "parts": [{"text": user_prompt}]}],
            temperature=temperature,
            provider_name=meta["name"],
        )

    # 2. Native Anthropic Claude API
    if api_format == "anthropic":
        endpoint = _resolve_provider_url(base_url or meta["base_url"], "messages")
        payload_ant: Dict[str, Any] = {
            "model": model_id,
            "max_tokens": 4096,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }
        if temperature is not None:
            payload_ant["temperature"] = temperature
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload_ant).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-api-key": api_key.strip(),
                "anthropic-version": "2023-06-01",
                "User-Agent": "Peyk/1.0",
            },
            method="POST",
        )
        try:
            with _ai_urlopen(req, timeout=60) as resp:
                resp_hdrs = resp.headers
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            u_a = data.get("usage") if isinstance(data, dict) else None
            tok_a = int((u_a or {}).get("input_tokens") or 0) + int((u_a or {}).get("output_tokens") or 0)
            _record_ai_usage(pid, tok_a, resp_hdrs)
            blocks = data.get("content") or []
            parts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            text = "\n".join(parts).strip()
            if not text:
                raise RuntimeError("پاسخ Anthropic Claude خالی بود.")
            return text
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            raise RuntimeError(_format_ai_http_error(meta["name"], endpoint, exc.code, err_body, str(exc.reason)))
        except Exception as exc:
            raise RuntimeError(f"عدم اتصال شبکه به سرور {meta['name']} ({endpoint}) — در صورت محدودیت اینترنت، VPN یا پروکسی سیستم را بررسی کنید: {exc}")

    # 3. OpenAI / GapGPT Chat Completions API
    endpoint = _resolve_provider_url(base_url or meta["base_url"], "chat/completions")

    def _send_openai(use_temp: bool) -> str:
        payload_oai: Dict[str, Any] = {
            "model": model_id,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if use_temp and temperature is not None:
            payload_oai["temperature"] = temperature
        if pid == "ollama":
            payload_oai["options"] = {"num_ctx": 2048}
            payload_oai["keep_alive"] = "2m"
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload_oai).encode("utf-8"),
            headers=_build_openai_compat_headers(pid, eff_key),
            method="POST",
        )
        req_to = 180 if pid == "ollama" else 60
        with _ai_urlopen(req, timeout=req_to) as resp:
            resp_hdrs = resp.headers
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        u_obj = data.get("usage") if isinstance(data, dict) else None
        tok_n = int((u_obj or {}).get("total_tokens") or 0)
        _record_ai_usage(pid, tok_n, resp_hdrs)
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"پاسخ معتبری از {meta['name']} دریافت نشد.")
        content = ((choices[0].get("message") or {}).get("content") or "").strip()
        if not content:
            raise RuntimeError(f"پاسخ دریافتی از {meta['name']} خالی بود.")
        return content

    try:
        return _send_openai(use_temp=True)
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        if exc.code == 400 and "temperature" in err_body.lower():
            try:
                return _send_openai(use_temp=False)
            except Exception as exc2:
                raise RuntimeError(f"خطای {meta['name']}: {exc2}")
        if pid == "ollama":
            raise RuntimeError(_format_ollama_error(endpoint, model_id, exc, http_code=exc.code, err_body=err_body))
        _capture_quota_from_error(pid, err_body)
        raise RuntimeError(_format_ai_http_error(meta["name"], endpoint, exc.code, err_body, str(exc.reason)))
    except Exception as exc:
        if pid == "ollama":
            raise RuntimeError(_format_ollama_error(endpoint, model_id, exc))
        raise RuntimeError(f"عدم اتصال شبکه به سرور {meta['name']} ({endpoint}) — در صورت محدودیت اینترنت، VPN یا پروکسی سیستم را بررسی کنید: {exc}")


def call_ai_conversation(
    provider: str,
    api_key: str,
    base_url: str,
    model: str,
    system_prompt: str,
    history_messages: List[Dict[str, str]],
    temperature: Optional[float] = 0.3,
) -> str:
    """
    Native multi-turn conversation caller supporting all 4 independent providers:
    - ChatGPT (OpenAI /v1/chat/completions)
    - Google Gemini (/v1beta/models/{model}:generateContent)
    - Anthropic Claude (/v1/messages)
    - GapGPT (OpenAI-compatible /v1/chat/completions)
    """
    pid = (provider or "openai").strip().lower()
    meta = AI_PROVIDERS_CATALOG.get(pid, AI_PROVIDERS_CATALOG["openai"])
    model_id = (model or meta["default_model"]).strip() or meta["default_model"]
    api_format = meta["api_format"]

    if _provider_needs_key(pid) and (not api_key or not api_key.strip()):
        raise RuntimeError(f"کلید API برای {meta['name']} وارد نشده است. در تنظیمات ← هوش مصنوعی کلید را ذخیره کنید.")
    eff_key = (api_key or "").strip() or ("ollama" if pid == "ollama" else "")

    cleaned_msgs: List[Dict[str, str]] = []
    for m in history_messages[-16:]:
        role = "assistant" if m.get("role") == "assistant" else "user"
        content = str(m.get("content") or "").strip()
        if not content:
            continue
        cleaned_msgs.append({"role": role, "content": content[:6000]})
    if not cleaned_msgs:
        raise RuntimeError("پیامی برای ارسال به هوش مصنوعی وجود ندارد.")

    # 1. Native Google Gemini REST API (x-goog-api-key header — supports both AQ. and AIza... keys!)
    if api_format == "gemini":
        gem_contents = []
        for m in cleaned_msgs:
            g_role = "model" if m["role"] == "assistant" else "user"
            gem_contents.append({"role": g_role, "parts": [{"text": m["content"]}]})
        return _call_gemini_generate_content(
            base_url=base_url or meta["base_url"],
            api_key=api_key,
            model_id=model_id,
            system_prompt=system_prompt,
            gem_contents=gem_contents,
            temperature=temperature,
            provider_name=meta["name"],
        )

    # 2. Native Anthropic Claude API
    if api_format == "anthropic":
        endpoint = _resolve_provider_url(base_url or meta["base_url"], "messages")
        # Anthropic requires alternating user/assistant messages starting with user
        ant_msgs: List[Dict[str, str]] = []
        for m in cleaned_msgs:
            if not ant_msgs and m["role"] != "user":
                continue
            if ant_msgs and ant_msgs[-1]["role"] == m["role"]:
                ant_msgs[-1]["content"] += "\n\n" + m["content"]
            else:
                ant_msgs.append({"role": m["role"], "content": m["content"]})
        if not ant_msgs:
            ant_msgs = [{"role": "user", "content": cleaned_msgs[-1]["content"]}]

        payload_ant: Dict[str, Any] = {
            "model": model_id,
            "max_tokens": 4096,
            "system": system_prompt,
            "messages": ant_msgs,
        }
        if temperature is not None:
            payload_ant["temperature"] = temperature
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload_ant).encode("utf-8"),
            headers={
                "Content-Type": "application/json",
                "x-api-key": api_key.strip(),
                "anthropic-version": "2023-06-01",
                "User-Agent": "Peyk/1.0",
            },
            method="POST",
        )
        try:
            with _ai_urlopen(req, timeout=60) as resp:
                resp_hdrs = resp.headers
                data = json.loads(resp.read().decode("utf-8", errors="replace"))
            u_a = data.get("usage") if isinstance(data, dict) else None
            tok_a = int((u_a or {}).get("input_tokens") or 0) + int((u_a or {}).get("output_tokens") or 0)
            _record_ai_usage(pid, tok_a, resp_hdrs)
            blocks = data.get("content") or []
            parts = [b.get("text", "") for b in blocks if isinstance(b, dict) and b.get("type") == "text"]
            text = "\n".join(parts).strip()
            if not text:
                raise RuntimeError("پاسخ Anthropic Claude خالی بود.")
            return text
        except urllib.error.HTTPError as exc:
            err_body = ""
            try:
                err_body = exc.read().decode("utf-8", errors="replace")[:400]
            except Exception:
                pass
            raise RuntimeError(_format_ai_http_error(meta["name"], endpoint, exc.code, err_body, str(exc.reason)))
        except Exception as exc:
            raise RuntimeError(f"عدم اتصال شبکه به سرور {meta['name']} ({endpoint}): {exc}")

    # 3. OpenAI / GapGPT Chat Completions API
    endpoint = _resolve_provider_url(base_url or meta["base_url"], "chat/completions")
    oai_msgs = [{"role": "system", "content": system_prompt}, *cleaned_msgs]

    def _send_oai(use_temp: bool) -> str:
        payload_oai: Dict[str, Any] = {"model": model_id, "messages": oai_msgs}
        if use_temp and temperature is not None:
            payload_oai["temperature"] = temperature
        if pid == "ollama":
            payload_oai["options"] = {"num_ctx": 2048}
            payload_oai["keep_alive"] = "2m"
        req = urllib.request.Request(
            endpoint,
            data=json.dumps(payload_oai).encode("utf-8"),
            headers=_build_openai_compat_headers(pid, eff_key),
            method="POST",
        )
        req_to = 180 if pid == "ollama" else 60
        with _ai_urlopen(req, timeout=req_to) as resp:
            resp_hdrs = resp.headers
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        u_obj = data.get("usage") if isinstance(data, dict) else None
        tok_n = int((u_obj or {}).get("total_tokens") or 0)
        _record_ai_usage(pid, tok_n, resp_hdrs)
        choices = data.get("choices") or []
        if not choices:
            raise RuntimeError(f"پاسخ معتبری از {meta['name']} دریافت نشد.")
        content = ((choices[0].get("message") or {}).get("content") or "").strip()
        if not content:
            raise RuntimeError(f"پاسخ دریافتی از {meta['name']} خالی بود.")
        return content

    try:
        return _send_oai(use_temp=True)
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")[:400]
        except Exception:
            pass
        if exc.code == 400 and "temperature" in err_body.lower():
            try:
                return _send_oai(use_temp=False)
            except Exception as exc2:
                raise RuntimeError(f"خطای {meta['name']}: {exc2}")
        if pid == "ollama":
            raise RuntimeError(_format_ollama_error(endpoint, model_id, exc, http_code=exc.code, err_body=err_body))
        _capture_quota_from_error(pid, err_body)
        raise RuntimeError(_format_ai_http_error(meta["name"], endpoint, exc.code, err_body, str(exc.reason)))
    except Exception as exc:
        if pid == "ollama":
            raise RuntimeError(_format_ollama_error(endpoint, model_id, exc))
        raise RuntimeError(f"عدم اتصال شبکه به سرور {meta['name']} ({endpoint}): {exc}")


_NON_CHAT_MODEL_TOKENS = (
    "whisper", "tts", "audio", "speech", "transcribe", "realtime", "live",
    "dall-e", "gpt-image", "imagen", "veo", "sora", "lyria", "flux", "midjourney",
    "stable-diffusion", "sdxl", "kling", "suno", "udio", "music", "video",
    "embed", "embedding", "rerank", "moderation", "guard", "safeguard",
    "playai", "orpheus", "canopylabs", "babbage", "davinci", "curie", "ada",
    "robotics", "computer-use", "deep-research", "customtools", "aqa", "learnlm",
    "image-gen", "image-preview", "-image", "vision-preview", "ocr", "3d",
    "codex", "instruct-0914", "search-preview", "search-api", "ft:",
)

_RETIRED_EXACT_OR_PREFIX = {
    "gemini": (
        "gemini-1.0", "gemini-1.5", "gemini-2.0", "gemini-pro", "gemini-pro-vision",
        "gemini-ultra", "gemma-2-", "gemma-1-",
    ),
    "groq": (
        "gemma2-9b-it", "gemma-7b-it", "deepseek-r1-distill-llama-70b",
        "qwen/qwen3-32b", "qwen-qwq-32b", "qwen-2.5-", "llama3-8b-8192",
        "llama3-70b-8192", "mixtral-8x7b-32768", "llama-3.2-", "llama-3.1-70b",
    ),
    "openai": (
        "gpt-3.5", "gpt-4-0314", "gpt-4-0613", "gpt-4-32k", "gpt-4-vision",
        "gpt-4-1106", "gpt-4-0125", "text-davinci", "text-curie", "text-babbage", "text-ada",
    ),
    "claude": (
        "claude-2", "claude-instant", "claude-3-opus-20240229",
        "claude-3-sonnet-20240229", "claude-3-haiku-20240307", "claude-3-5-sonnet-20240620",
    ),
    "deepseek": (
        "deepseek-coder",
    ),
    "gapgpt": (
        "gpt-3.5", "gemini-1.0", "gemini-1.5", "gemini-2.0", "claude-2", "claude-instant",
    ),
    "openrouter": (
        "google/gemini-pro", "google/gemini-1.0", "google/gemini-1.5", "google/gemini-2.0",
        "openai/gpt-3.5", "anthropic/claude-2", "anthropic/claude-instant",
    ),
}


def _is_usable_chat_model(pid: str, mid: str, item: Any = None, api_key: str = "") -> bool:
    """Strictly filters out deprecated, retired, experimental-dead, and non-chat (audio/image/video/embedding) models across all 8 providers."""
    clean_id = (mid or "").strip()
    if not clean_id:
        return False
    low = clean_id.lower()

    # 1. Inspect metadata flags if dict item was returned by provider API
    if isinstance(item, dict):
        if item.get("active") is False or item.get("deprecated") is True:
            return False
        desc_low = str(item.get("description") or "").lower()
        if any(w in desc_low for w in ("deprecated", "discontinued", "has been retired", "will be shut down", "legacy model", "no longer supported")):
            return False
        if pid == "openrouter":
            arch = item.get("architecture")
            if isinstance(arch, dict):
                out_mods = arch.get("output_modalities")
                if isinstance(out_mods, list) and out_mods and "text" not in [str(x).lower() for x in out_mods]:
                    return False

    # 2. Ollama only needs embedding/audio filter (user explicitly pulled what they want!)
    if pid == "ollama":
        if any(tok in low for tok in ("embed", "bge-", "all-minilm", "rerank", "whisper")):
            return False
        return True

    # 3. Universal non-chat / non-text blocklist
    if any(tok in low for tok in _NON_CHAT_MODEL_TOKENS):
        return False

    # 4. Provider-specific retired prefixes
    for bad_p in _RETIRED_EXACT_OR_PREFIX.get(pid, ()):
        if low == bad_p or low.startswith(bad_p):
            return False

    # 5. Provider-specific strict active-chat allow rules
    if pid == "gemini":
        # Exclude old snapshot numbers (-001, -002), -exp experimental builds, and tuning/thinking-exp relics
        if re.search(r"(?:-00[12]|-exp(?:-|$)|-thinking-exp|-tuning)", low):
            return False
        # Exclude Vertex-incompatible aliases/gemma when using an AQ. Vertex AI Express key
        if (api_key or "").strip().startswith("AQ."):
            if low.startswith("gemma-") or low.endswith("-latest"):
                return False
        # Only keep current active Gemini 2.5+ / 3+ / 4+ / latest / Gemma 3+ text models
        if not (
            low.startswith(("gemini-2.5", "gemini-3", "gemini-4", "gemma-3-", "gemma-4-"))
            or low in ("gemini-flash-latest", "gemini-pro-latest", "gemini-flash-lite-latest")
        ):
            return False
        # Skip tiny experimental gemma-3n / 1b models if desired? Keep gemma-3-4b/12b/27b-it cleanly
        if low.startswith("gemma-3-") and not low.endswith("-it"):
            return False
        return True

    if pid == "openai":
        # Only allow OpenAI chat/reasoning families
        if not low.startswith(("gpt-4", "gpt-5", "gpt-6", "o1", "o3", "o4", "chatgpt-")):
            return False
        # Exclude legacy instruct/base/dated-duplicate clutter (keep clean aliases unless no base)
        if "-instruct" in low or "-base" in low:
            return False
        return True

    if pid == "claude":
        return low.startswith("claude-")

    if pid == "deepseek":
        return low.startswith("deepseek-")

    return True


def _rank_provider_models(pid: str, models: List[str]) -> List[str]:
    """Sorts live models so the strongest, newest, most reliable chat models appear first."""
    if not models:
        return models

    if pid == "gemini":
        def _gem_key(m: str) -> Tuple[int, str]:
            lm = m.lower()
            if lm == "gemini-2.5-flash":
                return (0, lm)
            if lm == "gemini-2.5-flash-lite":
                return (1, lm)
            if lm == "gemini-2.5-pro":
                return (2, lm)
            if lm.startswith("gemini-3"):
                return (3, lm)
            if lm.startswith("gemini-2.5"):
                return (4, lm)
            if lm.endswith("-latest"):
                return (5, lm)
            if lm.startswith("gemma-3-27b"):
                return (6, lm)
            if lm.startswith("gemma-"):
                return (7, lm)
            return (8, lm)
        return sorted(models, key=_gem_key)

    if pid == "groq":
        def _groq_key(m: str) -> Tuple[int, str]:
            lm = m.lower()
            if "gpt-oss-120b" in lm:
                return (0, lm)
            if "gpt-oss-20b" in lm:
                return (1, lm)
            if "qwen" in lm:
                return (2, lm)
            if "muse" in lm or "kimi" in lm:
                return (3, lm)
            if "llama" in lm:
                return (4, lm)
            return (5, lm)
        return sorted(models, key=_groq_key)

    if pid == "openai":
        # Collapse dated snapshots like `gpt-4o-2024-08-06` when base alias `gpt-4o` is already present
        mset = set(models)
        deduped = []
        for m in models:
            m_base = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", m)
            if m_base != m and m_base in mset:
                continue
            deduped.append(m)
        def _oai_key(m: str) -> Tuple[int, str]:
            lm = m.lower()
            if lm.startswith("gpt-5"):
                return (0, lm)
            if lm.startswith("gpt-4.1"):
                return (1, lm)
            if lm.startswith("gpt-4o"):
                return (2, lm)
            if lm.startswith(("o4", "o3", "o1")):
                return (3, lm)
            return (4, lm)
        return sorted(deduped, key=_oai_key)

    if pid == "openrouter":
        def _or_key(m: str) -> Tuple[int, str]:
            lm = m.lower()
            is_free = lm.endswith(":free")
            if is_free and any(k in lm for k in ("gemma-3", "qwen", "deepseek", "llama-3.3")):
                return (0, lm)
            if is_free:
                return (1, lm)
            return (2, lm)
        return sorted(models, key=_or_key)

    if pid == "claude":
        def _cl_key(m: str) -> Tuple[int, str]:
            lm = m.lower()
            if "4-5" in lm or "4.5" in lm or "4-6" in lm:
                return (0, lm)
            if "sonnet-4" in lm or "opus-4" in lm or "haiku-4" in lm:
                return (1, lm)
            if "3-7" in lm:
                return (2, lm)
            return (3, lm)
        return sorted(models, key=_cl_key)

    return models


def fetch_provider_models(provider: str, api_key: str, base_url: str) -> List[str]:
    """Fetches, filters, and ranks ONLY active chat-capable models from all 8 providers."""
    pid = (provider or "openai").strip().lower()
    meta = AI_PROVIDERS_CATALOG.get(pid, AI_PROVIDERS_CATALOG["openai"])

    if meta["api_format"] == "ollama":
        clean_base = (base_url or meta["base_url"]).strip().rstrip("/")
        if clean_base.endswith("/v1"):
            clean_base = clean_base[:-3]
        endpoint = f"{clean_base}/api/tags"
        req = urllib.request.Request(endpoint, headers={"User-Agent": AI_HTTP_USER_AGENT}, method="GET")
        with _ai_urlopen(req, timeout=8) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        models: List[str] = []
        for item in (data.get("models") or []):
            if isinstance(item, dict) and item.get("name"):
                nm = str(item["name"]).strip()
                if _is_usable_chat_model("ollama", nm, item) and nm not in models:
                    models.append(nm)
        return models

    if meta["api_format"] == "gemini":
        clean_key = (api_key or "").strip()
        clean_base = (base_url or meta["base_url"]).strip().rstrip("/")
        if clean_base.endswith("/openai"):
            clean_base = clean_base[: -len("/openai")]
        endpoint = f"{clean_base}/models?pageSize=200"
        req = urllib.request.Request(
            endpoint,
            headers={"x-goog-api-key": clean_key, "User-Agent": AI_HTTP_USER_AGENT, "Accept": "application/json"},
            method="GET",
        )
        with _ai_urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        models = []
        for item in (data.get("models") or []):
            if not isinstance(item, dict):
                continue
            methods = item.get("supportedGenerationMethods") or []
            if methods and "generateContent" not in methods:
                continue
            name = (item.get("name") or "").strip()
            if name.startswith("models/"):
                name = name[7:]
            if name and _is_usable_chat_model("gemini", name, item, api_key=clean_key) and name not in models:
                models.append(name)
        return _rank_provider_models("gemini", models)

    endpoint = _resolve_provider_url(base_url or meta["base_url"], "models")
    headers = {"User-Agent": AI_HTTP_USER_AGENT, "Accept": "application/json"}
    if meta["api_format"] == "anthropic":
        headers["x-api-key"] = api_key.strip()
        headers["anthropic-version"] = "2023-06-01"
    else:
        headers["Authorization"] = f"Bearer {(api_key or '').strip() or 'ollama'}"
        if pid == "openrouter":
            headers["HTTP-Referer"] = "https://github.com/shahab-shahidi/Peyk"
            headers["X-Title"] = "Peyk Mail"

    req = urllib.request.Request(endpoint, headers=headers, method="GET")
    with _ai_urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8", errors="replace"))
    raw_list = data.get("data") if isinstance(data, dict) else data
    models = []
    if isinstance(raw_list, list):
        for item in raw_list:
            mid = item.get("id") if isinstance(item, dict) else (str(item) if item else "")
            if mid:
                if mid.startswith("models/"):
                    mid = mid[7:]
                if _is_usable_chat_model(pid, mid, item, api_key=api_key) and mid not in models:
                    models.append(mid)
    return _rank_provider_models(pid, models)


def _unescape_json_fragment(s: str) -> str:
    if not s:
        return ""
    out = s.replace("\\r\\n", "\n").replace("\\n", "\n").replace("\\r", "\n").replace("\\t", " ")
    out = out.replace('\\"', '"').replace("\\/", "/").replace("\\\\", "\\")
    return out


def _sanitize_translated_text(text: str, is_subject: bool = False) -> str:
    """Removes any residual JSON escapes, MSO conditional comments, VML tags, or excessive blank lines."""
    if not text:
        return ""
    s = str(text)
    if "\\r\\n" in s or ("\\n" in s and "\n" not in s):
        s = _unescape_json_fragment(s)
    s = re.sub(r"(?is)<!--\[if[^\]]*\]>.*?<!\[endif\]-->", " ", s)
    s = re.sub(r"(?is)<!--.*?-->", " ", s)
    s = re.sub(r"(?is)<!\[if[^\]]*\]>|<!\[endif\]>", " ", s)
    s = re.sub(r"(?is)</?(?:v|o|w):[^>]+>", " ", s)
    s = html_mod.unescape(s)
    s = re.sub(r"[\u034f\u200b\ufeff\u00ad]+", "", s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    if is_subject:
        return re.sub(r"\s+", " ", s).strip()
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.split("\n")]
    out_lines: List[str] = []
    blank_run = 0
    for ln in lines:
        if not ln:
            blank_run += 1
            if blank_run <= 1 and out_lines:
                out_lines.append("")
        else:
            blank_run = 0
            out_lines.append(ln)
    return "\n".join(out_lines).strip()


def _is_corrupted_translation(text: str) -> bool:
    """Detects corrupted cached translations (raw leaked JSON keys, literal \\r\\n, or raw MSO HTML comments)."""
    s = (text or "").strip()
    if not s:
        return True
    if ('"subject"' in s and '"body"' in s) or re.match(r'^[\{\}]\s*"(?:subject|body)"\s*:', s):
        return True
    if "\\r\\n" in s or "<!--[if" in s.lower() or "<v:roundrect" in s.lower():
        return True
    return False


def _parse_subject_body_output(content: str, fallback_subject: str) -> Tuple[str, str]:
    """
    Bulletproof extractor for (subject, body) from LLM output:
    1. Strict JSON {"subject": "...", "body": "..."} (with or without ```json fences).
    2. Resilient partial/malformed JSON recovery (handles truncated output or unescaped inner quotes).
    3. Labeled text fallback (SUBJECT:/BODY: or موضوع:/متن:).
    Always returns clean human-readable text with ZERO raw JSON artifacts or literal \\r\\n escapes.
    """
    raw = (content or "").strip()
    clean = re.sub(r"^```[a-zA-Z]*\s*", "", raw)
    clean = re.sub(r"\s*```$", "", clean).strip()

    json_candidate = clean
    if not json_candidate.startswith("{"):
        m_json = re.search(r"\{[\s\S]*\}", clean)
        if m_json:
            json_candidate = m_json.group(0)
    if json_candidate.startswith("{"):
        try:
            obj = json.loads(json_candidate)
            if isinstance(obj, dict) and ("body" in obj or "subject" in obj):
                j_subj = _sanitize_translated_text(str(obj.get("subject") or ""), is_subject=True) or (fallback_subject or "").strip()
                j_body = _sanitize_translated_text(str(obj.get("body") or ""), is_subject=False)
                if j_body or j_subj:
                    return j_subj, j_body
        except Exception:
            pass

    if re.search(r'"(?:subject|body)"\s*:', clean):
        rec_subj = (fallback_subject or "").strip()
        rec_body = ""
        ms = re.search(r'"subject"\s*:\s*"((?:\\.|[^"\\])*)"', clean)
        if ms:
            cand_s = _sanitize_translated_text(_unescape_json_fragment(ms.group(1)), is_subject=True)
            if cand_s:
                rec_subj = cand_s
        mb = re.search(r'"body"\s*:\s*"([\s\S]*)$', clean)
        if mb:
            b_frag = mb.group(1).strip()
            b_frag = re.sub(r'"\s*,?\s*\}?\s*$', "", b_frag)
            rec_body = _sanitize_translated_text(_unescape_json_fragment(b_frag), is_subject=False)
        if rec_body:
            return rec_subj, rec_body

    out_subj = (fallback_subject or "").strip()
    out_body = clean
    m_subj = re.search(r"(?im)^\s*[*_#\s]*(?:SUBJECT|Title|موضوع|عنوان)\s*[*_]*\s*[:：]\s*(.+?)\s*$", clean)
    m_body = re.search(r"(?is)^\s*[*_#\s]*(?:BODY|Message|متن(?:\s+ایمیل)?)\s*[*_]*\s*[:：]\s*\n?(.*)$", clean, re.M)
    if m_subj:
        cand_s = re.sub(r"^\*+|\*+$", "", m_subj.group(1).strip()).strip()
        if cand_s:
            out_subj = cand_s
    if m_body:
        out_body = m_body.group(1).strip()
    elif m_subj:
        out_body = (clean[: m_subj.start()] + clean[m_subj.end() :]).strip()
        out_body = re.sub(r"(?im)^\s*[*_#\s]*(?:BODY|Message|متن(?:\s+ایمیل)?)\s*[*_]*\s*[:：]\s*", "", out_body, count=1).strip()
    return _sanitize_translated_text(out_subj, is_subject=True), _sanitize_translated_text(out_body, is_subject=False)


def call_ai_translate(
    provider: str,
    api_key: str,
    base_url: str,
    model: str,
    subject: str,
    body_text: str,
    target_lang: str = "fa",
) -> Tuple[str, str]:
    """Translates BOTH email subject and body strictly into any of the 13 supported languages."""
    lang_name = LANG_ENGLISH_NAMES.get(target_lang, "Persian (Farsi)")
    clipped_body = (body_text or "").strip()[:10000]
    clean_subj = (subject or "").strip()

    prompt_user = (
        f"Translate BOTH the email subject AND the email body completely into natural, fluent {lang_name}.\n"
        f"CRITICAL RULES:\n"
        f"1. You MUST translate the subject into {lang_name} — NEVER leave the subject in the original language.\n"
        f"2. You MUST translate the entire body into {lang_name} preserving paragraph breaks.\n"
        f"3. Keep personal names, email addresses, tracking codes, and URLs accurate.\n"
        f"4. Return ONLY a valid JSON object with exactly two string keys: \"subject\" and \"body\" (no markdown fences, no extra text).\n\n"
        f"Input JSON:\n"
        + json.dumps({"subject": clean_subj, "body": clipped_body}, ensure_ascii=False)
    )

    content = call_ai_chat(
        provider=provider,
        api_key=api_key,
        base_url=base_url,
        model=model,
        system_prompt=f"You are an expert email translator. Always translate BOTH subject and body strictly into {lang_name} and output valid JSON {{\"subject\": \"...\", \"body\": \"...\"}}.",
        user_prompt=prompt_user,
        temperature=0.2,
    )
    return _parse_subject_body_output(content, clean_subj)


def call_ai_compose(
    provider: str,
    api_key: str,
    base_url: str,
    model: str,
    instruction: str,
    mode: str = "draft",
    language: str = "fa",
    tone: str = "professional",
    current_subject: str = "",
    current_body: str = "",
    recipient: str = "",
    reply_context: str = "",
) -> Tuple[str, str]:
    """
    Drafts, polishes, shortens, formalizes, or translates an email in ANY of the 13 languages.
    - When mode == 'translate' (or legacy 'translate_en'/'translate_fa'):
      STRICTLY translates current_subject + current_body (ignoring any stale prompt language!)
      into the exact requested target language.
    - When mode == 'draft': strictly follows the explicit output `language`.
    """
    eff_mode = (mode or "draft").strip().lower()
    eff_lang = (language or "fa").strip().lower()
    if eff_mode == "translate_en":
        eff_mode = "translate"
        eff_lang = "en"
    elif eff_mode == "translate_fa":
        eff_mode = "translate"
        eff_lang = "fa"

    if eff_mode == "translate":
        target_code = eff_lang if eff_lang in LANG_ENGLISH_NAMES else "en"
        src_subj = current_subject.strip()
        src_body = current_body.strip() or instruction.strip()
        return call_ai_translate(
            provider=provider,
            api_key=api_key,
            base_url=base_url,
            model=model,
            subject=src_subj,
            body_text=src_body,
            target_lang=target_code,
        )

    tone_map = {
        "professional": "polite, clear, and professional",
        "academic": "formal, respectful, and academic (suitable for university/journal correspondence)",
        "friendly": "warm, friendly, and approachable",
        "concise": "brief, crisp, and straight to the point",
    }

    if eff_mode in ("polish", "shorter", "more_formal"):
        action_rules = {
            "polish": "Rewrite and polish the existing email draft below to make it clearer, smoother, natural, and error-free while preserving every detail.",
            "shorter": "Make the existing email draft below noticeably more concise and direct while keeping all key points and politeness.",
            "more_formal": "Rewrite the existing email draft below in a more formal, respectful, polished tone suitable for official or academic correspondence.",
        }
        lang_rule = (
            f"Write the output strictly in {LANG_ENGLISH_NAMES[eff_lang]}."
            if eff_lang in LANG_ENGLISH_NAMES
            else "Keep the exact same language as the existing email draft."
        )
        sys_prompt = (
            "You are an expert email editor inside Peyk email client. "
            f"{action_rules[eff_mode]} {lang_rule} "
            "Return ONLY the revised email in this exact format with no extra commentary or markdown fences:\n"
            "SUBJECT: <email subject>\n"
            "BODY:\n"
            "<revised email body>"
        )
        parts = []
        if current_subject.strip():
            parts.append(f"Current Subject: {current_subject.strip()}")
        parts.append(f"Current Email Draft:\n{(current_body.strip() or instruction.strip())[:8000]}")
        if instruction.strip() and current_body.strip():
            parts.append(f"Extra note from user: {instruction.strip()}")
        content = call_ai_chat(
            provider=provider,
            api_key=api_key,
            base_url=base_url,
            model=model,
            system_prompt=sys_prompt,
            user_prompt="\n\n".join(parts),
            temperature=0.3,
        )
        return _parse_subject_body_output(content, current_subject)

    # Default: mode == "draft"
    target_lang_name = LANG_ENGLISH_NAMES.get(eff_lang, "Persian (Farsi)")
    sys_prompt = (
        "You are an expert email writing assistant inside Peyk email client. "
        "Draft a complete, ready-to-send email based on the user's request. "
        f"MANDATORY OUTPUT LANGUAGE: You MUST write BOTH the SUBJECT and the BODY strictly in fluent, natural {target_lang_name} "
        f"(even if the user's request is written in another language). "
        f"Tone: {tone_map.get(tone, tone_map['professional'])}. "
        "Return ONLY the email in this exact format with no extra commentary or markdown fences:\n"
        f"SUBJECT: <concise email subject in {target_lang_name}>\n"
        "BODY:\n"
        f"<ready-to-send email body in {target_lang_name}>"
    )

    parts = [f"User request: {(instruction or '').strip()}"]
    if recipient.strip():
        parts.append(f"Recipient: {recipient.strip()}")
    if current_subject.strip():
        parts.append(f"Current subject: {current_subject.strip()}")
    if current_body.strip():
        parts.append(f"Existing text in editor:\n{current_body.strip()[:4000]}")
    if reply_context.strip():
        parts.append(f"Original email being replied to:\n{reply_context.strip()[:4000]}")

    content = call_ai_chat(
        provider=provider,
        api_key=api_key,
        base_url=base_url,
        model=model,
        system_prompt=sys_prompt,
        user_prompt="\n\n".join(parts),
        temperature=0.35,
    )
    return _parse_subject_body_output(content, current_subject)


# ---------------------------------------------------------------------------
# Google OAuth 2.0 Helper (Single Login for Gmail IMAP/SMTP + Google Calendar!)
# ---------------------------------------------------------------------------

def get_google_oauth_client(conn: Optional[sqlite3.Connection] = None) -> Tuple[str, str]:
    own = conn is None
    if own:
        conn = get_db()
    try:
        cid = (get_setting(conn, "google_oauth_client_id", "") or os.environ.get("PEYK_GOOGLE_CLIENT_ID", "")).strip()
        csec = (get_setting(conn, "google_oauth_client_secret", "") or os.environ.get("PEYK_GOOGLE_CLIENT_SECRET", "")).strip()
        if not cid:
            for cand in (APP_DIR / "google_oauth.json", DATA_DIR / "google_oauth.json"):
                if cand.exists():
                    try:
                        obj = json.loads(cand.read_text(encoding="utf-8"))
                        inner = obj.get("installed") or obj.get("web") or obj
                        cid = (inner.get("client_id") or "").strip()
                        csec = (inner.get("client_secret") or "").strip()
                        if cid:
                            break
                    except Exception:
                        pass
        return cid, csec
    finally:
        if own:
            conn.close()


def refresh_google_access_token(account_id: int) -> str:
    """Returns a valid Google OAuth2 access token for `account_id`, refreshing automatically if expired."""
    conn = get_db()
    try:
        acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        if not acc:
            raise RuntimeError("اکانت یافت نشد.")
        now = int(time.time())
        access_tok = (acc["oauth_access_token"] or "").strip()
        expiry = int(acc["oauth_token_expiry"] or 0)
        if access_tok and expiry > now + 90:
            return access_tok

        refresh_tok = (acc["oauth_refresh_token"] or "").strip()
        cid, csec = get_google_oauth_client(conn)
        if not refresh_tok or not cid:
            raise RuntimeError("توکن Google OAuth منقضی شده است؛ لطفاً دوباره با گوگل وارد شوید.")

        form_data: Dict[str, str] = {
            "client_id": cid,
            "refresh_token": refresh_tok,
            "grant_type": "refresh_token",
        }
        if csec:
            form_data["client_secret"] = csec

        req = urllib.request.Request(
            "https://oauth2.googleapis.com/token",
            data=urllib.parse.urlencode(form_data).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Peyk/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            tok_data = json.loads(resp.read().decode("utf-8", errors="replace"))
        new_access = (tok_data.get("access_token") or "").strip()
        expires_in = int(tok_data.get("expires_in") or 3500)
        if not new_access:
            raise RuntimeError("تمدید توکن گوگل ناموفق بود.")
        conn.execute(
            "UPDATE accounts SET oauth_access_token = ?, oauth_token_expiry = ? WHERE id = ?",
            (new_access, now + expires_in, account_id),
        )
        conn.commit()
        return new_access
    finally:
        conn.close()


def build_xoauth2_string(email_addr: str, access_token: str) -> bytes:
    """RFC 7628 / Google XOAUTH2 SASL initial client response."""
    return f"user={email_addr}\x01auth=Bearer {access_token}\x01\x01".encode("utf-8")


def sync_google_calendar_for_account(account_id: int, days_ahead: int = 60) -> Dict[str, Any]:
    """Syncs primary Google Calendar directly via Google Calendar REST API using the account's OAuth token!"""
    conn = get_db()
    acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    conn.close()
    if not acc or (acc["auth_type"] or "password") != "google_oauth":
        return {"ok": False, "skipped": True}

    try:
        token = refresh_google_access_token(account_id)
        local_tz = datetime.now().astimezone().tzinfo
        now_local = datetime.now(local_tz)
        t_min = datetime.combine(now_local.date(), dt_time(0, 0), tzinfo=local_tz).astimezone(timezone.utc)
        t_max = t_min + timedelta(days=days_ahead)

        qs = urllib.parse.urlencode({
            "singleEvents": "true",
            "orderBy": "startTime",
            "maxResults": "100",
            "timeMin": t_min.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "timeMax": t_max.strftime("%Y-%m-%dT%H:%M:%SZ"),
        })
        req = urllib.request.Request(
            f"https://www.googleapis.com/calendar/v3/calendars/primary/events?{qs}",
            headers={"Authorization": f"Bearer {token}", "User-Agent": "Peyk/1.0"},
            method="GET",
        )
        with urllib.request.urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

    items = data.get("items") or []
    feed_url = f"google-oauth://{acc['email']}"

    conn = get_db()
    try:
        feed = conn.execute("SELECT id FROM calendar_feeds WHERE url = ?", (feed_url,)).fetchone()
        if not feed:
            cur = conn.execute(
                "INSERT INTO calendar_feeds (name, url, color, last_sync) VALUES (?, ?, ?, 0)",
                (f"Google ({acc['name']})", feed_url, acc["color"] or "#2563eb"),
            )
            feed_id = cur.lastrowid
        else:
            feed_id = feed["id"]

        conn.execute("DELETE FROM calendar_events WHERE feed_id = ?", (feed_id,))
        saved = 0
        for ev in items:
            if (ev.get("status") or "").lower() == "cancelled":
                continue
            st = ev.get("start") or {}
            en = ev.get("end") or {}
            all_day = 0
            if "dateTime" in st:
                s_dt = datetime.fromisoformat(st["dateTime"].replace("Z", "+00:00")).astimezone(local_tz)
                e_dt = datetime.fromisoformat((en.get("dateTime") or st["dateTime"]).replace("Z", "+00:00")).astimezone(local_tz)
            elif "date" in st:
                all_day = 1
                s_d = datetime.strptime(st["date"][:10], "%Y-%m-%d").date()
                e_d = datetime.strptime((en.get("date") or st["date"])[:10], "%Y-%m-%d").date()
                s_dt = datetime.combine(s_d, dt_time(0, 0), tzinfo=local_tz)
                e_dt = datetime.combine(e_d, dt_time(0, 0), tzinfo=local_tz)
                if e_dt <= s_dt:
                    e_dt = s_dt + timedelta(days=1)
            else:
                continue

            conn.execute(
                """
                INSERT INTO calendar_events (feed_id, uid, title, start_ts, end_ts, all_day, location, description, is_local)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    feed_id,
                    ev.get("id") or f"gcal-{saved}",
                    (ev.get("summary") or "(بدون عنوان)").strip(),
                    int(s_dt.timestamp()),
                    int(e_dt.timestamp()),
                    all_day,
                    (ev.get("location") or "").strip(),
                    (ev.get("description") or "").strip()[:300],
                ),
            )
            saved += 1

        conn.execute("UPDATE calendar_feeds SET last_sync = ? WHERE id = ?", (int(time.time()), feed_id))
        conn.commit()
    finally:
        conn.close()

    broadcast_sse_event("calendar_update", {"account_id": account_id, "count": saved})
    return {"ok": True, "count": saved}


# ---------------------------------------------------------------------------
# Pure-Python iCalendar (.ics) Parser & Calendar Feed Sync (RFC 5545)
# ---------------------------------------------------------------------------

_ICAL_WEEKDAYS = {"MO": 0, "TU": 1, "WE": 2, "TH": 3, "FR": 4, "SA": 5, "SU": 6}


def _ical_unescape(val: str) -> str:
    return (
        (val or "")
        .replace("\\n", "\n")
        .replace("\\N", "\n")
        .replace("\\,", ",")
        .replace("\\;", ";")
        .replace("\\\\", "\\")
        .strip()
    )


def _parse_ical_dt(raw_val: str, params: Dict[str, str]) -> Tuple[Optional[datetime], bool]:
    """Parses iCal DTSTART/DTEND into local-aware datetime and `is_all_day` flag."""
    val = (raw_val or "").strip()
    if not val:
        return None, False

    local_tz = datetime.now().astimezone().tzinfo

    # Date-only all-day format: YYYYMMDD
    if params.get("VALUE", "").upper() == "DATE" or re.fullmatch(r"\d{8}", val):
        try:
            d = datetime.strptime(val[:8], "%Y%m%d").date()
            return datetime.combine(d, dt_time(0, 0), tzinfo=local_tz), True
        except Exception:
            return None, True

    # DateTime format: YYYYMMDDTHHMMSS[Z]
    m = re.match(r"^(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})(Z?)$", val)
    if not m:
        return None, False
    y, mo, da, hh, mm, ss, zflag = (
        int(m.group(1)), int(m.group(2)), int(m.group(3)),
        int(m.group(4)), int(m.group(5)), int(m.group(6)), m.group(7),
    )
    if zflag == "Z":
        dt_utc = datetime(y, mo, da, hh, mm, ss, tzinfo=timezone.utc)
        return dt_utc.astimezone(local_tz), False

    tzid = params.get("TZID", "").strip().strip('"')
    if tzid and ZoneInfo is not None:
        try:
            tz_obj = ZoneInfo(tzid)
            return datetime(y, mo, da, hh, mm, ss, tzinfo=tz_obj).astimezone(local_tz), False
        except Exception:
            pass
    return datetime(y, mo, da, hh, mm, ss, tzinfo=local_tz), False


def _expand_rrule(
    start_dt: datetime,
    duration: timedelta,
    rrule_str: str,
    win_start: datetime,
    win_end: datetime,
) -> List[Tuple[datetime, datetime]]:
    """Expands common RFC 5545 RRULEs (DAILY/WEEKLY/MONTHLY/YEARLY) within [win_start, win_end]."""
    parts: Dict[str, str] = {}
    for seg in (rrule_str or "").split(";"):
        if "=" in seg:
            k, v = seg.split("=", 1)
            parts[k.strip().upper()] = v.strip()

    freq = parts.get("FREQ", "")
    if freq not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        return [(start_dt, start_dt + duration)] if (start_dt + duration >= win_start and start_dt <= win_end) else []

    try:
        interval = max(1, int(parts.get("INTERVAL", "1")))
    except Exception:
        interval = 1

    max_count = None
    if "COUNT" in parts:
        try:
            max_count = max(1, int(parts["COUNT"]))
        except Exception:
            pass

    until_dt = None
    if "UNTIL" in parts:
        u_dt, _ = _parse_ical_dt(parts["UNTIL"], {})
        if u_dt:
            until_dt = u_dt

    bydays = [
        _ICAL_WEEKDAYS[tok[-2:]]
        for tok in parts.get("BYDAY", "").split(",")
        if tok and tok[-2:] in _ICAL_WEEKDAYS
    ]

    results: List[Tuple[datetime, datetime]] = []
    emitted = 0

    def _accept(cand: datetime) -> bool:
        nonlocal emitted
        if cand < start_dt:
            return True
        if until_dt and cand > until_dt:
            return False
        emitted += 1
        if max_count and emitted > max_count:
            return False
        if cand + duration >= win_start and cand <= win_end:
            results.append((cand, cand + duration))
        return cand <= win_end

    if freq == "DAILY":
        cur = start_dt
        if max_count is None and cur < win_start - timedelta(days=2):
            jump = int((win_start - cur).days // interval)
            if jump > 0:
                cur = cur + timedelta(days=jump * interval)
        for _ in range(400):
            if not _accept(cur):
                break
            cur = cur + timedelta(days=interval)

    elif freq == "WEEKLY":
        week_days = sorted(set(bydays)) if bydays else [start_dt.weekday()]
        # Anchor Monday of start_dt's week
        week_start = start_dt - timedelta(days=start_dt.weekday())
        if max_count is None and week_start < win_start - timedelta(days=14):
            jump_weeks = int(((win_start - week_start).days // 7) // interval)
            if jump_weeks > 0:
                week_start = week_start + timedelta(weeks=jump_weeks * interval)
        for _ in range(120):
            stop = False
            for wd in week_days:
                cand = week_start + timedelta(days=wd)
                cand = cand.replace(hour=start_dt.hour, minute=start_dt.minute, second=start_dt.second)
                if not _accept(cand):
                    stop = True
                    break
            if stop or week_start > win_end:
                break
            week_start = week_start + timedelta(weeks=interval)

    elif freq == "MONTHLY":
        y, mo = start_dt.year, start_dt.month
        for _ in range(180):
            day = min(start_dt.day, 28)
            try:
                cand = start_dt.replace(year=y, month=mo, day=start_dt.day)
            except ValueError:
                cand = start_dt.replace(year=y, month=mo, day=day)
            if not _accept(cand):
                break
            total_m = (y * 12 + (mo - 1)) + interval
            y, mo = total_m // 12, (total_m % 12) + 1

    elif freq == "YEARLY":
        y = start_dt.year
        for _ in range(60):
            try:
                cand = start_dt.replace(year=y)
            except ValueError:
                cand = start_dt.replace(year=y, day=28)
            if not _accept(cand):
                break
            y += interval

    return results


def parse_ical_events(ics_text: str, days_ahead: int = 60) -> List[Dict[str, Any]]:
    """Parses RFC 5545 iCalendar text and returns upcoming events sorted by start timestamp."""
    if not ics_text:
        return []
    # Unfold folded lines (CRLF/LF followed by single space or tab)
    unfolded = re.sub(r"\r?\n[ \t]", "", ics_text)
    lines = unfolded.splitlines()

    local_tz = datetime.now().astimezone().tzinfo
    now_local = datetime.now(local_tz)
    win_start = datetime.combine(now_local.date(), dt_time(0, 0), tzinfo=local_tz)
    win_end = win_start + timedelta(days=days_ahead)

    events: List[Dict[str, Any]] = []
    in_event = False
    cur: Dict[str, Any] = {}

    def _flush_event(ev: Dict[str, Any]) -> None:
        if (ev.get("STATUS") or "").upper() == "CANCELLED":
            return
        dtstart_raw, dtstart_params = ev.get("DTSTART", ("", {}))
        start_dt, all_day = _parse_ical_dt(dtstart_raw, dtstart_params)
        if not start_dt:
            return

        dtend_raw, dtend_params = ev.get("DTEND", ("", {}))
        end_dt, _ = _parse_ical_dt(dtend_raw, dtend_params) if dtend_raw else (None, all_day)
        if not end_dt or end_dt <= start_dt:
            end_dt = start_dt + (timedelta(days=1) if all_day else timedelta(hours=1))
        duration = end_dt - start_dt

        rrule = ev.get("RRULE", "")
        if rrule:
            occ = _expand_rrule(start_dt, duration, rrule, win_start, win_end)
        else:
            occ = [(start_dt, end_dt)] if (end_dt >= win_start and start_dt <= win_end) else []

        uid = ev.get("UID", "")
        summary = _ical_unescape(ev.get("SUMMARY", "")) or "(بدون عنوان)"
        location = _ical_unescape(ev.get("LOCATION", ""))
        description = _ical_unescape(ev.get("DESCRIPTION", ""))[:300]

        for s_dt, e_dt in occ:
            events.append({
                "uid": f"{uid}:{int(s_dt.timestamp())}",
                "title": summary,
                "start_ts": int(s_dt.timestamp()),
                "end_ts": int(e_dt.timestamp()),
                "all_day": 1 if all_day else 0,
                "location": location,
                "description": description,
            })

    for raw_line in lines:
        line = raw_line.strip()
        if line == "BEGIN:VEVENT":
            in_event = True
            cur = {}
            continue
        if line == "END:VEVENT":
            if in_event:
                _flush_event(cur)
            in_event = False
            cur = {}
            continue
        if not in_event or ":" not in line:
            continue

        key_part, val_part = line.split(":", 1)
        segs = key_part.split(";")
        prop = segs[0].upper()
        params: Dict[str, str] = {}
        for p in segs[1:]:
            if "=" in p:
                pk, pv = p.split("=", 1)
                params[pk.upper()] = pv

        if prop in ("DTSTART", "DTEND"):
            cur[prop] = (val_part, params)
        elif prop in ("SUMMARY", "LOCATION", "DESCRIPTION", "UID", "RRULE", "STATUS"):
            cur[prop] = val_part

    events.sort(key=lambda x: x["start_ts"])
    return events


def sync_calendar_feed(feed_id: int) -> Dict[str, Any]:
    """Downloads and parses a single iCal (.ics) feed into SQLite."""
    conn = get_db()
    feed = conn.execute("SELECT * FROM calendar_feeds WHERE id = ?", (feed_id,)).fetchone()
    conn.close()
    if not feed:
        return {"ok": False, "error": "تقویم یافت نشد."}

    url = (feed["url"] or "").strip()
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://"):]

    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Peyk/1.0"})
        with urllib.request.urlopen(req, timeout=25) as resp:
            ics_text = resp.read().decode("utf-8", errors="replace")
        if "BEGIN:VCALENDAR" not in ics_text:
            raise RuntimeError("آدرس واردشده یک فایل تقویم معتبر (.ics) نیست.")
        parsed = parse_ical_events(ics_text, days_ahead=60)
    except Exception as exc:
        return {"ok": False, "error": f"خطا در دریافت تقویم: {exc}"}

    conn = get_db()
    try:
        hidden_uids = {
            r["uid"]
            for r in conn.execute("SELECT uid FROM calendar_hidden_uids WHERE feed_id = ?", (feed_id,)).fetchall()
        }
        conn.execute("DELETE FROM calendar_events WHERE feed_id = ?", (feed_id,))
        for ev in parsed:
            if ev["uid"] in hidden_uids:
                continue
            conn.execute(
                """
                INSERT INTO calendar_events (feed_id, uid, title, start_ts, end_ts, all_day, location, description, is_local)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
                """,
                (
                    feed_id,
                    ev["uid"],
                    ev["title"],
                    ev["start_ts"],
                    ev["end_ts"],
                    ev["all_day"],
                    ev["location"],
                    ev["description"],
                ),
            )
        conn.execute("UPDATE calendar_feeds SET last_sync = ? WHERE id = ?", (int(time.time()), feed_id))
        conn.commit()
    finally:
        conn.close()

    broadcast_sse_event("calendar_update", {"feed_id": feed_id, "count": len(parsed)})
    return {"ok": True, "count": len(parsed)}


def sync_all_calendar_feeds() -> List[Dict[str, Any]]:
    conn = get_db()
    oauth_ids = [r["id"] for r in conn.execute("SELECT id FROM accounts WHERE auth_type = 'google_oauth' ORDER BY id ASC").fetchall()]
    feed_rows = conn.execute("SELECT id, url FROM calendar_feeds ORDER BY id ASC").fetchall()
    conn.close()
    results: List[Dict[str, Any]] = []
    for aid in oauth_ids:
        results.append(sync_google_calendar_for_account(aid))
    for fr in feed_rows:
        if not (fr["url"] or "").startswith("google-oauth://"):
            results.append(sync_calendar_feed(fr["id"]))
    return results


SYNC_STATUS: Dict[str, Any] = {
    "syncing": False,
    "last_auto_sync": 0,
    "last_error": "",
    "new_emails_total": 0,
}

REFEREE_LABEL_NAME = "داوری"
MAILBOX_CACHE: Dict[int, Tuple[float, Dict[str, str], List[Tuple[str, str]]]] = {}
MAILBOX_CACHE_LOCK = threading.Lock()
MAILBOX_CACHE_TTL = 300.0
SECONDARY_SYNC_ACTIVE: set = set()
SECONDARY_SYNC_GUARD = threading.Lock()

ALL_SYSTEM_FOLDERS = ["inbox", "sent", "drafts", "starred", "archive", "spam", "trash"]
SECONDARY_FOLDERS = ["sent", "drafts", "starred", "archive", "spam", "trash"]


def get_account_lock(account_id: int) -> threading.Lock:
    with ACCOUNT_LOCKS_GUARD:
        if account_id not in ACCOUNT_LOCKS:
            ACCOUNT_LOCKS[account_id] = threading.Lock()
        return ACCOUNT_LOCKS[account_id]


# ---------------------------------------------------------------------------
# IMAP Modified UTF-7 Codec (RFC 3501) for Persian / Unicode Gmail Labels
# ---------------------------------------------------------------------------

def imap_utf7_encode(s: str) -> str:
    res: List[str] = []
    non_ascii: List[str] = []

    def flush_non_ascii():
        if not non_ascii:
            return
        utf16 = "".join(non_ascii).encode("utf-16-be")
        b64 = base64.b64encode(utf16).decode("ascii").rstrip("=").replace("/", ",")
        res.append("&" + b64 + "-")
        non_ascii.clear()

    for ch in s:
        code = ord(ch)
        if 0x20 <= code <= 0x7E:
            flush_non_ascii()
            res.append("&-" if ch == "&" else ch)
        else:
            non_ascii.append(ch)
    flush_non_ascii()
    return "".join(res)


def imap_utf7_decode(s: str) -> str:
    res: List[str] = []
    i = 0
    n = len(s)
    while i < n:
        if s[i] == "&":
            end = s.find("-", i + 1)
            if end == -1:
                res.append(s[i:])
                break
            if end == i + 1:
                res.append("&")
            else:
                b64 = s[i + 1 : end].replace(",", "/")
                pad = (4 - len(b64) % 4) % 4
                try:
                    raw = base64.b64decode(b64 + ("=" * pad))
                    res.append(raw.decode("utf-16-be", errors="replace"))
                except Exception:
                    res.append(s[i : end + 1])
            i = end + 1
        else:
            res.append(s[i])
            i += 1
    return "".join(res)


def quote_imap(val: str) -> str:
    escaped = val.replace("\\", "\\\\").replace('"', '\\"')
    return f'"{escaped}"'


# ---------------------------------------------------------------------------
# Smart Classifier for «داوری» (Academic Referee / Peer Review Emails)
# ---------------------------------------------------------------------------

def normalize_fa(text: str) -> str:
    if not text:
        return ""
    t = text.replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
    t = re.sub(r"\s+", " ", t)
    return t.strip().lower()


def is_referee_email(subject: str, sender_name: str, sender_email: str, body_text: str = "") -> bool:
    subj = normalize_fa(subject)
    sndr = normalize_fa(f"{sender_name} {sender_email}")
    body = normalize_fa((body_text or "")[:6000])
    combined = f"{subj}\n{body}"

    fa_subj_strong = [
        "داوری",
        "داور محترم",
        "ارزیابی مقاله",
        "ارزیابی پایان نامه",
        "ارزیابی رساله",
        "گزارش داور",
    ]
    if any(k in subj for k in fa_subj_strong):
        return True

    fa_body_strong = [
        "دعوت به داوری",
        "جهت داوری",
        "برای داوری",
        "داور محترم",
        "گزارش داوری",
        "فرم داوری",
        "حکم داوری",
        "نتیجه داوری",
        "داوری مقاله",
        "داوری پایان نامه",
        "داوری رساله",
        "درخواست داوری",
        "مهلت داوری",
        "نظرات داور",
        "ابلاغ داوری",
    ]
    if any(k in body for k in fa_body_strong):
        return True

    fa_academic_ctx = [
        "مقاله",
        "نشریه",
        "فصلنامه",
        "ژورنال",
        "مجله علمی",
        "سردبیر",
        "پایان نامه",
        "رساله",
        "چکیده",
        "دفاع",
        "پژوهش",
    ]
    if "داوری" in body and any(k in combined for k in fa_academic_ctx):
        return True

    en_subj_strong = [
        "invitation to review",
        "review invitation",
        "request to review",
        "review request",
        "invited to review",
        "referee report",
        "referee request",
        "referee invitation",
        "review reminder",
        "reminder to review",
        "thank you for reviewing",
        "reviewer assignment",
        "manuscript review",
        "peer review",
        "review due",
    ]
    if any(k in subj for k in en_subj_strong):
        return True

    en_body_strong = [
        "invitation to review",
        "invite you to review",
        "invited to review",
        "agree to review",
        "decline to review",
        "accept to review",
        "submit your review",
        "submitting your review",
        "referee report",
        "review this manuscript",
        "review the manuscript",
        "as a reviewer for",
        "serve as a reviewer",
        "reviewer comments",
        "editorial manager",
        "scholarone manuscripts",
        "editorialexpress",
    ]
    if any(k in body for k in en_body_strong):
        return True

    has_editorial = any(
        k in sndr or k in subj
        for k in ["editorial", "manuscript", "journal", "em.editorialmanager", "scholarone", "eesserver"]
    )
    has_review_role = any(
        k in combined for k in ["reviewer", "referee", "peer review", "manuscript number", "ms #"]
    )
    if has_editorial and has_review_role:
        return True

    return False


# ---------------------------------------------------------------------------
# HTML Sanitizer
# ---------------------------------------------------------------------------

def sanitize_email_html(html_str: str) -> str:
    if not html_str:
        return ""
    cleaned = re.sub(r"(?is)<script\b[^>]*>.*?</script>", "", html_str)
    cleaned = re.sub(r"(?is)<iframe\b[^>]*>.*?</iframe>", "", cleaned)
    cleaned = re.sub(r"(?is)<object\b[^>]*>.*?</object>", "", cleaned)
    cleaned = re.sub(r"(?is)<embed\b[^>]*>", "", cleaned)
    cleaned = re.sub(r'(?i)\son[a-z]+\s*=\s*("[^"]*"|\'[^\']*\'|[^\s>]+)', "", cleaned)
    cleaned = re.sub(r"(?i)javascript\s*:", "blocked:", cleaned)
    return cleaned


# ---------------------------------------------------------------------------
# Database Layer (SQLite with WAL Mode + Lazy Body Flag + Contacts Index)
# ---------------------------------------------------------------------------

def get_db() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH, timeout=30.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout = 30000;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def init_db() -> None:
    conn = get_db()
    conn.execute("PRAGMA journal_mode = WAL;")
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS settings (
            key TEXT PRIMARY KEY,
            value TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            imap_host TEXT NOT NULL DEFAULT 'imap.gmail.com',
            imap_port INTEGER NOT NULL DEFAULT 993,
            smtp_host TEXT NOT NULL DEFAULT 'smtp.gmail.com',
            smtp_port INTEGER NOT NULL DEFAULT 465,
            color TEXT NOT NULL DEFAULT '#2f6fed',
            is_gmail INTEGER NOT NULL DEFAULT 1,
            created_at INTEGER NOT NULL,
            last_sync INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS labels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            imap_name TEXT NOT NULL,
            color TEXT NOT NULL DEFAULT '#2f6fed',
            is_system INTEGER NOT NULL DEFAULT 0,
            UNIQUE(account_id, name),
            FOREIGN KEY(account_id) REFERENCES accounts(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS emails (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL,
            uid TEXT NOT NULL,
            folder TEXT NOT NULL,
            imap_mailbox TEXT NOT NULL,
            message_id TEXT DEFAULT '',
            sender_name TEXT DEFAULT '',
            sender_email TEXT DEFAULT '',
            recipients TEXT DEFAULT '',
            cc TEXT DEFAULT '',
            subject TEXT DEFAULT '(بدون موضوع)',
            snippet TEXT DEFAULT '',
            body_text TEXT DEFAULT '',
            body_html TEXT DEFAULT '',
            date_ts INTEGER DEFAULT 0,
            date_display TEXT DEFAULT '',
            is_read INTEGER DEFAULT 0,
            is_starred INTEGER DEFAULT 0,
            labels_json TEXT DEFAULT '[]',
            attachments_json TEXT DEFAULT '[]',
            has_attachments INTEGER DEFAULT 0,
            smart_checked INTEGER DEFAULT 0,
            body_loaded INTEGER DEFAULT 0,
            UNIQUE(account_id, folder, uid),
            FOREIGN KEY(account_id) REFERENCES accounts(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS contacts (
            email TEXT PRIMARY KEY,
            name TEXT DEFAULT '',
            frequency INTEGER DEFAULT 1,
            last_seen INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS calendar_feeds (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            url TEXT NOT NULL UNIQUE,
            color TEXT NOT NULL DEFAULT '#2563eb',
            enabled INTEGER NOT NULL DEFAULT 1,
            last_sync INTEGER DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS calendar_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            feed_id INTEGER DEFAULT NULL,
            uid TEXT DEFAULT '',
            title TEXT NOT NULL,
            start_ts INTEGER NOT NULL,
            end_ts INTEGER NOT NULL,
            all_day INTEGER DEFAULT 0,
            location TEXT DEFAULT '',
            description TEXT DEFAULT '',
            is_local INTEGER DEFAULT 0,
            remind_minutes INTEGER NOT NULL DEFAULT 15,
            reminded INTEGER NOT NULL DEFAULT 0,
            FOREIGN KEY(feed_id) REFERENCES calendar_feeds(id) ON DELETE CASCADE
        );

        CREATE INDEX IF NOT EXISTS idx_emails_account_folder ON emails(account_id, folder, date_ts DESC);
        CREATE INDEX IF NOT EXISTS idx_emails_date ON emails(date_ts DESC);
        CREATE INDEX IF NOT EXISTS idx_contacts_freq ON contacts(frequency DESC, last_seen DESC);
        CREATE TABLE IF NOT EXISTS calendar_hidden_uids (
            feed_id INTEGER NOT NULL,
            uid TEXT NOT NULL,
            PRIMARY KEY(feed_id, uid)
        );

        CREATE TABLE IF NOT EXISTS email_ai_chats (
            chat_key TEXT PRIMARY KEY,
            account_id INTEGER NOT NULL,
            email_id INTEGER DEFAULT 0,
            message_id TEXT DEFAULT '',
            messages_json TEXT NOT NULL DEFAULT '[]',
            updated_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS email_ai_suggestions (
            chat_key TEXT PRIMARY KEY,
            account_id INTEGER NOT NULL,
            email_id INTEGER DEFAULT 0,
            suggestion_json TEXT NOT NULL DEFAULT '{}',
            updated_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS email_snoozes (
            dedup_key TEXT PRIMARY KEY,
            email_id INTEGER NOT NULL,
            account_id INTEGER NOT NULL,
            snooze_until INTEGER NOT NULL,
            sender_name TEXT DEFAULT '',
            subject TEXT DEFAULT '',
            created_at INTEGER NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_email_snoozes_until ON email_snoozes(snooze_until ASC);

        CREATE TABLE IF NOT EXISTS country_holidays_cache (
            country_code TEXT PRIMARY KEY,
            events_json TEXT NOT NULL DEFAULT '[]',
            source TEXT NOT NULL DEFAULT 'builtin',
            fetched_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS observance_calendars (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            icon TEXT NOT NULL DEFAULT '📅',
            source_type TEXT NOT NULL DEFAULT 'url',
            url TEXT NOT NULL DEFAULT '',
            ics_content TEXT NOT NULL DEFAULT '',
            enabled INTEGER NOT NULL DEFAULT 1,
            last_sync INTEGER NOT NULL DEFAULT 0,
            created_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS smart_filters (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            label_name TEXT NOT NULL,
            color TEXT NOT NULL DEFAULT '#6d28d9',
            match_sender TEXT NOT NULL DEFAULT '',
            match_subject TEXT NOT NULL DEFAULT '',
            match_body TEXT NOT NULL DEFAULT '',
            is_builtin_referee INTEGER NOT NULL DEFAULT 0,
            enabled INTEGER NOT NULL DEFAULT 1,
            created_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE INDEX IF NOT EXISTS idx_cal_events_start ON calendar_events(start_ts ASC);
        """
    )

    acc_cols = {r["name"] for r in conn.execute("PRAGMA table_info(accounts)").fetchall()}
    if "auth_type" not in acc_cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN auth_type TEXT NOT NULL DEFAULT 'password'")
    if "oauth_access_token" not in acc_cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN oauth_access_token TEXT DEFAULT ''")
    if "oauth_refresh_token" not in acc_cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN oauth_refresh_token TEXT DEFAULT ''")
    if "oauth_token_expiry" not in acc_cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN oauth_token_expiry INTEGER DEFAULT 0")
    if "sort_order" not in acc_cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN sort_order INTEGER DEFAULT 0")
    if "ignore_ssl" not in acc_cols:
        conn.execute("ALTER TABLE accounts ADD COLUMN ignore_ssl INTEGER NOT NULL DEFAULT 0")
    em_cols = {r["name"] for r in conn.execute("PRAGMA table_info(emails)").fetchall()}
    if "wakeup_ts" not in em_cols:
        conn.execute("ALTER TABLE emails ADD COLUMN wakeup_ts INTEGER NOT NULL DEFAULT 0")

    # Seed the built-in Referee filter once (users can disable, edit, or permanently delete it)
    seeded_row = conn.execute("SELECT value FROM settings WHERE key = 'smart_filters_seeded'").fetchone()
    if not seeded_row:
        ref_on_row = conn.execute("SELECT value FROM settings WHERE key = 'auto_label_referee'").fetchone()
        ref_enabled = 0 if (ref_on_row and ref_on_row["value"] == "0") else 1
        conn.execute(
            """
            INSERT INTO smart_filters (name, label_name, color, match_sender, match_subject, match_body, is_builtin_referee, enabled, created_at)
            VALUES (?, ?, ?, '', '', '', 1, ?, ?)
            """,
            ("داوری علمی (Referee)", REFEREE_LABEL_NAME, "#6d28d9", ref_enabled, int(time.time())),
        )
        conn.execute("INSERT OR REPLACE INTO settings (key, value) VALUES ('smart_filters_seeded', '1')")

    cols = {r["name"] for r in conn.execute("PRAGMA table_info(emails)").fetchall()}
    if "smart_checked" not in cols:
        conn.execute("ALTER TABLE emails ADD COLUMN smart_checked INTEGER DEFAULT 0")
    if "body_loaded" not in cols:
        conn.execute("ALTER TABLE emails ADD COLUMN body_loaded INTEGER DEFAULT 0")
        conn.execute("UPDATE emails SET body_loaded = 1 WHERE body_text != '' OR body_html != ''")
    if "translated_subject" not in cols:
        conn.execute("ALTER TABLE emails ADD COLUMN translated_subject TEXT DEFAULT ''")
    if "translated_body" not in cols:
        conn.execute("ALTER TABLE emails ADD COLUMN translated_body TEXT DEFAULT ''")
    cf_cols = {r["name"] for r in conn.execute("PRAGMA table_info(calendar_feeds)").fetchall()}
    if "enabled" not in cf_cols:
        conn.execute("ALTER TABLE calendar_feeds ADD COLUMN enabled INTEGER NOT NULL DEFAULT 1")
    ce_cols = {r["name"] for r in conn.execute("PRAGMA table_info(calendar_events)").fetchall()}
    if "remind_minutes" not in ce_cols:
        conn.execute("ALTER TABLE calendar_events ADD COLUMN remind_minutes INTEGER NOT NULL DEFAULT 15")
    if "reminded" not in ce_cols:
        conn.execute("ALTER TABLE calendar_events ADD COLUMN reminded INTEGER NOT NULL DEFAULT 0")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('local_calendar_enabled', '1')")
    if "translations_json" not in cols:
        conn.execute("ALTER TABLE emails ADD COLUMN translations_json TEXT DEFAULT '{}'")

    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('auto_sync_seconds', '30')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('auto_label_referee', '1')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('desktop_notifications', '1')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('gapgpt_api_key', '')")
    conn.execute(f"INSERT OR IGNORE INTO settings (key, value) VALUES ('gapgpt_base_url', '{GAPGPT_DEFAULT_BASE_URL}')")
    conn.execute(f"INSERT OR IGNORE INTO settings (key, value) VALUES ('gapgpt_model', '{GAPGPT_DEFAULT_MODEL}')")
    # Smoothly upgrade legacy default gpt-4o-mini -> GapGPT default gpt-6.2-sol
    conn.execute("UPDATE settings SET value = ? WHERE key = 'gapgpt_model' AND value IN ('', 'gpt-4o-mini')", (GAPGPT_DEFAULT_MODEL,))
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('auto_translate_fa', '0')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('ui_lang', 'en')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('owner_name_fa', '')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('owner_name_en', '')")
    conn.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('notification_sound', 'crystal')")
    try:
        bad_rows = conn.execute(
            """
            SELECT id, translated_body, translations_json
            FROM emails
            WHERE (translated_body IS NOT NULL AND translated_body != '')
               OR (translations_json IS NOT NULL AND translations_json != '' AND translations_json != '{}')
            """
        ).fetchall()
        for br in bad_rows:
            tb = br["translated_body"] or ""
            tj_raw = br["translations_json"] or "{}"
            changed = False
            new_tb = tb
            if tb and _is_corrupted_translation(tb):
                new_tb = ""
                changed = True
            try:
                tmap = json.loads(tj_raw) if tj_raw else {}
                if not isinstance(tmap, dict):
                    tmap = {}
            except Exception:
                tmap = {}
            cleaned_map = {}
            for kl, kv in tmap.items():
                if isinstance(kv, dict) and not _is_corrupted_translation(kv.get("body") or ""):
                    cleaned_map[kl] = kv
                else:
                    changed = True
            if changed:
                conn.execute(
                    "UPDATE emails SET translated_subject = CASE WHEN ? = '' THEN '' ELSE translated_subject END, translated_body = ?, translations_json = ? WHERE id = ?",
                    (new_tb, new_tb, json.dumps(cleaned_map, ensure_ascii=False), br["id"]),
                )
    except Exception:
        pass
    conn.commit()
    conn.close()
    try:
        os.chmod(DB_PATH, 0o600)
    except OSError:
        pass


def get_setting(conn: sqlite3.Connection, key: str, default: str = "") -> str:
    row = conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
    return row["value"] if row else default


def set_setting(conn: sqlite3.Connection, key: str, value: str) -> None:
    conn.execute(
        "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
        (key, value),
    )


def upsert_contact(conn: sqlite3.Connection, addr_email: str, addr_name: str = "", ts: int = 0) -> None:
    em = (addr_email or "").strip().lower()
    if not em or "@" not in em or " " in em:
        return
    nm = (addr_name or "").strip().strip('"').strip("'")
    if nm.lower() == em:
        nm = ""
    now_ts = ts or int(time.time())
    conn.execute(
        """
        INSERT INTO contacts (email, name, frequency, last_seen)
        VALUES (?, ?, 1, ?)
        ON CONFLICT(email) DO UPDATE SET
            name = CASE WHEN excluded.name != '' THEN excluded.name ELSE contacts.name END,
            frequency = contacts.frequency + 1,
            last_seen = MAX(contacts.last_seen, excluded.last_seen)
        """,
        (em, nm, now_ts),
    )


def extract_and_store_contacts(conn: sqlite3.Connection, header_value: str, ts: int = 0) -> None:
    if not header_value:
        return
    for name, addr in email.utils.getaddresses([header_value]):
        if addr and "@" in addr:
            upsert_contact(conn, addr, decode_mime_header(name), ts)


init_db()


# ---------------------------------------------------------------------------
# MIME & Header Parsing Utilities (Fast Header-Only + On-Demand Full Body)
# ---------------------------------------------------------------------------

def decode_mime_header(value: Optional[str]) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value))).strip()
    except Exception:
        return str(value).strip()


def format_date_human(ts: Any) -> str:
    if not ts:
        return ""
    try:
        dt = datetime.fromtimestamp(int(ts))
    except Exception:
        return ""
    now = datetime.now()
    if dt.date() == now.date():
        return dt.strftime("%H:%M")
    if (now.date() - dt.date()).days == 1:
        return "دیروز"
    if dt.year == now.year:
        return dt.strftime("%m/%d")
    return dt.strftime("%Y/%m/%d")


def _safe_json_list(raw: Any) -> List[Any]:
    if not raw:
        return []
    if isinstance(raw, list):
        return raw
    try:
        val = json.loads(raw)
        return val if isinstance(val, list) else []
    except Exception:
        return []


def strip_html(html_str: str) -> str:
    if not html_str:
        return ""
    text = str(html_str)
    text = re.sub(r"(?is)<!--\[if[^\]]*\]>.*?<!\[endif\]-->", " ", text)
    text = re.sub(r"(?is)<!--.*?-->", " ", text)
    text = re.sub(r"(?is)<!\[if[^\]]*\]>|<!\[endif\]>", " ", text)
    text = re.sub(r"(?is)<(script|style|head|title|noscript).*?>.*?</\1>", " ", text)
    text = re.sub(r"(?is)</?(?:v|o|w):[^>]+>", " ", text)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    text = html_mod.unescape(text)
    text = re.sub(r"[\u034f\u200b\u200e\u200f\ufeff\u00ad]+", "", text)
    text = re.sub(r"\s+", " ", text)
    return text.strip()


def _html_to_clean_paragraphs(html_str: str) -> str:
    """Converts email HTML into clean, readable paragraph-structured plain text with ZERO MSO/VML noise."""
    if not html_str:
        return ""
    s = str(html_str)
    s = re.sub(r"(?is)<!--\[if\s+mso[^\]]*\]>.*?<!\[endif\]-->", "\n", s)
    s = re.sub(r"(?is)<!--\[if\s+false[^\]]*\]>.*?<!\[endif\]-->", "\n", s)
    s = re.sub(r"(?is)<!--.*?-->", " ", s)
    s = re.sub(r"(?is)<!\[if[^\]]*\]>|<!\[endif\]>", " ", s)
    s = re.sub(r"(?is)<(script|style|head|title|noscript).*?>.*?</\1>", "\n", s)
    s = re.sub(r"(?is)</?(?:v|o|w):[^>]+>", " ", s)
    s = re.sub(r"(?is)<br\s*/?>", "\n", s)
    s = re.sub(r"(?is)</(?:p|div|tr|li|h[1-6]|blockquote|section|article|table)>", "\n\n", s)
    s = re.sub(r"(?is)<(?:td|th)[^>]*>", " ", s)
    s = re.sub(r"(?s)<[^>]+>", " ", s)
    s = html_mod.unescape(s)
    s = re.sub(r"[\u034f\u200b\ufeff\u00ad]+", "", s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.split("\n")]
    out_lines: List[str] = []
    blank_run = 0
    for ln in lines:
        if not ln:
            blank_run += 1
            if blank_run <= 1 and out_lines:
                out_lines.append("")
        else:
            blank_run = 0
            out_lines.append(ln)
    return "\n".join(out_lines).strip()


def _clean_email_text_for_translation(body_text: str, body_html: str = "") -> str:
    """Produces crisp, clean plain text free of MSO comments, VML tags, and raw HTML before sending to translator."""
    raw = (body_text or "").strip()
    has_html_junk = bool(re.search(r"<!--\[if|<!\[endif|<v:[a-z]+|xmlns:v=|<table\b|<div\b|<html\b", raw, re.I))
    if (not raw or has_html_junk) and (body_html or "").strip():
        cand = _html_to_clean_paragraphs(body_html)
        if cand:
            return cand
    if not raw:
        return ""
    s = raw
    s = re.sub(r"(?is)<!--\[if\s+mso[^\]]*\]>.*?<!\[endif\]-->", "\n", s)
    s = re.sub(r"(?is)<!--\[if\s+false[^\]]*\]>.*?<!\[endif\]-->", "\n", s)
    s = re.sub(r"(?is)<!--.*?-->", " ", s)
    s = re.sub(r"(?is)<!\[if[^\]]*\]>|<!\[endif\]>", " ", s)
    s = re.sub(r"(?is)</?(?:v|o|w):[^>]+>", " ", s)
    s = re.sub(r"(?is)<(?:style|script)[^>]*>.*?</(?:style|script)>", " ", s)
    s = re.sub(r"(?is)</?(?:p|div|tr|br|td|th|table|span|a|img|font|center|b|strong|i|em)\b[^>]*>", " ", s)
    s = html_mod.unescape(s)
    s = re.sub(r"[\u034f\u200b\ufeff\u00ad]+", "", s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.split("\n")]
    cleaned: List[str] = []
    blank_run = 0
    for ln in lines:
        if not ln:
            blank_run += 1
            if blank_run <= 1 and cleaned:
                cleaned.append("")
        else:
            blank_run = 0
            cleaned.append(ln)
    return "\n".join(cleaned).strip()


def decode_payload(part: email.message.Message) -> str:
    payload = part.get_payload(decode=True)
    if payload is None:
        raw = part.get_payload()
        return raw if isinstance(raw, str) else ""
    charset = part.get_content_charset() or "utf-8"
    for enc in [charset, "utf-8", "windows-1256", "iso-8859-1", "latin-1"]:
        try:
            return payload.decode(enc, errors="replace")
        except LookupError:
            continue
    return payload.decode("utf-8", errors="replace")


def parse_headers_only(header_bytes: bytes) -> Dict[str, Any]:
    msg = email.message_from_bytes(header_bytes)
    from_raw = decode_mime_header(msg.get("From", ""))
    sender_name, sender_email = email.utils.parseaddr(from_raw)
    sender_name = decode_mime_header(sender_name) or sender_email or "ناشناس"

    to_raw = decode_mime_header(msg.get("To", ""))
    cc_raw = decode_mime_header(msg.get("Cc", ""))
    subject = decode_mime_header(msg.get("Subject", "")) or "(بدون موضوع)"
    message_id = (msg.get("Message-ID") or "").strip()

    date_ts = 0
    date_hdr = msg.get("Date")
    if date_hdr:
        try:
            dt = email.utils.parsedate_to_datetime(date_hdr)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            date_ts = int(dt.timestamp())
        except Exception:
            date_ts = int(time.time())
    else:
        date_ts = int(time.time())

    return {
        "message_id": message_id,
        "sender_name": sender_name,
        "sender_email": sender_email,
        "recipients": to_raw,
        "cc": cc_raw,
        "subject": subject,
        "date_ts": date_ts,
        "date_display": format_date_human(date_ts),
    }


def parse_raw_email(raw_bytes: bytes) -> Dict[str, Any]:
    msg = email.message_from_bytes(raw_bytes)
    hdr = parse_headers_only(raw_bytes)

    body_text = ""
    body_html = ""
    attachments: List[Dict[str, Any]] = []

    if msg.is_multipart():
        part_index = 0
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            disp = (part.get("Content-Disposition") or "").lower()
            filename = part.get_filename()
            ctype = part.get_content_type().lower()

            if filename or "attachment" in disp:
                fname = decode_mime_header(filename) if filename else f"attachment-{part_index}"
                raw_att = part.get_payload(decode=True) or b""
                attachments.append(
                    {
                        "part_index": part_index,
                        "filename": fname,
                        "content_type": ctype,
                        "size": len(raw_att),
                    }
                )
            elif ctype == "text/plain" and not body_text:
                body_text = decode_payload(part)
            elif ctype == "text/html" and not body_html:
                body_html = decode_payload(part)
            part_index += 1
    else:
        ctype = msg.get_content_type().lower()
        content = decode_payload(msg)
        if ctype == "text/html":
            body_html = content
        else:
            body_text = content

    if not body_text and body_html:
        body_text = strip_html(body_html)

    snippet = re.sub(r"\s+", " ", (body_text or strip_html(body_html) or "")).strip()[:180]

    return {
        **hdr,
        "snippet": snippet,
        "body_text": body_text,
        "body_html": sanitize_email_html(body_html),
        "attachments": attachments,
    }


# ---------------------------------------------------------------------------
# IMAP Connection, Mailbox Discovery & Ultra-Fast Batch Fetch Parsing
# ---------------------------------------------------------------------------

LABEL_PALETTE = [
    "#5b7aa8",
    "#528b70",
    "#b8764a",
    "#7c67ad",
    "#ae5e6a",
    "#b39543",
    "#568d99",
    "#6e7c91",
]


def pick_label_color(name: str) -> str:
    if name == REFEREE_LABEL_NAME:
        return "#7c67ad"
    idx = sum(ord(c) for c in name) % len(LABEL_PALETTE)
    return LABEL_PALETTE[idx]


DEDUP_KEY_SQL = (
    "COALESCE("
    "NULLIF(LOWER(TRIM(REPLACE(REPLACE(COALESCE(e.message_id, ''), '<', ''), '>', ''))), ''), "
    "LOWER(TRIM(COALESCE(e.sender_email, ''))) || '|' || "
    "LOWER(TRIM(COALESCE(e.subject, ''))) || '|' || "
    "CAST(COALESCE(e.date_ts, 0) AS TEXT))"
)


def compute_email_dedup_key(message_id: str = "", sender_email: str = "", subject: str = "", date_ts: int = 0) -> str:
    clean_mid = (message_id or "").replace("<", "").replace(">", "").strip().lower()
    if clean_mid:
        return clean_mid
    return f"{(sender_email or '').strip().lower()}|{(subject or '').strip().lower()}|{int(date_ts or 0)}"


def make_ssl_context(ignore_ssl: bool = False) -> ssl.SSLContext:
    ctx = ssl.create_default_context()
    if ignore_ssl:
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
    return ctx


def _has_duplicate_in_other_account(
    conn: sqlite3.Connection,
    account_id: int,
    message_id: str,
    sender_email: str,
    subject: str,
    date_ts: int,
) -> bool:
    """Returns True if another account already holds a copy of this exact email (e.g. forwarded)."""
    dkey = compute_email_dedup_key(message_id, sender_email, subject, date_ts)
    if not dkey:
        return False
    row = conn.execute(
        f"SELECT 1 FROM emails e WHERE e.account_id != ? AND {DEDUP_KEY_SQL} = ? LIMIT 1",
        (int(account_id), dkey),
    ).fetchone()
    return row is not None


def _attach_matched_accounts(conn: sqlite3.Connection, items: List[Dict[str, Any]]) -> None:
    """
    Enriches each email dict with `matched_accounts` (all distinct accounts holding a copy of this email,
    ordered by accounts.sort_order, accounts.id) and merges unread/star status across copies.
    """
    if not items:
        return
    key_by_idx: List[str] = []
    unique_keys: List[str] = []
    seen_k = set()
    for d in items:
        k = compute_email_dedup_key(
            d.get("message_id") or "",
            d.get("sender_email") or "",
            d.get("subject") or "",
            int(d.get("date_ts") or 0),
        )
        key_by_idx.append(k)
        if k and k not in seen_k:
            seen_k.add(k)
            unique_keys.append(k)

    if not unique_keys:
        return

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    # Query in chunks of 100 keys to stay well below SQLite's parameter limit
    for start in range(0, len(unique_keys), 100):
        chunk = unique_keys[start : start + 100]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT {DEDUP_KEY_SQL} AS dkey,
                   e.id AS email_id, e.account_id, e.is_read, e.is_starred, e.labels_json,
                   a.name AS account_name, a.email AS account_email, a.color AS account_color
            FROM emails e
            JOIN accounts a ON a.id = e.account_id
            WHERE {DEDUP_KEY_SQL} IN ({placeholders})
            ORDER BY COALESCE(a.sort_order, 0) ASC, a.id ASC, e.id ASC
            """,
            tuple(chunk),
        ).fetchall()
        for r in rows:
            dk = r["dkey"]
            grouped.setdefault(dk, []).append(dict(r))

    for d, dk in zip(items, key_by_idx):
        copies = grouped.get(dk) or []
        seen_acc = set()
        matched: List[Dict[str, Any]] = []
        dup_ids: List[int] = []
        any_starred = bool(d.get("is_starred"))
        any_unread = not bool(d.get("is_read"))
        merged_labels = list(d.get("labels") or [])
        lbl_seen = set(merged_labels)

        for cp in copies:
            aid = int(cp["account_id"])
            if int(cp["email_id"]) != int(d["id"]):
                dup_ids.append(int(cp["email_id"]))
            if cp.get("is_starred"):
                any_starred = True
            if not cp.get("is_read"):
                any_unread = True
            for lb in _safe_json_list(cp.get("labels_json")):
                if lb not in lbl_seen:
                    lbl_seen.add(lb)
                    merged_labels.append(lb)
            if aid not in seen_acc:
                seen_acc.add(aid)
                matched.append({
                    "id": aid,
                    "name": cp["account_name"],
                    "email": cp["account_email"],
                    "color": cp["account_color"] or "#5b7aa8",
                    "email_id": int(cp["email_id"]),
                })

        if not matched:
            matched = [{
                "id": int(d["account_id"]),
                "name": d.get("account_name") or "",
                "email": d.get("account_email") or "",
                "color": d.get("account_color") or "#5b7aa8",
                "email_id": int(d["id"]),
            }]

        d["matched_accounts"] = matched
        if len(matched) > 1:
            d["is_starred"] = 1 if any_starred else 0
            d["is_read"] = 0 if any_unread else 1
            d["labels"] = merged_labels
            d["duplicate_email_ids"] = dup_ids


def connect_imap(account: sqlite3.Row) -> imaplib.IMAP4_SSL:
    ignore_ssl = bool(account["ignore_ssl"]) if "ignore_ssl" in account.keys() else False
    ctx = make_ssl_context(ignore_ssl)
    imap = imaplib.IMAP4_SSL(account["imap_host"], int(account["imap_port"]), ssl_context=ctx, timeout=12)
    auth_type = account["auth_type"] if "auth_type" in account.keys() else "password"
    if auth_type == "google_oauth":
        tok = refresh_google_access_token(account["id"])
        auth_bytes = build_xoauth2_string(account["email"], tok)
        imap.authenticate("XOAUTH2", lambda _challenge: auth_bytes)
    else:
        imap.login(account["email"], account["password"])
    return imap


def parse_imap_list_item(item: Any) -> Optional[Tuple[str, str, str]]:
    if isinstance(item, tuple) and len(item) >= 2:
        prefix = item[0].decode("utf-8", errors="replace") if isinstance(item[0], bytes) else str(item[0])
        literal = item[1].decode("utf-8", errors="replace") if isinstance(item[1], bytes) else str(item[1])
        m = re.match(r'^\(([^)]*)\)\s+(?:"([^"]*)"|NIL)\s+\{\d+\}$', prefix.strip())
        if not m:
            return None
        flags_str = m.group(1)
        delim = m.group(2) if m.group(2) is not None else "/"
        return flags_str, delim, literal.strip()

    if not isinstance(item, bytes):
        return None

    text = item.decode("utf-8", errors="replace").strip()
    m = re.match(r'^\(([^)]*)\)\s+"([^"]*)"\s+(.*)$', text)
    if not m:
        m = re.match(r'^\(([^)]*)\)\s+NIL\s+(.*)$', text)
        if not m:
            return None
        flags_str, name_part = m.group(1), m.group(2).strip()
        delim = "/"
    else:
        flags_str, delim, name_part = m.group(1), m.group(2), m.group(3).strip()

    if name_part.startswith('"') and name_part.endswith('"'):
        name_part = name_part[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return flags_str, delim, name_part


def get_cached_mailboxes(
    account_id: int,
    imap: imaplib.IMAP4_SSL,
    force_refresh: bool = False,
) -> Tuple[Dict[str, str], List[Tuple[str, str]]]:
    now_m = time.time()
    if not force_refresh:
        with MAILBOX_CACHE_LOCK:
            cached = MAILBOX_CACHE.get(account_id)
            if cached and (now_m - cached[0]) < MAILBOX_CACHE_TTL:
                return dict(cached[1]), list(cached[2])
    fmap, clbls = discover_mailboxes(imap)
    with MAILBOX_CACHE_LOCK:
        MAILBOX_CACHE[account_id] = (now_m, dict(fmap), list(clbls))
    return fmap, clbls


def discover_mailboxes(imap: imaplib.IMAP4_SSL) -> Tuple[Dict[str, str], List[Tuple[str, str]]]:
    folder_map: Dict[str, str] = {"inbox": "INBOX"}
    custom_labels: List[Tuple[str, str]] = []

    typ, data = imap.list()
    if typ != "OK" or not data:
        return folder_map, custom_labels

    for item in data:
        parsed = parse_imap_list_item(item)
        if not parsed:
            continue
        flags_str, _delim, raw_name = parsed
        flag_tokens = {f.lower() for f in flags_str.split()}

        if "\\noselect" in flag_tokens:
            continue

        decoded = imap_utf7_decode(raw_name)
        dec_lower = decoded.lower()
        leaf_lower = dec_lower.split("/")[-1].strip()

        if raw_name.upper() == "INBOX":
            folder_map["inbox"] = raw_name
            continue

        if "\\sent" in flag_tokens:
            folder_map["sent"] = raw_name
            continue
        if "\\drafts" in flag_tokens:
            folder_map["drafts"] = raw_name
            continue
        if "\\trash" in flag_tokens or "\\bin" in flag_tokens:
            folder_map["trash"] = raw_name
            continue
        if "\\junk" in flag_tokens or "\\spam" in flag_tokens:
            folder_map["spam"] = raw_name
            continue
        if "\\all" in flag_tokens or "\\archive" in flag_tokens:
            folder_map["archive"] = raw_name
            continue
        if "\\flagged" in flag_tokens:
            folder_map["starred"] = raw_name
            continue
        if "\\important" in flag_tokens:
            continue

        if dec_lower.startswith("[gmail]/") or dec_lower.startswith("[google mail]/"):
            if "sent" in leaf_lower or "ارسال" in leaf_lower:
                folder_map.setdefault("sent", raw_name)
            elif "draft" in leaf_lower or "پیش" in leaf_lower:
                folder_map.setdefault("drafts", raw_name)
            elif "trash" in leaf_lower or "bin" in leaf_lower or "حذف" in leaf_lower or "زباله" in leaf_lower:
                folder_map.setdefault("trash", raw_name)
            elif "spam" in leaf_lower or "junk" in leaf_lower or "هرزنامه" in leaf_lower:
                folder_map.setdefault("spam", raw_name)
            elif "all mail" in leaf_lower or "همه" in leaf_lower:
                folder_map.setdefault("archive", raw_name)
            elif "star" in leaf_lower or "ستاره" in leaf_lower:
                folder_map.setdefault("starred", raw_name)
            continue

        if leaf_lower in ("sent", "sent items", "sent messages"):
            folder_map.setdefault("sent", raw_name)
            continue
        if leaf_lower in ("drafts", "draft"):
            folder_map.setdefault("drafts", raw_name)
            continue
        if leaf_lower in ("trash", "deleted", "deleted items", "bin"):
            folder_map.setdefault("trash", raw_name)
            continue
        if leaf_lower in ("spam", "junk", "junk e-mail", "bulk mail"):
            folder_map.setdefault("spam", raw_name)
            continue
        if leaf_lower in ("archive", "all mail"):
            folder_map.setdefault("archive", raw_name)
            continue

        custom_labels.append((decoded, raw_name))

    return folder_map, custom_labels


def parse_x_gm_labels(meta_str: str) -> List[str]:
    m = re.search(r"X-GM-LABELS\s+\(([^)]*)\)", meta_str)
    if not m:
        return []
    inner = m.group(1).strip()
    if not inner:
        return []

    tokens = re.findall(r'"((?:\\.|[^"\\])*)"|([^\s]+)', inner)
    labels: List[str] = []
    for quoted, plain in tokens:
        raw = quoted.replace('\\"', '"').replace("\\\\", "\\") if quoted else plain
        if not raw or raw.startswith("\\"):
            continue
        decoded = imap_utf7_decode(raw)
        if decoded and decoded not in labels:
            labels.append(decoded)
    return labels


def parse_batch_fetch_items(mdata: List[Any]) -> List[Tuple[str, bytes]]:
    """
    Groups imaplib batch FETCH tuples with their trailing metadata bytes.
    In Gmail IMAP, FLAGS / X-GM-LABELS / BODYSTRUCTURE often appear in the trailing
    bytes item right after (meta_prefix, header_literal)!
    Returns list of (combined_meta_str, payload_bytes).
    """
    entries: List[Tuple[str, bytes]] = []
    i = 0
    n = len(mdata)
    while i < n:
        item = mdata[i]
        if isinstance(item, tuple) and len(item) >= 2:
            meta_parts = [item[0].decode("utf-8", errors="replace") if isinstance(item[0], bytes) else str(item[0])]
            payload = item[1] if isinstance(item[1], bytes) else b""
            j = i + 1
            while j < n and isinstance(mdata[j], bytes):
                meta_parts.append(mdata[j].decode("utf-8", errors="replace"))
                j += 1
            entries.append((" ".join(meta_parts), payload))
            i = j
        else:
            i += 1
    return entries


def detect_attachments_from_bodystructure(meta_str: str) -> int:
    low = meta_str.lower()
    if '"attachment"' in low or '("filename"' in low or '("name"' in low:
        return 1
    return 0


def ensure_label_exists(
    conn: sqlite3.Connection,
    imap: imaplib.IMAP4_SSL,
    account_id: int,
    label_name: str,
    known_labels: set,
    color: Optional[str] = None,
) -> str:
    clean_name = (label_name or "").strip()
    encoded = imap_utf7_encode(clean_name)
    low_known = {(k or "").strip().lower() for k in known_labels}
    if clean_name.lower() not in low_known:
        try:
            imap.create(quote_imap(encoded))
        except Exception:
            pass
        known_labels.add(clean_name)
    conn.execute(
        """
        INSERT INTO labels (account_id, name, imap_name, color, is_system)
        VALUES (?, ?, ?, ?, 0)
        ON CONFLICT(account_id, name) DO UPDATE SET
            imap_name = excluded.imap_name,
            color = COALESCE(NULLIF(?, ''), labels.color)
        """,
        (account_id, clean_name, encoded, (color or pick_label_color(clean_name)), (color or "")),
    )
    return encoded


def _norm_filter_text(s: str) -> str:
    t = (s or "").replace("\u200c", " ").replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
    t = re.sub(r"\s+", " ", t)
    return t.lower().strip()


def _parse_filter_keywords(raw: str) -> List[str]:
    parts = re.split(r"[,،;؛\n]+", raw or "")
    return [_norm_filter_text(p) for p in parts if _norm_filter_text(p)]


def get_enabled_smart_filters(conn: sqlite3.Connection) -> List[Dict[str, Any]]:
    rows = conn.execute(
        "SELECT * FROM smart_filters WHERE enabled = 1 ORDER BY is_builtin_referee DESC, id ASC"
    ).fetchall()
    return [dict(r) for r in rows]


def email_matches_smart_filter(
    flt: Dict[str, Any],
    subject: str,
    sender_name: str,
    sender_email: str,
    body_text: str = "",
    snippet: str = "",
) -> bool:
    sender_kws = _parse_filter_keywords(flt.get("match_sender") or "")
    subj_kws = _parse_filter_keywords(flt.get("match_subject") or "")
    body_kws = _parse_filter_keywords(flt.get("match_body") or "")

    has_custom = bool(sender_kws or subj_kws or body_kws)
    full_body = f"{snippet} {body_text}".strip()
    if flt.get("is_builtin_referee"):
        if is_referee_email(subject, sender_name, sender_email, full_body):
            return True
        if not has_custom:
            return False

    if not has_custom:
        return False

    sender_blob = _norm_filter_text(f"{sender_name} {sender_email}")
    subj_blob = _norm_filter_text(subject)
    body_blob = _norm_filter_text(f"{subject} {full_body}")

    if sender_kws and not any(k in sender_blob for k in sender_kws):
        return False
    if subj_kws and not any(k in subj_blob for k in subj_kws):
        return False
    if body_kws and not any(k in body_blob for k in body_kws):
        return False
    return True


def apply_custom_label_if_needed(
    conn: sqlite3.Connection,
    imap: imaplib.IMAP4_SSL,
    account: sqlite3.Row,
    uid: str,
    target_mailbox: str,
    label_name: str,
    label_color: Optional[str],
    existing_labels: List[str],
    known_labels: set,
    readonly_selected: bool,
) -> Tuple[List[str], bool]:
    clean_lbl = (label_name or "").strip()
    if not clean_lbl:
        return existing_labels, readonly_selected
    low_lbl = clean_lbl.lower()
    if any((l or "").strip().lower() == low_lbl for l in existing_labels):
        return existing_labels, readonly_selected

    encoded = ensure_label_exists(conn, imap, account["id"], clean_lbl, known_labels, color=label_color)
    if readonly_selected:
        imap.select(quote_imap(target_mailbox), readonly=False)
        readonly_selected = False

    try:
        if account["is_gmail"]:
            typ, _ = imap.uid("store", uid, "+X-GM-LABELS", f"({quote_imap(encoded)})")
            if typ == "OK":
                existing_labels = list(existing_labels) + [clean_lbl]
        else:
            imap.uid("copy", uid, quote_imap(encoded))
            existing_labels = list(existing_labels) + [clean_lbl]
    except Exception:
        pass
    return existing_labels, readonly_selected


def apply_matching_smart_filters(
    conn: sqlite3.Connection,
    imap: imaplib.IMAP4_SSL,
    account: sqlite3.Row,
    uid: str,
    target_mailbox: str,
    existing_labels: List[str],
    known_labels: set,
    readonly_selected: bool,
    smart_filters: List[Dict[str, Any]],
    subject: str,
    sender_name: str,
    sender_email: str,
    body_text: str = "",
) -> Tuple[List[str], bool, int]:
    added = 0
    lbls = list(existing_labels)
    for flt in smart_filters:
        if not email_matches_smart_filter(flt, subject, sender_name, sender_email, body_text):
            continue
        before = len(lbls)
        lbls, readonly_selected = apply_custom_label_if_needed(
            conn,
            imap,
            account,
            uid,
            target_mailbox,
            flt["label_name"],
            flt.get("color"),
            lbls,
            known_labels,
            readonly_selected,
        )
        if len(lbls) > before:
            added += 1
    return lbls, readonly_selected, added


def apply_referee_label_if_needed(
    conn: sqlite3.Connection,
    imap: imaplib.IMAP4_SSL,
    account: sqlite3.Row,
    uid: str,
    target_mailbox: str,
    existing_labels: List[str],
    known_labels: set,
    readonly_selected: bool,
) -> Tuple[List[str], bool]:
    if any(REFEREE_LABEL_NAME in l or "referee" in l.lower() for l in existing_labels):
        return existing_labels, readonly_selected

    encoded = ensure_label_exists(conn, imap, account["id"], REFEREE_LABEL_NAME, known_labels)
    if readonly_selected:
        imap.select(quote_imap(target_mailbox), readonly=False)
        readonly_selected = False

    try:
        if account["is_gmail"]:
            typ, _ = imap.uid("store", uid, "+X-GM-LABELS", f"({quote_imap(encoded)})")
            if typ == "OK":
                existing_labels = list(existing_labels) + [REFEREE_LABEL_NAME]
        else:
            imap.uid("copy", uid, quote_imap(encoded))
            existing_labels = list(existing_labels) + [REFEREE_LABEL_NAME]
    except Exception:
        pass
    return existing_labels, readonly_selected


def _sync_single_folder_fast(
    conn: sqlite3.Connection,
    imap: imaplib.IMAP4_SSL,
    account: sqlite3.Row,
    folder_map: Dict[str, str],
    known_labels: set,
    folder: str,
    limit: int = 40,
    custom_imap_mailbox: Optional[str] = None,
    chunk_size: int = 250,
) -> Dict[str, Any]:
    """
    ULTRA-FAST chunked batch header sync.
    - When limit > 0: fetches the newest `limit` messages (in chunks of `chunk_size`).
    - When limit == 0: fetches ALL messages in the folder from newest down to 1 in chunks,
      committing after each chunk so emails appear progressively without any artificial cap.
    """
    active_smart_filters = get_enabled_smart_filters(conn) if folder == "inbox" else []

    target_mailbox = custom_imap_mailbox or folder_map.get(folder)
    if not target_mailbox:
        if account["is_gmail"]:
            gm_fallbacks = {
                "inbox": "INBOX",
                "sent": "[Gmail]/Sent Mail",
                "drafts": "[Gmail]/Drafts",
                "trash": "[Gmail]/Trash",
                "spam": "[Gmail]/Spam",
                "archive": "[Gmail]/All Mail",
                "starred": "[Gmail]/Starred",
            }
            target_mailbox = gm_fallbacks.get(folder, "INBOX")
        else:
            fallback = {
                "inbox": "INBOX",
                "sent": "Sent",
                "drafts": "Drafts",
                "trash": "Trash",
                "spam": "Spam",
                "archive": "Archive",
                "starred": "INBOX",
            }
            target_mailbox = fallback.get(folder, "INBOX")

    readonly_selected = True
    typ, sel_data = imap.select(quote_imap(target_mailbox), readonly=True)
    if typ != "OK":
        return {"synced": 0, "auto_labeled": 0, "mailbox": target_mailbox, "note": "پوشه در سرور یافت نشد"}

    total_msgs = None
    if sel_data and sel_data[0]:
        raw_cnt = sel_data[0].decode("ascii", errors="ignore").strip()
        if raw_cnt.isdigit():
            total_msgs = int(raw_cnt)

    if total_msgs is None:
        return {"synced": 0, "auto_labeled": 0, "mailbox": target_mailbox, "note": "پاسخ نامعتبر از سرور"}

    if total_msgs == 0:
        conn.execute("DELETE FROM emails WHERE account_id = ? AND folder = ?", (account["id"], folder))
        conn.commit()
        return {"synced": 0, "auto_labeled": 0, "total_in_view": 0, "total_on_server": 0, "mailbox": target_mailbox}

    is_gmail = bool(account["is_gmail"])
    meta_only_spec = "(UID FLAGS X-GM-LABELS)" if is_gmail else "(UID FLAGS)"
    header_spec = (
        "(UID FLAGS X-GM-LABELS BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID)])"
        if is_gmail
        else "(UID FLAGS BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID)])"
    )

    existing_rows = conn.execute(
        "SELECT uid, is_read, is_starred, labels_json, imap_mailbox FROM emails WHERE account_id = ? AND folder = ?",
        (account["id"], folder),
    ).fetchall()
    existing_map: Dict[str, Tuple[int, int, str, str]] = {
        r["uid"]: (int(r["is_read"] or 0), int(r["is_starred"] or 0), r["labels_json"] or "[]", r["imap_mailbox"] or "")
        for r in existing_rows
    }
    existing_uids = set(existing_map.keys())

    seen_uids = set()
    synced_count = 0
    auto_labeled_count = 0
    full_pass = False
    new_unread_items: List[Dict[str, str]] = []

    def _extract_meta_strings(mdata: List[Any]) -> List[str]:
        out_s: List[str] = []
        for item in mdata:
            if isinstance(item, bytes):
                s = item.decode("utf-8", errors="replace")
                if "UID " in s:
                    out_s.append(s)
            elif isinstance(item, tuple):
                parts = []
                for p in item:
                    if isinstance(p, bytes):
                        parts.append(p.decode("utf-8", errors="replace"))
                    elif isinstance(p, str):
                        parts.append(p)
                comb = " ".join(parts)
                if "UID " in comb:
                    out_s.append(comb)
        return out_s

    def _process_meta_pass(mdata: List[Any]) -> List[str]:
        """Pass 1: Ultra-lightweight flag/label sync; returns ONLY UIDs missing from SQLite."""
        missing: List[str] = []
        changed_rows = 0
        for meta_str in _extract_meta_strings(mdata):
            um = re.search(r"UID\s+(\d+)", meta_str)
            if not um:
                continue
            uid = um.group(1)
            seen_uids.add(uid)
            if uid not in existing_uids:
                missing.append(uid)
                continue
            is_read = 1 if "\\Seen" in meta_str else 0
            is_starred = 1 if "\\Flagged" in meta_str else 0
            prev_r, prev_s, prev_lj, prev_mb = existing_map[uid]
            if is_gmail:
                lbls_json = json.dumps(parse_x_gm_labels(meta_str), ensure_ascii=False)
                if (is_read, is_starred, lbls_json, target_mailbox) != (prev_r, prev_s, prev_lj, prev_mb):
                    conn.execute(
                        """
                        UPDATE emails
                        SET is_read = ?, is_starred = ?, labels_json = ?, imap_mailbox = ?
                        WHERE account_id = ? AND folder = ? AND uid = ?
                        """,
                        (is_read, is_starred, lbls_json, target_mailbox, account["id"], folder, uid),
                    )
                    existing_map[uid] = (is_read, is_starred, lbls_json, target_mailbox)
                    changed_rows += 1
            else:
                if (is_read, is_starred, target_mailbox) != (prev_r, prev_s, prev_mb):
                    conn.execute(
                        """
                        UPDATE emails
                        SET is_read = ?, is_starred = ?, imap_mailbox = ?
                        WHERE account_id = ? AND folder = ? AND uid = ?
                        """,
                        (is_read, is_starred, target_mailbox, account["id"], folder, uid),
                    )
                    existing_map[uid] = (is_read, is_starred, prev_lj, target_mailbox)
                    changed_rows += 1
        if changed_rows:
            conn.commit()
        return missing

    def _process_new_headers_pass(mdata: List[Any]) -> None:
        """Pass 2: Fetches & inserts ONLY brand-new messages not already cached locally."""
        nonlocal synced_count, auto_labeled_count, readonly_selected
        parsed_entries = parse_batch_fetch_items(mdata)
        for meta_str, header_bytes in parsed_entries:
            um = re.search(r"UID\s+(\d+)", meta_str)
            if not um:
                continue
            uid = um.group(1)
            seen_uids.add(uid)
            if uid in existing_uids:
                continue

            is_read = 1 if "\\Seen" in meta_str else 0
            is_starred = 1 if "\\Flagged" in meta_str else 0
            lbls = parse_x_gm_labels(meta_str) if is_gmail else []
            has_att = detect_attachments_from_bodystructure(meta_str)
            hdr = parse_headers_only(header_bytes)

            if hdr["sender_email"]:
                upsert_contact(conn, hdr["sender_email"], hdr["sender_name"], hdr["date_ts"])
            extract_and_store_contacts(conn, hdr["recipients"], hdr["date_ts"])
            extract_and_store_contacts(conn, hdr["cc"], hdr["date_ts"])

            if active_smart_filters and folder == "inbox":
                lbls, readonly_selected, added_n = apply_matching_smart_filters(
                    conn, imap, account, uid, target_mailbox, lbls, known_labels, readonly_selected,
                    active_smart_filters, hdr["subject"], hdr["sender_name"], hdr["sender_email"], "",
                )
                auto_labeled_count += added_n

            lbls_json = json.dumps(lbls, ensure_ascii=False)
            cur_ins = conn.execute(
                """
                INSERT OR REPLACE INTO emails (
                    account_id, uid, folder, imap_mailbox, message_id,
                    sender_name, sender_email, recipients, cc, subject,
                    snippet, body_text, body_html, date_ts, date_display,
                    is_read, is_starred, labels_json, attachments_json, has_attachments,
                    smart_checked, body_loaded
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', ?, ?, ?, ?, ?, '[]', ?, 0, 0)
                """,
                (
                    account["id"],
                    uid,
                    folder,
                    target_mailbox,
                    hdr["message_id"],
                    hdr["sender_name"],
                    hdr["sender_email"],
                    hdr["recipients"],
                    hdr["cc"],
                    hdr["subject"],
                    hdr["date_ts"],
                    hdr["date_display"],
                    is_read,
                    is_starred,
                    lbls_json,
                    has_att,
                ),
            )
            existing_uids.add(uid)
            existing_map[uid] = (is_read, is_starred, lbls_json, target_mailbox)
            synced_count += 1
            if folder == "inbox" and is_read == 0:
                if not _has_duplicate_in_other_account(conn, account["id"], hdr["message_id"], hdr["sender_email"], hdr["subject"], hdr["date_ts"]):
                    new_unread_items.append({
                        "id": cur_ins.lastrowid,
                        "uid": uid,
                        "sender_name": hdr["sender_name"],
                        "sender_email": hdr["sender_email"],
                        "subject": hdr["subject"],
                    })

    def _fetch_missing_headers(missing_uids: List[str]) -> None:
        if not missing_uids:
            return
        for idx_m in range(0, len(missing_uids), 100):
            sub = missing_uids[idx_m : idx_m + 100]
            typ_h, hdata = imap.uid("fetch", ",".join(sub), header_spec)
            if typ_h == "OK" and hdata:
                _process_new_headers_pass(hdata)
                conn.commit()

    if folder == "starred" and "starred" not in folder_map:
        typ_s, sdata = imap.uid("search", None, "FLAGGED")
        if typ_s != "OK" or not sdata or not sdata[0]:
            conn.execute("DELETE FROM emails WHERE account_id = ? AND folder = ?", (account["id"], folder))
            conn.commit()
            return {"synced": 0, "auto_labeled": 0, "total_in_view": 0, "total_on_server": 0, "mailbox": target_mailbox}
        all_uids = sdata[0].decode("ascii", errors="ignore").split()
        target_uids = all_uids if limit == 0 else all_uids[-limit:]
        full_pass = (limit == 0 or len(all_uids) <= limit)
        target_uids.reverse()
        for idx in range(0, len(target_uids), chunk_size):
            batch = target_uids[idx : idx + chunk_size]
            typ_f, mdata = imap.uid("fetch", ",".join(batch), meta_only_spec)
            if typ_f == "OK" and mdata:
                miss = _process_meta_pass(mdata)
                _fetch_missing_headers(miss)
    else:
        min_seq = 1 if limit == 0 else max(1, total_msgs - limit + 1)
        full_pass = (min_seq == 1)
        end_seq = total_msgs
        while end_seq >= min_seq:
            start_seq = max(min_seq, end_seq - chunk_size + 1)
            seq_range = f"{start_seq}:{end_seq}"
            typ_f, mdata = imap.fetch(seq_range, meta_only_spec)
            if typ_f == "OK" and mdata:
                miss = _process_meta_pass(mdata)
                _fetch_missing_headers(miss)
            end_seq = start_seq - 1

    should_prune = bool(seen_uids) and (full_pass or folder != "archive")
    if should_prune:
        stale = existing_uids - seen_uids
        for suid in stale:
            conn.execute(
                "DELETE FROM emails WHERE account_id = ? AND folder = ? AND uid = ?",
                (account["id"], folder, suid),
            )
        conn.commit()

    return {
        "synced": synced_count,
        "auto_labeled": auto_labeled_count,
        "new_unread_items": new_unread_items,
        "total_in_view": len(seen_uids),
        "total_on_server": total_msgs,
        "full_pass": full_pass,
        "mailbox": target_mailbox,
    }


def sync_account_folders(
    account_id: int,
    folders: List[str],
    limit: int = 40,
    custom_imap_mailbox: Optional[str] = None,
    notify_new: bool = False,
) -> Dict[str, Any]:
    """Thread-safe per-account fast batch sync with isolated per-folder error handling."""
    lock = get_account_lock(account_id)
    with lock:
        conn = None
        try:
            conn = get_db()
            account = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
            if not account:
                return {"ok": False, "error": "اکانت یافت نشد"}

            imap = connect_imap(account)
            try:
                folder_map, custom_labels = get_cached_mailboxes(account["id"], imap, force_refresh=bool(custom_imap_mailbox))
                known_labels = set()

                for decoded_name, raw_name in custom_labels:
                    known_labels.add(decoded_name)
                    conn.execute(
                        """
                        INSERT INTO labels (account_id, name, imap_name, color, is_system)
                        VALUES (?, ?, ?, ?, 0)
                        ON CONFLICT(account_id, name) DO UPDATE SET imap_name = excluded.imap_name
                        """,
                        (account["id"], decoded_name, raw_name, pick_label_color(decoded_name)),
                    )
                conn.commit()

                had_prior_sync = int(account["last_sync"] or 0) > 0
                total_synced = 0
                total_auto_labeled = 0
                all_new_unread: List[Dict[str, str]] = []
                details: Dict[str, Any] = {}

                for f in folders:
                    f_limit = 0 if (limit == 0) else (limit if f in ("inbox", "archive") else min(limit, 50))
                    try:
                        res = _sync_single_folder_fast(
                            conn,
                            imap,
                            account,
                            folder_map,
                            known_labels,
                            folder=f,
                            limit=f_limit,
                            custom_imap_mailbox=custom_imap_mailbox if len(folders) == 1 else None,
                        )
                        total_synced += int(res.get("synced", 0))
                        total_auto_labeled += int(res.get("auto_labeled", 0))
                        if f == "inbox" and res.get("new_unread_items"):
                            all_new_unread.extend(res["new_unread_items"])
                        details[f] = res
                    except Exception as f_exc:
                        details[f] = {"synced": 0, "error": str(f_exc)}

                conn.execute("UPDATE accounts SET last_sync = ? WHERE id = ?", (int(time.time()), account["id"]))
                conn.commit()

                if notify_new and had_prior_sync and all_new_unread:
                    ui_lang = get_setting(conn, "ui_lang", "en") or "en"
                    acc_color = account["color"] or "#344966"
                    if get_setting(conn, "desktop_notifications", "1") == "1":
                        if len(all_new_unread) == 1:
                            em0 = all_new_unread[0]
                            subj_esc = html_mod.escape(em0["subject"] or "")
                            acc_esc = html_mod.escape(account["name"] or "")
                            if ui_lang == "en":
                                n_title = f"✨  New Mail from {em0['sender_name']}"
                                n_body = f"<b>{subj_esc}</b>\n✦ <i>{acc_esc}</i>"
                            else:
                                n_title = f"✨  نامه جدید از {em0['sender_name']}"
                                n_body = f"<b>{subj_esc}</b>\n✦ <i>صندوق {acc_esc}</i>"
                            send_desktop_notification(
                                n_title,
                                n_body,
                                accent_color=acc_color,
                                badge_text="۱" if ui_lang != "en" else "1",
                                email_id=em0.get("id"),
                                lang=ui_lang,
                                is_markup=True,
                            )
                        else:
                            cnt = len(all_new_unread)
                            em0 = all_new_unread[0]
                            sender_esc = html_mod.escape(em0["sender_name"] or "")
                            subj_esc = html_mod.escape(em0["subject"] or "")
                            if ui_lang == "en":
                                n_title = f"✉️  {cnt} new emails · {account['name']}"
                                n_body = f"<b>{sender_esc}</b>\n{subj_esc}"
                                b_txt = str(cnt) if cnt < 10 else "9+"
                            else:
                                n_title = f"✉️  {_to_fa_digits(cnt)} ایمیل جدید · {account['name']}"
                                n_body = f"<b>{sender_esc}</b>\n{subj_esc}"
                                b_txt = _to_fa_digits(cnt) if cnt < 10 else "+۹"
                            send_desktop_notification(
                                n_title,
                                n_body,
                                accent_color=acc_color,
                                badge_text=b_txt,
                                email_id=em0.get("id"),
                                lang=ui_lang,
                                is_markup=True,
                            )
                    broadcast_sse_event(
                        "new_emails",
                        {
                            "account_id": account["id"],
                            "account_name": account["name"],
                            "account_color": acc_color,
                            "count": len(all_new_unread),
                            "items": all_new_unread[:5],
                        },
                    )
                elif total_synced > 0:
                    broadcast_sse_event("sync_update", {"account_id": account["id"], "synced": total_synced})

                return {
                    "account_id": account["id"],
                    "email": account["email"],
                    "ok": True,
                    "synced": total_synced,
                    "auto_labeled": total_auto_labeled,
                    "new_unread_count": len(all_new_unread),
                    "folders": details,
                }
            finally:
                try:
                    imap.logout()
                except Exception:
                    pass
        except Exception as exc:
            return {"account_id": account_id, "ok": False, "error": str(exc)}
        finally:
            if conn is not None:
                try:
                    conn.close()
                except Exception:
                    pass


def trigger_full_archive_backfill(account_ids: List[int], force: bool = False) -> None:
    """Starts non-blocking background threads to download ALL Archive headers ONCE per account."""
    conn_bf = get_db()
    try:
        already_done = set()
        if not force:
            for aid in account_ids:
                if get_setting(conn_bf, f"archive_backfilled_{aid}", "0") == "1":
                    already_done.add(aid)
    finally:
        conn_bf.close()

    for aid in account_ids:
        if aid in already_done:
            continue
        with ARCHIVE_BACKFILL_GUARD:
            if aid in ARCHIVE_BACKFILL_ACTIVE:
                continue
            ARCHIVE_BACKFILL_ACTIVE.add(aid)

        def _worker(acc_id: int) -> None:
            try:
                res = sync_account_folders(acc_id, folders=["archive"], limit=0)
                if res.get("ok"):
                    c_done = get_db()
                    try:
                        set_setting(c_done, f"archive_backfilled_{acc_id}", "1")
                        c_done.commit()
                    finally:
                        c_done.close()
                SYNC_STATUS["last_auto_sync"] = int(time.time())
            finally:
                with ARCHIVE_BACKFILL_GUARD:
                    ARCHIVE_BACKFILL_ACTIVE.discard(acc_id)

        threading.Thread(target=_worker, args=(aid,), daemon=True).start()


def trigger_secondary_folders_sync(account_ids: List[int], limit: int = 30) -> None:
    """Quietly syncs secondary folders (sent/drafts/starred/archive/spam/trash) in background after fast Inbox sync."""
    for aid in account_ids:
        with SECONDARY_SYNC_GUARD:
            if aid in SECONDARY_SYNC_ACTIVE:
                continue
            SECONDARY_SYNC_ACTIVE.add(aid)

        def _sec_worker(acc_id: int) -> None:
            try:
                res = sync_account_folders(acc_id, folders=SECONDARY_FOLDERS, limit=limit)
                if res.get("synced", 0) > 0:
                    broadcast_sse_event("sync_update", {"account_id": acc_id, "secondary": True})
            except Exception:
                pass
            finally:
                with SECONDARY_SYNC_GUARD:
                    SECONDARY_SYNC_ACTIVE.discard(acc_id)

        threading.Thread(target=_sec_worker, args=(aid,), daemon=True).start()


def fetch_email_body_on_demand(email_id: int) -> None:
    """Fetches full body + attachments for ONE email on demand and caches it permanently in SQLite."""
    conn = get_db()
    row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
    if not row or row["body_loaded"]:
        conn.close()
        return
    account = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["account_id"],)).fetchone()
    active_smart_filters = get_enabled_smart_filters(conn) if row["folder"] == "inbox" else []
    conn.close()
    if not account:
        return

    imap = connect_imap(account)
    try:
        typ, _ = imap.select(quote_imap(row["imap_mailbox"]), readonly=True)
        if typ != "OK":
            return
        typ_m, mdata = imap.uid("fetch", row["uid"], "(BODY.PEEK[])")
        if typ_m != "OK" or not mdata:
            return
        raw_bytes = None
        for item in mdata:
            if isinstance(item, tuple) and len(item) >= 2:
                raw_bytes = item[1]
                break
        if not raw_bytes:
            return

        parsed = parse_raw_email(raw_bytes)
        if parsed.get("attachments"):
            _cache_attachments_from_raw(email_id, raw_bytes)
        lbls = json.loads(row["labels_json"] or "[]")

        conn = get_db()
        try:
            # Check full body against all enabled smart filters if not yet checked
            if active_smart_filters and row["folder"] == "inbox" and not row["smart_checked"]:
                known_rows = conn.execute("SELECT name FROM labels WHERE account_id = ?", (account["id"],)).fetchall()
                known_set = {r["name"] for r in known_rows}
                lbls, _, _ = apply_matching_smart_filters(
                    conn, imap, account, row["uid"], row["imap_mailbox"], lbls, known_set, True,
                    active_smart_filters, parsed["subject"], parsed["sender_name"], parsed["sender_email"], parsed["body_text"],
                )

            conn.execute(
                """
                UPDATE emails
                SET snippet = ?, body_text = ?, body_html = ?,
                    attachments_json = ?, has_attachments = ?,
                    labels_json = ?, smart_checked = 1, body_loaded = 1
                WHERE id = ?
                """,
                (
                    parsed["snippet"],
                    parsed["body_text"],
                    parsed["body_html"],
                    json.dumps(parsed["attachments"], ensure_ascii=False),
                    1 if parsed["attachments"] else 0,
                    json.dumps(lbls, ensure_ascii=False),
                    email_id,
                ),
            )
            conn.commit()
        finally:
            conn.close()
    finally:
        try:
            imap.logout()
        except Exception:
            pass


# ---------------------------------------------------------------------------
# Parallel Background Sync Loop
# ---------------------------------------------------------------------------

_BG_CYCLE_COUNTER = 0


def sync_accounts_parallel(
    account_ids: List[int],
    folders: List[str],
    limit: int = 40,
    label_name: Optional[str] = None,
) -> List[Dict[str, Any]]:
    if not account_ids:
        return []

    def _run_one(aid: int) -> Dict[str, Any]:
        if label_name:
            conn = get_db()
            lbl_row = conn.execute(
                "SELECT imap_name FROM labels WHERE account_id = ? AND name = ?",
                (aid, label_name),
            ).fetchone()
            conn.close()
            if not lbl_row:
                return {"account_id": aid, "ok": True, "synced": 0}
            return sync_account_folders(
                aid,
                folders=[f"label:{label_name}"],
                limit=limit,
                custom_imap_mailbox=lbl_row["imap_name"],
            )
        return sync_account_folders(aid, folders=folders, limit=limit)

    if len(account_ids) == 1:
        return [_run_one(account_ids[0])]

    results: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=min(8, len(account_ids))) as pool:
        fut_map = {pool.submit(_run_one, aid): aid for aid in account_ids}
        for fut in as_completed(fut_map):
            aid = fut_map[fut]
            try:
                results.append(fut.result())
            except Exception as exc:
                results.append({"account_id": aid, "ok": False, "error": str(exc)})
    return results


def _notify_new_inbox_items(conn: sqlite3.Connection, account: sqlite3.Row, new_unread_items: List[Dict[str, Any]]) -> None:
    """Fires instant native desktop notification + live SSE push for newly arrived unread emails."""
    if not new_unread_items:
        return
    ui_lang = get_setting(conn, "ui_lang", "en") or "en"
    acc_color = account["color"] or "#344966"

    if get_setting(conn, "desktop_notifications", "1") == "1":
        if len(new_unread_items) == 1:
            em0 = new_unread_items[0]
            subj_esc = html_mod.escape(em0["subject"] or "")
            acc_esc = html_mod.escape(account["name"] or "")
            if ui_lang == "fa":
                n_title = f"✨  نامه جدید از {em0['sender_name']}"
                n_body = f"<b>{subj_esc}</b>\n✦ <i>صندوق {acc_esc}</i>"
                b_txt = "۱"
            elif ui_lang == "ar":
                n_title = f"✨  رسالة جديدة من {em0['sender_name']}"
                n_body = f"<b>{subj_esc}</b>\n✦ <i>{acc_esc}</i>"
                b_txt = "١"
            elif ui_lang == "ru":
                n_title = f"✨  Новое письмо от {em0['sender_name']}"
                n_body = f"<b>{subj_esc}</b>\n✦ <i>{acc_esc}</i>"
                b_txt = "1"
            else:
                n_title = f"✨  New Mail from {em0['sender_name']}"
                n_body = f"<b>{subj_esc}</b>\n✦ <i>{acc_esc}</i>"
                b_txt = "1"
            send_desktop_notification(
                n_title, n_body, accent_color=acc_color, badge_text=b_txt,
                email_id=em0.get("id"), lang=ui_lang, is_markup=True,
            )
        else:
            cnt = len(new_unread_items)
            em0 = new_unread_items[0]
            sender_esc = html_mod.escape(em0["sender_name"] or "")
            subj_esc = html_mod.escape(em0["subject"] or "")
            if ui_lang == "fa":
                n_title = f"✉️  {_to_fa_digits(cnt)} ایمیل جدید · {account['name']}"
                n_body = f"<b>{sender_esc}</b>\n{subj_esc}"
                b_txt = _to_fa_digits(cnt) if cnt < 10 else "+۹"
            else:
                n_title = f"✉️  {cnt} new emails · {account['name']}"
                n_body = f"<b>{sender_esc}</b>\n{subj_esc}"
                b_txt = str(cnt) if cnt < 10 else "9+"
            send_desktop_notification(
                n_title, n_body, accent_color=acc_color, badge_text=b_txt,
                email_id=em0.get("id"), lang=ui_lang, is_markup=True,
            )

    broadcast_sse_event(
        "new_emails",
        {
            "account_id": account["id"],
            "account_name": account["name"],
            "account_color": acc_color,
            "count": len(new_unread_items),
            "items": new_unread_items[:5],
        },
    )


def _fast_idle_inbox_delta(imap: imaplib.IMAP4_SSL, account: sqlite3.Row) -> int:
    """
    Ultra-fast (~150-300ms) delta fetch executed directly on the ALREADY-OPEN, ALREADY-SELECTED
    IMAP IDLE socket right after `DONE` — zero new TCP/TLS handshake, zero login overhead,
    zero `LIST` command, and zero waiting on secondary-folder sync locks!
    """
    conn = get_db()
    try:
        row_max = conn.execute(
            "SELECT MAX(CAST(uid AS INTEGER)) AS m FROM emails WHERE account_id = ? AND folder = 'inbox'",
            (account["id"],),
        ).fetchone()
        max_uid = int((row_max["m"] if row_max and row_max["m"] is not None else 0) or 0)
        if max_uid <= 0:
            return -1

        existing_rows = conn.execute(
            "SELECT uid FROM emails WHERE account_id = ? AND folder = 'inbox'",
            (account["id"],),
        ).fetchall()
        existing_uids = {r["uid"] for r in existing_rows}

        is_gmail = bool(account["is_gmail"])
        header_spec = (
            "(UID FLAGS X-GM-LABELS BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID)])"
            if is_gmail
            else "(UID FLAGS BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID)])"
        )

        typ_f, mdata = imap.uid("fetch", f"{max_uid + 1}:*", header_spec)
        if typ_f != "OK" or not mdata:
            return 0

        parsed_entries = parse_batch_fetch_items(mdata)
        active_smart_filters = get_enabled_smart_filters(conn)
        known_labels_idle = {
            r["name"] for r in conn.execute("SELECT name FROM labels WHERE account_id = ?", (account["id"],)).fetchall()
        }
        idle_readonly = True
        new_unread_items: List[Dict[str, Any]] = []
        inserted_count = 0

        for meta_str, header_bytes in parsed_entries:
            um = re.search(r"UID\s+(\d+)", meta_str)
            if not um:
                continue
            uid = um.group(1)
            if uid in existing_uids:
                continue

            is_read = 1 if "\\Seen" in meta_str else 0
            is_starred = 1 if "\\Flagged" in meta_str else 0
            lbls = parse_x_gm_labels(meta_str) if is_gmail else []
            has_att = detect_attachments_from_bodystructure(meta_str)
            hdr = parse_headers_only(header_bytes)

            if active_smart_filters:
                lbls, idle_readonly, _ = apply_matching_smart_filters(
                    conn, imap, account, uid, "INBOX", lbls, known_labels_idle, idle_readonly,
                    active_smart_filters, hdr["subject"], hdr["sender_name"], hdr["sender_email"], "",
                )

            if hdr["sender_email"]:
                upsert_contact(conn, hdr["sender_email"], hdr["sender_name"], hdr["date_ts"])
            extract_and_store_contacts(conn, hdr["recipients"], hdr["date_ts"])
            extract_and_store_contacts(conn, hdr["cc"], hdr["date_ts"])

            cur_ins = conn.execute(
                """
                INSERT OR REPLACE INTO emails (
                    account_id, uid, folder, imap_mailbox, message_id,
                    sender_name, sender_email, recipients, cc, subject,
                    snippet, body_text, body_html, date_ts, date_display,
                    is_read, is_starred, labels_json, attachments_json, has_attachments,
                    smart_checked, body_loaded
                ) VALUES (?, ?, 'inbox', 'INBOX', ?, ?, ?, ?, ?, ?, '', '', '', ?, ?, ?, ?, ?, '[]', ?, 0, 0)
                """,
                (
                    account["id"], uid, hdr["message_id"], hdr["sender_name"], hdr["sender_email"],
                    hdr["recipients"], hdr["cc"], hdr["subject"], hdr["date_ts"], hdr["date_display"],
                    is_read, is_starred, json.dumps(lbls, ensure_ascii=False), has_att,
                ),
            )
            existing_uids.add(uid)
            inserted_count += 1
            if is_read == 0:
                if not _has_duplicate_in_other_account(conn, account["id"], hdr["message_id"], hdr["sender_email"], hdr["subject"], hdr["date_ts"]):
                    new_unread_items.append({
                        "id": cur_ins.lastrowid,
                        "uid": uid,
                        "sender_name": hdr["sender_name"],
                        "sender_email": hdr["sender_email"],
                        "subject": hdr["subject"],
                    })

        if inserted_count > 0:
            conn.execute("UPDATE accounts SET last_sync = ? WHERE id = ?", (int(time.time()), account["id"]))
            conn.commit()
            SYNC_STATUS["last_auto_sync"] = int(time.time())
            if new_unread_items:
                _notify_new_inbox_items(conn, account, new_unread_items)
            else:
                broadcast_sse_event("sync_update", {"account_id": account["id"], "synced": inserted_count})

        return inserted_count
    finally:
        conn.close()


def _imap_idle_worker(account_id: int, stop_event: threading.Event) -> None:
    """
    Ultra-low-latency RFC 2177 IMAP IDLE push watcher (matching/beating Geary):
    - TCP_KEEPALIVE + TCP_NODELAY + blocking socket readline() (wakes in <1ms, zero SSLSocket buffer miss!)
    - On `* N EXISTS`, immediately fetches ONLY new UIDs on THAT SAME already-open INBOX socket (~150-300ms)
      and fires desktop + SSE notifications before re-entering IDLE.
    """
    backoff = 2
    while not stop_event.is_set():
        conn = get_db()
        acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
        conn.close()
        if not acc:
            break

        imap = None
        try:
            imap = connect_imap(acc)
            caps = {c.upper() for c in (getattr(imap, "capabilities", ()) or ())}
            typ, _ = imap.select(quote_imap("INBOX"), readonly=True)
            if typ != "OK":
                raise RuntimeError("INBOX select failed")

            backoff = 2
            if "IDLE" not in caps:
                IDLE_CONNECTED_ACCOUNTS.discard(account_id)
                try:
                    imap.logout()
                except Exception:
                    pass
                imap = None
                while not stop_event.is_set():
                    sync_account_folders(account_id, folders=["inbox"], limit=40, notify_new=True)
                    SYNC_STATUS["last_auto_sync"] = int(time.time())
                    if stop_event.wait(10):
                        break
                continue

            IDLE_CONNECTED_ACCOUNTS.add(account_id)
            sock = imap.socket()
            try:
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            except Exception:
                pass

            while not stop_event.is_set():
                sock.settimeout(20.0)
                raw_tag = imap._new_tag()
                tag = raw_tag.decode("ascii") if isinstance(raw_tag, bytes) else str(raw_tag)
                imap.send(f"{tag} IDLE\r\n".encode("ascii"))

                cont_line = imap.readline()
                if not cont_line or not cont_line.startswith(b"+"):
                    raise RuntimeError(f"IDLE rejected: {cont_line!r}")

                idle_started = time.time()
                got_exists = False
                got_expunge = False

                while not stop_event.is_set() and (time.time() - idle_started) < 240:
                    sock.settimeout(12.0)
                    try:
                        line = imap.readline()
                    except socket.timeout:
                        continue
                    if not line:
                        raise ConnectionResetError("IMAP IDLE EOF")
                    upper = line.upper()
                    if b"EXISTS" in upper or b"RECENT" in upper:
                        got_exists = True
                        break
                    if b"EXPUNGE" in upper or b"FETCH" in upper:
                        got_expunge = True
                        break
                    if b"BYE" in upper:
                        raise ConnectionResetError("IMAP server BYE")

                sock.settimeout(20.0)
                imap.send(b"DONE\r\n")
                tag_bytes = tag.encode("ascii")
                for _ in range(40):
                    resp_line = imap.readline()
                    if not resp_line:
                        raise ConnectionResetError("EOF after DONE")
                    r_up = resp_line.upper()
                    if b"EXISTS" in r_up or b"RECENT" in r_up:
                        got_exists = True
                    if resp_line.startswith(tag_bytes):
                        break

                if stop_event.is_set():
                    break

                if got_exists:
                    delta_n = _fast_idle_inbox_delta(imap, acc)
                    if delta_n < 0:
                        sync_account_folders(account_id, folders=["inbox"], limit=40, notify_new=True)
                    elif delta_n > 0:
                        threading.Thread(
                            target=sync_account_folders,
                            args=(account_id, ["inbox"], 15, None, False),
                            daemon=True,
                        ).start()
                elif got_expunge:
                    threading.Thread(
                        target=sync_account_folders,
                        args=(account_id, ["inbox"], 40, None, False),
                        daemon=True,
                    ).start()
                else:
                    imap.noop()
        except Exception:
            IDLE_CONNECTED_ACCOUNTS.discard(account_id)
            if imap is not None:
                try:
                    imap.shutdown()
                except Exception:
                    try:
                        imap.logout()
                    except Exception:
                        pass
            if stop_event.wait(backoff):
                break
            backoff = min(20, backoff * 2)
        finally:
            IDLE_CONNECTED_ACCOUNTS.discard(account_id)
            if imap is not None:
                try:
                    imap.logout()
                except Exception:
                    pass


def start_idle_watcher(account_id: int) -> None:
    with IDLE_WATCHERS_LOCK:
        old_ev = IDLE_WATCHERS.pop(account_id, None)
        if old_ev:
            old_ev.set()
        ev = threading.Event()
        IDLE_WATCHERS[account_id] = ev
        t = threading.Thread(target=_imap_idle_worker, args=(account_id, ev), daemon=True, name=f"idle-{account_id}")
        t.start()


def stop_idle_watcher(account_id: int) -> None:
    with IDLE_WATCHERS_LOCK:
        ev = IDLE_WATCHERS.pop(account_id, None)
        if ev:
            ev.set()
    IDLE_CONNECTED_ACCOUNTS.discard(account_id)


def start_all_idle_watchers() -> None:
    conn = get_db()
    rows = conn.execute("SELECT id FROM accounts ORDER BY id ASC").fetchall()
    conn.close()
    for r in rows:
        start_idle_watcher(r["id"])


def stop_all_idle_watchers() -> None:
    with IDLE_WATCHERS_LOCK:
        for ev in IDLE_WATCHERS.values():
            ev.set()
        IDLE_WATCHERS.clear()
    IDLE_CONNECTED_ACCOUNTS.clear()


def run_background_sync_once() -> None:
    global _BG_CYCLE_COUNTER
    if SYNC_STATUS["syncing"]:
        return
    SYNC_STATUS["syncing"] = True
    SYNC_STATUS["last_error"] = ""
    try:
        conn = get_db()
        account_ids = [r["id"] for r in conn.execute("SELECT id FROM accounts ORDER BY id ASC").fetchall()]
        conn.close()
        if not account_ids:
            return

        folders_to_sync = ALL_SYSTEM_FOLDERS if (_BG_CYCLE_COUNTER % 3 == 0) else ["inbox", "sent", "drafts", "spam", "trash"]
        if _BG_CYCLE_COUNTER % 10 == 0:
            try:
                sync_all_calendar_feeds()
            except Exception:
                pass
        _BG_CYCLE_COUNTER += 1

        results = []
        for aid in account_ids:
            results.append(sync_account_folders(aid, folders=folders_to_sync, limit=40, notify_new=True))
        new_total = sum(int(r.get("synced", 0)) for r in results if r.get("ok"))
        errors = [r.get("error", "") for r in results if not r.get("ok")]
        SYNC_STATUS["last_error"] = errors[0] if errors else ""
        SYNC_STATUS["last_auto_sync"] = int(time.time())
        SYNC_STATUS["new_emails_total"] = new_total
    finally:
        SYNC_STATUS["syncing"] = False


async def auto_sync_loop() -> None:
    await asyncio.sleep(1.5)
    while True:
        try:
            conn = get_db()
            interval = int(get_setting(conn, "auto_sync_seconds", "30") or "30")
            conn.close()
        except Exception:
            interval = 30

        if interval > 0:
            await asyncio.to_thread(run_background_sync_once)
            await asyncio.sleep(max(15, interval))
        else:
            await asyncio.sleep(15)


def check_and_fire_calendar_reminders() -> None:
    """Checks local & synced calendar events and fires native desktop + SSE notifications before start time."""
    now_ts = int(time.time())
    conn = get_db()
    try:
        if get_setting(conn, "desktop_notifications", "1") != "1":
            return
        ui_lang = get_setting(conn, "ui_lang", "en") or "en"
        rows = conn.execute(
            """
            SELECT ce.*, COALESCE(cf.color, '#3b82f6') AS feed_color, COALESCE(cf.enabled, 1) AS feed_enabled
            FROM calendar_events ce
            LEFT JOIN calendar_feeds cf ON cf.id = ce.feed_id
            WHERE ce.reminded = 0
              AND ce.remind_minutes >= 0
              AND ce.start_ts >= ?
              AND ce.start_ts <= ?
            """,
            (now_ts - 300, now_ts + 7200),
        ).fetchall()

        local_enabled = get_setting(conn, "local_calendar_enabled", "1") == "1"
        local_tz = datetime.now().astimezone().tzinfo

        for r in rows:
            if r["is_local"] and not local_enabled:
                continue
            if (not r["is_local"]) and not r["feed_enabled"]:
                continue
            remind_sec = int(r["remind_minutes"] or 0) * 60
            trigger_at = int(r["start_ts"]) - remind_sec
            if now_ts < trigger_at:
                continue

            conn.execute("UPDATE calendar_events SET reminded = 1 WHERE id = ?", (r["id"],))
            conn.commit()

            s_dt = datetime.fromtimestamp(int(r["start_ts"]), tz=local_tz)
            time_str = "" if r["all_day"] else s_dt.strftime("%H:%M")
            mins_left = max(0, int((int(r["start_ts"]) - now_ts + 30) // 60))
            title_txt = (r["title"] or "Event").strip()
            loc_txt = (r["location"] or "").strip()
            accent = r["feed_color"] or "#3b82f6"

            if ui_lang == "fa":
                n_title = f"📅 یادآور قرار: {title_txt}"
                when_txt = f"ساعت {_to_fa_digits(time_str)}" if time_str else "امروز"
                left_txt = f" ({_to_fa_digits(mins_left)} دقیقه دیگر)" if mins_left > 0 else " (هم‌اکنون)"
                n_body = f"<b>{html_mod.escape(when_txt + left_txt)}</b>" + (f"\n📍 <i>{html_mod.escape(loc_txt)}</i>" if loc_txt else "")
            elif ui_lang == "ru":
                n_title = f"📅 Напоминание: {title_txt}"
                when_txt = f"в {time_str}" if time_str else "Сегодня"
                left_txt = f" (через {mins_left} мин)" if mins_left > 0 else " (сейчас)"
                n_body = f"<b>{html_mod.escape(when_txt + left_txt)}</b>" + (f"\n📍 <i>{html_mod.escape(loc_txt)}</i>" if loc_txt else "")
            elif ui_lang == "eo":
                n_title = f"📅 Memorigilo: {title_txt}"
                when_txt = f"je {time_str}" if time_str else "Hodiaŭ"
                left_txt = f" (post {mins_left} min)" if mins_left > 0 else " (nun)"
                n_body = f"<b>{html_mod.escape(when_txt + left_txt)}</b>" + (f"\n📍 <i>{html_mod.escape(loc_txt)}</i>" if loc_txt else "")
            else:
                n_title = f"📅 Reminder: {title_txt}"
                when_txt = f"at {time_str}" if time_str else "Today"
                left_txt = f" (in {mins_left} min)" if mins_left > 0 else " (starting now)"
                n_body = f"<b>{html_mod.escape(when_txt + left_txt)}</b>" + (f"\n📍 <i>{html_mod.escape(loc_txt)}</i>" if loc_txt else "")

            send_desktop_notification(
                n_title, n_body, accent_color=accent, badge_text="📅",
                email_id=None, lang=ui_lang, is_markup=True, play_chime=True,
            )
            broadcast_sse_event("calendar_reminder", {
                "event_id": r["id"], "title": title_txt, "time_str": time_str,
                "location": loc_txt, "mins_left": mins_left, "color": accent,
            })
    except Exception:
        pass
    finally:
        conn.close()


def check_and_wake_snoozed_emails() -> None:
    """Checks expired snoozed emails, wakes them back to the top of Inbox as unread, and fires notifications."""
    now_ts = int(time.time())
    conn = get_db()
    woke_list: List[Dict[str, Any]] = []
    try:
        due_rows = conn.execute(
            """
            SELECT s.*, a.name AS account_name, a.color AS account_color
            FROM email_snoozes s
            LEFT JOIN accounts a ON a.id = s.account_id
            WHERE s.snooze_until <= ?
            ORDER BY s.snooze_until ASC
            """,
            (now_ts,),
        ).fetchall()
        if not due_rows:
            return
        ui_lang = get_setting(conn, "ui_lang", "en") or "en"
        notify_on = get_setting(conn, "desktop_notifications", "1") == "1"

        for r in due_rows:
            dkey = r["dedup_key"]
            conn.execute("DELETE FROM email_snoozes WHERE dedup_key = ?", (dkey,))
            conn.execute(
                f"UPDATE emails SET is_read = 0, wakeup_ts = ? WHERE {DEDUP_KEY_SQL} = ?",
                (now_ts, dkey),
            )
            woke_list.append(dict(r))
        conn.commit()

        for w in woke_list:
            sender = (w.get("sender_name") or "").strip() or "Email"
            subj = (w.get("subject") or "").strip() or "(No Subject)"
            acc_name = (w.get("account_name") or "Peyk").strip()
            accent = w.get("account_color") or "#d97706"

            if notify_on:
                if ui_lang == "fa":
                    n_title = f"⏰ یادآوری ایمیل از {sender}"
                    n_body = f"<b>{html_mod.escape(subj)}</b>\n✦ <i>{html_mod.escape(acc_name)}</i>"
                elif ui_lang == "ar":
                    n_title = f"⏰ تذكير برسالة من {sender}"
                    n_body = f"<b>{html_mod.escape(subj)}</b>\n✦ <i>{html_mod.escape(acc_name)}</i>"
                elif ui_lang == "ru":
                    n_title = f"⏰ Напоминание о письме от {sender}"
                    n_body = f"<b>{html_mod.escape(subj)}</b>\n✦ <i>{html_mod.escape(acc_name)}</i>"
                else:
                    n_title = f"⏰ Snoozed Email from {sender}"
                    n_body = f"<b>{html_mod.escape(subj)}</b>\n✦ <i>{html_mod.escape(acc_name)}</i>"
                send_desktop_notification(
                    n_title, n_body, accent_color=accent, badge_text="⏰",
                    email_id=w.get("email_id"), lang=ui_lang, is_markup=True, play_chime=True,
                )

            broadcast_sse_event("snooze_wakeup", {
                "email_id": w.get("email_id"),
                "sender_name": sender,
                "subject": subj,
                "account_name": acc_name,
                "color": accent,
            })
    except Exception:
        pass
    finally:
        conn.close()


async def calendar_reminder_loop() -> None:
    await asyncio.sleep(4.0)
    while True:
        await asyncio.to_thread(check_and_fire_calendar_reminders)
        await asyncio.to_thread(check_and_wake_snoozed_emails)
        await asyncio.sleep(20)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    start_all_idle_watchers()
    task = asyncio.create_task(auto_sync_loop())
    rem_task = asyncio.create_task(calendar_reminder_loop())
    try:
        yield
    finally:
        stop_all_idle_watchers()
        task.cancel()
        rem_task.cancel()
        for tsk in (task, rem_task):
            try:
                await tsk
            except asyncio.CancelledError:
                pass


app = FastAPI(title="Peyk Local Server", version="1.0.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def _global_exception_handler(request: Request, exc: Exception):
    traceback.print_exc()
    return JSONResponse(
        status_code=500,
        content={"detail": f"خطای داخلی سرور در {request.url.path}: {type(exc).__name__}: {exc}"},
    )


# ---------------------------------------------------------------------------
# Request Schemas
# ---------------------------------------------------------------------------

class AccountCreate(BaseModel):
    name: str
    email: str
    password: str
    imap_host: str = "imap.gmail.com"
    imap_port: int = 993
    smtp_host: str = "smtp.gmail.com"
    smtp_port: int = 465
    color: str = "#2f6fed"
    ignore_ssl: bool = False


class AccountUpdate(BaseModel):
    name: Optional[str] = None
    color: Optional[str] = None
    password: Optional[str] = None
    imap_host: Optional[str] = None
    imap_port: Optional[int] = None
    smtp_host: Optional[str] = None
    smtp_port: Optional[int] = None
    ignore_ssl: Optional[bool] = None


class SmartFilterCreate(BaseModel):
    name: str
    label_name: str
    color: str = "#6d28d9"
    match_sender: str = ""
    match_subject: str = ""
    match_body: str = ""
    enabled: bool = True


class SmartFilterUpdate(BaseModel):
    name: Optional[str] = None
    label_name: Optional[str] = None
    color: Optional[str] = None
    match_sender: Optional[str] = None
    match_subject: Optional[str] = None
    match_body: Optional[str] = None
    enabled: Optional[bool] = None


class SnoozeEmailRequest(BaseModel):
    until_ts: int


class EmailActionRequest(BaseModel):
    action: str  # read, unread, star, unstar, archive, trash, spam, not_spam


class LabelCreateRequest(BaseModel):
    account_id: int
    name: str
    parent: Optional[str] = None
    color: str = "#2f6fed"


class EmailLabelToggleRequest(BaseModel):
    label_name: str
    apply: bool


class SettingsUpdate(BaseModel):
    auto_sync_seconds: Optional[int] = None
    auto_label_referee: Optional[bool] = None
    desktop_notifications: Optional[bool] = None
    gapgpt_api_key: Optional[str] = None
    gapgpt_base_url: Optional[str] = None
    gapgpt_model: Optional[str] = None
    auto_translate_fa: Optional[bool] = None
    ui_lang: Optional[str] = None
    owner_name: Optional[str] = None
    owner_name_fa: Optional[str] = None
    owner_name_en: Optional[str] = None
    notification_sound: Optional[str] = None
    local_calendar_enabled: Optional[bool] = None
    holiday_country: Optional[str] = None


class TranslateRequest(BaseModel):
    force: bool = False
    provider: Optional[str] = None
    model: Optional[str] = None
    target_lang: Optional[str] = None


class GapGPTTestRequest(BaseModel):
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None


class GapGPTComposeRequest(BaseModel):
    instruction: str = ""
    mode: str = "draft"  # draft, polish, translate_en, translate_fa
    language: str = "auto"  # auto, fa, en
    tone: str = "professional"  # professional, academic, friendly, concise
    current_subject: str = ""
    current_body: str = ""
    recipient: str = ""
    reply_context: str = ""


class CalendarFeedCreate(BaseModel):
    name: str
    url: str
    color: str = "#2563eb"


class CalendarEventCreate(BaseModel):
    title: str
    date_str: str  # YYYY-MM-DD
    start_time: str = ""  # HH:MM (empty -> all day)
    end_time: str = ""  # HH:MM
    location: str = ""
    description: str = ""
    target_account_id: Optional[int] = None
    remind_minutes: int = 15
    send_google_invite: bool = False


class CalendarFeedToggleRequest(BaseModel):
    enabled: bool


# ---------------------------------------------------------------------------
# API Endpoints
# ---------------------------------------------------------------------------

class OpenUrlRequest(BaseModel):
    url: str


class ClipboardCopyRequest(BaseModel):
    text: str


@app.post("/api/clipboard")
def copy_to_system_clipboard(req: ClipboardCopyRequest):
    """Copies text directly to the real OS clipboard (Wayland/X11/macOS/Windows) so it persists after Firefox takes focus."""
    txt = req.text or ""
    if not txt:
        return {"ok": False}
    raw_b = txt.encode("utf-8")
    cmds: List[List[str]] = []
    if sys.platform == "win32":
        cmds = [["clip"]]
    elif sys.platform == "darwin":
        cmds = [["pbcopy"]]
    else:
        if os.environ.get("WAYLAND_DISPLAY") and shutil.which("wl-copy"):
            cmds.append(["wl-copy"])
        if shutil.which("xclip"):
            cmds.append(["xclip", "-selection", "clipboard"])
        if shutil.which("xsel"):
            cmds.append(["xsel", "--clipboard", "--input"])
        if shutil.which("wl-copy") and ["wl-copy"] not in cmds:
            cmds.append(["wl-copy"])
    for cmd in cmds:
        try:
            proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            proc.stdin.write(raw_b)
            proc.stdin.close()
            try:
                proc.wait(timeout=0.35)
            except subprocess.TimeoutExpired:
                pass
            return {"ok": True, "tool": cmd[0]}
        except Exception:
            continue
    return {"ok": False}


@app.post("/api/open-url")
def open_url_in_default_browser(req: OpenUrlRequest):
    """
    Opens an external http(s) URL in the user's REAL default desktop browser
    (their regular Chrome profile where they are already signed in),
    NOT inside Peyk's isolated --user-data-dir Chrome window.
    """
    url = (req.url or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="آدرس لینک معتبر نیست.")

    # Clean environment so xdg-open / Chrome launches the user's normal default profile
    env = os.environ.copy()
    env.pop("CHROME_USER_DATA_DIR", None)

    opened = False
    try:
        if sys.platform == "win32":
            os.startfile(url)
            opened = True
        elif sys.platform == "darwin" and shutil.which("open"):
            subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            opened = True
        elif shutil.which("xdg-open"):
            subprocess.Popen(
                ["xdg-open", url],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            opened = True
        elif shutil.which("gio"):
            subprocess.Popen(
                ["gio", "open", url],
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            opened = True
        else:
            for chrome_bin in ("google-chrome", "google-chrome-stable", "chromium"):
                if shutil.which(chrome_bin):
                    subprocess.Popen(
                        [chrome_bin, url],
                        env=env,
                        stdout=subprocess.DEVNULL,
                        stderr=subprocess.DEVNULL,
                        start_new_session=True,
                    )
                    opened = True
                    break
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"خطا در باز کردن مرورگر: {exc}")

    if not opened:
        raise HTTPException(status_code=500, detail="مرورگر پیش‌فرض سیستم یافت نشد.")
    return {"ok": True}


@app.get("/api/health")
def health():
    return {
        "ok": True,
        "status": "ok",
        "app": "Peyk",
        "version": "1.0.0",
        "build": APP_BUILD,
        "idle_active": len(IDLE_CONNECTED_ACCOUNTS),
    }


@app.get("/api/events")
async def sse_events():
    """Real-time Server-Sent Events stream for instant UI updates when IMAP IDLE detects new mail."""
    loop = asyncio.get_running_loop()
    queue: asyncio.Queue = asyncio.Queue(maxsize=64)
    entry = (loop, queue)
    with SSE_LOCK:
        SSE_SUBSCRIBERS.append(entry)

    async def event_generator():
        try:
            yield f"data: {json.dumps({'type': 'connected', 'idle_active': len(IDLE_CONNECTED_ACCOUNTS)})}\n\n"
            while True:
                try:
                    msg = await asyncio.wait_for(queue.get(), timeout=25.0)
                    yield f"data: {msg}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            with SSE_LOCK:
                if entry in SSE_SUBSCRIBERS:
                    SSE_SUBSCRIBERS.remove(entry)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@app.get("/api/status")
def get_status():
    conn = get_db()
    try:
        auto_sync_seconds = int(get_setting(conn, "auto_sync_seconds", "30") or "30")
        auto_label_referee = get_setting(conn, "auto_label_referee", "1") == "1"
        desktop_notifications = get_setting(conn, "desktop_notifications", "1") == "1"
        ui_lang = get_setting(conn, "ui_lang", "en") or "en"
        owner_name_fa = get_setting(conn, "owner_name_fa", "")
        owner_name_en = get_setting(conn, "owner_name_en", "")
        owner_name = (get_setting(conn, "owner_name", "") or (owner_name_fa if ui_lang == "fa" else owner_name_en) or owner_name_en or owner_name_fa).strip()
        notification_sound = get_setting(conn, "notification_sound", "crystal") or "crystal"
        holiday_country = get_setting(conn, "holiday_country", "AUTO") or "AUTO"
        ai_cfg = _get_ai_providers_config(conn)
        g_cid, _g_csec = get_google_oauth_client(conn)
    finally:
        conn.close()

    safe_providers = {
        pid: {k: v for k, v in pinfo.items() if k != "api_key"}
        for pid, pinfo in ai_cfg["providers"].items()
    }
    return {
        **SYNC_STATUS,
        "idle_active": len(IDLE_CONNECTED_ACCOUNTS),
        "auto_sync_seconds": auto_sync_seconds,
        "auto_label_referee": auto_label_referee,
        "desktop_notifications": desktop_notifications,
        "gapgpt_configured": safe_providers["gapgpt"]["configured"],
        "gapgpt_base_url": safe_providers["gapgpt"]["base_url"],
        "gapgpt_model": safe_providers["gapgpt"]["model"],
        "auto_translate_fa": ai_cfg["auto_translate"],
        "ai_active_provider": ai_cfg["active_provider"],
        "ai_active_model": ai_cfg["active_model"],
        "ai_translate_target": ai_cfg["translate_target"],
        "ai_translate_provider": ai_cfg["translate_provider"],
        "ai_proxy_url": ai_cfg["ai_proxy_url"],
        "ai_providers": safe_providers,
        "google_oauth_configured": bool(g_cid),
        "google_oauth_client_id_hint": (g_cid[:22] + "...") if len(g_cid) > 24 else g_cid,
        "ui_lang": ui_lang,
        "owner_name": owner_name,
        "owner_name_fa": owner_name,
        "owner_name_en": owner_name,
        "notification_sound": notification_sound,
        "holiday_country": holiday_country,
    }


@app.post("/api/settings")
def update_settings(req: SettingsUpdate):
    conn = get_db()
    if req.auto_sync_seconds is not None:
        set_setting(conn, "auto_sync_seconds", str(max(0, req.auto_sync_seconds)))
    if req.auto_label_referee is not None:
        set_setting(conn, "auto_label_referee", "1" if req.auto_label_referee else "0")
    if req.desktop_notifications is not None:
        set_setting(conn, "desktop_notifications", "1" if req.desktop_notifications else "0")
    if req.gapgpt_api_key is not None:
        set_setting(conn, "gapgpt_api_key", req.gapgpt_api_key.strip())
    if req.gapgpt_base_url is not None and req.gapgpt_base_url.strip():
        set_setting(conn, "gapgpt_base_url", req.gapgpt_base_url.strip())
    if req.gapgpt_model is not None and req.gapgpt_model.strip():
        set_setting(conn, "gapgpt_model", req.gapgpt_model.strip())
    if req.auto_translate_fa is not None:
        set_setting(conn, "auto_translate_fa", "1" if req.auto_translate_fa else "0")
    brand_changed = False
    if req.ui_lang in LANG_ENGLISH_NAMES:
        set_setting(conn, "ui_lang", req.ui_lang)
        brand_changed = True
    if req.owner_name is not None:
        clean_own = req.owner_name.strip()[:40]
        set_setting(conn, "owner_name", clean_own)
        set_setting(conn, "owner_name_fa", clean_own)
        set_setting(conn, "owner_name_en", clean_own)
        brand_changed = True
    else:
        if req.owner_name_fa is not None:
            set_setting(conn, "owner_name_fa", req.owner_name_fa.strip()[:40])
            set_setting(conn, "owner_name", req.owner_name_fa.strip()[:40])
            brand_changed = True
        if req.owner_name_en is not None:
            set_setting(conn, "owner_name_en", req.owner_name_en.strip()[:40])
            if not get_setting(conn, "owner_name", ""):
                set_setting(conn, "owner_name", req.owner_name_en.strip()[:40])
            brand_changed = True
    if req.notification_sound in ("crystal", "piano", "droplet", "none"):
        set_setting(conn, "notification_sound", req.notification_sound)
    if req.local_calendar_enabled is not None:
        set_setting(conn, "local_calendar_enabled", "1" if req.local_calendar_enabled else "0")
    if req.holiday_country is not None:
        hc = req.holiday_country.strip().upper()[:10]
        if hc in COUNTRY_HOLIDAY_CATALOG or hc in ("AUTO", "OFF"):
            set_setting(conn, "holiday_country", hc)
            cur_u = get_setting(conn, "ui_lang", "en") or "en"
            if hc == "OFF":
                set_setting(conn, "holiday_calendars_json", "[]")
            elif hc == "AUTO":
                eff_c = LANG_DEFAULT_COUNTRY.get(cur_u, "US")
                set_setting(conn, "holiday_calendars_json", json.dumps([eff_c if eff_c in COUNTRY_HOLIDAY_CATALOG else "IR"]))
            else:
                cur_list = _get_enabled_builtin_holiday_codes(conn, cur_u)
                if hc not in cur_list:
                    cur_list.insert(0, hc)
                set_setting(conn, "holiday_calendars_json", json.dumps(cur_list))
    conn.commit()
    if brand_changed:
        cur_lang = get_setting(conn, "ui_lang", "en") or "en"
        cur_own = (get_setting(conn, "owner_name", "") or get_setting(conn, "owner_name_en", "") or get_setting(conn, "owner_name_fa", "")).strip()
        sync_desktop_launcher_brand(cur_lang, cur_own)
    conn.close()
    return get_status()


@app.post("/api/notify/test")
def test_desktop_notification():
    conn = get_db()
    brand_name, ui_lang, _ofa, _oen = get_brand_from_db(conn)
    acc = conn.execute("SELECT name, color FROM accounts ORDER BY id ASC LIMIT 1").fetchone()
    latest = conn.execute("SELECT id, sender_name, subject FROM emails WHERE folder = 'inbox' ORDER BY date_ts DESC LIMIT 1").fetchone()
    conn.close()

    accent = acc["color"] if acc else "#2563eb"
    latest_id = latest["id"] if latest else None
    brand_esc = html_mod.escape(brand_name)

    if ui_lang == "en":
        title = f"✨  {brand_name} · Instant Push Ready"
        body = f"<b>Click here or press Open Email to jump straight into {brand_esc}</b>\n✦ <i>Live IMAP IDLE + studio chime enabled</i>"
        badge = "1"
    else:
        title = f"✨  {brand_name} آماده دریافت آنی است"
        body = f"<b>روی همین اعلان کلیک کن تا {brand_esc} فوری باز شود</b>\n✦ <i>دریافت لحظه‌ای ایمیل همراه با زنگ اختصاصی فعال است</i>"
        badge = "۱"

    ok = send_desktop_notification(
        title,
        body,
        accent_color=accent,
        badge_text=badge,
        email_id=latest_id,
        lang=ui_lang,
        is_markup=True,
    )
    if not ok:
        raise HTTPException(
            status_code=500,
            detail="ابزار notify-send روی سیستم یافت نشد. دستور sudo dnf install libnotify را اجرا کنید.",
        )
    return {"ok": True, "lang": ui_lang}


class AIConfigUpdate(BaseModel):
    active_provider: Optional[str] = None
    active_model: Optional[str] = None
    auto_translate: Optional[bool] = None
    translate_target: Optional[str] = None
    translate_provider: Optional[str] = None
    ai_proxy_url: Optional[str] = None
    provider: Optional[str] = None
    api_key: Optional[str] = None
    clear_key: Optional[bool] = None
    base_url: Optional[str] = None
    model: Optional[str] = None


class AITestRequest(BaseModel):
    provider: Optional[str] = None
    api_key: Optional[str] = None
    base_url: Optional[str] = None
    model: Optional[str] = None


class AIComposeRequest(BaseModel):
    provider: Optional[str] = None
    model: Optional[str] = None
    instruction: str = ""
    mode: str = "draft"
    language: str = "auto"
    tone: str = "professional"
    current_subject: str = ""
    current_body: str = ""
    recipient: str = ""
    reply_context: str = ""


class EmailAIChatMessage(BaseModel):
    role: str = "user"
    content: str


class SuggestReplyRequest(BaseModel):
    force: bool = False
    provider: Optional[str] = None
    model: Optional[str] = None


class EmailAIChatRequest(BaseModel):
    messages: List[EmailAIChatMessage]
    provider: Optional[str] = None
    model: Optional[str] = None


class AISearchRequest(BaseModel):
    query: str
    account_id: Optional[int] = None
    provider: Optional[str] = None
    model: Optional[str] = None
    limit: int = 25


class GoogleOAuthConfigRequest(BaseModel):
    client_id: Optional[str] = None
    client_secret: Optional[str] = None
    credentials_json: Optional[str] = None


@app.post("/api/ai/config")
def update_ai_config(req: AIConfigUpdate):
    conn = get_db()
    try:
        cfg = _get_ai_providers_config(conn)
        raw_store: Dict[str, Dict[str, str]] = {}
        prev_stored_raw = _load_json_setting("ai_providers_json")
        for pid, pinfo in cfg["providers"].items():
            prev_p = prev_stored_raw.get(pid) if isinstance(prev_stored_raw.get(pid), dict) else {}
            entry_s: Dict[str, Any] = {
                "api_key": pinfo["api_key"],
                "base_url": pinfo["base_url"],
                "model": pinfo["model"],
            }
            if isinstance(prev_p.get("live_models"), list) and prev_p.get("live_models"):
                entry_s["live_models"] = prev_p["live_models"]
            raw_store[pid] = entry_s

        target_pid = (req.provider or req.active_provider or cfg["active_provider"]).strip().lower()
        if target_pid in raw_store:
            if req.clear_key:
                raw_store[target_pid]["api_key"] = ""
                if target_pid == "gapgpt":
                    set_setting(conn, "gapgpt_api_key", "")
            elif req.api_key is not None and req.api_key.strip():
                raw_store[target_pid]["api_key"] = req.api_key.strip()
                if target_pid == "gapgpt":
                    set_setting(conn, "gapgpt_api_key", req.api_key.strip())
            if req.base_url is not None and req.base_url.strip():
                raw_store[target_pid]["base_url"] = req.base_url.strip()
                if target_pid == "gapgpt":
                    set_setting(conn, "gapgpt_base_url", req.base_url.strip())
            if req.model is not None and req.model.strip():
                raw_store[target_pid]["model"] = req.model.strip()
                if target_pid == "gapgpt":
                    set_setting(conn, "gapgpt_model", req.model.strip())

        if req.active_provider and req.active_provider.strip().lower() in raw_store:
            ap = req.active_provider.strip().lower()
            set_setting(conn, "ai_active_provider", ap)
            chosen_m = (req.active_model or req.model or raw_store[ap]["model"]).strip()
            if chosen_m:
                raw_store[ap]["model"] = chosen_m
                set_setting(conn, "ai_active_model", chosen_m)
        elif req.active_model and req.active_model.strip():
            ap = cfg["active_provider"]
            raw_store[ap]["model"] = req.active_model.strip()
            set_setting(conn, "ai_active_model", req.active_model.strip())

        if req.auto_translate is not None:
            set_setting(conn, "auto_translate_fa", "1" if req.auto_translate else "0")
        if req.translate_target is not None:
            set_setting(conn, "ai_translate_target", req.translate_target.strip() or "auto")
        if req.translate_provider is not None:
            tp = req.translate_provider.strip().lower() or "google_free"
            if tp in ("google_free", "same_as_assistant") or tp in AI_PROVIDERS_CATALOG:
                set_setting(conn, "ai_translate_provider", tp)
        if req.ai_proxy_url is not None:
            set_setting(conn, "ai_proxy_url", req.ai_proxy_url.strip()[:300])

        set_setting(conn, "ai_providers_json", json.dumps(raw_store, ensure_ascii=False))
        conn.commit()
    finally:
        conn.close()
    return get_status()


@app.post("/api/ai/models")
@app.post("/api/gapgpt/models")
def api_list_ai_models(req: AITestRequest):
    conn = get_db()
    cfg = _get_ai_providers_config(conn)
    conn.close()
    pid = (req.provider or cfg["active_provider"]).strip().lower()
    if pid not in cfg["providers"]:
        pid = "gapgpt"
    pinfo = cfg["providers"][pid]
    api_key = (req.api_key if (req.api_key and req.api_key.strip()) else pinfo["api_key"]).strip()
    base_url = (req.base_url if (req.base_url and req.base_url.strip()) else pinfo["base_url"]).strip()
    if _provider_needs_key(pid) and not api_key:
        return {"ok": True, "provider": pid, "models": pinfo["models"], "from_preset": True}
    try:
        live = fetch_provider_models(pid, api_key, base_url)
        if pid == "ollama" and not live:
            raise RuntimeError("سرویس Ollama روشن است اما هنوز هیچ مدلی نصب نشده است. در ترمینال مثلاً «ollama pull gemma3:4b» را اجرا کنید.")
        merged = live if live else pinfo["models"]
        if live:
            stored_all = _load_json_setting("ai_providers_json")
            p_ent = dict(stored_all.get(pid) or {})
            p_ent["live_models"] = merged[:80]
            if p_ent.get("model") and p_ent["model"] not in merged:
                p_ent["model"] = merged[0]
            stored_all[pid] = p_ent
            _save_json_setting("ai_providers_json", stored_all)
        return {"ok": True, "provider": pid, "models": merged, "from_preset": False}
    except Exception as exc:
        if pid == "ollama":
            raise HTTPException(status_code=400, detail=_format_ollama_error(base_url, "", exc))
        raise HTTPException(status_code=400, detail=f"خطا در دریافت لیست مدل‌ها: {exc}")


@app.post("/api/ai/quota")
def api_get_ai_quota(req: AITestRequest):
    conn = get_db()
    cfg = _get_ai_providers_config(conn)
    conn.close()
    pid = (req.provider or cfg["active_provider"]).strip().lower()
    if pid not in cfg["providers"]:
        pid = cfg["active_provider"]
    pinfo = cfg["providers"][pid]
    api_key = (req.api_key if (req.api_key and req.api_key.strip()) else pinfo["api_key"]).strip()
    base_url = (req.base_url if (req.base_url and req.base_url.strip()) else pinfo["base_url"]).strip()
    return fetch_provider_quota(pid, api_key, base_url)


@app.post("/api/ai/test")
@app.post("/api/gapgpt/test")
def api_test_ai_connection(req: AITestRequest):
    conn = get_db()
    cfg = _get_ai_providers_config(conn)
    conn.close()
    pid = (req.provider or cfg["active_provider"]).strip().lower()
    if pid not in cfg["providers"]:
        pid = "gapgpt"
    pinfo = cfg["providers"][pid]
    api_key = (req.api_key if (req.api_key and req.api_key.strip()) else pinfo["api_key"]).strip()
    base_url = (req.base_url if (req.base_url and req.base_url.strip()) else pinfo["base_url"]).strip()
    model = (req.model if (req.model and req.model.strip()) else pinfo["model"]).strip()

    if _provider_needs_key(pid) and not api_key:
        raise HTTPException(status_code=400, detail=f"لطفاً کلید API برای {pinfo['name']} را وارد کنید.")
    try:
        t_subj, t_body = call_ai_translate(pid, api_key, base_url, model, "Hello", "Connection test successful.", "fa")
        return {"ok": True, "provider": pid, "provider_name": pinfo["name"], "base_url": base_url, "model": model, "sample": f"{t_subj} — {t_body}"}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc))


@app.post("/api/ai/compose")
@app.post("/api/gapgpt/compose")
def api_compose_with_ai(req: AIComposeRequest):
    conn = get_db()
    cfg = _get_ai_providers_config(conn)
    conn.close()
    pid = (req.provider or cfg["active_provider"]).strip().lower()
    if pid not in cfg["providers"]:
        pid = cfg["active_provider"]
    pinfo = cfg["providers"][pid]
    api_key = pinfo["api_key"].strip()
    base_url = pinfo["base_url"].strip()
    model = (req.model or (cfg["active_model"] if pid == cfg["active_provider"] else pinfo["model"])).strip()

    if _provider_needs_key(pid) and not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"کلید API برای {pinfo['name']} وارد نشده است. از تنظیمات (⚙️ ← هوش مصنوعی) کلید را ذخیره کنید.",
        )
    if not req.instruction.strip() and not req.current_body.strip():
        raise HTTPException(status_code=400, detail="لطفاً توضیح دهید چه ایمیلی می‌خواهید بنویسید.")

    try:
        subj, body_text = call_ai_compose(
            provider=pid,
            api_key=api_key,
            base_url=base_url,
            model=model,
            instruction=req.instruction,
            mode=req.mode,
            language=req.language,
            tone=req.tone,
            current_subject=req.current_subject,
            current_body=req.current_body,
            recipient=req.recipient,
            reply_context=req.reply_context,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    is_rtl = (req.language in ("fa", "ar")) or (req.mode == "translate_fa") or (req.language not in LANG_ENGLISH_NAMES and is_persian_email(subj, body_text))
    body_html = "<br>".join(html_mod.escape(line) for line in body_text.splitlines())
    return {
        "ok": True,
        "provider": pid,
        "model": model,
        "subject": subj,
        "body_text": body_text,
        "body_html": body_html,
        "dir": "rtl" if is_rtl else "ltr",
    }


@app.post("/api/oauth/google/config")
def save_google_oauth_config(req: GoogleOAuthConfigRequest):
    cid = (req.client_id or "").strip()
    csec = (req.client_secret or "").strip()
    if req.credentials_json and req.credentials_json.strip():
        try:
            obj = json.loads(req.credentials_json)
            inner = obj.get("installed") or obj.get("web") or obj
            cid = (inner.get("client_id") or cid).strip()
            csec = (inner.get("client_secret") or csec).strip()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"فایل JSON معتبر نیست: {exc}")
    if not cid:
        raise HTTPException(status_code=400, detail="مقدار Client ID گوگل را وارد کنید.")
    conn = get_db()
    set_setting(conn, "google_oauth_client_id", cid)
    set_setting(conn, "google_oauth_client_secret", csec)
    conn.commit()
    conn.close()
    return get_status()


@app.delete("/api/oauth/google/config")
def clear_google_oauth_config():
    conn = get_db()
    try:
        set_setting(conn, "google_oauth_client_id", "")
        set_setting(conn, "google_oauth_client_secret", "")
        conn.commit()
    finally:
        conn.close()
    return get_status()


@app.get("/api/oauth/google/start")
def start_google_oauth(color: str = "#2563eb", port: int = 8765):
    cid, _csec = get_google_oauth_client()
    if not cid:
        raise HTTPException(
            status_code=400,
            detail="ابتدا Client ID گوگل را وارد یا فایل JSON گوگل را بارگذاری کنید.",
        )
    state_token = secrets.token_urlsafe(24)
    code_verifier = secrets.token_urlsafe(48)
    code_challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode("ascii")).digest()).rstrip(b"=").decode("ascii")
    redirect_uri = f"http://127.0.0.1:{port}/api/oauth/google/callback"
    with OAUTH_STATES_LOCK:
        OAUTH_STATES[state_token] = {
            "color": color,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
            "ts": time.time(),
        }
    qs = urllib.parse.urlencode({
        "client_id": cid,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": GOOGLE_OAUTH_SCOPES,
        "access_type": "offline",
        "prompt": "consent",
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "state": state_token,
    })
    return {"ok": True, "auth_url": f"https://accounts.google.com/o/oauth2/v2/auth?{qs}"}


@app.get("/api/oauth/google/callback", response_class=HTMLResponse)
def google_oauth_callback(code: str = "", state: str = "", error: str = ""):
    if error:
        return HTMLResponse(f"<html dir='rtl'><body style='font-family:sans-serif;padding:32px;'><h3>ورود با گوگل لغو شد: {html_mod.escape(error)}</h3></body></html>", status_code=400)
    with OAUTH_STATES_LOCK:
        st_info = OAUTH_STATES.pop(state, None)
    if not st_info or not code:
        return HTMLResponse("<html dir='rtl'><body style='font-family:sans-serif;padding:32px;'><h3>درخواست نامعتبر یا منقضی شده است. دوباره تلاش کنید.</h3></body></html>", status_code=400)

    cid, csec = get_google_oauth_client()
    form_data: Dict[str, str] = {
        "code": code,
        "client_id": cid,
        "redirect_uri": st_info["redirect_uri"],
        "grant_type": "authorization_code",
    }
    if st_info.get("code_verifier"):
        form_data["code_verifier"] = st_info["code_verifier"]
    if csec:
        form_data["client_secret"] = csec

    try:
        req = urllib.request.Request(
            "https://oauth2.googleapis.com/token",
            data=urllib.parse.urlencode(form_data).encode("utf-8"),
            headers={"Content-Type": "application/x-www-form-urlencoded", "User-Agent": "Peyk/1.0"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=25) as resp:
            tok = json.loads(resp.read().decode("utf-8", errors="replace"))
        access_token = (tok.get("access_token") or "").strip()
        refresh_token = (tok.get("refresh_token") or "").strip()
        expires_in = int(tok.get("expires_in") or 3500)
        if not access_token:
            raise RuntimeError("توکن دسترسی از گوگل دریافت نشد.")

        ureq = urllib.request.Request(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {access_token}", "User-Agent": "Peyk/1.0"},
        )
        with urllib.request.urlopen(ureq, timeout=15) as uresp:
            uinfo = json.loads(uresp.read().decode("utf-8", errors="replace"))
        email_addr = (uinfo.get("email") or "").strip()
        display_name = (uinfo.get("name") or email_addr.split("@")[0]).strip()
        if not email_addr:
            raise RuntimeError("آدرس ایمیل از حساب گوگل خوانده نشد.")
    except Exception as exc:
        return HTMLResponse(f"<html dir='rtl'><body style='font-family:sans-serif;padding:32px;'><h3>خطا در اتصال به گوگل</h3><p>{html_mod.escape(str(exc))}</p></body></html>", status_code=400)

    now = int(time.time())
    conn = get_db()
    try:
        existing = conn.execute("SELECT id, oauth_refresh_token FROM accounts WHERE email = ?", (email_addr,)).fetchone()
        if existing:
            account_id = existing["id"]
            final_refresh = refresh_token or existing["oauth_refresh_token"] or ""
            conn.execute(
                """
                UPDATE accounts
                SET auth_type = 'google_oauth', oauth_access_token = ?, oauth_refresh_token = ?, oauth_token_expiry = ?,
                    imap_host = 'imap.gmail.com', imap_port = 993, smtp_host = 'smtp.gmail.com', smtp_port = 465, is_gmail = 1
                WHERE id = ?
                """,
                (access_token, final_refresh, now + expires_in, account_id),
            )
        else:
            cur = conn.execute(
                """
                INSERT INTO accounts (name, email, password, imap_host, imap_port, smtp_host, smtp_port, color, is_gmail, created_at,
                                      auth_type, oauth_access_token, oauth_refresh_token, oauth_token_expiry)
                VALUES (?, ?, '', 'imap.gmail.com', 993, 'smtp.gmail.com', 465, ?, 1, ?, 'google_oauth', ?, ?, ?)
                """,
                (display_name, email_addr, st_info.get("color") or "#2563eb", now, access_token, refresh_token, now + expires_in),
            )
            account_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()

    def _post_oauth_sync(aid: int) -> None:
        sync_account_folders(aid, folders=["inbox"], limit=40)
        sync_google_calendar_for_account(aid)
        start_idle_watcher(aid)
        sync_account_folders(aid, folders=["sent", "drafts", "starred", "spam", "trash"], limit=50)
        trigger_full_archive_backfill([aid])

    threading.Thread(target=_post_oauth_sync, args=(account_id,), daemon=True).start()
    broadcast_sse_event("sync_update", {"account_id": account_id, "oauth": True})

    return HTMLResponse(
        """<!DOCTYPE html><html dir="rtl"><head><meta charset="utf-8"><title>Peyk</title></head>
        <body style="font-family:Vazirmatn,sans-serif;display:grid;place-items:center;height:100vh;background:#eef1f5;color:#18202c;">
          <div style="background:#fff;padding:28px 36px;border-radius:20px;box-shadow:0 14px 30px rgba(15,23,42,0.12);text-align:center;">
            <div style="font-size:38px;margin-bottom:8px;">✅</div>
            <h2 style="margin:0 0 8px;">حساب گوگل (ایمیل + تقویم) متصل شد!</h2>
            <p style="color:#4b5565;margin:0 0 16px;">می‌توانید این پنجره را ببندید و به Peyk برگردید.</p>
          </div>
          <script>setTimeout(() => { try { window.close(); } catch {} }, 1600);</script>
        </body></html>"""
    )


# ---------------------------------------------------------------------------
# Official Country Holidays & Daily Observances Engine (Separate from Personal Calendar)
# ---------------------------------------------------------------------------

COUNTRY_HOLIDAY_CATALOG: Dict[str, Dict[str, str]] = {
    "ASTRO": {"flag": "🌌", "name_en": "Astronomical Calendar", "name_native": "تقویم نجومی", "google_ics": ""},
    "IR": {"flag": "🇮🇷", "name_en": "Iran", "name_native": "ایران", "google_ics": "fa.ir"},
    "US": {"flag": "🇺🇸", "name_en": "United States", "name_native": "United States", "google_ics": "en.usa"},
    "GB": {"flag": "🇬🇧", "name_en": "United Kingdom", "name_native": "United Kingdom", "google_ics": "en.uk"},
    "NL": {"flag": "🇳🇱", "name_en": "Netherlands", "name_native": "Nederland", "google_ics": "nl.dutch"},
    "DE": {"flag": "🇩🇪", "name_en": "Germany", "name_native": "Deutschland", "google_ics": "de.german"},
    "FR": {"flag": "🇫🇷", "name_en": "France", "name_native": "France", "google_ics": "fr.french"},
    "CA": {"flag": "🇨🇦", "name_en": "Canada", "name_native": "Canada", "google_ics": "en.canadian"},
    "AU": {"flag": "🇦🇺", "name_en": "Australia", "name_native": "Australia", "google_ics": "en.australian"},
    "TR": {"flag": "🇹🇷", "name_en": "Turkey", "name_native": "Türkiye", "google_ics": "tr.turkish"},
    "RU": {"flag": "🇷🇺", "name_en": "Russia", "name_native": "Россия", "google_ics": "ru.russian"},
    "JP": {"flag": "🇯🇵", "name_en": "Japan", "name_native": "日本", "google_ics": "ja.japanese"},
    "KR": {"flag": "🇰🇷", "name_en": "South Korea", "name_native": "대한민국", "google_ics": "ko.south_korea"},
    "CN": {"flag": "🇨🇳", "name_en": "China", "name_native": "中国", "google_ics": "zh.china"},
    "IN": {"flag": "🇮🇳", "name_en": "India", "name_native": "भारत", "google_ics": "en.indian"},
    "ES": {"flag": "🇪🇸", "name_en": "Spain", "name_native": "España", "google_ics": "es.spain"},
    "IT": {"flag": "🇮🇹", "name_en": "Italy", "name_native": "Italia", "google_ics": "it.italian"},
    "BR": {"flag": "🇧🇷", "name_en": "Brazil", "name_native": "Brasil", "google_ics": "pt.brazilian"},
    "SA": {"flag": "🇸🇦", "name_en": "Saudi Arabia", "name_native": "السعودية", "google_ics": "ar.sa"},
    "AE": {"flag": "🇦🇪", "name_en": "UAE", "name_native": "الإمارات", "google_ics": "ar.ae"},
    "SE": {"flag": "🇸🇪", "name_en": "Sweden", "name_native": "Sverige", "google_ics": "sv.swedish"},
    "CH": {"flag": "🇨🇭", "name_en": "Switzerland", "name_native": "Schweiz", "google_ics": "de.ch"},
    "AT": {"flag": "🇦🇹", "name_en": "Austria", "name_native": "Österreich", "google_ics": "de.austrian"},
    "PL": {"flag": "🇵🇱", "name_en": "Poland", "name_native": "Polska", "google_ics": "pl.polish"},
    "AF": {"flag": "🇦🇫", "name_en": "Afghanistan", "name_native": "افغانستان", "google_ics": "fa.af"},
    "IQ": {"flag": "🇮🇶", "name_en": "Iraq", "name_native": "العراق", "google_ics": "ar.iq"},
}

LANG_DEFAULT_COUNTRY: Dict[str, str] = {
    "fa": "IR", "en": "US", "ar": "SA", "ru": "RU", "tr": "TR",
    "de": "DE", "fr": "FR", "es": "ES", "it": "IT", "pt": "BR",
    "ja": "JP", "zh": "CN", "ko": "KR", "hi": "IN", "eo": "NL",
}


def _jalali_to_gregorian(jy: int, jm: int, jd: int) -> date:
    """Exact Kazimierz Borkowski algorithm converting Solar Hijri (Jalali) date to Gregorian date."""
    jy2 = jy + 1595
    days = -355668 + (365 * jy2) + ((jy2 // 33) * 8) + (((jy2 % 33) + 3) // 4) + jd
    if jm < 7:
        days += (jm - 1) * 31
    else:
        days += ((jm - 7) * 30) + 186
    gy = 400 * (days // 146097)
    days %= 146097
    if days > 36524:
        days -= 1
        gy += 100 * (days // 36524)
        days %= 36524
        if days >= 365:
            days += 1
    gy += 4 * (days // 1461)
    days %= 1461
    if days > 365:
        gy += (days - 1) // 365
        days = (days - 1) % 365
    gd = days + 1
    is_leap = (gy % 4 == 0 and gy % 100 != 0) or (gy % 400 == 0)
    sal_a = [0, 31, 29 if is_leap else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31]
    gm = 1
    while gm <= 12 and gd > sal_a[gm]:
        gd -= sal_a[gm]
        gm += 1
    return date(gy, gm, gd)


# Built-in fixed Solar Hijri (Jalali) observances for Iran (always available even offline!)
IRAN_FIXED_JALALI_OBSERVANCES: List[Tuple[int, int, str, bool]] = [
    (1, 1, "جشن نوروز (آغاز سال نو)", True),
    (1, 2, "عید نوروز", True),
    (1, 3, "عید نوروز", True),
    (1, 4, "عید نوروز", True),
    (1, 12, "روز جمهوری اسلامی", True),
    (1, 13, "جشن سیزده‌بدر (روز طبیعت)", True),
    (2, 1, "روز بزرگداشت سعدی", False),
    (2, 3, "روز بزرگداشت شیخ بهایی", False),
    (2, 12, "روز معلم و استاد", False),
    (2, 25, "روز بزرگداشت فردوسی", False),
    (2, 28, "روز بزرگداشت حکیم عمر خیام", False),
    (3, 14, "رحلت امام خمینی", True),
    (3, 15, "قیام ۱۵ خرداد", True),
    (4, 1, "جشن تیرگان", False),
    (6, 1, "روز پزشک (بزرگداشت بوعلی سینا)", False),
    (6, 5, "روز داروساز (بزرگداشت زکریای رازی)", False),
    (6, 27, "روز شعر و ادب فارسی (بزرگداشت شهریار)", False),
    (7, 8, "روز بزرگداشت مولوی", False),
    (7, 16, "جشن مهرگان", False),
    (7, 20, "روز بزرگداشت حافظ", False),
    (8, 7, "روز کوروش بزرگ", False),
    (8, 13, "روز دانش‌آموز", False),
    (9, 16, "روز دانشجو", False),
    (9, 25, "روز پژوهش", False),
    (9, 30, "شب یلدا (چله)", False),
    (11, 22, "پیروزی انقلاب اسلامی", True),
    (11, 29, "جشن سپندارمذگان", False),
    (12, 5, "روز مهندس (بزرگداشت خواجه نصیرالدین طوسی)", False),
    (12, 15, "روز درختکاری", False),
    (12, 29, "روز ملی شدن صنعت نفت ایران", True),
]

GLOBAL_FIXED_FALLBACK: Dict[str, List[Tuple[int, int, str, bool]]] = {
    "US": [(1, 1, "New Year's Day", True), (7, 4, "Independence Day", True), (11, 11, "Veterans Day", True), (12, 25, "Christmas Day", True)],
    "GB": [(1, 1, "New Year's Day", True), (12, 25, "Christmas Day", True), (12, 26, "Boxing Day", True)],
    "NL": [(1, 1, "Nieuwjaarsdag", True), (4, 27, "Koningsdag", True), (5, 5, "Bevrijdingsdag", True), (12, 25, "Eerste Kerstdag", True), (12, 26, "Tweede Kerstdag", True)],
    "DE": [(1, 1, "Neujahr", True), (5, 1, "Tag der Arbeit", True), (10, 3, "Tag der Deutschen Einheit", True), (12, 25, "1. Weihnachtstag", True), (12, 26, "2. Weihnachtstag", True)],
    "FR": [(1, 1, "Jour de l'an", True), (5, 1, "Fête du Travail", True), (5, 8, "Fête de la Victoire", True), (7, 14, "Fête Nationale", True), (11, 11, "Armistice", True), (12, 25, "Noël", True)],
    "TR": [(1, 1, "Yılbaşı", True), (4, 23, "Ulusal Egemenlik ve Çocuk Bayramı", True), (5, 1, "Emek ve Dayanışma Günü", True), (5, 19, "Atatürk'ü Anma, Gençlik ve Spor Bayramı", True), (8, 30, "Zafer Bayramı", True), (10, 29, "Cumhuriyet Bayramı", True)],
    "RU": [(1, 1, "Новый год", True), (1, 7, "Рождество Христово", True), (2, 23, "День защитника Отечества", True), (3, 8, "Международный женский день", True), (5, 1, "Праздник Весны и Труда", True), (5, 9, "День Победы", True), (6, 12, "День России", True), (11, 4, "День народного единства", True)],
    "JP": [(1, 1, "元日", True), (2, 11, "建国記念の日", True), (2, 23, "天皇誕生日", True), (4, 29, "昭和の日", True), (5, 3, "憲法記念日", True), (5, 5, "こどもの日", True), (11, 3, "文化の日", True), (11, 23, "勤労感謝の日", True)],
    "KR": [(1, 1, "신정", True), (3, 1, "삼일절", True), (5, 5, "어린이날", True), (6, 6, "현충일", True), (8, 15, "광복절", True), (10, 3, "개천절", True), (10, 9, "한글날", True), (12, 25, "크리스마스", True)],
    "CN": [(1, 1, "元旦", True), (5, 1, "劳动节", True), (10, 1, "国庆节", True)],
    "IN": [(1, 26, "Republic Day", True), (8, 15, "Independence Day", True), (10, 2, "Gandhi Jayanti", True), (12, 25, "Christmas", True)],
}


def _build_builtin_country_holidays(cc: str, ref_year: int) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    if cc == "IR":
        approx_jy = ref_year - 621
        for jy in (approx_jy - 1, approx_jy, approx_jy + 1):
            for jm, jd, title, is_hol in IRAN_FIXED_JALALI_OBSERVANCES:
                try:
                    gd = _jalali_to_gregorian(jy, jm, jd)
                    out.append({"date_iso": gd.isoformat(), "title": title, "is_holiday": is_hol})
                except Exception:
                    pass
    elif cc in GLOBAL_FIXED_FALLBACK:
        for gy in (ref_year, ref_year + 1):
            for gm, gd, title, is_hol in GLOBAL_FIXED_FALLBACK[cc]:
                try:
                    out.append({"date_iso": date(gy, gm, gd).isoformat(), "title": title, "is_holiday": is_hol})
                except Exception:
                    pass
    return out


IRAN_EN_TO_FA_HOLIDAYS: List[Tuple[str, str]] = [
    ("march equinox", "اعتدال بهاری"),
    ("vernal equinox", "اعتدال بهاری"),
    ("june solstice", "انقلاب تابستانی"),
    ("summer solstice", "انقلاب تابستانی"),
    ("september equinox", "اعتدال پاییزی"),
    ("autumnal equinox", "اعتدال پاییزی"),
    ("december solstice", "انقلاب زمستانی"),
    ("winter solstice", "انقلاب زمستانی"),
    ("earth at perihelion", "حضیض خورشیدی زمین"),
    ("earth at aphelion", "اوج خورشیدی زمین"),
    ("quadrantids meteor shower", "بارش شهابی ربعی"),
    ("lyrids meteor shower", "بارش شهابی شلیاقی"),
    ("eta aquariids meteor shower", "بارش شهابی اتا دلوی"),
    ("perseids meteor shower", "بارش شهابی برساوشی"),
    ("draconids meteor shower", "بارش شهابی اژدهایی"),
    ("orionids meteor shower", "بارش شهابی جباری"),
    ("leonids meteor shower", "بارش شهابی اسدی"),
    ("geminids meteor shower", "بارش شهابی جوزایی"),
    ("ursids meteor shower", "بارش شهابی دب اصغری"),
    ("total solar eclipse", "خورشیدگرفتگی کامل"),
    ("annular solar eclipse", "خورشیدگرفتگی حلقوی"),
    ("partial solar eclipse", "خورشیدگرفتگی جزئی"),
    ("total lunar eclipse", "ماه‌گرفتگی کامل"),
    ("partial lunar eclipse", "ماه‌گرفتگی جزئی"),
    ("penumbral lunar eclipse", "ماه‌گرفتگی نیم‌سایه‌ای"),
    ("supermoon", "ابَرماه"),
    ("jupiter at opposition", "مقابله مشتری"),
    ("saturn at opposition", "مقابله زحل"),
    ("mars at opposition", "مقابله مریخ"),
    ("prophet's ascension", "عید مبعث پیامبر اکرم (ص)"),
    ("mab'ath", "عید مبعث پیامبر اکرم (ص)"),
    ("mabas", "عید مبعث پیامبر اکرم (ص)"),
    ("isra and mi'raj", "عید مبعث پیامبر اکرم (ص)"),
    ("eid al-fitr", "عید سعید فطر"),
    ("eid-e-fitr", "عید سعید فطر"),
    ("end of ramadan", "عید سعید فطر"),
    ("eid al-adha", "عید سعید قربان"),
    ("eid al-qorban", "عید سعید قربان"),
    ("feast of sacrifice", "عید سعید قربان"),
    ("eid al-ghadir", "عید سعید غدیر خم"),
    ("ghadir khumm", "عید سعید غدیر خم"),
    ("eid-e-ghadir", "عید سعید غدیر خم"),
    ("tasu'a", "تاسوعای حسینی"),
    ("tasua", "تاسوعای حسینی"),
    ("ashura", "عاشورای حسینی"),
    ("arba'een", "اربعین حسینی"),
    ("arbaeen", "اربعین حسینی"),
    ("arba'in", "اربعین حسینی"),
    ("demise of prophet", "رحلت پیامبر اکرم (ص) و شهادت امام حسن مجتبی (ع)"),
    ("death of prophet", "رحلت پیامبر اکرم (ص) و شهادت امام حسن مجتبی (ع)"),
    ("martyrdom of imam reza", "شهادت امام رضا (ع)"),
    ("martyrdom of imam rida", "شهادت امام رضا (ع)"),
    ("martyrdom of imam hasan askari", "شهادت امام حسن عسکری (ع)"),
    ("martyrdom of imam hassan askari", "شهادت امام حسن عسکری (ع)"),
    ("prophet's birthday", "میلاد پیامبر اکرم (ص) و امام جعفر صادق (ع)"),
    ("birth of prophet", "میلاد پیامبر اکرم (ص) و امام جعفر صادق (ع)"),
    ("mawlid", "میلاد پیامبر اکرم (ص) و امام جعفر صادق (ع)"),
    ("milad", "میلاد پیامبر اکرم (ص)"),
    ("martyrdom of fatima", "شهادت حضرت فاطمه زهرا (س)"),
    ("martyrdom of hazrat fatima", "شهادت حضرت فاطمه زهرا (س)"),
    ("birthday of imam ali", "ولادت حضرت امام علی (ع) و روز پدر"),
    ("imam ali's birthday", "ولادت حضرت امام علی (ع) و روز پدر"),
    ("birth of imam ali", "ولادت حضرت امام علی (ع) و روز پدر"),
    ("martyrdom of imam ali", "شهادت حضرت امام علی (ع)"),
    ("imam ali's martyrdom", "شهادت حضرت امام علی (ع)"),
    ("birthday of imam mahdi", "نیمه شعبان · ولادت حضرت مهدی (عج)"),
    ("imam mahdi's birthday", "نیمه شعبان · ولادت حضرت مهدی (عج)"),
    ("birth of imam mahdi", "نیمه شعبان · ولادت حضرت مهدی (عج)"),
    ("mid-sha'ban", "نیمه شعبان · ولادت حضرت مهدی (عج)"),
    ("martyrdom of imam sadiq", "شهادت امام جعفر صادق (ع)"),
    ("martyrdom of imam jafar", "شهادت امام جعفر صادق (ع)"),
    ("imam sadiq's martyrdom", "شهادت امام جعفر صادق (ع)"),
    ("birthday of imam reza", "ولادت حضرت امام رضا (ع)"),
    ("birthday of fatima", "ولادت حضرت فاطمه زهرا (س) و روز مادر"),
    ("birthday of imam hussein", "ولادت امام حسین (ع)"),
    ("birthday of imam hossein", "ولادت امام حسین (ع)"),
    ("birthday of imam hasan", "ولادت امام حسن مجتبی (ع)"),
    ("birthday of imam hassan", "ولادت امام حسن مجتبی (ع)"),
    ("martyrdom of imam kazem", "شهادت امام موسی کاظم (ع)"),
    ("martyrdom of imam javad", "شهادت امام جواد (ع)"),
    ("night of power", "شب قدر"),
    ("laylat al-qadr", "شب قدر"),
    ("ramadan begins", "آغاز ماه مبارک رمضان"),
    ("ramadan start", "آغاز ماه مبارک رمضان"),
    ("start of ramadan", "آغاز ماه مبارک رمضان"),
    ("first day of ramadan", "آغاز ماه مبارک رمضان"),
    ("ramadan", "ماه مبارک رمضان"),
    ("islamic new year", "آغاز سال جدید هجری قمری"),
    ("muharram", "آغاز ماه محرم"),
    ("quds day", "روز قدس"),
    ("qods day", "روز قدس"),
    ("good friday", "جمعه نیک"),
    ("easter", "عید پاک"),
    ("thanksgiving", "روز شکرگزاری"),
    ("halloween", "هالووین"),
    ("memorial day", "روز یادبود"),
    ("independence day", "روز استقلال"),
    ("national day", "روز ملی"),
    ("king's day", "روز پادشاه"),
    ("liberation day", "روز آزادی"),
    ("ascension day", "عید عروج"),
    ("whit monday", "دوشنبه عید پنجاهه"),
    ("pentecost", "عید پنجاهه"),
    ("boxing day", "روز باکسینگ"),
    ("day of arafah", "روز عرفه"),
    ("nowruz holiday", "تعطیلات نوروز"),
    ("norouz holiday", "تعطیلات نوروز"),
    ("nowruz", "جشن نوروز (آغاز سال نو)"),
    ("norouz", "جشن نوروز (آغاز سال نو)"),
    ("persian new year", "جشن نوروز (آغاز سال نو)"),
    ("sizdah be-dar", "جشن سیزده‌بدر (روز طبیعت)"),
    ("sizdah bedar", "جشن سیزده‌بدر (روز طبیعت)"),
    ("nature day", "جشن سیزده‌بدر (روز طبیعت)"),
    ("islamic republic day", "روز جمهوری اسلامی"),
    ("demise of imam khomeini", "رحلت امام خمینی"),
    ("death of imam khomeini", "رحلت امام خمینی"),
    ("imam khomeini", "رحلت امام خمینی"),
    ("revolt of khordad", "قیام ۱۵ خرداد"),
    ("khordad 15", "قیام ۱۵ خرداد"),
    ("15 khordad", "قیام ۱۵ خرداد"),
    ("victory of the islamic revolution", "پیروزی انقلاب اسلامی (۲۲ بهمن)"),
    ("islamic revolution day", "پیروزی انقلاب اسلامی (۲۲ بهمن)"),
    ("revolution day", "پیروزی انقلاب اسلامی (۲۲ بهمن)"),
    ("nationalization of oil", "روز ملی شدن صنعت نفت ایران"),
    ("oil nationalization", "روز ملی شدن صنعت نفت ایران"),
    ("yalda", "شب یلدا (چله)"),
    ("chaharshanbe suri", "چهارشنبه‌سوری"),
    ("mehregan", "جشن مهرگان"),
    ("tirgan", "جشن تیرگان"),
    ("sadeh", "جشن سده"),
    ("new year's day", "آغاز سال نو میلادی"),
    ("christmas day", "کریسمس"),
    ("christmas eve", "شب کریسمس"),
    ("international women's day", "روز جهانی زن"),
    ("labour day", "روز جهانی کارگر"),
    ("labor day", "روز جهانی کارگر"),
    ("mother's day", "روز مادر"),
    ("father's day", "روز پدر"),
    ("valentine's day", "روز عشق (ولنتاین)"),
    ("teacher's day", "روز معلم"),
    ("teachers' day", "روز معلم"),
    ("student's day", "روز دانشجو"),
    ("march equinox", "اعتدال بهاری (آغاز بهار)"),
    ("june solstice", "انقلاب تابستانی (آغاز تابستان)"),
    ("september equinox", "اعتدال پاییزی (آغاز پاییز)"),
    ("december solstice", "انقلاب زمستانی (آغاز زمستان)"),
]


def _localize_holiday_title(title: str, ui_lang: str) -> str:
    clean = (title or "").strip()
    if not clean:
        return clean
    if ui_lang != "fa":
        return clean
    # Already contains Persian/Arabic letters
    if re.search(r"[\u0600-\u06FF]", clean):
        return clean
    low = clean.lower()
    # Handle "Holiday for X" or "Additional Holiday for X"
    for pat, fa_name in IRAN_EN_TO_FA_HOLIDAYS:
        if pat in low:
            if "holiday" in low and "نوروز" in fa_name and "تعطیلات" not in fa_name:
                return "تعطیلات عید نوروز"
            if ("additional" in low or "2nd day" in low or "second day" in low) and "فطر" in fa_name:
                return "تعطیلات عید سعید فطر (روز دوم)"
            return fa_name
    # Generic Imam birthday/martyrdom fallback translator
    imam_map = {
        "ali": "امام علی (ع)",
        "hasan": "امام حسن (ع)",
        "hassan": "امام حسن (ع)",
        "hussein": "امام حسین (ع)",
        "hossein": "امام حسین (ع)",
        "sajjad": "امام سجاد (ع)",
        "baqir": "امام محمد باقر (ع)",
        "sadiq": "امام جعفر صادق (ع)",
        "kazem": "امام موسی کاظم (ع)",
        "reza": "امام رضا (ع)",
        "javad": "امام جواد (ع)",
        "hadi": "امام هادی (ع)",
        "askari": "امام حسن عسکری (ع)",
        "mahdi": "حضرت مهدی (عج)",
        "fatima": "حضرت فاطمه زهرا (س)",
        "zainab": "حضرت زینب (س)",
        "masoumeh": "حضرت معصومه (س)",
        "prophet": "پیامبر اکرم (ص)",
    }
    for en_imam, fa_imam in imam_map.items():
        if re.search(rf"\b{re.escape(en_imam)}\b", low):
            if "martyr" in low or "death" in low or "demise" in low:
                return f"شهادت {fa_imam}"
            if "birth" in low or "milad" in low:
                return f"ولادت {fa_imam}"
    return clean


TARGET_SCRIPT_REGEX: Dict[str, str] = {
    "fa": r"[\u0600-\u06FF]",
    "ar": r"[\u0600-\u06FF]",
    "ru": r"[\u0400-\u04FF]",
    "hi": r"[\u0900-\u097F]",
    "ja": r"[\u3040-\u30FF\u4E00-\u9FFF]",
    "zh": r"[\u4E00-\u9FFF]",
    "ko": r"[\uAC00-\uD7AF]",
}


def _needs_holiday_translation(title: str, ui_lang: str, source_matches_ui: bool) -> bool:
    clean = (title or "").strip()
    if not clean:
        return False
    if ui_lang == "en":
        return bool(re.search(r"[\u0400-\u04FF\u0600-\u06FF\u0900-\u097F\u3040-\u30FF\u4E00-\u9FFF\uAC00-\uD7AF]", clean))
    rx = TARGET_SCRIPT_REGEX.get(ui_lang)
    if rx:
        return not bool(re.search(rx, clean))
    return not source_matches_ui


def _translate_strings_via_google_public(texts: List[str], target_lang: str) -> Dict[str, str]:
    """Zero-config lightweight batch translation (Microsoft Edge first, Google fallback) — avoids 429!"""
    if not texts:
        return {}
    if (target_lang or "").lower() in _EDGE_LANG_MAP:
        try:
            outs = _translate_texts_via_edge(texts, target_lang)
            if len(outs) == len(texts):
                return {orig: tr for orig, tr in zip(texts, outs) if tr}
        except Exception:
            pass
    joined = "\n".join(texts)
    qs = urllib.parse.urlencode({
        "client": "gtx",
        "sl": "auto",
        "tl": target_lang,
        "dt": "t",
        "q": joined,
    })
    url = f"https://translate.googleapis.com/translate_a/single?{qs}"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) Peyk/1.0"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        raw = json.loads(resp.read().decode("utf-8", errors="replace"))
    if not isinstance(raw, list) or not raw or not isinstance(raw[0], list):
        return {}
    full_tr = "".join(str(seg[0] or "") for seg in raw[0] if isinstance(seg, list) and seg)
    tr_lines = [ln.strip() for ln in full_tr.splitlines()]
    if len(tr_lines) != len(texts):
        return {}
    out: Dict[str, str] = {}
    for orig, tr in zip(texts, tr_lines):
        if tr:
            if target_lang == "fa":
                tr = tr.replace("ي", "ی").replace("ك", "ک")
            out[orig] = tr
    return out


def _translate_strings_via_active_ai(texts: List[str], target_lang: str) -> Dict[str, str]:
    """Uses the user's configured AI model (if any API key is saved) to batch-translate holiday titles cleanly."""
    if not texts:
        return {}
    conn = get_db()
    try:
        cfg = _get_ai_providers_config(conn)
    finally:
        conn.close()

    pid = cfg["active_provider"]
    pinfo = cfg["providers"].get(pid) or {}
    api_key = (pinfo.get("api_key") or "").strip()
    model = (cfg.get("active_model") or pinfo.get("model") or "").strip()
    if not api_key:
        for alt_id, alt_info in cfg["providers"].items():
            if (alt_info.get("api_key") or "").strip():
                pid = alt_id
                pinfo = alt_info
                api_key = alt_info["api_key"].strip()
                model = alt_info["model"].strip()
                break
    if not api_key:
        return {}

    target_name = LANG_ENGLISH_NAMES.get(target_lang, "English")
    numbered = {str(i): txt for i, txt in enumerate(texts)}
    sys_prompt = (
        f"You are a precise translator. Translate each calendar holiday/observance title into natural {target_name}. "
        "Remove parenthetical notes like '(tentative)' or '(observed)' if awkward. "
        "Return ONLY a JSON object mapping the exact same string indices to translated titles."
    )
    raw = call_ai_chat(
        provider=pid,
        api_key=api_key,
        base_url=pinfo["base_url"],
        model=model,
        system_prompt=sys_prompt,
        user_prompt=json.dumps(numbered, ensure_ascii=False),
        temperature=0.1,
    )
    obj = _extract_json_obj(raw)
    out: Dict[str, str] = {}
    for i, orig in enumerate(texts):
        tr = str(obj.get(str(i)) or "").strip()
        if tr:
            if target_lang == "fa":
                tr = tr.replace("ي", "ی").replace("ك", "ک")
            out[orig] = tr
    return out


def _auto_translate_holiday_items(items: List[Dict[str, Any]], ui_lang: str, source: str) -> List[Dict[str, Any]]:
    """
    Guarantees holiday/observance titles are translated into `ui_lang`:
    1. Deterministic local Persian/cultural dictionary runs first.
    2. Any remaining foreign titles are batch-translated once via Google Translate public endpoint
       (or active AI model fallback) and persisted in SQLite cache.
    """
    if not items:
        return items

    source_matches_ui = source.startswith(f"google_ics:{ui_lang}.")
    # Strip trailing (tentative) / (observed) noise before lookup/translation
    cleaned_items: List[Dict[str, Any]] = []
    to_translate: List[str] = []
    seen_tr = set()

    for ev in items:
        raw_t = (ev.get("title") or "").strip()
        # First try built-in localizer (handles exact Persian cultural/Islamic names)
        loc_t = _localize_holiday_title(raw_t, ui_lang)
        if _needs_holiday_translation(loc_t, ui_lang, source_matches_ui):
            norm_clean = re.sub(r"\s*\((?:tentative|observed|regional)\)\s*", "", loc_t, flags=re.I).strip() or loc_t
            loc_t = _localize_holiday_title(norm_clean, ui_lang)
        ev_copy = dict(ev)
        ev_copy["title"] = loc_t
        cleaned_items.append(ev_copy)
        if _needs_holiday_translation(loc_t, ui_lang, source_matches_ui) and loc_t not in seen_tr:
            seen_tr.add(loc_t)
            to_translate.append(loc_t)

    if not to_translate:
        return cleaned_items

    tr_map: Dict[str, str] = {}
    # Batch in chunks of 35 titles; try fast free Google Translate first, then active AI provider!
    for start in range(0, len(to_translate), 35):
        chunk = to_translate[start : start + 35]
        chunk_res: Dict[str, str] = {}
        try:
            chunk_res = _translate_strings_via_google_public(chunk, ui_lang)
        except Exception:
            chunk_res = {}
        missing_after_g = [t for t in chunk if t not in chunk_res]
        if missing_after_g:
            try:
                ai_res = _translate_strings_via_active_ai(missing_after_g, ui_lang)
                chunk_res.update(ai_res)
            except Exception:
                pass
        tr_map.update(chunk_res)

    if tr_map:
        for ev in cleaned_items:
            t = ev["title"]
            if t in tr_map:
                ev["title"] = tr_map[t]

    return cleaned_items


def _fetch_official_country_holidays_live(cc: str, ref_year: int, ui_lang: str = "en") -> Tuple[List[Dict[str, Any]], str]:
    """
    Fetches official public holidays & observances for `cc` localized to `ui_lang`.
    1. Tries Google's localized official holiday iCal feed (`{ui_lang}.{country_slug}` then native feed).
    2. Falls back to Nager.Date public holidays API.
    3. Localizes English holiday titles into Persian when `ui_lang == 'fa'` and merges built-in fixed observances.
    """
    merged: Dict[Tuple[str, str], Dict[str, Any]] = {}
    source = "builtin"
    meta = COUNTRY_HOLIDAY_CATALOG.get(cc)

    # 1. Google Public Holiday Official iCal Feed (try user's UI language first, then country's native feed)
    if meta and meta.get("google_ics"):
        native_feed = meta["google_ics"]
        country_slug = native_feed.split(".", 1)[1] if "." in native_feed else native_feed
        candidate_feeds: List[str] = []
        if ui_lang in ("fa", "en", "ar", "ru", "tr", "de", "fr", "es", "it", "pt", "ja", "zh", "ko", "hi"):
            pref = f"{ui_lang}.{country_slug}"
            if pref not in candidate_feeds:
                candidate_feeds.append(pref)
        if native_feed not in candidate_feeds:
            candidate_feeds.append(native_feed)

        for gf in candidate_feeds:
            feed_id = urllib.parse.quote(f"{gf}#holiday@group.v.calendar.google.com", safe="")
            url = f"https://calendar.google.com/calendar/ical/{feed_id}/public/basic.ics"
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "Peyk/1.0"})
                with urllib.request.urlopen(req, timeout=10) as resp:
                    ics_txt = resp.read().decode("utf-8", errors="replace")
                parsed = parse_ical_events(ics_txt, days_ahead=370)
                local_tz = datetime.now().astimezone().tzinfo
                for ev in parsed:
                    s_dt = datetime.fromtimestamp(int(ev["start_ts"]), tz=local_tz)
                    d_iso = s_dt.strftime("%Y-%m-%d")
                    title = _localize_holiday_title(ev.get("title") or "", ui_lang)
                    if not title:
                        continue
                    is_hol = "observance" not in (ev.get("description") or "").lower()
                    merged[(d_iso, title.lower())] = {"date_iso": d_iso, "title": title, "is_holiday": is_hol}
                if merged:
                    source = f"google_ics:{gf}"
                    break
            except Exception:
                continue

    # 2. Fallback to Nager.Date Public Holidays API if Google iCal unavailable
    if not merged:
        for yr in (ref_year, ref_year + 1):
            try:
                url = f"https://date.nager.at/api/v3/PublicHolidays/{yr}/{cc}"
                req = urllib.request.Request(url, headers={"User-Agent": "Peyk/1.0"})
                with urllib.request.urlopen(req, timeout=8) as resp:
                    arr = json.loads(resp.read().decode("utf-8", errors="replace"))
                if isinstance(arr, list):
                    for row in arr:
                        d_iso = str(row.get("date") or "").strip()[:10]
                        raw_t = str(row.get("localName") or row.get("name") or "").strip()
                        title = _localize_holiday_title(raw_t, ui_lang)
                        if d_iso and title:
                            merged[(d_iso, title.lower())] = {"date_iso": d_iso, "title": title, "is_holiday": True}
                    if merged:
                        source = "nager"
            except Exception:
                pass

    # 3. Always enrich with built-in offline fixed observances (deduplicating cleanly)
    builtin_items = _build_builtin_country_holidays(cc, ref_year)
    existing_by_date: Dict[str, List[str]] = {}
    for (d_iso, t_low) in merged:
        existing_by_date.setdefault(d_iso, []).append(t_low)

    for bi in builtin_items:
        d_iso = bi["date_iso"]
        title = _localize_holiday_title(bi["title"], ui_lang)
        t_low = title.lower()
        ex_list = existing_by_date.get(d_iso, [])
        if any((t_low in ex) or (ex in t_low) for ex in ex_list):
            continue
        merged[(d_iso, t_low)] = {"date_iso": d_iso, "title": title, "is_holiday": bi["is_holiday"]}
        existing_by_date.setdefault(d_iso, []).append(t_low)

    items = sorted(merged.values(), key=lambda x: (x["date_iso"], x["title"]))
    items = _auto_translate_holiday_items(items, ui_lang, source)
    return items, source


def _build_astronomical_events(ref_year: int) -> List[Dict[str, Any]]:
    """Curated accurate astronomical events (solstices, equinoxes, eclipses, meteor showers, oppositions, perihelion/aphelion) for 2025-2029."""
    events: List[Dict[str, Any]] = []
    dated_eclipses_and_specials = [
        ("2025-01-04", "Earth at Perihelion"),
        ("2025-01-16", "Mars at Opposition"),
        ("2025-03-14", "Total Lunar Eclipse"),
        ("2025-03-20", "March Equinox"),
        ("2025-03-29", "Partial Solar Eclipse"),
        ("2025-06-21", "June Solstice"),
        ("2025-07-03", "Earth at Aphelion"),
        ("2025-09-07", "Total Lunar Eclipse"),
        ("2025-09-21", "Partial Solar Eclipse"),
        ("2025-09-21", "Saturn at Opposition"),
        ("2025-09-22", "September Equinox"),
        ("2025-11-05", "Supermoon"),
        ("2025-12-21", "December Solstice"),
        ("2026-01-03", "Earth at Perihelion"),
        ("2026-01-10", "Jupiter at Opposition"),
        ("2026-02-17", "Annular Solar Eclipse"),
        ("2026-03-03", "Total Lunar Eclipse"),
        ("2026-03-20", "March Equinox"),
        ("2026-06-21", "June Solstice"),
        ("2026-07-06", "Earth at Aphelion"),
        ("2026-08-12", "Total Solar Eclipse"),
        ("2026-08-28", "Partial Lunar Eclipse"),
        ("2026-09-23", "September Equinox"),
        ("2026-10-04", "Saturn at Opposition"),
        ("2026-11-24", "Supermoon"),
        ("2026-12-21", "December Solstice"),
        ("2026-12-24", "Supermoon"),
        ("2027-01-03", "Earth at Perihelion"),
        ("2027-02-06", "Annular Solar Eclipse"),
        ("2027-02-11", "Jupiter at Opposition"),
        ("2027-02-19", "Mars at Opposition"),
        ("2027-02-20", "Penumbral Lunar Eclipse"),
        ("2027-03-20", "March Equinox"),
        ("2027-06-21", "June Solstice"),
        ("2027-07-05", "Earth at Aphelion"),
        ("2027-08-02", "Total Solar Eclipse"),
        ("2027-08-17", "Penumbral Lunar Eclipse"),
        ("2027-09-23", "September Equinox"),
        ("2027-10-18", "Saturn at Opposition"),
        ("2027-12-22", "December Solstice"),
        ("2028-01-05", "Earth at Perihelion"),
        ("2028-01-12", "Partial Lunar Eclipse"),
        ("2028-01-26", "Annular Solar Eclipse"),
        ("2028-03-13", "Jupiter at Opposition"),
        ("2028-03-20", "March Equinox"),
        ("2028-06-20", "June Solstice"),
        ("2028-07-04", "Earth at Aphelion"),
        ("2028-07-06", "Partial Lunar Eclipse"),
        ("2028-07-22", "Total Solar Eclipse"),
        ("2028-09-22", "September Equinox"),
        ("2028-10-30", "Saturn at Opposition"),
        ("2028-12-21", "December Solstice"),
        ("2028-12-31", "Total Lunar Eclipse"),
    ]
    years = {ref_year - 1, ref_year, ref_year + 1}
    for d_iso, title in dated_eclipses_and_specials:
        if int(d_iso[:4]) in years:
            events.append({"date_iso": d_iso, "title": title, "is_holiday": False})

    showers = [
        (1, 4, "Quadrantids Meteor Shower"),
        (4, 22, "Lyrids Meteor Shower"),
        (5, 6, "Eta Aquariids Meteor Shower"),
        (8, 12, "Perseids Meteor Shower"),
        (10, 8, "Draconids Meteor Shower"),
        (10, 21, "Orionids Meteor Shower"),
        (11, 17, "Leonids Meteor Shower"),
        (12, 14, "Geminids Meteor Shower"),
        (12, 22, "Ursids Meteor Shower"),
    ]
    for yr in sorted(years):
        for mo, dy, title in showers:
            events.append({"date_iso": f"{yr:04d}-{mo:02d}-{dy:02d}", "title": title, "is_holiday": False})

    events.sort(key=lambda x: (x["date_iso"], x["title"]))
    return events


def _get_enabled_builtin_holiday_codes(conn: sqlite3.Connection, ui_lang: str) -> List[str]:
    raw = (get_setting(conn, "holiday_calendars_json", "") or "").strip()
    if raw:
        try:
            arr = json.loads(raw)
            if isinstance(arr, list):
                valid = []
                for c in arr:
                    cc = str(c or "").strip().upper()
                    if cc in COUNTRY_HOLIDAY_CATALOG and cc not in valid:
                        valid.append(cc)
                return valid
        except Exception:
            pass
    saved_cc = (get_setting(conn, "holiday_country", "AUTO") or "AUTO").strip().upper()
    if saved_cc == "OFF":
        return []
    if saved_cc == "AUTO":
        eff = LANG_DEFAULT_COUNTRY.get(ui_lang, "US")
        return [eff if eff in COUNTRY_HOLIDAY_CATALOG else ("IR" if ui_lang == "fa" else "US")]
    return [saved_cc] if saved_cc in COUNTRY_HOLIDAY_CATALOG else ["IR"]


def _save_enabled_builtin_holiday_codes(conn: sqlite3.Connection, codes: List[str]) -> List[str]:
    clean: List[str] = []
    for c in codes:
        cc = str(c or "").strip().upper()
        if cc in COUNTRY_HOLIDAY_CATALOG and cc not in clean:
            clean.append(cc)
    set_setting(conn, "holiday_calendars_json", json.dumps(clean))
    if not clean:
        set_setting(conn, "holiday_country", "OFF")
    else:
        set_setting(conn, "holiday_country", clean[0])
    conn.commit()
    return clean


def _extract_ics_observance_items(ics_text: str, ui_lang: str, source_tag: str) -> List[Dict[str, Any]]:
    parsed = parse_ical_events(ics_text, days_ahead=370)
    local_tz = datetime.now().astimezone().tzinfo
    seen = set()
    items: List[Dict[str, Any]] = []
    for ev in parsed:
        s_dt = datetime.fromtimestamp(int(ev["start_ts"]), tz=local_tz)
        d_iso = s_dt.strftime("%Y-%m-%d")
        raw_t = (ev.get("title") or "").strip()
        if not raw_t:
            continue
        key = (d_iso, raw_t.lower())
        if key in seen:
            continue
        seen.add(key)
        items.append({"date_iso": d_iso, "title": raw_t, "is_holiday": False})
    items.sort(key=lambda x: (x["date_iso"], x["title"]))
    return _auto_translate_holiday_items(items, ui_lang, source_tag)


def _load_builtin_observance_events(cc: str, today_date: date, ui_lang: str, refresh: bool) -> List[Dict[str, Any]]:
    now_ts = int(time.time())
    cache_key = f"{cc}:{ui_lang}:v5"
    conn = get_db()
    try:
        cached = conn.execute(
            "SELECT events_json, source, fetched_at FROM country_holidays_cache WHERE country_code = ?",
            (cache_key,),
        ).fetchone()
    finally:
        conn.close()

    if cached and (not refresh) and (now_ts - int(cached["fetched_at"] or 0)) < 86400:
        return [e for e in _safe_json_list(cached["events_json"]) if isinstance(e, dict)]

    if cc == "ASTRO":
        raw_astro = _build_astronomical_events(today_date.year)
        events_list = _auto_translate_holiday_items(raw_astro, ui_lang, "builtin_astro")
        source = "builtin_astro"
    else:
        events_list, source = _fetch_official_country_holidays_live(cc, today_date.year, ui_lang)

    conn = get_db()
    try:
        conn.execute(
            """
            INSERT INTO country_holidays_cache (country_code, events_json, source, fetched_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(country_code) DO UPDATE SET
                events_json = excluded.events_json,
                source = excluded.source,
                fetched_at = excluded.fetched_at
            """,
            (cache_key, json.dumps(events_list, ensure_ascii=False), source, now_ts),
        )
        conn.commit()
    finally:
        conn.close()
    return events_list


def _load_custom_observance_events(cal_row: sqlite3.Row, ui_lang: str, refresh: bool) -> List[Dict[str, Any]]:
    now_ts = int(time.time())
    cal_id = int(cal_row["id"])
    src_type = (cal_row["source_type"] or "url").strip().lower()
    ics_url = (cal_row["url"] or "").strip()
    ics_text = cal_row["ics_content"] or ""
    content_sig = hashlib.md5((ics_url + "|" + str(len(ics_text))).encode("utf-8")).hexdigest()[:8]
    cache_key = f"custom:{cal_id}:{ui_lang}:{content_sig}"

    conn = get_db()
    try:
        cached = conn.execute(
            "SELECT events_json, fetched_at FROM country_holidays_cache WHERE country_code = ?",
            (cache_key,),
        ).fetchone()
    finally:
        conn.close()

    ttl = 86400 * 30 if src_type == "file" else 21600
    if cached and (not refresh) and (now_ts - int(cached["fetched_at"] or 0)) < ttl:
        return [e for e in _safe_json_list(cached["events_json"]) if isinstance(e, dict)]

    if src_type == "url" and ics_url:
        try:
            req = urllib.request.Request(ics_url, headers={"User-Agent": AI_HTTP_USER_AGENT})
            with _ai_urlopen(req, timeout=14) as resp:
                fetched_ics = resp.read().decode("utf-8", errors="replace")
            if "BEGIN:VCALENDAR" in fetched_ics.upper() or "BEGIN:VEVENT" in fetched_ics.upper():
                ics_text = fetched_ics
                conn = get_db()
                try:
                    conn.execute("UPDATE observance_calendars SET ics_content = ?, last_sync = ? WHERE id = ?", (ics_text, now_ts, cal_id))
                    conn.commit()
                finally:
                    conn.close()
        except Exception:
            pass

    if not ics_text.strip():
        return []

    items = _extract_ics_observance_items(ics_text, ui_lang, f"custom:{cal_id}")
    conn = get_db()
    try:
        conn.execute(
            """
            INSERT INTO country_holidays_cache (country_code, events_json, source, fetched_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(country_code) DO UPDATE SET
                events_json = excluded.events_json,
                source = excluded.source,
                fetched_at = excluded.fetched_at
            """,
            (cache_key, json.dumps(items, ensure_ascii=False), f"custom_{src_type}", now_ts),
        )
        conn.commit()
    finally:
        conn.close()
    return items


class ObservanceToggleRequest(BaseModel):
    builtin_code: Optional[str] = None
    custom_id: Optional[int] = None
    enabled: bool = True


class ObservanceUrlCreate(BaseModel):
    name: str
    url: str
    icon: str = "📅"


@app.post("/api/holidays/calendars/toggle")
def toggle_observance_calendar(req: ObservanceToggleRequest):
    conn = get_db()
    try:
        ui_lang = get_setting(conn, "ui_lang", "en") or "en"
        if req.builtin_code:
            cc = req.builtin_code.strip().upper()
            if cc not in COUNTRY_HOLIDAY_CATALOG:
                raise HTTPException(status_code=400, detail="تقویم انتخاب‌شده معتبر نیست.")
            cur = _get_enabled_builtin_holiday_codes(conn, ui_lang)
            if req.enabled and cc not in cur:
                cur.append(cc)
            elif (not req.enabled) and cc in cur:
                cur.remove(cc)
            _save_enabled_builtin_holiday_codes(conn, cur)
        elif req.custom_id is not None:
            conn.execute(
                "UPDATE observance_calendars SET enabled = ? WHERE id = ?",
                (1 if req.enabled else 0, int(req.custom_id)),
            )
            conn.commit()
    finally:
        conn.close()
    return get_country_holidays(refresh=False)


@app.post("/api/holidays/calendars/url")
def add_observance_calendar_url(req: ObservanceUrlCreate):
    name = (req.name or "").strip()[:80]
    url = (req.url or "").strip()
    icon = (req.icon or "📅").strip()[:8] or "📅"
    if not name:
        raise HTTPException(status_code=400, detail="نام تقویم را وارد کنید.")
    if not (url.startswith("http://") or url.startswith("https://") or url.startswith("webcal://")):
        raise HTTPException(status_code=400, detail="آدرس لینک تقویم (.ics) معتبر نیست.")
    if url.startswith("webcal://"):
        url = "https://" + url[len("webcal://") :]

    try:
        r_req = urllib.request.Request(url, headers={"User-Agent": AI_HTTP_USER_AGENT})
        with _ai_urlopen(r_req, timeout=15) as resp:
            ics_text = resp.read().decode("utf-8", errors="replace")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"خطا در دریافت لینک تقویم: {exc}")

    if "BEGIN:VCALENDAR" not in ics_text.upper() and "BEGIN:VEVENT" not in ics_text.upper():
        raise HTTPException(status_code=400, detail="محتوای لینک واردشده یک فایل تقویم iCal (.ics) معتبر نیست.")

    now_ts = int(time.time())
    conn = get_db()
    try:
        cur = conn.execute(
            """
            INSERT INTO observance_calendars (name, icon, source_type, url, ics_content, enabled, last_sync, created_at)
            VALUES (?, ?, 'url', ?, ?, 1, ?, ?)
            """,
            (name, icon, url, ics_text, now_ts, now_ts),
        )
        new_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    res = get_country_holidays(refresh=False)
    res["added_id"] = new_id
    return res


@app.post("/api/holidays/calendars/upload")
async def upload_observance_calendar_file(
    name: str = Form(""),
    icon: str = Form("📅"),
    file: UploadFile = File(...),
):
    raw_bytes = await file.read()
    if not raw_bytes or len(raw_bytes) > 10 * 1024 * 1024:
        raise HTTPException(status_code=400, detail="فایل تقویم خالی یا بیش از حد بزرگ است (حداکثر ۱۰ مگابایت).")
    ics_text = raw_bytes.decode("utf-8", errors="replace")
    if "BEGIN:VCALENDAR" not in ics_text.upper() and "BEGIN:VEVENT" not in ics_text.upper():
        raise HTTPException(status_code=400, detail="فایل انتخاب‌شده فرمت معتبر iCalendar (.ics) ندارد.")

    clean_name = (name or "").strip()[:80]
    if not clean_name:
        fname = Path(getattr(file, "filename", "") or "Custom Calendar").stem
        clean_name = fname[:80] or "تقویم دلخواه"
    clean_icon = (icon or "📅").strip()[:8] or "📅"
    now_ts = int(time.time())

    conn = get_db()
    try:
        cur = conn.execute(
            """
            INSERT INTO observance_calendars (name, icon, source_type, url, ics_content, enabled, last_sync, created_at)
            VALUES (?, ?, 'file', '', ?, 1, ?, ?)
            """,
            (clean_name, clean_icon, ics_text, now_ts, now_ts),
        )
        new_id = cur.lastrowid
        conn.commit()
    finally:
        conn.close()
    res = get_country_holidays(refresh=False)
    res["added_id"] = new_id
    return res


@app.delete("/api/holidays/calendars/{cal_id}")
def delete_observance_calendar(cal_id: int):
    conn = get_db()
    try:
        conn.execute("DELETE FROM observance_calendars WHERE id = ?", (int(cal_id),))
        conn.execute("DELETE FROM country_holidays_cache WHERE country_code LIKE ?", (f"custom:{int(cal_id)}:%",))
        conn.commit()
    finally:
        conn.close()
    return get_country_holidays(refresh=False)


@app.get("/api/holidays")
def get_country_holidays(country: Optional[str] = None, refresh: bool = False):
    """
    Multi-calendar observances aggregator:
    Combines ALL enabled built-in calendars (countries + Astronomical Calendar) AND ALL enabled
    custom observance calendars (iCal URLs + uploaded local .ics files), automatically translated
    into the active UI language!
    """
    conn = get_db()
    try:
        ui_lang = get_setting(conn, "ui_lang", "en") or "en"
        saved_cc = (get_setting(conn, "holiday_country", "AUTO") or "AUTO").strip().upper()
        enabled_builtins = _get_enabled_builtin_holiday_codes(conn, ui_lang)
        custom_rows = conn.execute(
            "SELECT id, name, icon, source_type, url, ics_content, enabled, last_sync FROM observance_calendars ORDER BY id ASC"
        ).fetchall()
    finally:
        conn.close()

    if country:
        req_cc = country.strip().upper()
        if req_cc == "OFF":
            enabled_builtins = []
        elif req_cc == "AUTO":
            eff = LANG_DEFAULT_COUNTRY.get(ui_lang, "US")
            enabled_builtins = [eff if eff in COUNTRY_HOLIDAY_CATALOG else "IR"]
        elif req_cc in COUNTRY_HOLIDAY_CATALOG:
            enabled_builtins = [req_cc]

    countries_catalog = [
        {"code": k, "flag": v["flag"], "name_en": v["name_en"], "name_native": v["name_native"]}
        for k, v in COUNTRY_HOLIDAY_CATALOG.items()
    ]
    custom_cals_out = [
        {
            "id": int(r["id"]),
            "name": r["name"],
            "icon": r["icon"] or "📅",
            "source_type": r["source_type"] or "url",
            "url": r["url"] or "",
            "enabled": bool(r["enabled"]),
        }
        for r in custom_rows
    ]
    enabled_custom_rows = [r for r in custom_rows if bool(r["enabled"])]

    if not enabled_builtins and not enabled_custom_rows:
        return {
            "ok": True,
            "enabled": False,
            "selected_setting": "OFF",
            "country_code": "OFF",
            "country_flag": "🌍",
            "country_name": "",
            "enabled_builtins": [],
            "custom_calendars": custom_cals_out,
            "today_holidays": [],
            "upcoming_holidays": [],
            "countries": countries_catalog,
        }

    local_tz = datetime.now().astimezone().tzinfo
    today_date = datetime.now(local_tz).date()
    today_iso = today_date.isoformat()
    limit_date = today_date + timedelta(days=90)

    today_holidays: List[Dict[str, Any]] = []
    upcoming_holidays: List[Dict[str, Any]] = []
    seen_dedup = set()

    def _collect(ev_list: List[Dict[str, Any]], src_icon: str, src_name: str, src_id: str) -> None:
        for ev in ev_list:
            d_iso = str(ev.get("date_iso") or "")
            if not d_iso:
                continue
            title_loc = _localize_holiday_title(ev.get("title") or "", ui_lang)
            if not title_loc:
                continue
            dkey = (d_iso, title_loc.lower())
            if dkey in seen_dedup:
                continue
            seen_dedup.add(dkey)
            if d_iso == today_iso:
                today_holidays.append({
                    "title": title_loc,
                    "date_iso": d_iso,
                    "is_holiday": bool(ev.get("is_holiday", False)),
                    "days_until": 0,
                    "source_icon": src_icon,
                    "source_name": src_name,
                    "source_id": src_id,
                })
            elif d_iso > today_iso:
                try:
                    ed = date.fromisoformat(d_iso)
                    if ed <= limit_date:
                        upcoming_holidays.append({
                            "title": title_loc,
                            "date_iso": d_iso,
                            "is_holiday": bool(ev.get("is_holiday", False)),
                            "days_until": (ed - today_date).days,
                            "source_icon": src_icon,
                            "source_name": src_name,
                            "source_id": src_id,
                        })
                except Exception:
                    pass

    for cc in enabled_builtins:
        meta = COUNTRY_HOLIDAY_CATALOG.get(cc)
        if not meta:
            continue
        s_name = meta["name_native"] if ui_lang == "fa" else (meta["name_en"] if ui_lang == "en" else meta["name_native"])
        try:
            evs = _load_builtin_observance_events(cc, today_date, ui_lang, refresh)
            _collect(evs, meta["flag"], s_name, cc)
        except Exception:
            pass

    for crow in enabled_custom_rows:
        try:
            evs = _load_custom_observance_events(crow, ui_lang, refresh)
            _collect(evs, crow["icon"] or "📅", crow["name"], f"custom:{crow['id']}")
        except Exception:
            pass

    upcoming_holidays.sort(key=lambda x: (x["date_iso"], x["title"]))

    if enabled_builtins:
        first_meta = COUNTRY_HOLIDAY_CATALOG[enabled_builtins[0]]
        primary_flag = first_meta["flag"]
        primary_code = enabled_builtins[0]
        primary_name = first_meta["name_native"] if ui_lang == "fa" else first_meta["name_en"]
    else:
        primary_flag = enabled_custom_rows[0]["icon"] or "📅"
        primary_code = f"custom:{enabled_custom_rows[0]['id']}"
        primary_name = enabled_custom_rows[0]["name"]

    total_active = len(enabled_builtins) + len(enabled_custom_rows)
    if total_active > 1:
        header_name = f"{primary_name} (+{total_active - 1})"
    else:
        header_name = primary_name

    return {
        "ok": True,
        "enabled": True,
        "selected_setting": saved_cc,
        "country_code": primary_code,
        "country_flag": primary_flag,
        "country_name": header_name,
        "enabled_builtins": enabled_builtins,
        "custom_calendars": custom_cals_out,
        "today_iso": today_iso,
        "today_holidays": today_holidays,
        "upcoming_holidays": upcoming_holidays[:24],
        "countries": countries_catalog,
    }


@app.get("/api/calendar/events")
def get_calendar_overview(days: int = 60):
    local_tz = datetime.now().astimezone().tzinfo
    now_local = datetime.now(local_tz)
    now_ts = int(now_local.timestamp())
    today_start = datetime.combine(now_local.date(), dt_time(0, 0), tzinfo=local_tz)
    today_end = today_start + timedelta(days=1)
    tomorrow_end = today_start + timedelta(days=2)
    win_end = today_start + timedelta(days=max(1, min(120, days)))

    conn = get_db()
    # Ensure every Google OAuth account has a corresponding calendar_feeds row so user can toggle it immediately!
    oauth_accs = conn.execute(
        "SELECT id, name, email, color FROM accounts WHERE auth_type = 'google_oauth' ORDER BY id ASC"
    ).fetchall()
    for oa in oauth_accs:
        f_url = f"google-oauth://{oa['email']}"
        conn.execute(
            "INSERT OR IGNORE INTO calendar_feeds (name, url, color, enabled, last_sync) VALUES (?, ?, ?, 1, 0)",
            (f"{oa['name']} ({oa['email']})", f_url, oa["color"] or "#2563eb"),
        )
    conn.commit()

    local_enabled = get_setting(conn, "local_calendar_enabled", "1") == "1"
    feeds = [dict(r) for r in conn.execute("SELECT * FROM calendar_feeds ORDER BY id ASC").fetchall()]
    for fd in feeds:
        fd["enabled"] = bool(fd.get("enabled", 1))
        fd["is_google"] = (fd.get("url") or "").startswith("google-oauth://")

    oauth_accounts_list = [dict(r) for r in oauth_accs]

    rows = conn.execute(
        """
        SELECT ce.*, COALESCE(cf.name, '') AS feed_name, COALESCE(cf.color, '#2563eb') AS feed_color,
               COALESCE(cf.url, '') AS feed_url, COALESCE(cf.enabled, 1) AS feed_enabled
        FROM calendar_events ce
        LEFT JOIN calendar_feeds cf ON cf.id = ce.feed_id
        WHERE ce.end_ts >= ? AND ce.start_ts <= ?
        ORDER BY ce.start_ts ASC
        LIMIT 500
        """,
        (int((today_start - timedelta(days=90)).timestamp()), int((today_start + timedelta(days=180)).timestamp())),
    ).fetchall()
    conn.close()

    today_start_ts = int(today_start.timestamp())
    today_end_ts = int(today_end.timestamp())
    tomorrow_end_ts = int(tomorrow_end.timestamp())

    events = []
    upcoming_today = []
    next_event = None

    for r in rows:
        d = dict(r)
        # Filter by user's selected visible calendars!
        if d["is_local"]:
            if not local_enabled:
                continue
        else:
            if not d.get("feed_enabled", 1):
                continue

        s_dt = datetime.fromtimestamp(d["start_ts"], tz=local_tz)
        e_dt = datetime.fromtimestamp(d["end_ts"], tz=local_tz)
        d["date_iso"] = s_dt.strftime("%Y-%m-%d")
        d["time_str"] = "" if d["all_day"] else s_dt.strftime("%H:%M")
        d["end_time_str"] = "" if d["all_day"] else e_dt.strftime("%H:%M")
        d["is_today"] = (d["start_ts"] < today_end_ts and d["end_ts"] > today_start_ts)
        d["is_tomorrow"] = (today_end_ts <= d["start_ts"] < tomorrow_end_ts)
        d["is_ongoing"] = (d["start_ts"] <= now_ts < d["end_ts"])
        d["is_past_today"] = (not d["all_day"]) and (d["end_ts"] <= now_ts)
        d["is_google"] = (d.get("feed_url") or "").startswith("google-oauth://")
        d["can_delete"] = True
        events.append(d)

        if d["is_today"] and not d["is_past_today"]:
            upcoming_today.append(d)
        if next_event is None and (d["end_ts"] > now_ts or d["is_today"]) and not d["is_past_today"]:
            next_event = d

    return {
        "ok": True,
        "feeds": feeds,
        "local_enabled": local_enabled,
        "google_accounts": oauth_accounts_list,
        "events": events,
        "today_events": upcoming_today,
        "today_count": len(upcoming_today),
        "next_event": upcoming_today[0] if upcoming_today else next_event,
        "has_today": len(upcoming_today) > 0,
    }


def _build_google_calendar_template_url(title: str, s_dt: datetime, e_dt: datetime, all_day: int, location: str = "", description: str = "") -> str:
    if all_day:
        dates_param = f"{s_dt.strftime('%Y%m%d')}/{e_dt.strftime('%Y%m%d')}"
    else:
        s_utc = s_dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        e_utc = e_dt.astimezone(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        dates_param = f"{s_utc}/{e_utc}"
    params = {"action": "TEMPLATE", "text": title, "dates": dates_param}
    if location:
        params["location"] = location
    if description:
        params["details"] = description
    return "https://calendar.google.com/calendar/render?" + urllib.parse.urlencode(params)


def _ics_escape(val: str) -> str:
    return (val or "").replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _send_calendar_invite_via_gmail_smtp(
    uid_str: str,
    title: str,
    s_dt: datetime,
    e_dt: datetime,
    all_day: int,
    location: str = "",
    description: str = "",
) -> Tuple[bool, str]:
    """
    Zero-OAuth / Zero-JSON way to add a Peyk event to Google Calendar:
    Sends an RFC 5545 `text/calendar; method=REQUEST` `.ics` invitation via the user's
    connected Gmail App Password SMTP to their own Gmail address so Gmail automatically
    adds it to Google Calendar.
    """
    conn = get_db()
    try:
        g_acc = conn.execute(
            "SELECT * FROM accounts WHERE is_gmail = 1 ORDER BY COALESCE(sort_order, 0) ASC, id ASC LIMIT 1"
        ).fetchone()
    finally:
        conn.close()
    if not g_acc:
        return False, "هیچ اکانت جیمیلی برای ارسال دعوت‌نامه به گوگل کلندر متصل نیست."

    now_utc = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    if all_day:
        dtstart_line = f"DTSTART;VALUE=DATE:{s_dt.strftime('%Y%m%d')}"
        dtend_line = f"DTEND;VALUE=DATE:{e_dt.strftime('%Y%m%d')}"
    else:
        dtstart_line = f"DTSTART:{s_dt.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"
        dtend_line = f"DTEND:{e_dt.astimezone(timezone.utc).strftime('%Y%m%dT%H%M%SZ')}"

    email_addr = g_acc["email"].strip()
    ics_lines = [
        "BEGIN:VCALENDAR",
        "PRODID:-//Peyk Mail//Calendar 1.0//EN",
        "VERSION:2.0",
        "CALSCALE:GREGORIAN",
        "METHOD:REQUEST",
        "BEGIN:VEVENT",
        f"UID:{uid_str}@peyk.local",
        f"DTSTAMP:{now_utc}",
        dtstart_line,
        dtend_line,
        f"SUMMARY:{_ics_escape(title)}",
        f"ORGANIZER;CN=Peyk Calendar:mailto:{email_addr}",
        f"ATTENDEE;CN={_ics_escape(g_acc['name'] or email_addr)};RSVP=FALSE;PARTSTAT=ACCEPTED:mailto:{email_addr}",
        "STATUS:CONFIRMED",
        "SEQUENCE:0",
    ]
    if location:
        ics_lines.append(f"LOCATION:{_ics_escape(location)}")
    if description:
        ics_lines.append(f"DESCRIPTION:{_ics_escape(description)}")
    ics_lines.extend(["END:VEVENT", "END:VCALENDAR"])
    ics_payload = "\r\n".join(ics_lines) + "\r\n"

    msg = EmailMessage()
    msg["From"] = f"Peyk Calendar <{email_addr}>"
    msg["To"] = email_addr
    msg["Subject"] = f"📅 {title}"
    msg.set_content(f"{title}\n{location}\n{description}".strip())
    msg.add_alternative(ics_payload, subtype="calendar", params={"method": "REQUEST"})
    msg.add_attachment(
        ics_payload.encode("utf-8"),
        maintype="application",
        subtype="ics",
        filename="invite.ics",
    )

    try:
        ignore_ssl = bool(g_acc["ignore_ssl"]) if "ignore_ssl" in g_acc.keys() else False
        ctx = make_ssl_context(ignore_ssl)
        port = int(g_acc["smtp_port"])
        if port == 465:
            with smtplib.SMTP_SSL(g_acc["smtp_host"], port, context=ctx, timeout=20) as server:
                server.login(email_addr, g_acc["password"])
                server.send_message(msg)
        else:
            with smtplib.SMTP(g_acc["smtp_host"], port, timeout=20) as server:
                server.ehlo()
                server.starttls(context=ctx)
                server.ehlo()
                server.login(email_addr, g_acc["password"])
                server.send_message(msg)
        return True, email_addr
    except Exception as exc:
        return False, str(exc)


@app.post("/api/calendar/events")
def create_calendar_event(req: CalendarEventCreate):
    title = (req.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="عنوان رویداد را وارد کنید.")
    local_tz = datetime.now().astimezone().tzinfo
    try:
        base_d = datetime.strptime(req.date_str.strip(), "%Y-%m-%d").date()
    except Exception:
        raise HTTPException(status_code=400, detail="فرمت تاریخ نامعتبر است.")

    all_day = 0
    if not (req.start_time or "").strip():
        all_day = 1
        s_dt = datetime.combine(base_d, dt_time(0, 0), tzinfo=local_tz)
        e_dt = s_dt + timedelta(days=1)
    else:
        try:
            sh, sm = map(int, req.start_time.strip().split(":")[:2])
            s_dt = datetime.combine(base_d, dt_time(sh, sm), tzinfo=local_tz)
        except Exception:
            raise HTTPException(status_code=400, detail="فرمت ساعت شروع نامعتبر است.")
        if (req.end_time or "").strip():
            try:
                eh, em = map(int, req.end_time.strip().split(":")[:2])
                e_dt = datetime.combine(base_d, dt_time(eh, em), tzinfo=local_tz)
                if e_dt <= s_dt:
                    e_dt = s_dt + timedelta(hours=1)
            except Exception:
                e_dt = s_dt + timedelta(hours=1)
        else:
            e_dt = s_dt + timedelta(hours=1)

    loc_str = (req.location or "").strip()
    desc_str = (req.description or "").strip()

    # If user picked a Google OAuth account, push directly to Google Calendar API!
    if req.target_account_id:
        conn = get_db()
        acc = conn.execute(
            "SELECT * FROM accounts WHERE id = ? AND auth_type = 'google_oauth'",
            (req.target_account_id,),
        ).fetchone()
        conn.close()
        if not acc:
            raise HTTPException(status_code=404, detail="اکانت گوگل انتخاب‌شده یافت نشد.")

        try:
            token = refresh_google_access_token(acc["id"])
            g_body: Dict[str, Any] = {"summary": title}
            if loc_str:
                g_body["location"] = loc_str
            if desc_str:
                g_body["description"] = desc_str
            if all_day:
                g_body["start"] = {"date": s_dt.strftime("%Y-%m-%d")}
                g_body["end"] = {"date": e_dt.strftime("%Y-%m-%d")}
            else:
                g_body["start"] = {"dateTime": s_dt.isoformat()}
                g_body["end"] = {"dateTime": e_dt.isoformat()}

            g_req = urllib.request.Request(
                "https://www.googleapis.com/calendar/v3/calendars/primary/events",
                data=json.dumps(g_body).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "User-Agent": "Peyk/1.0",
                },
                method="POST",
            )
            with urllib.request.urlopen(g_req, timeout=20) as g_resp:
                created = json.loads(g_resp.read().decode("utf-8", errors="replace"))
            g_event_id = created.get("id") or f"gcal-{int(time.time()*1000)}"
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise HTTPException(
                    status_code=403,
                    detail="برای ثبت/حذف رویداد در گوگل کلندر، یک بار دیگر از پنجره افزودن اکانت با گوگل وارد شوید تا مجوز ویرایش تقویم ثبت شود.",
                )
            raise HTTPException(status_code=502, detail=f"خطا در ثبت رویداد در گوگل کلندر (کد {exc.code})")
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"خطا در ثبت رویداد در گوگل کلندر: {exc}")

        conn = get_db()
        feed_url = f"google-oauth://{acc['email']}"
        feed = conn.execute("SELECT id FROM calendar_feeds WHERE url = ?", (feed_url,)).fetchone()
        if not feed:
            cur_f = conn.execute(
                "INSERT INTO calendar_feeds (name, url, color, enabled, last_sync) VALUES (?, ?, ?, 1, ?)",
                (f"{acc['name']} ({acc['email']})", feed_url, acc["color"] or "#2563eb", int(time.time())),
            )
            feed_id = cur_f.lastrowid
        else:
            feed_id = feed["id"]
        cur = conn.execute(
            """
            INSERT INTO calendar_events (feed_id, uid, title, start_ts, end_ts, all_day, location, description, is_local)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0)
            """,
            (feed_id, g_event_id, title, int(s_dt.timestamp()), int(e_dt.timestamp()), all_day, loc_str, desc_str),
        )
        ev_id = cur.lastrowid
        conn.commit()
        conn.close()
        broadcast_sse_event("calendar_update", {"event_id": ev_id, "synced_google": True})
        return {"ok": True, "id": ev_id, "synced_google": True}

    # Local calendar event (plus optional RFC 5545 .ics invite to Gmail for Google Calendar!)
    local_uid = f"local-{int(time.time()*1000)}"
    conn = get_db()
    cur = conn.execute(
        """
        INSERT INTO calendar_events (feed_id, uid, title, start_ts, end_ts, all_day, location, description, is_local, remind_minutes, reminded)
        VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, 1, ?, 0)
        """,
        (
            local_uid,
            title,
            int(s_dt.timestamp()),
            int(e_dt.timestamp()),
            all_day,
            loc_str,
            desc_str,
            int(req.remind_minutes),
        ),
    )
    ev_id = cur.lastrowid
    conn.commit()
    conn.close()

    gcal_url = _build_google_calendar_template_url(title, s_dt, e_dt, all_day, loc_str, desc_str)
    invite_sent = False
    invite_err = ""
    if req.send_google_invite:
        invite_sent, info_msg = _send_calendar_invite_via_gmail_smtp(
            local_uid, title, s_dt, e_dt, all_day, loc_str, desc_str
        )
        if not invite_sent:
            invite_err = info_msg

    broadcast_sse_event("calendar_update", {"event_id": ev_id})
    return {
        "ok": True,
        "id": ev_id,
        "synced_google": False,
        "google_invite_sent": invite_sent,
        "google_invite_error": invite_err,
        "google_calendar_url": gcal_url,
    }


@app.put("/api/calendar/events/{event_id}")
def update_calendar_event(event_id: int, req: CalendarEventCreate):
    title = (req.title or "").strip()
    if not title:
        raise HTTPException(status_code=400, detail="عنوان رویداد را وارد کنید.")
    local_tz = datetime.now().astimezone().tzinfo
    try:
        base_d = datetime.strptime(req.date_str.strip(), "%Y-%m-%d").date()
    except Exception:
        raise HTTPException(status_code=400, detail="فرمت تاریخ نامعتبر است.")

    all_day = 0
    if not (req.start_time or "").strip():
        all_day = 1
        s_dt = datetime.combine(base_d, dt_time(0, 0), tzinfo=local_tz)
        e_dt = s_dt + timedelta(days=1)
    else:
        try:
            sh, sm = map(int, req.start_time.strip().split(":")[:2])
            s_dt = datetime.combine(base_d, dt_time(sh, sm), tzinfo=local_tz)
        except Exception:
            raise HTTPException(status_code=400, detail="فرمت ساعت شروع نامعتبر است.")
        if (req.end_time or "").strip():
            try:
                eh, em = map(int, req.end_time.strip().split(":")[:2])
                e_dt = datetime.combine(base_d, dt_time(eh, em), tzinfo=local_tz)
                if e_dt <= s_dt:
                    e_dt = s_dt + timedelta(hours=1)
            except Exception:
                e_dt = s_dt + timedelta(hours=1)
        else:
            e_dt = s_dt + timedelta(hours=1)

    loc_str = (req.location or "").strip()
    desc_str = (req.description or "").strip()

    conn = get_db()
    row = conn.execute(
        """
        SELECT ce.*, COALESCE(cf.url, '') AS feed_url
        FROM calendar_events ce
        LEFT JOIN calendar_feeds cf ON cf.id = ce.feed_id
        WHERE ce.id = ?
        """,
        (event_id,),
    ).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="رویداد یافت نشد.")

    feed_url = row["feed_url"] or ""

    if not row["is_local"] and feed_url.startswith("google-oauth://"):
        acc_email = feed_url[len("google-oauth://") :].strip()
        acc = conn.execute(
            "SELECT * FROM accounts WHERE email = ? AND auth_type = 'google_oauth'",
            (acc_email,),
        ).fetchone()
        conn.close()
        if not acc:
            raise HTTPException(status_code=400, detail="اکانت گوگل مرتبط با این رویداد یافت نشد.")

        raw_uid = (row["uid"] or "").strip()
        g_body: Dict[str, Any] = {
            "summary": title,
            "location": loc_str,
            "description": desc_str,
        }
        if all_day:
            g_body["start"] = {"date": s_dt.strftime("%Y-%m-%d"), "dateTime": None}
            g_body["end"] = {"date": e_dt.strftime("%Y-%m-%d"), "dateTime": None}
        else:
            g_body["start"] = {"dateTime": s_dt.isoformat(), "date": None}
            g_body["end"] = {"dateTime": e_dt.isoformat(), "date": None}

        try:
            token = refresh_google_access_token(acc["id"])
            upd_url = f"https://www.googleapis.com/calendar/v3/calendars/primary/events/{urllib.parse.quote(raw_uid, safe='')}"
            g_req = urllib.request.Request(
                upd_url,
                data=json.dumps(g_body).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "User-Agent": "Peyk/1.0",
                },
                method="PATCH",
            )
            with urllib.request.urlopen(g_req, timeout=20) as g_resp:
                g_resp.read()
        except urllib.error.HTTPError as exc:
            if exc.code in (401, 403):
                raise HTTPException(
                    status_code=403,
                    detail="برای ویرایش رویداد در گوگل کلندر، یک بار دیگر از پنجره افزودن اکانت با گوگل وارد شوید تا مجوز ویرایش تقویم ثبت شود.",
                )
            raise HTTPException(status_code=502, detail=f"خطا در ویرایش رویداد در گوگل کلندر (کد {exc.code})")
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"خطا در ارتباط با گوگل کلندر: {exc}")

        conn = get_db()
        conn.execute(
            """
            UPDATE calendar_events
            SET title = ?, start_ts = ?, end_ts = ?, all_day = ?, location = ?, description = ?, remind_minutes = ?, reminded = 0
            WHERE id = ?
            """,
            (title, int(s_dt.timestamp()), int(e_dt.timestamp()), all_day, loc_str, desc_str, int(req.remind_minutes), event_id),
        )
        conn.commit()
        conn.close()
        broadcast_sse_event("calendar_update", {"event_id": event_id, "synced_google": True})
        return {"ok": True, "id": event_id, "synced_google": True}

    if not row["is_local"]:
        conn.close()
        raise HTTPException(status_code=400, detail="تقویم‌های لینک iCal فقط‌خواندنی هستند؛ برای ویرایش مستقیم از اتصال گوگل (JSON) استفاده کنید.")

    conn.execute(
        """
        UPDATE calendar_events
        SET title = ?, start_ts = ?, end_ts = ?, all_day = ?, location = ?, description = ?, remind_minutes = ?, reminded = 0
        WHERE id = ?
        """,
        (title, int(s_dt.timestamp()), int(e_dt.timestamp()), all_day, loc_str, desc_str, int(req.remind_minutes), event_id),
    )
    conn.commit()
    conn.close()
    broadcast_sse_event("calendar_update", {"event_id": event_id, "synced_google": False})
    return {"ok": True, "id": event_id, "synced_google": False}


@app.delete("/api/calendar/events/{event_id}")
def delete_calendar_event(event_id: int):
    conn = get_db()
    row = conn.execute(
        """
        SELECT ce.*, COALESCE(cf.url, '') AS feed_url
        FROM calendar_events ce
        LEFT JOIN calendar_feeds cf ON cf.id = ce.feed_id
        WHERE ce.id = ?
        """,
        (event_id,),
    ).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="رویداد یافت نشد.")

    feed_url = row["feed_url"] or ""
    synced_google = False

    if not row["is_local"] and feed_url.startswith("google-oauth://"):
        acc_email = feed_url[len("google-oauth://") :].strip()
        acc = conn.execute(
            "SELECT * FROM accounts WHERE email = ? AND auth_type = 'google_oauth'",
            (acc_email,),
        ).fetchone()
        conn.close()
        if not acc:
            raise HTTPException(status_code=400, detail="اکانت گوگل مرتبط با این رویداد یافت نشد.")

        raw_uid = (row["uid"] or "").strip()
        try:
            token = refresh_google_access_token(acc["id"])
            del_url = f"https://www.googleapis.com/calendar/v3/calendars/primary/events/{urllib.parse.quote(raw_uid, safe='')}"
            g_req = urllib.request.Request(
                del_url,
                headers={"Authorization": f"Bearer {token}", "User-Agent": "Peyk/1.0"},
                method="DELETE",
            )
            with urllib.request.urlopen(g_req, timeout=20):
                pass
            synced_google = True
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 410):
                # Already deleted on Google Calendar
                synced_google = True
            elif exc.code in (401, 403):
                raise HTTPException(
                    status_code=403,
                    detail="برای حذف رویداد از گوگل کلندر، یک بار دیگر از پنجره افزودن اکانت با گوگل وارد شوید تا مجوز ویرایش تقویم ثبت شود.",
                )
            else:
                raise HTTPException(status_code=502, detail=f"خطا در حذف از گوگل کلندر (کد {exc.code})")
        except Exception as exc:
            raise HTTPException(status_code=502, detail=f"خطا در ارتباط با گوگل کلندر: {exc}")

        conn = get_db()
        conn.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
        conn.commit()
        conn.close()
        broadcast_sse_event("calendar_update", {"deleted": event_id, "synced_google": True})
        return {"ok": True, "synced_google": synced_google}

    # Local or iCal (.ics) event: delete locally & remember hidden UID for iCal feeds so sync won't restore it
    is_ical = (not row["is_local"]) and bool(row["feed_id"]) and bool(row["uid"])
    if is_ical:
        conn.execute(
            "INSERT OR IGNORE INTO calendar_hidden_uids (feed_id, uid) VALUES (?, ?)",
            (row["feed_id"], row["uid"]),
        )
    conn.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
    conn.commit()
    conn.close()
    broadcast_sse_event("calendar_update", {"deleted": event_id})
    return {"ok": True, "synced_google": False, "is_ical": is_ical}


@app.patch("/api/calendar/feeds/{feed_id}")
def toggle_calendar_feed(feed_id: int, req: CalendarFeedToggleRequest):
    conn = get_db()
    cur = conn.execute(
        "UPDATE calendar_feeds SET enabled = ? WHERE id = ?",
        (1 if req.enabled else 0, feed_id),
    )
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="تقویم یافت نشد.")
    broadcast_sse_event("calendar_update", {"feed_id": feed_id, "enabled": req.enabled})
    return {"ok": True, "enabled": req.enabled}


@app.post("/api/calendar/feeds")
def add_calendar_feed(req: CalendarFeedCreate):
    url = (req.url or "").strip()
    name = (req.name or "").strip() or "تقویم من"
    if not url or not (url.startswith("http://") or url.startswith("https://") or url.startswith("webcal://")):
        raise HTTPException(status_code=400, detail="لینک iCal (.ics) معتبر وارد کنید.")
    conn = get_db()
    try:
        cur = conn.execute(
            "INSERT INTO calendar_feeds (name, url, color, enabled, last_sync) VALUES (?, ?, ?, 1, 0)",
            (name, url, req.color or "#2563eb"),
        )
        feed_id = cur.lastrowid
        conn.commit()
    except sqlite3.IntegrityError:
        conn.close()
        raise HTTPException(status_code=409, detail="این تقویم قبلاً اضافه شده است.")
    finally:
        try:
            conn.close()
        except Exception:
            pass

    res = sync_calendar_feed(feed_id)
    if not res.get("ok"):
        conn = get_db()
        conn.execute("DELETE FROM calendar_feeds WHERE id = ?", (feed_id,))
        conn.commit()
        conn.close()
        raise HTTPException(status_code=400, detail=res.get("error", "خطا در خواندن تقویم"))
    return {"ok": True, "id": feed_id, "count": res.get("count", 0)}


@app.delete("/api/calendar/feeds/{feed_id}")
def delete_calendar_feed(feed_id: int):
    conn = get_db()
    cur = conn.execute("DELETE FROM calendar_feeds WHERE id = ?", (feed_id,))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="تقویم یافت نشد.")
    broadcast_sse_event("calendar_update", {"deleted_feed": feed_id})
    return {"ok": True}


@app.post("/api/calendar/sync")
def manual_calendar_sync():
    results = sync_all_calendar_feeds()
    return {"ok": True, "results": results}


def compute_email_chat_key(row: Any) -> str:
    """
    Stable key for persisting AI chat per email across folders (inbox/archive/starred)
    and across IMAP re-syncs even if SQLite email rowid changes.
    """
    acc_id = row["account_id"]
    mid = (row["message_id"] or "").strip() if "message_id" in row.keys() else ""
    if mid:
        return f"mid:{acc_id}:{mid}"
    uid = (row["uid"] or "").strip() if "uid" in row.keys() else ""
    if uid:
        return f"uid:{acc_id}:{uid}"
    return f"id:{row['id']}"


def load_email_ai_chat(conn: sqlite3.Connection, row: Any) -> List[Dict[str, Any]]:
    chat_key = compute_email_chat_key(row)
    c_row = conn.execute(
        "SELECT messages_json FROM email_ai_chats WHERE chat_key = ?",
        (chat_key,),
    ).fetchone()
    if not c_row:
        return []
    raw_list = _safe_json_list(c_row["messages_json"])
    return [m for m in raw_list if isinstance(m, dict)]


def save_email_ai_chat(conn: sqlite3.Connection, row: Any, messages: List[Dict[str, Any]]) -> None:
    chat_key = compute_email_chat_key(row)
    mid = (row["message_id"] or "").strip() if "message_id" in row.keys() else ""
    conn.execute(
        """
        INSERT INTO email_ai_chats (chat_key, account_id, email_id, message_id, messages_json, updated_at)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(chat_key) DO UPDATE SET
            email_id = excluded.email_id,
            messages_json = excluded.messages_json,
            updated_at = excluded.updated_at
        """,
        (
            chat_key,
            int(row["account_id"]),
            int(row["id"]),
            mid,
            json.dumps(messages[-60:], ensure_ascii=False),
            int(time.time()),
        ),
    )


def clear_email_ai_chat(conn: sqlite3.Connection, row: Any) -> None:
    chat_key = compute_email_chat_key(row)
    conn.execute("DELETE FROM email_ai_chats WHERE chat_key = ?", (chat_key,))


def _parse_email_chat_response(raw_text: str, default_reply_subject: str) -> Tuple[str, Optional[Dict[str, str]]]:
    """
    Parses the AI assistant's JSON response {"answer": "...", "reply_draft": null | {"subject": "...", "body": "..."}}.
    Gracefully falls back to plain text if the model returned non-JSON prose.
    """
    obj = _extract_json_obj(raw_text)
    if obj and ("answer" in obj or "reply_draft" in obj):
        answer = str(obj.get("answer") or "").strip()
        rd = obj.get("reply_draft")
        reply_draft: Optional[Dict[str, str]] = None
        if isinstance(rd, dict) and str(rd.get("body") or "").strip():
            rd_body = str(rd.get("body") or "").strip()
            rd_subj = str(rd.get("subject") or "").strip() or default_reply_subject
            is_rtl = is_persian_email(rd_subj, rd_body)
            reply_draft = {
                "subject": rd_subj,
                "body": rd_body,
                "body_html": "<br>".join(html_mod.escape(line) for line in rd_body.splitlines()),
                "dir": "rtl" if is_rtl else "ltr",
            }
        if not answer and reply_draft:
            answer = "پیش‌نویس پاسخ آماده شد:"
        return answer or raw_text.strip(), reply_draft

    clean = re.sub(r"^```[a-zA-Z]*\s*", "", (raw_text or "").strip())
    clean = re.sub(r"\s*```$", "", clean).strip()
    return clean, None


def load_email_ai_suggestion(conn: sqlite3.Connection, row: Any) -> Optional[Dict[str, Any]]:
    chat_key = compute_email_chat_key(row)
    s_row = conn.execute(
        "SELECT suggestion_json FROM email_ai_suggestions WHERE chat_key = ?",
        (chat_key,),
    ).fetchone()
    if not s_row or not s_row["suggestion_json"]:
        return None
    try:
        obj = json.loads(s_row["suggestion_json"])
        if isinstance(obj, dict) and str(obj.get("body") or "").strip():
            return obj
    except Exception:
        pass
    return None


def save_email_ai_suggestion(conn: sqlite3.Connection, row: Any, suggestion: Dict[str, Any]) -> None:
    chat_key = compute_email_chat_key(row)
    conn.execute(
        """
        INSERT INTO email_ai_suggestions (chat_key, account_id, email_id, suggestion_json, updated_at)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT(chat_key) DO UPDATE SET
            email_id = excluded.email_id,
            suggestion_json = excluded.suggestion_json,
            updated_at = excluded.updated_at
        """,
        (
            chat_key,
            int(row["account_id"]),
            int(row["id"]),
            json.dumps(suggestion, ensure_ascii=False),
            int(time.time()),
        ),
    )


def _parse_suggested_reply_output(raw_text: str, default_subject: str) -> Dict[str, Any]:
    obj = _extract_json_obj(raw_text)
    subj = str(obj.get("subject") or "").strip() or default_subject
    body = str(obj.get("body") or "").strip()
    if not body:
        subj, body = _parse_subject_body_output(raw_text, default_subject)
    is_rtl = is_persian_email(subj, body)
    options_clean: List[Dict[str, str]] = []
    raw_opts = obj.get("quick_options")
    if isinstance(raw_opts, list):
        for item in raw_opts[:3]:
            if not isinstance(item, dict):
                continue
            lbl = str(item.get("label") or "").strip()[:48]
            o_body = str(item.get("body") or "").strip()
            o_subj = str(item.get("subject") or "").strip() or subj
            if lbl and o_body:
                o_rtl = is_persian_email(o_subj, o_body)
                options_clean.append({
                    "label": lbl,
                    "subject": o_subj,
                    "body": o_body,
                    "body_html": "<br>".join(html_mod.escape(line) for line in o_body.splitlines()),
                    "dir": "rtl" if o_rtl else "ltr",
                })
    return {
        "subject": subj,
        "body": body,
        "body_html": "<br>".join(html_mod.escape(line) for line in body.splitlines()),
        "dir": "rtl" if is_rtl else "ltr",
        "quick_options": options_clean,
    }


NO_REPLY_LOCAL_RX = re.compile(
    r"^(?:no[-_.]?reply|donotreply|do[-_.]?not[-_.]?reply|mailer[-_.]?daemon|postmaster|"
    r"bounces?|notifications?|notify|alerts?|newsletters?|digest|updates?|automated|"
    r"auto[-_.]?reply|autoreply|autoresponder|daemon|security|verify|verification|"
    r"billing|receipts?|invoices?|promotions?|promo|marketing|offers?|deals?|news|"
    r"accounts?[-_.]?noreply|calendar[-_.]?notification|drive[-_.]?shares[-_.]?noreply|"
    r"comments[-_.]?noreply|messages[-_.]?noreply|jobs[-_.]?noreply|jobalerts[-_.]?noreply|"
    r"otp|auth|signin|login|account[-_.]?security|account[-_.]?update|privacy|legal|"
    r"announcements?|broadcast|unsubscribe|robot|bot|googlecommunityteam|sc[-_.]?noreply)$",
    re.I,
)
NO_REPLY_SUBJ_RX = re.compile(
    r"(?:undelivered mail|delivery status notification|mail delivery failed|failure notice|"
    r"returned mail|out of office|automatic reply|auto-?reply|پاسخ خودکار|"
    r"security alert|new sign-?in|sign-?in attempt|verification code|one-?time (?:password|code)|\botp\b|"
    r"confirm your email|verify your email|reset your password|password reset|password changed|"
    r"keep track of your google account|google account data|your google account|critical security alert|"
    r"2-?step verification|two-?factor|privacy policy update|terms of service update|"
    r"کد تایید|کد تأیید|کد ورود|رمز یکبار مصرف|ورود جدید|هشدار امنیتی|تغییر رمز عبور|بازیابی رمز|"
    r"your receipt|order confirmation|payment receipt|payment confirmation|transaction alert|"
    r"shipping confirmation|out for delivery|has been delivered|monthly statement|bank statement|"
    r"رسید پرداخت|تایید پرداخت|تأیید پرداخت|فاکتور خرید|تراکنش بانکی|صورتحساب|کد رهگیری مرسوله|"
    r"weekly digest|daily digest|monthly digest|newsletter|top stories|trending now|recommended for you|"
    r"خبرنامه|تخفیف ویژه|پیشنهاد شگفت‌انگیز)",
    re.I,
)
NO_REPLY_BODY_RX = re.compile(
    r"(?:do not reply to this (?:email|message)|please do not reply|this is an automated (?:email|message)|"
    r"this email was sent automatically|unmonitored email address|replies to this email are not monitored|"
    r"cannot receive replies|این ایمیل به‌صورت خودکار ارسال شده|لطفاً به این ایمیل پاسخ ندهید|پاسخ به این ایمیل بررسی نمی‌شود)",
    re.I,
)
NO_REPLY_DOMAINS = (
    "accounts.google.com",
    "facebookmail.com",
    "mail.instagram.com",
    "notify.twitter.com",
    "bounce.linkedin.com",
    "substack.com",
    "shaparak.ir",
)


def _email_needs_reply(row: Any, body_text: str = "") -> bool:
    folder = (row["folder"] or "").strip().lower()
    if folder in ("sent", "drafts", "spam", "trash"):
        return False

    sender_email = (row["sender_email"] or "").strip().lower()
    account_email = (row["account_email"] or "").strip().lower() if "account_email" in row.keys() else ""
    if sender_email and account_email and sender_email == account_email:
        return False

    subject = (row["subject"] or "").strip()
    sender_name = (row["sender_name"] or "").strip()

    # Academic referee / peer-review invitations always deserve the option to respond
    if is_referee_email(subject, sender_name, sender_email, body_text):
        return True

    if "@" in sender_email:
        local_p, dom_p = sender_email.split("@", 1)
        if NO_REPLY_LOCAL_RX.match(local_p) or "noreply" in local_p or "no-reply" in local_p or "donotreply" in local_p:
            return False
        if any(dom_p == d or dom_p.endswith("." + d) for d in NO_REPLY_DOMAINS):
            return False

    if NO_REPLY_SUBJ_RX.search(subject):
        return False

    sample_body = (body_text or "")[:6000]
    if NO_REPLY_BODY_RX.search(sample_body):
        return False

    # Bulk marketing / newsletter footer heuristic
    low_body = sample_body.lower()
    unsub_hits = sum(
        1 for kw in ("unsubscribe", "manage your email preferences", "email preferences", "view in browser", "لغو اشتراک")
        if kw in low_body
    )
    if unsub_hits >= 2:
        return False

    return True


@app.post("/api/emails/{email_id}/ai-suggest-reply")
def suggest_email_reply_endpoint(email_id: int, req: SuggestReplyRequest):
    """Automatically generates and caches a ready-to-send AI suggested reply + quick options for the opened email."""
    conn = get_db()
    row = conn.execute(
        """
        SELECT e.*, a.name AS account_name, a.email AS account_email
        FROM emails e
        JOIN accounts a ON a.id = e.account_id
        WHERE e.id = ?
        """,
        (email_id,),
    ).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")

    cfg = _get_ai_providers_config(conn)
    if not req.force:
        cached = load_email_ai_suggestion(conn, row)
        if cached:
            want_pid = (req.provider or cfg["active_provider"]).strip().lower()
            want_pname = (cfg["providers"].get(want_pid) or {}).get("name", "").lower()
            cached_pname = str(cached.get("provider") or "").strip().lower()
            # Reuse cache ONLY if it was generated by the currently requested/active provider
            if (not cached_pname) or (not want_pname) or (want_pid in cached_pname) or (want_pname.split(" ")[0] in cached_pname):
                conn.close()
                return {"ok": True, "cached": True, "suggestion": cached}
    ui_lang = get_setting(conn, "ui_lang", "en") or "en"
    conn.close()

    pid = (req.provider or cfg["active_provider"]).strip().lower()
    if pid not in cfg["providers"]:
        pid = cfg["active_provider"]
    pinfo = cfg["providers"][pid]
    api_key = pinfo["api_key"].strip()
    model = (req.model or (cfg["active_model"] if pid == cfg["active_provider"] else pinfo["model"])).strip()

    # If chosen provider has no API key, automatically fall back to ANY configured provider!
    if _provider_needs_key(pid) and not api_key:
        for alt_id, alt_info in cfg["providers"].items():
            if _provider_needs_key(alt_id) and alt_info["api_key"].strip():
                pid = alt_id
                pinfo = alt_info
                api_key = alt_info["api_key"].strip()
                model = alt_info["model"].strip()
                break

    if _provider_needs_key(pid) and not api_key:
        raise HTTPException(status_code=400, detail="AI_NOT_CONFIGURED")

    base_url = pinfo["base_url"].strip()

    if not row["body_loaded"]:
        try:
            fetch_email_body_on_demand(email_id)
        except Exception:
            pass
        conn = get_db()
        row = conn.execute(
            """
            SELECT e.*, a.name AS account_name, a.email AS account_email
            FROM emails e
            JOIN accounts a ON a.id = e.account_id
            WHERE e.id = ?
            """,
            (email_id,),
        ).fetchone()
        conn.close()

    body_text = (row["body_text"] or "").strip()
    if not body_text and row["body_html"]:
        body_text = strip_html(row["body_html"])
    if not req.force and not _email_needs_reply(row, body_text):
        return {"ok": True, "needs_reply": False, "cached": False, "suggestion": None}
    subject = (row["subject"] or "(No Subject)").strip()
    default_reply_subj = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    ui_lang_name = LANG_ENGLISH_NAMES.get(ui_lang, "English")

    sys_prompt = (
        "You are an expert email assistant inside Peyk email client. "
        "Read the incoming email and generate a natural, polite, concise, ready-to-send primary reply "
        "in the EXACT SAME LANGUAGE as the email itself (for example: if the email is in English, reply in English; if in Persian, reply in Persian). "
        f"Also generate 3 short alternative reply options with brief labels in {ui_lang_name} (such as confirming/accepting, asking for clarification/time, or politely declining/acknowledging). "
        "Return ONLY valid JSON with no markdown fences and no extra text:\n"
        '{"subject": "<reply subject>", "body": "<primary complete ready-to-send reply>", '
        '"quick_options": [{"label": "<2-4 word button label>", "subject": "<reply subject>", "body": "<complete ready-to-send alternative reply>"}]}'
    )
    user_prompt = (
        f"My inbox account: {row['account_name']} <{row['account_email']}>\n"
        f"From: {row['sender_name']} <{row['sender_email']}>\n"
        f"Subject: {subject}\n\n"
        f"Email Body:\n{body_text[:7000]}"
    )

    # Strictly use the user's selected provider/model (never silently fall back to another paid provider!)
    try:
        raw_out = call_ai_chat(
            provider=pid,
            api_key=api_key,
            base_url=base_url,
            model=model,
            system_prompt=sys_prompt,
            user_prompt=user_prompt,
            temperature=0.35,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    suggestion = _parse_suggested_reply_output(raw_out, default_reply_subj)
    suggestion["provider"] = pinfo["name"]
    suggestion["model"] = model

    conn = get_db()
    try:
        save_email_ai_suggestion(conn, row, suggestion)
        conn.commit()
    finally:
        conn.close()

    return {"ok": True, "cached": False, "suggestion": suggestion}


@app.get("/api/emails/{email_id}/ai-chat")
def get_email_ai_chat_history(email_id: int):
    conn = get_db()
    try:
        row = conn.execute("SELECT id, account_id, uid, message_id FROM emails WHERE id = ?", (email_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
        msgs = load_email_ai_chat(conn, row)
        return {"ok": True, "messages": msgs}
    finally:
        conn.close()


@app.delete("/api/emails/{email_id}/ai-chat")
def delete_email_ai_chat_history(email_id: int):
    conn = get_db()
    try:
        row = conn.execute("SELECT id, account_id, uid, message_id FROM emails WHERE id = ?", (email_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
        clear_email_ai_chat(conn, row)
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@app.post("/api/emails/{email_id}/ai-chat")
def email_ai_chat_endpoint(email_id: int, req: EmailAIChatRequest):
    """
    Persistent multi-turn conversational AI assistant anchored to a specific open email.
    Saves every conversation turn permanently to SQLite so closing the panel or app NEVER forgets!
    """
    if not req.messages:
        raise HTTPException(status_code=400, detail="لطفاً سوال یا درخواست خود را بنویسید.")

    conn = get_db()
    row = conn.execute(
        """
        SELECT e.*, a.name AS account_name, a.email AS account_email
        FROM emails e
        JOIN accounts a ON a.id = e.account_id
        WHERE e.id = ?
        """,
        (email_id,),
    ).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
    cfg = _get_ai_providers_config(conn)
    ui_lang = get_setting(conn, "ui_lang", "en") or "en"
    saved_msgs = load_email_ai_chat(conn, row)
    conn.close()

    if not row["body_loaded"]:
        try:
            fetch_email_body_on_demand(email_id)
        except Exception:
            pass
        conn = get_db()
        row = conn.execute(
            """
            SELECT e.*, a.name AS account_name, a.email AS account_email
            FROM emails e
            JOIN accounts a ON a.id = e.account_id
            WHERE e.id = ?
            """,
            (email_id,),
        ).fetchone()
        conn.close()

    pid = (req.provider or cfg["active_provider"]).strip().lower()
    if pid not in cfg["providers"]:
        pid = cfg["active_provider"]
    pinfo = cfg["providers"][pid]
    api_key = pinfo["api_key"].strip()
    base_url = pinfo["base_url"].strip()
    model = (req.model or (cfg["active_model"] if pid == cfg["active_provider"] else pinfo["model"])).strip()

    if _provider_needs_key(pid) and not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"کلید API برای {pinfo['name']} وارد نشده است. از تنظیمات (⚙️ ← هوش مصنوعی) کلید را ذخیره کنید.",
        )

    body_text = (row["body_text"] or "").strip()
    if not body_text and row["body_html"]:
        body_text = strip_html(row["body_html"])
    subject = (row["subject"] or "(بدون موضوع)").strip()
    attachments = _safe_json_list(row["attachments_json"])
    att_names = ", ".join(str(a.get("filename") or "") for a in attachments if isinstance(a, dict) and a.get("filename"))
    try:
        date_str = datetime.fromtimestamp(int(row["date_ts"] or 0)).strftime("%Y-%m-%d %H:%M") if row["date_ts"] else ""
    except Exception:
        date_str = ""

    default_reply_subj = subject if subject.lower().startswith("re:") else f"Re: {subject}"
    ui_lang_name = LANG_ENGLISH_NAMES.get(ui_lang, "Persian (Farsi)")

    email_context = (
        f"Account (User's inbox): {row['account_name']} <{row['account_email']}>\n"
        f"From: {row['sender_name']} <{row['sender_email']}>\n"
        f"To: {row['recipients'] or row['account_email']}\n"
        + (f"Cc: {row['cc']}\n" if row["cc"] else "")
        + (f"Date: {date_str}\n" if date_str else "")
        + f"Subject: {subject}\n"
        + (f"Attachments: {att_names}\n" if att_names else "")
        + f"\nEmail Body:\n{body_text[:11000]}"
    )

    system_prompt = (
        "You are a smart, helpful email assistant embedded inside the Peyk email client. "
        "The user is currently viewing the email provided below and is chatting with you about it.\n"
        f"Answer the user's questions clearly, concisely, and accurately in the language the user writes in (default: {ui_lang_name}).\n"
        "You MUST return ONLY a valid JSON object (no markdown fences, no extra text outside JSON) with this exact structure:\n"
        '{"answer": "<your helpful conversational answer or brief note>", '
        '"reply_draft": null OR {"subject": "<reply subject>", "body": "<complete ready-to-send email reply body>"}}\n'
        "RULES:\n"
        "1. If the user asks a question, summary, explanation, or extraction (dates, tasks, meaning), put the full clear answer in `answer` and set `reply_draft` to null.\n"
        "2. If the user asks you to write, draft, revise, shorten, translate, or prepare a reply to this email, put a brief 1-sentence note in `answer` AND put the complete ready-to-send email reply in `reply_draft.body` (and appropriate subject in `reply_draft.subject`). Match the exact language the user requested for the reply (or match the original email's language if the user didn't specify).\n\n"
        "=== CURRENT OPEN EMAIL ===\n"
        f"{email_context}"
    )

    # Build authoritative conversation history from saved SQLite history + latest user message
    latest_user_text = (req.messages[-1].content or "").strip()
    if not latest_user_text:
        raise HTTPException(status_code=400, detail="لطفاً سوال یا درخواست خود را بنویسید.")

    history_for_ai: List[Dict[str, str]] = []
    if saved_msgs:
        for m in saved_msgs[-14:]:
            role = "assistant" if m.get("role") == "assistant" else "user"
            txt = str(m.get("content") or "").strip()
            rd = m.get("replyDraft")
            if isinstance(rd, dict) and rd.get("body"):
                txt = f"{txt}\n\n[Drafted Reply]\nSubject: {rd.get('subject', '')}\n{rd.get('body', '')}"
            if txt:
                history_for_ai.append({"role": role, "content": txt})
        history_for_ai.append({"role": "user", "content": latest_user_text})
    else:
        history_for_ai = [{"role": m.role, "content": m.content} for m in req.messages]

    try:
        raw_reply = call_ai_conversation(
            provider=pid,
            api_key=api_key,
            base_url=base_url,
            model=model,
            system_prompt=system_prompt,
            history_messages=history_for_ai,
            temperature=0.3,
        )
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    answer_text, reply_draft = _parse_email_chat_response(raw_reply, default_reply_subj)

    now_ts = int(time.time())
    updated_msgs = list(saved_msgs)
    updated_msgs.append({"role": "user", "content": latest_user_text, "ts": now_ts})
    updated_msgs.append({
        "role": "assistant",
        "content": answer_text,
        "replyDraft": reply_draft,
        "provider": pinfo["name"],
        "model": model,
        "ts": now_ts,
    })

    conn = get_db()
    try:
        save_email_ai_chat(conn, row, updated_msgs)
        conn.commit()
    finally:
        conn.close()

    return {
        "ok": True,
        "answer": answer_text,
        "reply_draft": reply_draft,
        "messages": updated_msgs,
        "provider": pid,
        "provider_name": pinfo["name"],
        "model": model,
    }


@app.post("/api/emails/{email_id}/translate")
def translate_email_endpoint(email_id: int, req: TranslateRequest):
    conn = get_db()
    row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
    cfg = _get_ai_providers_config(conn)
    ui_lang = get_setting(conn, "ui_lang", "en") or "en"
    conn.close()

    # Dedicated Translation Engine (separate from paid Smart Assistant!)
    tr_setting = (cfg.get("translate_provider") or "google_free").strip().lower()
    if req.provider and req.provider.strip():
        pid = req.provider.strip().lower()
    elif tr_setting == "same_as_assistant":
        pid = cfg["active_provider"]
    else:
        pid = tr_setting

    if pid != "google_free" and pid not in cfg["providers"]:
        pid = "google_free"

    pinfo = cfg["providers"].get(pid) if pid != "google_free" else {"name": "Google Translate (Free)", "api_key": "", "base_url": "", "model": "google-translate"}
    api_key = (pinfo.get("api_key") or "").strip()
    base_url = (pinfo.get("base_url") or "").strip()
    model = (req.model or (cfg["active_model"] if pid == cfg["active_provider"] else pinfo.get("model") or "")).strip()

    target_lang = (req.target_lang or cfg["translate_target"] or "auto").strip().lower()
    if target_lang == "auto" or target_lang not in LANG_ENGLISH_NAMES:
        target_lang = ui_lang if ui_lang in LANG_ENGLISH_NAMES else "fa"

    if not row["body_loaded"]:
        try:
            fetch_email_body_on_demand(email_id)
        except Exception:
            pass
        conn = get_db()
        row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
        conn.close()

    body_text = _clean_email_text_for_translation(row["body_text"] or "", row["body_html"] or "")
    subject = (row["subject"] or "").strip()

    try:
        t_map = json.loads((row["translations_json"] if "translations_json" in row.keys() else "{}") or "{}")
        if not isinstance(t_map, dict):
            t_map = {}
    except Exception:
        t_map = {}

    cached_entry = t_map.get(target_lang) if isinstance(t_map.get(target_lang), dict) else None
    cached_body = (cached_entry.get("body") or "").strip() if cached_entry else ""
    if not req.force and cached_body and not _is_corrupted_translation(cached_body):
        return {
            "ok": True,
            "already_persian": False,
            "cached": True,
            "provider": pid,
            "provider_name": (cached_entry.get("provider") or pinfo["name"]),
            "model": (cached_entry.get("model") or model),
            "target_lang": target_lang,
            "dir": "rtl" if target_lang in ("fa", "ar") else "ltr",
            "translated_subject": _sanitize_translated_text(cached_entry.get("subject") or subject, is_subject=True),
            "translated_body": _sanitize_translated_text(cached_body, is_subject=False),
        }

    if not req.force and target_lang == "fa" and is_persian_email(subject, body_text):
        return {
            "ok": True,
            "already_persian": True,
            "cached": False,
            "provider": pid,
            "model": model,
            "target_lang": target_lang,
            "dir": "rtl",
            "translated_subject": subject,
            "translated_body": "",
        }

    if pid == "google_free":
        try:
            t_subj, t_body, free_engine_name = _translate_email_via_google_free(subject, body_text, target_lang)
            pinfo = {**pinfo, "name": free_engine_name}
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc))
    else:
        if _provider_needs_key(pid) and not api_key:
            raise HTTPException(
                status_code=400,
                detail=f"کلید API برای {pinfo['name']} وارد نشده است. از تنظیمات ← هوش مصنوعی کلید را وارد کنید یا موتور ترجمه را روی «ترجمه رایگان گوگل» یا «Ollama» بگذارید.",
            )
        try:
            t_subj, t_body = call_ai_translate(pid, api_key, base_url, model, subject, body_text, target_lang)
        except Exception as exc:
            raise HTTPException(status_code=502, detail=str(exc))

    t_subj = _sanitize_translated_text(t_subj or subject, is_subject=True)
    t_body = _sanitize_translated_text(t_body, is_subject=False)
    t_map[target_lang] = {"subject": t_subj, "body": t_body, "provider": pinfo["name"], "model": model}
    conn = get_db()
    if target_lang == "fa":
        conn.execute(
            "UPDATE emails SET translated_subject = ?, translated_body = ?, translations_json = ? WHERE id = ?",
            (t_subj, t_body, json.dumps(t_map, ensure_ascii=False), email_id),
        )
    else:
        conn.execute(
            "UPDATE emails SET translations_json = ? WHERE id = ?",
            (json.dumps(t_map, ensure_ascii=False), email_id),
        )
    conn.commit()
    conn.close()

    return {
        "ok": True,
        "already_persian": False,
        "cached": False,
        "provider": pid,
        "provider_name": pinfo["name"],
        "model": model,
        "target_lang": target_lang,
        "dir": "rtl" if target_lang in ("fa", "ar") else "ltr",
        "translated_subject": t_subj,
        "translated_body": t_body,
    }


@app.get("/api/contacts")
def search_contacts(q: str = "", limit: int = 10):
    conn = get_db()
    q_clean = (q or "").strip()

    c_count = conn.execute("SELECT COUNT(*) AS c FROM contacts").fetchone()["c"]
    if c_count == 0:
        rows = conn.execute("SELECT sender_name, sender_email, recipients, cc, date_ts FROM emails ORDER BY date_ts DESC LIMIT 500").fetchall()
        for r in rows:
            if r["sender_email"]:
                upsert_contact(conn, r["sender_email"], r["sender_name"], r["date_ts"])
            extract_and_store_contacts(conn, r["recipients"], r["date_ts"])
            extract_and_store_contacts(conn, r["cc"], r["date_ts"])
        conn.commit()

    if q_clean:
        like = f"%{q_clean}%"
        rows = conn.execute(
            """
            SELECT email, name, frequency
            FROM contacts
            WHERE email LIKE ? OR name LIKE ?
            ORDER BY
                CASE WHEN email LIKE ? THEN 0 WHEN name LIKE ? THEN 1 ELSE 2 END,
                frequency DESC,
                last_seen DESC
            LIMIT ?
            """,
            (like, like, f"{q_clean}%", f"{q_clean}%", limit),
        ).fetchall()
    else:
        rows = conn.execute(
            "SELECT email, name, frequency FROM contacts ORDER BY frequency DESC, last_seen DESC LIMIT ?",
            (limit,),
        ).fetchall()
    conn.close()
    return {"contacts": [dict(r) for r in rows]}


@app.get("/api/accounts")
def list_accounts():
    conn = get_db()
    rows = conn.execute(
        """
        SELECT a.id, a.name, a.email, a.imap_host, a.imap_port, a.smtp_host, a.smtp_port,
               a.color, a.is_gmail, a.last_sync, COALESCE(a.auth_type, 'password') AS auth_type,
               COALESCE(a.ignore_ssl, 0) AS ignore_ssl,
               (SELECT COUNT(*) FROM emails e WHERE e.account_id = a.id AND e.folder = 'inbox' AND e.is_read = 0) AS unread_count
        FROM accounts a
        ORDER BY COALESCE(a.sort_order, 0) ASC, a.id ASC
        """
    ).fetchall()
    conn.close()
    return {"accounts": [dict(r) for r in rows]}


class AccountsReorderRequest(BaseModel):
    account_ids: List[int]


@app.post("/api/accounts/reorder")
def reorder_accounts(req: AccountsReorderRequest):
    ids = [int(x) for x in (req.account_ids or [])]
    conn = get_db()
    try:
        for idx, aid in enumerate(ids):
            conn.execute("UPDATE accounts SET sort_order = ? WHERE id = ?", (idx, aid))
        conn.commit()
    finally:
        conn.close()
    return list_accounts()


@app.post("/api/accounts")
def create_account(payload: AccountCreate):
    clean_password = payload.password.replace(" ", "").strip()
    is_gmail = 1 if ("gmail.com" in payload.imap_host.lower() or payload.email.lower().endswith("@gmail.com")) else 0

    try:
        ctx = make_ssl_context(bool(payload.ignore_ssl))
        imap = imaplib.IMAP4_SSL(payload.imap_host.strip(), int(payload.imap_port), ssl_context=ctx, timeout=15)
        imap.login(payload.email.strip(), clean_password)
        imap.logout()
    except imaplib.IMAP4.error as exc:
        raise HTTPException(
            status_code=400,
            detail=f"احراز هویت ناموفق بود. مطمئن شوید برای جیمیل از رمز برنامه ۱۶ رقمی استفاده می‌کنید و IMAP روشن است. ({exc})",
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"خطا در اتصال به سرور ایمیل: {exc}")

    conn = get_db()
    try:
        cur = conn.execute(
            """
            INSERT INTO accounts (name, email, password, imap_host, imap_port, smtp_host, smtp_port, color, is_gmail, created_at, ignore_ssl)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                payload.name.strip() or payload.email.split("@")[0],
                payload.email.strip(),
                clean_password,
                payload.imap_host.strip(),
                int(payload.imap_port),
                payload.smtp_host.strip(),
                int(payload.smtp_port),
                payload.color,
                is_gmail,
                int(time.time()),
                1 if payload.ignore_ssl else 0,
            ),
        )
        account_id = cur.lastrowid
        conn.commit()
    except sqlite3.IntegrityError:
        raise HTTPException(status_code=409, detail="این آدرس ایمیل قبلاً اضافه شده است.")
    finally:
        conn.close()

    # 1. Instant ~0.5s batch header sync of Inbox so emails appear IMMEDIATELY!
    sync_res = sync_account_folders(account_id, folders=["inbox"], limit=40)

    # 2. Quietly sync secondary folders + full unlimited Archive in background without blocking!
    def _initial_bg(aid: int) -> None:
        sync_account_folders(aid, folders=["sent", "drafts", "starred", "spam", "trash"], limit=50)
        trigger_full_archive_backfill([aid])

    threading.Thread(target=_initial_bg, args=(account_id,), daemon=True).start()
    start_idle_watcher(account_id)

    return {"id": account_id, "sync": sync_res}


@app.patch("/api/accounts/{account_id}")
def update_account(account_id: int, payload: AccountUpdate):
    conn = get_db()
    existing = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if not existing:
        conn.close()
        raise HTTPException(status_code=404, detail="اکانت یافت نشد.")

    new_name = payload.name.strip() if (payload.name is not None and payload.name.strip()) else existing["name"]
    new_color = payload.color.strip() if (payload.color is not None and payload.color.strip()) else existing["color"]
    new_imap_host = payload.imap_host.strip() if (payload.imap_host is not None and payload.imap_host.strip()) else existing["imap_host"]
    new_imap_port = int(payload.imap_port) if payload.imap_port is not None else int(existing["imap_port"])
    new_smtp_host = payload.smtp_host.strip() if (payload.smtp_host is not None and payload.smtp_host.strip()) else existing["smtp_host"]
    new_smtp_port = int(payload.smtp_port) if payload.smtp_port is not None else int(existing["smtp_port"])
    new_password = payload.password.replace(" ", "").strip() if (payload.password is not None and payload.password.strip()) else existing["password"]
    old_ignore_ssl = int(existing["ignore_ssl"]) if "ignore_ssl" in existing.keys() else 0
    new_ignore_ssl = (1 if payload.ignore_ssl else 0) if payload.ignore_ssl is not None else old_ignore_ssl

    if (
        new_password != existing["password"]
        or new_imap_host != existing["imap_host"]
        or new_imap_port != int(existing["imap_port"])
        or new_ignore_ssl != old_ignore_ssl
    ):
        try:
            ctx = make_ssl_context(bool(new_ignore_ssl))
            imap = imaplib.IMAP4_SSL(new_imap_host, new_imap_port, ssl_context=ctx, timeout=15)
            imap.login(existing["email"], new_password)
            imap.logout()
        except Exception as exc:
            conn.close()
            raise HTTPException(status_code=400, detail=f"اتصال با تنظیمات جدید ناموفق بود: {exc}")

    conn.execute(
        """
        UPDATE accounts
        SET name = ?, color = ?, password = ?, imap_host = ?, imap_port = ?, smtp_host = ?, smtp_port = ?, ignore_ssl = ?
        WHERE id = ?
        """,
        (new_name, new_color, new_password, new_imap_host, new_imap_port, new_smtp_host, new_smtp_port, new_ignore_ssl, account_id),
    )
    conn.commit()
    updated = conn.execute(
        "SELECT id, name, email, imap_host, imap_port, smtp_host, smtp_port, color, is_gmail, last_sync FROM accounts WHERE id = ?",
        (account_id,),
    ).fetchone()
    conn.close()
    return {"account": dict(updated)}


@app.delete("/api/accounts/{account_id}")
def delete_account(account_id: int):
    conn = get_db()
    cur = conn.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
    conn.commit()
    conn.close()
    if cur.rowcount == 0:
        raise HTTPException(status_code=404, detail="اکانت یافت نشد.")
    stop_idle_watcher(account_id)
    return {"deleted": True}


@app.post("/api/sync")
def sync_emails(
    account_id: Optional[int] = None,
    folder: str = "inbox",
    label_name: Optional[str] = None,
    limit: int = 40,
):
    conn = get_db()
    if account_id:
        account_ids = [r["id"] for r in conn.execute("SELECT id FROM accounts WHERE id = ?", (account_id,)).fetchall()]
    else:
        account_ids = [r["id"] for r in conn.execute("SELECT id FROM accounts ORDER BY id ASC").fetchall()]
    conn.close()

    if not account_ids:
        return {"results": []}

    if folder == "archive" and not label_name:
        first_limit = 0 if limit == 0 else max(limit, 200)
        results = sync_accounts_parallel(account_ids, folders=["archive"], limit=first_limit)
        if first_limit > 0:
            trigger_full_archive_backfill(account_ids)
        SYNC_STATUS["last_auto_sync"] = int(time.time())
        return {"results": results, "backfilling_archive": True}

    if folder == "all" and not label_name:
        # Phase 1 (FAST ~0.5-1.5s): Sync Inbox in parallel across all accounts and return IMMEDIATELY!
        results = sync_accounts_parallel(account_ids, folders=["inbox"], limit=limit)
        # Phase 2 (Background): Quietly refresh secondary folders without blocking the user!
        trigger_secondary_folders_sync(account_ids, limit=min(limit, 30))
        trigger_full_archive_backfill(account_ids, force=False)
        SYNC_STATUS["last_auto_sync"] = int(time.time())
        return {"results": results, "fast_inbox_first": True}

    results = sync_accounts_parallel(account_ids, folders=[folder], limit=limit, label_name=label_name)
    SYNC_STATUS["last_auto_sync"] = int(time.time())
    return {"results": results}


@app.get("/api/smart/filters")
def list_smart_filters():
    conn = get_db()
    try:
        rows = conn.execute(
            "SELECT * FROM smart_filters ORDER BY is_builtin_referee DESC, id ASC"
        ).fetchall()
        filters = []
        for r in rows:
            d = dict(r)
            d["enabled"] = bool(d.get("enabled", 1))
            d["is_builtin_referee"] = bool(d.get("is_builtin_referee", 0))
            filters.append(d)
        return {"filters": filters}
    finally:
        conn.close()


def _propagate_label_to_account_copies(
    conn: sqlite3.Connection,
    account_id: int,
    email_id: int,
    message_id: str,
    new_labels: List[str],
) -> None:
    """Updates `labels_json` on the email row AND any sibling folder copy (e.g. inbox + archive) in the same account."""
    clean_mid = (message_id or "").strip()
    if clean_mid:
        sibs = conn.execute(
            "SELECT id, labels_json FROM emails WHERE account_id = ? AND message_id = ?",
            (account_id, clean_mid),
        ).fetchall()
    else:
        sibs = conn.execute(
            "SELECT id, labels_json FROM emails WHERE id = ?",
            (email_id,),
        ).fetchall()

    for sb in sibs:
        cur_lbls = _safe_json_list(sb["labels_json"])
        low_cur = {(l or "").strip().lower() for l in cur_lbls}
        changed = False
        for nl in new_labels:
            if nl.strip() and nl.strip().lower() not in low_cur:
                cur_lbls.append(nl.strip())
                low_cur.add(nl.strip().lower())
                changed = True
        if changed or int(sb["id"]) == int(email_id):
            conn.execute(
                "UPDATE emails SET labels_json = ?, smart_checked = 1 WHERE id = ?",
                (json.dumps(cur_lbls, ensure_ascii=False), sb["id"]),
            )


@app.post("/api/smart/filters")
def create_smart_filter(req: SmartFilterCreate):
    name = (req.name or "").strip()[:60]
    label_name = (req.label_name or name).strip()[:60]
    if not label_name:
        raise HTTPException(status_code=400, detail="نام برچسب فیلتر نمی‌تواند خالی باشد.")
    if not name:
        name = label_name
    m_sender = (req.match_sender or "").strip()[:400]
    m_subj = (req.match_subject or "").strip()[:400]
    m_body = (req.match_body or "").strip()[:600]
    if not (m_sender or m_subj or m_body):
        raise HTTPException(status_code=400, detail="حداقل یک شرط (فرستنده، موضوع یا کلیدواژه متن) وارد کنید.")
    color = (req.color or "#6d28d9").strip()[:20] or "#6d28d9"
    encoded_lbl = imap_utf7_encode(label_name)

    conn = get_db()
    try:
        cur = conn.execute(
            """
            INSERT INTO smart_filters (name, label_name, color, match_sender, match_subject, match_body, is_builtin_referee, enabled, created_at)
            VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (name, label_name, color, m_sender, m_subj, m_body, 1 if req.enabled else 0, int(time.time())),
        )
        fid = cur.lastrowid

        # Immediately register the label in SQLite `labels` table for all accounts so it appears in Peyk's Labels list right away!
        acc_rows = conn.execute("SELECT id FROM accounts").fetchall()
        for ar in acc_rows:
            conn.execute(
                """
                INSERT INTO labels (account_id, name, imap_name, color, is_system)
                VALUES (?, ?, ?, ?, 0)
                ON CONFLICT(account_id, name) DO UPDATE SET color = excluded.color
                """,
                (ar["id"], label_name, encoded_lbl, color),
            )
        conn.commit()
    finally:
        conn.close()

    # In background: create the label on Google/Gmail & IMAP servers AND back-scan all older emails!
    def _bg_provision_and_scan(filter_id_bg: int) -> None:
        try:
            res = scan_existing_with_smart_filters(account_id=None, filter_id=filter_id_bg)
            broadcast_sse_event("sync_update", {"smart_filter_id": filter_id_bg, "labeled_count": res.get("labeled_count", 0)})
        except Exception:
            pass

    if req.enabled:
        threading.Thread(target=_bg_provision_and_scan, args=(fid,), daemon=True).start()

    return {"ok": True, "id": fid, **list_smart_filters()}


@app.patch("/api/smart/filters/{filter_id}")
def update_smart_filter(filter_id: int, req: SmartFilterUpdate):
    conn = get_db()
    try:
        existing = conn.execute("SELECT * FROM smart_filters WHERE id = ?", (filter_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="فیلتر یافت نشد.")
        new_name = (req.name.strip()[:60] if (req.name is not None and req.name.strip()) else existing["name"])
        new_lbl = (req.label_name.strip()[:60] if (req.label_name is not None and req.label_name.strip()) else existing["label_name"])
        new_col = (req.color.strip()[:20] if (req.color is not None and req.color.strip()) else existing["color"])
        new_snd = req.match_sender.strip()[:400] if req.match_sender is not None else existing["match_sender"]
        new_sbj = req.match_subject.strip()[:400] if req.match_subject is not None else existing["match_subject"]
        new_bdy = req.match_body.strip()[:600] if req.match_body is not None else existing["match_body"]
        new_en = (1 if req.enabled else 0) if req.enabled is not None else int(existing["enabled"])

        conn.execute(
            """
            UPDATE smart_filters
            SET name = ?, label_name = ?, color = ?, match_sender = ?, match_subject = ?, match_body = ?, enabled = ?
            WHERE id = ?
            """,
            (new_name, new_lbl, new_col, new_snd, new_sbj, new_bdy, new_en, filter_id),
        )
        if existing["is_builtin_referee"]:
            set_setting(conn, "auto_label_referee", "1" if new_en else "0")
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, **list_smart_filters()}


@app.delete("/api/smart/filters/{filter_id}")
def delete_smart_filter(filter_id: int):
    conn = get_db()
    try:
        existing = conn.execute("SELECT * FROM smart_filters WHERE id = ?", (filter_id,)).fetchone()
        if not existing:
            raise HTTPException(status_code=404, detail="فیلتر یافت نشد.")
        conn.execute("DELETE FROM smart_filters WHERE id = ?", (filter_id,))
        if existing["is_builtin_referee"]:
            set_setting(conn, "auto_label_referee", "0")
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, **list_smart_filters()}


@app.post("/api/smart/scan")
@app.post("/api/smart/scan-referee")
def scan_existing_with_smart_filters(account_id: Optional[int] = None, filter_id: Optional[int] = None):
    """
    Scans ALL existing emails across Inbox, Archive (All Mail), and Starred for every account,
    creates each active filter's label on Google/Gmail & IMAP (so it appears in Google Labels and Peyk Labels),
    and applies labels in fast batched IMAP commands + propagates across all local folder copies.
    """
    conn = get_db()
    try:
        if filter_id:
            f_rows = conn.execute("SELECT * FROM smart_filters WHERE id = ?", (filter_id,)).fetchall()
        else:
            f_rows = conn.execute("SELECT * FROM smart_filters WHERE enabled = 1 ORDER BY is_builtin_referee DESC, id ASC").fetchall()
        active_filters = [dict(r) for r in f_rows]
        if not active_filters:
            return {"labeled_count": 0}

        if account_id:
            accounts = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchall()
        else:
            accounts = conn.execute("SELECT * FROM accounts ORDER BY COALESCE(sort_order, 0) ASC, id ASC").fetchall()

        labeled_count = 0
        for acc in accounts:
            rows = conn.execute(
                """
                SELECT * FROM emails
                WHERE account_id = ? AND folder IN ('inbox', 'archive', 'starred')
                ORDER BY CASE folder WHEN 'inbox' THEN 1 WHEN 'starred' THEN 2 ELSE 3 END, date_ts DESC
                """,
                (acc["id"],),
            ).fetchall()

            seen_msg_lbl = set()
            mb_filter_rows: Dict[str, Dict[int, List[sqlite3.Row]]] = {}
            flt_by_id: Dict[int, Dict[str, Any]] = {int(f["id"]): f for f in active_filters}

            for r in rows:
                lbls = _safe_json_list(r["labels_json"])
                low_existing = {(l or "").strip().lower() for l in lbls}
                msg_key = (r["message_id"] or "").strip().lower() or f"id:{r['id']}"
                mb_name = (r["imap_mailbox"] or "INBOX").strip() or "INBOX"

                for flt in active_filters:
                    lbl_clean = flt["label_name"].strip()
                    lbl_low = lbl_clean.lower()
                    if lbl_low in low_existing:
                        continue
                    if (msg_key, lbl_low) in seen_msg_lbl:
                        continue
                    if email_matches_smart_filter(
                        flt,
                        r["subject"] or "",
                        r["sender_name"] or "",
                        r["sender_email"] or "",
                        r["body_text"] or "",
                        r["snippet"] or "",
                    ):
                        seen_msg_lbl.add((msg_key, lbl_low))
                        mb_filter_rows.setdefault(mb_name, {}).setdefault(int(flt["id"]), []).append(r)

            with get_account_lock(acc["id"]):
                try:
                    imap = connect_imap(acc)
                except Exception:
                    continue
                try:
                    _, custom_labels = discover_mailboxes(imap)
                    known_labels = {d for d, _ in custom_labels}

                    # 1. Always ensure every active filter's label exists on Google/Gmail & IMAP + SQLite `labels`!
                    encoded_by_fid: Dict[int, str] = {}
                    for flt in active_filters:
                        enc = ensure_label_exists(
                            conn, imap, acc["id"], flt["label_name"], known_labels, color=flt.get("color")
                        )
                        encoded_by_fid[int(flt["id"])] = enc
                    conn.commit()

                    # 2. Apply labels per mailbox in ultra-fast UID batches (80 UIDs per IMAP command!)
                    labeled_msg_keys = set()
                    for mb_name, flt_map in mb_filter_rows.items():
                        try:
                            typ_sel, _ = imap.select(quote_imap(mb_name), readonly=False)
                            if typ_sel != "OK":
                                continue
                        except Exception:
                            continue

                        for fid, matched_rows in flt_map.items():
                            flt = flt_by_id[fid]
                            lbl_clean = flt["label_name"].strip()
                            enc = encoded_by_fid[fid]

                            for start in range(0, len(matched_rows), 80):
                                chunk = matched_rows[start : start + 80]
                                uid_set = ",".join(str(x["uid"]) for x in chunk if str(x["uid"]).strip())
                                if not uid_set:
                                    continue
                                imap_ok = False
                                try:
                                    if acc["is_gmail"]:
                                        typ_s, _ = imap.uid("store", uid_set, "+X-GM-LABELS", f"({quote_imap(enc)})")
                                        imap_ok = (typ_s == "OK")
                                    else:
                                        typ_c, _ = imap.uid("copy", uid_set, quote_imap(enc))
                                        imap_ok = (typ_c == "OK")
                                except Exception:
                                    imap_ok = False

                                if not imap_ok:
                                    for x in chunk:
                                        try:
                                            if acc["is_gmail"]:
                                                t1, _ = imap.uid("store", str(x["uid"]), "+X-GM-LABELS", f"({quote_imap(enc)})")
                                                ok1 = (t1 == "OK")
                                            else:
                                                t1, _ = imap.uid("copy", str(x["uid"]), quote_imap(enc))
                                                ok1 = (t1 == "OK")
                                        except Exception:
                                            ok1 = False
                                        if ok1:
                                            _propagate_label_to_account_copies(conn, acc["id"], x["id"], x["message_id"] or "", [lbl_clean])
                                            labeled_msg_keys.add((acc["id"], (x["message_id"] or "").strip().lower() or f"id:{x['id']}"))
                                else:
                                    for x in chunk:
                                        _propagate_label_to_account_copies(conn, acc["id"], x["id"], x["message_id"] or "", [lbl_clean])
                                        labeled_msg_keys.add((acc["id"], (x["message_id"] or "").strip().lower() or f"id:{x['id']}"))
                        conn.commit()
                    labeled_count += len(labeled_msg_keys)
                finally:
                    try:
                        imap.logout()
                    except Exception:
                        pass
    finally:
        conn.close()

    return {"labeled_count": labeled_count}


@app.get("/api/emails")
def list_emails(
    account_id: Optional[int] = None,
    folder: str = "inbox",
    label: Optional[str] = None,
    q: Optional[str] = None,
    limit: int = 150,
    offset: int = 0,
):
    conn = get_db()
    params: List[Any] = []
    where: List[str] = []

    q_clean = (q or "").strip()
    is_search = bool(q_clean)

    # When searching, search across ALL folders (inbox, sent, drafts, starred, archive, spam, trash, labels)
    # and ALL accounts (unless account_id is explicitly passed by an external caller).
    if account_id and not is_search:
        where.append("e.account_id = ?")
        params.append(account_id)
    elif account_id and is_search:
        where.append("e.account_id = ?")
        params.append(account_id)

    now_ts_le = int(time.time())
    if not is_search:
        if label:
            where.append("(e.folder = ? OR e.labels_json LIKE ?)")
            params.append(f"label:{label}")
            params.append(f'%"{label}"%')
        elif folder == "snoozed":
            where.append(f"{DEDUP_KEY_SQL} IN (SELECT dedup_key FROM email_snoozes WHERE snooze_until > ?)")
            params.append(now_ts_le)
        elif folder == "starred":
            where.append("(e.folder = 'starred' OR e.is_starred = 1)")
        elif folder == "inbox":
            where.append("e.folder = 'inbox'")
            where.append(f"{DEDUP_KEY_SQL} NOT IN (SELECT dedup_key FROM email_snoozes WHERE snooze_until > ?)")
            params.append(now_ts_le)
        else:
            where.append("e.folder = ?")
            params.append(folder)
    else:
        # Multi-word search with Persian/Arabic ي->ی and ك->ک normalization across all email fields
        norm_q = q_clean.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
        tokens = [tok for tok in re.split(r"\s+", norm_q) if tok][:8]
        searchable_expr = (
            "REPLACE(REPLACE(REPLACE("
            "COALESCE(e.subject,'') || ' ' || "
            "COALESCE(e.sender_name,'') || ' ' || "
            "COALESCE(e.sender_email,'') || ' ' || "
            "COALESCE(e.recipients,'') || ' ' || "
            "COALESCE(e.cc,'') || ' ' || "
            "COALESCE(e.snippet,'') || ' ' || "
            "COALESCE(e.body_text,'') || ' ' || "
            "COALESCE(e.labels_json,'') || ' ' || "
            "COALESCE(e.attachments_json,''), "
            "'ي', 'ی'), 'ك', 'ک'), 'ة', 'ه')"
        )
        for tok in tokens:
            where.append(f"{searchable_expr} LIKE ?")
            params.append(f"%{tok}%")

    where_sql = " AND ".join(where) if where else "1=1"
    cross_account_dedup = (account_id is None)
    needs_dedup = cross_account_dedup or is_search or bool(label) or (folder in ("starred", "snoozed"))

    if needs_dedup:
        partition_expr = DEDUP_KEY_SQL if cross_account_dedup else f"e.account_id, {DEDUP_KEY_SQL}"
        # Prefer most specific folder (inbox > sent > ... > archive), then earliest received (date_ts ASC, id ASC)
        dedup_cte = f"""
            WITH ranked AS (
                SELECT e.id, e.account_id, e.uid, e.folder, e.message_id, e.sender_name, e.sender_email,
                       e.recipients, e.cc, e.subject, e.snippet, e.date_ts, e.date_display,
                       e.is_read, e.is_starred, e.labels_json, e.attachments_json, e.has_attachments,
                       e.body_loaded,
                       COALESCE(e.wakeup_ts, 0) AS wakeup_ts,
                       MAX(COALESCE(e.date_ts, 0), COALESCE(e.wakeup_ts, 0)) AS sort_ts,
                       (SELECT s.snooze_until FROM email_snoozes s WHERE s.dedup_key = {DEDUP_KEY_SQL} AND s.snooze_until > {now_ts_le} LIMIT 1) AS snooze_until,
                       a.name AS account_name, a.email AS account_email, a.color AS account_color,
                       ROW_NUMBER() OVER (
                           PARTITION BY {partition_expr}
                           ORDER BY CASE e.folder
                               WHEN 'inbox' THEN 1
                               WHEN 'sent' THEN 2
                               WHEN 'drafts' THEN 3
                               WHEN 'spam' THEN 4
                               WHEN 'trash' THEN 5
                               WHEN 'starred' THEN 6
                               WHEN 'archive' THEN 7
                               ELSE 8
                           END, e.date_ts ASC, e.id ASC
                       ) AS rn
                FROM emails e
                JOIN accounts a ON a.id = e.account_id
                WHERE {where_sql}
            )
        """
        total_count = conn.execute(
            f"{dedup_cte} SELECT COUNT(*) AS c FROM ranked WHERE rn = 1",
            params,
        ).fetchone()["c"]

        limit_clause = "LIMIT ? OFFSET ?" if limit > 0 else ""
        query_params = (*params, limit, max(0, offset)) if limit > 0 else tuple(params)
        rows = conn.execute(
            f"{dedup_cte} SELECT * FROM ranked WHERE rn = 1 ORDER BY " + ("COALESCE(snooze_until, 0) ASC" if folder == "snoozed" else "sort_ts DESC") + f" {limit_clause}",
            query_params,
        ).fetchall()
    else:
        total_count = conn.execute(
            f"SELECT COUNT(*) AS c FROM emails e WHERE {where_sql}",
            params,
        ).fetchone()["c"]

        limit_clause = "LIMIT ? OFFSET ?" if limit > 0 else ""
        query_params = (*params, limit, max(0, offset)) if limit > 0 else tuple(params)
        rows = conn.execute(
            f"""
            SELECT e.id, e.account_id, e.uid, e.folder, e.message_id, e.sender_name, e.sender_email,
                   e.recipients, e.cc, e.subject, e.snippet, e.date_ts, e.date_display,
                   e.is_read, e.is_starred, e.labels_json, e.attachments_json, e.has_attachments,
                   e.body_loaded,
                   COALESCE(e.wakeup_ts, 0) AS wakeup_ts,
                   MAX(COALESCE(e.date_ts, 0), COALESCE(e.wakeup_ts, 0)) AS sort_ts,
                   (SELECT s.snooze_until FROM email_snoozes s WHERE s.dedup_key = {DEDUP_KEY_SQL} AND s.snooze_until > {now_ts_le} LIMIT 1) AS snooze_until,
                   a.name AS account_name, a.email AS account_email, a.color AS account_color
            FROM emails e
            JOIN accounts a ON a.id = e.account_id
            WHERE {where_sql}
            ORDER BY sort_ts DESC
            {limit_clause}
            """,
            query_params,
        ).fetchall()

    if account_id:
        inbox_unread = conn.execute(
            f"SELECT COUNT(*) AS c FROM emails e WHERE e.account_id = ? AND e.folder = 'inbox' AND e.is_read = 0 AND {DEDUP_KEY_SQL} NOT IN (SELECT dedup_key FROM email_snoozes WHERE snooze_until > ?)",
            (account_id, now_ts_le),
        ).fetchone()["c"]
        snoozed_count = conn.execute(
            f"SELECT COUNT(DISTINCT s.dedup_key) AS c FROM email_snoozes s WHERE s.snooze_until > ? AND EXISTS (SELECT 1 FROM emails e WHERE e.account_id = ? AND {DEDUP_KEY_SQL} = s.dedup_key)",
            (now_ts_le, account_id),
        ).fetchone()["c"]
        starred_count = conn.execute(
            f"SELECT COUNT(DISTINCT {DEDUP_KEY_SQL}) AS c FROM emails e WHERE e.account_id = ? AND (e.folder = 'starred' OR e.is_starred = 1)",
            (account_id,),
        ).fetchone()["c"]
        spam_count = conn.execute(
            "SELECT COUNT(*) AS c FROM emails WHERE account_id = ? AND folder = 'spam'",
            (account_id,),
        ).fetchone()["c"]
        drafts_count = conn.execute(
            "SELECT COUNT(*) AS c FROM emails WHERE account_id = ? AND folder = 'drafts'",
            (account_id,),
        ).fetchone()["c"]
    else:
        inbox_unread = conn.execute(
            f"SELECT COUNT(DISTINCT {DEDUP_KEY_SQL}) AS c FROM emails e WHERE e.folder = 'inbox' AND e.is_read = 0 AND {DEDUP_KEY_SQL} NOT IN (SELECT dedup_key FROM email_snoozes WHERE snooze_until > ?)",
            (now_ts_le,),
        ).fetchone()["c"]
        snoozed_count = conn.execute(
            "SELECT COUNT(*) AS c FROM email_snoozes WHERE snooze_until > ?",
            (now_ts_le,),
        ).fetchone()["c"]
        starred_count = conn.execute(
            f"SELECT COUNT(DISTINCT {DEDUP_KEY_SQL}) AS c FROM emails e WHERE (e.folder = 'starred' OR e.is_starred = 1)"
        ).fetchone()["c"]
        spam_count = conn.execute(
            f"SELECT COUNT(DISTINCT {DEDUP_KEY_SQL}) AS c FROM emails e WHERE e.folder = 'spam'"
        ).fetchone()["c"]
        drafts_count = conn.execute(
            f"SELECT COUNT(DISTINCT {DEDUP_KEY_SQL}) AS c FROM emails e WHERE e.folder = 'drafts'"
        ).fetchone()["c"]

    items = []
    for r in rows:
        d = dict(r)
        d.pop("rn", None)
        d["labels"] = _safe_json_list(d.pop("labels_json", "[]"))
        d["attachments"] = _safe_json_list(d.pop("attachments_json", "[]"))
        d["date_display"] = format_date_human(d.get("date_ts"))
        items.append(d)

    _attach_matched_accounts(conn, items)
    conn.close()

    has_more = (limit > 0) and (max(0, offset) + len(rows) < total_count)
    with ARCHIVE_BACKFILL_GUARD:
        backfilling = len(ARCHIVE_BACKFILL_ACTIVE) > 0

    return {
        "emails": items,
        "total_count": total_count,
        "has_more": has_more,
        "is_search": is_search,
        "backfilling_archive": backfilling,
        "counts": {
            "inbox_unread": inbox_unread,
            "snoozed": snoozed_count,
            "starred": starred_count,
            "spam": spam_count,
            "drafts": drafts_count,
        },
    }


def _extract_json_obj(raw_text: str) -> Dict[str, Any]:
    clean = re.sub(r"^```[a-zA-Z]*\s*", "", (raw_text or "").strip())
    clean = re.sub(r"\s*```$", "", clean).strip()
    if not clean.startswith("{"):
        m = re.search(r"\{[\s\S]*\}", clean)
        if m:
            clean = m.group(0)
    try:
        obj = json.loads(clean)
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


@app.post("/api/emails/ai-search")
def ai_smart_search_emails(req: AISearchRequest):
    """
    2-stage AI semantic search across ALL folders & accounts:
    1. Expands the user's natural-language description into bilingual Persian/English
       keywords, sender/domain hints, folder hints, attachment hints & timeframe.
    2. Retrieves top candidate emails from SQLite and lets the active AI provider
       semantically select & rank the best matches with concise 1-line reasons.
    """
    q_user = (req.query or "").strip()
    if not q_user:
        raise HTTPException(status_code=400, detail="لطفاً توضیح دهید دنبال چه ایمیلی هستید.")

    conn = get_db()
    try:
        cfg = _get_ai_providers_config(conn)
        ui_lang = get_setting(conn, "ui_lang", "en") or "en"
    finally:
        conn.close()

    pid = (req.provider or cfg["active_provider"]).strip().lower()
    if pid not in cfg["providers"]:
        pid = cfg["active_provider"]
    pinfo = cfg["providers"][pid]
    api_key = pinfo["api_key"].strip()
    base_url = pinfo["base_url"].strip()
    model = (req.model or (cfg["active_model"] if pid == cfg["active_provider"] else pinfo["model"])).strip()

    if _provider_needs_key(pid) and not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"برای جستجوی هوشمند، ابتدا کلید API سرویس {pinfo['name']} را در تنظیمات (⚙️ ← هوش مصنوعی) ذخیره کنید.",
        )

    # --- Stage 1: Parse natural-language query into structured bilingual search clues ---
    plan_sys = (
        "You are an intelligent email search planner. "
        "Given a user's natural-language description of an email they want to find, return ONLY valid JSON with:\n"
        '{"keywords": ["6 to 12 short keywords/synonyms in BOTH Persian and English"], '
        '"sender_hints": ["possible sender names or email domains if mentioned"], '
        '"folder": null or one of "inbox","sent","archive","trash","spam","drafts", '
        '"has_attachments": null or true, '
        '"days_back": null or integer number of days if a timeframe was mentioned}'
    )
    plan_obj: Dict[str, Any] = {}
    try:
        plan_raw = call_ai_chat(
            provider=pid,
            api_key=api_key,
            base_url=base_url,
            model=model,
            system_prompt=plan_sys,
            user_prompt=f"User description: {q_user}",
            temperature=0.1,
        )
        plan_obj = _extract_json_obj(plan_raw)
    except Exception as exc:
        raise HTTPException(status_code=502, detail=str(exc))

    raw_kws = [str(k).strip() for k in (plan_obj.get("keywords") or []) if str(k).strip()]
    raw_senders = [str(s).strip() for s in (plan_obj.get("sender_hints") or []) if str(s).strip()]
    # Always include user's own meaningful tokens as well
    user_tokens = [tok for tok in re.split(r"[\s،,؛;?!؟]+", q_user) if len(tok) >= 2][:8]
    all_terms = []
    for term in raw_kws + raw_senders + user_tokens:
        norm = term.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه").strip()
        if len(norm) >= 2 and norm.lower() not in {x.lower() for x in all_terms}:
            all_terms.append(norm)
    all_terms = all_terms[:18]

    folder_hint = plan_obj.get("folder")
    if folder_hint not in ("inbox", "sent", "archive", "trash", "spam", "drafts"):
        folder_hint = None
    want_att = plan_obj.get("has_attachments") is True
    days_back = plan_obj.get("days_back")
    min_ts = 0
    if isinstance(days_back, (int, float)) and days_back > 0:
        min_ts = int(time.time() - (float(days_back) * 86400 * 1.5))

    # --- Retrieve broad deduplicated candidate pool from SQLite ---
    searchable_expr = (
        "REPLACE(REPLACE(REPLACE("
        "COALESCE(e.subject,'') || ' ' || "
        "COALESCE(e.sender_name,'') || ' ' || "
        "COALESCE(e.sender_email,'') || ' ' || "
        "COALESCE(e.recipients,'') || ' ' || "
        "COALESCE(e.cc,'') || ' ' || "
        "COALESCE(e.snippet,'') || ' ' || "
        "COALESCE(e.body_text,'') || ' ' || "
        "COALESCE(e.labels_json,'') || ' ' || "
        "COALESCE(e.attachments_json,''), "
        "'ي', 'ی'), 'ك', 'ک'), 'ة', 'ه')"
    )

    conn = get_db()
    try:
        base_where = ["1=1"]
        base_params: List[Any] = []
        if req.account_id:
            base_where.append("e.account_id = ?")
            base_params.append(req.account_id)
        if min_ts > 0:
            base_where.append("e.date_ts >= ?")
            base_params.append(min_ts)

        score_parts = []
        score_params: List[Any] = []
        or_clauses = []
        or_params: List[Any] = []
        for term in all_terms:
            like = f"%{term}%"
            score_parts.append(f"(CASE WHEN {searchable_expr} LIKE ? THEN 2 ELSE 0 END)")
            score_params.append(like)
            or_clauses.append(f"{searchable_expr} LIKE ?")
            or_params.append(like)

        if want_att:
            score_parts.append("(CASE WHEN e.has_attachments = 1 THEN 2 ELSE 0 END)")
        if folder_hint:
            score_parts.append("(CASE WHEN e.folder = ? THEN 2 ELSE 0 END)")
            score_params.append(folder_hint)

        score_sql = " + ".join(score_parts) if score_parts else "0"
        filter_sql = " AND ".join(base_where)
        if or_clauses:
            filter_with_or = f"({filter_sql}) AND ({' OR '.join(or_clauses)})"
            cand_params = [*score_params, *base_params, *or_params]
        else:
            filter_with_or = filter_sql
            cand_params = [*score_params, *base_params]

        def _fetch_cands(where_clause: str, q_params: List[Any], lim: int = 55) -> List[Dict[str, Any]]:
            sql = f"""
                WITH ranked AS (
                    SELECT e.id, e.account_id, e.uid, e.folder, e.message_id, e.sender_name, e.sender_email,
                           e.recipients, e.cc, e.subject, e.snippet, e.body_text, e.date_ts, e.date_display,
                           e.is_read, e.is_starred, e.labels_json, e.attachments_json, e.has_attachments,
                           e.body_loaded,
                           a.name AS account_name, a.email AS account_email, a.color AS account_color,
                           ({score_sql}) AS kw_score,
                           ROW_NUMBER() OVER (
                               PARTITION BY COALESCE(NULLIF(LOWER(TRIM(REPLACE(REPLACE(COALESCE(e.message_id, ''), '<', ''), '>', ''))), ''), LOWER(TRIM(COALESCE(e.sender_email, ''))) || '|' || LOWER(TRIM(COALESCE(e.subject, ''))) || '|' || CAST(COALESCE(e.date_ts, 0) AS TEXT))
                               ORDER BY CASE e.folder
                                   WHEN 'inbox' THEN 1 WHEN 'sent' THEN 2 WHEN 'drafts' THEN 3
                                   WHEN 'spam' THEN 4 WHEN 'trash' THEN 5 WHEN 'starred' THEN 6
                                   WHEN 'archive' THEN 7 ELSE 8
                               END, e.id DESC
                           ) AS rn
                    FROM emails e
                    JOIN accounts a ON a.id = e.account_id
                    WHERE {where_clause}
                )
                SELECT * FROM ranked WHERE rn = 1 ORDER BY kw_score DESC, date_ts DESC LIMIT ?
            """
            return [dict(r) for r in conn.execute(sql, (*q_params, lim)).fetchall()]

        candidates = _fetch_cands(filter_with_or, cand_params, lim=55)

        # If narrow filter returned too few candidates (e.g. semantic description without exact words),
        # supplement with the 40 most recent emails across all folders so AI can still find conceptual matches!
        if len(candidates) < 20:
            existing_ids = {c["id"] for c in candidates}
            fallback_sql = f"""
                WITH ranked AS (
                    SELECT e.id, e.account_id, e.uid, e.folder, e.message_id, e.sender_name, e.sender_email,
                           e.recipients, e.cc, e.subject, e.snippet, e.body_text, e.date_ts, e.date_display,
                           e.is_read, e.is_starred, e.labels_json, e.attachments_json, e.has_attachments,
                           e.body_loaded,
                           a.name AS account_name, a.email AS account_email, a.color AS account_color,
                           0 AS kw_score,
                           ROW_NUMBER() OVER (
                               PARTITION BY COALESCE(NULLIF(LOWER(TRIM(REPLACE(REPLACE(COALESCE(e.message_id, ''), '<', ''), '>', ''))), ''), LOWER(TRIM(COALESCE(e.sender_email, ''))) || '|' || LOWER(TRIM(COALESCE(e.subject, ''))) || '|' || CAST(COALESCE(e.date_ts, 0) AS TEXT))
                               ORDER BY CASE e.folder
                                   WHEN 'inbox' THEN 1 WHEN 'sent' THEN 2 WHEN 'drafts' THEN 3
                                   WHEN 'spam' THEN 4 WHEN 'trash' THEN 5 WHEN 'starred' THEN 6
                                   WHEN 'archive' THEN 7 ELSE 8
                               END, e.id DESC
                           ) AS rn
                    FROM emails e
                    JOIN accounts a ON a.id = e.account_id
                    WHERE {'e.account_id = ?' if req.account_id else '1=1'}
                )
                SELECT * FROM ranked WHERE rn = 1 ORDER BY date_ts DESC LIMIT 45
            """
            fb_params = (req.account_id,) if req.account_id else ()
            for r in conn.execute(fallback_sql, fb_params).fetchall():
                d = dict(r)
                if d["id"] not in existing_ids:
                    candidates.append(d)
                    existing_ids.add(d["id"])
                    if len(candidates) >= 55:
                        break
    finally:
        conn.close()

    if not candidates:
        return {
            "ok": True,
            "emails": [],
            "total_count": 0,
            "keywords": all_terms,
            "provider": pinfo["name"],
            "model": model,
        }

    # --- Stage 2: Semantic Ranking & Selection via Active AI Provider ---
    reason_lang = LANG_ENGLISH_NAMES.get(ui_lang, "Persian (Farsi)")
    compact_lines = []
    for c in candidates[:55]:
        try:
            d_iso = datetime.fromtimestamp(int(c.get("date_ts") or 0)).strftime("%Y-%m-%d")
        except Exception:
            d_iso = ""
        snip = (c.get("snippet") or c.get("body_text") or "").replace("\n", " ").strip()[:160]
        att_flag = " [HAS_ATTACHMENT]" if c.get("has_attachments") else ""
        compact_lines.append(
            f"ID={c['id']} | {d_iso} | folder={c['folder']} | from={c['sender_name']} <{c['sender_email']}> | subject={c['subject']}{att_flag} | preview={snip}"
        )

    rank_sys = (
        "You are an expert semantic email search engine. "
        "Given the user's description and a list of candidate emails, select ONLY the emails that genuinely match what the user is looking for, "
        "ordered from most relevant to least relevant (maximum 15 matches). "
        f"For each match, write a very short 1-sentence reason in {reason_lang} explaining why it matches. "
        'Return ONLY valid JSON: {"matches": [{"id": 123, "reason": "..."}]}'
    )
    rank_user = f"User is looking for:\n{q_user}\n\nCandidate emails:\n" + "\n".join(compact_lines)

    ranked_matches: List[Dict[str, Any]] = []
    try:
        rank_raw = call_ai_chat(
            provider=pid,
            api_key=api_key,
            base_url=base_url,
            model=model,
            system_prompt=rank_sys,
            user_prompt=rank_user,
            temperature=0.1,
        )
        rank_obj = _extract_json_obj(rank_raw)
        if isinstance(rank_obj.get("matches"), list):
            ranked_matches = rank_obj["matches"]
    except Exception:
        # Fallback to keyword-scored candidates if ranking step fails
        ranked_matches = [{"id": c["id"], "reason": ""} for c in candidates[:15] if c.get("kw_score", 0) > 0]

    cand_by_id = {c["id"]: c for c in candidates}
    final_items: List[Dict[str, Any]] = []
    seen_ids = set()

    for m in ranked_matches[: max(1, min(30, req.limit))]:
        if not isinstance(m, dict):
            continue
        try:
            eid = int(m.get("id"))
        except Exception:
            continue
        if eid in seen_ids or eid not in cand_by_id:
            continue
        seen_ids.add(eid)
        d = dict(cand_by_id[eid])
        d.pop("rn", None)
        d.pop("kw_score", None)
        d.pop("body_text", None)
        d["labels"] = _safe_json_list(d.pop("labels_json", "[]"))
        d["attachments"] = _safe_json_list(d.pop("attachments_json", "[]"))
        d["date_display"] = format_date_human(d.get("date_ts"))
        d["ai_reason"] = str(m.get("reason") or "").strip()[:160]
        final_items.append(d)

    if final_items:
        conn_ma = get_db()
        try:
            _attach_matched_accounts(conn_ma, final_items)
        finally:
            conn_ma.close()

    return {
        "ok": True,
        "emails": final_items,
        "total_count": len(final_items),
        "keywords": all_terms[:10],
        "provider": pinfo["name"],
        "model": model,
    }


@app.get("/api/emails/{email_id}")
def get_email_detail(email_id: int):
    conn = get_db()
    row = conn.execute("SELECT id, body_loaded FROM emails WHERE id = ?", (email_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")

    # Lazy on-demand body fetch if only headers were synced so far
    if not row["body_loaded"]:
        try:
            fetch_email_body_on_demand(email_id)
        except Exception:
            pass

    conn = get_db()
    full_row = conn.execute(
        """
        SELECT e.*, a.name AS account_name, a.email AS account_email, a.color AS account_color
        FROM emails e
        JOIN accounts a ON a.id = e.account_id
        WHERE e.id = ?
        """,
        (email_id,),
    ).fetchone()
    saved_ai_chat = load_email_ai_chat(conn, full_row) if full_row else []
    saved_ai_suggestion = load_email_ai_suggestion(conn, full_row) if full_row else None
    if not full_row:
        conn.close()
        raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")

    d = dict(full_row)
    d["labels"] = _safe_json_list(d.pop("labels_json", "[]"))
    d["attachments"] = _safe_json_list(d.pop("attachments_json", "[]"))
    _attach_matched_accounts(conn, [d])
    dkey_det = compute_email_dedup_key(d.get("message_id") or "", d.get("sender_email") or "", d.get("subject") or "", int(d.get("date_ts") or 0))
    sn_row = conn.execute("SELECT snooze_until FROM email_snoozes WHERE dedup_key = ? AND snooze_until > ?", (dkey_det, int(time.time()))).fetchone()
    d["snooze_until"] = int(sn_row["snooze_until"]) if sn_row else None
    conn.close()
    d["ai_chat"] = saved_ai_chat
    d["ai_suggested_reply"] = saved_ai_suggestion
    d["date_display"] = format_date_human(d["date_ts"])
    d["body_html"] = sanitize_email_html(d.get("body_html") or "")
    try:
        t_map = json.loads(d.pop("translations_json", "{}") or "{}")
        if not isinstance(t_map, dict):
            t_map = {}
    except Exception:
        t_map = {}
    if d.get("translated_body") and "fa" not in t_map:
        t_map["fa"] = {"subject": d.get("translated_subject") or "", "body": d.get("translated_body") or ""}
    clean_t_map = {}
    for k_lang, v_tr in t_map.items():
        if isinstance(v_tr, dict):
            tb_val = (v_tr.get("body") or "").strip()
            if tb_val and not _is_corrupted_translation(tb_val):
                clean_t_map[k_lang] = {
                    **v_tr,
                    "subject": _sanitize_translated_text(v_tr.get("subject") or d.get("subject") or "", is_subject=True),
                    "body": _sanitize_translated_text(tb_val, is_subject=False),
                }
    d["translations"] = clean_t_map
    if _is_corrupted_translation(d.get("translated_body") or ""):
        d["translated_body"] = ""
        d["translated_subject"] = ""
    elif "fa" in clean_t_map:
        d["translated_body"] = clean_t_map["fa"]["body"]
        d["translated_subject"] = clean_t_map["fa"]["subject"]
    d["is_persian"] = is_persian_email(d.get("subject") or "", d.get("body_text") or strip_html(d.get("body_html") or ""))
    return d


@app.post("/api/emails/{email_id}/snooze")
def snooze_email_endpoint(email_id: int, req: SnoozeEmailRequest):
    until_ts = int(req.until_ts or 0)
    now_ts = int(time.time())
    if until_ts <= now_ts + 30:
        raise HTTPException(status_code=400, detail="زمان یادآوری باید در آینده باشد.")

    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
        dkey = compute_email_dedup_key(
            row["message_id"] or "",
            row["sender_email"] or "",
            row["subject"] or "",
            int(row["date_ts"] or 0),
        )
        conn.execute(
            """
            INSERT INTO email_snoozes (dedup_key, email_id, account_id, snooze_until, sender_name, subject, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(dedup_key) DO UPDATE SET
                email_id = excluded.email_id,
                account_id = excluded.account_id,
                snooze_until = excluded.snooze_until,
                sender_name = excluded.sender_name,
                subject = excluded.subject,
                created_at = excluded.created_at
            """,
            (
                dkey,
                int(row["id"]),
                int(row["account_id"]),
                until_ts,
                row["sender_name"] or "",
                row["subject"] or "",
                now_ts,
            ),
        )
        conn.commit()
    finally:
        conn.close()

    broadcast_sse_event("sync_update", {"email_id": email_id, "snoozed_until": until_ts})
    return {"ok": True, "snooze_until": until_ts}


@app.post("/api/emails/{email_id}/unsnooze")
def unsnooze_email_endpoint(email_id: int):
    now_ts = int(time.time())
    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
        dkey = compute_email_dedup_key(
            row["message_id"] or "",
            row["sender_email"] or "",
            row["subject"] or "",
            int(row["date_ts"] or 0),
        )
        conn.execute("DELETE FROM email_snoozes WHERE dedup_key = ?", (dkey,))
        conn.execute(
            f"UPDATE emails SET wakeup_ts = ? WHERE {DEDUP_KEY_SQL} = ?",
            (now_ts, dkey),
        )
        conn.commit()
    finally:
        conn.close()

    broadcast_sse_event("sync_update", {"email_id": email_id, "unsnoozed": True})
    return {"ok": True}


@app.post("/api/emails/{email_id}/action")
def perform_email_action(email_id: int, req: EmailActionRequest):
    conn = get_db()
    row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
    if not row:
        conn.close()
        raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
    account = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["account_id"],)).fetchone()

    try:
        imap = connect_imap(account)
        try:
            needs_folders = req.action in ("archive", "trash", "spam")
            folder_map = discover_mailboxes(imap)[0] if needs_folders else {}
            imap.select(quote_imap(row["imap_mailbox"]))
            uid = row["uid"]

            if req.action == "read":
                imap.uid("store", uid, "+FLAGS.SILENT", "(\\Seen)")
                conn.execute("UPDATE emails SET is_read = 1 WHERE id = ?", (email_id,))
                if (row["message_id"] or "").strip():
                    conn.execute("UPDATE emails SET is_read = 1 WHERE account_id = ? AND message_id = ?", (row["account_id"], row["message_id"]))
            elif req.action == "unread":
                imap.uid("store", uid, "-FLAGS.SILENT", "(\\Seen)")
                conn.execute("UPDATE emails SET is_read = 0 WHERE id = ?", (email_id,))
                if (row["message_id"] or "").strip():
                    conn.execute("UPDATE emails SET is_read = 0 WHERE account_id = ? AND message_id = ?", (row["account_id"], row["message_id"]))
            elif req.action == "star":
                imap.uid("store", uid, "+FLAGS.SILENT", "(\\Flagged)")
                conn.execute("UPDATE emails SET is_starred = 1 WHERE id = ?", (email_id,))
            elif req.action == "unstar":
                imap.uid("store", uid, "-FLAGS.SILENT", "(\\Flagged)")
                conn.execute("UPDATE emails SET is_starred = 0 WHERE id = ?", (email_id,))
                if row["folder"] == "starred":
                    conn.execute("DELETE FROM emails WHERE id = ?", (email_id,))
            elif req.action == "archive":
                if account["is_gmail"]:
                    imap.uid("store", uid, "+FLAGS.SILENT", "(\\Deleted)")
                    imap.expunge()
                elif "archive" in folder_map:
                    imap.uid("copy", uid, quote_imap(folder_map["archive"]))
                    imap.uid("store", uid, "+FLAGS.SILENT", "(\\Deleted)")
                    imap.expunge()
                conn.execute("DELETE FROM emails WHERE id = ?", (email_id,))
            elif req.action == "trash":
                trash_box = folder_map.get("trash") or ("[Gmail]/Trash" if account["is_gmail"] else None)
                if trash_box and trash_box != row["imap_mailbox"]:
                    imap.uid("copy", uid, quote_imap(trash_box))
                imap.uid("store", uid, "+FLAGS.SILENT", "(\\Deleted)")
                imap.expunge()
                conn.execute("DELETE FROM emails WHERE id = ?", (email_id,))
            elif req.action == "spam":
                spam_box = folder_map.get("spam") or ("[Gmail]/Spam" if account["is_gmail"] else None)
                if spam_box and spam_box != row["imap_mailbox"]:
                    imap.uid("copy", uid, quote_imap(spam_box))
                imap.uid("store", uid, "+FLAGS.SILENT", "(\\Deleted)")
                imap.expunge()
                conn.execute("DELETE FROM emails WHERE id = ?", (email_id,))
            elif req.action in ("not_spam", "move_to_inbox"):
                imap.uid("copy", uid, quote_imap("INBOX"))
                # On Gmail, Archive is [Gmail]/All Mail: do NOT expunge All Mail;
                # only expunge when moving out of Trash/Spam or non-Gmail folders.
                should_remove_source = (row["folder"] in ("trash", "spam")) or (not account["is_gmail"])
                if should_remove_source:
                    imap.uid("store", uid, "+FLAGS.SILENT", "(\\Deleted)")
                    imap.expunge()
                    conn.execute("DELETE FROM emails WHERE id = ?", (email_id,))
                threading.Thread(
                    target=sync_account_folders,
                    args=(account["id"], ["inbox"], 25),
                    daemon=True,
                ).start()
            else:
                raise HTTPException(status_code=400, detail="عملیات نامعتبر است.")
            conn.commit()
        finally:
            try:
                imap.logout()
            except Exception:
                pass
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"خطا در همگام‌سازی با سرور ایمیل: {exc}")
    finally:
        try:
            dkey = compute_email_dedup_key(
                row["message_id"] or "",
                row["sender_email"] or "",
                row["subject"] or "",
                int(row["date_ts"] or 0),
            )
            sib_rows = conn.execute(
                f"""
                SELECT e.id, e.account_id, e.uid, e.folder, e.imap_mailbox
                FROM emails e
                WHERE e.id != ? AND e.account_id != ? AND e.folder = ? AND {DEDUP_KEY_SQL} = ?
                """,
                (email_id, row["account_id"], row["folder"], dkey),
            ).fetchall() if dkey else []
            sibling_targets = [dict(sr) for sr in sib_rows]
            # Update local SQLite state for siblings immediately so UI counts & list stay consistent
            for sb in sibling_targets:
                if req.action == "read":
                    conn.execute("UPDATE emails SET is_read = 1 WHERE id = ?", (sb["id"],))
                elif req.action == "unread":
                    conn.execute("UPDATE emails SET is_read = 0 WHERE id = ?", (sb["id"],))
                elif req.action == "star":
                    conn.execute("UPDATE emails SET is_starred = 1 WHERE id = ?", (sb["id"],))
                elif req.action == "unstar":
                    conn.execute("UPDATE emails SET is_starred = 0 WHERE id = ?", (sb["id"],))
                    if sb["folder"] == "starred":
                        conn.execute("DELETE FROM emails WHERE id = ?", (sb["id"],))
                elif req.action in ("archive", "trash", "spam"):
                    conn.execute("DELETE FROM emails WHERE id = ?", (sb["id"],))
            if req.action in ("archive", "trash", "spam") and dkey:
                conn.execute("DELETE FROM email_snoozes WHERE dedup_key = ?", (dkey,))
                conn.commit()
            elif sibling_targets:
                conn.commit()
        except Exception:
            sibling_targets = []
        conn.close()

    if sibling_targets and req.action in ("read", "unread", "star", "unstar", "archive", "trash", "spam"):
        def _sync_siblings_imap(targets: List[Dict[str, Any]], action: str) -> None:
            for sb in targets:
                c2 = get_db()
                try:
                    acc2 = c2.execute("SELECT * FROM accounts WHERE id = ?", (sb["account_id"],)).fetchone()
                finally:
                    c2.close()
                if not acc2:
                    continue
                try:
                    im2 = connect_imap(acc2)
                    try:
                        fmap2 = discover_mailboxes(im2)[0] if action in ("archive", "trash", "spam") else {}
                        im2.select(quote_imap(sb["imap_mailbox"]))
                        u2 = sb["uid"]
                        if action == "read":
                            im2.uid("store", u2, "+FLAGS.SILENT", "(\\Seen)")
                        elif action == "unread":
                            im2.uid("store", u2, "-FLAGS.SILENT", "(\\Seen)")
                        elif action == "star":
                            im2.uid("store", u2, "+FLAGS.SILENT", "(\\Flagged)")
                        elif action == "unstar":
                            im2.uid("store", u2, "-FLAGS.SILENT", "(\\Flagged)")
                        elif action == "archive":
                            if acc2["is_gmail"]:
                                im2.uid("store", u2, "+FLAGS.SILENT", "(\\Deleted)")
                                im2.expunge()
                            elif "archive" in fmap2:
                                im2.uid("copy", u2, quote_imap(fmap2["archive"]))
                                im2.uid("store", u2, "+FLAGS.SILENT", "(\\Deleted)")
                                im2.expunge()
                        elif action == "trash":
                            tbox = fmap2.get("trash") or ("[Gmail]/Trash" if acc2["is_gmail"] else None)
                            if tbox and tbox != sb["imap_mailbox"]:
                                im2.uid("copy", u2, quote_imap(tbox))
                            im2.uid("store", u2, "+FLAGS.SILENT", "(\\Deleted)")
                            im2.expunge()
                        elif action == "spam":
                            sbox = fmap2.get("spam") or ("[Gmail]/Spam" if acc2["is_gmail"] else None)
                            if sbox and sbox != sb["imap_mailbox"]:
                                im2.uid("copy", u2, quote_imap(sbox))
                            im2.uid("store", u2, "+FLAGS.SILENT", "(\\Deleted)")
                            im2.expunge()
                    finally:
                        try:
                            im2.logout()
                        except Exception:
                            pass
                except Exception:
                    pass

        threading.Thread(target=_sync_siblings_imap, args=(sibling_targets, req.action), daemon=True).start()

    return {"ok": True, "action": req.action}


@app.get("/api/labels")
def list_labels(account_id: Optional[int] = None):
    conn = get_db()
    if account_id:
        rows = conn.execute(
            """
            SELECT l.*, a.name AS account_name, a.email AS account_email
            FROM labels l
            JOIN accounts a ON a.id = l.account_id
            WHERE l.account_id = ?
            ORDER BY l.name ASC
            """,
            (account_id,),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT l.*, a.name AS account_name, a.email AS account_email
            FROM labels l
            JOIN accounts a ON a.id = l.account_id
            ORDER BY l.name ASC
            """
        ).fetchall()
    conn.close()
    return {"labels": [dict(r) for r in rows]}


@app.post("/api/labels")
def create_label(req: LabelCreateRequest):
    name = req.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="نام برچسب نمی‌تواند خالی باشد.")
    full_name = f"{req.parent.strip()}/{name}" if (req.parent and req.parent.strip()) else name
    encoded_name = imap_utf7_encode(full_name)

    conn = get_db()
    account = conn.execute("SELECT * FROM accounts WHERE id = ?", (req.account_id,)).fetchone()
    if not account:
        conn.close()
        raise HTTPException(status_code=404, detail="اکانت یافت نشد.")

    try:
        imap = connect_imap(account)
        try:
            typ, resp = imap.create(quote_imap(encoded_name))
            if typ != "OK":
                raise HTTPException(status_code=400, detail=f"ساخت برچسب در سرور انجام نشد: {resp}")
        finally:
            try:
                imap.logout()
            except Exception:
                pass

        conn.execute(
            """
            INSERT INTO labels (account_id, name, imap_name, color, is_system)
            VALUES (?, ?, ?, ?, 0)
            ON CONFLICT(account_id, name) DO UPDATE SET color = excluded.color
            """,
            (account["id"], full_name, encoded_name, req.color or pick_label_color(full_name)),
        )
        conn.commit()
        with MAILBOX_CACHE_LOCK:
            MAILBOX_CACHE.pop(account["id"], None)
        row = conn.execute(
            "SELECT * FROM labels WHERE account_id = ? AND name = ?",
            (account["id"], full_name),
        ).fetchone()
        return {"label": dict(row)}
    finally:
        conn.close()


@app.post("/api/emails/{email_id}/labels")
def toggle_email_label(email_id: int, req: EmailLabelToggleRequest):
    conn = get_db()
    email_row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
    if not email_row:
        conn.close()
        raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
    account = conn.execute("SELECT * FROM accounts WHERE id = ?", (email_row["account_id"],)).fetchone()
    encoded_label = imap_utf7_encode(req.label_name)

    try:
        imap = connect_imap(account)
        try:
            imap.select(quote_imap(email_row["imap_mailbox"]))
            if account["is_gmail"]:
                cmd = "+X-GM-LABELS" if req.apply else "-X-GM-LABELS"
                typ, resp = imap.uid("store", email_row["uid"], cmd, f"({quote_imap(encoded_label)})")
                if typ != "OK":
                    raise HTTPException(status_code=400, detail=f"خطا در تغییر برچسب جیمیل: {resp}")
            else:
                if req.apply:
                    imap.uid("copy", email_row["uid"], quote_imap(encoded_label))
        finally:
            try:
                imap.logout()
            except Exception:
                pass

        current_labels = json.loads(email_row["labels_json"] or "[]")
        if req.apply and req.label_name not in current_labels:
            current_labels.append(req.label_name)
        elif not req.apply and req.label_name in current_labels:
            current_labels.remove(req.label_name)

        conn.execute(
            "UPDATE emails SET labels_json = ?, smart_checked = 1 WHERE id = ?",
            (json.dumps(current_labels, ensure_ascii=False), email_id),
        )
        conn.commit()
        return {"ok": True, "labels": current_labels}
    finally:
        conn.close()


def _get_user_downloads_dir() -> Path:
    """Returns the user's real OS Downloads folder (respects xdg-user-dir on Linux, ~/Downloads on macOS/Windows)."""
    if sys.platform.startswith("linux") and shutil.which("xdg-user-dir"):
        try:
            out = subprocess.check_output(["xdg-user-dir", "DOWNLOAD"], stderr=subprocess.DEVNULL, text=True, timeout=3).strip()
            if out and os.path.isdir(out):
                return Path(out)
        except Exception:
            pass
    dl = Path.home() / "Downloads"
    dl.mkdir(parents=True, exist_ok=True)
    return dl


def _sanitize_download_filename(name: str, fallback: str = "attachment") -> str:
    clean = re.sub(r'[\x00-\x1f/\\:*?"<>|]+', "_", (name or "").strip()).strip(". ")
    if not clean:
        clean = fallback
    return clean[:180]


def _unique_download_path(dl_dir: Path, filename: str) -> Path:
    safe = _sanitize_download_filename(filename)
    cand = dl_dir / safe
    if not cand.exists():
        return cand
    stem = cand.stem
    suffix = cand.suffix
    for n in range(1, 500):
        c2 = dl_dir / f"{stem} ({n}){suffix}"
        if not c2.exists():
            return c2
    return dl_dir / f"{stem}_{int(time.time())}{suffix}"


def _cache_attachments_from_raw(email_id: int, raw_bytes: bytes) -> None:
    """Caches attachment payloads on disk when an email body is fetched so clicking attachments is instant!"""
    try:
        msg = email.message_from_bytes(raw_bytes)
        if not msg.is_multipart():
            return
        idx = 0
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            disp = (part.get("Content-Disposition") or "").lower()
            filename = part.get_filename()
            if filename or "attachment" in disp:
                payload = part.get_payload(decode=True) or b""
                if len(payload) <= 35 * 1024 * 1024:
                    fname = decode_mime_header(filename) if filename else f"attachment-{idx}"
                    ctype = part.get_content_type() or "application/octet-stream"
                    bin_p = ATTACH_CACHE_DIR / f"{email_id}_{idx}.bin"
                    meta_p = ATTACH_CACHE_DIR / f"{email_id}_{idx}.json"
                    bin_p.write_bytes(payload)
                    meta_p.write_text(json.dumps({"filename": fname, "ctype": ctype}, ensure_ascii=False), encoding="utf-8")
            idx += 1
    except Exception:
        pass


def _load_attachment_bytes(email_id: int, part_index: int) -> Tuple[str, str, bytes]:
    """Loads (filename, content_type, bytes) from instant local cache or fetches once from IMAP and caches it."""
    bin_p = ATTACH_CACHE_DIR / f"{email_id}_{part_index}.bin"
    meta_p = ATTACH_CACHE_DIR / f"{email_id}_{part_index}.json"
    if bin_p.is_file() and meta_p.is_file():
        try:
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            return (
                str(meta.get("filename") or f"attachment-{part_index}"),
                str(meta.get("ctype") or "application/octet-stream"),
                bin_p.read_bytes(),
            )
        except Exception:
            pass

    conn = get_db()
    email_row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
    if not email_row:
        conn.close()
        raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
    account = conn.execute("SELECT * FROM accounts WHERE id = ?", (email_row["account_id"],)).fetchone()
    conn.close()
    if not account:
        raise HTTPException(status_code=404, detail="اکانت مرتبط یافت نشد.")

    imap = connect_imap(account)
    try:
        imap.select(quote_imap(email_row["imap_mailbox"]), readonly=True)
        typ, mdata = imap.uid("fetch", email_row["uid"], "(BODY.PEEK[])")
        if typ != "OK" or not mdata:
            raise HTTPException(status_code=404, detail="پیام در سرور یافت نشد.")
        raw_bytes = None
        for item in mdata:
            if isinstance(item, tuple) and len(item) >= 2:
                raw_bytes = item[1]
                break
        if not raw_bytes:
            raise HTTPException(status_code=404, detail="محتوای پیام دریافت نشد.")

        _cache_attachments_from_raw(email_id, raw_bytes)

        msg = email.message_from_bytes(raw_bytes)
        idx = 0
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            if idx == part_index:
                filename = decode_mime_header(part.get_filename()) or f"attachment-{part_index}"
                payload = part.get_payload(decode=True) or b""
                ctype = part.get_content_type() or "application/octet-stream"
                return filename, ctype, payload
            idx += 1
        raise HTTPException(status_code=404, detail="پیوست مورد نظر یافت نشد.")
    finally:
        try:
            imap.logout()
        except Exception:
            pass


class OpenLocalFileRequest(BaseModel):
    path: str
    reveal_folder: bool = False


@app.post("/api/open-local-file")
def open_local_downloaded_file(req: OpenLocalFileRequest):
    """Opens a downloaded attachment (or the Downloads folder) with the system's native app (strictly jailed to Downloads)."""
    dl_dir = _get_user_downloads_dir().resolve()
    target = dl_dir if req.reveal_folder else Path((req.path or "").strip()).expanduser().resolve()
    try:
        target.relative_to(dl_dir)
    except ValueError:
        raise HTTPException(status_code=403, detail="مسیر فایل خارج از پوشه دانلودها مجاز نیست.")
    if not target.exists():
        raise HTTPException(status_code=404, detail="فایل در پوشه دانلودها یافت نشد.")

    env = os.environ.copy()
    env.pop("CHROME_USER_DATA_DIR", None)
    try:
        if sys.platform == "win32":
            os.startfile(str(target))
        elif sys.platform == "darwin" and shutil.which("open"):
            subprocess.Popen(["open", str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        elif shutil.which("xdg-open"):
            subprocess.Popen(["xdg-open", str(target)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        elif shutil.which("gio"):
            subprocess.Popen(["gio", "open", str(target)], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        else:
            raise RuntimeError("ابزار باز کردن فایل در سیستم یافت نشد.")
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"خطا در باز کردن فایل: {exc}")
    return {"ok": True, "opened": str(target)}


@app.post("/api/emails/{email_id}/attachments/{part_index}/save-local")
def save_attachment_to_downloads(email_id: int, part_index: int):
    """Directly saves the email attachment to the user's Downloads folder and returns the exact path (no Chrome window!)."""
    filename, _ctype, payload = _load_attachment_bytes(email_id, part_index)
    dl_dir = _get_user_downloads_dir()
    dest = _unique_download_path(dl_dir, filename)
    dest.write_bytes(payload)
    return {
        "ok": True,
        "filename": dest.name,
        "saved_path": str(dest),
        "folder": str(dl_dir),
        "size": len(payload),
    }


@app.get("/api/emails/{email_id}/attachments/{part_index}")
def download_attachment(email_id: int, part_index: int):
    filename, ctype, payload = _load_attachment_bytes(email_id, part_index)
    safe_ascii = re.sub(r'[^\x20-\x7e]|["\\]', "_", filename) or f"attachment-{part_index}"
    utf8_quoted = urllib.parse.quote(filename, safe="")
    return Response(
        content=payload,
        media_type=ctype,
        headers={
            "Content-Disposition": f"attachment; filename=\"{safe_ascii}\"; filename*=UTF-8''{utf8_quoted}",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.get("/api/emails/{email_id}/cid/{cid_name}")
def download_cid_image(email_id: int, cid_name: str):
    conn = get_db()
    email_row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
    if not email_row:
        conn.close()
        raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
    account = conn.execute("SELECT * FROM accounts WHERE id = ?", (email_row["account_id"],)).fetchone()
    conn.close()

    target_cid = cid_name.strip("<>").lower()
    imap = connect_imap(account)
    try:
        imap.select(quote_imap(email_row["imap_mailbox"]), readonly=True)
        typ, mdata = imap.uid("fetch", email_row["uid"], "(BODY.PEEK[])")
        if typ != "OK" or not mdata:
            raise HTTPException(status_code=404, detail="پیام یافت نشد.")
        raw_bytes = None
        for item in mdata:
            if isinstance(item, tuple) and len(item) >= 2:
                raw_bytes = item[1]
                break
        if not raw_bytes:
            raise HTTPException(status_code=404, detail="محتوا یافت نشد.")
        msg = email.message_from_bytes(raw_bytes)
        for part in msg.walk():
            if part.get_content_maintype() == "multipart":
                continue
            part_cid = (part.get("Content-ID") or "").strip("<>").lower()
            if part_cid and part_cid == target_cid:
                payload = part.get_payload(decode=True) or b""
                ctype = part.get_content_type() or "image/png"
                return Response(content=payload, media_type=ctype)
        raise HTTPException(status_code=404, detail="تصویر داخلی یافت نشد.")
    finally:
        try:
            imap.logout()
        except Exception:
            pass

@app.post("/api/send")
async def send_email(
    account_id: int = Form(...),
    to: str = Form(...),
    cc: str = Form(""),
    bcc: str = Form(""),
    subject: str = Form(""),
    body_html: str = Form(""),
    body_text: str = Form(""),
    in_reply_to: str = Form(""),
    attachments: List[UploadFile] = File(default=[]),
):
    conn = get_db()
    account = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    if not account:
        conn.close()
        raise HTTPException(status_code=404, detail="اکانت فرستنده یافت نشد.")

    msg = EmailMessage()
    msg["From"] = f'{account["name"]} <{account["email"]}>'
    msg["To"] = to.strip()
    if cc.strip():
        msg["Cc"] = cc.strip()
    if subject.strip():
        msg["Subject"] = subject.strip()
    if in_reply_to.strip():
        msg["In-Reply-To"] = in_reply_to.strip()
        msg["References"] = in_reply_to.strip()

    plain = body_text.strip() or strip_html(body_html) or ""
    msg.set_content(plain)
    if body_html.strip():
        msg.add_alternative(body_html, subtype="html")

    for upload in attachments:
        data = await upload.read()
        if not data:
            continue
        ctype, _ = mimetypes.guess_type(upload.filename or "")
        maintype, subtype = (ctype.split("/", 1) if ctype else ("application", "octet-stream"))
        msg.add_attachment(data, maintype=maintype, subtype=subtype, filename=upload.filename or "file")

    all_recipients = [
        addr.strip()
        for field in (to, cc, bcc)
        for addr in re.split(r"[,;]+", field)
        if addr.strip()
    ]
    if not all_recipients:
        conn.close()
        raise HTTPException(status_code=400, detail="حداقل یک گیرنده وارد کنید.")

    try:
        ignore_ssl = bool(account["ignore_ssl"]) if "ignore_ssl" in account.keys() else False
        ctx = make_ssl_context(ignore_ssl)
        port = int(account["smtp_port"])
        auth_type = account["auth_type"] if "auth_type" in account.keys() else "password"

        def _smtp_auth(server_obj) -> None:
            if auth_type == "google_oauth":
                tok = refresh_google_access_token(account["id"])
                b64 = base64.b64encode(build_xoauth2_string(account["email"], tok)).decode("ascii")
                code, resp = server_obj.docmd("AUTH", "XOAUTH2 " + b64)
                if code != 235:
                    raise RuntimeError(f"SMTP XOAUTH2 failed ({code}): {resp}")
            else:
                server_obj.login(account["email"], account["password"])

        if port == 465:
            with smtplib.SMTP_SSL(account["smtp_host"], port, context=ctx, timeout=25) as server:
                _smtp_auth(server)
                server.send_message(msg, from_addr=account["email"], to_addrs=all_recipients)
        else:
            with smtplib.SMTP(account["smtp_host"], port, timeout=25) as server:
                server.ehlo()
                server.starttls(context=ctx)
                server.ehlo()
                _smtp_auth(server)
                server.send_message(msg, from_addr=account["email"], to_addrs=all_recipients)

        now_ts = int(time.time())
        extract_and_store_contacts(conn, to, now_ts)
        extract_and_store_contacts(conn, cc, now_ts)
        extract_and_store_contacts(conn, bcc, now_ts)
        conn.commit()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"خطا در ارسال ایمیل: {exc}")
    finally:
        conn.close()

    return {"ok": True, "sent_to": all_recipients}


# ---------------------------------------------------------------------------
# Static Frontend & PWA Assets
# ---------------------------------------------------------------------------

app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


NO_CACHE_HEADERS = {
    "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
    "Pragma": "no-cache",
    "Expires": "0",
}


@app.get("/", response_class=HTMLResponse)
def serve_index():
    return FileResponse(STATIC_DIR / "index.html", headers=NO_CACHE_HEADERS)


@app.get("/manifest.json")
def serve_manifest():
    brand_name, ui_lang, _ofa, _oen = get_brand_from_db()
    manifest_obj = {
        "name": brand_name,
        "short_name": brand_name,
        "description": "کلاینت ایمیل سه‌بعدی مدرن، فوق‌سریع و محلی با پشتیبانی از چند اکانت جیمیل",
        "start_url": "/",
        "display": "standalone",
        "background_color": "#eef1f5",
        "theme_color": "#344966",
        "icons": [
            {
                "src": "/static/icon-256.png",
                "sizes": "256x256",
                "type": "image/png",
                "purpose": "any maskable",
            },
            {
                "src": "/static/icon-128.png",
                "sizes": "128x128",
                "type": "image/png",
            }
        ],
    }
    return Response(
        content=json.dumps(manifest_obj, ensure_ascii=False, indent=2),
        media_type="application/manifest+json",
        headers=NO_CACHE_HEADERS,
    )


@app.get("/sw.js")
def serve_sw():
    return FileResponse(STATIC_DIR / "sw.js", media_type="application/javascript", headers=NO_CACHE_HEADERS)
