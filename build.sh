#!/usr/bin/env bash
# Сборка дистрибутивов Voice Drop из исходников в linux/ и windows/ → dist/
#   ./build.sh            всё: архив для Linux, deb-пакет, zip и exe-установщик для Windows
#   ./build.sh deb        только deb  (также: tar, zip, exe, site)
#   ./build.sh site       посадочная страница для Apache → dist/site (index.html + downloads/)
#   DOWNLOAD_URL=https://github.com/<владелец>/<репо>/releases/download/v1.2.0 ./build.sh site
#                         то же, но ссылки ведут на этот адрес (GitHub Releases), downloads/ не создаётся;
#                         так лендинг собирается для GitHub Pages в Actions
# exe собирается Inno Setup 6: через iscc в PATH или через Wine
# (ISCC.exe в ~/.wine/drive_c/Program Files (x86)/Inno Setup 6/). Без них exe пропускается;
# на GitHub он собирается в Actions (.github/workflows/build.yml).
# Сопровождающего пакета можно задать: MAINTAINER="Имя <почта>" ./build.sh deb
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIN="$ROOT/linux"
WIN="$ROOT/windows"
DIST="$ROOT/dist"
VERSION="$(cat "$LIN/VERSION")"
MAINTAINER="${MAINTAINER:-Voice Drop <voice-drop@localhost>}"
WHAT="${1:-all}"
mkdir -p "$DIST"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

linux_files() {  # копирует файлы, нужные install.sh, в каталог $1
  local d="$1"
  mkdir -p "$d/data/wireplumber"
  install -m 0755 "$LIN"/{voice_drop.py,voice_drop_tray.py,voice-drop-setup,voice-drop.sh,install.sh,uninstall.sh} "$d/"
  install -m 0644 "$LIN"/{README.md,VERSION} "$d/"
  install -m 0644 "$LIN"/data/{99-voice-drop-uinput.rules,voice-drop-uinput.conf,voice-drop.desktop,voice-drop.svg} "$d/data/"
  install -m 0644 "$LIN"/data/wireplumber/* "$d/data/wireplumber/"
}

build_tar() {
  linux_files "$TMP/tar/voice-drop"
  tar -C "$TMP/tar" --owner=0 --group=0 -czf "$DIST/voice-drop-$VERSION.tar.gz" voice-drop
  echo "  $DIST/voice-drop-$VERSION.tar.gz"
}

build_zip() {
  mkdir -p "$TMP/zip"
  cp -a "$WIN" "$TMP/zip/voice-drop-win"
  cp "$WIN/installer/voice-drop.ico" "$TMP/zip/voice-drop-win/"
  rm -rf "$TMP/zip/voice-drop-win/__pycache__" "$TMP/zip/voice-drop-win/installer"
  (cd "$TMP/zip" && rm -f "$DIST/voice-drop-win-$VERSION.zip" && zip -qr "$DIST/voice-drop-win-$VERSION.zip" voice-drop-win)
  echo "  $DIST/voice-drop-win-$VERSION.zip"
}

build_deb() {
  local P="$TMP/deb/pkg" L=/usr/lib/voice-drop
  mkdir -p "$P/DEBIAN" "$P$L/wireplumber" "$P/usr/bin" "$P/usr/lib/udev/rules.d" \
           "$P/usr/lib/modules-load.d" "$P/etc/xdg/autostart" "$P/usr/share/applications" \
           "$P/usr/share/doc/voice-drop"
  install -m 0755 "$LIN"/{voice_drop.py,voice_drop_tray.py,voice-drop-setup} "$P$L/"
  install -m 0644 "$LIN/VERSION" "$P$L/VERSION"
  install -m 0644 "$LIN"/data/wireplumber/* "$P$L/wireplumber/"
  sed "s|@LIBDIR@|$L|" "$LIN/voice-drop.sh" > "$P/usr/bin/voice-drop"
  chmod 0755 "$P/usr/bin/voice-drop"
  ln -s "$L/voice-drop-setup" "$P/usr/bin/voice-drop-setup"
  install -m 0644 "$LIN/data/99-voice-drop-uinput.rules" "$P/usr/lib/udev/rules.d/"
  install -m 0644 "$LIN/data/voice-drop-uinput.conf" "$P/usr/lib/modules-load.d/"
  install -m 0644 "$LIN/data/voice-drop.desktop" "$P/etc/xdg/autostart/voice-drop.desktop"
  install -m 0644 "$LIN/data/voice-drop.desktop" "$P/usr/share/applications/voice-drop.desktop"
  install -D -m 0644 "$LIN/data/voice-drop.svg" "$P/usr/share/icons/hicolor/scalable/apps/voice-drop.svg"
  install -m 0644 "$LIN/README.md" "$P/usr/share/doc/voice-drop/README.md"
  install -m 0644 "$LIN/packaging/deb/copyright" "$P/usr/share/doc/voice-drop/copyright"
  install -m 0755 "$LIN/packaging/deb"/{postinst,postrm} "$P/DEBIAN/"
  echo /etc/xdg/autostart/voice-drop.desktop > "$P/DEBIAN/conffiles"
  find "$P" -type d -exec chmod 0755 {} +
  local size; size="$(du -sk --exclude=DEBIAN "$P" | cut -f1)"
  sed -e "s|@VERSION@|$VERSION|" -e "s|@SIZE@|$size|" -e "s|@MAINTAINER@|$MAINTAINER|" \
      "$LIN/packaging/deb/control.in" > "$P/DEBIAN/control"
  local out="$DIST/voice-drop_${VERSION}_all.deb"
  dpkg-deb --root-owner-group --build "$P" "$out" >/dev/null
  echo "  $out"
}

build_exe() {
  local iss="$WIN/installer/voice-drop.iss" iscc=""
  local wine_iscc="${WINEPREFIX:-$HOME/.wine}/drive_c/Program Files (x86)/Inno Setup 6/ISCC.exe"
  if command -v iscc >/dev/null; then
    iscc -Q "/DAppVersion=$VERSION" "$iss"
  elif command -v wine >/dev/null && [[ -f "$wine_iscc" ]]; then
    WINEDEBUG=-all wine "$wine_iscc" -Q "/DAppVersion=$VERSION" "$(winepath -w "$iss")"
  else
    echo "  [пропущено] exe: нет Inno Setup (iscc или Wine + Inno Setup 6)."
    echo "             На Windows: iscc /DAppVersion=$VERSION windows\\installer\\voice-drop.iss"
    [[ "$WHAT" == exe ]] && return 1 || return 0
  fi
  echo "  $DIST/VoiceDrop-Setup-$VERSION.exe"
}

build_site() {
  local S="$DIST/site" url="${DOWNLOAD_URL:-}"
  rm -rf "$S"; mkdir -p "$S"
  sed -e "s|@VERSION@|$VERSION|g" -e "s|@DOWNLOADS@|${url:-downloads}|g" \
      "$ROOT/web/index.html" > "$S/index.html"
  install -m 0644 "$ROOT/web/favicon.png" "$ROOT/docs/logo.svg" "$ROOT/docs/logo.png" "$S/"
  if [[ -n "$url" ]]; then  # GitHub Pages: файлы лежат в Releases
    touch "$S/.nojekyll"
    echo "  $S (ссылки на скачивание: $url)"
    return
  fi
  install -m 0644 "$ROOT/web/.htaccess" "$S/"
  mkdir -p "$S/downloads"
  local f n=0
  for f in "voice-drop_${VERSION}_all.deb" "VoiceDrop-Setup-$VERSION.exe"; do
    if [[ -f "$DIST/$f" ]]; then cp "$DIST/$f" "$S/downloads/"; n=$((n + 1))
    else echo "  [!] нет dist/$f: положите его в $S/downloads/ перед публикацией"; fi
  done
  echo "  $S ($n файлов для скачивания)"
}

echo "Voice Drop $VERSION → $DIST"
case "$WHAT" in
  all) build_tar; build_deb; build_zip; build_exe; build_site ;;
  tar) build_tar ;;
  deb) build_deb ;;
  zip) build_zip ;;
  exe) build_exe ;;
  site) build_site ;;
  *) echo "Неизвестная цель: $WHAT (all | tar | deb | zip | exe | site)" >&2; exit 1 ;;
esac
