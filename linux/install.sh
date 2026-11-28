#!/usr/bin/env bash
# Установка Voice Drop из архива для Kubuntu 24.04+ (KDE Plasma 5/6, X11 и Wayland).
# Вместо этого можно поставить deb-пакет: sudo apt install ./voice-drop_*_all.deb
#
# Параметры передаются в voice-drop-setup, например:
#   ./install.sh --hdmi-audio off     отключить HDMI-звук встроенной карты (защита от зависания звука)
#   ./install.sh --hdmi-audio on      оставить/вернуть HDMI-звук
set -euo pipefail

SRC_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
LIBDIR="$HOME/.local/share/voice-drop"
BIN_DIR="$HOME/.local/bin"
AUTOSTART="$HOME/.config/autostart/voice-drop.desktop"

say() { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[!] %s\033[0m\n' "$*"; }

if [[ $EUID -eq 0 ]]; then
  echo "Запускайте от обычного пользователя (sudo спросится сам)." >&2
  exit 1
fi
if dpkg-query -W -f='${Status}' voice-drop 2>/dev/null | grep -q "install ok installed"; then
  warn "Уже установлен deb-пакет voice-drop. Установка из архива будет перекрывать его"
  warn "(~/.local/bin идёт в PATH раньше /usr/bin). Обычно достаточно чего-то одного."
fi

say "1/4 Системные пакеты"
if ! sudo apt-get update -qq; then
  warn "apt-get update завершился с ошибкой (обычно из-за сторонних репозиториев с устаревшими ключами)."
  warn "Продолжаю со старыми списками пакетов."
fi
sudo apt-get install -y python3-venv python3-dev gcc libportaudio2 \
  wl-clipboard xclip libnotify-bin xdg-utils \
  python3-gi gir1.2-gtk-3.0 gir1.2-ayatanaappindicator3-0.1

say "2/4 Программа → $LIBDIR"
mkdir -p "$LIBDIR/wireplumber" "$BIN_DIR" "$HOME/.config/autostart"
# переход со старой версии (sber-dictate)
OLD="$HOME/.local/share/sber-dictate"
if [[ -d "$OLD" || -f "$HOME/.config/autostart/sber-dictate.desktop" ]]; then
  echo "  Удаляю старую версию sber-dictate (настройки переношу)"
  pkill -f "sber-dictate/dictate.py" 2>/dev/null || true
  mkdir -p "$HOME/.config/voice-drop"
  if [[ -f "$HOME/.config/sber-dictate/args" && ! -f "$HOME/.config/voice-drop/args" ]]; then
    cp "$HOME/.config/sber-dictate/args" "$HOME/.config/voice-drop/args"
  fi
  rm -rf "$OLD" "$HOME/.local/bin/sber-dictate" "$HOME/.config/autostart/sber-dictate.desktop" \
         "$HOME/.config/sber-dictate"
  sudo rm -f /etc/udev/rules.d/99-sber-dictate-uinput.rules /etc/modules-load.d/sber-dictate-uinput.conf
fi
pkill -f "voice-drop/voice_drop.py" 2>/dev/null || true
install -m 0755 "$SRC_DIR/voice_drop.py" "$SRC_DIR/voice_drop_tray.py" "$SRC_DIR/voice-drop-setup" "$LIBDIR/"
install -m 0644 "$SRC_DIR/VERSION" "$LIBDIR/VERSION"
install -m 0644 "$SRC_DIR"/data/wireplumber/* "$LIBDIR/wireplumber/"
sed "s|@LIBDIR@|$LIBDIR|" "$SRC_DIR/voice-drop.sh" > "$BIN_DIR/voice-drop"
chmod 0755 "$BIN_DIR/voice-drop"
ln -sf "$LIBDIR/voice-drop-setup" "$BIN_DIR/voice-drop-setup"
sed "s|^Exec=.*|Exec=$BIN_DIR/voice-drop|" "$SRC_DIR/data/voice-drop.desktop" > "$AUTOSTART"
mkdir -p "$HOME/.local/share/icons/hicolor/scalable/apps" "$HOME/.local/share/applications"
install -m 0644 "$SRC_DIR/data/voice-drop.svg" "$HOME/.local/share/icons/hicolor/scalable/apps/voice-drop.svg"
cp "$AUTOSTART" "$HOME/.local/share/applications/voice-drop.desktop"

say "3/4 Права: чтение клавиатуры (группа input) и виртуальная клавиатура (/dev/uinput)"
# правила старой версии (LazyDictor) заменяются новыми
sudo rm -f /etc/udev/rules.d/99-lazydictor-uinput.rules /etc/modules-load.d/lazydictor-uinput.conf
sudo install -m 0644 "$SRC_DIR/data/99-voice-drop-uinput.rules" /etc/udev/rules.d/99-voice-drop-uinput.rules
sudo install -m 0644 "$SRC_DIR/data/voice-drop-uinput.conf" /etc/modules-load.d/voice-drop-uinput.conf
sudo modprobe uinput || true
sudo udevadm control --reload-rules
sudo udevadm trigger --subsystem-match=misc --action=change || true
NEED_RELOGIN=0
if ! id -nG "$USER" | tr ' ' '\n' | grep -qx input; then
  sudo usermod -aG input "$USER"
  NEED_RELOGIN=1
fi

say "4/4 Настройка для пользователя (venv, CapsLock, HDMI-звук, модель)"
"$LIBDIR/voice-drop-setup" "$@"

say "Готово!"
if [[ $NEED_RELOGIN -eq 1 ]]; then
  echo "Выйдите из сеанса и войдите снова (нужно для группы input и отключения CapsLock)."
  echo "После входа программа запустится сама, в трее появится значок микрофона."
else
  echo "Запускаю…"
  nohup "$BIN_DIR/voice-drop" >/dev/null 2>&1 &
fi
echo "Ручной запуск с логом в терминале: voice-drop -v"
echo "Лог фонового запуска: ~/.local/state/voice-drop.log"
