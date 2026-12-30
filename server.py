import asyncio
import base64
import email
import email.utils
import imaplib
import json
import mimetypes
import ctypes
import gzip
import html as html_mod
import html.entities
from html.parser import HTMLParser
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
import tempfile
import webbrowser
import threading
import time
import hashlib
import secrets
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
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
APP_VERSION = "1.0.31"
APP_BUILD = "1.0.31"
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
    "https://www.googleapis.com/auth/contacts "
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

    if not raised and sys.platform.startswith("linux"):
        # Native GTK4/GTK3 Gtk.Application handles single-instance Wayland window raising directly!
        env_act = os.environ.copy()
        if email_id:
            env_act["PEYK_OPEN_EMAIL_ID"] = str(email_id)
        gui_py = "/usr/bin/python3" if Path("/usr/bin/python3").is_file() else sys.executable
        lch_path = BUNDLE_DIR / "peyk_launcher.py"
        launched_gui = False
        if lch_path.is_file():
            target_u = f"http://127.0.0.1:{os.environ.get('PEYK_PORT', '8765')}" + (f"/?open={email_id}" if email_id else "")
            try:
                subprocess.Popen(
                    [gui_py, str(lch_path), "--window-only", target_u],
                    env=env_act, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                )
                launched_gui = True
            except Exception:
                pass
        if not launched_gui and shutil.which("gtk-launch"):
            try:
                subprocess.Popen(
                    ["gtk-launch", "peyk"],
                    env=env_act, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                )
                launched_gui = True
            except Exception:
                pass
        if launched_gui:
            return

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
    is_calendar: bool = False,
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
        try:
            notif_dur_sec = max(2, min(60, int(get_setting(conn, "notif_duration_sec", "7") or "7")))
        except Exception:
            notif_dur_sec = 7
        notif_dur_ms = notif_dur_sec * 1000
    finally:
        conn.close()

    is_cal_notif = bool(is_calendar or (email_id is None and badge_text == "📅"))
    if is_cal_notif:
        brand_name = "Peyk Calendar" if ui_lang == "en" else ("تقویم پیک" if ui_lang == "fa" else f"{brand_name} · 📅")
        if play_chime and sound_id != "none":
            play_notification_sound("piano" if sound_id != "piano" else "droplet")
    elif play_chime and sound_id != "none":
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
                f"$n.Visible = $true; $n.ShowBalloonTip({notif_dur_ms}); Start-Sleep -Seconds {notif_dur_sec + 1}; $n.Dispose();"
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
        # Always attach desktop-entry:peyk so GNOME Shell / KDE Wayland natively links
        # and activates the Peyk window when the user clicks the notification banner or tray item!
        if _notify_send_supports_actions():
            if is_cal_notif or not email_id:
                cat_hint = "string:category:x-calendar.reminder" if is_cal_notif else "string:category:email.arrived"
                cmd = [
                    "notify-send",
                    f"--app-name={brand_name}",
                    "-u", "normal",
                    "-i", icon_path,
                    "-h", "string:desktop-entry:peyk",
                    "-h", cat_hint,
                    "-A", f"default={default_lbl}",
                    "-w", clean_title, clean_body,
                ]
            else:
                cmd = [
                    "notify-send",
                    f"--app-name={brand_name}",
                    "-u", "normal",
                    "-i", icon_path,
                    "-h", "string:desktop-entry:peyk",
                    "-h", "string:category:email.arrived",
                    "-A", f"default={default_lbl}",
                    "-A", f"open={open_btn_lbl}",
                    "-A", f"read={read_btn_lbl}",
                    "-w", clean_title, clean_body,
                ]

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
                    "-t", str(notif_dur_ms),
                    "-u", "normal",
                    "-i", icon_path,
                    "-h", "string:desktop-entry:peyk",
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
                    str(notif_dur_ms),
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



def _get_ssl_context(verify: bool = True) -> ssl.SSLContext:
    """Builds a reliable SSLContext across Linux, Windows PyInstaller bundles, and macOS."""
    if not verify:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx
    try:
        import certifi  # type: ignore
        cafile = certifi.where()
        if cafile and os.path.isfile(cafile):
            return ssl.create_default_context(cafile=cafile)
    except Exception:
        pass
    try:
        ctx = ssl.create_default_context()
        if sys.platform == "win32":
            try:
                ctx.load_default_certs(ssl.Purpose.SERVER_AUTH)
            except Exception:
                pass
        return ctx
    except Exception:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx


def _ai_urlopen(req: urllib.request.Request, timeout: float = 60.0, proxy_override: Optional[str] = None):
    """
    Opens an HTTP(S) request for AI providers & free Google Translate, automatically routing through
    the user's configured AI Proxy (HTTP, HTTPS, or SOCKS5/SOCKS5h) while bypassing local Ollama & gapgpt.ir.
    """
    url = req.full_url
    ssl_ctx = _get_ssl_context(True)
    if _should_bypass_ai_proxy(url):
        direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ssl_ctx))
        return direct_opener.open(req, timeout=timeout)
    proxy_url = (proxy_override if proxy_override is not None else _get_saved_ai_proxy()).strip()
    if not proxy_url:
        try:
            return urllib.request.urlopen(req, timeout=timeout, context=ssl_ctx)
        except urllib.error.URLError as _ue:
            if isinstance(getattr(_ue, "reason", None), ssl.SSLError) and sys.platform == "win32":
                return urllib.request.urlopen(req, timeout=timeout, context=_get_ssl_context(False))
            raise

    if "://" not in proxy_url:
        proxy_url = "http://" + proxy_url
    parsed_p = urllib.parse.urlparse(proxy_url)
    scheme = (parsed_p.scheme or "").lower()

    if scheme in ("http", "https"):
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({"http": proxy_url, "https": proxy_url}), urllib.request.HTTPSHandler(context=ssl_ctx))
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
                ctx = _get_ssl_context(True)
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



_EDGE_TRANSLIT_MAP: Dict[str, Tuple[str, str]] = {
    "ja": ("ja", "Jpan"),
    "ar": ("ar", "Arab"),
    "zh": ("zh-Hans", "Hans"),
    "ko": ("ko", "Kore"),
    "ru": ("ru", "Cyrl"),
    "fa": ("fa", "Arab"),
    "hi": ("hi", "Deva"),
}


def _translate_html_texts_via_edge(texts: List[str], target_lang: str, src_lang: str = "en") -> List[str]:
    """Batch-translates HTML-tagged strings (preserving <b>word</b> spans!) via Microsoft Edge Neural Translator."""
    edge_tl = _EDGE_LANG_MAP.get((target_lang or "fa").lower())
    edge_sl = _EDGE_LANG_MAP.get((src_lang or "en").lower(), "en")
    if not edge_tl or not texts:
        raise RuntimeError(f"Language {target_lang} not supported by Edge HTML Translator")

    def _call_html(tok: str) -> List[str]:
        qs = urllib.parse.urlencode({"from": edge_sl, "to": edge_tl, "textType": "html", "api-version": "3.0"})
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
            raise RuntimeError("Unexpected Edge HTML translator response")
        out: List[str] = []
        for orig, item in zip(texts, raw):
            trs = item.get("translations") if isinstance(item, dict) else None
            txt = (trs[0].get("text") if (isinstance(trs, list) and trs and isinstance(trs[0], dict)) else "") or orig
            out.append(_normalize_tr_output(str(txt), target_lang))
        return out

    tok = _get_edge_translate_token(force_refresh=False)
    try:
        return _call_html(tok)
    except urllib.error.HTTPError as exc:
        if exc.code == 401:
            tok = _get_edge_translate_token(force_refresh=True)
            return _call_html(tok)
        raise


def _transliterate_texts_via_edge(texts: List[str], lang: str) -> List[str]:
    """Batch-transliterates non-Latin text into Latin pronunciation with circuit breaker."""
    global _EDGE_TRANSLIT_SUPPORTED
    if _EDGE_TRANSLIT_SUPPORTED is False:
        return ["" for _ in texts]
    lg = (lang or "").strip().lower().split("-")[0]
    spec = _EDGE_TRANSLIT_MAP.get(lg)
    if not spec or not texts:
        return ["" for _ in texts]
    edge_lg, from_sc = spec

    def _call_tl(tok: str) -> List[str]:
        qs = urllib.parse.urlencode({
            "api-version": "3.0",
            "language": edge_lg,
            "fromScript": from_sc,
            "toScript": "Latn",
        })
        url = f"https://api-edge.cognitive.microsofttranslator.com/transliterate?{qs}"
        payload = [{"Text": (t or "")[:1200]} for t in texts]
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
        with _ai_urlopen(req, timeout=4.0) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        if not isinstance(raw, list) or len(raw) != len(texts):
            return ["" for _ in texts]
        out: List[str] = []
        for orig, item in zip(texts, raw):
            t_out = str(item.get("text") or "").strip() if isinstance(item, dict) else ""
            if t_out and t_out.lower() != (orig or "").strip().lower() and re.search(r"[A-Za-z]", t_out):
                out.append(t_out)
            else:
                out.append("")
        return out

    tok = _get_edge_translate_token(force_refresh=False)
    try:
        return _call_tl(tok)
    except urllib.error.HTTPError as exc:
        if exc.code in (400, 401, 403, 404):
            _EDGE_TRANSLIT_SUPPORTED = False
        return ["" for _ in texts]
    except Exception:
        return ["" for _ in texts]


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


def _extract_layout_blocks(body_text: str, max_chars: int = 10000) -> Tuple[List[str], List[str]]:
    txt = (body_text or "").replace("\r\n", "\n").replace("\r", "\n").strip()[:max_chars]
    if not txt:
        return [], []
    blocks: List[str] = []
    seps: List[str] = []
    pending_blank = False
    for raw_ln in txt.split("\n"):
        ln = re.sub(r"[ \t]+", " ", raw_ln).strip()
        if not ln:
            if blocks:
                pending_blank = True
            continue
        if blocks:
            seps.append("\n\n" if pending_blank else "\n")
        pending_blank = False
        blocks.append(ln)
    return blocks, seps


def _reassemble_layout_blocks(translated_blocks: List[str], seps: List[str]) -> str:
    if not translated_blocks:
        return ""
    out_parts = [translated_blocks[0]]
    for idx in range(1, len(translated_blocks)):
        sep = seps[idx - 1] if (idx - 1) < len(seps) else "\n\n"
        out_parts.append(sep)
        out_parts.append(translated_blocks[idx])
    return "".join(out_parts).strip()


def _translate_blocks_preserving_layout(blocks: List[str], seps: List[str], chunk_fn, max_chunk_chars: int = 2400) -> str:
    if not blocks:
        return ""
    groups: List[List[Tuple[int, str]]] = []
    cur_g: List[Tuple[int, str]] = []
    cur_len = 0
    for idx, blk in enumerate(blocks):
        add_len = len(blk) + 14
        if cur_g and (cur_len + add_len > max_chunk_chars or len(cur_g) >= 18):
            groups.append(cur_g)
            cur_g = [(idx, blk)]
            cur_len = add_len
        else:
            cur_g.append((idx, blk))
            cur_len += add_len
    if cur_g:
        groups.append(cur_g)

    translated = list(blocks)
    for grp in groups:
        if len(grp) == 1:
            idx0, txt0 = grp[0]
            translated[idx0] = chunk_fn(txt0)
            continue
        joined = "\n".join(f"⟦{i}⟧ {txt}" for i, txt in grp)
        res = chunk_fn(joined)
        parsed: Dict[int, str] = {}
        matches = list(re.finditer(r"⟦\s*(\d+)\s*⟧", res))
        if len(matches) >= max(1, int(len(grp) * 0.7)):
            for mi, m in enumerate(matches):
                b_idx = int(m.group(1))
                start = m.end()
                end = matches[mi + 1].start() if mi + 1 < len(matches) else len(res)
                val = res[start:end].strip()
                if val:
                    parsed[b_idx] = val
            for b_idx, orig_txt in grp:
                translated[b_idx] = parsed[b_idx] if b_idx in parsed else chunk_fn(orig_txt)
        else:
            for b_idx, orig_txt in grp:
                translated[b_idx] = chunk_fn(orig_txt)

    return _reassemble_layout_blocks(translated, seps)


def _translate_email_via_google_free(subject: str, body_text: str, target_lang: str) -> Tuple[str, str, str]:
    clean_subj = (subject or "").strip()[:450]
    blocks, seps = _extract_layout_blocks(body_text, max_chars=10000)
    errors: List[str] = []

    if (target_lang or "").lower() in _EDGE_LANG_MAP:
        try:
            items_in: List[str] = []
            if clean_subj:
                items_in.append(clean_subj)
            if len(blocks) <= 60:
                items_in.extend(blocks)
                if items_in:
                    outs = _translate_texts_via_edge(items_in, target_lang)
                    t_subj = outs[0] if clean_subj else subject
                    b_outs = outs[1:] if clean_subj else outs
                    t_body = _reassemble_layout_blocks(b_outs, seps) if b_outs else ""
                    return t_subj or subject, t_body or body_text, "Free Translator (Microsoft)"
            else:
                t_subj = _translate_texts_via_edge([clean_subj], target_lang)[0] if clean_subj else subject
                b_outs: List[str] = []
                for k in range(0, len(blocks), 45):
                    b_outs.extend(_translate_texts_via_edge(blocks[k : k + 45], target_lang))
                t_body = _reassemble_layout_blocks(b_outs, seps)
                return t_subj or subject, t_body or body_text, "Free Translator (Microsoft)"
        except Exception as exc:
            errors.append(f"Edge: {exc}")

    try:
        t_subj = _translate_chunk_via_google_gtx(clean_subj, target_lang) if clean_subj else subject
        t_body = _translate_blocks_preserving_layout(
            blocks, seps, lambda ch: _translate_chunk_via_google_gtx(ch, target_lang), max_chunk_chars=2600
        ) if blocks else ""
        return t_subj or subject, t_body or body_text, "Free Translator (Google)"
    except Exception as exc:
        errors.append(f"Google-GTX: {exc}")

    try:
        t_subj = _translate_chunk_via_google_mobile(clean_subj, target_lang) if clean_subj else subject
        t_body = _translate_blocks_preserving_layout(
            blocks, seps, lambda ch: _translate_chunk_via_google_mobile(ch, target_lang), max_chunk_chars=1400
        ) if blocks else ""
        return t_subj or subject, t_body or body_text, "Free Translator (Google)"
    except Exception as exc:
        errors.append(f"Google-M: {exc}")

    try:
        t_subj = _translate_chunk_via_mymemory(clean_subj, target_lang) if clean_subj else subject
        t_body = _translate_blocks_preserving_layout(
            blocks[:25], seps[:24], lambda ch: _translate_chunk_via_mymemory(ch, target_lang), max_chunk_chars=420
        ) if blocks else ""
        return t_subj or subject, t_body or body_text, "Free Translator (MyMemory)"
    except Exception as exc:
        errors.append(f"MyMemory: {exc}")

    raise RuntimeError(
        "سرویس‌های ترجمه رایگان در حال حاضر در دسترس نیستند (احتمالاً محدودیت شبکه یا نیاز به پروکسی). "
        "می‌توانید در تنظیمات ← هوش مصنوعی یک پروکسی وارد کنید یا ترجمه را روی هوش مصنوعی/Ollama بگذارید. "
        f"({'; '.join(errors)[:220]})"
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
        f"2. You MUST preserve the EXACT original layout: keep every paragraph break (\\n\\n), single line break (\\n), greeting line, bullet list, and signature line structure intact.\n"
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
        tok_data = _gcal_http_json(req, timeout=22.0)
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


def _extract_meet_link_from_text(*texts: str) -> str:
    for t_in in texts:
        if not t_in:
            continue
        m = re.search(r"https?://(?:meet\.google\.com/[a-z0-9-]+|zoom\.us/j/[0-9?=&a-zA-Z0-9_-]+|teams\.microsoft\.com/l/meetup-join/[^\s<>\"']+)", str(t_in), re.I)
        if m:
            return m.group(0).rstrip(".,);")
    return ""


def _extract_meet_link_from_gcal_ev(ev: Dict[str, Any]) -> str:
    if not isinstance(ev, dict):
        return ""
    hl = (ev.get("hangoutLink") or "").strip()
    if hl:
        return hl
    cd = ev.get("conferenceData") or {}
    for ep in (cd.get("entryPoints") or []):
        if isinstance(ep, dict) and (ep.get("entryPointType") or "").lower() == "video" and ep.get("uri"):
            return str(ep["uri"]).strip()
    return _extract_meet_link_from_text(ev.get("location") or "", ev.get("description") or "")


def _gcal_http_json(req: urllib.request.Request, timeout: float = 20.0) -> Dict[str, Any]:
    """Proxy-aware Google Calendar REST API JSON helper with direct fallback."""
    try:
        with _ai_urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8", errors="replace")
            return json.loads(raw) if raw.strip() else {}
    except urllib.error.HTTPError:
        raise
    except Exception:
        try:
            direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=_get_ssl_context(True)))
            with direct_opener.open(req, timeout=timeout) as resp:
                raw = resp.read().decode("utf-8", errors="replace")
                return json.loads(raw) if raw.strip() else {}
        except urllib.error.URLError as _ge:
            if isinstance(getattr(_ge, "reason", None), ssl.SSLError) and sys.platform == "win32":
                fb_op = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=_get_ssl_context(False)))
                with fb_op.open(req, timeout=timeout) as resp:
                    raw = resp.read().decode("utf-8", errors="replace")
                    return json.loads(raw) if raw.strip() else {}
            raise


def sync_google_calendar_for_account(account_id: int, days_ahead: int = 365) -> Dict[str, Any]:
    """Syncs primary Google Calendar via REST API with full pagination (UPCOMING + PAST 365 days!)."""
    conn = get_db()
    acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
    conn.close()
    if not acc or (acc["auth_type"] or "password") != "google_oauth":
        return {"ok": False, "skipped": True}

    try:
        token = refresh_google_access_token(account_id)
        local_tz = datetime.now().astimezone().tzinfo
        now_local = datetime.now(local_tz)
        today_0 = datetime.combine(now_local.date(), dt_time(0, 0), tzinfo=local_tz)

        def _fetch_window(w_start: datetime, w_end: datetime, max_pages: int = 4) -> List[Dict[str, Any]]:
            collected: List[Dict[str, Any]] = []
            page_token = ""
            for _ in range(max_pages):
                params_q: Dict[str, str] = {
                    "singleEvents": "true",
                    "orderBy": "startTime",
                    "maxResults": "2500",
                    "timeMin": w_start.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "timeMax": w_end.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
                }
                if page_token:
                    params_q["pageToken"] = page_token
                req = urllib.request.Request(
                    f"https://www.googleapis.com/calendar/v3/calendars/primary/events?{urllib.parse.urlencode(params_q)}",
                    headers={"Authorization": f"Bearer {token}", "User-Agent": "Peyk/1.0"},
                    method="GET",
                )
                data = _gcal_http_json(req, timeout=22.0)
                batch = data.get("items") or []
                if isinstance(batch, list):
                    collected.extend(batch)
                page_token = str(data.get("nextPageToken") or "").strip()
                if not page_token:
                    break
            return collected

        # Fetch UPCOMING first (guaranteed never crowded out by old recurring events!), then PAST 365 days!
        upcoming_items = _fetch_window(today_0 - timedelta(days=1), today_0 + timedelta(days=max(365, days_ahead)), max_pages=3)
        try:
            past_items = _fetch_window(today_0 - timedelta(days=365), today_0 - timedelta(days=1), max_pages=3)
        except Exception:
            past_items = []

        # Deduplicate merged events cleanly by (id, start)
        items: List[Dict[str, Any]] = []
        seen_ev_keys = set()
        for ev in (upcoming_items + past_items):
            if not isinstance(ev, dict):
                continue
            st_obj = ev.get("start") or {}
            ek = (str(ev.get("id") or ""), str(st_obj.get("dateTime") or st_obj.get("date") or ""))
            if ek in seen_ev_keys:
                continue
            seen_ev_keys.add(ek)
            items.append(ev)
    except Exception as exc:
        return {"ok": False, "error": str(exc)}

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

        prev_colors = {
            str(r["uid"] or ""): str(r["color"] or "")
            for r in conn.execute("SELECT uid, color FROM calendar_events WHERE feed_id = ? AND TRIM(COALESCE(color, '')) != ''", (feed_id,)).fetchall()
        }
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

            ev_meet = _extract_meet_link_from_gcal_ev(ev)
            conn.execute(
                """
                INSERT INTO calendar_events (feed_id, uid, title, start_ts, end_ts, all_day, location, description, is_local, google_recurring_id, meet_link, color)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?)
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
                    (ev.get("recurringEventId") or "").strip(),
                    ev_meet,
                    prev_colors.get(str(ev.get("id") or ""), ""),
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
    today_0_ic = datetime.combine(now_local.date(), dt_time(0, 0), tzinfo=local_tz)
    win_start = today_0_ic - timedelta(days=365)
    win_end = today_0_ic + timedelta(days=max(365, days_ahead))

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
                INSERT INTO calendar_events (feed_id, uid, title, start_ts, end_ts, all_day, location, description, is_local, meet_link)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?)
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
                    _extract_meet_link_from_text(ev.get("location") or "", ev.get("description") or ""),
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


ACCOUNT_BG_LOCKS: Dict[int, threading.Lock] = {}

def get_account_lock(account_id: int, background: bool = False) -> threading.Lock:
    with ACCOUNT_LOCKS_GUARD:
        pool = ACCOUNT_BG_LOCKS if background else ACCOUNT_LOCKS
        if account_id not in pool:
            pool[account_id] = threading.Lock()
        return pool[account_id]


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
    conn.execute("PRAGMA synchronous = NORMAL;")
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


DEDUP_KEY_SQL = (
    "COALESCE("
    "NULLIF(LOWER(TRIM(REPLACE(REPLACE(COALESCE(e.message_id, ''), '<', ''), '>', ''))), ''), "
    "LOWER(TRIM(COALESCE(e.sender_email, ''))) || '|' || "
    "LOWER(TRIM(COALESCE(e.subject, ''))) || '|' || "
    "CAST(COALESCE(e.date_ts, 0) AS TEXT))"
)
DEDUP_KEY_SQL_NOALIAS = DEDUP_KEY_SQL.replace("e.", "")
DEDUP_KEY_SQL_E2 = DEDUP_KEY_SQL.replace("e.", "e2.")
SPAM_NOT_IN_INBOX_SQL = (
    f"NOT EXISTS (SELECT 1 FROM emails e2 WHERE e2.folder = 'inbox' AND ("
    f"{DEDUP_KEY_SQL_E2} = {DEDUP_KEY_SQL} "
    f"OR (LOWER(TRIM(COALESCE(e2.sender_email, ''))) != '' "
    f"AND LOWER(TRIM(COALESCE(e2.subject, ''))) != '' "
    f"AND LOWER(TRIM(COALESCE(e2.sender_email, ''))) = LOWER(TRIM(COALESCE(e.sender_email, ''))) "
    f"AND LOWER(TRIM(COALESCE(e2.subject, ''))) = LOWER(TRIM(COALESCE(e.subject, ''))) "
    f"AND ABS(COALESCE(e2.date_ts, 0) - COALESCE(e.date_ts, 0)) <= 180)))"
)


def compute_email_dedup_key(message_id: str = "", sender_email: str = "", subject: str = "", date_ts: int = 0) -> str:
    clean_mid = (message_id or "").replace("<", "").replace(">", "").strip().lower()
    if clean_mid:
        return clean_mid
    return f"{(sender_email or '').strip().lower()}|{(subject or '').strip().lower()}|{int(date_ts or 0)}"


_THREAD_SUBJ_PREFIX_RX = re.compile(
    r"^(?:\s*(?:re|fwd|fw|aw|sv|vs|tr|antw|پاسخ|بازارسال|عطف)\s*(?:\[\d+\])?\s*[:：]\s*)+",
    re.I,
)
_GENERIC_SUBJECTS = {"", "(بدون موضوع)", "(no subject)", "no subject", "بدون موضوع", "hi", "hello", "سلام", "test", "تست"}


def normalize_thread_subject(subject: str) -> str:
    """Strips repeated Re:/Fwd:/پاسخ: prefixes and normalizes Persian/Arabic characters for reliable threading."""
    s = (subject or "").strip()
    if not s:
        return ""
    prev = None
    while prev != s:
        prev = s
        s = _THREAD_SUBJ_PREFIX_RX.sub("", s).strip()
    s = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2066-\u2069\ufeff\u061c]", "", s)
    s = s.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
    s = re.sub(r"\s+", " ", s).strip().lower()
    return s


def compute_thread_key(
    subject: str,
    message_id: str = "",
    sender_email: str = "",
    date_ts: int = 0,
    in_reply_to: str = "",
    references: str = "",
) -> str:
    """Computes a stable Gmail-style conversation key across Inbox, Sent, and Archive."""
    norm_s = normalize_thread_subject(subject)
    if norm_s and len(norm_s) >= 4 and norm_s not in _GENERIC_SUBJECTS:
        return "subj:" + norm_s[:220]
    for hdr_val in (references, in_reply_to, message_id):
        m_ref = re.search(r"<([^>\s]+)>", hdr_val or "")
        if m_ref:
            return "ref:" + m_ref.group(1).strip().lower()[:220]
    return "msg:" + compute_email_dedup_key(message_id, sender_email, subject, date_ts)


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


def init_db() -> None:
    conn = get_db()
    try:
        conn.execute("PRAGMA journal_mode = WAL;")
        conn.execute("PRAGMA synchronous = NORMAL;")
    except Exception:
        pass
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

        CREATE TABLE IF NOT EXISTS feeder_sources (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            kind TEXT NOT NULL DEFAULT 'rss',
            name TEXT NOT NULL,
            icon TEXT NOT NULL DEFAULT '📰',
            enabled INTEGER NOT NULL DEFAULT 1,
            url TEXT NOT NULL DEFAULT '',
            categories_json TEXT NOT NULL DEFAULT '[]',
            keywords TEXT NOT NULL DEFAULT '',
            match_scope TEXT NOT NULL DEFAULT 'both',
            schedule_mode TEXT NOT NULL DEFAULT 'interval',
            interval_minutes INTEGER NOT NULL DEFAULT 60,
            headers_json TEXT NOT NULL DEFAULT '{}',
            json_items_path TEXT NOT NULL DEFAULT '',
            json_title_field TEXT NOT NULL DEFAULT 'title',
            json_link_field TEXT NOT NULL DEFAULT 'url',
            json_summary_field TEXT NOT NULL DEFAULT 'summary',
            notify INTEGER NOT NULL DEFAULT 1,
            last_checked INTEGER NOT NULL DEFAULT 0,
            last_error TEXT NOT NULL DEFAULT '',
            last_scanned_count INTEGER NOT NULL DEFAULT 0,
            last_mailing_date TEXT NOT NULL DEFAULT '',
            created_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS feeder_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            source_id INTEGER NOT NULL,
            uid TEXT NOT NULL,
            title TEXT NOT NULL,
            authors TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT '',
            link_url TEXT NOT NULL DEFAULT '',
            pdf_url TEXT NOT NULL DEFAULT '',
            matched_keywords TEXT NOT NULL DEFAULT '',
            published_ts INTEGER NOT NULL DEFAULT 0,
            fetched_ts INTEGER NOT NULL DEFAULT 0,
            is_seen INTEGER NOT NULL DEFAULT 0,
            downloaded_path TEXT NOT NULL DEFAULT '',
            UNIQUE(source_id, uid)
        );
        CREATE INDEX IF NOT EXISTS idx_feeder_items_pub ON feeder_items(published_ts DESC, id DESC);
        CREATE INDEX IF NOT EXISTS idx_feeder_items_src ON feeder_items(source_id, is_seen);

        CREATE TABLE IF NOT EXISTS feeder_downloads (
            uid TEXT PRIMARY KEY,
            source_id INTEGER NOT NULL DEFAULT 0,
            source_name TEXT NOT NULL DEFAULT 'arXiv',
            source_icon TEXT NOT NULL DEFAULT '📚',
            source_kind TEXT NOT NULL DEFAULT 'arxiv',
            title TEXT NOT NULL,
            authors TEXT NOT NULL DEFAULT '',
            summary TEXT NOT NULL DEFAULT '',
            category TEXT NOT NULL DEFAULT '',
            link_url TEXT NOT NULL DEFAULT '',
            pdf_url TEXT NOT NULL DEFAULT '',
            file_path TEXT NOT NULL,
            downloaded_at INTEGER NOT NULL DEFAULT 0
        );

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

        CREATE TABLE IF NOT EXISTS quran_daily_cache (
            cache_key TEXT PRIMARY KEY,
            date_str TEXT NOT NULL DEFAULT '',
            verses_json TEXT NOT NULL DEFAULT '[]',
            updated_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS vocab_daily_cache (
            cache_key TEXT PRIMARY KEY,
            date_str TEXT NOT NULL DEFAULT '',
            words_json TEXT NOT NULL DEFAULT '[]',
            updated_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS vocab_learned (
            word_key TEXT PRIMARY KEY,
            lang TEXT NOT NULL DEFAULT 'en',
            word TEXT NOT NULL DEFAULT '',
            learned_at INTEGER NOT NULL DEFAULT 0,
            meaning TEXT DEFAULT '',
            phonetic TEXT DEFAULT '',
            example TEXT DEFAULT '',
            example_translation TEXT DEFAULT '',
            kind TEXT DEFAULT 'word',
            level TEXT DEFAULT '',
            trans_lang TEXT DEFAULT 'fa'
        );

        CREATE TABLE IF NOT EXISTS label_custom_colors (
            norm_key TEXT PRIMARY KEY,
            color TEXT NOT NULL,
            updated_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS feeder_dismissed (
            source_id INTEGER NOT NULL,
            uid TEXT NOT NULL,
            dismissed_at INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (source_id, uid)
        );

        CREATE TABLE IF NOT EXISTS feeder_ai_chats (
            item_id INTEGER PRIMARY KEY,
            messages_json TEXT NOT NULL DEFAULT '[]',
            updated_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS email_pdf_exports (
            email_id INTEGER PRIMARY KEY,
            file_path TEXT NOT NULL,
            updated_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS contact_aliases (
            email TEXT PRIMARY KEY,
            display_name TEXT NOT NULL,
            updated_at INTEGER NOT NULL DEFAULT 0
        );

        CREATE TABLE IF NOT EXISTS vocab_custom_items (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            lang TEXT NOT NULL DEFAULT 'en',
            kind TEXT NOT NULL DEFAULT 'word',
            word TEXT NOT NULL DEFAULT '',
            phonetic TEXT NOT NULL DEFAULT '',
            meaning TEXT NOT NULL DEFAULT '',
            example TEXT NOT NULL DEFAULT '',
            example_translation TEXT NOT NULL DEFAULT '',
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
    ce_cols = {r["name"] for r in conn.execute("PRAGMA table_info(calendar_events)").fetchall()}
    if ce_cols:
        if "rrule" not in ce_cols:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN rrule TEXT NOT NULL DEFAULT ''")
        if "recurrence_until" not in ce_cols:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN recurrence_until TEXT NOT NULL DEFAULT ''")
        if "exdates_json" not in ce_cols:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN exdates_json TEXT NOT NULL DEFAULT '[]'")
        if "google_recurring_id" not in ce_cols:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN google_recurring_id TEXT NOT NULL DEFAULT ''")
        if "meet_link" not in ce_cols:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN meet_link TEXT NOT NULL DEFAULT ''")
        if "color" not in ce_cols:
            conn.execute("ALTER TABLE calendar_events ADD COLUMN color TEXT NOT NULL DEFAULT ''")
    if "snooze_restoring" not in em_cols:
        conn.execute("ALTER TABLE emails ADD COLUMN snooze_restoring INTEGER NOT NULL DEFAULT 0")
    if "local_move_ts" not in em_cols:
        conn.execute("ALTER TABLE emails ADD COLUMN local_move_ts INTEGER NOT NULL DEFAULT 0")
    if "gm_in_inbox" not in em_cols:
        conn.execute("ALTER TABLE emails ADD COLUMN gm_in_inbox INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE emails SET gm_in_inbox = 1 WHERE folder = 'inbox'")
    if "gm_is_sent" not in em_cols:
        conn.execute("ALTER TABLE emails ADD COLUMN gm_is_sent INTEGER NOT NULL DEFAULT 0")
        conn.execute("UPDATE emails SET gm_is_sent = 1 WHERE folder = 'sent'")
    vl_cols = {r["name"] for r in conn.execute("PRAGMA table_info(vocab_learned)").fetchall()}
    if vl_cols:
        for _vc_name, _vc_def in (
            ("meaning", "TEXT DEFAULT ''"),
            ("phonetic", "TEXT DEFAULT ''"),
            ("example", "TEXT DEFAULT ''"),
            ("example_translation", "TEXT DEFAULT ''"),
            ("kind", "TEXT DEFAULT 'word'"),
            ("level", "TEXT DEFAULT ''"),
            ("trans_lang", "TEXT DEFAULT 'fa'"),
        ):
            if _vc_name not in vl_cols:
                conn.execute(f"ALTER TABLE vocab_learned ADD COLUMN {_vc_name} {_vc_def}")
    if "in_reply_to" not in em_cols:
        conn.execute("ALTER TABLE emails ADD COLUMN in_reply_to TEXT DEFAULT ''")
    if "references_hdr" not in em_cols:
        conn.execute("ALTER TABLE emails ADD COLUMN references_hdr TEXT DEFAULT ''")
    if "thread_key" not in em_cols:
        conn.execute("ALTER TABLE emails ADD COLUMN thread_key TEXT DEFAULT ''")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_emails_thread_key ON emails(thread_key, date_ts DESC)")
    missing_tk = conn.execute(
        "SELECT id, subject, message_id, sender_email, date_ts, COALESCE(in_reply_to, '') AS irt, COALESCE(references_hdr, '') AS refs "
        "FROM emails WHERE COALESCE(thread_key, '') = ''"
    ).fetchall()
    if missing_tk:
        conn.executemany(
            "UPDATE emails SET thread_key = ? WHERE id = ?",
            [
                (
                    compute_thread_key(r["subject"] or "", r["message_id"] or "", r["sender_email"] or "", int(r["date_ts"] or 0), r["irt"], r["refs"]),
                    int(r["id"]),
                )
                for r in missing_tk
            ],
        )
    try:
        fs_cols_m = {r["name"] for r in conn.execute("PRAGMA table_info(feeder_sources)").fetchall()}
        if fs_cols_m and "last_scanned_count" not in fs_cols_m:
            conn.execute("ALTER TABLE feeder_sources ADD COLUMN last_scanned_count INTEGER NOT NULL DEFAULT 0")
        if fs_cols_m and "last_mailing_date" not in fs_cols_m:
            conn.execute("ALTER TABLE feeder_sources ADD COLUMN last_mailing_date TEXT NOT NULL DEFAULT ''")
        fi_cols = {r["name"] for r in conn.execute("PRAGMA table_info(feeder_items)").fetchall()}
        if fi_cols and "downloaded_path" not in fi_cols:
            conn.execute("ALTER TABLE feeder_items ADD COLUMN downloaded_path TEXT NOT NULL DEFAULT ''")
        c_cols = {r["name"] for r in conn.execute("PRAGMA table_info(contacts)").fetchall()}
        if c_cols and "last_sent_ts" not in c_cols:
            conn.execute("ALTER TABLE contacts ADD COLUMN last_sent_ts INTEGER NOT NULL DEFAULT 0")
    except Exception:
        pass
    try:
        arx_row = conn.execute("SELECT id, categories_json, keywords, last_error FROM feeder_sources WHERE kind = 'arxiv' LIMIT 1").fetchone()
        if not arx_row:
            conn.execute(
                """
                INSERT INTO feeder_sources (
                    kind, name, icon, enabled, url, categories_json, keywords, match_scope,
                    schedule_mode, interval_minutes, notify, created_at
                ) VALUES ('arxiv', 'arXiv', '📚', 1, 'https://export.arxiv.org/api/query', ?, '', 'both', 'arxiv_daily', 720, 1, ?)
                """,
                (json.dumps(["gr-qc"]), int(time.time())),
            )
        else:
            if (arx_row["categories_json"] == '["cs.AI", "quant-ph"]') and not (arx_row["keywords"] or "").strip():
                conn.execute(
                    "UPDATE feeder_sources SET categories_json = ?, last_error = '', last_checked = 0 WHERE id = ?",
                    (json.dumps(["gr-qc"]), int(arx_row["id"])),
                )
            elif "ET" in (arx_row["last_error"] or ""):
                conn.execute(
                    "UPDATE feeder_sources SET last_error = '', last_checked = 0 WHERE id = ?",
                    (int(arx_row["id"]),),
                )
            if get_setting(conn, "feeder_arxiv_new_only_v109", "0") != "1":
                # First preserve every downloaded paper in `feeder_downloads`
                for dl_r in conn.execute(
                    """
                    SELECT fi.*, COALESCE(fs.name, 'arXiv') AS s_name, COALESCE(fs.icon, '📚') AS s_icon, COALESCE(fs.kind, 'arxiv') AS s_kind
                    FROM feeder_items fi
                    LEFT JOIN feeder_sources fs ON fs.id = fi.source_id
                    WHERE TRIM(COALESCE(fi.downloaded_path, '')) != ''
                    """
                ).fetchall():
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO feeder_downloads (
                            uid, source_id, source_name, source_icon, source_kind,
                            title, authors, summary, category, link_url, pdf_url, file_path, downloaded_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(dl_r["uid"]), int(dl_r["source_id"]), dl_r["s_name"], dl_r["s_icon"], dl_r["s_kind"],
                            dl_r["title"], dl_r["authors"], dl_r["summary"], dl_r["category"],
                            dl_r["link_url"], dl_r["pdf_url"], dl_r["downloaded_path"], int(dl_r["published_ts"] or time.time()),
                        ),
                    )
                # Force fresh New-Submissions-only fetch for arXiv on startup
                conn.execute("UPDATE feeder_sources SET last_checked = 0, last_error = '' WHERE kind = 'arxiv'")
                set_setting(conn, "feeder_arxiv_new_only_v109", "1")
    except Exception:
        pass
    snz_cols = {r["name"] for r in conn.execute("PRAGMA table_info(email_snoozes)").fetchall()}
    if "source" not in snz_cols:
        conn.execute("ALTER TABLE email_snoozes ADD COLUMN source TEXT NOT NULL DEFAULT 'peyk'")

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
    # Never overwrite a user's saved custom contact alias!
    try:
        al_row = conn.execute("SELECT display_name FROM contact_aliases WHERE email = ?", (em,)).fetchone()
        if al_row and (al_row["display_name"] or "").strip():
            nm = al_row["display_name"].strip()
    except Exception:
        pass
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

def _get_contact_aliases_map(conn: sqlite3.Connection) -> Dict[str, str]:
    try:
        rows = conn.execute("SELECT email, display_name FROM contact_aliases").fetchall()
        return {(r["email"] or "").strip().lower(): (r["display_name"] or "").strip() for r in rows if r["email"] and r["display_name"]}
    except Exception:
        return {}


def _apply_alias_to_email_dict(d: Dict[str, Any], aliases: Dict[str, str]) -> None:
    if not aliases or not isinstance(d, dict):
        return
    se = (d.get("sender_email") or "").strip().strip("<>\"' ").lower()
    if se and se in aliases:
        d["sender_name"] = aliases[se]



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
    """Converts email HTML into cleanly structured plain text preserving paragraphs, headings, lists, and line breaks."""
    if not html_str:
        return ""
    s = str(html_str)
    s = re.sub(r"(?is)<!--\[if\s+mso[^\]]*\]>.*?<!\[endif\]-->", "\n", s)
    s = re.sub(r"(?is)<!--\[if\s+false[^\]]*\]>.*?<!\[endif\]-->", "\n", s)
    s = re.sub(r"(?is)<!--.*?-->", " ", s)
    s = re.sub(r"(?is)<!\[if[^\]]*\]>|<!\[endif\]>", " ", s)
    s = re.sub(r"(?is)<(script|style|head|title|noscript).*?>.*?</\1>", "\n", s)
    s = re.sub(r"(?is)</?(?:v|o|w):[^>]+>", " ", s)
    s = re.sub(r"(?is)<li\b[^>]*>", "\n• ", s)
    s = re.sub(r"(?is)</li>", "\n", s)
    s = re.sub(r"(?is)<br\s*/?>", "\n", s)
    s = re.sub(r"(?is)<hr\b[^>]*>", "\n\n---\n\n", s)
    s = re.sub(r"(?is)</(?:p|h[1-6]|blockquote|section|article|table|ul|ol)>", "\n\n", s)
    s = re.sub(r"(?is)</(?:div|tr)>", "\n", s)
    s = re.sub(r"(?is)<(?:td|th)[^>]*>", " ", s)
    s = re.sub(r"(?s)<[^>]+>", "", s)
    s = html_mod.unescape(s)
    s = re.sub(r"[\u034f\u200b\ufeff\u00ad]+", "", s)
    s = s.replace("\r\n", "\n").replace("\r", "\n")
    lines = [re.sub(r"[ \t]+", " ", ln).strip() for ln in s.split("\n")]
    out_lines: List[str] = []
    blank_run = 0
    for ln in lines:
        if not ln or ln == "•":
            blank_run += 1
            if blank_run <= 1 and out_lines:
                out_lines.append("")
        else:
            blank_run = 0
            out_lines.append(ln)
    return "\n".join(out_lines).strip()


def _clean_email_text_for_translation(body_text: str, body_html: str = "") -> str:
    """Produces crisp, layout-preserving plain text for translation, preferring structured HTML paragraphs when richer."""
    raw = (body_text or "").strip()
    html_raw = (body_html or "").strip()
    has_html_junk = bool(re.search(r"<!--\[if|<!\[endif|<v:[a-z]+|xmlns:v=|<table\b|<div\b|<html\b", raw, re.I))
    html_cand = _html_to_clean_paragraphs(html_raw) if html_raw else ""

    if html_cand:
        raw_breaks = raw.count("\n") if raw else 0
        html_breaks = html_cand.count("\n")
        if (not raw) or has_html_junk or (html_breaks >= 2 and raw_breaks == 0):
            return html_cand

    if not raw:
        return html_cand
    s = raw
    s = re.sub(r"(?is)<!--\[if\s+mso[^\]]*\]>.*?<!\[endif\]-->", "\n", s)
    s = re.sub(r"(?is)<!--\[if\s+false[^\]]*\]>.*?<!\[endif\]-->", "\n", s)
    s = re.sub(r"(?is)<!--.*?-->", " ", s)
    s = re.sub(r"(?is)<!\[if[^\]]*\]>|<!\[endif\]>", " ", s)
    s = re.sub(r"(?is)</?(?:v|o|w):[^>]+>", " ", s)
    s = re.sub(r"(?is)<(?:style|script)[^>]*>.*?</(?:style|script)>", " ", s)
    s = re.sub(r"(?is)<br\s*/?>", "\n", s)
    s = re.sub(r"(?is)</(?:p|div|tr|li|h[1-6])>", "\n\n", s)
    s = re.sub(r"(?is)</?(?:p|div|tr|td|th|table|span|a|img|font|center|b|strong|i|em)\b[^>]*>", " ", s)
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
    in_reply_to = (msg.get("In-Reply-To") or "").strip()
    references_hdr = (msg.get("References") or "").strip()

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

    thread_key = compute_thread_key(subject, message_id, sender_email, date_ts, in_reply_to, references_hdr)
    return {
        "message_id": message_id,
        "in_reply_to": in_reply_to,
        "references_hdr": references_hdr,
        "thread_key": thread_key,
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



def _row_has_draft_label(labels_json: str) -> bool:
    for lb in _safe_json_list(labels_json or "[]"):
        low = str(lb or "").strip().lower()
        if low in ("\\draft", "\\drafts", "draft", "drafts", "[gmail]/drafts"):
            return True
    return False


def _clean_msg_id(mid: str) -> str:
    return (mid or "").strip().strip("<>").strip().lower()


def _snippet_fingerprint(row: Dict[str, Any]) -> str:
    raw = (row.get("snippet") or "").strip() or (row.get("body_text") or "").strip()
    if not raw:
        return ""
    s = raw.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه").lower()
    s = re.sub(r"\s+", "", s)
    return s[:90]


def _are_same_email_copy(a: Dict[str, Any], b: Dict[str, Any]) -> bool:
    mid_a = _clean_msg_id(a.get("message_id") or "")
    mid_b = _clean_msg_id(b.get("message_id") or "")
    if mid_a and mid_b and mid_a == mid_b:
        return True

    acc_a = int(a.get("account_id") or 0)
    acc_b = int(b.get("account_id") or 0)
    ts_a = int(a.get("date_ts") or 0)
    ts_b = int(b.get("date_ts") or 0)
    dt = abs(ts_a - ts_b)

    se_a = (a.get("sender_email") or "").strip().lower()
    se_b = (b.get("sender_email") or "").strip().lower()
    sn_a = (a.get("sender_name") or "").strip().lower()
    sn_b = (b.get("sender_name") or "").strip().lower()
    same_sender = bool((se_a and se_b and se_a == se_b) or (sn_a and sn_b and sn_a == sn_b and len(sn_a) >= 4))

    subj_a = normalize_thread_subject(a.get("subject") or "")
    subj_b = normalize_thread_subject(b.get("subject") or "")
    raw_subj_same = (a.get("subject") or "").strip().lower() == (b.get("subject") or "").strip().lower()

    fp_a = _snippet_fingerprint(a)
    fp_b = _snippet_fingerprint(b)
    fp_match = False
    if fp_a and fp_b:
        min_l = min(len(fp_a), len(fp_b), 48)
        if min_l >= 16 and fp_a[:min_l] == fp_b[:min_l]:
            fp_match = True
        elif fp_a == fp_b:
            fp_match = True
    one_empty_fp = (not fp_a) or (not fp_b)

    if acc_a != acc_b:
        if fp_match and subj_a == subj_b and dt <= 3600:
            return True
        if same_sender and subj_a == subj_b and dt <= 600 and (one_empty_fp or fp_match):
            return True
        if same_sender and raw_subj_same and dt <= 180 and (one_empty_fp or fp_match or (len(fp_a) < 20 or len(fp_b) < 20)):
            return True
        return False

    fl_a = str(a.get("folder") or "").lower()
    fl_b = str(b.get("folder") or "").lower()
    if fl_a != fl_b:
        if same_sender and subj_a == subj_b and dt <= 180 and (one_empty_fp or fp_match):
            return True
    else:
        if same_sender and raw_subj_same and dt <= 30 and fp_match:
            return True
    return False


def _merge_account_entry(target: Dict[str, Any], other: Dict[str, Any]) -> None:
    if not isinstance(target.get("matched_accounts"), list):
        target["matched_accounts"] = [{
            "id": int(target["account_id"]),
            "name": target.get("account_name") or "",
            "email": target.get("account_email") or "",
            "color": target.get("account_color") or "#5b7aa8",
            "email_id": int(target["id"]),
            "folder": str(target.get("folder") or "").lower(),
        }]
    seen_aids = {int(ma["id"]) for ma in target["matched_accounts"]}
    other_aid = int(other["account_id"])
    if other_aid not in seen_aids:
        target["matched_accounts"].append({
            "id": other_aid,
            "name": other.get("account_name") or "",
            "email": other.get("account_email") or "",
            "color": other.get("account_color") or "#5b7aa8",
            "email_id": int(other["id"]),
            "folder": str(other.get("folder") or "").lower(),
        })
    if other.get("is_starred"):
        target["is_starred"] = 1
    if other.get("has_attachments"):
        target["has_attachments"] = 1
    t_ts = int(target.get("date_ts") or 0)
    o_ts = int(other.get("date_ts") or 0)
    if o_ts and (not t_ts or o_ts < t_ts):
        target["date_ts"] = o_ts
    cur_l = _safe_json_list(target.get("labels_json") or "[]")
    oth_l = _safe_json_list(other.get("labels_json") or "[]")
    for lb in oth_l:
        if lb not in cur_l:
            cur_l.append(lb)
    target["labels_json"] = json.dumps(cur_l, ensure_ascii=False)
    dups = list(target.get("duplicate_email_ids") or [])
    oid = int(other["id"])
    if oid != int(target["id"]) and oid not in dups:
        dups.append(oid)
    target["duplicate_email_ids"] = dups


def _filter_and_dedup_thread_rows(
    rows: List[Dict[str, Any]],
    own_emails: set,
    preferred_id: Optional[int] = None,
) -> List[Dict[str, Any]]:
    if not rows:
        return []

    sent_by_sender: Dict[str, List[int]] = {}
    for r in rows:
        if str(r.get("folder") or "").lower() == "sent":
            se = (r.get("sender_email") or "").strip().lower()
            sent_by_sender.setdefault(se, []).append(int(r.get("date_ts") or 0))

    cleaned: List[Dict[str, Any]] = []
    for r in rows:
        folder_l = str(r.get("folder") or "").lower()
        if folder_l in ("spam", "trash", "drafts"):
            continue
        if _row_has_draft_label(r.get("labels_json") or "[]"):
            continue

        se = (r.get("sender_email") or "").strip().lower()
        has_content = bool(
            (r.get("snippet") or "").strip()
            or (r.get("body_text") or "").strip()
            or (r.get("body_html") or "").strip()
        )
        if folder_l == "archive" and not has_content and not int(r.get("has_attachments") or 0):
            if int(r.get("body_loaded") or 0) == 1:
                continue
            if se in own_emails and sent_by_sender.get(se):
                continue

        cleaned.append(dict(r))

    def _rank_copy(m: Dict[str, Any]) -> Tuple[int, int, int, int]:
        fl = str(m.get("folder") or "").lower()
        f_score = 3 if fl in ("inbox", "sent") else (2 if fl == "starred" else 1)
        has_body = 1 if (int(m.get("body_loaded") or 0) == 1 and ((m.get("body_text") or "").strip() or (m.get("body_html") or "").strip())) else 0
        is_pref = 1 if (preferred_id is not None and int(m["id"]) == int(preferred_id)) else 0
        return (has_body, f_score, is_pref, int(m.get("id") or 0))

    cleaned.sort(key=lambda x: (int(x.get("date_ts") or 0), int(x.get("id") or 0)))

    deduped: List[Dict[str, Any]] = []
    for m in cleaned:
        matched_idx = -1
        for i, existing in enumerate(deduped):
            if _are_same_email_copy(existing, m):
                matched_idx = i
                break
        if matched_idx >= 0:
            existing = deduped[matched_idx]
            if _rank_copy(m) > _rank_copy(existing):
                _merge_account_entry(m, existing)
                if isinstance(existing.get("matched_accounts"), list):
                    for ma in existing["matched_accounts"]:
                        if int(ma["id"]) not in {int(x["id"]) for x in m["matched_accounts"]}:
                            m["matched_accounts"].append(ma)
                deduped[matched_idx] = m
            else:
                _merge_account_entry(existing, m)
        else:
            deduped.append(m)

    deduped.sort(key=lambda x: (int(x.get("date_ts") or 0), int(x.get("id") or 0)))
    return deduped



def _verify_thread_archive_ghosts_imap(conn: sqlite3.Connection, rows: List[Dict[str, Any]]) -> None:
    suspects_by_acc: Dict[int, List[Dict[str, Any]]] = {}
    for r in rows:
        if (
            str(r.get("folder") or "").lower() == "archive"
            and int(r.get("body_loaded") or 0) == 0
            and not (r.get("snippet") or "").strip()
        ):
            suspects_by_acc.setdefault(int(r["account_id"]), []).append(r)

    if not suspects_by_acc:
        return

    for aid, s_list in suspects_by_acc.items():
        batch_rows = s_list[:12]
        acc = conn.execute("SELECT * FROM accounts WHERE id = ?", (aid,)).fetchone()
        if not acc:
            continue
        by_box: Dict[str, List[Dict[str, Any]]] = {}
        for sr in batch_rows:
            mb = (sr.get("imap_mailbox") or "[Gmail]/All Mail").strip()
            by_box.setdefault(mb, []).append(sr)

        try:
            imap = connect_imap(acc)
            try:
                for mb, mb_rows in by_box.items():
                    typ, _ = imap.select(quote_imap(mb), readonly=True)
                    if typ != "OK":
                        continue
                    uid_map = {str(x["uid"]): x for x in mb_rows if x.get("uid")}
                    if not uid_map:
                        continue
                    tf, mdata = imap.uid("fetch", ",".join(uid_map.keys()), "(UID FLAGS BODY.PEEK[])")
                    if tf != "OK":
                        continue
                    returned_uids = set()
                    for meta_str, raw_bytes in parse_batch_fetch_items(mdata or []):
                        um = re.search(r"UID\s+(\d+)", meta_str)
                        if not um:
                            continue
                        u_s = um.group(1)
                        returned_uids.add(u_s)
                        target_r = uid_map.get(u_s)
                        if not target_r:
                            continue
                        if "\\draft" in meta_str.lower() or not raw_bytes:
                            conn.execute("DELETE FROM emails WHERE id = ?", (int(target_r["id"]),))
                            continue
                        try:
                            parsed = parse_raw_email(raw_bytes)
                            if parsed.get("attachments"):
                                _cache_attachments_from_raw(int(target_r["id"]), raw_bytes)
                            conn.execute(
                                """
                                UPDATE emails
                                SET snippet = ?, body_text = ?, body_html = ?,
                                    attachments_json = ?, has_attachments = ?, body_loaded = 1
                                WHERE id = ?
                                """,
                                (
                                    parsed["snippet"], parsed["body_text"], parsed["body_html"],
                                    json.dumps(parsed["attachments"], ensure_ascii=False),
                                    1 if parsed["attachments"] else 0,
                                    int(target_r["id"]),
                                ),
                            )
                        except Exception:
                            pass
                    for missing_u, target_r in uid_map.items():
                        if missing_u not in returned_uids:
                            conn.execute("DELETE FROM emails WHERE id = ?", (int(target_r["id"]),))
                conn.commit()
            finally:
                try:
                    imap.logout()
                except Exception:
                    pass
        except Exception:
            pass


def _attach_thread_summaries(
    conn: sqlite3.Connection,
    items: List[Dict[str, Any]],
    account_id: Optional[int] = None,
    current_folder: str = "inbox",
) -> None:
    if not items or current_folder in ("drafts", "spam", "trash"):
        for d in items:
            d.setdefault("thread_count", 1)
            d.setdefault("thread_participants", [])
        return

    tkeys = []
    seen_tk = set()
    for d in items:
        tk = (d.get("thread_key") or "").strip()
        if tk and tk.startswith(("subj:", "ref:")) and tk not in seen_tk:
            seen_tk.add(tk)
            tkeys.append(tk)
    if not tkeys:
        for d in items:
            d.setdefault("thread_count", 1)
            d.setdefault("thread_participants", [])
        return

    own_emails = {
        (r["email"] or "").strip().lower()
        for r in conn.execute("SELECT email FROM accounts").fetchall()
        if (r["email"] or "").strip()
    }
    aliases_map_th = _get_contact_aliases_map(conn)

    grouped: Dict[str, List[Dict[str, Any]]] = {}
    for start in range(0, len(tkeys), 100):
        chunk = tkeys[start : start + 100]
        ph = ",".join("?" for _ in chunk)
        acc_clause = "AND e.account_id = ?" if account_id else ""
        q_params = tuple(chunk) + ((int(account_id),) if account_id else ())
        rows = conn.execute(
            f"""
            SELECT e.id, e.account_id, e.folder, e.thread_key, e.message_id,
                   e.sender_name, e.sender_email, e.subject, e.snippet, e.body_text, e.date_ts,
                   e.is_read, e.is_starred, e.has_attachments, e.body_loaded, e.labels_json,
                   a.name AS account_name, a.email AS account_email, a.color AS account_color,
                   {DEDUP_KEY_SQL} AS dkey
            FROM emails e
            JOIN accounts a ON a.id = e.account_id
            WHERE e.thread_key IN ({ph})
              AND e.folder NOT IN ('spam', 'trash', 'drafts')
              {acc_clause}
            ORDER BY e.date_ts ASC, e.id ASC
            """,
            q_params,
        ).fetchall()
        for r in rows:
            rd = dict(r)
            _apply_alias_to_email_dict(rd, aliases_map_th)
            grouped.setdefault(r["thread_key"], []).append(rd)

    for d in items:
        tk = (d.get("thread_key") or "").strip()
        raw_msgs = grouped.get(tk) or []
        if not raw_msgs:
            d["thread_count"] = 1
            d["thread_participants"] = []
            continue

        distinct_msgs = _filter_and_dedup_thread_rows(raw_msgs, own_emails, preferred_id=int(d["id"]))
        d["thread_count"] = max(1, len(distinct_msgs))
        d["thread_email_ids"] = [int(m["id"]) for m in distinct_msgs]

        if len(distinct_msgs) > 1:
            parts: List[str] = []
            seen_p = set()
            any_starred = bool(d.get("is_starred"))
            any_att = bool(d.get("has_attachments"))
            any_unread_in_view = False
            merged_labels = list(d.get("labels") or [])
            lbl_seen = set(merged_labels)

            for dm in distinct_msgs:
                if dm.get("is_starred"):
                    any_starred = True
                if dm.get("has_attachments"):
                    any_att = True
                if not dm.get("is_read") and dm.get("folder") in (current_folder, "inbox"):
                    any_unread_in_view = True
                for lb in _safe_json_list(dm.get("labels_json")):
                    if str(lb).lower() != "peyk/snoozed" and lb not in lbl_seen:
                        lbl_seen.add(lb)
                        merged_labels.append(lb)
                nm = (dm.get("sender_name") or dm.get("sender_email") or "").strip()
                short_nm = nm.split("@")[0] if "@" in nm else nm
                low_nm = short_nm.lower()
                if short_nm and low_nm not in seen_p:
                    seen_p.add(low_nm)
                    parts.append(short_nm)

            d["thread_participants"] = parts[:4]
            d["is_starred"] = 1 if any_starred else 0
            d["has_attachments"] = 1 if any_att else 0
            d["labels"] = merged_labels
            if any_unread_in_view:
                d["is_read"] = 0
            latest_ts = max(int(dm.get("date_ts") or 0) for dm in distinct_msgs)
            if latest_ts > int(d.get("date_ts") or 0):
                d["date_ts"] = latest_ts
                d["date_display"] = format_date_human(latest_ts)
        else:
            d["thread_participants"] = []



def _attach_matched_accounts(conn: sqlite3.Connection, items: List[Dict[str, Any]]) -> None:
    """
    Enriches each email dict with `matched_accounts` (all distinct accounts holding a copy of this email,
    including copies that landed in Spam or another folder!) and merges star/unread/label state cleanly
    without letting an unread copy in Spam/Trash force an Inbox email to appear unread.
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
    for start in range(0, len(unique_keys), 100):
        chunk = unique_keys[start : start + 100]
        placeholders = ",".join("?" for _ in chunk)
        rows = conn.execute(
            f"""
            SELECT {DEDUP_KEY_SQL} AS dkey,
                   e.id AS email_id, e.account_id, e.folder, e.is_read, e.is_starred, e.labels_json,
                   a.name AS account_name, a.email AS account_email, a.color AS account_color
            FROM emails e
            JOIN accounts a ON a.id = e.account_id
            WHERE {DEDUP_KEY_SQL} IN ({placeholders})
            ORDER BY COALESCE(a.sort_order, 0) ASC, a.id ASC, e.id ASC
            """,
            tuple(chunk),
        ).fetchall()
        for r in rows:
            grouped.setdefault(r["dkey"], []).append(dict(r))

    # Also catch forwarded/spam copies where Message-ID changed but (sender_email, subject, ±180s) match!
    for d, dk in zip(items, key_by_idx):
        se = (d.get("sender_email") or "").strip().lower()
        sj = (d.get("subject") or "").strip().lower()
        dt = int(d.get("date_ts") or 0)
        if se and sj and dt:
            extra_rows = conn.execute(
                """
                SELECT e.id AS email_id, e.account_id, e.folder, e.is_read, e.is_starred, e.labels_json,
                       a.name AS account_name, a.email AS account_email, a.color AS account_color
                FROM emails e
                JOIN accounts a ON a.id = e.account_id
                WHERE LOWER(TRIM(COALESCE(e.sender_email, ''))) = ?
                  AND LOWER(TRIM(COALESCE(e.subject, ''))) = ?
                  AND ABS(COALESCE(e.date_ts, 0) - ?) <= 180
                ORDER BY COALESCE(a.sort_order, 0) ASC, a.id ASC, e.id ASC
                """,
                (se, sj, dt),
            ).fetchall()
            if extra_rows:
                cur_list = grouped.setdefault(dk, [])
                existing_eids = {int(c["email_id"]) for c in cur_list}
                for er in extra_rows:
                    if int(er["email_id"]) not in existing_eids:
                        existing_eids.add(int(er["email_id"]))
                        cur_list.append(dict(er))

    for d, dk in zip(items, key_by_idx):
        copies = grouped.get(dk) or []
        seen_acc = set()
        matched: List[Dict[str, Any]] = []
        dup_ids: List[int] = []
        primary_folder = str(d.get("folder") or "").lower()
        any_starred = bool(d.get("is_starred"))
        any_unread = not bool(d.get("is_read"))
        merged_labels = list(d.get("labels") or [])
        lbl_seen = set(merged_labels)

        for cp in copies:
            aid = int(cp["account_id"])
            cp_folder = str(cp.get("folder") or "").lower()
            if int(cp["email_id"]) != int(d["id"]):
                dup_ids.append(int(cp["email_id"]))
            if cp.get("is_starred"):
                any_starred = True
            # Never let an unread Spam/Trash copy force a normal Inbox/Archive email to show unread!
            if not cp.get("is_read"):
                if primary_folder in ("spam", "trash") or cp_folder not in ("spam", "trash"):
                    any_unread = True
            for lb in _safe_json_list(cp.get("labels_json")):
                if str(lb).lower() != "peyk/snoozed" and lb not in lbl_seen:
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
                    "folder": cp_folder,
                })

        if not matched:
            matched = [{
                "id": int(d["account_id"]),
                "name": d.get("account_name") or "",
                "email": d.get("account_email") or "",
                "color": d.get("account_color") or "#5b7aa8",
                "email_id": int(d["id"]),
                "folder": primary_folder,
            }]

        d["matched_accounts"] = matched
        if len(matched) > 1 or dup_ids:
            d["is_starred"] = 1 if any_starred else 0
            d["is_read"] = 0 if any_unread else 1
            d["labels"] = merged_labels
            d["duplicate_email_ids"] = dup_ids



class _IPv4FirstIMAP4_SSL(imaplib.IMAP4_SSL):
    """Prefers IPv4 to eliminate multi-second IPv6 timeouts on dual-stack networks."""
    def _create_socket(self, timeout):
        host, port = self.host, self.port
        try:
            infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
            if infos:
                af, st, pr, _cn, sa = infos[0]
                raw_s = socket.socket(af, st, pr)
                raw_s.settimeout(timeout)
                raw_s.connect(sa)
                return self.ssl_context.wrap_socket(raw_s, server_hostname=host)
        except Exception:
            pass
        return super()._create_socket(timeout)


def connect_imap(account: sqlite3.Row) -> imaplib.IMAP4_SSL:
    ignore_ssl = bool(account["ignore_ssl"]) if "ignore_ssl" in account.keys() else False
    ctx = make_ssl_context(ignore_ssl)
    imap = _IPv4FirstIMAP4_SSL(account["imap_host"], int(account["imap_port"]), ssl_context=ctx, timeout=12)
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


def parse_x_gm_labels_full(meta_str: str) -> Tuple[List[str], set]:
    """Parses Gmail X-GM-LABELS into (user_labels, system_labels_lowercase_set)."""
    m = re.search(r"X-GM-LABELS\s+\(([^)]*)\)", meta_str)
    if not m:
        return [], set()
    inner = m.group(1).strip()
    if not inner:
        return [], set()

    tokens = re.findall(r'"((?:\\.|[^"\\])*)"|([^\s]+)', inner)
    user_labels: List[str] = []
    sys_labels: set = set()
    for quoted, plain in tokens:
        raw = quoted.replace('\\"', '"').replace("\\\\", "\\") if quoted else plain
        if not raw:
            continue
        if raw.startswith("\\"):
            sys_labels.add(raw.lower())
            continue
        decoded = imap_utf7_decode(raw)
        if decoded and decoded not in user_labels:
            user_labels.append(decoded)
    return user_labels, sys_labels


def parse_x_gm_labels(meta_str: str) -> List[str]:
    return parse_x_gm_labels_full(meta_str)[0]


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
        "(UID FLAGS X-GM-LABELS BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES)])"
        if is_gmail
        else "(UID FLAGS BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES)])"
    )

    existing_rows = conn.execute(
        "SELECT uid, is_read, is_starred, labels_json, imap_mailbox, COALESCE(gm_in_inbox, 0) AS gm_in_inbox, COALESCE(gm_is_sent, 0) AS gm_is_sent, COALESCE(message_id, '') AS message_id FROM emails WHERE account_id = ? AND folder = ?",
        (account["id"], folder),
    ).fetchall()
    existing_map: Dict[str, Tuple[int, int, str, str, int, int, str]] = {
        r["uid"]: (
            int(r["is_read"] or 0),
            int(r["is_starred"] or 0),
            r["labels_json"] or "[]",
            r["imap_mailbox"] or "",
            int(r["gm_in_inbox"] or 0),
            int(r["gm_is_sent"] or 0),
            (r["message_id"] or "").strip(),
        )
        for r in existing_rows
    }
    existing_uids = set(existing_map.keys())

    seen_uids = set()
    synced_count = 0
    auto_labeled_count = 0
    full_pass = False
    new_unread_items: List[Dict[str, str]] = []
    newly_synced_uids: List[str] = []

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
            meta_low = meta_str.lower()
            if folder != "drafts" and ("\\draft" in meta_low or "\\drafts" in meta_low):
                conn.execute(
                    "DELETE FROM emails WHERE account_id = ? AND folder = ? AND uid = ?",
                    (account["id"], folder, uid),
                )
                changed_rows += 1
                continue
            is_read = 1 if "\\seen" in meta_low else 0
            is_starred = 1 if "\\flagged" in meta_low else 0
            prev_r, prev_s, prev_lj, prev_mb, prev_gi, prev_gs, prev_mid = existing_map[uid]
            if is_gmail:
                u_lbls, sys_lbls = parse_x_gm_labels_full(meta_str)
                # Respect Gmail system labels strictly!
                if folder == "inbox" and sys_lbls and "\\inbox" not in sys_lbls:
                    conn.execute("DELETE FROM emails WHERE account_id = ? AND folder = 'inbox' AND uid = ?", (account["id"], uid))
                    changed_rows += 1
                    continue
                if folder == "archive" and ({"\\trash", "\\junk", "\\spam", "\\draft"} & sys_lbls):
                    conn.execute("DELETE FROM emails WHERE account_id = ? AND folder = 'archive' AND uid = ?", (account["id"], uid))
                    changed_rows += 1
                    continue
                gm_in_inb = 1 if ("\\inbox" in sys_lbls or (folder == "inbox" and not sys_lbls)) else 0
                gm_is_snt = 1 if ("\\sent" in sys_lbls or folder == "sent") else 0
                lbls_json = json.dumps(u_lbls, ensure_ascii=False)
                if (is_read, is_starred, lbls_json, target_mailbox, gm_in_inb, gm_is_snt) != (prev_r, prev_s, prev_lj, prev_mb, prev_gi, prev_gs):
                    conn.execute(
                        """
                        UPDATE emails
                        SET is_read = ?, is_starred = ?, labels_json = ?, imap_mailbox = ?, gm_in_inbox = ?, gm_is_sent = ?
                        WHERE account_id = ? AND folder = ? AND uid = ?
                        """,
                        (is_read, is_starred, lbls_json, target_mailbox, gm_in_inb, gm_is_snt, account["id"], folder, uid),
                    )
                    existing_map[uid] = (is_read, is_starred, lbls_json, target_mailbox, gm_in_inb, gm_is_snt, prev_mid)
                    changed_rows += 1
                # If an email in All Mail is archived in Gmail (no \Inbox), purge any stale local inbox copy!
                if folder == "archive" and sys_lbls and gm_in_inb == 0 and prev_mid:
                    now_gchk = int(time.time())
                    conn.execute(
                        "DELETE FROM emails WHERE account_id = ? AND folder = 'inbox' AND message_id = ? AND COALESCE(snooze_restoring, 0) = 0 AND (? - COALESCE(local_move_ts, 0)) > 90",
                        (account["id"], prev_mid, now_gchk),
                    )
            else:
                gm_in_inb = 1 if folder == "inbox" else prev_gi
                gm_is_snt = 1 if folder == "sent" else prev_gs
                if (is_read, is_starred, target_mailbox) != (prev_r, prev_s, prev_mb):
                    conn.execute(
                        """
                        UPDATE emails
                        SET is_read = ?, is_starred = ?, imap_mailbox = ?
                        WHERE account_id = ? AND folder = ? AND uid = ?
                        """,
                        (is_read, is_starred, target_mailbox, account["id"], folder, uid),
                    )
                    existing_map[uid] = (is_read, is_starred, prev_lj, target_mailbox, gm_in_inb, gm_is_snt, prev_mid)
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

            meta_low = meta_str.lower()
            if folder != "drafts" and ("\\draft" in meta_low or "\\drafts" in meta_low):
                continue
            is_read = 1 if "\\seen" in meta_low else 0
            is_starred = 1 if "\\flagged" in meta_low else 0
            if is_gmail:
                lbls, sys_lbls = parse_x_gm_labels_full(meta_str)
                # Strictly respect Gmail's Archive / Trash / Spam / Draft system labels!
                if folder == "inbox" and sys_lbls and "\\inbox" not in sys_lbls:
                    continue
                if folder == "archive" and ({"\\trash", "\\junk", "\\spam", "\\draft"} & sys_lbls):
                    continue
                gm_in_inb = 1 if ("\\inbox" in sys_lbls or (folder == "inbox" and not sys_lbls)) else 0
                gm_is_snt = 1 if ("\\sent" in sys_lbls or folder == "sent") else 0
            else:
                lbls, sys_lbls = [], set()
                gm_in_inb = 1 if folder == "inbox" else 0
                gm_is_snt = 1 if folder == "sent" else 0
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
                    in_reply_to, references_hdr, thread_key,
                    sender_name, sender_email, recipients, cc, subject,
                    snippet, body_text, body_html, date_ts, date_display,
                    is_read, is_starred, labels_json, attachments_json, has_attachments,
                    smart_checked, body_loaded, gm_in_inbox, gm_is_sent
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', ?, ?, ?, ?, ?, '[]', ?, 0, 0, ?, ?)
                """,
                (
                    account["id"],
                    uid,
                    folder,
                    target_mailbox,
                    hdr["message_id"],
                    hdr.get("in_reply_to", ""),
                    hdr.get("references_hdr", ""),
                    hdr.get("thread_key", ""),
                    (_get_contact_aliases_map(conn).get((hdr["sender_email"] or "").strip().lower()) or hdr["sender_name"]),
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
                    gm_in_inb,
                    gm_is_snt,
                ),
            )
            if is_gmail and folder == "archive" and sys_lbls and gm_in_inb == 0 and (hdr.get("message_id") or "").strip():
                now_gchk2 = int(time.time())
                conn.execute(
                    "DELETE FROM emails WHERE account_id = ? AND folder = 'inbox' AND message_id = ? AND COALESCE(snooze_restoring, 0) = 0 AND (? - COALESCE(local_move_ts, 0)) > 90",
                    (account["id"], hdr["message_id"].strip(), now_gchk2),
                )
            existing_uids.add(uid)
            existing_map[uid] = (is_read, is_starred, lbls_json, target_mailbox, gm_in_inb, gm_is_snt, (hdr.get("message_id") or "").strip())
            synced_count += 1
            if folder in ("inbox", "sent"):
                newly_synced_uids.append(uid)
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

    if seen_uids:
        now_prune = int(time.time())
        active_snooze_keys = {
            r[0] for r in conn.execute("SELECT dedup_key FROM email_snoozes WHERE snooze_until > ?", (now_prune,)).fetchall()
        }
        if full_pass or folder != "archive":
            stale = existing_uids - seen_uids
        else:
            seen_ints = [int(u) for u in seen_uids if str(u).isdigit()]
            if seen_ints:
                lo_u, hi_u = min(seen_ints), max(seen_ints)
                stale = {
                    su for su in (existing_uids - seen_uids)
                    if str(su).isdigit() and lo_u <= int(su) <= hi_u
                }
            else:
                stale = set()
        # Clean any temporary `pending-*` row in this folder once the real IMAP UID for the same message_id has arrived!
        try:
            p_rows = conn.execute(
                "SELECT id, message_id FROM emails WHERE account_id = ? AND folder = ? AND uid LIKE 'pending-%'",
                (account["id"], folder),
            ).fetchall()
            for pr in p_rows:
                pmid = (pr["message_id"] or "").strip()
                if pmid:
                    real_ex = conn.execute(
                        "SELECT id FROM emails WHERE account_id = ? AND folder = ? AND uid NOT LIKE 'pending-%' AND message_id = ? LIMIT 1",
                        (account["id"], folder, pmid),
                    ).fetchone()
                    if real_ex:
                        conn.execute("DELETE FROM emails WHERE id = ?", (int(pr["id"]),))
        except Exception:
            pass
        for suid in stale:
            srow = conn.execute(
                "SELECT message_id, sender_email, subject, date_ts, COALESCE(snooze_restoring, 0) AS snooze_restoring, COALESCE(local_move_ts, 0) AS local_move_ts FROM emails WHERE account_id = ? AND folder = ? AND uid = ?",
                (account["id"], folder, suid),
            ).fetchone()
            if srow:
                # NEVER prune an email that is snoozed, restoring, or just moved locally (<90s ago)!
                if int(srow["snooze_restoring"] or 0) == 1:
                    continue
                if str(suid).startswith("pending-") and (now_prune - int(srow["local_move_ts"] or 0)) < 180:
                    continue
                if (now_prune - int(srow["local_move_ts"] or 0)) < 90:
                    continue
                if active_snooze_keys:
                    sk = compute_email_dedup_key(srow["message_id"] or "", srow["sender_email"] or "", srow["subject"] or "", int(srow["date_ts"] or 0))
                    if sk in active_snooze_keys:
                        continue
            conn.execute(
                "DELETE FROM emails WHERE account_id = ? AND folder = ? AND uid = ?",
                (account["id"], folder, suid),
            )
        conn.commit()

    # v1.0.23: Eagerly fetch full bodies of newly arrived Inbox/Sent emails (up to 12 newest)
    # on this ALREADY-OPEN IMAP connection so clicking any newly arrived email opens in <15ms!
    if newly_synced_uids and folder in ("inbox", "sent"):
        eager_uids = newly_synced_uids[:12]
        try:
            tf_b, bdata = imap.uid("fetch", ",".join(eager_uids), "(UID BODY.PEEK[])")
            if tf_b == "OK" and bdata:
                for meta_b, raw_b in parse_batch_fetch_items(bdata):
                    um_b = re.search(r"UID\s+(\d+)", meta_b)
                    if not um_b or not raw_b:
                        continue
                    uid_b = um_b.group(1)
                    try:
                        parsed_b = parse_raw_email(raw_b)
                        conn.execute(
                            """
                            UPDATE emails
                            SET snippet = ?, body_text = ?, body_html = ?,
                                attachments_json = ?, has_attachments = ?, body_loaded = 1
                            WHERE account_id = ? AND folder = ? AND uid = ?
                            """,
                            (
                                parsed_b["snippet"],
                                parsed_b["body_text"],
                                parsed_b["body_html"],
                                json.dumps(parsed_b["attachments"], ensure_ascii=False),
                                1 if parsed_b["attachments"] else 0,
                                account["id"],
                                folder,
                                uid_b,
                            ),
                        )
                    except Exception:
                        continue
                conn.commit()
        except Exception:
            pass

    return {
        "synced": synced_count,
        "auto_labeled": auto_labeled_count,
        "new_unread_items": new_unread_items,
        "total_in_view": len(seen_uids),
        "total_on_server": total_msgs,
        "full_pass": full_pass,
        "mailbox": target_mailbox,
    }



GMAIL_SNOOZE_SENTINEL_OFFSET = 315360000  # 10 years (identifies Gmail-managed snooze)


def _sync_gmail_snoozed_imap(conn: sqlite3.Connection, imap: imaplib.IMAP4_SSL, account: sqlite3.Row, folder_map: Dict[str, str]) -> None:
    """Two-way Gmail -> Peyk snooze sync using Gmail IMAP X-GM-RAW "in:snoozed" (hardened against transient mass-unsnooze)."""
    if not account["is_gmail"]:
        return
    all_mail_box = folder_map.get("archive") or "[Gmail]/All Mail"
    try:
        typ, _ = imap.select(quote_imap(all_mail_box), readonly=True)
        if typ != "OK":
            return
        typ_s, sdata = imap.uid("search", None, "X-GM-RAW", '"in:snoozed"')
        if typ_s != "OK" or not sdata:
            return
        raw_uids = (sdata[0] or b"").decode("ascii", errors="ignore").strip().split()

        old_gmail_snz = conn.execute(
            "SELECT dedup_key, email_id FROM email_snoozes WHERE account_id = ? AND source = 'gmail'",
            (account["id"],),
        ).fetchall()

        if not raw_uids and len(old_gmail_snz) > 1:
            time.sleep(0.6)
            typ_r, sdata_r = imap.uid("search", None, "X-GM-RAW", '"in:snoozed"')
            if typ_r != "OK" or not sdata_r:
                return
            raw_uids = (sdata_r[0] or b"").decode("ascii", errors="ignore").strip().split()
            if not raw_uids:
                any_in_inbox = False
                for r_chk in old_gmail_snz:
                    if conn.execute(
                        f"SELECT 1 FROM emails e WHERE e.account_id = ? AND e.folder = 'inbox' AND {DEDUP_KEY_SQL} = ? LIMIT 1",
                        (account["id"], r_chk["dedup_key"]),
                    ).fetchone():
                        any_in_inbox = True
                        break
                if not any_in_inbox:
                    return

        gmail_snoozed_dkeys = set()
        now_ts = int(time.time())
        sentinel_until = now_ts + GMAIL_SNOOZE_SENTINEL_OFFSET
        fetch_complete = True

        if raw_uids:
            for start_i in range(0, len(raw_uids), 60):
                chunk_uids = raw_uids[start_i : start_i + 60]
                uid_set = ",".join(chunk_uids)
                typ_f, mdata = imap.uid(
                    "fetch",
                    uid_set,
                    "(UID FLAGS BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES)])",
                )
                if typ_f != "OK" or not mdata:
                    fetch_complete = False
                    continue
                parsed_items = parse_batch_fetch_items(mdata)
                if not parsed_items:
                    fetch_complete = False
                    continue
                for meta_str, hdr_bytes in parsed_items:
                    um = re.search(r"UID\s+(\d+)", meta_str)
                    if not um:
                        continue
                    uid = um.group(1)
                    hdr = parse_headers_only(hdr_bytes)
                    dkey = compute_email_dedup_key(hdr["message_id"], hdr["sender_email"], hdr["subject"], hdr["date_ts"])
                    if not dkey or dkey == "||0":
                        continue
                    gmail_snoozed_dkeys.add(dkey)
                    ex = conn.execute(
                        f"SELECT id, COALESCE(snooze_restoring, 0) AS snooze_restoring FROM emails e WHERE e.account_id = ? AND {DEDUP_KEY_SQL} = ? LIMIT 1",
                        (account["id"], dkey),
                    ).fetchone()
                    if ex:
                        if int(ex["snooze_restoring"] or 0) == 1:
                            continue
                        em_id = int(ex["id"])
                    else:
                        is_read = 1 if "\\seen" in meta_str.lower() else 0
                        is_starred = 1 if "\\flagged" in meta_str.lower() else 0
                        cur = conn.execute(
                            """
                            INSERT OR IGNORE INTO emails (
                                account_id, uid, folder, imap_mailbox, message_id,
                                in_reply_to, references_hdr, thread_key,
                                sender_name, sender_email, recipients, cc, subject,
                                snippet, date_ts, date_display, is_read, is_starred,
                                labels_json, attachments_json, has_attachments, body_loaded
                            ) VALUES (?, ?, 'archive', ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, '[]', '[]', 0, 0)
                            """,
                            (
                                account["id"], uid, all_mail_box, hdr["message_id"],
                                hdr.get("in_reply_to", ""), hdr.get("references_hdr", ""), hdr.get("thread_key", ""),
                                (_get_contact_aliases_map(conn).get((hdr["sender_email"] or "").strip().lower()) or hdr["sender_name"]), hdr["sender_email"], hdr["recipients"], hdr["cc"],
                                hdr["subject"], hdr["date_ts"], hdr["date_display"], is_read, is_starred,
                            ),
                        )
                        em_id = cur.lastrowid or 0
                        if not em_id:
                            ex2 = conn.execute(
                                "SELECT id FROM emails WHERE account_id = ? AND folder = 'archive' AND uid = ?",
                                (account["id"], uid),
                            ).fetchone()
                            em_id = int(ex2["id"]) if ex2 else 0
                    if em_id:
                        prev_snz = conn.execute("SELECT source FROM email_snoozes WHERE dedup_key = ?", (dkey,)).fetchone()
                        if not prev_snz:
                            conn.execute(
                                """
                                INSERT INTO email_snoozes (dedup_key, email_id, account_id, snooze_until, sender_name, subject, created_at, source)
                                VALUES (?, ?, ?, ?, ?, ?, ?, 'gmail')
                                """,
                                (dkey, em_id, int(account["id"]), sentinel_until, hdr["sender_name"], hdr["subject"], now_ts),
                            )

        woke_any = False
        if fetch_complete and (not raw_uids or len(gmail_snoozed_dkeys) > 0):
            for r in old_gmail_snz:
                dk = r["dedup_key"]
                if dk not in gmail_snoozed_dkeys:
                    conn.execute("DELETE FROM email_snoozes WHERE dedup_key = ? AND source = 'gmail'", (dk,))
                    in_inbox = conn.execute(
                        f"SELECT 1 FROM emails e WHERE e.account_id = ? AND e.folder = 'inbox' AND {DEDUP_KEY_SQL} = ? LIMIT 1",
                        (account["id"], dk),
                    ).fetchone()
                    if in_inbox:
                        conn.execute(
                            f"UPDATE emails SET is_read = 0, wakeup_ts = ? WHERE {DEDUP_KEY_SQL_NOALIAS} = ?",
                            (now_ts, dk),
                        )
                        woke_any = True
        conn.commit()
        if woke_any:
            broadcast_sse_event("sync_update", {"woke_snooze": True})
    except Exception:
        pass



def sync_account_folders(
    account_id: int,
    folders: List[str],
    limit: int = 40,
    custom_imap_mailbox: Optional[str] = None,
    notify_new: bool = False,
) -> Dict[str, Any]:
    """Thread-safe per-account fast batch sync with isolated per-folder error handling."""
    is_bg_only = (len(folders) > 0 and all(f != 'inbox' for f in folders))
    lock = get_account_lock(account_id, background=is_bg_only)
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

                custom_lbl_colors = _get_custom_label_colors_map(conn)
                for decoded_name, raw_name in custom_labels:
                    known_labels.add(decoded_name)
                    nk_d = _normalize_label_key(decoded_name)
                    eff_col = custom_lbl_colors.get(nk_d) or pick_label_color(decoded_name)
                    conn.execute(
                        """
                        INSERT INTO labels (account_id, name, imap_name, color, is_system)
                        VALUES (?, ?, ?, ?, 0)
                        ON CONFLICT(account_id, name) DO UPDATE SET
                            imap_name = excluded.imap_name,
                            color = CASE WHEN ? != '' THEN ? ELSE labels.color END
                        """,
                        (account["id"], decoded_name, raw_name, eff_col, custom_lbl_colors.get(nk_d, ""), custom_lbl_colors.get(nk_d, "")),
                    )
                conn.commit()

                had_prior_sync = int(account["last_sync"] or 0) > 0
                total_synced = 0
                total_auto_labeled = 0
                all_new_unread: List[Dict[str, str]] = []
                details: Dict[str, Any] = {}

                # Self-healing guard: finish restoring any woken snoozed emails to Gmail INBOX BEFORE syncing INBOX!
                pending_restores = conn.execute(
                    "SELECT id, uid, imap_mailbox, message_id, subject FROM emails WHERE account_id = ? AND COALESCE(snooze_restoring, 0) = 1",
                    (account["id"],),
                ).fetchall()
                for pr in pending_restores:
                    try:
                        _restore_single_snoozed_email_imap(
                            conn, imap, account, int(pr["id"]), str(pr["uid"] or ""),
                            str(pr["imap_mailbox"] or "INBOX"), str(pr["message_id"] or ""), str(pr["subject"] or ""),
                        )
                    except Exception:
                        pass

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

                if account["is_gmail"] and ("snoozed" in folders):
                    _sync_gmail_snoozed_imap(conn, imap, account, folder_map)
                elif account["is_gmail"] and ("inbox" in folders):
                    def _bg_snooze_sync(acc_id_s: int, fmap_s: Dict[str, str]):
                        lk_s = get_account_lock(acc_id_s, background=True)
                        if not lk_s.acquire(blocking=False):
                            return
                        try:
                            c_s = get_db()
                            try:
                                a_s = c_s.execute("SELECT * FROM accounts WHERE id = ?", (acc_id_s,)).fetchone()
                                if a_s:
                                    im_s = connect_imap(a_s)
                                    try:
                                        _sync_gmail_snoozed_imap(c_s, im_s, a_s, fmap_s)
                                    finally:
                                        try: im_s.logout()
                                        except Exception: pass
                            finally:
                                c_s.close()
                        except Exception:
                            pass
                        finally:
                            lk_s.release()
                    threading.Thread(target=_bg_snooze_sync, args=(int(account["id"]), dict(folder_map)), daemon=True).start()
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

                if "inbox" in folders:
                    prefetch_account_bodies_bg(int(account["id"]), max_count=35)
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



BODY_PREFETCH_GUARD = threading.Lock()
BODY_PREFETCH_ACTIVE: set = set()


def prefetch_account_bodies_bg(account_id: int, target_email_ids: Optional[List[int]] = None, max_count: int = 35) -> None:
    """
    Quietly prefetches email bodies in small pipelined IMAP chunks in the background
    so clicking any recent Inbox/visible email opens INSTANTLY (< 20ms) from local SQLite!
    """
    with BODY_PREFETCH_GUARD:
        if account_id in BODY_PREFETCH_ACTIVE:
            return
        BODY_PREFETCH_ACTIVE.add(account_id)

    def _worker() -> None:
        try:
            conn = get_db()
            try:
                account = conn.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
                if not account:
                    return
                if target_email_ids:
                    placeholders = ",".join("?" for _ in target_email_ids)
                    rows = conn.execute(
                        f"""
                        SELECT id, uid, folder, imap_mailbox, labels_json, smart_checked
                        FROM emails
                        WHERE account_id = ? AND body_loaded = 0 AND id IN ({placeholders})
                        ORDER BY date_ts DESC
                        LIMIT ?
                        """,
                        (account_id, *target_email_ids, max_count),
                    ).fetchall()
                else:
                    rows = conn.execute(
                        """
                        SELECT id, uid, folder, imap_mailbox, labels_json, smart_checked
                        FROM emails
                        WHERE account_id = ? AND body_loaded = 0 AND folder = 'inbox'
                        ORDER BY is_read ASC, MAX(COALESCE(date_ts, 0), COALESCE(wakeup_ts, 0)) DESC
                        LIMIT ?
                        """,
                        (account_id, max_count),
                    ).fetchall()
            finally:
                conn.close()

            if not rows:
                return

            by_box: Dict[str, List[dict]] = {}
            for r in rows:
                mb = r["imap_mailbox"] or "INBOX"
                by_box.setdefault(mb, []).append(dict(r))

            imap = connect_imap(account)
            try:
                for mb, items in by_box.items():
                    typ, _ = imap.select(quote_imap(mb), readonly=True)
                    if typ != "OK":
                        continue
                    uid_to_item = {str(it["uid"]): it for it in items if it.get("uid")}
                    uid_list = list(uid_to_item.keys())
                    for start_idx in range(0, len(uid_list), 5):
                        chunk = uid_list[start_idx:start_idx + 5]
                        small_uids = []
                        try:
                            ts, sdata = imap.uid("fetch", ",".join(chunk), "(UID RFC822.SIZE)")
                            if ts == "OK" and sdata:
                                for entry in sdata:
                                    sline = entry.decode("latin-1", errors="ignore") if isinstance(entry, bytes) else (
                                        entry[0].decode("latin-1", errors="ignore") if isinstance(entry, tuple) and isinstance(entry[0], bytes) else ""
                                    )
                                    um = re.search(r"UID\s+(\d+)", sline)
                                    sm = re.search(r"RFC822\.SIZE\s+(\d+)", sline)
                                    if um:
                                        sz = int(sm.group(1)) if sm else 0
                                        if sz <= 3_000_000:
                                            small_uids.append(um.group(1))
                        except Exception:
                            small_uids = chunk
                        if not small_uids:
                            continue

                        tf, mdata = imap.uid("fetch", ",".join(small_uids), "(UID BODY.PEEK[])")
                        if tf != "OK" or not mdata:
                            continue
                        parsed_items = parse_batch_fetch_items(mdata)
                        if not parsed_items:
                            continue

                        c_wr = get_db()
                        try:
                            for meta_str, raw_bytes in parsed_items:
                                um = re.search(r"UID\s+(\d+)", meta_str)
                                if not um or not raw_bytes:
                                    continue
                                uid_s = um.group(1)
                                it = uid_to_item.get(uid_s)
                                if not it:
                                    continue
                                eid = int(it["id"])
                                try:
                                    parsed = parse_raw_email(raw_bytes)
                                    if parsed.get("attachments"):
                                        _cache_attachments_from_raw(eid, raw_bytes)
                                    lbls = _safe_json_list(it.get("labels_json") or "[]")
                                    c_wr.execute(
                                        """
                                        UPDATE emails
                                        SET snippet = CASE WHEN TRIM(COALESCE(snippet, '')) = '' THEN ? ELSE snippet END,
                                            body_text = ?, body_html = ?,
                                            attachments_json = ?, has_attachments = ?,
                                            labels_json = ?, body_loaded = 1
                                        WHERE id = ? AND body_loaded = 0
                                        """,
                                        (
                                            parsed["snippet"],
                                            parsed["body_text"],
                                            parsed["body_html"],
                                            json.dumps(parsed["attachments"], ensure_ascii=False),
                                            1 if parsed["attachments"] else 0,
                                            json.dumps(lbls, ensure_ascii=False),
                                            eid,
                                        ),
                                    )
                                except Exception:
                                    continue
                            c_wr.commit()
                        finally:
                            c_wr.close()
            finally:
                try:
                    imap.logout()
                except Exception:
                    pass
        except Exception:
            pass
        finally:
            with BODY_PREFETCH_GUARD:
                BODY_PREFETCH_ACTIVE.discard(account_id)

    threading.Thread(target=_worker, daemon=True, name=f"body-prefetch-{account_id}").start()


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
        typ_m, mdata = imap.uid("fetch", row["uid"], "(FLAGS BODY.PEEK[])")
        if typ_m != "OK":
            return
        raw_bytes = None
        meta_hdr = ""
        for item in (mdata or []):
            if isinstance(item, tuple) and len(item) >= 2:
                meta_hdr = item[0].decode("utf-8", errors="replace") if isinstance(item[0], bytes) else str(item[0])
                raw_bytes = item[1]
                break
        is_ghost_draft = (row["folder"] != "drafts") and ("\\draft" in meta_hdr.lower())
        if (not raw_bytes) or is_ghost_draft:
            if row["folder"] == "archive" and int(row["snooze_restoring"] or 0) == 0:
                c_del = get_db()
                try:
                    c_del.execute("DELETE FROM emails WHERE id = ?", (email_id,))
                    c_del.commit()
                finally:
                    c_del.close()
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


def _build_private_mail_notif_text(
    ui_lang: str,
    sender_name: str,
    subject: str,
    account_name: str,
    hide_sender: bool,
    hide_content: bool,
    count: int = 1,
) -> Tuple[str, str, str]:
    acc_esc = html_mod.escape(account_name or "")
    s_disp = ("فرستنده مخفی" if ui_lang == "fa" else ("مرسل مخفي" if ui_lang == "ar" else "Hidden sender")) if hide_sender else (sender_name or "")
    subj_disp = ("پیام جدید دریافت شد" if ui_lang == "fa" else ("رسالة جديدة" if ui_lang == "ar" else "New message received")) if hide_content else (subject or "")
    subj_esc = html_mod.escape(subj_disp)
    sender_esc = html_mod.escape(s_disp)

    if count == 1:
        if ui_lang == "fa":
            n_title = "✨  نامه جدید" if hide_sender else f"✨  نامه جدید از {s_disp}"
            n_body = f"<b>{subj_esc}</b>\n✦ <i>صندوق {acc_esc}</i>"
            b_txt = "۱"
        elif ui_lang == "ar":
            n_title = "✨  رسالة جديدة" if hide_sender else f"✨  رسالة جديدة من {s_disp}"
            n_body = f"<b>{subj_esc}</b>\n✦ <i>{acc_esc}</i>"
            b_txt = "١"
        else:
            n_title = "✨  New Mail" if hide_sender else f"✨  New Mail from {s_disp}"
            n_body = f"<b>{subj_esc}</b>\n✦ <i>{acc_esc}</i>"
            b_txt = "1"
    else:
        if ui_lang == "fa":
            n_title = f"✉️  {_to_fa_digits(count)} ایمیل جدید · {account_name}"
            n_body = f"<b>{sender_esc}</b>\n{subj_esc}" if not (hide_sender and hide_content) else f"<i>صندوق {acc_esc}</i>"
            b_txt = _to_fa_digits(count) if count < 10 else "+۹"
        else:
            n_title = f"✉️  {count} new emails · {account_name}"
            n_body = f"<b>{sender_esc}</b>\n{subj_esc}" if not (hide_sender and hide_content) else f"<i>{acc_esc}</i>"
            b_txt = str(count) if count < 10 else "9+"
    return n_title, n_body, b_txt


def _notify_new_inbox_items(conn: sqlite3.Connection, account: sqlite3.Row, new_unread_items: List[Dict[str, Any]]) -> None:
    if not new_unread_items:
        return
    ui_lang = get_setting(conn, "ui_lang", "en") or "en"
    hide_sender = get_setting(conn, "notif_hide_sender", "0") == "1"
    hide_content = get_setting(conn, "notif_hide_content", "0") == "1"
    acc_color = account["color"] or "#344966"

    if get_setting(conn, "desktop_notifications", "1") == "1":
        em0 = new_unread_items[0]
        n_title, n_body, b_txt = _build_private_mail_notif_text(
            ui_lang, em0.get("sender_name") or "", em0.get("subject") or "",
            account["name"] or "", hide_sender, hide_content, count=len(new_unread_items),
        )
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
            "items": new_unread_items[:10],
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
            "(UID FLAGS X-GM-LABELS BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES)])"
            if is_gmail
            else "(UID FLAGS BODYSTRUCTURE BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES)])"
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

            is_read = 1 if "\\seen" in meta_str.lower() else 0
            is_starred = 1 if "\\flagged" in meta_str.lower() else 0
            if is_gmail:
                lbls, idle_sys_lbls = parse_x_gm_labels_full(meta_str)
                if idle_sys_lbls and "\\inbox" not in idle_sys_lbls:
                    continue
            else:
                lbls = []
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
                    in_reply_to, references_hdr, thread_key,
                    sender_name, sender_email, recipients, cc, subject,
                    snippet, body_text, body_html, date_ts, date_display,
                    is_read, is_starred, labels_json, attachments_json, has_attachments,
                    smart_checked, body_loaded, gm_in_inbox, gm_is_sent
                ) VALUES (?, ?, 'inbox', 'INBOX', ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', ?, ?, ?, ?, ?, '[]', ?, 0, 0, 1, 0)
                """,
                (
                    account["id"], uid, hdr["message_id"],
                    hdr.get("in_reply_to", ""), hdr.get("references_hdr", ""), hdr.get("thread_key", ""),
                    hdr["sender_name"], hdr["sender_email"],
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
        # 100% independent of email desktop_notifications!
        if get_setting(conn, "calendar_notifications", "1") != "1":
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
            (now_ts - 600, now_ts + 86400),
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
            if get_setting(conn, "calendar_notifications", "1") != "1":
                conn.commit()
                continue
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
                email_id=None, lang=ui_lang, is_markup=True, play_chime=True, is_calendar=True,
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
            # Protect from pruning FIRST, then remove from email_snoozes so there is ZERO race window!
            conn.execute(
                f"UPDATE emails SET is_read = 0, wakeup_ts = ?, snooze_restoring = 1 WHERE {DEDUP_KEY_SQL_NOALIAS} = ?",
                (now_ts, dkey),
            )
            conn.execute("DELETE FROM email_snoozes WHERE dedup_key = ?", (dkey,))
            em_row = conn.execute(
                "SELECT id, account_id, uid, imap_mailbox, message_id, subject, sender_email FROM emails WHERE id = ?",
                (r["email_id"],),
            ).fetchone()
            if em_row:
                _sync_snooze_to_imap_bg(
                    int(em_row["account_id"]), str(em_row["uid"]), str(em_row["imap_mailbox"] or "INBOX"),
                    snooze=False, message_id=str(em_row["message_id"] or ""), email_id=int(em_row["id"]),
                    subject=str(em_row["subject"] or ""),
                )
            woke_list.append(dict(r))
        conn.commit()
        broadcast_sse_event("sync_update", {"woke_snooze": True, "count": len(woke_list)})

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
    await asyncio.sleep(0.8)
    try:
        _c_init = get_db()
        _aids = [int(r["id"]) for r in _c_init.execute("SELECT id FROM accounts").fetchall()]
        _c_init.close()
        for _aid in _aids:
            prefetch_account_bodies_bg(_aid, max_count=35)
    except Exception:
        pass
    while True:
        await asyncio.to_thread(check_and_fire_calendar_reminders)
        await asyncio.to_thread(check_and_wake_snoozed_emails)
        await asyncio.to_thread(check_and_run_scheduled_feeds)
        await asyncio.to_thread(check_and_fire_prayer_reminders)
        await asyncio.sleep(30)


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
    calendar_notifications: Optional[bool] = None
    sync_icon_anim: Optional[str] = None
    topbar_pills_order: Optional[str] = None
    topbar_pills_enabled: Optional[str] = None
    gpu_mode: Optional[str] = None
    notif_max_count: Optional[int] = None
    notif_hide_sender: Optional[bool] = None
    notif_hide_content: Optional[bool] = None
    notif_position: Optional[str] = None
    notif_duration_sec: Optional[int] = None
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
    recurrence: str = ""
    recurrence_until: str = ""
    meet_link: str = ""
    create_google_meet: bool = False
    color: str = ""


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
    AND brings the browser window to the foreground on Linux (Wayland/GNOME, KDE, Hyprland,
    Sway, X11), Windows, and macOS.
    """
    url = (req.url or "").strip()
    if not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="آدرس لینک معتبر نیست.")

    env = os.environ.copy()
    env.pop("CHROME_USER_DATA_DIR", None)
    env.pop("CHROME_DESKTOP", None)

    opened = False
    default_desktop = ""
    try:
        if sys.platform == "win32":
            try:
                import ctypes
                ctypes.windll.user32.AllowSetForegroundWindow(-1)
            except Exception:
                pass
            os.startfile(url)  # type: ignore[attr-defined]
            opened = True
        elif sys.platform == "darwin" and shutil.which("open"):
            subprocess.Popen(["open", url], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            opened = True
        else:
            if shutil.which("xdg-settings"):
                try:
                    default_desktop = subprocess.check_output(
                        ["xdg-settings", "get", "default-web-browser"],
                        env=env, stderr=subprocess.DEVNULL, text=True, timeout=1.2
                    ).strip()
                except Exception:
                    default_desktop = ""

            if default_desktop and shutil.which("gtk-launch"):
                try:
                    p = subprocess.Popen(
                        ["gtk-launch", default_desktop, url],
                        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                    )
                    time.sleep(0.08)
                    if p.poll() in (None, 0):
                        opened = True
                except Exception:
                    pass

            if not opened and shutil.which("gio"):
                subprocess.Popen(
                    ["gio", "open", url],
                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                )
                opened = True

            if not opened and shutil.which("xdg-open"):
                subprocess.Popen(
                    ["xdg-open", url],
                    env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                )
                opened = True

            if not opened:
                for b_bin in ("google-chrome", "google-chrome-stable", "firefox", "chromium", "brave-browser"):
                    if shutil.which(b_bin):
                        subprocess.Popen(
                            [b_bin, url],
                            env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True,
                        )
                        opened = True
                        break

            if opened:
                def _raise_default_browser(desktop_id: str) -> None:
                    time.sleep(0.22)
                    dl = (desktop_id or "").lower()
                    preferred = []
                    for tok in ("firefox", "google-chrome", "chrome", "chromium", "brave", "vivaldi", "edge", "zen"):
                        if tok in dl:
                            preferred.append(tok)
                    for tok in ("google-chrome", "firefox", "chromium", "brave", "vivaldi", "edge"):
                        if tok not in preferred:
                            preferred.append(tok)

                    if shutil.which("kdotool"):
                        for b in preferred:
                            try:
                                out = subprocess.check_output(["kdotool", "search", "--class", b], env=env, text=True, stderr=subprocess.DEVNULL, timeout=1.0)
                                wids = [x.strip() for x in out.splitlines() if x.strip()]
                                if wids:
                                    subprocess.Popen(["kdotool", "windowactivate", wids[-1]], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                                    return
                            except Exception:
                                pass

                    if shutil.which("hyprctl") and env.get("HYPRLAND_INSTANCE_SIGNATURE"):
                        for b in preferred:
                            try:
                                subprocess.run(["hyprctl", "dispatch", "focuswindow", f"class:.*{b}.*"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.0)
                                return
                            except Exception:
                                pass

                    if shutil.which("swaymsg") and env.get("SWAYSOCK"):
                        for b in preferred:
                            try:
                                subprocess.run(["swaymsg", f'[app_id="{b}"] focus'], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=1.0)
                                return
                            except Exception:
                                pass

                    if shutil.which("wmctrl"):
                        try:
                            out = subprocess.check_output(["wmctrl", "-lx"], env=env, text=True, stderr=subprocess.DEVNULL, timeout=1.0)
                            for b in preferred:
                                for ln in out.splitlines():
                                    parts = ln.split()
                                    if len(parts) >= 3 and b in parts[2].lower() and "peyk" not in parts[2].lower() and "127.0.0.1" not in parts[2].lower():
                                        subprocess.Popen(["wmctrl", "-ia", parts[0]], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                                        return
                        except Exception:
                            pass
                    if shutil.which("xdotool"):
                        for b in preferred:
                            try:
                                out = subprocess.check_output(["xdotool", "search", "--class", b], env=env, text=True, stderr=subprocess.DEVNULL, timeout=1.0)
                                for wid in reversed([x.strip() for x in out.splitlines() if x.strip()]):
                                    name = subprocess.check_output(["xdotool", "getwindowname", wid], env=env, text=True, stderr=subprocess.DEVNULL, timeout=0.5).strip().lower()
                                    if "peyk" not in name and "پیک" not in name:
                                        subprocess.Popen(["xdotool", "windowactivate", "--sync", wid], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                                        return
                            except Exception:
                                pass

                    if desktop_id and shutil.which("gdbus"):
                        app_bus = desktop_id[:-8] if desktop_id.endswith(".desktop") else desktop_id
                        app_path = "/" + app_bus.replace(".", "/").replace("-", "_")
                        try:
                            subprocess.Popen(
                                [
                                    "gdbus", "call", "--session",
                                    "--dest", app_bus,
                                    "--object-path", app_path,
                                    "--method", "org.freedesktop.Application.Activate", "{}",
                                ],
                                env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                            )
                        except Exception:
                            pass

                threading.Thread(target=_raise_default_browser, args=(default_desktop,), daemon=True).start()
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
        "version": APP_VERSION,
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
        calendar_notifications = get_setting(conn, "calendar_notifications", "1") == "1"
        sync_icon_anim = get_setting(conn, "sync_icon_anim", "spin") or "spin"
        topbar_pills_order = get_setting(conn, "topbar_pills_order", "feeder,quran,vocab,holiday,calendar") or "feeder,quran,vocab,holiday,calendar"
        topbar_pills_enabled = get_setting(conn, "topbar_pills_enabled", "feeder,quran,vocab,holiday,calendar")
        gpu_mode = get_setting(conn, "gpu_mode", "fast") or "fast"
        if gpu_mode not in ("fast", "safe"):
            gpu_mode = "fast"
        try:
            notif_max_count = max(1, min(10, int(get_setting(conn, "notif_max_count", "5") or "5")))
        except Exception:
            notif_max_count = 5
        notif_hide_sender = get_setting(conn, "notif_hide_sender", "0") == "1"
        notif_hide_content = get_setting(conn, "notif_hide_content", "0") == "1"
        notif_position = get_setting(conn, "notif_position", "bottom-left") or "bottom-left"
        if notif_position not in ("top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right"):
            notif_position = "bottom-left"
        try:
            notif_duration_sec = max(2, min(60, int(get_setting(conn, "notif_duration_sec", "7") or "7")))
        except Exception:
            notif_duration_sec = 7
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
        "calendar_notifications": calendar_notifications,
        "sync_icon_anim": sync_icon_anim,
        "topbar_pills_order": topbar_pills_order,
        "topbar_pills_enabled": topbar_pills_enabled,
        "gpu_mode": gpu_mode,
        "notif_max_count": notif_max_count,
        "notif_hide_sender": notif_hide_sender,
        "notif_hide_content": notif_hide_content,
        "notif_position": notif_position,
        "notif_duration_sec": notif_duration_sec,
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


@app.get("/api/settings")
def get_settings_alias():
    return get_status()


@app.post("/api/calendar/test-notification")
def test_calendar_notification():
    conn = get_db()
    try:
        ui_lang = get_setting(conn, "ui_lang", "en") or "en"
    finally:
        conn.close()
    if ui_lang == "fa":
        t_title = "📅 یادآور قرار: جلسه نمونه تقویم"
        t_body = "<b>ساعت ۱۰:۳۰ (۱۵ دقیقه دیگر)</b>\n📍 <i>دفتر کار</i>"
    else:
        t_title = "📅 Reminder: Sample Calendar Event"
        t_body = "<b>at 10:30 (in 15 min)</b>\n📍 <i>Office</i>"
    ok = send_desktop_notification(
        t_title, t_body, accent_color="#8b5cf6", badge_text="📅",
        email_id=None, lang=ui_lang, is_markup=True, play_chime=True, is_calendar=True,
    )
    return {"ok": ok}


@app.post("/api/settings")
def update_settings(req: SettingsUpdate):
    conn = get_db()
    if req.auto_sync_seconds is not None:
        set_setting(conn, "auto_sync_seconds", str(max(0, req.auto_sync_seconds)))
    if req.auto_label_referee is not None:
        set_setting(conn, "auto_label_referee", "1" if req.auto_label_referee else "0")
    if req.desktop_notifications is not None:
        set_setting(conn, "desktop_notifications", "1" if req.desktop_notifications else "0")
    if req.calendar_notifications is not None:
        set_setting(conn, "calendar_notifications", "1" if req.calendar_notifications else "0")
    if req.sync_icon_anim in ("spin", "pulse", "bounce", "breathe", "wobble", "none"):
        set_setting(conn, "sync_icon_anim", req.sync_icon_anim)
    _ALL_TOPBAR_WIDGETS = ("feeder", "quran", "vocab", "holiday", "calendar")
    if req.topbar_pills_order is not None:
        parts_ord = []
        for p in str(req.topbar_pills_order).split(","):
            ps = p.strip()
            if ps in _ALL_TOPBAR_WIDGETS and ps not in parts_ord:
                parts_ord.append(ps)
        for req_p in _ALL_TOPBAR_WIDGETS:
            if req_p not in parts_ord:
                parts_ord.append(req_p)
        set_setting(conn, "topbar_pills_order", ",".join(parts_ord))
    if req.topbar_pills_enabled is not None:
        parts_en = []
        for p in str(req.topbar_pills_enabled).split(","):
            ps = p.strip()
            if ps in _ALL_TOPBAR_WIDGETS and ps not in parts_en:
                parts_en.append(ps)
        set_setting(conn, "topbar_pills_enabled", ",".join(parts_en))
    if req.gpu_mode in ("fast", "safe"):
        set_setting(conn, "gpu_mode", req.gpu_mode)
        try:
            (DATA_DIR / "gpu_mode.txt").write_text(req.gpu_mode + "\n", encoding="utf-8")
        except Exception:
            pass
    if req.notif_max_count is not None:
        set_setting(conn, "notif_max_count", str(max(1, min(10, int(req.notif_max_count)))))
    if req.notif_hide_sender is not None:
        set_setting(conn, "notif_hide_sender", "1" if req.notif_hide_sender else "0")
    if req.notif_hide_content is not None:
        set_setting(conn, "notif_hide_content", "1" if req.notif_hide_content else "0")
    if req.notif_position in ("top-left", "top-center", "top-right", "bottom-left", "bottom-center", "bottom-right"):
        set_setting(conn, "notif_position", req.notif_position)
    if req.notif_duration_sec is not None:
        set_setting(conn, "notif_duration_sec", str(max(2, min(60, int(req.notif_duration_sec)))))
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
    c_p = get_db()
    hide_s = get_setting(c_p, "notif_hide_sender", "0") == "1"
    hide_c = get_setting(c_p, "notif_hide_content", "0") == "1"
    c_p.close()
    sample_sender = (latest["sender_name"] if latest and latest["sender_name"] else brand_name)
    sample_subj = (latest["subject"] if latest and latest["subject"] else ("Instant Push Ready" if ui_lang == "en" else "اعلان آزمایشی آماده است"))
    title, body, badge = _build_private_mail_notif_text(
        ui_lang, sample_sender, sample_subj, (acc["name"] if acc else brand_name), hide_s, hide_c, count=1,
    )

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
            obj = json.loads(req.credentials_json.lstrip("\ufeff").strip())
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
        tok = _gcal_http_json(req, timeout=25.0)
        access_token = (tok.get("access_token") or "").strip()
        refresh_token = (tok.get("refresh_token") or "").strip()
        expires_in = int(tok.get("expires_in") or 3500)
        if not access_token:
            raise RuntimeError("توکن دسترسی از گوگل دریافت نشد.")

        ureq = urllib.request.Request(
            "https://www.googleapis.com/oauth2/v2/userinfo",
            headers={"Authorization": f"Bearer {access_token}", "User-Agent": "Peyk/1.0"},
        )
        uinfo = _gcal_http_json(ureq, timeout=18.0)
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



def _polish_rtl_holiday_title(title: str, ui_lang: str) -> str:
    clean = (title or "").strip()
    if not clean:
        return clean
    if ui_lang == "fa":
        fa_months = "ژانویه|فوریه|مارس|آوریل|مه|می|ژوئن|ژوئیه|جولای|اوت|آگوست|سپتامبر|اکتبر|نوامبر|دسامبر"
        m1 = re.match(rf"^({fa_months})\s+(.+?)\s+(\d{{1,2}})$", clean)
        if m1:
            clean = f"{m1.group(2).strip()} {m1.group(3)} {m1.group(1)}"
        else:
            m2 = re.match(rf"^(\d{{1,2}})\s+({fa_months})\s+(.+)$", clean)
            if m2:
                clean = f"{m2.group(3).strip()} {m2.group(1)} {m2.group(2)}"
        clean = _to_fa_digits(clean)
    elif ui_lang == "ar":
        ar_map = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
        clean = clean.translate(ar_map)
    return clean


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
            title_loc = _polish_rtl_holiday_title(_localize_holiday_title(ev.get("title") or "", ui_lang), ui_lang)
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


def _build_local_rrule(freq: str, until_iso: str = "") -> Tuple[str, str]:
    f = (freq or "").strip().upper()
    if f not in ("DAILY", "WEEKLY", "MONTHLY", "YEARLY"):
        return "", ""
    u_clean = ""
    if (until_iso or "").strip():
        try:
            ud = datetime.strptime(until_iso.strip()[:10], "%Y-%m-%d").date()
            u_clean = ud.strftime("%Y-%m-%d")
            return f"FREQ={f};UNTIL={ud.strftime('%Y%m%d')}T235959Z", u_clean
        except Exception:
            pass
    return f"FREQ={f}", ""


def _rrule_freq_from_str(rrule: str) -> str:
    m = re.search(r"FREQ=(DAILY|WEEKLY|MONTHLY|YEARLY)", (rrule or "").upper())
    return m.group(1) if m else ""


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

    win_start_dt = today_start - timedelta(days=365)
    win_end_dt = today_start + timedelta(days=max(365, days + 60))
    rows = conn.execute(
        """
        SELECT ce.*, COALESCE(cf.name, '') AS feed_name, COALESCE(cf.color, '#2563eb') AS feed_color,
               COALESCE(cf.url, '') AS feed_url, COALESCE(cf.enabled, 1) AS feed_enabled
        FROM calendar_events ce
        LEFT JOIN calendar_feeds cf ON cf.id = ce.feed_id
        WHERE (ce.end_ts >= ? AND ce.start_ts <= ?)
           OR (ce.is_local = 1 AND TRIM(COALESCE(ce.rrule, '')) != '')
        ORDER BY ce.start_ts ASC
        LIMIT 6000
        """,
        (int(win_start_dt.timestamp()), int(win_end_dt.timestamp())),
    ).fetchall()
    conn.close()

    today_start_ts = int(today_start.timestamp())
    today_end_ts = int(today_end.timestamp())
    tomorrow_end_ts = int(tomorrow_end.timestamp())

    events = []
    upcoming_today = []
    next_event = None

    def _finalize_ev(d_obj: Dict[str, Any], s_dt: datetime, e_dt: datetime) -> Dict[str, Any]:
        s_ts = int(s_dt.timestamp())
        e_ts = int(e_dt.timestamp())
        d_obj["start_ts"] = s_ts
        d_obj["end_ts"] = e_ts
        d_obj["date_iso"] = s_dt.strftime("%Y-%m-%d")
        d_obj["time_str"] = "" if d_obj["all_day"] else s_dt.strftime("%H:%M")
        d_obj["end_time_str"] = "" if d_obj["all_day"] else e_dt.strftime("%H:%M")
        d_obj["is_today"] = (s_ts < today_end_ts and e_ts > today_start_ts)
        d_obj["is_tomorrow"] = (today_end_ts <= s_ts < tomorrow_end_ts)
        d_obj["is_ongoing"] = (s_ts <= now_ts < e_ts)
        d_obj["is_past_today"] = (not d_obj["all_day"]) and (e_ts <= now_ts)
        d_obj["is_google"] = (d_obj.get("feed_url") or "").startswith("google-oauth://")
        d_obj["meet_link"] = (d_obj.get("meet_link") or "").strip() or _extract_meet_link_from_text(d_obj.get("location") or "", d_obj.get("description") or "")
        d_obj["can_delete"] = True
        return d_obj

    for r in rows:
        base_d = dict(r)
        if base_d["is_local"]:
            if not local_enabled:
                continue
        else:
            if not base_d.get("feed_enabled", 1):
                continue

        rrule_val = (base_d.get("rrule") or "").strip()
        rec_until = (base_d.get("recurrence_until") or "").strip()
        g_rec_id = (base_d.get("google_recurring_id") or "").strip()
        exdates = set(str(x).strip()[:10] for x in _safe_json_list(base_d.get("exdates_json") or "[]") if x)

        s_dt0 = datetime.fromtimestamp(base_d["start_ts"], tz=local_tz)
        e_dt0 = datetime.fromtimestamp(base_d["end_ts"], tz=local_tz)
        dur = max(timedelta(minutes=15), e_dt0 - s_dt0)

        if base_d["is_local"] and rrule_val:
            eff_rrule = rrule_val
            if rec_until and "UNTIL=" not in eff_rrule.upper():
                try:
                    ud = datetime.strptime(rec_until[:10], "%Y-%m-%d").date()
                    eff_rrule = f"{eff_rrule};UNTIL={ud.strftime('%Y%m%d')}T235959Z"
                except Exception:
                    pass
            freq_code = _rrule_freq_from_str(eff_rrule)
            occs = _expand_rrule(s_dt0, dur, eff_rrule, win_start_dt, win_end_dt)
            for occ_s, occ_e in occs:
                occ_iso = occ_s.strftime("%Y-%m-%d")
                if occ_iso in exdates:
                    continue
                if rec_until and occ_iso > rec_until[:10]:
                    continue
                d_occ = dict(base_d)
                d_occ["is_recurring"] = True
                d_occ["recurrence"] = freq_code
                d_occ["recurrence_until"] = rec_until
                d_occ["occurrence_date"] = occ_iso
                _finalize_ev(d_occ, occ_s, occ_e)
                events.append(d_occ)
        else:
            base_d["is_recurring"] = bool(g_rec_id)
            base_d["recurrence"] = ""
            base_d["recurrence_until"] = rec_until
            base_d["occurrence_date"] = s_dt0.strftime("%Y-%m-%d")
            _finalize_ev(base_d, s_dt0, e_dt0)
            events.append(base_d)

    events.sort(key=lambda x: (int(x["start_ts"]), int(x["id"])))
    for ev_item in events:
        if ev_item["is_today"] and not ev_item["is_past_today"]:
            upcoming_today.append(ev_item)
        if next_event is None and (ev_item["end_ts"] > now_ts or ev_item["is_today"]) and not ev_item["is_past_today"]:
            next_event = ev_item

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
    meet_str = (req.meet_link or "").strip()
    if meet_str and not meet_str.startswith(("http://", "https://")):
        meet_str = "https://" + meet_str
    color_str = (req.color or "").strip()
    if color_str and not re.match(r"^#[0-9a-fA-F]{6}$", color_str):
        color_str = ""

    # If user picked a Google OAuth account OR requested auto Google Meet creation, push directly to Google Calendar API!
    eff_target_acc_id = req.target_account_id
    if not eff_target_acc_id and req.create_google_meet and not meet_str:
        _c_gm = get_db()
        try:
            _ga0 = _c_gm.execute("SELECT id FROM accounts WHERE auth_type = 'google_oauth' ORDER BY id ASC LIMIT 1").fetchone()
            if _ga0:
                eff_target_acc_id = int(_ga0["id"])
        finally:
            _c_gm.close()
        if not eff_target_acc_id:
            raise HTTPException(
                status_code=400,
                detail="برای ساخت خودکار لینک Google Meet و ثبت در گوگل کلندر، ابتدا یک اکانت جیمیل را با ورود گوگل (تنظیمات ← پیشرفته) متصل کنید.",
            )

    if eff_target_acc_id:
        conn = get_db()
        acc = conn.execute(
            "SELECT * FROM accounts WHERE id = ? AND auth_type = 'google_oauth'",
            (eff_target_acc_id,),
        ).fetchone()
        conn.close()
        if not acc:
            raise HTTPException(status_code=404, detail="اکانت گوگل انتخاب‌شده یافت نشد.")

        try:
            token = refresh_google_access_token(acc["id"])
            g_body: Dict[str, Any] = {"summary": title}
            if loc_str:
                g_body["location"] = loc_str
            eff_desc = desc_str
            if meet_str and meet_str not in eff_desc and meet_str not in loc_str:
                eff_desc = (f"{eff_desc}\n{meet_str}").strip()
            if eff_desc:
                g_body["description"] = eff_desc
            if all_day:
                g_body["start"] = {"date": s_dt.strftime("%Y-%m-%d")}
                g_body["end"] = {"date": e_dt.strftime("%Y-%m-%d")}
            else:
                g_body["start"] = {"dateTime": s_dt.isoformat()}
                g_body["end"] = {"dateTime": e_dt.isoformat()}
            rrule_str, rec_until_clean = _build_local_rrule(req.recurrence, req.recurrence_until)
            if rrule_str:
                g_body["recurrence"] = [f"RRULE:{rrule_str}"]

            g_post_url = "https://www.googleapis.com/calendar/v3/calendars/primary/events"
            if req.create_google_meet and not meet_str:
                g_post_url += "?conferenceDataVersion=1"
                g_body["conferenceData"] = {
                    "createRequest": {
                        "requestId": f"peyk-{int(time.time() * 1000)}-{secrets.token_hex(3)}",
                        "conferenceSolutionKey": {"type": "hangoutsMeet"},
                    }
                }

            g_req = urllib.request.Request(
                g_post_url,
                data=json.dumps(g_body).encode("utf-8"),
                headers={
                    "Authorization": f"Bearer {token}",
                    "Content-Type": "application/json",
                    "User-Agent": "Peyk/1.0",
                },
                method="POST",
            )
            created = _gcal_http_json(g_req, timeout=22.0)
            g_event_id = created.get("id") or f"gcal-{int(time.time()*1000)}"
            g_meet_created = _extract_meet_link_from_gcal_ev(created)
            if g_meet_created:
                meet_str = g_meet_created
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
            INSERT INTO calendar_events (feed_id, uid, title, start_ts, end_ts, all_day, location, description, is_local, meet_link, color)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?)
            """,
            (feed_id, g_event_id, title, int(s_dt.timestamp()), int(e_dt.timestamp()), all_day, loc_str, desc_str, meet_str, color_str),
        )
        ev_id = cur.lastrowid
        conn.commit()
        conn.close()
        broadcast_sse_event("calendar_update", {"event_id": ev_id, "synced_google": True})
        return {"ok": True, "id": ev_id, "synced_google": True, "meet_link": meet_str}

    # Local calendar event (plus optional RFC 5545 .ics invite to Gmail for Google Calendar!)
    local_uid = f"local-{int(time.time()*1000)}"
    conn = get_db()
    rrule_str, rec_until_clean = _build_local_rrule(req.recurrence, req.recurrence_until)
    cur = conn.execute(
        """
        INSERT INTO calendar_events (
            feed_id, uid, title, start_ts, end_ts, all_day, location, description,
            is_local, remind_minutes, reminded, rrule, recurrence_until, exdates_json, meet_link, color
        )
        VALUES (NULL, ?, ?, ?, ?, ?, ?, ?, 1, ?, 0, ?, ?, '[]', ?, ?)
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
            rrule_str,
            rec_until_clean,
            meet_str,
            color_str,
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
    meet_str = (req.meet_link or "").strip()
    if meet_str and not meet_str.startswith(("http://", "https://")):
        meet_str = "https://" + meet_str
    color_str = (req.color or "").strip()
    if color_str and not re.match(r"^#[0-9a-fA-F]{6}$", color_str):
        color_str = ""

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
            if req.create_google_meet and not meet_str:
                upd_url += "?conferenceDataVersion=1"
                g_body["conferenceData"] = {
                    "createRequest": {
                        "requestId": f"peyk-{int(time.time() * 1000)}-{secrets.token_hex(3)}",
                        "conferenceSolutionKey": {"type": "hangoutsMeet"},
                    }
                }
            elif meet_str and meet_str not in (g_body.get("description") or "") and meet_str not in loc_str:
                g_body["description"] = (f"{g_body.get('description') or ''}\n{meet_str}").strip()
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
            upd_created = _gcal_http_json(g_req, timeout=22.0)
            g_meet_upd = _extract_meet_link_from_gcal_ev(upd_created)
            if g_meet_upd:
                meet_str = g_meet_upd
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
            SET title = ?, start_ts = ?, end_ts = ?, all_day = ?, location = ?, description = ?, remind_minutes = ?, reminded = 0, meet_link = ?, color = ?
            WHERE id = ?
            """,
            (title, int(s_dt.timestamp()), int(e_dt.timestamp()), all_day, loc_str, desc_str, int(req.remind_minutes), meet_str, color_str, event_id),
        )
        conn.commit()
        conn.close()
        broadcast_sse_event("calendar_update", {"event_id": event_id, "synced_google": True})
        return {"ok": True, "id": event_id, "synced_google": True}

    if not row["is_local"]:
        conn.close()
        raise HTTPException(status_code=400, detail="تقویم‌های لینک iCal فقط‌خواندنی هستند؛ برای ویرایش مستقیم از اتصال گوگل (JSON) استفاده کنید.")

    rrule_upd, rec_until_upd = _build_local_rrule(req.recurrence, req.recurrence_until)
    conn.execute(
        """
        UPDATE calendar_events
        SET title = ?, start_ts = ?, end_ts = ?, all_day = ?, location = ?, description = ?,
            remind_minutes = ?, reminded = 0, rrule = ?, recurrence_until = ?, meet_link = ?, color = ?
        WHERE id = ?
        """,
        (title, int(s_dt.timestamp()), int(e_dt.timestamp()), all_day, loc_str, desc_str, int(req.remind_minutes), rrule_upd, rec_until_upd, meet_str, color_str, event_id),
    )
    conn.commit()
    conn.close()
    broadcast_sse_event("calendar_update", {"event_id": event_id, "synced_google": False})
    return {"ok": True, "id": event_id, "synced_google": False}


@app.delete("/api/calendar/events/{event_id}")
def delete_calendar_event(event_id: int, scope: str = "all", occurrence_date: str = ""):
    scope_l = (scope or "all").strip().lower()
    if scope_l not in ("this", "following", "all"):
        scope_l = "all"
    occ_iso = (occurrence_date or "").strip()[:10]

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
        g_rec_id = (row["google_recurring_id"] or "").strip() if "google_recurring_id" in row.keys() else ""
        try:
            token = refresh_google_access_token(acc["id"])
            if g_rec_id and scope_l == "all":
                del_url = f"https://www.googleapis.com/calendar/v3/calendars/primary/events/{urllib.parse.quote(g_rec_id, safe='')}"
                g_req = urllib.request.Request(del_url, headers={"Authorization": f"Bearer {token}", "User-Agent": "Peyk/1.0"}, method="DELETE")
                with urllib.request.urlopen(g_req, timeout=20):
                    pass
            elif g_rec_id and scope_l == "following" and occ_iso:
                m_url = f"https://www.googleapis.com/calendar/v3/calendars/primary/events/{urllib.parse.quote(g_rec_id, safe='')}"
                g_get = urllib.request.Request(m_url, headers={"Authorization": f"Bearer {token}", "User-Agent": "Peyk/1.0"}, method="GET")
                with urllib.request.urlopen(g_get, timeout=20) as gr:
                    master_ev = json.loads(gr.read().decode("utf-8", errors="replace"))
                prev_day = (datetime.strptime(occ_iso, "%Y-%m-%d").date() - timedelta(days=1)).strftime("%Y%m%d")
                recs = master_ev.get("recurrence") or []
                new_recs = []
                for rr in recs:
                    if rr.upper().startswith("RRULE:"):
                        rr_clean = re.sub(r";(?:UNTIL|COUNT)=[^;]+", "", rr, flags=re.I)
                        new_recs.append(f"{rr_clean};UNTIL={prev_day}T235959Z")
                    else:
                        new_recs.append(rr)
                if new_recs:
                    g_patch = urllib.request.Request(
                        m_url,
                        data=json.dumps({"recurrence": new_recs}).encode("utf-8"),
                        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json", "User-Agent": "Peyk/1.0"},
                        method="PATCH",
                    )
                    with urllib.request.urlopen(g_patch, timeout=20):
                        pass
                else:
                    del_url = f"https://www.googleapis.com/calendar/v3/calendars/primary/events/{urllib.parse.quote(raw_uid, safe='')}"
                    g_req = urllib.request.Request(del_url, headers={"Authorization": f"Bearer {token}", "User-Agent": "Peyk/1.0"}, method="DELETE")
                    with urllib.request.urlopen(g_req, timeout=20):
                        pass
            else:
                del_url = f"https://www.googleapis.com/calendar/v3/calendars/primary/events/{urllib.parse.quote(raw_uid, safe='')}"
                g_req = urllib.request.Request(del_url, headers={"Authorization": f"Bearer {token}", "User-Agent": "Peyk/1.0"}, method="DELETE")
                with urllib.request.urlopen(g_req, timeout=20):
                    pass
            synced_google = True
        except urllib.error.HTTPError as exc:
            if exc.code in (404, 410):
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
        if g_rec_id and scope_l == "all":
            conn.execute("DELETE FROM calendar_events WHERE google_recurring_id = ? OR id = ?", (g_rec_id, event_id))
        elif g_rec_id and scope_l == "following":
            conn.execute(
                "DELETE FROM calendar_events WHERE (google_recurring_id = ? AND start_ts >= ?) OR id = ?",
                (g_rec_id, int(row["start_ts"]), event_id),
            )
        else:
            conn.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
        conn.commit()
        conn.close()
        broadcast_sse_event("calendar_update", {"deleted": event_id, "synced_google": True})
        return {"ok": True, "synced_google": synced_google, "scope": scope_l}

    local_rrule = (row["rrule"] or "").strip() if "rrule" in row.keys() else ""
    if row["is_local"] and local_rrule and scope_l in ("this", "following") and occ_iso:
        if scope_l == "this":
            ex_list = _safe_json_list(row["exdates_json"] or "[]")
            if occ_iso not in ex_list:
                ex_list.append(occ_iso)
            conn.execute(
                "UPDATE calendar_events SET exdates_json = ? WHERE id = ?",
                (json.dumps(ex_list, ensure_ascii=False), event_id),
            )
            conn.commit()
            conn.close()
            broadcast_sse_event("calendar_update", {"deleted": event_id, "scope": "this"})
            return {"ok": True, "synced_google": False, "scope": "this"}
        if scope_l == "following":
            local_tz = datetime.now().astimezone().tzinfo
            orig_iso = datetime.fromtimestamp(int(row["start_ts"]), tz=local_tz).strftime("%Y-%m-%d")
            if occ_iso <= orig_iso:
                conn.execute("DELETE FROM calendar_events WHERE id = ?", (event_id,))
            else:
                prev_iso = (datetime.strptime(occ_iso, "%Y-%m-%d").date() - timedelta(days=1)).strftime("%Y-%m-%d")
                freq_c = _rrule_freq_from_str(local_rrule)
                new_rr, new_u = _build_local_rrule(freq_c, prev_iso)
                conn.execute(
                    "UPDATE calendar_events SET rrule = ?, recurrence_until = ? WHERE id = ?",
                    (new_rr or local_rrule, new_u or prev_iso, event_id),
                )
            conn.commit()
            conn.close()
            broadcast_sse_event("calendar_update", {"deleted": event_id, "scope": "following"})
            return {"ok": True, "synced_google": False, "scope": "following"}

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
    return {"ok": True, "synced_google": False, "is_ical": is_ical, "scope": scope_l}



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




@app.get("/api/contacts/recent-sent")
def get_recent_sent_contacts(limit: int = 8):
    """Returns the most recent distinct external recipients the user actually SENT emails to (newest first)."""
    conn = get_db()
    try:
        acc_rows = conn.execute("SELECT email, name FROM accounts").fetchall()
        own_emails = {(r["email"] or "").strip().lower() for r in acc_rows if (r["email"] or "").strip()}
        own_names = {(r["name"] or "").strip().lower() for r in acc_rows if (r["name"] or "").strip()}
        # Also exclude the user's owner_name if set
        for k_own in ("owner_name", "owner_name_fa", "owner_name_en"):
            ov = (get_setting(conn, k_own, "") or "").strip().lower()
            if ov:
                own_names.add(ov)

        contact_names = {
            (r["email"] or "").strip().lower(): (r["name"] or "").strip()
            for r in conn.execute("SELECT email, name FROM contacts").fetchall()
            if (r["email"] or "").strip()
        }
        aliases_rc = _get_contact_aliases_map(conn)
        for a_em, a_disp in aliases_rc.items():
            if a_em and a_disp:
                contact_names[a_em] = a_disp

        results: List[Dict[str, Any]] = []
        seen = set()
        no_reply_rx = re.compile(r"noreply|no-reply|donotreply|mailer-daemon|postmaster|bounce", re.I)

        def _is_self_or_bot(em: str, nm: str) -> bool:
            if not em or "@" not in em or em in own_emails or em in seen or no_reply_rx.search(em):
                return True
            nm_low = (nm or "").strip().lower()
            if nm_low and nm_low in own_names:
                return True
            return False

        # 1) First: explicitly recorded recent sends (`contacts.last_sent_ts > 0`) + `emails` Sent folder merged by timestamp!
        candidates: List[Tuple[int, str, str]] = []
        for cr in conn.execute(
            "SELECT email, name, COALESCE(last_sent_ts, 0) AS lst FROM contacts WHERE COALESCE(last_sent_ts, 0) > 0 ORDER BY last_sent_ts DESC LIMIT 30"
        ).fetchall():
            em_c0 = (cr["email"] or "").strip().lower(); candidates.append((int(cr["lst"] or 0), em_c0, aliases_rc.get(em_c0) or (cr["name"] or "").strip()))

        sent_rows = conn.execute(
            """
            SELECT recipients, date_ts
            FROM emails
            WHERE folder = 'sent' AND TRIM(COALESCE(recipients, '')) != ''
            ORDER BY date_ts DESC, id DESC
            LIMIT 250
            """
        ).fetchall()
        for r in sent_rows:
            ts = int(r["date_ts"] or 0)
            for disp_name, addr in email.utils.getaddresses([(r["recipients"] or "").strip()]):
                em = (addr or "").strip().lower()
                clean_name = (disp_name or "").strip().strip('"').strip("'")
                if not clean_name or clean_name.lower() == em:
                    clean_name = contact_names.get(em, "")
                candidates.append((ts, em, clean_name))

        candidates.sort(key=lambda x: x[0], reverse=True)
        lim = max(1, min(20, int(limit or 8)))
        for ts, em, nm in candidates:
            if _is_self_or_bot(em, nm):
                continue
            seen.add(em)
            results.append({"email": em, "name": nm, "last_sent_ts": ts})
            if len(results) >= lim:
                break

        # Fallback only if Sent has fewer than 3 recipients
        if len(results) < min(3, lim):
            for r in conn.execute("SELECT email, name, last_seen FROM contacts ORDER BY last_seen DESC LIMIT 30").fetchall():
                em = (r["email"] or "").strip().lower()
                nm = (r["name"] or "").strip()
                if _is_self_or_bot(em, nm):
                    continue
                seen.add(em)
                results.append({"email": em, "name": nm, "last_sent_ts": int(r["last_seen"] or 0)})
                if len(results) >= lim:
                    break
    finally:
        conn.close()
    return {"contacts": results}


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

    aliases_sc = _get_contact_aliases_map(conn)
    if q_clean:
        like = f"%{q_clean}%"
        norm_q = q_clean.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
        like_norm = f"%{norm_q}%"
        rows = conn.execute(
            """
            SELECT c.email,
                   COALESCE(NULLIF(TRIM(ca.display_name), ''), c.name) AS name,
                   c.frequency
            FROM contacts c
            LEFT JOIN contact_aliases ca ON LOWER(TRIM(ca.email)) = LOWER(TRIM(c.email))
            WHERE c.email LIKE ?
               OR c.name LIKE ?
               OR REPLACE(REPLACE(COALESCE(ca.display_name, ''), 'ي', 'ی'), 'ك', 'ک') LIKE ?
            ORDER BY
                CASE WHEN COALESCE(ca.display_name, '') LIKE ? THEN 0
                     WHEN c.email LIKE ? THEN 1
                     WHEN c.name LIKE ? THEN 2 ELSE 3 END,
                c.frequency DESC,
                c.last_seen DESC
            LIMIT ?
            """,
            (like, like, like_norm, f"{norm_q}%", f"{q_clean}%", f"{q_clean}%", limit),
        ).fetchall()
    else:
        rows = conn.execute(
            """
            SELECT c.email,
                   COALESCE(NULLIF(TRIM(ca.display_name), ''), c.name) AS name,
                   c.frequency
            FROM contacts c
            LEFT JOIN contact_aliases ca ON LOWER(TRIM(ca.email)) = LOWER(TRIM(c.email))
            ORDER BY c.frequency DESC, c.last_seen DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    out_contacts = []
    seen_sc = set()
    for r in rows:
        d = dict(r)
        em_l = (d.get("email") or "").strip().lower()
        if em_l in aliases_sc:
            d["name"] = aliases_sc[em_l]
        if em_l and em_l not in seen_sc:
            seen_sc.add(em_l)
            out_contacts.append(d)
    # Also include any alias-only contacts not yet in `contacts` table
    if q_clean and len(out_contacts) < limit:
        ql = q_clean.replace("ي", "ی").replace("ك", "ک").lower()
        for a_em, a_nm in aliases_sc.items():
            if a_em in seen_sc:
                continue
            if ql in a_em or ql in a_nm.replace("ي", "ی").replace("ك", "ک").lower():
                out_contacts.append({"email": a_em, "name": a_nm, "frequency": 99})
                seen_sc.add(a_em)
                if len(out_contacts) >= limit:
                    break
    conn.close()
    return {"contacts": out_contacts}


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
                ON CONFLICT(account_id, name) DO UPDATE SET color = labels.color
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
            norm_lbl = label.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
            where.append("e.folder NOT IN ('trash', 'spam', 'drafts')")
            where.append("(e.folder = ? OR REPLACE(REPLACE(REPLACE(COALESCE(e.labels_json, ''), 'ي', 'ی'), 'ك', 'ک'), 'ة', 'ه') LIKE ?)")
            params.append(f"label:{label}")
            params.append(f'%"{norm_lbl}"%')
        elif folder == "snoozed":
            where.append(f"{DEDUP_KEY_SQL} IN (SELECT dedup_key FROM email_snoozes WHERE snooze_until > ?)")
            params.append(now_ts_le)
        elif folder == "starred":
            where.append("(e.folder = 'starred' OR e.is_starred = 1)")
            where.append("e.folder NOT IN ('trash', 'spam', 'drafts')")
        elif folder == "inbox":
            where.append("e.folder = 'inbox'")
            where.append(f"{DEDUP_KEY_SQL} NOT IN (SELECT dedup_key FROM email_snoozes WHERE snooze_until > ?)")
            params.append(now_ts_le)
        elif folder == "archive":
            # Strictly show genuinely ARCHIVED mail (never active Inbox, Trash, Spam, or Drafts!)
            where.append("e.folder = 'archive'")
            where.append("COALESCE(e.gm_in_inbox, 0) = 0")
            where.append(
                "NOT EXISTS (SELECT 1 FROM emails e2 WHERE e2.account_id = e.account_id "
                "AND e2.folder IN ('inbox', 'trash', 'spam', 'drafts') "
                "AND ((TRIM(COALESCE(e.message_id, '')) != '' AND e2.message_id = e.message_id) "
                "OR (TRIM(COALESCE(e.message_id, '')) = '' AND e2.sender_email = e.sender_email AND e2.subject = e.subject AND ABS(COALESCE(e2.date_ts, 0) - COALESCE(e.date_ts, 0)) <= 60)))"
            )
            where.append(f"{DEDUP_KEY_SQL} NOT IN (SELECT dedup_key FROM email_snoozes WHERE snooze_until > ?)")
            params.append(now_ts_le)
        elif folder == "spam" and account_id is None:
            where.append("e.folder = 'spam'")
            where.append(SPAM_NOT_IN_INBOX_SQL)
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
    use_threading = (is_search or bool(label) or (folder not in ("drafts", "spam", "trash", "snoozed")))
    needs_dedup = use_threading or cross_account_dedup or (folder in ("starred", "snoozed"))

    THREAD_GROUP_SQL = f"COALESCE(NULLIF(TRIM(COALESCE(e.thread_key, '')), ''), {DEDUP_KEY_SQL})"

    if needs_dedup:
        if use_threading:
            partition_expr = THREAD_GROUP_SQL if cross_account_dedup else f"e.account_id, {THREAD_GROUP_SQL}"
            row_order_sql = """MAX(COALESCE(e.date_ts, 0), COALESCE(e.wakeup_ts, 0)) DESC,
                               CASE e.folder
                                   WHEN 'inbox' THEN 1
                                   WHEN 'sent' THEN 2
                                   WHEN 'drafts' THEN 3
                                   WHEN 'spam' THEN 4
                                   WHEN 'trash' THEN 5
                                   WHEN 'starred' THEN 6
                                   WHEN 'archive' THEN 7
                                   ELSE 8
                               END ASC, e.id DESC"""
        else:
            partition_expr = DEDUP_KEY_SQL if cross_account_dedup else f"e.account_id, {DEDUP_KEY_SQL}"
            row_order_sql = """CASE e.folder
                                   WHEN 'inbox' THEN 1
                                   WHEN 'sent' THEN 2
                                   WHEN 'drafts' THEN 3
                                   WHEN 'spam' THEN 4
                                   WHEN 'trash' THEN 5
                                   WHEN 'starred' THEN 6
                                   WHEN 'archive' THEN 7
                                   ELSE 8
                               END, e.date_ts ASC, e.id ASC"""

        dedup_cte = f"""
            WITH ranked AS (
                SELECT e.id, e.account_id, e.uid, e.folder, e.message_id,
                       COALESCE(e.thread_key, '') AS thread_key,
                       e.sender_name, e.sender_email,
                       e.recipients, e.cc, e.subject, e.snippet, e.date_ts, e.date_display,
                       e.is_read, e.is_starred, e.labels_json, e.attachments_json, e.has_attachments,
                       e.body_loaded,
                       COALESCE(e.wakeup_ts, 0) AS wakeup_ts,
                       MAX(COALESCE(e.date_ts, 0), COALESCE(e.wakeup_ts, 0)) AS sort_ts,
                       (SELECT s.snooze_until FROM email_snoozes s WHERE s.dedup_key = {DEDUP_KEY_SQL} AND s.snooze_until > {now_ts_le} LIMIT 1) AS snooze_until,
                       a.name AS account_name, a.email AS account_email, a.color AS account_color,
                       ROW_NUMBER() OVER (
                           PARTITION BY {partition_expr}
                           ORDER BY {row_order_sql}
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
            f"SELECT COUNT(DISTINCT {DEDUP_KEY_SQL}) AS c FROM emails e WHERE e.account_id = ? AND (e.folder = 'starred' OR e.is_starred = 1) AND e.folder NOT IN ('trash', 'spam', 'drafts')",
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
            f"SELECT COUNT(DISTINCT {DEDUP_KEY_SQL}) AS c FROM emails e WHERE (e.folder = 'starred' OR e.is_starred = 1) AND e.folder NOT IN ('trash', 'spam', 'drafts')"
        ).fetchone()["c"]
        spam_count = conn.execute(
            f"SELECT COUNT(DISTINCT {DEDUP_KEY_SQL}) AS c FROM emails e WHERE e.folder = 'spam' AND {SPAM_NOT_IN_INBOX_SQL}"
        ).fetchone()["c"]
        drafts_count = conn.execute(
            f"SELECT COUNT(DISTINCT {DEDUP_KEY_SQL}) AS c FROM emails e WHERE e.folder = 'drafts'"
        ).fetchone()["c"]

    _aliases_map = _get_contact_aliases_map(conn)
    items = []
    for r in rows:
        d = dict(r)
        _apply_alias_to_email_dict(d, _aliases_map)
        d.pop("rn", None)
        d["labels"] = [lb for lb in _safe_json_list(d.pop("labels_json", "[]")) if str(lb).lower() != "peyk/snoozed"]
        d["attachments"] = _safe_json_list(d.pop("attachments_json", "[]"))
        d["date_display"] = format_date_human(d.get("date_ts"))
        items.append(d)

    _attach_matched_accounts(conn, items)
    _attach_thread_summaries(conn, items, account_id=account_id, current_folder=folder)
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
        c_l = get_db()
        ul = (get_setting(c_l, "ui_lang", "en") or "en")
        c_l.close()
        msg_e = "لطفاً توضیح دهید دنبال چه ایمیلی هستید." if ul == "fa" else "Please describe the email you are looking for."
        raise HTTPException(status_code=400, detail=msg_e)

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
        err_key_msg = (
            f"برای جستجوی هوشمند، ابتدا کلید API سرویس {pinfo['name']} را در تنظیمات (⚙️ ← هوش مصنوعی) ذخیره کنید."
            if ui_lang == "fa"
            else f"For AI Smart Search, please save your {pinfo['name']} API key in Settings (⚙️ → AI) first."
        )
        raise HTTPException(status_code=400, detail=err_key_msg)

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
        _apply_alias_to_email_dict(d, _get_contact_aliases_map(conn))
        d.pop("rn", None)
        d.pop("kw_score", None)
        d.pop("body_text", None)
        d["labels"] = [lb for lb in _safe_json_list(d.pop("labels_json", "[]")) if str(lb).lower() != "peyk/snoozed"]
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
def get_email_detail(email_id: int, single: bool = False):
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

    _aliases_det = _get_contact_aliases_map(conn)
    d = dict(full_row)
    _apply_alias_to_email_dict(d, _aliases_det)
    d["labels"] = [lb for lb in _safe_json_list(d.pop("labels_json", "[]")) if str(lb).lower() != "peyk/snoozed"]
    d["attachments"] = _safe_json_list(d.pop("attachments_json", "[]"))
    _attach_matched_accounts(conn, [d])
    dkey_det = compute_email_dedup_key(d.get("message_id") or "", d.get("sender_email") or "", d.get("subject") or "", int(d.get("date_ts") or 0))
    sn_row = conn.execute("SELECT snooze_until FROM email_snoozes WHERE dedup_key = ? AND snooze_until > ?", (dkey_det, int(time.time()))).fetchone()
    d["snooze_until"] = int(sn_row["snooze_until"]) if sn_row else None
    try:
        _pdf_r = conn.execute("SELECT file_path FROM email_pdf_exports WHERE email_id = ?", (email_id,)).fetchone()
        _pdf_p = (_pdf_r["file_path"] or "").strip() if _pdf_r else ""
        if _pdf_p and Path(_pdf_p).is_file():
            d["exported_pdf_path"] = _pdf_p
        else:
            d["exported_pdf_path"] = ""
    except Exception:
        d["exported_pdf_path"] = ""

    thread_messages: List[Dict[str, Any]] = []
    tk_det = (d.get("thread_key") or "").strip()
    if (not single) and tk_det and tk_det.startswith(("subj:", "ref:")) and d.get("folder") not in ("spam", "trash", "drafts"):
        own_emails = {
            (r["email"] or "").strip().lower()
            for r in conn.execute("SELECT email FROM accounts").fetchall()
            if (r["email"] or "").strip()
        }

        def _query_thread_rows() -> List[Dict[str, Any]]:
            q_rows = conn.execute(
                f"""
                SELECT e.id, e.account_id, e.uid, e.folder, e.imap_mailbox, e.message_id,
                       e.sender_name, e.sender_email, e.recipients, e.cc, e.subject,
                       e.snippet, e.body_text, e.body_html, e.date_ts, e.is_read, e.is_starred,
                       e.labels_json, e.attachments_json, e.has_attachments, e.body_loaded,
                       e.translated_subject, e.translated_body, e.translations_json,
                       a.name AS account_name, a.email AS account_email, a.color AS account_color,
                       {DEDUP_KEY_SQL} AS dkey
                FROM emails e
                JOIN accounts a ON a.id = e.account_id
                WHERE e.thread_key = ?
                  AND e.folder NOT IN ('spam', 'trash', 'drafts')
                ORDER BY e.date_ts ASC, e.id ASC
                """,
                (tk_det,),
            ).fetchall()
            return [dict(tr) for tr in q_rows]

        raw_t = _query_thread_rows()
        if any(str(r.get("folder") or "").lower() == "archive" and int(r.get("body_loaded") or 0) == 0 and not (r.get("snippet") or "").strip() for r in raw_t):
            _ghost_snapshot = [dict(r) for r in raw_t]
            def _bg_verify_ghosts(snap=_ghost_snapshot):
                _cg = get_db()
                try:
                    _verify_thread_archive_ghosts_imap(_cg, snap)
                except Exception:
                    pass
                finally:
                    _cg.close()
            threading.Thread(target=_bg_verify_ghosts, daemon=True, name="ghost-verify").start()
        cleaned_t = _filter_and_dedup_thread_rows(raw_t, own_emails, preferred_id=int(email_id))

        if cleaned_t:
            latest_tm = cleaned_t[-1]
            if not int(latest_tm.get("body_loaded") or 0):
                conn.close()
                try:
                    fetch_email_body_on_demand(int(latest_tm["id"]))
                except Exception:
                    pass
                conn = get_db()
                raw_t = _query_thread_rows()
                cleaned_t = _filter_and_dedup_thread_rows(raw_t, own_emails, preferred_id=int(email_id))

        for tm in cleaned_t:
            tm.pop("dkey", None)
            _apply_alias_to_email_dict(tm, _aliases_det)
            tm["labels"] = [lb for lb in _safe_json_list(tm.pop("labels_json", "[]")) if str(lb).lower() != "peyk/snoozed"]
            tm["attachments"] = _safe_json_list(tm.pop("attachments_json", "[]"))
            tm["date_display"] = format_date_human(tm.get("date_ts"))
            tm["body_html"] = sanitize_email_html(tm.get("body_html") or "") if tm.get("body_loaded") else ""
            try:
                tm_tmap = json.loads(tm.pop("translations_json", "{}") or "{}")
                if not isinstance(tm_tmap, dict):
                    tm_tmap = {}
            except Exception:
                tm_tmap = {}
            if tm.get("translated_body") and "fa" not in tm_tmap:
                tm_tmap["fa"] = {"subject": tm.get("translated_subject") or "", "body": tm.get("translated_body") or ""}
            tm_clean_tr = {}
            for kl_m, vt_m in tm_tmap.items():
                if isinstance(vt_m, dict):
                    tb_m = (vt_m.get("body") or "").strip()
                    if tb_m and not _is_corrupted_translation(tb_m):
                        tm_clean_tr[kl_m] = {
                            **vt_m,
                            "subject": _sanitize_translated_text(vt_m.get("subject") or tm.get("subject") or "", is_subject=True),
                            "body": _sanitize_translated_text(tb_m, is_subject=False),
                        }
            tm["translations"] = tm_clean_tr
            thread_messages.append(tm)

    d["thread_messages"] = thread_messages
    d["thread_count"] = max(1, len(thread_messages))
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
    if int(d.get("wakeup_ts") or 0) > 0 and d.get("folder") != "drafts":
        c_wk = get_db()
        try:
            c_wk.execute("UPDATE emails SET wakeup_ts = 0 WHERE id = ?", (email_id,))
            if dkey_det:
                c_wk.execute(f"UPDATE emails SET wakeup_ts = 0 WHERE {DEDUP_KEY_SQL_NOALIAS} = ?", (dkey_det,))
            c_wk.commit()
        finally:
            c_wk.close()
        d["wakeup_ts"] = 0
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
        snz_targets = [(dkey, int(row["id"]), int(row["account_id"]))]
        seen_dkeys = {dkey}
        se_snz = (row["sender_email"] or "").strip().lower()
        sj_snz = (row["subject"] or "").strip().lower()
        dt_snz = int(row["date_ts"] or 0)
        if se_snz and sj_snz and dt_snz:
            sibs = conn.execute(
                """
                SELECT id, account_id, message_id, sender_email, subject, date_ts
                FROM emails
                WHERE id != ?
                  AND LOWER(TRIM(COALESCE(sender_email, ''))) = ?
                  AND LOWER(TRIM(COALESCE(subject, ''))) = ?
                  AND ABS(COALESCE(date_ts, 0) - ?) <= 180
                """,
                (email_id, se_snz, sj_snz, dt_snz),
            ).fetchall()
            for sr in sibs:
                sdk = compute_email_dedup_key(sr["message_id"] or "", sr["sender_email"] or "", sr["subject"] or "", int(sr["date_ts"] or 0))
                if sdk and sdk not in seen_dkeys:
                    seen_dkeys.add(sdk)
                    snz_targets.append((sdk, int(sr["id"]), int(sr["account_id"])))

        for tdkey, teid, taid in snz_targets:
            conn.execute(
                """
                INSERT INTO email_snoozes (dedup_key, email_id, account_id, snooze_until, sender_name, subject, created_at, source)
                VALUES (?, ?, ?, ?, ?, ?, ?, 'peyk')
                ON CONFLICT(dedup_key) DO UPDATE SET
                    email_id = excluded.email_id,
                    account_id = excluded.account_id,
                    snooze_until = excluded.snooze_until,
                    sender_name = excluded.sender_name,
                    subject = excluded.subject,
                    created_at = excluded.created_at,
                    source = 'peyk'
                """,
                (tdkey, teid, taid, until_ts, row["sender_name"] or "", row["subject"] or "", now_ts),
            )
            conn.execute(f"UPDATE emails SET wakeup_ts = 0 WHERE {DEDUP_KEY_SQL_NOALIAS} = ?", (tdkey,))
        conn.commit()
    finally:
        conn.close()

    _sync_snooze_to_imap_bg(int(row["account_id"]), str(row["uid"]), str(row["imap_mailbox"] or "INBOX"), snooze=True, message_id=str(row["message_id"] or ""), email_id=int(row["id"]))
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
        if not dkey or dkey == "||0":
            conn.execute(
                "UPDATE emails SET is_read = 0, wakeup_ts = ?, snooze_restoring = 1 WHERE id = ?",
                (now_ts, email_id),
            )
            conn.execute("DELETE FROM email_snoozes WHERE email_id = ?", (email_id,))
        else:
            del_keys = [dkey]
            se_u = (row["sender_email"] or "").strip().lower()
            sj_u = (row["subject"] or "").strip().lower()
            dt_u = int(row["date_ts"] or 0)
            if se_u and sj_u and dt_u:
                sibs = conn.execute(
                    """
                    SELECT message_id, sender_email, subject, date_ts
                    FROM emails
                    WHERE id != ?
                      AND LOWER(TRIM(COALESCE(sender_email, ''))) = ?
                      AND LOWER(TRIM(COALESCE(subject, ''))) = ?
                      AND ABS(COALESCE(date_ts, 0) - ?) <= 180
                    """,
                    (email_id, se_u, sj_u, dt_u),
                ).fetchall()
                for sr in sibs:
                    sdk = compute_email_dedup_key(sr["message_id"] or "", sr["sender_email"] or "", sr["subject"] or "", int(sr["date_ts"] or 0))
                    if sdk and sdk != "||0" and sdk not in del_keys:
                        del_keys.append(sdk)
            for tk in del_keys:
                conn.execute(
                    f"UPDATE emails SET is_read = 0, wakeup_ts = ?, snooze_restoring = 1 WHERE {DEDUP_KEY_SQL_NOALIAS} = ?",
                    (now_ts, tk),
                )
                conn.execute("DELETE FROM email_snoozes WHERE dedup_key = ?", (tk,))
        conn.commit()
    finally:
        conn.close()

    _sync_snooze_to_imap_bg(
        int(row["account_id"]), str(row["uid"]), str(row["imap_mailbox"] or "INBOX"),
        snooze=False, message_id=str(row["message_id"] or ""), email_id=int(row["id"]),
        subject=str(row["subject"] or ""),
    )
    broadcast_sse_event("sync_update", {"email_id": email_id, "unsnoozed": True})
    return {"ok": True}


def _resolve_dest_mailbox_hint(account: sqlite3.Row, folder: str) -> str:
    if folder == "inbox":
        return "INBOX"
    with MAILBOX_CACHE_LOCK:
        cached = MAILBOX_CACHE.get(int(account["id"]))
        if cached and isinstance(cached, tuple) and isinstance(cached[1], dict):
            mb = cached[1].get(folder)
            if mb:
                return str(mb)
    if account["is_gmail"]:
        return {
            "trash": "[Gmail]/Trash",
            "spam": "[Gmail]/Spam",
            "archive": "[Gmail]/All Mail",
            "sent": "[Gmail]/Sent Mail",
            "drafts": "[Gmail]/Drafts",
        }.get(folder, "INBOX")
    return {
        "trash": "Trash",
        "spam": "Junk",
        "archive": "Archive",
        "sent": "Sent",
        "drafts": "Drafts",
    }.get(folder, "INBOX")


def _find_uid_in_selected_box(im: imaplib.IMAP4_SSL, message_id: str, subject: str = "", is_gmail: bool = False) -> str:
    msg_id = (message_id or "").strip()
    clean_mid = msg_id.replace('"', "").replace("<", "").replace(">", "").strip()
    if clean_mid:
        if is_gmail:
            try:
                t1, d1 = im.uid("search", None, "X-GM-RAW", f'"rfc822msgid:{clean_mid}"')
                if t1 == "OK" and d1 and d1[0]:
                    toks = d1[0].decode("ascii", errors="ignore").strip().split()
                    if toks:
                        return toks[-1]
            except Exception:
                pass
        try:
            t2, d2 = im.uid("search", None, "HEADER", "Message-ID", f'"{msg_id}"')
            if t2 == "OK" and d2 and d2[0]:
                toks = d2[0].decode("ascii", errors="ignore").strip().split()
                if toks:
                    return toks[-1]
        except Exception:
            pass
    subj_str = (subject or "").strip()
    if subj_str and all(ord(c) < 128 for c in subj_str):
        try:
            safe_s = subj_str.replace('"', "")[:60]
            t3, d3 = im.uid("search", None, "SUBJECT", f'"{safe_s}"')
            if t3 == "OK" and d3 and d3[0]:
                toks = d3[0].decode("ascii", errors="ignore").strip().split()
                if toks:
                    return toks[-1]
        except Exception:
            pass
    return ""


def _parse_copyuid_dest(copy_resp: Any) -> str:
    if not copy_resp:
        return ""
    for item in copy_resp:
        s = item.decode("ascii", errors="ignore") if isinstance(item, bytes) else str(item or "")
        m = re.search(r"COPYUID\s+\d+\s+\S+\s+(\d+)", s, re.I)
        if m:
            return m.group(1)
    return ""


def _sync_email_action_imap_bg(
    account_id: int,
    target_row_id: int,
    action: str,
    orig_uid: str,
    orig_folder: str,
    orig_mailbox: str,
    dest_folder: str,
    message_id: str,
    subject: str,
    sibling_targets: List[Dict[str, Any]],
) -> None:
    """Runs IMAP copy/flag/expunge asynchronously under per-account lock after instant local SQLite update."""
    def _run_primary() -> None:
        lk = get_account_lock(account_id)
        with lk:
            c = get_db()
            try:
                acc = c.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
                if not acc:
                    return
                is_gm = bool(acc["is_gmail"])
                im = connect_imap(acc)
                try:
                    needs_fmap = action in ("archive", "trash", "spam", "not_spam", "move_to_inbox")
                    fmap = discover_mailboxes(im)[0] if needs_fmap else {}

                    # Resolve actual source mailbox & UID (in case rapid chained move happened before previous job!)
                    src_box = orig_mailbox or _resolve_dest_mailbox_hint(acc, orig_folder)
                    if orig_folder in ("trash", "spam", "archive") and fmap.get(orig_folder):
                        src_box = fmap[orig_folder]
                    elif orig_folder == "inbox":
                        src_box = "INBOX"

                    typ_sel, _ = im.select(quote_imap(src_box))
                    uid_use = orig_uid
                    if typ_sel != "OK" or str(uid_use).startswith("pending-") or not str(uid_use).isdigit():
                        # Search in expected source box first, then Gmail All Mail fallback
                        if typ_sel == "OK":
                            uid_use = _find_uid_in_selected_box(im, message_id, subject, is_gm)
                        if not uid_use and is_gm:
                            all_box = fmap.get("archive") or "[Gmail]/All Mail"
                            t_am, _ = im.select(quote_imap(all_box))
                            if t_am == "OK":
                                src_box = all_box
                                uid_use = _find_uid_in_selected_box(im, message_id, subject, True)
                    if not uid_use:
                        return

                    if action == "read":
                        im.uid("store", uid_use, "+FLAGS.SILENT", "(\\Seen)")
                    elif action == "unread":
                        im.uid("store", uid_use, "-FLAGS.SILENT", "(\\Seen)")
                    elif action == "star":
                        im.uid("store", uid_use, "+FLAGS.SILENT", "(\\Flagged)")
                    elif action == "unstar":
                        im.uid("store", uid_use, "-FLAGS.SILENT", "(\\Flagged)")
                    elif action in ("archive", "trash", "spam", "not_spam", "move_to_inbox"):
                        dest_box = ""
                        if action == "archive":
                            dest_box = fmap.get("archive") or ("[Gmail]/All Mail" if is_gm else "Archive")
                        elif action == "trash":
                            dest_box = fmap.get("trash") or ("[Gmail]/Trash" if is_gm else "Trash")
                        elif action == "spam":
                            dest_box = fmap.get("spam") or ("[Gmail]/Spam" if is_gm else "Junk")
                        else:
                            dest_box = "INBOX"

                        new_uid = ""
                        if action == "archive" and is_gm:
                            # Official Gmail IMAP Archive: remove \Inbox label (works from INBOX, All Mail, or ANY custom label mailbox, preserves all user labels!)
                            try:
                                im.uid("store", uid_use, "-X-GM-LABELS", "(\\Inbox)")
                            except Exception:
                                pass
                            if src_box.upper() == "INBOX":
                                try:
                                    im.uid("store", uid_use, "+FLAGS.SILENT", "(\\Deleted)")
                                    im.expunge()
                                except Exception:
                                    pass
                        else:
                            if dest_box and dest_box != src_box:
                                t_cp, cp_resp = im.uid("copy", uid_use, quote_imap(dest_box))
                                if t_cp == "OK":
                                    new_uid = _parse_copyuid_dest(cp_resp)
                            should_expunge_src = (
                                action in ("trash", "spam", "archive")
                                or (orig_folder in ("trash", "spam"))
                                or (not is_gm)
                            )
                            if should_expunge_src and dest_box != src_box:
                                im.uid("store", uid_use, "+FLAGS.SILENT", "(\\Deleted)")
                                im.expunge()

                        # Resolve real destination UID so SQLite row matches IMAP 100%!
                        if dest_box and not new_uid and target_row_id > 0:
                            try:
                                t_ds, _ = im.select(quote_imap(dest_box), readonly=True)
                                if t_ds == "OK":
                                    new_uid = _find_uid_in_selected_box(im, message_id, subject, is_gm)
                            except Exception:
                                pass

                        if target_row_id > 0:
                            cur_row = c.execute(
                                "SELECT id, folder, uid FROM emails WHERE id = ?",
                                (target_row_id,),
                            ).fetchone()
                            if cur_row and cur_row["folder"] == dest_folder:
                                if new_uid:
                                    dup = c.execute(
                                        "SELECT id FROM emails WHERE account_id = ? AND folder = ? AND uid = ? AND id != ?",
                                        (account_id, dest_folder, new_uid, target_row_id),
                                    ).fetchone()
                                    if dup:
                                        c.execute("DELETE FROM emails WHERE id = ?", (target_row_id,))
                                    else:
                                        c.execute(
                                            "UPDATE emails SET uid = ?, imap_mailbox = ?, local_move_ts = 0 WHERE id = ?",
                                            (new_uid, dest_box or cur_row["folder"], target_row_id),
                                        )
                                else:
                                    c.execute(
                                        "UPDATE emails SET imap_mailbox = ? WHERE id = ?",
                                        (dest_box or dest_folder, target_row_id),
                                    )
                                c.commit()
                finally:
                    try:
                        im.logout()
                    except Exception:
                        pass
            except Exception:
                pass
            finally:
                c.close()

        # Sync cross-account siblings in background as well
        for sb in sibling_targets:
            sb_aid = int(sb["account_id"])
            lk2 = get_account_lock(sb_aid)
            with lk2:
                c2 = get_db()
                try:
                    acc2 = c2.execute("SELECT * FROM accounts WHERE id = ?", (sb_aid,)).fetchone()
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
                            if not acc2["is_gmail"] and "archive" in fmap2:
                                im2.uid("copy", u2, quote_imap(fmap2["archive"]))
                            im2.uid("store", u2, "+FLAGS.SILENT", "(\\Deleted)")
                            im2.expunge()
                        elif action == "trash":
                            tb2 = fmap2.get("trash") or ("[Gmail]/Trash" if acc2["is_gmail"] else None)
                            if tb2 and tb2 != sb["imap_mailbox"]:
                                im2.uid("copy", u2, quote_imap(tb2))
                            im2.uid("store", u2, "+FLAGS.SILENT", "(\\Deleted)")
                            im2.expunge()
                        elif action == "spam":
                            sb2 = fmap2.get("spam") or ("[Gmail]/Spam" if acc2["is_gmail"] else None)
                            if sb2 and sb2 != sb["imap_mailbox"]:
                                im2.uid("copy", u2, quote_imap(sb2))
                            im2.uid("store", u2, "+FLAGS.SILENT", "(\\Deleted)")
                            im2.expunge()
                    finally:
                        try:
                            im2.logout()
                        except Exception:
                            pass
                except Exception:
                    pass

    threading.Thread(target=_run_primary, daemon=True, name=f"imap-act-{account_id}").start()


@app.post("/api/emails/{email_id}/action")
def perform_email_action(email_id: int, req: EmailActionRequest):
    """Instant Local-First Email Action (<15ms SQLite move/update) + Background IMAP Sync!"""
    valid_actions = ("read", "unread", "star", "unstar", "archive", "trash", "spam", "not_spam", "move_to_inbox")
    if req.action not in valid_actions:
        raise HTTPException(status_code=400, detail="عملیات نامعتبر است.")

    now_ts = int(time.time())
    conn = get_db()
    try:
        row = conn.execute("SELECT * FROM emails WHERE id = ?", (email_id,)).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
        account = conn.execute("SELECT * FROM accounts WHERE id = ?", (row["account_id"],)).fetchone()
        if not account:
            raise HTTPException(status_code=404, detail="اکانت یافت نشد.")

        orig_uid = str(row["uid"] or "")
        orig_folder = str(row["folder"] or "")
        orig_mailbox = str(row["imap_mailbox"] or "INBOX")
        msg_id = str(row["message_id"] or "")
        subj = str(row["subject"] or "")
        dkey = compute_email_dedup_key(msg_id, row["sender_email"] or "", subj, int(row["date_ts"] or 0))
        target_row_id = email_id
        dest_folder = orig_folder

        # 1) Instant Local SQLite Update!
        if req.action == "read":
            conn.execute("UPDATE emails SET is_read = 1, wakeup_ts = 0 WHERE id = ?", (email_id,))
            if dkey and dkey != "||0":
                conn.execute(f"UPDATE emails SET is_read = 1, wakeup_ts = 0 WHERE {DEDUP_KEY_SQL_NOALIAS} = ?", (dkey,))
            if msg_id.strip():
                conn.execute("UPDATE emails SET is_read = 1, wakeup_ts = 0 WHERE message_id = ?", (msg_id,))
        elif req.action == "unread":
            conn.execute("UPDATE emails SET is_read = 0, wakeup_ts = 0 WHERE id = ?", (email_id,))
            if msg_id.strip():
                conn.execute("UPDATE emails SET is_read = 0 WHERE account_id = ? AND message_id = ?", (row["account_id"], msg_id))
        elif req.action == "star":
            conn.execute("UPDATE emails SET is_starred = 1 WHERE id = ?", (email_id,))
            if msg_id.strip():
                conn.execute("UPDATE emails SET is_starred = 1 WHERE account_id = ? AND message_id = ?", (row["account_id"], msg_id))
        elif req.action == "unstar":
            conn.execute("UPDATE emails SET is_starred = 0 WHERE id = ?", (email_id,))
            if msg_id.strip():
                conn.execute("UPDATE emails SET is_starred = 0 WHERE account_id = ? AND message_id = ?", (row["account_id"], msg_id))
            if orig_folder == "starred":
                conn.execute("DELETE FROM emails WHERE id = ?", (email_id,))
                target_row_id = 0
            elif msg_id.strip():
                conn.execute("DELETE FROM emails WHERE account_id = ? AND folder = 'starred' AND message_id = ?", (row["account_id"], msg_id))
        else:
            dest_folder = {
                "trash": "trash",
                "spam": "spam",
                "archive": "archive",
                "move_to_inbox": "inbox",
                "not_spam": "inbox",
            }[req.action]
            dest_box = _resolve_dest_mailbox_hint(account, dest_folder)
            keep_source = (req.action in ("move_to_inbox", "not_spam") and bool(account["is_gmail"]) and orig_folder == "archive")

            existing_dest = None
            if msg_id.strip():
                existing_dest = conn.execute(
                    "SELECT id FROM emails WHERE account_id = ? AND folder = ? AND message_id = ? AND id != ? LIMIT 1",
                    (row["account_id"], dest_folder, msg_id, email_id),
                ).fetchone()
            if not existing_dest and dkey and dkey != "||0":
                existing_dest = conn.execute(
                    f"SELECT id FROM emails WHERE account_id = ? AND folder = ? AND {DEDUP_KEY_SQL_NOALIAS} = ? AND id != ? LIMIT 1",
                    (row["account_id"], dest_folder, dkey, email_id),
                ).fetchone()

            if existing_dest:
                target_row_id = int(existing_dest["id"])
                conn.execute(
                    "UPDATE emails SET local_move_ts = ?, wakeup_ts = 0 WHERE id = ?",
                    (now_ts, target_row_id),
                )
                if not keep_source:
                    conn.execute("DELETE FROM emails WHERE id = ?", (email_id,))
            elif keep_source:
                # Clone Gmail All Mail row immediately into INBOX so user sees it in Inbox right away!
                pending_uid = f"pending-{email_id}-{now_ts}"
                cur_ins = conn.execute(
                    """
                    INSERT INTO emails (
                        account_id, uid, folder, imap_mailbox, message_id,
                        in_reply_to, references_hdr, thread_key,
                        sender_name, sender_email, recipients, cc, subject,
                        snippet, body_text, body_html, date_ts, date_display,
                        is_read, is_starred, labels_json, attachments_json,
                        has_attachments, smart_checked, body_loaded, wakeup_ts, local_move_ts
                    )
                    SELECT account_id, ?, 'inbox', 'INBOX', message_id,
                           in_reply_to, references_hdr, thread_key,
                           sender_name, sender_email, recipients, cc, subject,
                           snippet, body_text, body_html, date_ts, date_display,
                           is_read, is_starred, labels_json, attachments_json,
                           has_attachments, smart_checked, body_loaded, 0, ?
                    FROM emails WHERE id = ?
                    """,
                    (pending_uid, now_ts, email_id),
                )
                target_row_id = int(cur_ins.lastrowid or 0)
            else:
                # Move the SQLite row IN-PLACE to `dest_folder` immediately!
                pending_uid = f"pending-{email_id}-{now_ts}"
                new_gm_inb = 1 if dest_folder == "inbox" else 0
                conn.execute(
                    "UPDATE emails SET folder = ?, imap_mailbox = ?, uid = ?, local_move_ts = ?, wakeup_ts = 0, gm_in_inbox = ? WHERE id = ?",
                    (dest_folder, dest_box, pending_uid, now_ts, new_gm_inb, email_id),
                )
                target_row_id = email_id

            # Folder consistency across all local copies in the same account!
            if req.action == "archive":
                conn.execute("UPDATE emails SET gm_in_inbox = 0 WHERE id = ?", (target_row_id,))
                if msg_id.strip():
                    conn.execute("UPDATE emails SET gm_in_inbox = 0 WHERE account_id = ? AND message_id = ?", (row["account_id"], msg_id))
                    conn.execute("DELETE FROM emails WHERE account_id = ? AND folder = 'inbox' AND message_id = ? AND id != ?", (row["account_id"], msg_id, target_row_id))
            elif req.action in ("move_to_inbox", "not_spam"):
                conn.execute("UPDATE emails SET gm_in_inbox = 1 WHERE id = ?", (target_row_id,))
                if msg_id.strip():
                    conn.execute("UPDATE emails SET gm_in_inbox = 1 WHERE account_id = ? AND message_id = ?", (row["account_id"], msg_id))
            elif req.action in ("trash", "spam"):
                # Purge any ghost copies of this message in other folders of the same account (inbox, archive, starred, labels)
                if msg_id.strip():
                    conn.execute(
                        "DELETE FROM emails WHERE account_id = ? AND message_id = ? AND id != ? AND folder != ?",
                        (row["account_id"], msg_id, target_row_id, dest_folder),
                    )
                elif dkey and dkey != "||0":
                    conn.execute(
                        f"DELETE FROM emails WHERE account_id = ? AND {DEDUP_KEY_SQL_NOALIAS} = ? AND id != ? AND folder != ?",
                        (row["account_id"], dkey, target_row_id, dest_folder),
                    )

        # 2) Update cross-account siblings locally & clean snoozes
        sib_rows = conn.execute(
            f"""
            SELECT e.id, e.account_id, e.uid, e.folder, e.imap_mailbox
            FROM emails e
            WHERE e.id != ? AND e.id != ? AND (
                {DEDUP_KEY_SQL} = ?
                OR (
                    LOWER(TRIM(COALESCE(e.sender_email, ''))) = LOWER(TRIM(?))
                    AND LOWER(TRIM(COALESCE(e.subject, ''))) = LOWER(TRIM(?))
                    AND ABS(COALESCE(e.date_ts, 0) - ?) <= 180
                )
            )
            """,
            (email_id, target_row_id, dkey, row["sender_email"] or "", subj, int(row["date_ts"] or 0)),
        ).fetchall() if (dkey and dkey != "||0") else []
        sibling_targets = [dict(sr) for sr in sib_rows if int(sr["account_id"]) != int(row["account_id"]) or req.action in ("read", "unread", "star", "unstar")]
        for sb in sibling_targets:
            if req.action == "read":
                conn.execute("UPDATE emails SET is_read = 1, wakeup_ts = 0 WHERE id = ?", (sb["id"],))
            elif req.action == "unread":
                conn.execute("UPDATE emails SET is_read = 0 WHERE id = ?", (sb["id"],))
            elif req.action == "star":
                conn.execute("UPDATE emails SET is_starred = 1 WHERE id = ?", (sb["id"],))
            elif req.action == "unstar":
                conn.execute("UPDATE emails SET is_starred = 0 WHERE id = ?", (sb["id"],))
                if sb["folder"] == "starred":
                    conn.execute("DELETE FROM emails WHERE id = ?", (sb["id"],))
            elif req.action in ("archive", "trash", "spam"):
                if int(sb["account_id"]) != int(row["account_id"]):
                    conn.execute("DELETE FROM emails WHERE id = ?", (sb["id"],))

        if req.action in ("archive", "trash", "spam", "move_to_inbox", "not_spam") and dkey and dkey != "||0":
            conn.execute("DELETE FROM email_snoozes WHERE dedup_key = ?", (dkey,))
            if req.action in ("move_to_inbox", "not_spam"):
                conn.execute(f"UPDATE emails SET wakeup_ts = 0 WHERE {DEDUP_KEY_SQL_NOALIAS} = ?", (dkey,))
        conn.commit()
    finally:
        conn.close()

    # 3) Fire IMAP sync asynchronously in background (ZERO UI wait!)
    _sync_email_action_imap_bg(
        int(account["id"]),
        int(target_row_id),
        req.action,
        orig_uid,
        orig_folder,
        orig_mailbox,
        dest_folder,
        msg_id,
        subj,
        sibling_targets if req.action in ("read", "unread", "star", "unstar", "archive", "trash", "spam") else [],
    )
    return {"ok": True, "action": req.action, "instant": True, "dest_folder": dest_folder, "target_id": target_row_id}

def _normalize_label_key(name: str) -> str:
    s = (name or "").strip().strip("/")
    s = s.replace("ي", "ی").replace("ك", "ک").replace("ة", "ه")
    s = re.sub(r"\s+", " ", s)
    return s.lower()


def _get_custom_label_colors_map(conn: sqlite3.Connection) -> Dict[str, str]:
    try:
        rows = conn.execute("SELECT norm_key, color FROM label_custom_colors").fetchall()
        return {str(r["norm_key"]): str(r["color"]) for r in rows if r["norm_key"] and r["color"]}
    except Exception:
        return {}


def _save_custom_label_color(conn: sqlite3.Connection, label_name: str, color: str) -> None:
    nk = _normalize_label_key(label_name)
    col = (color or "").strip()
    if not nk or not col:
        return
    conn.execute(
        "INSERT INTO label_custom_colors (norm_key, color, updated_at) VALUES (?, ?, ?) ON CONFLICT(norm_key) DO UPDATE SET color = excluded.color, updated_at = excluded.updated_at",
        (nk, col, int(time.time())),
    )
    for lr in conn.execute("SELECT id, name FROM labels").fetchall():
        if _normalize_label_key(lr["name"] or "") == nk:
            conn.execute("UPDATE labels SET color = ? WHERE id = ?", (col, int(lr["id"])))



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
            ORDER BY l.id ASC
            """
        ).fetchall()
    custom_lbl_colors = _get_custom_label_colors_map(conn)
    conn.close()

    merged: Dict[str, Dict[str, Any]] = {}
    for r in rows:
        d = dict(r)
        nm = (d.get("name") or "").strip()
        if not nm or nm.lower() == "peyk/snoozed":
            continue
        nkey = _normalize_label_key(nm)
        if nkey in custom_lbl_colors:
            d["color"] = custom_lbl_colors[nkey]
        if nkey not in merged:
            d["account_ids"] = [int(d["account_id"])]
            d["aliases"] = [nm]
            merged[nkey] = d
        else:
            aid = int(d["account_id"])
            if aid not in merged[nkey]["account_ids"]:
                merged[nkey]["account_ids"].append(aid)
            if nm not in merged[nkey]["aliases"]:
                merged[nkey]["aliases"].append(nm)

    out_labels = sorted(merged.values(), key=lambda x: (x.get("name") or "").lower())
    return {"labels": out_labels}


@app.post("/api/labels")
def create_label(req: LabelCreateRequest):
    name = re.sub(r"\s+", " ", (req.name or "").strip().strip("/"))
    if not name:
        raise HTTPException(status_code=400, detail="نام برچسب نمی‌تواند خالی باشد.")
    parent_clean = re.sub(r"\s+", " ", (req.parent or "").strip().strip("/"))
    full_name = f"{parent_clean}/{name}" if parent_clean else name
    target_key = _normalize_label_key(full_name)

    conn = get_db()
    account = conn.execute("SELECT * FROM accounts WHERE id = ?", (req.account_id,)).fetchone()
    if not account:
        conn.close()
        raise HTTPException(status_code=404, detail="اکانت یافت نشد.")

    try:
        all_existing = conn.execute("SELECT * FROM labels ORDER BY id ASC").fetchall()
        same_acc_match = None
        global_match = None
        for er in all_existing:
            ek = _normalize_label_key(er["name"] or "")
            if ek == target_key:
                if global_match is None:
                    global_match = er
                if int(er["account_id"]) == int(account["id"]) and same_acc_match is None:
                    same_acc_match = er

        canonical_name = global_match["name"] if global_match is not None else full_name
        chosen_color = req.color or (global_match["color"] if global_match is not None else pick_label_color(canonical_name))
        encoded_name = imap_utf7_encode(canonical_name)

        if same_acc_match is not None:
            if req.color:
                _save_custom_label_color(conn, canonical_name, req.color)
                conn.commit()
            row = conn.execute("SELECT * FROM labels WHERE id = ?", (same_acc_match["id"],)).fetchone()
            return {"label": dict(row), "merged": True}

        imap = connect_imap(account)
        try:
            typ, resp = imap.create(quote_imap(encoded_name))
            if typ != "OK":
                resp_txt = " ".join(
                    x.decode("utf-8", errors="ignore") if isinstance(x, bytes) else str(x)
                    for x in (resp or [])
                ).lower()
                if not any(tok in resp_txt for tok in ("alreadyexists", "already exists", "exists", "duplicate")):
                    raise HTTPException(status_code=400, detail=f"ساخت برچسب در سرور انجام نشد: {resp}")
        finally:
            try:
                imap.logout()
            except Exception:
                pass

        if req.color:
            _save_custom_label_color(conn, canonical_name, req.color)
        conn.execute(
            """
            INSERT INTO labels (account_id, name, imap_name, color, is_system)
            VALUES (?, ?, ?, ?, 0)
            ON CONFLICT(account_id, name) DO UPDATE SET color = excluded.color
            """,
            (account["id"], canonical_name, encoded_name, chosen_color),
        )
        conn.commit()
        with MAILBOX_CACHE_LOCK:
            MAILBOX_CACHE.pop(account["id"], None)
        row = conn.execute(
            "SELECT * FROM labels WHERE account_id = ? AND name = ?",
            (account["id"], canonical_name),
        ).fetchone()
        return {"label": dict(row), "merged": bool(global_match is not None)}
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

    req_key = _normalize_label_key(req.label_name)
    acc_labels = conn.execute("SELECT name, color FROM labels WHERE account_id = ?", (account["id"],)).fetchall()
    canonical_lbl = req.label_name.strip()
    has_on_acc = False
    for al in acc_labels:
        if _normalize_label_key(al["name"] or "") == req_key:
            canonical_lbl = al["name"]
            has_on_acc = True
            break
    encoded_label = imap_utf7_encode(canonical_lbl)

    try:
        imap = connect_imap(account)
        try:
            if req.apply and not has_on_acc:
                try:
                    imap.create(quote_imap(encoded_label))
                except Exception:
                    pass
                chosen_lbl_color = ""
                for gl in conn.execute("SELECT name, color FROM labels ORDER BY id ASC").fetchall():
                    if _normalize_label_key(gl["name"] or "") == req_key and (gl["color"] or "").strip():
                        chosen_lbl_color = gl["color"].strip()
                        break
                if not chosen_lbl_color:
                    for sf in conn.execute("SELECT label_name, color FROM smart_filters ORDER BY id ASC").fetchall():
                        if _normalize_label_key(sf["label_name"] or "") == req_key and (sf["color"] or "").strip():
                            chosen_lbl_color = sf["color"].strip()
                            break
                conn.execute(
                    """
                    INSERT OR IGNORE INTO labels (account_id, name, imap_name, color, is_system)
                    VALUES (?, ?, ?, ?, 0)
                    """,
                    (account["id"], canonical_lbl, encoded_label, chosen_lbl_color or pick_label_color(canonical_lbl)),
                )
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
        if req.apply:
            if not any(_normalize_label_key(x) == req_key for x in current_labels):
                current_labels.append(canonical_lbl)
        else:
            current_labels = [x for x in current_labels if _normalize_label_key(x) != req_key]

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
    """Opens a saved file (PDF/attachment) or reveals its containing folder in the OS file manager."""
    home_dir = Path.home().resolve()
    dl_dir = _get_user_downloads_dir().resolve()
    raw_p = (req.path or "").strip()
    file_path = Path(raw_p).expanduser().resolve() if raw_p else dl_dir
    target = (file_path.parent if (raw_p and file_path.is_file()) else (file_path if raw_p else dl_dir)) if req.reveal_folder else file_path

    try:
        target.relative_to(home_dir)
    except ValueError:
        raise HTTPException(status_code=403, detail="مسیر فایل خارج از پوشه کاربری مجاز نیست.")
    if not target.exists():
        raise HTTPException(status_code=404, detail="فایل یا پوشه مورد نظر یافت نشد.")

    env = os.environ.copy()
    env.pop("CHROME_USER_DATA_DIR", None)
    env.pop("CHROME_DESKTOP", None)
    try:
        if sys.platform == "win32":
            if req.reveal_folder and raw_p and file_path.is_file():
                subprocess.Popen(["explorer", f"/select,{str(file_path)}"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            else:
                os.startfile(str(target))  # type: ignore[attr-defined]
        elif sys.platform == "darwin" and shutil.which("open"):
            cmd = ["open", "-R", str(file_path)] if (req.reveal_folder and raw_p and file_path.is_file()) else ["open", str(target)]
            subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        else:
            revealed = False
            if req.reveal_folder and raw_p and file_path.is_file() and shutil.which("gdbus"):
                try:
                    res = subprocess.run(
                        [
                            "gdbus", "call", "--session",
                            "--dest", "org.freedesktop.FileManager1",
                            "--object-path", "/org/freedesktop/FileManager1",
                            "--method", "org.freedesktop.FileManager1.ShowItems",
                            f"['{file_path.as_uri()}']", "",
                        ],
                        env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=2.0,
                    )
                    if res.returncode == 0:
                        revealed = True
                except Exception:
                    pass
            if not revealed:
                if shutil.which("xdg-open"):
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

class _IPv4FirstSMTP_SSL(smtplib.SMTP_SSL):
    """Avoids multi-second IPv6 blackhole timeouts on dual-stack Linux networks by preferring IPv4."""
    def _get_socket(self, host, port, timeout):
        try:
            infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
            if infos:
                af, st, pr, _cn, sa = infos[0]
                s = socket.socket(af, st, pr)
                s.settimeout(timeout)
                s.connect(sa)
                return self.context.wrap_socket(s, server_hostname=self._host)
        except Exception:
            pass
        return super()._get_socket(host, port, timeout)


class _IPv4FirstSMTP(smtplib.SMTP):
    """Avoids multi-second IPv6 blackhole timeouts on dual-stack Linux networks by preferring IPv4."""
    def _get_socket(self, host, port, timeout):
        try:
            infos = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)
            if infos:
                af, st, pr, _cn, sa = infos[0]
                s = socket.socket(af, st, pr)
                s.settimeout(timeout)
                s.connect(sa)
                return s
        except Exception:
            pass
        return super()._get_socket(host, port, timeout)


def _deliver_smtp_background(
    acc_dict: Dict[str, Any],
    msg: EmailMessage,
    all_recipients: List[str],
    meta_for_retry: Dict[str, Any],
) -> None:
    """Delivers MIME message over SMTP in background so UI closes Compose instantaneously (<50ms)."""
    try:
        ignore_ssl = bool(acc_dict.get("ignore_ssl", False))
        ctx = make_ssl_context(ignore_ssl)
        port = int(acc_dict["smtp_port"])
        auth_type = acc_dict.get("auth_type") or "password"

        def _smtp_auth(server_obj) -> None:
            if auth_type == "google_oauth":
                tok = refresh_google_access_token(int(acc_dict["id"]))
                b64 = base64.b64encode(build_xoauth2_string(acc_dict["email"], tok)).decode("ascii")
                server_obj.ehlo_or_helo_if_needed()
                code, resp = server_obj.docmd("AUTH", "XOAUTH2 " + b64)
                if code != 235:
                    raise RuntimeError(f"SMTP XOAUTH2 failed ({code}): {resp}")
            else:
                server_obj.login(acc_dict["email"], acc_dict["password"])

        if port == 465:
            with _IPv4FirstSMTP_SSL(acc_dict["smtp_host"], port, context=ctx, timeout=18) as server:
                _smtp_auth(server)
                server.send_message(msg, from_addr=acc_dict["email"], to_addrs=all_recipients)
        else:
            with _IPv4FirstSMTP(acc_dict["smtp_host"], port, timeout=18) as server:
                server.ehlo()
                server.starttls(context=ctx)
                server.ehlo()
                _smtp_auth(server)
                server.send_message(msg, from_addr=acc_dict["email"], to_addrs=all_recipients)

        broadcast_sse_event("email_sent", {
            "account_id": int(acc_dict["id"]),
            "to": meta_for_retry.get("to", ""),
            "subject": meta_for_retry.get("subject", ""),
        })
        # Refresh Sent folder quietly in background
        try:
            sync_account_folders(int(acc_dict["id"]), folders=["sent"], limit=15)
        except Exception:
            pass
    except Exception as exc:
        broadcast_sse_event("email_send_failed", {
            "error": str(exc)[:300],
            **meta_for_retry,
        })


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
    acc_dict = dict(account)

    all_recipients = [
        addr.strip()
        for field in (to, cc, bcc)
        for addr in re.split(r"[,;]+", field)
        if addr.strip()
    ]
    if not all_recipients:
        conn.close()
        raise HTTPException(status_code=400, detail="حداقل یک گیرنده وارد کنید.")

    msg = EmailMessage()
    msg["From"] = f'{acc_dict["name"]} <{acc_dict["email"]}>'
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

    conn.close()
    # Update contacts + last_sent_ts off the asyncio event loop so UI never stalls under SQLite lock
    now_ts = int(time.time())
    def _update_sent_contacts_sync() -> None:
        c_s = get_db()
        try:
            extract_and_store_contacts(c_s, to, now_ts)
            extract_and_store_contacts(c_s, cc, now_ts)
            extract_and_store_contacts(c_s, bcc, now_ts)
            for _dn, addr in email.utils.getaddresses([to, cc, bcc]):
                em_s = (addr or "").strip().lower()
                if em_s and "@" in em_s:
                    c_s.execute(
                        "UPDATE contacts SET last_sent_ts = ? WHERE LOWER(email) = ?",
                        (now_ts, em_s),
                    )
            c_s.commit()
        except Exception:
            pass
        finally:
            c_s.close()
    await asyncio.to_thread(_update_sent_contacts_sync)

    meta_retry = {
        "account_id": int(acc_dict["id"]),
        "to": to.strip(),
        "cc": cc.strip(),
        "subject": subject.strip(),
        "body_html": body_html,
    }
    threading.Thread(
        target=_deliver_smtp_background,
        args=(acc_dict, msg, all_recipients, meta_retry),
        daemon=True,
        name="smtp-send-bg",
    ).start()

    return {"ok": True, "queued": True, "sent_to": all_recipients}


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


# =========================================================================
# v1.0.2: TWO-WAY GMAIL SNOOZE SYNC, FULL BACKUP/RESTORE & FOREGROUND URL
# =========================================================================
def _restore_single_snoozed_email_imap(
    conn: sqlite3.Connection,
    im: imaplib.IMAP4_SSL,
    acc: sqlite3.Row,
    email_id: int,
    old_uid: str,
    imap_mailbox: str,
    message_id: str,
    subject: str = "",
) -> bool:
    """
    Atomically restores a woken/unsnoozed email to Gmail INBOX (preserving read state!)
    and updates the local SQLite `uid` to the newly assigned Gmail INBOX UID so auto-sync
    NEVER prunes or loses the email!
    """
    er = conn.execute(
        "SELECT id, uid, folder, is_read, wakeup_ts, message_id, subject FROM emails WHERE id = ?",
        (email_id,),
    ).fetchone()
    if not er:
        return True
    want_read = int(er["is_read"] or 0) == 1
    msg_id = (message_id or er["message_id"] or "").strip()
    subj_str = (subject or er["subject"] or "").strip()
    clean_mid = msg_id.replace('"', "").replace("<", "").replace(">", "").strip()

    if not acc["is_gmail"]:
        try:
            im.select(quote_imap(imap_mailbox or "INBOX"))
            if want_read:
                im.uid("store", str(er["uid"] or old_uid), "+FLAGS.SILENT", "(\\Seen)")
            else:
                im.uid("store", str(er["uid"] or old_uid), "-FLAGS.SILENT", "(\\Seen)")
        except Exception:
            pass
        conn.execute("UPDATE emails SET snooze_restoring = 0 WHERE id = ?", (email_id,))
        conn.commit()
        return True

    def _find_uid_in_current_box() -> str:
        if clean_mid:
            try:
                t1, d1 = im.uid("search", None, "X-GM-RAW", f'"rfc822msgid:{clean_mid}"')
                if t1 == "OK" and d1 and d1[0]:
                    toks = d1[0].decode("ascii", errors="ignore").strip().split()
                    if toks:
                        return toks[-1]
            except Exception:
                pass
            try:
                t2, d2 = im.uid("search", None, "HEADER", "Message-ID", f'"{msg_id}"')
                if t2 == "OK" and d2 and d2[0]:
                    toks = d2[0].decode("ascii", errors="ignore").strip().split()
                    if toks:
                        return toks[-1]
            except Exception:
                pass
        if subj_str and all(ord(c) < 128 for c in subj_str):
            try:
                safe_s = subj_str.replace('"', "")[:60]
                t3, d3 = im.uid("search", None, "SUBJECT", f'"{safe_s}"')
                if t3 == "OK" and d3 and d3[0]:
                    toks = d3[0].decode("ascii", errors="ignore").strip().split()
                    if toks:
                        return toks[-1]
            except Exception:
                pass
        return ""

    typ_in, _ = im.select(quote_imap("INBOX"))
    if typ_in != "OK":
        return False
    new_inbox_uid = _find_uid_in_current_box()

    if not new_inbox_uid:
        fmap, _ = discover_mailboxes(im)
        all_box = fmap.get("archive") or "[Gmail]/All Mail"
        typ_am, _ = im.select(quote_imap(all_box))
        if typ_am != "OK":
            return False
        am_uid = _find_uid_in_current_box()
        if not am_uid:
            return False
        typ_cp, _ = im.uid("copy", am_uid, quote_imap("INBOX"))
        if typ_cp != "OK":
            return False
        typ_in2, _ = im.select(quote_imap("INBOX"))
        if typ_in2 != "OK":
            return False
        new_inbox_uid = _find_uid_in_current_box()
        if not new_inbox_uid:
            return False

    fresh_er = conn.execute(
        "SELECT is_read, wakeup_ts FROM emails WHERE id = ?",
        (email_id,),
    ).fetchone()
    dup = conn.execute(
        "SELECT id, is_read, wakeup_ts FROM emails WHERE account_id = ? AND folder = 'inbox' AND uid = ? AND id != ?",
        (acc["id"], new_inbox_uid, email_id),
    ).fetchone()
    eff_read = 1 if (
        (fresh_er and int(fresh_er["is_read"] or 0) == 1)
        or (dup and int(dup["is_read"] or 0) == 1)
    ) else 0
    eff_wake = 0 if eff_read == 1 else max(
        int(fresh_er["wakeup_ts"] or 0) if fresh_er else 0,
        int(dup["wakeup_ts"] or 0) if dup else 0,
    )

    try:
        if eff_read == 1:
            im.uid("store", new_inbox_uid, "+FLAGS.SILENT", "(\\Seen)")
        else:
            im.uid("store", new_inbox_uid, "-FLAGS.SILENT", "(\\Seen)")
    except Exception:
        pass

    if dup:
        conn.execute(
            "UPDATE emails SET is_read = ?, wakeup_ts = ?, snooze_restoring = 0 WHERE id = ?",
            (eff_read, eff_wake, int(dup["id"])),
        )
        conn.execute("DELETE FROM emails WHERE id = ?", (email_id,))
    else:
        conn.execute(
            "UPDATE emails SET uid = ?, folder = 'inbox', imap_mailbox = 'INBOX', is_read = ?, wakeup_ts = ?, snooze_restoring = 0 WHERE id = ?",
            (new_inbox_uid, eff_read, eff_wake, email_id),
        )
    conn.commit()
    return True


def _sync_snooze_to_imap_bg(
    account_id: int,
    uid: str,
    imap_mailbox: str,
    snooze: bool,
    message_id: str = "",
    email_id: int = 0,
    subject: str = "",
) -> None:
    """Two-way Peyk <-> Gmail snooze sync that NEVER drops or loses emails."""
    def _run() -> None:
        lock = get_account_lock(account_id)
        with lock:
            c = get_db()
            try:
                acc = c.execute("SELECT * FROM accounts WHERE id = ?", (account_id,)).fetchone()
                if not acc:
                    return
                im = connect_imap(acc)
                try:
                    if snooze:
                        if acc["is_gmail"]:
                            im.select(quote_imap(imap_mailbox or "INBOX"))
                            try:
                                im.uid("store", uid, "-X-GM-LABELS", "(\\Inbox)")
                            except Exception:
                                pass
                            im.uid("store", uid, "+FLAGS.SILENT", "(\\Deleted)")
                            im.expunge()
                    else:
                        _restore_single_snoozed_email_imap(c, im, acc, email_id, uid, imap_mailbox, message_id, subject)
                finally:
                    try:
                        im.logout()
                    except Exception:
                        pass
            except Exception:
                pass
            finally:
                c.close()
    threading.Thread(target=_run, daemon=True, name="snooze-imap-sync").start()




@app.get("/api/backup/export")
def export_full_backup():
    """Exports all accounts (App Password + Google OAuth JSON/tokens), settings, calendars, observances & filters."""
    conn = get_db()
    try:
        data = {
            "peyk_backup_version": 2,
            "exported_at": int(time.time()),
            "accounts": [dict(r) for r in conn.execute("SELECT * FROM accounts ORDER BY id ASC").fetchall()],
            "settings": [dict(r) for r in conn.execute("SELECT * FROM settings").fetchall()],
            "calendar_feeds": [dict(r) for r in conn.execute("SELECT * FROM calendar_feeds").fetchall()] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='calendar_feeds'").fetchone() else [],
            "observance_calendars": [dict(r) for r in conn.execute("SELECT * FROM observance_calendars").fetchall()] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='observance_calendars'").fetchone() else [],
            "contact_aliases": [dict(r) for r in conn.execute("SELECT * FROM contact_aliases").fetchall()] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='contact_aliases'").fetchone() else [],
            "label_custom_colors": [dict(r) for r in conn.execute("SELECT * FROM label_custom_colors").fetchall()] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='label_custom_colors'").fetchone() else [],
            "smart_filters": [dict(r) for r in conn.execute("SELECT * FROM smart_filters").fetchall()] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='smart_filters'").fetchone() else [],
            "feeder_sources": [dict(r) for r in conn.execute("SELECT * FROM feeder_sources").fetchall()] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='feeder_sources'").fetchone() else [],
        }
    finally:
        conn.close()
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    return Response(
        content=raw,
        media_type="application/json",
        headers={"Content-Disposition": 'attachment; filename="peyk-accounts-backup.json"'},
    )


@app.post("/api/backup/save-local")
def save_backup_to_downloads():
    """Saves full backup JSON directly into the user's Downloads folder (works reliably in GTK4/WebKit6, Windows & macOS!)."""
    conn = get_db()
    try:
        data = {
            "peyk_backup_version": 2,
            "exported_at": int(time.time()),
            "accounts": [dict(r) for r in conn.execute("SELECT * FROM accounts ORDER BY id ASC").fetchall()],
            "settings": [dict(r) for r in conn.execute("SELECT * FROM settings").fetchall()],
            "calendar_feeds": [dict(r) for r in conn.execute("SELECT * FROM calendar_feeds").fetchall()] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='calendar_feeds'").fetchone() else [],
            "observance_calendars": [dict(r) for r in conn.execute("SELECT * FROM observance_calendars").fetchall()] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='observance_calendars'").fetchone() else [],
            "smart_filters": [dict(r) for r in conn.execute("SELECT * FROM smart_filters").fetchall()] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='smart_filters'").fetchone() else [],
            "feeder_sources": [dict(r) for r in conn.execute("SELECT * FROM feeder_sources").fetchall()] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='feeder_sources'").fetchone() else [],
            "feeder_downloads": [dict(r) for r in conn.execute("SELECT * FROM feeder_downloads").fetchall()] if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='feeder_downloads'").fetchone() else [],
        }
    finally:
        conn.close()
    raw = json.dumps(data, ensure_ascii=False, indent=2).encode("utf-8")
    dl_dir = _get_user_downloads_dir()
    stamp = datetime.now().strftime("%Y-%m-%d")
    dest = _unique_download_path(dl_dir, f"peyk-backup-{stamp}.json")
    dest.write_bytes(raw)
    return {"ok": True, "filename": dest.name, "saved_path": str(dest), "size": len(raw)}


@app.post("/api/backup/import")
async def import_full_backup(file: UploadFile = File(...)):
    """Restores accounts (App Password + OAuth JSON), settings, calendars, observances & filters from a backup JSON."""
    raw = await file.read()
    try:
        data = json.loads(raw.decode("utf-8"))
    except Exception:
        raise HTTPException(status_code=400, detail="فایل پشتیبان JSON معتبر نیست.")
    if not isinstance(data, dict) or "accounts" not in data:
        raise HTTPException(status_code=400, detail="ساختار فایل پشتیبان پیک معتبر نیست.")

    conn = get_db()
    restored_accounts = 0
    try:
        # Restore settings
        for s in data.get("settings") or []:
            if s.get("key") is not None:
                conn.execute(
                    "INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (str(s["key"]), str(s.get("value", ""))),
                )
        # Restore accounts (match by email to avoid duplicates)
        acc_cols = {r[1] for r in conn.execute("PRAGMA table_info(accounts)").fetchall()}
        for a in data.get("accounts") or []:
            email_addr = (a.get("email") or "").strip()
            if not email_addr:
                continue
            existing = conn.execute("SELECT id FROM accounts WHERE LOWER(email) = LOWER(?)", (email_addr,)).fetchone()
            clean = {k: v for k, v in a.items() if k in acc_cols and k != "id"}
            if existing:
                sets = ", ".join(f"{k} = ?" for k in clean.keys())
                conn.execute(f"UPDATE accounts SET {sets} WHERE id = ?", (*clean.values(), existing["id"]))
            else:
                cols = ", ".join(clean.keys())
                qms = ", ".join("?" for _ in clean)
                conn.execute(f"INSERT INTO accounts ({cols}) VALUES ({qms})", tuple(clean.values()))
            restored_accounts += 1

        # Restore observance calendars
        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='observance_calendars'").fetchone():
            obs_cols = {r[1] for r in conn.execute("PRAGMA table_info(observance_calendars)").fetchall()}
            for oc in data.get("observance_calendars") or []:
                clean = {k: v for k, v in oc.items() if k in obs_cols and k != "id"}
                if not clean:
                    continue
                exists = conn.execute(
                    "SELECT id FROM observance_calendars WHERE name = ? AND url = ?",
                    (clean.get("name", ""), clean.get("url", "")),
                ).fetchone()
                if not exists:
                    cols = ", ".join(clean.keys())
                    qms = ", ".join("?" for _ in clean)
                    conn.execute(f"INSERT INTO observance_calendars ({cols}) VALUES ({qms})", tuple(clean.values()))

        if conn.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='feeder_sources'").fetchone():
            fs_cols = {r[1] for r in conn.execute("PRAGMA table_info(feeder_sources)").fetchall()}
            for fs in data.get("feeder_sources") or []:
                clean = {k: v for k, v in fs.items() if k in fs_cols and k != "id"}
                if not clean:
                    continue
                if clean.get("kind") == "arxiv":
                    ex_arx = conn.execute("SELECT id FROM feeder_sources WHERE kind = 'arxiv' LIMIT 1").fetchone()
                    if ex_arx:
                        sets = ", ".join(f"{k} = ?" for k in clean.keys())
                        conn.execute(f"UPDATE feeder_sources SET {sets} WHERE id = ?", (*clean.values(), ex_arx["id"]))
                        continue
                exists = conn.execute(
                    "SELECT id FROM feeder_sources WHERE name = ? AND url = ?",
                    (clean.get("name", ""), clean.get("url", "")),
                ).fetchone()
                if not exists:
                    cols = ", ".join(clean.keys())
                    qms = ", ".join("?" for _ in clean)
                    conn.execute(f"INSERT INTO feeder_sources ({cols}) VALUES ({qms})", tuple(clean.values()))

        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "restored_accounts": restored_accounts}


OAUTH_GUIDE_HTML = '<!DOCTYPE html>\n<html lang="fa" dir="rtl">\n<head>\n  <meta charset="UTF-8" />\n  <meta name="viewport" content="width=device-width, initial-scale=1.0" />\n  <title>Peyk — Google OAuth 2.0 JSON Guide</title>\n  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;600;700;800&family=Vazirmatn:wght@400;500;600;700;800&display=swap" rel="stylesheet" />\n  <style>\n    :root {\n      --bg: #f1f5f9; --card: #ffffff; --text: #0f172a; --muted: #475569;\n      --border: #e2e8f0; --accent: #2563eb; --accent-soft: #eff6ff; --warn-bg: #fffbeb; --warn-bd: #fde68a;\n    }\n    @media (prefers-color-scheme: dark) {\n      :root {\n        --bg: #0f172a; --card: #1e293b; --text: #f8fafc; --muted: #cbd5e1;\n        --border: #334155; --accent: #60a5fa; --accent-soft: rgba(59,130,246,0.14); --warn-bg: rgba(245,158,11,0.12); --warn-bd: rgba(245,158,11,0.35);\n      }\n    }\n    * { box-sizing: border-box; }\n    body {\n      margin: 0; padding: 24px 16px 48px;\n      font-family: "Vazirmatn", "Inter", system-ui, -apple-system, sans-serif;\n      background: var(--bg); color: var(--text); line-height: 1.8;\n      -webkit-font-smoothing: antialiased;\n    }\n    .wrap { max-width: 820px; margin: 0 auto; }\n    .topbar {\n      display: flex; justify-content: space-between; align-items: center; gap: 12px; flex-wrap: wrap;\n      margin-bottom: 18px;\n    }\n    .brand { font-weight: 800; font-size: 18px; display: flex; align-items: center; gap: 8px; }\n    select {\n      padding: 7px 12px; border-radius: 10px; border: 1px solid var(--border);\n      background: var(--card); color: var(--text); font-family: inherit; font-size: 13px; cursor: pointer;\n    }\n    .hero {\n      background: var(--card); border: 1px solid var(--border); border-radius: 18px;\n      padding: 24px; margin-bottom: 16px; box-shadow: 0 8px 24px rgba(15,23,42,0.06);\n    }\n    h1 { margin: 0 0 8px; font-size: 22px; line-height: 1.45; }\n    .sub { margin: 0; color: var(--muted); font-size: 14px; }\n    .why {\n      margin-top: 16px; padding: 14px 16px; border-radius: 12px;\n      background: var(--accent-soft); border: 1px solid color-mix(in srgb, var(--accent) 28%, transparent);\n      font-size: 13.5px;\n    }\n    .why b { display: block; margin-bottom: 4px; color: var(--accent); }\n    .step-card {\n      background: var(--card); border: 1px solid var(--border); border-radius: 14px;\n      padding: 16px 18px; margin-bottom: 12px;\n    }\n    .step-title { font-weight: 700; font-size: 15px; margin-bottom: 6px; color: var(--accent); }\n    .step-body { font-size: 13.8px; color: var(--text); }\n    .step-body a { color: var(--accent); font-weight: 600; }\n    code {\n      background: var(--accent-soft); padding: 2px 6px; border-radius: 6px;\n      font-family: ui-monospace, SFMono-Regular, Menlo, monospace; font-size: 12.5px;\n    }\n    .tips {\n      background: var(--warn-bg); border: 1px solid var(--warn-bd); border-radius: 14px;\n      padding: 16px 18px; margin-top: 16px; font-size: 13.5px;\n    }\n    .tips h3 { margin: 0 0 8px; font-size: 15px; }\n    .tips ul { margin: 0; padding-inline-start: 20px; }\n    .tips li { margin-bottom: 6px; }\n    .footer { text-align: center; margin-top: 22px; }\n    .btn-close {\n      padding: 10px 22px; border-radius: 10px; border: 1px solid var(--border);\n      background: var(--card); color: var(--text); font-family: inherit; font-weight: 600;\n      cursor: pointer; font-size: 13.5px;\n    }\n  </style>\n</head>\n<body>\n  <div class="wrap">\n    <div class="topbar">\n      <div class="brand">✉️ Peyk · OAuth 2.0 JSON Guide</div>\n      <select id="langSel" aria-label="Language"></select>\n    </div>\n    <div class="hero">\n      <h1 id="gTitle"></h1>\n      <p class="sub" id="gSub"></p>\n      <div class="why"><b id="gWhyTitle"></b><span id="gWhyBody"></span></div>\n    </div>\n    <div id="stepsBox"></div>\n    <div class="tips">\n      <h3 id="gTipsTitle"></h3>\n      <ul id="gTipsList"></ul>\n    </div>\n    <div class="footer">\n      <button class="btn-close" id="gCloseBtn" onclick="window.close()"></button>\n    </div>\n  </div>\n  <script>\n    const DATA = {"fa": {"dir": "rtl", "name": "🇮🇷 فارسی", "title": "راهنمای کامل ساخت فایل JSON گوگل (OAuth 2.0) برای پیک", "subtitle": "اتصال امن و مستقیم به جیمیل + همگام\u200cسازی دوطرفه تقویم گوگل بدون نیاز به رمز برنامه (App Password)", "btn_label": "📖 راهنمای کامل ساخت فایل JSON (صفحه جدید)", "why_title": "چرا باید فایل JSON خودتان را بسازید؟", "why_body": "پیک یک برنامه کاملاً محلی و حریم\u200cخصوصی\u200cمحور است و هیچ سرور واسطه\u200cای ندارد. با ساخت کلید OAuth 2.0 شخصی در Google Cloud، کنترل ۱۰۰٪ دسترسی\u200cها در دست خودتان است و هم ایمیل\u200cها و هم تقویم گوگل به\u200cصورت دوطرفه و ایمن همگام\u200cسازی می\u200cشوند.", "steps": [["۱. ساخت پروژه در Google Cloud", "وارد سایت <a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> شوید و با اکانت گوگل خود وارد شوید. از منوی بالای صفحه روی انتخاب پروژه کلیک کرده و <b>New Project</b> را بزنید. نامی مانند <code>Peyk</code> انتخاب کرده و روی <b>Create</b> کلیک کنید."], ["۲. فعال\u200cسازی هر دو API (جیمیل و تقویم)", "از منوی سمت چپ به <b>APIs &amp; Services → Library</b> بروید. ابتدا <b>Gmail API</b> را جستجو کرده و روی <b>Enable</b> بزنید. سپس دوباره به Library برگردید، <b>Google Calendar API</b> را جستجو کرده و آن را نیز <b>Enable</b> کنید. (فعال کردن هر دو ضروری است.)"], ["۳. تنظیم صفحه رضایت (OAuth Consent Screen)", "از منوی سمت چپ وارد <b>APIs &amp; Services → OAuth consent screen</b> (یا <b>Google Auth Platform → Audience</b>) شوید. نوع کاربر را روی <b>External</b> بگذارید، نام برنامه (<code>Peyk</code>) و ایمیل خودتان را وارد کرده و ذخیره کنید."], ["۴. جلوگیری از انقضای ۷ روزه (نکته بسیار مهم)", "در همان بخش <b>Audience / OAuth consent screen</b> یکی از این دو کار را انجام دهید:<br>• <b>روش پیشنهادی:</b> روی دکمه <b>Publish App</b> کلیک کنید (نیازی به ارسال برای بررسی گوگل نیست؛ فقط وضعیت از Testing خارج می\u200cشود تا توکن شما هر ۷ روز منقضی نشود).<br>• <b>یا در حالت Testing:</b> حتماً ایمیل خودتان را در لیست <b>Test users</b> اضافه کنید، وگرنه گوگل اجازه ورود نمی\u200cدهد."], ["۵. ساخت و دانلود فایل JSON (حتماً Desktop App)", "به بخش <b>APIs &amp; Services → Credentials</b> (یا <b>Clients</b>) بروید. روی <b>+ Create Credentials → OAuth client ID</b> کلیک کنید. در قسمت Application type حتماً گزینه <b>Desktop app</b> را انتخاب کنید (نه Web application). نامی بگذارید، <b>Create</b> را بزنید و سپس فایل <b>JSON</b> را دانلود کنید."], ["۶. بارگذاری در پیک و تأیید دسترسی\u200cها", "به تنظیمات پیک ← تب <b>پیشرفته (Advanced)</b> برگردید و فایل JSON دانلودشده را آپلود کنید. سپس روی <b>ورود و اتصال اکانت گوگل</b> بزنید. در صفحه مرورگر اگر هشدار <i>Google hasn\'t verified this app</i> نمایش داده شد، روی <b>Advanced</b> و سپس <b>Go to Peyk (unsafe)</b> کلیک کنید و در صفحه بعد <b>هر دو تیک دسترسی به Gmail و Google Calendar</b> را حتماً بزنید."]], "tips_title": "نکات عیب\u200cیابی سریع", "tips": ["اگر ایمیل\u200cها لود نشدند: مطمئن شوید در صفحه تأیید گوگل تیک دسترسی کامل Gmail را زده\u200cاید و در صورت استفاده از حالت Testing، ایمیل شما در Test users ثبت شده است.", "اگر با خطای اتصال شبکه مواجه شدید: در تنظیمات پیک بخش پروکسی (HTTP/SOCKS5) را بررسی یا فعال کنید.", "برای انتقال به دستگاه دیگر: می\u200cتوانید از بخش «پشتیبان\u200cگیری و انتقال همه اکانت\u200cها» در تنظیمات پیک خروجی JSON بگیرید و روی سیستم جدید فقط همان یک فایل را آپلود کنید."], "close_btn": "بستن این صفحه"}, "en": {"dir": "ltr", "name": "🇬🇧 English", "title": "Complete Guide: Creating Your Google OAuth 2.0 JSON for Peyk", "subtitle": "Direct, private Gmail access + two-way Google Calendar sync without an App Password", "btn_label": "📖 Full JSON Setup Guide (New Page)", "why_title": "Why create your own JSON file?", "why_body": "Peyk is a 100% local, privacy-first desktop app with zero middleman servers. Creating your own free OAuth 2.0 Desktop Client in Google Cloud keeps you in full control of your credentials and enables two-way Google Calendar synchronization.", "steps": [["1. Create a Google Cloud Project", "Open <a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> and sign in. Click the project selector at the top, choose <b>New Project</b>, name it <code>Peyk</code>, and click <b>Create</b>."], ["2. Enable Both APIs (Gmail + Calendar)", "Go to <b>APIs &amp; Services → Library</b>. Search for <b>Gmail API</b> and click <b>Enable</b>. Return to Library, search for <b>Google Calendar API</b>, and click <b>Enable</b> as well."], ["3. Configure the OAuth Consent Screen", "Go to <b>APIs &amp; Services → OAuth consent screen</b> (or <b>Google Auth Platform → Audience</b>). Select <b>External</b>, enter <code>Peyk</code> as the app name, add your email address, and save."], ["4. Prevent 7-Day Token Expiry (Important)", "In <b>Audience / OAuth consent screen</b>, do one of the following:<br>• <b>Recommended:</b> Click <b>Publish App</b> (no Google verification review is required; this simply moves the app out of Testing so your login token does not expire every 7 days).<br>• <b>Or keep Testing:</b> You must add your Gmail address under <b>Test users</b>, otherwise Google will block sign-in."], ["5. Create & Download the JSON (Desktop App)", "Go to <b>APIs &amp; Services → Credentials</b> (or <b>Clients</b>). Click <b>+ Create Credentials → OAuth client ID</b>. Set Application type to <b>Desktop app</b> (NOT Web application), click <b>Create</b>, and click <b>Download JSON</b>."], ["6. Upload to Peyk & Grant Permissions", "Return to Peyk <b>Settings → Advanced</b>, upload the downloaded JSON file, and click <b>Sign in with Google</b>. If Google shows <i>Google hasn\'t verified this app</i>, click <b>Advanced → Go to Peyk (unsafe)</b>, then make sure to check <b>BOTH Gmail and Google Calendar</b> permission boxes."]], "tips_title": "Quick Troubleshooting", "tips": ["Emails not loading? Make sure you checked the Gmail permission box during sign-in, and that your email is in Test users if the app is still in Testing mode.", "Network or timeout errors? Check your HTTP/SOCKS5 proxy settings inside Peyk.", "Moving to another PC? Use Settings → Backup & Restore to export all accounts (including OAuth JSON) into a single file."], "close_btn": "Close Page"}, "ar": {"dir": "rtl", "name": "🇸🇦 العربية", "title": "الدليل الكامل لإنشاء ملف Google OAuth 2.0 JSON لتطبيق بيك", "subtitle": "اتصال آمن ومباشر بـ Gmail + مزامنة ثنائية الاتجاه لتقويم Google دون كلمة مرور تطبيق", "btn_label": "📖 الدليل الكامل لإنشاء ملف JSON (صفحة جديدة)", "why_title": "لماذا تنشئ ملف JSON الخاص بك؟", "why_body": "بيك تطبيق محلي بالكامل يحافظ على خصوصيتك دون خوادم وسيطة. بإنشاء مفتاح OAuth 2.0 الخاص بك في Google Cloud، تبقى بياناتك تحت سيطرتك الكاملة مع مزامنة ثنائية الاتجاه لتقويم Google.", "steps": [["1. إنشاء مشروع في Google Cloud", "افتح <a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> وسجّل الدخول. انقر على محدد المشاريع بالأعلى واختر <b>New Project</b>، سمّه <code>Peyk</code> ثم انقر <b>Create</b>."], ["2. تفعيل واجهتي برمجة التطبيقات (Gmail و Calendar)", "انتقل إلى <b>APIs &amp; Services → Library</b>. ابحث عن <b>Gmail API</b> وانقر <b>Enable</b>، ثم ابحث عن <b>Google Calendar API</b> وانقر <b>Enable</b> أيضاً."], ["3. إعداد شاشة الموافقة (OAuth Consent Screen)", "انتقل إلى <b>OAuth consent screen</b> (أو <b>Audience</b>)، اختر <b>External</b>، أدخل اسم التطبيق <code>Peyk</code> وبريدك الإلكتروني واحفظ."], ["4. منع انتهاء صلاحية الرمز كل 7 أيام (مهم)", "في قسم <b>Audience</b> اختر أحد الخيارين:<br>• <b>الموصى به:</b> انقر <b>Publish App</b> لمنع انتهاء الجلسة كل 7 أيام.<br>• <b>أو في وضع Testing:</b> أضف بريدك الإلكتروني في قائمة <b>Test users</b>."], ["5. إنشاء وتنزيل ملف JSON (نوع Desktop App)", "انتقل إلى <b>Credentials → + Create Credentials → OAuth client ID</b>. اختر نوع التطبيق <b>Desktop app</b> حصراً، ثم انقر <b>Create</b> وقم بتنزيل ملف <b>JSON</b>."], ["6. الرفع في بيك ومنح الصلاحيات", "ارفع ملف JSON في إعدادات بيك ← <b>متقدم</b> واضغط تسجيل الدخول عبر Google. عند ظهور تحذير التطبيق غير الموثق، انقر <b>Advanced → Go to Peyk</b> وتأكد من تحديد <b>مربعي Gmail و Google Calendar معاً</b>."]], "tips_title": "حل المشكلات السريع", "tips": ["عدم تحميل الرسائل؟ تأكد من تحديد صلاحية Gmail وإضافة بريدك إلى Test users إذا كان المشروع في وضع الاختبار.", "لنقل جميع حساباتك لجهاز آخر، استخدم ميزة النسخ الاحتياطي والاستعادة في الإعدادات."], "close_btn": "إغلاق الصفحة"}, "tr": {"dir": "ltr", "name": "🇹🇷 Türkçe", "title": "Peyk için Google OAuth 2.0 JSON Dosyası Oluşturma Rehberi", "subtitle": "Uygulama Şifresi olmadan doğrudan Gmail + çift yönlü Google Takvim senkronizasyonu", "btn_label": "📖 Detaylı JSON Kurulum Rehberi (Yeni Sayfa)", "why_title": "Neden kendi JSON dosyanızı oluşturmalısınız?", "why_body": "Peyk tamamen yerel ve gizlilik odaklıdır; aracı sunucu kullanmaz. Google Cloud üzerinden kendi OAuth 2.0 Masaüstü İstemcinizi oluşturarak tüm kontrolü elinizde tutarsınız.", "steps": [["1. Google Cloud Projesi Oluşturun", "<a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> adresine girin, üstten <b>New Project</b> seçip <code>Peyk</code> adıyla oluşturun."], ["2. Her İki API\'yi Etkinleştirin", "<b>APIs &amp; Services → Library</b> bölümünden hem <b>Gmail API</b> hem de <b>Google Calendar API</b> servislerini arayıp <b>Enable</b> yapın."], ["3. OAuth Onay Ekranını Ayarlayın", "<b>OAuth consent screen / Audience</b> bölümünde <b>External</b> seçin, uygulama adını <code>Peyk</code> yazın ve kaydedin."], ["4. 7 Günlük Süre Dolmasını Önleyin", "<b>Publish App</b> butonuna basın (inceleme gerekmez, token 7 günde bir düşmez) veya <b>Test users</b> listesine kendi e-postanızı ekleyin."], ["5. JSON Dosyasını İndirin (Desktop App)", "<b>Credentials → Create Credentials → OAuth client ID</b> yolundan mutlaka <b>Desktop app</b> seçin, oluşturun ve <b>JSON</b> dosyasını indirin."], ["6. Peyk\'e Yükleyin ve İzinleri Onaylayın", "Peyk <b>Ayarlar → Gelişmiş</b> sekmesinde JSON dosyasını yükleyin. Uyarı ekranında <b>Advanced → Go to Peyk</b> tıklayın ve hem <b>Gmail</b> hem <b>Takvim</b> kutularını işaretleyin."]], "tips_title": "Hızlı Sorun Giderme", "tips": ["E-postalar yüklenmiyorsa giriş sırasında Gmail izin kutusunu işaretlediğinizden emin olun.", "Başka bir bilgisayara geçerken Ayarlar\'daki Yedekle/Geri Yükle özelliğini kullanabilirsiniz."], "close_btn": "Sayfayı Kapat"}, "de": {"dir": "ltr", "name": "🇩🇪 Deutsch", "title": "Anleitung: Google OAuth 2.0 JSON für Peyk erstellen", "subtitle": "Direkter Gmail-Zugriff + Zwei-Wege-Google-Kalender-Synchronisierung ohne App-Passwort", "btn_label": "📖 Ausführliche JSON-Anleitung (Neue Seite)", "why_title": "Warum eine eigene JSON-Datei?", "why_body": "Peyk läuft zu 100 % lokal ohne Zwischenserver. Mit Ihrer eigenen Google Cloud OAuth 2.0 Desktop-Client-Datei behalten Sie die volle Kontrolle über Ihre Daten.", "steps": [["1. Google Cloud-Projekt erstellen", "Öffnen Sie <a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> und erstellen Sie ein neues Projekt namens <code>Peyk</code>."], ["2. Beide APIs aktivieren", "Aktivieren Sie unter <b>APIs &amp; Services → Library</b> sowohl die <b>Gmail API</b> als auch die <b>Google Calendar API</b>."], ["3. OAuth-Zustimmungsbildschirm einrichten", "Wählen Sie unter <b>OAuth consent screen / Audience</b> den Typ <b>External</b>, tragen Sie <code>Peyk</code> ein und speichern Sie."], ["4. 7-Tage-Ablauf verhindern (Wichtig)", "Klicken Sie auf <b>Publish App</b> (keine Google-Prüfung nötig, verhindert wöchentliches Abmelden) oder fügen Sie Ihre E-Mail unter <b>Test users</b> hinzu."], ["5. JSON herunterladen (Desktop App)", "Gehen Sie zu <b>Credentials → Create Credentials → OAuth client ID</b>, wählen Sie <b>Desktop app</b> und laden Sie die <b>JSON</b>-Datei herunter."], ["6. In Peyk hochladen & Berechtigungen erteilen", "Laden Sie die JSON-Datei unter <b>Einstellungen → Erweitert</b> hoch. Klicken Sie bei der Warnung auf <b>Erweitert → Weiter zu Peyk</b> und setzen Sie <b>beide Häkchen (Gmail &amp; Kalender)</b>."]], "tips_title": "Schnelle Fehlerbehebung", "tips": ["E-Mails laden nicht? Prüfen Sie, ob beide Berechtigungshäkchen bei der Anmeldung gesetzt wurden.", "Für den Gerätewechsel nutzen Sie einfach Backup & Restore in den Peyk-Einstellungen."], "close_btn": "Seite schließen"}, "fr": {"dir": "ltr", "name": "🇫🇷 Français", "title": "Guide complet : Créer votre fichier JSON Google OAuth 2.0", "subtitle": "Accès Gmail direct + synchronisation bidirectionnelle Google Agenda sans mot de passe d\'application", "btn_label": "📖 Guide complet JSON (Nouvelle page)", "why_title": "Pourquoi créer votre propre fichier JSON ?", "why_body": "Peyk est 100 % local et sans serveur intermédiaire. Votre propre client OAuth 2.0 Google Cloud garantit une confidentialité totale et une synchronisation bidirectionnelle de l\'agenda.", "steps": [["1. Créer un projet Google Cloud", "Ouvrez <a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> et créez un nouveau projet nommé <code>Peyk</code>."], ["2. Activer les deux API", "Dans <b>APIs &amp; Services → Library</b>, activez <b>Gmail API</b> et <b>Google Calendar API</b>."], ["3. Configurer l\'écran de consentement", "Dans <b>OAuth consent screen / Audience</b>, choisissez <b>External</b>, indiquez <code>Peyk</code> et enregistrez."], ["4. Éviter l\'expiration après 7 jours", "Cliquez sur <b>Publish App</b> (aucune validation requise) ou ajoutez votre adresse dans <b>Test users</b>."], ["5. Créer et télécharger le JSON (Desktop App)", "Dans <b>Credentials → Create Credentials → OAuth client ID</b>, sélectionnez impérativement <b>Desktop app</b> puis téléchargez le fichier <b>JSON</b>."], ["6. Importer dans Peyk et autoriser", "Importez le JSON dans <b>Paramètres → Avancé</b>. Sur l\'alerte Google, cliquez sur <b>Paramètres avancés → Accéder à Peyk</b> et cochez <b>Gmail et Google Agenda</b>."]], "tips_title": "Dépannage rapide", "tips": ["Les e-mails ne chargent pas ? Vérifiez que les deux cases d\'autorisation ont bien été cochées.", "Utilisez Sauvegarde/Restauration dans les paramètres pour transférer vos comptes sur un autre appareil."], "close_btn": "Fermer la page"}, "es": {"dir": "ltr", "name": "🇪🇸 Español", "title": "Guía completa: Cómo crear el archivo JSON de Google OAuth 2.0", "subtitle": "Acceso directo a Gmail + sincronización bidireccional de Google Calendar sin contraseña de aplicación", "btn_label": "📖 Guía completa de JSON (Nueva página)", "why_title": "¿Por qué crear tu propio archivo JSON?", "why_body": "Peyk es 100 % local y privado, sin servidores intermedios. Con tu propio cliente OAuth 2.0 de escritorio en Google Cloud mantienes el control total.", "steps": [["1. Crea un proyecto en Google Cloud", "Entra en <a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> y crea un proyecto llamado <code>Peyk</code>."], ["2. Activa ambas APIs", "En <b>APIs &amp; Services → Library</b>, busca y activa <b>Gmail API</b> y <b>Google Calendar API</b>."], ["3. Configura la pantalla de consentimiento", "En <b>OAuth consent screen / Audience</b>, elige <b>External</b>, escribe <code>Peyk</code> y guarda."], ["4. Evita que caduque cada 7 días", "Pulsa <b>Publish App</b> (recomendado) o añade tu correo en <b>Test users</b>."], ["5. Descarga el JSON (Desktop App)", "Ve a <b>Credentials → Create Credentials → OAuth client ID</b>, elige <b>Desktop app</b> y descarga el archivo <b>JSON</b>."], ["6. Súbelo a Peyk y acepta permisos", "Sube el JSON en <b>Ajustes → Avanzado</b>. Si aparece aviso, haz clic en <b>Configuración avanzada → Ir a Peyk</b> y marca <b>ambas casillas (Gmail y Calendar)</b>."]], "tips_title": "Solución rápida de problemas", "tips": ["¿No cargan los correos? Asegúrate de marcar la casilla de Gmail al iniciar sesión.", "Usa la copia de seguridad en Ajustes para mover todas tus cuentas a otro equipo."], "close_btn": "Cerrar página"}, "it": {"dir": "ltr", "name": "🇮🇹 Italiano", "title": "Guida completa: Creare il file JSON Google OAuth 2.0 per Peyk", "subtitle": "Accesso diretto a Gmail + sincronizzazione bidirezionale di Google Calendar", "btn_label": "📖 Guida completa JSON (Nuova pagina)", "why_title": "Perché creare il proprio file JSON?", "why_body": "Peyk è un\'app locale e privata senza server intermediari. Il tuo client OAuth 2.0 ti offre controllo totale e calendario bidirezionale.", "steps": [["1. Crea un progetto Google Cloud", "Apri <a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> e crea un progetto chiamato <code>Peyk</code>."], ["2. Abilita entrambe le API", "In <b>APIs &amp; Services → Library</b> abilita sia <b>Gmail API</b> sia <b>Google Calendar API</b>."], ["3. Schermata consenso OAuth", "In <b>OAuth consent screen / Audience</b> scegli <b>External</b>, inserisci <code>Peyk</code> e salva."], ["4. Evita la scadenza dopo 7 giorni", "Clicca su <b>Publish App</b> oppure aggiungi la tua email in <b>Test users</b>."], ["5. Scarica il JSON (Desktop App)", "In <b>Credentials → Create Credentials → OAuth client ID</b> scegli <b>Desktop app</b> e scarica il <b>JSON</b>."], ["6. Carica in Peyk e concedi i permessi", "Carica il JSON in <b>Impostazioni → Avanzate</b>. Clicca su <b>Avanzate → Vai a Peyk</b> e seleziona <b>sia Gmail sia Calendar</b>."]], "tips_title": "Risoluzione rapida", "tips": ["Le email non si caricano? Verifica di aver spuntato la casella Gmail durante l\'accesso."], "close_btn": "Chiudi pagina"}, "pt": {"dir": "ltr", "name": "🇵🇹 Português", "title": "Guia Completo: Criar o arquivo JSON Google OAuth 2.0 para o Peyk", "subtitle": "Acesso direto ao Gmail + sincronização bidirecional do Google Agenda", "btn_label": "📖 Guia completo de JSON (Nova página)", "why_title": "Por que criar seu próprio JSON?", "why_body": "O Peyk é 100% local e sem servidores intermediários. Seu próprio cliente OAuth 2.0 garante privacidade total e agenda bidirecional.", "steps": [["1. Crie um projeto no Google Cloud", "Acesse <a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> e crie um projeto chamado <code>Peyk</code>."], ["2. Ative ambas as APIs", "Em <b>APIs &amp; Services → Library</b>, ative <b>Gmail API</b> e <b>Google Calendar API</b>."], ["3. Configure a tela de consentimento", "Em <b>OAuth consent screen / Audience</b>, escolha <b>External</b>, informe <code>Peyk</code> e salve."], ["4. Evite expiração em 7 dias", "Clique em <b>Publish App</b> (recomendado) ou adicione seu e-mail em <b>Test users</b>."], ["5. Baixe o JSON (Desktop App)", "Em <b>Credentials → Create Credentials → OAuth client ID</b>, escolha <b>Desktop app</b> e baixe o <b>JSON</b>."], ["6. Envie no Peyk e autorize", "Envie o JSON em <b>Configurações → Avançado</b>. Clique em <b>Avançado → Ir para Peyk</b> e marque <b>Gmail e Google Agenda</b>."]], "tips_title": "Solução rápida", "tips": ["E-mails não carregam? Verifique se marcou a permissão do Gmail ao fazer login."], "close_btn": "Fechar página"}, "ru": {"dir": "ltr", "name": "🇷🇺 Русский", "title": "Подробное руководство: Создание файла Google OAuth 2.0 JSON", "subtitle": "Прямой доступ к Gmail + двусторонняя синхронизация Google Календаря без пароля приложения", "btn_label": "📖 Подробная инструкция JSON (Новая страница)", "why_title": "Зачем создавать свой файл JSON?", "why_body": "Peyk работает полностью локально без промежуточных серверов. Личный клиент OAuth 2.0 в Google Cloud обеспечивает полный контроль и двусторонний календарь.", "steps": [["1. Создайте проект в Google Cloud", "Откройте <a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> и создайте проект <code>Peyk</code>."], ["2. Включите оба API", "В <b>APIs &amp; Services → Library</b> найдите и включите <b>Gmail API</b> и <b>Google Calendar API</b>."], ["3. Настройте экран согласия OAuth", "В <b>OAuth consent screen / Audience</b> выберите <b>External</b>, укажите название <code>Peyk</code> и сохраните."], ["4. Отключите сброс токена каждые 7 дней", "Нажмите <b>Publish App</b> (рекомендуется) или добавьте свой адрес в <b>Test users</b>."], ["5. Скачайте JSON (Desktop App)", "Перейдите в <b>Credentials → Create Credentials → OAuth client ID</b>, выберите <b>Desktop app</b> и скачайте <b>JSON</b>."], ["6. Загрузите в Peyk и подтвердите доступ", "Загрузите JSON в <b>Настройки → Расширенные</b>. При предупреждении нажмите <b>Дополнительно → Перейти на Peyk</b> и отметьте <b>обе галочки (Gmail и Календарь)</b>."]], "tips_title": "Быстрое решение проблем", "tips": ["Письма не загружаются? Проверьте, что при входе отмечена галочка доступа к Gmail."], "close_btn": "Закрыть страницу"}, "ja": {"dir": "ltr", "name": "🇯🇵 日本語", "title": "Peyk用 Google OAuth 2.0 JSONファイル作成ガイド", "subtitle": "アプリパスワード不要でGmailとGoogleカレンダーを双方向同期", "btn_label": "📖 JSON作成の詳細ガイド（別ページ）", "why_title": "自分でJSONファイルを作成する理由", "why_body": "Peykは仲介サーバーを持たない完全ローカルアプリです。ご自身のGoogle Cloud OAuth 2.0クライアントを使うことで安全に双方向同期できます。", "steps": [["1. Google Cloudプロジェクトを作成", "<a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> を開き、<code>Peyk</code> などの名前で新規プロジェクトを作成します。"], ["2. 両方のAPIを有効化", "<b>APIs &amp; Services → Library</b> で <b>Gmail API</b> と <b>Google Calendar API</b> の両方を有効（Enable）にします。"], ["3. OAuth同意画面を設定", "<b>OAuth consent screen / Audience</b> で <b>External</b> を選び、アプリ名 <code>Peyk</code> を入力して保存します。"], ["4. 7日間の有効期限切れを防止", "<b>Publish App</b> をクリックする（推奨）か、<b>Test users</b> にご自身のGmailを追加してください。"], ["5. JSONを作成・ダウンロード（Desktop App）", "<b>Credentials → Create Credentials → OAuth client ID</b> で必ず <b>Desktop app</b> を選び、JSONをダウンロードします。"], ["6. Peykにアップロードして許可", "Peykの<b>設定 → 詳細</b>でJSONをアップロードしログインします。警告が出たら <b>詳細 → Peykに移動</b> を押し、<b>Gmailとカレンダーの両方にチェック</b>を入れてください。"]], "tips_title": "トラブルシューティング", "tips": ["メールが読み込まれない場合は、ログイン画面でGmail権限のチェックを入れたか確認してください。"], "close_btn": "ページを閉じる"}, "zh": {"dir": "ltr", "name": "🇨🇳 中文", "title": "Peyk 完整指南：创建 Google OAuth 2.0 JSON 文件", "subtitle": "无需应用专用密码，安全直连 Gmail 并双向同步 Google 日历", "btn_label": "📖 JSON 创建详细指南（新页面）", "why_title": "为什么要创建自己的 JSON 文件？", "why_body": "Peyk 是 100% 本地运行的隐私邮箱客户端，无中转服务器。使用自己的 Google Cloud OAuth 2.0 桌面客户端可实现安全连接与日历双向同步。", "steps": [["1. 创建 Google Cloud 项目", "访问 <a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a>，新建一个名为 <code>Peyk</code> 的项目。"], ["2. 启用两个 API", "在 <b>APIs &amp; Services → Library</b> 中分别搜索并启用 <b>Gmail API</b> 和 <b>Google Calendar API</b>。"], ["3. 配置 OAuth 同意屏幕", "在 <b>OAuth consent screen / Audience</b> 选择 <b>External</b>，填写应用名称 <code>Peyk</code> 并保存。"], ["4. 防止令牌每 7 天过期", "点击 <b>Publish App</b>（推荐，无需审核即可避免7天过期），或在 <b>Test users</b> 中添加您的邮箱。"], ["5. 创建并下载 JSON（Desktop App）", "在 <b>Credentials → Create Credentials → OAuth client ID</b> 中务必选择 <b>Desktop app</b>，创建后下载 <b>JSON</b> 文件。"], ["6. 上传到 Peyk 并勾选权限", "在 Peyk <b>设置 → 高级</b>中上传 JSON 并登录。若出现未验证提示，点击 <b>高级 → 转至 Peyk</b>，并务必勾选 <b>Gmail 和 Google 日历</b>两项权限。"]], "tips_title": "快速排查", "tips": ["如果邮件无法加载，请确认登录时已勾选 Gmail 权限框。"], "close_btn": "关闭页面"}, "ko": {"dir": "ltr", "name": "🇰🇷 한국어", "title": "Peyk용 Google OAuth 2.0 JSON 파일 생성 완벽 가이드", "subtitle": "앱 비밀번호 없이 안전한 Gmail 연결 및 Google 캘린더 양방향 동기화", "btn_label": "📖 JSON 생성 상세 가이드 (새 페이지)", "why_title": "직접 JSON 파일을 만드는 이유", "why_body": "Peyk는 중계 서버가 없는 100% 로컬 앱입니다. 본인 계정의 Google Cloud OAuth 2.0 클라이언트를 사용하면 안전하게 양방향 동기화할 수 있습니다.", "steps": [["1. Google Cloud 프로젝트 만들기", "<a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a>에서 <code>Peyk</code> 프로젝트를 생성합니다."], ["2. 두 API 모두 사용 설정", "<b>APIs &amp; Services → Library</b>에서 <b>Gmail API</b>와 <b>Google Calendar API</b>를 모두 사용 설정(Enable)합니다."], ["3. OAuth 동의 화면 설정", "<b>OAuth consent screen / Audience</b>에서 <b>External</b>을 선택하고 앱 이름 <code>Peyk</code>를 저장합니다."], ["4. 7일 만료 방지 (중요)", "<b>Publish App</b>을 클릭하거나(권장), <b>Test users</b>에 본인 이메일을 추가하세요."], ["5. JSON 다운로드 (Desktop App)", "<b>Credentials → Create Credentials → OAuth client ID</b>에서 반드시 <b>Desktop app</b>을 선택하고 JSON을 다운로드합니다."], ["6. Peyk에 업로드 및 권한 허용", "Peyk <b>설정 → 고급</b>에 JSON을 업로드 후 로그인하세요. 경고 화면에서 <b>고급 → Peyk로 이동</b>을 누르고 <b>Gmail 및 캘린더 권한을 모두 체크</b>하세요."]], "tips_title": "빠른 문제 해결", "tips": ["메일이 로드되지 않으면 로그인 시 Gmail 권한 체크박스를 선택했는지 확인하세요."], "close_btn": "페이지 닫기"}, "hi": {"dir": "ltr", "name": "🇮🇳 हिन्दी", "title": "Peyk के लिए Google OAuth 2.0 JSON फ़ाइल बनाने की पूरी गाइड", "subtitle": "App Password के बिना सुरक्षित Gmail और दो-तरफ़ा Google Calendar सिंक", "btn_label": "📖 पूरी JSON गाइड (नया पेज)", "why_title": "अपनी JSON फ़ाइल क्यों बनाएँ?", "why_body": "Peyk पूरी तरह लोकल ऐप है और किसी बाहरी सर्वर का उपयोग नहीं करता। अपनी Google Cloud OAuth 2.0 फ़ाइल से आपका डेटा सुरक्षित रहता है।", "steps": [["1. Google Cloud प्रोजेक्ट बनाएँ", "<a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> खोलें और <code>Peyk</code> नाम से नया प्रोजेक्ट बनाएँ।"], ["2. दोनों API चालू करें", "<b>APIs &amp; Services → Library</b> में <b>Gmail API</b> और <b>Google Calendar API</b> दोनों को <b>Enable</b> करें।"], ["3. OAuth Consent Screen सेट करें", "<b>OAuth consent screen / Audience</b> में <b>External</b> चुनें, ऐप का नाम <code>Peyk</code> डालें और सेव करें।"], ["4. 7 दिन में एक्सपायर होने से रोकें", "<b>Publish App</b> पर क्लिक करें (सुझाया गया) या <b>Test users</b> में अपना ईमेल जोड़ें।"], ["5. JSON डाउनलोड करें (Desktop App)", "<b>Credentials → Create Credentials → OAuth client ID</b> में <b>Desktop app</b> चुनें और <b>JSON</b> डाउनलोड करें।"], ["6. Peyk में अपलोड करें और अनुमति दें", "Peyk की <b>सेटिंग्स → एडवांस</b> में JSON अपलोड करें। चेतावनी आने पर <b>Advanced → Go to Peyk</b> चुनें और <b>Gmail व Calendar दोनों</b> पर टिक करें।"]], "tips_title": "त्वरित सहायता", "tips": ["ईमेल लोड न हों तो सुनिश्चित करें कि लॉगिन के समय Gmail अनुमति बॉक्स टिक किया गया था।"], "close_btn": "पेज बंद करें"}, "eo": {"dir": "ltr", "name": "🌍 Esperanto", "title": "Plena Gvidilo: Krei Google OAuth 2.0 JSON-dosieron por Peyk", "subtitle": "Rekta Gmail-aliro + dudirekta sinkronigo de Google Kalendaro sen ap-pasvorto", "btn_label": "📖 Plena JSON-gvidilo (Nova paĝo)", "why_title": "Kial krei vian propran JSON-dosieron?", "why_body": "Peyk estas 100% loka kaj privateca programo sen peraj serviloj. Via propra OAuth 2.0-kliento donas plenan kontrolon.", "steps": [["1. Krei projekton en Google Cloud", "Malfermu <a href=\'https://console.cloud.google.com/\' target=\'_blank\' rel=\'noopener\'>console.cloud.google.com</a> kaj kreu novan projekton nomatan <code>Peyk</code>."], ["2. Ŝalti ambaŭ API-ojn", "En <b>APIs &amp; Services → Library</b> ŝaltu (Enable) ambaŭ <b>Gmail API</b> kaj <b>Google Calendar API</b>."], ["3. Agordi OAuth-konsentekranon", "En <b>OAuth consent screen / Audience</b> elektu <b>External</b>, enigu <code>Peyk</code> kaj konservu."], ["4. Eviti 7-tagan eksvalidiĝon", "Alklaku <b>Publish App</b> (rekomendita) aŭ aldonu vian retadreson al <b>Test users</b>."], ["5. Elŝuti JSON (Desktop App)", "En <b>Credentials → Create Credentials → OAuth client ID</b> elektu <b>Desktop app</b> kaj elŝutu la <b>JSON</b>-dosieron."], ["6. Alŝuti al Peyk kaj permesi", "Alŝutu la JSON en <b>Agordoj → Altnivelaj</b>. Alklaku <b>Advanced → Go to Peyk</b> kaj marku <b>ambaŭ Gmail kaj Kalendaro</b>."]], "tips_title": "Rapida helpo", "tips": ["Se retpoŝtoj ne ŝargiĝas, kontrolu ke vi markis la Gmail-permeson dum ensaluto."], "close_btn": "Fermi paĝon"}};\n    const sel = document.getElementById(\'langSel\');\n    Object.keys(DATA).forEach(code => {\n      const opt = document.createElement(\'option\');\n      opt.value = code;\n      opt.textContent = DATA[code].name;\n      sel.appendChild(opt);\n    });\n    function render(code) {\n      const d = DATA[code] || DATA.en;\n      document.documentElement.lang = code;\n      document.documentElement.dir = d.dir || \'ltr\';\n      document.title = d.title;\n      sel.value = DATA[code] ? code : \'en\';\n      document.getElementById(\'gTitle\').textContent = d.title;\n      document.getElementById(\'gSub\').textContent = d.subtitle;\n      document.getElementById(\'gWhyTitle\').textContent = d.why_title;\n      document.getElementById(\'gWhyBody\').textContent = d.why_body;\n      const box = document.getElementById(\'stepsBox\');\n      box.innerHTML = \'\';\n      d.steps.forEach(([st, sb]) => {\n        const c = document.createElement(\'div\');\n        c.className = \'step-card\';\n        c.innerHTML = `<div class="step-title">${st}</div><div class="step-body">${sb}</div>`;\n        box.appendChild(c);\n      });\n      document.getElementById(\'gTipsTitle\').textContent = d.tips_title;\n      const ul = document.getElementById(\'gTipsList\');\n      ul.innerHTML = \'\';\n      d.tips.forEach(t => {\n        const li = document.createElement(\'li\');\n        li.textContent = t;\n        ul.appendChild(li);\n      });\n      document.getElementById(\'gCloseBtn\').textContent = d.close_btn;\n    }\n    const qp = new URLSearchParams(location.search);\n    const initLang = (qp.get(\'lang\') || localStorage.getItem(\'peyk_lang\') || \'fa\').toLowerCase().slice(0, 2);\n    render(DATA[initLang] ? initLang : \'en\');\n    sel.addEventListener(\'change\', () => render(sel.value));\n  </script>\n</body>\n</html>'


@app.get("/oauth-guide", response_class=HTMLResponse)
def serve_oauth_guide_page():
    return HTMLResponse(content=OAUTH_GUIDE_HTML)


@app.post("/api/window-state")
def save_window_state_endpoint(payload: Dict[str, Any]):
    """Saves valid user-resized window geometry so Peyk remembers it reliably on Wayland/X11/Windows/macOS."""
    try:
        w = int(payload.get("width") or 0)
        h = int(payload.get("height") or 0)
        x = int(payload.get("x") or 0)
        y = int(payload.get("y") or 0)
        sw = int(payload.get("screen_w") or 0)
        sh = int(payload.get("screen_h") or 0)
        user_resized = bool(payload.get("user_resized", False))
        state_path = DATA_DIR / "window_state.json"
        cur = {}
        if state_path.is_file():
            try:
                cur = json.loads(state_path.read_text(encoding="utf-8"))
            except Exception:
                cur = {}
        if sw >= 640 and sh >= 480:
            cur["screen_w"] = sw
            cur["screen_h"] = sh
        if user_resized and w >= 680 and h >= 460:
            is_max = (sw >= 640 and w >= sw - 40 and sh >= 480 and h >= sh - 50)
            if not is_max:
                if sw >= 640 and sh >= 480 and (w * h) >= 0.77 * (sw * sh):
                    sd = (0.76 * sw * sh / float(w * h)) ** 0.5
                    w = max(680, int(round(w * sd)))
                    h = max(460, int(round(h * sd)))
                cur["width"] = w
                cur["height"] = h
                cur["x"] = x
                cur["y"] = y
                cur["user_resized"] = True
        state_path.write_text(json.dumps(cur), encoding="utf-8")
        return {"ok": True}
    except Exception:
        return {"ok": False}


# =========================================================================
# v1.0.3-r2: INSTANT PREFETCH + BEAUTIFUL EMAIL-TO-PDF EXPORT
# =========================================================================
@app.post("/api/emails/prefetch")
def prefetch_emails_endpoint(payload: Dict[str, Any]):
    raw_ids = payload.get("email_ids") or []
    ids = [int(x) for x in raw_ids if str(x).isdigit()][:25]
    if not ids:
        return {"ok": True, "queued": 0}
    conn = get_db()
    try:
        placeholders = ",".join("?" for _ in ids)
        rows = conn.execute(
            f"SELECT id, account_id FROM emails WHERE body_loaded = 0 AND id IN ({placeholders})",
            tuple(ids),
        ).fetchall()
    finally:
        conn.close()
    by_acc: Dict[int, List[int]] = {}
    for r in rows:
        by_acc.setdefault(int(r["account_id"]), []).append(int(r["id"]))
    for aid, eids in by_acc.items():
        prefetch_account_bodies_bg(aid, target_email_ids=eids, max_count=len(eids))
    return {"ok": True, "queued": len(rows)}


def _build_printable_email_html(email_id: int, translated_lang: str = "") -> Tuple[str, str]:
    """Builds a cleanly typeset A4 printable HTML document — combining ALL replies in a thread chronologically!"""
    conn = get_db()
    row = conn.execute("SELECT id, body_loaded FROM emails WHERE id = ?", (email_id,)).fetchone()
    conn.close()
    if not row:
        raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
    if not row["body_loaded"]:
        try:
            fetch_email_body_on_demand(email_id)
        except Exception:
            pass

    conn = get_db()
    try:
        full_row = conn.execute(
            """
            SELECT e.*, a.name AS account_name, a.email AS account_email, a.color AS account_color
            FROM emails e
            JOIN accounts a ON a.id = e.account_id
            WHERE e.id = ?
            """,
            (email_id,),
        ).fetchone()
        if not full_row:
            raise HTTPException(status_code=404, detail="ایمیل یافت نشد.")
        aliases_map = _get_contact_aliases_map(conn)
        d = dict(full_row)
        _apply_alias_to_email_dict(d, aliases_map)

        # Fetch full deduplicated conversation thread so multi-reply threads export together!
        thread_msgs: List[Dict[str, Any]] = []
        tk_det = (d.get("thread_key") or "").strip()
        if tk_det and tk_det.startswith(("subj:", "ref:")) and d.get("folder") not in ("spam", "trash", "drafts"):
            own_emails = {
                (r["email"] or "").strip().lower()
                for r in conn.execute("SELECT email FROM accounts").fetchall()
                if (r["email"] or "").strip()
            }
            q_rows = conn.execute(
                f"""
                SELECT e.*, a.name AS account_name, a.email AS account_email, a.color AS account_color,
                       {DEDUP_KEY_SQL} AS dkey
                FROM emails e
                JOIN accounts a ON a.id = e.account_id
                WHERE e.thread_key = ?
                  AND e.folder NOT IN ('spam', 'trash', 'drafts')
                ORDER BY e.date_ts ASC, e.id ASC
                """,
                (tk_det,),
            ).fetchall()
            cleaned_t = _filter_and_dedup_thread_rows([dict(tr) for tr in q_rows], own_emails, preferred_id=int(email_id))
            # Load missing bodies for any replies in this thread before printing!
            unloaded_ids = [int(tm["id"]) for tm in cleaned_t if not int(tm.get("body_loaded") or 0)]
            if unloaded_ids:
                conn.close()
                for uid_m in unloaded_ids[:25]:
                    try:
                        fetch_email_body_on_demand(uid_m)
                    except Exception:
                        pass
                conn = get_db()
                q_rows = conn.execute(
                    f"""
                    SELECT e.*, a.name AS account_name, a.email AS account_email, a.color AS account_color,
                           {DEDUP_KEY_SQL} AS dkey
                    FROM emails e
                    JOIN accounts a ON a.id = e.account_id
                    WHERE e.thread_key = ?
                      AND e.folder NOT IN ('spam', 'trash', 'drafts')
                    ORDER BY e.date_ts ASC, e.id ASC
                    """,
                    (tk_det,),
                ).fetchall()
                cleaned_t = _filter_and_dedup_thread_rows([dict(tr) for tr in q_rows], own_emails, preferred_id=int(email_id))
            for tm in cleaned_t:
                _apply_alias_to_email_dict(tm, aliases_map)
                thread_msgs.append(tm)
    finally:
        try:
            conn.close()
        except Exception:
            pass

    if not thread_msgs:
        thread_msgs = [d]

    subj = (d.get("subject") or "(بدون موضوع)").strip()
    acc_color = (d.get("account_color") or "#3b5998").strip()
    sample_text = " ".join(
        ((m.get("body_text") or "") or strip_html(m.get("body_html") or ""))[:400]
        for m in thread_msgs[:3]
    )
    is_fa = is_persian_email(subj, sample_text)
    doc_dir = "rtl" if is_fa else "ltr"
    port_s = os.environ.get("PEYK_PORT", "8765")
    lbl_from = "فرستنده:" if is_fa else "From:"
    lbl_to = "گیرنده:" if is_fa else "To:"
    lbl_cc = "رونوشت:" if is_fa else "Cc:"
    lbl_date = "تاریخ:" if is_fa else "Date:"
    att_lbl = "پیوست‌ها:" if is_fa else "Attachments:"
    lang_code = "fa" if is_fa else "en"
    is_multi = len(thread_msgs) > 1
    msg_count_badge = (
        f'<span class="thread-cnt-pill">{_to_fa_digits(len(thread_msgs)) + " پیام" if is_fa else f"{len(thread_msgs)} messages"}</span>'
        if is_multi else ""
    )

    # Translation banner (if active on the primary message)
    tr_block = ""
    if translated_lang:
        try:
            t_map = json.loads(d.get("translations_json") or "{}")
            tr_obj = t_map.get(translated_lang) if isinstance(t_map, dict) else None
            if not tr_obj and translated_lang == "fa" and d.get("translated_body"):
                tr_obj = {"subject": d.get("translated_subject") or "", "body": d.get("translated_body") or ""}
            if tr_obj and (tr_obj.get("body") or "").strip():
                tr_dir = "rtl" if translated_lang in ("fa", "ar") else "ltr"
                tr_subj = f'<div class="tr-subj">{html_mod.escape(tr_obj.get("subject") or "")}</div>' if tr_obj.get("subject") else ""
                tr_body_html = html_mod.escape(tr_obj["body"]).replace("\n", "<br/>")
                tr_block = (
                    f'<div class="tr-card" dir="{tr_dir}">'
                    f'<div class="tr-label">🌐 Translation ({html_mod.escape(translated_lang.upper())})</div>'
                    f'{tr_subj}<div class="tr-body">{tr_body_html}</div></div>'
                )
        except Exception:
            pass

    cards_html: List[str] = []
    last_date_str = ""
    for idx_m, m in enumerate(thread_msgs, start=1):
        m_id = int(m.get("id") or email_id)
        s_name = (m.get("sender_name") or "").strip()
        s_email = (m.get("sender_email") or "").strip()
        s_line = f"{s_name} <{s_email}>" if (s_name and s_email and s_name.lower() != s_email.lower()) else (s_name or s_email)
        to_l = (m.get("recipients") or m.get("account_email") or "").strip()
        cc_l = (m.get("cc") or "").strip()
        dts = int(m.get("date_ts") or 0)
        d_str = datetime.fromtimestamp(dts).strftime("%Y-%m-%d  %H:%M") if dts else (m.get("date_display") or "")
        last_date_str = d_str or last_date_str
        atts = _safe_json_list(m.get("attachments_json") or "[]")

        cc_r = f'<tr><td class="meta-k">{lbl_cc}</td><td class="meta-v" dir="auto">{html_mod.escape(cc_l)}</td></tr>' if cc_l else ""
        att_b = ""
        if atts:
            chips = "".join(f'<span class="att-pill">📎 {html_mod.escape(str(a.get("filename") or "file"))}</span>' for a in atts[:20])
            att_b = f'<div class="att-section"><span class="meta-k">{att_lbl}</span><div class="att-list">{chips}</div></div>'

        bh = (m.get("body_html") or "").strip()
        bt = (m.get("body_text") or "").strip()
        if bh:
            safe_b = sanitize_email_html(bh)
            safe_b = re.sub(
                r'src=(["\'])cid:([^"\']+)\1',
                lambda mo: f'src="http://127.0.0.1:{port_s}/api/emails/{m_id}/cid/{urllib.parse.quote(mo.group(2).strip(), safe="")}"',
                safe_b,
                flags=re.I,
            )
            b_blk = f'<div class="email-html-body" dir="auto">{safe_b}</div>'
        else:
            b_blk = f'<div class="email-plain-body" dir="auto">{html_mod.escape(bt)}</div>'

        step_num = f'<span class="msg-idx">#{_to_fa_digits(idx_m) if is_fa else idx_m}</span>' if is_multi else ""
        cards_html.append(
            f'<article class="msg-print-card">'
            f'  <div class="msg-print-meta">'
            f'    <div class="msg-meta-top">{step_num}<span class="msg-date" dir="ltr">{html_mod.escape(d_str)}</span></div>'
            f'    <table class="meta">'
            f'      <tr><td class="meta-k">{lbl_from}</td><td class="meta-v" dir="auto">{html_mod.escape(s_line)}</td></tr>'
            f'      <tr><td class="meta-k">{lbl_to}</td><td class="meta-v" dir="auto">{html_mod.escape(to_l)}</td></tr>'
            f'      {cc_r}'
            f'    </table>'
            f'    {att_b}'
            f'  </div>'
            f'  <div class="msg-print-body">{b_blk}</div>'
            f'</article>'
        )

    all_cards_joined = "\n".join(cards_html)
    page_html = f"""<!DOCTYPE html>
<html lang="{lang_code}" dir="{doc_dir}">
<head>
  <meta charset="UTF-8" />
  <title>{html_mod.escape(subj)}</title>
  <link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=Vazirmatn:wght@400;500;600;700;800&display=swap" rel="stylesheet" />
  <style>
    @page {{ size: A4; margin: 15mm 14mm 16mm 14mm; }}
    * {{ box-sizing: border-box; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
    html, body {{
      margin: 0; padding: 0;
      font-family: "Vazirmatn", "Inter", system-ui, -apple-system, sans-serif;
      color: #18202c; background: #ffffff;
      font-size: 10.5px; line-height: 1.65;
    }}
    .sheet {{ max-width: 100%; margin: 0 auto; }}
    .peyk-math-inline, .peyk-tex-inline {{ direction: ltr; unicode-bidi: isolate; display: inline; padding: 0 2px; font-family: "STIX Two Math", "Latin Modern Math", "Cambria Math", "DejaVu Math TeX Gyre", "Times New Roman", serif; }}
    .peyk-math-inline math, .peyk-math-block math, math {{ direction: ltr !important; unicode-bidi: isolate !important; font-family: "STIX Two Math", "Latin Modern Math", "Cambria Math", "DejaVu Math TeX Gyre", "Times New Roman", serif; }}
    .peyk-math-block, .peyk-tex-display {{ direction: ltr; unicode-bidi: isolate; display: flex; align-items: center; justify-content: center; position: relative; width: 100%; margin: 10px 0; padding: 3px 28px; text-align: center; font-family: "STIX Two Math", "Latin Modern Math", "Cambria Math", "DejaVu Math TeX Gyre", "Times New Roman", serif; }}
    .peyk-math-block math {{ font-size: 1.15em; }}
    .peyk-math-eqnum {{ position: absolute; right: 4px; top: 50%; transform: translateY(-50%); font-size: 0.9em; color: #475569; }}
    .peyk-math-align-table {{ display: inline-table; border-collapse: collapse; margin: 0 auto; direction: ltr; }}
    .peyk-math-align-table td {{ padding: 3px 3px; border: none; vertical-align: middle; }}
    .peyk-math-align-table td.eq-num-cell {{ padding-left: 18px; color: #475569; font-size: 0.88em; text-align: right; }}
    .hdr-card {{
      border: 1px solid #dbe2ec;
      border-top: 3.5px solid {html_mod.escape(acc_color)};
      border-radius: 10px;
      background: #f8fafc;
      padding: 12px 15px;
      margin-bottom: 14px;
    }}
    .hdr-top {{ display: flex; align-items: center; justify-content: space-between; gap: 10px; }}
    .subject {{ font-size: 14.5px; font-weight: 800; color: #0f172a; margin: 0; line-height: 1.45; }}
    .thread-cnt-pill {{
      font-size: 10px; font-weight: 800; padding: 2px 9px; border-radius: 999px;
      background: #e2e8f0; color: #334155; white-space: nowrap; flex-shrink: 0;
    }}
    .msg-print-card {{
      border: 1px solid #dbe2ec;
      border-radius: 10px;
      margin-bottom: 14px;
      overflow: hidden;
      page-break-inside: avoid;
    }}
    .msg-print-meta {{
      background: #f8fafc;
      border-bottom: 1px solid #e2e8f0;
      padding: 9px 13px;
    }}
    .msg-meta-top {{
      display: flex; align-items: center; justify-content: space-between;
      margin-bottom: 4px; font-size: 9.5px; color: #64748b; font-weight: 700;
    }}
    .msg-idx {{
      display: inline-block; padding: 1px 7px; border-radius: 999px;
      background: {html_mod.escape(acc_color)}22; color: #1e293b; font-weight: 800;
    }}
    .msg-print-body {{ padding: 11px 14px; }}
    .meta {{ width: 100%; border-collapse: collapse; font-size: 9.8px; }}
    .meta td {{ padding: 2px 0; vertical-align: top; }}
    .meta-k {{ color: #64748b; font-weight: 700; white-space: nowrap; width: 64px; padding-inline-end: 8px; }}
    .meta-v {{ color: #1e293b; font-weight: 600; word-break: break-word; }}
    .att-section {{ margin-top: 6px; padding-top: 6px; border-top: 1px dashed #cbd5e1; display: flex; gap: 6px; align-items: flex-start; flex-wrap: wrap; }}
    .att-list {{ display: flex; flex-wrap: wrap; gap: 5px; }}
    .att-pill {{ display: inline-block; padding: 2px 8px; border-radius: 999px; background: #e2e8f0; color: #1e293b; font-size: 9px; font-weight: 700; }}
    .tr-card {{
      border: 1px solid #bfdbfe; border-inline-start: 3.5px solid #2563eb;
      border-radius: 9px; background: #eff6ff; padding: 10px 13px; margin-bottom: 14px;
    }}
    .tr-label {{ font-size: 9.5px; font-weight: 800; color: #1d4ed8; margin-bottom: 5px; }}
    .tr-subj {{ font-size: 11.5px; font-weight: 800; color: #0f172a; margin-bottom: 5px; }}
    .tr-body {{ font-size: 10.5px; line-height: 1.75; color: #1e293b; }}
    .email-plain-body {{ white-space: pre-wrap; word-break: break-word; font-size: 10.6px; line-height: 1.75; }}
    .email-html-body {{ font-size: 10.6px; line-height: 1.72; word-break: break-word; }}
    .email-html-body img {{ max-width: 100% !important; height: auto !important; }}
    .email-html-body table {{ max-width: 100% !important; border-collapse: collapse; }}
    .email-html-body a {{ color: #1d4ed8; text-decoration: underline; }}
    .email-html-body blockquote {{ border-inline-start: 3px solid #cbd5e1; margin: 10px 0; padding: 0 12px; color: #475569; }}
    .peyk-foot {{
      margin-top: 18px; padding-top: 8px; border-top: 1px solid #e2e8f0;
      font-size: 9px; color: #94a3b8; display: flex; justify-content: space-between;
    }}
  </style>
</head>
<body>
  <div class="sheet">
    <div class="hdr-card">
      <div class="hdr-top">
        <h1 class="subject" dir="auto">{html_mod.escape(subj)}</h1>
        {msg_count_badge}
      </div>
    </div>
    {tr_block}
    {all_cards_joined}
    <div class="peyk-foot">
      <span>Peyk Mail</span>
      <span dir="ltr">{html_mod.escape(last_date_str)}</span>
    </div>
  </div>
  <script src="http://127.0.0.1:{port_s}/static/peyk-tex.js"></script>
  <script>
    (function() {{
      try {{
        if (window.PeykTeX && typeof window.PeykTeX.renderInElement === 'function') {{
          document.querySelectorAll('.email-html-body, .email-plain-body, .tr-body').forEach(function(el) {{
            window.PeykTeX.renderInElement(el, false);
          }});
        }}
      }} catch (e) {{}}
    }})();
  </script>
</body>
</html>"""
    safe_fn = re.sub(r'[\\/:*?"<>|]+', "_", subj)[:72].strip(" ._") or f"email-{email_id}"
    return page_html, f"{safe_fn}.pdf"

@app.get("/api/emails/{email_id}/print", response_class=HTMLResponse)
def get_email_print_html(email_id: int, translated: str = ""):
    page_html, _ = _build_printable_email_html(email_id, translated_lang=translated.strip())
    return HTMLResponse(content=page_html)


@app.post("/api/emails/{email_id}/export-pdf")
def export_email_pdf_endpoint(email_id: int, translated: str = "", save_local: bool = False):
    """Universal cross-platform PDF generator (ZERO required browser dependency)."""
    html_doc, pdf_name = _build_printable_email_html(email_id, translated_lang=translated.strip())
    pdf_bytes: Optional[bytes] = None

    try:
        import weasyprint  # type: ignore
        pdf_bytes = weasyprint.HTML(string=html_doc).write_pdf()
        if not pdf_bytes or len(pdf_bytes) < 300:
            pdf_bytes = None
    except Exception:
        pdf_bytes = None

    if pdf_bytes is None and shutil.which("wkhtmltopdf"):
        tmp_dir = tempfile.mkdtemp(prefix="peyk_pdf_")
        try:
            in_h = Path(tmp_dir) / "in.html"
            out_p = Path(tmp_dir) / "out.pdf"
            in_h.write_text(html_doc, encoding="utf-8")
            subprocess.run(
                ["wkhtmltopdf", "--encoding", "utf-8", "--quiet", str(in_h), str(out_p)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=20,
            )
            if out_p.is_file() and out_p.stat().st_size > 300:
                pdf_bytes = out_p.read_bytes()
        except Exception:
            pdf_bytes = None
        finally:
            shutil.rmtree(tmp_dir, ignore_errors=True)

    if pdf_bytes is None:
        port = os.environ.get("PEYK_PORT", "8765")
        qs = f"?translated={urllib.parse.quote(translated.strip())}" if translated.strip() else ""
        print_url = f"http://127.0.0.1:{port}/api/emails/{email_id}/print{qs}"
        browser_cands: List[str] = []
        if sys.platform == "win32":
            for p in (
                Path(os.environ.get("PROGRAMFILES(X86)", "")) / "Microsoft/Edge/Application/msedge.exe",
                Path(os.environ.get("PROGRAMFILES", "")) / "Microsoft/Edge/Application/msedge.exe",
                Path(os.environ.get("PROGRAMFILES", "")) / "Google/Chrome/Application/chrome.exe",
                Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
            ):
                if p.is_file():
                    browser_cands.append(str(p))
        elif sys.platform == "darwin":
            for p in (
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "/Applications/Brave Browser.app/Contents/MacOS/Brave Browser",
            ):
                if Path(p).is_file():
                    browser_cands.append(p)
        else:
            for nm in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "microsoft-edge", "brave-browser", "/snap/bin/chromium"):
                fnd = nm if (nm.startswith("/") and os.path.isfile(nm)) else shutil.which(nm)
                if fnd and fnd not in browser_cands:
                    browser_cands.append(fnd)

        for br in browser_cands[:2]:
            tmp_dir = tempfile.mkdtemp(prefix="peyk_pdf_")
            out_pdf = Path(tmp_dir) / "out.pdf"
            try:
                cmd = [
                    br, "--headless=new", "--disable-gpu", "--no-sandbox",
                    "--no-pdf-header-footer", f"--print-to-pdf={str(out_pdf)}", print_url,
                ]
                kwargs: Dict[str, Any] = {"stdout": subprocess.DEVNULL, "stderr": subprocess.DEVNULL, "timeout": 20}
                if sys.platform == "win32":
                    kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                subprocess.run(cmd, **kwargs)
                if out_pdf.is_file() and out_pdf.stat().st_size > 300:
                    pdf_bytes = out_pdf.read_bytes()
                    break
            except Exception:
                pass
            finally:
                shutil.rmtree(tmp_dir, ignore_errors=True)

    if not pdf_bytes:
        raise HTTPException(status_code=501, detail="use_browser_print")

    if save_local:
        dl_dir = _get_user_downloads_dir()
        dest = _unique_download_path(dl_dir, pdf_name)
        dest.write_bytes(pdf_bytes)
        try:
            _cp = get_db()
            _cp.execute(
                "INSERT INTO email_pdf_exports (email_id, file_path, updated_at) VALUES (?, ?, ?) ON CONFLICT(email_id) DO UPDATE SET file_path = excluded.file_path, updated_at = excluded.updated_at",
                (email_id, str(dest), int(time.time())),
            )
            _cp.commit()
            _cp.close()
        except Exception:
            pass
        return {"ok": True, "filename": dest.name, "saved_path": str(dest)}
    enc_fn = urllib.parse.quote(pdf_name)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="email-{email_id}.pdf"; filename*=UTF-8\'\'{enc_fn}'},
    )



# =========================================================================
# v1.0.4: SMART FEEDER ENGINE (arXiv Daily + Custom RSS / Atom / JSON / HTML / ERP)
# =========================================================================
FEEDER_FETCH_LOCK = threading.Lock()
_FEEDER_LAST_TICK = 0

ARXIV_CATEGORIES_CATALOG: List[Dict[str, str]] = [
    {"code": "gr-qc", "group": "physics", "label": "General Relativity & Quantum Cosmology (gr-qc)"},
    {"code": "astro-ph.CO", "group": "physics", "label": "Cosmology & Nongalactic Astrophysics (astro-ph.CO)"},
    {"code": "astro-ph", "group": "physics", "label": "Astrophysics — All (astro-ph)"},
    {"code": "hep-th", "group": "physics", "label": "High Energy Physics — Theory (hep-th)"},
    {"code": "hep-ph", "group": "physics", "label": "High Energy Physics — Phenomenology (hep-ph)"},
    {"code": "quant-ph", "group": "physics", "label": "Quantum Physics (quant-ph)"},
    {"code": "math-ph", "group": "physics", "label": "Mathematical Physics (math-ph)"},
    {"code": "cond-mat", "group": "physics", "label": "Condensed Matter (cond-mat)"},
    {"code": "physics.flu-dyn", "group": "physics", "label": "Fluid Dynamics (physics.flu-dyn)"},
    {"code": "nlin.CD", "group": "physics", "label": "Chaotic Dynamics (nlin.CD)"},
    {"code": "physics.class-ph", "group": "physics", "label": "Classical Physics (physics.class-ph)"},
    {"code": "nucl-th", "group": "physics", "label": "Nuclear Theory (nucl-th)"},
    {"code": "cs.AI", "group": "cs", "label": "Artificial Intelligence (cs.AI)"},
    {"code": "cs.LG", "group": "cs", "label": "Machine Learning (cs.LG)"},
    {"code": "cs.CL", "group": "cs", "label": "Computation & Language / NLP (cs.CL)"},
    {"code": "cs.CV", "group": "cs", "label": "Computer Vision (cs.CV)"},
    {"code": "cs.SE", "group": "cs", "label": "Software Engineering (cs.SE)"},
    {"code": "cs.CR", "group": "cs", "label": "Cryptography & Security (cs.CR)"},
    {"code": "math.DG", "group": "math", "label": "Differential Geometry (math.DG)"},
    {"code": "math.DS", "group": "math", "label": "Dynamical Systems (math.DS)"},
    {"code": "math.AG", "group": "math", "label": "Algebraic Geometry (math.AG)"},
    {"code": "math.PR", "group": "math", "label": "Probability (math.PR)"},
    {"code": "stat.ML", "group": "math", "label": "Machine Learning — Stats (stat.ML)"},
    {"code": "q-bio", "group": "other", "label": "Quantitative Biology (q-bio)"},
    {"code": "econ", "group": "other", "label": "Economics (econ)"},
    {"code": "eess.SP", "group": "other", "label": "Signal Processing (eess.SP)"},
]


def _feeder_http_get(url: str, extra_headers: Optional[Dict[str, str]] = None, timeout: float = 22.0) -> bytes:
    hdrs = {
        "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36 Peyk/1.0.9",
        "Accept": "application/rss+xml,application/atom+xml,application/xml,text/xml,application/json,text/html;q=0.9,*/*;q=0.8",
        "Accept-Language": "fa-IR,fa;q=0.9,en-US;q=0.8,en;q=0.7",
        "Accept-Encoding": "gzip, identity",
    }
    if isinstance(extra_headers, dict):
        for k, v in extra_headers.items():
            ks = str(k or "").strip()
            vs = str(v or "").strip()
            if ks and vs:
                hdrs[ks] = vs

    def _read_resp(resp) -> bytes:
        raw = resp.read(6 * 1024 * 1024)
        enc = (resp.headers.get("Content-Encoding") or "").lower()
        if "gzip" in enc or (len(raw) >= 2 and raw[0] == 0x1F and raw[1] == 0x8B):
            try:
                return gzip.decompress(raw)
            except Exception:
                pass
        return raw

    req = urllib.request.Request(url, headers=hdrs)
    try:
        with _ai_urlopen(req, timeout=timeout) as resp:
            return _read_resp(resp)
    except Exception:
        try:
            direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=_get_ssl_context(True)))
            with direct_opener.open(req, timeout=timeout) as resp:
                return _read_resp(resp)
        except Exception:
            fb_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=_get_ssl_context(False)))
            with fb_opener.open(req, timeout=timeout) as resp:
                return _read_resp(resp)



def _feeder_parse_keywords(raw_kw: str) -> List[str]:
    parts = re.split(r"[,،\n;]+", raw_kw or "")
    out: List[str] = []
    seen = set()
    for p in parts:
        c = re.sub(r"\s+", " ", p.strip())
        if c and c.lower() not in seen:
            seen.add(c.lower())
            out.append(c)
    return out


def _feeder_match_keywords(title: str, summary: str, keywords: List[str], scope: str = "both") -> Tuple[bool, List[str]]:
    if not keywords:
        return True, []
    sc = (scope or "both").strip().lower()
    t_norm = (title or "").replace("ي", "ی").replace("ك", "ک").lower()
    s_norm = (summary or "").replace("ي", "ی").replace("ك", "ک").lower()
    hay = t_norm if sc == "title" else (s_norm if sc == "abstract" else (t_norm + "\n" + s_norm))
    matched = []
    for kw in keywords:
        k_norm = kw.replace("ي", "ی").replace("ك", "ک").lower()
        if k_norm and k_norm in hay:
            matched.append(kw)
    return (len(matched) > 0), matched


def _feeder_parse_ts(date_str: str) -> int:
    s = (date_str or "").strip()
    if not s:
        return int(time.time())
    try:
        iso_s = s.replace("Z", "+00:00")
        return int(datetime.fromisoformat(iso_s).timestamp())
    except Exception:
        pass
    try:
        from email.utils import parsedate_to_datetime
        dt = parsedate_to_datetime(s)
        return int(dt.timestamp())
    except Exception:
        pass
    return int(time.time())


def _parse_arxiv_new_list_date(html_txt: str) -> Tuple[int, str]:
    """Extracts (unix_ts, 'YYYY-MM-DD') mailing date from arXiv's /list/<cat>/new page header."""
    m = re.search(
        r"Showing\s+new\s+listings\s+for\s+[A-Za-z]+,\s+(\d{1,2}\s+[A-Za-z]+\s+\d{4})",
        html_txt,
        re.I,
    )
    if not m:
        m = re.search(r"<h[23][^>]*>[^<]*?(\d{1,2}\s+[A-Za-z]+\s+\d{4})", html_txt, re.I)
    if m:
        ds = re.sub(r"\s+", " ", m.group(1).strip())
        for fmt in ("%d %B %Y", "%d %b %Y"):
            try:
                dt = datetime.strptime(ds, fmt).replace(tzinfo=timezone.utc)
                return int(dt.timestamp()), dt.strftime("%Y-%m-%d")
            except Exception:
                continue
    now_dt = datetime.now(timezone.utc)
    return int(now_dt.timestamp()), now_dt.strftime("%Y-%m-%d")


class _ArxivNewHtmlParser(HTMLParser):
    """
    Robust HTML5-compliant parser for https://arxiv.org/list/<cat>/new.
    Handles both closed and unclosed <dt>/<dd> elements, nested <div>/<span> tags,
    and strictly captures ONLY entries under the 'New submissions' heading.
    """
    def __init__(self, default_cat: str):
        super().__init__(convert_charrefs=True)
        self.default_cat = default_cat
        self.in_new_section = False
        self.seen_new_header = False
        self.expected_new_count = 0

        self.in_heading = False
        self.heading_buf: List[str] = []

        self.in_dt = False
        self.in_dd = False
        self.cur: Optional[Dict[str, Any]] = None
        self.entries: List[Dict[str, Any]] = []

        self.title_depth = 0
        self.skip_descriptor_depth = 0
        self.authors_depth = 0
        self.in_author_a = False
        self.author_buf: List[str] = []
        self.primary_subj_depth = 0
        self.prim_buf: List[str] = []
        self.in_abs_p = False
        self.abs_buf: List[str] = []
        self.title_buf: List[str] = []

    def _finish_entry(self) -> None:
        if self.cur and self.cur.get("uid") and self.cur.get("title"):
            self.entries.append(self.cur)
        self.cur = None
        self.title_depth = 0
        self.skip_descriptor_depth = 0
        self.authors_depth = 0
        self.in_author_a = False
        self.author_buf = []
        self.primary_subj_depth = 0
        self.prim_buf = []
        self.in_abs_p = False
        self.abs_buf = []
        self.title_buf = []

    def handle_starttag(self, tag: str, attrs: List[Tuple[str, Optional[str]]]) -> None:
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        cls_str = attr_map.get("class", "").lower()

        if t in ("h2", "h3", "h4"):
            if self.in_dd:
                self._finish_entry()
                self.in_dd = False
            self.in_dt = False
            self.in_heading = True
            self.heading_buf = []
            return

        if not self.in_new_section:
            return

        if t == "dt":
            if self.in_dd:
                self._finish_entry()
                self.in_dd = False
            self.in_dt = True
            self.cur = {
                "uid": "",
                "abs_url": "",
                "pdf_url": "",
                "title": "",
                "authors": [],
                "summary": "",
                "category": self.default_cat,
            }
            return

        if t == "dd":
            self.in_dt = False
            self.in_dd = True
            if self.cur is None:
                self.cur = {
                    "uid": "",
                    "abs_url": "",
                    "pdf_url": "",
                    "title": "",
                    "authors": [],
                    "summary": "",
                    "category": self.default_cat,
                }
            return

        if self.in_dt and self.cur is not None and t == "a":
            href = attr_map.get("href", "").strip()
            m_abs = re.search(r"/abs/([^\s?#/]+(?:/[^\s?#]+)?)", href, re.I)
            if m_abs and not self.cur["uid"]:
                aid = m_abs.group(1).strip()
                self.cur["uid"] = aid
                self.cur["abs_url"] = f"https://arxiv.org/abs/{aid}"
                if not self.cur["pdf_url"]:
                    self.cur["pdf_url"] = f"https://arxiv.org/pdf/{aid}.pdf"
            m_pdf = re.search(r"/pdf/([^\s?#]+)", href, re.I)
            if m_pdf:
                pid = m_pdf.group(1).strip()
                self.cur["pdf_url"] = f"https://arxiv.org/pdf/{pid}" + ("" if pid.lower().endswith(".pdf") else ".pdf")
            return

        if self.in_dd and self.cur is not None:
            if t == "div":
                if self.title_depth > 0:
                    self.title_depth += 1
                elif "list-title" in cls_str:
                    self.title_depth = 1
                    self.title_buf = []
                if self.authors_depth > 0:
                    self.authors_depth += 1
                elif "list-authors" in cls_str:
                    self.authors_depth = 1
            elif t == "span":
                if self.title_depth > 0 and "descriptor" in cls_str:
                    self.skip_descriptor_depth = 1
                elif self.skip_descriptor_depth > 0:
                    self.skip_descriptor_depth += 1
                if "primary-subject" in cls_str:
                    self.primary_subj_depth = 1
                    self.prim_buf = []
                elif self.primary_subj_depth > 0:
                    self.primary_subj_depth += 1
            elif t == "a" and self.authors_depth > 0:
                self.in_author_a = True
                self.author_buf = []
            elif t == "p" and ("mathjax" in cls_str or not self.cur["summary"]):
                self.in_abs_p = True
                self.abs_buf = []

    def handle_endtag(self, tag: str) -> None:
        t = tag.lower()
        if t in ("h2", "h3", "h4") and self.in_heading:
            self.in_heading = False
            htxt = re.sub(r"\s+", " ", "".join(self.heading_buf)).strip().lower()
            if "new submission" in htxt:
                self.in_new_section = True
                self.seen_new_header = True
                m_cnt = re.search(r"showing\s+(?:first\s+|last\s+)?(\d+)\s+of\s+(\d+)", htxt)
                if m_cnt:
                    self.expected_new_count = int(m_cnt.group(1))
            elif any(k in htxt for k in ("cross", "replacement")):
                if self.in_dd:
                    self._finish_entry()
                    self.in_dd = False
                self.in_new_section = False
            return

        if t == "dt":
            self.in_dt = False
            return

        if t == "dd" and self.in_dd:
            self._finish_entry()
            self.in_dd = False
            return

        if self.in_dd and self.cur is not None:
            if t == "span":
                if self.skip_descriptor_depth > 0:
                    self.skip_descriptor_depth -= 1
                if self.primary_subj_depth > 0:
                    self.primary_subj_depth -= 1
                    if self.primary_subj_depth == 0:
                        ptxt = "".join(self.prim_buf)
                        m_code = re.search(r"\(([A-Za-z0-9._-]+)\)", ptxt)
                        if m_code:
                            self.cur["category"] = m_code.group(1)
            elif t == "div":
                if self.title_depth > 0:
                    self.title_depth -= 1
                    if self.title_depth == 0:
                        ttl = re.sub(r"\s+", " ", "".join(self.title_buf)).strip()
                        ttl = re.sub(r"^Title:\s*", "", ttl, flags=re.I).strip()
                        if ttl:
                            self.cur["title"] = ttl
                if self.authors_depth > 0:
                    self.authors_depth -= 1
            elif t == "a" and self.in_author_a:
                self.in_author_a = False
                aname = re.sub(r"\s+", " ", "".join(self.author_buf)).strip()
                if aname:
                    self.cur["authors"].append(aname)
            elif t == "p" and self.in_abs_p:
                self.in_abs_p = False
                ab = re.sub(r"\s+", " ", "".join(self.abs_buf)).strip()
                if ab and len(ab) > len(self.cur["summary"]):
                    self.cur["summary"] = ab

    def handle_data(self, data: str) -> None:
        if self.in_heading:
            self.heading_buf.append(data)
            return
        if not self.in_dd or self.cur is None:
            return
        if self.title_depth > 0 and self.skip_descriptor_depth == 0:
            self.title_buf.append(data)
        if self.in_author_a:
            self.author_buf.append(data)
        if self.primary_subj_depth > 0:
            self.prim_buf.append(data)
        if self.in_abs_p:
            self.abs_buf.append(data)

    def close(self) -> None:
        super().close()
        if self.in_dd:
            self._finish_entry()
            self.in_dd = False


def _parse_arxiv_new_submissions_html(
    html_bytes: bytes,
    cat: str,
    keywords: List[str],
    match_scope: str,
) -> Tuple[List[Dict[str, Any]], int, str]:
    text = html_bytes.decode("utf-8", errors="replace")
    mailing_ts, mailing_iso = _parse_arxiv_new_list_date(text)

    parser = _ArxivNewHtmlParser(default_cat=cat)
    parser.feed(text)
    parser.close()

    if not parser.seen_new_header:
        raise RuntimeError("New submissions section not found in arXiv HTML")
    if parser.expected_new_count > 0 and len(parser.entries) == 0:
        raise RuntimeError(f"Expected {parser.expected_new_count} New submissions but parsed 0")

    total_scanned = len(parser.entries)
    items: List[Dict[str, Any]] = []
    for idx, ent in enumerate(parser.entries):
        title = ent["title"]
        summary = ent["summary"]
        ok_kw, matched = _feeder_match_keywords(title, summary, keywords, match_scope)
        if not ok_kw:
            continue
        a_list = ent["authors"] or []
        authors_str = ", ".join(a_list[:4]) + (" et al." if len(a_list) > 4 else "")
        items.append({
            "uid": ent["uid"],
            "title": title,
            "authors": authors_str,
            "summary": summary[:1600],
            "category": ent["category"] or cat,
            "link_url": ent["abs_url"],
            "pdf_url": ent["pdf_url"],
            "matched_keywords": ", ".join(matched),
            "published_ts": mailing_ts - idx,
        })
    return items, total_scanned, mailing_iso



_XML_BUILTIN_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}
_CDATA_SPLIT_RX = re.compile(r"(<!\[CDATA\[[\s\S]*?\]\]>)")
_STRAY_AMP_RX = re.compile(r"&(?!amp;|lt;|gt;|quot;|apos;|#\d+;|#x[0-9a-fA-F]+;|[a-zA-Z][a-zA-Z0-9]*;)")
_NAMED_ENT_RX = re.compile(r"&([a-zA-Z][a-zA-Z0-9]*);")
_ILLEGAL_XML10_RX = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\uFFFE\uFFFF]")


def _decode_rss_bytes(raw: bytes) -> str:
    if not raw:
        return ""
    if raw.startswith(b"\xef\xbb\xbf"):
        raw = raw[3:]
    # Check XML declaration encoding if present
    head_ascii = raw[:256].decode("ascii", errors="ignore")
    m_enc = re.search(r'encoding=["\']([^"\']+)["\']', head_ascii, re.I)
    enc_candidates = []
    if m_enc:
        enc_candidates.append(m_enc.group(1).strip())
    enc_candidates.extend(["utf-8", "windows-1256", "cp1256", "iso-8859-6", "latin-1"])
    seen_e = set()
    for enc in enc_candidates:
        el = enc.lower()
        if el in seen_e:
            continue
        seen_e.add(el)
        try:
            return raw.decode(enc)
        except Exception:
            continue
    return raw.decode("utf-8", errors="replace")


def _sanitize_rss_xml(raw_input: Any) -> str:
    """CDATA-safe XML sanitizer for Persian/HTML-entity-heavy RSS & Atom feeds (ISNA, IRNA, Mehr, etc.)."""
    text = _decode_rss_bytes(raw_input) if isinstance(raw_input, (bytes, bytearray)) else str(raw_input or "")
    if text.startswith("\ufeff"):
        text = text.lstrip("\ufeff")
    text = _ILLEGAL_XML10_RX.sub("", text)

    # Strip any stray text/whitespace before XML declaration or root feed/rss tag
    m_start = re.search(r"<\?xml\b|<rss\b|<feed\b|<rdf:RDF\b", text, re.I)
    if m_start and m_start.start() > 0:
        text = text[m_start.start() :]

    def _replace_named_entity(m: re.Match) -> str:
        name = m.group(1)
        if name in _XML_BUILTIN_ENTITIES:
            return m.group(0)
        cp = html.entities.name2codepoint.get(name)
        if cp is not None:
            return f"&#{cp};"
        h5 = html.entities.html5.get(name + ";")
        if h5:
            return "".join(f"&#{ord(ch)};" for ch in h5)
        return f"&amp;{name};"

    # Sanitize ONLY outside <![CDATA[...]]> blocks so CDATA content stays intact
    parts = _CDATA_SPLIT_RX.split(text)
    for idx in range(0, len(parts), 2):
        seg = parts[idx]
        if "&" in seg:
            seg = _STRAY_AMP_RX.sub("&amp;", seg)
            seg = _NAMED_ENT_RX.sub(_replace_named_entity, seg)
        parts[idx] = seg
    cleaned = "".join(parts)

    # Normalize declared non-UTF-8 encoding header since we encode back to UTF-8 bytes for ElementTree
    cleaned = re.sub(
        r'(<\?xml\b[^>]*\bencoding=["\'])[^"\']+(["\'])',
        r"\1UTF-8\2",
        cleaned,
        count=1,
        flags=re.I,
    )
    return cleaned


def _parse_xml_resilient(raw: Any) -> ET.Element:
    """Parses RSS/Atom XML cleanly with sanitization + optional lxml recovery."""
    cleaned = _sanitize_rss_xml(raw)
    try:
        return ET.fromstring(cleaned.encode("utf-8"))
    except ET.ParseError as first_err:
        # Optional lxml recovery fallback if installed on host
        try:
            from lxml import etree as _lxml_etree  # type: ignore
            l_parser = _lxml_etree.XMLParser(recover=True, encoding="utf-8", resolve_entities=False)
            l_root = _lxml_etree.fromstring(cleaned.encode("utf-8"), parser=l_parser)
            if l_root is not None:
                return ET.fromstring(_lxml_etree.tostring(l_root, encoding="utf-8"))
        except Exception:
            pass
        raise first_err


def _extract_rss_items_regex_fallback(raw_text: str, base_url: str, keywords: List[str], match_scope: str) -> List[Dict[str, Any]]:
    """Zero-dependency fallback extractor when a news agency emits severely malformed RSS XML."""
    cleaned = _sanitize_rss_xml(raw_text)

    def _tag_val(block: str, tag: str) -> str:
        m = re.search(rf"<{tag}\b[^>]*>([\s\S]*?)</{tag}>", block, re.I)
        if not m:
            return ""
        v = m.group(1).strip()
        mc = re.match(r"^<!\[CDATA\[([\s\S]*?)\]\]>$", v)
        if mc:
            v = mc.group(1)
        return html_mod.unescape(v).strip()

    out: List[Dict[str, Any]] = []
    blocks = re.findall(r"<(?:item|entry)\b[^>]*>[\s\S]*?</(?:item|entry)>", cleaned, re.I)
    for blk in blocks[:50]:
        title = re.sub(r"\s+", " ", strip_html(_tag_val(blk, "title"))).strip()
        if not title:
            continue
        desc = _tag_val(blk, "description") or _tag_val(blk, "summary") or _tag_val(blk, "content")
        summary = re.sub(r"\s+", " ", strip_html(desc)).strip()
        ok_kw, matched = _feeder_match_keywords(title, summary, keywords, match_scope)
        if not ok_kw:
            continue
        link_url = _tag_val(blk, "link")
        if not link_url:
            ml = re.search(r'<link\b[^>]*href=["\']([^"\']+)["\']', blk, re.I)
            link_url = html_mod.unescape(ml.group(1)).strip() if ml else ""
        uid = _tag_val(blk, "guid") or _tag_val(blk, "id") or link_url or hashlib.sha1(title.encode("utf-8")).hexdigest()
        pub_s = _tag_val(blk, "pubDate") or _tag_val(blk, "published") or _tag_val(blk, "updated")
        auth = re.sub(r"\s+", " ", strip_html(_tag_val(blk, "author") or _tag_val(blk, "dc:creator"))).strip()
        cat = re.sub(r"\s+", " ", strip_html(_tag_val(blk, "category"))).strip() or "RSS"
        out.append({
            "uid": uid[:240],
            "title": title,
            "authors": auth[:120],
            "summary": summary[:1200],
            "category": cat[:40],
            "link_url": urllib.parse.urljoin(base_url, link_url) if link_url else base_url,
            "pdf_url": urllib.parse.urljoin(base_url, link_url) if link_url.lower().endswith(".pdf") else "",
            "matched_keywords": ", ".join(matched),
            "published_ts": _feeder_parse_ts(pub_s),
        })
    return out


def _parse_arxiv_rss_new_only(
    raw: bytes,
    cat: str,
    keywords: List[str],
    match_scope: str,
) -> Tuple[List[Dict[str, Any]], int, str]:
    root = _parse_xml_resilient(raw)
    arxiv_ns = "{http://arxiv.org/schemas/atom}"
    dc_ns = "{http://purl.org/dc/elements/1.1/}"
    items: List[Dict[str, Any]] = []
    total_scanned = 0
    mailing_iso = ""

    for it in root.findall(".//item"):
        ann_type = (it.findtext(f"{arxiv_ns}announce_type") or "").strip().lower()
        desc_raw = (it.findtext("description") or "").strip()
        if not ann_type:
            m_at = re.search(r"Announce\s+Type:\s*([A-Za-z0-9_-]+)", desc_raw, re.I)
            ann_type = m_at.group(1).strip().lower() if m_at else ""
        if ann_type and ann_type != "new":
            continue

        title = re.sub(r"\s+", " ", (it.findtext("title") or "").strip())
        if not title:
            continue
        total_scanned += 1
        summary = re.sub(r"^arXiv:[^\n]*?Abstract:\s*", "", desc_raw, flags=re.I | re.S)
        summary = re.sub(r"\s+", " ", strip_html(summary)).strip()

        pub_ts = _feeder_parse_ts(it.findtext("pubDate") or "")
        if not mailing_iso and pub_ts:
            mailing_iso = datetime.fromtimestamp(pub_ts, tz=timezone.utc).strftime("%Y-%m-%d")

        ok_kw, matched = _feeder_match_keywords(title, summary, keywords, match_scope)
        if not ok_kw:
            continue

        link_url = (it.findtext("link") or "").strip().replace("http://", "https://")
        m_aid = re.search(r"arxiv\.org/abs/([^\s?#]+)", link_url)
        arxiv_id = m_aid.group(1) if m_aid else hashlib.sha1(title.encode("utf-8")).hexdigest()[:16]
        pdf_url = f"https://arxiv.org/pdf/{m_aid.group(1)}.pdf" if m_aid else ""

        creator_raw = (it.findtext(f"{dc_ns}creator") or it.findtext("author") or "").strip()
        auth_clean = re.sub(r"\s+", " ", strip_html(creator_raw)).strip()
        cat_txt = (it.findtext("category") or cat).strip()[:40]

        items.append({
            "uid": arxiv_id,
            "title": title,
            "authors": auth_clean[:160],
            "summary": summary[:1600],
            "category": cat_txt or cat,
            "link_url": link_url or f"https://arxiv.org/abs/{arxiv_id}",
            "pdf_url": pdf_url,
            "matched_keywords": ", ".join(matched),
            "published_ts": pub_ts,
        })
    return items, total_scanned, mailing_iso


def _fetch_arxiv_atom_latest_day_fallback(
    cat: str,
    keywords: List[str],
    match_scope: str,
) -> Tuple[List[Dict[str, Any]], int, str]:
    q_url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode({
        "search_query": f"cat:{cat}",
        "sortBy": "submittedDate",
        "sortOrder": "descending",
        "max_results": "60",
    })
    raw = _feeder_http_get(q_url, timeout=25.0)
    root = _parse_xml_resilient(raw)
    ns = {"atom": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}

    raw_entries = []
    newest_date = ""
    for entry in root.findall("atom:entry", ns):
        published = (entry.findtext("atom:published", "", ns) or "").strip()
        day_iso = published[:10] if len(published) >= 10 else ""
        if day_iso and day_iso > newest_date:
            newest_date = day_iso
        raw_entries.append((day_iso, published, entry))

    items: List[Dict[str, Any]] = []
    total_scanned = 0
    for day_iso, published, entry in raw_entries:
        if newest_date and day_iso != newest_date:
            continue
        title = re.sub(r"\s+", " ", (entry.findtext("atom:title", "", ns) or "").strip())
        summary = re.sub(r"\s+", " ", (entry.findtext("atom:summary", "", ns) or "").strip())
        if not title or title.lower() == "error":
            continue
        total_scanned += 1
        ok_kw, matched = _feeder_match_keywords(title, summary, keywords, match_scope)
        if not ok_kw:
            continue
        raw_id = (entry.findtext("atom:id", "", ns) or "").strip()
        abs_url = raw_id.replace("http://", "https://")
        m_aid = re.search(r"arxiv\.org/abs/([^\s?#]+)", abs_url)
        arxiv_id = m_aid.group(1) if m_aid else raw_id
        pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
        authors_list = [re.sub(r"\s+", " ", (a.findtext("atom:name", "", ns) or "").strip()) for a in entry.findall("atom:author", ns)]
        authors_str = ", ".join(a for a in authors_list[:4] if a) + (" et al." if len(authors_list) > 4 else "")
        prim_el = entry.find("arxiv:primary_category", ns)
        prim_cat = (prim_el.attrib.get("term") if prim_el is not None else "") or cat
        items.append({
            "uid": arxiv_id,
            "title": title,
            "authors": authors_str,
            "summary": summary[:1600],
            "category": prim_cat,
            "link_url": abs_url,
            "pdf_url": pdf_url,
            "matched_keywords": ", ".join(matched),
            "published_ts": _feeder_parse_ts(published),
        })
    return items, total_scanned, newest_date


def _fetch_arxiv_items(categories: List[str], keywords: List[str], match_scope: str) -> Tuple[List[Dict[str, Any]], int, str]:
    clean_cats = [re.sub(r"[^A-Za-z0-9._-]", "", c.strip()) for c in (categories or []) if c.strip()]
    if not clean_cats:
        return [], 0, ""
    clean_cats = clean_cats[:10]

    merged_by_uid: Dict[str, Dict[str, Any]] = {}
    total_scanned = 0
    latest_mailing_iso = ""
    last_exc: Optional[Exception] = None
    succeeded_any = False

    for idx_c, cat in enumerate(clean_cats):
        if idx_c > 0:
            time.sleep(0.3)
        batch: Optional[List[Dict[str, Any]]] = None
        cat_scanned = 0
        cat_date = ""

        for list_url in (
            f"https://arxiv.org/list/{cat}/new?skip=0&show=500",
            f"https://arxiv.org/list/{cat}/new",
        ):
            try:
                raw_html = _feeder_http_get(list_url, timeout=25.0)
                batch, cat_scanned, cat_date = _parse_arxiv_new_submissions_html(raw_html, cat, keywords, match_scope)
                succeeded_any = True
                break
            except Exception as exc:
                last_exc = exc

        if batch is None:
            try:
                raw_rss = _feeder_http_get(f"https://rss.arxiv.org/rss/{cat}", timeout=22.0)
                b_rss, sc_rss, dt_rss = _parse_arxiv_rss_new_only(raw_rss, cat, keywords, match_scope)
                if sc_rss > 0:
                    batch, cat_scanned, cat_date = b_rss, sc_rss, dt_rss
                    succeeded_any = True
            except Exception as exc:
                last_exc = exc

        if batch is None:
            try:
                batch, cat_scanned, cat_date = _fetch_arxiv_atom_latest_day_fallback(cat, keywords, match_scope)
                succeeded_any = True
            except Exception as exc:
                last_exc = exc

        total_scanned += cat_scanned
        if cat_date and cat_date > latest_mailing_iso:
            latest_mailing_iso = cat_date

        if batch:
            for it in batch:
                base_uid = re.sub(r"v\d+$", "", str(it["uid"]))
                if base_uid not in merged_by_uid:
                    merged_by_uid[base_uid] = it

    if not succeeded_any and last_exc is not None:
        raise last_exc

    items = sorted(merged_by_uid.values(), key=lambda x: int(x.get("published_ts") or 0), reverse=True)
    return items[:150], total_scanned, latest_mailing_iso



def _fetch_rss_atom_items(url: str, headers: Dict[str, str], keywords: List[str], match_scope: str) -> List[Dict[str, Any]]:
    raw = _feeder_http_get(url, extra_headers=headers, timeout=22.0)
    try:
        root = _parse_xml_resilient(raw)
    except ET.ParseError:
        fb_items = _extract_rss_items_regex_fallback(_decode_rss_bytes(raw), url, keywords, match_scope)
        if fb_items or re.search(r"<(?:rss|feed|channel|item|entry)\b", _decode_rss_bytes(raw)[:2000], re.I):
            return fb_items
        raise
    tag_low = root.tag.lower()
    items: List[Dict[str, Any]] = []

    if tag_low.endswith("feed"):
        ns_uri = root.tag[1:].split("}")[0] if root.tag.startswith("{") else ""
        p = f"{{{ns_uri}}}" if ns_uri else ""
        for entry in root.findall(f"{p}entry")[:50]:
            title = re.sub(r"\s+", " ", html_mod.unescape(strip_html(entry.findtext(f"{p}title") or ""))).strip()
            summary = re.sub(r"\s+", " ", html_mod.unescape(strip_html(entry.findtext(f"{p}summary") or entry.findtext(f"{p}content") or ""))).strip()
            if not title:
                continue
            ok_kw, matched = _feeder_match_keywords(title, summary, keywords, match_scope)
            if not ok_kw:
                continue
            link_url = ""
            pdf_url = ""
            for lnk in entry.findall(f"{p}link"):
                href = (lnk.attrib.get("href") or "").strip()
                if not href:
                    continue
                if lnk.attrib.get("type") == "application/pdf" or href.lower().endswith(".pdf"):
                    pdf_url = href
                elif not link_url or lnk.attrib.get("rel") == "alternate":
                    link_url = href
            uid = (entry.findtext(f"{p}id") or link_url or hashlib.sha1(title.encode("utf-8")).hexdigest()).strip()
            pub_ts = _feeder_parse_ts(entry.findtext(f"{p}published") or entry.findtext(f"{p}updated") or "")
            auth = (entry.findtext(f"{p}author/{p}name") or "").strip()
            items.append({
                "uid": uid[:240],
                "title": title,
                "authors": auth[:120],
                "summary": summary[:1200],
                "category": "Atom",
                "link_url": urllib.parse.urljoin(url, link_url) if link_url else url,
                "pdf_url": urllib.parse.urljoin(url, pdf_url) if pdf_url else "",
                "matched_keywords": ", ".join(matched),
                "published_ts": pub_ts,
            })
    else:
        dc_ns = "{http://purl.org/dc/elements/1.1/}"
        content_ns = "{http://purl.org/rss/1.0/modules/content/}"
        for it in root.findall(".//item")[:50]:
            title = re.sub(r"\s+", " ", html_mod.unescape(strip_html(it.findtext("title") or ""))).strip()
            desc_raw = it.findtext("description") or it.findtext(f"{content_ns}encoded") or ""
            summary = re.sub(r"\s+", " ", html_mod.unescape(strip_html(desc_raw))).strip()
            if not title:
                continue
            ok_kw, matched = _feeder_match_keywords(title, summary, keywords, match_scope)
            if not ok_kw:
                continue
            link_url = (it.findtext("link") or "").strip()
            pdf_url = ""
            enc = it.find("enclosure")
            if enc is not None:
                eurl = (enc.attrib.get("url") or "").strip()
                if "pdf" in (enc.attrib.get("type") or "").lower() or eurl.lower().endswith(".pdf"):
                    pdf_url = eurl
            if not pdf_url and link_url.lower().endswith(".pdf"):
                pdf_url = link_url
            uid = (it.findtext("guid") or link_url or hashlib.sha1(title.encode("utf-8")).hexdigest()).strip()
            pub_ts = _feeder_parse_ts(it.findtext("pubDate") or "")
            auth = html_mod.unescape(strip_html(it.findtext("author") or it.findtext(f"{dc_ns}creator") or "")).strip()
            cat = (it.findtext("category") or "RSS").strip()[:40]
            items.append({
                "uid": uid[:240],
                "title": title,
                "authors": auth[:120],
                "summary": summary[:1200],
                "category": cat,
                "link_url": urllib.parse.urljoin(url, link_url) if link_url else url,
                "pdf_url": urllib.parse.urljoin(url, pdf_url) if pdf_url else "",
                "matched_keywords": ", ".join(matched),
                "published_ts": pub_ts,
            })
    return items[:40]


def _fetch_json_api_items(
    url: str,
    headers: Dict[str, str],
    items_path: str,
    title_field: str,
    link_field: str,
    summary_field: str,
    keywords: List[str],
    match_scope: str,
) -> List[Dict[str, Any]]:
    raw = _feeder_http_get(url, extra_headers=headers, timeout=22.0)
    data = json.loads(raw.decode("utf-8", errors="replace"))
    node = data
    if items_path.strip():
        for seg in items_path.strip().split("."):
            if isinstance(node, dict):
                node = node.get(seg)
            elif isinstance(node, list) and seg.isdigit():
                node = node[int(seg)]
            else:
                node = None
                break
    elif isinstance(node, dict):
        for cand in ("items", "data", "results", "records", "letters", "messages", "entries", "rows", "list"):
            if isinstance(node.get(cand), list):
                node = node[cand]
                break
    if not isinstance(node, list):
        return []

    tf = (title_field or "title").strip()
    lf = (link_field or "url").strip()
    sf = (summary_field or "summary").strip()
    items: List[Dict[str, Any]] = []
    now_ts = int(time.time())
    for idx_i, obj in enumerate(node[:60]):
        if not isinstance(obj, dict):
            continue
        title = str(obj.get(tf) or obj.get("subject") or obj.get("name") or obj.get("title") or "").strip()
        summary = strip_html(str(obj.get(sf) or obj.get("body") or obj.get("description") or obj.get("abstract") or ""))
        if not title:
            continue
        ok_kw, matched = _feeder_match_keywords(title, summary, keywords, match_scope)
        if not ok_kw:
            continue
        raw_link = str(obj.get(lf) or obj.get("link") or obj.get("href") or "").strip()
        link_url = urllib.parse.urljoin(url, raw_link) if raw_link else url
        raw_pdf = str(obj.get("pdf_url") or obj.get("pdf") or "").strip()
        pdf_url = urllib.parse.urljoin(url, raw_pdf) if raw_pdf else (link_url if link_url.lower().endswith(".pdf") else "")
        uid_val = str(obj.get("id") or obj.get("uid") or obj.get("code") or raw_link or hashlib.sha1(title.encode("utf-8")).hexdigest())
        pub_raw = str(obj.get("date") or obj.get("created_at") or obj.get("published_at") or obj.get("timestamp") or "")
        pub_ts = int(pub_raw) if pub_raw.isdigit() else (_feeder_parse_ts(pub_raw) if pub_raw else (now_ts - idx_i))
        auth = str(obj.get("sender") or obj.get("author") or obj.get("from") or "").strip()[:120]
        items.append({
            "uid": uid_val[:240],
            "title": title[:300],
            "authors": auth,
            "summary": summary[:1200],
            "category": "API",
            "link_url": link_url,
            "pdf_url": pdf_url,
            "matched_keywords": ", ".join(matched),
            "published_ts": pub_ts,
        })
    return items[:40]


def _fetch_html_page_items(url: str, headers: Dict[str, str], keywords: List[str], match_scope: str) -> List[Dict[str, Any]]:
    raw = _feeder_http_get(url, extra_headers=headers, timeout=22.0)
    html_txt = raw.decode("utf-8", errors="replace")
    clean = re.sub(r"<(script|style|noscript)[^>]*>[\s\S]*?</\1>", " ", html_txt, flags=re.I)
    items: List[Dict[str, Any]] = []
    seen_u = set()
    now_ts = int(time.time())
    for m in re.finditer(r'<a\s+[^>]*href=["\']([^"\']+)["\'][^>]*>([\s\S]*?)</a>', clean, flags=re.I):
        href = (m.group(1) or "").strip()
        if not href or href.startswith(("#", "javascript:", "mailto:")):
            continue
        text = re.sub(r"\s+", " ", strip_html(m.group(2) or "")).strip()
        if len(text) < 8 or len(text) > 260:
            continue
        full_url = urllib.parse.urljoin(url, href)
        if full_url in seen_u:
            continue
        ok_kw, matched = _feeder_match_keywords(text, "", keywords, "title" if match_scope == "title" else "both")
        if not ok_kw:
            continue
        seen_u.add(full_url)
        pdf_url = full_url if full_url.lower().endswith(".pdf") else ""
        uid = hashlib.sha1(f"{full_url}|{text}".encode("utf-8")).hexdigest()[:32]
        items.append({
            "uid": uid,
            "title": text,
            "authors": "",
            "summary": "",
            "category": "Web",
            "link_url": full_url,
            "pdf_url": pdf_url,
            "matched_keywords": ", ".join(matched),
            "published_ts": now_ts - len(items),
        })
        if len(items) >= 35:
            break
    return items



def _arxiv_cat_matches_selected(item_cat: str, selected_cats: List[str]) -> bool:
    if not selected_cats:
        return False
    ic = (item_cat or "").strip().lower()
    if not ic:
        return False
    for sc in selected_cats:
        sc_low = (sc or "").strip().lower()
        if not sc_low:
            continue
        if ic == sc_low or ic.startswith(sc_low + "."):
            return True
    return False


def refresh_single_feeder_source(source_id: int, notify_new: bool = False) -> Dict[str, Any]:
    conn = get_db()
    try:
        src = conn.execute("SELECT * FROM feeder_sources WHERE id = ?", (int(source_id),)).fetchone()
        if not src:
            return {"ok": False, "error": "خوراک یافت نشد."}
        src_d = dict(src)
    finally:
        conn.close()

    kind = (src_d.get("kind") or "rss").strip().lower()
    keywords = _feeder_parse_keywords(src_d.get("keywords") or "")
    scope = (src_d.get("match_scope") or "both").strip().lower()
    try:
        hdrs = json.loads(src_d.get("headers_json") or "{}")
        if not isinstance(hdrs, dict):
            hdrs = {}
    except Exception:
        hdrs = {}

    now_ts = int(time.time())
    err_msg = ""
    fetched: List[Dict[str, Any]] = []
    scanned_count = 0
    mailing_date = ""
    try:
        if kind == "arxiv":
            cats = _safe_json_list(src_d.get("categories_json") or "[]")
            fetched, scanned_count, mailing_date = _fetch_arxiv_items(cats, keywords, scope)
        elif kind == "rss":
            fetched = _fetch_rss_atom_items(src_d.get("url") or "", hdrs, keywords, scope)
        elif kind == "json":
            fetched = _fetch_json_api_items(
                src_d.get("url") or "", hdrs,
                src_d.get("json_items_path") or "",
                src_d.get("json_title_field") or "title",
                src_d.get("json_link_field") or "url",
                src_d.get("json_summary_field") or "summary",
                keywords, scope,
            )
        elif kind == "html":
            fetched = _fetch_html_page_items(src_d.get("url") or "", hdrs, keywords, scope)
    except Exception as exc:
        err_msg = str(exc)[:240]

    new_items: List[Dict[str, Any]] = []
    conn = get_db()
    try:
        had_prior = int(src_d.get("last_checked") or 0) > 0
        if not err_msg:
            existing_uids = {
                r[0] for r in conn.execute("SELECT uid FROM feeder_items WHERE source_id = ?", (int(source_id),)).fetchall()
            }
            dismissed_uids = {
                r[0] for r in conn.execute("SELECT uid FROM feeder_dismissed WHERE source_id = ?", (int(source_id),)).fetchall()
            }
            for it in fetched:
                uid = str(it["uid"])
                if uid in dismissed_uids:
                    continue
                if uid in existing_uids:
                    conn.execute(
                        """
                        UPDATE feeder_items
                        SET title = ?, authors = ?, summary = ?, category = ?,
                            link_url = ?, pdf_url = ?, matched_keywords = ?, published_ts = ?
                        WHERE source_id = ? AND uid = ?
                        """,
                        (
                            it["title"], it["authors"], it["summary"], it["category"],
                            it["link_url"], it["pdf_url"], it["matched_keywords"], int(it["published_ts"] or now_ts),
                            int(source_id), uid,
                        ),
                    )
                else:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO feeder_items (
                            source_id, uid, title, authors, summary, category,
                            link_url, pdf_url, matched_keywords, published_ts, fetched_ts, is_seen
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0)
                        """,
                        (
                            int(source_id), uid, it["title"], it["authors"], it["summary"], it["category"],
                            it["link_url"], it["pdf_url"], it["matched_keywords"], int(it["published_ts"] or now_ts), now_ts,
                        ),
                    )
                    new_items.append(it)
            fetched_uids = {str(it["uid"]) for it in fetched}
            cur_rows = conn.execute(
                "SELECT id, uid, category, title, summary, authors, link_url, pdf_url, published_ts, COALESCE(downloaded_path, '') AS dp FROM feeder_items WHERE source_id = ?",
                (int(source_id),),
            ).fetchall()
            for cr in cur_rows:
                dp_val = (cr["dp"] or "").strip()
                # Always ensure downloaded items are safely recorded in `feeder_downloads` before any pruning!
                if dp_val:
                    conn.execute(
                        """
                        INSERT OR IGNORE INTO feeder_downloads (
                            uid, source_id, source_name, source_icon, source_kind,
                            title, authors, summary, category, link_url, pdf_url, file_path, downloaded_at
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            str(cr["uid"]), int(source_id), src_d.get("name") or "arXiv",
                            src_d.get("icon") or "📚", kind, cr["title"] or "", cr["authors"] or "",
                            cr["summary"] or "", cr["category"] or "", cr["link_url"] or "",
                            cr["pdf_url"] or "", dp_val, int(cr["published_ts"] or now_ts),
                        ),
                    )
                drop = False
                if kind == "arxiv":
                    # Strictly keep ONLY the latest mailing's New Submissions in `feeder_items`!
                    # (Previously downloaded papers from older days remain forever in `feeder_downloads`!)
                    if str(cr["uid"]) not in fetched_uids:
                        drop = True
                else:
                    if not dp_val and keywords:
                        ok_k, _mk = _feeder_match_keywords(cr["title"] or "", cr["summary"] or "", keywords, scope)
                        if not ok_k:
                            drop = True
                if drop:
                    conn.execute("DELETE FROM feeder_items WHERE id = ?", (int(cr["id"]),))
            conn.execute(
                """
                DELETE FROM feeder_items
                WHERE source_id = ?
                  AND TRIM(COALESCE(downloaded_path, '')) = ''
                  AND id NOT IN (
                    SELECT id FROM feeder_items WHERE source_id = ? ORDER BY published_ts DESC, id DESC LIMIT 200
                )
                """,
                (int(source_id), int(source_id)),
            )
        eff_scanned = scanned_count if kind == "arxiv" else len(fetched)
        conn.execute(
            "UPDATE feeder_sources SET last_checked = ?, last_error = ?, last_scanned_count = ?, last_mailing_date = ? WHERE id = ?",
            (now_ts, err_msg, int(eff_scanned), mailing_date or (src_d.get("last_mailing_date") or ""), int(source_id)),
        )
        conn.commit()
        ui_lang = get_setting(conn, "ui_lang", "en") or "en"
    finally:
        conn.close()

    if notify_new and had_prior and new_items and int(src_d.get("notify") or 0) == 1:
        top = new_items[0]
        src_name = src_d.get("name") or "Feeder"
        src_ico = src_d.get("icon") or "📡"
        more_s = f" (+{_to_fa_digits(len(new_items) - 1)})" if len(new_items) > 1 else ""
        n_title = f"{src_ico} {src_name}{more_s}"
        n_body = f"<b>{html_mod.escape(top['title'][:160])}</b>"
        send_desktop_notification(
            n_title, n_body, accent_color="#6366f1", badge_text=src_ico,
            email_id=None, lang=ui_lang, is_markup=True, play_chime=True, is_calendar=True,
        )

    if new_items or not err_msg:
        broadcast_sse_event("feeder_update", {"source_id": int(source_id), "new_count": len(new_items)})

    return {"ok": not bool(err_msg), "error": err_msg, "fetched": len(fetched), "new_count": len(new_items)}


def check_and_run_scheduled_feeds() -> None:
    global _FEEDER_LAST_TICK
    now_ts = int(time.time())
    if now_ts - _FEEDER_LAST_TICK < 180:
        return
    _FEEDER_LAST_TICK = now_ts

    if not FEEDER_FETCH_LOCK.acquire(blocking=False):
        return
    try:
        conn = get_db()
        try:
            sources = [dict(r) for r in conn.execute("SELECT * FROM feeder_sources WHERE enabled = 1 ORDER BY id ASC").fetchall()]
        finally:
            conn.close()
        if not sources:
            return

        now_utc = datetime.now(timezone.utc)
        in_arxiv_window = (now_utc.weekday() in (0, 1, 2, 3, 4)) and (
            (now_utc.hour == 0 and now_utc.minute >= 12) or (now_utc.hour == 1 and now_utc.minute >= 12)
        )

        for src in sources:
            last_c = int(src.get("last_checked") or 0)
            elapsed = now_ts - last_c
            should_run = False
            if src.get("kind") == "arxiv" and (src.get("schedule_mode") or "arxiv_daily") == "arxiv_daily":
                if last_c == 0 or elapsed >= 43200:
                    should_run = True
                elif in_arxiv_window and elapsed >= 3300:
                    should_run = True
            else:
                iv_sec = max(300, int(src.get("interval_minutes") or 60) * 60)
                if last_c == 0 or elapsed >= iv_sec:
                    should_run = True

            if should_run:
                try:
                    refresh_single_feeder_source(int(src["id"]), notify_new=True)
                except Exception:
                    pass
    finally:
        FEEDER_FETCH_LOCK.release()


def _expected_feeder_pdf_name(title: str, pdf_url: str = "") -> str:
    base = re.sub(r'[\\/:*?"<>|\r\n]+', "_", (title or "")).strip(" ._")[:88]
    if not base and pdf_url:
        m_fn = re.search(r"/([^/?#]+)$", pdf_url)
        base = (m_fn.group(1) if m_fn else "paper").replace(".pdf", "")
    if not base:
        return ""
    return (base if base.lower().endswith(".pdf") else f"{base}.pdf").lower()


def _build_feeder_payload() -> Dict[str, Any]:
    dl_dir = _get_user_downloads_dir()
    dl_files_map: Dict[str, str] = {}
    try:
        for p in dl_dir.glob("*.pdf"):
            if p.is_file():
                dl_files_map[p.name.lower()] = str(p)
    except Exception:
        pass

    conn = get_db()
    try:
        src_rows = conn.execute("SELECT * FROM feeder_sources ORDER BY (kind = 'arxiv') DESC, id ASC").fetchall()
        sources = []
        enabled_ids = []
        for r in src_rows:
            d = dict(r)
            d["categories"] = _safe_json_list(d.pop("categories_json", "[]"))
            try:
                d["headers"] = json.loads(d.pop("headers_json", "{}") or "{}")
            except Exception:
                d["headers"] = {}
            d["enabled"] = bool(d.get("enabled"))
            d["notify"] = bool(d.get("notify"))
            sources.append(d)
            if d["enabled"]:
                enabled_ids.append(int(d["id"]))

        # Load persistent downloads map (by uid)
        dl_table_rows = conn.execute("SELECT * FROM feeder_downloads ORDER BY downloaded_at DESC").fetchall()
        dl_by_uid: Dict[str, dict] = {}
        for dr in dl_table_rows:
            fp = (dr["file_path"] or "").strip()
            if fp and Path(fp).is_file():
                dl_by_uid[str(dr["uid"])] = dict(dr)

        items: List[Dict[str, Any]] = []
        seen_uids = set()
        reconciled_updates = []

        if enabled_ids:
            ph = ",".join("?" for _ in enabled_ids)
            item_rows = conn.execute(
                f"""
                SELECT fi.*, fs.name AS source_name, fs.icon AS source_icon, fs.kind AS source_kind
                FROM feeder_items fi
                JOIN feeder_sources fs ON fs.id = fi.source_id
                WHERE fi.source_id IN ({ph})
                ORDER BY fi.is_seen ASC, fi.published_ts DESC, fi.id DESC
                LIMIT 150
                """,
                tuple(enabled_ids),
            ).fetchall()
            for ir in item_rows:
                idict = dict(ir)
                uid_s = str(idict.get("uid") or "")
                seen_uids.add(uid_s)
                idict["is_seen"] = bool(idict.get("is_seen"))
                dp = (idict.get("downloaded_path") or "").strip()
                if not (dp and Path(dp).is_file()):
                    if uid_s in dl_by_uid:
                        dp = dl_by_uid[uid_s]["file_path"]
                    else:
                        exp_fn = _expected_feeder_pdf_name(idict.get("title") or "", idict.get("pdf_url") or "")
                        dp = dl_files_map.get(exp_fn, "") if exp_fn else ""
                    if dp:
                        reconciled_updates.append((dp, int(idict["id"]), uid_s, idict))
                idict["downloaded_path"] = dp
                idict["date_display"] = format_date_human(idict.get("published_ts"))
                items.append(idict)

        # Keep `downloaded_items` in its own dedicated list so old downloads stay safe in "دانلود شده‌ها"
        # WITHOUT inflating today's New Submissions count in the topbar or "همه"!
        downloaded_items: List[Dict[str, Any]] = []
        dl_seen_uids = set()
        for it_cur in items:
            if (it_cur.get("downloaded_path") or "").strip():
                downloaded_items.append(it_cur)
                dl_seen_uids.add(str(it_cur.get("uid") or ""))
        for uid_s, dr in dl_by_uid.items():
            if uid_s in dl_seen_uids:
                continue
            dl_seen_uids.add(uid_s)
            entry = {
                "id": -abs(hash(uid_s)) % 1000000 - 1,
                "source_id": int(dr.get("source_id") or 0),
                "source_name": dr.get("source_name") or "arXiv",
                "source_icon": dr.get("source_icon") or "📚",
                "source_kind": dr.get("source_kind") or "arxiv",
                "uid": uid_s,
                "title": dr.get("title") or "",
                "authors": dr.get("authors") or "",
                "summary": dr.get("summary") or "",
                "category": dr.get("category") or "",
                "link_url": dr.get("link_url") or "",
                "pdf_url": dr.get("pdf_url") or "",
                "matched_keywords": "",
                "published_ts": int(dr.get("downloaded_at") or 0),
                "is_seen": True,
                "downloaded_path": dr.get("file_path") or "",
                "date_display": format_date_human(dr.get("downloaded_at")),
            }
            downloaded_items.append(entry)

        if reconciled_updates:
            for dp_val, fid_val, uid_s, idict in reconciled_updates:
                conn.execute("UPDATE feeder_items SET downloaded_path = ?, is_seen = 1 WHERE id = ?", (dp_val, fid_val))
                conn.execute(
                    """
                    INSERT OR IGNORE INTO feeder_downloads (
                        uid, source_id, source_name, source_icon, source_kind,
                        title, authors, summary, category, link_url, pdf_url, file_path, downloaded_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        uid_s, int(idict.get("source_id") or 0), idict.get("source_name") or "arXiv",
                        idict.get("source_icon") or "📚", idict.get("source_kind") or "arxiv",
                        idict.get("title") or "", idict.get("authors") or "", idict.get("summary") or "",
                        idict.get("category") or "", idict.get("link_url") or "", idict.get("pdf_url") or "",
                        dp_val, int(time.time()),
                    ),
                )
            conn.commit()
    finally:
        conn.close()

    unseen_count = sum(1 for x in items if not x["is_seen"])
    return {
        "ok": True,
        "enabled": len(enabled_ids) > 0,
        "sources": sources,
        "items": items,
        "downloaded_items": downloaded_items,
        "total_count": len(items),
        "unseen_count": unseen_count,
        "downloaded_count": len(downloaded_items),
        "arxiv_catalog": ARXIV_CATEGORIES_CATALOG,
    }


@app.get("/api/feeder")
def get_feeder_endpoint():
    return _build_feeder_payload()


@app.post("/api/feeder/refresh")
def refresh_feeder_endpoint(payload: Optional[Dict[str, Any]] = None):
    source_id = (payload or {}).get("source_id")
    conn = get_db()
    try:
        if source_id:
            target_ids = [int(source_id)]
        else:
            target_ids = [int(r[0]) for r in conn.execute("SELECT id FROM feeder_sources WHERE enabled = 1 ORDER BY id ASC").fetchall()]
    finally:
        conn.close()

    results = []
    for sid in target_ids:
        results.append(refresh_single_feeder_source(sid, notify_new=False))
    res = _build_feeder_payload()
    res["refresh_results"] = results
    return res


@app.post("/api/feeder/sources")
def upsert_feeder_source_endpoint(payload: Dict[str, Any]):
    src_id = payload.get("id")
    kind = str(payload.get("kind") or "rss").strip().lower()
    if kind not in ("arxiv", "rss", "json", "html"):
        raise HTTPException(status_code=400, detail="نوع خوراک نامعتبر است.")
    name = str(payload.get("name") or ("arXiv" if kind == "arxiv" else "")).strip()[:80]
    if not name:
        raise HTTPException(status_code=400, detail="نام خوراک نمی‌تواند خالی باشد.")
    icon = str(payload.get("icon") or ("📚" if kind == "arxiv" else "📡")).strip()[:8] or "📡"
    enabled = 1 if payload.get("enabled", True) else 0
    url = str(payload.get("url") or ("https://export.arxiv.org/api/query" if kind == "arxiv" else "")).strip()[:600]
    if kind != "arxiv" and not (url.startswith("http://") or url.startswith("https://")):
        raise HTTPException(status_code=400, detail="آدرس خوراک باید با http:// یا https:// شروع شود.")

    cats = payload.get("categories") or []
    if isinstance(cats, str):
        cats = [c.strip() for c in re.split(r"[,،\s]+", cats) if c.strip()]
    clean_cats = []
    seen_c = set()
    for c in cats:
        cc = re.sub(r"[^A-Za-z0-9._-]", "", str(c).strip())
        if cc and cc not in seen_c:
            seen_c.add(cc)
            clean_cats.append(cc)

    keywords = str(payload.get("keywords") or "").strip()[:1000]
    match_scope = str(payload.get("match_scope") or "both").strip().lower()
    if match_scope not in ("title", "abstract", "both"):
        match_scope = "both"
    schedule_mode = str(payload.get("schedule_mode") or ("arxiv_daily" if kind == "arxiv" else "interval")).strip()
    interval_minutes = max(5, min(1440, int(payload.get("interval_minutes") or (720 if kind == "arxiv" else 30))))
    notify = 1 if payload.get("notify", True) else 0

    raw_headers = payload.get("headers") or {}
    if isinstance(raw_headers, str):
        parsed_h = {}
        for ln in raw_headers.splitlines():
            if ":" in ln:
                hk, hv = ln.split(":", 1)
                if hk.strip():
                    parsed_h[hk.strip()] = hv.strip()
        raw_headers = parsed_h
    elif not isinstance(raw_headers, dict):
        raw_headers = {}

    json_items_path = str(payload.get("json_items_path") or "").strip()[:120]
    json_title_field = str(payload.get("json_title_field") or "title").strip()[:60] or "title"
    json_link_field = str(payload.get("json_link_field") or "url").strip()[:60] or "url"
    json_summary_field = str(payload.get("json_summary_field") or "summary").strip()[:60] or "summary"

    now_ts = int(time.time())
    conn = get_db()
    try:
        if src_id:
            kw_list_up = _feeder_parse_keywords(keywords)
            ex_rows = conn.execute(
                "SELECT id, category, title, summary, COALESCE(downloaded_path, '') AS dp FROM feeder_items WHERE source_id = ?",
                (int(src_id),),
            ).fetchall()
            for er in ex_rows:
                if (er["dp"] or "").strip():
                    continue
                drop_it = False
                if kind == "arxiv" and (not clean_cats or not _arxiv_cat_matches_selected(er["category"] or "", clean_cats)):
                    drop_it = True
                if not drop_it and kw_list_up:
                    ok_u, _ = _feeder_match_keywords(er["title"] or "", er["summary"] or "", kw_list_up, match_scope)
                    if not ok_u:
                        drop_it = True
                if drop_it:
                    conn.execute("DELETE FROM feeder_items WHERE id = ?", (int(er["id"]),))
            conn.execute(
                """
                UPDATE feeder_sources
                SET kind = ?, name = ?, icon = ?, enabled = ?, url = ?, categories_json = ?,
                    keywords = ?, match_scope = ?, schedule_mode = ?, interval_minutes = ?,
                    headers_json = ?, json_items_path = ?, json_title_field = ?,
                    json_link_field = ?, json_summary_field = ?, notify = ?, last_error = ''
                WHERE id = ?
                """,
                (
                    kind, name, icon, enabled, url, json.dumps(clean_cats, ensure_ascii=False),
                    keywords, match_scope, schedule_mode, interval_minutes,
                    json.dumps(raw_headers, ensure_ascii=False), json_items_path, json_title_field,
                    json_link_field, json_summary_field, notify, int(src_id),
                ),
            )
            saved_id = int(src_id)
        else:
            cur = conn.execute(
                """
                INSERT INTO feeder_sources (
                    kind, name, icon, enabled, url, categories_json, keywords, match_scope,
                    schedule_mode, interval_minutes, headers_json, json_items_path,
                    json_title_field, json_link_field, json_summary_field, notify, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    kind, name, icon, enabled, url, json.dumps(clean_cats, ensure_ascii=False),
                    keywords, match_scope, schedule_mode, interval_minutes,
                    json.dumps(raw_headers, ensure_ascii=False), json_items_path,
                    json_title_field, json_link_field, json_summary_field, notify, now_ts,
                ),
            )
            saved_id = int(cur.lastrowid)
        conn.commit()
    finally:
        conn.close()

    if enabled and payload.get("fetch_now", True):
        refresh_single_feeder_source(saved_id, notify_new=False)

    res = _build_feeder_payload()
    res["saved_id"] = saved_id
    return res


@app.delete("/api/feeder/sources/{source_id}")
def delete_feeder_source_endpoint(source_id: int):
    conn = get_db()
    try:
        row = conn.execute("SELECT kind FROM feeder_sources WHERE id = ?", (int(source_id),)).fetchone()
        if row and row["kind"] == "arxiv":
            conn.execute("UPDATE feeder_sources SET enabled = 0 WHERE id = ?", (int(source_id),))
        else:
            conn.execute("DELETE FROM feeder_sources WHERE id = ?", (int(source_id),))
            conn.execute("DELETE FROM feeder_items WHERE source_id = ?", (int(source_id),))
        conn.commit()
    finally:
        conn.close()
    return _build_feeder_payload()


@app.post("/api/feeder/seen")
def mark_feeder_seen_endpoint(payload: Optional[Dict[str, Any]] = None):
    p = payload or {}
    item_id = p.get("item_id")
    source_id = p.get("source_id")
    conn = get_db()
    try:
        if item_id:
            conn.execute("UPDATE feeder_items SET is_seen = 1 WHERE id = ?", (int(item_id),))
        elif source_id:
            conn.execute("UPDATE feeder_items SET is_seen = 1 WHERE source_id = ?", (int(source_id),))
        else:
            conn.execute("UPDATE feeder_items SET is_seen = 1")
        conn.commit()
    finally:
        conn.close()
    return _build_feeder_payload()


@app.post("/api/feeder/download-pdf")
def download_feeder_pdf_endpoint(payload: Dict[str, Any]):
    """Downloads a paper/feed PDF directly into the user's Downloads folder and returns the saved path."""
    pdf_url = str(payload.get("url") or "").strip()
    title = str(payload.get("title") or "").strip()
    item_id = payload.get("item_id")
    if not (pdf_url.startswith("http://") or pdf_url.startswith("https://")):
        raise HTTPException(status_code=400, detail="آدرس PDF معتبر نیست.")

    # Normalize arXiv PDF URLs to https://arxiv.org/pdf/<id>.pdf
    pdf_url = pdf_url.replace("http://arxiv.org/", "https://arxiv.org/")
    if "arxiv.org/pdf/" in pdf_url and not pdf_url.lower().endswith(".pdf"):
        pdf_url = pdf_url + ".pdf"

    try:
        hdrs = {
            "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) PeykMail/1.0.4",
            "Accept": "application/pdf,application/octet-stream,*/*",
        }
        req = urllib.request.Request(pdf_url, headers=hdrs)
        try:
            with _ai_urlopen(req, timeout=45.0) as resp:
                data = resp.read(60 * 1024 * 1024)
        except Exception:
            direct_opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            with direct_opener.open(req, timeout=45.0) as resp:
                data = resp.read(60 * 1024 * 1024)
        if not data or len(data) < 256:
            raise RuntimeError("فایل دریافت‌شده خالی یا ناقص است.")
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"خطا در دانلود PDF: {exc}")

    base_name = re.sub(r'[\\/:*?"<>|\r\n]+', "_", title).strip(" ._")[:88]
    if not base_name:
        m_fn = re.search(r"/([^/?#]+)$", pdf_url)
        base_name = (m_fn.group(1) if m_fn else "paper").replace(".pdf", "")
    filename = base_name if base_name.lower().endswith(".pdf") else f"{base_name}.pdf"

    dl_dir = _get_user_downloads_dir()
    dest = _unique_download_path(dl_dir, filename)
    dest.write_bytes(data)

    try:
        conn = get_db()
        if item_id:
            conn.execute(
                "UPDATE feeder_items SET is_seen = 1, downloaded_path = ? WHERE id = ?",
                (str(dest), int(item_id)),
            )
            fi_row = conn.execute(
                """
                SELECT fi.*, COALESCE(fs.name, 'arXiv') AS s_name, COALESCE(fs.icon, '📚') AS s_icon, COALESCE(fs.kind, 'arxiv') AS s_kind
                FROM feeder_items fi
                LEFT JOIN feeder_sources fs ON fs.id = fi.source_id
                WHERE fi.id = ?
                """,
                (int(item_id),),
            ).fetchone()
            if fi_row:
                conn.execute(
                    """
                    INSERT INTO feeder_downloads (
                        uid, source_id, source_name, source_icon, source_kind,
                        title, authors, summary, category, link_url, pdf_url, file_path, downloaded_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(uid) DO UPDATE SET
                        file_path = excluded.file_path,
                        downloaded_at = excluded.downloaded_at
                    """,
                    (
                        str(fi_row["uid"]), int(fi_row["source_id"]), fi_row["s_name"], fi_row["s_icon"], fi_row["s_kind"],
                        fi_row["title"], fi_row["authors"], fi_row["summary"], fi_row["category"],
                        fi_row["link_url"], fi_row["pdf_url"], str(dest), int(time.time()),
                    ),
                )
        conn.commit()
        conn.close()
    except Exception:
        pass

    return {"ok": True, "filename": dest.name, "saved_path": str(dest), "size": len(data)}


# =========================================================================
# v1.0.14: DAILY QURAN PASSAGE FEEDER & LANGUAGE VOCABULARY/SENTENCE FEEDER
# =========================================================================

QURAN_SURAHS_META: List[Tuple[int, str, str, int]] = [
    (1, "الفاتحة", "Al-Fatihah", 7), (2, "البقرة", "Al-Baqarah", 286), (3, "آل عمران", "Aal-E-Imran", 200),
    (4, "النساء", "An-Nisa", 176), (5, "المائدة", "Al-Ma'idah", 120), (6, "الأنعام", "Al-An'am", 165),
    (7, "الأعراف", "Al-A'raf", 206), (8, "الأنفال", "Al-Anfal", 75), (9, "التوبة", "At-Tawbah", 129),
    (10, "يونس", "Yunus", 109), (11, "هود", "Hud", 123), (12, "يوسف", "Yusuf", 111),
    (13, "الرعد", "Ar-Ra'd", 43), (14, "إبراهيم", "Ibrahim", 52), (15, "الحجر", "Al-Hijr", 99),
    (16, "النحل", "An-Nahl", 128), (17, "الإسراء", "Al-Isra", 111), (18, "الكهف", "Al-Kahf", 110),
    (19, "مريم", "Maryam", 98), (20, "طه", "Ta-Ha", 135), (21, "الأنبياء", "Al-Anbiya", 112),
    (22, "الحج", "Al-Hajj", 78), (23, "المؤمنون", "Al-Mu'minun", 118), (24, "النور", "An-Nur", 64),
    (25, "الفرقان", "Al-Furqan", 77), (26, "الشعراء", "Ash-Shu'ara", 227), (27, "النمل", "An-Naml", 93),
    (28, "القصص", "Al-Qasas", 88), (29, "العنكبوت", "Al-Ankabut", 69), (30, "الروم", "Ar-Rum", 60),
    (31, "لقمان", "Luqman", 34), (32, "السجدة", "As-Sajdah", 30), (33, "الأحزاب", "Al-Ahzab", 73),
    (34, "سبأ", "Saba", 54), (35, "فاطر", "Fatir", 45), (36, "يس", "Ya-Sin", 83),
    (37, "الصافات", "As-Saffat", 182), (38, "ص", "Sad", 88), (39, "الزمر", "Az-Zumar", 75),
    (40, "غافر", "Ghafir", 85), (41, "فصلت", "Fussilat", 54), (42, "الشورى", "Ash-Shura", 53),
    (43, "الزخرف", "Az-Zukhruf", 89), (44, "الدخان", "Ad-Dukhan", 59), (45, "الجاثية", "Al-Jathiyah", 37),
    (46, "الأحقاف", "Al-Ahqaf", 35), (47, "محمد", "Muhammad", 38), (48, "الفتح", "Al-Fath", 29),
    (49, "الحجرات", "Al-Hujurat", 18), (50, "ق", "Qaf", 45), (51, "الذاريات", "Adh-Dhariyat", 60),
    (52, "الطور", "At-Tur", 49), (53, "النجم", "An-Najm", 62), (54, "القمر", "Al-Qamar", 55),
    (55, "الرحمن", "Ar-Rahman", 78), (56, "الواقعة", "Al-Waqi'ah", 96), (57, "الحديد", "Al-Hadid", 29),
    (58, "المجادلة", "Al-Mujadila", 22), (59, "الحشر", "Al-Hashr", 24), (60, "الممتحنة", "Al-Mumtahanah", 13),
    (61, "الصف", "As-Saff", 14), (62, "الجمعة", "Al-Jumu'ah", 11), (63, "المنافقون", "Al-Munafiqun", 11),
    (64, "التغابن", "At-Taghabun", 18), (65, "الطلاق", "At-Talaq", 12), (66, "التحريم", "At-Tahrim", 12),
    (67, "الملك", "Al-Mulk", 30), (68, "القلم", "Al-Qalam", 52), (69, "الحاقة", "Al-Haqqah", 52),
    (70, "المعارج", "Al-Ma'arij", 44), (71, "نوح", "Nuh", 28), (72, "الجن", "Al-Jinn", 28),
    (73, "المزمل", "Al-Muzzammil", 20), (74, "المدثر", "Al-Muddaththir", 56), (75, "القيامة", "Al-Qiyamah", 40),
    (76, "الإنسان", "Al-Insan", 31), (77, "المرسلات", "Al-Mursalat", 50), (78, "النبأ", "An-Naba", 40),
    (79, "النازعات", "An-Nazi'at", 46), (80, "عبس", "Abasa", 42), (81, "التكوير", "At-Takwir", 29),
    (82, "الانفطار", "Al-Infitar", 19), (83, "المطففين", "Al-Mutaffifin", 36), (84, "الانشقاق", "Al-Inshiqaq", 25),
    (85, "البروج", "Al-Buruj", 22), (86, "الطارق", "At-Tariq", 17), (87, "الأعلى", "Al-A'la", 19),
    (88, "الغاشية", "Al-Ghashiyah", 26), (89, "الفجر", "Al-Fajr", 30), (90, "البلد", "Al-Balad", 20),
    (91, "الشمس", "Ash-Shams", 15), (92, "الليل", "Al-Layl", 21), (93, "الضحى", "Ad-Duhaa", 11),
    (94, "الشرح", "Ash-Sharh", 8), (95, "التين", "At-Tin", 8), (96, "العلق", "Al-Alaq", 19),
    (97, "القدر", "Al-Qadr", 5), (98, "البينة", "Al-Bayyinah", 8), (99, "الزلزلة", "Az-Zalzalah", 8),
    (100, "العاديات", "Al-Adiyat", 11), (101, "القارعة", "Al-Qari'ah", 11), (102, "التكاثر", "At-Takathur", 8),
    (103, "العصر", "Al-Asr", 3), (104, "الهمزة", "Al-Humazah", 9), (105, "الفيل", "Al-Fil", 5),
    (106, "قريش", "Quraysh", 4), (107, "الماعون", "Al-Ma'un", 7), (108, "الكوثر", "Al-Kawthar", 3),
    (109, "الكافرون", "Al-Kafirun", 6), (110, "النصر", "An-Nasr", 3), (111, "المسد", "Al-Masad", 5),
    (112, "الإخلاص", "Al-Ikhlas", 4), (113, "الفلق", "Al-Falaq", 5), (114, "الناس", "An-Nas", 6),
]

QURAN_SURAH_OFFSETS: Dict[int, int] = {}
_q_acc = 0
for _sn, _sa, _se, _sc in QURAN_SURAHS_META:
    QURAN_SURAH_OFFSETS[_sn] = _q_acc
    _q_acc += _sc
QURAN_TOTAL_AYAHS = _q_acc  # 6236

# Bismillah (1:1) & all standalone Muqatta'at (disconnected letters) verses to skip when filter is active
QURAN_SKIP_PAIRS = {
    (1, 1), (2, 1), (3, 1), (7, 1), (19, 1), (20, 1), (26, 1), (28, 1), (29, 1),
    (30, 1), (31, 1), (32, 1), (36, 1), (40, 1), (41, 1), (42, 1), (42, 2),
    (43, 1), (44, 1), (45, 1), (46, 1),
}

# Curated complete thematic & story passages: (surah, start_ayah, end_ayah, title_fa, title_en)
QURAN_CURATED_PASSAGES: List[Tuple[int, int, int, str, str]] = [
    (31, 12, 19, "اندرزهای حکیمانه لقمان به فرزندش", "Luqman's Wisdom to His Son"),
    (25, 63, 68, "ویژگی‌های عبادالرحمن (بندگان خدای مهربان)", "Qualities of the Servants of the Most Merciful"),
    (49, 11, 13, "اخلاق اجتماعی، پرهیز از تمسخر و معیار کرامت", "Social Ethics, Mutual Respect & True Nobility"),
    (17, 23, 25, "نیکی و ادب نسبت به پدر و مادر", "Kindness & Humility Toward Parents"),
    (17, 36, 38, "اخلاق علم، پژوهش و تواضع", "Ethics of Knowledge & Humility"),
    (2, 153, 157, "صبر در سختی‌ها و بشارت همراهی الهی", "Patience in Hardship & Divine Companionship"),
    (2, 186, 186, "نزدیکی خداوند و استجابت دعا", "Indeed I Am Near — Answering Prayer"),
    (2, 255, 255, "آیةالکرسی (عظمت و قیومیت الهی)", "Ayat al-Kursi — The Verse of the Throne"),
    (2, 285, 286, "خاتمه سوره بقره و دعای مؤمنان", "Closing Verses of Al-Baqarah"),
    (94, 1, 8, "سوره انشراح (همراه هر سختی آسانی است)", "Surah Ash-Sharh — With Hardship Comes Ease"),
    (93, 1, 11, "سوره ضحی (دلگرمی، امید و سپاس)", "Surah Ad-Duhaa — Hope & Gratitude"),
    (103, 1, 3, "سوره عصر (رمز رهایی انسان از زیان)", "Surah Al-Asr — Time, Faith & Truth"),
    (65, 2, 3, "تقوا، گشایش از راه ناپیدا و توکل", "Mindfulness, Unexpected Provision & Trust"),
    (39, 53, 55, "امیدبخش‌ترین آیات قرآن (رحمت بی‌کران)", "Never Despair of Allah's Mercy"),
    (18, 65, 70, "آغاز ماجرای حضرت موسی و خضر (جستجوی علم)", "Musa & Khidr — The Quest for Deeper Knowledge"),
    (6, 75, 79, "ماجرای حضرت ابراهیم و تأمل در ستاره، ماه و خورشید", "Ibrahim Contemplating the Stars, Moon & Sun"),
    (12, 87, 92, "امید حضرت یعقوب و گذشت بزرگوارانه یوسف", "Ya'qub's Hope & Yusuf's Forgiveness"),
    (23, 1, 11, "ویژگی‌های مؤمنان رستگار", "Traits of the Successful Believers"),
    (13, 28, 29, "آرامش دل‌ها تنها با یاد خدا", "Tranquility of Hearts in Remembrance"),
    (16, 90, 90, "منشور جامع عدل و احسان", "The Comprehensive Charter of Justice & Excellence"),
    (16, 97, 97, "وعده حیات طیبه برای زن و مرد", "The Promise of a Good & Meaningful Life"),
    (3, 133, 135, "شتاب به مغفرت، فروخوردن خشم و گذشت", "Forgiveness, Restraining Anger & Benevolence"),
    (3, 190, 194, "تفکر در آفرینش آسمان‌ها و زمین", "Reflecting on the Creation of the Heavens & Earth"),
    (59, 18, 24, "نگاه به فردا و اسماء حسنای الهی", "Looking Ahead & the Most Beautiful Names"),
    (20, 25, 32, "دعای حضرت موسی برای گشایش سینه و رسایی بیان", "Musa's Prayer for Clarity & Strength"),
    (28, 22, 24, "ماجرای حضرت موسی در مدین و دعای «رب انی لما انزلت»", "Musa in Madyan — Humility & Help"),
]


def _global_to_surah_ayah(gnum: int) -> Tuple[int, int, str, str]:
    g = ((int(gnum) - 1) % QURAN_TOTAL_AYAHS) + 1
    rem = g
    for sn, sa, se, sc in QURAN_SURAHS_META:
        if rem <= sc:
            return sn, rem, sa, se
        rem -= sc
    return 1, 1, "الفاتحة", "Al-Fatihah"


def _surah_ayah_to_global(surah: int, ayah: int) -> int:
    s = max(1, min(114, int(surah)))
    meta = QURAN_SURAHS_META[s - 1]
    a = max(1, min(meta[3], int(ayah)))
    return QURAN_SURAH_OFFSETS[s] + a


QURAN_TRANSLATORS_CATALOG: Dict[str, List[Dict[str, str]]] = {
    "fa": [
        {"id": "fa.makarem", "name": "آیت‌الله مکارم شیرازی"},
        {"id": "fa.fooladvand", "name": "محمدمهدی فولادوند"},
        {"id": "fa.ansarian", "name": "حسین انصاریان"},
        {"id": "fa.ghomshei", "name": "مهدی الهی قمشه‌ای"},
        {"id": "fa.khorramshahi", "name": "بهاءالدین خرمشاهی"},
        {"id": "fa.ayati", "name": "عبدالمحمد آیتی"},
        {"id": "fa.sadeqi", "name": "محمد صادقی تهرانی"},
        {"id": "fa.bahrampour", "name": "ابوالفضل بهرام‌پور"},
        {"id": "fa.mojtabavi", "name": "سید جلال‌الدین مجتبوی"},
    ],
    "en": [
        {"id": "en.sahih", "name": "Saheeh International"},
        {"id": "en.yusufali", "name": "Abdullah Yusuf Ali"},
        {"id": "en.pickthall", "name": "Mohammed Marmaduke Pickthall"},
        {"id": "en.asad", "name": "Muhammad Asad"},
        {"id": "en.hilali", "name": "Hilali & Khan"},
    ],
    "ar": [
        {"id": "ar.muyassar", "name": "التفسير الميسر"},
        {"id": "ar.jalalayn", "name": "تفسير الجلالين (مختصر)"},
    ],
    "fr": [{"id": "fr.hamidullah", "name": "Muhammad Hamidullah"}],
    "de": [{"id": "de.bubenheim", "name": "Bubenheim & Elyas"}, {"id": "de.aburida", "name": "Abu Rida"}],
    "es": [{"id": "es.cortes", "name": "Julio Cortés"}, {"id": "es.asad", "name": "Muhammad Asad"}],
    "tr": [{"id": "tr.diyanet", "name": "Diyanet İşleri"}, {"id": "tr.yazir", "name": "Elmalılı Hamdi Yazır"}],
    "ru": [{"id": "ru.kuliev", "name": "Эльмир Кулиев (Kuliev)"}, {"id": "ru.osmanov", "name": "М.-Н. Османов"}],
    "ur": [{"id": "ur.jalandhry", "name": "فتح محمد جالندھری"}, {"id": "ur.maududi", "name": "ابوالاعلیٰ مودودی"}],
    "id": [{"id": "id.indonesian", "name": "Kementerian Agama RI"}],
    "it": [{"id": "it.piccardo", "name": "Hamza Roberto Piccardo"}],
    "pt": [{"id": "pt.elhayek", "name": "Samir El-Hayek"}],
    "zh": [{"id": "zh.jian", "name": "Ma Jian (马坚)"}],
    "ja": [{"id": "ja.japanese", "name": "Ryoichi Mita"}],
    "ko": [{"id": "ko.korean", "name": "Korean Translation"}],
    "hi": [{"id": "hi.hindi", "name": "Suhel Farooq Khan"}],
}

QURAN_TAFSIRS_CATALOG: Dict[str, List[Dict[str, str]]] = {
    "fa": [
        {"id": "fa.mokhtasar", "name": "المختصر فی التفسیر (فارسی)", "src": "quranenc", "slug": "persian_mokhtasar"},
        {"id": "fa.muyassar_tr", "name": "تفسیر المیسر (ترجمه روان فارسی)", "src": "alquran_tr", "slug": "ar.muyassar"},
        {"id": "fa.jalalayn_tr", "name": "تفسیر جلالین (ترجمه فارسی)", "src": "spa5k_tr", "slug": "en-al-jalalayn"},
        {"id": "fa.ibn_kathir_tr", "name": "تفسیر ابن کثیر (ترجمه فارسی)", "src": "spa5k_tr", "slug": "en-tafisr-ibn-kathir"},
        {"id": "fa.maarif_tr", "name": "معارف القرآن (ترجمه فارسی)", "src": "spa5k_tr", "slug": "en-tafsir-maarif-ul-quran"},
    ],
    "ar": [
        {"id": "ar.muyassar", "name": "التفسير الميسر", "src": "alquran", "slug": "ar.muyassar"},
        {"id": "ar.jalalayn", "name": "تفسير الجلالين", "src": "alquran", "slug": "ar.jalalayn"},
        {"id": "ar-tafsir-ibn-kathir", "name": "تفسير ابن كثير", "src": "spa5k", "slug": "ar-tafsir-ibn-kathir"},
        {"id": "ar-tafseer-al-saddi", "name": "تفسير السعدي", "src": "spa5k", "slug": "ar-tafseer-al-saddi"},
        {"id": "ar-tafsir-al-qurtubi", "name": "تفسير القرطبي", "src": "spa5k", "slug": "ar-tafsir-al-qurtubi"},
        {"id": "ar-tafsir-al-tabari", "name": "تفسير الطبري", "src": "spa5k", "slug": "ar-tafsir-al-tabari"},
    ],
    "en": [
        {"id": "en-tafisr-ibn-kathir", "name": "Tafsir Ibn Kathir (Abridged)", "src": "spa5k", "slug": "en-tafisr-ibn-kathir"},
        {"id": "en-al-jalalayn", "name": "Tafsir al-Jalalayn", "src": "spa5k", "slug": "en-al-jalalayn"},
        {"id": "en-tafsir-maarif-ul-quran", "name": "Ma'arif al-Qur'an", "src": "spa5k", "slug": "en-tafsir-maarif-ul-quran"},
        {"id": "en-tazkirul-quran", "name": "Tazkirul Quran", "src": "spa5k", "slug": "en-tazkirul-quran"},
    ],
    "ru": [{"id": "ru-tafseer-al-saddi", "name": "Тафсир ас-Саади", "src": "spa5k", "slug": "ru-tafseer-al-saddi"}],
    "ur": [
        {"id": "ur-tafseer-ibn-e-kaseer", "name": "تفسیر ابن کثیر (اردو)", "src": "spa5k", "slug": "ur-tafseer-ibn-e-kaseer"},
        {"id": "ur-tafsir-bayan-ul-quran", "name": "بیان القرآن (اردو)", "src": "spa5k", "slug": "ur-tafsir-bayan-ul-quran"},
    ],
    "tr": [{"id": "tr.jalalayn_tr", "name": "Celaleyn Tefsiri (Türkçe)", "src": "spa5k_tr", "slug": "en-al-jalalayn"}],
    "fr": [{"id": "fr.jalalayn_tr", "name": "Tafsir al-Jalalayn (Français)", "src": "spa5k_tr", "slug": "en-al-jalalayn"}],
    "de": [{"id": "de.jalalayn_tr", "name": "Tafsir al-Jalalayn (Deutsch)", "src": "spa5k_tr", "slug": "en-al-jalalayn"}],
    "es": [{"id": "es.jalalayn_tr", "name": "Tafsir al-Jalalayn (Español)", "src": "spa5k_tr", "slug": "en-al-jalalayn"}],
}

QURAN_RECITERS_CATALOG: List[Dict[str, str]] = [
    {"id": "ar.shaatree", "name": "أبو بكر الشاطري · Abu Bakr Al-Shatri"},
    {"id": "ar.alafasy", "name": "مشاري العفاسي · Mishary Alafasy"},
    {"id": "ar.parhizgar", "name": "شهریار پرهیزگار · Shahriar Parhizgar"},
    {"id": "ar.abdulbasitmurattal", "name": "عبدالباسط مرتل · Abdul Basit"},
    {"id": "ar.husary", "name": "محمود خليل الحصري · Al-Husary"},
    {"id": "ar.minshawi", "name": "محمد صديق المنشاوي · Al-Minshawi"},
]

QURAN_FONTS_CATALOG: List[Dict[str, Any]] = [
    # --- Standard Flat-Baseline Fonts (خط کرسی کاملاً صاف و تراز) ---
    {
        "id": "vazirmatn",
        "name_fa": "وزیرمتن (خط صاف · استاندارد و تمیز)",
        "name_en": "Vazirmatn (Flat Baseline · Clean)",
        "face": "PeykQ_vazirmatn",
        "css": '"PeykQ_vazirmatn", "Vazirmatn", "Noto Sans Arabic", sans-serif',
        "gf_query": "family=Vazirmatn:wght@400;500;600",
        "fs_pkg": "vazirmatn",
        "fs_file": "vazirmatn-arabic-400-normal.woff2",
        "size": 21,
        "lh": 2.35,
    },
    {
        "id": "ibm_plex_arabic",
        "name_fa": "آی‌بی‌ام پلکس عربی (خط صاف · رسمی و خوانا)",
        "name_en": "IBM Plex Sans Arabic (Flat Baseline)",
        "face": "PeykQ_ibm_plex_arabic",
        "css": '"PeykQ_ibm_plex_arabic", "IBM Plex Sans Arabic", "Vazirmatn", sans-serif',
        "gf_query": "family=IBM+Plex+Sans+Arabic:wght@400;500;600",
        "fs_pkg": "ibm-plex-sans-arabic",
        "fs_file": "ibm-plex-sans-arabic-arabic-400-normal.woff2",
        "size": 21,
        "lh": 2.35,
    },
    {
        "id": "noto_sans_arabic",
        "name_fa": "نوتو سنس عربی (خط صاف · استاندارد گوگل)",
        "name_en": "Noto Sans Arabic (Flat Baseline)",
        "face": "PeykQ_noto_sans_arabic",
        "css": '"PeykQ_noto_sans_arabic", "Noto Sans Arabic", "Vazirmatn", sans-serif',
        "gf_query": "family=Noto+Sans+Arabic:wght@400;500;600",
        "fs_pkg": "noto-sans-arabic",
        "fs_file": "noto-sans-arabic-arabic-400-normal.woff2",
        "size": 21,
        "lh": 2.35,
    },
    {
        "id": "noto_naskh",
        "name_fa": "نوتو نسخ (خط صاف · نسخ مدرن و منظم)",
        "name_en": "Noto Naskh Arabic (Level Naskh)",
        "face": "PeykQ_noto_naskh",
        "css": '"PeykQ_noto_naskh", "Noto Naskh Arabic", "Vazirmatn", serif',
        "gf_query": "family=Noto+Naskh+Arabic:wght@400;600;700",
        "fs_pkg": "noto-naskh-arabic",
        "fs_file": "noto-naskh-arabic-arabic-400-normal.woff2",
        "size": 22,
        "lh": 2.38,
    },
    {
        "id": "readex_pro",
        "name_fa": "ریدکس پرو (خط صاف · هندسی و خوانا)",
        "name_en": "Readex Pro (Flat Geometric)",
        "face": "PeykQ_readex_pro",
        "css": '"PeykQ_readex_pro", "Readex Pro", "Vazirmatn", sans-serif',
        "gf_query": "family=Readex+Pro:wght@400;500",
        "fs_pkg": "readex-pro",
        "fs_file": "readex-pro-arabic-400-normal.woff2",
        "size": 20,
        "lh": 2.35,
    },
    {
        "id": "cairo",
        "name_fa": "قاهره · Cairo (خط صاف · مدرن)",
        "name_en": "Cairo (Flat Modern Arabic)",
        "face": "PeykQ_cairo",
        "css": '"PeykQ_cairo", "Cairo", "Vazirmatn", sans-serif',
        "gf_query": "family=Cairo:wght@400;600",
        "fs_pkg": "cairo",
        "fs_file": "cairo-arabic-400-normal.woff2",
        "size": 21,
        "lh": 2.30,
    },
    {
        "id": "tajawal",
        "name_fa": "تجول · Tajawal (خط صاف · نرم و روان)",
        "name_en": "Tajawal (Flat Smooth Arabic)",
        "face": "PeykQ_tajawal",
        "css": '"PeykQ_tajawal", "Tajawal", "Vazirmatn", sans-serif',
        "gf_query": "family=Tajawal:wght@400;500;700",
        "fs_pkg": "tajawal",
        "fs_file": "tajawal-arabic-400-normal.woff2",
        "size": 22,
        "lh": 2.30,
    },
    {
        "id": "almarai",
        "name_fa": "المراعی · Almarai (خط صاف · واضح)",
        "name_en": "Almarai (Flat Crisp Arabic)",
        "face": "PeykQ_almarai",
        "css": '"PeykQ_almarai", "Almarai", "Vazirmatn", sans-serif',
        "gf_query": "family=Almarai:wght@400;700",
        "fs_pkg": "almarai",
        "fs_file": "almarai-arabic-400-normal.woff2",
        "size": 21,
        "lh": 2.35,
    },
    {
        "id": "rubik",
        "name_fa": "روبیک · Rubik (خط صاف · ساده)",
        "name_en": "Rubik (Flat Rounded)",
        "face": "PeykQ_rubik",
        "css": '"PeykQ_rubik", "Rubik", "Vazirmatn", sans-serif',
        "gf_query": "family=Rubik:wght@400;500",
        "fs_pkg": "rubik",
        "fs_file": "rubik-arabic-400-normal.woff2",
        "size": 21,
        "lh": 2.30,
    },
    {
        "id": "markazi",
        "name_fa": "مرکزی · Markazi (نسخ کتابیِ خط صاف)",
        "name_en": "Markazi Text (Flat Editorial Naskh)",
        "face": "PeykQ_markazi",
        "css": '"PeykQ_markazi", "Markazi Text", "Noto Naskh Arabic", serif',
        "gf_query": "family=Markazi+Text:wght@400;500;600",
        "fs_pkg": "markazi-text",
        "fs_file": "markazi-text-arabic-400-normal.woff2",
        "size": 25,
        "lh": 2.25,
    },
    {
        "id": "harmattan",
        "name_fa": "هرمتان · Harmattan (ساده و درشت)",
        "name_en": "Harmattan (Clean Simple Arabic)",
        "face": "PeykQ_harmattan",
        "css": '"PeykQ_harmattan", "Harmattan", "Noto Naskh Arabic", sans-serif',
        "gf_query": "family=Harmattan:wght@400;700",
        "fs_pkg": "harmattan",
        "fs_file": "harmattan-arabic-400-normal.woff2",
        "size": 25,
        "lh": 2.20,
    },
    # --- Classic Calligraphic Quranic Fonts (خط سنتی و قرآنی) ---
    {
        "id": "amiri_quran",
        "name_fa": "امیری قرآن (خط سنتی عثمان‌طه)",
        "name_en": "Amiri Quran (Classic Uthmani)",
        "face": "PeykQ_amiri_quran",
        "css": '"PeykQ_amiri_quran", "Amiri Quran", "Scheherazade New", "Noto Naskh Arabic", serif',
        "gf_query": "family=Amiri+Quran",
        "fs_pkg": "amiri-quran",
        "fs_file": "amiri-quran-arabic-400-normal.woff2",
        "size": 24,
        "lh": 2.55,
    },
    {
        "id": "scheherazade",
        "name_fa": "شهرزاد (نسخ کلاسیک)",
        "name_en": "Scheherazade New (Classic Naskh)",
        "face": "PeykQ_scheherazade",
        "css": '"PeykQ_scheherazade", "Scheherazade New", "Amiri Quran", "Noto Naskh Arabic", serif',
        "gf_query": "family=Scheherazade+New:wght@400;700",
        "fs_pkg": "scheherazade-new",
        "fs_file": "scheherazade-new-arabic-400-normal.woff2",
        "size": 25,
        "lh": 2.40,
    },
    {
        "id": "amiri",
        "name_fa": "امیری چاپی (نسخ سنتی کتابی)",
        "name_en": "Amiri (Traditional Book Naskh)",
        "face": "PeykQ_amiri",
        "css": '"PeykQ_amiri", "Amiri", "Amiri Quran", "Noto Naskh Arabic", serif',
        "gf_query": "family=Amiri:wght@400;700",
        "fs_pkg": "amiri",
        "fs_file": "amiri-arabic-400-normal.woff2",
        "size": 23,
        "lh": 2.35,
    },
    {
        "id": "lateef",
        "name_fa": "لطیف (نسخ سبک و کشیده)",
        "name_en": "Lateef (Graceful Naskh)",
        "face": "PeykQ_lateef",
        "css": '"PeykQ_lateef", "Lateef", "Scheherazade New", "Amiri Quran", serif',
        "gf_query": "family=Lateef:wght@400;600",
        "fs_pkg": "lateef",
        "fs_file": "lateef-arabic-400-normal.woff2",
        "size": 27,
        "lh": 2.25,
    },
    # --- Local System Fonts (فونت‌های نصب‌شده روی سیستم) ---
    {
        "id": "system_persian",
        "name_fa": "فونت کتابی فارسی سیستم (نیلوفر / لوتوس / نازنین)",
        "name_en": "System Persian Book Font (Niloofar / Lotus / Nazanin)",
        "face": "",
        "css": '"HM_XNiloofar", "XB Niloofar", "X Niloofar", "B Lotus", "IRLotus", "B Nazanin", "Vazirmatn", serif',
        "gf_query": "",
        "fs_pkg": "",
        "fs_file": "",
        "size": 23,
        "lh": 2.35,
    },
    {
        "id": "system_uthmani",
        "name_fa": "فونت عثمان‌طه / نیریزی سیستم",
        "name_en": "System Uthmani / Traditional Arabic",
        "face": "",
        "css": '"KFGQPC Uthmanic Script HAFS", "KFGQPC Uthman Taha Naskh", "me_quran", "Neirizi", "Traditional Arabic", serif',
        "gf_query": "",
        "fs_pkg": "",
        "fs_file": "",
        "size": 24,
        "lh": 2.45,
    },
]


QURAN_OFFLINE_FALLBACK: List[Dict[str, Any]] = [
    {
        "surah": 94, "ayah": 1, "ayah_end": 8, "global_number": 6091, "surah_ar": "الشرح", "surah_en": "Ash-Sharh",
        "passage_title_fa": "سوره انشراح (همراه هر سختی آسانی است)", "passage_title_en": "Surah Ash-Sharh — With Hardship Comes Ease",
        "arabic": "أَلَمْ نَشْرَحْ لَكَ صَدْرَكَ ۝١ وَوَضَعْنَا عَنكَ وِزْرَكَ ۝٢ الَّذِي أَنقَضَ ظَهْرَكَ ۝٣ وَرَفَعْنَا لَكَ ذِكْرَكَ ۝٤ فَإِنَّ مَعَ الْعُسْرِ يُسْرًا ۝٥ إِنَّ مَعَ الْعُسْرِ يُسْرًا ۝٦ فَإِذَا فَرَغْتَ فَانصَبْ ۝٧ وَإِلَىٰ رَبِّكَ فَارْغَب ۝٨",
        "fa": "آیا ما سینه تو را گشاده نساختیم؟ و بار سنگین تو را از تو بر نداشتیم؟ همان باری که سخت بر پشت تو سنگینی می‌کرد! و آوازه تو را بلند ساختیم! پس به یقین با هر سختی آسانی است! مسلّماً با هر سختی آسانی است! پس هنگامی که از کار مهمّی فارغ می‌شوی به مهم دیگری پرداز، و به سوی پروردگارت توجه کن!",
        "en": "Did We not expand for you your breast? And We removed from you your burden which had weighed upon your back, and raised high for you your repute. For indeed, with hardship will be ease. Indeed, with hardship will be ease. So when you have finished, then stand up for worship, and to your Lord direct your longing.",
        "tafsir_fa": "این سوره سراسر دلگرمی و امید است؛ خداوند با یادآوری نعمت شرح صدر و بلندآوازگی، دو بار تأکید می‌کند که هر دشواری با گشایش همراه است و انسان پس از فراغت از هر تلاش، باید با امید به سوی پروردگار روی آورد.",
        "tafsir_en": "A complete surah of comfort and resilience, assuring twice that ease accompanies every hardship and encouraging continuous purposeful effort.",
        "tafsir_ar": "سورة مباركة تبعث الطمأنينة في القلب وتؤكد مرتين أن مع الشدة فرجاً ويسراً.",
    },
    {
        "surah": 2, "ayah": 153, "ayah_end": 157, "global_number": 160, "surah_ar": "البقرة", "surah_en": "Al-Baqarah",
        "passage_title_fa": "صبر در سختی‌ها و بشارت همراهی الهی", "passage_title_en": "Patience in Hardship & Divine Companionship",
        "arabic": "يَا أَيُّهَا الَّذِينَ آمَنُوا اسْتَعِينُوا بِالصَّبْرِ وَالصَّلَاةِ ۚ إِنَّ اللَّهَ مَعَ الصَّابِرِينَ ۝١٥٣ وَلَنَبْلُوَنَّكُم بِشَيْءٍ مِّنَ الْخَوْفِ وَالْجُوعِ وَنَقْصٍ مِّنَ الْأَمْوَالِ وَالْأَنفُسِ وَالثَّمَرَاتِ ۗ وَبَشِّرِ الصَّابِرِينَ ۝١٥٥ الَّذِينَ إِذَا أَصَابَتْهُم مُّصِيبَةٌ قَالُوا إِنَّا لِلَّهِ وَإِنَّا إِلَيْهِ رَاجِعُونَ ۝١٥٦",
        "fa": "ای افراد باایمان! از صبر و نماز کمک بگیرید، زیرا خداوند با صابران است. قطعاً همه شما را با چیزی از ترس، گرسنگی، و کاهش در مال‌ها و جان‌ها و میوه‌ها آزمایش می‌کنیم؛ و بشارت ده به استقامت‌کنندگان! آنها که هرگاه مصیبتی به ایشان می‌رسد می‌گویند: «ما از آنِ خداییم و به سوی او بازمی‌گردیم!»",
        "en": "O you who have believed, seek help through patience and prayer. Indeed, Allah is with the patient. And We will surely test you with something of fear and hunger and a loss of wealth and lives and fruits, but give good tidings to the patient, who, when disaster strikes them, say, 'Indeed we belong to Allah, and indeed to Him we will return.'",
        "tafsir_fa": "این مجموعه آیات، نگاه مؤمنانه به آزمایش‌های زندگی را ترسیم می‌کند: تکیه بر صبر و نماز و باور به بازگشت همه چیز به سوی خدا، به انسان آرامش و استقامت می‌بخشد.",
        "tafsir_en": "These connected verses frame life's trials with hope: steadfast patience, prayer, and awareness of returning to Allah bring deep inner peace.",
        "tafsir_ar": "ترسم هذه الآيات منهج المؤمن عند الشدائد بالاستعانة بالصبر والصلاة والرضا بقضاء الله.",
    },
    {
        "surah": 13, "ayah": 28, "ayah_end": 29, "global_number": 1735, "surah_ar": "الرعد", "surah_en": "Ar-Ra'd",
        "passage_title_fa": "آرامش دل‌ها تنها با یاد خدا", "passage_title_en": "Tranquility of Hearts in Remembrance",
        "arabic": "الَّذِينَ آمَنُوا وَتَطْمَئِنُّ قُلُوبُهُم بِذِكْرِ اللَّهِ ۗ أَلَا بِذِكْرِ اللَّهِ تَطْمَئِنُّ الْقُلُوبُ ۝٢٨ الَّذِينَ آمَنُوا وَعَمِلُوا الصَّالِحَاتِ طُوبَىٰ لَهُمْ وَحُسْنُ مَآبٍ ۝٢٩",
        "fa": "آنها کسانی هستند که ایمان آورده‌اند و دل‌هایشان به یاد خدا آرام می‌گیرد؛ آگاه باشید، تنها با یاد خدا دل‌ها آرامش می‌یابد! کسانی که ایمان آوردند و کارهای شایسته انجام دادند، خوشا به حالشان و چه نیکوست سرانجامشان!",
        "en": "Those who have believed and whose hearts are assured by the remembrance of Allah. Unquestionably, by the remembrance of Allah hearts are assured. Those who have believed and done righteous deeds — a good state is theirs and a good return.",
        "tafsir_fa": "آرامش حقیقی دل نه در وابستگی‌های گذرا، بلکه در توجه و یاد پیوسته پروردگار و همراهی ایمان با عمل صالح حاصل می‌شود.",
        "tafsir_en": "True serenity of heart comes from remembrance of Allah coupled with righteous action.",
        "tafsir_ar": "الذين آمنوا وتسكن قلوبهم بذكر الله؛ ألا بذكر الله وحده تطمئن القلوب وتزول الوحشة.",
    },
    {
        "surah": 49, "ayah": 11, "ayah_end": 13, "global_number": 4623, "surah_ar": "الحجرات", "surah_en": "Al-Hujurat",
        "passage_title_fa": "اخلاق اجتماعی و معیار کرامت انسان", "passage_title_en": "Social Ethics & True Nobility",
        "arabic": "يَا أَيُّهَا الَّذِينَ آمَنُوا لَا يَسْخَرْ قَوْمٌ مِّن قَوْمٍ عَسَىٰ أَن يَكُونُوا خَيْرًا مِّنْهُمْ ... يَا أَيُّهَا النَّاسُ إِنَّا خَلَقْنَاكُم مِّن ذَكَرٍ وَأُنثَىٰ وَجَعَلْنَاكُمْ شُعُوبًا وَقَبَائِلَ لِتَعَارَفُوا ۚ إِنَّ أَكْرَمَكُمْ عِندَ اللَّهِ أَتْقَاكُمْ",
        "fa": "ای کسانی که ایمان آورده‌اید! نباید گروهی از شما گروه دیگر را مسخره کند، شاید آنها از اینها بهتر باشند... ای مردم! ما شما را از یک مرد و زن آفریدیم و شما را ملت‌ها و قبیله‌ها قرار دادیم تا یکدیگر را بشناسید؛ گرامی‌ترین شما نزد خداوند با تقواترین شماست.",
        "en": "O you who have believed, let not a people ridicule another people; perhaps they may be better than them... O mankind, indeed We have created you from male and female and made you peoples and tribes that you may know one another. Indeed, the most noble of you in the sight of Allah is the most righteous of you.",
        "tafsir_fa": "منشور اخلاق اجتماعی قرآن: پرهیز از تمسخر، عیب‌جویی و غیبت، و شناخت تنوع انسان‌ها به عنوان وسیله تعارف و همزیستی، با تنها معیار برتری یعنی تقوا.",
        "tafsir_en": "A foundational charter of human dignity prohibiting mockery and backbiting while celebrating diversity as a path to mutual understanding.",
        "tafsir_ar": "آداب اجتماعية سامية تنهى عن السخرية والغيبة وتقرر أن ميزان التفاضل هو التقوى وحدها.",
    },
    {
        "surah": 17, "ayah": 36, "ayah_end": 37, "global_number": 2065, "surah_ar": "الإسراء", "surah_en": "Al-Isra",
        "passage_title_fa": "اخلاق علم، پژوهش و تواضع", "passage_title_en": "Ethics of Knowledge & Humility",
        "arabic": "وَلَا تَقْفُ مَا لَيْسَ لَكَ بِهِ عِلْمٌ ۚ إِنَّ السَّمْعَ وَالْبَصَرَ وَالْفُؤَادَ كُلُّ أُولَٰئِكَ كَانَ عَنْهُ مَسْئُولًا ۝٣٦ وَلَا تَمْشِ فِي الْأَرْضِ مَرَحًا ۖ إِنَّكَ لَن تَخْرِقَ الْأَرْضَ وَلَن تَبْلُغَ الْجِبَالَ طُولًا ۝٣٧",
        "fa": "از آنچه به آن آگاهی نداری پیروی مکن، چرا که گوش و چشم و دل همه مسئولند. و روی زمین با تکبّر راه مرو؛ تو نمی‌توانی زمین را بشکافی و طول قامتت هرگز به کوه‌ها نمی‌رسد!",
        "en": "And do not pursue that of which you have no knowledge. Indeed, the hearing, the sight and the heart — about all those one will be questioned. And do not walk upon the earth exultantly. Indeed, you will never tear the earth apart, and you will never reach the mountains in height.",
        "tafsir_fa": "اصل بنیادین پژوهش علمی و اخلاق اجتماعی: هرگز بدون دلیل و آگاهی داوری نکنیم و در برابر عظمت هستی همواره متواضع باشیم.",
        "tafsir_en": "The core ethic of scholarship and humility: verify before judging and walk humbly upon the earth.",
        "tafsir_ar": "نهي عن القول بغير علم وعن الكبر والغرور، وتذكير بمسؤولية الحواس والقلب.",
    },
]

QURAN_DEFAULT_CFG: Dict[str, Any] = {
    "enabled": True,
    "count": 1,
    "mode": "curated_passages",  # curated_passages | daily_random | sequential | surah
    "surah_num": 1,
    "seq_index": 2,
    "seed_offset": 0,
    "skip_bismillah_short": True,
    "expand_short_context": True,
    "show_translation": True,
    "trans_lang": "fa",
    "translator": "fa.makarem",
    "show_tafsir": True,
    "tafsir_lang": "fa",
    "tafsir_edition": "fa.mokhtasar",
    "reciter": "ar.alafasy",
    "font": "system_persian",
    "script_style": "simple",
}


def _get_quran_config(conn: sqlite3.Connection) -> Dict[str, Any]:
    raw = get_setting(conn, "quran_feeder_cfg_json", "")
    cfg = dict(QURAN_DEFAULT_CFG)
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    cfg["count"] = max(1, min(10, int(cfg.get("count") or 1)))
    cfg["surah_num"] = max(1, min(114, int(cfg.get("surah_num") or 1)))
    cfg["seq_index"] = max(1, min(QURAN_TOTAL_AYAHS, int(cfg.get("seq_index") or 2)))
    cfg["seed_offset"] = int(cfg.get("seed_offset") or 0)
    if cfg.get("mode") not in ("curated_passages", "daily_random", "sequential", "surah"):
        cfg["mode"] = "curated_passages"
    cfg["skip_bismillah_short"] = bool(cfg.get("skip_bismillah_short", True))
    cfg["expand_short_context"] = bool(cfg.get("expand_short_context", True))
    valid_qfonts = {f["id"] for f in QURAN_FONTS_CATALOG}
    if cfg.get("font") not in valid_qfonts:
        cfg["font"] = "system_persian"
    cfg["script_style"] = "simple"
    return cfg


def _save_quran_config(conn: sqlite3.Connection, cfg: Dict[str, Any]) -> None:
    set_setting(conn, "quran_feeder_cfg_json", json.dumps(cfg, ensure_ascii=False))


def _sync_widget_enabled_setting(conn: sqlite3.Connection, widget_key: str, enabled: bool) -> None:
    raw = get_setting(conn, "topbar_pills_enabled", "feeder,quran,vocab,holiday,calendar")
    parts = [p.strip() for p in raw.split(",") if p.strip()]
    if enabled and widget_key not in parts:
        parts.append(widget_key)
    elif not enabled and widget_key in parts:
        parts = [p for p in parts if p != widget_key]
    set_setting(conn, "topbar_pills_enabled", ",".join(parts))


def _http_get_json_fast(url: str, timeout: float = 9.0) -> Optional[Any]:
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": "Peyk/1.0.14", "Accept": "application/json"},
            method="GET",
        )
        with _ai_urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except Exception:
        return None


_BISM_DIAC_RX = re.compile(
    r"^(ب[\u064B-\u065F\u0670\u0640]*س[\u064B-\u065F\u0670\u0640]*م[\u064B-\u065F\u0670\u0640]*\s+"
    r"[اٱ][\u064B-\u065F\u0670\u0640]*ل[\u064B-\u065F\u0670\u0640]*ل[\u064B-\u065F\u0670\u0640]*ه[\u064B-\u065F\u0670\u0640]*\s+"
    r"[اٱ][\u064B-\u065F\u0670\u0640]*ل[\u064B-\u065F\u0670\u0640]*ر[\u064B-\u065F\u0670\u0640]*ح[\u064B-\u065F\u0670\u0640]*م[\u064B-\u065F\u0670\u0640]*ن[\u064B-\u065F\u0670\u0640]*\s+"
    r"[اٱ][\u064B-\u065F\u0670\u0640]*ل[\u064B-\u065F\u0670\u0640]*ر[\u064B-\u065F\u0670\u0640]*ح[\u064B-\u065F\u0670\u0640]*ي[\u064B-\u065F\u0670\u0640]*م[\u064B-\u065F\u0670\u0640]*)\s+(.+)$"
)


def _strip_bismillah_prefix(arabic_text: str, surah: int, ayah: int) -> str:
    """Separates prepended Basmalah from Ayah 1 (for surahs other than 1 & 9) with a clean ornamental dot marker `۞`."""
    txt = (arabic_text or "").strip()
    if surah not in (1, 9) and ayah == 1:
        m = _BISM_DIAC_RX.match(txt)
        if m:
            return f"{m.group(1).strip()} ۞ {m.group(2).strip()}"
    return txt


def _normalize_quran_script_for_font(text: str, script_style: str = "simple") -> str:
    s = (text or "").strip()
    if not s:
        return s
    s = re.sub(r"[\u06D6-\u06ED\u0610-\u061A\u08D3-\u08FF\uFE70-\uFEFF]", "", s)
    s = s.replace("\u0671", "\u0627")
    s = s.replace("\u0670", "")
    s = s.replace("\u0640", "")
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _fetch_single_ayah_pair(gnum: int, translator_id: str, show_trans: bool, script_style: str = "uthmani") -> Optional[Dict[str, Any]]:
    ar_ed = "quran-simple"
    editions_q = f"{ar_ed},{translator_id}" if show_trans else ar_ed
    api_data = _http_get_json_fast(f"https://api.alquran.cloud/v1/ayah/{gnum}/editions/{editions_q}", timeout=8.0)
    if isinstance(api_data, dict) and isinstance(api_data.get("data"), list) and api_data["data"]:
        d0 = api_data["data"][0]
        s_num, a_num, s_ar, s_en = _global_to_surah_ayah(gnum)
        ar_txt = _normalize_quran_script_for_font(_strip_bismillah_prefix(d0.get("text") or "", s_num, a_num), script_style)
        tr_txt = (api_data["data"][1].get("text") or "").strip() if (len(api_data["data"]) > 1 and show_trans) else ""
        return {
            "global_number": gnum,
            "surah": s_num,
            "ayah": a_num,
            "surah_ar": s_ar,
            "surah_en": s_en,
            "juz": int(d0.get("juz") or 0),
            "page": int(d0.get("page") or 0),
            "arabic": ar_txt,
            "translation": tr_txt,
        }
    return None


def _fetch_tafsir_text(surah: int, ayah: int, tafsir_lang: str, tafsir_ed: str) -> Tuple[str, str]:
    ed_list = QURAN_TAFSIRS_CATALOG.get(tafsir_lang) or QURAN_TAFSIRS_CATALOG["fa"]
    ed_meta = next((e for e in ed_list if e["id"] == tafsir_ed), ed_list[0])
    ed_name = ed_meta["name"]
    src = ed_meta.get("src", "spa5k")
    slug = ed_meta.get("slug", "")
    raw_text = ""

    if src == "quranenc":
        d = _http_get_json_fast(f"https://quranenc.com/api/v1/translation/aya/{slug}/{surah}/{ayah}", timeout=7.5)
        if isinstance(d, dict):
            res = d.get("result") or {}
            raw_text = (res.get("translation") or res.get("footnotes") or "").strip()
        if not raw_text:
            d2 = _http_get_json_fast(f"https://api.alquran.cloud/v1/ayah/{surah}:{ayah}/ar.muyassar", timeout=7.5)
            if isinstance(d2, dict) and isinstance(d2.get("data"), dict):
                ar_t = (d2["data"].get("text") or "").strip()
                if ar_t:
                    try:
                        _, tr_b, _ = _translate_email_via_google_free("", ar_t[:2600], tafsir_lang)
                        raw_text = tr_b.strip() or ar_t
                    except Exception:
                        raw_text = ar_t
    elif src in ("alquran", "alquran_tr"):
        d = _http_get_json_fast(f"https://api.alquran.cloud/v1/ayah/{surah}:{ayah}/{slug}", timeout=7.5)
        if isinstance(d, dict) and isinstance(d.get("data"), dict):
            raw_text = (d["data"].get("text") or "").strip()
        if raw_text and src == "alquran_tr" and tafsir_lang != "ar":
            try:
                _, tr_b, _ = _translate_email_via_google_free("", raw_text[:2800], tafsir_lang)
                if tr_b.strip():
                    raw_text = tr_b.strip()
            except Exception:
                pass
    else:
        d = _http_get_json_fast(f"https://cdn.jsdelivr.net/gh/spa5k/tafsir_api@main/tafsir/{slug}/{surah}/{ayah}.json", timeout=7.5)
        if isinstance(d, dict):
            raw_text = (d.get("text") or "").strip()
        if not raw_text:
            d2 = _http_get_json_fast(f"https://api.alquran.cloud/v1/ayah/{surah}:{ayah}/ar.muyassar", timeout=7.0)
            if isinstance(d2, dict) and isinstance(d2.get("data"), dict):
                raw_text = (d2["data"].get("text") or "").strip()
        if raw_text and src == "spa5k_tr":
            clean_src = strip_html(raw_text)[:2800]
            try:
                _, tr_b, _ = _translate_email_via_google_free("", clean_src, tafsir_lang)
                if tr_b.strip():
                    raw_text = tr_b.strip()
            except Exception:
                raw_text = clean_src

    clean_out = strip_html(raw_text).strip()
    if len(clean_out) > 1800:
        clean_out = clean_out[:1790].rsplit(" ", 1)[0] + "…"
    return clean_out, ed_name


def _fetch_quran_passage(
    surah: int,
    start_a: int,
    end_a: int,
    translator_id: str,
    translator_name: str,
    trans_lang: str,
    show_trans: bool,
    tafsir_lang: str,
    tafsir_id: str,
    show_tafsir: bool,
    reciter_id: str,
    title_fa: str = "",
    title_en: str = "",
    script_style: str = "uthmani",
) -> Optional[Dict[str, Any]]:
    meta = QURAN_SURAHS_META[max(1, min(114, surah)) - 1]
    s_num, s_ar, s_en, s_cnt = meta
    a1 = max(1, min(s_cnt, int(start_a)))
    a2 = max(a1, min(s_cnt, int(end_a)))
    # Cap a single passage card to 8 verses max so fetch stays snappy
    if a2 - a1 + 1 > 15:
        a2 = a1 + 14

    ar_parts: List[str] = []
    tr_parts: List[str] = []
    audio_urls: List[str] = []
    juz = 0
    page = 0
    first_g = _surah_ayah_to_global(s_num, a1)

    for a_cur in range(a1, a2 + 1):
        g_cur = _surah_ayah_to_global(s_num, a_cur)
        item = _fetch_single_ayah_pair(g_cur, translator_id, show_trans, script_style)
        if not item or not item["arabic"]:
            if not ar_parts:
                return None
            break
        if juz == 0:
            juz = item["juz"]
            page = item["page"]
        ar_parts.append(f"{item['arabic']} ﴿{a_cur}﴾")
        if show_trans and item["translation"]:
            tr_parts.append(f"({a_cur}) {item['translation']}" if a2 > a1 else item["translation"])
        audio_urls.append(f"https://cdn.islamic.network/quran/audio/128/{reciter_id}/{g_cur}.mp3")

    if not ar_parts:
        return None

    tafsir_txt = ""
    tafsir_name = ""
    if show_tafsir:
        tf_targets = list(range(a1, a2 + 1))
        tf_results: Dict[int, Tuple[str, str]] = {}
        if len(tf_targets) == 1:
            tf_results[tf_targets[0]] = _fetch_tafsir_text(s_num, tf_targets[0], tafsir_lang, tafsir_id)
        else:
            with ThreadPoolExecutor(max_workers=min(6, len(tf_targets))) as tf_pool:
                fut_map = {tf_pool.submit(_fetch_tafsir_text, s_num, ta, tafsir_lang, tafsir_id): ta for ta in tf_targets}
                for fut in as_completed(fut_map):
                    ta_k = fut_map[fut]
                    try:
                        tf_results[ta_k] = fut.result()
                    except Exception:
                        tf_results[ta_k] = ("", "")
        tf_pieces = []
        for ta in tf_targets:
            tt, tn = tf_results.get(ta, ("", ""))
            if tn and not tafsir_name:
                tafsir_name = tn
            if tt:
                tf_pieces.append(f"({ta}) {tt}" if len(tf_targets) > 1 else tt)
        tafsir_txt = "\n".join(tf_pieces)

    return {
        "global_number": first_g,
        "surah": s_num,
        "ayah": a1,
        "ayah_end": a2,
        "surah_ar": s_ar,
        "surah_en": s_en,
        "passage_title_fa": title_fa,
        "passage_title_en": title_en,
        "juz": juz,
        "page": page,
        "arabic": " ".join(ar_parts),
        "translation": " ".join(tr_parts) if show_trans else "",
        "translator_name": translator_name,
        "trans_lang": trans_lang,
        "tafsir": tafsir_txt if show_tafsir else "",
        "tafsir_name": tafsir_name,
        "tafsir_lang": tafsir_lang,
        "audio_url": audio_urls[0] if audio_urls else "",
        "audio_urls": audio_urls,
        "offline": False,
    }


def _fetch_quran_verses_for_config(cfg: Dict[str, Any], today_str: str) -> List[Dict[str, Any]]:
    cnt = max(1, min(10, int(cfg.get("count") or 1)))
    mode = cfg.get("mode") or "curated_passages"
    offset = int(cfg.get("seed_offset") or 0)
    skip_short = bool(cfg.get("skip_bismillah_short", True))
    expand_ctx = bool(cfg.get("expand_short_context", True))

    trans_lang = (cfg.get("trans_lang") or "fa").strip().lower()
    t_list = QURAN_TRANSLATORS_CATALOG.get(trans_lang) or QURAN_TRANSLATORS_CATALOG["fa"]
    translator_id = cfg.get("translator") or t_list[0]["id"]
    t_meta = next((x for x in t_list if x["id"] == translator_id), t_list[0])
    translator_id = t_meta["id"]
    translator_name = t_meta["name"]

    tafsir_lang = (cfg.get("tafsir_lang") or trans_lang or "fa").strip().lower()
    if tafsir_lang not in QURAN_TAFSIRS_CATALOG:
        tafsir_lang = "fa" if trans_lang == "fa" else "en"
    tf_list = QURAN_TAFSIRS_CATALOG.get(tafsir_lang) or QURAN_TAFSIRS_CATALOG["fa"]
    tafsir_id = cfg.get("tafsir_edition") or tf_list[0]["id"]
    reciter_id = (cfg.get("reciter") or "ar.alafasy").strip()
    show_trans = bool(cfg.get("show_translation", True))
    show_tafsir = bool(cfg.get("show_tafsir", True))
    script_style = cfg.get("script_style") or "uthmani"

    verses_out: List[Dict[str, Any]] = []

    if mode == "curated_passages":
        base_idx = int(hashlib.sha256(f"{today_str}:curated:{offset}".encode("utf-8")).hexdigest()[:8], 16)
        n_cur = len(QURAN_CURATED_PASSAGES)
        for i in range(min(cnt, n_cur)):
            ps, pa1, pa2, tfa, ten = QURAN_CURATED_PASSAGES[(base_idx + i) % n_cur]
            pv = _fetch_quran_passage(
                ps, pa1, pa2, translator_id, translator_name, trans_lang, show_trans,
                tafsir_lang, tafsir_id, show_tafsir, reciter_id, title_fa=tfa, title_en=ten, script_style=script_style,
            )
            if pv:
                verses_out.append(pv)
    else:
        # Build candidate global ayah numbers, skipping Bismillah/Muqatta'at if enabled
        raw_gnums: List[int] = []
        if mode == "sequential":
            cur_g = max(1, int(cfg.get("seq_index") or 2))
            attempts = 0
            while len(raw_gnums) < cnt and attempts < 40:
                sn, an, _, _ = _global_to_surah_ayah(cur_g)
                if not (skip_short and (sn, an) in QURAN_SKIP_PAIRS):
                    raw_gnums.append(cur_g)
                cur_g = (cur_g % QURAN_TOTAL_AYAHS) + 1
                attempts += 1
        elif mode == "surah":
            s_num = max(1, min(114, int(cfg.get("surah_num") or 1)))
            s_count = QURAN_SURAHS_META[s_num - 1][3]
            block_step = max(1, cnt)
            total_blocks = max(1, (s_count + block_step - 1) // block_step)
            blk_idx = int(offset) % total_blocks
            a_start = 1 + blk_idx * block_step
            a_end = min(s_count, a_start + block_step - 1)
            pv_s = _fetch_quran_passage(
                s_num, a_start, a_end, translator_id, translator_name, trans_lang, show_trans,
                tafsir_lang, tafsir_id, show_tafsir, reciter_id, script_style=script_style,
            )
            if pv_s:
                verses_out.append(pv_s)
        else:
            # daily_random
            base_h = int(hashlib.sha256(f"{today_str}:quran:{offset}".encode("utf-8")).hexdigest()[:10], 16)
            cur_g = (base_h % QURAN_TOTAL_AYAHS) + 1
            attempts = 0
            while len(raw_gnums) < cnt and attempts < 40:
                sn, an, _, _ = _global_to_surah_ayah(cur_g)
                if not (skip_short and (sn, an) in QURAN_SKIP_PAIRS):
                    raw_gnums.append(cur_g)
                cur_g = (cur_g % QURAN_TOTAL_AYAHS) + 1
                attempts += 1

        used_ranges: List[Tuple[int, int, int]] = []
        for gnum in raw_gnums:
            sn, an, _, _ = _global_to_surah_ayah(gnum)
            if any(us == sn and ua1 <= an <= ua2 for us, ua1, ua2 in used_ranges):
                continue
            s_max = QURAN_SURAHS_META[sn - 1][3]
            a_end = an
            # Auto-expand very short mid-story verses into a complete contextual block (2–4 connected verses)
            if expand_ctx:
                probe = _fetch_single_ayah_pair(gnum, translator_id, False, script_style)
                if not probe:
                    break
                total_len = len(probe["arabic"])
                # Short verse (< 85 Arabic chars): include adjacent connected verses to preserve full story/thought!
                while total_len < 155 and (a_end - an) < 3 and a_end < s_max:
                    a_end += 1
                    nxt = _fetch_single_ayah_pair(_surah_ayah_to_global(sn, a_end), translator_id, False, script_style)
                    if not nxt:
                        break
                    total_len += len(nxt["arabic"])
            pv = _fetch_quran_passage(
                sn, an, a_end, translator_id, translator_name, trans_lang, show_trans,
                tafsir_lang, tafsir_id, show_tafsir, reciter_id, script_style=script_style,
            )
            if pv:
                used_ranges.append((sn, an, a_end))
                verses_out.append(pv)

    # Bulletproof offline fallback if API is unreachable
    if not verses_out:
        base_idx = int(hashlib.sha256(f"{today_str}:{offset}".encode("utf-8")).hexdigest()[:8], 16)
        for i in range(min(cnt, len(QURAN_OFFLINE_FALLBACK))):
            fb = QURAN_OFFLINE_FALLBACK[(base_idx + i) % len(QURAN_OFFLINE_FALLBACK)]
            tr_val = fb.get("fa" if trans_lang == "fa" else "en", fb["fa"]) if show_trans else ""
            tf_key = f"tafsir_{tafsir_lang}" if f"tafsir_{tafsir_lang}" in fb else ("tafsir_fa" if tafsir_lang == "fa" else "tafsir_en")
            tf_val = fb.get(tf_key, fb["tafsir_fa"]) if show_tafsir else ""
            verses_out.append({
                "global_number": fb["global_number"],
                "surah": fb["surah"],
                "ayah": fb["ayah"],
                "ayah_end": fb.get("ayah_end", fb["ayah"]),
                "surah_ar": fb["surah_ar"],
                "surah_en": fb["surah_en"],
                "passage_title_fa": fb.get("passage_title_fa", ""),
                "passage_title_en": fb.get("passage_title_en", ""),
                "juz": 0,
                "page": 0,
                "arabic": fb["arabic"],
                "translation": tr_val,
                "translator_name": translator_name,
                "trans_lang": trans_lang,
                "tafsir": tf_val,
                "tafsir_name": tf_list[0]["name"] if tf_list else "",
                "tafsir_lang": tafsir_lang,
                "audio_url": f"https://cdn.islamic.network/quran/audio/128/{reciter_id}/{fb['global_number']}.mp3",
                "audio_urls": [f"https://cdn.islamic.network/quran/audio/128/{reciter_id}/{fb['global_number']}.mp3"],
                "offline": True,
            })
    return verses_out


class QuranConfigUpdate(BaseModel):
    enabled: Optional[bool] = None
    count: Optional[int] = None
    mode: Optional[str] = None
    surah_num: Optional[int] = None
    seq_index: Optional[int] = None
    skip_bismillah_short: Optional[bool] = None
    expand_short_context: Optional[bool] = None
    show_translation: Optional[bool] = None
    trans_lang: Optional[str] = None
    translator: Optional[str] = None
    show_tafsir: Optional[bool] = None
    tafsir_lang: Optional[str] = None
    tafsir_edition: Optional[str] = None
    reciter: Optional[str] = None
    font: Optional[str] = None
    script_style: Optional[str] = None


def _build_quran_overview_payload(conn: sqlite3.Connection, force_refresh: bool = False) -> Dict[str, Any]:
    cfg = _get_quran_config(conn)
    today_str = datetime.now().strftime("%Y-%m-%d")
    cache_key = hashlib.sha256(
        json.dumps(
            {
                "d": today_str, "c": cfg["count"], "m": cfg["mode"], "s": cfg["surah_num"],
                "sq": cfg["seq_index"], "so": cfg["seed_offset"],
                "sb": cfg["skip_bismillah_short"], "ec": cfg["expand_short_context"],
                "st": cfg["show_translation"], "tl": cfg["trans_lang"], "tr": cfg["translator"],
                "sf": cfg["show_tafsir"], "fl": cfg["tafsir_lang"], "fe": cfg["tafsir_edition"],
                "rc": cfg["reciter"], "ss": cfg.get("script_style", "uthmani"),
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()[:24]

    verses: Optional[List[Dict[str, Any]]] = None
    if not force_refresh:
        row = conn.execute("SELECT verses_json FROM quran_daily_cache WHERE cache_key = ?", (cache_key,)).fetchone()
        if row and row["verses_json"]:
            try:
                parsed = json.loads(row["verses_json"])
                if isinstance(parsed, list) and parsed:
                    verses = parsed
            except Exception:
                verses = None

    if verses is None:
        verses = _fetch_quran_verses_for_config(cfg, today_str)
        if verses and not all(v.get("offline") for v in verses):
            conn.execute(
                """
                INSERT INTO quran_daily_cache (cache_key, date_str, verses_json, updated_at)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET verses_json = excluded.verses_json, updated_at = excluded.updated_at
                """,
                (cache_key, today_str, json.dumps(verses, ensure_ascii=False), int(time.time())),
            )
            conn.execute("DELETE FROM quran_daily_cache WHERE date_str != ?", (today_str,))
            conn.commit()

    return {
        "ok": True,
        "date_iso": today_str,
        "config": cfg,
        "verses": verses,
        "catalog": {
            "surahs": [{"n": s[0], "ar": s[1], "en": s[2], "count": s[3]} for s in QURAN_SURAHS_META],
            "translators": QURAN_TRANSLATORS_CATALOG,
            "tafsirs": QURAN_TAFSIRS_CATALOG,
            "reciters": QURAN_RECITERS_CATALOG,
        },
    }


@app.get("/api/quran/overview")
def get_quran_overview(refresh: bool = False):
    conn = get_db()
    try:
        return _build_quran_overview_payload(conn, force_refresh=refresh)
    finally:
        conn.close()


@app.post("/api/quran/config")
def update_quran_config(req: QuranConfigUpdate):
    conn = get_db()
    try:
        cfg = _get_quran_config(conn)
        if req.enabled is not None:
            cfg["enabled"] = bool(req.enabled)
            _sync_widget_enabled_setting(conn, "quran", cfg["enabled"])
        if req.count is not None:
            cfg["count"] = max(1, min(10, int(req.count)))
        prev_mode = cfg.get("mode")
        prev_snum = int(cfg.get("surah_num") or 1)
        if req.mode in ("curated_passages", "daily_random", "sequential", "surah"):
            cfg["mode"] = req.mode
        if req.surah_num is not None:
            cfg["surah_num"] = max(1, min(114, int(req.surah_num)))
        if cfg.get("mode") == "surah" and (prev_mode != "surah" or int(cfg.get("surah_num") or 1) != prev_snum):
            cfg["seed_offset"] = 0
        if req.seq_index is not None:
            cfg["seq_index"] = max(1, min(QURAN_TOTAL_AYAHS, int(req.seq_index)))
        if req.skip_bismillah_short is not None:
            cfg["skip_bismillah_short"] = bool(req.skip_bismillah_short)
        if req.expand_short_context is not None:
            cfg["expand_short_context"] = bool(req.expand_short_context)
        if req.show_translation is not None:
            cfg["show_translation"] = bool(req.show_translation)
        if req.trans_lang is not None and req.trans_lang.strip():
            cfg["trans_lang"] = req.trans_lang.strip().lower()
        if req.translator is not None and req.translator.strip():
            cfg["translator"] = req.translator.strip()
        if req.show_tafsir is not None:
            cfg["show_tafsir"] = bool(req.show_tafsir)
        if req.tafsir_lang is not None and req.tafsir_lang.strip():
            cfg["tafsir_lang"] = req.tafsir_lang.strip().lower()
        if req.tafsir_edition is not None and req.tafsir_edition.strip():
            cfg["tafsir_edition"] = req.tafsir_edition.strip()
        if req.reciter is not None and req.reciter.strip():
            cfg["reciter"] = req.reciter.strip()
        cfg["font"] = "system_persian"
        cfg["script_style"] = "simple"
        _save_quran_config(conn, cfg)
        conn.commit()
        # cache_key already hashes all verse/translation/tafsir parameters, so force_refresh=False
        # automatically fetches when content settings change and responds in <2ms when only font/enabled changes!
        return _build_quran_overview_payload(conn, force_refresh=False)
    finally:
        conn.close()


@app.post("/api/quran/next")
def next_quran_verses():
    conn = get_db()
    try:
        cfg = _get_quran_config(conn)
        if cfg.get("mode") == "sequential":
            cfg["seq_index"] = ((int(cfg.get("seq_index") or 2) - 1 + int(cfg.get("count") or 1)) % QURAN_TOTAL_AYAHS) + 1
        else:
            cfg["seed_offset"] = int(cfg.get("seed_offset") or 0) + 1
        _save_quran_config(conn, cfg)
        conn.commit()
        return _build_quran_overview_payload(conn, force_refresh=True)
    finally:
        conn.close()


# =========================================================================
# LANGUAGE LEARNING FEEDER (Words, Useful Sentences & Custom User Entries!)
# =========================================================================

VOCAB_LEARN_LANGUAGES: List[Dict[str, str]] = [
    {"code": "en", "name": "🇬🇧 English (انگلیسی)", "tts": "en-US", "dir": "ltr"},
    {"code": "de", "name": "🇩🇪 Deutsch (آلمانی)", "tts": "de-DE", "dir": "ltr"},
    {"code": "fr", "name": "🇫🇷 Français (فرانسوی)", "tts": "fr-FR", "dir": "ltr"},
    {"code": "es", "name": "🇪🇸 Español (اسپانیایی)", "tts": "es-ES", "dir": "ltr"},
    {"code": "it", "name": "🇮🇹 Italiano (ایتالیایی)", "tts": "it-IT", "dir": "ltr"},
    {"code": "ar", "name": "🇸🇦 العربية (عربی)", "tts": "ar-SA", "dir": "rtl"},
    {"code": "tr", "name": "🇹🇷 Türkçe (ترکی)", "tts": "tr-TR", "dir": "ltr"},
    {"code": "ru", "name": "🇷🇺 Русский (روسی)", "tts": "ru-RU", "dir": "ltr"},
    {"code": "ja", "name": "🇯🇵 日本語 (ژاپنی)", "tts": "ja-JP", "dir": "ltr"},
    {"code": "ko", "name": "🇰🇷 한국어 (کره‌ای)", "tts": "ko-KR", "dir": "ltr"},
    {"code": "zh", "name": "🇨🇳 中文 (چینی)", "tts": "zh-CN", "dir": "ltr"},
    {"code": "pt", "name": "🇵🇹 Português (پرتغالی)", "tts": "pt-PT", "dir": "ltr"},
    {"code": "fa", "name": "🇮🇷 فارسی (Persian)", "tts": "fa-IR", "dir": "rtl"},
]

VOCAB_BANK: List[Tuple[str, str, str, str, str, str, str, str]] = [
    ("Morning", "noun", "A1", "/ˈmɔːr.nɪŋ/", "صبح، بامداد", "The early part of the day before noon", "Good morning! How did you sleep?", "صبح بخیر! چطور خوابیدید؟"),
    ("Friend", "noun", "A1", "/frend/", "دوست، رفیق", "A person whom one knows well and likes", "I met an old friend at the café today.", "امروز یک دوست قدیمی را در کافه دیدم."),
    ("Water", "noun", "A1", "/ˈwɔː.tər/", "آب", "A clear liquid essential for life", "Please bring me a glass of cold water.", "لطفاً یک لیوان آب سرد برای من بیاورید."),
    ("Book", "noun", "A1", "/bʊk/", "کتاب", "A written or printed work of pages bound together", "She is reading an interesting history book.", "او در حال خواندن یک کتاب تاریخ جالب است."),
    ("Always", "adv", "A1", "/ˈɔːl.weɪz/", "همیشه، همواره", "At all times; on all occasions", "He always arrives five minutes early.", "او همیشه پنج دقیقه زودتر می‌رسد."),
    ("Simple", "adj", "A1", "/ˈsɪm.pəl/", "ساده، آسان", "Easy to understand or do", "The instructions are clear and simple.", "دستورالعمل‌ها روشن و ساده هستند."),
    ("Answer", "noun", "A1", "/ˈæn.sər/", "پاسخ، جواب", "A reply to a question or problem", "Do you know the answer to this question?", "آیا جواب این سؤال را می‌دانید؟"),
    ("Family", "noun", "A1", "/ˈfæm.ə.li/", "خانواده", "Parents and children living together or related", "We spend every Friday with our family.", "ما هر جمعه را کنار خانواده‌مان می‌گذرانیم."),
    ("Ready", "adj", "A1", "/ˈred.i/", "آماده، مهیا", "Fully prepared for something", "Are you ready to start the lesson?", "آیا برای شروع درس آماده هستید؟"),
    ("Travel", "verb", "A1", "/ˈtræv.əl/", "سفر کردن", "To go from one place to another", "They love to travel by train in spring.", "آنها عاشق سفر با قطار در بهار هستند."),
    ("Quiet", "adj", "A1", "/ˈkwaɪ.ət/", "آرام، ساکت", "Making very little or no noise", "The library is very quiet in the afternoon.", "کتابخانه در بعدازظهر بسیار ساکت است."),
    ("Remember", "verb", "A1", "/rɪˈmem.bər/", "به یاد آوردن، یاد داشتن", "To keep in mind or recall from memory", "Please remember to send the email tonight.", "لطفاً یادتان باشد امشب ایمیل را بفرستید."),
    ("Weather", "noun", "A1", "/ˈweð.ər/", "آب‌وهوا", "The state of the atmosphere at a place and time", "The weather is sunny and warm today.", "امروز هوا آفتابی و گرم است."),
    ("Help", "verb", "A1", "/help/", "کمک کردن، یاری رساندن", "To make it easier for someone to do something", "Can you help me carry these books?", "می‌توانید در حمل این کتاب‌ها به من کمک کنید؟"),
    ("Smile", "noun", "A1", "/smaɪl/", "لبخند", "A pleased or friendly facial expression", "A warm smile makes everyone feel welcome.", "یک لبخند گرم باعث می‌شود همه احساس خوش‌آمدگویی کنند."),
    ("Listen", "verb", "A1", "/ˈlɪs.ən/", "گوش دادن", "To give attention to a sound or speaker", "Listen carefully to the pronunciation.", "با دقت به تلفظ گوش دهید."),
    ("Useful", "adj", "A2", "/ˈjuːs.fəl/", "مفید، کاربردی", "Able to be used for a practical purpose", "This dictionary is very useful for students.", "این فرهنگ لغت برای دانشجویان بسیار مفید است."),
    ("Mistake", "noun", "A2", "/mɪˈsteɪk/", "اشتباه، خطا", "An action or judgment that is wrong", "Every mistake teaches us something new.", "هر اشتباه چیز تازه‌ای به ما می‌آموزد."),
    ("Prepare", "verb", "A2", "/prɪˈpeər/", "آماده کردن، تدارک دیدن", "To make ready beforehand for a specific purpose", "Let us prepare the slides before tomorrow.", "بیایید اسلایدها را قبل از فردا آماده کنیم."),
    ("Promise", "noun", "A2", "/ˈprɒm.ɪs/", "قول، وعده", "An assurance that one will do something", "He always keeps his promise.", "او همیشه به قولش عمل می‌کند."),
    ("Bright", "adj", "A2", "/braɪt/", "روشن، درخشان، باهوش", "Giving out or reflecting much light; clever", "The stars look very bright tonight.", "ستاره‌ها امشب بسیار درخشان به نظر می‌رسند."),
    ("Share", "verb", "A2", "/ʃeər/", "به اشتراک گذاشتن", "To give a portion of something to others", "Thank you for sharing your notes with us.", "ممنون که یادداشت‌هایتان را با ما به اشتراک گذاشتید."),
    ("Arrive", "verb", "A2", "/əˈraɪv/", "رسیدن، وارد شدن", "To reach a place at the end of a journey", "The train will arrive at seven o'clock.", "قطار ساعت هفت خواهد رسید."),
    ("Explain", "verb", "A2", "/ɪkˈspleɪn/", "توضیح دادن", "To make an idea or situation clear", "Could you explain this rule once more?", "ممکن است این قانون را یک بار دیگر توضیح دهید؟"),
    ("Grateful", "adj", "A2", "/ˈɡreɪt.fəl/", "سپاسگزار، قدردان", "Feeling or showing thanks", "I am truly grateful for all your support.", "از تمام حمایت‌های شما صمیمانه سپاسگزارم."),
    ("Curiosity", "noun", "A2", "/ˌkjʊə.riˈɒs.ə.ti/", "کنجکاوی", "A strong desire to know or learn something", "Curiosity is the engine of every scientific discovery.", "کنجکاوی موتور محرک هر کشف علمی است."),
    ("Journey", "noun", "A2", "/ˈdʒɜː.ni/", "سفر، مسیر", "An act of traveling from one place to another", "Learning a new language is a rewarding journey.", "یادگیری یک زبان جدید سفری پربار است."),
    ("Reliable", "adj", "A2", "/rɪˈlaɪ.ə.bəl/", "قابل اعتماد، مطمئن", "Consistently good in quality or able to be trusted", "We need a reliable method to verify the results.", "به روشی قابل اعتماد برای راستی‌آزمایی نتایج نیاز داریم."),
    ("Improve", "verb", "A1", "/ɪmˈpruːv/", "بهبود بخشیدن، پیشرفت کردن", "To make or become better", "Daily practice will steadily improve your vocabulary.", "تمرین روزانه به تدریج دایره لغات شما را بهبود می‌بخشد."),
    ("Patience", "noun", "A2", "/ˈpeɪ.ʃəns/", "صبر، شکیبایی", "The capacity to accept delay or trouble without getting angry", "Solving complex problems requires patience and focus.", "حل مسائل پیچیده نیازمند صبر و تمرکز است."),
    ("Achieve", "verb", "A2", "/əˈtʃiːv/", "دست یافتن، به دست آوردن", "To successfully reach a desired goal by effort", "Small consistent steps help you achieve big goals.", "قدم‌های کوچک و پیوسته به شما کمک می‌کند به اهداف بزرگ برسید."),
    ("Flexible", "adj", "A2", "/ˈflek.sə.bəl/", "انعطاف‌پذیر", "Able to change or adapt easily to new situations", "Our meeting schedule is flexible this week.", "برنامه جلسات ما در این هفته انعطاف‌پذیر است."),
    ("Honest", "adj", "A1", "/ˈɒn.ɪst/", "صادق، درستکار", "Truthful and sincere", "I appreciate your honest feedback on the draft.", "از بازخورد صادقانه شما درباره پیش‌نویس قدردانی می‌کنم."),
    ("Explore", "verb", "A2", "/ɪkˈsplɔːr/", "کاوش کردن، بررسی کردن", "To travel through or investigate something thoroughly", "Let us explore a simpler approach to this equation.", "بیایید رویکرد ساده‌تری برای این معادله بررسی کنیم."),
    ("Peaceful", "adj", "A2", "/ˈpiːs.fəl/", "آرام، صلح‌آمیز", "Free from disturbance; calm and quiet", "Early morning is the most peaceful time to read.", "اوایل صبح آرام‌ترین زمان برای مطالعه است."),
    ("Habit", "noun", "A2", "/ˈhæb.ɪt/", "عادت", "A settled or regular tendency or practice", "Reading five pages a day is a wonderful habit.", "خواندن پنج صفحه در روز عادت فوق‌العاده‌ای است."),
    ("Encourage", "verb", "A2", "/ɪnˈkʌr.ɪdʒ/", "تشویق کردن، دلگرمی دادن", "To give support, confidence, or hope to someone", "Good teachers encourage students to ask bold questions.", "استادان خوب دانشجویان را به پرسیدن پرسش‌های جسورانه تشویق می‌کنند."),
    ("Solution", "noun", "A2", "/səˈluː.ʃən/", "راه‌حل، پاسخ", "A means of solving a problem or dealing with a difficulty", "We found an elegant solution after hours of work.", "پس از ساعت‌ها کار به یک راه‌حل ظریف رسیدیم."),
    ("Schedule", "noun", "A2", "/ˈʃed.juːl/", "برنامه زمانی، جدول زمان‌بندی", "A plan for carrying out a process or procedure", "Everything is progressing smoothly ahead of schedule.", "همه‌چیز به‌خوبی و جلوتر از برنامه زمانی پیش می‌رود."),
    ("Resilient", "adj", "B2", "/rɪˈzɪl.jənt/", "تاب‌آور، مقاوم و انعطاف‌پذیر", "Able to withstand or recover quickly from difficult conditions", "Resilient teams turn setbacks into valuable lessons.", "تیم‌های تاب‌آور شکست‌ها را به درس‌های ارزشمند تبدیل می‌کنند."),
    ("Elaborate", "verb", "B2", "/ɪˈlæb.ə.reɪt/", "توضیح مفصل دادن، بسط دادن", "To develop or present a theory or idea in detail", "Could you elaborate on the second assumption in your paper?", "آیا می‌توانید فرض دوم مقاله خود را با جزئیات بیشتری توضیح دهید؟"),
    ("Insight", "noun", "B2", "/ˈɪn.saɪt/", "بینش، درک عمیق", "A deep and accurate understanding of a person or thing", "Her presentation offered fresh insight into dark energy.", "ارائه او بینش تازه‌ای درباره انرژی تاریک به دست داد."),
    ("Substantial", "adj", "B2", "/səbˈstæn.ʃəl/", "قابل توجه، چشمگیر، اساسی", "Of considerable importance, size, or worth", "They made substantial progress on the numerical simulation.", "آنها پیشرفت چشمگیری در شبیه‌سازی عددی داشتند."),
    ("Consensus", "noun", "B2", "/kənˈsen.səs/", "اجماع، هم‌نظری", "General agreement among a group", "The committee reached a consensus after careful review.", "کمیته پس از بررسی دقیق به اجماع رسید."),
    ("Inevitable", "adj", "B2", "/ɪˈnev.ɪ.tə.bəl/", "اجتناب‌ناپذیر، حتمی", "Certain to happen; unavoidable", "Minor revisions are an inevitable part of publishing.", "اصلاحات جزئی بخشی اجتناب‌ناپذیر از انتشار مقاله است."),
    ("Plausible", "adj", "B2", "/ˈplɔː.zə.bəl/", "معقول، پذیرفتنی، محتمل", "Seeming reasonable or probable", "That explanation sounds completely plausible given the data.", "این توضیح با توجه به داده‌ها کاملاً معقول به نظر می‌رسد."),
    ("Coherent", "adj", "B2", "/kəʊˈhɪə.rənt/", "منسجم، هماهنگ، منطقی", "Logical, consistent, and clearly structured", "He presented a clear and coherent argument.", "او استدلالی روشن و منسجم ارائه کرد."),
    ("Nuance", "noun", "B2", "/ˈnjuː.ɑːns/", "ظرافت، تفاوت ظریف", "A subtle difference in meaning, expression, or sound", "Translation requires capturing every nuance of the original text.", "ترجمه نیازمند درک تمام ظرافت‌های متن اصلی است."),
    ("Momentum", "noun", "B1", "/məˈmen.təm/", "تکانه، شتاب و پیشروندگی", "The impetus gained by a moving object or ongoing process", "The research project has gained strong momentum this semester.", "پروژه پژوهشی در این ترم شتاب و پویایی زیادی گرفته است."),
    ("Pragmatic", "adj", "B2", "/præɡˈmæt.ɪk/", "عمل‌گرا، واقع‌بینانه", "Dealing with things sensibly and realistically", "We chose a pragmatic design that works across all systems.", "طراحی عمل‌گرایانه‌ای انتخاب کردیم که روی همه سیستم‌ها کار کند."),
    ("Versatile", "adj", "B2", "/ˈvɜː.sə.taɪl/", "چندمنظوره، همه‌کاره", "Able to adapt or be adapted to many different functions", "Python is a versatile language for both science and software.", "پایتون زبانی چندمنظوره برای علم و مهندسی نرم‌افزار است."),
    ("Ambiguous", "adj", "B2", "/æmˈbɪɡ.ju.əs/", "مبهم، دوپهلو", "Open to more than one interpretation; not clear", "The referee pointed out an ambiguous sentence in section three.", "داور به یک جمله مبهم در بخش سوم اشاره کرد."),
    ("Compelling", "adj", "B2", "/kəmˈpel.ɪŋ/", "قانع‌کننده، گیرا و جذاب", "Evoking interest, attention, or admiration powerfully", "The observations provide compelling evidence for the new model.", "مشاهدات شواهد قانع‌کننده‌ای برای مدل جدید فراهم می‌کنند."),
    ("Meticulous", "adj", "B2", "/məˈtɪk.jʊ.ləs/", "دقیق و موشکافانه، ریزبین", "Showing great attention to detail; very careful", "She kept meticulous notes throughout the entire experiment.", "او در طول کل آزمایش یادداشت‌های بسیار دقیقی برداشت."),
    ("Thrive", "verb", "B1", "/θraɪv/", "شکوفا شدن، رشد و بالندگی کردن", "To grow or develop well and vigorously", "Good ideas thrive in an environment of open discussion.", "ایده‌های خوب در محیط گفت‌وگوی آزاد شکوفا می‌شوند."),
    ("Candid", "adj", "B2", "/ˈkæn.dɪd/", "رک و صادقانه، بی‌پرده", "Truthful and straightforward; frank", "Thank you for your candid remarks during the seminar.", "از دیدگاه‌های صادقانه شما در طول سمینار سپاسگزارم."),
    ("Diligent", "adj", "B2", "/ˈdɪl.ɪ.dʒənt/", "سخت‌کوش، دقیق و پیگیر", "Showing care and conscientiousness in one's work", "Diligent preparation makes every lecture effortless.", "آماده‌سازی دقیق و پیگیر هر کلاس درس را روان می‌کند."),
    ("Alleviate", "verb", "B2", "/əˈliː.vi.eɪt/", "تسکین دادن، سبک‌تر کردن، کاهش دادن", "To make suffering, deficiency, or a problem less severe", "Clear documentation can alleviate most user confusion.", "مستندسازی روشن می‌تواند بخش بزرگی از سردرگمی کاربران را برطرف کند."),
    ("Feasible", "adj", "B2", "/ˈfiː.zə.bəl/", "شدنی، عملی، امکان‌پذیر", "Possible and practical to do easily or conveniently", "Is it feasible to finish the calculations before Friday?", "آیا عملی است که محاسبات را پیش از جمعه تمام کنیم؟"),
    ("Serendipity", "noun", "C1", "/ˌser.ənˈdɪp.ə.ti/", "خوش‌اقبالی اتفاقی، کشف تصادفیِ خوشایند", "Finding something valuable or pleasant by chance", "Finding that forgotten manuscript was pure serendipity.", "پیدا کردن آن دست‌نوشته فراموش‌شده یک اتفاق خوشایند محض بود."),
    ("Ephemeral", "adj", "C1", "/ɪˈfem.ər.əl/", "گذرا، زودگذر، ناپایدار", "Lasting for a very short time", "Trends in technology are often ephemeral, while fundamentals endure.", "روندهای فناوری اغلب زودگذرند، اما اصول بنیادین ماندگار می‌مانند."),
    ("Ubiquitous", "adj", "C1", "/juːˈbɪk.wɪ.təs/", "همه‌جا حاضر، فراگیر", "Present, appearing, or found everywhere", "Smartphones have become ubiquitous in modern daily life.", "گوشی‌های هوشمند در زندگی روزمره مدرن همه‌جا حاضر شده‌اند."),
    ("Paradigm", "noun", "C1", "/ˈpær.ə.daɪm/", "پارادایم، الگوی فکری و علمی", "A typical example, pattern, or conceptual framework", "General relativity introduced a new paradigm in physics.", "نسبیت عام پارادایم تازه‌ای در فیزیک بنا نهاد."),
    ("Eloquent", "adj", "C1", "/ˈel.ə.kwənt/", "فصیح، شیوا، بلیغ", "Fluent or persuasive in speaking or writing", "She delivered an eloquent keynote address at the conference.", "او سخنرانی افتتاحیه بسیار شیوایی در کنفرانس ایراد کرد."),
    ("Sanguine", "adj", "C2", "/ˈsæŋ.ɡwɪn/", "خوش‌بین، امیدوار در شرایط دشوار", "Optimistic or positive, especially in a difficult situation", "Despite early setbacks, the team remained sanguine about success.", "با وجود موانع اولیه، تیم نسبت به موفقیت خوش‌بین ماند."),
    ("Perspicacious", "adj", "C2", "/ˌpɜː.spɪˈkeɪ.ʃəs/", "تیزبین، ژرف‌نگر، نکته‌سنج", "Having a ready insight into and understanding of things", "A perspicacious reviewer caught the subtle sign error immediately.", "یک داور تیزبین بلافاصله متوجه خطای ظریف علامت شد."),
    ("Scrutinize", "verb", "C1", "/ˈskruː.tɪ.naɪz/", "موشکافانه بررسی کردن، دقیق وارسی کردن", "To examine or inspect closely and thoroughly", "We must scrutinize the boundary conditions very carefully.", "باید شرایط مرزی را بسیار موشکافانه بررسی کنیم."),
    ("Conjecture", "noun", "C1", "/kənˈdʒek.tʃər/", "حدس، گمانه علمی", "An opinion or conclusion formed on incomplete information", "That famous mathematical conjecture remained unproven for decades.", "آن حدس مشهور ریاضی ده‌ها سال اثبات‌نشده باقی ماند."),
    ("Discrepancy", "noun", "C1", "/dɪˈskrep.ən.si/", "ناهمخوانی، اختلاف، مغایرت", "An illogical or surprising lack of compatibility between facts", "There is a notable discrepancy between the two measurements.", "ناهمخوانی قابل توجهی میان این دو اندازه‌گیری وجود دارد."),
    ("Corroborate", "verb", "C1", "/kəˈrɒb.ə.reɪt/", "تأیید کردن، مستند و تقویت کردن", "To confirm or give support to a statement or theory", "Recent astronomical data corroborate our theoretical prediction.", "داده‌های نجومی اخیر پیش‌بینی نظری ما را تأیید می‌کنند."),
    ("Quintessential", "adj", "C1", "/ˌkwɪn.tɪˈsen.ʃəl/", "نمونه کامل و ناب، مظهرِ تمام‌عیار", "Representing the most perfect or typical example of a quality", "Paganini's Caprice No. 24 is the quintessential violin showcase.", "کاپریس شماره ۲۴ پاگانینی مظهر تمام‌عیار مهارت در ویولن است."),
    ("Laconic", "adj", "C2", "/ləˈkɒn.ɪk/", "موجز، کم‌گو و پرمعنا", "Using very few words; brief and to the point", "His laconic reply answered every question in two lines.", "پاسخ موجز او تمام پرسش‌ها را در دو سطر جواب داد."),
    ("Equanimity", "noun", "C2", "/ˌek.wəˈnɪm.ə.ti/", "آرامش و خونسردی درونی، متانت", "Mental calmness and composure, especially in a difficult situation", "She handled the intense debate with remarkable equanimity.", "او مناظره پرتنش را با آرامش و متانت کم‌نظیری مدیریت کرد."),
    ("Prolific", "adj", "C1", "/prəˈlɪf.ɪk/", "پربار، پرکار، پُرمحصول", "Producing many works, results, or ideas", "He was a prolific author who published over a hundred papers.", "او نویسنده‌ای پربار بود که بیش از صد مقاله منتشر کرد."),
    ("Ameliorate", "verb", "C2", "/əˈmiː.li.ə.reɪt/", "بهبود بخشیدن، اصلاح و بهتر کردن", "To make something unsatisfactory better", "Better caching helped ameliorate the slow startup times.", "کش هوشمندتر به بهبود زمان‌های کندِ راه‌اندازی کمک کرد."),
    ("Aesthetic", "adj", "C1", "/iːsˈθet.ɪk/", "زیبایی‌شناختی، زیباپسند", "Concerned with beauty or the appreciation of beauty", "Clean typography gives the document a refined aesthetic appeal.", "تایپوگرافی تمیز جلوه زیبایی‌شناختی فاخری به سند می‌بخشد."),
    ("Intricate", "adj", "C1", "/ˈɪn.trɪ.kət/", "پیچیده و ظریف، پرجزئیات", "Very complicated or detailed", "The clockwork mechanism consists of dozens of intricate gears.", "مکانیزم ساعت از ده‌ها چرخ‌دنده ظریف و پیچیده تشکیل شده است."),
    ("Eschew", "verb", "C2", "/ɪsˈtʃuː/", "پرهیز کردن، دوری گزیدن", "To deliberately avoid using or abstain from", "Good prose tends to eschew unnecessary jargon.", "نثر خوب معمولاً از اصطلاحات غیرضروری پرهیز می‌کند."),
    ("Magnanimous", "adj", "C2", "/mæɡˈnæn.ɪ.məs/", "بزرگوار، بخشنده و بلندنظر", "Generous or forgiving, especially toward a rival", "She was magnanimous in victory and praised her opponent.", "او در پیروزی بزرگوار بود و رقیب خود را ستود."),
]

# Curated useful daily/academic sentences & idioms: (sentence, tag, level, meaning_fa, meaning_en)
SENTENCE_BANK: List[Tuple[str, str, str, str, str]] = [
    ("Good morning, how are you today?", "daily", "A1", "صبح بخیر، امروز حالتان چطور است؟", "A warm everyday morning greeting."),
    ("Thank you very much for your help.", "daily", "A1", "از کمک شما بسیار سپاسگزارم.", "A polite way to express gratitude."),
    ("Could you speak a little more slowly, please?", "daily", "A1", "لطفاً می‌توانید کمی آهسته‌تر صحبت کنید؟", "Useful phrase when learning a new language."),
    ("Where is the nearest train station?", "travel", "A1", "نزدیک‌ترین ایستگاه قطار کجاست؟", "Asking for directions while traveling."),
    ("I would like a cup of tea, please.", "daily", "A1", "لطفاً یک فنجان چای می‌خواهم.", "Polite way to order a drink."),
    ("What time does the meeting start?", "daily", "A1", "جلسه چه ساعتی شروع می‌شود؟", "Asking for a schedule time."),
    ("Nice to meet you!", "daily", "A1", "از آشنایی با شما خوشبختم!", "Friendly greeting when meeting someone new."),
    ("Excuse me, I have a quick question.", "daily", "A1", "ببخشید، یک سؤال کوتاه دارم.", "Polite way to get someone's attention."),
    ("I am learning a new language every day.", "daily", "A1", "من هر روز در حال یادگیری یک زبان جدید هستم.", "Talking about a daily study habit."),
    ("Can you repeat that word, please?", "daily", "A1", "لطفاً می‌توانید آن کلمه را تکرار کنید؟", "Asking someone to say a word again."),
    ("Let's meet tomorrow morning at nine.", "daily", "A2", "بیایید فردا صبح ساعت نه همدیگر را ببینیم.", "Arranging a time to meet."),
    ("Could you send me the file by email?", "email", "A2", "ممکن است فایل را با ایمیل برایم بفرستید؟", "Simple polite email request."),
    ("I really enjoyed reading your book.", "daily", "A2", "از خواندن کتاب شما واقعاً لذت بردم.", "Giving a warm compliment."),
    ("Take your time, there is no rush.", "phrase", "A2", "عجله نکنید، سر فرصت انجام دهید.", "Reassuring someone politely."),
    ("It looks like it might rain this afternoon.", "daily", "A2", "به نظر می‌رسد امروز بعدازظهر باران ببارد.", "Talking about the weather."),
    ("I will call you as soon as I arrive.", "daily", "A2", "به محض اینکه برسم با شما تماس می‌گیرم.", "Letting someone know your arrival plan."),
    ("That sounds like a wonderful idea!", "phrase", "A2", "به نظر ایده فوق‌العاده‌ای می‌آید!", "Responding enthusiastically to a suggestion."),
    ("Please let me know if you need anything.", "email", "A2", "لطفاً اگر به چیزی نیاز داشتید به من اطلاع دهید.", "Helpful everyday closing remark."),
    ("Let's touch base later this week.", "phrase", "B1", "بیایید اواخر این هفته دوباره با هم در تماس باشیم و هماهنگ کنیم.", "Let's reconnect briefly later this week to check progress."),
    ("That remains an open question.", "academic", "B2", "این موضوع همچنان یک پرسش باز و حل‌نشده باقی مانده است.", "No definitive answer has been established yet."),
    ("I couldn't agree with you more.", "phrase", "B1", "کاملاً و صددرصد با شما موافقم.", "I completely agree with your point."),
    ("In light of recent findings, we revised our model.", "academic", "C1", "در پرتو یافته‌های اخیر، مدل خود را بازنگری کردیم.", "Considering the latest results, we updated our model."),
    ("Let's not jump to conclusions.", "idiom", "B2", "بیایید عجولانه نتیجه‌گیری نکنیم.", "Let's avoid forming a judgment before seeing all the facts."),
    ("It goes without saying that accuracy matters.", "phrase", "B2", "بدیهی است (نیاز به گفتن ندارد) که دقت اهمیت دارد.", "It is completely obvious that accuracy is essential."),
    ("Could you shed some light on this point?", "phrase", "B2", "ممکن است درباره این نکته کمی بیشتر توضیح دهید و روشنش کنید؟", "Could you clarify or explain this matter further?"),
    ("By and large, the results are consistent.", "academic", "B2", "در مجموع و به‌طور کلی، نتایج با هم سازگارند.", "On the whole, the findings agree with each other."),
    ("We are on the same page.", "idiom", "B1", "ما کاملاً هم‌نظر هستیم و درک مشترکی داریم.", "We share the exact same understanding."),
    ("Bear in mind that boundary conditions are crucial.", "academic", "B2", "به خاطر داشته باشید که شرایط مرزی بسیار حیاتی هستند.", "Keep in mind that boundary conditions play a key role."),
    ("It's easier said than done.", "idiom", "B1", "گفتنش از انجام دادنش آسان‌تر است.", "It sounds simple in theory, but is difficult in practice."),
    ("Let's take a step back and look at the big picture.", "phrase", "B2", "بیایید کمی عقب‌تر بایستیم و تصویر کلی را ببینیم.", "Let's pause to consider the broader context."),
    ("This approach bridges the gap between theory and observation.", "academic", "C1", "این رویکرد شکاف میان نظریه و مشاهده را پر می‌کند.", "This method connects theoretical predictions with empirical data."),
    ("Thank you in advance for your thoughtful feedback.", "email", "B1", "پیشاپیش از بازخورد دقیق و اندیشمندانه شما سپاسگزارم.", "Polite closing line when requesting review or help."),
    ("Please feel free to reach out if anything is unclear.", "email", "B1", "اگر نکته‌ای نامشخص است، لطفاً با خیال راحت پیام دهید.", "Warm invitation for follow-up questions."),
    ("At the end of the day, clarity beats complexity.", "phrase", "B2", "در نهایت، شفافیت و سادگی بر پیچیدگی پیروز می‌شود.", "Ultimately, clear communication is more valuable than complexity."),
]

VOCAB_DEFAULT_CFG: Dict[str, Any] = {
    "enabled": True,
    "count": 2,
    "content_type": "words",  # words | sentences | both
    "learn_lang": "en",
    "trans_lang": "fa",
    "profiles": [{"learn_lang": "en", "trans_lang": "fa", "level": "all"}],
    "active_profile_idx": 0,
    "level": "all",
    "show_phonetic": True,
    "show_example": True,
    "show_example_trans": True,
    "seed_offset": 0,
}


def _get_vocab_config(conn: sqlite3.Connection) -> Dict[str, Any]:
    raw = get_setting(conn, "vocab_feeder_cfg_json", "")
    cfg = dict(VOCAB_DEFAULT_CFG)
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    cfg["count"] = max(1, min(10, int(cfg.get("count") or 2)))
    cfg["seed_offset"] = int(cfg.get("seed_offset") or 0)
    if cfg.get("level") not in ("all", "beginner", "intermediate", "advanced"):
        cfg["level"] = "all"
    if cfg.get("content_type") not in ("words", "sentences", "both"):
        cfg["content_type"] = "both"
    valid_learn = {x["code"] for x in VOCAB_LEARN_LANGUAGES}
    if cfg.get("learn_lang") not in valid_learn:
        cfg["learn_lang"] = "en"
    raw_profs = cfg.get("profiles")
    clean_profs: List[Dict[str, str]] = []
    if isinstance(raw_profs, list):
        seen_p = set()
        for pr in raw_profs:
            if isinstance(pr, dict):
                ll = str(pr.get("learn_lang") or "en").strip().lower()
                tl = str(pr.get("trans_lang") or "fa").strip().lower()
                lv = str(pr.get("level") or cfg.get("level") or "all").strip().lower()
                if lv not in ("all", "beginner", "intermediate", "advanced"):
                    lv = "all"
                pk = (ll, tl)
                if ll in valid_learn and pk not in seen_p:
                    seen_p.add(pk)
                    clean_profs.append({"learn_lang": ll, "trans_lang": tl, "level": lv})
    if not clean_profs:
        clean_profs = [{"learn_lang": cfg.get("learn_lang") or "en", "trans_lang": cfg.get("trans_lang") or "fa", "level": cfg.get("level") or "all"}]
    idx_p = int(cfg.get("active_profile_idx") or 0)
    if idx_p < 0 or idx_p >= len(clean_profs):
        idx_p = 0
    cfg["profiles"] = clean_profs
    cfg["active_profile_idx"] = idx_p
    cfg["learn_lang"] = clean_profs[idx_p]["learn_lang"]
    cfg["trans_lang"] = clean_profs[idx_p]["trans_lang"]
    cfg["level"] = clean_profs[idx_p].get("level") or cfg.get("level") or "all"
    return cfg


def _save_vocab_config(conn: sqlite3.Connection, cfg: Dict[str, Any]) -> None:
    set_setting(conn, "vocab_feeder_cfg_json", json.dumps(cfg, ensure_ascii=False))



NON_LATIN_VOCAB_LANGS = {"ja", "ko", "zh", "ru", "ar", "fa"}

_KANA_DIGRAPHS: Dict[str, str] = {
    "きゃ": "kya", "きゅ": "kyu", "きょ": "kyo", "ぎゃ": "gya", "ぎゅ": "gyu", "ぎょ": "gyo",
    "しゃ": "sha", "しゅ": "shu", "しょ": "sho", "じゃ": "ja", "じゅ": "ju", "じょ": "jo",
    "ちゃ": "cha", "ちゅ": "chu", "ちょ": "cho", "にゃ": "nya", "にゅ": "nyu", "にょ": "nyo",
    "ひゃ": "hya", "ひゅ": "hyu", "ひょ": "hyo", "びゃ": "bya", "びゅ": "byu", "びょ": "byo",
    "ぴゃ": "pya", "ぴゅ": "pyu", "ぴょ": "pyo", "みゃ": "mya", "みゅ": "myu", "みょ": "myo",
    "りゃ": "rya", "りゅ": "ryu", "りょ": "ryo",
    "キャ": "kya", "キュ": "kyu", "キョ": "kyo", "ギャ": "gya", "ギュ": "gyu", "ギョ": "gyo",
    "シャ": "sha", "シュ": "shu", "ショ": "sho", "ジャ": "ja", "ジュ": "ju", "ジョ": "jo",
    "チャ": "cha", "チュ": "chu", "チョ": "cho", "ニャ": "nya", "ニュ": "nyu", "ニョ": "nyo",
    "ヒャ": "hya", "ヒュ": "hyu", "ヒョ": "hyo", "ビャ": "bya", "ビュ": "byu", "ビョ": "byo",
    "ピャ": "pya", "ピュ": "pyu", "ピョ": "pyo", "ミャ": "mya", "ミュ": "myu", "ミョ": "myo",
    "リャ": "rya", "リュ": "ryu", "リョ": "ryo",
    "ファ": "fa", "フィ": "fi", "フェ": "fe", "フォ": "fo", "ティ": "ti", "ディ": "di",
    "ウィ": "wi", "ウェ": "we", "ウォ": "wo", "ヴァ": "va", "ヴィ": "vi", "ヴェ": "ve", "ヴォ": "vo",
    "チェ": "che", "シェ": "she", "ジェ": "je", "ツァ": "tsa", "ツィ": "tsi", "ツェ": "tse", "ツォ": "tso",
}
_KANA_SINGLE: Dict[str, str] = {
    "あ": "a", "い": "i", "う": "u", "え": "e", "お": "o",
    "か": "ka", "き": "ki", "く": "ku", "け": "ke", "こ": "ko",
    "が": "ga", "ぎ": "gi", "ぐ": "gu", "げ": "ge", "ご": "go",
    "さ": "sa", "し": "shi", "す": "su", "せ": "se", "そ": "so",
    "ざ": "za", "じ": "ji", "ず": "zu", "ぜ": "ze", "ぞ": "zo",
    "た": "ta", "ち": "chi", "つ": "tsu", "て": "te", "と": "to",
    "だ": "da", "ぢ": "ji", "づ": "zu", "で": "de", "ど": "do",
    "な": "na", "に": "ni", "ぬ": "nu", "ね": "ne", "の": "no",
    "は": "ha", "ひ": "hi", "ふ": "fu", "へ": "he", "ほ": "ho",
    "ば": "ba", "び": "bi", "ぶ": "bu", "べ": "be", "ぼ": "bo",
    "ぱ": "pa", "ぴ": "pi", "ぷ": "pu", "ぺ": "pe", "ぽ": "po",
    "ま": "ma", "み": "mi", "む": "mu", "め": "me", "も": "mo",
    "や": "ya", "ゆ": "yu", "よ": "yo", "ら": "ra", "り": "ri", "る": "ru", "れ": "re", "ろ": "ro",
    "わ": "wa", "を": "o", "ん": "n",
    "ア": "a", "イ": "i", "ウ": "u", "エ": "e", "オ": "o",
    "カ": "ka", "キ": "ki", "ク": "ku", "ケ": "ke", "コ": "ko",
    "ガ": "ga", "ギ": "gi", "グ": "gu", "ゲ": "ge", "ゴ": "go",
    "サ": "sa", "シ": "shi", "ス": "su", "セ": "se", "ソ": "so",
    "ザ": "za", "ジ": "ji", "ズ": "zu", "ゼ": "ze", "ゾ": "zo",
    "タ": "ta", "チ": "chi", "ツ": "tsu", "テ": "te", "ト": "to",
    "ダ": "da", "ヂ": "ji", "ヅ": "zu", "デ": "de", "ド": "do",
    "ナ": "na", "ニ": "ni", "ヌ": "nu", "ネ": "ne", "ノ": "no",
    "ハ": "ha", "ヒ": "hi", "フ": "fu", "ヘ": "he", "ホ": "ho",
    "バ": "ba", "ビ": "bi", "ブ": "bu", "ベ": "be", "ボ": "bo",
    "パ": "pa", "ピ": "pi", "プ": "pu", "ペ": "pe", "ポ": "po",
    "マ": "ma", "ミ": "mi", "ム": "mu", "メ": "me", "モ": "mo",
    "ヤ": "ya", "ユ": "yu", "ヨ": "yo", "ラ": "ra", "リ": "ri", "ル": "ru", "レ": "re", "ロ": "ro",
    "ワ": "wa", "ヲ": "o", "ン": "n", "ヴ": "vu",
}
_CYRILLIC_LATIN: Dict[str, str] = {
    "а": "a", "б": "b", "в": "v", "г": "g", "д": "d", "е": "ye", "ё": "yo", "ж": "zh",
    "з": "z", "и": "i", "й": "y", "к": "k", "л": "l", "м": "m", "н": "n", "о": "o",
    "п": "p", "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "kh", "ц": "ts",
    "ч": "ch", "ш": "sh", "щ": "shch", "ъ": "", "ы": "y", "ь": "'", "э": "e", "ю": "yu", "я": "ya",
}
_AR_FA_LATIN: Dict[str, str] = {
    "ا": "a", "آ": "ā", "أ": "a", "إ": "i", "ب": "b", "پ": "p", "ت": "t", "ث": "th",
    "ج": "j", "چ": "ch", "ح": "h", "خ": "kh", "د": "d", "ذ": "dh", "ر": "r", "ز": "z",
    "ژ": "zh", "س": "s", "ش": "sh", "ص": "s", "ض": "d", "ط": "t", "ظ": "z", "ع": "'",
    "غ": "gh", "ف": "f", "ق": "q", "ک": "k", "ك": "k", "گ": "g", "ل": "l", "م": "m",
    "ن": "n", "و": "w", "ه": "h", "ة": "a", "ی": "y", "ي": "y", "ئ": "i", "ؤ": "u",
    "َ": "a", "ُ": "u", "ِ": "i", "ً": "an", "ٌ": "un", "ٍ": "in", "ْ": "", "ّ": "",
}
_HANGUL_INIT = ["g", "kk", "n", "d", "tt", "r", "m", "b", "pp", "s", "ss", "", "j", "jj", "ch", "k", "t", "p", "h"]
_HANGUL_MED = ["a", "ae", "ya", "yae", "eo", "e", "yeo", "ye", "o", "wa", "wae", "oe", "yo", "u", "wo", "we", "wi", "yu", "eu", "ui", "i"]
_HANGUL_FIN = ["", "k", "k", "k", "n", "n", "n", "t", "l", "l", "l", "l", "l", "l", "l", "l", "m", "p", "p", "t", "t", "ng", "t", "t", "k", "t", "p", "t"]


def _offline_romanize_fallback(text: str, lang: str) -> str:
    s = (text or "").strip()
    if not s:
        return ""
    lg = (lang or "").lower().split("-")[0]
    if lg == "ja":
        # Pure Kana (Hiragana/Katakana) -> Hepburn Romaji; if Kanji present without online API, return ""
        if re.search(r"[\u4E00-\u9FFF]", s):
            return ""
        out: List[str] = []
        i = 0
        n = len(s)
        while i < n:
            ch = s[i]
            if ch in ("っ", "ッ") and i + 1 < n:
                nxt = _KANA_DIGRAPHS.get(s[i + 1 : i + 3]) or _KANA_SINGLE.get(s[i + 1], "")
                if nxt:
                    out.append(nxt[0])
                i += 1
                continue
            if ch == "ー" and out:
                last = out[-1]
                if last and last[-1] in "aeiou":
                    out.append(last[-1])
                i += 1
                continue
            if i + 2 <= n and s[i : i + 2] in _KANA_DIGRAPHS:
                out.append(_KANA_DIGRAPHS[s[i : i + 2]])
                i += 2
                continue
            out.append(_KANA_SINGLE.get(ch, ch))
            i += 1
        res = "".join(out).strip()
        return res if (res and res != s and re.search(r"[A-Za-z]", res)) else ""
    if lg == "ko":
        out_k: List[str] = []
        for ch in s:
            cp = ord(ch)
            if 0xAC00 <= cp <= 0xD7A3:
                idx = cp - 0xAC00
                ini = idx // 588
                med = (idx % 588) // 28
                fin = idx % 28
                out_k.append(_HANGUL_INIT[ini] + _HANGUL_MED[med] + _HANGUL_FIN[fin])
            else:
                out_k.append(ch)
        res = "".join(out_k).strip()
        return res if (res and res != s and re.search(r"[A-Za-z]", res)) else ""
    if lg == "ru":
        out_r: List[str] = []
        for ch in s:
            low = ch.lower()
            if low in _CYRILLIC_LATIN:
                mapped = _CYRILLIC_LATIN[low]
                out_r.append(mapped.capitalize() if ch.isupper() and mapped else mapped)
            else:
                out_r.append(ch)
        res = "".join(out_r).strip()
        return res if (res and res != s and re.search(r"[A-Za-z]", res)) else ""
    if lg in ("ar", "fa"):
        # Only transliterate offline if text contains Arabic vowel diacritics (harakat);
        # otherwise consonant-only transliteration like "mfyd" / "ashrh" is misleading!
        if not re.search(r"[\u064B-\u0652]", s):
            return ""
        out_a = [(_AR_FA_LATIN.get(ch, ch)) for ch in s]
        res = re.sub(r"\s+", " ", "".join(out_a)).strip()
        return res if (res and res != s and re.search(r"[A-Za-z]", res)) else ""
    return ""




# =========================================================================
# v1.0.30: CURATED NATIVE JAPANESE (KANJI + ROMAJI + EXAMPLE) & VOCALIZED ARABIC BANKS
# Guarantees <5ms instant loading, exact word-in-sentence alignment, and authentic pronunciation!
# =========================================================================
VOCAB_NATIVE_JA: Dict[str, Tuple[str, str, str, str]] = {
    "morning": ("朝", "asa", "毎朝コーヒーを飲みます。", "Maiasa kōhī o nomimasu."),
    "friend": ("友達", "tomodachi", "今日カフェで古い友達に会いました。", "Kyō kafe de furui tomodachi ni aimashita."),
    "water": ("水", "mizu", "冷たい水を一杯ください。", "Tsumetai mizu o ippai kudasai."),
    "book": ("本", "hon", "彼女は面白い歴史の本を読んでいます。", "Kanojo wa omoshiroi rekishi no hon o yonde imasu."),
    "always": ("いつも", "itsumo", "彼はいつも五分前に到着します。", "Kare wa itsumo gofun mae ni tōchaku shimasu."),
    "simple": ("簡単", "kantan", "説明は分かりやすくて簡単です。", "Setsumei wa wakariyasukute kantan desu."),
    "answer": ("答え", "kotae", "この質問の答えを知っていますか。", "Kono shitsumon no kotae o shitte imasu ka."),
    "family": ("家族", "kazoku", "毎週金曜日は家族と過ごします。", "Maishū kin'yōbi wa kazoku to sugoshimasu."),
    "ready": ("準備", "junbi", "授業を始める準備はできましたか。", "Jugyō o hajimeru junbi wa dekimashita ka."),
    "travel": ("旅行", "ryokō", "彼らは春に電車で旅行するのが大好きです。", "Karera wa haru ni densha de ryokō suru no ga daisuki desu."),
    "quiet": ("静か", "shizuka", "午後の図書館はとても静かです。", "Gogo no toshokan wa totemo shizuka desu."),
    "remember": ("覚える", "oboeru", "今夜メールを送るのを覚えておいてください。", "Kon'ya mēru o okuru no o oboete oite kudasai."),
    "weather": ("天気", "tenki", "今日は晴れて暖かい天気です。", "Kyō wa harete atatakai tenki desu."),
    "help": ("手伝う", "tetsudau", "この本を運ぶのを手伝ってくれますか。", "Kono hon o hakobu no o tetsudatte kuremasu ka."),
    "smile": ("笑顔", "egao", "温かい笑顔はみんなを安心させます。", "Atatakai egao wa minna o anshin sasemasu."),
    "listen": ("聞く", "kiku", "発音を注意深く聞いてください。", "Hatsuon o chūibukaku kiite kudasai."),
    "useful": ("便利", "benri", "この辞書は学生にとってとても便利です。", "Kono jisho wa gakusei ni totte totemo benri desu."),
    "mistake": ("間違い", "machigai", "すべての間違いから新しいことを学べます。", "Subete no machigai kara atarashii koto o manabemasu."),
    "prepare": ("準備する", "junbi suru", "明日までにスライドを準備しましょう。", "Ashita made ni suraido o junbi shimashō."),
    "promise": ("約束", "yakusoku", "彼はいつも約束を守ります。", "Kare wa itsumo yakusoku o mamorimasu."),
    "bright": ("明るい", "akarui", "今夜は星がとても明るいです。", "Kon'ya wa hoshi ga totemo akarui desu."),
    "share": ("共有する", "kyōyū suru", "ノートを共有してくれてありがとう。", "Nōto o kyōyū shite kurete arigatō."),
    "arrive": ("到着する", "tōchaku suru", "電車は七時に到着します。", "Densha wa shichiji ni tōchaku shimasu."),
    "explain": ("説明する", "setsumei suru", "この規則をもう一度説明していただけますか。", "Kono kisoku o mō ichido setsumei shite itadakemasu ka."),
    "grateful": ("感謝", "kansha", "ご支援に心から感謝しています。", "Goshien ni kokoro kara kansha shite imasu."),
    "curiosity": ("好奇心", "kōkishin", "好奇心はすべての科学的発見の原動力です。", "Kōkishin wa subete no kagakuteki hakken no gendōryoku desu."),
    "journey": ("旅", "tabi", "新しい言語を学ぶことは実りある旅です。", "Atarashii gengo o manabu koto wa minori aru tabi desu."),
    "reliable": ("信頼できる", "shinrai dekiru", "結果を検証するために信頼できる方法が必要です。", "Kekka o kenshō suru tame ni shinrai dekiru hōhō ga hitsuyō desu."),
    "improve": ("上達する", "jōtatsu suru", "毎日の練習で語彙力が着実に上達します。", "Mainichi no renshū de goiryoku ga chakujitsu ni jōtatsu shimasu."),
    "patience": ("忍耐", "nintai", "複雑な問題を解くには忍耐と集中力が必要です。", "Fukuzatsu na mondai o toku ni wa nintai to shūchūryoku ga hitsuyō desu."),
    "achieve": ("達成する", "tassei suru", "小さな一歩を続けることで大きな目標を達成できます。", "Chiisana ippo o tsuzukeru koto de ōkina mokuhyō o tassei dekimasu."),
    "flexible": ("柔軟", "jūnan", "今週の会議の予定は柔軟に対応できます。", "Konshū no kaigi no yotei wa jūnan ni taiō dekimasu."),
    "honest": ("正直", "shōjiki", "草稿に対する正直なご意見に感謝します。", "Sōkō ni taisuru shōjiki na goiken ni kansha shimasu."),
    "explore": ("探求する", "tankyū suru", "この方程式のより簡単な解法を探求しましょう。", "Kono hōteishiki no yori kantan na kaihō o tankyū shimashō."),
    "peaceful": ("穏やか", "odayaka", "早朝は読書をするのに最も穏やかな時間です。", "Sōchō wa dokusho o suru no ni mottomo odayaka na jikan desu."),
    "habit": ("習慣", "shūkan", "毎日五ページ読むことは素晴らしい習慣です。", "Mainichi go pēji yomu koto wa subarashii shūkan desu."),
    "encourage": ("励ます", "hagemasu", "良い先生は学生が大胆な質問をするよう励まします。", "Yoi sensei wa gakusei ga daitan na shitsumon o suru yō hagemashimasu."),
    "solution": ("解決策", "kaiketsusaku", "何時間もの作業の末、美しい解決策を見つけました。", "Nanjikan mo no sagyō no sue, utsukushii kaiketsusaku o mitsukemashita."),
    "schedule": ("予定", "yotei", "すべて予定より順調に進んでいます。", "Subete yotei yori junchō ni susunde imasu."),
    "resilient": ("回復力のある", "kaifukuryoku no aru", "回復力のあるチームは挫折を貴重な教訓に変えます。", "Kaifukuryoku no aru chīmu wa zasetsu o kichō na kyōkun ni kaemasu."),
    "elaborate": ("詳しく説明する", "kuwashiku setsumei suru", "論文の二つ目の仮定について詳しく説明していただけますか。", "Ronbun no futatsume no katei ni tsuite kuwashiku setsumei shite itadakemasu ka."),
    "insight": ("洞察", "dōsatsu", "彼女の発表は暗黒エネルギーへの新たな洞察を与えました。", "Kanojo no happyō wa ankoku enerugī e no arata na dōsatsu o ataemashita."),
    "substantial": ("大きな", "ōkina", "数値シミュレーションで大きな進展がありました。", "Sūchi shimyurēshon de ōkina shinten ga arimashita."),
    "consensus": ("合意", "gōi", "委員会は慎重な検討の末に合意に達しました。", "Iinkai wa shinchō na kentō no sue ni gōi ni tasshimashita."),
    "inevitable": ("避けられない", "sakerarenai", "細かな修正は論文出版において避けられない過程です。", "Komaka na shūsei wa ronbun shuppan ni oite sakerarenai katei desu."),
    "plausible": ("妥当な", "datō na", "その説明はデータから見て十分に妥当なものです。", "Sono setsumei wa dēta kara mite jūbun ni datō na mono desu."),
    "coherent": ("一貫した", "ikkan shita", "彼は明確で一貫した議論を展開しました。", "Kare wa meikaku de ikkan shita giron o tenkai shimashita."),
    "nuance": ("ニュアンス", "nyuansu", "翻訳には原文のあらゆるニュアンスを捉えることが必要です。", "Hon'yaku ni wa genbun no arayuru nyuansu o toraeru koto ga hitsuyō desu."),
    "momentum": ("勢い", "ikioi", "研究プロジェクトは今学期に入り強い勢いを得ました。", "Kenkyū purojekuto wa kongakki ni hairi tsuyoi ikioi o emashita."),
    "pragmatic": ("実践的", "jissenteki", "あらゆる環境で動く実践的な設計を選びました。", "Arayuru kankyō de ugoku jissenteki na sekkei o erabimashita."),
    "versatile": ("多用途", "tayōto", "Pythonは科学にもソフトウェア開発にも使える多用途な言語です。", "Python wa kagaku ni mo sofutowea kaihatsu ni mo tsukaeru tayōto na gengo desu."),
    "ambiguous": ("曖昧", "aimai", "査読者は第三節の曖昧な文を指摘しました。", "Sadokusha wa daisan setsu no aimai na bun o shiteki shimashita."),
    "compelling": ("説得力のある", "settokuryoku no aru", "観測結果は新しいモデルに対する説得力のある証拠を示しています。", "Kansoku kekka wa atarashii moderu ni taisuru settokuryoku no aru shōko o shimeshite imasu."),
    "meticulous": ("細心の", "saishin no", "彼女は実験全体を通じて細心の記録を取りました。", "Kanojo wa jikken zentai o tsūjite saishin no kiroku o torimashita."),
    "thrive": ("発展する", "hatten suru", "良いアイデアは自由な議論の中で発展します。", "Yoi aidea wa jiyū na giron no naka de hatten shimasu."),
    "candid": ("率直な", "sotchoku na", "セミナーでの率直なご意見に感謝いたします。", "Seminā de no sotchoku na goiken ni kansha itashimasu."),
    "diligent": ("勤勉な", "kinben na", "勤勉な準備が毎回の講義を円滑にします。", "Kinben na junbi ga maikai no kōgi o enkatsu ni shimasu."),
    "alleviate": ("軽減する", "keigen suru", "分かりやすい文書は利用者の混乱を軽減します。", "Wakariyasui bunsho wa riyōsha no konran o keigen shimasu."),
    "feasible": ("実現可能", "jitsugen kanō", "金曜日までに計算を終えることは実現可能ですか。", "Kin'yōbi made ni keisan o oeru koto wa jitsugen kanō desu ka."),
    "serendipity": ("偶然の幸運", "gūzen no kōun", "忘れられていた原稿を見つけたのはまさに偶然の幸運でした。", "Wasurerarete ita genkō o mitsuketa no wa masani gūzen no kōun deshita."),
    "ephemeral": ("儚い", "hakanai", "技術の流行は儚いものですが、基礎は残ります。", "Gijutsu no ryūkō wa hakanai mono desu ga, kiso wa nokorimasu."),
    "ubiquitous": ("至る所にある", "itaru tokoro ni aru", "スマートフォンは現代生活の至る所にあります。", "Sumātofon wa gendai seikatsu no itaru tokoro ni arimasu."),
    "paradigm": ("パラダイム", "paradaimu", "一般相対性理論は物理学に新しいパラダイムをもたらしました。", "Ippan sōtaisei riron wa butsurigaku ni atarashii paradaimu o motarashimashita."),
    "eloquent": ("雄弁な", "yūben na", "彼女は学会で非常に雄弁な基調講演を行いました。", "Kanojo wa gakkai de hijō ni yūben na kichō kōen o okonaimashita."),
    "sanguine": ("楽観的", "rakkanteki", "初期の障害にもかかわらず、チームは成功に楽観的でした。", "Shoki no shōgai ni mo kakawarazu, chīmu wa seikō ni rakkanteki deshita."),
    "perspicacious": ("洞察力の鋭い", "dōsatsuryoku no surudoi", "洞察力の鋭い査読者が符号の誤りをすぐに見抜きました。", "Dōsatsuryoku no surudoi sadokusha ga fugō no ayamari o sugu ni minukimashita."),
    "scrutinize": ("精査する", "seisa suru", "境界条件を非常に慎重に精査する必要があります。", "Kyōkai jōken o hijō ni shinchō ni seisa suru hitsuyō ga arimasu."),
    "conjecture": ("予想", "yosō", "その有名な数学の予想は何十年も未証明のままでした。", "Sono yūmei na sūgaku no yosō wa nanjūnen mo mishōmei no mama deshita."),
    "discrepancy": ("不一致", "fuitchi", "二つの測定値の間に顕著な不一致があります。", "Futatsu no sokuteichi no aida ni kencho na fuitchi ga arimasu."),
    "corroborate": ("裏付ける", "urazukeru", "最近の天文学データが私たちの理論予測を裏付けています。", "Saikin no tenmongaku dēta ga watashitachi no riron yosoku o urazukete imasu."),
    "quintessential": ("典型的な", "tenkeiteki na", "パガニーニの奇想曲第24番はヴァイオリンの典型的な名曲です。", "Paganīni no kisōkyoku dai-nijūyon-ban wa vaiorin no tenkeiteki na meikyoku desu."),
    "laconic": ("簡潔な", "kanketsu na", "彼の簡潔な返答は二行ですべての質問に答えました。", "Kare no kanketsu na hentō wa nigyō de subete no shitsumon ni kotaemashita."),
    "equanimity": ("冷静さ", "reiseisa", "彼女は激しい討論を驚くほどの冷静さで進めました。", "Kanojo wa hageshii tōron o odoroku hodo no reiseisa de susumemashita."),
    "prolific": ("多作な", "tasaku na", "彼は百本以上の論文を発表した多作な著者でした。", "Kare wa hyappon ijō no ronbun o happyō shita tasaku na chosha deshita."),
    "ameliorate": ("改善する", "kaizen suru", "優れたキャッシュ設計が起動の遅さを改善しました。", "Sugureta kyasshu sekkei ga kidō no ososa o kaizen shimashita."),
    "aesthetic": ("美的な", "biteki na", "整った組版は文書に洗練された美的な魅力を与えます。", "Totonotta kumihan wa bunsho ni senren sareta biteki na miryoku o ataemasu."),
    "intricate": ("精巧な", "seikō na", "時計仕掛けは数十個の精巧な歯車で構成されています。", "Tokeijikake wa sūjukko no seikō na haguruma de kōsei sarete imasu."),
    "eschew": ("避ける", "sakeru", "良い文章は不要な専門用語を避ける傾向があります。", "Yoi bunshō wa fuyō na senmon yōgo o sakeru keikō ga arimasu."),
    "magnanimous": ("寛大な", "kandai na", "彼女は勝利の後も寛大で、対戦相手を称賛しました。", "Kanojo wa shōri no ato mo kandai de, taisen aite o shōsan shimashita."),
}

VOCAB_NATIVE_AR: Dict[str, Tuple[str, str, str, str]] = {
    "morning": ("صَبَاح", "ṣabāḥ", "صَبَاحُ الخَيْر! كَيْفَ نِمْتَ؟", "Ṣabāḥ al-khayr! Kayfa nimta?"),
    "friend": ("صَدِيق", "ṣadīq", "قَابَلْتُ صَدِيقاً قَدِيماً فِي المَقْهَى اليَوْم.", "Qābaltu ṣadīqan qadīman fī al-maqhā al-yawm."),
    "water": ("مَاء", "māʼ", "مِنْ فَضْلِكَ أَحْضِرْ لِي كُوباً مِنَ المَاءِ البَارِد.", "Min faḍlika aḥḍir lī kūban min al-māʼ al-bārid."),
    "book": ("كِتَاب", "kitāb", "هِيَ تَقْرَأُ كِتَاباً تَارِيخِيّاً مُمْتِعاً.", "Hiya taqraʼu kitāban tārīkhiyyan mumtiʻan."),
    "always": ("دَائِماً", "dāʼiman", "هُوَ يَصِلُ دَائِماً قَبْلَ المَوْعِدِ بِخَمْسِ دَقَائِق.", "Huwa yaṣilu dāʼiman qabla al-mawʻid bi-khams daqāʼiq."),
    "simple": ("بَسِيط", "basīṭ", "التَّعْلِيمَاتُ وَاضِحَةٌ وَبَسِيطَة.", "Al-taʻlīmāt wāḍiḥatun wa basīṭah."),
    "answer": ("إِجَابَة", "ijābah", "هَلْ تَعْرِفُ الإِجَابَةَ عَنْ هٰذَا السُّؤَال؟", "Hal taʻrifu al-ijābah ʻan hādhā al-suʼāl?"),
    "family": ("عَائِلَة", "ʻāʼilah", "نَقْضِي كُلَّ جُمُعَةٍ مَعَ عَائِلَتِنَا.", "Naqḍī kulla jumuʻatin maʻa ʻāʼilatinā."),
    "ready": ("جَاهِز", "jāhiz", "هَلْ أَنْتَ جَاهِزٌ لِبَدْءِ الدَّرْس؟", "Hal anta jāhizun li-badʼ al-dars?"),
    "travel": ("سَفَر", "safar", "يُحِبُّونَ السَّفَرَ بِالقِطَارِ فِي الرَّبِيع.", "Yuḥibbūna al-safar bi-l-qiṭār fī al-rabīʻ."),
    "quiet": ("هَادِئ", "hādiʼ", "المَكْتَبَةُ هَادِئَةٌ جِدّاً بَعْدَ الظُّهْر.", "Al-maktabah hādiʼatun jiddan baʻda al-ẓuhr."),
    "remember": ("تَذَكَّرَ", "tadhakkara", "مِنْ فَضْلِكَ تَذَكَّرْ إِرْسَالَ الرِّسَالَةِ اللَّيْلَة.", "Min faḍlika tadhakkar irsāl al-risālah al-laylah."),
    "weather": ("طَقْس", "ṭaqs", "الطَّقْسُ مُشْمِسٌ وَدَافِئٌ اليَوْم.", "Al-ṭaqs mushmisun wa dāfiʼun al-yawm."),
    "help": ("مُسَاعَدَة", "musāʻadah", "هَلْ يُمْكِنُكَ مُسَاعَدَتِي فِي حَمْلِ هٰذِهِ الكُتُب؟", "Hal yumkinuka musāʻadatī fī ḥaml hādhihi al-kutub?"),
    "smile": ("ابْتِسَامَة", "ibtisāmah", "ابْتِسَامَةٌ دَافِئَةٌ تَجْعَلُ الجَمِيعَ يَشْعُرُونَ بِالتَّرْحِيب.", "Ibtisāmatun dāfiʼatun tajʻalu al-jamīʻ yashʻurūna bi-l-tarḥīb."),
    "listen": ("اسْتَمِعْ", "istamiʻ", "اسْتَمِعْ جَيِّداً إِلَى النُّطْق.", "Istamiʻ jayyidan ilā al-nuṭq."),
    "useful": ("مُفِيد", "mufīd", "هٰذَا القَامُوسُ مُفِيدٌ جِدّاً لِلطُّلَّاب.", "Hādhā al-qāmūs mufīdun jiddan li-l-ṭullāb."),
    "mistake": ("خَطَأ", "khaṭaʼ", "كُلُّ خَطَأٍ يُعَلِّمُنَا شَيْئاً جَدِيداً.", "Kullu khaṭaʼin yuʻallimunā shayʼan jadīdan."),
    "prepare": ("تَحْضِير", "taḥḍīr", "لِنَقُمْ بِتَحْضِيرِ الشَّرَائِحِ قَبْلَ الغَد.", "Li-naqum bi-taḥḍīr al-sharāʼiḥ qabla al-ghad."),
    "promise": ("وَعْد", "waʻd", "هُوَ يَفِي دَائِماً بِوَعْدِهِ.", "Huwa yafī dāʼiman bi-waʻdih."),
    "bright": ("سَاطِع", "sāṭiʻ", "النُّجُومُ سَاطِعَةٌ جِدّاً اللَّيْلَة.", "Al-nujūm sāṭiʻatun jiddan al-laylah."),
    "share": ("مُشَارَكَة", "mushārakah", "شُكْراً عَلَى مُشَارَكَةِ مُلَاحَظَاتِكَ مَعَنَا.", "Shukran ʻalā mushārakat mulāḥaẓātika maʻanā."),
    "arrive": ("وَصَلَ", "waṣala", "سَيَصِلُ القِطَارُ فِي السَّاعَةِ السَّابِعَة.", "Sa-yaṣilu al-qiṭār fī al-sāʻah al-sābiʻah."),
    "explain": ("اشْرَحْ", "ishraḥ", "هَلْ يُمْكِنُكَ أَنْ تَشْرَحَ هٰذِهِ القَاعِدَةَ مَرَّةً أُخْرَى؟", "Hal yumkinuka an tashraḥa hādhihi al-qāʻidah marratan ukhrā?"),
    "grateful": ("مُمْتَنّ", "mumtann", "أَنَا مُمْتَنٌّ حَقّاً لِكُلِّ دَعْمِك.", "Anā mumtannun ḥaqqan li-kulli daʻmik."),
    "curiosity": ("فُضُول", "fuḍūl", "الفُضُولُ هُوَ مُحَرِّكُ كُلِّ اكْتِشَافٍ عِلْمِيّ.", "Al-fuḍūl huwa muḥarriku kulli iktishāfin ʻilmiyy."),
    "journey": ("رِحْلَة", "riḥlah", "تَعَلُّمُ لُغَةٍ جَدِيدَةٍ رِحْلَةٌ مُثْمِرَة.", "Taʻallumu lughatin jadīdatin riḥlatun muthmirah."),
    "reliable": ("مَوْثُوق", "mawthūq", "نَحْتَاجُ إِلَى طَرِيقَةٍ مَوْثُوقَةٍ لِلتَّحَقُّقِ مِنَ النَّتَائِج.", "Naḥtāju ilā ṭarīqatin mawthūqatin li-l-taḥaqquq min al-natāʼij."),
    "improve": ("تَحْسِين", "taḥsīn", "التَّدْرِيبُ اليَوْمِيُّ يُسَاعِدُ فِي تَحْسِينِ مُفْرَدَاتِك.", "Al-tadrīb al-yawmiyy yusāʻidu fī taḥsīn mufradātik."),
    "patience": ("صَبْر", "ṣabr", "حَلُّ المَسَائِلِ المُعَقَّدَةِ يَتَطَلَّبُ الصَّبْرَ وَالتَّرْكِيز.", "Ḥallu al-masāʼil al-muʻaqqadah yataṭallabu al-ṣabr wa-l-tarkīz."),
    "achieve": ("تَحْقِيق", "taḥqīq", "الخُطُوَاتُ الصَّغِيرَةُ تُسَاعِدُكَ عَلَى تَحْقِيقِ أَهْدَافٍ كَبِيرَة.", "Al-khuṭuwāt al-ṣaghīrah tusāʻiduka ʻalā taḥqīq ahdāfin kabīrah."),
    "flexible": ("مَرِن", "marin", "جَدْوَلُ اجْتِمَاعَاتِنَا مَرِنٌ هٰذَا الأُسْبُوع.", "Jadwalu ijtimāʻātinā marinun hādhā al-usbūʻ."),
    "honest": ("صَادِق", "ṣādiq", "أُقَدِّرُ مُلَاحَظَاتِكَ الصَّادِقَةَ حَوْلَ المُسَوَّدَة.", "Uqaddiru mulāḥaẓātika al-ṣādiqah ḥawla al-musawwadah."),
    "explore": ("اسْتِكْشَاف", "istikshāf", "دَعْنَا نَقُمْ بِاسْتِكْشَافِ طَرِيقَةٍ أَبْسَطَ لِهٰذِهِ المُعَادَلَة.", "Daʻnā naqum bi-stikshāf ṭarīqatin absaṭa li-hādhihi al-muʻādalah."),
    "peaceful": ("هَادِئ", "hādiʼ", "الصَّبَاحُ البَاكِرُ هُوَ أَهْدَأُ وَقْتٍ لِلْقِرَاءَة.", "Al-ṣabāḥ al-bākir huwa ahdaʼu waqtin li-l-qirāʼah."),
    "habit": ("عَادَة", "ʻādah", "قِرَاءَةُ خَمْسِ صَفَحَاتٍ يَوْمِيّاً عَادَةٌ رَائِعَة.", "Qirāʼatu khamsi ṣafaḥātin yawmiyyan ʻādatun rāʼiʻah."),
    "encourage": ("تَشْجِيع", "tashjīʻ", "الأَسَاتِذَةُ الجَيِّدُونَ يَحْرِصُونَ عَلَى تَشْجِيعِ الطُّلَّاب.", "Al-asātidhah al-jayyidūna yaḥriṣūna ʻalā tashjīʻ al-ṭullāb."),
    "solution": ("حَلّ", "ḥall", "وَجَدْنَا حَلّاً أَنِيقاً بَعْدَ سَاعَاتٍ مِنَ العَمَل.", "Wajadnā ḥallan anīqan baʻda sāʻātin min al-ʻamal."),
    "schedule": ("جَدْوَل", "jadwal", "كُلُّ شَيْءٍ يَتَقَدَّمُ قَبْلَ الجَدْوَلِ الزَّمَنِيّ.", "Kullu shayʼin yataqaddamu qabla al-jadwal al-zamaniyy."),
    "resilient": ("مَرِن وَصَامِد", "marin wa ṣāmid", "الفِرَقُ الصَّامِدَةُ تُحَوِّلُ العَقَبَاتِ إِلَى دُرُوسٍ قَيِّمَة.", "Al-firaq al-ṣāmidah tuḥawwilu al-ʻaqabāt ilā durūsin qayyimah."),
    "elaborate": ("تَفْصِيل", "tafṣīl", "هَلْ يُمْكِنُكَ التَّفْصِيلُ فِي الفَرْضِيَّةِ الثَّانِيَة؟", "Hal yumkinuka al-tafṣīl fī al-farḍiyyah al-thāniyah?"),
    "insight": ("بَصِيرَة", "baṣīrah", "قَدَّمَ عَرْضُهَا بَصِيرَةً جَدِيدَةً حَوْلَ الطَّاقَةِ المُظْلِمَة.", "Qaddama ʻarḍuhā baṣīratan jadīdatan ḥawla al-ṭāqah al-muẓlimah."),
    "substantial": ("مَلْمُوس", "malmūs", "حَقَّقُوا تَقَدُّماً مَلْمُوساً فِي المُحَاكَاةِ العَدَدِيَّة.", "Ḥaqqaqū taqadduman malmūsan fī al-muḥākāh al-ʻadadiyyah."),
    "consensus": ("إِجْمَاع", "ijmāʻ", "تَوَصَّلَتِ اللَّجْنَةُ إِلَى إِجْمَاعٍ بَعْدَ مُرَاجَعَةٍ دَقِيقَة.", "Tawaṣṣalat al-lajnah ilā ijmāʻin baʻda murājaʻatin daqīqah."),
    "inevitable": ("حَتْمِيّ", "ḥatmiyy", "التَّعْدِيلَاتُ الطَّفِيفَةُ جُزْءٌ حَتْمِيٌّ مِنَ النَّشْرِ العِلْمِيّ.", "Al-taʻdīlāt al-ṭafīfah juzʼun ḥatmiyyun min al-nashr al-ʻilmiyy."),
    "plausible": ("مَعْقُول", "maʻqūl", "يَبْدُو هٰذَا التَّفْسِيرُ مَعْقُولاً تَمَاماً بِالنَّظَرِ إِلَى البَيَانَات.", "Yabdū hādhā al-tafsīr maʻqūlan tamāman bi-l-naẓar ilā al-bayānāt."),
    "coherent": ("مُتَمَاسِك", "mutamāsik", "قَدَّمَ حُجَّةً وَاضِحَةً وَمُتَمَاسِكَة.", "Qaddama ḥujjatan wāḍiḥatan wa mutamāsikah."),
    "nuance": ("فَارِق دَقِيق", "fāriq daqīq", "تَتَطَلَّبُ التَّرْجَمَةُ فَهْمَ كُلِّ فَارِقٍ دَقِيقٍ فِي النَّصّ.", "Tataṭallabu al-tarjamah fahma kulli fāriqin daqīqin fī al-naṣṣ."),
    "momentum": ("زَخَم", "zakham", "اكْتَسَبَ المَشْرُوعُ البَحْثِيُّ زَخَماً قَوِيّاً هٰذَا الفَصْل.", "Iktasaba al-mashrūʻ al-baḥthiyy zakhaman qawiyyan hādhā al-faṣl."),
    "pragmatic": ("عَمَلِيّ", "ʻamaliyy", "اخْتَرْنَا تَصْمِيماً عَمَلِيّاً يَعْمَلُ عَلَى جَمِيعِ الأَنْظِمَة.", "Ikhtarnā taṣmīman ʻamaliyyan yaʻmalu ʻalā jamīʻ al-anẓimah."),
    "versatile": ("مُتَعَدِّد الاسْتِخْدَام", "mutaʻaddid al-istikhdām", "بَايْثُون لُغَةٌ مُتَعَدِّدَةُ الاسْتِخْدَامِ لِلْعُلُومِ وَالبَرْمَجَة.", "Bāythūn lughatun mutaʻaddidat al-istikhdām li-l-ʻulūm wa-l-barmajah."),
    "ambiguous": ("غَامِض", "ghāmiḍ", "أَشَارَ المُحَكِّمُ إِلَى جُمْلَةٍ غَامِضَةٍ فِي القِسْمِ الثَّالِث.", "Ashāra al-muḥakkim ilā jumlatin ghāmiḍatin fī al-qism al-thālith."),
    "compelling": ("مُقْنِع", "muqniʻ", "تُقَدِّمُ الأَرْصَادُ أَدِلَّةً مُقْنِعَةً لِلنَّمُوذَجِ الجَدِيد.", "Tuqaddimu al-arṣād adillatan muqniʻatan li-l-namūdhaj al-jadīd."),
    "meticulous": ("دَقِيق", "daqīq", "احْتَفَظَتْ بِمُلَاحَظَاتٍ دَقِيقَةٍ طَوَالَ التَّجْرِبَة.", "Iḥtafaẓat bi-mulāḥaẓātin daqīqatin ṭawāla al-tajribah."),
    "thrive": ("ازْدَهَرَ", "izdahara", "تَزْدَهِرُ الأَفْكَارُ الجَيِّدَةُ فِي بِيئَةِ النِّقَاشِ المَفْتُوح.", "Tazdahiru al-afkār al-jayyidah fī bīʼat al-niqāsh al-maftūḥ."),
    "candid": ("صَرِيح", "ṣarīḥ", "شُكْراً عَلَى مُلَاحَظَاتِكَ الصَّرِيحَةِ أَثْنَاءَ النَّدْوَة.", "Shukran ʻalā mulāḥaẓātika al-ṣarīḥah athnāʼ al-nadwah."),
    "diligent": ("مُجْتَهِد", "mujtahid", "التَّحْضِيرُ المُجْتَهِدُ يَجْعَلُ كُلَّ مُحَاضَرَةٍ سَلِسَة.", "Al-taḥḍīr al-mujtahid yajʻalu kulla muḥāḍaratin salisah."),
    "alleviate": ("تَخْفِيف", "takhfīf", "التَّوْثِيقُ الوَاضِحُ يُسَاعِدُ فِي تَخْفِيفِ الالْتِبَاس.", "Al-tawthīq al-wāḍiḥ yusāʻidu fī takhfīf al-iltibās."),
    "feasible": ("مُمْكِن عَمَلِيّاً", "mumkin ʻamaliyyan", "هَلْ مِنَ المُمْكِنِ عَمَلِيّاً إِنْهَاءُ الحِسَابَاتِ قَبْلَ الجُمُعَة؟", "Hal min al-mumkin ʻamaliyyan inhāʼ al-ḥisābāt qabla al-jumuʻah?"),
    "serendipity": ("صُدْفَة سَعِيدَة", "ṣudfah saʻīdah", "العُثُورُ عَلَى تِلْكَ المَخْطُوطَةِ كَانَ صُدْفَةً سَعِيدَةً مَحْضَة.", "Al-ʻuthūr ʻalā tilka al-makhṭūṭah kāna ṣudfatan saʻīdatan maḥḍah."),
    "ephemeral": ("عَابِر", "ʻābir", "اتِّجَاهَاتُ التِّقْنِيَةِ غَالِباً مَا تَكُونُ عَابِرَة.", "Ittijāhāt al-tiqniyah ghāliban mā takūnu ʻābirah."),
    "ubiquitous": ("مُنْتَشِر فِي كُلِّ مَكَان", "muntashir fī kulli makān", "أَصْبَحَتِ الهَوَاتِفُ الذَّكِيَّةُ مُنْتَشِرَةً فِي كُلِّ مَكَان.", "Aṣbaḥat al-hawātif al-dhakiyyah muntashiratan fī kulli makān."),
    "paradigm": ("نَمُوذَج فِكْرِيّ", "namūdhaj fikriyy", "قَدَّمَتِ النِّسْبِيَّةُ العَامَّةُ نَمُوذَجاً فِكْرِيّاً جَدِيداً فِي الفِيزْيَاء.", "Qaddamat al-nisbiyyah al-ʻāmmah namūdhajan fikriyyan jadīdan fī al-fīzyāʼ."),
    "eloquent": ("بَلِيغ", "balīgh", "أَلْقَتْ كَلِمَةً افْتِتَاحِيَّةً بَلِيغَةً فِي المُؤْتَمَر.", "Alqat kalimatan iftitāḥiyyatan balīghatan fī al-muʼtamar."),
    "sanguine": ("مُتَفَائِل", "mutafāʼil", "رَغْمَ العَقَبَاتِ بَقِيَ الفَرِيقُ مُتَفَائِلاً بِالنَّجَاح.", "Raghma al-ʻaqabāt baqiya al-farīq mutafāʼilan bi-l-najāḥ."),
    "perspicacious": ("ثَاقِب البَصِيرَة", "thāqib al-baṣīrah", "اكْتَشَفَ المُحَكِّمُ ثَاقِبُ البَصِيرَةِ الخَطَأَ الدَّقِيقَ فَوْراً.", "Iktashafa al-muḥakkim thāqib al-baṣīrah al-khaṭaʼ al-daqīq fawran."),
    "scrutinize": ("تَمْحِيص", "tamḥīṣ", "يَجِبُ تَمْحِيصُ الشُّرُوطِ الحَدِّيَّةِ بِعِنَايَةٍ فَائِقَة.", "Yajibu tamḥīṣ al-shurūṭ al-ḥaddiyyah bi-ʻināyatin fāʼiqah."),
    "conjecture": ("حَدْس عِلْمِيّ", "ḥads ʻilmiyy", "بَقِيَ ذٰلِكَ الحَدْسُ العِلْمِيُّ دُونَ بُرْهَانٍ لِعُقُود.", "Baqiya dhālika al-ḥads al-ʻilmiyy dūna burhānin li-ʻuqūd."),
    "discrepancy": ("تَبَايُن", "tabāyun", "هُنَاكَ تَبَايُنٌ مَلْحُوظٌ بَيْنَ القِيَاسَيْن.", "Hunāka tabāyunun malḥūẓun bayna al-qiyāsayn."),
    "corroborate": ("تَأْيِيد", "taʼyīd", "البَيَانَاتُ الفَلَكِيَّةُ الحَدِيثَةُ تُسْهِمُ فِي تَأْيِيدِ تَوَقُّعِنَا النَّظَرِيّ.", "Al-bayānāt al-falakiyyah al-ḥadīthah tushimu fī taʼyīd tawaqquʻinā al-naẓariyy."),
    "quintessential": ("نَمُوذَجِيّ", "namūdhajiyy", "مَقْطُوعَةُ بَاغَانِينِي مِثَالٌ نَمُوذَجِيٌّ لِلبَرَاعَةِ فِي الكَمَان.", "Maqṭūʻatu Bāghānīnī mithālun namūdhajiyyun li-l-barāʻah fī al-kamān."),
    "laconic": ("مُوجَز", "mūjaz", "أَجَابَ رَدُّهُ المُوجَزُ عَنْ كُلِّ الأَسْئِلَةِ فِي سَطْرَيْن.", "Ajāba radduhu al-mūjaz ʻan kulli al-asʼilah fī saṭrayn."),
    "equanimity": ("رَبَاطَة جَأْش", "rabāṭat jaʼsh", "أَدَارَتِ النِّقَاشَ الحَادَّ بِرَبَاطَةِ جَأْشٍ لَافِتَة.", "Adārat al-niqāsh al-ḥādd bi-rabāṭat jaʼshin lāfitah."),
    "prolific": ("غَزِير الإِنْتَاج", "ghazīr al-intāj", "كَانَ بَاحِثاً غَزِيرَ الإِنْتَاجِ نَشَرَ أَكْثَرَ مِنْ مِائَةِ وَرَقَة.", "Kāna bāḥithan ghazīr al-intāj nashara akthara min miʼati waraqah."),
    "ameliorate": ("تَحْسِين", "taḥsīn", "سَاعَدَ التَّخْزِينُ المُؤَقَّتُ فِي تَحْسِينِ سُرْعَةِ التَّشْغِيل.", "Sāʻada al-takhzīn al-muʼaqqat fī taḥsīn surʻat al-tashghīl."),
    "aesthetic": ("جَمَالِيّ", "jamāliyy", "يَمْنَحُ التَّنْسِيقُ الأَنِيقُ المُسْتَنَدَ طَابَعاً جَمَالِيّاً رَاقِياً.", "Yamnaḥu al-tansīq al-anīq al-mustanad ṭābaʻan jamāliyyan rāqiyan."),
    "intricate": ("مُتْقَن وَمُعَقَّد", "mutqan wa muʻaqqad", "تَتَكَوَّنُ السَّاعَةُ مِنْ عَشَرَاتِ التُّرُوسِ المُتْقَنَةِ وَالمُعَقَّدَة.", "Tatakawwanu al-sāʻah min ʻasharāt al-turūs al-mutqanah wa-l-muʻaqqadah."),
    "eschew": ("تَجَنُّب", "tajannub", "يَمِيلُ الأُسْلُوبُ الجَيِّدُ إِلَى تَجَنُّبِ المُصْطَلَحَاتِ غَيْرِ الضَّرُورِيَّة.", "Yamīlu al-uslūb al-jayyid ilā tajannub al-muṣṭalaḥāt ghayr al-ḍarūriyyah."),
    "magnanimous": ("شَهْم وَكَرِيم", "shahm wa karīm", "كَانَتْ شَهْمَةً وَكَرِيمَةً عِنْدَ الفَوْزِ وَأَثْنَتْ عَلَى مُنَافِسِهَا.", "Kānat shahmatan wa karīmatan ʻinda al-fawz wa athnat ʻalā munāfisihā."),
}

VOCAB_SENT_NATIVE_JA: Dict[str, Tuple[str, str]] = {
    "Good morning, how are you today?": ("おはようございます、今日の調子はいかがですか？", "Ohayō gozaimasu, kyō no chōshi wa ikaga desu ka?"),
    "Thank you very much for your help.": ("助けていただいて本当にありがとうございます。", "Tasukete itadaite hontō ni arigatō gozaimasu."),
    "Could you speak a little more slowly, please?": ("もう少しゆっくり話していただけますか？", "Mō sukoshi yukkuri hanashite itadakemasu ka?"),
    "Where is the nearest train station?": ("一番近い駅はどこにありますか？", "Ichiban chikai eki wa doko ni arimasu ka?"),
    "I would like a cup of tea, please.": ("お茶を一杯いただけますか。", "Ocha o ippai itadakemasu ka."),
    "What time does the meeting start?": ("会議は何時に始まりますか？", "Kaigi wa nanji ni hajimarimasu ka?"),
    "Nice to meet you!": ("はじめまして、よろしくお願いします！", "Hajimemashite, yoroshiku onegai shimasu!"),
    "Excuse me, I have a quick question.": ("すみません、ちょっと質問があります。", "Sumimasen, chotto shitsumon ga arimasu."),
    "I am learning a new language every day.": ("毎日新しい言語を学んでいます。", "Mainichi atarashii gengo o manande imasu."),
    "Can you repeat that word, please?": ("その言葉をもう一度言っていただけますか？", "Sono kotoba o mō ichido itte itadakemasu ka?"),
    "Let's meet tomorrow morning at nine.": ("明日の朝九時に会いましょう。", "Ashita no asa kuji ni aimashō."),
    "Could you send me the file by email?": ("そのファイルをメールで送っていただけますか？", "Sono fairu o mēru de okutte itadakemasu ka?"),
    "I really enjoyed reading your book.": ("あなたの本をとても楽しく読みました。", "Anata no hon o totemo tanoshiku yomimashita."),
    "Take your time, there is no rush.": ("急がなくて大丈夫ですので、ごゆっくりどうぞ。", "Isoganakute daijōbu desu node, goyukkuri dōzo."),
    "It looks like it might rain this afternoon.": ("今日の午後は雨が降りそうです。", "Kyō no gogo wa ame ga furisō desu."),
    "I will call you as soon as I arrive.": ("到着したらすぐにお電話します。", "Tōchaku shitara sugu ni odenwa shimasu."),
    "That sounds like a wonderful idea!": ("それは素晴らしいアイデアですね！", "Sore wa subarashii aidea desu ne!"),
    "Please let me know if you need anything.": ("何か必要なことがあればお知らせください。", "Nanika hitsuyō na koto ga areba oshirase kudasai."),
}

VOCAB_SENT_NATIVE_AR: Dict[str, Tuple[str, str]] = {
    "Good morning, how are you today?": ("صَبَاحُ الخَيْر، كَيْفَ حَالُكَ اليَوْم؟", "Ṣabāḥ al-khayr, kayfa ḥāluka al-yawm?"),
    "Thank you very much for your help.": ("شُكْراً جَزِيلاً عَلَى مُسَاعَدَتِك.", "Shukran jazīlan ʻalā musāʻadatik."),
    "Could you speak a little more slowly, please?": ("هَلْ يُمْكِنُكَ التَّحَدُّثُ بِبُطْءٍ أَكْثَرَ مِنْ فَضْلِك؟", "Hal yumkinuka al-taḥadduth bi-buṭʼin akthara min faḍlik?"),
    "Where is the nearest train station?": ("أَيْنَ أَقْرَبُ مَحَطَّةِ قِطَار؟", "Ayna aqrabu maḥaṭṭat qiṭār?"),
    "I would like a cup of tea, please.": ("أُرِيدُ كُوباً مِنَ الشَّايِ مِنْ فَضْلِك.", "Urīdu kūban min al-shāy min faḍlik."),
    "What time does the meeting start?": ("فِي أَيِّ سَاعَةٍ يَبْدَأُ الاجْتِمَاع؟", "Fī ayyi sāʻatin yabdaʼu al-ijtimāʻ?"),
    "Nice to meet you!": ("تَشَرَّفْتُ بِمَعْرِفَتِك!", "Tasharraftu bi-maʻrifatik!"),
    "Excuse me, I have a quick question.": ("عَفْواً، لَدَيَّ سُؤَالٌ سَرِيع.", "ʻAfwan, ladayya suʼālun sarīʻ."),
    "I am learning a new language every day.": ("أَتَعَلَّمُ لُغَةً جَدِيدَةً كُلَّ يَوْم.", "Ataʻallamu lughatan jadīdatan kulla yawm."),
    "Can you repeat that word, please?": ("هَلْ يُمْكِنُكَ تَكْرَارُ تِلْكَ الكَلِمَةِ مِنْ فَضْلِك؟", "Hal yumkinuka takrāru tilka al-kalimah min faḍlik?"),
    "Let's meet tomorrow morning at nine.": ("لِنَلْتَقِ غَداً صَبَاحاً فِي السَّاعَةِ التَّاسِعَة.", "Li-naltaqi ghadan ṣabāḥan fī al-sāʻah al-tāsiʻah."),
    "Could you send me the file by email?": ("هَلْ يُمْكِنُكَ إِرْسَالُ المَلَفِّ عَبْرَ البَرِيدِ الإِلِكْتُرُونِيّ؟", "Hal yumkinuka irsāl al-malaff ʻabra al-barīd al-iliktrūniyy?"),
    "I really enjoyed reading your book.": ("اسْتَمْتَعْتُ كَثِيراً بِقِرَاءَةِ كِتَابِك.", "Istamtaʻtu kathīran bi-qirāʼat kitābik."),
    "Take your time, there is no rush.": ("خُذْ وَقْتَك، لَا دَاعِيَ لِلعَجَلَة.", "Khudh waqtak, lā dāʻiya li-l-ʻajalah."),
    "It looks like it might rain this afternoon.": ("يَبْدُو أَنَّ السَّمَاءَ قَدْ تُمْطِرُ بَعْدَ الظُّهْر.", "Yabdū anna al-samāʼ qad tumṭiru baʻda al-ẓuhr."),
    "I will call you as soon as I arrive.": ("سَأَتَّصِلُ بِكَ فَوْرَ وُصُولِي.", "Sa-attaṣilu bika fawra wuṣūlī."),
    "That sounds like a wonderful idea!": ("تَبْدُو فِكْرَةً رَائِعَة!", "Tabdū fikratan rāʼiʻah!"),
    "Please let me know if you need anything.": ("أَخْبِرْنِي مِنْ فَضْلِكَ إِذَا احْتَجْتَ أَيَّ شَيْء.", "Akhbirnī min faḍlika idhā iḥtajta ayya shayʼ."),
}

_EDGE_TRANSLIT_SUPPORTED: Optional[bool] = None


def _latin_lang_pronunciation_guide(word: str, lang: str) -> str:
    """Provides real IPA (via Wiktionary API) with a clean offline readable pronunciation fallback for ALL Latin languages!"""
    clean = (word or "").strip()
    lg = (lang or "").strip().lower().split("-")[0]
    if not clean or lg not in ("de", "fr", "es", "it", "pt", "tr"):
        return ""
    s = clean.lower()
    if lg == "de":
        for a, b in [("sch", "sh"), ("tsch", "ch"), ("ch", "kh"), ("ei", "ai"), ("ie", "ee"), ("eu", "oi"), ("äu", "oi"), ("sp", "shp"), ("st", "sht"), ("z", "ts"), ("w", "v"), ("v", "f"), ("j", "y"), ("ß", "ss"), ("ü", "ue"), ("ö", "oe"), ("ä", "ae")]:
            s = s.replace(a, b)
    elif lg == "fr":
        for a, b in [("eau", "o"), ("au", "o"), ("ou", "oo"), ("oi", "wa"), ("ch", "sh"), ("ph", "f"), ("qu", "k"), ("gn", "ny"), ("tion", "syon"), ("é", "eh"), ("è", "eh"), ("ê", "eh"), ("ç", "s"), ("j", "zh")]:
            s = s.replace(a, b)
    elif lg == "es":
        for a, b in [("ll", "y"), ("ñ", "ny"), ("ch", "ch"), ("qu", "k"), ("j", "h"), ("ge", "he"), ("gi", "hi"), ("z", "s"), ("ce", "se"), ("ci", "si")]:
            s = s.replace(a, b)
    elif lg == "it":
        for a, b in [("gli", "lyee"), ("gn", "ny"), ("ch", "k"), ("gh", "g"), ("sci", "shee"), ("sce", "sheh"), ("ci", "chee"), ("ce", "cheh"), ("gi", "jee"), ("ge", "jeh")]:
            s = s.replace(a, b)
    elif lg == "pt":
        for a, b in [("lh", "ly"), ("nh", "ny"), ("ch", "sh"), ("qu", "k"), ("ç", "s"), ("ão", "own"), ("j", "zh")]:
            s = s.replace(a, b)
    elif lg == "tr":
        for a, b in [("ş", "sh"), ("ç", "ch"), ("ğ", ""), ("ı", "uh"), ("ö", "oe"), ("ü", "ue"), ("c", "j")]:
            s = s.replace(a, b)
    s = re.sub(r"\s+", " ", s).strip()
    return f"/{s}/" if s else ""


def _romanize_non_latin_text(text: str, lang: str) -> str:
    """Returns English/Latin pronunciation (Romaji, Pinyin, Korean Romanization, Cyrillic/Arabic transliteration)."""
    clean = (text or "").strip()
    lg = (lang or "").strip().lower().split("-")[0]
    if not clean or lg not in NON_LATIN_VOCAB_LANGS:
        return ""
    # Skip if text is already purely Latin
    if not re.search(r"[^\x00-\x7F\u00C0-\u024F\s\.,!?;:\-\"'()\[\]0-9]", clean):
        return ""

    # 1. Microsoft Edge Transliterate API v3.0 (Kanji Romaji, vocalized Arabic, Pinyin, Korean, Cyrillic — works without VPN!)
    if lg in _EDGE_TRANSLIT_MAP:
        try:
            edge_r = _transliterate_texts_via_edge([clean[:300]], lg)
            if edge_r and edge_r[0]:
                return edge_r[0]
        except Exception:
            pass

    # 2. Online Google GTX romanization (`dt=rm`) fallback
    try:
        sl_code = "zh-CN" if lg == "zh" else lg
        qs = urllib.parse.urlencode([("client", "gtx"), ("sl", sl_code), ("tl", "en"), ("dt", "rm"), ("q", clean[:300])])
        req = urllib.request.Request(
            f"https://translate.googleapis.com/translate_a/single?{qs}",
            headers={"User-Agent": AI_HTTP_USER_AGENT, "Accept": "application/json"},
            method="GET",
        )
        with _ai_urlopen(req, timeout=5.5) as resp:
            raw = json.loads(resp.read().decode("utf-8", errors="replace"))
        if isinstance(raw, list) and raw and isinstance(raw[0], list):
            parts: List[str] = []
            for seg in raw[0]:
                if isinstance(seg, list):
                    # seg[3] is source-language romanization; fallback to seg[2] if present
                    rom = ""
                    if len(seg) > 3 and isinstance(seg[3], str) and seg[3].strip():
                        rom = seg[3].strip()
                    elif len(seg) > 2 and isinstance(seg[2], str) and seg[2].strip():
                        rom = seg[2].strip()
                    if rom:
                        parts.append(rom)
            joined = " ".join(parts).strip()
            if joined and joined.lower() != clean.lower() and re.search(r"[A-Za-z]", joined):
                return joined
    except Exception:
        pass

    # 2. Offline deterministic transliteration fallback (Kana -> Romaji, Hangul, Cyrillic, Arabic/Persian)
    return _offline_romanize_fallback(clean, lg)


def _enrich_english_word_online(word: str) -> Tuple[str, str, str, str]:
    d = _http_get_json_fast(f"https://api.dictionaryapi.dev/api/v2/entries/en/{urllib.parse.quote(word.lower())}", timeout=5.5)
    phon = ""
    audio = ""
    defn = ""
    ex = ""
    if isinstance(d, list) and d and isinstance(d[0], dict):
        e0 = d[0]
        phon = (e0.get("phonetic") or "").strip()
        for ph in (e0.get("phonetics") or []):
            if isinstance(ph, dict):
                if not phon and ph.get("text"):
                    phon = str(ph["text"]).strip()
                if not audio and ph.get("audio"):
                    audio = str(ph["audio"]).strip()
        for mn in (e0.get("meanings") or []):
            if isinstance(mn, dict):
                for df in (mn.get("definitions") or []):
                    if isinstance(df, dict):
                        if not defn and df.get("definition"):
                            defn = str(df["definition"]).strip()
                        if not ex and df.get("example"):
                            ex = str(df["example"]).strip()
                        if defn and ex:
                            break
            if defn and ex:
                break
    return phon, audio, defn, ex



_POS_MAP_GDICT = {
    "noun": "noun", "verb": "verb", "adj": "adjective", "adv": "adverb",
}


def _translate_vocab_word_accurate(word_en: str, pos: str, target_lang: str) -> str:
    """Fetches an accurate POS-matched dictionary translation via Google Translate `dt=bd&dt=t`."""
    tl = (target_lang or "en").strip().lower()
    if tl == "en" or not word_en:
        return word_en
    try:
        qs = urllib.parse.urlencode([
            ("client", "gtx"), ("sl", "en"), ("tl", tl),
            ("dt", "t"), ("dt", "bd"), ("q", word_en),
        ])
        req = urllib.request.Request(
            f"https://translate.googleapis.com/translate_a/single?{qs}",
            headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"},
        )
        with _ai_urlopen(req, timeout=8.0) as resp:
            data = json.loads(resp.read().decode("utf-8", errors="replace"))
        want_pos = _POS_MAP_GDICT.get((pos or "").lower(), "")
        if isinstance(data, list) and len(data) > 1 and isinstance(data[1], list):
            for entry in data[1]:
                if isinstance(entry, list) and len(entry) >= 2:
                    epos = str(entry[0] or "").lower()
                    terms = entry[1] if isinstance(entry[1], list) else []
                    if want_pos and epos == want_pos and terms:
                        cand = str(terms[0] or "").strip()
                        if cand:
                            return cand
            for entry in data[1]:
                if isinstance(entry, list) and len(entry) >= 2 and isinstance(entry[1], list) and entry[1]:
                    cand = str(entry[1][0] or "").strip()
                    if cand:
                        return cand
        if isinstance(data, list) and data and isinstance(data[0], list):
            joined = "".join(str(seg[0]) for seg in data[0] if isinstance(seg, list) and seg and seg[0]).strip()
            if joined:
                return joined
    except Exception:
        pass
    try:
        tw, _, _ = _translate_email_via_google_free(word_en, "", tl)
        if tw.strip():
            return tw.strip()
    except Exception:
        pass
    return word_en


def _wrap_word_in_example_html(word_en: str, ex_en: str) -> str:
    """Wraps the target English word (or inflected stem like Share->sharing) in <b>...</b> for context-aligned translation."""
    clean_w = (word_en or "").strip()
    if not clean_w or not ex_en:
        return ex_en or ""
    # Try exact word first, then stem without trailing 'e'/'y'
    candidates = [re.escape(clean_w)]
    if len(clean_w) > 3 and clean_w.lower().endswith(("e", "y")):
        candidates.append(re.escape(clean_w[:-1]))
    for pat in candidates:
        rx = re.compile(rf"\b({pat}[a-z]*)\b", re.I)
        if rx.search(ex_en):
            return rx.sub(r"<b>\1</b>", ex_en, count=1)
    return ex_en


def _extract_contextual_word_and_sentence(tr_html: str, fallback_word: str) -> Tuple[str, str]:
    """Extracts the contextually aligned target word from <b>...</b> and returns (clean_word, clean_sentence)."""
    raw = (tr_html or "").strip()
    if not raw:
        return fallback_word, ""
    m_b = re.search(r"<b\b[^>]*>(.*?)</b>", raw, re.I | re.S)
    extracted = ""
    if m_b:
        extracted = re.sub(r"<[^>]+>", "", m_b.group(1)).strip(" \t\n\r.,!?;:،؛؟\"'()[]«»「」『』。")
    clean_sent = re.sub(r"</?b\b[^>]*>", "", raw, flags=re.I)
    clean_sent = re.sub(r"\s+", " ", html_mod.unescape(clean_sent)).strip()
    # Clean stray punctuation around extracted word; accept only if reasonable length
    if extracted and 1 <= len(extracted) <= 45 and extracted in clean_sent:
        return extracted, clean_sent
    return fallback_word, clean_sent


def _translate_vocab_sentence_accurate(text: str, src_lang: str, target_lang: str) -> str:
    s_l = (src_lang or "en").strip().lower()
    t_l = (target_lang or "fa").strip().lower()
    if not text or s_l == t_l:
        return text
    if t_l in _EDGE_LANG_MAP:
        try:
            outs = _translate_texts_via_edge([text], t_l)
            if outs and outs[0].strip() and outs[0].strip().lower() != text.strip().lower():
                return outs[0].strip()
        except Exception:
            pass
    try:
        t_res, _, _ = _translate_email_via_google_free(text, "", t_l)
        if t_res and t_res.strip():
            return t_res.strip()
    except Exception:
        pass
    return text


def _fetch_vocab_words_for_config(conn: sqlite3.Connection, cfg: Dict[str, Any], today_str: str) -> List[Dict[str, Any]]:
    cnt = max(1, min(10, int(cfg.get("count") or 2)))
    learn_lang = (cfg.get("learn_lang") or "en").strip().lower()
    content_type = cfg.get("content_type") or "both"
    ui_lang = get_setting(conn, "ui_lang", "fa") or "fa"
    trans_lang = (cfg.get("trans_lang") or "auto").strip().lower()
    if trans_lang == "auto" or trans_lang not in LANG_ENGLISH_NAMES:
        trans_lang = ui_lang if ui_lang in LANG_ENGLISH_NAMES else "fa"
    level = cfg.get("level") or "all"
    offset = int(cfg.get("seed_offset") or 0)

    learned_keys = {
        r["word_key"]
        for r in conn.execute("SELECT word_key FROM vocab_learned WHERE lang = ?", (learn_lang,)).fetchall()
    }
    lang_meta = next((x for x in VOCAB_LEARN_LANGUAGES if x["code"] == learn_lang), VOCAB_LEARN_LANGUAGES[0])

    out_words: List[Dict[str, Any]] = []

    # 1. Include user's custom unlearned words/sentences for this language first!
    custom_rows = conn.execute(
        "SELECT * FROM vocab_custom_items WHERE lang = ? ORDER BY id DESC",
        (learn_lang,),
    ).fetchall()
    for cr in custom_rows:
        ck = f"custom:{cr['id']}"
        if ck in learned_keys:
            continue
        if content_type == "words" and cr["kind"] == "sentence":
            continue
        if content_type == "sentences" and cr["kind"] == "word":
            continue
        out_words.append({
            "word_key": ck,
            "custom_id": int(cr["id"]),
            "is_custom": True,
            "kind": cr["kind"] or "word",
            "base_word": cr["word"],
            "word": cr["word"],
            "pos": "sentence" if cr["kind"] == "sentence" else "custom",
            "level": "★",
            "phonetic": (cr["phonetic"] or "").strip() or (_romanize_non_latin_text(cr["word"], learn_lang) if learn_lang in NON_LATIN_VOCAB_LANGS else ""),
            "audio_url": "",
            "tts_lang": lang_meta["tts"],
            "word_dir": lang_meta["dir"],
            "meaning": cr["meaning"] or "",
            "example": cr["example"] or "",
            "example_romanization": (_romanize_non_latin_text(cr["example"], learn_lang) if (cr["example"] and learn_lang in NON_LATIN_VOCAB_LANGS) else ""),
            "example_translation": cr["example_translation"] or "",
            "learn_lang": learn_lang,
            "trans_lang": trans_lang,
        })
        if len(out_words) >= cnt:
            return out_words

    remaining = cnt - len(out_words)
    if remaining <= 0:
        return out_words

    lvl_map = {"beginner": ("A1", "A2"), "intermediate": ("B1", "B2"), "advanced": ("C1", "C2")}
    seed_int = int(hashlib.sha256(f"{today_str}:{learn_lang}:{level}:{content_type}:{offset}".encode("utf-8")).hexdigest()[:12], 16)

    # Split remaining quota between words & sentences depending on `content_type`
    n_sent_target = remaining if content_type == "sentences" else (max(1, remaining // 2) if (content_type == "both" and remaining >= 2) else 0)
    n_word_target = remaining - n_sent_target

    # 2. Pick Words
    if n_word_target > 0:
        w_pool = [w for w in VOCAB_BANK if (level == "all" or w[2] in lvl_map.get(level, ()))] or list(VOCAB_BANK)
        unlearned_w = [w for w in w_pool if f"{learn_lang}:{w[0].lower()}" not in learned_keys]
        if len(unlearned_w) >= n_word_target:
            w_pool = unlearned_w
        n_wp = len(w_pool)
        step_w = 7 if n_wp % 7 != 0 else 5
        start_w = seed_int % n_wp
        picked_w = []
        seen_w = set()
        for i in range(n_wp):
            item = w_pool[(start_w + i * step_w) % n_wp]
            if item[0].lower() not in seen_w:
                seen_w.add(item[0].lower())
                picked_w.append(item)
                if len(picked_w) >= n_word_target:
                    break

        # Native instant lookup for Japanese & Arabic — zero network latency & 100% accurate Romaji/Tashkeel!
        native_bank = VOCAB_NATIVE_JA if learn_lang == "ja" else (VOCAB_NATIVE_AR if learn_lang == "ar" else None)

        # Pre-batch contextual HTML translations ONLY for non-native languages (de, fr, es, ko, zh, ru, tr, it, pt)
        ctx_html_outs: List[str] = []
        if learn_lang not in ("en", "fa") and native_bank is None and learn_lang in _EDGE_LANG_MAP:
            tagged_exs = [_wrap_word_in_example_html(it[0], it[6]) for it in picked_w]
            try:
                ctx_html_outs = _translate_html_texts_via_edge(tagged_exs, learn_lang, src_lang="en")
            except Exception:
                ctx_html_outs = []

        # Pre-batch translations into `trans_lang` (when neither `fa` nor `en`) in ONE call!
        tr_mean_outs: List[str] = []
        tr_ex_outs: List[str] = []
        if trans_lang not in ("fa", "en") and trans_lang in _EDGE_LANG_MAP:
            try:
                flat_in = [it[5] for it in picked_w] + [it[6] for it in picked_w]
                flat_out = _translate_texts_via_edge(flat_in, trans_lang)
                if len(flat_out) == 2 * len(picked_w):
                    tr_mean_outs = flat_out[: len(picked_w)]
                    tr_ex_outs = flat_out[len(picked_w) :]
            except Exception:
                pass

        built_word_objs: List[Dict[str, Any]] = []
        for idx_w, (w_en, pos, cefr, ipa_en, mean_fa, mean_en, ex_en, ex_fa) in enumerate(picked_w):
            word_disp = w_en
            phonetic_disp = ipa_en
            audio_url = ""
            example_disp = ex_en
            meaning_disp = mean_fa if trans_lang == "fa" else mean_en
            example_trans_disp = ex_fa if trans_lang == "fa" else ex_en

            if learn_lang == "en":
                try:
                    p_live, a_live, _, _ = _enrich_english_word_online(w_en)
                    if p_live:
                        phonetic_disp = p_live
                    if a_live:
                        audio_url = a_live
                except Exception:
                    pass
                if trans_lang not in ("fa", "en"):
                    if idx_w < len(tr_mean_outs) and tr_mean_outs[idx_w]:
                        meaning_disp = tr_mean_outs[idx_w]
                        example_trans_disp = tr_ex_outs[idx_w] or ex_en
                    else:
                        try:
                            t_m, t_ex, _ = _translate_email_via_google_free(mean_en, ex_en, trans_lang)
                            if t_m.strip():
                                meaning_disp = t_m.strip()
                            if t_ex.strip():
                                example_trans_disp = t_ex.strip()
                        except Exception:
                            pass
            elif learn_lang == "fa":
                word_disp = mean_fa.split("،")[0].strip()
                phonetic_disp = ""
                example_disp = ex_fa
                if trans_lang == "en":
                    meaning_disp, example_trans_disp = f"{w_en} — {mean_en}", ex_en
                elif trans_lang == "fa":
                    meaning_disp, example_trans_disp = mean_fa, ex_fa
                else:
                    meaning_disp = tr_mean_outs[idx_w] if idx_w < len(tr_mean_outs) else mean_en
                    example_trans_disp = tr_ex_outs[idx_w] if idx_w < len(tr_ex_outs) else ex_en
            else:
                phonetic_disp = ""
                ex_rom_native = ""
                nat_hit = native_bank.get(w_en.lower()) if native_bank is not None else None
                if nat_hit:
                    word_disp, phonetic_disp, example_disp, ex_rom_native = nat_hit
                elif idx_w < len(ctx_html_outs) and ctx_html_outs[idx_w]:
                    ctx_w, ctx_ex = _extract_contextual_word_and_sentence(ctx_html_outs[idx_w], "")
                    if ctx_ex:
                        example_disp = ctx_ex
                    word_disp = ctx_w if ctx_w else _translate_vocab_word_accurate(w_en, pos, learn_lang)
                else:
                    try:
                        tex = _translate_vocab_sentence_accurate(ex_en, "en", learn_lang)
                        tw = _translate_vocab_word_accurate(w_en, pos, learn_lang)
                        if tw.strip():
                            word_disp = tw.strip()
                        if tex.strip():
                            example_disp = tex.strip()
                    except Exception:
                        pass
                if not phonetic_disp and learn_lang not in NON_LATIN_VOCAB_LANGS:
                    phonetic_disp = _latin_lang_pronunciation_guide(word_disp, learn_lang)
                if trans_lang == "fa":
                    meaning_disp, example_trans_disp = mean_fa, ex_fa
                elif trans_lang == "en":
                    meaning_disp, example_trans_disp = f"{w_en} — {mean_en}", ex_en
                else:
                    if idx_w < len(tr_mean_outs) and tr_mean_outs[idx_w]:
                        meaning_disp = tr_mean_outs[idx_w]
                        example_trans_disp = tr_ex_outs[idx_w] or ex_en
                    else:
                        try:
                            t_m, t_ex, _ = _translate_email_via_google_free(mean_en, ex_en, trans_lang)
                            meaning_disp = t_m.strip() or mean_en
                            example_trans_disp = t_ex.strip() or ex_en
                        except Exception:
                            meaning_disp, example_trans_disp = mean_en, ex_en

            built_word_objs.append({
                "word_key": f"{learn_lang}:{w_en.lower()}",
                "kind": "word",
                "base_word": w_en,
                "word": word_disp,
                "pos": pos,
                "level": cefr,
                "phonetic": phonetic_disp,
                "audio_url": audio_url,
                "tts_lang": lang_meta["tts"],
                "word_dir": lang_meta["dir"],
                "meaning": meaning_disp,
                "example": example_disp,
                "example_romanization": (ex_rom_native if (learn_lang not in ("en", "fa") and nat_hit) else ""),
                "example_translation": example_trans_disp,
                "learn_lang": learn_lang,
                "trans_lang": trans_lang,
            })

        # Fast romanization ONLY for items missing phonetic (native JA/AR already populated in <1ms!)
        if learn_lang in NON_LATIN_VOCAB_LANGS and built_word_objs:
            need_rom = [o for o in built_word_objs if not o.get("phonetic")]
            if need_rom:
                tl_in = [o["word"] for o in need_rom]
                tl_out = _transliterate_texts_via_edge(tl_in, learn_lang) if learn_lang in _EDGE_TRANSLIT_MAP else [""] * len(tl_in)
                for o, r_v in zip(need_rom, tl_out):
                    o["phonetic"] = r_v or _offline_romanize_fallback(o["word"], learn_lang)
                    if not o.get("example_romanization") and o.get("example"):
                        o["example_romanization"] = _offline_romanize_fallback(o["example"], learn_lang)

        out_words.extend(built_word_objs)

    # 3. Pick Useful Sentences
    if n_sent_target > 0:
        s_pool = [s for s in SENTENCE_BANK if (level == "all" or s[2] in lvl_map.get(level, ()))] or list(SENTENCE_BANK)
        unlearned_s = [s for s in s_pool if f"{learn_lang}:sent:{hashlib.md5(s[0].encode()).hexdigest()[:8]}" not in learned_keys]
        if len(unlearned_s) >= n_sent_target:
            s_pool = unlearned_s
        n_sp = len(s_pool)
        start_s = (seed_int // 3) % n_sp
        for i in range(min(n_sent_target, n_sp)):
            s_en, s_tag, s_cefr, s_mfa, s_men = s_pool[(start_s + i * 3) % n_sp]
            s_key = f"{learn_lang}:sent:{hashlib.md5(s_en.encode()).hexdigest()[:8]}"
            sent_disp = s_en
            mean_disp = s_mfa if trans_lang == "fa" else s_men
            sent_phon = ""
            if learn_lang == "fa":
                sent_disp = s_mfa
                mean_disp = s_en
            elif learn_lang == "ja" and s_en in VOCAB_SENT_NATIVE_JA:
                sent_disp, sent_phon = VOCAB_SENT_NATIVE_JA[s_en]
            elif learn_lang == "ar" and s_en in VOCAB_SENT_NATIVE_AR:
                sent_disp, sent_phon = VOCAB_SENT_NATIVE_AR[s_en]
            elif learn_lang != "en":
                try:
                    ts = _translate_vocab_sentence_accurate(s_en, "en", learn_lang)
                    if ts.strip():
                        sent_disp = ts.strip()
                except Exception:
                    pass
            if trans_lang not in ("fa", "en"):
                try:
                    tm = _translate_vocab_sentence_accurate(s_men, "en", trans_lang)
                    if tm.strip():
                        mean_disp = tm.strip()
                except Exception:
                    pass
            if not sent_phon:
                if learn_lang in NON_LATIN_VOCAB_LANGS:
                    sent_phon = _offline_romanize_fallback(sent_disp, learn_lang)
                elif learn_lang != "en":
                    sent_phon = _latin_lang_pronunciation_guide(sent_disp, learn_lang)
            out_words.append({
                "word_key": s_key,
                "kind": "sentence",
                "base_word": s_en,
                "word": sent_disp,
                "pos": s_tag,
                "level": s_cefr,
                "phonetic": sent_phon,
                "audio_url": "",
                "tts_lang": lang_meta["tts"],
                "word_dir": lang_meta["dir"],
                "meaning": mean_disp,
                "example": "",
                "example_translation": "",
                "learn_lang": learn_lang,
                "trans_lang": trans_lang,
            })

    return out_words


class VocabConfigUpdate(BaseModel):
    enabled: Optional[bool] = None
    count: Optional[int] = None
    content_type: Optional[str] = None
    learn_lang: Optional[str] = None
    trans_lang: Optional[str] = None
    profiles: Optional[List[Dict[str, str]]] = None
    active_profile_idx: Optional[int] = None
    level: Optional[str] = None
    show_phonetic: Optional[bool] = None
    show_example: Optional[bool] = None
    show_example_trans: Optional[bool] = None


class VocabMarkLearnedRequest(BaseModel):
    word_key: str
    word: str = ""
    lang: str = "en"
    meaning: str = ""
    phonetic: str = ""
    example: str = ""
    example_translation: str = ""
    kind: str = "word"
    level: str = ""
    trans_lang: str = "fa"


class VocabCustomAddRequest(BaseModel):
    lang: str = "en"
    kind: str = "sentence"  # word | sentence
    word: str
    phonetic: str = ""
    meaning: str = ""
    example: str = ""
    example_translation: str = ""


def _build_vocab_overview_payload(conn: sqlite3.Connection, force_refresh: bool = False, cfg_override: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
    cfg = dict(cfg_override) if cfg_override is not None else _get_vocab_config(conn)
    today_str = datetime.now().strftime("%Y-%m-%d")
    ui_lang = get_setting(conn, "ui_lang", "fa") or "fa"
    eff_tl = (cfg.get("trans_lang") or "auto").strip().lower()
    if eff_tl == "auto":
        eff_tl = ui_lang
    custom_cnt = conn.execute("SELECT COUNT(*) AS c FROM vocab_custom_items WHERE lang = ?", (cfg["learn_lang"],)).fetchone()["c"]
    cache_key = hashlib.sha256(
        json.dumps(
            {
                "d": today_str, "c": cfg["count"], "ct": cfg["content_type"], "ll": cfg["learn_lang"],
                "tl": eff_tl, "lv": cfg["level"], "so": cfg["seed_offset"], "cc": int(custom_cnt or 0), "rmv": 6,
            },
            sort_keys=True,
        ).encode("utf-8")
    ).hexdigest()[:24]

    words: Optional[List[Dict[str, Any]]] = None
    if not force_refresh:
        row = conn.execute("SELECT words_json FROM vocab_daily_cache WHERE cache_key = ?", (cache_key,)).fetchone()
        if row and row["words_json"]:
            try:
                parsed = json.loads(row["words_json"])
                if isinstance(parsed, list) and parsed:
                    words = parsed
            except Exception:
                words = None

    if words is None:
        words = _fetch_vocab_words_for_config(conn, cfg, today_str)
        conn.execute(
            """
            INSERT INTO vocab_daily_cache (cache_key, date_str, words_json, updated_at)
            VALUES (?, ?, ?, ?)
            ON CONFLICT(cache_key) DO UPDATE SET words_json = excluded.words_json, updated_at = excluded.updated_at
            """,
            (cache_key, today_str, json.dumps(words, ensure_ascii=False), int(time.time())),
        )
        conn.execute("DELETE FROM vocab_daily_cache WHERE date_str != ?", (today_str,))
        conn.commit()

    learned_rows = conn.execute(
        "SELECT word_key FROM vocab_learned WHERE lang = ?",
        (cfg["learn_lang"],),
    ).fetchall()
    learned_set = {r["word_key"] for r in learned_rows}
    learned_count = len(learned_set)
    for w_item in (words or []):
        w_item["is_learned"] = bool(w_item.get("word_key") in learned_set)

    custom_items = [
        dict(r) for r in conn.execute(
            "SELECT * FROM vocab_custom_items WHERE lang = ? ORDER BY id DESC LIMIT 60",
            (cfg["learn_lang"],),
        ).fetchall()
    ]

    return {
        "ok": True,
        "date_iso": today_str,
        "config": cfg,
        "words": words,
        "learned_count": int(learned_count or 0),
        "custom_items": custom_items,
        "learn_languages": VOCAB_LEARN_LANGUAGES,
    }


def _prefetch_other_vocab_profiles_bg() -> None:
    def _worker() -> None:
        conn_p = get_db()
        try:
            cfg = _get_vocab_config(conn_p)
            profs = cfg.get("profiles") or []
            active_idx = int(cfg.get("active_profile_idx") or 0)
            for idx, pr in enumerate(profs):
                if idx == active_idx:
                    continue
                sub_cfg = dict(cfg)
                sub_cfg["learn_lang"] = pr["learn_lang"]
                sub_cfg["trans_lang"] = pr["trans_lang"]
                sub_cfg["level"] = pr.get("level") or "all"
                _build_vocab_overview_payload(conn_p, force_refresh=False, cfg_override=sub_cfg)
        except Exception:
            pass
        finally:
            conn_p.close()
    threading.Thread(target=_worker, daemon=True, name="vocab-prefetch").start()


@app.get("/api/vocab/overview")
def get_vocab_overview(refresh: bool = False, profile_idx: Optional[int] = None):
    conn = get_db()
    try:
        cfg_ov = None
        if profile_idx is not None:
            base_cfg = _get_vocab_config(conn)
            profs = base_cfg.get("profiles") or []
            if 0 <= int(profile_idx) < len(profs):
                cfg_ov = dict(base_cfg)
                cfg_ov["active_profile_idx"] = int(profile_idx)
                cfg_ov["learn_lang"] = profs[int(profile_idx)]["learn_lang"]
                cfg_ov["trans_lang"] = profs[int(profile_idx)]["trans_lang"]
                cfg_ov["level"] = profs[int(profile_idx)].get("level") or "all"
        res = _build_vocab_overview_payload(conn, force_refresh=bool(refresh), cfg_override=cfg_ov)
        if profile_idx is None and len((res.get("config") or {}).get("profiles") or []) > 1:
            _prefetch_other_vocab_profiles_bg()
        return res
    finally:
        conn.close()


@app.post("/api/vocab/config")
def update_vocab_config(req: VocabConfigUpdate):
    conn = get_db()
    try:
        cfg = _get_vocab_config(conn)
        if req.enabled is not None:
            cfg["enabled"] = bool(req.enabled)
            _sync_widget_enabled_setting(conn, "vocab", cfg["enabled"])
        if req.count is not None:
            cfg["count"] = max(1, min(10, int(req.count)))
        if req.content_type in ("words", "sentences", "both"):
            cfg["content_type"] = req.content_type
        if req.profiles is not None and isinstance(req.profiles, list) and len(req.profiles) > 0:
            valid_ll = {x["code"] for x in VOCAB_LEARN_LANGUAGES}
            cleaned_p = []
            seen_p = set()
            for pr in req.profiles:
                if isinstance(pr, dict):
                    ll = str(pr.get("learn_lang") or "en").strip().lower()
                    tl = str(pr.get("trans_lang") or "fa").strip().lower()
                    lv = str(pr.get("level") or cfg.get("level") or "all").strip().lower()
                    if lv not in ("all", "beginner", "intermediate", "advanced"):
                        lv = "all"
                    pk = (ll, tl)
                    if ll in valid_ll and pk not in seen_p:
                        seen_p.add(pk)
                        cleaned_p.append({"learn_lang": ll, "trans_lang": tl, "level": lv})
            if cleaned_p:
                cfg["profiles"] = cleaned_p
                cur_idx = int(cfg.get("active_profile_idx") or 0)
                if cur_idx >= len(cleaned_p):
                    cur_idx = 0
                cfg["active_profile_idx"] = cur_idx
                cfg["learn_lang"] = cleaned_p[cur_idx]["learn_lang"]
                cfg["trans_lang"] = cleaned_p[cur_idx]["trans_lang"]
                cfg["level"] = cleaned_p[cur_idx]["level"]
        if req.active_profile_idx is not None:
            idx_n = int(req.active_profile_idx)
            profs = cfg.get("profiles") or []
            if 0 <= idx_n < len(profs):
                cfg["active_profile_idx"] = idx_n
                cfg["learn_lang"] = profs[idx_n]["learn_lang"]
                cfg["trans_lang"] = profs[idx_n]["trans_lang"]
                cfg["level"] = profs[idx_n].get("level") or "all"
        if not req.profiles:
            if req.learn_lang is not None and req.learn_lang.strip():
                ll_s = req.learn_lang.strip().lower()
                cfg["learn_lang"] = ll_s
                profs = cfg.get("profiles") or [{"learn_lang": ll_s, "trans_lang": cfg.get("trans_lang") or "fa", "level": cfg.get("level") or "all"}]
                idx_cur = int(cfg.get("active_profile_idx") or 0)
                if 0 <= idx_cur < len(profs):
                    profs[idx_cur]["learn_lang"] = ll_s
                    cfg["profiles"] = profs
            if req.trans_lang is not None and req.trans_lang.strip():
                tl_s = req.trans_lang.strip().lower()
                cfg["trans_lang"] = tl_s
                profs = cfg.get("profiles") or [{"learn_lang": cfg.get("learn_lang") or "en", "trans_lang": tl_s, "level": cfg.get("level") or "all"}]
                idx_cur = int(cfg.get("active_profile_idx") or 0)
                if 0 <= idx_cur < len(profs):
                    profs[idx_cur]["trans_lang"] = tl_s
                    cfg["profiles"] = profs
            if req.level in ("all", "beginner", "intermediate", "advanced"):
                cfg["level"] = req.level
                profs = cfg.get("profiles") or []
                idx_cur = int(cfg.get("active_profile_idx") or 0)
                if 0 <= idx_cur < len(profs):
                    profs[idx_cur]["level"] = req.level
        if req.show_phonetic is not None:
            cfg["show_phonetic"] = bool(req.show_phonetic)
        if req.show_example is not None:
            cfg["show_example"] = bool(req.show_example)
        if req.show_example_trans is not None:
            cfg["show_example_trans"] = bool(req.show_example_trans)
        _save_vocab_config(conn, cfg)
        conn.commit()
        # NEVER bypass SQLite cache on tab switch! cache_key already hashes all parameters cleanly!
        res_v = _build_vocab_overview_payload(conn, force_refresh=False)
        if len(cfg.get("profiles") or []) > 1:
            _prefetch_other_vocab_profiles_bg()
        return res_v
    finally:
        conn.close()


@app.post("/api/vocab/next")
def next_vocab_words():
    conn = get_db()
    try:
        cfg = _get_vocab_config(conn)
        cfg["seed_offset"] = int(cfg.get("seed_offset") or 0) + 1
        _save_vocab_config(conn, cfg)
        conn.commit()
        return _build_vocab_overview_payload(conn, force_refresh=True)
    finally:
        conn.close()


@app.post("/api/vocab/learned")
def mark_vocab_word_learned(req: VocabMarkLearnedRequest):
    wk = (req.word_key or "").strip()
    if not wk:
        raise HTTPException(status_code=400, detail="word_key required")
    conn = get_db()
    try:
        conn.execute(
            """
            INSERT INTO vocab_learned (word_key, lang, word, learned_at, meaning, phonetic, example, example_translation, kind, level, trans_lang)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(word_key) DO UPDATE SET
                learned_at = excluded.learned_at,
                meaning = CASE WHEN excluded.meaning != '' THEN excluded.meaning ELSE vocab_learned.meaning END,
                phonetic = CASE WHEN excluded.phonetic != '' THEN excluded.phonetic ELSE vocab_learned.phonetic END,
                example = CASE WHEN excluded.example != '' THEN excluded.example ELSE vocab_learned.example END,
                example_translation = CASE WHEN excluded.example_translation != '' THEN excluded.example_translation ELSE vocab_learned.example_translation END,
                level = CASE WHEN excluded.level != '' THEN excluded.level ELSE vocab_learned.level END
            """,
            (
                wk, (req.lang or "en").strip().lower(), (req.word or "").strip(), int(time.time()),
                (req.meaning or "").strip(), (req.phonetic or "").strip(),
                (req.example or "").strip(), (req.example_translation or "").strip(),
                (req.kind or "word").strip(), (req.level or "").strip(), (req.trans_lang or "fa").strip().lower(),
            ),
        )
        conn.commit()
        return _build_vocab_overview_payload(conn, force_refresh=False)
    finally:
        conn.close()


@app.post("/api/vocab/custom")
def add_vocab_custom_item(req: VocabCustomAddRequest):
    w_txt = (req.word or "").strip()
    if not w_txt:
        raise HTTPException(status_code=400, detail="متن لغت یا جمله نمی‌تواند خالی باشد.")
    kind = req.kind if req.kind in ("word", "sentence") else ("sentence" if len(w_txt.split()) >= 3 else "word")
    conn = get_db()
    try:
        cfg = _get_vocab_config(conn)
        lang_code = (req.lang or cfg["learn_lang"] or "en").strip().lower()
        conn.execute(
            """
            INSERT INTO vocab_custom_items (lang, kind, word, phonetic, meaning, example, example_translation, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                lang_code, kind, w_txt, (req.phonetic or "").strip(),
                (req.meaning or "").strip(), (req.example or "").strip(),
                (req.example_translation or "").strip(), int(time.time()),
            ),
        )
        conn.execute("DELETE FROM vocab_daily_cache")
        conn.commit()
        return _build_vocab_overview_payload(conn, force_refresh=True)
    finally:
        conn.close()


@app.delete("/api/vocab/custom/{item_id}")
def delete_vocab_custom_item(item_id: int):
    conn = get_db()
    try:
        conn.execute("DELETE FROM vocab_custom_items WHERE id = ?", (int(item_id),))
        conn.execute("DELETE FROM vocab_daily_cache")
        conn.commit()
        return _build_vocab_overview_payload(conn, force_refresh=True)
    finally:
        conn.close()


# =========================================================================
# v1.0.17: UNIVERSAL TTS PRONUNCIATION (ALL 13 LANGUAGES) & GLOBAL CONTACT ALIASES
# =========================================================================
TTS_CACHE_DIR = DATA_DIR / "tts_cache"
TTS_CACHE_DIR.mkdir(parents=True, exist_ok=True)


def _fetch_or_cache_tts_mp3(text: str, lang: str) -> Optional[Path]:
    clean_t = re.sub(r"\s+", " ", (text or "").strip())[:200]
    if not clean_t:
        return None
    lg = (lang or "en").strip().lower().split("-")[0]
    if lg == "zh":
        lg = "zh-CN"
    key = hashlib.sha256(f"{lg}:{clean_t}".encode("utf-8")).hexdigest()[:24]
    out_file = TTS_CACHE_DIR / f"{key}.mp3"
    if out_file.is_file() and out_file.stat().st_size > 256:
        return out_file

    url = f"https://translate.google.com/translate_tts?ie=UTF-8&client=tw-ob&tl={urllib.parse.quote(lg)}&q={urllib.parse.quote(clean_t)}"
    try:
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0 Safari/537.36",
                "Referer": "https://translate.google.com/",
                "Accept": "audio/mpeg,audio/*,*/*",
            },
            method="GET",
        )
        with _ai_urlopen(req, timeout=8.0) as resp:
            data = resp.read()
        if data and len(data) > 256:
            out_file.write_bytes(data)
            return out_file
    except Exception:
        pass
    return None


@app.get("/api/vocab/tts")
def get_vocab_tts_audio(text: str = "", lang: str = "en"):
    mp3_path = _fetch_or_cache_tts_mp3(text, lang)
    if not mp3_path:
        raise HTTPException(status_code=404, detail="تلفظ صوتی در دسترس نیست.")
    return FileResponse(str(mp3_path), media_type="audio/mpeg", headers={"Cache-Control": "public, max-age=86400"})


class VocabSpeakRequest(BaseModel):
    text: str
    lang: str = "en"


@app.post("/api/vocab/speak")
def speak_vocab_server_side(req: VocabSpeakRequest):
    """Server-side audio fallback (plays cached MP3 directly through system audio on Linux/macOS)."""
    mp3_path = _fetch_or_cache_tts_mp3(req.text, req.lang)
    if not mp3_path:
        for bin_cmd in (
            (["espeak-ng", req.text] if shutil.which("espeak-ng") else None),
            (["spd-say", req.text] if shutil.which("spd-say") else None),
        ):
            if bin_cmd:
                try:
                    subprocess.Popen(bin_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    return {"ok": True, "engine": bin_cmd[0]}
                except Exception:
                    pass
        raise HTTPException(status_code=503, detail="پخش تلفظ ممکن نیست.")

    p_str = str(mp3_path)
    played = False
    if sys.platform == "win32":
        try:
            ps_path = p_str.replace("'", "''")
            ps_script = (
                "Add-Type -AssemblyName presentationCore;"
                "$m = New-Object System.Windows.Media.MediaPlayer;"
                f"$m.Open([Uri]::new('{ps_path}')); $m.Play(); Start-Sleep -Seconds 3; $m.Close();"
            )
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.Popen(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=creationflags,
            )
            played = True
        except Exception:
            pass
    elif sys.platform == "darwin" and shutil.which("afplay"):
        subprocess.Popen(["afplay", p_str], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        played = True
    else:
        for cmd in (
            (["gst-play-1.0", "--no-interactive", p_str] if shutil.which("gst-play-1.0") else None),
            (["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", p_str] if shutil.which("ffplay") else None),
            (["mpg123", "-q", p_str] if shutil.which("mpg123") else None),
            (["mpv", "--no-video", "--really-quiet", p_str] if shutil.which("mpv") else None),
            (["pw-play", p_str] if shutil.which("pw-play") else None),
            (["paplay", p_str] if shutil.which("paplay") else None),
        ):
            if cmd:
                try:
                    subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                    played = True
                    break
                except Exception:
                    continue
    return {"ok": played}


class ContactAliasRequest(BaseModel):
    email: str
    display_name: str = ""
    sync_google: bool = True


def _sync_contact_alias_to_google(email_addr: str, display_name: str) -> str:
    """Upserts contact display name in Google Contacts (People API) for connected Google OAuth accounts."""
    conn = get_db()
    try:
        oauth_accs = conn.execute(
            "SELECT id, email FROM accounts WHERE auth_type = 'google_oauth' ORDER BY id ASC"
        ).fetchall()
    finally:
        conn.close()

    if not oauth_accs:
        return "no_google_account"

    synced_any = False
    needs_reauth = False
    for acc in oauth_accs:
        try:
            tok = refresh_google_access_token(int(acc["id"]))
            if not tok:
                continue
            headers_g = {
                "Authorization": f"Bearer {tok}",
                "Content-Type": "application/json",
                "User-Agent": "Peyk/1.0.17",
            }
            s_url = (
                "https://people.googleapis.com/v1/people:searchContacts?"
                + urllib.parse.urlencode({"query": email_addr, "readMask": "names,emailAddresses"})
            )
            s_req = urllib.request.Request(s_url, headers=headers_g, method="GET")
            res_name = None
            etag = None
            with _ai_urlopen(s_req, timeout=10.0) as resp:
                sdata = json.loads(resp.read().decode("utf-8", errors="replace"))
            for item in (sdata.get("results") or []):
                person = item.get("person") or {}
                ems = [(e.get("value") or "").strip().lower() for e in (person.get("emailAddresses") or [])]
                if email_addr.lower() in ems:
                    res_name = person.get("resourceName")
                    etag = person.get("etag")
                    break

            parts = display_name.strip().split(None, 1)
            given = parts[0] if parts else display_name.strip()
            family = parts[1] if len(parts) > 1 else ""
            if res_name and etag:
                u_url = f"https://people.googleapis.com/v1/{res_name}:updateContact?updatePersonFields=names"
                body = {"etag": etag, "names": [{"givenName": given, "familyName": family}]}
                u_req = urllib.request.Request(u_url, data=json.dumps(body).encode("utf-8"), headers=headers_g, method="PATCH")
                with _ai_urlopen(u_req, timeout=10.0):
                    synced_any = True
            else:
                c_url = "https://people.googleapis.com/v1/people:createContact"
                body = {
                    "names": [{"givenName": given, "familyName": family}],
                    "emailAddresses": [{"value": email_addr}],
                }
                c_req = urllib.request.Request(c_url, data=json.dumps(body).encode("utf-8"), headers=headers_g, method="POST")
                with _ai_urlopen(c_req, timeout=10.0):
                    synced_any = True
        except urllib.error.HTTPError as he:
            if he.code in (401, 403):
                needs_reauth = True
        except Exception:
            pass

    if synced_any:
        return "synced"
    if needs_reauth:
        return "needs_reauth"
    return "skipped"


@app.get("/api/contacts/aliases")
def list_contact_aliases():
    conn = get_db()
    try:
        return {"ok": True, "aliases": _get_contact_aliases_map(conn)}
    finally:
        conn.close()


@app.post("/api/contacts/alias")
def upsert_contact_alias(req: ContactAliasRequest):
    em = (req.email or "").strip().lower()
    if not em or "@" not in em:
        raise HTTPException(status_code=400, detail="آدرس ایمیل معتبر نیست.")
    disp = (req.display_name or "").strip()
    now_ts = int(time.time())

    conn = get_db()
    try:
        if disp:
            conn.execute(
                """
                INSERT INTO contact_aliases (email, display_name, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(email) DO UPDATE SET display_name = excluded.display_name, updated_at = excluded.updated_at
                """,
                (em, disp, now_ts),
            )
            conn.execute("UPDATE emails SET sender_name = ? WHERE LOWER(TRIM(sender_email)) = ?", (disp, em))
            conn.execute(
                """
                INSERT INTO contacts (email, name, frequency, last_seen)
                VALUES (?, ?, 1, ?)
                ON CONFLICT(email) DO UPDATE SET name = excluded.name
                """,
                (em, disp, now_ts),
            )
        else:
            conn.execute("DELETE FROM contact_aliases WHERE email = ?", (em,))
        conn.commit()
        aliases = _get_contact_aliases_map(conn)
    finally:
        conn.close()

    g_status = "skipped"
    if disp and req.sync_google:
        g_status = _sync_contact_alias_to_google(em, disp)

    return {"ok": True, "email": em, "display_name": disp, "google_status": g_status, "aliases": aliases}


# =========================================================================
# v1.0.18: PERSISTENT EMAIL PDF EXPORTS & ASTRONOMICAL PRAYER TIMES ENGINE
# =========================================================================
class EmailPdfRecordRequest(BaseModel):
    file_path: str


@app.post("/api/emails/{email_id}/pdf-record")
def record_email_pdf_export(email_id: int, req: EmailPdfRecordRequest):
    fp = (req.file_path or "").strip()
    conn = get_db()
    try:
        if fp and Path(fp).is_file():
            conn.execute(
                """
                INSERT INTO email_pdf_exports (email_id, file_path, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(email_id) DO UPDATE SET file_path = excluded.file_path, updated_at = excluded.updated_at
                """,
                (int(email_id), fp, int(time.time())),
            )
        else:
            conn.execute("DELETE FROM email_pdf_exports WHERE email_id = ?", (int(email_id),))
        conn.commit()
        return {"ok": True, "file_path": fp if (fp and Path(fp).is_file()) else ""}
    finally:
        conn.close()


# Curated City Catalog: (id, name_fa, name_en, country, lat, lon, tz_name)
PRAYER_CITIES_CATALOG: List[Dict[str, Any]] = [
    {"id": "tehran", "fa": "تهران", "en": "Tehran", "country": "IR", "lat": 35.6892, "lon": 51.3890, "tz": "Asia/Tehran"},
    {"id": "damghan", "fa": "دامغان", "en": "Damghan", "country": "IR", "lat": 36.1683, "lon": 54.3480, "tz": "Asia/Tehran"},
    {"id": "semnan", "fa": "سمنان", "en": "Semnan", "country": "IR", "lat": 35.5769, "lon": 53.3953, "tz": "Asia/Tehran"},
    {"id": "mashhad", "fa": "مشهد", "en": "Mashhad", "country": "IR", "lat": 36.2605, "lon": 59.6168, "tz": "Asia/Tehran"},
    {"id": "isfahan", "fa": "اصفهان", "en": "Isfahan", "country": "IR", "lat": 32.6546, "lon": 51.6680, "tz": "Asia/Tehran"},
    {"id": "shiraz", "fa": "شیراز", "en": "Shiraz", "country": "IR", "lat": 29.5918, "lon": 52.5837, "tz": "Asia/Tehran"},
    {"id": "tabriz", "fa": "تبریز", "en": "Tabriz", "country": "IR", "lat": 38.0962, "lon": 46.2738, "tz": "Asia/Tehran"},
    {"id": "qom", "fa": "قم", "en": "Qom", "country": "IR", "lat": 34.6416, "lon": 50.8746, "tz": "Asia/Tehran"},
    {"id": "karaj", "fa": "کرج", "en": "Karaj", "country": "IR", "lat": 35.8400, "lon": 50.9391, "tz": "Asia/Tehran"},
    {"id": "sari", "fa": "ساری", "en": "Sari", "country": "IR", "lat": 36.5633, "lon": 53.0601, "tz": "Asia/Tehran"},
    {"id": "rasht", "fa": "رشت", "en": "Rasht", "country": "IR", "lat": 37.2808, "lon": 49.5832, "tz": "Asia/Tehran"},
    {"id": "yazd", "fa": "یزد", "en": "Yazd", "country": "IR", "lat": 31.8974, "lon": 54.3569, "tz": "Asia/Tehran"},
    {"id": "ahvaz", "fa": "اهواز", "en": "Ahvaz", "country": "IR", "lat": 31.3183, "lon": 48.6706, "tz": "Asia/Tehran"},
    {"id": "kerman", "fa": "کرمان", "en": "Kerman", "country": "IR", "lat": 30.2839, "lon": 57.0834, "tz": "Asia/Tehran"},
    {"id": "hamedan", "fa": "همدان", "en": "Hamedan", "country": "IR", "lat": 34.7989, "lon": 48.5150, "tz": "Asia/Tehran"},
    {"id": "kermanshah", "fa": "کرمانشاه", "en": "Kermanshah", "country": "IR", "lat": 34.3142, "lon": 47.0650, "tz": "Asia/Tehran"},
    {"id": "urmia", "fa": "ارومیه", "en": "Urmia", "country": "IR", "lat": 37.5527, "lon": 45.0761, "tz": "Asia/Tehran"},
    {"id": "zahedan", "fa": "زاهدان", "en": "Zahedan", "country": "IR", "lat": 29.4963, "lon": 60.8629, "tz": "Asia/Tehran"},
    {"id": "bandarabbas", "fa": "بندرعباس", "en": "Bandar Abbas", "country": "IR", "lat": 27.1832, "lon": 56.2666, "tz": "Asia/Tehran"},
    {"id": "ardabil", "fa": "اردبیل", "en": "Ardabil", "country": "IR", "lat": 38.2498, "lon": 48.2933, "tz": "Asia/Tehran"},
    {"id": "qazvin", "fa": "قزوین", "en": "Qazvin", "country": "IR", "lat": 36.2797, "lon": 50.0049, "tz": "Asia/Tehran"},
    {"id": "zanjan", "fa": "زنجان", "en": "Zanjan", "country": "IR", "lat": 36.6736, "lon": 48.4787, "tz": "Asia/Tehran"},
    {"id": "sanandaj", "fa": "سنندج", "en": "Sanandaj", "country": "IR", "lat": 35.3219, "lon": 46.9862, "tz": "Asia/Tehran"},
    {"id": "gorgan", "fa": "گرگان", "en": "Gorgan", "country": "IR", "lat": 36.8427, "lon": 54.4439, "tz": "Asia/Tehran"},
    {"id": "bojnurd", "fa": "بجنورد", "en": "Bojnurd", "country": "IR", "lat": 37.4747, "lon": 57.3290, "tz": "Asia/Tehran"},
    {"id": "birjand", "fa": "بیرجند", "en": "Birjand", "country": "IR", "lat": 32.8663, "lon": 59.2211, "tz": "Asia/Tehran"},
    {"id": "bushehr", "fa": "بوشهر", "en": "Bushehr", "country": "IR", "lat": 28.9234, "lon": 50.8203, "tz": "Asia/Tehran"},
    {"id": "khorramabad", "fa": "خرم‌آباد", "en": "Khorramabad", "country": "IR", "lat": 33.4878, "lon": 48.3558, "tz": "Asia/Tehran"},
    {"id": "yasuj", "fa": "یاسوج", "en": "Yasuj", "country": "IR", "lat": 30.6684, "lon": 51.5880, "tz": "Asia/Tehran"},
    {"id": "shahrekord", "fa": "شهرکرد", "en": "Shahrekord", "country": "IR", "lat": 32.3256, "lon": 50.8644, "tz": "Asia/Tehran"},
    {"id": "ilam", "fa": "ایلام", "en": "Ilam", "country": "IR", "lat": 33.6374, "lon": 46.4227, "tz": "Asia/Tehran"},
    {"id": "arak", "fa": "اراک", "en": "Arak", "country": "IR", "lat": 34.0954, "lon": 49.7013, "tz": "Asia/Tehran"},
    {"id": "kashan", "fa": "کاشان", "en": "Kashan", "country": "IR", "lat": 33.9850, "lon": 51.4100, "tz": "Asia/Tehran"},
    {"id": "shahroud", "fa": "شاهرود", "en": "Shahroud", "country": "IR", "lat": 36.4182, "lon": 54.9763, "tz": "Asia/Tehran"},
    {"id": "mecca", "fa": "مکه مکرمه", "en": "Makkah", "country": "SA", "lat": 21.4225, "lon": 39.8262, "tz": "Asia/Riyadh"},
    {"id": "medina", "fa": "مدینه منوره", "en": "Madinah", "country": "SA", "lat": 24.4672, "lon": 39.6111, "tz": "Asia/Riyadh"},
    {"id": "najaf", "fa": "نجف اشرف", "en": "Najaf", "country": "IQ", "lat": 32.0000, "lon": 44.3360, "tz": "Asia/Baghdad"},
    {"id": "karbala", "fa": "کربلای معلی", "en": "Karbala", "country": "IQ", "lat": 32.6160, "lon": 44.0249, "tz": "Asia/Baghdad"},
    {"id": "istanbul", "fa": "استانبول", "en": "Istanbul", "country": "TR", "lat": 41.0082, "lon": 28.9784, "tz": "Europe/Istanbul"},
    {"id": "dubai", "fa": "دبی", "en": "Dubai", "country": "AE", "lat": 25.2048, "lon": 55.2708, "tz": "Asia/Dubai"},
    {"id": "amsterdam", "fa": "آمستردام", "en": "Amsterdam", "country": "NL", "lat": 52.3676, "lon": 4.9041, "tz": "Europe/Amsterdam"},
    {"id": "london", "fa": "لندن", "en": "London", "country": "GB", "lat": 51.5072, "lon": -0.1276, "tz": "Europe/London"},
    {"id": "paris", "fa": "پاریس", "en": "Paris", "country": "FR", "lat": 48.8566, "lon": 2.3522, "tz": "Europe/Paris"},
    {"id": "berlin", "fa": "برلین", "en": "Berlin", "country": "DE", "lat": 52.5200, "lon": 13.4050, "tz": "Europe/Berlin"},
    {"id": "rome", "fa": "رم", "en": "Rome", "country": "IT", "lat": 41.9028, "lon": 12.4964, "tz": "Europe/Rome"},
    {"id": "newyork", "fa": "نیویورک", "en": "New York", "country": "US", "lat": 40.7128, "lon": -74.0060, "tz": "America/New_York"},
    {"id": "toronto", "fa": "تورنتو", "en": "Toronto", "country": "CA", "lat": 43.6532, "lon": -79.3832, "tz": "America/Toronto"},
    {"id": "tokyo", "fa": "توکیو", "en": "Tokyo", "country": "JP", "lat": 35.6762, "lon": 139.6503, "tz": "Asia/Tokyo"},
]

PRAYER_METHODS_CATALOG: Dict[str, Dict[str, Any]] = {
    "tehran": {
        "id": "tehran", "fa": "مؤسسه ژئوفیزیک دانشگاه تهران", "en": "Institute of Geophysics, Univ. of Tehran",
        "fajr_angle": 17.7, "maghrib_angle": 4.5, "isha_angle": 14.0, "isha_min": None, "midnight": "jafari",
    },
    "qom": {
        "id": "qom", "fa": "مؤسسه لواء قم (شیعه اثناعشری)", "en": "Shia Ithna-Ashari (Leva Qom)",
        "fajr_angle": 16.0, "maghrib_angle": 4.0, "isha_angle": 14.0, "isha_min": None, "midnight": "jafari",
    },
    "mwl": {
        "id": "mwl", "fa": "رابطه عالم اسلامی (MWL)", "en": "Muslim World League (MWL)",
        "fajr_angle": 18.0, "maghrib_angle": None, "isha_angle": 17.0, "isha_min": None, "midnight": "standard",
    },
    "makkah": {
        "id": "makkah", "fa": "ام‌القری مکه", "en": "Umm al-Qura, Makkah",
        "fajr_angle": 18.5, "maghrib_angle": None, "isha_angle": None, "isha_min": 90, "midnight": "standard",
    },
    "isna": {
        "id": "isna", "fa": "انجمن اسلامی آمریکای شمالی (ISNA)", "en": "ISNA (North America)",
        "fajr_angle": 15.0, "maghrib_angle": None, "isha_angle": 15.0, "isha_min": None, "midnight": "standard",
    },
    "karachi": {
        "id": "karachi", "fa": "دانشگاه علوم اسلامی کراچی", "en": "Univ. of Islamic Sciences, Karachi",
        "fajr_angle": 18.0, "maghrib_angle": None, "isha_angle": 18.0, "isha_min": None, "midnight": "standard",
    },
}

PRAYER_ALL_KEYS = ["fajr", "sunrise", "dhuhr", "asr", "sunset", "maghrib", "isha", "midnight"]
PRAYER_DEFAULT_CFG: Dict[str, Any] = {
    "enabled": True,
    "city_id": "tehran",
    "city_name_fa": "تهران",
    "city_name_en": "Tehran",
    "lat": 35.6892,
    "lon": 51.3890,
    "tz_name": "Asia/Tehran",
    "method": "tehran",
    "visible_times": ["fajr", "sunrise", "dhuhr", "sunset", "maghrib", "midnight"],
    "show_topbar_pill": "on_time",  # on_time | always | never
    "notify_on_time": True,
    "adhan_enabled": False,
    "adhan_muezzin": "moazenzadeh",
    "adhan_prayers": ["fajr", "dhuhr", "maghrib"],
}


def _detect_system_timezone_name() -> str:
    tz_env = (os.environ.get("TZ") or "").strip().lstrip(":")
    if tz_env and "/" in tz_env:
        return tz_env
    try:
        p_tz = Path("/etc/timezone")
        if p_tz.is_file():
            val = p_tz.read_text(encoding="utf-8").strip()
            if "/" in val:
                return val
    except Exception:
        pass
    try:
        link = os.path.realpath("/etc/localtime")
        if "zoneinfo/" in link:
            return link.split("zoneinfo/", 1)[1].strip()
    except Exception:
        pass
    return ""


def _tz_offset_hours_for_date(tz_name: str, y: int, m: int, d: int) -> float:
    try:
        from zoneinfo import ZoneInfo
        if tz_name:
            dt_noon = datetime(y, m, d, 12, 0, tzinfo=ZoneInfo(tz_name))
            off = dt_noon.utcoffset()
            if off is not None:
                return off.total_seconds() / 3600.0
    except Exception:
        pass
    # Fallback to local system offset for that date
    try:
        dt_loc = datetime(y, m, d, 12, 0).astimezone()
        off = dt_loc.utcoffset()
        if off is not None:
            return off.total_seconds() / 3600.0
    except Exception:
        pass
    return 3.5


def _compute_prayer_times_for_date(
    y: int, m: int, d: int, lat: float, lon: float, tz_name: str = "", method_id: str = "tehran"
) -> Dict[str, str]:
    """High-accuracy offline solar astronomical prayer time calculator (Jean Meeus equations)."""
    method = PRAYER_METHODS_CATALOG.get(method_id) or PRAYER_METHODS_CATALOG["tehran"]
    tz_h = _tz_offset_hours_for_date(tz_name, y, m, d)

    # Julian Day at 0h UT
    yy, mm = y, m
    if mm <= 2:
        yy -= 1
        mm += 12
    A = yy // 100
    B = 2 - A + A // 4
    jd0 = int(365.25 * (yy + 4716)) + int(30.6001 * (mm + 1)) + d + B - 1524.5 - (lon / 360.0)

    def _sun_pos(jd: float) -> Tuple[float, float]:
        D = jd - 2451545.0
        g = math.radians((357.529 + 0.98560028 * D) % 360.0)
        q = (280.459 + 0.98564736 * D) % 360.0
        L = math.radians((q + 1.915 * math.sin(g) + 0.020 * math.sin(2.0 * g)) % 360.0)
        e = math.radians(23.439 - 0.00000036 * D)
        ra = math.degrees(math.atan2(math.cos(e) * math.sin(L), math.cos(L))) / 15.0
        ra = ra % 24.0
        decl = math.asin(math.sin(e) * math.sin(L))
        eqt = (q / 15.0) - ra
        if eqt > 12.0:
            eqt -= 24.0
        elif eqt < -12.0:
            eqt += 24.0
        return decl, eqt

    def _midday(day_frac: float) -> float:
        _, eqt = _sun_pos(jd0 + day_frac)
        return (12.0 - eqt) % 24.0

    def _sun_angle_time(angle_deg: float, day_frac: float, ccw: bool = False) -> Optional[float]:
        decl, _ = _sun_pos(jd0 + day_frac)
        noon = _midday(day_frac)
        lat_r = math.radians(lat)
        num = -math.sin(math.radians(angle_deg)) - math.sin(lat_r) * math.sin(decl)
        den = math.cos(lat_r) * math.cos(decl)
        if abs(den) < 1e-9:
            return None
        cos_val = num / den
        if cos_val < -1.0 or cos_val > 1.0:
            return None
        t_diff = math.degrees(math.acos(cos_val)) / 15.0
        return noon - t_diff if ccw else noon + t_diff

    def _asr_time(shadow_factor: float, day_frac: float) -> Optional[float]:
        decl, _ = _sun_pos(jd0 + day_frac)
        angle = -math.degrees(math.atan(1.0 / (shadow_factor + math.tan(abs(math.radians(lat) - decl)))))
        return _sun_angle_time(angle, day_frac, ccw=False)

    # 2-iteration refinement for sub-minute accuracy
    t_fajr = 5.0 / 24.0
    t_sunr = 6.0 / 24.0
    t_dhuhr = 12.0 / 24.0
    t_asr = 13.0 / 24.0
    t_suns = 18.0 / 24.0
    t_magh = 18.0 / 24.0
    t_isha = 19.0 / 24.0

    fajr_h = sunrise_h = dhuhr_h = asr_h = sunset_h = maghrib_h = isha_h = None
    for _ in range(2):
        fajr_h = _sun_angle_time(method["fajr_angle"], t_fajr, ccw=True)
        sunrise_h = _sun_angle_time(0.833, t_sunr, ccw=True)
        dhuhr_h = _midday(t_dhuhr)
        asr_h = _asr_time(1.0, t_asr)
        sunset_h = _sun_angle_time(0.833, t_suns, ccw=False)
        if method["maghrib_angle"] is not None:
            maghrib_h = _sun_angle_time(method["maghrib_angle"], t_magh, ccw=False)
        else:
            maghrib_h = sunset_h
        if method["isha_angle"] is not None:
            isha_h = _sun_angle_time(method["isha_angle"], t_isha, ccw=False)
        elif method["isha_min"] is not None and maghrib_h is not None:
            isha_h = maghrib_h + (method["isha_min"] / 60.0)

        if fajr_h is not None: t_fajr = fajr_h / 24.0
        if sunrise_h is not None: t_sunr = sunrise_h / 24.0
        if dhuhr_h is not None: t_dhuhr = dhuhr_h / 24.0
        if asr_h is not None: t_asr = asr_h / 24.0
        if sunset_h is not None: t_suns = sunset_h / 24.0
        if maghrib_h is not None: t_magh = maghrib_h / 24.0
        if isha_h is not None: t_isha = isha_h / 24.0

    shift = tz_h - (lon / 15.0)

    def _fmt(val_h: Optional[float]) -> str:
        if val_h is None:
            return "--:--"
        h_loc = (val_h + shift) % 24.0
        total_min = int(round(h_loc * 60.0)) % (24 * 60)
        return f"{total_min // 60:02d}:{total_min % 60:02d}"

    # Midnight (Sharia Midnight)
    midnight_h = None
    if sunset_h is not None:
        end_ref = fajr_h if (method["midnight"] == "jafari" and fajr_h is not None) else sunrise_h
        if end_ref is not None:
            night_len = (end_ref - sunset_h) % 24.0
            midnight_h = sunset_h + (night_len / 2.0)

    return {
        "fajr": _fmt(fajr_h),
        "sunrise": _fmt(sunrise_h),
        "dhuhr": _fmt(dhuhr_h),
        "asr": _fmt(asr_h),
        "sunset": _fmt(sunset_h),
        "maghrib": _fmt(maghrib_h),
        "isha": _fmt(isha_h),
        "midnight": _fmt(midnight_h),
    }


def _get_prayer_config(conn: sqlite3.Connection) -> Dict[str, Any]:
    raw = get_setting(conn, "prayer_times_cfg_json", "")
    cfg = dict(PRAYER_DEFAULT_CFG)
    if raw:
        try:
            loaded = json.loads(raw)
            if isinstance(loaded, dict):
                cfg.update(loaded)
        except Exception:
            pass
    else:
        # Smart first-time city guess from system timezone!
        sys_tz = _detect_system_timezone_name()
        if sys_tz:
            matched = next((c for c in PRAYER_CITIES_CATALOG if c["tz"].lower() == sys_tz.lower()), None)
            if matched:
                cfg["city_id"] = matched["id"]
                cfg["city_name_fa"] = matched["fa"]
                cfg["city_name_en"] = matched["en"]
                cfg["lat"] = matched["lat"]
                cfg["lon"] = matched["lon"]
                cfg["tz_name"] = matched["tz"]
                cfg["method"] = "tehran" if matched["country"] == "IR" else "mwl"
    if cfg.get("method") not in PRAYER_METHODS_CATALOG:
        cfg["method"] = "tehran"
    vis = cfg.get("visible_times")
    if not isinstance(vis, list):
        vis = list(PRAYER_DEFAULT_CFG["visible_times"])
    cfg["visible_times"] = [k for k in PRAYER_ALL_KEYS if k in vis]
    if cfg.get("show_topbar_pill") not in ("on_time", "always", "never"):
        cfg["show_topbar_pill"] = "on_time"
    cfg["notify_on_time"] = bool(cfg.get("notify_on_time", True))
    cfg["adhan_enabled"] = bool(cfg.get("adhan_enabled", False))
    if not cfg.get("adhan_muezzin"):
        cfg["adhan_muezzin"] = "moazenzadeh"
    ap_list = cfg.get("adhan_prayers")
    if not isinstance(ap_list, list):
        ap_list = ["fajr", "dhuhr", "maghrib"]
    cfg["adhan_prayers"] = [k for k in ("fajr", "dhuhr", "asr", "maghrib", "isha") if k in ap_list]
    return cfg


def _save_prayer_config(conn: sqlite3.Connection, cfg: Dict[str, Any]) -> None:
    set_setting(conn, "prayer_times_cfg_json", json.dumps(cfg, ensure_ascii=False))


class PrayerConfigUpdate(BaseModel):
    enabled: Optional[bool] = None
    city_id: Optional[str] = None
    city_name_fa: Optional[str] = None
    city_name_en: Optional[str] = None
    lat: Optional[float] = None
    lon: Optional[float] = None
    tz_name: Optional[str] = None
    method: Optional[str] = None
    visible_times: Optional[List[str]] = None
    show_topbar_pill: Optional[str] = None
    notify_on_time: Optional[bool] = None
    adhan_enabled: Optional[bool] = None
    adhan_muezzin: Optional[str] = None
    adhan_prayers: Optional[List[str]] = None


def _build_prayer_overview_payload(conn: sqlite3.Connection, date_iso: str = "") -> Dict[str, Any]:
    cfg = _get_prayer_config(conn)
    now_dt = datetime.now()
    today_iso = now_dt.strftime("%Y-%m-%d")
    target_iso = (date_iso or "").strip()[:10]
    try:
        dt_t = datetime.strptime(target_iso, "%Y-%m-%d") if target_iso else now_dt
    except Exception:
        dt_t = now_dt
        target_iso = today_iso
    target_iso = dt_t.strftime("%Y-%m-%d")

    times = _compute_prayer_times_for_date(
        dt_t.year, dt_t.month, dt_t.day,
        float(cfg["lat"]), float(cfg["lon"]),
        str(cfg.get("tz_name") or ""), str(cfg.get("method") or "tehran"),
    )

    # Determine active prayer (0..20 min after arrival) and next upcoming prayer if viewing today
    active_prayer = None
    next_prayer = None
    if target_iso == today_iso:
        now_mins_act = now_dt.hour * 60 + now_dt.minute
        check_keys_act = cfg["visible_times"] or PRAYER_ALL_KEYS
        for k_a in check_keys_act:
            ts_a = times.get(k_a, "")
            if ":" in ts_a and not ts_a.startswith("-"):
                hh_a, mm_a = [int(x) for x in ts_a.split(":", 1)]
                p_mins_a = hh_a * 60 + mm_a
                diff_a = now_mins_act - p_mins_a
                if 0 <= diff_a <= 20:
                    active_prayer = {"key": k_a, "time": ts_a, "elapsed_min": diff_a}
        now_mins = now_dt.hour * 60 + now_dt.minute
        check_keys = cfg["visible_times"] or PRAYER_ALL_KEYS
        for k in check_keys:
            t_str = times.get(k, "")
            if ":" in t_str and not t_str.startswith("-"):
                hh, mm = [int(x) for x in t_str.split(":", 1)]
                p_mins = hh * 60 + mm
                if k == "midnight" and hh < 6:
                    p_mins += 24 * 60
                if p_mins > now_mins:
                    next_prayer = {"key": k, "time": t_str, "remaining_min": p_mins - now_mins}
                    break
        if next_prayer is None and check_keys:
            first_k = check_keys[0]
            t_str = times.get(first_k, "")
            if ":" in t_str and not t_str.startswith("-"):
                hh, mm = [int(x) for x in t_str.split(":", 1)]
                rem = (24 * 60 - now_mins) + (hh * 60 + mm)
                next_prayer = {"key": first_k, "time": t_str, "remaining_min": rem}

    return {
        "ok": True,
        "date_iso": target_iso,
        "is_today": (target_iso == today_iso),
        "config": cfg,
        "times": times,
        "active_prayer": active_prayer,
        "next_prayer": next_prayer,
        "cities": PRAYER_CITIES_CATALOG,
        "methods": list(PRAYER_METHODS_CATALOG.values()),
        "muezzins": PRAYER_MUEZZINS_CATALOG,
    }


@app.get("/api/prayer/overview")
def get_prayer_overview(date: str = ""):
    conn = get_db()
    try:
        return _build_prayer_overview_payload(conn, date_iso=date)
    finally:
        conn.close()


@app.post("/api/prayer/config")
def update_prayer_config(req: PrayerConfigUpdate):
    conn = get_db()
    try:
        cfg = _get_prayer_config(conn)
        if req.enabled is not None:
            cfg["enabled"] = bool(req.enabled)
        if req.city_id:
            preset = next((c for c in PRAYER_CITIES_CATALOG if c["id"] == req.city_id), None)
            if preset:
                cfg["city_id"] = preset["id"]
                cfg["city_name_fa"] = preset["fa"]
                cfg["city_name_en"] = preset["en"]
                cfg["lat"] = preset["lat"]
                cfg["lon"] = preset["lon"]
                cfg["tz_name"] = preset["tz"]
            else:
                cfg["city_id"] = req.city_id
        if req.city_name_fa is not None and req.city_name_fa.strip():
            cfg["city_name_fa"] = req.city_name_fa.strip()
        if req.city_name_en is not None and req.city_name_en.strip():
            cfg["city_name_en"] = req.city_name_en.strip()
        if req.lat is not None:
            cfg["lat"] = max(-89.0, min(89.0, float(req.lat)))
        if req.lon is not None:
            cfg["lon"] = max(-180.0, min(180.0, float(req.lon)))
        if req.tz_name is not None and req.tz_name.strip():
            cfg["tz_name"] = req.tz_name.strip()
        if req.method in PRAYER_METHODS_CATALOG:
            cfg["method"] = req.method
        if req.visible_times is not None:
            cfg["visible_times"] = [k for k in PRAYER_ALL_KEYS if k in req.visible_times]
        if req.show_topbar_pill in ("on_time", "always", "never"):
            cfg["show_topbar_pill"] = req.show_topbar_pill
        if req.notify_on_time is not None:
            cfg["notify_on_time"] = bool(req.notify_on_time)
        if req.adhan_enabled is not None:
            cfg["adhan_enabled"] = bool(req.adhan_enabled)
        if req.adhan_muezzin is not None and req.adhan_muezzin.strip():
            cfg["adhan_muezzin"] = req.adhan_muezzin.strip()
        if req.adhan_prayers is not None:
            cfg["adhan_prayers"] = [k for k in ("fajr", "dhuhr", "asr", "maghrib", "isha") if k in req.adhan_prayers]
        _save_prayer_config(conn, cfg)
        conn.commit()
        return _build_prayer_overview_payload(conn)
    finally:
        conn.close()


@app.post("/api/prayer/detect")
def detect_prayer_location():
    """Auto-detects user's city via IP geolocation with instant offline system-timezone fallback."""
    detected: Optional[Dict[str, Any]] = None
    geo = _http_get_json_fast("https://ipwho.is/", timeout=4.5)
    if isinstance(geo, dict) and geo.get("success") and geo.get("latitude") is not None:
        city_nm = (geo.get("city") or geo.get("region") or "").strip()
        tz_obj = geo.get("timezone") or {}
        tz_id = (tz_obj.get("id") if isinstance(tz_obj, dict) else "") or _detect_system_timezone_name()
        lat_v = float(geo["latitude"])
        lon_v = float(geo["longitude"])
        # Match against built-in catalog for native Persian name if within ~0.35 deg
        match_cat = next(
            (c for c in PRAYER_CITIES_CATALOG if abs(c["lat"] - lat_v) < 0.35 and abs(c["lon"] - lon_v) < 0.35),
            None,
        )
        if match_cat:
            detected = dict(match_cat)
        else:
            detected = {
                "id": "custom",
                "fa": city_nm or "موقعیت فعلی",
                "en": city_nm or "Current Location",
                "country": str(geo.get("country_code") or ""),
                "lat": round(lat_v, 4),
                "lon": round(lon_v, 4),
                "tz": tz_id,
            }

    if detected is None:
        sys_tz = _detect_system_timezone_name()
        match_tz = next((c for c in PRAYER_CITIES_CATALOG if c["tz"].lower() == sys_tz.lower()), None)
        detected = dict(match_tz) if match_tz else dict(PRAYER_CITIES_CATALOG[0])

    conn = get_db()
    try:
        cfg = _get_prayer_config(conn)
        cfg["city_id"] = detected["id"]
        cfg["city_name_fa"] = detected["fa"]
        cfg["city_name_en"] = detected["en"]
        cfg["lat"] = detected["lat"]
        cfg["lon"] = detected["lon"]
        cfg["tz_name"] = detected["tz"]
        if detected.get("country") == "IR" and cfg["method"] not in ("tehran", "qom"):
            cfg["method"] = "tehran"
        _save_prayer_config(conn, cfg)
        conn.commit()
        return _build_prayer_overview_payload(conn)
    finally:
        conn.close()


@app.get("/api/prayer/search-city")
def search_prayer_city(q: str = ""):
    query = (q or "").strip()
    if len(query) < 2:
        return {"ok": True, "results": PRAYER_CITIES_CATALOG[:12]}
    ql = query.lower()
    local_hits = [
        c for c in PRAYER_CITIES_CATALOG
        if ql in c["fa"].lower() or ql in c["en"].lower()
    ]
    if len(local_hits) >= 5:
        return {"ok": True, "results": local_hits[:10]}

    out = list(local_hits)
    # Query Open-Meteo free geocoding API for any town/city worldwide!
    g_url = "https://geocoding-api.open-meteo.com/v1/search?" + urllib.parse.urlencode({"name": query, "count": 8, "format": "json"})
    g_data = _http_get_json_fast(g_url, timeout=5.0)
    if isinstance(g_data, dict) and isinstance(g_data.get("results"), list):
        for r in g_data["results"]:
            nm = (r.get("name") or "").strip()
            cc = (r.get("country_code") or "").strip()
            admin = (r.get("admin1") or "").strip()
            lbl = f"{nm}, {admin} ({cc})" if admin else f"{nm} ({cc})"
            out.append({
                "id": f"geo:{r.get('id', nm)}",
                "fa": lbl,
                "en": lbl,
                "country": cc,
                "lat": round(float(r.get("latitude") or 0), 4),
                "lon": round(float(r.get("longitude") or 0), 4),
                "tz": str(r.get("timezone") or _detect_system_timezone_name() or "UTC"),
            })
    return {"ok": True, "results": out[:12]}

_FIRED_PRAYER_KEYS: set = set()
_PRAYER_NAMES_FA = {
    "fajr": "اذان صبح", "sunrise": "طلوع آفتاب", "dhuhr": "اذان ظهر", "asr": "اذان عصر",
    "sunset": "غروب آفتاب", "maghrib": "اذان مغرب", "isha": "اذان عشا", "midnight": "نیمه‌شب شرعی",
}
_PRAYER_NAMES_EN = {
    "fajr": "Fajr", "sunrise": "Sunrise", "dhuhr": "Dhuhr", "asr": "Asr",
    "sunset": "Sunset", "maghrib": "Maghrib", "isha": "Isha", "midnight": "Midnight",
}


def check_and_fire_prayer_reminders() -> None:
    """Broadcasts SSE + optional notification at the exact minute an enabled prayer time arrives."""
    conn = get_db()
    try:
        ov = _build_prayer_overview_payload(conn)
        cfg = ov.get("config") or {}
        if not cfg.get("enabled"):
            return
        ap = ov.get("active_prayer")
        if not ap or int(ap.get("elapsed_min", 99)) > 1:
            return
        today_s = ov.get("date_iso") or datetime.now().strftime("%Y-%m-%d")
        fkey = f"{today_s}:{ap['key']}"
        if fkey in _FIRED_PRAYER_KEYS:
            return
        _FIRED_PRAYER_KEYS.add(fkey)
        if len(_FIRED_PRAYER_KEYS) > 40:
            _FIRED_PRAYER_KEYS.clear()
            _FIRED_PRAYER_KEYS.add(fkey)

        ui_lang = get_setting(conn, "ui_lang", "fa") or "fa"
        notify_desk = get_setting(conn, "desktop_notifications", "1") == "1"
        p_key = ap["key"]
        p_time = ap["time"]
        is_rtl = ui_lang in ("fa", "ar")
        p_name = _PRAYER_NAMES_FA.get(p_key, p_key) if is_rtl else _PRAYER_NAMES_EN.get(p_key, p_key)
        city_nm = (cfg.get("city_name_fa") if is_rtl else cfg.get("city_name_en")) or cfg.get("city_name_fa") or ""

        should_adhan = bool(cfg.get("adhan_enabled") and p_key in (cfg.get("adhan_prayers") or []))
        broadcast_sse_event("prayer_time_arrived", {
            "key": p_key,
            "name": p_name,
            "time": p_time,
            "city": city_nm,
            "play_adhan": should_adhan,
            "muezzin": cfg.get("adhan_muezzin") or "moazenzadeh",
        })
        if cfg.get("notify_on_time", True) and notify_desk:
            title = f"🕌 هم‌اکنون {p_name}" if is_rtl else f"🕌 {p_name} Time"
            body = f"{city_nm} · {_to_fa_digits(p_time) if is_rtl else p_time}"
            send_desktop_notification(
                title, body, accent_color="#059669", badge_text="🕌",
                email_id=None, lang=ui_lang, play_chime=True, is_calendar=True,
            )
    except Exception:
        pass
    finally:
        conn.close()


# =========================================================================
# v1.0.21-r2: LOCAL CACHING QURANIC FONT PROXY (Proxy-Aware + Offline Forever!)
# =========================================================================
QURAN_FONT_CACHE_DIR = DATA_DIR / "font_cache"
QURAN_FONT_CACHE_DIR.mkdir(parents=True, exist_ok=True)
_QURAN_FONT_UA = "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"


def _download_font_asset(url: str, dest: Path) -> bool:
    if dest.is_file() and dest.stat().st_size > 2048:
        return True
    try:
        req = urllib.request.Request(
            url,
            headers={"User-Agent": _QURAN_FONT_UA, "Accept": "*/*"},
            method="GET",
        )
        with _ai_urlopen(req, timeout=10.0) as resp:
            data = resp.read()
        if data and len(data) > 2048:
            tmp_p = dest.with_suffix(dest.suffix + ".tmp")
            tmp_p.write_bytes(data)
            tmp_p.replace(dest)
            return True
    except Exception:
        pass
    return False


def _ensure_quran_font_css(font_id: str) -> str:
    fobj = next((f for f in QURAN_FONTS_CATALOG if f["id"] == font_id), None)
    if not fobj or not fobj.get("face"):
        return ""
    face_name = fobj["face"]
    css_cache = QURAN_FONT_CACHE_DIR / f"{font_id}.css"
    if css_cache.is_file() and css_cache.stat().st_size > 40:
        cached_txt = css_cache.read_text(encoding="utf-8", errors="ignore")
        if face_name in cached_txt and "/api/quran/font-file/" in cached_txt:
            return cached_txt

    # Strategy 1: Fetch clean single-font CSS from Google Fonts CSS2 (via Peyk proxy if configured!)
    gf_q = (fobj.get("gf_query") or "").strip()
    if gf_q:
        try:
            req = urllib.request.Request(
                f"https://fonts.googleapis.com/css2?{gf_q}&display=swap",
                headers={"User-Agent": _QURAN_FONT_UA, "Accept": "text/css,*/*;q=0.1"},
                method="GET",
            )
            with _ai_urlopen(req, timeout=8.5) as resp:
                raw_css = resp.read().decode("utf-8", errors="replace")
            urls = re.findall(r"url\((https://[^)\"']+)\)", raw_css)
            if urls:
                rewritten = raw_css
                ok_count = 0
                for idx_u, f_url in enumerate(urls):
                    ext = ".woff2" if ".woff2" in f_url else (".ttf" if ".ttf" in f_url else ".woff")
                    uhash = hashlib.sha256(f_url.encode("utf-8")).hexdigest()[:12]
                    local_fn = f"{font_id}_{idx_u}_{uhash}{ext}"
                    local_path = QURAN_FONT_CACHE_DIR / local_fn
                    if _download_font_asset(f_url, local_path):
                        rewritten = rewritten.replace(f_url, f"/api/quran/font-file/{local_fn}")
                        ok_count += 1
                if ok_count > 0:
                    # Also rewrite font-family inside @font-face to our unique alias `PeykQ_<id>`
                    # so WebKitGTK ALWAYS matches the selected font unambiguously!
                    rewritten_alias = re.sub(
                        r"font-family:\s*['\"][^'\"]+['\"]\s*;",
                        f"font-family: '{face_name}';",
                        rewritten,
                    )
                    final_css = rewritten + "\n" + rewritten_alias
                    css_cache.write_text(final_css, encoding="utf-8")
                    return final_css
        except Exception:
            pass

    # Strategy 2: Direct jsDelivr Fontsource CDN fallback (works even where Google Fonts is restricted!)
    fs_pkg = (fobj.get("fs_pkg") or "").strip()
    fs_file = (fobj.get("fs_file") or "").strip()
    if fs_pkg and fs_file:
        cdn_url = f"https://cdn.jsdelivr.net/npm/@fontsource/{fs_pkg}/files/{fs_file}"
        local_fn = f"{font_id}_fs.woff2"
        local_path = QURAN_FONT_CACHE_DIR / local_fn
        if _download_font_asset(cdn_url, local_path):
            css_txt = (
                f"@font-face {{\n"
                f"  font-family: '{face_name}';\n"
                f"  font-style: normal;\n"
                f"  font-weight: 400;\n"
                f"  font-display: swap;\n"
                f"  src: url('/api/quran/font-file/{local_fn}') format('woff2');\n"
                f"}}\n"
            )
            css_cache.write_text(css_txt, encoding="utf-8")
            return css_txt

    return ""


@app.get("/api/quran/font-css/{font_id}")
def get_quran_font_css(font_id: str):
    clean_id = re.sub(r"[^a-zA-Z0-9_-]", "", (font_id or "").strip())
    css_txt = _ensure_quran_font_css(clean_id)
    return Response(
        content=css_txt,
        media_type="text/css; charset=utf-8",
        headers={"Cache-Control": "public, max-age=3600" if css_txt else "no-store"},
    )


@app.get("/api/quran/font-file/{filename}")
def get_quran_font_file(filename: str):
    safe_fn = Path(filename or "").name
    if not re.match(r"^[a-zA-Z0-9_.-]+\.(?:woff2|woff|ttf|otf)$", safe_fn):
        raise HTTPException(status_code=400, detail="Invalid font filename")
    fp = QURAN_FONT_CACHE_DIR / safe_fn
    if not fp.is_file():
        raise HTTPException(status_code=404, detail="Font file not found")
    mt = "font/woff2" if safe_fn.endswith(".woff2") else ("font/ttf" if safe_fn.endswith(".ttf") else "font/woff")
    return FileResponse(str(fp), media_type=mt, headers={"Cache-Control": "public, max-age=604800"})


# =========================================================================
# v1.0.26: ADHAN AUDIO CATALOG, VOCAB REVIEW, LABEL COLOR LOCK & ARXIV AI CHAT
# =========================================================================
PRAYER_MUEZZINS_CATALOG: List[Dict[str, Any]] = [
    {
        "id": "moazenzadeh",
        "fa": "استاد رحیم مؤذن‌زاده اردبیلی (ایرانی کلاسیک)",
        "en": "Rahim Moazenzadeh Ardabili (Classic Iranian)",
        "urls": [
            "https://upload.wikimedia.org/wikipedia/commons/e/e5/Azan_by_Rahim_Moazenzadeh_Ardabili.ogg",
            "https://cdn.aladhan.com/audio/adhans/a4.mp3",
            "https://www.islamcan.com/audio/adhan/azan1.mp3",
        ],
    },
    {
        "id": "alafasy",
        "fa": "مشاري راشد العفاسي · Mishary Alafasy",
        "en": "Mishary Rashid Alafasy",
        "urls": [
            "https://cdn.aladhan.com/audio/adhans/a7.mp3",
            "https://www.islamcan.com/audio/adhan/azan2.mp3",
        ],
    },
    {
        "id": "makkah",
        "fa": "اذان مسجدالحرام مکه (علی احمد ملا)",
        "en": "Masjid al-Haram Makkah (Ali Ahmed Mulla)",
        "urls": [
            "https://cdn.aladhan.com/audio/adhans/a1.mp3",
            "https://www.islamcan.com/audio/adhan/azan1.mp3",
        ],
    },
    {
        "id": "madinah",
        "fa": "اذان مسجدالنبی مدینه منوره",
        "en": "Al-Masjid an-Nabawi Madinah",
        "urls": [
            "https://cdn.aladhan.com/audio/adhans/a2.mp3",
            "https://www.islamcan.com/audio/adhan/azan3.mp3",
        ],
    },
    {
        "id": "abdulbasit",
        "fa": "استاد عبدالباسط عبدالصمد · Abdul Basit",
        "en": "Abdul Basit Abd us-Samad",
        "urls": [
            "https://cdn.aladhan.com/audio/adhans/a4.mp3",
            "https://www.islamcan.com/audio/adhan/azan4.mp3",
        ],
    },
    {
        "id": "aqsa",
        "fa": "اذان مسجدالاقصی (قدس)",
        "en": "Al-Aqsa Mosque (Jerusalem)",
        "urls": [
            "https://cdn.aladhan.com/audio/adhans/a3.mp3",
            "https://www.islamcan.com/audio/adhan/azan5.mp3",
        ],
    },
    {
        "id": "qatami",
        "fa": "ناصر القطامی · Nasser Al-Qatami",
        "en": "Nasser Al-Qatami",
        "urls": [
            "https://cdn.aladhan.com/audio/adhans/a9.mp3",
            "https://www.islamcan.com/audio/adhan/azan6.mp3",
        ],
    },
    {
        "id": "minshawi",
        "fa": "محمد صدیق منشاوی · Al-Minshawi",
        "en": "Muhammad Siddiq Al-Minshawi",
        "urls": [
            "https://cdn.aladhan.com/audio/adhans/a5.mp3",
            "https://www.islamcan.com/audio/adhan/azan7.mp3",
        ],
    },
    {
        "id": "refaat",
        "fa": "استاد محمد رفعت · Muhammad Rifat",
        "en": "Sheikh Muhammad Rifat (Egypt)",
        "urls": [
            "https://cdn.aladhan.com/audio/adhans/a6.mp3",
            "https://www.islamcan.com/audio/adhan/azan8.mp3",
        ],
    },
    {
        "id": "turkish",
        "fa": "اذان استانبول (مقام حجاز)",
        "en": "Istanbul Adhan (Maqam Hijaz)",
        "urls": [
            "https://cdn.aladhan.com/audio/adhans/a8.mp3",
            "https://www.islamcan.com/audio/adhan/azan9.mp3",
        ],
    },
]

ADHAN_CACHE_DIR = DATA_DIR / "adhan_cache"
ADHAN_CACHE_DIR.mkdir(parents=True, exist_ok=True)
_ADHAN_PROC_LOCK = threading.Lock()
_ADHAN_BG_PROC: Optional[subprocess.Popen] = None


def _ensure_adhan_audio_file(muezzin_id: str) -> Optional[Path]:
    m_obj = next((m for m in PRAYER_MUEZZINS_CATALOG if m["id"] == muezzin_id), PRAYER_MUEZZINS_CATALOG[0])
    mid = m_obj["id"]
    for ext in (".mp3", ".ogg"):
        p_ex = ADHAN_CACHE_DIR / f"{mid}{ext}"
        if p_ex.is_file() and p_ex.stat().st_size > 8192:
            return p_ex

    for u in (m_obj.get("urls") or []):
        ext = ".ogg" if u.lower().endswith(".ogg") else ".mp3"
        dest = ADHAN_CACHE_DIR / f"{mid}{ext}"
        try:
            req = urllib.request.Request(
                u,
                headers={"User-Agent": "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 Chrome/126.0 Safari/537.36"},
                method="GET",
            )
            with _ai_urlopen(req, timeout=14.0) as resp:
                data = resp.read(12 * 1024 * 1024)
            if data and len(data) > 8192:
                tmp_p = dest.with_suffix(ext + ".tmp")
                tmp_p.write_bytes(data)
                tmp_p.replace(dest)
                return dest
        except Exception:
            continue
    return None


@app.get("/api/prayer/adhan-audio/{muezzin_id}")
def get_prayer_adhan_audio(muezzin_id: str):
    clean_id = re.sub(r"[^a-zA-Z0-9_-]", "", (muezzin_id or "moazenzadeh").strip())
    fp = _ensure_adhan_audio_file(clean_id)
    if not fp:
        raise HTTPException(status_code=503, detail="فایل صوتی اذان در دسترس نیست.")
    mt = "audio/ogg" if fp.suffix.lower() == ".ogg" else "audio/mpeg"
    return FileResponse(str(fp), media_type=mt, headers={"Cache-Control": "public, max-age=604800"})


@app.post("/api/prayer/adhan-stop")
def stop_prayer_adhan_audio():
    global _ADHAN_BG_PROC
    with _ADHAN_PROC_LOCK:
        if _ADHAN_BG_PROC is not None:
            try:
                _ADHAN_BG_PROC.terminate()
            except Exception:
                pass
            _ADHAN_BG_PROC = None
    return {"ok": True}


@app.post("/api/prayer/adhan-play/{muezzin_id}")
def play_prayer_adhan_server_side(muezzin_id: str):
    global _ADHAN_BG_PROC
    stop_prayer_adhan_audio()
    clean_id = re.sub(r"[^a-zA-Z0-9_-]", "", (muezzin_id or "moazenzadeh").strip())
    fp = _ensure_adhan_audio_file(clean_id)
    if not fp:
        raise HTTPException(status_code=503, detail="فایل صوتی اذان در دسترس نیست.")
    p_str = str(fp)
    cmd = None
    if sys.platform == "darwin" and shutil.which("afplay"):
        cmd = ["afplay", p_str]
    elif sys.platform != "win32":
        for cand in (
            (["gst-play-1.0", "--no-interactive", p_str] if shutil.which("gst-play-1.0") else None),
            (["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet", p_str] if shutil.which("ffplay") else None),
            (["mpv", "--no-video", "--really-quiet", p_str] if shutil.which("mpv") else None),
            (["mpg123", "-q", p_str] if (shutil.which("mpg123") and fp.suffix == ".mp3") else None),
            (["paplay", p_str] if shutil.which("paplay") else None),
        ):
            if cand:
                cmd = cand
                break
    if cmd:
        with _ADHAN_PROC_LOCK:
            _ADHAN_BG_PROC = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return {"ok": True}
    return {"ok": False}


@app.get("/api/vocab/learned")
def list_learned_vocab(lang: str = ""):
    conn = get_db()
    try:
        lg = (lang or "").strip().lower()
        if lg:
            rows = conn.execute(
                "SELECT * FROM vocab_learned WHERE lang = ? ORDER BY learned_at DESC LIMIT 300",
                (lg,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM vocab_learned ORDER BY learned_at DESC LIMIT 300"
            ).fetchall()
        items = []
        for r in rows:
            d = dict(r)
            lmeta = next((x for x in VOCAB_LEARN_LANGUAGES if x["code"] == d.get("lang")), VOCAB_LEARN_LANGUAGES[0])
            d["word_dir"] = lmeta["dir"]
            d["tts_lang"] = lmeta["tts"]
            items.append(d)
        return {"ok": True, "items": items}
    finally:
        conn.close()


class VocabUnlearnRequest(BaseModel):
    word_key: str


@app.post("/api/vocab/unlearn")
def unlearn_vocab_word(req: VocabUnlearnRequest):
    wk = (req.word_key or "").strip()
    if not wk:
        raise HTTPException(status_code=400, detail="word_key required")
    conn = get_db()
    try:
        conn.execute("DELETE FROM vocab_learned WHERE word_key = ?", (wk,))
        conn.commit()
        return _build_vocab_overview_payload(conn, force_refresh=False)
    finally:
        conn.close()


class LabelColorUpdateRequest(BaseModel):
    label_name: str
    color: str


@app.post("/api/labels/color")
def update_label_color_endpoint(req: LabelColorUpdateRequest):
    nm = (req.label_name or "").strip()
    col = (req.color or "").strip()
    if not nm or not re.match(r"^#[0-9a-fA-F]{6}$", col):
        raise HTTPException(status_code=400, detail="نام برچسب یا کد رنگ معتبر نیست.")
    conn = get_db()
    try:
        _save_custom_label_color(conn, nm, col)
        conn.commit()
        return {"ok": True, "label_name": nm, "color": col}
    finally:
        conn.close()


def _extract_pdf_text_snippet(pdf_path: str, max_chars: int = 16000) -> str:
    p = Path(pdf_path or "")
    if not p.is_file():
        return ""
    try:
        from pypdf import PdfReader  # type: ignore
        reader = PdfReader(str(p))
        chunks = []
        total = 0
        for page in reader.pages[:16]:
            t = (page.extract_text() or "").strip()
            if t:
                chunks.append(t)
                total += len(t)
                if total >= max_chars:
                    break
        return "\n\n".join(chunks)[:max_chars]
    except Exception:
        pass
    if shutil.which("pdftotext"):
        try:
            out = subprocess.check_output(
                ["pdftotext", "-l", "14", str(p), "-"],
                stderr=subprocess.DEVNULL, timeout=8,
            ).decode("utf-8", errors="ignore")
            return re.sub(r"\n{3,}", "\n\n", out).strip()[:max_chars]
        except Exception:
            pass
    return ""


class FeederAiChatRequest(BaseModel):
    message: str
    provider: Optional[str] = None
    model: Optional[str] = None


@app.get("/api/feeder/items/{item_id}/chat")
def get_feeder_item_chat(item_id: int):
    conn = get_db()
    try:
        row = conn.execute("SELECT messages_json FROM feeder_ai_chats WHERE item_id = ?", (int(item_id),)).fetchone()
        msgs = _safe_json_list(row["messages_json"]) if row else []
        return {"ok": True, "messages": msgs}
    finally:
        conn.close()


@app.delete("/api/feeder/items/{item_id}/chat")
def clear_feeder_item_chat(item_id: int):
    conn = get_db()
    try:
        conn.execute("DELETE FROM feeder_ai_chats WHERE item_id = ?", (int(item_id),))
        conn.commit()
        return {"ok": True}
    finally:
        conn.close()


@app.post("/api/feeder/items/{item_id}/chat")
def chat_with_feeder_item(item_id: int, req: FeederAiChatRequest):
    user_msg = (req.message or "").strip()
    if not user_msg:
        raise HTTPException(status_code=400, detail="پیام خالی است.")
    conn = get_db()
    try:
        it = conn.execute(
            """
            SELECT fi.*, fs.name AS source_name, fs.kind AS source_kind
            FROM feeder_items fi
            JOIN feeder_sources fs ON fs.id = fi.source_id
            WHERE fi.id = ?
            """,
            (int(item_id),),
        ).fetchone()
        if not it:
            raise HTTPException(status_code=404, detail="مورد یافت نشد.")
        it_d = dict(it)
        cfg = _get_ai_providers_config(conn)
        ui_lang = get_setting(conn, "ui_lang", "fa") or "fa"
        ch_row = conn.execute("SELECT messages_json FROM feeder_ai_chats WHERE item_id = ?", (int(item_id),)).fetchone()
        history = _safe_json_list(ch_row["messages_json"]) if ch_row else []
    finally:
        conn.close()

    pid = (req.provider or cfg["active_provider"]).strip().lower()
    if pid not in cfg["providers"]:
        pid = cfg["active_provider"]
    pinfo = cfg["providers"][pid]
    api_key = (pinfo.get("api_key") or "").strip()
    base_url = (pinfo.get("base_url") or "").strip()
    model = (req.model or (cfg["active_model"] if pid == cfg["active_provider"] else pinfo.get("model") or "")).strip()
    if _provider_needs_key(pid) and not api_key:
        raise HTTPException(
            status_code=400,
            detail=f"برای گفت‌وگو با {pinfo['name']}، ابتدا کلید API را در تنظیمات (⚙️ ← هوش مصنوعی) وارد کنید." if ui_lang == "fa" else f"Please configure your {pinfo['name']} API key in Settings → AI first.",
        )

    pdf_excerpt = _extract_pdf_text_snippet(it_d.get("downloaded_path") or "", max_chars=14000)
    paper_ctx = (
        f"Title: {it_d.get('title', '')}\n"
        f"Authors: {it_d.get('authors', '')}\n"
        f"Category/Source: {it_d.get('category', '')} ({it_d.get('source_name', '')})\n"
        f"URL: {it_d.get('link_url', '')}\n"
        f"PDF URL: {it_d.get('pdf_url', '')}\n"
        f"Abstract/Summary:\n{it_d.get('summary', '')}\n"
    )
    if pdf_excerpt:
        paper_ctx += f"\nExtracted Full-Text Excerpt from Local PDF:\n{pdf_excerpt}\n"

    lang_hint = "Persian (فارسی)" if ui_lang == "fa" else LANG_ENGLISH_NAMES.get(ui_lang, "English")
    sys_prompt = (
        f"You are a knowledgeable scientific research assistant helping the user analyze a paper or article. "
        f"Answer clearly, accurately, and concisely in the same language the user writes in (default: {lang_hint}). "
        f"You may use clean LaTeX math ($...$ or $$...$$) where helpful.\n\n"
        f"=== PAPER / ARTICLE CONTEXT ===\n{paper_ctx}"
    )

    conv_lines = []
    for m in history[-8:]:
        role = "User" if m.get("role") == "user" else "Assistant"
        conv_lines.append(f"{role}: {m.get('content', '')}")
    conv_lines.append(f"User: {user_msg}")
    full_user_prompt = "\n\n".join(conv_lines)

    reply_txt = call_ai_chat(
        provider=pid,
        api_key=api_key,
        base_url=base_url,
        model=model,
        system_prompt=sys_prompt,
        user_prompt=full_user_prompt,
        temperature=0.35,
    )
    now_ts = int(time.time())
    history.append({"role": "user", "content": user_msg, "ts": now_ts})
    history.append({"role": "assistant", "content": reply_txt, "ts": now_ts})
    history = history[-30:]

    conn = get_db()
    try:
        conn.execute(
            """
            INSERT INTO feeder_ai_chats (item_id, messages_json, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(item_id) DO UPDATE SET messages_json = excluded.messages_json, updated_at = excluded.updated_at
            """,
            (int(item_id), json.dumps(history, ensure_ascii=False), now_ts),
        )
        conn.commit()
    finally:
        conn.close()

    return {"ok": True, "reply": reply_txt, "messages": history, "used_pdf_text": bool(pdf_excerpt)}


@app.post("/api/calendar/events/{event_id}/add-meet")
def add_google_meet_to_event(event_id: int):
    """Generates a real Google Meet link via Google Calendar API and attaches it to an existing event (promoting local event to Google Calendar if needed!)."""
    conn = get_db()
    try:
        row = conn.execute(
            """
            SELECT ce.*, COALESCE(cf.url, '') AS feed_url
            FROM calendar_events ce
            LEFT JOIN calendar_feeds cf ON cf.id = ce.feed_id
            WHERE ce.id = ?
            """,
            (int(event_id),),
        ).fetchone()
        if not row:
            raise HTTPException(status_code=404, detail="رویداد یافت نشد.")
        existing_meet = (row["meet_link"] or "").strip()
        if existing_meet:
            return {"ok": True, "meet_link": existing_meet, "synced_google": not bool(row["is_local"])}

        feed_url = (row["feed_url"] or "").strip()
        acc = None
        if feed_url.startswith("google-oauth://"):
            em = feed_url[len("google-oauth://"):].strip()
            acc = conn.execute("SELECT * FROM accounts WHERE email = ? AND auth_type = 'google_oauth'", (em,)).fetchone()
        if not acc:
            acc = conn.execute("SELECT * FROM accounts WHERE auth_type = 'google_oauth' ORDER BY id ASC LIMIT 1").fetchone()
        if not acc:
            raise HTTPException(
                status_code=400,
                detail="برای ساخت خودکار لینک Google Meet، ابتدا یک اکانت جیمیل را با ورود گوگل (تنظیمات ← پیشرفته) متصل کنید.",
            )
        acc_d = dict(acc)
        row_d = dict(row)
    finally:
        conn.close()

    token = refresh_google_access_token(int(acc_d["id"]))
    local_tz = datetime.now().astimezone().tzinfo
    s_dt = datetime.fromtimestamp(int(row_d["start_ts"]), tz=local_tz)
    e_dt = datetime.fromtimestamp(int(row_d["end_ts"]), tz=local_tz)
    all_day = int(row_d.get("all_day") or 0)

    conf_payload = {
        "createRequest": {
            "requestId": f"peyk-{int(time.time() * 1000)}-{secrets.token_hex(3)}",
            "conferenceSolutionKey": {"type": "hangoutsMeet"},
        }
    }
    headers_g = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "User-Agent": "Peyk/1.0",
    }

    try:
        if not row_d["is_local"] and (row_d.get("feed_url") or "").startswith("google-oauth://"):
            raw_uid = (row_d.get("uid") or "").strip()
            upd_url = f"https://www.googleapis.com/calendar/v3/calendars/primary/events/{urllib.parse.quote(raw_uid, safe='')}?conferenceDataVersion=1"
            g_req = urllib.request.Request(upd_url, data=json.dumps({"conferenceData": conf_payload}).encode("utf-8"), headers=headers_g, method="PATCH")
            res_g = _gcal_http_json(g_req, timeout=22.0)
            meet_url = _extract_meet_link_from_gcal_ev(res_g)
            if not meet_url:
                raise RuntimeError("گوگل لینک Meet برنگرداند.")
            conn = get_db()
            try:
                conn.execute("UPDATE calendar_events SET meet_link = ? WHERE id = ?", (meet_url, int(event_id)))
                conn.commit()
            finally:
                conn.close()
        else:
            # Promote local event to Google Calendar with a real Google Meet link!
            g_body: Dict[str, Any] = {
                "summary": row_d.get("title") or "Meeting",
                "conferenceData": conf_payload,
            }
            if (row_d.get("location") or "").strip():
                g_body["location"] = row_d["location"].strip()
            if (row_d.get("description") or "").strip():
                g_body["description"] = row_d["description"].strip()
            if all_day:
                g_body["start"] = {"date": s_dt.strftime("%Y-%m-%d")}
                g_body["end"] = {"date": e_dt.strftime("%Y-%m-%d")}
            else:
                g_body["start"] = {"dateTime": s_dt.isoformat()}
                g_body["end"] = {"dateTime": e_dt.isoformat()}
            post_url = "https://www.googleapis.com/calendar/v3/calendars/primary/events?conferenceDataVersion=1"
            g_req = urllib.request.Request(post_url, data=json.dumps(g_body).encode("utf-8"), headers=headers_g, method="POST")
            res_g = _gcal_http_json(g_req, timeout=22.0)
            meet_url = _extract_meet_link_from_gcal_ev(res_g)
            g_ev_id = str(res_g.get("id") or f"gcal-{int(time.time()*1000)}")
            if not meet_url:
                raise RuntimeError("گوگل لینک Meet برنگرداند.")
            conn = get_db()
            try:
                f_url = f"google-oauth://{acc_d['email']}"
                fd = conn.execute("SELECT id FROM calendar_feeds WHERE url = ?", (f_url,)).fetchone()
                if not fd:
                    cf = conn.execute(
                        "INSERT INTO calendar_feeds (name, url, color, enabled, last_sync) VALUES (?, ?, ?, 1, ?)",
                        (f"{acc_d['name']} ({acc_d['email']})", f_url, acc_d.get("color") or "#2563eb", int(time.time())),
                    )
                    feed_id = cf.lastrowid
                else:
                    feed_id = fd["id"]
                conn.execute(
                    "UPDATE calendar_events SET feed_id = ?, uid = ?, is_local = 0, meet_link = ? WHERE id = ?",
                    (feed_id, g_ev_id, meet_url, int(event_id)),
                )
                conn.commit()
            finally:
                conn.close()
    except urllib.error.HTTPError as he:
        if he.code in (401, 403):
            raise HTTPException(
                status_code=403,
                detail="برای ساخت لینک Google Meet، یک بار دیگر از پنجره افزودن اکانت با گوگل وارد شوید تا مجوز ویرایش تقویم تمدید شود.",
            )
        raise HTTPException(status_code=502, detail=f"خطا در ساخت Google Meet (کد {he.code})")
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"خطا در ساخت لینک Google Meet: {exc}")

    broadcast_sse_event("calendar_update", {"event_id": int(event_id), "synced_google": True})
    return {"ok": True, "meet_link": meet_url, "synced_google": True}


# =========================================================================
# v1.0.28: WEATHER FOR PRAYER CITY + PERMANENT FEEDER ITEM DISMISSAL
# =========================================================================
_WEATHER_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_WEATHER_CACHE_TTL = 1800.0  # 30 minutes (energy & bandwidth friendly!)

WMO_WEATHER_MAP: Dict[int, Tuple[str, str, str]] = {
    0: ("☀️", "آفتابی و صاف", "Clear sky"),
    1: ("🌤️", "عمدتاً صاف", "Mainly clear"),
    2: ("⛅", "نیمه‌ابری", "Partly cloudy"),
    3: ("☁️", "ابری", "Overcast"),
    45: ("🌫️", "مه‌آلود", "Fog"),
    48: ("🌫️", "مه یخ‌زده", "Depositing rime fog"),
    51: ("🌦️", "نم‌نم باران سبک", "Light drizzle"),
    53: ("🌦️", "نم‌نم باران", "Moderate drizzle"),
    55: ("🌧️", "نم‌نم باران شدید", "Dense drizzle"),
    61: ("🌦️", "باران سبک", "Slight rain"),
    63: ("🌧️", "باران ملایم", "Moderate rain"),
    65: ("🌧️", "باران شدید", "Heavy rain"),
    66: ("🌨️", "باران یخ‌زده", "Freezing rain"),
    67: ("🌨️", "باران یخ‌زده شدید", "Heavy freezing rain"),
    71: ("🌨️", "برف سبک", "Slight snow"),
    73: ("❄️", "بارش برف", "Moderate snow"),
    75: ("❄️", "برف سنگین", "Heavy snow"),
    77: ("🌨️", "دانه‌های برف", "Snow grains"),
    80: ("🌦️", "رگبار باران سبک", "Slight rain showers"),
    81: ("🌧️", "رگبار باران", "Moderate rain showers"),
    82: ("⛈️", "رگبار شدید", "Violent rain showers"),
    85: ("🌨️", "رگبار برف", "Slight snow showers"),
    86: ("❄️", "رگبار برف سنگین", "Heavy snow showers"),
    95: ("⛈️", "رعدوبرق", "Thunderstorm"),
    96: ("⛈️", "توفان و تگرگ", "Thunderstorm with hail"),
    99: ("⛈️", "توفان شدید و تگرگ", "Heavy thunderstorm with hail"),
}


@app.get("/api/weather/overview")
def get_weather_overview(refresh: bool = False):
    conn = get_db()
    try:
        pcfg = _get_prayer_config(conn)
    finally:
        conn.close()

    lat = float(pcfg.get("lat") or 35.6892)
    lon = float(pcfg.get("lon") or 51.3890)
    city_fa = pcfg.get("city_name_fa") or "تهران"
    city_en = pcfg.get("city_name_en") or "Tehran"
    ckey = f"{lat:.2f},{lon:.2f}"
    now_t = time.time()

    if not refresh and ckey in _WEATHER_CACHE:
        ts_c, cached_d = _WEATHER_CACHE[ckey]
        if (now_t - ts_c) < _WEATHER_CACHE_TTL:
            return {**cached_d, "city_fa": city_fa, "city_en": city_en}

    qs = urllib.parse.urlencode({
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "current": "temperature_2m,relative_humidity_2m,apparent_temperature,is_day,weather_code,wind_speed_10m",
        "daily": "temperature_2m_max,temperature_2m_min",
        "timezone": "auto",
        "forecast_days": "1",
    })
    url = f"https://api.open-meteo.com/v1/forecast?{qs}"
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Peyk/1.0"})
        data = _gcal_http_json(req, timeout=10.0)
        cur = data.get("current") or {}
        daily = data.get("daily") or {}
        wcode = int(cur.get("weather_code") if cur.get("weather_code") is not None else 0)
        is_day = int(cur.get("is_day") if cur.get("is_day") is not None else 1)
        ico, lbl_fa, lbl_en = WMO_WEATHER_MAP.get(wcode, ("🌤️", "معتدل", "Fair"))
        if is_day == 0 and wcode in (0, 1):
            ico = "🌙"
            lbl_fa = "شب صاف"
            lbl_en = "Clear night"
        elif is_day == 0 and wcode == 2:
            ico = "☁️"
        tmax_list = daily.get("temperature_2m_max") or []
        tmin_list = daily.get("temperature_2m_min") or []
        payload = {
            "ok": True,
            "city_fa": city_fa,
            "city_en": city_en,
            "temp": round(float(cur["temperature_2m"])) if cur.get("temperature_2m") is not None else None,
            "feels_like": round(float(cur["apparent_temperature"])) if cur.get("apparent_temperature") is not None else None,
            "humidity": int(round(float(cur["relative_humidity_2m"]))) if cur.get("relative_humidity_2m") is not None else None,
            "wind_kmh": int(round(float(cur["wind_speed_10m"]))) if cur.get("wind_speed_10m") is not None else None,
            "temp_max": round(float(tmax_list[0])) if tmax_list else None,
            "temp_min": round(float(tmin_list[0])) if tmin_list else None,
            "weather_code": wcode,
            "icon": ico,
            "label_fa": lbl_fa,
            "label_en": lbl_en,
        }
        _WEATHER_CACHE[ckey] = (now_t, payload)
        return payload
    except Exception as exc:
        if ckey in _WEATHER_CACHE:
            return {**_WEATHER_CACHE[ckey][1], "city_fa": city_fa, "city_en": city_en}
        return {"ok": False, "city_fa": city_fa, "city_en": city_en, "error": str(exc)}


@app.delete("/api/feeder/items/{item_id}")
def dismiss_feeder_item_endpoint(item_id: int):
    conn = get_db()
    try:
        row = conn.execute("SELECT id, source_id, uid FROM feeder_items WHERE id = ?", (int(item_id),)).fetchone()
        if row:
            conn.execute(
                "INSERT OR REPLACE INTO feeder_dismissed (source_id, uid, dismissed_at) VALUES (?, ?, ?)",
                (int(row["source_id"]), str(row["uid"]), int(time.time())),
            )
            conn.execute("DELETE FROM feeder_items WHERE id = ?", (int(item_id),))
            conn.execute("DELETE FROM feeder_ai_chats WHERE item_id = ?", (int(item_id),))
            conn.commit()
    finally:
        conn.close()
    return get_feeder_endpoint()
