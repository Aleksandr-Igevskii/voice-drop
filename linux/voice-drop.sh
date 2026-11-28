#!/usr/bin/env bash
# Запуск Voice Drop. Установщик подставляет @LIBDIR@: /usr/lib/voice-drop (deb)
# или ~/.local/share/voice-drop (install.sh).
# Дополнительные параметры можно положить в ~/.config/voice-drop/args (например: --paste ctrl+v --beep)
LIBDIR="@LIBDIR@"
DATA_HOME="${XDG_DATA_HOME:-$HOME/.local/share}"
VENV="$DATA_HOME/voice-drop/venv"
CONF_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/voice-drop"
LOG="${XDG_STATE_HOME:-$HOME/.local/state}/voice-drop.log"
export VOICE_DROP_LOG="$LOG"
mkdir -p "$(dirname "$LOG")"

notify() { command -v notify-send >/dev/null && notify-send -a "Voice Drop" -i voice-drop "Voice Drop" "$1"; }

exec 9>"${XDG_RUNTIME_DIR:-/tmp}/voice-drop.lock"
flock -n 9 || { echo "Voice Drop уже запущен"; exit 0; }

# Первый запуск: venv и модель ставятся в домашний каталог пользователя
if [[ ! -x "$VENV/bin/python" || ! -f "$VENV/.voice-drop-ok" ]]; then
  if [[ -t 0 && -t 1 ]]; then
    "$LIBDIR/voice-drop-setup" || exit 1
  else
    notify "Первый запуск: ставлю зависимости и скачиваю модель (~1 ГБ). Это займёт несколько минут."
    if ! "$LIBDIR/voice-drop-setup" --non-interactive >>"$LOG" 2>&1; then
      notify "Не удалось подготовить Voice Drop. Подробности: $LOG"
      exit 1
    fi
  fi
fi

ARGS=""
[[ -f "$CONF_DIR/args" ]] && ARGS="$(grep -v '^[[:space:]]*#' "$CONF_DIR/args" | tr '\n' ' ')"
# shellcheck disable=SC2086
if [[ -t 1 ]]; then
  exec "$VENV/bin/python" "$LIBDIR/voice_drop.py" $ARGS "$@"
else
  exec "$VENV/bin/python" "$LIBDIR/voice_drop.py" $ARGS "$@" >>"$LOG" 2>&1
fi
