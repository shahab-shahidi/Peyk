# راهنمای کامل انتشار پیک (Peyk v1.0.31) در تمام مخازن و سیستم‌عامل‌ها

این مخزن طوری آماده شده که با یک بار پوش روی GitHub، تمام فایل‌های نصب **لینوکس (.rpm، .deb، .AppImage، .flatpak)، ویندوز (Peyk-Setup.exe) و مک‌اواس (.dmg)** به‌صورت خودکار ساخته و منتشر شوند.

---

## گام ۱: انتشار روی GitHub و ساخت خودکار تمام نسخه‌ها (ویندوز، مک، AppImage، Flatpak، RPM، DEB)

1. در GitHub یک مخزن عمومی بسازید (مثلاً `shahab-shahidi/Peyk` یا زیر اکانت شخصی خودتان).
2. داخل پوشه `peyk-repo` دستورات زیر را اجرا کنید:
   ```bash
   cd peyk-repo
   git init -b main
   git add .
   git commit -m "Release Peyk v1.0.31"
   git remote add origin https://github.com/shahab-shahidi/Peyk.git
   git push -u origin main
   git tag v1.0.31
   git push origin v1.0.31
   ```
3. بلافاصله تب **Actions** در GitHub به‌طور خودکار شروع به ساخت این فایل‌ها می‌کند و همه را در بخش **Releases → v1.0.31** قرار می‌دهد:
   - `peyk-1.0.31-1.noarch.rpm` و `peyk-1.0.31-1.src.rpm`
   - `peyk_1.0.31-1_all.deb`
   - `Peyk-1.0.31-x86_64.AppImage`
   - `Peyk-1.0.31-x86_64.flatpak`
   - `Peyk-Setup-1.0.31.exe` و `Peyk-1.0.31-Windows-Portable.zip`
   - `Peyk-1.0.31-macOS-arm64.dmg` و `Peyk-1.0.31-macOS-x86_64.dmg`

---

## گام ۲: انتشار در مخزن فدورا (Fedora COPR — نصب با `dnf install peyk`)

1. وارد [copr.fedorainfracloud.org](https://copr.fedorainfracloud.org/) شوید (با اکانت Fedora / FAS).
2. یک پروژه جدید به نام `peyk` بسازید و شاخه‌های فدورا (مثلاً `fedora-41-x86_64`، `fedora-42-x86_64`، `fedora-rawhide-x86_64`) را انتخاب کنید.
3. فایل `.src.rpm` ساخته‌شده در GitHub Release را آپلود کنید (یا آدرس مخزن GitHub را در بخش SCM متصل کنید تا با هر نسخه خودکار بیلد بگیرد).
4. پس از آن هر کاربر فدورا فقط با دو دستور نصب می‌کند:
   ```bash
   sudo dnf copr enable <YOUR_FAS_USER>/peyk
   sudo dnf install peyk
   ```
*(مسیر مخزن رسمی فدورا: پس از پایدار شدن در COPR، تیکت Package Review در Bugzilla فدورا باز کرده و فایل `packaging/linux/peyk.spec` را ثبت می‌کنید.)*

---

## گام ۳: انتشار در مخزن اوبونتو (Launchpad PPA — نصب با `apt install peyk`)

1. در [launchpad.net](https://launchpad.net/) یک PPA به نام `peyk` بسازید و کلید GPG خود را ثبت کنید.
2. پوشه `packaging/debian` را به نام `debian` در ریشه پروژه کپی کنید و بسته سورس را امضا و آپلود کنید:
   ```bash
   cp -r packaging/debian ./debian
   debuild -S -sa
   dput ppa:<YOUR_LP_USER>/peyk ../peyk_1.0.31-1ubuntu1_source.changes
   ```
3. کاربران اوبونتو، مینت و Pop!_OS با این دو دستور نصب می‌کنند:
   ```bash
   sudo add-apt-repository ppa:<YOUR_LP_USER>/peyk
   sudo apt update && sudo apt install peyk
   ```

---

## گام ۴: انتشار در Flathub (فروشگاه مرکزی لینوکس — GNOME Software / Discover)

1. مخزن [github.com/flathub/flathub](https://github.com/flathub/flathub) را Fork کنید و یک شاخه جدید از `new-pr` بسازید.
2. فایل `packaging/flatpak/io.github.shahab_shahidi.Peyk.yml` را قرار داده و `source` آن را به لینک `archive` تگ `v1.0.31` در گیت‌هاب تغییر دهید و Pull Request بزنید.
3. پس از تأیید، پیک مستقیماً داخل فروشگاه نرم‌افزار فدورا، اوبونتو، استیم‌دک و همه توزیع‌های لینوکس قابل جستجو و نصب خواهد بود (`flatpak install flathub io.github.shahab_shahidi.Peyk`).

---

## گام ۵: سایر مخازن محبوب (Arch AUR، Homebrew مک، Winget ویندوز)

- **Arch Linux (AUR):** فایل آماده `packaging/aur/PKGBUILD` را در مخزن AUR (`ssh://aur@aur.archlinux.org/peyk.git`) پوش کنید تا کاربران آرچ با `yay -S peyk` نصب کنند.
- **macOS (Homebrew):** فایل `packaging/homebrew/peyk.rb` را در مخزن `homebrew-peyk` قرار دهید تا کاربران مک با `brew install --cask <USER>/peyk/peyk` نصب کنند.
- **Windows (Winget):** پس از دریافت SHA256 فایل `Peyk-Setup-1.0.31.exe` از `SHA256SUMS.txt` در GitHub Release، آن را در `packaging/winget/ShahabShahidi.Peyk.yaml` بگذارید و PR به مخزن `microsoft/winget-pkgs` ارسال کنید تا کاربران ویندوز با `winget install ShahabShahidi.Peyk` نصب کنند.
