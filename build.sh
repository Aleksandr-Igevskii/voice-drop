#!/usr/bin/env bash
# Сборка дистрибутивов Voice Drop из исходников в linux/ и windows/ → dist/
# Python и библиотеки лежат внутри установщиков (tools/build_runtime.py), модель — нет.
#   ./build.sh            всё: deb-пакет, exe-установщик для Windows и лендинг
#   ./build.sh deb        только deb  (также: exe, site)
#   ./build.sh site       лендинг для GitHub Pages → dist/site; кнопки «Скачать» ведут на файлы
#                         релиза v<VERSION> в GitHub Releases (другой адрес: DOWNLOAD_URL=...)
# exe собирается Inno Setup 6: через iscc в PATH или через Wine
# (ISCC.exe в ~/.wine/drive_c/Program Files (x86)/Inno Setup 6/). Окружение Python для него
# (dist/runtime-windows) собирается только на Windows, поэтому на Linux exe обычно пропускается;
# на GitHub он собирается в Actions (.github/workflows/build.yml).
# Сопровождающего пакета можно задать: MAINTAINER="Имя <почта>" ./build.sh deb
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIN="$ROOT/linux"
WIN="$ROOT/windows"
DIST="$ROOT/dist"
VERSION="$(cat "$ROOT/VERSION")"
MAINTAINER="${MAINTAINER:-Voice Drop <voice-drop@localhost>}"
WHAT="${1:-all}"
mkdir -p "$DIST"

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

build_deb() {
  local P="$TMP/deb/pkg" L=/usr/lib/voice-drop
  mkdir -p "$P/DEBIAN" "$P$L/wireplumber" "$P/usr/bin" "$P/usr/lib/udev/rules.d" \
           "$P/usr/lib/modules-load.d" "$P/etc/xdg/autostart" "$P/usr/share/applications" \
           "$P/usr/share/doc/voice-drop"
  install -m 0755 "$LIN"/{voice_drop.py,voice_drop_tray.py,voice-drop-setup} "$P$L/"
  install -m 0644 "$ROOT/core/voice_drop_core.py" "$ROOT/core/voice_drop_i18n.py" "$P$L/"
  install -m 0755 "$ROOT/core/voice_drop_settings.py" "$P$L/"
  install -m 0644 "$ROOT/core/voice_drop_models.py" "$P$L/"
  python3 "$ROOT/tools/build_runtime.py" "$DIST/runtime-linux"
  cp -a "$DIST/runtime-linux" "$P$L/python"
  chmod -R u=rwX,go=rX "$P$L/python"
  install -m 0644 "$ROOT/VERSION" "$P$L/VERSION"
  install -m 0644 "$LIN"/data/wireplumber/* "$P$L/wireplumber/"
  sed "s|@LIBDIR@|$L|" "$LIN/voice-drop.sh" > "$P/usr/bin/voice-drop"
  chmod 0755 "$P/usr/bin/voice-drop"
  ln -s "$L/voice-drop-setup" "$P/usr/bin/voice-drop-setup"
  install -m 0644 "$LIN/data/99-voice-drop-uinput.rules" "$P/usr/lib/udev/rules.d/"
  install -m 0644 "$LIN/data/voice-drop-uinput.conf" "$P/usr/lib/modules-load.d/"
  install -m 0644 "$LIN/data/voice-drop.desktop" "$P/etc/xdg/autostart/voice-drop.desktop"
  install -m 0644 "$LIN/data/voice-drop.desktop" "$P/usr/share/applications/voice-drop.desktop"
  install -D -m 0644 "$LIN/data/voice-drop.svg" "$P/usr/share/icons/hicolor/scalable/apps/voice-drop.svg"
  install -m 0644 "$LIN/README.md" "$LIN/README.en.md" "$P/usr/share/doc/voice-drop/"
  install -m 0644 "$ROOT/CHANGELOG.md" "$ROOT/CHANGELOG.en.md" "$P/usr/share/doc/voice-drop/"
  install -m 0644 "$LIN/packaging/deb/copyright" "$P/usr/share/doc/voice-drop/copyright"
  install -m 0755 "$LIN/packaging/deb"/{postinst,postrm} "$P/DEBIAN/"
  echo /etc/xdg/autostart/voice-drop.desktop > "$P/DEBIAN/conffiles"
  find "$P" -type d -exec chmod 0755 {} +
  local size; size="$(du -sk --exclude=DEBIAN "$P" | cut -f1)"
  sed -e "s|@VERSION@|$VERSION|" -e "s|@SIZE@|$size|" -e "s|@MAINTAINER@|$MAINTAINER|" \
      "$LIN/packaging/deb/control.in" > "$P/DEBIAN/control"
  local out="$DIST/voice-drop_${VERSION}_amd64.deb"
  dpkg-deb --root-owner-group -Zxz --build "$P" "$out" >/dev/null
  echo "  $out"
}

build_exe() {
  local iss="$WIN/installer/voice-drop.iss"
  if [[ ! -d "$DIST/runtime-windows" ]]; then
    echo "  [пропущено] exe: нет окружения Python для Windows (dist/runtime-windows)."
    printf '%s\n' '             Его собирает на Windows: python tools\build_runtime.py dist\runtime-windows'
    [[ "$WHAT" == exe ]] && return 1 || return 0
  fi
  local wine_iscc="${WINEPREFIX:-$HOME/.wine}/drive_c/Program Files (x86)/Inno Setup 6/ISCC.exe"
  if command -v iscc >/dev/null; then
    iscc -Q "/DAppVersion=$VERSION" "$iss"
  elif command -v wine >/dev/null && [[ -f "$wine_iscc" ]]; then
    WINEDEBUG=-all wine "$wine_iscc" -Q "/DAppVersion=$VERSION" "$(winepath -w "$iss")"
  else
    echo "  [пропущено] exe: нет Inno Setup (iscc или Wine + Inno Setup 6)."
    printf '%s\n' "             На Windows: iscc /DAppVersion=$VERSION windows\\installer\\voice-drop.iss"
    [[ "$WHAT" == exe ]] && return 1 || return 0
  fi
  echo "  $DIST/VoiceDrop-Setup-$VERSION.exe"
}

build_site() {
  local S="$DIST/site"
  local repo="${REPO_URL:-https://github.com/Aleksandr-Igevskii/voice-drop}"
  local url="${DOWNLOAD_URL:-$repo/releases/download/v$VERSION}"
  rm -rf "$S"; mkdir -p "$S"
  local site="${SITE_URL:-https://aleksandr-igevskii.github.io/voice-drop/}"
  # русская страница и английская en/ из одного шаблона (переводы — web/en.json)
  python3 "$ROOT/tools/build_site.py" "$S" --version "$VERSION" --downloads "$url" --repo "$repo" --site "$site"
  install -m 0644 "$ROOT/web/favicon.png" "$ROOT/docs/logo.svg" "$ROOT/docs/logo.png" "$S/"
  touch "$S/.nojekyll"
  echo "  $S (ссылки на скачивание: $url)"
}

echo "Voice Drop $VERSION → $DIST"
case "$WHAT" in
  all) build_deb; build_exe; build_site ;;
  deb) build_deb ;;
  exe) build_exe ;;
  site) build_site ;;
  *) echo "Неизвестная цель: $WHAT (all | deb | exe | site)" >&2; exit 1 ;;
esac
