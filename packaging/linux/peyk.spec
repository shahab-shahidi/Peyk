Name:           peyk
Version:        1.0.31
Release:        1%{?dist}
Summary:        Modern, fast, private desktop email client with calendar and AI assistant
License:        MIT
URL:            https://github.com/shahab-shahidi/Peyk
Source0:        %{name}-%{version}.tar.gz
BuildArch:      noarch
Requires:       python3, python3-gobject, gtk4, webkitgtk6.0

%description
Peyk is a lightweight, privacy-first desktop email client built for Linux.
All emails, calendars, and AI chat histories are stored locally on your machine.

Features:
- Multi-account unified inbox with smart deduplication and drag-and-drop ordering
- Ultra-fast two-pass delta sync, real-time IMAP IDLE push, and rich notifications
- Email Snooze, customizable Smart Filters with Gmail label sync, and 15 languages
- Built-in localized calendar (Jalali, Hijri, Gregorian) with analog clock picker
- Official country observances indicator with automatic translation
- Integrated AI assistant (ChatGPT, Gemini, Claude, GapGPT) with suggested replies

%prep
%autosetup

%build

%install
mkdir -p %{buildroot}/opt/peyk/static
mkdir -p %{buildroot}/usr/bin
mkdir -p %{buildroot}/usr/share/applications
mkdir -p %{buildroot}/usr/share/metainfo
mkdir -p %{buildroot}/etc/xdg/autostart
mkdir -p %{buildroot}/usr/share/icons/hicolor/48x48/apps
mkdir -p %{buildroot}/usr/share/icons/hicolor/64x64/apps
mkdir -p %{buildroot}/usr/share/icons/hicolor/128x128/apps
mkdir -p %{buildroot}/usr/share/icons/hicolor/256x256/apps
mkdir -p %{buildroot}/usr/share/icons/hicolor/512x512/apps
mkdir -p %{buildroot}/usr/share/pixmaps

install -m 0644 server.py peyk_launcher.py requirements.txt README.md INSTALL-GUIDE-FA.txt LICENSE %{buildroot}/opt/peyk/
install -m 0755 run.sh %{buildroot}/opt/peyk/run.sh
install -m 0644 static/index.html static/manifest.json static/sw.js static/peyk-tex.js static/icon-48.png static/icon-64.png static/icon-128.png static/icon-256.png static/icon-512.png %{buildroot}/opt/peyk/static/
ln -s /opt/peyk/run.sh %{buildroot}/usr/bin/peyk
install -m 0644 packaging/linux/peyk.desktop %{buildroot}/usr/share/applications/peyk.desktop
install -m 0644 packaging/linux/peyk.metainfo.xml %{buildroot}/usr/share/metainfo/peyk.metainfo.xml
install -m 0644 packaging/linux/peyk-daemon.desktop %{buildroot}/etc/xdg/autostart/peyk-daemon.desktop
install -m 0644 static/icon-48.png %{buildroot}/usr/share/icons/hicolor/48x48/apps/peyk.png
install -m 0644 static/icon-64.png %{buildroot}/usr/share/icons/hicolor/64x64/apps/peyk.png
install -m 0644 static/icon-128.png %{buildroot}/usr/share/icons/hicolor/128x128/apps/peyk.png
install -m 0644 static/icon-256.png %{buildroot}/usr/share/icons/hicolor/256x256/apps/peyk.png
install -m 0644 static/icon-512.png %{buildroot}/usr/share/icons/hicolor/512x512/apps/peyk.png
install -m 0644 static/icon-256.png %{buildroot}/usr/share/pixmaps/peyk.png

%files
%license LICENSE
%doc README.md
%dir /opt/peyk
%dir /opt/peyk/static
/opt/peyk/INSTALL-GUIDE-FA.txt
/opt/peyk/LICENSE
/opt/peyk/README.md
/opt/peyk/peyk_launcher.py
/opt/peyk/requirements.txt
%attr(0755,root,root) /opt/peyk/run.sh
/opt/peyk/server.py
/opt/peyk/static/icon-48.png
/opt/peyk/static/icon-64.png
/opt/peyk/static/icon-128.png
/opt/peyk/static/icon-256.png
/opt/peyk/static/icon-512.png
/opt/peyk/static/index.html
/opt/peyk/static/manifest.json
/opt/peyk/static/sw.js
/opt/peyk/static/peyk-tex.js
/usr/bin/peyk
/usr/share/applications/peyk.desktop
/usr/share/metainfo/peyk.metainfo.xml
/etc/xdg/autostart/peyk-daemon.desktop
/usr/share/icons/hicolor/48x48/apps/peyk.png
/usr/share/icons/hicolor/64x64/apps/peyk.png
/usr/share/icons/hicolor/128x128/apps/peyk.png
/usr/share/icons/hicolor/256x256/apps/peyk.png
/usr/share/icons/hicolor/512x512/apps/peyk.png
/usr/share/pixmaps/peyk.png
