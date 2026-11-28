#!/usr/bin/env bash
# Удаление Voice Drop, установленного через install.sh.
# Если стоит deb-пакет: sudo apt remove voice-drop (настройки пользователя этот скрипт тоже уберёт).
set -uo pipefail

pkill -f "voice-drop/voice_drop.py" 2>/dev/null || true
rm -rf "$HOME/.local/share/voice-drop" "$HOME/.local/bin/voice-drop" "$HOME/.local/bin/voice-drop-setup" \
       "$HOME/.config/autostart/voice-drop.desktop" "$HOME/.local/share/applications/voice-drop.desktop" \
       "$HOME/.local/share/icons/hicolor/scalable/apps/voice-drop.svg"
echo "Программа и её venv удалены. Настройки остались в ~/.config/voice-drop (удалите вручную при желании)."

KW="$(command -v kwriteconfig6 || command -v kwriteconfig5 || true)"
KR="$(command -v kreadconfig6 || command -v kreadconfig5 || true)"
if [[ -n "$KW" && -n "$KR" ]]; then
  OPTS="$("$KR" --file kxkbrc --group Layout --key Options || true)"
  NEW="$(echo "$OPTS" | tr ',' '\n' | grep -vx 'caps:none' | grep -v '^$' | paste -sd, - || true)"
  "$KW" --file kxkbrc --group Layout --key Options "$NEW"
  echo "CapsLock вернётся к обычной работе после повторного входа в сеанс."
fi

WP="$HOME/.config/wireplumber"
if [[ -f "$WP/main.lua.d/51-voice-drop-disable-hdmi.lua" || -f "$WP/wireplumber.conf.d/51-voice-drop-disable-hdmi.conf" ]]; then
  read -r -p "Вернуть звук через HDMI (удалить правило WirePlumber)? [y/N] " a
  if [[ "${a,,}" == y* || "${a,,}" == д* ]]; then
    rm -f "$WP/main.lua.d/51-voice-drop-disable-hdmi.lua" "$WP/wireplumber.conf.d/51-voice-drop-disable-hdmi.conf"
    timeout 15 systemctl --user restart wireplumber || echo "Правило снимется после перезагрузки."
  fi
fi

if [[ -f /etc/udev/rules.d/99-voice-drop-uinput.rules ]]; then
  read -r -p "Удалить правило udev для /dev/uinput (нужен sudo)? [y/N] " a
  if [[ "${a,,}" == y* || "${a,,}" == д* ]]; then
    sudo rm -f /etc/udev/rules.d/99-voice-drop-uinput.rules /etc/modules-load.d/voice-drop-uinput.conf
    sudo udevadm control --reload-rules
  fi
fi
echo "Модель осталась в кэше Hugging Face (~/.cache/huggingface) — удалите вручную, если нужно место."
echo "Членство в группе input не трогаю: убрать можно командой  sudo gpasswd -d $USER input"
