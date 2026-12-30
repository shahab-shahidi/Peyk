# ✉️ Peyk (پیک) v1.0.34

**Modern, fast, local-first desktop email client for Linux, Windows, and macOS — featuring offline MathML LaTeX rendering, localized calendars with weather & prayer times, RSS/arXiv feeder, daily Quran reader, multi-language vocabulary widget, and multi-provider AI assistant.**

*کلاینت ایمیل دسکتاپ مدرن، سریع و محلی برای لینوکس، ویندوز و مک — همراه با رندر آفلاین فرمول‌های LaTeX/MathML، تقویم بومی با آب‌وهوا و اوقات شرعی، فیدر RSS و arXiv، ویجت قرآن، آموزش زبان و دستیار هوش مصنوعی چندموتوره.*

[Homepage](https://shahab-shahidi.github.io/Peyk/) · [Privacy Policy](https://shahab-shahidi.github.io/Peyk/privacy.html) · [Latest Release](https://github.com/shahab-shahidi/Peyk/releases/latest)

---

## ✨ Highlights

- **Unified Multi-Account Inbox:** Smart cross-account deduplication, persistent custom contact aliases (in inbox lists, threads, and compose autocomplete), drag-and-drop account ordering, high-contrast read/unread cards, and instant star/read actions.
- **Fast Sync, Attachments & PDF Export:** Two-pass delta IMAP sync, inbox-first loading, real-time IMAP IDLE push notifications with custom chimes, persistent email PDF export records, and direct-to-Downloads cached attachment saving.
- **Permanent Gmail Connection + Separate Google Calendar/Contacts Sync:** Email accounts (including Gmail) connect permanently via IMAP/SMTP using an **App Password** — no Gmail OAuth (`mail.google.com`) scope is requested. Optional two-way Google Calendar sync, Google Meet link creation/copying, and Google Contacts name sync use a separate Google OAuth 2.0 JSON (`calendar`, `contacts`, `userinfo.email`, `userinfo.profile`) stored independently in Settings → Advanced.
- **30 Studio Themes & 15 UI Languages:** Dedicated theme picker popup covering **6 classic**, **15 vibrant**, and **9 dark** themes, paired with 15 interface languages (Persian, English, Arabic, Turkish, German, French, Spanish, Italian, Portuguese, Russian, Japanese, Chinese, Korean, Hindi, and Esperanto) with full RTL/LTR support.
- **Offline LaTeX / MathML Rendering (`PeykTeX v2.1`):** Native MathML 3 rendering for mathematical expressions inside emails and compose previews, with strict LTR math layout.
- **Calendar, Weather, Prayer Times & Observances:**
  - Weekly and monthly calendar supporting **15 soft pastel fixed event colors** (plus automatic random colors), Google Meet creation & one-click link copy, and optional Google Calendar two-way sync.
  - Built-in **weather & temperature card** (via Open-Meteo, 30-minute cache) matched to your prayer times city.
  - **Prayer times & Adhan audio** with **18 calculation methods**.
  - Multi-calendar observances manager covering **25 countries + built-in Astronomical Calendar**, plus custom URL or local `.ics` upload.
  - Sidebar today's date box matched to the app theme, displaying your primary calendar, Gregorian date, and optional extra country calendars.
- **Productivity & Knowledge Widgets:**
  - **RSS & arXiv Feeder:** Built-in scientific paper and news reader with per-item AI chat assistant and permanent item dismissal.
  - **Daily Quran Reader:** Sequential surah mode (from Ayah 1, up to 15 verses together), ornamental Basmalah dot separator, parallel full-passage tafsir, translations, and recitation audio.
  - **Multi-Language Learning Widget:** **13 learning languages** (`en`, `de`, `fr`, `es`, `it`, `ar`, `tr`, `ru`, `ja`, `ko`, `zh`, `pt`, `fa`) with independent per-language CEFR levels, instant background tab preloading, contextual example sentences, and curated offline native Japanese (Kanji + Romaji) and vocalized Arabic (with diacritics & pronunciation) word/sentence banks.
- **8 AI Providers + Multi-Engine Translator + Proxy:** Supports **Ollama** (local offline), **Google Gemini**, **OpenRouter**, **Groq**, **DeepSeek**, **OpenAI (ChatGPT)**, **Claude**, and **GapGPT**, with a multi-engine free translator, built-in HTTP/HTTPS/SOCKS5 AI proxy, and Web Chat bridge.
- **Power-Aware & Cross-Platform Resilient:** Visibility-aware idle mode pauses CSS animations and defers background UI polling when the window is hidden or minimized. Windows and macOS bundles include `certifi` CA certificates and UTF-8 BOM-safe JSON handling.
- **Local-First & Private:** Emails, calendar events, attachments cache, contact aliases, and AI chat histories are stored locally on your device in SQLite (`peyk.db`).

---

## 📦 Download & Installation

Get the latest packages from [**Releases**](https://github.com/shahab-shahidi/Peyk/releases/latest) (check `SHA256SUMS.txt` to verify downloads):

### Fedora / RHEL / openSUSE (`.rpm`)
```bash
sudo dnf install ./peyk-1.0.34-1.noarch.rpm
```

### Ubuntu / Debian / Linux Mint (`.deb`)
```bash
sudo apt install ./peyk_1.0.34-1_all.deb
```

### Universal Linux (AppImage / Flatpak)
```bash
# AppImage
chmod +x Peyk-1.0.34-x86_64.AppImage && ./Peyk-1.0.34-x86_64.AppImage

# Flatpak (when attached to the release)
flatpak install ./Peyk-1.0.34-x86_64.flatpak
```

### Windows (`.exe` / Portable)
Download `Peyk-Setup-1.0.34.exe` or `Peyk-1.0.34-Windows-Portable.zip` from Releases and run it.

### macOS (`.dmg`)
Download `Peyk-1.0.34-macOS-arm64.dmg` (or `Peyk-1.0.34-macOS-x86_64.dmg`, depending on the release build) and drag **Peyk.app** to Applications.

---

## 🔐 Account & Google Setup

- **Gmail (Email):** Open **Add Account (+)** in Peyk, select **Gmail**, and sign in with your Gmail address and a 16-character **Google App Password** (`https://myaccount.google.com/apppasswords`). This requires 2-Step Verification on your Google account and avoids 7-day OAuth token expiration.
- **Google Calendar, Meet & Contacts (Optional):** Open **Settings → Advanced** to upload your Google Cloud OAuth 2.0 **Desktop app** JSON (only **Google Calendar API** and **Google People API** are needed — no Gmail API). For read-only calendar viewing without Google Cloud, you can also paste your calendar's secret **iCal URL** directly inside the Calendar window.

---

## 📄 Privacy & License

- **Privacy Policy:** [shahab-shahidi.github.io/Peyk/privacy.html](https://shahab-shahidi.github.io/Peyk/privacy.html)
- **License:** MIT License — see [LICENSE](LICENSE).
